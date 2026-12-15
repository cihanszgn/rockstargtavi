"""İçerik paneli → yayın akışı: sıra düzeltmeleri ve "Şimdi paylaş" komutlarının bir kez işlenmesi."""
import json
import pathlib
import sys
import threading
import time
import unittest
from datetime import timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import panel_komut as pk  # noqa: E402
import sosyal_kuyruk as sk  # noqa: E402
import sosyal_yayinla as sy  # noqa: E402
from test_sosyal_yayinla import Temel, haber, ayar, SIRLAR, SIMDI, BUGUN, SahteAg, YasakAg  # noqa: E402

ID1, ID2 = "1" * 32, "2" * 32


def komut(kid=ID1, oge="oyun-yama-1", dil="tr", ad="x", son=SIMDI + timedelta(hours=6)):
    return {"id": kid, "tur": "simdi_paylas", "oge": oge, "dil": dil, "ad": ad,
            "olusturma": (son - timedelta(hours=6)).isoformat(), "son": son.isoformat(), "kim": "cio"}


class SiraDuzeltme(unittest.TestCase):
    def test_iptal_ve_gelecek_erteleme_cikarir_gecmis_erteleme_birakir(self):
        a, b, c = haber("a"), haber("b"), haber("c")
        og = {"a": {"iptal": True}, "b": {"ertele_kadar": (SIMDI + timedelta(hours=2)).isoformat()},
              "c": {"ertele_kadar": (SIMDI - timedelta(hours=1)).isoformat()}}
        self.assertEqual([x["id"] for x in pk.ozel_uygula([a, b, c], og, SIMDI)], ["c"])

    def test_oncelik_kararli_siralar(self):
        lst = [haber(i) for i in "abcde"]
        og = {"d": {"oncelik": 100}, "a": {"oncelik": -100}}
        self.assertEqual([x["id"] for x in pk.ozel_uygula(lst, og, SIMDI)], ["d", "b", "c", "e", "a"])

    def test_metin_duzeltmesi_kopyada_ozet_metni_de_degistirir(self):
        x = haber("a")
        og = {"a": {"metin": {"tr": {"baslik": "Yeni başlık", "ozet": "Yeni özet metni."}}}}
        y = pk.ozel_uygula([x], og, SIMDI)[0]
        self.assertEqual((y["diller"]["tr"]["baslik"], y["diller"]["tr"]["ozet"], y["diller"]["tr"]["metin"]),
                         ("Yeni başlık", "Yeni özet metni.", "Yeni özet metni."))
        self.assertEqual(x["diller"]["tr"]["baslik"], "Yeni oyun yaması", "girdi değişmemeli")
        self.assertEqual(y["diller"]["en"]["baslik"], "Yeni oyun yaması")

    def test_bozuk_duzeltme_yayini_durdurmaz(self):
        lst = [haber("a")]
        self.assertEqual(pk.ozel_uygula(lst, {"a": "bozuk", "b": {"oncelik": "çok"}}, SIMDI), lst)
        self.assertEqual(pk.ozel_uygula(lst, {"a": {"oncelik": True}}, SIMDI)[0].get("panel_oncelik"), None)

    def test_adaylar_dosyadaki_duzeltmeyi_uygular(self):
        import tempfile
        with tempfile.TemporaryDirectory() as g:
            kok = pathlib.Path(g)
            (kok / "sosyal").mkdir()
            veri = [haber("a"), haber("b")]
            once = [x["id"] for x in sk.adaylar(veri, kok, ayar(), BUGUN, SIMDI)]
            self.assertIn("a", once)
            (kok / "sosyal" / pk.OZEL_AD).write_text(json.dumps({"surum": 1, "ogeler": {"a": {"iptal": True}}}),
                                                     encoding="utf-8")
            sonra = [x["id"] for x in sk.adaylar(veri, kok, ayar(), BUGUN, SIMDI)]
            self.assertNotIn("a", sonra)
            self.assertIn("b", sonra)


class KomutKuyrugu(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.g = tempfile.TemporaryDirectory()
        self.sosyal = pathlib.Path(self.g.name)

    def tearDown(self):
        self.g.cleanup()

    def yaz(self, *komutlar):
        (self.sosyal / pk.KOMUT_AD).write_text(json.dumps({"surum": 1, "komutlar": list(komutlar)}), encoding="utf-8")

    def test_ayni_komut_iki_kez_tek_etki(self):
        self.yaz(komut())
        cagri = []
        yurut = lambda k: (cagri.append(k["id"]), ("tamam", "ok"))[1]  # noqa: E731
        pk.komutlari_isle(self.sosyal, SIMDI, yurut, dry_run=False, cikti=lambda *_: None)
        pk.komutlari_isle(self.sosyal, SIMDI + timedelta(minutes=5), yurut, dry_run=False, cikti=lambda *_: None)
        self.yaz(komut(), komut())  # kuyrukta yinelenmiş kayıt bile tek etki
        pk.komutlari_isle(self.sosyal, SIMDI, yurut, dry_run=False, cikti=lambda *_: None)
        self.assertEqual(cagri, [ID1])
        self.assertEqual(pk.sonuclari_oku(self.sosyal)[ID1]["durum"], "tamam")

    def test_suresi_dolan_komut_yok_sayilir(self):
        self.yaz(komut(son=SIMDI - timedelta(minutes=1)))
        cagri = []
        pk.komutlari_isle(self.sosyal, SIMDI, lambda k: cagri.append(k) or ("tamam", ""), dry_run=False,
                          cikti=lambda *_: None)
        self.assertEqual(cagri, [])
        self.assertEqual(pk.sonuclari_oku(self.sosyal)[ID1]["durum"], "suresi_doldu")

    def test_eszamanli_iki_tur_tek_kazanan(self):
        self.yaz(komut())
        cagri, bariyer = [], threading.Barrier(2)

        def yavas(k):
            cagri.append(k["id"])
            time.sleep(0.4)
            return "tamam", "ok"

        def tur():
            bariyer.wait()
            pk.komutlari_isle(self.sosyal, SIMDI, yavas, dry_run=False, cikti=lambda *_: None)

        iplik = [threading.Thread(target=tur) for _ in range(2)]
        for t in iplik:
            t.start()
        for t in iplik:
            t.join()
        self.assertEqual(cagri, [ID1])
        self.assertFalse((self.sosyal / pk.KILIT_AD).exists(), "kilit bırakılmalı")

    def test_isleniyor_kaydi_paylasimdan_once_yazilir_cokme_tekrar_denemez(self):
        self.yaz(komut())

        def coker(k):
            self.assertEqual(pk.sonuclari_oku(self.sosyal)[ID1]["durum"], "isleniyor")
            raise RuntimeError("ağ koptu")

        pk.komutlari_isle(self.sosyal, SIMDI, coker, dry_run=False, cikti=lambda *_: None)
        self.assertEqual(pk.sonuclari_oku(self.sosyal)[ID1]["durum"], "hata")
        cagri = []
        pk.komutlari_isle(self.sosyal, SIMDI, lambda k: cagri.append(1) or ("tamam", ""), dry_run=False,
                          cikti=lambda *_: None)
        self.assertEqual(cagri, [])

    def test_deneme_hicbir_dosya_yazmaz(self):
        self.yaz(komut(), komut(ID2, son=SIMDI - timedelta(hours=1)))
        sonuc = pk.komutlari_isle(self.sosyal, SIMDI, lambda k: ("tamam", "deneme"), dry_run=True, cikti=lambda *_: None)
        self.assertEqual([r["durum"] for r in sonuc], ["tamam", "suresi_doldu"])
        self.assertFalse((self.sosyal / pk.SONUC_AD).exists())

    def test_bozuk_komut_ve_eksik_dosya(self):
        self.assertEqual(pk.komutlari_isle(self.sosyal, SIMDI, None, dry_run=False, cikti=lambda *_: None), [])
        self.yaz({"id": "kısa", "tur": "sil"}, komut(ad="tiktok"))
        self.assertEqual(pk.komutlari_isle(self.sosyal, SIMDI, None, dry_run=False, cikti=lambda *_: None), [])

    def test_bayat_kilit_devralinir(self):
        import os
        kilit = self.sosyal / pk.KILIT_AD
        kilit.write_text("1")
        self.yaz(komut())
        cagri = []
        pk.komutlari_isle(self.sosyal, SIMDI, lambda k: cagri.append(1) or ("tamam", ""), dry_run=False, cikti=lambda *_: None)
        self.assertEqual(cagri, [], "taze kilit varken işlenmez")
        eski = time.time() - 3600
        os.utime(kilit, (eski, eski))
        pk.komutlari_isle(self.sosyal, SIMDI, lambda k: cagri.append(1) or ("tamam", ""), dry_run=False, cikti=lambda *_: None)
        self.assertEqual(cagri, [1])


class SimdiPaylas(Temel):
    def paylas(self, k, a, ag, dry=False, veri=None):
        veri = veri or [haber()]
        return sy.panel_paylas(k, a, veri, veri, kayit_yolu=self.kayit, manifest_yolu=self.manifest, tum=SIRLAR, ag=ag,
                               dry_run=dry, simdi=SIMDI, cikti=lambda *_: None)

    def test_deneme_agsiz_secer(self):
        durum, _ = self.paylas(komut(), ayar(x=True), YasakAg(), dry=True)
        self.assertEqual(durum, "tamam")
        self.assertEqual(self.kayitlar(), {})

    def test_gercek_tek_gonderi_ikincisi_defterden_atlanir(self):
        ag = SahteAg()
        self.assertEqual(self.paylas(komut(), ayar(x=True, reddit=True), ag)[0], "tamam")
        self.assertEqual([c for c in ag.cagrilar if "api.x.com" in c[1]].__len__(), 1)
        self.assertEqual(list(self.kayitlar()), ["oyun-yama-1|tr|x|gorsel"], "yalnız hedef platform")
        durum, ayrinti = self.paylas(komut(ID2), ayar(x=True), SahteAg())
        self.assertEqual(durum, "atlandi")
        self.assertIn("zaten", ayrinti)

    def test_gunluk_sinir_korunur(self):
        a = ayar(x=True)
        a["gunluk_en_fazla"]["x"] = 0
        self.assertEqual(self.paylas(komut(), a, SahteAg())[0], "atlandi")
        self.assertEqual(self.kayitlar(), {})

    def test_kuyrukta_olmayan_ve_kapali_hesap(self):
        self.assertEqual(self.paylas(komut(oge="yok"), ayar(x=True), YasakAg())[0], "atlandi")
        self.assertEqual(self.paylas(komut(), ayar(), YasakAg())[0], "atlandi")

    def test_paylas_ayari_klip_kapatir_sinirlari_korur(self):
        a = ayar(x=True, youtube=True)
        a.update(video_en_az_ara_saat=4, tercih_saat={"youtube": {"bas": 9, "son": 21}},
                 video_sessiz_saat_utc={"bas": 0, "son": 6}, klip={"youtube": True, "otomatik_gizli": False})
        b = pk.paylas_ayari(a, "tr", "youtube")
        self.assertTrue(b["hesaplar"]["tr"]["youtube"])
        self.assertFalse(b["hesaplar"]["tr"]["x"])
        self.assertFalse(b["hesaplar"]["en"]["youtube"])
        self.assertEqual((b["video_en_az_ara_saat"], b["tercih_saat"], b["klip"]["youtube"]), (0, {}, False))
        self.assertNotIn("video_sessiz_saat_utc", b)
        self.assertEqual(b["gunluk_en_fazla"], a["gunluk_en_fazla"])
        self.assertTrue(a["hesaplar"]["tr"]["x"], "asıl ayar değişmez")


if __name__ == "__main__":
    unittest.main()
