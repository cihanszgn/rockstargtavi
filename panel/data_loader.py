"""Depo dosyalarını okur, birleştirir ve panelin göstereceği biçime çevirir (salt okunur).

Kaynaklar (hepsi depodaki herkese açık dosyalar):
- sosyal/kanal-liste.json  : hesapların tam gönderi listesi (olcum.yml günlük yazar)
- sosyal/gonderilenler.json: paylaşım defteri (hangi haber hangi hesaba gitti)
- sosyal/olcum.json        : gönderi ve hesap ölçümleri
- data/klipler.json        : Komixi klip onay/yayın kaydı
- otomasyon/kaynaklar.json : haber kaynakları
- sosyal/ayarlar.json      : paylaşım ayarları
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

TR = timezone(timedelta(hours=3), "TRT")  # Türkiye 2016'dan beri sabit UTC+3
AYLAR = ("Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara")


HESAPLAR = {
    "ctrl_agame_instagram": ("ctrl", "instagram"),
    "ctrl_agame_youtube": ("ctrl", "youtube"),
    "komixi_youtube": ("komixi", "youtube"),
    "komixi_instagram": ("komixi", "instagram"),
}
HESAP_AD = {
    "ctrl_agame_instagram": "ctrl-agame Instagram",
    "ctrl_agame_youtube": "ctrl-agame YouTube",
    "komixi_youtube": "Komixi YouTube",
    "komixi_instagram": "Komixi Instagram",
}
TUR_AD = {
    "IMAGE": "Görsel",
    "CAROUSEL_ALBUM": "Albüm",
    "VIDEO": "Video",
    "REELS": "Reels",
    "SHORT": "Short",
}
GORUNURLUK_AD = {"public": "Herkese açık", "private": "Gizli", "unlisted": "Liste dışı", "unknown": "Bilinmiyor"}
SOSYAL_TUR_AD = {
    "haber": "Haber", "takvim": "Takvim", "firsat": "Fırsat", "ucretsiz": "Ücretsiz oyun",
    "rehber": "Rehber", "arsiv": "Arşiv", "klip": "Klip", "derleme": "Derleme",
}
DIL_AD = {"tr": "Türkçe", "en": "İngilizce", "fr": "Fransızca", "es": "İspanyolca", "de": "Almanca",
          "nl": "Felemenkçe", "zh": "Çince"}
RED_NEDEN = {
    "juri_yetersiz": "Jüri yeterli puan vermedi",
    "kamera_yok": "Yayıncı kamerası görünmüyor",
    "komedi_puani_dusuk": "Komik an puanı düşük",
    "konusma_puani_dusuk": "Konuşma puanı düşük",
    "kufur": "Küfür sınırı",
    "eski": "Çok eski",
}


# ---------------------------------------------------------------- yardımcılar
def zaman_coz(s: Any) -> datetime | None:
    if not isinstance(s, str) or not s:
        return None
    t = s.strip().replace("Z", "+00:00")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{4}", t):  # Instagram: +0000
        t = t[:-2] + ":" + t[-2:]
    try:
        d = datetime.fromisoformat(t)
    except ValueError:
        try:
            d = datetime.strptime(t[:10], "%Y-%m-%d")
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


def tr_zaman(d: datetime | None, saat: bool = True) -> str:
    if not d:
        return "—"
    y = d.astimezone(TR)
    s = f"{y.day} {AYLAR[y.month - 1]} {y.year}"
    return f"{s}, {y:%H:%M}" if saat else s


def ne_zaman_once(d: datetime | None, simdi: datetime) -> str:
    if not d:
        return "hiç"
    sn = (simdi - d).total_seconds()
    if sn < 0:
        sn = -sn
        if sn < 3600:
            return f"{max(1, int(sn // 60))} dk sonra"
        if sn < 86400:
            return f"{int(sn // 3600)} saat sonra"
        return f"{int(sn // 86400)} gün sonra"
    if sn < 90:
        return "az önce"
    if sn < 3600:
        return f"{int(sn // 60)} dk önce"
    if sn < 86400:
        return f"{int(sn // 3600)} saat önce"
    return f"{int(sn // 86400)} gün önce"


def sayi_bicim(n: Any) -> str:
    if not isinstance(n, (int, float)) or isinstance(n, bool):
        return "—"
    return f"{int(n):,}".replace(",", ".")


def json_oku(yol: Path, yedek: Any) -> tuple[Any, str]:
    """(veri, hata) — dosya yoksa veya bozuksa yedek döner, hata açıklanır."""
    try:
        return json.loads(yol.read_text(encoding="utf-8")), ""
    except FileNotFoundError:
        return yedek, f"{yol.name} bulunamadı"
    except (OSError, ValueError) as e:
        return yedek, f"{yol.name} okunamadı ({type(e).__name__})"


def yt_kimlik(url: Any) -> str:
    # Yalnız tek kimlikli bağlantılar. İkinci bir adres, kimlik veya kodlanmış ayraç kabul edilmez.
    if not isinstance(url, str):
        return ""
    m = re.fullmatch(
        r"https://(?:(?:www\.|m\.)?youtube\.com/(?:shorts/|watch\?v=)|youtu\.be/)"
        r"([A-Za-z0-9_-]{11})([?&](?:si|t|start|feature|list|index)=[A-Za-z0-9_-]+"
        r"(?:&(?:si|t|start|feature|list|index)=[A-Za-z0-9_-]+)*)?", url)
    if not m or m[2] and m[2][0] != ("&" if "/watch?" in url else "?"):
        return ""
    return m[1]


# ---------------------------------------------------------------- veri modeli
@dataclass
class Gonderi:
    hesap_anahtari: str
    marka: str           # ctrl | komixi
    platform: str        # instagram | youtube
    kimlik: str
    tur: str             # IMAGE, REELS, SHORT ...
    baslik: str
    metin: str
    url: str
    kapak: str
    zaman: datetime | None
    gorunurluk: str
    izlenme: int | None = None
    begeni: int | None = None
    yorum: int | None = None
    kaydet: int | None = None
    paylas: int | None = None
    erisim: int | None = None
    sure_sn: int | None = None
    planli: datetime | None = None
    kaynak: str = "kanal"          # kanal | defter
    durum: str = ""                # defter-yalnız öğe açıklaması
    konu_id: str = ""
    dil: str = ""
    sosyal_tur: str = ""
    klip_id: str = ""
    yt_olcum: str = ""             # defter-yalnız YouTube öğesinin herkese açık ölçümü: acik | gizli | silinmis
    yt_olcum_zaman: datetime | None = None

    @property
    def liste_sonrasi(self) -> bool:
        """Kanal listesi alındıktan sonra paylaşılmış, herkese açık sayılan defter kaydı (genel bakışta sayılır)."""
        if self.kaynak != "defter" or self.gorunurluk == "private" or self.yt_olcum in ("gizli", "silinmis"):
            return False
        # oEmbed erişimi liste dışı videolarda da başarılıdır.
        return self.platform == "instagram" and self.durum.startswith("Yeni")

    @property
    def tur_ad(self) -> str:
        return TUR_AD.get(self.tur, self.tur.title() if self.tur else "—")

    @property
    def gorunurluk_ad(self) -> str:
        return GORUNURLUK_AD.get(self.gorunurluk, self.gorunurluk or "—")

    def sozluk(self) -> dict:
        return {
            "hesap": self.hesap_anahtari, "platform": self.platform, "kimlik": self.kimlik, "tur": self.tur,
            "baslik": self.baslik, "metin": self.metin, "url": self.url,
            "zaman": self.zaman.isoformat() if self.zaman else None, "gorunurluk": self.gorunurluk,
            "izlenme": self.izlenme, "begeni": self.begeni, "yorum": self.yorum, "kaynak": self.kaynak,
            "durum": self.durum, "konu_id": self.konu_id, "dil": self.dil, "sosyal_tur": self.sosyal_tur,
            "planli": self.planli.isoformat() if self.planli else None, "yt_olcum": self.yt_olcum or None,
        }


KLIP_DURUM_AD = {"yayinda": "YouTube'a yüklendi", "hazir": "Hazır, paylaşım bekliyor",
                 "bekliyor": "Onay ya da hazırlık bekliyor", "elendi": "Otomatik elendi"}


@dataclass
class Klip:
    kimlik: str
    yayinci: str
    oyun: str
    baslik: str
    tur: str
    durum: str          # elendi | bekliyor | hazir | yayinda
    durum_ad: str
    neden: str
    tarih: datetime | None
    sure_sn: float | None
    kapak: str
    youtube_url: str
    youtube_kimlik: str
    kanal_gorunurluk: str = ""   # kanal listesinden: public/private/... veya "yok"


@dataclass
class Veri:
    sha: str = ""
    kanal_guncelleme: datetime | None = None
    olcum_guncelleme: datetime | None = None
    hesap_durum: dict = field(default_factory=dict)     # anahtar -> {durum, hata, toplam, guncelleme}
    _gonderiler: list[Gonderi] = field(default_factory=list)
    _eslesen_defter: list[Gonderi] = field(default_factory=list)
    _klipler: list[Klip] = field(default_factory=list)
    kaynaklar: dict = field(default_factory=dict)
    ayarlar: dict = field(default_factory=dict)
    hesap_olcum: dict = field(default_factory=dict)      # "instagram|tr" -> {...}
    hatalar: list[str] = field(default_factory=list)
    tazelik: list[dict] = field(default_factory=list)    # dosya başına son değişiklik

    @property
    def gonderiler(self) -> list[Gonderi]:
        # Panel aynı kopyayı günlerce tutabilir. Ölçüm eskidiğinde defter kayıtlarına dön.
        if _olcum_taze(self.kanal_guncelleme):
            return self._gonderiler
        kalan = [g for g in self._gonderiler if g.platform != "youtube" or g.kaynak == "defter"]
        return sorted(kalan + self._eslesen_defter, key=_gonderi_zamani, reverse=True)

    @property
    def klipler(self) -> list[Klip]:
        if _olcum_taze(self.kanal_guncelleme):
            return self._klipler
        return [replace(k, baslik="Video bilgileri gizli", kapak="", youtube_url="", kanal_gorunurluk="yok")
                if k.kanal_gorunurluk == "public" else k for k in self._klipler]

    def hesap(self, anahtar: str) -> list[Gonderi]:
        return [g for g in self.gonderiler if g.hesap_anahtari == anahtar]

    def kanal_sayisi(self, anahtar: str) -> int:
        return sum(1 for g in self.gonderiler if g.hesap_anahtari == anahtar and g.kaynak == "kanal")

    def kapak_adresleri(self) -> list[str]:
        out = [g.kapak for g in self.gonderiler if g.kapak]
        out += [k.kapak for k in self.klipler if k.kapak]
        return out


def _gonderi_zamani(g: Gonderi) -> datetime:
    return g.zaman or datetime.min.replace(tzinfo=timezone.utc)


def _int(x: Any) -> int | None:
    return x if isinstance(x, int) and not isinstance(x, bool) else None


def _olcum_taze(an: datetime | None) -> bool:
    # panel.app.ESIK_SAAT ile aynı günlük ölçüm sınırı.
    return bool(an and an.tzinfo and timedelta(0) <= datetime.now(timezone.utc) - an <= timedelta(hours=26))


def yt_kanal_bagi(marka: dict, dil: str) -> str:
    """Manuel eşleme tekil olmalı. API yanıtından kanal kimliği türetilmez."""
    hesaplar = marka.get("hesaplar") if isinstance(marka, dict) else None
    h = hesaplar.get(dil) if isinstance(hesaplar, dict) else None
    if not isinstance(h, dict):
        return ""
    ad = {"tr": "ctrl-agame", "klip": "komixi"}.get(dil)
    kanal = h.get("youtube_kanal_kimligi")
    if (ad and h.get("marka", ad) != ad or not isinstance(kanal, str)
            or not re.fullmatch(r"UC[A-Za-z0-9_-]+", kanal.strip())):
        return ""
    if any(k != dil and isinstance(v, dict) and str(v.get("youtube_kanal_kimligi") or "").strip() == kanal.strip()
           for k, v in hesaplar.items()):
        return ""
    return kanal.strip()


def _ig_album_satiri(o: dict, sahip: str | None) -> dict:
    """Albümü listede tut. Yalnız güncel ve eksiksiz görsel dizisini kaynak olarak ver."""
    album = o.get("tur") == "CAROUSEL_ALBUM"
    if not album and "cocuklar" not in o and "album_durumu" not in o:
        return o
    satir = dict(o)
    cocuklar = satir.pop("cocuklar", None)
    durum = satir.pop("album_durumu", None)
    if not album:
        return satir
    satir["album_durumu"] = "eksik"
    mid = o.get("kimlik")
    if (not sahip or not isinstance(mid, str) or not re.fullmatch(r"[0-9]{1,30}", mid)
            or o.get("gorunurluk") != "public" or o.get("medya_turu", o["tur"]) != o["tur"]):
        return satir
    if durum == "desteklenmiyor":
        satir["album_durumu"] = durum
    if durum != "tamam" or not isinstance(cocuklar, list) or len(cocuklar) < 2:
        return satir
    gorulen = {mid, sahip}
    for c in cocuklar:
        if (not isinstance(c, dict) or set(c) != {"id", "tur"} or c["tur"] != "IMAGE"
                or not isinstance(c["id"], str) or not re.fullmatch(r"[0-9]{1,30}", c["id"]) or c["id"] in gorulen):
            return satir
        gorulen.add(c["id"])
    return o


def kanal_hesaplari(kl: dict, marka_ayari: dict | None = None) -> dict:
    """Tek bir ölçümde doğrulanmış, tek bir kanala ait açık videolar. Instagram bağımsızdır."""
    hesaplar = kl.get("hesaplar") if isinstance(kl, dict) else None
    if not isinstance(hesaplar, dict):
        return {}
    gorulen, cift = set(), set()
    for ad, h in hesaplar.items():
        if not isinstance(h, dict) or not (ad.endswith("_youtube") or h.get("platform") == "youtube"):
            continue
        for o in h.get("ogeler") if isinstance(h.get("ogeler"), list) else []:
            vid = o.get("kimlik") if isinstance(o, dict) else None
            if isinstance(vid, str):
                if vid in gorulen:
                    cift.add(vid)
                gorulen.add(vid)
    sonuc = {}
    an = kl.get("guncelleme")
    try:
        taze = _olcum_taze(datetime.fromisoformat(an.replace("Z", "+00:00"))) if isinstance(an, str) else False
    except ValueError:
        taze = False
    for ad, (marka, platform) in HESAPLAR.items():
        h = hesaplar.get(ad)
        if not isinstance(h, dict):
            continue
        satirlar = h.get("ogeler")
        satirlar = satirlar if isinstance(satirlar, list) else []
        if h.get("platform", platform) != platform:
            satirlar = []
        if platform == "youtube":
            dil, hesap = ("klip", "komixi") if marka == "komixi" else ("tr", "ctrl_agame")
            bag = yt_kanal_bagi(marka_ayari, dil)
            if (not bag or h.get("kanal_kimligi") != bag
                    or h.get("durum") not in ("tamam", "kismi") or not taze or h.get("guncelleme") != an
                    or h.get("dil", dil) != dil or h.get("hesap", hesap) != hesap):
                satirlar = []
                h = {**h, "durum": "hata"}
            h = {**h, "hata": "Görünürlük doğrulanamadı." if h.get("durum") in ("hata", "kismi") else ""}
            satirlar = [o for o in satirlar if isinstance(o, dict) and isinstance(o.get("kimlik"), str)
                        and re.fullmatch(r"[A-Za-z0-9_-]{11}", o["kimlik"]) and o["kimlik"] not in cift
                        and o.get("kanal_kimligi") == bag
                        and o.get("gorunurluk") == "public" and o.get("gorunurluk_olculdu") == an]
        if platform == "instagram":
            dil, hesap = ("klip", "komixi") if marka == "komixi" else ("tr", "ctrl_agame")
            sahip = h.get("hesap_kimligi")
            if (not taze or h.get("guncelleme") != an or h.get("durum") != "tamam"
                    or h.get("dil") != dil or h.get("hesap") != hesap
                    or not isinstance(sahip, str) or not re.fullmatch(r"[0-9]{1,30}", sahip)):
                sahip = None
            satirlar = [_ig_album_satiri(o, sahip) for o in satirlar if isinstance(o, dict)]
        sonuc[ad] = {**h, "ogeler": satirlar, "toplam": len(satirlar)}
    return sonuc


def _hesap_anahtari_defter(kayit: dict) -> str:
    platform = kayit.get("platform")
    marka = "komixi" if kayit.get("hesap") == "klip" else "ctrl"
    return f"{'komixi' if marka == 'komixi' else 'ctrl_agame'}_{platform}"


SITE = "https://ctrl-agame.com"
KART_KLASOR = "kart"   # tools/sosyal_derle.py kart_ad ile aynı ad: kart/<id>-<dil>-ig.jpg


def _icerik_dizini(icerik: Any) -> dict[str, dict]:
    if not isinstance(icerik, list):
        return {}
    return {str(x["id"]): x for x in icerik if isinstance(x, dict) and x.get("id") and isinstance(x.get("diller"), dict)}


def _ig_ana_dil(d: dict, ayar: dict) -> str:
    """Instagram gönderisinin hangi dilin başlığı ve kartıyla çıktığı (sosyal_yayinla.ig_icerik_dilleri ile aynı)."""
    if d.get("icerik_dili"):
        return str(d["icerik_dili"])
    dil = str(d.get("dil") or "")
    secim = ((ayar.get("hesaplar") or {}).get(dil) or {}).get("instagram_icerik") or {} if isinstance(ayar, dict) else {}
    return str(secim.get("ana") or dil) if isinstance(secim, dict) else dil


def _defter_zenginlestir(d: dict, platform: str, marka: str, kimlik: str, icerik: dict[str, dict],
                         klip_ogesi: dict | None, klip_taban: str, ayar: dict) -> tuple[str, str, str]:
    """Defter-yalnız gönderinin başlığı, kısa metni ve kapağı -> kendi ürettiğimiz kayıttan; bilinmiyorsa boş.

    Başlık uydurulmaz: haber için data/icerik.json'daki paylaşılan dilin başlığı, klip için klip kaydının başlığı."""
    if platform == "youtube":
        # Defter bir paylaşımı kanıtlar, videonun hâlâ açık olduğunu kanıtlamaz.
        return "", "", ""
    if marka == "komixi":
        k = klip_ogesi if isinstance(klip_ogesi, dict) else {}
        metin = k.get("metin") if isinstance(k.get("metin"), dict) else {}
        yayinda = k.get("yayinda") if isinstance(k.get("yayinda"), dict) else {}
        kapak = ""
        if yayinda.get("kapak") and isinstance(klip_taban, str) and klip_taban.startswith("https://"):
            kapak = klip_taban.rstrip("/") + "/" + str(yayinda["kapak"]).lstrip("/")
        return str(metin.get("baslik") or ""), str(metin.get("aciklama") or ""), kapak
    x = icerik.get(str(d.get("id") or ""))
    if not x:
        return "", "", ""
    dil = _ig_ana_dil(d, ayar) if platform == "instagram" else str(d.get("icerik_dili") or d.get("dil") or "")
    t = x["diller"].get(dil)
    if not isinstance(t, dict):
        return "", "", ""
    baslik = str(t.get("baslik") or "").strip()
    metin = str(t.get("ozet") or "").strip()
    kapak = ""
    if platform == "instagram" and str(d.get("bicim") or "gorsel") == "gorsel" and re.fullmatch(r"[a-z0-9-]+", x["id"]) \
            and re.fullmatch(r"[a-z]{2}", dil):
        kapak = f"{SITE}/{KART_KLASOR}/{x['id']}-{dil}-ig.jpg"
    return baslik, metin, kapak


def yukle(kok: Path, sha: str = "") -> Veri:
    v = Veri(sha=sha)
    kl, h = json_oku(kok / "sosyal" / "kanal-liste.json", {})
    if h:
        v.hatalar.append(h)
    defter, h = json_oku(kok / "sosyal" / "gonderilenler.json", {})
    if h:
        v.hatalar.append(h)
    olcum, h = json_oku(kok / "sosyal" / "olcum.json", {})
    if h:
        v.hatalar.append(h)
    klipler, h = json_oku(kok / "data" / "klipler.json", {})
    if h:
        v.hatalar.append(h)
    v.kaynaklar, h = json_oku(kok / "otomasyon" / "kaynaklar.json", {})
    if h:
        v.hatalar.append(h)
    v.ayarlar, h = json_oku(kok / "sosyal" / "ayarlar.json", {})
    if h:
        v.hatalar.append(h)
    icerik, h = json_oku(kok / "data" / "icerik.json", [])
    if h:
        v.hatalar.append(h)
    icerik_dizin = _icerik_dizini(icerik)
    if not isinstance(kl, dict):
        kl = {}
    if not isinstance(defter, dict):
        defter = {}
    if not isinstance(olcum, dict):
        olcum = {}

    v.kanal_guncelleme = zaman_coz(kl.get("guncelleme"))
    v.olcum_guncelleme = zaman_coz(olcum.get("guncelleme"))
    kayitlar = olcum.get("kayitlar") or []
    if kayitlar and isinstance(kayitlar[-1], dict):
        v.hesap_olcum = kayitlar[-1].get("hesaplar") or {}
    olcum_gon = olcum.get("gonderiler") or {}

    # defter: kimlik -> kayıt (yalnız başarılı paylaşımlar)
    defter_kimlik: dict[tuple[str, str], dict] = {}
    for anahtar, k in defter.items():
        if not isinstance(k, dict) or not k.get("kimlik") or not k.get("platform"):
            continue
        defter_kimlik[(k["platform"], str(k["kimlik"]))] = {**k, "_anahtar": anahtar}

    # klip kaydı: YouTube kimliği -> klip
    klip_yt: dict[str, str] = {}
    ogeler = (klipler.get("ogeler") if isinstance(klipler, dict) else None) or {}
    for kid, k in ogeler.items():
        if isinstance(k, dict):
            y = yt_kimlik(k.get("youtube"))
            if y:
                klip_yt[y] = kid

    gorulen: set[tuple[str, str]] = set()
    marka_ayari, _ = json_oku(kok / "sosyal" / "marka-kimlik.json", {})
    for anahtar, hesap in kanal_hesaplari(kl, marka_ayari).items():
        if anahtar not in HESAPLAR or not isinstance(hesap, dict):
            continue
        marka, platform = HESAPLAR[anahtar]
        v.hesap_durum[anahtar] = {
            "durum": hesap.get("durum") or "?", "hata": hesap.get("hata") or "",
            "toplam": len(hesap.get("ogeler") or []), "guncelleme": zaman_coz(hesap.get("guncelleme")),
        }
        for o in hesap.get("ogeler") or []:
            if not isinstance(o, dict) or not o.get("kimlik"):
                continue
            kimlik = str(o["kimlik"])
            gorulen.add((platform, kimlik))
            d = defter_kimlik.get((platform, kimlik)) or {}
            son = (olcum_gon.get(f"{platform}|{kimlik}") or {}).get("son") or {}
            g = Gonderi(
                hesap_anahtari=anahtar, marka=marka, platform=platform, kimlik=kimlik,
                tur=str(o.get("tur") or ""), baslik=str(o.get("baslik") or ""), metin=str(o.get("aciklama") or ""),
                url=str(o.get("url") or ""), kapak=str(o.get("kucuk_resim") or ""), zaman=zaman_coz(o.get("zaman")),
                gorunurluk=str(o.get("gorunurluk") or "unknown"),
                izlenme=_int(o.get("izlenme")), begeni=_int(o.get("begeni")), yorum=_int(o.get("yorum")),
                sure_sn=_int(o.get("sure_sn")), planli=zaman_coz(o.get("planli")),
                konu_id=str(d.get("id") or ""), dil=str(d.get("dil") or d.get("icerik_dili") or ""),
                sosyal_tur=str(d.get("sosyal_tur") or ""), klip_id=klip_yt.get(kimlik, "") if platform == "youtube" else "",
            )
            if platform == "instagram":
                g.izlenme = _int(son.get("views")) if _int(son.get("views")) is not None else g.izlenme
                g.begeni = _int(son.get("likes")) if _int(son.get("likes")) is not None else g.begeni
                g.yorum = _int(son.get("comments")) if _int(son.get("comments")) is not None else g.yorum
                g.kaydet, g.paylas, g.erisim = _int(son.get("saved")), _int(son.get("shares")), _int(son.get("reach"))
            v._gonderiler.append(g)

    # defterde olup kanal listesinde olmayanlar (silinmiş ya da liste sonrası paylaşılmış)
    for (platform, kimlik), d in defter_kimlik.items():
        eslesiyor = (platform, kimlik) in gorulen
        if eslesiyor and platform != "youtube":
            continue
        anahtar = _hesap_anahtari_defter(d)
        if anahtar not in HESAPLAR:
            continue
        if anahtar not in v.hesap_durum:
            continue  # bu hesap için kanal listesi hiç yok: karşılaştırma anlamsız
        z = zaman_coz(d.get("zaman"))
        liste_zamani = v.hesap_durum[anahtar].get("guncelleme") or v.kanal_guncelleme
        if d.get("durum") == "elle_bak":
            durum = "Elle kontrol gerekiyor"
        elif z and liste_zamani and z > liste_zamani:
            durum = "Yeni — kanal listesi alındıktan sonra paylaşıldı, sonraki ölçümde listeye girer"
        elif d.get("gizli"):
            durum = "Gizli yüklendi — herkese açık kanal listesinde görünmez"
        else:
            durum = "Kanalda bulunamadı (silinmiş olabilir)"
        marka, _ = HESAPLAR[anahtar]
        son = (olcum_gon.get(f"{platform}|{kimlik}") or {}).get("son") or {}
        klip_id = klip_yt.get(kimlik, "") if platform == "youtube" else ""
        baslik, metin, kapak = _defter_zenginlestir(
            d, platform, marka, kimlik, icerik_dizin, ogeler.get(klip_id) if klip_id else None,
            (klipler.get("taban") if isinstance(klipler, dict) else "") or "", v.ayarlar)
        if platform == "youtube":
            durum += "; görünürlük doğrulanana kadar video bilgileri gizli"
        elif baslik:
            durum += "; başlık ve görsel kendi paylaşım kaydımızdan"
        else:
            durum += "; başlığı bilinmiyor: kanal listesinde de kendi kaydımızda da bu paylaşımın metni yok"
        if platform != "youtube" and d.get("not"):
            durum += f" (not: {str(d['not'])[:200]})"
        hedef = v._eslesen_defter if eslesiyor else v._gonderiler
        hedef.append(Gonderi(
            hesap_anahtari=anahtar, marka=marka, platform=platform, kimlik=kimlik,
            tur={"gorsel": "IMAGE", "reel": "REELS", "short": "SHORT"}.get(str(d.get("bicim")), str(d.get("bicim") or "").upper()),
            baslik=baslik, metin=metin, url="" if platform == "youtube" else str(d.get("url") or ""), kapak=kapak, zaman=z,
            gorunurluk="private" if d.get("gizli") else "unknown",
            izlenme=_int(son.get("izlenme")) if platform == "youtube" else _int(son.get("views")),
            begeni=_int(son.get("begeni")) if platform == "youtube" else _int(son.get("likes")),
            yorum=_int(son.get("yorum")) if platform == "youtube" else _int(son.get("comments")),
            kaynak="defter", durum=durum, konu_id=str(d.get("id") or ""),
            dil=str(d.get("dil") or ""), sosyal_tur=str(d.get("sosyal_tur") or ""),
            klip_id=klip_id,
        ))
    v._gonderiler.sort(key=_gonderi_zamani, reverse=True)

    # klipler
    taban = (klipler.get("taban") if isinstance(klipler, dict) else "") or ""
    kanal_gor = {g.kimlik: g.gorunurluk for g in v.gonderiler if g.hesap_anahtari == "komixi_youtube" and g.kaynak == "kanal"}
    for kid, k in ogeler.items():
        if not isinstance(k, dict):
            continue
        v._klipler.append(klip_coz(str(kid), k, taban, kanal_gor, "komixi_youtube" in v.hesap_durum))
    v._klipler.sort(key=lambda k: (k.tarih or datetime.min.replace(tzinfo=timezone.utc), k.kimlik), reverse=True)
    return v


# Defterde olup kanal listesinde olmayan YouTube videolarının herkese açık ölçümü (oEmbed, hesap/çerez yok):
# 200 = herkese açık ya da liste dışı, 401/403 = gizli (video var), 404/400 = YouTube'da yok.
YT_OLCUM_DURUM = {
    "acik": "Bağlantı erişilebilir — herkese açık olduğu doğrulanamadı",
    "gizli": "Gizli — video var ama herkese açık kanal listesinde görünmez",
    "silinmis": "YouTube'da yok — silinmiş ya da kaldırılmış",
}
YT_OLCUM_GORUNURLUK = {"acik": "unknown", "gizli": "private", "silinmis": "silinmis"}


def yt_olcum_kodu(http_kodu: int) -> str:
    return {200: "acik", 401: "gizli", 403: "gizli", 400: "silinmis", 404: "silinmis"}.get(http_kodu, "")


def yt_olcum_adaylari(v: "Veri") -> set[str]:
    """Kanal listesinde görünmeyen, ölçülmesi gereken YouTube video kimlikleri."""
    ad = {g.kimlik for g in v.gonderiler if g.kaynak == "defter" and g.platform == "youtube" and g.kimlik}
    ad |= {k.youtube_kimlik for k in v.klipler if k.kanal_gorunurluk == "yok" and k.youtube_kimlik}
    return ad


def yt_olcum_uygula(v: "Veri", olcum: dict) -> None:
    """olcum: {kimlik: {"durum": acik|gizli|silinmis, "zaman": iso}}. Yalnız defter-yalnız öğeleri ve
    kanalda görünmeyen klipleri günceller; kanal listesinden gelen bilgi her zaman önce gelir."""
    for g in v.gonderiler:
        o = olcum.get(g.kimlik) if g.kaynak == "defter" and g.platform == "youtube" else None
        if not o or o.get("durum") not in YT_OLCUM_DURUM:
            continue
        # oEmbed liste dışı videoları da açabilir. Tek başına herkese açık olma kanıtı değildir.
        if o["durum"] == "acik" and g.gorunurluk == "private":
            continue
        g.yt_olcum, g.yt_olcum_zaman = o["durum"], zaman_coz(o.get("zaman"))
        g.durum = YT_OLCUM_DURUM[o["durum"]]
        if o["durum"] == "gizli":
            g.gorunurluk = "private"
    for k in v.klipler:
        o = olcum.get(k.youtube_kimlik) if k.kanal_gorunurluk == "yok" else None
        if o and o.get("durum") in ("gizli", "silinmis"):
            k.kanal_gorunurluk = YT_OLCUM_GORUNURLUK[o["durum"]]


def klip_coz(kid: str, k: dict, taban: str, kanal_gor: dict[str, str], kanal_var: bool) -> Klip:
    metin = k.get("metin") if isinstance(k.get("metin"), dict) else {}
    onay = k.get("onay") if isinstance(k.get("onay"), dict) else {}
    yayinda = k.get("yayinda") if isinstance(k.get("yayinda"), dict) else {}
    red = k.get("otomatik_red") if isinstance(k.get("otomatik_red"), dict) else None
    yt = str(k.get("youtube") or "")
    ytk = yt_kimlik(yt)
    neden = ""
    if yt:
        durum, durum_ad = "yayinda", "Yüklendi"
    elif yayinda:
        durum, durum_ad = "hazir", "Hazır, paylaşım bekliyor"
    elif red and not onay:
        durum, durum_ad = "elendi", "Otomatik elendi"
        neden = RED_NEDEN.get(str(red.get("neden")), str(red.get("neden") or "").replace("_", " "))
    elif onay:
        durum, durum_ad = "bekliyor", "Onaylandı, hazırlanıyor"
    elif k.get("otomatik") is True and isinstance(k.get("buyuk"), dict):     # büyük model: karar hakemlerin, Cio'nun değil
        durum, durum_ad = "bekliyor", "Hakem bekliyor"
    else:
        durum, durum_ad = "bekliyor", "Onay bekliyor"
    if k.get("beklet"):
        durum_ad += " · bekletiliyor"
    # yayıncı ve tarih: kayıtta yoksa kimlikten çıkar (örn. eraycan-20261112-d38999bc-klip-01)
    yayinci = str(k.get("yayinci") or "")
    m = re.match(r"([a-z0-9_]+)-(\d{8})-", kid)
    if not yayinci and m:
        yayinci = m.group(1)
    tarih = zaman_coz(k.get("yayin_tarihi"))
    if not tarih and m:
        try:
            tarih = datetime.strptime(m.group(2), "%Y%m%d").replace(tzinfo=timezone.utc)
        except ValueError:
            tarih = None
    if not tarih and red:
        tarih = zaman_coz(red.get("zaman"))
    kapak = ""
    if yayinda.get("kapak") and isinstance(taban, str) and taban.startswith("https://"):
        kapak = taban.rstrip("/") + "/" + str(yayinda["kapak"]).lstrip("/")
    baslik = str(metin.get("baslik") or "")
    if not baslik:
        parca = re.search(r"(klip|derleme)-(\d+)$", kid)
        baslik = f"{yayinci or 'Yayıncı'} — {parca.group(1)} {int(parca.group(2))}" if parca else kid
    gor = ""
    if ytk and kanal_var:
        gor = kanal_gor.get(ytk, "yok")
    if yt and gor != "public":
        baslik, kapak, yt = "Video bilgileri gizli", "", ""
    sure = k.get("sure") if isinstance(k.get("sure"), (int, float)) else None
    return Klip(kimlik=kid, yayinci=yayinci, oyun=str(k.get("oyun") or ""), baslik=baslik, tur=str(k.get("tur") or ""),
                durum=durum, durum_ad=durum_ad, neden=neden, tarih=tarih, sure_sn=sure, kapak=kapak,
                youtube_url=yt if yt.startswith("https://") else "", youtube_kimlik=ytk, kanal_gorunurluk=gor)


# ---------------------------------------------------------------- süzme
def suz(gonderiler: list[Gonderi], *, platform: str = "", tur: str = "", gun: int = 0, ara: str = "",
        gorunurluk: str = "", simdi: datetime | None = None, sirala: str = "yeni") -> list[Gonderi]:
    out = gonderiler
    if platform in ("instagram", "youtube"):
        out = [g for g in out if g.platform == platform]
    if tur:
        out = [g for g in out if g.tur == tur]
    if gorunurluk:
        if gorunurluk == "yok":
            out = [g for g in out if g.kaynak == "defter"]
        else:
            out = [g for g in out if g.gorunurluk == gorunurluk and g.kaynak == "kanal"]
    if gun and simdi:
        sinir = simdi - timedelta(days=gun)
        out = [g for g in out if g.zaman and g.zaman >= sinir]
    if ara:
        a = ara.casefold().strip()
        out = [g for g in out if a in (g.baslik + " " + g.metin + " " + g.konu_id + " " + g.kimlik).casefold()]
    if sirala == "eski":
        out = sorted(out, key=lambda g: g.zaman or datetime.max.replace(tzinfo=timezone.utc))
    elif sirala == "izlenme":
        out = sorted(out, key=lambda g: (g.izlenme if g.izlenme is not None else -1), reverse=True)
    return list(out)


def sayfala(liste: list, sayfa: int, boyut: int = 24) -> tuple[list, int, int]:
    toplam_sayfa = max(1, (len(liste) + boyut - 1) // boyut)
    sayfa = min(max(1, sayfa), toplam_sayfa)
    return liste[(sayfa - 1) * boyut: sayfa * boyut], sayfa, toplam_sayfa


def yayin_seridi(v: Veri, simdi: datetime, gun: int = 14) -> dict:
    """Son `gun` günün hesap başına paylaşım sayısı (Türkiye günü)."""
    bugun = simdi.astimezone(TR).date()
    gunler = [bugun - timedelta(days=i) for i in range(gun - 1, -1, -1)]
    satirlar = []
    for anahtar in ("ctrl_agame_instagram", "ctrl_agame_youtube", "komixi_youtube"):
        if anahtar not in v.hesap_durum:
            continue
        say = {d: 0 for d in gunler}
        for g in v.gonderiler:
            if g.hesap_anahtari == anahtar and (g.kaynak == "kanal" or g.liste_sonrasi) and g.zaman:
                d = g.zaman.astimezone(TR).date()
                if d in say:
                    say[d] += 1
        satirlar.append({"anahtar": anahtar, "ad": HESAP_AD[anahtar], "sayilar": [say[d] for d in gunler],
                         "toplam": sum(say.values())})
    en_cok = max([max(s["sayilar"] or [0]) for s in satirlar] or [0])
    return {"gunler": gunler, "satirlar": satirlar, "en_cok": en_cok}


def ozet(v: Veri, simdi: datetime) -> dict:
    hesaplar = []
    for anahtar in ("ctrl_agame_instagram", "ctrl_agame_youtube", "komixi_youtube", "komixi_instagram"):
        if anahtar not in v.hesap_durum:
            continue
        kanal = [g for g in v.hesap(anahtar) if g.kaynak == "kanal"]
        sonra = [g for g in v.hesap(anahtar) if g.liste_sonrasi]   # liste alındıktan sonra paylaşılanlar (defterden)
        yayinlanan = [g for g in kanal + sonra if g.zaman and g.gorunurluk in ("public", "unknown")]
        son = max((g.zaman for g in kanal + sonra if g.zaman), default=None)
        turler: dict[str, int] = {}
        for g in kanal:
            turler[g.tur_ad] = turler.get(g.tur_ad, 0) + 1
        gor: dict[str, int] = {}
        for g in kanal:
            gor[g.gorunurluk_ad] = gor.get(g.gorunurluk_ad, 0) + 1
        hd = v.hesap_durum[anahtar]
        hesaplar.append({
            "anahtar": anahtar, "ad": HESAP_AD[anahtar], "toplam": len(kanal), "turler": turler, "gorunurluk": gor,
            "son": son, "son_tr": tr_zaman(son), "son_once": ne_zaman_once(son, simdi),
            "son_7_gun": sum(1 for g in yayinlanan if g.zaman >= simdi - timedelta(days=7)),
            "liste_durum": hd["durum"], "liste_hata": hd["hata"],
            "liste_guncelleme": hd.get("guncelleme"), "liste_sonrasi": len(sonra),
            "defter_yalniz": sum(1 for g in v.hesap(anahtar) if g.kaynak == "defter" and not g.liste_sonrasi),
        })
    takipci = {}
    for k, h in (v.hesap_olcum or {}).items():
        if not isinstance(h, dict):
            continue
        if k == "instagram|tr":
            takipci["ctrl_agame_instagram"] = _int(h.get("takipci"))
        elif k == "youtube|tr":
            takipci["ctrl_agame_youtube"] = _int(h.get("abone"))
        elif k == "youtube|klip":
            takipci["komixi_youtube"] = _int(h.get("abone"))
    for h in hesaplar:
        h["takipci"] = takipci.get(h["anahtar"])
    klip_say: dict[str, int] = {}
    for k in v.klipler:
        klip_say[k.durum] = klip_say.get(k.durum, 0) + 1
    return {"hesaplar": hesaplar, "klip_say": klip_say, "klip_toplam": len(v.klipler),
            "kaynak_say": len((v.kaynaklar or {}).get("kaynaklar") or [])}
