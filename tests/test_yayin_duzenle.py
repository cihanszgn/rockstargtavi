"""E1: yayındaki ctrl-agame YouTube videosunun başlık/açıklama/etiketini düzenleme ve geri alma (tools/yayin_duzenle.py).

Ağ yerine gerçek YouTube Data API'nin videos.update davranışını taklit eden sahte sunucu kullanılır: PUT snippet'i
gönderilenle DEĞİŞTİRİR (gönderilmeyen yazılabilir alan silinir). Böylece "dokunulmayan alan kaybolur" hatası yakalanır."""
from __future__ import annotations

import copy
import json
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))
sys.path.insert(0, str(KOK / "tools"))

import sosyal_yayinla as sy  # noqa: E402
import yayin_duzenle as yd  # noqa: E402
from panel import paylasim_kurallari as pk  # noqa: E402

VID = "AbCdEfGhIjK"
KANAL = "UCctrlagame0000000000000"
BASKA_KANAL = "UCkomixi00000000000000000"
OGE = "elden-ring-xbox-disc"
ANAHTAR = f"{OGE}|tr|youtube|short"
SIMDI = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)
ESKI = {
    "title": "Elden Ring Xbox programına katıldı #EldenRing",
    "description": "Ayrıntılar: https://ctrl-agame.com/x\n\n#EldenRing #Shorts",
    "tags": ["Elden Ring", "Xbox", "oyun haberleri"],
    "categoryId": "20",
    "defaultLanguage": "tr",
    "defaultAudioLanguage": "tr",
}
ALAN_ADI = {"baslik": "title", "aciklama": "description", "etiketler": "tags"}
YAZILABILIR = ("title", "description", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage")


class SahteYT:
    def __init__(self, *, kanal=KANAL, sahip=KANAL, snippet=None, video_var=True):
        self.kanal, self.video_var = kanal, video_var
        self.snippet = {**copy.deepcopy(snippet or ESKI), "channelId": sahip, "publishedAt": "2026-12-14T10:00:00Z",
                        "localized": {"title": "x", "description": "y"}}
        self.cagrilar: list[tuple[str, str]] = []
        self.put_sayisi = 0
        self.put_davranis = None
        self.yazinca = None
        self.put_sonrasi_okuma_hatasi = False

    def istek(self, method, url, *, veri=None, json_govde=None, basliklar=None, zaman=30):
        yol = url.split("?")[0]
        self.cagrilar.append((method, yol))
        if yol == "https://oauth2.googleapis.com/token":
            return 200, {"access_token": "ya29.sahte-erisim"}
        assert basliklar and basliklar.get("Authorization") == "Bearer ya29.sahte-erisim"
        if yol.endswith("/channels"):
            assert method == "GET" and "mine=true" in url
            return 200, {"items": [{"id": self.kanal}]}
        if yol.endswith("/videos") and method == "GET":
            if self.put_sayisi and self.put_sonrasi_okuma_hatasi:
                raise sy.PaylasimHatasi("GET videos → bağlantı hatası: timed out")
            assert f"id={VID}" in url and "snippet" in url
            return 200, {"items": [{"id": VID, "status": {"privacyStatus": "public"}, "snippet": copy.deepcopy(self.snippet)}] if self.video_var else []}
        if yol.endswith("/videos") and method == "PUT":
            self.put_sayisi += 1
            if self.put_davranis == "kota":
                raise sy.PaylasimHatasi('PUT videos → HTTP 403: {"error":{"errors":[{"reason":"quotaExceeded"}]}}',
                                        kesin=True, kota=True)
            if self.put_davranis == "yazmadan_zaman_asimi":
                raise sy.PaylasimHatasi("PUT videos → bağlantı hatası: timed out")
            assert "part=snippet" in url and json_govde["id"] == VID
            sn = json_govde["snippet"]
            if not sn.get("title") or not sn.get("categoryId"):
                raise sy.PaylasimHatasi("PUT videos → HTTP 400: invalidCategoryId", kesin=True)
            self.snippet = {"channelId": self.snippet["channelId"], "publishedAt": self.snippet["publishedAt"],
                            **{a: copy.deepcopy(sn[a]) for a in YAZILABILIR if a in sn}}
            if self.yazinca:
                self.yazinca(self.snippet)
            if self.put_davranis == "yazdiktan_sonra_zaman_asimi":
                raise sy.PaylasimHatasi("PUT videos → bağlantı hatası: timed out")
            return 200, {"id": VID, "snippet": copy.deepcopy(self.snippet)}
        raise AssertionError(f"beklenmeyen istek {method} {yol}")


def defter(**ek):
    return {ANAHTAR: {"bicim": "short", "dil": "tr", "durum": "tamam", "id": OGE, "kimlik": VID, "platform": "youtube",
                      "url": f"https://www.youtube.com/shorts/{VID}", **ek}}


@pytest.fixture
def kimlik_dosyasi(tmp_path):
    yol = tmp_path / "marka-kimlik.json"
    yol.write_text(json.dumps({"surum": 1, "hesaplar": {"tr": {"marka": "ctrl-agame", "youtube_kanal_kimligi": KANAL},
                                                         "klip": {"marka": "komixi", "youtube_kanal_kimligi": BASKA_KANAL}}}),
                   encoding="utf-8")
    return yol


class Sirlar:
    def __init__(self):
        self.okundu = 0

    def __call__(self):
        self.okundu += 1
        return {"CLIENT_ID": "id", "CLIENT_SECRET": "sir", "REFRESH_TOKEN": "yenile"}


def komut(onceki: dict | None = None, kid="a" * 32, **alanlar):
    onceki = onceki if onceki is not None else {a: (ESKI[ALAN_ADI[a]]) for a in alanlar}
    return {"id": kid, "tur": "yayin_guncelle", "oge": OGE, "dil": "tr", "ad": "youtube", "bicim": "short",
            "kimlik": VID, "alanlar": alanlar, "onceki_ozet": pk.yt_alan_ozeti(onceki),
            "metin_ozeti": pk.yt_alan_ozeti(alanlar), "olusturma": "2026-12-16T08:50:00+00:00",
            "son": "2026-12-16T14:50:00+00:00", "kim": "sahip"}


def calistir(k, yt, kimlik_yolu, *, kayit=None, sirlar=None, dry_run=False):
    return yd.yayin_guncelle(k, kayit=kayit if kayit is not None else defter(), kimlik_yolu=kimlik_yolu,
                             sir_al=sirlar or Sirlar(), ag=yt, dry_run=dry_run, simdi=SIMDI)


def dokunulmayanlar(sn: dict, haric: str) -> dict:
    return {a: sn.get(a) for a in YAZILABILIR if a != haric}


# --- başarılı yol ve korunan alanlar -------------------------------------------------------------

def test_baslik_guncellenir_digter_alanlar_kaybolmaz(kimlik_dosyasi):
    yt = SahteYT()
    durum, ayrinti = calistir(komut(baslik="Elden Ring artık Xbox'ta dijital"), yt, kimlik_dosyasi)
    assert durum == "tamam", ayrinti
    assert yt.snippet["title"] == "Elden Ring artık Xbox'ta dijital"
    assert dokunulmayanlar(yt.snippet, "title") == dokunulmayanlar(ESKI, "title")
    assert yt.put_sayisi == 1
    assert ayrinti["yayin"]["onceki"] == {"baslik": ESKI["title"]}
    assert ayrinti["yayin"]["sonraki"] == {"baslik": "Elden Ring artık Xbox'ta dijital"}
    assert "güncellendi" in ayrinti["ileti"].lower()


def test_etiket_guncellenir_baslik_ve_aciklama_kaybolmaz(kimlik_dosyasi):
    yt = SahteYT()
    durum, ayrinti = calistir(komut(etiketler=["Elden Ring", "Xbox Series X"]), yt, kimlik_dosyasi)
    assert durum == "tamam", ayrinti
    assert yt.snippet["tags"] == ["Elden Ring", "Xbox Series X"]
    assert dokunulmayanlar(yt.snippet, "tags") == dokunulmayanlar(ESKI, "tags")


def test_turkce_harfler_ve_ayrik_yazim_catisma_sayilmaz(kimlik_dosyasi):
    # YouTube başlığı ayrık (NFD) yazımla döndürse bile sahibin gördüğü (NFC) eski başlıkla aynıdır.
    eski = {**ESKI, "title": unicodedata.normalize("NFD", "Çığ gibi büyüyen ÖĞÜŞ İı")}
    yt = SahteYT(snippet=eski)
    k = komut(onceki={"baslik": "Çığ gibi büyüyen ÖĞÜŞ İı", "aciklama": ESKI["description"]},
              baslik="Çığ gibi büyüyen ÖĞÜŞ İı: güncel", aciklama="Şöyle ki: çığ, öğün, ışık 🎮\nikinci satır")
    durum, ayrinti = calistir(k, yt, kimlik_dosyasi)
    assert durum == "tamam", ayrinti
    assert yt.snippet["title"] == "Çığ gibi büyüyen ÖĞÜŞ İı: güncel"
    assert yt.snippet["description"] == "Şöyle ki: çığ, öğün, ışık 🎮\nikinci satır"


def test_zaten_ayniysa_yazmadan_tamam(kimlik_dosyasi):
    yt = SahteYT()
    durum, ayrinti = calistir(komut(onceki={"baslik": ESKI["title"]}, baslik=ESKI["title"]), yt, kimlik_dosyasi)
    assert durum == "tamam" and yt.put_sayisi == 0
    assert "zaten" in ayrinti["ileti"].lower()


# --- güvenlik: yanlış kanal, Komixi, defter --------------------------------------------------------

def test_bagli_hesap_baska_kanalsa_hicbir_sey_yazilmaz(kimlik_dosyasi):
    yt = SahteYT(kanal=BASKA_KANAL)
    durum, ayrinti = calistir(komut(baslik="Yeni"), yt, kimlik_dosyasi)
    assert durum == "hata" and yt.put_sayisi == 0
    assert "ctrl-agame" in ayrinti["ileti"] and "yazılmadı" in ayrinti["ileti"]


def test_video_baska_kanalinsa_hicbir_sey_yazilmaz(kimlik_dosyasi):
    yt = SahteYT(sahip=BASKA_KANAL)
    durum, ayrinti = calistir(komut(baslik="Yeni"), yt, kimlik_dosyasi)
    assert durum == "hata" and yt.put_sayisi == 0


def test_kanal_kimligi_ayarlanmamissa_sir_okunmaz_aga_cikilmaz(tmp_path):
    yol = tmp_path / "marka-kimlik.json"
    yol.write_text(json.dumps({"hesaplar": {"tr": {"youtube_kanal_kimligi": ""}}}), encoding="utf-8")
    yt, sirlar = SahteYT(), Sirlar()
    durum, ayrinti = calistir(komut(baslik="Yeni"), yt, yol, sirlar=sirlar)
    assert durum == "hata" and yt.cagrilar == [] and sirlar.okundu == 0
    assert "marka-kimlik.json" in ayrinti["ileti"]


def test_komixi_kaydi_e1de_hic_dokunulmaz(kimlik_dosyasi):
    yt, sirlar = SahteYT(kanal=BASKA_KANAL, sahip=BASKA_KANAL), Sirlar()
    durum, ayrinti = calistir(komut(baslik="Yeni"), yt, kimlik_dosyasi, kayit=defter(hesap="klip"), sirlar=sirlar)
    assert durum == "atlandi" and yt.cagrilar == [] and sirlar.okundu == 0
    assert "Komixi" in ayrinti["ileti"]


def test_komixi_dili_e1de_hic_dokunulmaz(kimlik_dosyasi):
    yt, sirlar = SahteYT(), Sirlar()
    k = {**komut(baslik="Yeni"), "dil": "klip"}
    kayit = {f"{OGE}|klip|youtube|short": defter(hesap="klip")[ANAHTAR]}
    durum, _ = calistir(k, yt, kimlik_dosyasi, kayit=kayit, sirlar=sirlar)
    assert durum == "atlandi" and yt.cagrilar == [] and sirlar.okundu == 0


@pytest.mark.parametrize("kayit", [{}, defter(kimlik="ZZZZZZZZZZZ"), defter(durum="elle_bak"),
                                    defter(platform="instagram")])
def test_defterde_tamamlanmis_ayni_video_yoksa_reddedilir(kimlik_dosyasi, kayit):
    yt, sirlar = SahteYT(), Sirlar()
    durum, _ = calistir(komut(baslik="Yeni"), yt, kimlik_dosyasi, kayit=kayit, sirlar=sirlar)
    assert durum == "atlandi" and yt.cagrilar == [] and sirlar.okundu == 0


def test_duzenleme_gonderi_defterini_degistirmez(kimlik_dosyasi):
    kayit = defter()
    once = copy.deepcopy(kayit)
    calistir(komut(baslik="Yeni"), SahteYT(), kimlik_dosyasi, kayit=kayit)
    assert kayit == once


# --- eşzamanlı düzenleme ------------------------------------------------------------------------

def test_video_bu_arada_degistiyse_yazilmaz_ve_guncel_hali_gosterilir(kimlik_dosyasi):
    yt = SahteYT(snippet={**ESKI, "title": "Studio'dan elle değiştirildi"})
    durum, ayrinti = calistir(komut(baslik="Panelden yeni"), yt, kimlik_dosyasi)
    assert durum == "atlandi" and yt.put_sayisi == 0
    assert "değişti" in ayrinti["ileti"]
    assert "canli" not in ayrinti["yayin"]


# --- metin ve komut bütünlüğü ------------------------------------------------------------------

def test_sinir_asan_baslik_aga_cikmadan_reddedilir(kimlik_dosyasi):
    yt = SahteYT()
    durum, ayrinti = calistir(komut(baslik="a" * 101), yt, kimlik_dosyasi)
    assert durum == "hata" and yt.cagrilar == []
    assert "100" in ayrinti["ileti"]


def test_aciklama_bayt_siniri_turkce_harfte_reddedilir(kimlik_dosyasi):
    yt = SahteYT()
    durum, ayrinti = calistir(komut(aciklama="ş" * 2600), yt, kimlik_dosyasi)
    assert durum == "hata" and yt.cagrilar == [] and "bayt" in ayrinti["ileti"]


def test_onaydan_sonra_degistirilmis_metin_reddedilir(kimlik_dosyasi):
    yt = SahteYT()
    k = komut(baslik="Onaylanan")
    k["alanlar"] = {"baslik": "Sonradan değiştirilen"}
    durum, _ = calistir(k, yt, kimlik_dosyasi)
    assert durum == "hata" and yt.cagrilar == []


def test_video_bulunamazsa_yazilmaz(kimlik_dosyasi):
    yt = SahteYT(video_var=False)
    durum, ayrinti = calistir(komut(baslik="Yeni"), yt, kimlik_dosyasi)
    assert durum == "hata" and yt.put_sayisi == 0 and "bulunamadı" in ayrinti["ileti"]


def test_kategori_yoksa_yazilmaz(kimlik_dosyasi):
    yt = SahteYT(snippet={a: v for a, v in ESKI.items() if a != "categoryId"})
    durum, _ = calistir(komut(baslik="Yeni"), yt, kimlik_dosyasi)
    assert durum == "hata" and yt.put_sayisi == 0


def test_deneme_kipinde_sir_okunmaz_aga_cikilmaz(kimlik_dosyasi):
    yt, sirlar = SahteYT(), Sirlar()
    durum, _ = calistir(komut(baslik="Yeni"), yt, kimlik_dosyasi, sirlar=sirlar, dry_run=True)
    assert durum == "atlandi" and yt.cagrilar == [] and sirlar.okundu == 0


# --- kota, zaman aşımı, kısmi hata ---------------------------------------------------------------

def test_kota_dolunca_tek_deneme_ve_sifirlanma_saati_turkiye_saatiyle(kimlik_dosyasi):
    yt = SahteYT()
    yt.put_davranis = "kota"
    durum, ayrinti = calistir(komut(baslik="Yeni"), yt, kimlik_dosyasi)
    assert durum == "hata" and yt.put_sayisi == 1
    assert yt.snippet["title"] == ESKI["title"]
    assert "11:00" in ayrinti["ileti"] and "sınır" in ayrinti["ileti"]


@pytest.mark.parametrize("an, saat", [(datetime(2026, 12, 16, 9, tzinfo=timezone.utc), "11:00"),
                                      (datetime(2026, 7, 1, 9, tzinfo=timezone.utc), "10:00"),
                                      (datetime(2026, 3, 8, 12, tzinfo=timezone.utc), "10:00"),
                                      (datetime(2026, 11, 1, 12, tzinfo=timezone.utc), "11:00")])
def test_kota_sifirlanma_saati_pasifik_yaz_saatine_gore(an, saat):
    # YouTube kotası Pasifik gece yarısı sıfırlanır: kışın 08:00 UTC = 11:00 TR, yazın 07:00 UTC = 10:00 TR.
    assert yd.kota_sifirlanma_saati(an) == saat


def test_yazdiktan_sonra_zaman_asimi_ikinci_kez_yazmaz_gercek_durumu_bildirir(kimlik_dosyasi):
    yt = SahteYT()
    yt.put_davranis = "yazdiktan_sonra_zaman_asimi"
    durum, ayrinti = calistir(komut(baslik="Yeni başlık"), yt, kimlik_dosyasi)
    assert yt.put_sayisi == 1
    assert durum == "tamam", ayrinti
    assert yt.snippet["title"] == "Yeni başlık"
    assert ayrinti["yayin"]["sonraki"] == {"baslik": "Yeni başlık"}


def test_yazmadan_zaman_asimi_ikinci_kez_denemez_yazilmadi_der(kimlik_dosyasi):
    yt = SahteYT()
    yt.put_davranis = "yazmadan_zaman_asimi"
    durum, ayrinti = calistir(komut(baslik="Yeni başlık"), yt, kimlik_dosyasi)
    assert durum == "hata" and yt.put_sayisi == 1
    assert "yazılmadı" in ayrinti["ileti"]


def test_zaman_asimi_ve_okunamazsa_elle_bak_ve_tekrar_gonderme_der(kimlik_dosyasi):
    yt = SahteYT()
    yt.put_davranis = "yazdiktan_sonra_zaman_asimi"
    yt.put_sonrasi_okuma_hatasi = True
    durum, ayrinti = calistir(komut(baslik="Yeni başlık"), yt, kimlik_dosyasi)
    assert durum == "elle_bak" and yt.put_sayisi == 1
    assert "YouTube Studio" in ayrinti["ileti"]


def test_youtube_metni_farkli_kaydederse_elle_bak(kimlik_dosyasi):
    yt = SahteYT()
    yt.yazinca = lambda sn: sn.update(title=sn["title"][:5])
    durum, ayrinti = calistir(komut(baslik="Uzunca yeni başlık"), yt, kimlik_dosyasi)
    assert durum == "elle_bak" and "başlık" in ayrinti["ileti"].lower()


def test_youtube_dokunulmayan_alani_kaybederse_elle_bak(kimlik_dosyasi):
    yt = SahteYT()
    yt.yazinca = lambda sn: sn.pop("defaultAudioLanguage", None)
    durum, ayrinti = calistir(komut(baslik="Yeni"), yt, kimlik_dosyasi)
    assert durum == "elle_bak" and "defaultAudioLanguage" in ayrinti["ileti"]


# --- geri alma ---------------------------------------------------------------------------------

def geri_al_komutu(hedef="a" * 32):
    return {"id": "b" * 32, "tur": "yayin_geri_al", "oge": OGE, "dil": "tr", "ad": "youtube", "bicim": "short",
            "kimlik": VID, "hedef": hedef, "olusturma": "2026-12-16T09:10:00+00:00",
            "son": "2026-12-16T15:10:00+00:00", "kim": "sahip"}


def duzenle_ve_sonuc(yt, kimlik_dosyasi, **alanlar):
    durum, ayrinti = calistir(komut(**alanlar), yt, kimlik_dosyasi)
    assert durum == "tamam", ayrinti
    return {"a" * 32: {"oge": OGE, "dil": "tr", "ad": "youtube", "durum": "tamam", "ayrinti": ayrinti["ileti"],
                       "yayin": ayrinti["yayin"]}}


def geri_al(k, yt, kimlik_dosyasi, sonuclar, sirlar=None):
    return yd.yayin_geri_al(k, kayit=defter(), kimlik_yolu=kimlik_dosyasi, sir_al=sirlar or Sirlar(), ag=yt,
                            sonuclar=sonuclar, dry_run=False, simdi=SIMDI)


def test_geri_al_eski_metni_geri_yazar_diger_alanlari_korur(kimlik_dosyasi):
    yt = SahteYT()
    sonuclar = duzenle_ve_sonuc(yt, kimlik_dosyasi, baslik="Yeni", etiketler=["tek"])
    durum, ayrinti = geri_al(geri_al_komutu(), yt, kimlik_dosyasi, sonuclar)
    assert durum == "tamam", ayrinti
    assert {a: yt.snippet.get(a) for a in YAZILABILIR} == ESKI
    assert yt.put_sayisi == 2


def test_duzenlemeden_sonra_degistiyse_geri_alma_reddedilir(kimlik_dosyasi):
    yt = SahteYT()
    sonuclar = duzenle_ve_sonuc(yt, kimlik_dosyasi, baslik="Yeni")
    yt.snippet["title"] = "Bu arada Studio'dan değişti"
    durum, ayrinti = geri_al(geri_al_komutu(), yt, kimlik_dosyasi, sonuclar)
    assert durum == "atlandi" and yt.put_sayisi == 1
    assert yt.snippet["title"] == "Bu arada Studio'dan değişti"
    assert "değişti" in ayrinti["ileti"]


@pytest.mark.parametrize("bozuk", ["yok", "hata", "baska_video", "baska_oge"])
def test_gecersiz_hedefle_geri_alma_aga_cikmaz(kimlik_dosyasi, bozuk):
    yt = SahteYT()
    sonuclar = duzenle_ve_sonuc(yt, kimlik_dosyasi, baslik="Yeni")
    cagri = len(yt.cagrilar)
    s = sonuclar["a" * 32]
    if bozuk == "yok":
        sonuclar = {}
    elif bozuk == "hata":
        s["durum"] = "hata"
    elif bozuk == "baska_video":
        s["yayin"]["kimlik"] = "ZZZZZZZZZZZ"
    else:
        s["oge"] = "baska-oge"
    durum, _ = geri_al(geri_al_komutu(), yt, kimlik_dosyasi, sonuclar)
    assert durum == "atlandi" and len(yt.cagrilar) == cagri


def test_geri_alma_da_yanlis_kanala_yazmaz(kimlik_dosyasi):
    yt = SahteYT()
    sonuclar = duzenle_ve_sonuc(yt, kimlik_dosyasi, baslik="Yeni")
    yt.kanal = BASKA_KANAL
    durum, _ = geri_al(geri_al_komutu(), yt, kimlik_dosyasi, sonuclar)
    assert durum == "hata" and yt.put_sayisi == 1
