"""neon-astra v4 T-X4 (onay mührü) ve T-X5a…e (gönderim karar tablosu, saf)."""
import copy
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import klip_kanit_oku as kko  # noqa: E402
import v4_fikstur as fx  # noqa: E402

ACIK = {"buyuk_model": {"komixi_etkin": True}, "klip": {"juri_min_puan": 4}}
KAPALI = {"buyuk_model": {"komixi_etkin": False}, "klip": {"juri_min_puan": 4}}
URL = "https://youtube.com/shorts/YT1"


def gecerli(oge, ayar=ACIK, simdi=fx.SIMDI):
    return kko.yayin_gecerli(oge, ayar, simdi)


def niyet_kaydi(**ek):
    rec = {"id": "k4", "dil": "klip", "hesap": "klip", "platform": "youtube", "bicim": "short", "durum": "niyet",
           "sosyal_tur": "klip", "gizli": True, "oturum": "https://upload.test/oturum/1", "boyut": 1000,
           "onay_nesil": 1, "medya_sha256": fx.D, "metin_ozeti": fx.metin_ozeti(fx.METIN)}
    rec.update(ek)
    return rec


class OnayMuhru(unittest.TestCase):
    """T-X4: mühürlenen her alan tek başına değişince kayıt yeniden onaylanana kadar yayınlanamaz."""

    def test_muhur_bagimsiz_hesapla_aynidir_ve_fikstur_gecerlidir(self):
        for otomatik in (False, True):
            o = fx.oge4(otomatik=otomatik)
            self.assertEqual(kko.onay_muhru(o), o["onay"]["muhur"])
            self.assertEqual(gecerli(o), (True, ""))

    def test_yalniz_muhrun_korudugu_alanlar(self):
        def baslik(o): o["metin"]["baslik"] = "Başka başlık | Eray"
        def aciklama(o): o["metin"]["aciklama"] = "Kaynak: https://kick.com/baska"
        def etiket(o): o["metin"]["etiketler"] = ["#Eray"]
        def youtube(o): o["platformlar"]["youtube"] = False
        def instagram(o): o["platformlar"]["instagram"] = True
        def otomatik(o): o["onay"]["otomatik"] = True
        def gizli(o): o["onay"]["gizli"] = False
        def nesil(o): o["onay"]["nesil"] = 2; o["yayinda"]["onay_nesil"] = 2
        for degistir in (baslik, aciklama, etiket, youtube, instagram, otomatik, gizli, nesil):
            with self.subTest(degistir.__name__):
                o = fx.oge4()
                degistir(o)
                self.assertEqual(gecerli(o), (False, "muhur"))
                fx.onay_muhurle(o)  # yeniden onay = yeni mühür
                self.assertEqual(gecerli(o), (True, ""))

    def test_muhre_giren_diger_alanlar_da_tek_basina_yayini_keser(self):
        def medya(o): o["onay"]["medya_sha256"] = fx.h("baska medya")
        def imza(o): o["kalite"]["karar_imza"] = fx.h("baska imza")
        def hesap(o): o["hesap"] = "haber"
        for degistir in (medya, imza, hesap):
            with self.subTest(degistir.__name__):
                o = fx.oge4()
                eski = kko.onay_muhru(o)
                degistir(o)
                self.assertNotEqual(kko.onay_muhru(o), eski)
                self.assertFalse(gecerli(o).gecerli)

    def test_muhur_ya_da_nesil_yoksa_yayin_yok(self):
        for alan in ("muhur", "nesil"):
            with self.subTest(alan):
                o = fx.oge4()
                o["onay"].pop(alan)
                self.assertEqual(gecerli(o), (False, "muhur"))
        o = fx.oge4()
        o["onay"]["nesil"] = True  # bool sayı değildir
        o["yayinda"]["onay_nesil"] = True
        fx.onay_muhurle(o)
        self.assertEqual(gecerli(o), (False, "muhur"))

    def test_eski_onay_ozeti_bagi_korunur(self):
        o = fx.oge4()
        o["kalite"]["onay_ozeti"] = "ozet-eski"
        self.assertEqual(gecerli(o), (False, "muhur"))


class GonderimKarari(unittest.TestCase):
    """T-X5: (kayıt, niyet kaydı, oturum durumu) → eylem."""

    def karar(self, oge, rec, oturum="yok", ayar=ACIK):
        return kko.gonderim_karari(oge, rec, oturum, ayar, fx.SIMDI)

    def test_gecerli_kayit_niyet_yok_yeni_niyet(self):
        e = self.karar(fx.oge4(otomatik=True), None)
        self.assertEqual((e.tur, e.url), ("YENI_NIYET", None))
        self.assertEqual(e.niyet, {"platform": "youtube", "bicim": "short", "onay_nesil": 1, "medya_sha256": fx.D,
                                   "metin_ozeti": fx.metin_ozeti(fx.METIN), "hesap": "klip", "gizli": True, "boyut": 1000})
        # gidiş-dönüş: niyet kayda yazılıp oturum tamamlanınca aynı kayda bağlanır; tek alan sapınca bağlanmaz
        kayit = {**e.niyet, "durum": "niyet", "oturum": "https://upload.test/oturum/1"}
        tamam = {"durum": "tamam", "url": URL}
        self.assertEqual(self.karar(fx.oge4(otomatik=True), kayit, tamam)[:3], ("BAGLA", "", URL))
        for alan, deger in (("hesap", "haber"), ("boyut", 999), ("onay_nesil", 2), ("medya_sha256", fx.h("A")),
                            ("metin_ozeti", fx.h("eski metin"))):
            with self.subTest(alan):
                self.assertEqual(self.karar(fx.oge4(otomatik=True), {**kayit, alan: deger}, tamam).tur, "SAHIPSIZ")

    def test_gecersiz_kayit_niyet_yok_dur_ve_neden(self):
        o = fx.oge4(otomatik=True)
        o["kalite"]["juri"]["kural"]["surum"] = 3
        e = self.karar(o, None)
        self.assertEqual((e.tur, e.neden, e.niyet), ("DUR", "eski_kural", None))

    def test_gizli_olmayan_onay_ya_da_youtube_kapali_yeni_niyet_vermez(self):
        o = fx.oge4(otomatik=True)
        o["onay"]["gizli"] = False
        self.assertEqual(self.karar(fx.onay_muhurle(o), None)[:2], ("DUR", "gizli_degil"))
        o = fx.oge4(otomatik=True)
        o["platformlar"]["youtube"] = False
        self.assertEqual(self.karar(fx.onay_muhurle(o), None)[:2], ("DUR", "platform"))

    def test_a_esit_boyutlu_baska_surum_eski_oturuma_devam_etmez(self):
        # A için açılmış yarım oturum; kayıt artık B (yeni nesil, aynı boyut). Eski oturuma tek bayt gitmez: BIRAK.
        o = fx.oge4(otomatik=True)
        o["onay"]["nesil"] = 2
        o["yayinda"]["onay_nesil"] = 2
        fx.onay_muhurle(o)
        self.assertTrue(gecerli(o).gecerli)
        self.assertEqual(self.karar(o, niyet_kaydi(), "eksik").tur, "BIRAK")
        # aynı nesil ama niyetteki özet başka: yine devam yok
        self.assertEqual(self.karar(fx.oge4(otomatik=True), niyet_kaydi(medya_sha256=fx.h("A")), "eksik").tur, "BIRAK")
        # sürüm aynı olsa bile yarım oturum sürdürülmez (O4)
        self.assertEqual(self.karar(fx.oge4(otomatik=True), niyet_kaydi(), "eksik").tur, "BIRAK")

    def test_b_yukleme_ortasinda_geri_cekme(self):
        o = fx.oge4(otomatik=True)
        o.pop("onay")
        o["otomatik_red"] = True
        self.assertEqual(self.karar(o, niyet_kaydi(), "eksik").tur, "BIRAK")
        e = self.karar(o, niyet_kaydi(), {"durum": "tamam", "url": URL})
        self.assertEqual((e.tur, e.url), ("SAHIPSIZ", URL))
        self.assertEqual(self.karar(o, None).tur, "DUR")

    def test_c_anahtar_degisti(self):
        o = fx.oge4(otomatik=True)
        self.assertEqual(self.karar(o, None, ayar=KAPALI)[:2], ("DUR", "anahtar_kapali"))
        self.assertEqual(self.karar(o, niyet_kaydi(), "eksik", ayar=KAPALI).tur, "BIRAK")
        e = self.karar(o, niyet_kaydi(), {"durum": "tamam", "url": URL}, ayar=KAPALI)
        self.assertEqual((e.tur, e.url), ("SAHIPSIZ", URL))

    def test_d_tamamlanmis_oturum_yalniz_ayni_nesle_baglanir(self):
        o = fx.oge4(otomatik=True)
        tamam = {"durum": "tamam", "url": URL}
        e = self.karar(o, niyet_kaydi(), tamam)
        self.assertEqual((e.tur, e.url), ("BAGLA", URL))
        for ad, rec in (("nesil", niyet_kaydi(onay_nesil=2)), ("ozet", niyet_kaydi(medya_sha256=fx.h("A"))),
                        ("metin", niyet_kaydi(metin_ozeti=fx.h("eski metin"))), ("nesil_yok", niyet_kaydi(onay_nesil=None))):
            with self.subTest(ad):
                e = self.karar(o, rec, tamam)
                self.assertEqual((e.tur, e.url), ("SAHIPSIZ", URL))
        gecersiz = fx.oge4(otomatik=True)
        gecersiz["yayinda"]["dosyalar"].popitem()
        e = self.karar(gecersiz, niyet_kaydi(), tamam)
        self.assertEqual((e.tur, e.url), ("SAHIPSIZ", URL))

    def test_e_bilinmeyen_durumda_gonderim_de_yeni_niyet_de_yok(self):
        for ad, o in (("gecerli", fx.oge4(otomatik=True)), ("gecersiz", {**fx.oge4(otomatik=True), "otomatik_red": True})):
            with self.subTest(ad):
                e = self.karar(o, niyet_kaydi(), "bilinmiyor")
                self.assertEqual((e.tur, e.niyet, e.url), ("BEKLE", None, None))

    def test_oturumu_olmayan_ya_da_suresi_dolan_niyet_birakilir(self):
        o = fx.oge4(otomatik=True)
        rec = niyet_kaydi()
        rec.pop("oturum")
        self.assertEqual(self.karar(o, rec, "yok").tur, "BIRAK")
        self.assertEqual(self.karar(o, niyet_kaydi(), "yok").tur, "BIRAK")

    def test_gizli_olmayan_ya_da_baska_platform_niyetine_dokunulmaz(self):
        o = fx.oge4(otomatik=True)
        rec = niyet_kaydi()
        rec.pop("gizli")
        for oturum in ("eksik", "bilinmiyor", {"durum": "tamam", "url": URL}):
            self.assertEqual(self.karar(o, rec, oturum)[:2], ("DUR", "gizli_degil"))
            self.assertEqual(self.karar(o, niyet_kaydi(platform="instagram", bicim="reel"), oturum)[:2], ("DUR", "platform"))
            self.assertEqual(self.karar(o, niyet_kaydi(bicim="video"), oturum)[:2], ("DUR", "platform"))

    def test_kapanmis_niyet_kayitlari(self):
        o = fx.oge4(otomatik=True)
        self.assertEqual(self.karar(o, niyet_kaydi(durum="birakildi"), "yok").tur, "YENI_NIYET")
        self.assertEqual(self.karar(o, niyet_kaydi(durum="tamam", url=URL), "yok")[:2], ("DUR", "tamamlandi"))

    def test_ayni_dosya_otomatik_onayla_ikinci_kez_yuklenmez(self):
        """Yeni onay (nesil 2) taze yükleme ister; aynı dosyada bunu yalnız Cio'nun kendi onayı yapar. PC, GitHub'daki
        gönderim kaydını görmeden klibi yeniden onaylarsa kanala ikinci kopya çıkmaz."""
        for otomatik, dosya, beklenen in ((True, fx.D, ("DUR", "tamamlandi")), (True, fx.h("eski dosya"), ("YENI_NIYET", "")),
                                          (False, fx.D, ("YENI_NIYET", ""))):
            with self.subTest(otomatik=otomatik, dosya=dosya[:6]):
                o = fx.oge4(otomatik=otomatik)
                o["onay"]["nesil"] = o["yayinda"]["onay_nesil"] = 2
                fx.onay_muhurle(o)
                rec = niyet_kaydi(durum="tamam", url=URL, medya_sha256=dosya)
                self.assertEqual(self.karar(o, rec, "yok")[:2], beklenen)
        for durum in ("birakildi", "sahipsiz"):             # yarım ya da bağlanamayan yükleme elle onayı kapatmaz
            self.assertEqual(self.karar(o, niyet_kaydi(durum=durum), "yok").tur, "YENI_NIYET")

    def test_baglanamayan_yuklemenin_dosyasi_otomatik_onayla_yeniden_yuklenmez(self):
        """Sahipsiz kalan video da kanaldadır: aynı dosyanın ikinci kopyasını yalnız Cio'nun kendi onayı ister."""
        for nesil in (1, 2):
            for otomatik, dosya, beklenen in ((True, fx.D, ("DUR", "sahipsiz_kopya")), (True, fx.h("eski dosya"), ("YENI_NIYET", "")),
                                              (False, fx.D, ("YENI_NIYET", ""))):
                with self.subTest(nesil=nesil, otomatik=otomatik, dosya=dosya[:6]):
                    o = fx.oge4(otomatik=otomatik)
                    o["onay"]["nesil"] = o["yayinda"]["onay_nesil"] = nesil
                    fx.onay_muhurle(o)
                    self.assertEqual(self.karar(o, niyet_kaydi(durum="sahipsiz", url=URL, medya_sha256=dosya), "yok")[:2], beklenen)

    def test_girdiler_degistirilmez(self):
        o, rec = fx.oge4(otomatik=True), niyet_kaydi()
        o2, rec2 = copy.deepcopy(o), copy.deepcopy(rec)
        self.karar(o, rec, {"durum": "tamam", "url": URL})
        self.karar(o, None)
        self.assertEqual((o, rec), (o2, rec2))


if __name__ == "__main__":
    unittest.main()
