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
from datetime import datetime, timedelta, timezone
from pathlib import Path

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import Route

from . import komixi_c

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
        kaynak = t["ham"].get("kaynak", kimlik)
        if not KIMLIK.fullmatch(str(kaynak)):
            raise KesitHatasi("Ham video kaydı geçersiz.", 404)
        return self.kok / "ham" / f"{kaynak}.{t['ham']['uzanti']}"

    def taslak(self, kimlik: str) -> dict | None:
        if not KIMLIK.match(kimlik or ""):
            return None
        t = _oku(self.kok / "taslak" / f"{kimlik}.json", {})
        # Eksik kayıtları değiştirmeden atla. Liste, iş kurtarma ve doğrudan erişim aynı denetimi kullanır.
        if not isinstance(t, dict) or t.get("id") != kimlik or not {
            "durum", "secim", "stil", "efekt", "yerlesim", "vurgular", "altyazi", "etkin_surum"
        }.issubset(t):
            return None
        for alan, gereken in (("ham", ("sha256", "boyut", "uzanti", "sure", "genislik", "yukseklik", "ses")),
                              ("hedef", ("kanal", "platformlar")), ("secim", ("bas", "bit")),
                              ("metin", ("baslik", "aciklama")), ("ai", ("durum",))):
            if not isinstance(t.get(alan), dict) or not all(k in t[alan] for k in gereken):
                return None
        if not isinstance(t.get("surumler"), list) or not all(
                isinstance(v, dict) and "no" in v for v in t["surumler"]):
            return None
        if t.get("is") and (not isinstance(t["is"], dict) or not t["is"].get("id")):
            return None
        return t

    def taslaklar(self) -> list[dict]:
        ts = (self.taslak(p.stem) for p in (self.kok / "taslak").glob("*.json"))
        # Aynı saniyede açılan taslaklar (aynı videonun başka hedefi) `olusturma_ns` ile sıralanır; yoksa UUID'ye düşer.
        return sorted((t for t in ts if t), key=lambda t: (str(t.get("olusturma", "")), int(t.get("olusturma_ns") or 0)),
                      reverse=True)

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
    def _eksik_hedefler(self, parmak, boyut, hedef):
        kaynak = mevcut = None
        eksik = list(dict.fromkeys(hedef["platformlar"]))
        for t in self.taslaklar():
            if t["ham"].get("parmak_izi") != parmak or t["ham"].get("boyut") != boyut:
                continue
            if self.ham_yolu(t["id"]).is_file():
                kaynak = t
            h = paylasim_hedefi(t)
            if h["kanal"] == hedef["kanal"] and set(eksik).intersection(h["platformlar"]):
                mevcut = mevcut or t
                eksik = [p for p in eksik if p not in h["platformlar"]]
        return kaynak, mevcut, eksik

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
            kaynak, mevcut, eksik = self._eksik_hedefler(parmak, boyut, hedef)
            if not eksik:
                return {"taslak": mevcut["id"], "adres": f"/kesit/{mevcut['id']}", "mesaj": "Bu video zaten yüklenmiş."}
            for m_yol in (self.kok / "yukleme").glob("*/meta.json"):
                m = _oku(m_yol, {})
                if m.get("parmak_izi") == parmak and m.get("boyut") == boyut and not m.get("taslak") \
                        and m.get("kanal") == kanal:
                    eksik = [p for p in eksik if p not in hedef_coz(kanal, m.get("platformlar"))["platformlar"]]
                    if not eksik:
                        return self._yanit(m)
            mesaj = ""
            if set(eksik) != set(hedef["platformlar"]):
                mesaj = f"Diğer hedef zaten seçilmiş. Bu taslak yalnız {PLATFORM_AD[eksik[0]]} için açıldı."
            if kaynak:
                kimlik = uuid.uuid4().hex
                m = {"kanal": kanal, "platformlar": eksik, "parmak_izi": parmak,
                     "boyut": boyut, "ad": kaynak["ham"].get("ad", "")}
                bilgi = dict(kaynak["ham"], bicim=kaynak["ham"]["uzanti"])
                t = yeni_taslak(kimlik, m, bilgi, kaynak["ham"]["sha256"], kim)
                t["ham"]["kaynak"] = kaynak["ham"].get("kaynak", kaynak["id"])
                self.kaydet(t)
                return self._taslak_yaniti(kimlik, mesaj or "Video hazır. Bu hedef için ayrı taslak açıldı.")
            self._disk(boyut)
            kimlik = uuid.uuid4().hex
            (self.kok / "yukleme" / kimlik).mkdir()
            m = {"id": kimlik, "boyut": boyut, "parmak_izi": parmak, "kanal": kanal,
                 "platformlar": eksik, "ad": re.sub(r"[\x00-\x1f]", "", str(ad or ""))[:120],
                 "mesaj": mesaj, "kim": str(kim)[:80], "olusturma": _iso(), "parca_bayt": PARCA,
                 "parca_sayisi": -(-boyut // PARCA), "an": _simdi()}
            _yaz(self.kok / "yukleme" / kimlik / "meta.json", m)
            return self._yanit(m)

    @staticmethod
    def _taslak_yaniti(kimlik, mesaj):
        from urllib.parse import quote
        adres = f"/kesit/{kimlik}" + ("?mesaj=" + quote(mesaj) if mesaj else "")
        return {"taslak": kimlik, "adres": adres, "mesaj": mesaj}

    def _yanit(self, m: dict) -> dict:
        alinan = self._alinan(m["id"])
        return {"id": m["id"], "mesaj": m.get("mesaj", ""), "parca_bayt": m["parca_bayt"], "parca_sayisi": m["parca_sayisi"], "alinan": alinan,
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
        with self._k:
            m = self._meta(kimlik)
            if m.get("taslak"):
                return self._yanit(m)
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
                self._ilk_is_iste(self.taslak(m["taslak"]), is_kur)
                return self._taslak_yaniti(m["taslak"], m.get("mesaj", ""))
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
            # Yükleme sürerken başka bir taslağın hedefi değiştirilmiş olabilir.
            hedef = hedef_coz(m["kanal"], m.get("platformlar"))
            _, mevcut, eksik = self._eksik_hedefler(m["parmak_izi"], m["boyut"], hedef)
            if not eksik:
                m.update(taslak=mevcut["id"], mesaj="Bu video zaten yüklenmiş.")
                _yaz(self._meta_yolu(kimlik), m)
                return self._taslak_yaniti(m["taslak"], m["mesaj"])
            if set(eksik) != set(hedef["platformlar"]):
                m["mesaj"] = f"Diğer hedef zaten seçilmiş. Bu taslak yalnız {PLATFORM_AD[eksik[0]]} için açıldı."
            m["platformlar"] = eksik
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
        self._ilk_is_iste(t, is_kur)
        return self._taslak_yaniti(kimlik, m.get("mesaj", ""))

    def _ilk_is_iste(self, t: dict, is_kur) -> None:
        if not is_kur or not t or t.get("is") or t.get("surumler") or t.get("durum") != "isleniyor":
            return
        try:
            is_kur(t, "ilk")
        except OSError:
            with self._k:
                t = self.taslak(t["id"]) or t
                t["hata"] = "Video yüklendi. Hazırlama işi sıraya alınamadı; kendiliğinden yeniden denenecek."
                self.kaydet(t)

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
            "olusturma_ns": time.time_ns(),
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
    with depo._k:
        with merkez._k:
            # İş kaydedilip taslak bağlantısı yazılamadan kapanmış olabilir.
            i = next((i for i in reversed(merkez._isler)
                      if i.get("tur") == "kesit_isle" and i.get("veri", {}).get("taslak") == t["id"]
                      and i.get("veri", {}).get("mod") == "ilk"), None) if mod == "ilk" else None
            if i is None:
                i = merkez.is_ekle("kesit_isle", veri, kim, anahtar=anahtar)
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


def ilk_isleri_uzlastir(merkez, depo: Depo) -> int:
    """Kaydedilen ham videonun ilk işi açılamadıysa açar; yeniden başlatmada da çalışır."""
    n = 0
    with depo._k:
        for t in depo.taslaklar():
            if t.get("durum") != "isleniyor" or t.get("is") or t.get("surumler"):
                continue
            try:
                is_kur(merkez, depo, t, "ilk", "uzlastirma")
                n += 1
            except OSError:
                t["hata"] = "Video yüklendi. Hazırlama işi sıraya alınamadı; kendiliğinden yeniden denenecek."
                depo.kaydet(t)
    return n


def uzlastir(merkez, depo: Depo) -> int:
    """Biten `kesit_isle` işlerini taslaklara işler (her iş bir kez). -> işlenen iş sayısı"""
    ilk_isleri_uzlastir(merkez, depo)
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
_depo_k = threading.Lock()


def depo(app) -> Depo:
    """app (ya da ara katmanı) veya doğrudan Panel nesnesi -> o panelin tek Depo'su."""
    while not hasattr(app, "state") and hasattr(app, "app"):   # ara katman (güvenlik başlıkları)
        app = app.app
    p = app.state.panel if hasattr(app, "state") else app
    d = getattr(p, "kesit_depo", None)
    if d is None:
        with _depo_k:
            d = getattr(p, "kesit_depo", None)
            if d is None:
                d = p.kesit_depo = Depo(p.veri_klasor / "kesit")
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
        return JSONResponse({"durum": "red", "mesaj": "Taslak bulunamadı ya da kaydı eksik."}, 404)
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


def _stiller(p, kanal: str = "komixi") -> list[dict]:
    """Yazı stilleri; `varsayilan` kanalın varsayılanı (bilgisayar boş stili bununla basar, yoksa Komixi'ninki)."""
    for kok in (getattr(p, "kok", None), Path(__file__).resolve().parents[1]):
        if kok is None:
            continue
        b = _oku(Path(kok) / "otomasyon" / "stiller.json", {})
        if b.get("stiller"):
            vs = b.get("varsayilan") if isinstance(b.get("varsayilan"), dict) else {}
            vars_ = vs.get(kanal) or vs.get("komixi") or ""
            return [{"kimlik": s["kimlik"], "ad": str(s.get("ad") or s["kimlik"]), "varsayilan": s["kimlik"] == vars_}
                    for s in b["stiller"] if isinstance(s, dict) and isinstance(s.get("kimlik"), str)]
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
        "stiller": _stiller(p, t["hedef"]["kanal"]), "YERLESIM": YERLESIM, "KANAL_AD": KANAL_AD,
        "PLATFORM_AD": PLATFORM_AD,
        "KANALLAR": KANALLAR, "DURUM_AD": DURUM_AD, "ajan": m.ajan_ozeti(), "sira_ozet": m.sira_ozeti(),
        "kullanim": m.kullanim(), "EN_COK": KESIT_EN_COK, "pay": paylasim_durumu(p, t["id"]),
        "paylas_engel": paylasim_engeli(p, t), "simdi_tr": datetime.now(TR).strftime("%Y-%m-%dT%H:%M")}, durum)


async def taslak_sayfasi(request: Request):
    from . import app as A
    d, m = depo(request.app), _merkez(request.app)
    uzlastir(m, d)
    if ai_yeniden(m, d):
        await m.uyar()
    t = d.taslak(request.path_params["kimlik"])
    if t is None:
        return A.sayfa(request, "hata.html", {"baslik": "Taslak bulunamadı",
                                              "mesaj": "Taslak kaydı eksik ya da adres yanlış."}, 404)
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
        son = d.taslak(kimlik) or t
    mesaj += await _onay_bayatsa_iptal(request, p, m, son, islem == "isle")
    if islem == "isle":
        await m.uyar()
    from urllib.parse import quote
    return RedirectResponse(f"/kesit/{kimlik}?mesaj={quote(mesaj)}", status_code=303)


# ======================================================================= paylaşım (Paylaş / Zamanla / Şimdi paylaş)
TR = timezone(timedelta(hours=3))
KIP_AD = {"paylas": "Paylaş", "zamanla": "Zamanla", "simdi": "Şimdi paylaş"}
_onay_k = threading.Lock()
_onaylanan: dict[str, tuple] = {}          # şu an onayı yazılan taslaklar (iki hızlı basış aynı anda geçemez)


def oge_adi(kimlik: str) -> str:
    return "kesit-" + kimlik


def paylasim_metni(t: dict) -> dict:
    m = t.get("metin") or {}
    return {"baslik": str(m.get("baslik") or ""), "aciklama": str(m.get("aciklama") or ""),
            "etiketler": [str(e) for e in m.get("etiketler") or []]}


def paylasim_hedefi(t: dict) -> dict:
    """Paylaşım hedefi her zaman yeniden süzülür: Komixi yalnız YouTube Shorts (diskteki taslak bozulsa bile)."""
    h = t.get("hedef") or {}
    return hedef_coz(h.get("kanal", ""), h.get("platformlar"))


def etkin_surum(t: dict) -> dict | None:
    return next((s for s in t.get("surumler") or [] if s.get("no") == t.get("etkin_surum")), None)


def _sessiz(aralik, saat: int) -> bool:
    """tools/sosyal_yayinla._aralik_icinde_mi ile aynı (panel kabında tools/ yok)."""
    if not isinstance(aralik, dict):
        return False
    b, s = aralik.get("bas"), aralik.get("son")
    if any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 23 for v in (b, s)) or b == s:
        return False
    return b <= saat < s if b < s else (saat >= b or saat < s)


def sessiz_aralik(ayar: dict, kanal: str):
    ayar = ayar if isinstance(ayar, dict) else {}
    k = ayar.get("klip")
    if kanal == "komixi" and isinstance(k, dict) and "sessiz_saat_utc" in k:
        return k.get("sessiz_saat_utc")
    return ayar.get("video_sessiz_saat_utc")


def tahmini_yayin(ayar: dict, kanal: str, kip: str, zaman: datetime | None = None,
                  simdi: datetime | None = None) -> str:
    """Onay sayfasındaki tahmin. Yayın akışı medya konunca hemen, yoksa iki saatte bir (UTC çift saat :17) koşar;
    sessiz saatte (Şimdi paylaş hariç) bekler. Günlük sınır dolarsa ertesi güne kalabilir: tahmin bunu söyler."""
    simdi = simdi or datetime.now(timezone.utc)
    if kip == "simdi":
        return "Bilgisayar açıksa yaklaşık 5–15 dakika içinde (sessiz saat beklenmez)."
    if kip == "zamanla" and zaman is not None:
        an = zaman
        # seçilen saatten sonraki ilk düzenli tur (UTC çift saat, 17. dakika)
        an = an.replace(minute=17, second=0, microsecond=0)
        if an < zaman:
            an += timedelta(hours=1)
        if an.hour % 2:
            an += timedelta(hours=1)
    else:
        an = simdi + timedelta(minutes=15)
    aralik = sessiz_aralik(ayar, kanal)
    for _ in range(48):
        if not _sessiz(aralik, an.hour):
            break
        an = (an + timedelta(hours=1)).replace(minute=17, second=0, microsecond=0)
        if an.hour % 2:
            an += timedelta(hours=1)
    return (f"{an.astimezone(TR).strftime('%d.%m.%Y %H:%M')} civarı (Türkiye saati). Günlük paylaşım sınırı "
            "doluysa ertesi güne kalır.")


def paylasim_durumu(p, kimlik: str) -> dict | None:
    """Bu taslağın son kesit_paylas komutu ve sonucu; görünüm komixi_c ile aynı (tek kutu, Türkçe sonraki adım)."""
    from . import dogrula, yazma
    oge = oge_adi(kimlik)
    komutlar = [k for k in (yazma._belge(p, dogrula.KOMUT) or {}).get("komutlar") or [] if isinstance(k, dict)]
    sonuclar = yazma.komut_sonuclari(p)
    an = datetime.now(timezone.utc)
    iptaller = {k.get("hedef"): k for k in komutlar if k.get("tur") == "komixi_iptal" and k.get("oge") == oge}
    for k in reversed(komutlar):
        if not (k.get("tur") == "kesit_paylas" and k.get("oge") == oge):
            continue
        s = sonuclar.get(k.get("id")) or {}
        son = dogrula.zaman(k.get("son"))
        ip = iptaller.get(k.get("id"))
        if s.get("durum") in komixi_c.PAYLASIM_BITTI:
            durum, bitti = s["durum"], True
        elif ip:
            durum, bitti = "iptal_istendi", True
        elif son and son > an:
            durum, bitti = (s.get("durum") or "bekliyor"), False
        else:
            continue
        pay = {"komut": k, "sonuc": s, "bitti": bitti, "durum": durum, "iptal": ip,
               "iptal_sonuc": sonuclar.get((ip or {}).get("id")) or {}}
        hazirlik = None
        m = getattr(p, "komixi", None)
        if m is not None and not bitti:
            hazirlik = next((i for i in m.isler("kesit:" + kimlik, 60) if i["tur"] == "kesit_hazirla"
                             and (i.get("veri") or {}).get("komut") == k.get("id")), None)
        pay.update(komixi_c._paylasim_gorunumu(pay, hazirlik))
        if durum == "tamam" and not ip:
            pay["sonraki"] = "Gönderi birkaç dakika içinde seçtiğin hesaplarda görünür."
        elif durum == "iptal":
            pay["sonraki"] = "Video gönderilmedi. İstersen yeniden Paylaş'a basabilirsin."
        return pay
    return None


def _ortak_hedef_engeli(p, t):
    """Eski taslakların bugünkü seçimi yerine, onay anındaki hedef ve gönderi defteri geçerli."""
    from . import dogrula, yazma
    h = paylasim_hedefi(t)
    ham = t["ham"]["sha256"]
    diger = {oge_adi(x["id"]) for x in depo(p).taslaklar()
             if x["id"] != t["id"] and x["ham"]["sha256"] == ham and x["hedef"]["kanal"] == h["kanal"]}
    if not diger:
        return None
    dolu = set()
    defter = yazma._belge(p, "sosyal/gonderilenler.json") or {}
    for r in defter.values():
        if isinstance(r, dict) and r.get("id") in diger and r.get("durum") in ("tamam", "niyet", "elle_bak"):
            dolu.add(r.get("platform"))
    komutlar = [k for k in (yazma._belge(p, dogrula.KOMUT) or {}).get("komutlar", []) if isinstance(k, dict)]
    # Yazıcıya bırakılan komut, panelin yerel Git kopyasına henüz gelmemiş olabilir.
    if getattr(p, "denetim", None):
        for r in p.denetim.liste(dosya=dogrula.KOMUT):
            if r["durum"] in ("tamam", "bekliyor") and isinstance(r["yamalar"], dict):
                komutlar.append(r["yamalar"])
    iptaller = {k.get("hedef") for k in komutlar if k.get("tur") == "komixi_iptal"}
    sonuclar = yazma.komut_sonuclari(p)
    an = datetime.now(timezone.utc)
    for k in komutlar:
        if k.get("tur") != "kesit_paylas" or k.get("oge") not in diger or k.get("kanal") != h["kanal"]:
            continue
        durum = (sonuclar.get(k["id"]) or {}).get("durum")
        son = dogrula.zaman(k.get("son"))
        if durum == "tamam" or (durum not in komixi_c.PAYLASIM_BITTI and k["id"] not in iptaller
                                and (durum or not son or son > an)):
            dolu.update(k["platformlar"])
    for platform in h["platformlar"]:
        if platform in dolu:
            return (f"{PLATFORM_AD[platform]} için aynı video başka taslakta paylaşılmış, sırada veya sonucu belirsiz. "
                    "Bu hedefi kaldırıp kaydet ya da diğer taslağı kontrol et.")
    return None


def paylasim_engeli(p, t: dict) -> str | None:
    """Paylaş düğmesi ve onay için ortak denetim. -> Türkçe neden ya da None."""
    if t.get("durum") != "duzenle":
        return "Taslak bilgisayarda hazırlanırken paylaşılamaz; yeni sürüm bitince yeniden dene."
    s = etkin_surum(t)
    if not s or not OZET.match(str(s.get("sha256") or "")) or not MEDYA_AD.match(str(s.get("mp4") or "")):
        return "Önce bilgisayarın bir sürüm hazırlaması gerekir; paylaşılacak sürüm yok."
    m = paylasim_metni(t)
    if not m["baslik"].strip():
        return "Başlık boş: önce başlığı yazıp Kaydet'e bas."
    if len(m["baslik"]) > UZUNLUK["baslik"] or "\n" in m["baslik"] or len(m["aciklama"]) > UZUNLUK["aciklama"]:
        return "Başlık ya da açıklama sınırı aşıyor; düzeltip Kaydet'e bas."
    pay = paylasim_durumu(p, t["id"])
    if pay and not pay["bitti"]:
        return "Bu taslak için zaten bekleyen bir paylaşım komutu var."
    if pay and pay["durum"] == "tamam" and not pay.get("iptal"):
        return "Bu taslak zaten paylaşıldı; aynı video ikinci kez gönderilmez."
    return _ortak_hedef_engeli(p, t)


def _taslak_geri(kimlik: str) -> str:
    return f"/kesit/{kimlik}"


async def paylas(request: Request):
    """Paylaş / Zamanla / Şimdi paylaş -> onay sayfası. Onayda (yazma.onay) kuyruğa kesit_paylas komutu yazılır ve
    bilgisayara 'kesit_hazirla' işi açılır (medyayı genel medya dizinine o koyar; öncesinde video genelde yoktur)."""
    from . import app as A
    from . import yazma
    from starlette.concurrency import run_in_threadpool
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    kimlik = request.path_params["kimlik"]
    p, d, m = request.app.state.panel, depo(request.app), _merkez(request.app)
    t = d.taslak(kimlik) if KIMLIK.match(kimlik) else None
    if t is None:
        return A.sayfa(request, "hata.html", {"baslik": "Taslak bulunamadı", "mesaj": "Bu taslak yok."}, 404)
    geri = _taslak_geri(kimlik)
    engel = await run_in_threadpool(paylasim_engeli, p, t)
    if engel:
        return yazma._yonlendir(geri, {"mesaj": engel})
    kip = str(form.get("kip") or "")
    if kip not in KIP_AD:
        return yazma._yonlendir(geri, {"mesaj": "Paylaşım biçimi seçilmedi."})
    s, metin, hedef = etkin_surum(t), paylasim_metni(t), paylasim_hedefi(t)
    platformlar = hedef["platformlar"]
    komut = {"id": secrets.token_hex(16), "tur": "kesit_paylas", "oge": oge_adi(kimlik), "dil": "tr",
             "ad": "youtube" if "youtube" in platformlar else "instagram_reel", "kanal": hedef["kanal"],
             "platformlar": platformlar, "kip": kip, "metin": metin, "metin_ozeti": komixi_c.metin_ozeti(metin),
             "video_sha256": s["sha256"], "surum_no": int(s["no"])}
    if s.get("poster") and re.fullmatch(r"[0-9a-f]{64}\.jpg", str(s["poster"])):
        komut["poster"] = s["poster"]
    zaman = None
    if kip == "zamanla":
        try:
            zaman = datetime.strptime(str(form.get("zaman") or ""), "%Y-%m-%dT%H:%M").replace(tzinfo=TR)
        except ValueError:
            return yazma._yonlendir(geri, {"mesaj": "Zamanlama için tarih ve saat seç."})
        simdi = datetime.now(timezone.utc)
        if not simdi + timedelta(minutes=10) <= zaman <= simdi + timedelta(days=6):
            return yazma._yonlendir(geri, {"mesaj": "Zaman en erken 10 dakika, en geç 6 gün sonrası olabilir."})
        komut["zaman"] = zaman.astimezone(timezone.utc).isoformat(timespec="seconds")
    hedef_ad = f"{KANAL_AD[hedef['kanal']]}: " + " ve ".join(PLATFORM_AD[x] for x in platformlar) + " (herkese açık)"
    satirlar = [{"ad": "Başlık", "eski": "", "yeni": metin["baslik"]},
                {"ad": "Açıklama", "eski": "", "yeni": (metin["aciklama"] or "(boş)")[:600]},
                {"ad": "Etiketler", "eski": "", "yeni": " ".join(metin["etiketler"]) or "(yok)"},
                {"ad": "Video", "eski": "", "yeni": f"{s['no']}. sürüm · {s.get('genislik')}×{s.get('yukseklik')} · "
                                                     f"{float(s.get('sure') or 0):.1f} sn"},
                {"ad": "Hedef", "eski": "", "yeni": hedef_ad}]
    if zaman is not None:
        satirlar.append({"ad": "Zaman", "eski": "", "yeni": zaman.strftime("%d.%m.%Y %H:%M") + " (Türkiye)"})
    ayar = getattr(getattr(p, "veri", None), "ayarlar", None) or {}
    satirlar.append({"ad": "Tahmini yayın", "eski": "",
                     "yeni": tahmini_yayin(ayar, hedef["kanal"], kip, zaman.astimezone(timezone.utc) if zaman else None)})
    aciklama = {"paylas": "Video sıradaki uygun turda (sessiz saatler ve günlük sınır korunarak) herkese açık gider.",
                "zamanla": "Video seçtiğin saatten sonraki ilk turda herkese açık gider (sessiz saat ve sınır korunur).",
                "simdi": "Sessiz saat beklenmez; günlük paylaşım sınırı yine korunur."}[kip]
    aciklama += (" Gönderilecek olan tam bu video sürümü ve bu yazılardır; onaydan sonra sürüm ya da yazı değişirse "
                 "paylaşılmaz. Önce bilgisayar videoyu denetleyip medya sunucusuna koyar; bilgisayar kapalıysa "
                 "açılınca yapılır. Aynı taslak ikinci kez gitmez. Komut süresi içinde işlenmezse kendiliğinden düşer.")
    if not m.ajan_acik():
        aciklama += " Şu an bilgisayar kapalı görünüyor."
    return yazma._onizleme_sayfasi(
        request, baslik=KIP_AD[kip], tehlikeli=True, aciklama=aciklama, satirlar=satirlar, dosya=yazma.dogrula.KOMUT,
        yamalar=None, komut=komut, eylem="kesit_paylas", ozet=f"Kesit {kip}: {metin['baslik']}"[:300],
        mesaj=f"kesit {kip}: {kimlik}"[:200], geri=geri, dugme=KIP_AD[kip])


def onay_al(p, komut: dict) -> str | None:
    """yazma.onay çağırır (yazmadan hemen önce). Onaylanan sürüm/metin hâlâ etkin mi, bekleyen paylaşım yok mu?
    None dönerse taslak `onay_birak` çağrılana dek ayrılır: aynı anda gelen ikinci onay geçemez."""
    kimlik = str(komut.get("oge") or "")[len("kesit-"):]
    d = depo(p)
    with _onay_k:
        if kimlik in _onaylanan:
            return "Bu taslak için zaten bekleyen bir paylaşım komutu var."
        t = d.taslak(kimlik) if KIMLIK.match(kimlik) else None
        if t is None:
            return "Taslak bulunamadı; hiçbir şey paylaşılmadı."
        s = etkin_surum(t)
        if not s or s.get("sha256") != komut.get("video_sha256") \
                or komixi_c.metin_ozeti(paylasim_metni(t)) != komut.get("metin_ozeti") \
                or paylasim_hedefi(t) != {"kanal": komut.get("kanal"), "platformlar": komut.get("platformlar")}:
            return ("Video sürümü ya da yazısı önizlemeden sonra değişti; hiçbir şey paylaşılmadı. Yeni hâlini görüp "
                    "yeniden Paylaş'a bas.")
        engel = paylasim_engeli(p, t)
        if engel:
            return engel
        anahtar = (d.kok, t["ham"]["sha256"], komut["kanal"])
        for kaynak, hedefler in _onaylanan.values():
            if kaynak == anahtar:
                for platform in komut["platformlar"]:
                    if platform in hedefler:
                        return f"{PLATFORM_AD[platform]} için aynı video başka taslakta sıraya alınıyor."
        _onaylanan[kimlik] = (anahtar, tuple(komut["platformlar"]))
    return None


def onay_birak(komut: dict) -> None:
    with _onay_k:
        _onaylanan.pop(str(komut.get("oge") or "")[len("kesit-"):], None)


def _hazirlik_isi_ac(p, komut: dict, kim: str) -> dict | None:
    kimlik = str(komut["oge"])[len("kesit-"):]
    t = depo(p).taslak(kimlik) or {}
    s = next((x for x in t.get("surumler") or [] if x.get("sha256") == komut.get("video_sha256")), None)
    if s is None:
        return None
    veri = {"oge": "kesit:" + kimlik, "taslak": kimlik, "komut": komut["id"], "mp4": s["mp4"],
            "video_sha256": komut["video_sha256"], "poster": komut.get("poster")}
    return p.komixi.is_ekle("kesit_hazirla", veri, kim, anahtar=f"kesit_hazirla:{komut['id']}")


def paylasim_onaylandi(p, komut: dict, kim: str, sonuc: dict) -> None:
    """yazma.onay çağırır: komut yazıcıya bırakıldıysa bilgisayara 'kesit_hazirla' işi açılır."""
    if komut.get("tur") == "kesit_paylas" and sonuc.get("durum") in ("tamam", "bekliyor"):
        _hazirlik_isi_ac(p, komut, kim)


def hazirliklari_uzlastir(p) -> dict:
    """Komut kuyruğa girdi ama iş açılamadan çökme olduysa işi açar; yazıcının reddettiği komutun işini düşürür
    (komixi_c.hazirliklari_uzlastir'in kesit karşılığı; aynı anahtar kopya açmaz)."""
    from . import dogrula, yazma
    m = getattr(p, "komixi", None)
    sonuc = {"eklenen": 0, "iptal": 0}
    if m is None:
        return sonuc
    ilk_isleri_uzlastir(m, depo(p))
    komutlar = [k for k in (yazma._belge(p, dogrula.KOMUT) or {}).get("komutlar") or [] if isinstance(k, dict)]
    sonuclar = yazma.komut_sonuclari(p)
    iptaller = {k.get("hedef") for k in komutlar if k.get("tur") == "komixi_iptal"}
    with m._k:
        isli = {(i.get("veri") or {}).get("komut"): i["durum"] for i in m._isler if i["tur"] == "kesit_hazirla"}
    an = datetime.now(timezone.utc)
    kuyrukta = set()
    for k in komutlar:
        kid = k.get("id")
        if k.get("tur") != "kesit_paylas" or not dogrula.HEX32.match(str(kid or "")):
            continue
        kuyrukta.add(kid)
        son = dogrula.zaman(k.get("son"))
        if kid in isli or kid in iptaller or (sonuclar.get(kid) or {}).get("durum") in komixi_c.PAYLASIM_BITTI \
                or not (son and son > an):
            continue
        if _hazirlik_isi_ac(p, k, "uzlastirma"):
            sonuc["eklenen"] += 1
    yazici = getattr(p, "yazici", None)
    for kid, durum in isli.items():
        if durum != "bekliyor" or not kid or kid in kuyrukta or yazici is None:
            continue
        if ((yazici.sonuc(kid) or {}).get("durum")) in komixi_c.YAZICI_RED:
            sonuc["iptal"] += m.komut_isini_iptal(kid)
    return sonuc


async def paylasim_iptal(request: Request):
    """"Paylaşımı iptal et": kuyruğa komixi_iptal (hedef = kesit_paylas kimliği) yazılır; yayın akışı hedefi
    yüklemeden düşürür; bilgisayarın başlamamış hazırlık işi de iptal edilir."""
    from . import app as A
    from . import dogrula, yazma
    from starlette.concurrency import run_in_threadpool
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    kimlik = request.path_params["kimlik"]
    p, d, m = request.app.state.panel, depo(request.app), _merkez(request.app)
    if not KIMLIK.match(kimlik) or d.taslak(kimlik) is None:
        return A.sayfa(request, "hata.html", {"baslik": "Taslak bulunamadı", "mesaj": "Bu taslak yok."}, 404)
    geri = _taslak_geri(kimlik)
    pay = await run_in_threadpool(paylasim_durumu, p, kimlik)
    if not pay or pay["durum"] == "iptal_istendi":
        return yazma._yonlendir(geri, {"mesaj": "İptal zaten istendi." if pay else
                                       "İptal edilecek bekleyen paylaşım yok."})
    if pay["bitti"]:
        return yazma._yonlendir(geri, {"mesaj": "Bu paylaşım zaten sonuçlandı; iptal edilecek bir şey yok."})
    return yazma._yonlendir(geri, await _iptal_yaz(request, m, kimlik, pay["komut"]))


async def _iptal_yaz(request: Request, m, kimlik: str, hk: dict) -> dict:
    """Bekleyen kesit_paylas için kuyruğa komixi_iptal yazar; yazılınca bilgisayarın hazırlık işini düşürür."""
    from . import dogrula, yazma
    from starlette.concurrency import run_in_threadpool
    an = datetime.now(timezone.utc)
    komut = {"id": secrets.token_hex(16), "tur": "komixi_iptal", "oge": oge_adi(kimlik), "dil": "tr",
             "ad": "youtube", "hedef": hk["id"], "olusturma": dogrula.iso(an),
             "son": dogrula.iso(an + timedelta(days=3)), "kim": yazma._kim(request)}
    sonuc = await yazma._yaz(request, dosya=dogrula.KOMUT, eylem="komixi_iptal", ozet=f"Kesit paylaşım iptali: {kimlik}",
                             mesaj=f"kesit iptal: {kimlik}"[:200], komut=komut, istek_id=komut["id"])
    if sonuc.get("durum") in ("tamam", "bekliyor"):
        await run_in_threadpool(m.komut_isini_iptal, hk["id"])
    return sonuc


async def _onay_bayatsa_iptal(request: Request, p, m, t: dict, yeniden: bool) -> str:
    """Onaydan sonra taslak değiştiyse onay geçersizdir: bekleyen paylaşım iptal edilir. Dönen metin mesaja eklenir."""
    from starlette.concurrency import run_in_threadpool
    pay = await run_in_threadpool(paylasim_durumu, p, t["id"])
    if not pay or pay["bitti"]:
        return ""
    hk, s = pay["komut"], etkin_surum(t) or {}
    if not yeniden and hk.get("metin_ozeti") == komixi_c.metin_ozeti(paylasim_metni(t)) \
            and hk.get("video_sha256") == s.get("sha256") \
            and paylasim_hedefi(t) == {"kanal": hk.get("kanal"), "platformlar": hk.get("platformlar")}:
        return ""
    sonuc = await _iptal_yaz(request, m, t["id"], hk)
    if sonuc.get("durum") in ("tamam", "bekliyor"):
        return " Bekleyen paylaşım iptal edildi; yeni hâlini paylaşmak için yeniden Paylaş'a bas."
    return " Bekleyen paylaşım iptal edilemedi; taslak sayfasındaki Paylaşımı iptal et düğmesini kullan."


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
        Route("/kesit/{kimlik}/paylas", girisli()(paylas), methods=["POST"]),
        Route("/kesit/{kimlik}/paylasim_iptal", girisli()(paylasim_iptal), methods=["POST"]),
        Route("/api/kesit/yukleme", girisli(api=True)(api_baslat), methods=["POST"]),
        Route("/api/kesit/yukleme/{kimlik}", girisli(api=True)(api_durum)),
        Route("/api/kesit/yukleme/{kimlik}/{no:int}", girisli(api=True)(api_parca), methods=["PUT"]),
        Route("/api/kesit/yukleme/{kimlik}/bitir", girisli(api=True)(api_bitir), methods=["POST"]),
        Route("/api/kesit/{kimlik}", girisli(api=True)(api_taslak)),
        Route("/ajan/kesit/{kimlik}/ham", ajan_ham),
        Route("/ajan/kesit/medya/{ad}", ajan_medya_koy, methods=["PUT"]),
        Route("/ajan/kesit/medya/{ad}", ajan_medya_al),
    ]
