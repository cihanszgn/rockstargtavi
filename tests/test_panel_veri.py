"""İçerik paneli: veri okuma, birleştirme, süzme, ayar açıklamaları, sıra çözümleme, kapak izin listesi."""
import json
import pathlib
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from panel import data_loader as dl  # noqa: E402
from panel import kuyruk, settings_tr, thumbs  # noqa: E402

SIMDI = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def yaz(yol: pathlib.Path, veri):
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text(json.dumps(veri, ensure_ascii=False), encoding="utf-8")


def ornek_depo(kok: pathlib.Path, *, an=None) -> pathlib.Path:
    """Küçük, uydurma bir depo kopyası (gerçek hesap verisi yok)."""
    an = an or datetime.now(timezone.utc).isoformat(timespec="seconds")
    yaz(kok / "sosyal" / "marka-kimlik.json", {"hesaplar": {
        "tr": {"marka": "ctrl-agame", "youtube_kanal_kimligi": "UCctrl"},
        "klip": {"marka": "komixi", "youtube_kanal_kimligi": "UCkomixi"}}})
    yaz(kok / "sosyal" / "kanal-liste.json", {
        "surum": 1, "guncelleme": an,
        "hesaplar": {
            "ctrl_agame_instagram": {"durum": "tam", "guncelleme": "2026-12-15T10:00:00Z", "ogeler": [
                {"kimlik": "ig1", "tur": "REELS", "aciklama": "GTA VI fragmanı\nikinci satır", "zaman": "2026-12-15T09:00:00Z",
                 "url": "https://www.instagram.com/reel/ig1/", "kucuk_resim": "https://scontent.cdninstagram.com/a.jpg",
                 "begeni": 3},
                {"kimlik": "ig2", "tur": "IMAGE", "aciklama": "Eski haber", "zaman": "2026-11-01T09:00:00Z"},
            ]},
            "komixi_youtube": {"kanal_kimligi": "UCkomixi", "durum": "tamam", "guncelleme": an, "ogeler": [
                {"kimlik": "YTAAAAAAAA1", "kanal_kimligi": "UCkomixi", "tur": "SHORT", "baslik": "Açık klip", "gorunurluk": "public", "gorunurluk_olculdu": an,
                 "zaman": "2026-12-14T20:00:00Z", "izlenme": 120, "sure_sn": 31},
                {"kimlik": "YTBBBBBBBB2", "kanal_kimligi": "UCkomixi", "tur": "SHORT", "baslik": "Gizli klip", "gorunurluk": "private", "gorunurluk_olculdu": an,
                 "zaman": "2026-12-14T21:00:00Z"},
            ]},
            "bilinmeyen_hesap": {"durum": "tam", "ogeler": [{"kimlik": "x"}]},
        },
    })
    yaz(kok / "sosyal" / "gonderilenler.json", {
        "a": {"platform": "instagram", "kimlik": "ig1", "id": "gta-6-fragman", "dil": "tr", "sosyal_tur": "haber",
              "zaman": "2026-12-15T09:00:00Z"},
        "b": {"platform": "instagram", "kimlik": "ig-silinmis", "id": "silinen-haber", "bicim": "gorsel",
              "zaman": "2026-12-01T09:00:00Z"},
        "c": {"platform": "instagram", "kimlik": "ig-yeni", "id": "yeni-haber", "bicim": "reel",
              "zaman": "2026-12-15T11:00:00Z"},
        "d": {"platform": "youtube", "kimlik": "ctrl-yt", "id": "liste-yok"},   # ctrl YouTube listesi yok: sayılmaz
        "e": {"platform": "youtube", "kimlik": "YTCCCCCCCC3", "hesap": "klip", "gizli": True,
              "zaman": "2026-12-10T09:00:00Z"},
        "bozuk": "metin",
    })
    yaz(kok / "sosyal" / "olcum.json", {
        "guncelleme": "2026-12-15T11:00:00Z",
        "kayitlar": [{"hesaplar": {"ctrl_agame_instagram": {"takipci": 14}}}],
        "gonderiler": {"instagram|ig1": {"son": {"views": 900, "likes": 40, "comments": 2, "saved": 5, "shares": 1,
                                                  "reach": 700}}},
    })
    yaz(kok / "data" / "klipler.json", {"taban": "https://medya.ctrl-agame.com/klip", "ogeler": {
        "eraycan-20261212-d38999bc-klip-01": {"youtube": "https://www.youtube.com/shorts/YTAAAAAAAA1",
                                              "metin": {"baslik": "Komik an"}, "yayinda": {"kapak": "k1.jpg"}},
        "eraycan-20261213-aaaaaaaa-klip-02": {"youtube": "https://youtu.be/YTZZZZZZZZ9"},
        "eraycan-20261213-bbbbbbbb-klip-03": {"yayinda": {"kapak": "k3.jpg"}},
        "eraycan-20261214-cccccccc-klip-04": {"otomatik_red": {"neden": "kisa", "zaman": "2026-12-14T08:00:00Z"}},
        "eraycan-20261214-dddddddd-klip-05": {"onay": {"kim": "cio"}, "beklet": True},
    }})
    yaz(kok / "otomasyon" / "kaynaklar.json", {"kaynaklar": []})
    yaz(kok / "sosyal" / "ayarlar.json", {"en_eski_gun": 5})
    return kok


@pytest.fixture()
def veri(tmp_path):
    return dl.yukle(ornek_depo(tmp_path), "abc123")


def test_kanal_ve_defter_birlesir(veri):
    ig = {g.kimlik: g for g in veri.hesap("ctrl_agame_instagram")}
    assert set(ig) == {"ig1", "ig2", "ig-silinmis", "ig-yeni"}
    assert ig["ig1"].kaynak == "kanal" and ig["ig1"].konu_id == "gta-6-fragman" and ig["ig1"].dil == "tr"
    # Instagram istatistikleri ölçüm dosyasından gelir
    assert (ig["ig1"].izlenme, ig["ig1"].begeni, ig["ig1"].erisim, ig["ig1"].kaydet) == (900, 40, 700, 5)
    assert ig["ig-silinmis"].kaynak == "defter" and "bulunamadı" in ig["ig-silinmis"].durum
    assert ig["ig-silinmis"].tur == "IMAGE"
    assert ig["ig-yeni"].durum.startswith("Yeni")
    assert veri.kanal_sayisi("ctrl_agame_instagram") == 2
    assert veri.hesap_olcum["ctrl_agame_instagram"]["takipci"] == 14


def test_listesi_olmayan_hesap_ve_bilinmeyen_anahtar_sayilmaz(veri):
    assert "ctrl_agame_youtube" not in veri.hesap_durum
    assert not veri.hesap("ctrl_agame_youtube")
    assert "bilinmeyen_hesap" not in veri.hesap_durum


def test_komixi_gorunurluk_ve_defter_gizli(veri):
    yt = {g.kimlik: g for g in veri.hesap("komixi_youtube")}
    assert "YTBBBBBBBB2" not in yt and veri.kanal_sayisi("komixi_youtube") == 1
    assert yt["YTAAAAAAAA1"].klip_id == "eraycan-20261212-d38999bc-klip-01"
    assert yt["YTCCCCCCCC3"].kaynak == "defter" and yt["YTCCCCCCCC3"].gorunurluk == "private"


def test_klip_durumlari(veri):
    k = {x.kimlik.rsplit("-", 1)[-1]: x for x in veri.klipler}
    assert k["01"].durum == "yayinda" and k["01"].kanal_gorunurluk == "public"
    assert k["01"].kapak == "https://medya.ctrl-agame.com/klip/k1.jpg" and k["01"].baslik == "Komik an"
    assert k["02"].durum == "yayinda" and k["02"].kanal_gorunurluk == "yok"   # kanalda bulunamadı
    assert k["03"].durum == "hazir"
    assert k["04"].durum == "elendi" and k["04"].neden
    assert k["05"].durum == "bekliyor" and "bekletiliyor" in k["05"].durum_ad
    assert k["05"].yayinci == "eraycan" and k["05"].tarih == datetime(2026, 12, 14, tzinfo=timezone.utc)
    assert set(dl.KLIP_DURUM_AD) == {"yayinda", "hazir", "bekliyor", "elendi"}


def test_buyuk_modeldeki_klip_onay_degil_hakem_bekler():
    """Manifest hangi hakemin beklendiğini bilmez; Cio'dan bir şey beklenmediğini bilir."""
    def ad(**k):
        return dl.klip_coz("eraycan-20261214-d38999bc-klip-09", k, "", {}, False).durum_ad
    assert ad(otomatik=True, buyuk={"oto_son_epoch": 1}) == "Hakem bekliyor"
    assert ad(otomatik=True) == ad(buyuk={}) == "Onay bekliyor"
    assert ad(otomatik=True, buyuk={}, onay={"zaman": "x"}) == "Onaylandı, hazırlanıyor"


def test_gizli_yukleme_anahtari_buyuk_model_acikken_etkisiz_denir():
    assert "büyük model açıkken bu anahtarın etkisi yok" in settings_tr.ACIKLAMA["klip.otomatik_gizli"][1].lower()


def test_bozuk_dosya_hata_olarak_kaydedilir(tmp_path):
    kok = ornek_depo(tmp_path)
    (kok / "sosyal" / "olcum.json").write_text("{bozuk", encoding="utf-8")
    v = dl.yukle(kok)
    assert v.hatalar and v.kanal_sayisi("ctrl_agame_instagram") == 2


def test_suz_ve_sayfala(veri):
    ig = veri.hesap("ctrl_agame_instagram")
    assert [g.kimlik for g in dl.suz(ig, ara="gta")] == ["ig1"]
    assert all(g.tur == "REELS" for g in dl.suz(ig, tur="REELS"))
    assert "ig2" not in [g.kimlik for g in dl.suz(ig, gun=7, simdi=SIMDI)]
    assert [g.kimlik for g in dl.suz(ig, gorunurluk="yok")] and all(g.kaynak == "defter" for g in dl.suz(ig, gorunurluk="yok"))
    assert [g.kimlik for g in dl.suz(ig, sirala="izlenme")][0] == "ig1"
    parca, sayfa, toplam_sayfa = dl.sayfala(list(range(50)), 3, 24)
    assert parca == [48, 49] and sayfa == 3 and toplam_sayfa == 3
    parca, sayfa, toplam_sayfa = dl.sayfala(list(range(5)), 99, 24)   # sınır dışı sayfa son sayfaya iner
    assert parca == [0, 1, 2, 3, 4] and sayfa == 1 and toplam_sayfa == 1
    assert dl.sayfala([], 0)[1:] == (1, 1)


def test_ozet_ve_serit(veri):
    o = dl.ozet(veri, SIMDI)
    assert isinstance(o, dict)
    s = dl.yayin_seridi(veri, SIMDI, 14)
    assert isinstance(s, dict)


def test_zaman_ve_bicim_yardimcilari():
    assert dl.zaman_coz("2026-12-15T10:00:00Z") == datetime(2026, 12, 15, 10, tzinfo=timezone.utc)
    assert dl.zaman_coz("yanlış") is None and dl.zaman_coz(None) is None
    assert dl.tr_zaman(datetime(2026, 12, 15, 10, tzinfo=timezone.utc)) == "15 Ara 2026, 13:00"
    assert dl.ne_zaman_once(SIMDI - timedelta(hours=2), SIMDI) == "2 saat önce"
    assert dl.yt_kimlik("https://www.youtube.com/shorts/YTAAAAAAAA1") == "YTAAAAAAAA1"
    assert dl.yt_kimlik("https://youtu.be/YTZZZZZZZZ9") == "YTZZZZZZZZ9"
    assert dl.yt_kimlik("https://ornek.com/x") == ""


def test_gercek_ayarlar_hepsi_aciklamali():
    ayar = json.loads((ROOT / "sosyal" / "ayarlar.json").read_text(encoding="utf-8"))
    gruplar, notlar, matris = settings_tr.satirlar(ayar)
    satirlar = [s for g in gruplar for s in g["satirlar"]]
    bilinmeyen = [s["yol"] for s in satirlar if s["bilinmiyor"]]
    assert bilinmeyen == [], f"açıklaması olmayan ayarlar: {bilinmeyen}"
    ham = [s["yol"] for s in satirlar if s["etiket"] == s["yol"]]
    assert ham == [], f"Türkçe adı olmayan ayarlar: {ham}"
    assert matris["diller"] and all(n["baslik"] and not n["baslik"].startswith("_") for n in notlar)


def test_ayar_deger_metinleri():
    assert settings_tr.deger_metni(True) == "Açık" and settings_tr.deger_metni(False) == "Kapalı"
    assert settings_tr.deger_metni(0.5) == "0,5"
    assert settings_tr.deger_metni({"tr": 2}) == "Türkçe: 2"
    gruplar, _, _ = settings_tr.satirlar({"video_sessiz_saat_utc": {"bas": 21, "son": 5}, "yeni_ayar": 1})
    satir = {s["yol"]: s for g in gruplar for s in g["satirlar"]}
    assert satir["video_sessiz_saat_utc.bas"]["deger"] == "21:00 UTC (Türkiye 00:00)"
    assert satir["yeni_ayar"]["bilinmiyor"] and satir["yeni_ayar"]["etiket"] == "yeni_ayar"


def test_sira_cozumle():
    cikti = "\n".join([
        "2026-12-15T13:00:00+00:00 dil=tr platform=youtube biçim=short tür=haber id=poe-2-steam (not)",
        "2026-12-15T14:00:00+00:00 dil=tr platform=instagram tür=BOŞ id=-",
        "2026-12-15T15:00:00+00:00 dil=tr platform=instagram biçim=gorsel tür=rehber id=adsiz-rehber",
        "rastgele satır",
        "ÖZET: 2 dolu, 1 boş",
    ])
    ogeler, bos, ozet = kuyruk.cozumle(cikti, {"poe-2-steam": "Path of Exile 2"})
    assert bos == 1 and ozet == "2 dolu, 1 boş" and len(ogeler) == 2
    assert ogeler[0]["baslik"] == "Path of Exile 2" and ogeler[0]["bicim_ad"] == "Short"
    assert ogeler[1]["baslik"] == "adsiz rehber" and ogeler[1]["tur_ad"] == "Rehber"


def test_sira_araci_yoksa_hata(tmp_path):
    s = kuyruk.hesapla(tmp_path, "x")
    assert s.hata and not s.ogeler


@pytest.mark.parametrize("url,beklenen", [
    ("https://i.ytimg.com/vi/x/hq.jpg", True),
    ("https://scontent-ist1-1.cdninstagram.com/v/a.jpg", True),
    ("https://medya.ctrl-agame.com/klip/k.jpg", True),
    ("https://ctrl-agame.com/kart/x-tr-ig.jpg", True),    # paylaşılan Instagram kartı
    ("https://kotuctrl-agame.com/kart/x.jpg", False),
    ("https://ctrl-agame.com.kotu.com/kart/x.jpg", False),
    ("http://i.ytimg.com/vi/x/hq.jpg", False),           # yalnız https
    ("https://i.ytimg.com:8443/x.jpg", False),           # başka kapı yok
    ("https://kul:sifre@i.ytimg.com/x.jpg", False),
    ("https://evilcdninstagram.com/a.jpg", False),       # sonek taklidi
    ("https://i.ytimg.com.kotu.com/x.jpg", False),
    ("https://127.0.0.1/x.jpg", False),
    ("dosya:///etc/passwd", False),
])
def test_kapak_izin_listesi(url, beklenen):
    assert thumbs.izinli(url) is beklenen


def test_kapak_onbellegi_anahtar_ve_tur(tmp_path):
    k = thumbs.anahtar("https://i.ytimg.com/a.jpg")
    assert thumbs.ANAHTAR.match(k)
    assert not thumbs.ANAHTAR.match("../../etc/passwd")
    assert thumbs.tur_bul(b"\xff\xd8\xff\xe0" + b"0" * 20) == "image/jpeg"
    assert thumbs.tur_bul(b"<svg onload=alert(1)>") is None
    indirilen = []
    onb = thumbs.Onbellek(tmp_path, indirici=lambda u: (indirilen.append(u), (b"\xff\xd8\xff\xe0" + b"0" * 20, "image/jpeg"))[1])
    onb.tanit(["https://i.ytimg.com/a.jpg", "https://kotu.example/b.jpg"])
    assert onb.oku(k) is not None and onb.oku(k)[1] == "image/jpeg"
    assert onb.oku(thumbs.anahtar("https://kotu.example/b.jpg")) is None   # izinli olmayan sunucuya gidilmez
    assert indirilen == ["https://i.ytimg.com/a.jpg"]                     # ikinci okuma diskten


def test_yt_olcum_kodu_eslemesi():
    """oEmbed yanıtı → görünürlük: belirsiz kod asla 'silinmiş' sayılmaz."""
    from panel import data_loader as dl
    assert dl.yt_olcum_kodu(200) == "acik"
    assert dl.yt_olcum_kodu(401) == dl.yt_olcum_kodu(403) == "gizli"
    assert dl.yt_olcum_kodu(404) == dl.yt_olcum_kodu(400) == "silinmis"
    for k in (429, 500, 503, 0):
        assert dl.yt_olcum_kodu(k) == ""
