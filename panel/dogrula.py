"""Panel yazma isteklerinin ortak doğrulayıcısı (konteyner ve sunucudaki yazıcı aynı dosyayı kullanır).

Yazıcı yalnız buradaki izin listesindeki dosyalara, yalnız izinli alanlara ve yalnız şemayı geçen
sonuçla dokunur. Panel aynı denetimi önizlemede de çalıştırır; böylece bozuk dosya hiçbir yoldan
yazılamaz. Yalnız standart kitaplık.

İstek zarfı (konteyner → yazıcı, JSON):
  {"surum": 1, "id": "<32 hex>", "olusturma": iso, "son": iso, "kim": "...", "mesaj": "...",
   "tur": "yama" | "komut_ekle", "dosya": "<izinli yol>",
   "yamalar": [{"yol": [...], "eski": <değer>, "yeni": <değer>}],   # tur=yama
   "komut": {...}}                                                 # tur=komut_ekle
`eski` / `yeni` anahtarı yoksa "alan yok" demektir (ekleme / kaldırma). Yol parçası "#<id>" listede
o kimlikli öğeyi seçer. Uygulamadan önce o anki değer `eski`ye eşit olmalı; değilse çakışma.
Geri alma, yamaların tersidir (eski ↔ yeni) ve aynı denetimden geçer.
"""
from __future__ import annotations

import copy
import hashlib
import ipaddress
import json
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from . import jsonmetin
from . import icerik_kurallari as ik

SURUM = 1
AYAR = "sosyal/ayarlar.json"
KAYNAK = "otomasyon/kaynaklar.json"
OZEL = "sosyal/kuyruk-ozel.json"
KOMUT = "sosyal/panel-komut-kuyruk.json"
SONUC = "sosyal/panel-komut-sonuc.json"     # yayın akışı yazar; panel yalnız okur
STIL = "otomasyon/stiller.json"             # Komixi yazı stilleri (Faz C); PC render kodu okur

# dosya -> geri alınabilir mi (komut kuyruğu yalnız eklenir, geri alınmaz)
DOSYALAR = {AYAR: True, KAYNAK: True, OZEL: True, KOMUT: False, STIL: True}
DOSYALAR.update({ik.METIN: True, ik.MODEL: True, ik.YAYINCI: True})

PLATFORMLAR = ("x", "reddit", "instagram", "instagram_reel", "youtube")
DILLER = ("tr", "en", "fr", "es", "de", "nl", "zh")
TURLER = ("haber", "takvim", "firsat", "ucretsiz", "rehber", "arsiv", "klip", "derleme")
ROLLER = ("resmi", "kesif", "karma")
KOMUT_TURLERI = ("simdi_paylas", "komixi_paylas", "komixi_iptal", "kesit_paylas", "yayin_guncelle", "yayin_geri_al")
YAYIN_TURLERI = ("yayin_guncelle", "yayin_geri_al")  # E1: yayındaki ctrl-agame YouTube videosunun metnini düzenleme
YT_VIDEO_KIMLIK = re.compile(r"^[A-Za-z0-9_-]{11}$")
YAYIN_BICIM = re.compile(r"^[a-z_]{1,20}$")
# Faz D: panelden yüklenen kesit. Kanal -> izinli platformlar (Komixi yalnız YouTube Shorts; Cio, 2026-12-15).
KESIT_KANALLARI = {"ctrl-agame": ("youtube", "instagram"), "komixi": ("youtube",)}
KESIT_POSTER = re.compile(r"^[0-9a-f]{64}\.jpg$")
# Komixi paylaşım kipi: paylas = sınırlar ve sessiz saat geçerli; zamanla = o saatten önce gitmez;
# simdi = sessiz saat ve aralık/günlük açık sınır atlanır (yalnız Komixi günlük toplam tavanı kalır).
KOMIXI_KIPLERI = ("paylas", "zamanla", "simdi")
KOMIXI_KOMUT_SURESI = timedelta(days=8)
EN_COK_YAMA = 80
EN_COK_ISTEK_BAYT = 256 * 1024
EN_COK_STIL_ISTEK_BAYT = 4 * 1024 * 1024
KOMUT_SURESI = timedelta(hours=6)

# Düzenlenebilir ayar alanları: (yol, tür, en_az, en_çok). Etiket ve açıklama settings_tr'den gelir.
AYAR_ALANLARI: list[tuple[tuple, str, float | None, float | None]] = [
    (("calisma_basina_en_fazla",), "tam", 1, 10),
    (("en_eski_gun",), "tam", 1, 30),
    *[(("gunluk_en_fazla", p), "tam", 0, 20) for p in PLATFORMLAR],
    (("haber_disi_gunluk_en_fazla", "instagram"), "tam", 0, 20),
    (("video", "gunluk_en_fazla"), "tam", 0, 20),
    (("instagram_en_az_ara_saat",), "ondalik", 0, 24),
    (("video_en_az_ara_saat",), "ondalik", 0, 24),
    (("ayni_konu_ara_saat",), "ondalik", 0, 168),
    (("ayni_oyun_ara_saat",), "ondalik", 0, 336),
    (("ayni_oyun_ara_saat_ana_konu",), "ondalik", 0, 168),
    (("video_sessiz_saat_utc", "bas"), "saat", 0, 23),
    (("video_sessiz_saat_utc", "son"), "saat", 0, 23),
    (("tercih_saat", "instagram_reel"), "aralik", 0, 23),
    (("tercih_saat", "youtube"), "aralik", 0, 23),
    *[(("hesaplar", d, p), "bool", None, None) for d in DILLER for p in PLATFORMLAR],
    *[(("turler", t), "bool", None, None) for t in TURLER],
    (("klip", "youtube"), "bool", None, None),
    (("klip", "gunluk_en_fazla", "youtube"), "tam", 0, 20),
    (("klip", "derleme_gunluk_en_fazla"), "tam", 0, 10),
    (("klip", "komixi_gunluk_toplam"), "tam", 0, 30),
    (("klip", "en_az_ara_saat"), "ondalik", 0, 48),
    (("klip", "sessiz_saat_utc", "bas"), "saat", 0, 23),
    (("klip", "sessiz_saat_utc", "son"), "saat", 0, 23),
    (("klip", "otomatik_taze_saat"), "tam", 1, 168),
    (("klip", "otomatik_yayinci_basina"), "tam", 0, 30),
    (("klip", "otomatik_kuyruk_gun"), "tam", 0, 14),
    (("klip", "juri_min_puan"), "tam", 1, 10),
]
AYAR_YOLLARI = {a[0]: a for a in AYAR_ALANLARI}
# Cio'nun kararı (2026-12-15): Komixi yalnız YouTube Shorts; gizli otomatik yükleme yok.
KILITLI = {("klip", "instagram"): False, ("klip", "otomatik_gizli"): False}
AYAR_ZORUNLU = ("gunluk_en_fazla", "hesaplar", "turler", "klip", "video")

SINIR_ALANLARI = {"tur_basina": (1, 20), "gunluk": (1, 100), "son_saat": (1, 336), "en_az_hype": (0, 10),
                  "kaynak_basina": (1, 50), "yazim_deneme": (0, 50), "kesif_yazim_deneme": (0, 50)}
KAYNAK_ANAHTARLARI = {"id", "ad", "url", "rss", "api", "yol", "bicim", "appid", "rol", "yayin_grubu", "kapali"}
KIMLIK = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
OGE_KIMLIK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$")
HEX32 = re.compile(r"^[0-9a-f]{32}$")
HEX16 = re.compile(r"^[0-9a-f]{16}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
OZEL_ANAHTARLARI = {"iptal", "ertele_kadar", "oncelik", "metin", "zaman", "kim"}


class Hata(ValueError):
    """Kullanıcıya gösterilebilir doğrulama hatası (Türkçe)."""


class Cakisma(Hata):
    """Dosya bu arada değişti: yama eski değerle uyuşmuyor."""


_YOK = object()


def simdi() -> datetime:
    return datetime.now(timezone.utc)


def iso(d: datetime) -> str:
    return d.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def zaman(s) -> datetime | None:
    if not isinstance(s, str) or len(s) > 40:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def yol_metni(yol) -> str:
    return ".".join(str(p) for p in yol)


# ======================================================================= yama
def _adim(dugum, parca, olustur: bool):
    if isinstance(dugum, list):
        if not (isinstance(parca, str) and parca.startswith("#")):
            raise Hata("Liste öğesi yalnız kimlikle (#id) seçilebilir.")
        for o in dugum:
            if isinstance(o, dict) and o.get("id") == parca[1:]:
                return o
        return _YOK
    if isinstance(dugum, dict):
        if parca not in dugum:
            if olustur:
                dugum[parca] = {}
                return dugum[parca]
            return _YOK
        return dugum[parca]
    return _YOK


def deger_al(belge, yol):
    d = belge
    for p in yol:
        d = _adim(d, p, False)
        if d is _YOK:
            return _YOK
    return d


def _ata(belge, yol, yeni):
    if yeni is _YOK and deger_al(belge, yol) is _YOK:
        return
    ust = belge
    for p in yol[:-1]:
        ust = _adim(ust, p, True)
        if ust is _YOK or not isinstance(ust, (dict, list)):
            raise Hata(f"Yol bulunamadı: {yol_metni(yol)}")
    son = yol[-1]
    if isinstance(ust, list):
        if not (isinstance(son, str) and son.startswith("#")):
            raise Hata("Liste öğesi yalnız kimlikle (#id) seçilebilir.")
        kimlik = son[1:]
        sira = next((i for i, o in enumerate(ust) if isinstance(o, dict) and o.get("id") == kimlik), None)
        if yeni is _YOK:
            if sira is not None:
                ust.pop(sira)
            return
        if not isinstance(yeni, dict) or yeni.get("id") != kimlik:
            raise Hata("Liste öğesinin kimliği yolla aynı olmalı.")
        if sira is None:
            ust.append(yeni)
        else:
            ust[sira] = yeni
        return
    if yeni is _YOK:
        ust.pop(son, None)
    else:
        ust[son] = yeni


def yama_uygula(belge, yamalar: list[dict]):
    """Yamaları kopya üzerinde uygular; o anki değer `eski` ile uyuşmazsa Cakisma."""
    yeni = copy.deepcopy(belge)
    for y in yamalar:
        yol = y["yol"]
        simdiki = deger_al(yeni, yol)
        beklenen = y.get("eski", _YOK)
        if not (simdiki is _YOK and beklenen is _YOK) and (
                simdiki is _YOK or beklenen is _YOK or not jsonmetin.ayni(simdiki, beklenen)):
            raise Cakisma(f"“{yol_metni(yol)}” bu arada değişmiş. Sayfayı yenileyip yeniden deneyin.")
        _ata(yeni, yol, y.get("yeni", _YOK))
        # Only prune ancestors known to have been absent before the forward patch.
        # A concurrent sibling keeps its parent alive; existing empty parents stay.
        for ust_yol in reversed(y.get("bos_ustleri_sil", [])):
            ust = deger_al(yeni, ust_yol)
            if isinstance(ust, dict) and not ust:
                _ata(yeni, ust_yol, _YOK)
    return yeni


def ters_yamalar(yamalar: list[dict]) -> list[dict]:
    out = []
    for y in reversed(yamalar):
        t = {"yol": list(y["yol"])}
        if "yeni" in y:
            t["eski"] = y["yeni"]
        if "eski" in y:
            t["yeni"] = y["eski"]
        if "olusan_ustler" in y:
            t["bos_ustleri_sil"] = copy.deepcopy(y["olusan_ustler"])
        if "bos_ustleri_sil" in y:
            t["olusan_ustler"] = copy.deepcopy(y["bos_ustleri_sil"])
        out.append(t)
    return out


def fark_yamalari(eski, yeni) -> list[dict]:
    """İki ayar belgesi arasında düzenlenebilir alanlar için yama listesi (form → yama)."""
    out = []
    for alan in AYAR_ALANLARI:
        a, b = deger_al(eski, alan[0]), deger_al(yeni, alan[0])
        if a is _YOK and b is _YOK:
            continue
        if a is not _YOK and b is not _YOK and jsonmetin.ayni(a, b):
            continue
        y = {"yol": list(alan[0])}
        if a is not _YOK:
            y["eski"] = a
        if b is not _YOK:
            y["yeni"] = b
            olusan = [list(alan[0][:i]) for i in range(1, len(alan[0]))
                      if deger_al(eski, alan[0][:i]) is _YOK]
            if olusan:
                y["olusan_ustler"] = olusan
        out.append(y)
    return out


# ======================================================================= şemalar
def _sayi_mi(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def alan_hatasi(tur: str, v, en_az, en_cok) -> str | None:
    if tur == "bool":
        return None if isinstance(v, bool) else "açık/kapalı olmalı"
    if tur in ("tam", "saat"):
        if not isinstance(v, int) or isinstance(v, bool):
            return "tam sayı olmalı"
    elif tur == "ondalik":
        if not _sayi_mi(v):
            return "sayı olmalı"
    elif tur == "aralik":
        if not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in v)):
            return "iki saatten oluşmalı"
        if any(not en_az <= x <= en_cok for x in v):
            return f"saatler {en_az}–{en_cok} arasında olmalı"
        if v[0] == v[1]:
            return "başlangıç ve bitiş aynı olamaz"
        return None
    if en_az is not None and v < en_az or en_cok is not None and v > en_cok:
        return f"{en_az} ile {en_cok} arasında olmalı"
    return None


def ayar_dogrula(b) -> list[str]:
    if not isinstance(b, dict):
        return ["Ayar dosyası bir nesne olmalı."]
    hatalar = [f"“{k}” bölümü eksik." for k in AYAR_ZORUNLU if not isinstance(b.get(k), dict)]
    for yol, tur, en_az, en_cok in AYAR_ALANLARI:
        v = deger_al(b, yol)
        if v is _YOK:
            continue
        h = alan_hatasi(tur, v, en_az, en_cok)
        if h:
            hatalar.append(f"{yol_metni(yol)}: {h}.")
    for yol, deger in KILITLI.items():
        v = deger_al(b, yol)
        if v is not _YOK and v is not deger:
            hatalar.append(f"{yol_metni(yol)} kilitli: Komixi yalnız YouTube Shorts, gizli otomatik yükleme yok.")
    return hatalar


def https_mi(u) -> bool:
    if not isinstance(u, str) or len(u) > 500 or any(c.isspace() for c in u):
        return False
    p = urlsplit(u)
    return p.scheme == "https" and bool(p.hostname) and "." in p.hostname and not p.username and not p.password


def kaynak_hatasi(k) -> list[str]:
    if not isinstance(k, dict):
        return ["Kaynak bir nesne olmalı."]
    h = []
    fazla = set(k) - KAYNAK_ANAHTARLARI
    if fazla:
        h.append(f"Bilinmeyen alan: {', '.join(sorted(fazla))}.")
    if not (isinstance(k.get("id"), str) and KIMLIK.match(k["id"])):
        h.append("Kısa ad 2–40 karakter; küçük harf, rakam ve tire olmalı.")
    if not (isinstance(k.get("ad"), str) and 1 <= len(k["ad"].strip()) <= 60):
        h.append("Görünen ad 1–60 karakter olmalı.")
    if not https_mi(k.get("url")):
        h.append("Sayfa adresi https:// ile başlayan geçerli bir adres olmalı.")
    for a in ("rss", "api"):
        if a in k and not https_mi(k[a]):
            h.append(f"{'RSS' if a == 'rss' else 'Arayüz'} adresi https:// ile başlamalı.")
    if k.get("rol") not in ROLLER:
        h.append("Rol resmî, keşif ya da karma olmalı.")
    if "bicim" in k and k["bicim"] != "steam":
        h.append("Biçim yalnız “steam” olabilir.")
    if k.get("bicim") == "steam" and not (isinstance(k.get("appid"), int) and k["appid"] > 0 and "api" in k):
        h.append("Steam kaynağı uygulama numarası ve arayüz adresi ister.")
    if "yol" in k and not (isinstance(k["yol"], str) and k["yol"].startswith("/") and len(k["yol"]) <= 200):
        h.append("Yol süzgeci “/” ile başlamalı.")
    if not any(a in k for a in ("rss", "api", "yol")):
        h.append("RSS adresi, arayüz adresi ya da yol süzgecinden biri gerekli.")
    if "yayin_grubu" in k and not (isinstance(k["yayin_grubu"], str) and KIMLIK.match(k["yayin_grubu"])):
        h.append("Yayın grubu küçük harf, rakam ve tire olmalı.")
    if "kapali" in k and not isinstance(k["kapali"], bool):
        h.append("Kapalı alanı açık/kapalı olmalı.")
    return h


def kaynaklar_dogrula(b) -> list[str]:
    if not isinstance(b, dict) or not isinstance(b.get("kaynaklar"), list) or not isinstance(b.get("sinirlar"), dict):
        return ["Kaynak dosyası bozuk: kaynaklar ve sınırlar bölümü gerekli."]
    h = []
    for a, (en_az, en_cok) in SINIR_ALANLARI.items():
        v = b["sinirlar"].get(a)
        if v is None:
            continue
        e = alan_hatasi("tam", v, en_az, en_cok)
        if e:
            h.append(f"sinirlar.{a}: {e}.")
    gorulen = set()
    for k in b["kaynaklar"]:
        for e in kaynak_hatasi(k):
            h.append(f"{k.get('id', '?') if isinstance(k, dict) else '?'}: {e}")
        if isinstance(k, dict):
            if k.get("id") in gorulen:
                h.append(f"{k.get('id')}: aynı kısa ad iki kez var.")
            gorulen.add(k.get("id"))
    if not any(isinstance(k, dict) and not k.get("kapali") for k in b["kaynaklar"]):
        h.append("En az bir kaynak açık kalmalı.")
    if not isinstance(b.get("resmi_alanlar", []), list):
        h.append("Resmî alan listesi bozuk.")
    return h


def _metin_hatasi(m) -> list[str]:
    if not isinstance(m, dict):
        return ["Metin bir nesne olmalı."]
    h = []
    for dil, d in m.items():
        if dil not in DILLER or not isinstance(d, dict) or set(d) - {"baslik", "ozet"}:
            h.append(f"{dil}: yalnız başlık ve özet değiştirilebilir.")
            continue
        if "baslik" in d and not (isinstance(d["baslik"], str) and 3 <= len(d["baslik"].strip()) <= 160):
            h.append(f"{dil}: başlık 3–160 karakter olmalı.")
        if "ozet" in d and not (isinstance(d["ozet"], str) and 3 <= len(d["ozet"].strip()) <= 600):
            h.append(f"{dil}: özet 3–600 karakter olmalı.")
    return h


def ozel_dogrula(b) -> list[str]:
    if not isinstance(b, dict) or not isinstance(b.get("ogeler"), dict):
        return ["Sıra düzeltme dosyası bozuk."]
    h = []
    if len(b["ogeler"]) > 500:
        h.append("Sıra düzeltmesi en çok 500 öğe olabilir.")
    for kimlik, o in b["ogeler"].items():
        if not OGE_KIMLIK.match(str(kimlik)) or not isinstance(o, dict):
            h.append(f"{kimlik}: geçersiz öğe.")
            continue
        if set(o) - OZEL_ANAHTARLARI:
            h.append(f"{kimlik}: bilinmeyen alan.")
        if "iptal" in o and o["iptal"] is not True:
            h.append(f"{kimlik}: iptal yalnız true olabilir.")
        if "ertele_kadar" in o and zaman(o["ertele_kadar"]) is None:
            h.append(f"{kimlik}: erteleme zamanı geçersiz.")
        if "oncelik" in o and not (isinstance(o["oncelik"], int) and not isinstance(o["oncelik"], bool)
                                   and -1000 <= o["oncelik"] <= 1000):
            h.append(f"{kimlik}: öncelik −1000 ile 1000 arasında tam sayı olmalı.")
        if "metin" in o:
            h += [f"{kimlik}: {e}" for e in _metin_hatasi(o["metin"])]
        if not any(a in o for a in ("iptal", "ertele_kadar", "oncelik", "metin")):
            h.append(f"{kimlik}: boş düzeltme.")
    return h


ELLE = ("kesit_paylas", "komixi_paylas")
DEFTER = "sosyal/gonderilenler.json"


IG_GORSEL_ADLARI = ("instagram_gorsel", "instagram_album")


def gorsel_ozeti(gorseller):
    if not (isinstance(gorseller, list) and 1 <= len(gorseller) <= 10
            and all(isinstance(s, str) and HEX64.fullmatch(s) for s in gorseller)):
        raise Hata("Görsel listesi geçersiz.")
    return hashlib.sha256(("ig-jpeg-v1:" + ",".join(gorseller)).encode("ascii")).hexdigest()


def gorsel_dogrula(k):
    if "gorseller" not in k and k.get("ad") not in IG_GORSEL_ADLARI:
        return
    sha = gorsel_ozeti(k.get("gorseller"))
    if (k.get("tur") != "kesit_paylas" or k.get("kanal") != "ctrl-agame" or k.get("dil") != "tr"
            or k.get("platformlar") != ["instagram"] or "poster" in k
            or k.get("ad") != ("instagram_gorsel" if len(k["gorseller"]) == 1 else "instagram_album")
            or k.get("video_sha256") != sha or k.get("ham_sha256") != sha):
        raise Hata("Instagram görseli, sırası veya hedefi geçersiz.")
    hedef_dogrula(k)


def hedefler(k):
    return ["youtube"] if k["tur"] == "komixi_paylas" else k["platformlar"]


def hedef_dondur(k, ayar):
    komixi = k.get("kanal", "komixi") == "komixi"
    a = (ayar.get("klip") if komixi else (ayar.get("hesaplar") or {}).get("tr")) or {}
    k["hesaplar"] = {p: a.get("youtube_kanal_kimligi" if p == "youtube" else "instagram_kullanici_kimligi")
                     for p in hedefler(k)}
    k["gizlilik"] = "public"
    hedef_dogrula(k)


def yayin_hedefleri(ayar):
    """Return validated, disjoint channel bindings for authenticated readiness."""
    komixi = {"tur": "komixi_paylas"}
    ctrl = {"tur": "kesit_paylas", "kanal": "ctrl-agame", "platformlar": ["youtube", "instagram"]}
    for k in (komixi, ctrl):
        hedef_dondur(k, ayar)
    if komixi["hesaplar"]["youtube"] == ctrl["hesaplar"]["youtube"]:
        raise Hata("YouTube kanalları farklı olmalı.")
    return {"klip": komixi["hesaplar"], "tr": ctrl["hesaplar"]}


def yayin_hedef_ozeti(ayar):
    return hashlib.sha256(json.dumps(yayin_hedefleri(ayar), sort_keys=True).encode()).hexdigest()


def tekrar_izni(k, onceki, nesil, izin):
    """Only a separate explicit approval may call this. One destination per repost."""
    bilgi = dict(onceki=onceki, nesil=nesil, izin=izin)
    bag = {a: k.get(a) for a in ("id", "tur", "oge", "kanal", "video_sha256", "ham_sha256", "metin_ozeti",
                                  "hesaplar", "gizlilik", "kip", "zaman", "imza", "poster", "surum_no")}
    if "gorseller" in k:
        bag.update(ad=k.get("ad"), gorseller=k["gorseller"])
    ham = json.dumps([bag, bilgi], sort_keys=True, separators=(",", ":")).encode()
    return {**bilgi, "ozet": hashlib.sha256(ham).hexdigest()}


def hedef_dogrula(k, ayar=None):
    h = k.get("hesaplar")
    if (k.get("gizlilik") != "public" or not isinstance(h, dict) or not h or set(h) != set(hedefler(k))
            or any(not isinstance(v, str) or not re.fullmatch(
                r"UC[A-Za-z0-9_-]{22}" if p == "youtube" else r"[0-9]{1,30}", v) for p, v in h.items())):
        raise Hata("Yayın hesabı doğrulanamadı. Önce hedef hesap kimliğini ayarlayın.")
    if ayar is not None:
        yeni = dict(k)
        yeni.pop("tekrar", None)
        hedef_dondur(yeni, ayar)
        if h != yeni["hesaplar"]:
            raise Hata("Yayın hesabı değişti. Yeniden onaylayın.")
    if "tekrar" in k:
        t = k["tekrar"]
        if not (len(h) == 1 and isinstance(t, dict) and type(t.get("nesil")) is int and t["nesil"] >= 2
                and all(isinstance(t.get(a), str) and HEX32.fullmatch(t[a]) for a in ("onceki", "izin"))
                and t == tekrar_izni(k, t["onceki"], t["nesil"], t["izin"])):
            raise Hata("Yeniden paylaşım onayı geçersiz.")


def yayin_kontrol(k, komutlar, sonuclar, defter, *, yurut=False):
    """Queue and ledger are from the same revision. Never release a hold on a cancellation request alone."""
    gorsel_dogrula(k)
    hedef_dogrula(k)
    if not (isinstance(komutlar, list) and isinstance(sonuclar, dict) and isinstance(defter, dict)
            and all(isinstance(x, dict) for x in (*komutlar, *sonuclar.values(), *defter.values()))):
        raise Hata("Yayın kayıtları okunamadı.")
    tekrar = k.get("tekrar")
    kanal = k.get("kanal", "komixi")
    def ayni(x):
        return (x.get("oge", x.get("id")) == k["oge"] or x.get("video_sha256") == k["video_sha256"]
                or (k.get("ham_sha256") and x.get("ham_sha256") == k["ham_sha256"]))

    for p, hesap in k["hesaplar"].items():
        dolu = Hata(("YouTube" if p == "youtube" else "Instagram") +
                    " için aynı video zaten paylaşılmış, bekliyor veya sonucu belirsiz.")
        basarilar = {}
        for key, r in defter.items():
            if tekrar and r.get("izin") == tekrar["izin"]:
                raise dolu
            parca = key.split("|")
            if not ayni(r) and parca[0].split("@", 1)[0] != k["oge"]:
                continue
            if r.get("platform", parca[2] if len(parca) >= 3 else p) != p:
                continue
            eski = r.get("hesap") or (parca[1] if len(parca) >= 2 else None)
            if r.get("hesap_kimligi"):
                if r["hesap_kimligi"] != hesap:
                    continue
            elif eski == "klip" and kanal != "komixi":
                continue
            if r.get("durum") == "gonderilmedi" and r.get("asama") == "durdu":
                continue
            if "gorseller" in k or "gorseller" in r or r.get("ad") in IG_GORSEL_ADLARI:
                if ("gorseller" not in k or "poster" in r or r.get("ad") != k["ad"]
                        or r.get("bicim") != k["ad"].removeprefix("instagram_")
                        or r.get("gorseller") != k["gorseller"] or r.get("ham_sha256") != k["ham_sha256"]):
                    raise dolu
            if not (tekrar and r.get("durum") == "tamam" and r.get("dogrulandi") is True
                    and r.get("gizlilik") == "public" and r.get("hesap_kimligi") == hesap
                    and r.get("video_sha256") == k["video_sha256"] and r.get("platform") == p
                    and isinstance(r.get("kimlik"), str) and re.fullmatch(
                        r"[A-Za-z0-9_-]{11}" if p == "youtube" else r"[0-9]{1,30}", r["kimlik"])
                    and isinstance(r.get("panel_komut"), str) and HEX32.fullmatch(r["panel_komut"])
                    and type(r.get("nesil")) is int and r["nesil"] >= 1 and r["nesil"] not in basarilar):
                raise dolu
            basarilar[r["nesil"]] = r
        if tekrar:
            son = basarilar.get(max(basarilar, default=0))
            # Same verified bytes and destination. A fresh draft and caption are bound by tekrar_izni.
            if (not son or son["panel_komut"] != tekrar["onceki"] or son["nesil"] + 1 != tekrar["nesil"]
                    or any(r["panel_komut"] == k["id"] for r in basarilar.values())):
                raise Hata("Önceki doğrulanmış yayın değişti veya bulunamadı.")
        for x in komutlar:
            if x.get("tur") not in ELLE or (yurut and x.get("id") == k["id"]):
                continue
            if tekrar and (x.get("tekrar") or {}).get("izin") == tekrar["izin"]:
                raise dolu
            if not ayni(x) or p not in hedefler(x):
                continue
            if (x.get("hesaplar") or {}).get(p) != hesap and x.get("kanal", "komixi") != kanal:
                continue
            sonuc = sonuclar.get(x["id"], {})
            durum = (sonuc.get("hedefler") or {}).get(p, sonuc.get("durum"))
            if durum in ("iptal", "gonderilmedi", "suresi_doldu"):
                continue
            if tekrar and any(r["panel_komut"] == x["id"] for r in basarilar.values()):
                continue
            raise dolu


def yayin_belge(kok, yol, varsayilan=None):
    try:
        obj = json.loads((kok / yol).read_text(encoding="utf-8"))
        if isinstance(obj, dict):
            return obj
    except FileNotFoundError:
        if varsayilan is not None:
            return varsayilan
    except (OSError, ValueError):
        pass
    raise Hata("Yayın kayıtları okunamadı.")


def kuyruge_yayin(k, kok, komutlar):
    hedef_dogrula(k, yayin_belge(kok, AYAR))
    sonuc = yayin_belge(kok, SONUC, {"sonuclar": {}}).get("sonuclar")
    yayin_kontrol(k, komutlar, sonuc, yayin_belge(kok, DEFTER))
    if k["id"] in sonuc:
        raise Hata("Bu komut daha önce işlendi.")
    return {a: v for a, v in k.items() if a != "metin"}


def komut_hatasi(k, yeni: bool = False) -> list[str]:
    """yeni=True: kuyruğa şimdi eklenen komut. Komixi komutu onay anında gösterilen sürümü (kütüphane imzası +
    başlık/açıklama/etiket özeti) taşımak zorundadır; kuyrukta kalmış eski biçim komut şemayı bozmaz,
    iş akışı onu tahmin etmeden açık bir sonuçla reddeder."""
    if not isinstance(k, dict):
        return ["Komut bir nesne olmalı."]
    h = []
    komixi = k.get("tur") == "komixi_paylas"
    iptal = k.get("tur") == "komixi_iptal"
    kesit = k.get("tur") == "kesit_paylas"
    yayin = k.get("tur") in YAYIN_TURLERI
    izinli = {"id", "tur", "oge", "dil", "ad", "olusturma", "son", "kim"} | (
        {"kip", "zaman", "imza", "metin_ozeti", "video_sha256"} if komixi else {"hedef"} if iptal else
        {"kip", "zaman", "kanal", "platformlar", "metin", "metin_ozeti", "video_sha256", "poster", "surum_no"}
        if kesit else {"bicim", "kimlik", "alanlar", "onceki_ozet", "metin_ozeti"}
        if k.get("tur") == "yayin_guncelle" else {"bicim", "kimlik", "hedef"} if yayin else set())
    if komixi or kesit:
        izinli |= {"hesaplar", "gizlilik", "tekrar"}
        if kesit:
            izinli.update(("ham_sha256", "gorseller"))
            if ("ham_sha256" in k or yeni) and not HEX64.fullmatch(str(k.get("ham_sha256") or "")):
                h.append("Kaynak video özeti geçersiz.")
        if yeni or any(a in k for a in ("hesaplar", "gizlilik", "tekrar", "gorseller")):
            try:
                hedef_dogrula(k)
            except (Hata, KeyError, TypeError, ValueError):
                h.append("Yayın hesabı veya yeniden paylaşım izni geçersiz.")
        if yeni and kesit and "metin" not in k:
            h.append("Paylaşım metni eksik.")
    if set(k) - izinli:
        h.append("Komutta bilinmeyen alan.")
    if not (isinstance(k.get("id"), str) and HEX32.match(k["id"])):
        h.append("Komut kimliği geçersiz.")
    if k.get("tur") not in KOMUT_TURLERI:
        h.append("Komut türü geçersiz.")
    if not (isinstance(k.get("oge"), str) and OGE_KIMLIK.match(k["oge"])):
        h.append("Öğe kimliği geçersiz.")
    if k.get("dil") not in DILLER:
        h.append("Dil geçersiz.")
    if k.get("ad") not in PLATFORMLAR and not (kesit and k.get("ad") in IG_GORSEL_ADLARI):
        h.append("Hedef geçersiz.")
    o, s = zaman(k.get("olusturma")), zaman(k.get("son"))
    if not o or not s or not timedelta(0) < s - o <= (KOMIXI_KOMUT_SURESI if komixi or iptal or kesit else timedelta(hours=24)):
        h.append("Komut süresi geçersiz.")
    if iptal:
        # "Paylaşımı iptal et": hedef, aynı klibin komixi_paylas komutu. İş akışı hedefi yüklemeden düşürür.
        if k.get("ad") != "youtube" or k.get("dil") != "tr":
            h.append("Komixi klibi yalnız YouTube Shorts olarak paylaşılır.")
        if not (isinstance(k.get("hedef"), str) and HEX32.match(k["hedef"])) or k.get("hedef") == k.get("id"):
            h.append("İptal edilecek komut geçersiz.")
    if komixi:
        # Cio'nun kararı (2026-12-15): Komixi yalnız YouTube Shorts, yalnız Türkçe klip hesabı.
        if k.get("ad") != "youtube" or k.get("dil") != "tr":
            h.append("Komixi klibi yalnız YouTube Shorts olarak paylaşılır.")
        if k.get("kip") not in KOMIXI_KIPLERI:
            h.append("Paylaşım kipi geçersiz.")
        z = zaman(k.get("zaman")) if "zaman" in k else None
        if k.get("kip") == "zamanla":
            if not z or not o or not s or not o <= z < s:
                h.append("Zamanlanan saat geçersiz.")
        elif "zaman" in k:
            h.append("Zaman yalnız zamanlanmış paylaşımda verilir.")
        surum = [a for a in ("imza", "metin_ozeti") if a in k]
        if surum and not (isinstance(k.get("imza"), str) and HEX16.match(k["imza"])
                          and isinstance(k.get("metin_ozeti"), str) and HEX64.match(k["metin_ozeti"])):
            h.append("Onaylanan sürüm bilgisi geçersiz.")
        elif yeni and not surum:
            h.append("Komutta onaylanan sürüm bilgisi yok; sayfayı yenileyip yeniden Paylaş'a bas.")
        if ('video_sha256' in k or yeni) and not HEX64.fullmatch(str(k.get('video_sha256') or '')):
            h.append("Onaylanan video özeti eksik veya geçersiz; yeniden Paylaş'a bas.")
    if kesit:
        h += _kesit_komut_hatasi(k, o, s)
    if yayin:
        h += _yayin_komut_hatasi(k)
    return h


def _yayin_komut_hatasi(k: dict) -> list[str]:
    """E1: yalnız ctrl-agame YouTube (dil tr). Komixi (dil klip) ve Instagram bu komutla düzenlenmez."""
    from . import paylasim_kurallari as pk
    h = []
    if k.get("ad") != "youtube" or k.get("dil") != "tr":
        h.append("Yalnız ctrl-agame YouTube videoları düzenlenebilir.")
    if not (isinstance(k.get("kimlik"), str) and YT_VIDEO_KIMLIK.match(k["kimlik"])):
        h.append("Video kimliği geçersiz.")
    if not (isinstance(k.get("bicim"), str) and YAYIN_BICIM.match(k["bicim"])):
        h.append("Video biçimi geçersiz.")
    if k.get("tur") == "yayin_guncelle":
        a = k.get("alanlar")
        if not isinstance(a, dict) or not a:
            h.append("Düzenlenecek alan yok.")
        else:
            h += pk.yt_metin_hatalari(a)
        if not all(isinstance(k.get(x), str) and HEX64.match(k[x]) for x in ("onceki_ozet", "metin_ozeti")):
            h.append("Onaylanan metin özeti geçersiz.")
        elif isinstance(a, dict) and a and pk.yt_alan_ozeti(a) != k["metin_ozeti"]:
            h.append("Komuttaki metin onaylanan metinle aynı değil.")
    elif not (isinstance(k.get("hedef"), str) and HEX32.match(k["hedef"])) or k.get("hedef") == k.get("id"):
        h.append("Geri alınacak düzenleme geçersiz.")
    return h


def _metin_ozeti(metin: dict) -> str:
    """tools/klip_sosyal.metin_ozeti ve panel/komixi_c.metin_ozeti ile aynı kanonik özet."""
    kanon = {"baslik": metin.get("baslik", ""), "aciklama": metin.get("aciklama", ""),
             "etiketler": list(metin.get("etiketler") or [])}
    return hashlib.sha256(json.dumps(kanon, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def kesit_metin_hatalari(metin, platformlar) -> list[str]:
    """Validate the exact approved fields. A Reel has only a caption."""
    from .paylasim_kurallari import yt_metin_hatalari
    if (not isinstance(platformlar, (list, tuple)) or not platformlar
            or any(p not in ("youtube", "instagram") for p in platformlar)
            or len(set(platformlar)) != len(platformlar)):
        return ["Paylaşım hedefi geçersiz."]
    if not isinstance(metin, dict) or set(metin) != {"baslik", "aciklama", "etiketler"}:
        return ["Paylaşım metni eksik."]
    b, a, e = metin["baslik"], metin["aciklama"], metin["etiketler"]
    if not isinstance(b, str) or not isinstance(a, str):
        return ["Başlık ve açıklama metin olmalı."]
    if (not isinstance(e, list) or any(not isinstance(v, str) or re.search(
            r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]", v) for v in (b, a, *e))
            or any(not v.strip() or "\n" in v or "\r" in v for v in e)):
        return ["Paylaşım metni veya etiketler geçersiz."]
    h = []
    if "youtube" in platformlar:
        h.extend(yt_metin_hatalari(metin))
    elif b or e:
        h.append("Instagram için yalnız açıklamayı kullanın. Etiketleri açıklamaya yazın.")
    if "instagram" in platformlar and len(a) > 2200:
        h.append("Instagram açıklaması en çok 2200 karakter olabilir.")
    return h


def _kesit_komut_hatasi(k: dict, o, s) -> list[str]:
    """Yazıcıda metin, ortak kuyrukta yalnız özeti bulunur."""
    h = []
    kanal, pl = k.get("kanal"), k.get("platformlar")
    if kanal not in KESIT_KANALLARI:
        h.append("Kanal geçersiz.")
    elif kanal == "komixi" and pl != ["youtube"]:
        h.append("Komixi klibi yalnız YouTube Shorts olarak paylaşılır.")
    elif (not isinstance(pl, list) or not pl or any(p not in KESIT_KANALLARI[kanal] for p in pl)
          or len(set(pl)) != len(pl)):
        h.append("Paylaşım hedefi geçersiz.")
    elif "gorseller" in k or k.get("ad") in IG_GORSEL_ADLARI:
        try:
            gorsel_dogrula(k)
        except Hata as e:
            h.append(str(e))
    elif k.get("ad") != ("youtube" if "youtube" in pl else "instagram_reel"):
        h.append("Hedef geçersiz.")
    if k.get("dil") != "tr":
        h.append("Dil geçersiz.")
    if not (isinstance(k.get("oge"), str) and re.fullmatch(r"kesit-[0-9a-f]{32}", k["oge"])):
        h.append("Öğe kimliği geçersiz.")
    if k.get("kip") not in KOMIXI_KIPLERI:
        h.append("Paylaşım kipi geçersiz.")
    z = zaman(k.get("zaman")) if "zaman" in k else None
    if k.get("kip") == "zamanla":
        if not z or not o or not s or not o <= z < s:
            h.append("Zamanlanan saat geçersiz.")
    elif "zaman" in k:
        h.append("Zaman yalnız zamanlanmış paylaşımda verilir.")
    m = k.get("metin")
    if "metin" not in k and "hesaplar" in k:
        pass  # Git yalnız onay özetini taşır.
    else:
        h.extend(kesit_metin_hatalari(m, pl))
        if not h and k.get("metin_ozeti") != _metin_ozeti(m):
            h.append("Onaylanan metin özeti tutmuyor.")
    if not (isinstance(k.get("metin_ozeti"), str) and HEX64.match(k["metin_ozeti"])):
        h.append("Onaylanan metin özeti tutmuyor.")
    if not HEX64.fullmatch(str(k.get("video_sha256") or "")):
        h.append("Onaylanan video özeti eksik veya geçersiz; yeniden Paylaş'a bas.")
    if "poster" in k and not (isinstance(k["poster"], str) and KESIT_POSTER.match(k["poster"])):
        h.append("Kapak adı geçersiz.")
    if "surum_no" in k and not (type(k["surum_no"]) is int and 1 <= k["surum_no"] <= 10_000):
        h.append("Sürüm numarası geçersiz.")
    return list(dict.fromkeys(h))


def komutlar_dogrula(b) -> list[str]:
    if not isinstance(b, dict) or not isinstance(b.get("komutlar"), list):
        return ["Komut kuyruğu bozuk."]
    h = []
    gorulen = set()
    for k in b["komutlar"]:
        h += komut_hatasi(k)
        if isinstance(k, dict):
            if k.get("id") in gorulen:
                h.append("Aynı komut iki kez var.")
            gorulen.add(k.get("id"))
    if sum(1 for k in b["komutlar"] if not isinstance(k, dict) or k.get("tur") not in ELLE) > 300:
        h.append("Komut kuyruğu çok uzun.")
    return h


def stiller_dogrula(b) -> list[str]:
    """Render kodunun kullandığı doğrulayıcının aynısı (panel/stil_kurallari.py)."""
    from .stil_kurallari import dogrula as _stil
    return _stil(b)


STIL_YOLLARI = {("stiller",), ("varsayilan",), ("surum",), ("yazi_tipleri",), ("instagram",)}
SEMA = {AYAR: ayar_dogrula, KAYNAK: kaynaklar_dogrula, OZEL: ozel_dogrula, KOMUT: komutlar_dogrula, STIL: stiller_dogrula}
SEMA.update({ik.METIN: ik.metinler_dogrula, ik.MODEL: ik.modeller_dogrula, ik.YAYINCI: ik.yayincilar_dogrula})
BOS_BELGE = {OZEL: {"surum": 1, "_aciklama": "Panelin sıra düzeltmeleri (iptal, erteleme, öncelik, metin). "
                                              "Elle değiştirme; panel yazar, sosyal_kuyruk.py okur.", "ogeler": {}},
             KOMUT: {"surum": 1, "_aciklama": "Panelin 'Şimdi paylaş' ve Komixi paylaşım komutları (yalnız eklenir). "
                                               "sosyal_yayinla.py işler, sonucu panel-komut-sonuc.json'a yazar.",
                     "komutlar": []}}


BOS_BELGE.update({ik.METIN: {"haber": {}, "senaryo": {}}, ik.MODEL: {"haber": {}, "klip": {}}})

# ======================================================================= yama izinleri
def yama_izinli(dosya: str, yol: list) -> bool:
    t = tuple(yol)
    if dosya == ik.YAYINCI:
        return t == ("yayincilar",)
    if dosya in (ik.METIN, ik.MODEL):
        return len(t) == 2 and t[0] in BOS_BELGE[dosya] and bool(ik.KIMLIK.fullmatch(t[1]))
    if dosya == AYAR:
        return t in AYAR_YOLLARI
    if dosya == KAYNAK:
        return (len(t) == 2 and t[0] == "kaynaklar" and isinstance(t[1], str) and t[1].startswith("#")
                and bool(KIMLIK.match(t[1][1:]))) or (len(t) == 2 and t[0] == "sinirlar" and t[1] in SINIR_ALANLARI)
    if dosya == OZEL:
        return len(t) == 2 and t[0] == "ogeler" and isinstance(t[1], str) and bool(OGE_KIMLIK.match(t[1]))
    if dosya == STIL:
        return t in STIL_YOLLARI
    return False


def _denetim_karakteri(m: str) -> bool:
    return any(ord(c) < 32 or 0x7f <= ord(c) < 0xa0 or c in "\u2028\u2029" for c in m)


def istek_dogrula(istek, an: datetime | None = None) -> None:
    """Zarfın biçimini ve izinlerini denetler; uymazsa Hata."""
    an = an or simdi()
    if not isinstance(istek, dict):
        raise Hata("İstek bir nesne olmalı.")
    if istek.get("surum") != SURUM:
        raise Hata("İstek sürümü desteklenmiyor.")
    if not (isinstance(istek.get("id"), str) and HEX32.match(istek["id"])):
        raise Hata("İstek kimliği geçersiz.")
    if istek.get("dosya") not in DOSYALAR:
        raise Hata("Bu dosyaya yazma izni yok.")
    sinir = EN_COK_STIL_ISTEK_BAYT if istek['dosya'] == STIL else EN_COK_ISTEK_BAYT
    if len(json.dumps(istek, ensure_ascii=False).encode('utf-8')) > sinir:
        raise Hata("İstek çok büyük.")
    son = zaman(istek.get("son"))
    if not son or son < an:
        raise Hata("İsteğin süresi dolmuş.")
    if not isinstance(istek.get("mesaj"), str) or not 3 <= len(istek["mesaj"]) <= 200 or _denetim_karakteri(istek["mesaj"]):
        raise Hata("İşlem açıklaması geçersiz.")
    if not isinstance(istek.get("kim"), str) or not 1 <= len(istek["kim"]) <= 60 or _denetim_karakteri(istek["kim"]):
        raise Hata("İşlemi yapan bilgisi geçersiz.")
    if "geri_al" in istek and not (isinstance(istek["geri_al"], str) and re.fullmatch(r"[0-9a-f]{40}", istek["geri_al"])):
        raise Hata("Geri alınacak commit kimliği geçersiz.")
    tur = istek.get("tur")
    if tur == "yama":
        if istek["dosya"] == KOMUT:
            raise Hata("Komut kuyruğu yalnız komut eklenerek değişir.")
        y = istek.get("yamalar")
        if not isinstance(y, list) or not 1 <= len(y) <= EN_COK_YAMA:
            raise Hata("Değişiklik listesi boş ya da çok uzun.")
        for p in y:
            if not isinstance(p, dict) or set(p) - {"yol", "eski", "yeni", "olusan_ustler", "bos_ustleri_sil"} or not isinstance(p.get("yol"), list) \
                    or not p["yol"] or not all(isinstance(s, str) for s in p["yol"]):
                raise Hata("Değişiklik biçimi geçersiz.")
            if not yama_izinli(istek["dosya"], p["yol"]):
                raise Hata(f"Bu alan panelden değiştirilemez: {yol_metni(p['yol'])}")
            for anahtar in ("olusan_ustler", "bos_ustleri_sil"):
                if anahtar not in p:
                    continue
                ustler = p[anahtar]
                izinli = [p["yol"][:i] for i in range(1, len(p["yol"]))]
                if (istek["dosya"] != AYAR or not isinstance(ustler, list)
                        or any(ust not in izinli for ust in ustler)
                        or ustler != [ust for ust in izinli if ust in ustler]):
                    raise Hata("Değişiklik üst yolları geçersiz.")
    elif tur == "komut_ekle":
        if istek["dosya"] != KOMUT:
            raise Hata("Komut yalnız komut kuyruğuna eklenir.")
        h = komut_hatasi(istek.get("komut"), yeni=True)
        if h:
            raise Hata(h[0])
        if (os.getenv("PANEL_YAYIN_ETKIN") == "0"
                and istek["komut"]["tur"] in ("simdi_paylas", "kesit_paylas", "komixi_paylas")):
            raise Hata("Panelden sosyal paylaşım kapalı; istek kuyruğa eklenmedi.")
    else:
        raise Hata("İstek türü geçersiz.")


def uygula(dosya: str, eski_metin: str | None, istek: dict, an: datetime | None = None, *, kok=None) -> str:
    """İsteği dosyanın o anki metnine uygular; şemayı geçen yeni metni döndürür (biçim korunur)."""
    an = an or simdi()
    if eski_metin is None:
        if dosya not in BOS_BELGE:
            raise Hata("Dosya depoda bulunamadı.")
        belge, eski_metin = copy.deepcopy(BOS_BELGE[dosya]), None
    else:
        try:
            belge = json.loads(eski_metin)
        except ValueError as e:
            raise Hata(f"Depodaki dosya okunamadı: {e}") from e
    if istek["tur"] == "yama":
        yeni = yama_uygula(belge, istek["yamalar"])
    else:
        yeni = copy.deepcopy(belge)
        k = istek["komut"]
        mevcut = [x for x in yeni.get("komutlar", []) if isinstance(x, dict) and x.get("id") == k["id"]]
        if mevcut:
            if (k.get("tur") in ELLE or any(x.get("tur") in ELLE for x in mevcut)) and (
                    mevcut != [{a: v for a, v in k.items() if a != "metin"}] or komut_hatasi(k, yeni=True)):
                raise Hata("Bu komut kimliği farklı bir onay için kullanılmış.")
            return eski_metin if eski_metin is not None else jsonmetin.yeni_dosya(belge)   # aynı komut: etkisiz
        if k.get("tur") in ELLE:
            if kok is None or komut_hatasi(k, yeni=True):
                raise Hata("Yayın onayı denetlenemedi.")
            k = kuyruge_yayin(k, kok, yeni.get("komutlar", []))
        esik = an - timedelta(days=2)
        yeni["komutlar"] = [x for x in yeni.get("komutlar", []) if x.get("tur") in ELLE
                            or (zaman(x.get("son")) or esik) > esik] + [k]
    hatalar = SEMA[dosya](yeni)
    if hatalar:
        raise Hata("Kaydedilmedi: " + " ".join(hatalar[:3]))
    if kok is not None:
        try:
            ik.baglam_dogrula(kok, dosya, yeni, belge)
        except (ValueError, KeyError, OSError) as e:
            raise Hata("Kaydedilmedi: " + str(e)) from e
    metin = jsonmetin.yaz(eski_metin, yeni) if eski_metin is not None else jsonmetin.yeni_dosya(yeni)
    if json.loads(metin) != yeni:
        raise Hata("Yazım denetimi tutmadı.")
    return metin


# ======================================================================= kaynak adresi denetimi
def ozel_adres_mi(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return not a.is_global or a.is_multicast


def akis_turu(govde: bytes, icerik_turu: str = "") -> str:
    """Getirilen içeriğin türü: rss | atom | rdf | json | html | '' (tanınmadı)."""
    bas = govde[:4096].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if bas.startswith((b"{", b"[")):
        try:
            json.loads(govde.decode("utf-8", "replace"))
            return "json"
        except ValueError:
            return ""
    import xml.etree.ElementTree as ET
    if bas.startswith(b"<?xml") or b"<rss" in bas or b"<feed" in bas or b"<rdf" in bas:
        try:
            kok = ET.fromstring(govde)
        except ET.ParseError:
            return ""
        ad = kok.tag.rsplit("}", 1)[-1].lower()
        if ad == "rss":
            return "rss" if kok.find("channel") is not None else ""
        if ad == "feed":
            return "atom"
        if ad == "rdf":
            return "rdf"
        return ""
    if b"<html" in bas or b"<!doctype html" in bas or "html" in icerik_turu:
        return "html"
    return ""
