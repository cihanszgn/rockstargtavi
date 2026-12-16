"""Faz D: Cio'nun telefondan ya da bilgisayardan yüklediği kendi kesiminden Shorts/Reels taslağı.

Akış: parça parça yükleme (5 MB, her parça SHA-256, bağlantı koparsa aynı dosya seçilince kaldığı yerden) → birleştirme,
gerçek SHA-256 + ffprobe (zaman aşımı ve bellek sınırıyla) → taslak + bilgisayar işi `kesit_isle` (döküm, 15-59 sn
bölüm seçimi, büyük model metin paketi, 9:16 çıktı) → sonuç taslağa işlenir → Cio düzenler, yeniden işletir, sürüm
geri alır → yalnız Cio'nun Paylaş onayıyla yayın komutu yazılır (paylaşım akışı ayrı modülde, Faz C anlamıyla).

Güvenlik: her rota giriş ister; yazma istekleri CSRF ister (ikili parça yüklemesinde başlıkta). Diskte kullanıcının
verdiği ad hiç kullanılmaz (yalnız UUID/özet adları). Sunucu diski 5 GB tabanın altına inmez. Ham yükleme ASLA
otomatik silinmez; yarım kalan yüklemelerin parçaları 24 saat sonra `cop/` altına TAŞINIR."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import Route

PARCA = 5 * 1024 * 1024
AZAMI_BAYT = int(float(os.environ.get("KESIT_AZAMI_MB") or 2048) * 1024 * 1024)
DISK_TABAN = int(float(os.environ.get("KESIT_DISK_TABAN") or 5.0e9))
AZAMI_MEDYA = 400 * 1024 * 1024
AZAMI_SURE = 3 * 3600
KESIT_EN_AZ, KESIT_EN_COK = 15.0, 59.0
FFPROBE_SN = 30
YARIM_YAS_SN = 24 * 3600
KANALLAR = {"ctrl-agame": ("youtube", "instagram"), "komixi": ("youtube",)}
KANAL_AD = {"ctrl-agame": "ctrl-agame", "komixi": "Komixi"}
PLATFORM_AD = {"youtube": "YouTube Shorts", "instagram": "Instagram Reels"}
YERLESIM = {"kirp": "Kırp (ekranı doldur)", "bulanik": "Bulanık arka plan (görüntünün tamamı)"}
KIMLIK = re.compile(r"^[0-9a-f]{32}$")
OZET = re.compile(r"^[0-9a-f]{64}$")
MEDYA_AD = re.compile(r"^[0-9a-f]{64}\.(mp4|jpg|png|json)$")
ICERIK = {"mp4": "video/mp4", "jpg": "image/jpeg", "png": "image/png", "json": "application/json"}
DURUM_AD = {"isleniyor": ("Bilgisayarda hazırlanıyor", "uyari"), "duzenle": ("Düzenlemeye hazır", "iyi"),
            "hata": ("Hazırlanamadı", "kotu")}
UZUNLUK = {"baslik": 100, "aciklama": 4000, "kanca": 60, "altyazi": 90}
ETIKET_EN_COK = 15


class KesitHatasi(Exception):
    def __init__(self, mesaj: str, durum: int = 400):
        super().__init__(mesaj)
        self.mesaj, self.durum = mesaj, durum


def _simdi() -> float:
    return time.time()


def _iso(t: float | None = None) -> str:
    return datetime.fromtimestamp(t or _simdi(), timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _yaz(yol: Path, veri) -> None:
    gecici = yol.with_name(yol.name + f".{secrets.token_hex(4)}.tmp")
    gecici.write_text(json.dumps(veri, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(gecici, yol)


def _oku(yol: Path, varsayilan):
    try:
        v = json.loads(yol.read_text(encoding="utf-8"))
        return v if isinstance(v, type(varsayilan)) else varsayilan
    except (OSError, ValueError):
        return varsayilan


def parmak_izi(ozetler: list[bytes]) -> str:
    """Parça özetlerinin (ham 32 bayt) art arda SHA-256'sı: tarayıcı dosyayı belleğe almadan hesaplar."""
    return hashlib.sha256(b"".join(ozetler)).hexdigest()


# ======================================================================= ffprobe
def _sinir():  # pragma: no cover - yalnız Linux sunucuda
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    resource.setrlimit(resource.RLIMIT_CPU, (FFPROBE_SN, FFPROBE_SN))


def _kesir(s) -> float:
    try:
        a, _, b = str(s).partition("/")
        return float(a) / float(b or 1) if float(b or 1) else 0.0
    except (TypeError, ValueError):
        return 0.0


def ffprobe_oku(yol: Path) -> dict:
    """Videoyu güvenli okur (zaman aşımı + Linux'ta bellek/CPU sınırı). Okunamazsa Türkçe KesitHatasi."""
    komut = [shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json",
             str(yol)]
    try:
        r = subprocess.run(komut, capture_output=True, timeout=FFPROBE_SN,
                           preexec_fn=_sinir if sys.platform.startswith("linux") else None)
    except subprocess.TimeoutExpired:
        raise KesitHatasi("Video zamanında okunamadı (dosya bozuk ya da alışılmadık biçimde).") from None
    except OSError:
        raise KesitHatasi("Sunucuda video okuyucu (ffprobe) bulunamadı; yönetici düzeltmeli.", 500) from None
    try:
        v = json.loads(r.stdout or b"{}")
    except ValueError:
        v = {}
    akislar = v.get("streams") or []
    goruntu = next((a for a in akislar if a.get("codec_type") == "video"
                    and not (a.get("disposition") or {}).get("attached_pic")), None)
    if r.returncode != 0 or goruntu is None:
        raise KesitHatasi("Video okunamadı: dosya bir video değil ya da bozuk.")
    g, y = int(goruntu.get("width") or 0), int(goruntu.get("height") or 0)
    donme = 0
    for sd in goruntu.get("side_data_list") or []:
        if "rotation" in sd:
            donme = int(float(sd["rotation"]))
    donme = donme or int(float((goruntu.get("tags") or {}).get("rotate") or 0))
    if abs(donme) % 180 == 90:
        g, y = y, g
    try:
        sure = float((v.get("format") or {}).get("duration") or goruntu.get("duration") or 0)
    except (TypeError, ValueError):
        sure = 0.0
    if g < 120 or y < 120 or sure <= 0:
        raise KesitHatasi("Video okunamadı: görüntü boyutu ya da süresi anlaşılmadı.")
    if sure > AZAMI_SURE:
        raise KesitHatasi("Video 3 saatten uzun; daha kısa bir kesim yükle.")
    bicim = str((v.get("format") or {}).get("format_name") or "")
    return {"sure": round(sure, 3), "genislik": g, "yukseklik": y,
            "fps": round(_kesir(goruntu.get("avg_frame_rate")) or _kesir(goruntu.get("r_frame_rate")) or 30.0, 3),
            "ses": any(a.get("codec_type") == "audio" for a in akislar),
            "bicim": "webm" if "webm" in bicim else "mkv" if "matroska" in bicim else "mp4"}


# ======================================================================= metin denetimi
def yakilan_metin_hatasi(metin: str, alan: str) -> str | None:
    """Videonun üstüne basılacak metin (kanca, altyazı): emoji/simge/denetim karakteri yazı tipinde yok."""
    for c in metin or "":
        k = unicodedata.category(c)
        if ord(c) > 0xFFFF or k in ("So", "Cs", "Co", "Cn") or (k in ("Cc", "Cf") and c != "\n"):
            return f"{alan}: emoji, simge ya da görünmeyen karakter videoya basılamaz; düz yazıyla yaz."
    return None


def etiket_coz(ham: str) -> tuple[list[str], str | None]:
    parcalar = [p for p in re.split(r"[\s,]+", ham or "") if p]
    if len(parcalar) > ETIKET_EN_COK:
        return [], f"En çok {ETIKET_EN_COK} etiket olabilir."
    cikti = []
    for p in parcalar:
        p = "#" + p.lstrip("#")
        if not re.fullmatch(r"#[\wçğıöşüÇĞİÖŞÜ]{1,50}", p):
            return [], f"Etiket geçersiz: {p[:30]} (yalnız harf, rakam ve alt çizgi)."
        if p.lower() not in (x.lower() for x in cikti):
            cikti.append(p)
    return cikti, None


# ======================================================================= depo
class Depo:
    """Yüklemeler, ham dosyalar, taslaklar ve taslak medyası (önizleme sürümleri). İş parçacığı güvenli."""

    def __init__(self, kok: Path):
        self.kok = kok
        for d in ("yukleme", "ham", "taslak", "medya", "cop"):
            (kok / d).mkdir(parents=True, exist_ok=True)
        self._k = threading.RLock()
        self.disk_bos = lambda: shutil.disk_usage(self.kok).free

    # ---------------------------------------------------------------- yardımcılar
    def _meta_yolu(self, kimlik: str) -> Path:
        if not KIMLIK.match(kimlik or ""):
            raise KesitHatasi("Yükleme bulunamadı.", 404)
        return self.kok / "yukleme" / kimlik / "meta.json"

    def _meta(self, kimlik: str) -> dict:
        m = _oku(self._meta_yolu(kimlik), {})
        if not m:
            raise KesitHatasi("Yükleme bulunamadı (süresi dolmuş olabilir); dosyayı yeniden seç.", 404)
        return m

    def _disk(self, eklenecek: int) -> None:
        if self.disk_bos() - eklenecek < DISK_TABAN:
            raise KesitHatasi("Sunucu diski dolmak üzere (5 GB boş alan korunur); yükleme şimdi yapılamaz.", 507)

    def _alinan(self, kimlik: str) -> list[int]:
        d = self.kok / "yukleme" / kimlik
        return sorted(int(p.stem) for p in d.glob("*.parca") if p.stem.isdigit())

    def ham_yolu(self, kimlik: str) -> Path:
        t = self.taslak(kimlik)
        if t is None:
            raise KesitHatasi("Taslak bulunamadı.", 404)
        return self.kok / "ham" / f"{kimlik}.{t['ham']['uzanti']}"

    def taslak(self, kimlik: str) -> dict | None:
        if not KIMLIK.match(kimlik or ""):
            return None
        return _oku(self.kok / "taslak" / f"{kimlik}.json", {}) or None

    def taslaklar(self) -> list[dict]:
        ts = [_oku(p, {}) for p in (self.kok / "taslak").glob("*.json")]
        return sorted((t for t in ts if t), key=lambda t: t.get("olusturma", ""), reverse=True)

    def kaydet(self, t: dict) -> None:
        t["guncelleme"] = _iso()
        _yaz(self.kok / "taslak" / f"{t['id']}.json", t)

    @staticmethod
    def rev(t: dict) -> str:
        return hashlib.sha256(json.dumps(t, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]

    def medya_yol(self, ad: str) -> Path | None:
        if not MEDYA_AD.match(ad or ""):
            return None
        y = self.kok / "medya" / ad
        return y if y.is_file() else None

    # ---------------------------------------------------------------- yükleme
    def baslat(self, ad: str, boyut, parmak: str, kanal: str, platformlar=None, kim: str = "") -> dict:
        try:
            boyut = int(boyut)
        except (TypeError, ValueError):
            boyut = 0
        if boyut <= 0:
            raise KesitHatasi("Dosya boş görünüyor; başka bir video seç.")
        if boyut > AZAMI_BAYT:
            raise KesitHatasi(f"Dosya çok büyük ({boyut / 2**20:.0f} MB); en çok {AZAMI_BAYT / 2**20:.0f} MB "
                              "yüklenebilir. Telefonda kısaltıp yeniden dene.", 413)
        if not OZET.match(str(parmak or "")):
            raise KesitHatasi("Dosyanın parmak izi geçersiz; sayfayı yenileyip yeniden seç.")
        if kanal not in KANALLAR:
            raise KesitHatasi("Kanal seçilmedi ya da geçersiz.")
        hedef = hedef_coz(kanal, platformlar)
        with self._k:
            for t in self.taslaklar():
                if t["ham"].get("parmak_izi") == parmak and t["ham"].get("boyut") == boyut:
                    return {"taslak": t["id"], "adres": f"/kesit/{t['id']}", "mesaj": "Bu video zaten yüklenmiş."}
            for m_yol in (self.kok / "yukleme").glob("*/meta.json"):
                m = _oku(m_yol, {})
                if m.get("parmak_izi") == parmak and m.get("boyut") == boyut and not m.get("taslak"):
                    m.update(kanal=kanal, platformlar=hedef["platformlar"])
                    _yaz(m_yol, m)
                    return self._yanit(m)
            self._disk(boyut)
            kimlik = uuid.uuid4().hex
            (self.kok / "yukleme" / kimlik).mkdir()
            m = {"id": kimlik, "boyut": boyut, "parmak_izi": parmak, "kanal": kanal,
                 "platformlar": hedef["platformlar"], "ad": re.sub(r"[\x00-\x1f]", "", str(ad or ""))[:120],
                 "kim": str(kim)[:80], "olusturma": _iso(), "parca_bayt": PARCA,
                 "parca_sayisi": -(-boyut // PARCA), "an": _simdi()}
            _yaz(self.kok / "yukleme" / kimlik / "meta.json", m)
            return self._yanit(m)

    def _yanit(self, m: dict) -> dict:
        alinan = self._alinan(m["id"])
        return {"id": m["id"], "parca_bayt": m["parca_bayt"], "parca_sayisi": m["parca_sayisi"], "alinan": alinan,
                "eksik": [i for i in range(m["parca_sayisi"]) if i not in alinan], "taslak": m.get("taslak")}

    def durum(self, kimlik: str) -> dict:
        return self._yanit(self._meta(kimlik))

    def parca_koy(self, kimlik: str, no, govde: bytes, ozet: str) -> dict:
        m = self._meta(kimlik)
        if m.get("taslak"):
            return self._yanit(m)
        try:
            no = int(no)
        except (TypeError, ValueError):
            no = -1
        if not 0 <= no < m["parca_sayisi"]:
            raise KesitHatasi("Parça numarası geçersiz.")
        beklenen = m["parca_bayt"] if no < m["parca_sayisi"] - 1 else m["boyut"] - m["parca_bayt"] * no
        if len(govde) != beklenen:
            raise KesitHatasi("Parça eksik geldi (bağlantı kopmuş olabilir); yeniden gönderilecek.")
        if hashlib.sha256(govde).hexdigest() != str(ozet or "").lower():
            raise KesitHatasi("Parça bozuk geldi (özet tutmuyor); yeniden gönderilecek.")
        self._disk(len(govde))
        d = self.kok / "yukleme" / kimlik
        gecici = d / f".{secrets.token_hex(4)}.tmp"
        gecici.write_bytes(govde)
        os.replace(gecici, d / f"{no}.parca")
        (d / f"{no}.ozet").write_text(ozet.lower(), encoding="ascii")
        m["an"] = _simdi()
        _yaz(self._meta_yolu(kimlik), m)
        return self._yanit(m)

    def tamamla(self, kimlik: str, kim: str = "", is_kur=None) -> dict:
        with self._k:
            m = self._meta(kimlik)
            if m.get("taslak"):
                return {"taslak": m["taslak"], "adres": f"/kesit/{m['taslak']}"}
            d = self.kok / "yukleme" / kimlik
            eksik = [i for i in range(m["parca_sayisi"]) if not (d / f"{i}.parca").is_file()]
            if eksik:
                raise KesitHatasi(f"Yükleme bitmedi: {len(eksik)} parça eksik; aynı dosyayı yeniden seçince "
                                  "kaldığı yerden sürer.", 409)
            ozetler = [bytes.fromhex((d / f"{i}.ozet").read_text(encoding="ascii").strip())
                       for i in range(m["parca_sayisi"])]
            if parmak_izi(ozetler) != m["parmak_izi"]:
                raise KesitHatasi("Gelen parçalar seçilen dosyayla tutmuyor (dosya yüklenirken değişmiş olabilir); "
                                  "videoyu yeniden seç.")
            self._disk(m["boyut"])
            gecici = self.kok / "ham" / f".{kimlik}.birlesiyor"
            h = hashlib.sha256()
            with open(gecici, "wb") as cik:
                for i in range(m["parca_sayisi"]):
                    with open(d / f"{i}.parca", "rb") as gir:
                        while blok := gir.read(1 << 20):
                            h.update(blok)
                            cik.write(blok)
            try:
                bilgi = ffprobe_oku(gecici)
            except KesitHatasi:
                hedef = self.kok / "cop" / f"{kimlik}.okunamadi"
                os.replace(gecici, hedef)          # silinmez; Cio isterse elle bakılır
                raise
            ham = self.kok / "ham" / f"{kimlik}.{bilgi['bicim']}"
            os.replace(gecici, ham)
            for p in list(d.glob("*.parca")) + list(d.glob("*.ozet")):
                p.unlink()                         # aynı baytlar artık ham dosyada
            t = yeni_taslak(kimlik, m, bilgi, h.hexdigest(), kim)
            self.kaydet(t)
            m["taslak"] = kimlik
            _yaz(self._meta_yolu(kimlik), m)
        if is_kur:
            is_kur(t, "ilk")
        return {"taslak": kimlik, "adres": f"/kesit/{kimlik}"}

    # ---------------------------------------------------------------- medya (ajan yükler)
    def medya_baslat(self, ad: str, boyut: int) -> Path:
        if not MEDYA_AD.match(ad or ""):
            raise KesitHatasi("dosya adı geçersiz")
        if boyut > AZAMI_MEDYA:
            raise KesitHatasi("dosya çok büyük", 413)
        self._disk(max(boyut, 0))
        return self.kok / "medya" / f".{secrets.token_hex(6)}.yukleniyor"

    def medya_bitir(self, ad: str, gecici: Path, ozet: str) -> tuple[int, str]:
        if ozet != ad.split(".")[0]:
            gecici.unlink(missing_ok=True)
            return 400, "özet tutmuyor (yarım ya da bozuk yükleme)"
        if self.medya_yol(ad):
            gecici.unlink(missing_ok=True)
            return 200, "zaten var"
        os.replace(gecici, self.kok / "medya" / ad)
        return 201, "kaydedildi"

    def paket_oku(self, ad: str) -> dict | None:
        y = self.medya_yol(ad) if str(ad).endswith(".json") else None
        return _oku(y, {}) or None if y else None

    # ---------------------------------------------------------------- bakım
    def temizle(self, yas_sn: float = YARIM_YAS_SN) -> int:
        """Bitmemiş ve `yas_sn`'den eski yüklemelerin parçalarını cop/ altına taşır. Ham dosyalara dokunmaz."""
        sinir, n = _simdi() - yas_sn, 0
        with self._k:
            for m_yol in (self.kok / "yukleme").glob("*/meta.json"):
                m = _oku(m_yol, {})
                if m.get("taslak") or float(m.get("an") or 0) > sinir:
                    continue
                hedef = self.kok / "cop" / ("yarim-" + m_yol.parent.name)
                os.replace(m_yol.parent, hedef)
                n += 1
        return n


def hedef_coz(kanal: str, platformlar) -> dict:
    izinli = KANALLAR.get(kanal, ())
    secilen = [p for p in (platformlar or []) if p in izinli] if isinstance(platformlar, (list, tuple)) else []
    if kanal == "komixi":
        secilen = ["youtube"]               # Komixi yalnız YouTube Shorts (Reels yok, gizli yükleme yok)
    return {"kanal": kanal, "platformlar": secilen or ["youtube"]}


def yeni_taslak(kimlik: str, m: dict, bilgi: dict, ozet: str, kim: str) -> dict:
    sure = float(bilgi["sure"])
    return {"id": kimlik, "surum": 1, "durum": "isleniyor", "kim": str(kim)[:80], "olusturma": _iso(),
            "ham": {"sha256": ozet, "parmak_izi": m["parmak_izi"], "boyut": m["boyut"], "ad": m.get("ad", ""),
                    "uzanti": bilgi["bicim"], **{k: bilgi[k] for k in ("sure", "genislik", "yukseklik", "fps", "ses")}},
            "hedef": hedef_coz(m["kanal"], m.get("platformlar")),
            "secim": {"bas": 0.0, "bit": round(min(sure, KESIT_EN_COK), 3), "otomatik": True},
            "metin": {"baslik": "", "aciklama": "", "etiketler": [], "kanca": ""}, "metin_elle": False,
            "altyazi": [], "altyazi_elle": False, "vurgular": [],
            "stil": "", "efekt": "", "yerlesim": "kirp" if bilgi["yukseklik"] < bilgi["genislik"] else "bulanik",
            "ai": {"durum": "bekliyor", "neden": "", "model": "", "saglayici": ""},
            "surumler": [], "etkin_surum": None, "is": None, "islenen_isler": [], "hata": ""}


# ======================================================================= iş bağlantısı
def is_kur(merkez, depo: Depo, t: dict, mod: str, kim: str = "") -> dict:
    """Bilgisayara `kesit_isle` işi. `mod`: ilk (döküm + seçim + metin + çıktı) | yeniden (Cio'nun ayarlarıyla
    çıktı) | metin (yalnız yapay zekâ metni yeniden; yeni sürüm yok, düzenleme açık kalır)."""
    ayar = {k: t[k] for k in ("secim", "stil", "efekt", "yerlesim", "hedef", "vurgular")}
    if mod == "yeniden" or t.get("metin_elle"):
        ayar["metin"] = t["metin"]
    if mod != "ilk" or t.get("altyazi_elle"):
        ayar["altyazi"] = t["altyazi"]
    veri = {"oge": "kesit:" + t["id"], "taslak": t["id"], "mod": mod, "surum_no": len(t["surumler"]) + 1,
            "ham": {k: t["ham"][k] for k in ("sha256", "boyut", "uzanti", "sure", "genislik", "yukseklik", "ses")},
            "ayar": ayar}
    anahtar = "kesit_isle:" + t["id"] + ":" + hashlib.sha256(
        json.dumps(veri, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]
    i = merkez.is_ekle("kesit_isle", veri, kim, anahtar=anahtar)
    with depo._k:
        t2 = depo.taslak(t["id"]) or t
        t2["is"] = {"id": i["id"], "mod": mod}
        if mod == "metin":
            t2["ai"] = dict(t2.get("ai") or {}, durum="bekliyor", son_deneme=time.time(),
                            neden="Yapay zekâ metni yeniden isteniyor; bu arada elle yazabilirsin.")
        else:
            t2["durum"] = "isleniyor"
            t2["hata"] = ""
        depo.kaydet(t2)
    return i


def _ai_uygula(t: dict, paket: dict) -> None:
    ai = paket.get("ai") if isinstance(paket.get("ai"), dict) else {}
    t["ai"] = {"durum": ai.get("durum") if ai.get("durum") in ("tamam", "hata", "bekliyor") else "hata",
               "neden": str(ai.get("neden") or "")[:400], "model": str(ai.get("model") or "")[:60],
               "saglayici": str(ai.get("saglayici") or "")[:30], "sifirlama": str(ai.get("sifirlama") or "")[:40],
               "son_deneme": time.time()}
    metin = paket.get("metin") if isinstance(paket.get("metin"), dict) else None
    if metin and not t.get("metin_elle"):
        et = [str(e)[:51] for e in metin.get("etiketler") or [] if isinstance(e, str)][:ETIKET_EN_COK]
        t["metin"] = {"baslik": str(metin.get("baslik") or "")[:UZUNLUK["baslik"]],
                      "aciklama": str(metin.get("aciklama") or "")[:UZUNLUK["aciklama"]],
                      "etiketler": et, "kanca": str(metin.get("kanca") or "")[:UZUNLUK["kanca"]]}


def _paket_uygula(depo: Depo, t: dict, mod: str, paket: dict) -> None:
    if mod == "metin":                       # yalnız metin: sürüm yok, durum değişmez
        _ai_uygula(t, paket)
        return
    s = paket.get("surum") if isinstance(paket.get("surum"), dict) else {}
    mp4 = s.get("mp4")
    if not (isinstance(mp4, str) and mp4.endswith(".mp4") and depo.medya_yol(mp4)):
        t.update(durum="hata", hata="Bilgisayar sonucu bildirdi ama video sunucuya ulaşmadı; yeniden işlet.")
        return
    if mod == "ilk":
        sec = paket.get("secim") or {}
        try:
            bas, bit = float(sec["bas"]), float(sec["bit"])
            if 0 <= bas < bit <= t["ham"]["sure"] + 0.5 and bit - bas <= KESIT_EN_COK + 0.75:
                t["secim"] = {"bas": round(bas, 3), "bit": round(bit, 3), "otomatik": True}
        except (KeyError, TypeError, ValueError):
            pass
        _ai_uygula(t, paket)
        if not t.get("altyazi_elle"):
            t["altyazi"] = [{"bas": float(a["bas"]), "bit": float(a["bit"]), "metin": str(a["metin"])[:UZUNLUK["altyazi"]]}
                            for a in paket.get("altyazi") or [] if isinstance(a, dict) and {"bas", "bit", "metin"} <= set(a)][:400]
        t["vurgular"] = [float(x) for x in paket.get("vurgular") or [] if isinstance(x, (int, float))][:64]
        for k in ("stil", "efekt", "yerlesim"):
            if isinstance(paket.get(k), str) and paket[k] and not t.get(k):
                t[k] = paket[k][:40]
    no = max([v["no"] for v in t["surumler"]] or [0]) + 1
    t["surumler"].append({"no": no, "mp4": mp4, "sha256": mp4[:64],
                          "poster": s.get("poster") if isinstance(s.get("poster"), str) and depo.medya_yol(s["poster"]) else None,
                          "sure": s.get("sure"), "genislik": s.get("genislik"), "yukseklik": s.get("yukseklik"),
                          "zaman": _iso(), "ayar": {k: t.get(k) for k in ("secim", "stil", "efekt", "yerlesim")}})
    t["etkin_surum"] = no
    t["durum"], t["hata"] = "duzenle", ""


def uzlastir(merkez, depo: Depo) -> int:
    """Biten `kesit_isle` işlerini taslaklara işler (her iş bir kez). -> işlenen iş sayısı"""
    n = 0
    with depo._k:
        for t in depo.taslaklar():
            ib = t.get("is") or {}
            if not ib or ib.get("id") in t.get("islenen_isler", []):
                continue
            i = merkez.is_bul(ib["id"])
            if i is None or i["durum"] in ("bekliyor", "calisiyor"):
                continue
            if i["durum"] == "tamam":
                paket = depo.paket_oku((i.get("sonuc") or {}).get("paket"))
                if paket is None or paket.get("taslak") != t["id"]:
                    t.update(durum="hata" if not t["surumler"] else "duzenle",
                             hata="Bilgisayarın hazırladığı paket sunucuya ulaşmadı; yeniden işlet.")
                else:
                    _paket_uygula(depo, t, ib.get("mod", "ilk"), paket)
            elif ib.get("mod") == "metin":
                t["ai"] = dict(t.get("ai") or {}, durum="hata", son_deneme=time.time(),
                               neden=str(i.get("hata") or "Yapay zekâ metni alınamadı.")[:400])
            else:
                t.update(durum="hata" if not t["surumler"] else "duzenle",
                         hata=str(i.get("hata") or "İş iptal edildi.")[:500])
            t.setdefault("islenen_isler", []).append(ib["id"])
            t["islenen_isler"] = t["islenen_isler"][-50:]
            depo.kaydet(t)
            n += 1
    return n


AI_TEKRAR_SN = 1800      # sıfırlama saati bilinmiyorsa yeniden deneme aralığı


def _saat_coz(metin: str) -> float | None:
    metin = str(metin or "").strip()
    for bicim in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(metin, bicim).timestamp()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(metin).timestamp()
    except ValueError:
        return None


def ai_yeniden(merkez, depo: Depo, simdi: float | None = None) -> int:
    """Kotası dolduğu için metni boş kalan taslaklarda (elle yazılmadıysa) sıfırlama saati gelince
    yalnız-metin işi kurar. -> kurulan iş sayısı"""
    simdi = time.time() if simdi is None else simdi
    n = 0
    for t in depo.taslaklar():
        ai = t.get("ai") or {}
        if (t.get("durum") != "duzenle" or ai.get("durum") != "bekliyor" or t.get("metin_elle")
                or not t.get("surumler")):
            continue
        ib = t.get("is") or {}
        if ib and ib.get("id") not in t.get("islenen_isler", []):
            continue                                   # süren iş var
        saat = _saat_coz(ai.get("sifirlama"))
        son = float(ai.get("son_deneme") or 0)
        if (saat is not None and simdi >= saat and simdi - son >= 300) or (saat is None and simdi - son >= AI_TEKRAR_SN):
            is_kur(merkez, depo, t, "metin", "otomatik")
            n += 1
    return n


# ======================================================================= HTTP
def depo(app) -> Depo:
    while not hasattr(app, "state") and hasattr(app, "app"):   # ara katman (güvenlik başlıkları)
        app = app.app
    d = getattr(app.state, "kesit_depo", None)
    if d is None:
        d = Depo(app.state.panel.veri_klasor / "kesit")
        app.state.kesit_depo = d
    return d


def _merkez(app):
    return app.state.panel.komixi


def _jhata(e: KesitHatasi) -> JSONResponse:
    return JSONResponse({"durum": "red", "mesaj": e.mesaj}, e.durum)


def _red() -> JSONResponse:
    return JSONResponse({"durum": "red", "mesaj": "Güvenlik denetimi tutmadı; sayfayı yenileyip yeniden dene."}, 403)


def _baslik_csrf(request: Request) -> bool:
    from . import app as A, auth
    return not A.capraz_site(request) and auth.esit(request.headers.get("x-csrf-token"),
                                                     getattr(request.state, "csrf", None))


def _kim(request: Request) -> str:
    from . import yazma
    return yazma._kim(request)


async def api_baslat(request: Request):
    from . import yazma
    from starlette.concurrency import run_in_threadpool
    v = await yazma._api_csrf(request)
    if v is None:
        return _red()
    d = depo(request.app)
    try:
        sonuc = await run_in_threadpool(d.baslat, v.get("ad"), v.get("boyut"), v.get("parmak_izi"), v.get("kanal"),
                                        v.get("platformlar"), _kim(request))
    except KesitHatasi as e:
        return _jhata(e)
    return JSONResponse(sonuc)


async def api_durum(request: Request):
    try:
        return JSONResponse(depo(request.app).durum(request.path_params["kimlik"]))
    except KesitHatasi as e:
        return _jhata(e)


async def api_parca(request: Request):
    from starlette.concurrency import run_in_threadpool
    if not _baslik_csrf(request):
        return _red()
    d = depo(request.app)
    govde = bytearray()
    async for blok in request.stream():
        govde += blok
        if len(govde) > PARCA:
            return JSONResponse({"durum": "red", "mesaj": "Parça çok büyük."}, 413)
    try:
        sonuc = await run_in_threadpool(d.parca_koy, request.path_params["kimlik"], request.path_params["no"],
                                        bytes(govde), request.headers.get("x-parca-sha256", ""))
    except KesitHatasi as e:
        return _jhata(e)
    return JSONResponse(sonuc)


async def api_bitir(request: Request):
    from . import yazma
    from starlette.concurrency import run_in_threadpool
    if await yazma._api_csrf(request) is None:
        return _red()
    d, m = depo(request.app), _merkez(request.app)
    kim = _kim(request)
    try:
        sonuc = await run_in_threadpool(d.tamamla, request.path_params["kimlik"], kim,
                                        lambda t, mod: is_kur(m, d, t, mod, kim))
    except KesitHatasi as e:
        return _jhata(e)
    await m.uyar()
    return JSONResponse(sonuc)


async def api_taslak(request: Request):
    d, m = depo(request.app), _merkez(request.app)
    uzlastir(m, d)
    if ai_yeniden(m, d):
        await m.uyar()
    t = d.taslak(request.path_params["kimlik"])
    if t is None:
        return JSONResponse({"durum": "red", "mesaj": "Taslak bulunamadı."}, 404)
    return JSONResponse({"durum": t["durum"], "rev": Depo.rev(t), "pc_acik": m.ajan_acik(),
                         "etkin_surum": t["etkin_surum"], "hata": t.get("hata", "")})


def _efektler(p) -> list[dict]:
    for kok in (getattr(p, "kok", None), Path(__file__).resolve().parents[1]):
        if kok is None:
            continue
        v = _oku(Path(kok) / "otomasyon" / "kesit-efektleri.json", [])
        if v:
            return [e for e in v if isinstance(e, dict) and isinstance(e.get("id"), str)]
    return [{"id": "sade", "ad": "Sade", "aciklama": "Görüntüyü olduğu gibi bırakır.", "varsayilan": True}]


def _stiller(p) -> list[dict]:
    for kok in (getattr(p, "kok", None), Path(__file__).resolve().parents[1]):
        if kok is None:
            continue
        b = _oku(Path(kok) / "otomasyon" / "stiller.json", {})
        if b.get("stiller"):
            return [{"kimlik": s["kimlik"], "aciklama": s.get("aciklama", "")} for s in b["stiller"]
                    if isinstance(s, dict) and isinstance(s.get("kimlik"), str)]
    return []


async def liste(request: Request):
    from . import app as A
    d, m = depo(request.app), _merkez(request.app)
    uzlastir(m, d)
    if ai_yeniden(m, d):
        await m.uyar()
    return A.sayfa(request, "kesit.html", {"aktif": "kesit", "taslaklar": d.taslaklar(), "KANALLAR": KANALLAR,
                                           "KANAL_AD": KANAL_AD, "PLATFORM_AD": PLATFORM_AD, "DURUM_AD": DURUM_AD,
                                           "ajan": m.ajan_ozeti(), "sira_ozet": m.sira_ozeti(),
                                           "kullanim": m.kullanim(), "azami_mb": AZAMI_BAYT // 2**20})


def _taslak_sayfasi(request: Request, t: dict, hatalar=None, durum=200, mesaj=""):
    from . import app as A
    d, m = depo(request.app), _merkez(request.app)
    p = request.app.state.panel
    etkin = next((s for s in t["surumler"] if s["no"] == t["etkin_surum"]), None)
    is_ = m.is_bul((t.get("is") or {}).get("id", "")) if t.get("is") else None
    return A.sayfa(request, "kesit_taslak.html", {
        "aktif": "kesit", "t": t, "rev": Depo.rev(t), "etkin": etkin, "hatalar": hatalar or [], "is_": is_,
        "mesaj": mesaj or request.query_params.get("mesaj", "")[:200], "efektler": _efektler(p),
        "stiller": _stiller(p), "YERLESIM": YERLESIM, "KANAL_AD": KANAL_AD, "PLATFORM_AD": PLATFORM_AD,
        "KANALLAR": KANALLAR, "DURUM_AD": DURUM_AD, "ajan": m.ajan_ozeti(), "sira_ozet": m.sira_ozeti(),
        "kullanim": m.kullanim(), "EN_COK": KESIT_EN_COK, "paylasim": None}, durum)


async def taslak_sayfasi(request: Request):
    from . import app as A
    d, m = depo(request.app), _merkez(request.app)
    uzlastir(m, d)
    if ai_yeniden(m, d):
        await m.uyar()
    t = d.taslak(request.path_params["kimlik"])
    if t is None:
        return A.sayfa(request, "hata.html", {"baslik": "Taslak bulunamadı",
                                              "mesaj": "Bu taslak yok ya da adres yanlış."}, 404)
    return _taslak_sayfasi(request, t)


def form_coz(form: dict, t: dict, stil_kimlikleri, efekt_kimlikleri) -> tuple[dict, list[str]]:
    """Düzenleme formu → taslağın yeni hâli (kopya) ve Türkçe hatalar."""
    y = json.loads(json.dumps(t))
    h: list[str] = []
    for alan in ("baslik", "aciklama", "kanca"):
        if alan in form:
            v = str(form[alan]).replace("\r\n", "\n").strip()
            if len(v) > UZUNLUK[alan]:
                h.append(f"{ {'baslik': 'Başlık', 'aciklama': 'Açıklama', 'kanca': 'Kanca yazısı'}[alan] } en çok "
                         f"{UZUNLUK[alan]} karakter olabilir.")
            if alan == "kanca" and (e := yakilan_metin_hatasi(v, "Kanca yazısı")):
                h.append(e)
            if alan == "baslik" and "\n" in v:
                h.append("Başlık tek satır olmalı.")
            if v != y["metin"][alan]:
                y["metin"][alan] = v
                y["metin_elle"] = True
    if "etiketler" in form:
        et, e = etiket_coz(str(form["etiketler"]))
        if e:
            h.append(e)
        elif et != y["metin"]["etiketler"]:
            y["metin"]["etiketler"], y["metin_elle"] = et, True
    for i, a in enumerate(y["altyazi"]):
        k = f"altyazi_{i}"
        if k in form:
            v = re.sub(r"\s+", " ", str(form[k])).strip()
            if len(v) > UZUNLUK["altyazi"]:
                h.append(f"Altyazı {i + 1}: en çok {UZUNLUK['altyazi']} karakter.")
            if (e := yakilan_metin_hatasi(v, f"Altyazı {i + 1}")):
                h.append(e)
            if v != a["metin"]:
                a["metin"], y["altyazi_elle"] = v, True
    if "bas" in form or "bit" in form:
        try:
            bas = float(str(form.get("bas", y["secim"]["bas"])).replace(",", "."))
            bit = float(str(form.get("bit", y["secim"]["bit"])).replace(",", "."))
        except ValueError:
            bas = bit = -1.0
        sure = float(t["ham"]["sure"])
        if not (0 <= bas < bit <= sure + 0.01):
            h.append(f"Kesim aralığı geçersiz: başlangıç 0 ile {sure:.1f} sn arasında ve bitişten küçük olmalı.")
        elif bit - bas > KESIT_EN_COK + 0.001:
            h.append(f"Kesim en çok {KESIT_EN_COK:.0f} saniye olabilir (Shorts sınırı); şu an {bit - bas:.1f} sn.")
        elif bit - bas < min(3.0, sure):
            h.append("Kesim en az 3 saniye olmalı.")
        elif (round(bas, 3), round(bit, 3)) != (y["secim"]["bas"], y["secim"]["bit"]):
            y["secim"] = {"bas": round(bas, 3), "bit": round(bit, 3), "otomatik": False}
    for alan, izinli, ad in (("stil", stil_kimlikleri, "Yazı stili"), ("efekt", efekt_kimlikleri, "Efekt"),
                             ("yerlesim", tuple(YERLESIM), "Yerleşim")):
        if alan in form:
            v = str(form[alan]).strip()
            if izinli and v not in izinli:
                h.append(f"{ad} geçersiz.")
            else:
                y[alan] = v
    if t["hedef"]["kanal"] == "ctrl-agame" and any(k.startswith("platform_") for k in form) or "platform_var" in form:
        secilen = [p for p in KANALLAR[t["hedef"]["kanal"]] if form.get(f"platform_{p}")]
        if not secilen:
            h.append("En az bir platform seç.")
        y["hedef"] = hedef_coz(t["hedef"]["kanal"], secilen)
    return y, h


async def taslak_islem(request: Request):
    from . import app as A
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    d, m = depo(request.app), _merkez(request.app)
    p = request.app.state.panel
    kimlik = request.path_params["kimlik"]
    with d._k:
        t = d.taslak(kimlik)
        if t is None:
            return A.sayfa(request, "hata.html", {"baslik": "Taslak bulunamadı", "mesaj": "Bu taslak yok."}, 404)
        if form.get("rev") != Depo.rev(t):
            return _taslak_sayfasi(request, t, ["Bu sayfa eski: taslak sen bakarken değişti. Yeni hâline bak, "
                                                "değişikliğini yeniden yap."], 409)
        islem = form.get("islem")
        if islem in ("kaydet", "isle"):
            y, h = form_coz(form, t, tuple(s["kimlik"] for s in _stiller(p)),
                            tuple(e["id"] for e in _efektler(p)))
            if h:
                return _taslak_sayfasi(request, t, h, 400)
            d.kaydet(y)
            if islem == "isle":
                is_kur(m, d, y, "yeniden", _kim(request))
                mesaj = "Yeni sürüm sıraya alındı; bilgisayar hazırlayınca burada görünür."
            else:
                mesaj = "Kaydedildi. Videoya yansıması için Yeniden işlet'e bas."
        elif islem == "surum":
            try:
                no = int(form.get("surum") or 0)
            except ValueError:
                no = 0
            if not any(s["no"] == no for s in t["surumler"]):
                return _taslak_sayfasi(request, t, ["Bu sürüm yok."], 400)
            t["etkin_surum"] = no
            s = next(s for s in t["surumler"] if s["no"] == no)
            for k in ("secim", "stil", "efekt", "yerlesim"):
                if (s.get("ayar") or {}).get(k) is not None:
                    t[k] = s["ayar"][k]
            d.kaydet(t)
            mesaj = f"{no}. sürüme dönüldü."
        else:
            return _taslak_sayfasi(request, t, ["Bilinmeyen işlem."], 400)
    if islem == "isle":
        await m.uyar()
    from urllib.parse import quote
    return RedirectResponse(f"/kesit/{kimlik}?mesaj={quote(mesaj)}", status_code=303)


def _dosya_yaniti(yol: Path, request: Request, tur: str, gizli: bool = True) -> Response:
    boyut = yol.stat().st_size
    bas, bit, durum = 0, boyut - 1, 200
    aralik = request.headers.get("range", "")
    if (r := re.fullmatch(r"bytes=(\d*)-(\d*)", aralik.strip())) and (r.group(1) or r.group(2)):
        if r.group(1):
            bas = int(r.group(1))
            bit = min(int(r.group(2)), boyut - 1) if r.group(2) else boyut - 1
        else:
            bas = max(0, boyut - int(r.group(2)))
        if bas > bit or bas >= boyut:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{boyut}"})
        durum = 206

    def akit():
        with open(yol, "rb") as f:
            f.seek(bas)
            kalan = bit - bas + 1
            while kalan > 0 and (blok := f.read(min(1 << 20, kalan))):
                kalan -= len(blok)
                yield blok
    basliklar = {"Accept-Ranges": "bytes", "Content-Length": str(bit - bas + 1), "X-Content-Type-Options": "nosniff",
                 "Cache-Control": "private, max-age=31536000, immutable" if gizli else "no-store"}
    if durum == 206:
        basliklar["Content-Range"] = f"bytes {bas}-{bit}/{boyut}"
    return StreamingResponse(akit(), status_code=durum, media_type=tur, headers=basliklar)


async def medya(request: Request):
    ad = request.path_params["ad"]
    yol = depo(request.app).medya_yol(ad)
    if yol is None or ad.endswith(".json"):
        return Response("Bulunamadı", 404, media_type="text/plain; charset=utf-8")
    return _dosya_yaniti(yol, request, ICERIK[ad.rsplit(".", 1)[1]])


# ---------------------------------------------------------------- ajan uçları (Bearer)
def _ajan_yetkili(request: Request) -> bool:
    return _merkez(request.app).anahtar_dogru(request.headers.get("authorization"))


async def ajan_ham(request: Request):
    if not _ajan_yetkili(request):
        return JSONResponse({"hata": "yetkisiz"}, 401)
    try:
        yol = depo(request.app).ham_yolu(request.path_params["kimlik"])
    except KesitHatasi as e:
        return JSONResponse({"hata": e.mesaj}, e.durum)
    if not yol.is_file():
        return JSONResponse({"hata": "ham dosya yok"}, 404)
    return _dosya_yaniti(yol, request, "application/octet-stream", gizli=False)


async def ajan_medya_koy(request: Request):
    if not _ajan_yetkili(request):
        return JSONResponse({"hata": "yetkisiz"}, 401)
    d, ad = depo(request.app), request.path_params["ad"]
    try:
        boyut = int(request.headers.get("content-length") or 0)
        gecici = d.medya_baslat(ad, boyut)
    except KesitHatasi as e:
        return JSONResponse({"hata": e.mesaj}, e.durum)
    except ValueError:
        return JSONResponse({"hata": "boy geçersiz"}, 400)
    h, n = hashlib.sha256(), 0
    try:
        with open(gecici, "wb") as f:
            async for blok in request.stream():
                n += len(blok)
                if n > AZAMI_MEDYA:
                    raise KesitHatasi("dosya çok büyük", 413)
                h.update(blok)
                f.write(blok)
        if n == 0:
            raise KesitHatasi("boş dosya")
    except KesitHatasi as e:
        gecici.unlink(missing_ok=True)
        return JSONResponse({"hata": e.mesaj}, e.durum)
    kod, mesaj = d.medya_bitir(ad, gecici, h.hexdigest())
    return JSONResponse({"durum": mesaj}, kod)


async def ajan_medya_al(request: Request):
    if not _ajan_yetkili(request):
        return JSONResponse({"hata": "yetkisiz"}, 401)
    ad = request.path_params["ad"]
    yol = depo(request.app).medya_yol(ad)
    if yol is None:
        return JSONResponse({"hata": "yok"}, 404)
    return _dosya_yaniti(yol, request, ICERIK[ad.rsplit(".", 1)[1]], gizli=False)


def rotalar(girisli) -> list:
    """app.uygulama() bunları ekler. `girisli` = app.girisli dekoratörü."""
    return [
        Route("/kesit", girisli()(liste)),
        Route("/kesit/medya/{ad}", girisli()(medya)),
        Route("/kesit/{kimlik}", girisli()(taslak_sayfasi)),
        Route("/kesit/{kimlik}/islem", girisli()(taslak_islem), methods=["POST"]),
        Route("/api/kesit/yukleme", girisli(api=True)(api_baslat), methods=["POST"]),
        Route("/api/kesit/yukleme/{kimlik}", girisli(api=True)(api_durum)),
        Route("/api/kesit/yukleme/{kimlik}/{no:int}", girisli(api=True)(api_parca), methods=["PUT"]),
        Route("/api/kesit/yukleme/{kimlik}/bitir", girisli(api=True)(api_bitir), methods=["POST"]),
        Route("/api/kesit/{kimlik}", girisli(api=True)(api_taslak)),
        Route("/ajan/kesit/{kimlik}/ham", ajan_ham),
        Route("/ajan/kesit/medya/{ad}", ajan_medya_koy, methods=["PUT"]),
        Route("/ajan/kesit/medya/{ad}", ajan_medya_al),
    ]
