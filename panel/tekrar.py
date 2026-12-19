"""Private, isolated repost drafts. Only final per-target approval creates delivery work.

Sources are references to measured public channel entries and immutable local ledger
snapshots. No URL is downloaded and no source record is changed. Delivery reuses the
writer/worker's hash and generation checks; draft text never enters the public queue.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
import warnings
from pathlib import Path
from datetime import timedelta

from starlette.concurrency import run_in_threadpool
from starlette.responses import Response
from starlette.routing import Route

from . import data_loader as dl, dogrula as dg, kesit, komixi_c, yazma, yayinda

HESAPLAR = {"ctrl_agame_youtube": ("ctrl-agame", "youtube"),
            "ctrl_agame_instagram": ("ctrl-agame", "instagram"),
            "komixi_youtube": ("komixi", "youtube")}
ADLAR = {"youtube": "YouTube", "instagram": "Instagram"}
KANIT_ALANLARI = ("id", "platform", "hesap", "dil", "kimlik", "durum", "dogrulandi", "gizlilik",
                   "hesap_kimligi", "video_sha256", "ham_sha256", "poster", "panel_komut", "nesil", "metin_ozeti",
                   "gorseller", "ad", "bicim", "icerik_dili", "zaman")
JPEG_AZAMI = 8 * 1024 * 1024
GORSEL_TURLERI = ("IMAGE", "CAROUSEL_ALBUM")
GONDERILMEDI = ("cakisma", "kapali", "red", "sinir")
_kilit = threading.RLock()
_iptal_aktif = set()


def _ozet(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _sha(yol):
    h = hashlib.sha256()
    with yol.open("rb") as f:
        for parca in iter(lambda: f.read(1 << 20), b""):
            h.update(parca)
    return h.hexdigest()


class Depo:
    def __init__(self, kok):
        self.kok = Path(kok)
        for ad in ("taslak", "medya", "teslim"):
            (self.kok / ad).mkdir(parents=True, exist_ok=True)

    def oku(self, kimlik):
        if not dg.HEX32.fullmatch(str(kimlik)):
            return None
        try:
            t = json.loads((self.kok / "taslak" / (kimlik + ".json")).read_text(encoding="utf-8"))
            if (isinstance(t, dict) and t.get("id") == kimlik and isinstance(t.get("kaynak"), dict)
                    and isinstance(t.get("metin"), dict) and isinstance(t.get("hedef"), dict)
                    and t.get("kaynak_ozet") == _ozet(t["kaynak"])):
                return t
        except (OSError, ValueError, TypeError):
            pass
        return None

    def yaz(self, t):
        if not dg.HEX32.fullmatch(str(t.get("id"))):
            raise dg.Hata("Taslak kimliği geçersiz.")
        eski = self.oku(t["id"])
        if eski and eski["kaynak"] != t["kaynak"]:
            raise dg.Hata("Kaynak kaydı değiştirilemez.")
        t["kaynak_ozet"] = _ozet(t["kaynak"])
        komixi_c._yaz_atomik(self.kok / "taslak" / (t["id"] + ".json"), t)

    def medya(self, ad):
        if not kesit.MEDYA_AD.fullmatch(str(ad)):
            return None
        p = self.kok / "medya" / ad
        return p if p.is_file() and not p.is_symlink() and p.resolve().parent == (self.kok / "medya").resolve() else None

    def kopyala(self, yol, sha, uzanti="mp4"):
        """Copy only an internally resolved approved file, checking the bytes again after copy."""
        if not dg.HEX64.fullmatch(str(sha)) or uzanti not in ("mp4", "jpg") or _sha(yol) != sha:
            raise dg.Hata("Medya özeti doğrulanamadı; yeni video yükleyin.")
        ad = sha + "." + uzanti
        hedef = self.kok / "medya" / ad
        gecici = hedef.with_name("." + secrets.token_hex(16) + ".tmp")
        try:
            shutil.copyfile(yol, gecici)
            if _sha(gecici) != sha:
                raise dg.Hata("Video kopyalanırken değişti; yeniden deneyin.")
            os.replace(gecici, hedef)
        finally:
            gecici.unlink(missing_ok=True)
        return ad


def depo(p):
    with _kilit:
        if not hasattr(p, "tekrar_depo"):
            p.tekrar_depo = Depo(p.veri_klasor / "tekrar")
        return p.tekrar_depo


def _yerel_medya(p, sha, uzanti="mp4"):
    """No caller-supplied URL/path: hash names in the two approved media stores only."""
    if not dg.HEX64.fullmatch(str(sha)):
        return None
    ad = sha + "." + uzanti
    for kok in (kesit.depo(p).kok / "medya", p.komixi.medya):
        yol = kok / ad
        if yol.is_file() and not yol.is_symlink() and yol.resolve().parent == kok.resolve() and _sha(yol) == sha:
            return yol
    return None


def _kayitlar(p):
    return dg.yayin_belge(p.kok, dg.DEFTER, {})


def gorsel_acik():
    return os.getenv("PANEL_IG_GORSEL_V1") == "1"


def _gorsel_turu(oge):
    tur = oge.get("tur", "VIDEO")
    if tur not in (*GORSEL_TURLERI, "VIDEO"):
        raise dg.Hata("Kaynak medya türü doğrulanamadı.")
    cocuklar = oge.get("cocuklar", [])
    if tur == "CAROUSEL_ALBUM":
        if isinstance(cocuklar, list) and len(cocuklar) > 10:
            raise dg.Hata("Bu albüm 10'dan fazla görsel içeriyor; en fazla 10 JPEG destekleniyor.")
        if (oge.get("album_durumu") != "tamam" or not isinstance(cocuklar, list) or not 2 <= len(cocuklar) <= 10
                or any(not isinstance(c, dict) or c.get("tur") != "IMAGE"
                       or not re.fullmatch(r"[0-9]{1,30}", str(c.get("id", ""))) for c in cocuklar)
                or len({c["id"] for c in cocuklar}) != len(cocuklar)):
            raise dg.Hata("Albümün sıralı JPEG görselleri doğrulanamadı.")
    elif cocuklar:
        raise dg.Hata("Kaynak medya sırası doğrulanamadı.")
    return tur, [{"id": c["id"], "tur": c["tur"]} for c in cocuklar]


def _jpeg_bilgi(govde):
    """Decode bounded JPEG bytes without transcoding the reusable original."""
    from PIL import Image
    if not isinstance(govde, bytes) or not 0 < len(govde) <= JPEG_AZAMI:
        raise dg.Hata("Her JPEG dosyası en fazla 8 MB olabilir.")
    if not govde.startswith(b"\xff\xd8") or not govde.endswith(b"\xff\xd9"):
        raise dg.Hata("Yalnızca eksiksiz JPEG dosyaları kullanılabilir.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(govde)) as im:
                w, h = im.size
                if (im.format != "JPEG" or im.mode not in ("RGB", "L") or w * h > 20_000_000
                        or not 320 <= w <= 1440 or not .8 <= w / h <= 1.91
                        or im.getexif().get(274, 1) != 1):
                    raise ValueError()
                im.verify()
            with Image.open(io.BytesIO(govde)) as im:
                im.load()
        return {"genislik": w, "yukseklik": h}
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise dg.Hata("Geçerli bir JPEG seçin: genişlik 320–1440 piksel, oran 4:5–1,91:1 olmalı; döndürme bilgisini önce uygulayın.") from exc


def _gorsel_kaydet(p, govde):
    bilgi = _jpeg_bilgi(govde)
    sha = hashlib.sha256(govde).hexdigest()
    ad = sha + ".jpg"
    yol = depo(p).kok / "medya" / ad
    if yol.exists() and (yol.is_symlink() or _sha(yol) != sha):
        raise dg.Hata("Görsel deposu doğrulanamadı.")
    if not yol.exists():
        gecici = yol.with_name("." + secrets.token_hex(16) + ".tmp")
        try:
            gecici.write_bytes(govde)
            os.replace(gecici, yol)
        finally:
            gecici.unlink(missing_ok=True)
    return {"ad": ad, "sha256": sha, "orijinal_ad": ad, "orijinal_sha256": sha,
            "ayar": {"metin": "", "font": "", "boyut": 36, "renk": "#FFFFFF", "konum": "alt"}, **bilgi}


def _tarihsel_kart(p, r):
    """Read the card from the repository snapshot at publication time, never today's file."""
    oid, dil, an = r.get("id"), r.get("icerik_dili"), dg.zaman(r.get("zaman"))
    if (not isinstance(oid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", oid)
            or dil not in ("tr", "en", "de", "fr", "es", "pt", "it", "ru", "ar", "ja", "ko", "zh") or not an):
        raise dg.Hata("Tarihsel görselin dili veya yayın zamanı doğrulanamadı; JPEG yükleyin.")
    # Same path contract as tools.sosyal_derle.kart_ad(id, icerik_dili, 'ig').
    # tools/ is deliberately absent from the panel deployment image.
    yol = f"kart/{oid}-{dil}-ig.jpg"
    arsiv = os.getenv("PANEL_KART_ARSIVI", "")
    kok = Path(arsiv) if arsiv else p.kok
    if not kok.is_absolute() or not kok.is_dir():
        raise dg.Hata("Yerel görsel arşivi bulunamadı; JPEG yükleyin.")
    def git(*args):
        # A mounted local archive is optional. Never trigger a promisor/lazy fetch.
        env = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"}
        r = subprocess.run(["git", "-c", "protocol.allow=never", "-C", str(kok), *args],
                           capture_output=True, timeout=15, env=env)
        if r.returncode:
            raise dg.Hata("Yayın tarihindeki görsel arşivde bulunamadı; JPEG yükleyin.")
        return r.stdout
    try:
        commit = git("rev-list", "-1", "--before=" + dg.iso(an), "HEAD").decode("ascii").strip()
        if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
            raise dg.Hata("Yayın tarihindeki görsel arşivde bulunamadı; JPEG yükleyin.")
        blob = git("rev-parse", commit + ":" + yol).decode("ascii").strip()
        if not re.fullmatch(r"[0-9a-f]{40,64}", blob) or int(git("cat-file", "-s", blob)) > JPEG_AZAMI:
            raise dg.Hata("Tarihsel görsel doğrulanamadı; JPEG yükleyin.")
        govde = git("cat-file", "blob", blob)
        row = _gorsel_kaydet(p, govde)
        return row, {"commit": commit, "blob": blob, "yol": yol, "sha256": row["sha256"], "zaman": r["zaman"]}
    except (OSError, subprocess.TimeoutExpired, UnicodeError, ValueError) as exc:
        raise dg.Hata("Tarihsel görsel arşivine erişilemedi; JPEG yükleyin.") from exc


def _kaynak_bul(p, hesap, kimlik):
    if hesap not in HESAPLAR or not isinstance(kimlik, str) or not 0 < len(kimlik) <= 64:
        raise dg.Hata("Yayın bulunamadı.")
    h = yayinda._hesap(p, hesap)
    aday = [o for o in h.get("ogeler", []) if isinstance(o, dict) and o.get("kimlik") == kimlik]
    if len(aday) != 1:
        raise dg.Hata("Yayın listede doğrulanamadı; listeyi yenileyin.")
    oge = aday[0]
    tur, cocuklar = _gorsel_turu(oge) if hesap.endswith("instagram") else ("VIDEO", [])
    if tur in GORSEL_TURLERI and not gorsel_acik():
        raise dg.Hata("Görsel paylaşımı henüz etkin değil.")
    # Instagram channel lists are measured from the authenticated account's published media endpoint.
    public = oge.get("gorunurluk") == "public" and h.get("durum") in ("tamam", "kismi")
    if hesap.endswith("instagram"):
        public = public and h.get("durum") == "tamam" and bool(re.fullmatch(r"[0-9]{1,30}", kimlik))
    if not public or not dl._olcum_taze(dg.zaman(h.get("guncelleme"))):
        raise dg.Hata("Yayının herkese açık olduğu doğrulanamadı.")
    kanal, platform = HESAPLAR[hesap]
    dil = "klip" if kanal == "komixi" else "tr"
    hedef = {"tur": "kesit_paylas", "kanal": kanal, "platformlar": [platform]}
    dg.hedef_dondur(hedef, dg.yayin_belge(p.kok, dg.AYAR))
    hesap_kimligi = hedef["hesaplar"][platform]
    katalog_hesabi = h.get("kanal_kimligi") if platform == "youtube" else h.get("hesap_kimligi")
    if not isinstance(katalog_hesabi, str) or katalog_hesabi != hesap_kimligi:
        raise dg.Hata("Kaynağın hesap kimliği doğrulanamadı.")
    kayitlar = [(key, {a: r[a] for a in KANIT_ALANLARI if a in r}) for key, r in _kayitlar(p).items() if isinstance(r, dict)
                and r.get("kimlik") == kimlik and r.get("platform") == platform
                and r.get("durum") == "tamam" and not r.get("gizli") and r.get("dogrulandi") is True
                and r.get("gizlilik") == "public" and r.get("hesap") == dil and r.get("dil") == dil
                and r.get("hesap_kimligi") == hesap_kimligi and isinstance(key, str)
                and len(key.split("|")) == 4 and key.split("|")[1:3] == [dil, platform]
                and key.split("|")[0] in (r.get("id"), str(r.get("id")) + "@" + str(r.get("panel_komut")))
                and dg.HEX64.fullmatch(str(r.get("video_sha256", "")))
                and dg.HEX32.fullmatch(str(r.get("panel_komut", ""))) and type(r.get("nesil")) is int and r["nesil"] > 0]
    kayit = kayitlar[0] if len(kayitlar) == 1 else (None, {})
    if tur in GORSEL_TURLERI:
        # The authenticated catalog establishes current ownership/public visibility. A
        # unique ledger association supplies provenance; arbitrary same-ID records do not.
        ilgili = [(key, r) for key, r in _kayitlar(p).items() if isinstance(r, dict)
                  and r.get("kimlik") == kimlik and r.get("platform") == "instagram"]
        kayit = (None, {})
        if len(ilgili) == 1:
            key, r = ilgili[0]
            parcalar = key.split("|") if isinstance(key, str) else []
            if (len(parcalar) == 4 and parcalar[1:3] == [dil, "instagram"]
                    and parcalar[0] in (r.get("id"), str(r.get("id")) + "@" + str(r.get("panel_komut")))
                    and r.get("durum") == "tamam" and r.get("dil") == dil
                    and r.get("hesap", dil) == dil and not r.get("gizli")
                    and r.get("gizlilik", "public") == "public"
                    and r.get("hesap_kimligi", hesap_kimligi) == hesap_kimligi):
                kayit = (key, {a: r[a] for a in KANIT_ALANLARI if a in r})
    url = "https://www.youtube.com/watch?v=" + kimlik if platform == "youtube" else ""
    if platform == "instagram":
        from urllib.parse import urlsplit
        u = urlsplit(str(oge.get("url") or ""))
        if u.scheme == "https" and u.netloc in ("www.instagram.com", "instagram.com") and re.fullmatch(r"/(?:p|reel)/[A-Za-z0-9_-]+/?", u.path):
            url = "https://www.instagram.com" + u.path
    return {"hesap": hesap, "hesap_kimligi": hesap_kimligi, "platform": platform, "dil": dil,
            "kimlik": kimlik, "url": url, "baslik": oge.get("baslik", ""),
            "olcum": h.get("guncelleme"), "gorunurluk": "public", "defter_anahtar": kayit[0],
            "kayit": copy.deepcopy(kayit[1]), "durum": "dogrulandi", "tur": tur, "cocuklar": cocuklar}, oge


def kaynak_acik(p, hesap, kimlik):
    try:
        _kaynak_bul(p, hesap, kimlik)
        return True
    except dg.Hata:
        return False


def yeni(p, hesap, kimlik):
    kaynak, oge = _kaynak_bul(p, hesap, kimlik)
    kanal, platform = HESAPLAR[hesap]
    metin = {"baslik": str(oge.get("baslik") or ""), "aciklama": str(oge.get("aciklama") or ""),
             "etiketler": copy.deepcopy(oge.get("etiketler") or [])}
    if hesap == yayinda.YT:
        son = yayinda._guncel_metin(p, {**oge, "etiketler": metin["etiketler"]}, yayinda.islemler(p), yayinda._hesap(p, hesap))
        metin.update(son)
    t = {"id": secrets.token_hex(16), "kaynak": kaynak, "metin": metin,
         "hedef": {"kanal": kanal, "platformlar": [platform]}, "medya": None, "surum": 1,
         "olusturma": dg.iso(dg.simdi()), "onaylar": {}, "hata": "Kaynak video sunucuda bulunamadı; yerine yeni video yükleyin."}
    if kaynak["tur"] in GORSEL_TURLERI:
        t["medya_turu"] = "gorsel"
        t["gorsel_adet"] = len(kaynak["cocuklar"]) if kaynak["tur"] == "CAROUSEL_ALBUM" else 1
        t["hata"] = "Kaynak JPEG sunucuda doğrulanamadı; yerine JPEG yükleyin."
        r = kaynak["kayit"]
        shas = r.get("gorseller")
        try:
            if (r.get("dogrulandi") is True and r.get("gizlilik") == "public"
                    and r.get("hesap_kimligi") == kaynak["hesap_kimligi"]
                    and dg.HEX32.fullmatch(str(r.get("panel_komut", ""))) and type(r.get("nesil")) is int and r["nesil"] > 0
                    and r.get("ad") == ("instagram_gorsel" if t["gorsel_adet"] == 1 else "instagram_album")
                    and isinstance(shas, list) and len(shas) == t["gorsel_adet"]
                    and all(isinstance(s, str) and dg.HEX64.fullmatch(s) for s in shas)
                    and dg.gorsel_ozeti(shas) == r.get("video_sha256")):
                rows = []
                for sha in shas:
                    yol = _yerel_medya(p, sha, "jpg")
                    if not yol or yol.stat().st_size > JPEG_AZAMI:
                        raise dg.Hata("Doğrulanmış kaynak JPEG bulunamadı; yerine JPEG yükleyin.")
                    rows.append(_gorsel_kaydet(p, yol.read_bytes()))
                t["medya"] = {"gorseller": rows, "sha256": dg.gorsel_ozeti(shas), "kaynak": "orijinal"}
                kaynak["gorsel_kanit"] = {"tur": "dogrulanmis", "gorseller": shas}
            elif (r and t["gorsel_adet"] == 1 and not r.get("panel_komut")
                  and r.get("dogrulandi") is not False and r.get("bicim") == "gorsel"):
                row, proof = _tarihsel_kart(p, r)
                kaynak["gorsel_kanit"] = {"tur": "tarihsel", **proof}
                t["medya"] = {"gorseller": [row], "sha256": dg.gorsel_ozeti([row["sha256"]]), "kaynak": "tarihsel"}
            if t["medya"]:
                t["hata"] = ""
        except dg.Hata as exc:
            t["hata"] = str(exc)
        depo(p).yaz(t)
        return t
    r = kaynak["kayit"]
    sha = r.get("video_sha256") if r.get("dogrulandi") is True and r.get("gizlilik") == "public" else None
    yol = _yerel_medya(p, sha)
    if yol:
        try:
            bilgi = kesit.ffprobe_oku(yol)
            if float(bilgi["sure"]) > kesit.KESIT_EN_COK:
                raise dg.Hata("Video Shorts/Reels sınırını aşıyor; yerine kısa video yükleyin.")
            t["medya"] = {"ad": depo(p).kopyala(yol, sha), "sha256": sha, "kaynak": "orijinal", **bilgi}
            kaynak["medya_sha256"] = sha
            poster = kaynak["kayit"].get("poster")
            if isinstance(poster, str) and dg.KESIT_POSTER.fullmatch(poster):
                kapak = _yerel_medya(p, poster[:-4], "jpg")
                if kapak:
                    t["medya"]["poster"] = depo(p).kopyala(kapak, poster[:-4], "jpg")
            t["hata"] = ""
        except (dg.Hata, kesit.KesitHatasi) as exc:
            t["hata"] = str(exc) if isinstance(exc, dg.Hata) else exc.mesaj
    depo(p).yaz(t)
    return t


def rev(t):
    return _ozet(t)


def _yenile(p, kimlik, beklenen):
    t = depo(p).oku(kimlik)
    if not t:
        raise dg.Hata("Taslak bulunamadı.")
    if beklenen != rev(t):
        raise dg.Hata("Taslak değişti. Sayfayı yenileyip yeni hâlini kontrol edin.")
    return t


def kaydet(p, kimlik, beklenen, metin, platformlar):
    with _kilit:
        t = _yenile(p, kimlik, beklenen)
        izinli = dg.KESIT_KANALLARI[t["hedef"]["kanal"]]
        if t.get("medya_turu") == "gorsel":
            izinli = ["instagram"]
        if not platformlar or len(platformlar) != len(set(platformlar)) or any(x not in izinli for x in platformlar):
            raise dg.Hata("Paylaşım hedefi geçersiz.")
        test = {"baslik": metin.get("baslik"), "aciklama": metin.get("aciklama"), "etiketler": metin.get("etiketler")}
        if (not isinstance(test["baslik"], str) or not isinstance(test["aciklama"], str)
                or not isinstance(test["etiketler"], list) or any(not isinstance(e, str) for e in test["etiketler"])):
            raise dg.Hata("Başlık, açıklama veya etiketler geçersiz.")
        for platform in platformlar:
            _hedef_metni(test, platform)
        t["metin"], t["hedef"]["platformlar"] = test, platformlar
        t["surum"] += 1
        depo(p).yaz(t)
        return t


def degistir(p, kimlik, beklenen, kesit_id):
    """A completed uploaded/processed draft, never an arbitrary path or URL."""
    with _kilit:
        t = _yenile(p, kimlik, beklenen)
        if t.get("medya_turu") == "gorsel":
            raise dg.Hata("Bu taslak için JPEG görsel yükleyin.")
        s = kesit.depo(p).taslak(kesit_id)
        v = kesit.etkin_surum(s) if s else None
        if (not s or s.get("tekrar_kaynagi") or s.get("durum") != "duzenle" or not v
                or kesit.yazi_bayat(s) or float(v.get("sure") or 0) <= 0 or float(v["sure"]) > kesit.KESIT_EN_COK):
            raise dg.Hata("Önce yeni videoyu yükleyip güncel önizlemesini hazırlayın.")
        yol = kesit.depo(p).medya_yol(v.get("mp4"))
        if not yol or yol.is_symlink() or yol.resolve().parent != (kesit.depo(p).kok / "medya").resolve():
            raise dg.Hata("Yeni video bulunamadı; yeniden yükleyin.")
        bilgi = kesit.ffprobe_oku(yol)
        if float(bilgi["sure"]) > kesit.KESIT_EN_COK:
            raise dg.Hata("Yeni video süre sınırını aşıyor.")
        ad = depo(p).kopyala(yol, v["sha256"])
        t["medya"] = {"ad": ad, "sha256": v["sha256"], "kaynak": "degistirme", **bilgi}
        if v.get("poster"):
            poster = kesit.depo(p).medya_yol(v["poster"])
            if poster and not poster.is_symlink() and poster.resolve().parent == (kesit.depo(p).kok / "medya").resolve() and dg.KESIT_POSTER.fullmatch(v["poster"]):
                t["medya"]["poster"] = depo(p).kopyala(poster, v["poster"][:-4], "jpg")
        t["surum"] += 1
        t["hata"] = ""
        depo(p).yaz(t)
        return t


def _son_basari(p, k, platform):
    candidates = [r for r in _kayitlar(p).values() if isinstance(r, dict)
                  and r.get("video_sha256") == k["video_sha256"] and r.get("platform") == platform
                  and r.get("hesap_kimligi") == k["hesaplar"][platform]
                  and r.get("durum") == "tamam" and r.get("dogrulandi") is True
                  and r.get("gizlilik") == "public" and type(r.get("nesil")) is int
                  and dg.HEX32.fullmatch(str(r.get("panel_komut", "")))]
    if not candidates:
        return None
    return max(candidates, key=lambda r: r["nesil"])


def _hedef_metni(metin, platform):
    m = ({"baslik": "", "aciklama": metin["aciklama"], "etiketler": []}
         if platform == "instagram" else copy.deepcopy(metin))
    hatalar = dg.kesit_metin_hatalari(m, [platform])
    if hatalar:
        raise dg.Hata(" ".join(hatalar))
    return m


def _kaynak_dogrula(p, t):
    kaynak, _ = _kaynak_bul(p, t["kaynak"]["hesap"], t["kaynak"]["kimlik"])
    onceki = t["kaynak"]
    if (any(kaynak.get(a) != onceki.get(a) for a in ("hesap", "hesap_kimligi", "platform", "dil", "kimlik", "tur", "cocuklar"))
            or (onceki.get("kayit") and any(kaynak.get(a) != onceki.get(a) for a in ("defter_anahtar", "kayit")))):
        raise dg.Hata("Kaynak yayın kanıtı değişti; listeden yeni taslak açın.")


def _gorseller_dogrula(p, t):
    m = t.get("medya") or {}
    rows = m.get("gorseller")
    if not isinstance(rows, list) or len(rows) != t.get("gorsel_adet") or not 1 <= len(rows) <= 10:
        raise dg.Hata("Kaynak JPEG bulunamadı; sıralı görselleri yükleyin.")
    shas = []
    for row in rows:
        yol = depo(p).medya(row.get("ad"))
        if (not yol or row.get("ad") != str(row.get("sha256")) + ".jpg"
                or yol.stat().st_size > JPEG_AZAMI or _sha(yol) != row.get("sha256")):
            raise dg.Hata("Görsel değişti; JPEG dosyalarını yeniden yükleyin.")
        _jpeg_bilgi(yol.read_bytes())
        shas.append(row["sha256"])
    if dg.gorsel_ozeti(shas) != m.get("sha256"):
        raise dg.Hata("Görsel sırası değişti; yeni önizleme gerekli.")


def gorsel_yukle(p, kid, beklenen, dosyalar):
    """Only bounded uploaded JPEG bytes, in the explicitly selected order."""
    with _kilit:
        t = _yenile(p, kid, beklenen)
        _kaynak_dogrula(p, t)
        if (t.get("medya_turu") != "gorsel" or not isinstance(dosyalar, list)
                or len(dosyalar) != t["gorsel_adet"]):
            raise dg.Hata("Kaynakla aynı sayıda sıralı JPEG yükleyin.")
        # Validate all members before saving any draft mutation.
        for govde in dosyalar:
            _jpeg_bilgi(govde)
        rows = [_gorsel_kaydet(p, govde) for govde in dosyalar]
        t["medya"] = {"gorseller": rows, "sha256": dg.gorsel_ozeti([r["sha256"] for r in rows]), "kaynak": "degistirme"}
        t["hata"], t["surum"] = "", t["surum"] + 1
        depo(p).yaz(t)
        return t


def gorsel_duzenle(p, kid, beklenen, sira, ayar):
    from PIL import Image, ImageDraw, ImageFont
    with _kilit:
        t = _yenile(p, kid, beklenen)
        _kaynak_dogrula(p, t)
        if t.get("medya_turu") != "gorsel" or type(sira) is not int or not 0 <= sira < t.get("gorsel_adet", 0):
            raise dg.Hata("Görsel sırası geçersiz.")
        _gorseller_dogrula(p, t)
        row = t["medya"]["gorseller"][sira]
        metin = ayar.get("metin")
        if not isinstance(metin, str) or len(metin) > 500 or len(metin.splitlines()) > 8 or any(ord(c) < 32 and c != "\n" for c in metin):
            raise dg.Hata("Görsel yazısı en fazla 500 karakter ve 8 satır olabilir.")
        orijinal = depo(p).medya(row["orijinal_ad"])
        if not orijinal or _sha(orijinal) != row["orijinal_sha256"]:
            raise dg.Hata("Orijinal görsel doğrulanamadı; JPEG dosyalarını yeniden yükleyin.")
        _jpeg_bilgi(orijinal.read_bytes())
        try:
            boyut = int(ayar.get("boyut", 36))
        except (TypeError, ValueError):
            boyut = 0
        renk, konum = ayar.get("renk"), ayar.get("konum")
        if not 16 <= boyut <= 96 or renk not in ("#FFFFFF", "#000000") or konum not in ("ust", "orta", "alt"):
            raise dg.Hata("Yazı boyutu, rengi veya konumu geçersiz.")
        yeni = _gorsel_kaydet(p, orijinal.read_bytes())
        if metin:
            font = next((f for f in kesit.yazi_tipleri(p)[0] if f["kimlik"] == ayar.get("font")), None)
            if not font:
                raise dg.Hata("Türkçe harfleri destekleyen bir yazı tipi seçin.")
            try:
                from fontTools.ttLib import TTFont
                with TTFont(font["yol"]) as tf:
                    # Convert validated packaged WOFF fonts for Pillow, entirely in memory.
                    tf.flavor = None
                    fb = io.BytesIO()
                    tf.save(fb)
                ft = ImageFont.truetype(io.BytesIO(fb.getvalue()), boyut)
                with Image.open(orijinal) as src:
                    im = src.convert("RGB")
                draw = ImageDraw.Draw(im)
                box = draw.multiline_textbbox((0, 0), metin, font=ft, spacing=8, align="center", stroke_width=2)
                tw, th = box[2] - box[0], box[3] - box[1]
                if tw > im.width - 32 or th > im.height - 32:
                    raise dg.Hata("Yazı görsele sığmıyor; satırları kısaltın veya yazı boyutunu küçültün.")
                y = {"ust": 16, "orta": (im.height - th) // 2, "alt": im.height - th - 16}[konum]
                draw.multiline_text(((im.width - tw) // 2 - box[0], y - box[1]), metin, font=ft, fill=renk,
                                    stroke_width=2, stroke_fill="#000000" if renk == "#FFFFFF" else "#FFFFFF", spacing=8, align="center")
                out = io.BytesIO()
                im.save(out, "JPEG", quality=95)
                yeni = _gorsel_kaydet(p, out.getvalue())
            except (OSError, ValueError) as exc:
                raise dg.Hata("Yazı tipi uygulanamadı; başka bir sunulan yazı tipi seçin.") from exc
        yeni.update(orijinal_ad=row["orijinal_ad"], orijinal_sha256=row["orijinal_sha256"],
                    ayar={"metin": metin, "font": ayar.get("font", ""), "boyut": boyut, "renk": renk, "konum": konum})
        t["medya"]["gorseller"][sira] = yeni
        t["medya"]["sha256"] = dg.gorsel_ozeti([r["sha256"] for r in t["medya"]["gorseller"]])
        t["surum"] += 1
        depo(p).yaz(t)
        return t


def _gorsel_baglam(t):
    rows = []
    for i, r in enumerate((t.get("medya") or {}).get("gorseller", [])):
        def url(sha, original=False):
            return f"/tekrar/{t['id']}/gorsel/{i}?rev={rev(t)}&sha256={sha}&orijinal={int(original)}"
        rows.append({"sira": i, "ad": f"Görsel {i + 1}", "orijinal_url": url(r["orijinal_sha256"], True),
                     "duzenlenmis_url": url(r["sha256"]), "medya_url": url(r["sha256"]),
                     "genislik": r["genislik"], "yukseklik": r["yukseklik"], "ayar": copy.deepcopy(r["ayar"]),
                     "duzenlendi": r["sha256"] != r["orijinal_sha256"]})
    tarihsel = (t.get("medya") or {}).get("kaynak") == "tarihsel"
    return {"gorseller": rows, "gorsel_adet": t.get("gorsel_adet", 0), "gorsel_ozellik_acik": gorsel_acik(),
            "gorsel_tarihsel": tarihsel,
            "gorsel_aciklama": ("Yayın tarihindeki arşiv kartı. Instagram'da yayımlanan dosyayla birebir aynı olduğu kanıtlanmış değildir." if tarihsel else ""),
            "gorsel_yukleme_adresi": f"/tekrar/{t['id']}/gorsel/yukle", "gorsel_duzenleme_adresi": f"/tekrar/{t['id']}/gorsel/duzenle"}


def _hesap_adi(t, platform):
    return ("Komixi" if t["hedef"]["kanal"] == "komixi" else "CTRL+A GAME") + " · " + ADLAR[platform]


def komut_hazirla(p, t, platform):
    _kaynak_dogrula(p, t)
    if platform not in t["hedef"]["platformlar"]:
        raise dg.Hata("Bu hedef taslakta seçili değil.")
    m = t.get("medya") or {}
    gorsel = t.get("medya_turu") == "gorsel"
    if gorsel:
        if platform != "instagram" or not gorsel_acik():
            raise dg.Hata("Bu görsel yalnız Instagram'a paylaşılabilir.")
        _gorseller_dogrula(p, t)
    else:
        yol = depo(p).medya(m.get("ad"))
        if not yol or _sha(yol) != m.get("sha256"):
            raise dg.Hata("Kaynak video bulunamadı veya değişti; yerine yeni video yükleyin.")
    if not gorsel and platform == "instagram" and not m.get("poster"):
        raise dg.Hata("Instagram için kapak gerekli. Yeni videoyu Kesit ekranında hazırlayıp seçin.")
    metin = _hedef_metni(t["metin"], platform)
    k = {"id": secrets.token_hex(16), "tur": "kesit_paylas", "oge": "kesit-" + secrets.token_hex(16),
         "dil": "tr", "ad": "youtube" if platform == "youtube" else "instagram_reel",
         "kanal": t["hedef"]["kanal"], "platformlar": [platform], "kip": "paylas", "metin": metin,
         "metin_ozeti": dg._metin_ozeti(metin), "video_sha256": m["sha256"], "ham_sha256": m["sha256"], "surum_no": t["surum"]}
    if m.get("poster"):
        k["poster"] = m["poster"]
    if gorsel:
        k["ad"] = "instagram_gorsel" if t["gorsel_adet"] == 1 else "instagram_album"
        k["gorseller"] = [r["sha256"] for r in m["gorseller"]]
    dg.hedef_dondur(k, dg.yayin_belge(p.kok, dg.AYAR))
    son = _son_basari(p, k, platform)
    if son:
        k["tekrar"] = dg.tekrar_izni(k, son["panel_komut"], son["nesil"] + 1, secrets.token_hex(16))
    engel = komixi_c.yayin_engeli(p, k)
    if engel:
        raise dg.Hata(engel)
    # The local receipts also cover the writer's replication delay and process restart.
    for kid, r in t.get("onaylar", {}).items():
        if r["platform"] == platform:
            durum = _onay_durumu(p, kid, r)
            if durum not in ("iptal", "gonderilmedi", "suresi_doldu"):
                raise dg.Hata("Bu hedef için önceki paylaşımın sonucunu kontrol edin; yeniden paylaşmak için yeni taslak açın.")
    return k


def _onay_durumu(p, kid, r):
    s = yazma.komut_sonuclari(p).get(kid, {})
    hedef = (s.get("hedefler") or {}).get(r["platform"], s.get("durum"))
    durum = (hedef.get("durum") if isinstance(hedef, dict) else hedef)
    if durum in komixi_c.PAYLASIM_BITTI:
        return durum
    # Only a definitive writer rejection proves that no publication command was queued.
    if _yazici_durumu(p, kid) in GONDERILMEDI:
        return "gonderilmedi"
    if r.get("iptal_veriliyor") or r.get("iptal_istek"):
        reddedildi = (r.get("iptal_durum") == "gonderilmedi"
                      or _yazici_durumu(p, r.get("iptal_istek", "")) in GONDERILMEDI)
        if r.get("iptal_belirsiz") or not reddedildi or (kid, r.get("iptal_istek")) in _iptal_aktif:
            return "iptal_istendi"
    if (r.get("komut") or {}).get("ad") in dg.IG_GORSEL_ADLARI:
        frozen = kesit.depo(p).taslak(r.get("teslim", ""))
        if frozen:
            try:
                _kaynak_dogrula(p, frozen)
            except dg.Hata:
                return "kaynak_bekliyor"
        m = getattr(p, "komixi", None)
        if m:
            jobs = m.isler("kesit:" + r.get("teslim", ""), 60)
            job = next((j for j in jobs if j.get("tur") == "kesit_hazirla" and (j.get("veri") or {}).get("komut") == kid), None)
            if job and job.get("durum") == "hata":
                return "hazirlik_hatasi"
            if not job or job.get("durum") in ("bekliyor", "calisiyor"):
                return "hazirlaniyor"
    return durum or r.get("durum", "bekliyor")


def _yazici_durumu(p, kid):
    if getattr(p, "denetim", None):
        try:
            audit = p.denetim.bul(kid)
            if audit and audit.get("durum") in GONDERILMEDI:
                return audit["durum"]
        except (OSError, sqlite3.Error):
            pass
    if getattr(p, "yazici", None):
        try:
            sonuc = p.yazici.sonuc(kid)
            if isinstance(sonuc, dict):
                return sonuc.get("durum")
        except (OSError, ValueError):
            pass
    return None


def _iptal_hedefi(p, t, kid):
    r = t.get("onaylar", {}).get(kid)
    if not r or (kid, r.get("iptal_istek")) in _iptal_aktif:
        return None
    durum = _onay_durumu(p, kid, r)
    if durum not in ("belirsiz", "bekliyor", "isleniyor", "hazirlaniyor", "hazirlik_hatasi", "kaynak_bekliyor", "iptal_istendi"):
        return None
    if durum == "iptal_istendi" and (not r.get("iptal_komut")
            or r.get("iptal_durum") not in ("hazir", "belirsiz", "gonderilmedi")
            or _yazici_durumu(p, r.get("iptal_istek", "")) in ("tamam", "degisiklik_yok")):
        return None
    k = r.get("komut") or {}
    frozen = kesit.depo(p).taslak(r.get("teslim", ""))
    if (k.get("id") != kid or not frozen or frozen.get("tekrar_kaynagi") != t["id"]
            or k.get("oge") != "kesit-" + frozen["id"] or k.get("video_sha256") != r.get("sha256")):
        return None
    return k


def _medya_url(t):
    return "/tekrar/" + t["id"] + "/medya?sha256=" + t["medya"]["sha256"] + "&rev=" + rev(t) if t.get("medya") and t.get("medya_turu") != "gorsel" else ""


def _oturum(request):
    from . import app as A
    return hashlib.sha256((request.cookies.get(A.CEREZ) or "").encode()).hexdigest()


def _onizleme(request, kid, beklenen, platform):
    with _kilit:
        p = request.app.state.panel
        t = _yenile(p, kid, beklenen)
        k = komut_hazirla(p, t, platform)
        previews = getattr(p, "tekrar_onizlemeler", {})
        p.tekrar_onizlemeler = previews
        an = time.monotonic()
        for token in list(previews):
            if an - previews[token]["an"] > yazma.ONIZLEME_SURE:
                del previews[token]
        while len(previews) >= 100:
            del previews[next(iter(previews))]
        token = secrets.token_urlsafe(24)
        previews[token] = {"tekrar": kid, "rev": rev(t), "komut": k, "an": an, "oturum": _oturum(request)}
        return t, k, token


def _onay_hazirla(request, kid, token):
    with _kilit:
        p = request.app.state.panel
        o = getattr(p, "tekrar_onizlemeler", {}).pop(token, None)
        if (not o or o.get("tekrar") != kid or o.get("oturum") != _oturum(request)
                or time.monotonic() - o["an"] > yazma.ONIZLEME_SURE):
            raise dg.Hata("Önizlemenin süresi doldu. Yeniden Paylaş'a basın.")
        k = o["komut"]
        t = _yenile(p, kid, o["rev"])
        test = komut_hazirla(p, t, k["platformlar"][0])
        if any(test.get(a) != k.get(a) for a in ("video_sha256", "metin_ozeti", "hesaplar", "gizlilik", "platformlar", "poster", "ad", "gorseller")):
            raise dg.Hata("Video, metin veya hedef değişti; yeni önizleme gerekli.")
        if any((test.get("tekrar") or {}).get(a) != (k.get("tekrar") or {}).get(a) for a in ("onceki", "nesil")):
            raise dg.Hata("Son başarılı yayın değişti; yeniden onaylayın.")
        engel = komixi_c.yayin_engeli(p, k)
        if engel:
            raise dg.Hata(engel)
        an = dg.simdi()
        k.update(olusturma=dg.iso(an), son=dg.iso(an + dg.KOMUT_SURESI), kim=yazma._kim(request))
        hatalar = dg.komut_hatasi(k, yeni=True)
        if hatalar:
            raise dg.Hata(" ".join(hatalar))
        frozen = _dondur(p, t, k)
        t["onaylar"][k["id"]] = {"platform": k["platformlar"][0], "sha256": k["video_sha256"], "durum": "belirsiz",
                                  "teslim": frozen["id"], "komut": copy.deepcopy(k)}
        depo(p).yaz(t)
        return k


def _dondur(p, t, k):
    """Read-only delivery snapshot: its fresh ID is independent of the editable draft and source."""
    d, m = kesit.depo(p), t["medya"]
    kid = k["oge"][len("kesit-"):]
    if t.get("medya_turu") == "gorsel":
        _gorseller_dogrula(p, t)
        rows = copy.deepcopy(m["gorseller"])
        frozen = {"id": kid, "durum": "tekrar_dondurulmus", "tekrar_kaynagi": t["id"],
                  "medya_turu": "gorsel", "kaynak": copy.deepcopy(t["kaynak"]),
                  "hedef": {"kanal": k["kanal"], "platformlar": ["instagram"]},
                  "metin": {**k["metin"], "kanca": ""}, "metin_elle": True, "etkin_surum": 1,
                  "meta": {"kanal": k["kanal"], "platformlar": ["instagram"]},
                  "surumler": [{"no": 1, "sha256": m["sha256"], "gorseller": [r["sha256"] for r in rows],
                                "zaman": dg.iso(dg.simdi())}], "gorseller": rows}
        for row in rows:
            yol = depo(p).medya(row["ad"])
            hedef = d.kok / "medya" / row["ad"]
            koruma = d.kok / "gorsel-onay"
            koruma.mkdir(exist_ok=True)
            # Generic video/poster download routes must never bypass command scope.
            (koruma / row["ad"]).touch(exist_ok=True)
            if hedef.exists() and (hedef.is_symlink() or _sha(hedef) != row["sha256"]):
                raise dg.Hata("Teslim görseli doğrulanamadı.")
            if not hedef.exists():
                shutil.copyfile(yol, hedef)
            if _sha(hedef) != row["sha256"]:
                raise dg.Hata("Teslim görseli değişti.")
        d.kaydet(frozen)
        return frozen
    bilgi = {**m, "bicim": "mp4", "fps": m.get("fps", 30), "ses": m.get("ses", True)}
    meta = {"parmak_izi": "tekrar:" + t["id"], "boyut": depo(p).medya(m["ad"]).stat().st_size,
            "kanal": k["kanal"], "platformlar": k["platformlar"]}
    frozen = kesit.yeni_taslak(kid, meta, bilgi, m["sha256"], "panel-tekrar")
    frozen.update(durum="tekrar_dondurulmus", tekrar_kaynagi=t["id"], metin={**k["metin"], "kanca": ""},
                  metin_elle=True, etkin_surum=1)
    for ad in (m["ad"], m.get("poster")):
        if ad:
            yol = depo(p).medya(ad)
            if not yol or _sha(yol) != ad.split(".")[0]:
                raise dg.Hata("Onaylanan medya değişti.")
            hedef = d.kok / "medya" / ad
            if hedef.exists() and (hedef.is_symlink() or _sha(hedef) != ad.split(".")[0]):
                raise dg.Hata("Teslim medyası doğrulanamadı.")
            if not hedef.exists():
                shutil.copyfile(yol, hedef)
    frozen["surumler"] = [{"no": 1, "mp4": m["ad"], "sha256": m["sha256"], "zaman": dg.iso(dg.simdi()),
                            **{a: m[a] for a in ("sure", "genislik", "yukseklik", "poster") if a in m}}]
    d.kaydet(frozen)
    return frozen


def _hata(request, mesaj, kod=409):
    from . import app as A
    return A.sayfa(request, "hata.html", {"baslik": "Yeniden paylaşım", "mesaj": mesaj}, kod)


async def olustur(request):
    from . import app as A
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    try:
        t = await run_in_threadpool(yeni, request.app.state.panel, str(form.get("hesap") or ""), str(form.get("kimlik") or ""))
        return yazma._yonlendir("/tekrar/" + t["id"], {})
    except dg.Hata as e:
        return _hata(request, str(e))


async def sayfa(request):
    from . import app as A
    p = request.app.state.panel
    t = depo(p).oku(request.path_params["kimlik"])
    if not t:
        return _hata(request, "Taslak bulunamadı.", 404)
    kaynak_kapali = False
    try:
        await run_in_threadpool(_kaynak_dogrula, p, t)
    except dg.Hata:
        kaynak_kapali = True
        if not t.get("onaylar"):
            return _hata(request, "Kaynak yayının hesabı veya görünürlüğü doğrulanamadı. Listeyi yenileyin.")
    hazir = [{"id": s["id"], "baslik": s["metin"]["baslik"]} for s in kesit.depo(p).taslaklar()
             if not kaynak_kapali and s.get("durum") == "duzenle" and not s.get("tekrar_kaynagi") and kesit.etkin_surum(s)]
    islemler = [{"platform": r["platform"], "sha256": r["sha256"], "ad": ADLAR[r["platform"]], "durum": _onay_durumu(p, kid, r),
                  "komut": kid, "kisa": kid[:8], "teslim": r.get("teslim", ""),
                  "hesap": (r.get("komut", {}).get("hesaplar") or {}).get(r["platform"], ""),
                  "metin": copy.deepcopy(r.get("komut", {}).get("metin") or {}), "gizlilik": "public",
                  "iptal_adresi": "/tekrar/" + t["id"] + "/iptal", "iptal_edilebilir": bool(_iptal_hedefi(p, t, kid)),
                  "iptal_yeniden": bool(r.get("iptal_komut")),
                  "mesaj": {"tamam": "Yayın doğrulandı.", "gonderilmedi": "Gönderilmedi; yeniden onaylayabilirsiniz.",
                             "iptal_istendi": "İptal istendi. Sonuç bekleniyor.", "iptal": "Paylaşım iptal edildi; yeniden onaylayabilirsiniz.",
                             "suresi_doldu": "Paylaşımın süresi doldu; yeniden onaylayabilirsiniz.", "bekliyor": "Paylaşım sırada bekliyor.",
                             "isleniyor": "Paylaşım işleniyor. Sonuç bekleniyor.", "hazirlaniyor": "Medya bilgisayarda gönderim için hazırlanıyor. Henüz yayımlanmadı.",
                             "hazirlik_hatasi": "Bilgisayar medyayı hazırlayamadı. Yayın doğrulanmadı; iptal edebilirsiniz.",
                             "kaynak_bekliyor": "Kaynak yayının güncel hesap ve görünürlük ölçümü bekleniyor. Listeyi yenileyin; yayın aktarımı durduruldu.",
                             "belirsiz": "Onay kaydedildi. Gönderim sonucu bekleniyor.", "kismi": "Bazı hedeflerin sonucu belirsiz; hesabı kontrol edin.",
                             "hata": "Sonuç doğrulanamadı; hesabı kontrol edin.", "atlandi": "Gönderim atlandı; hesabı kontrol edin.",
                             "elle_bak": "Sonuç belirsiz; hesabı kontrol edin."}.get(_onay_durumu(p, kid, r), "Önceki paylaşımın sonucunu kontrol edin.")}
                for kid, r in t.get("onaylar", {}).items()]
    surum = rev(t)
    for i in islemler:
        i["hesap_adi"] = "" if kaynak_kapali else _hesap_adi(t, i["platform"])
        i["kisa"] = "Paylaşım " + str(list(t["onaylar"]).index(i["komut"]) + 1)
        i["bekleme_nedeni"] = i["mesaj"] if i["durum"] not in komixi_c.PAYLASIM_BITTI else ""
        son = dg.zaman((t["onaylar"][i["komut"]].get("komut") or {}).get("son"))
        i["son_zaman"] = (son + timedelta(hours=3)).strftime("%d.%m.%Y %H:%M (Türkiye saati)") if son else ""
    if kaynak_kapali:
        for i in islemler:
            i.update(hesap="", metin={}, sha256="", teslim="")
        t = {"id": t["id"], "kaynak": {"hesap": t["kaynak"]["hesap"]},
             "hedef": {"kanal": t["hedef"]["kanal"], "platformlar": []},
             "metin": {"baslik": "", "aciklama": "", "etiketler": []}, "medya": None}
    return A.sayfa(request, "tekrar_taslak.html", {"aktif": "yayinda", "t": t, "rev": surum, "kaynak_kapali": kaynak_kapali, "kaynak_yok": not t.get("medya"),
        "medya_url": _medya_url(t), "medya_degisti": (t.get("medya") or {}).get("kaynak") == "degistirme", "hata": t.get("hata", ""),
        "platformlar": ["instagram"] if t.get("medya_turu") == "gorsel" else list(dg.KESIT_KANALLARI[t["hedef"]["kanal"]]),
        "hesap_adi": "" if kaynak_kapali else _hesap_adi(t, t["hedef"]["platformlar"][0]),
        "hazir_kesitler": hazir, "islemler": islemler,
        **(_gorsel_baglam(t) if t.get("medya_turu") == "gorsel" and not kaynak_kapali else {}),
        "yazi_tipleri": [{"kimlik": f["kimlik"], "ad": f["ad"]} for f in kesit.yazi_tipleri(p)[0]] if t.get("medya_turu") == "gorsel" and not kaynak_kapali else [],
        **yazma._ortak_baglam(request)})


async def duzenle(request):
    from . import app as A
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p, kid = request.app.state.panel, request.path_params["kimlik"]
    try:
        if request.url.path.endswith("/degistir"):
            await run_in_threadpool(degistir, p, kid, str(form.get("rev")), str(form.get("kesit")))
        else:
            # Each line is one exact YouTube tag. Browser form CRLF is a transport convention.
            raw_tags = str(form.get("etiketler") or "").replace("\r\n", "\n")
            tags = raw_tags.splitlines() if raw_tags else []
            await run_in_threadpool(kaydet, p, kid, str(form.get("rev")),
                {"baslik": str(form.get("baslik") or ""), "aciklama": str(form.get("aciklama") or "").replace("\r\n", "\n"), "etiketler": tags},
                list((await request.form()).getlist("platformlar")))
        return yazma._yonlendir("/tekrar/" + kid, {"mesaj": "Kaydedildi. Yeni önizlemeyi kontrol edip hedef için Paylaş'a basın."})
    except (dg.Hata, kesit.KesitHatasi) as e:
        return _hata(request, str(e) if isinstance(e, dg.Hata) else e.mesaj)


async def paylas(request):
    from . import app as A
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p, kid = request.app.state.panel, request.path_params["kimlik"]
    try:
        t, k, jeton = await run_in_threadpool(_onizleme, request, kid, str(form.get("rev")), str(form.get("platform")))
        return A.sayfa(request, "onizleme.html", {"aktif": "yayinda", "baslik": "Yeniden paylaşımı onayla",
            "aciklama": "Bu hedefte yeni bir herkese açık yayın oluşur. Eski yayın değişmez. Son onay yalnız bu medya, metin ve hedef içindir.",
            "satirlar": ([{"ad": "Instagram açıklaması", "eski": "", "yeni": k["metin"]["aciklama"]}]
                         if k["platformlar"] == ["instagram"] else
                         [{"ad": "Başlık", "eski": "", "yeni": k["metin"]["baslik"]},
                          {"ad": "Açıklama", "eski": "", "yeni": k["metin"]["aciklama"]},
                          {"ad": "Etiketler", "eski": "", "yeni": "\n".join(k["metin"]["etiketler"])}]) + [
                         {"ad": "Hedef", "eski": "", "yeni": _hesap_adi(t, k["platformlar"][0]) + " · Herkese açık"},
                         {"ad": "Görseller" if t.get("medya_turu") == "gorsel" else "Video", "eski": "", "yeni":
                          str(t["gorsel_adet"]) + " sıralı JPEG" if t.get("medya_turu") == "gorsel" else
                          f"{t['medya'].get('genislik', '')} × {t['medya'].get('yukseklik', '')} · {t['medya'].get('sure', '')} saniye"}],
            "jeton": jeton, "geri": "/tekrar/" + kid, "dugme": "Herkese açık paylaş", "tehlikeli": True,
            "onay_adresi": "/tekrar/" + kid + "/onay", "medya_url": _medya_url(t),
            "medya_degisti": (t.get("medya") or {}).get("kaynak") == "degistirme",
            **(_gorsel_baglam(t) if t.get("medya_turu") == "gorsel" else {}),
            "hatalar": [], "ek": {}, "fark": "", "dosya": dg.KOMUT,
            **yazma._ortak_baglam(request)})
    except dg.Hata as e:
        return _hata(request, str(e))


async def onay(request):
    from . import app as A
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p, kid = request.app.state.panel, request.path_params["kimlik"]
    try:
        k = await run_in_threadpool(_onay_hazirla, request, kid, str(form.get("jeton") or ""))
        sonuc = await yazma._yaz(request, dosya=dg.KOMUT, eylem="tekrar", ozet="Yeniden paylaşım onayı",
            mesaj="Yeniden paylaşım onayı", komut=k, istek_id=k["id"])
        if sonuc.get("durum") in ("tamam", "bekliyor"):
            await run_in_threadpool(kesit.paylasim_onaylandi, p, k, yazma._kim(request), sonuc)
            await p.komixi.uyar()
        else:
            # A known writer rejection can safely release the local hold; unknown remains closed.
            if sonuc.get("durum") in GONDERILMEDI:
                with _kilit:
                    t = depo(p).oku(kid)
                    t["onaylar"][k["id"]]["durum"] = "gonderilmedi"
                    depo(p).yaz(t)
        return yazma._yonlendir("/tekrar/" + kid, sonuc)
    except dg.Hata as e:
        return _hata(request, str(e))


def _iptal_al(p, kid, komut, kim="panel"):
    with _kilit:
        t = depo(p).oku(kid)
        k = _iptal_hedefi(p, t, komut) if t else None
        if not k:
            raise dg.Hata("Bu paylaşım beklemiyor veya iptal zaten istendi.")
        r = t["onaylar"][komut]
        onceki = r.get("iptal_komut")
        if onceki:
            if (onceki.get("id") != r.get("iptal_istek") or onceki.get("hedef") != k["id"]
                    or onceki.get("oge") != k["oge"] or onceki.get("tur") != "komixi_iptal"):
                raise dg.Hata("Kaydedilen iptal isteği doğrulanamadı.")
            # A retry must never erase an earlier uncertain attempt.
            if r.get("iptal_durum") in ("hazir", "belirsiz") and _yazici_durumu(p, onceki["id"]) not in GONDERILMEDI:
                r["iptal_belirsiz"] = True
        else:
            an = dg.simdi()
            r["iptal_komut"] = {"id": secrets.token_hex(16), "tur": "komixi_iptal", "oge": k["oge"],
                "dil": "tr", "ad": "youtube", "hedef": k["id"], "olusturma": dg.iso(an),
                "son": dg.iso(an + timedelta(days=3)), "kim": kim}
            r["iptal_istek"] = r["iptal_komut"]["id"]
        r.update(iptal_veriliyor=True, iptal_durum="hazir")
        depo(p).yaz(t)
        _iptal_aktif.add((komut, r["iptal_istek"]))
        return k, copy.deepcopy(r["iptal_komut"])


async def iptal(request):
    from . import app as A
    form = await A.csrf_dogrula(request)
    if form is None:
        return A.ret_403(request)
    p, kid, komut = request.app.state.panel, request.path_params["kimlik"], str(form.get("komut") or "")
    try:
        k, iptal_komutu = await run_in_threadpool(_iptal_al, p, kid, komut, yazma._kim(request))
        try:
            sonuc = await kesit._iptal_yaz(request, p.komixi, k["oge"][6:], k, iptal_komutu=iptal_komutu)
            with _kilit:
                t = depo(p).oku(kid)
                r = t["onaylar"][komut]
                r.pop("iptal_veriliyor", None)
                durum = sonuc.get("durum")
                r["iptal_durum"] = ("gonderilmedi" if durum in GONDERILMEDI else
                                    "bekliyor" if durum in ("tamam", "bekliyor", "degisiklik_yok") else "belirsiz")
                if r["iptal_durum"] == "belirsiz":
                    r["iptal_belirsiz"] = True
                depo(p).yaz(t)
        finally:
            with _kilit:
                _iptal_aktif.discard((komut, iptal_komutu["id"]))
        return yazma._yonlendir("/tekrar/" + kid, sonuc)
    except dg.Hata as e:
        return _hata(request, str(e))


async def medya(request):
    p = request.app.state.panel
    t = depo(p).oku(request.path_params["kimlik"])
    if not t or request.query_params.get("rev") != rev(t) or request.query_params.get("sha256") != (t.get("medya") or {}).get("sha256"):
        return Response("Önizleme değişti; sayfayı yenileyin", 409)
    try:
        await run_in_threadpool(_kaynak_dogrula, p, t)
    except dg.Hata:
        return Response("Kaynak yayının hesabı veya görünürlüğü doğrulanamadı", 409)
    yol = depo(p).medya((t.get("medya") or {}).get("ad")) if t else None
    if not yol:
        return Response("Video bulunamadı", 404)
    if await run_in_threadpool(_sha, yol) != t["medya"]["sha256"]:
        return Response("Önizleme medyası değişti; yeniden video seçin", 409)
    return kesit._dosya_yaniti(yol, request, "video/mp4")


async def gorsel_islem(request):
    from . import app as A
    from starlette.datastructures import UploadFile
    from starlette.exceptions import HTTPException
    try:
        multipart = await request.form(max_files=10, max_fields=12, max_part_size=JPEG_AZAMI)
    except HTTPException:
        return _hata(request, "En fazla 10 JPEG seçin; dosya başına sınır 8 MB.", 413)
    form = await A.csrf_dogrula(request)
    if form is None:
        await multipart.close()
        return A.ret_403(request)
    p, kid = request.app.state.panel, request.path_params["kimlik"]
    try:
        if request.url.path.endswith("/yukle"):
            dosyalar = multipart.getlist("dosyalar")
            if not 1 <= len(dosyalar) <= 10 or any(not isinstance(f, UploadFile) for f in dosyalar):
                raise dg.Hata("Sıralı JPEG dosyalarını seçin.")
            govdeler = []
            for f in dosyalar:
                govde = await f.read(JPEG_AZAMI + 1)
                if len(govde) > JPEG_AZAMI:
                    raise dg.Hata("Her JPEG dosyası en fazla 8 MB olabilir.")
                govdeler.append(govde)
            await run_in_threadpool(gorsel_yukle, p, kid, str(form.get("rev")), govdeler)
        else:
            try:
                sira = int(form.get("sira", ""))
            except (ValueError, TypeError):
                raise dg.Hata("Görsel sırası geçersiz.")
            ayar = {a: form.get(a, "") for a in ("metin", "font", "boyut", "renk", "konum")}
            ayar["metin"] = str(ayar["metin"]).replace("\r\n", "\n")
            await run_in_threadpool(gorsel_duzenle, p, kid, str(form.get("rev")), sira, ayar)
        return yazma._yonlendir("/tekrar/" + kid, {"mesaj": "Kaydedildi. Yeni önizlemeyi kontrol edip Paylaş'a basın."})
    except dg.Hata as exc:
        return _hata(request, str(exc))
    finally:
        await multipart.close()


async def gorsel_medya(request):
    p = request.app.state.panel
    t = depo(p).oku(request.path_params["kimlik"])
    if not t or t.get("medya_turu") != "gorsel" or request.query_params.get("rev") != rev(t):
        return Response("Önizleme değişti; sayfayı yenileyin", 409)
    try:
        await run_in_threadpool(_kaynak_dogrula, p, t)
        rows = (t.get("medya") or {}).get("gorseller", [])
        sira = request.path_params["sira"]
        if not 0 <= sira < len(rows):
            raise dg.Hata("Görsel bulunamadı.")
        row = rows[sira]
        original = request.query_params.get("orijinal") == "1"
        sha = row["orijinal_sha256"] if original else row["sha256"]
        ad = row["orijinal_ad"] if original else row["ad"]
        if request.query_params.get("sha256") != sha or ad != sha + ".jpg":
            raise dg.Hata("Önizleme değişti; sayfayı yenileyin.")
        yol = depo(p).medya(ad)
        govde = await run_in_threadpool(yol.read_bytes) if yol and yol.stat().st_size <= JPEG_AZAMI else b""
        if hashlib.sha256(govde).hexdigest() != sha:
            raise dg.Hata("Görsel değişti; yeniden JPEG seçin.")
        return Response(govde, media_type="image/jpeg", headers={"cache-control": "private, no-store"})
    except dg.Hata as exc:
        return Response(str(exc), 409)


def teslim_gorseli(p, komut, sha=None):
    """Frozen, command-scoped authorization, repeated before each public transfer."""
    if not gorsel_acik() or not isinstance(komut, str) or not dg.HEX32.fullmatch(komut):
        raise dg.Hata("Görsel paylaşımı etkin değil.")
    q = dg.yayin_belge(p.kok, dg.KOMUT, {"komutlar": []}).get("komutlar")
    results = dg.yayin_belge(p.kok, dg.SONUC, {"sonuclar": {}}).get("sonuclar")
    if (not isinstance(q, list) or not all(isinstance(x, dict) for x in q) or not isinstance(results, dict)):
        raise dg.Hata("Yayın kuyruğu doğrulanamadı.")
    matches = [x for x in q if x.get("id") == komut and x.get("tur") == "kesit_paylas"]
    if len(matches) != 1 or komut in results or any(x.get("hedef") == komut for x in q):
        raise dg.Hata("Yayın onayı etkin değil.")
    k = matches[0]
    dg.gorsel_dogrula(k)
    dg.yayin_kontrol(k, q, results, _kayitlar(p), yurut=True)
    son = dg.zaman(k.get("son"))
    if not son or son <= dg.simdi() or not k.get("gorseller"):
        raise dg.Hata("Yayın onayının süresi doldu.")
    t = kesit.depo(p).taslak(str(k.get("oge", ""))[len("kesit-"):])
    if not t or t.get("medya_turu") != "gorsel" or not t.get("tekrar_kaynagi"):
        raise dg.Hata("Onaylanan görseller bulunamadı.")
    taslak = depo(p).oku(t["tekrar_kaynagi"])
    receipt = (taslak or {}).get("onaylar", {}).get(komut)
    if (not receipt or receipt.get("teslim") != t["id"]
            or any((receipt.get("komut") or {}).get(a) != k.get(a) for a in
                   ("id", "oge", "ad", "kanal", "platformlar", "gorseller", "video_sha256", "ham_sha256",
                    "metin_ozeti", "hesaplar", "gizlilik", "tekrar", "son"))
            or _onay_durumu(p, komut, receipt) in (*komixi_c.PAYLASIM_BITTI, "iptal_istendi")):
        raise dg.Hata("Yayın onayı etkin değil.")
    _kaynak_dogrula(p, t)
    current = {"tur": "kesit_paylas", "kanal": k["kanal"], "platformlar": ["instagram"]}
    dg.hedef_dondur(current, dg.yayin_belge(p.kok, dg.AYAR))
    if current["hesaplar"] != k.get("hesaplar") or k.get("gizlilik") != "public":
        raise dg.Hata("Yayın hesabı değişti.")
    v = kesit.etkin_surum(t) or {}
    if v.get("gorseller") != k["gorseller"] or v.get("sha256") != k["video_sha256"]:
        raise dg.Hata("Onaylanan görsel sırası değişti.")
    text = kesit.paylasim_metni(t)
    if dg._metin_ozeti(text) != k.get("metin_ozeti"):
        raise dg.Hata("Onaylanan metin değişti.")
    if sha is None:
        return text
    if not isinstance(sha, str) or not dg.HEX64.fullmatch(sha) or sha not in k["gorseller"]:
        raise dg.Hata("Bu görsel onaylanmadı.")
    yol = kesit.depo(p).medya_yol(sha + ".jpg")
    if not yol or yol.is_symlink() or yol.stat().st_size > JPEG_AZAMI:
        raise dg.Hata("Onaylanan JPEG bulunamadı.")
    govde = yol.read_bytes()
    if hashlib.sha256(govde).hexdigest() != sha:
        raise dg.Hata("Onaylanan JPEG değişti.")
    _jpeg_bilgi(govde)
    return govde


def rotalar(girisli):
    return [Route("/yayinda/tekrar", girisli()(olustur), methods=["POST"]),
            Route("/tekrar/{kimlik}", girisli()(sayfa)),
            Route("/tekrar/{kimlik}/kaydet", girisli()(duzenle), methods=["POST"]),
            Route("/tekrar/{kimlik}/degistir", girisli()(duzenle), methods=["POST"]),
            Route("/tekrar/{kimlik}/paylas", girisli()(paylas), methods=["POST"]),
            Route("/tekrar/{kimlik}/onay", girisli()(onay), methods=["POST"]),
            Route("/tekrar/{kimlik}/iptal", girisli()(iptal), methods=["POST"]),
            Route("/tekrar/{kimlik}/gorsel/yukle", girisli()(gorsel_islem), methods=["POST"]),
            Route("/tekrar/{kimlik}/gorsel/duzenle", girisli()(gorsel_islem), methods=["POST"]),
            Route("/tekrar/{kimlik}/gorsel/{sira:int}", girisli()(gorsel_medya)),
            Route("/tekrar/{kimlik}/medya", girisli()(medya))]
