"""Günlük otomatik betik: sır maskeleme, yalnız etkin yayıncılar, kilit doluyken atlama, son satır. Gerçek klip çıkarma yok."""
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import klip_kilit as kk  # noqa: E402
import klip_otomatik as ko  # noqa: E402


class Otomatik(unittest.TestCase):
    def setUp(self):
        self.g = tempfile.TemporaryDirectory()
        self.addCleanup(self.g.cleanup)
        self.kok = pathlib.Path(self.g.name)
        self.ayar = self.kok / "ayar.json"
        self.ayar.write_text('{"yayincilar":[{"ad":"A","etkin":true},{"ad":"B","etkin":false},{"ad":"C"}]}', encoding="utf-8")
        for m in (mock.patch.object(ko, "AYAR", self.ayar), mock.patch.object(ko, "GUNLUK", self.kok / "gunluk"),
                  mock.patch.object(ko, "CALISMA", self.kok / "calisma")):
            m.start()
            self.addCleanup(m.stop)
        self.gercek_hazir = ko.panel_hazir_adimi
        # gerçek kütüphane yazımı hiçbir testte çalışmasın (kullanıcının ~/.icerik-paneli'sine dokunulmaz)
        self.hazir = mock.patch.object(ko, "panel_hazir_adimi", return_value={}).start()
        self.addCleanup(mock.patch.stopall)

    def log_son(self):
        yol = next((self.kok / "gunluk").glob("klip-*.log"))
        return yol.read_text(encoding="utf-8").strip().splitlines()

    def test_etkin_yayincilar(self):
        self.assertEqual(ko.yayincilar(), ["A", "C"])

    def test_sir_maskelenir(self):
        self.assertNotIn("GIZLI", ko.temizle("git https://u:GIZLI@github.com/x token=GIZLI2 belirteç: GIZLI3"))

    def test_klipleri_sayar_ve_son_satir(self):
        with mock.patch.object(ko, "yayinci_calistir", lambda ad, log: 2 if ad == "A" else 1):
            self.assertEqual(ko.main(), 0)
        self.assertTrue(self.log_son()[-1].endswith("3 yeni klip onay bekliyor"))
        self.assertFalse((self.kok / "calisma" / kk.KILIT_ADI).exists())

    def test_kilit_doluysa_atlar(self):
        with kk.Kilit(self.kok / "calisma", "panel: X"), mock.patch.object(ko, "BEKLEME_SN", 0), \
                mock.patch.object(ko, "yayinci_calistir") as c:
            self.assertEqual(ko.main(), 0)
        c.assert_not_called()
        son = self.log_son()
        self.assertTrue(son[-1].endswith("0 yeni klip onay bekliyor"))
        self.assertTrue(any("atlandı" in s for s in son))

    def test_hat_panelde_durur_yukleme_adimi_yok(self):
        """Faz C: eski otomatik gizli yükleme emekli; üretimden sonra yalnız kütüphane yazılır, kilit bırakılmışken."""
        self.assertFalse(hasattr(ko, "otomatik_gizli_calistir"))
        sira = []

        def uret(ad, log):
            self.assertTrue((self.kok / "calisma" / kk.KILIT_ADI).exists())
            sira.append(ad)
            return 1 if ad == "A" else 0

        def hazir(log, kuru=False):
            self.assertFalse((self.kok / "calisma" / kk.KILIT_ADI).exists())
            sira.append("panel")
            return {}

        with mock.patch.object(ko, "yayinci_calistir", uret), mock.patch.object(ko, "panel_hazir_adimi", hazir), \
                mock.patch.object(ko.subprocess, "run", side_effect=AssertionError("yükleme/push komutu çalıştı")):
            self.assertEqual(ko.main(), 0)
        self.assertEqual(sira, ["A", "panel", "C", "panel"])
        son = self.log_son()
        self.assertTrue(any("Klip hattı panelde durdu" in s for s in son))
        self.assertTrue(son[-1].endswith("1 yeni klip onay bekliyor"))

    def test_kuru_uretim_calistirmaz_sira_yazmaz(self):
        with mock.patch.object(ko, "yayinci_calistir", side_effect=AssertionError("kuru turda üretim")):
            self.assertEqual(ko.main(["--kuru"]), 0)
        self.hazir.assert_called_with(mock.ANY, True)
        self.assertFalse((self.kok / "calisma" / ko.SIRA_ADI).exists())
        self.assertTrue(any("[kuru] A" in s for s in self.log_son()))

    def test_kutuphane_adimi_patlarsa_uretim_korunur(self):
        log = ko.Gunluk(self.kok / "gunluk" / "klip-x.log")
        try:
            with mock.patch("komixi_kutuphane.kur", side_effect=RuntimeError("disk")):
                self.assertIsNone(self.gercek_hazir(log))
        finally:
            log.kapat()
        self.assertIn("UYARI: kütüphane yazılamadı", (self.kok / "gunluk" / "klip-x.log").read_text(encoding="utf-8"))

    def test_yuvarlak_sira_sonraki_turda_kaldigi_yerden_baslar(self):
        sira = []
        with mock.patch.object(ko, "yayinci_calistir", lambda ad, log: sira.append(ad) or 0):
            ko.main()
            (self.kok / "calisma" / ko.SIRA_ADI).write_text('{"son": "A"}', encoding="utf-8")
            ko.main()
        self.assertEqual(sira, ["A", "C", "C", "A"])
        # sıra kaydı yalnız (test için değiştirilen) CALISMA altına yazılır
        self.assertIn('"son": "A"', (self.kok / "calisma" / ko.SIRA_ADI).read_text(encoding="utf-8"))

    def test_sira_kaydi_bozuksa_liste_sirasi(self):
        yol = self.kok / "sira.json"
        yol.write_text("{bozuk", encoding="utf-8")
        self.assertEqual(ko.sirala_doner(["A", "C"], yol), ["A", "C"])
        ko.sira_yaz("A", yol)
        self.assertEqual(ko.sirala_doner(["A", "C"], yol), ["C", "A"])
        self.assertEqual(ko.sirala_doner(["X", "Y"], yol), ["X", "Y"])

    def test_bir_yayinci_patlarsa_digeri_surer(self):
        def f(ad, log):
            if ad == "A":
                raise RuntimeError("patladı")
            return 1
        with mock.patch.object(ko, "yayinci_calistir", f):
            self.assertEqual(ko.main(), 1)
        self.assertTrue(self.log_son()[-1].endswith("1 yeni klip onay bekliyor"))

    def _sahte_guc(self):
        olay = []

        class Api:
            def olustur(self, neden):
                olay.append(("al", neden))
                return 5

            def ayarla(self, h):
                pass

            def temizle(self, h):
                olay.append(("birak", h))

            def kapat(self, h):
                pass
        mock.patch.object(ko.uyanik_tut, "varsayilan_api", lambda: Api()).start()
        return olay

    def test_tur_suresince_uyku_engellenir_sonda_birakilir(self):
        olay = self._sahte_guc()
        sirada = []
        with mock.patch.object(ko, "yayinci_calistir", lambda ad, log: sirada.append(list(olay)) or 0):
            self.assertEqual(ko.main(), 0)
        self.assertEqual(sirada[0], [("al", "Komixi günlük klip üretimi")])   # iş sürerken istek açık
        self.assertEqual(olay[-1], ("birak", 5))

    def test_tur_patlasa_da_uyku_engeli_birakilir(self):
        olay = self._sahte_guc()
        with mock.patch.object(ko, "sirala_doner", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                ko.main()
        self.assertEqual(olay, [("al", "Komixi günlük klip üretimi"), ("birak", 5)])

    def test_kuru_turda_uyku_engellenmez(self):
        olay = self._sahte_guc()
        self.assertEqual(ko.main(["--kuru"]), 0)
        self.assertEqual(olay, [])


if __name__ == "__main__":
    unittest.main()
