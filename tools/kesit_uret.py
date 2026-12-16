"""Faz D bilgisayar işçisi: yüklenen kesimden düzenlenebilir Shorts/Reels taslağı üretir.

Akış (panel_ajan 'kesit_isle' işi): ham dosyayı panelden indir → ses varsa Whisper dökümü →
uzun kesimde en dolu 15-59 sn bölümü seç → büyük model (tools/buyuk_model.py, iki sağlayıcılı zincir)
ile başlık/açıklama/etiket/kanca → 9:16 çıktı (yerleşim → efekt → altyazı → kanca) → mp4 + kapak +
paket JSON panele yüklenir. Hiçbir şey yayımlanmaz; yayın yalnız sahibinin Paylaş'ıyla olur.

Zaman kuralları: kırpma sonrası setpts=PTS-STARTPTS, değişken kare hızlı telefon videosu efekt
süzgecinden ÖNCE sabit 30 fps'e çevrilir; vurgular kırpma başına göre verilir; ses aynı zaman
çizgisinden atrim ile kesilir (görüntüyle eşit kalır).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

KOK = Path(__file__).resolve().parents[1]
if str(KOK / "tools") not in sys.path:
    sys.path.insert(0, str(KOK / "tools"))

import buyuk_model  # noqa: E402
import kesit_efekt  # noqa: E402
import klip_kurgu  # noqa: E402
import klip_stil  # noqa: E402

G, Y, FPS = 1080, 1920, 30
EN_AZ, EN_COK = 15.0, 59.0
KANCA_SN = 3.5
VURGU_ARALIK = 1.5          # iki vurgu arası en az (efekt kendi 0,8 sn kuralını ayrıca uygular)
UZUNLUK = {"baslik": 100, "aciklama": 4000, "kanca": 60}
KANAL_AD = {"ctrl-agame": "ctrl-agame (GTA 6 ve oyun haberleri/klipleri)",
            "komixi": "Komixi (Twitch yayıncısının yayın anları, YouTube Shorts)"}


class UretimHatasi(RuntimeError):
    """Kalıcı üretim hatası (bozuk kaynak vb.); Türkçe ileti panelde gösterilir."""


# ============================================================ ölçüm
def ffmpeg_yolu() -> str:
    return shutil.which("ffmpeg") or "ffmpeg"


def _kesir(v) -> float:
    try:
        a, _, b = str(v or "").partition("/")
        return float(a) / float(b or 1) if float(b or 1) else 0.0
    except ValueError:
        return 0.0


def ffprobe_bilgi(yol: Path) -> dict:
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    r = subprocess.run([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(yol)],
                       capture_output=True, timeout=60)
    v = json.loads(r.stdout or b"{}")
    akis = v.get("streams") or []
    gor = next((a for a in akis if a.get("codec_type") == "video"
                and not (a.get("disposition") or {}).get("attached_pic")), None)
    if r.returncode != 0 or gor is None:
        raise UretimHatasi("Video okunamadı (bozuk ya da video değil).")
    g, y = int(gor.get("width") or 0), int(gor.get("height") or 0)
    donme = 0
    for sd in gor.get("side_data_list") or []:
        if "rotation" in sd:
            donme = int(float(sd["rotation"]))
    donme = donme or int(float((gor.get("tags") or {}).get("rotate") or 0))
    if abs(donme) % 180 == 90:
        g, y = y, g
    sure = float((v.get("format") or {}).get("duration") or gor.get("duration") or 0)
    return {"sure": round(sure, 3), "genislik": g, "yukseklik": y,
            "fps": round(_kesir(gor.get("avg_frame_rate")) or _kesir(gor.get("r_frame_rate")) or 30.0, 3),
            "ses": any(a.get("codec_type") == "audio" for a in akis)}


def _calistir(komut, ne, zaman=1800, cwd=None):
    try:
        r = subprocess.run(komut, capture_output=True, timeout=zaman, cwd=cwd)
    except subprocess.TimeoutExpired:
        raise UretimHatasi(f"{ne} zaman aşımına uğradı.") from None
    if r.returncode != 0:
        iz = r.stderr.decode("utf-8", "replace")[-900:]
        raise UretimHatasi(f"{ne} başarısız: {iz}")
    return r


# ============================================================ bölüm seçimi
def _cumleler(kelimeler):
    out, cur = [], []
    for w in sorted(kelimeler, key=lambda w: (w["bas"], w["bit"])):
        if cur and w["bas"] - cur[-1]["bit"] > 1.5:
            out.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?…][”'\"»)]*$", str(w["metin"]).strip()):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return [{"bas": c[0]["bas"], "bit": c[-1]["bit"], "adet": len(c)} for c in out]


def pencere_sec(sure: float, kelimeler: list) -> tuple[float, float]:
    """Kesim 59 sn'yi aşmıyorsa tamamı; aşıyorsa en çok sözcük içeren, cümle sınırlı 15-59 sn bölüm."""
    sure = float(sure)
    if sure <= EN_COK:
        return (0.0, round(sure, 3))
    cum = _cumleler(kelimeler)
    if not cum:
        return (0.0, EN_COK)
    en_iyi = None
    for i, c in enumerate(cum):
        bas = max(0.0, c["bas"] - 0.2)
        bit, adet = None, 0
        for d in cum[i:]:
            son = min(sure, d["bit"] + 0.3)
            if son - bas > EN_COK:
                break
            bit, adet = son, adet + d["adet"]
        if bit is None:                       # tek cümle 59 sn'den uzun
            bit, adet = min(sure, bas + EN_COK), c["adet"]
        if bit - bas < EN_AZ:
            bit = min(sure, bas + EN_AZ)
            if bit - bas < EN_AZ:
                bas = max(0.0, bit - EN_AZ)
        aday = (adet, -bas, round(bas, 3), round(bit, 3))
        if en_iyi is None or aday[:2] > en_iyi[:2]:
            en_iyi = aday
    return (en_iyi[2], en_iyi[3])


# ============================================================ yerleşim
def yerlesim_filtresi(g: int, y: int, yerlesim: str) -> str:
    """Tek girişli/çıkışlı 1080x1920 yerleşim zinciri. Dikey kaynak asla yeniden kırpılmaz."""
    if y > g:
        if abs(g / y - 9 / 16) < 0.01:
            return f"scale={G}:{Y},setsar=1"
        return (f"split[kya][kyb];[kya]scale={G}:{Y},boxblur=40:2[kyarka];"
                f"[kyb]scale={G}:{Y}:force_original_aspect_ratio=decrease,setsar=1[kyon];"
                f"[kyarka][kyon]overlay=(W-w)/2:(H-h)/2,setsar=1")
    if yerlesim == "kirp":
        return f"scale=-2:{Y},crop={G}:{Y},setsar=1"
    return (f"split[kya][kyb];[kya]scale=-2:{Y},crop={G}:{Y},boxblur=40:2[kyarka];"
            f"[kyb]scale={G}:-2,setsar=1[kyon];[kyarka][kyon]overlay=(W-w)/2:(H-h)/2,setsar=1")


# ============================================================ vurgular (ses patlamaları)
def vurgular_bul(ornek, hz: int, pencere: float = 0.05) -> list[float]:
    import numpy as np
    s = np.asarray(ornek, dtype=np.float32)
    n = int(hz * pencere)
    if n <= 0 or len(s) < n * 4:
        return []
    k = len(s) // n
    rms = np.sqrt(np.mean(s[:k * n].reshape(k, n) ** 2, axis=1))
    esik = max(float(rms.mean() + 1.5 * rms.std()), 0.02)
    ust = rms > esik
    out = []
    for i in range(k):
        if ust[i] and (i == 0 or not ust[i - 1]):
            t = round(i * pencere, 3)
            if not out or t - out[-1] >= VURGU_ARALIK:
                out.append(t)
    return out


def ses_ornekleri(ff: str, kaynak: Path, hz: int = 16000):
    import numpy as np
    r = _calistir([ff, "-v", "error", "-i", str(kaynak), "-vn", "-ac", "1", "-ar", str(hz), "-f", "f32le", "-"],
                  "Ses okuma", 900)
    return np.frombuffer(r.stdout, np.float32)


# ============================================================ altyazı
def altyazi_satirlari(kelimeler: list) -> list[dict]:
    """Döküm sözcüklerinden düzenlenebilir altyazı satırları (ham dosya zamanında)."""
    satir = []
    for o in klip_kurgu.altyazi_olaylari(kelimeler, 0.0, [(0.0, 1e9)]):
        metin = " ".join(x for x in o["satirlar"] if x).strip()
        if metin:
            satir.append({"bas": round(o["bas"], 3), "bit": round(o["bit"], 3), "metin": metin})
    return satir


def _norm(m):
    return re.sub(r"\s+", " ", klip_kurgu._temiz(m)).strip().casefold()


def altyazi_olaylari_kur(satirlar: list, kelimeler: list, bas: float, bit: float) -> list[dict]:
    """Seçilen bölüme düşen satırları ASS olaylarına çevirir; satır değişmediyse özgün sözcük zamanları,
    elle değiştiyse sözcükler satır süresine harf sayısıyla orantılı yayılır."""
    olaylar = []
    for s in satirlar or []:
        sb, se, metin = float(s["bas"]), float(s["bit"]), str(s.get("metin") or "")
        if se <= bas or sb >= bit or not metin.strip() or se <= sb:
            continue
        ozgun = [w for w in kelimeler or [] if sb - 0.05 <= w["bas"] and w["bit"] <= se + 0.05]
        if ozgun and _norm(" ".join(str(w["metin"]) for w in ozgun)) == _norm(metin):
            sozcuk = [{"bas": w["bas"], "bit": w["bit"], "metin": w["metin"]} for w in ozgun]
        else:
            parca = klip_kurgu._temiz(metin).split(" ")
            agirlik = [len(p) + 1 for p in parca]
            top, t, sozcuk = sum(agirlik), sb, []
            for p, a in zip(parca, agirlik):
                d = (se - sb) * a / top
                sozcuk.append({"bas": t, "bit": t + d, "metin": p})
                t += d
            sozcuk[-1]["bit"] = se
        sozcuk = [dict(w, bas=max(w["bas"], bas), bit=min(w["bit"], bit)) for w in sozcuk]
        olaylar += klip_kurgu.altyazi_olaylari(sozcuk, bas, [(0.0, bit - bas)])
    return olaylar


# ============================================================ kanca yazısı
def _kanca_satirlari(metin: str, font: str) -> tuple[list[str], int]:
    from PIL import ImageFont
    for boy in (84, 76, 68, 60, 54, 48):
        f = ImageFont.truetype(font, boy)
        sozler, satir = metin.split(), [""]
        for s in sozler:
            aday = (satir[-1] + " " + s).strip()
            if f.getlength(aday) <= 940 or not satir[-1]:
                satir[-1] = aday
            else:
                satir.append(s)
        if len(satir) <= 2 and all(f.getlength(x) <= 940 for x in satir):
            return satir, boy
    return [metin[:30]], 48


def _renk(hex_, alfa=255):
    return f"0x{hex_.lstrip('#')}@{round(alfa / 255, 2)}"


def kanca_filtresi(kanca: str, stil: dict, calisma: Path) -> str | None:
    kanca = re.sub(r"\s+", " ", str(kanca or "")).strip()
    if not kanca:
        return None
    ac = stil["aciklama"]
    kaynak_font = klip_stil.yazi_tipi_yolu(ac["yazi_tipi"])
    d = calisma / "_yazi"
    d.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(kaynak_font, d / ("kanca" + Path(kaynak_font).suffix.lower()))
    font_rel = "_yazi/kanca" + Path(kaynak_font).suffix.lower()
    satirlar, boy = _kanca_satirlari(kanca, kaynak_font)
    (calisma / "kanca.txt").write_text("\n".join(satirlar), encoding="utf-8")
    parca = [f"fontfile={font_rel}", "textfile=kanca.txt", "expansion=none", f"fontsize={boy}",
             f"fontcolor={_renk(ac.get('yazi_renk', '#FFFFFF'))}", "line_spacing=10",
             "x=(w-text_w)/2", "y=h*0.14", f"enable='lt(t,{KANCA_SN})'"]
    if ac.get("kutu") == "dolu":
        parca += ["box=1", f"boxcolor={_renk(ac.get('kutu_renk', '#000000'), int(ac.get('kutu_opaklik', 200)))}",
                  "boxborderw=26"]
    else:
        parca += [f"borderw={max(3, int(ac.get('kontur') or 4))}", "bordercolor=0x101010"]
    return "drawtext=" + ":".join(parca)


# ============================================================ çıktı
def _stil(stil, kanal="komixi"):
    if isinstance(stil, dict):
        return stil
    try:
        return klip_stil.stil_bul(stil or None, kanal=kanal)
    except Exception:
        return klip_stil.stil_bul(None, kanal="komixi")


def cikti_uret(kaynak: Path, cikti: Path, *, bilgi: dict, bas: float, bit: float, yerlesim: str, efekt: str,
               vurgular: list, olaylar: list, kanca: str, stil, calisma: Path, kanal: str = "komixi",
               ff: str | None = None, efekt_filtre=None) -> dict:
    ff = ff or ffmpeg_yolu()
    efekt_filtre = efekt_filtre or kesit_efekt.filtre
    calisma = Path(calisma)
    calisma.mkdir(parents=True, exist_ok=True)
    stil = _stil(stil, kanal)
    bas, bit = max(0.0, float(bas)), min(float(bit), float(bilgi["sure"]))
    if bit - bas < 0.5:
        raise UretimHatasi("Seçilen bölüm çok kısa.")
    dur = round(bit - bas, 3)
    ss = max(0.0, bas - 2.0)
    a, b = round(bas - ss, 3), round(bit - ss, 3)
    rel = [round(v - bas, 3) for v in vurgular or [] if bas <= v < bit]

    zincir = [f"trim=start={a}:end={b}", "setpts=PTS-STARTPTS", f"fps={FPS}",
              yerlesim_filtresi(int(bilgi["genislik"]), int(bilgi["yukseklik"]), yerlesim)]
    ef = efekt_filtre(efekt or "sade", dur, G, Y, FPS, rel)
    if ef and ef != "null":
        zincir.append(ef)
    if olaylar:
        (calisma / "altyazi.ass").write_text(klip_kurgu.ass_yaz(olaylar, 955, altyazi=stil["altyazi"]),
                                             encoding="utf-8")
        zincir.append(klip_kurgu.ass_filtresi("altyazi.ass", stil["altyazi"], calisma))
    kf = kanca_filtresi(kanca, stil, calisma)
    if kf:
        zincir.append(kf)
    zincir.append("format=yuv420p")
    grafik = "[0:v]" + ",".join(zincir) + "[v]"
    girdi = ["-ss", f"{ss:.3f}", "-i", str(Path(kaynak).resolve())]
    if bilgi.get("ses"):
        grafik += f";[0:a]atrim=start={a}:end={b},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo[a]"
    else:
        girdi += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        grafik += f";[1:a]atrim=duration={dur},asetpts=PTS-STARTPTS[a]"
    (calisma / "grafik.txt").write_text(grafik, encoding="utf-8")
    gecici = calisma / "cikti.yapiliyor.mp4"
    _calistir([ff, "-y", "-v", "error", *girdi, "-/filter_complex", "grafik.txt",
               "-map", "[v]", "-map", "[a]", "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast",
               "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS), "-fps_mode", "cfr",
               "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(gecici.name)],
              "Video üretimi", 3600, cwd=calisma)
    Path(cikti).parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(gecici), str(cikti))
    return ffprobe_bilgi(Path(cikti))


def poster_uret(ff: str, mp4: Path, hedef: Path, sure: float):
    _calistir([ff, "-y", "-v", "error", "-ss", f"{min(1.0, sure / 3):.2f}", "-i", str(mp4), "-frames:v", "1",
               "-vf", "scale=360:640", "-q:v", "4", str(hedef)], "Kapak resmi", 120)


def kareler_al(ff: str, kaynak: Path, bas: float, bit: float, hedef: Path, adet: int = 4) -> list[Path]:
    hedef.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(adet):
        t = bas + (bit - bas) * (i + 0.5) / adet
        p = hedef / f"kare-{i + 1}.jpg"
        try:
            _calistir([ff, "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(kaynak), "-frames:v", "1",
                       "-vf", "scale=-2:720", "-q:v", "4", str(p)], "Kare alma", 120)
            out.append(p)
        except UretimHatasi:
            pass
    return out


# ============================================================ büyük model metni
SEMA = {"type": "object",
        "properties": {"baslik": {"type": "string"}, "aciklama": {"type": "string"},
                       "etiketler": {"type": "array", "items": {"type": "string"}},
                       "kanca": {"type": "string"}},
        "required": ["baslik", "aciklama", "etiketler", "kanca"]}


def _basilabilir(m: str) -> str:
    return re.sub(r"\s+", " ", "".join(
        c for c in m if not (ord(c) > 0xFFFF or unicodedata.category(c) in ("So", "Cs", "Co", "Cn", "Cc", "Cf"))
    )).strip()


def _metin_temizle(v: dict) -> dict:
    baslik = re.sub(r"\s+", " ", str(v.get("baslik") or "")).strip()[:UZUNLUK["baslik"]].strip()
    aciklama = str(v.get("aciklama") or "").strip()[:UZUNLUK["aciklama"]]
    kanca = _basilabilir(str(v.get("kanca") or ""))[:UZUNLUK["kanca"]].strip()
    etiket = []
    for e in v.get("etiketler") or []:
        e = "#" + str(e).strip().lstrip("#")
        if re.fullmatch(r"#[\wçğıöşüÇĞİÖŞÜ]{1,50}", e) and e not in etiket:
            etiket.append(e)
    return {"baslik": baslik, "aciklama": aciklama, "etiketler": etiket[:15], "kanca": kanca}


def ai_paketi(kanal: str, dokum: str, kareler: list, sure: float, cagir=None) -> dict:
    """Büyük model zinciri (Neon → Astra 6.3) ile metin; hata/kota durumunda boş metin ve Türkçe neden."""
    cagir = cagir or buyuk_model.cagir
    konusma = dokum.strip() or "(no speech: the clip has no audible speech; rely on the frames only)"
    if not dokum.strip():
        konusma += "\nNOTE: no speech was detected."
    prompt = (
        "You write the publishing text for one short vertical video (YouTube Shorts / Instagram Reels).\n"
        f"Channel: {KANAL_AD.get(kanal, kanal)}. Clip length: {sure:.0f} seconds.\n"
        "Write everything in natural Turkish (unless the transcript is clearly in another language, then match it).\n"
        "Describe ONLY what is really heard in the transcript and seen in the attached frames. Do not invent names, "
        "events, game titles, scores or claims that are not there. No clickbait lies.\n"
        "Fields: baslik = title, max 90 characters, no hashtags; aciklama = 1-3 short sentences; "
        "etiketler = 3-8 relevant hashtags (Turkish or common English gaming tags); "
        "kanca = a short on-screen hook for the first 3 seconds, max 6 words, no emoji.\n"
        "Return only JSON matching the schema.\n\nTranscript:\n" + konusma[:6000])
    try:
        r = cagir("kesit_metin", prompt, gorseller=list(kareler), sema=SEMA, tercih="neon", yedek_izin=True,
                  oncelik="komixi", timeout=300)
    except buyuk_model.BuyukModelEngelli as e:
        saat = getattr(e, "en_erken_sifirlama", None)
        neden = ("Büyük modellerin kotası şu an dolu"
                 + (f"; en erken {saat} civarı yeniden denenecek" if saat else "")
                 + ". Metinleri elle yazabilirsin.")
        return {"metin": None, "ai": {"durum": "bekliyor", "neden": neden, "sifirlama": saat,
                                      "model": None, "saglayici": None}}
    except Exception as e:  # noqa: BLE001 - hata panele neden olarak gider
        return {"metin": None, "ai": {"durum": "hata", "neden": f"Yapay zekâ metni üretilemedi: {str(e)[:300]}"
                                      " Metinleri elle yazabilirsin.", "sifirlama": None,
                                      "model": None, "saglayici": None}}
    veri = r.get("veri") or {}
    if isinstance(veri, str):
        try:
            veri = json.loads(veri)
        except ValueError:
            veri = {}
    return {"metin": _metin_temizle(veri if isinstance(veri, dict) else {}),
            "ai": {"durum": "tamam", "neden": None, "sifirlama": None, "model": r.get("model"),
                   "saglayici": r.get("saglayici")}}


# ============================================================ iş
def _whisper(ses: Path, hedef: Path) -> dict:
    import klip_konusma
    return klip_konusma.dok_calistir(ses, "large-v3-turbo", "auto", hedef)


def _onbellekli_dokum(ff, ham: Path, kok: Path, ses_var: bool, dokum) -> list:
    yol = kok / "dokum.json"
    if yol.exists():
        return json.loads(yol.read_text(encoding="utf-8"))
    kelimeler = []
    if ses_var:
        wav = kok / "ses.wav"
        _calistir([ff, "-y", "-v", "error", "-i", str(ham), "-vn", "-ac", "1", "-ar", "16000", str(wav)],
                  "Ses çıkarma", 900)
        d = dokum(wav, kok / "dokum.ham.json")
        for s in d.get("segmentler") or []:
            for w in s.get("kelimeler") or []:
                if str(w.get("metin") or "").strip():
                    kelimeler.append({"bas": float(w["bas"]), "bit": float(w["bit"]), "metin": str(w["metin"]),
                                      "olasilik": w.get("olasilik")})
    yol.write_text(json.dumps(kelimeler, ensure_ascii=False), encoding="utf-8")
    return kelimeler


def _sha(yol: Path) -> str:
    h = hashlib.sha256()
    with open(yol, "rb") as f:
        for p in iter(lambda: f.read(1 << 20), b""):
            h.update(p)
    return h.hexdigest()


def isle(veri: dict, istemci, is_dizin: Path, *, cagir=None, dokum=None, ff: str | None = None,
         efekt_filtre=None) -> dict:
    """panel_ajan 'kesit_isle' işi. istemci: ham_indir(taslak, hedef, boyut), medya_koy(yol, uzanti) -> ad."""
    ff = ff or ffmpeg_yolu()
    dokum = dokum or _whisper
    taslak, mod = veri["taslak"], veri.get("mod") or "ilk"
    hb, ayar = veri["ham"], veri.get("ayar") or {}
    kok = Path(is_dizin) / hb["sha256"][:32]
    kok.mkdir(parents=True, exist_ok=True)
    ham = kok / ("ham." + hb.get("uzanti", "mp4"))
    if not ham.exists() or ham.stat().st_size != int(hb["boyut"]) or _sha(ham) != hb["sha256"]:
        gecici = kok / "ham.indiriliyor"
        istemci.ham_indir(taslak, gecici, int(hb["boyut"]))
        if _sha(gecici) != hb["sha256"]:
            gecici.unlink(missing_ok=True)
            raise UretimHatasi("İndirilen ham dosyanın özeti tutmuyor.")
        gecici.replace(ham)
    bilgi = ffprobe_bilgi(ham)
    kanal = (ayar.get("hedef") or {}).get("kanal") or "komixi"
    kelimeler = _onbellekli_dokum(ff, ham, kok, bool(bilgi["ses"]), dokum)

    vurgu_yol = kok / "vurgular.json"
    if vurgu_yol.exists():
        oto_vurgu = json.loads(vurgu_yol.read_text(encoding="utf-8"))
    else:
        oto_vurgu = vurgular_bul(ses_ornekleri(ff, ham), 16000) if bilgi["ses"] else []
        vurgu_yol.write_text(json.dumps(oto_vurgu), encoding="utf-8")

    secim = ayar.get("secim") or {}
    if mod == "ilk" and secim.get("otomatik", True):
        bas, bit = pencere_sec(bilgi["sure"], kelimeler)
    else:
        bas, bit = float(secim.get("bas", 0)), float(secim.get("bit", min(bilgi["sure"], EN_COK)))
    bit = min(bit, bilgi["sure"])
    vurgular = oto_vurgu if (mod == "ilk" or not ayar.get("vurgular")) else [float(v) for v in ayar["vurgular"]]
    altyazi = ayar.get("altyazi") if ayar.get("altyazi") is not None else altyazi_satirlari(kelimeler)

    paket = {"surum_bicim": 1, "taslak": taslak, "mod": mod, "surum_no": veri.get("surum_no"),
             "secim": {"bas": round(bas, 3), "bit": round(bit, 3), "otomatik": mod == "ilk"},
             "altyazi": altyazi, "vurgular": [float(v) for v in vurgular], "metin": None,
             "ai": None, "surum": None, "stil": ayar.get("stil") or "", "efekt": ayar.get("efekt") or "",
             "yerlesim": ayar.get("yerlesim") or ""}

    if mod in ("ilk", "metin") and not ayar.get("metin"):
        dokum_metin = " ".join(str(w["metin"]).strip() for w in kelimeler if bas <= w["bas"] < bit)
        kareler = kareler_al(ff, ham, bas, bit, kok / "kareler")
        a = ai_paketi(kanal, dokum_metin, kareler, bit - bas, cagir=cagir)
        paket["metin"], paket["ai"] = a["metin"], a["ai"]

    if mod != "metin":
        metin = ayar.get("metin") or paket["metin"] or {}
        olaylar = altyazi_olaylari_kur(altyazi, kelimeler, bas, bit)
        cikti = kok / f"surum-{veri.get('surum_no') or 1}.mp4"
        b = cikti_uret(ham, cikti, bilgi=bilgi, bas=bas, bit=bit, yerlesim=ayar.get("yerlesim") or "bulanik",
                       efekt=ayar.get("efekt") or "nabiz", vurgular=vurgular, olaylar=olaylar,
                       kanca=metin.get("kanca") or "", stil=ayar.get("stil") or None,
                       calisma=kok / "calisma", kanal=kanal, ff=ff, efekt_filtre=efekt_filtre)
        if (b["genislik"], b["yukseklik"]) != (G, Y):
            raise UretimHatasi(f"Çıktı boyutu yanlış: {b['genislik']}x{b['yukseklik']}")
        poster = kok / "kapak.jpg"
        poster_uret(ff, cikti, poster, b["sure"])
        paket["surum"] = {"mp4": istemci.medya_koy(cikti, "mp4"), "poster": istemci.medya_koy(poster, "jpg"),
                          "sure": b["sure"], "genislik": b["genislik"], "yukseklik": b["yukseklik"]}

    p = kok / "paket.json"
    p.write_text(json.dumps(paket, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return {"taslak": taslak, "paket": istemci.medya_koy(p, "json")}
