"""neon-astra v4 T-I1: aşama anahtarı ve karar imzası her girdiye bağlıdır (beklenenler v4_fikstur'da bağımsız hesaplanır)."""
import copy
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import klip_kanit_oku as kko  # noqa: E402
import v4_fikstur as fx  # noqa: E402


class AsamaAnahtari(unittest.TestCase):
    def test_fikstur_asamalarinin_anahtari_bagimsiz_hesapla_aynidir(self):
        for a in fx.kalite4()["asamalar"]:
            with self.subTest(a["asama"]):
                self.assertEqual(kko.asama_anahtari(a["asama"], a["girdi"]), a["anahtar"])
                self.assertRegex(a["anahtar"], r"^[0-9a-f]{64}$")

    def test_her_girdi_tek_basina_degisince_anahtar_degisir(self):
        g = fx.girdi("inceleme", [fx.R, fx.P])
        taban = kko.asama_anahtari("inceleme", g)
        degisimler = {
            "rol": {"rol": "juri_neon"},
            "kural_surum": {"kural": {"tur": "buyuk", "surum": 3}},
            "kural_tur": {"kural": {"tur": "kucuk", "surum": 4}},
            "istem_surumu": {"istem_surumu": 2},
            "girdi_ozeti": {"girdi_ozetleri": [fx.R, fx.D]},
            "girdi_sirasi": {"girdi_ozetleri": [fx.P, fx.R]},
            "metin_ozeti": {"metin_ozeti": fx.h("baska dokum")},
            "esik": {"esikler": {**fx.ESIKLER, "juri_min_puan": 4.5}},
        }
        gorulen = {taban}
        for ad, d in degisimler.items():
            with self.subTest(ad):
                yeni = kko.asama_anahtari("inceleme", {**copy.deepcopy(g), **d})
                self.assertNotIn(yeni, gorulen)
                gorulen.add(yeni)
        self.assertNotIn(kko.asama_anahtari("prob", g), gorulen)

    def test_ayni_girdi_ayni_anahtar_sozluk_sirasi_onemsiz(self):
        g = fx.girdi("prob", [fx.D])
        ters = dict(reversed(list(g.items())))
        self.assertEqual(kko.asama_anahtari("prob", g), kko.asama_anahtari("prob", ters))


class KararImzasi(unittest.TestCase):
    def setUp(self):
        self.k = fx.kalite4()
        self.kurallar = {"kalite": self.k["kural"], "juri": self.k["juri"]["kural"]}

    def imza(self, k=None, esikler=None, kurallar=None):
        k = k or self.k
        return kko.karar_imza(k["asamalar"], esikler or k["esikler"], kurallar or self.kurallar)

    def test_fikstur_imzasi_bagimsiz_hesapla_aynidir(self):
        self.assertEqual(self.imza(), self.k["karar_imza"])
        self.assertRegex(self.k["karar_imza"], r"^[0-9a-f]{64}$")

    def test_her_asama_kaydi_tek_basina_degisince_imza_degisir(self):
        taban = self.imza()
        for i, a in enumerate(self.k["asamalar"]):
            for alan, deger in (("anahtar", fx.h("x")), ("sonuc_ozeti", fx.h("y")), ("medya_sha256", fx.h("z")), ("dusuk", True)):
                with self.subTest(asama=a["asama"], alan=alan):
                    k = copy.deepcopy(self.k)
                    k["asamalar"][i][alan] = deger
                    self.assertNotEqual(self.imza(k), taban)

    def test_inceleme_asamasi_cikarilinca_ya_da_degisince_imza_degisir(self):  # M-28 (inceleme)
        k = copy.deepcopy(self.k)
        k["asamalar"] = [a for a in k["asamalar"] if a["asama"] != "inceleme"]
        self.assertNotEqual(self.imza(k), self.imza())
        k2 = copy.deepcopy(self.k)
        inc = next(a for a in k2["asamalar"] if a["asama"] == "inceleme")
        inc["sonuc_ozeti"] = fx.h("baska inceleme sonucu")
        self.assertNotEqual(self.imza(k2), self.imza())

    def test_kanit_degisince_imza_degisir(self):  # M-28 (kanıt)
        taban = self.imza()
        for i, a in enumerate(self.k["asamalar"]):
            if a["kanit"] is None:
                continue
            for alan, deger in (("sha256", fx.h("baska vekil")), ("ebeveyn_sha256", fx.D), ("donusum", "vekil_540"),
                                ("donusum_surumu", 2), ("tur", "ham")):
                with self.subTest(asama=a["asama"], alan=alan):
                    k = copy.deepcopy(self.k)
                    k["asamalar"][i]["kanit"][alan] = deger
                    self.assertNotEqual(self.imza(k), taban)
            with self.subTest(asama=a["asama"], alan="kanit_yok"):
                k = copy.deepcopy(self.k)
                k["asamalar"][i]["kanit"] = None
                self.assertNotEqual(self.imza(k), taban)

    def test_dusuk_durum_imzaya_girer(self):  # M-28 (düşürülmüş durum)
        k = copy.deepcopy(self.k)
        k["asamalar"][0]["dusuk"] = True
        self.assertNotEqual(self.imza(k), self.imza())

    def test_esik_ve_kural_degisince_imza_degisir(self):
        taban = self.imza()
        self.assertNotEqual(self.imza(esikler={**fx.ESIKLER, "yuz_orani": 0.9}), taban)
        self.assertNotEqual(self.imza(kurallar={"kalite": {"tur": "buyuk", "surum": 3}, "juri": fx.KURAL4}), taban)
        self.assertNotEqual(self.imza(kurallar={"kalite": fx.KURAL4, "juri": {"tur": "buyuk", "surum": 3}}), taban)

    def test_asama_sirasi_ve_zaman_damgasi_imzayi_degistirmez(self):
        k = copy.deepcopy(self.k)
        k["asamalar"].reverse()
        for a in k["asamalar"]:
            a["zaman"] = "2030-01-01T00:00:00Z"
        self.assertEqual(self.imza(k), self.imza())


if __name__ == "__main__":
    unittest.main()
