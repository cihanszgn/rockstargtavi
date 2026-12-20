"""neon-astra v4 heyet-1 düzeltme turu: B01-B10, C01-C02, A/E-01..05 yeniden üretimleri (gerçek kod, sahte ağ/saat/disk)."""
import json
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import test_v4_xm as x  # noqa: E402
from test_v4_xm import ACIK, ESKI, K, KAPALI, OturumAg  # noqa: E402

sy, ks, km, ko, f = x.sy, x.ks, x.km, x.ko, x.f


class B01AnahtarBelirsiz(x._Gonderici):
    """Anahtar okunamazsa (belirsiz) klip ne gönderilir ne eski oturum sürdürülür; eski/herkese açık yola düşülmez."""

    def _ilk_okuma_hatasi(self, kosul=lambda: True):
        gercek, hatalar = pathlib.Path.read_text, []

        def oku(p, *a, **kw):
            if p == self.ayar_yolu and not hatalar and kosul():
                hatalar.append(1)
                raise PermissionError("meşgul")
            return gercek(p, *a, **kw)
        return mock.patch.object(pathlib.Path, "read_text", oku), hatalar

    def test_ilk_anahtar_okumasi_hata_verirse_klip_gonderilmez_sonra_gizli_gider(self):
        self.klip_yaz({"k4": self.oge()})
        ag = OturumAg()
        yama, hatalar = self._ilk_okuma_hatasi()
        with yama:
            g, _, _ = self.kos(ag)
        self.assertEqual(hatalar, [1])
        self.assertEqual((g, ag.govdeler, ag.oturumlar, ag.indirilenler), (0, [], {}, []))
        self.assertNotIn(K, self.kayitlar())
        self.assertEqual(self.kos(ag)[:2], (1, []))
        self.assertEqual(ag.gizlilikler(), ["private"])

    def test_uzlastirmada_anahtar_okunamazsa_eski_oturuma_bayt_gitmez(self):
        import inspect
        self.klip_yaz({"k4": self.oge()})
        rec = self.niyet_yaz(self.oge())
        ag = OturumAg()
        yama, hatalar = self._ilk_okuma_hatasi(lambda: any(c.function == "uzlastir" for c in inspect.stack()))
        with yama:
            g, _, _ = self.kos(ag)
        self.assertEqual(hatalar, [1])
        self.assertEqual((g, ag.oturumlar, ag.govdeler, ag.sorgular), (0, {}, [], []))
        self.assertEqual(self.kayitlar(), {K: rec})

    def test_tur_icinde_anahtar_acilirsa_eski_yol_herkese_acik_gondermez(self):
        self.klip_yaz({"k4": self.oge()})
        self.anahtar(KAPALI)
        ag, gercek = OturumAg(), sy._klip_yukle

        def ac(*a, **kw):
            self.anahtar(ACIK)
            return gercek(*a, **kw)
        with mock.patch.object(sy, "_klip_yukle", ac):
            g, _, _ = self.kos(ag)
        self.assertEqual((g, ag.govdeler, ag.oturumlar), (0, [], {}))
        self.assertNotIn(K, self.kayitlar())


if __name__ == "__main__":
    unittest.main()


import bm_depo  # noqa: E402
import test_v4_h as h  # noqa: E402


class B02TemizlikTazeReferans(h.Temizlik):
    """D4: temizlik başladığında diskte yeni anılan kopya silinmez; kontrol silmenin sonuna kadar korunur."""

    def test_eski_manifest_kopyasiyla_yeni_anilan_kopya_silinmez(self):
        sha = self.girdi("çığ")
        self.yaz({"k": {"tur": "klip"}})
        eski = km.oku(self.myol)
        km.guncelle("yeni", lambda _: ({"tur": "klip", "kalite": {"medya_sha256": sha}}, None), yol=self.myol)
        r = h.kbh.temizlik(self.ort(h.GEC), eski)
        self.assertEqual((len(r["silinen"]), self.var(sha)), (0, True))

    def test_silme_sirasinda_manifest_yazicisi_bekler(self):
        sha, gercek, yazdi = self.girdi("a"), h.ba.temizle, []
        self.yaz({"k": {"tur": "klip"}})

        def arada(*a, **kw):
            try:
                km.guncelle("yeni", lambda _: ({"tur": "klip", "kalite": {"medya_sha256": sha}}, None),
                            yol=self.myol, bekle_sn=0)
                yazdi.append(True)
            except bm_depo.KilitAlinamadi:
                yazdi.append(False)
            return gercek(*a, **kw)
        with mock.patch.object(h.kbh.ba, "temizle", arada):
            h.kbh.temizlik(self.ort(h.GEC))
        self.assertEqual((yazdi, self.var(sha)), ([False], False))


for _ad in [n for n in vars(h.Temizlik) if n.startswith("test_")]:
    setattr(B02TemizlikTazeReferans, _ad, None)   # yalnız yeni senaryolar; kalıtılan testler test_v4_h'de koşar
