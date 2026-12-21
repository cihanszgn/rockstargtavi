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
from panel import font_kurallari, stil_kurallari  # noqa: E402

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


# ============================================================ kanca kartı
# Açılış kancası PIL ile PNG kart olarak çizilir, ffmpeg yalnız bindirir (ölçülen = görünen).
# Eski yol (drawtext + textfile) kanca.txt'yi Windows'ta metin kipinde CRLF yazıyordu; ffmpeg drawtext '\r'yi
# de satır sonu sayıp iki satır arasına boş satır koyuyordu (dev boşluk, uzun kutu). Ayrıca satırlar sola
# yaslıydı, bölüm açgözlüydü (son satırda öksüz kelime) ve kart sabit y=%14'te görüntünün üstüne biniyordu.
KART = {
    "ust_sinir": 150,              # Shorts üst çubuğu (yayin_klip DUZEN['aciklama']['ust_sinir'] ile aynı)
    "alt_sinir": Y - 955 - 150,    # altyazı bloğunun (alt pay 955, en çok 2 satır) üstünde kalır
    "yan_pay": 60,                 # kutu en çok 960 px
    "goruntu_boslugu": 24,         # bulanık bantta kartla görüntünün üst kenarı arası
    "tam_ekran_boyut": 64,
    "boyut_en_cok": 84, "boyut_en_az": 40, "bant_en_az": 52,
    "satir_bosluk": 0.16,          # iki satırın mürekkebi arası (yazı boyunun oranı)
    "pad_y": 0.26, "pad_x": 0.42, "yaricap": 0.22,
    "satir_cezasi": 0.92,          # fazladan her satır, boyutu bu oranla az değerli kılar
    "golge_pay": 16,
}
BULANIK_ESIK, KESKIN_ESIK = 1.0, 2.0   # 270x480 gri karede satır başına ortalama |yatay 2. fark|
# (bulanık alanda düz renk geçişi de ~0'dır; ölçülen: bant ≤0,75, görüntü ≥3,2)


def _bulanik_bant_olc(ff: str, kaynak: Path, bas: float, sure: float) -> int | None:
    """9:16 kaynakta (önceden işlenmiş klip) üstteki bulanık bandın bittiği y (1080x1920 ölçeğinde).
    Kancanın göründüğü saniyelerden 4 kare; üst kenar keskinse ya da bant yoksa None."""
    import numpy as np
    r = subprocess.run([ff, "-v", "error", "-ss", f"{max(0.0, bas):.3f}", "-t", f"{max(0.2, sure):.3f}",
                        "-i", str(kaynak), "-vf", "fps=1.2,scale=270:480,format=gray", "-frames:v", "4",
                        "-f", "rawvideo", "-"], capture_output=True, timeout=300)
    n = len(r.stdout) // (270 * 480)
    if r.returncode or n == 0:
        return None
    a = np.frombuffer(r.stdout[:n * 270 * 480], np.uint8).reshape(n, 480, 270).astype(np.float32)
    m = np.median(np.abs(a[:, :, 2:] - 2 * a[:, :, 1:-1] + a[:, :, :-2]).mean(axis=2), axis=0)
    if m[:8].max() > BULANIK_ESIK:
        return None
    for yy in range(8, 240):
        if (m[yy:yy + 6] > KESKIN_ESIK).all():
            return yy * 4 if m[:yy - 2].max() <= BULANIK_ESIK else None
    return None


def ust_bant(bilgi: dict, yerlesim: str, *, ff: str | None = None, kaynak: Path | None = None,
             bas: float = 0.0, sure: float = KANCA_SN) -> int | None:
    """Çıktıda görüntünün üst kenarı (üstü bulanık alan); bulanık alan yoksa None."""
    g, y = int(bilgi["genislik"]), int(bilgi["yukseklik"])
    if y > g:
        if abs(g / y - 9 / 16) < 0.01:
            return _bulanik_bant_olc(ff or ffmpeg_yolu(), kaynak, bas, sure) if kaynak else None
        if g / y <= 9 / 16:
            return None                                   # boydan sığar, üst/alt bant yok
        return (Y - round(G * y / g)) // 2
    if yerlesim == "kirp":
        return None
    h = int(round(G * y / g / 2) * 2)                     # scale=1080:-2
    return (Y - h) // 2


_UNLU = set("aeıioöuüAEIİOÖUÜâîûÂÎÛ")


def _heceler(soz: str) -> list[str]:
    """Türkçe hece sınırı (yaklaşık): ünsüz+ünlüden önce ve iki ünlü arasında böl. Har-fi böl-mez, me-tin aynen kalır."""
    kes = [0]
    for i in range(1, len(soz)):
        if not any(c in _UNLU for c in soz[kes[-1]:i]):
            continue
        sonraki_unlu = i + 1 < len(soz) and soz[i + 1] in _UNLU
        if (soz[i].isalpha() and soz[i] not in _UNLU and sonraki_unlu) or \
                (soz[i] in _UNLU and soz[i - 1] in _UNLU):
            kes.append(i)
    return [soz[a:b] for a, b in zip(kes, kes[1:] + [len(soz)])]


def _parcalar(metin: str, f, azami: float, kir: bool) -> list[tuple[str, bool]]:
    """Sözcükler (metin, öncesinde boşluk var mı). kir=True ise satıra sığmayan sözcük hece sınırlarından
    parçalanır (dengeli bölücü satır sonunu bu sınırlardan seçer); tek hece bile sığmazsa harf harf.
    Tire eklenmez: metin aynen kalır."""
    out = []
    for soz in metin.split():
        if not kir or f.getlength(soz) <= azami:
            out.append((soz, True))
            continue
        ilk = True
        for hece in _heceler(soz):
            cur = ""
            for ch in hece:
                if cur and f.getlength(cur + ch) > azami:
                    out.append((cur, ilk))
                    cur, ilk = ch, False
                else:
                    cur += ch
            out.append((cur, ilk))
            ilk = False
    return out


def _satir(parca) -> str:
    return "".join((" " if i and b else "") + m for i, (m, b) in enumerate(parca))


def _dengeli(parca, f, azami: float, n: int):
    """Parçaları sırayla n satıra böler: en geniş satırı en dar, sonra en eşit olan. Sığmazsa None.
    Adaylar parça genişliklerinin toplamıyla (hızlı, harf aralığı hariç) sıralanır; sıradaki aday
    gerçek ölçümle doğrulanır, sığan ilk aday seçilir."""
    from itertools import combinations
    if n > len(parca):
        return None
    pg = [f.getlength(m) for m, _ in parca]
    bosluk = f.getlength(" ")
    on = [0.0]
    for k, (m, b) in enumerate(parca):
        on.append(on[-1] + pg[k] + (bosluk if k and b else 0.0))

    def yaklasik(i, j):
        return on[j] - on[i] - (bosluk if i and parca[i][1] else 0.0)

    adaylar = []
    for kes in combinations(range(1, len(parca)), n - 1):
        s = (0, *kes, len(parca))
        g = [yaklasik(a, b) for a, b in zip(s, s[1:])]
        if max(g) <= azami * 1.03:
            adaylar.append(((round(max(g)), max(g) - min(g)), s))
    adaylar.sort()
    for _, s in adaylar:
        sat = [_satir(parca[a:b]) for a, b in zip(s, s[1:])]
        g = [f.getlength(x) for x in sat]
        if max(g) <= azami:
            return sat
    return None


def _olcu(satirlar, f, boy, kontur):
    """Satır mürekkep kutuları (taban çizgisine göre) ve ardışık taban çizgileri: mürekkepler arası eşit boşluk."""
    kutu = [f.getbbox(s, anchor="ls", stroke_width=kontur) for s in satirlar]
    bosluk = round(KART["satir_bosluk"] * boy)
    taban = [0]
    for a, b in zip(kutu, kutu[1:]):
        taban.append(taban[-1] + a[3] - b[1] + bosluk)
    pad_y = round(KART["pad_y"] * boy)
    ust, alt = taban[0] + kutu[0][1] - pad_y, taban[-1] + kutu[-1][3] + pad_y
    return kutu, taban, ust, alt


def _duzen(metin: str, font_yol: str, kontur: int, yukseklik: int, *, en_buyuk=None):
    """(boyut, satırlar) adayları içinden yüksekliğe sığan en iyisi; satır cezası boyuta işlenir."""
    from PIL import ImageFont
    azami_kutu = G - 2 * KART["yan_pay"]
    for kir in (False, True):
        en = None
        for boy in range(en_buyuk or KART["boyut_en_cok"], KART["boyut_en_az"] - 1, -2):
            f = ImageFont.truetype(font_yol, boy)
            azami = azami_kutu - 2 * round(KART["pad_x"] * boy) - 2 * kontur
            parca = _parcalar(metin, f, azami, kir)
            for n in (1, 2, 3):
                sat = _dengeli(parca, f, azami, n)
                if not sat:
                    continue
                _, _, ust, alt = _olcu(sat, f, boy, kontur)
                puan = boy * KART["satir_cezasi"] ** (n - 1)
                if alt - ust <= yukseklik and (en is None or puan > en[0]):
                    en = (puan, boy, sat)
        if en:
            return en[1], en[2]
    return None


def kanca_karti(kanca: str, stil: dict, ust_bant: int | None) -> dict | None:
    """Kanca kartını çizer. ust_bant: çıktıda görüntünün üst kenarı (üstü bulanık alan) ya da None.
    Dönen: resim (RGBA, kart + gölge payı), x/y (resmin sol üstü), kutu (mutlak), murekkep (satır üst/alt),
    satirlar, genislikler, boyut, bantta."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    kanca = re.sub(r"\s+", " ", str(kanca or "")).strip()
    if not kanca:
        return None
    ac = stil["aciklama"]
    font_yol = klip_stil.yazi_tipi_yolu(ac["yazi_tipi"])
    kutulu = ac.get("kutu") == "dolu"
    kontur = 0 if kutulu else max(3, int(ac.get("kontur") or 4))
    golge = int(ac.get("golge") or 0)
    # Taslağa özel yazı seçimi (stil_kurallari.yazi_uygula) kartın en büyük boyutunu ve altyazının yerini verir;
    # seçim yoksa bu iki değer eskisiyle aynıdır (çıktı bayt bayt aynı).
    tavan = ac.get("boyut_en_cok")
    alt_sinir = KART["alt_sinir"]
    ay = stil.get("altyazi") or {}
    if "alt_pay" in ay:      # altyazı (en çok 2 satır, satır ~1,3 x boyut) kartın altında kalsın
        alt_sinir = min(alt_sinir, Y - int(ay["alt_pay"]) - round(2.6 * int(ay.get("boyut") or 56)))
    secim, bantta = None, False
    if ust_bant is not None:
        ust_s, alt_s = KART["ust_sinir"], min(int(ust_bant) - KART["goruntu_boslugu"], alt_sinir)
        d = _duzen(kanca, font_yol, kontur, alt_s - ust_s, en_buyuk=tavan) if alt_s > ust_s else None
        if d and d[0] >= KART["bant_en_az"]:
            secim, bantta = d, True
    if not secim:
        ust_s, alt_s = KART["ust_sinir"], alt_sinir
        secim = _duzen(kanca, font_yol, kontur, alt_s - ust_s, en_buyuk=tavan or KART["tam_ekran_boyut"])
    if not secim:
        raise UretimHatasi("Kanca yazısı karta sığmıyor.")
    boy, satirlar = secim
    f = ImageFont.truetype(font_yol, boy)
    kutu, taban, ust, alt = _olcu(satirlar, f, boy, kontur)
    h = alt - ust
    pad_x = round(KART["pad_x"] * boy)
    genis = [b[2] - b[0] for b in kutu]
    w = max(genis) + 2 * pad_x
    ky = ust_s + (alt_s - ust_s - h) // 2 if bantta else ust_s
    kx = (G - w) // 2
    p = KART["golge_pay"]
    k = 2                                                      # 2x çizip küçült: yumuşak kenar
    W, H = w + 2 * p, h + 2 * p
    gl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ust_k = Image.new("RGBA", (W * k, H * k), (0, 0, 0, 0))
    dg, du = ImageDraw.Draw(gl), ImageDraw.Draw(ust_k)
    R = klip_stil.renk
    if kutulu:
        r = round(KART["yaricap"] * boy)
        if ac.get("kutu_golge"):
            dg.rounded_rectangle((p, p + 8, p + w, p + h + 8), radius=r, fill=(0, 0, 0, 150))
        ek = {"outline": R(ac["cerceve_renk"], 255), "width": 3 * k} if ac.get("cerceve_renk") else {}
        du.rounded_rectangle((p * k, p * k, (p + w) * k - 1, (p + h) * k - 1), radius=r * k,
                             fill=R(ac.get("kutu_renk", "#000000"), int(ac.get("kutu_opaklik", 200))), **ek)
    f2 = ImageFont.truetype(font_yol, boy * k)
    yazi = R(ac.get("yazi_renk", "#FFFFFF"), 255)
    murekkep = []
    for s, b, t in zip(satirlar, kutu, taban):
        x = p + (w - (b[2] - b[0])) / 2 - b[0]                 # mürekkebe göre tam orta
        yb = p - ust + t
        if golge:
            dg.text((x, yb + golge), s, font=f, fill=(0, 0, 0, 200), anchor="ls",
                    stroke_width=kontur, stroke_fill=(0, 0, 0, 200))
        du.text((x * k, yb * k), s, font=f2, fill=yazi, anchor="ls", stroke_width=kontur * k,
                stroke_fill=(16, 16, 16, 255) if kontur else None)
        murekkep.append((ky + yb - p + b[1], ky + yb - p + b[3]))
    resim = Image.alpha_composite(gl.filter(ImageFilter.GaussianBlur(6)), ust_k.resize((W, H), Image.LANCZOS))
    return {"resim": resim, "x": kx - p, "y": ky - p, "kutu": (kx, ky, kx + w, ky + h), "murekkep": murekkep,
            "satirlar": satirlar, "genislikler": genis, "boyut": boy, "bantta": bantta, "golge_pay": p}


# ============================================================ çıktı
def _stil(stil, kanal="komixi"):
    if isinstance(stil, dict):
        return stil
    try:
        return klip_stil.stil_bul(stil or None, kanal=kanal)
    except Exception:
        return klip_stil.stil_bul(None, kanal="komixi")


def _kart_alani(kart_alt: int, sure: float) -> str:
    """Kanca boyunca tüm kareyi kartın altına sığdır, sonra yumuşakça büyüt.
    Altyazılar bu işlemden sonra çizilir. Geçiş bitince özgün kareyi geçir."""
    pay = kart_alt + KART["goruntu_boslugu"]
    pay += pay % 2
    gecis = 0.35
    # Kosinüs eğrisinin iki ucunda hız sıfır. YUV420 için çift piksele yuvarla.
    # Kısa kesitte geçişi yarıda bırakma, son kareye kadar aynı kadrajı tut.
    son = KANCA_SN + gecis
    oran = f"clip((t-{KANCA_SN})/{gecis},0,1)"
    if sure < son + 1 / FPS:
        son, oran = sure, "0"
    h = f"{Y}-2*round({pay}*(1+cos(PI*{oran}))/4)"
    return (f"split[asil][giris];[giris]trim=end={son},split[fon][res];"
            f"[fon]scale=108:192,boxblur=6:2,eq=brightness=-0.12,scale={G}:{Y}[zemin];"
            f"[res]scale=-2:'{h}':eval=frame,setsar=1[kucuk];"
            "[zemin][kucuk]overlay=(W-w)/2:H-h:shortest=1[acilis];"
            "[asil][acilis]overlay=eof_action=pass")


def yazi_stili(stil, ham_yazi, kanal: str = "komixi") -> tuple[dict, dict]:
    """Taslağın yazı görünümü seçimini (panelden) doğrular ve stile uygular -> (stil sözlüğü, uygulanan seçim).
    Kural paneldekiyle aynıdır (stil_kurallari.yazi_coz); ek olarak yazı tipi bu bilgisayarda bulunmalı ve
    Türkçe harfleri çizmeli. Uymazsa Türkçe UretimHatasi: video üretilmez, panel nedeni gösterir."""
    belge = klip_stil.yukle()
    yazi, h = stil_kurallari.yazi_coz(ham_yazi, [t["kimlik"] for t in belge["yazi_tipleri"]])
    if h:
        raise UretimHatasi(h[0])
    for grup in yazi.values():
        kimlik = grup.get("yazi_tipi")
        if not kimlik:
            continue
        try:
            eksik = font_kurallari.turkce_eksik(klip_stil.yazi_tipi_yolu(kimlik, belge))
        except Exception as e:  # noqa: BLE001
            raise UretimHatasi(f"Seçilen yazı tipi bu bilgisayarda açılamadı ({kimlik}); başka yazı tipi seç.") from e
        if eksik:
            raise UretimHatasi(f"Seçilen yazı tipinde Türkçe harf eksik ({kimlik}: {eksik}); başka yazı tipi seç.")
    return stil_kurallari.yazi_uygula(_stil(stil, kanal), yazi), yazi


def _ses_olc(ff, girdi, filtre=""):
    """EBU R128: aynı stereo kesitte ve AAC çözüldükten sonra I ve gerçek tepe."""
    r = _calistir([ff, "-hide_banner", "-nostats", "-nostdin", *girdi, "-map", "0:a:0", "-af",
                   filtre + "ebur128=peak=true:framelog=verbose", "-f", "null", "-"], "Ses ölçümü", 300)
    ozet = r.stderr.decode("utf-8", "replace").rsplit("Summary:", 1)[-1]

    def oku(alan):
        m = re.search(alan + r":\s*(-?\d+(?:\.\d+)?|-?inf|nan)\s", ozet)
        if not m:
            raise UretimHatasi("Ses ölçümü okunamadı.")
        return float(m[1])

    return _olcum_degerleri(oku("I"), oku("Peak"))


def _olcum_degerleri(i, tp):
    # Dijital sessizlikte tepe -inf, kapı altındaki seslerde loudnorm I=-inf döndürür.
    if i == -math.inf and tp < -60:
        i = None
    elif not math.isfinite(i):
        raise UretimHatasi("Ses ölçümü geçersiz.")
    if tp == -math.inf and (i is None or i < -60):
        tp = None
    elif not math.isfinite(tp):
        raise UretimHatasi("Ses ölçümü geçersiz.")
    return i, tp


def _yedek_olc(ff, girdi, filtre=""):
    """loudnorm'un yalnız giriş istatistiklerini oku. Filtre çıkışı kullanılmaz."""
    r = _calistir([ff, "-hide_banner", "-nostats", "-nostdin", *girdi, "-map", "0:a:0", "-af",
                   filtre + "loudnorm=print_format=json", "-f", "null", "-"], "Ses ölçümü", 300)
    log = r.stderr.decode("utf-8", "replace")
    try:
        veri = json.loads(log[log.rindex("{"):log.rindex("}") + 1])
        i, tp = float(veri["input_i"]), float(veri["input_tp"])
    except (ValueError, TypeError, KeyError):
        raise UretimHatasi("Yedek ses ölçümü okunamadı.") from None
    return _olcum_degerleri(i, tp)


def _ses_filtresi(kazanc, tavan):
    # Sabit kazanç ve gecikmesi telafi edilen tepe sınırlayıcı. Otomatik kazanç kapalı.
    return (f"volume={kazanc:.3f}dB,aresample=192000,"
            f"alimiter=limit={10 ** (tavan / 20):.6f}:level=false:latency=true,aresample=48000")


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
    bant = ust_bant(bilgi, yerlesim, ff=ff, kaynak=Path(kaynak), bas=bas, sure=min(KANCA_SN, dur))
    if bant is not None:  # nabız/tepki yakınlaşması kartın göründüğü sürede görüntüyü yukarı iter
        bant = kesit_efekt.ust_kenar(efekt or "sade", bant, Y, min(KANCA_SN, dur), rel)
    kart = kanca_karti(kanca, stil, bant)
    if kart and not kart["bantta"]:
        zincir.append(_kart_alani(kart["kutu"][3], dur))
    if olaylar:
        alt_pay = int(stil["altyazi"].get("alt_pay") or stil_kurallari.YAZI_ALT_PAY)
        (calisma / "altyazi.ass").write_text(klip_kurgu.ass_yaz(olaylar, alt_pay, altyazi=stil["altyazi"]),
                                             encoding="utf-8")
        zincir.append(klip_kurgu.ass_filtresi("altyazi.ass", stil["altyazi"], calisma))
    if kart:
        kart["resim"].save(calisma / "kanca.png")
        grafik = ("[0:v]" + ",".join(zincir) + "[vk];movie=kanca.png,format=rgba[kk];"
                  f"[vk][kk]overlay=x={kart['x']}:y={kart['y']}:enable='lt(t,{KANCA_SN})',format=yuv420p[v]")
    else:
        grafik = "[0:v]" + ",".join(zincir + ["format=yuv420p"]) + "[v]"
    girdi = ["-ss", f"{ss:.3f}", "-i", str(Path(kaynak).resolve())]
    girdi_i = girdi_tp = None
    kazanc, tavan = 0.0, -2.0
    if bilgi.get("ses"):
        kes = f"atrim=start={a}:end={b},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
        try:
            girdi_i, girdi_tp = _ses_olc(ff, girdi, kes)
        except UretimHatasi:
            if dur >= 3:
                raise
            try:
                girdi_i, girdi_tp = _yedek_olc(ff, girdi, kes)
            except UretimHatasi:
                # Ölçülemeyen kısa kesitte önce yalnız tepeyi sınırla, kazancı AAC'den hesapla.
                tavan = -3.0
        if girdi_i is not None and girdi_i >= -60:
            kazanc = -14 - girdi_i
        grafik += f";[0:a]{kes}{_ses_filtresi(kazanc, tavan)}[a]"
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
    # AAC tepeyi yükseltebilir. Düzeltmede görüntü kopyalanır, ses yine ham kesitten gelir.
    for deneme in range(3):
        aac = ["-i", str(gecici)]
        try:
            cikti_i, cikti_tp = _ses_olc(ff, aac)
        except UretimHatasi:
            try:
                cikti_i, cikti_tp = _yedek_olc(ff, aac)
            except UretimHatasi:
                raise UretimHatasi("Ses düzeyi doğrulanamadı; video hazırlanmadı. Tekrar üretmeyi deneyin; "
                                   "sürerse ses ölçüm araçlarını kontrol edin.") from None
        # Sessizlik istisnasını yalnız çözülen son AAC belirler; giriş etiketi güvence değildir.
        if (cikti_i is None or cikti_i <= -60) and (cikti_tp is None or cikti_tp <= -60):
            break
        if cikti_i is None or cikti_tp is None:
            raise UretimHatasi("Çıktının ses düzeyi ölçülemedi.")
        # EBU özeti onda bir basamağa yuvarlanır. Sınırda 0,1 pay bırak.
        if -14.9 <= cikti_i <= -13.1 and cikti_tp <= -1.1:
            break
        if deneme == 2:
            raise UretimHatasi(f"Ses düzeyi hedef dışında kaldı ({cikti_i} LUFS, {cikti_tp} dBTP); "
                               "video hazırlanmadı. Tekrar üretmeyi deneyin; sürerse kaynak sesi kontrol edin.")
        kazanc += -14 - cikti_i
        if cikti_tp > -1.1:
            tavan -= cikti_tp + 1.8
        yeni = calisma / f"ses-{deneme}.mp4"
        _calistir([ff, "-y", "-v", "error", *girdi, "-i", str(gecici), "-map", "1:v:0", "-c:v", "copy",
                   "-map", "0:a:0", "-af", kes + _ses_filtresi(kazanc, tavan), "-t", f"{dur:.3f}",
                   "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(yeni)], "Ses düzeltme", 300)
        yeni.replace(gecici)
    Path(cikti).parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(gecici), str(cikti))
    return {**ffprobe_bilgi(Path(cikti)), "ses_olcumu": {
        "dogrulandi": True, "uyari": None,
        "girdi_lufs": girdi_i, "girdi_dbtp": girdi_tp, "cikti_lufs": cikti_i, "cikti_dbtp": cikti_tp}}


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
        "additionalProperties": False,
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
    stil, yazi = ayar.get("stil") or None, {}
    if ayar.get("yazi"):        # taslağa özel yazı görünümü; yoksa eski yol (stil kimliği) aynen kalır
        stil, yazi = yazi_stili(stil, ayar["yazi"], kanal)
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
             "yerlesim": ayar.get("yerlesim") or "", "yazi": yazi}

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
                       kanca=metin.get("kanca") or "", stil=stil,
                       calisma=kok / "calisma", kanal=kanal, ff=ff, efekt_filtre=efekt_filtre)
        if (b["genislik"], b["yukseklik"]) != (G, Y):
            raise UretimHatasi(f"Çıktı boyutu yanlış: {b['genislik']}x{b['yukseklik']}")
        if "ses_olcumu" in b:
            paket["ses_olcumu"] = b["ses_olcumu"]
        poster = kok / "kapak.jpg"
        poster_uret(ff, cikti, poster, b["sure"])
        paket["surum"] = {"mp4": istemci.medya_koy(cikti, "mp4"), "poster": istemci.medya_koy(poster, "jpg"),
                          "sure": b["sure"], "genislik": b["genislik"], "yukseklik": b["yukseklik"]}

    p = kok / "paket.json"
    p.write_text(json.dumps(paket, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return {"taslak": taslak, "paket": istemci.medya_koy(p, "json")}
