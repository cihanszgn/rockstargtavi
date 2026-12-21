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


import klip_yayin as ky  # noqa: E402


class B03NoopRevBenimsemez(unittest.TestCase):
    """X1: yazmayan (no-op) tek-kayıt çağrısı başka yazıcının `rev`ini çağıranın kopyasına geçirmez; kaybolan geri çekme yok."""

    def _araya_geri_cek(self, yol, kimlik):
        gercek = km.guncelle

        def arada(*a, **kw):
            m2 = km.oku(yol)
            if "onay" in m2["ogeler"][kimlik]:
                ky.geri_cek_oge(kimlik, m2)           # sahibin gerçek geri çekmesi + tam yazım
                km.tam_yaz(m2, yol)
            else:
                gercek(kimlik, lambda o: ({**o, "otomatik_red": True}, True), yol=yol)
            return gercek(*a, **kw)
        return mock.patch.object(km, "guncelle", arada)

    def test_red_yaz_noop_sonrasi_tam_yazim_geri_cekmeyi_ezmez(self):
        t = h._Uretim()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.hazir()
        m = km.oku(t.myol)
        ky.geri_cek_oge("klip-1", m)
        m["ogeler"]["other"] = f.oge4()
        km.tam_yaz(m, t.myol)
        t.ses = False
        t.mp4.write_bytes(b"no-sound" * 300)
        k = h.kbh.kalite(t.o, ort=t.ort())
        with self._araya_geri_cek(t.myol, "other"):
            self.assertFalse(h.kbh.red_yaz(t.o, k, ort=t.ort(), manifest=m))
        with self.assertRaises(km.ManifestDegisti):
            km.tam_yaz(m, t.myol)
        self.assertTrue(km.oku(t.myol)["ogeler"]["other"].get("otomatik_red"))

    def test_son_gun_noop_sonrasi_tam_yazim_geri_cekmeyi_ezmez(self):
        t = h.Temizlik()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.yaz({"k": {"tur": "klip", "buyuk": {"oto_son_epoch": 123}}, "other": {"tur": "klip"}})
        m = km.oku(t.myol)
        with self._araya_geri_cek(t.myol, "other"):
            self.assertEqual(h.kbh._son_gun({"id": "k"}, None, t.ort(), m), 123)
        with self.assertRaises(km.ManifestDegisti):
            km.tam_yaz(m, t.myol)
        self.assertTrue(km.oku(t.myol)["ogeler"]["other"].get("otomatik_red"))

    def test_kendi_yazimi_kendi_revinden_ise_kopya_guncel_kalir(self):
        t = h.Temizlik()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.yaz({"k": {"tur": "klip"}, "other": {"tur": "klip"}})
        m = km.oku(t.myol)
        son = h.kbh._son_gun({"id": "k"}, None, t.ort(), m)
        self.assertEqual(m["ogeler"]["k"]["buyuk"]["oto_son_epoch"], son)
        km.tam_yaz(m, t.myol)                                   # kendi yazımı: çakışma yok
        self.assertEqual(km.oku(t.myol)["rev"], m["rev"])


class B04OtomatikOnayKritikBolge(h._Uretim):
    """X2: otomatik onay yalnız canlı dosya onaylanan baytlarla AYNIYKEN ve kilit içinde karar değişmemişken yazılır."""

    def _hazirla(self):
        self.olumlu()
        self.dsinif()

    def test_canli_dosya_farkliysa_onay_yazilmaz(self):
        self._hazirla()
        gercek = h.ba.canli_esit

        def arada(a, yol):
            pathlib.Path(yol).write_bytes(b"now changed")
            return gercek(a, yol)
        with mock.patch.object(h.ba, "canli_esit", arada):
            r = self.onayla(False)
        self.assertIsNot(r.durum, h.bs.Durum.TAMAM)
        self.assertNotIn("onay", self.disk() or {})

    def test_kilit_oncesi_dosya_degisirse_onay_yazilmaz(self):
        self._hazirla()
        gercek = km.guncelle

        def arada(*a, **kw):
            self.mp4.write_bytes(b"swapped" * 300)
            return gercek(*a, **kw)
        with mock.patch.object(km, "guncelle", arada):
            r = self.onayla(False)
        self.assertIsNot(r.durum, h.bs.Durum.TAMAM)
        self.assertNotIn("onay", self.disk() or {})

    def test_arada_elle_onay_ve_geri_cekme_otomatik_onayla_ezilmez(self):
        self._hazirla()
        gercek = km.guncelle

        def arada(*a, **kw):
            with mock.patch.object(km, "guncelle", gercek):
                self.assertIs(self.onayla(True).durum, h.bs.Durum.TAMAM)
                m = km.oku(self.myol)
                ky.geri_cek_oge("klip-1", m)
                km.tam_yaz(m, self.myol)
            return gercek(*a, **kw)
        with mock.patch.object(km, "guncelle", arada):
            r = self.onayla(False)
        self.assertIsNot(r.durum, h.bs.Durum.TAMAM)
        self.assertTrue(self.disk().get("otomatik_red"))
        self.assertNotIn("onay", self.disk())


for _ad in [n for n in dir(h._Uretim) if n.startswith("test_")]:
    setattr(B04OtomatikOnayKritikBolge, _ad, None)


class B05SonGunKaybi(h._Uretim):
    """E3/O1/O5: değerlendirilmiş klibin son günü kaybolur ya da bozulursa ilk görülme sayılmaz; süre yenilenmez."""

    def _son_gun_yap(self, deger, liste=True):
        self.olumlu()
        self.assertEqual(self.dsinif(), "ONAY_GEREK")
        self.assertEqual(self.dsinif(h.SON + 60), "SURESI_DOLDU")

        def fn(o):
            if deger is None:
                o["buyuk"].pop("oto_son_epoch")
            else:
                o["buyuk"]["oto_son_epoch"] = deger
            return o, None
        km.guncelle("klip-1", fn, yol=self.myol)
        if not liste:
            h.kbh._liste_yol(self.ort()).unlink()

    def _bekler(self, t):
        self.assertEqual(self.dsinif(t), "SURESI_DOLDU")
        self.assertIsNot(self.onayla(False, t).durum, h.bs.Durum.TAMAM)
        self.assertNotIn("onay", self.disk())
        self.assertNotIn("oto_son_epoch", self.disk()["buyuk"])     # süre kendiliğinden yeniden yazılmaz

    def test_silinen_son_gun_listedeki_en_erken_kanitla_bekler(self):
        self._son_gun_yap(None)
        self._bekler(h.SON + 60)

    def test_silinen_son_gun_ve_kayip_liste_klibi_bekletir(self):
        self._son_gun_yap(None, liste=False)
        # All independent tracking evidence is lost, including the round-two
        # deadline witness. A surviving witness must retain its original window.
        (self.ort().veri_dizin / "son-gunler.json").unlink()
        for ad in ("denemeler.json", "denemeler-iz.json"):          # R3C08: the attempt history is evidence too
            (self.ort().veri_dizin / ad).unlink()
        self._bekler(h.T0 + 60)

    def test_bozuk_son_gun_bekletir(self):
        for bozuk in ("3 gun", True, [h.SON]):
            with self.subTest(bozuk=bozuk):
                self.setUp()
                self._son_gun_yap(bozuk)
                self.assertEqual(self.dsinif(h.SON + 60), "SURESI_DOLDU")
                self.assertIsNot(self.onayla(False, h.SON + 60).durum, h.bs.Durum.TAMAM)
                self.assertNotIn("onay", self.disk())

    def test_geri_yazilan_son_gun_gecerlidir(self):
        self._son_gun_yap(None)
        km.guncelle("klip-1", lambda o: ({**o, "buyuk": {**o["buyuk"], "oto_son_epoch": h.SON}}, None), yol=self.myol)
        self.assertEqual((self.dsinif(), self.dsinif(h.SON + 60)), ("ONAY_GEREK", "SURESI_DOLDU"))


for _ad in [n for n in dir(h._Uretim) if n.startswith("test_")]:
    setattr(B05SonGunKaybi, _ad, None)


class B06GovdeNiyetAyniSurum(x._Gonderici):
    """X4/O2: giden başlık, niyetteki onaylı sürümle aynı olmalı; seçimden ya da indirmeden sonra değişen onay ertelenir."""

    def _yeni_nesil(self, baslik):
        o = self.oge()
        o["metin"]["baslik"] = baslik
        x.yeniden_onay(o)
        o["yayinda"]["onay_nesil"] = 2
        km.guncelle("k4", lambda _: (o, None), yol=self.klip)

    def _ikinci_tur_yeni_baslikla(self):
        ag = OturumAg()
        self.assertEqual(self.kos(ag)[0], 1)
        self.assertEqual(([g["snippet"]["title"] for g in ag.govdeler], ag.gizlilikler()),
                         (["Reapproved Caption"], ["private"]))
        self.assertEqual(self.kayitlar()[K]["onay_nesil"], 2)

    def test_secimden_sonra_degisen_baslik_eski_govdeyle_gitmez(self):
        self.klip_yaz({"k4": self.oge()})
        ag, gercek = OturumAg(), ks.adaylar

        def arada(*a, **kw):
            xs = gercek(*a, **kw)
            self._yeni_nesil("Reapproved Caption")
            return xs
        with mock.patch.object(ks, "adaylar", arada):
            self.kos(ag)
        self.assertEqual((ag.govdeler, ag.oturumlar), ([], {}))
        self.assertNotIn(K, self.kayitlar())
        self._ikinci_tur_yeni_baslikla()

    def test_indirme_sirasinda_degisen_onayla_oturum_acilmaz(self):
        self.klip_yaz({"k4": self.oge()})
        ag, gercek = OturumAg(), OturumAg.indir

        def indir(ag_, url, azami=None):
            self._yeni_nesil("Reapproved Caption")
            return gercek(ag_, url, azami)
        with mock.patch.object(OturumAg, "indir", indir):
            self.kos(ag)
        self.assertEqual((ag.govdeler, ag.oturumlar), ([], {}))
        self.assertNotIn(K, self.kayitlar())
        self._ikinci_tur_yeni_baslikla()


class B07BaglantiNesli(x._Gonderici):
    """X2/O2: eski nesil bağlantısı yeni onayın taze yüklemesini engellemez; bağlantı yalnız niyetteki nesle, kilit içinde yazılır."""
    YENI, ESKI_URL = "https://www.youtube.com/shorts/YT-yeni1", "https://www.youtube.com/shorts/OLD"

    def _yeniden_onayla(self, o):
        x.yeniden_onay(o)
        o["yayinda"]["onay_nesil"] = o["onay"]["nesil"]
        return o

    def _arada_yeniden_onay(self):
        gercek = km.baglanti_yaz

        def arada(*a, **kw):
            self.klip_yaz({"k4": self._yeniden_onayla(self.k4())})
            return gercek(*a, **kw)
        return mock.patch.object(km, "baglanti_yaz", arada)

    def _sahipsiz_kaldi(self):
        e = self.k4()
        self.assertEqual((e.get("youtube"), e["onay"]["nesil"], self.kayitlar()[K]["durum"]), (None, 2, "sahipsiz"))
        self.assertEqual([(s["url"], s["onay_nesil"]) for s in e["buyuk"]["sahipsiz_video"]],
                         [(self.kayitlar()[K]["url"], 1)])

    def test_eski_nesil_baglantisi_yeni_onayin_taze_gizli_yuklemesini_engellemez(self):
        o = self.oge()
        o["youtube"] = self.ESKI_URL
        self.klip_yaz({"k4": self._yeniden_onayla(o)})
        ag = OturumAg()
        self.assertEqual(self.kos(ag)[0], 1)
        self.assertEqual((len(ag.govdeler), ag.gizlilikler()), (1, ["private"]))
        e = self.k4()
        self.assertEqual((e["youtube"], e["buyuk"]["baglanti_nesil"], e["buyuk"]["eski_baglanti"]),
                         (self.YENI, 2, [{"alan": "youtube", "url": self.ESKI_URL, "nesil": None}]))

    def test_yuklenmis_klip_geri_cekilip_ayni_baytla_yeniden_onaylaninca_taze_yuklenir(self):
        self.klip_yaz({"k4": self.oge()})
        ag = OturumAg()
        self.assertEqual(self.kos(ag)[0], 1)
        ilk = self.k4()["youtube"]
        self.klip_yaz({"k4": self._yeniden_onayla(self.k4())})
        self.assertEqual((self.kos(ag)[0], ag.gizlilikler(), self.k4()["youtube"] != ilk), (1, ["private", "private"], True))
        e, r = self.k4(), self.kayitlar()[K]
        self.assertEqual((r["onay_nesil"], r["durum"], e["youtube"] == r["url"], e["buyuk"]["baglanti_nesil"]), (2, "tamam", True, 2))
        self.assertEqual(e["buyuk"]["eski_baglanti"], [{"alan": "youtube", "url": ilk, "nesil": 1}])
        self.assertEqual(self.kos(OturumAg())[0], 0)

    def test_ayni_nesle_ait_bagli_klip_yeniden_yuklenmez(self):
        for ad, nesil, etiket in (("etiketli", 2, True), ("etiketsiz ilk nesil", 1, False)):
            with self.subTest(ad):
                o = self.oge()
                if nesil == 2:
                    self._yeniden_onayla(o)
                o["youtube"] = self.ESKI_URL
                if etiket:
                    o["buyuk"] = {**(o.get("buyuk") or {}), "baglanti_nesil": nesil}
                self.klip_yaz({"k4": o})
                ag = OturumAg()
                self.assertEqual((self.kos(ag)[0], ag.govdeler, ag.indirilenler), (0, [], []))

    def test_baglanti_aninda_yeniden_onay_eski_yuklemeyi_yeni_nesle_baglamaz(self):
        self.klip_yaz({"k4": self.oge()})
        with self._arada_yeniden_onay():
            self.kos(OturumAg())
        self._sahipsiz_kaldi()

    def test_uzlastirmada_baglanti_aninda_yeniden_onay_baglamaz(self):
        self.klip_yaz({"k4": self.oge()})
        self.niyet_yaz(self.oge())
        ag = OturumAg()
        ag.sorgu_yaniti[ESKI] = (200, {}, json.dumps({"id": "YT9"}))
        with self._arada_yeniden_onay():
            self.kos(ag, klip_yalniz=set())
        self._sahipsiz_kaldi()
        self.assertEqual((ag.oturumlar, ag.govdeler), ({}, []))

    def test_itme_reddinden_sonra_tazelenen_yeni_nesle_eski_baglanti_yazilmaz(self):
        o = self.oge()
        self.klip_yaz({"k4": o})
        test = self

        class Depo:
            itme = 0

            def it(self):
                self.itme += 1
                return self.itme > 1

            def cek(self):   # uzaktaki taze dosya: başka makinede yeniden onaylanmış, bizim yerel bağlantımız yok
                test.klip_yaz({"k4": test._yeniden_onayla(json.loads(json.dumps(o)))})
        s = km.geri_bagla(self.klip, "k4", "youtube", self.YENI, Depo(), niyet=ko.niyet_kimligi(o))
        self.assertEqual((s.durum, s.neden, self.k4().get("youtube")), (x.bs.Durum.GECICI, "nesil_degisti", None))


import os  # noqa: E402
import threading  # noqa: E402


@unittest.skipUnless(os.name == "nt", "Windows dosya paylaşım kilidi")
class B08ManifestYazmaTekrar(x._Taban):
    """Windows: başka süreç klipler.json'u okurken os.replace PermissionError verir; yazım sınırlı tekrar eder, sonra kapalı kalır."""

    def setUp(self):
        super().setUp()
        self.yaz({"k4": x.f.oge4()})
        self.ilk = self.yol.read_bytes()

    def _tut(self, sn):
        kulp = open(self.yol, "rb")
        self.addCleanup(kulp.close)
        if sn is not None:
            t = threading.Timer(sn, kulp.close)
            t.start()
            self.addCleanup(t.cancel)
        return kulp

    def test_okuyucu_birakinca_yazim_tamamlanir(self):
        kulp, gercek, red = self._tut(None), os.replace, []

        def degistir(a, b):   # ilk ret gerçekten yaşanır, okuyucu ondan sonra bırakır (zamanlamadan bağımsız)
            try:
                return gercek(a, b)
            except PermissionError:
                red.append(1)
                kulp.close()
                raise
        with mock.patch("os.replace", degistir):
            s = km.guncelle("k4", lambda o: ({**o, "b08": 1}, True), yol=self.yol)
        self.assertEqual((s, red, self.disk()["rev"], self.disk()["ogeler"]["k4"].get("b08")), (True, [1], 6, 1))

    def test_tekrar_suresi_dolunca_dosya_degismez_gecici_kalmaz(self):
        self._tut(None)
        with mock.patch.object(bm_depo, "YAZMA_TEKRAR_SN", 0.05), self.assertRaises(PermissionError):
            km.guncelle("k4", lambda o: ({**o, "b08": 1}, True), yol=self.yol)
        self.assertEqual((self.yol.read_bytes(), sorted(p.name for p in self.yol.parent.glob("*.tmp"))), (self.ilk, []))


@unittest.skipUnless(os.name == "nt", "Windows dosya paylaşım kilidi")
class B08BekleyenBaglantiSahipsiz(x._Gonderici):
    """B08/O3: bağlantı ya da sahipsiz notu yazılamazsa adres kayıtta bekler; sonraki çalışma yeniden yüklemeden bir kez yazar."""

    def _tutarak(self, fn):
        with mock.patch.object(bm_depo, "YAZMA_TEKRAR_SN", 0.05), self.klip.open("rb"):
            return fn()

    def test_baglanti_yazilamazsa_sonraki_calisma_yeniden_yuklemeden_baglar(self):
        self.klip_yaz({"k4": self.oge()})
        ag = OturumAg()
        ilk = self._tutarak(lambda: self.kos(ag))
        self.assertEqual((ilk[0], self.kayitlar()[K]["durum"], self.k4().get("youtube")), (0, "niyet", None))
        sonraki = self.kos(ag)
        self.assertEqual((sonraki[:2], self.k4().get("youtube"), self.kayitlar()[K]["durum"], dict(ag.oturumlar)),
                         ((0, []), "https://www.youtube.com/shorts/YT-yeni1", "tamam", {"https://upload.example/yeni1": len(x.BAYT)}))
        self.assertEqual((self.kos(ag)[:2], len(ag.oturumlar)), ((0, []), 1))

    def test_sahipsiz_notu_yazilamazsa_sonraki_calisma_bir_kez_yazar(self):
        self.klip_yaz({"k4": self.oge()})
        self.niyet_yaz(self.oge())
        self.geri_cek()
        ag = OturumAg()
        ag.sorgu_yaniti[ESKI] = (200, {}, json.dumps({"id": "YT9"}))
        self._tutarak(lambda: self.kos(ag))
        self.assertEqual((self.kayitlar()[K]["durum"], self.k4().get("buyuk", {}).get("sahipsiz_video") or []), ("sahipsiz", []))
        self.kos(ag)
        self.kos(ag)
        self.assertEqual(([s["url"] for s in self.k4()["buyuk"]["sahipsiz_video"]], dict(ag.oturumlar)),
                         (["https://www.youtube.com/shorts/YT9"], {}))

    def test_yazimlar_arasinda_olum_sonrasi_yeniden_yukleme_yok_bir_kez_baglanir(self):
        for ad, hedef in (("baglanti_oncesi", (km, "baglanti_yaz")), ("kayit_oncesi", (x.sy, "_tamamla"))):
            with self.subTest(ad):
                self.klip_yaz({"k4": self.oge()})
                if self.kayit.exists():
                    self.kayit.unlink()
                ag = OturumAg()
                with mock.patch.object(*hedef, side_effect=OSError("süreç öldü")), self.assertRaises(OSError):
                    self.kos(ag)
                ag.sorgu_yaniti["https://upload.example/yeni1"] = (200, {}, json.dumps({"id": "YT-yeni1"}))
                self.assertEqual((self.kos(ag)[:2], self.kos(ag)[:2]), ((0, []), (0, [])))
                self.assertEqual((self.k4().get("youtube"), self.kayitlar()[K]["durum"], dict(ag.oturumlar)),
                                 ("https://www.youtube.com/shorts/YT-yeni1", "tamam", {"https://upload.example/yeni1": len(x.BAYT)}))


class B09TekGonderici(x._Gonderici):
    """X5: indirme sürerken başlayan ikinci gönderici aynı onayı yeniden yüklemez; sahiplik taze kayıtta, kilit altında alınır."""

    def test_ic_ice_ikinci_gonderici_tek_yukleme(self):
        self.klip_yaz({"k4": self.oge()})
        ag, ag2, ic = OturumAg(), OturumAg(), []
        gercek = ag.indir

        def indir(*a, **kw):
            if not ic:
                ic.append(self.kos(ag2)[:2])
            return gercek(*a, **kw)
        ag.indir = indir
        dis = self.kos(ag)[:2]
        govdeler = sum(len(g.oturumlar) for g in (ag, ag2))
        self.assertEqual((govdeler, sorted([ic[0][0], dis[0]]), self.kayitlar()[K]["durum"], self.k4().get("youtube")),
                         (1, [0, 1], "tamam", "https://www.youtube.com/shorts/YT-yeni1"))
        self.assertEqual((self.kos(OturumAg())[:2], self.kayitlar()[K]["durum"]), ((0, []), "tamam"))

    def test_kayit_kilidi_alinamazsa_gonderilmez(self):
        self.klip_yaz({"k4": self.oge()})
        ag = OturumAg()
        with bm_depo.kilit(bm_depo.kilit_yolu(self.kayit), 1), mock.patch.object(x.sy, "SAHIPLIK_BEKLE_SN", 0.05, create=True):
            self.assertEqual(self.kos(ag)[0], 0)
        self.assertEqual((dict(ag.oturumlar), self.kayit.exists() and K in self.kayitlar()), ({}, False))


class B10CanliDisiKaynakKapali(unittest.TestCase):
    """Sahip kararı: büyük model modunda klip yalnız canlı yayından. Biten VOD (Kick dahil) model çağırmaz, klip seçmez,
    analiz edilmiş/işlenmiş sayılmaz ve kuyruğa girmez; anahtar kapalıyken ve canlı turda hiçbir şey değişmez."""

    VOD = {"platform": "kick", "vod_id": "finished", "anahtar": "kick:finished", "yayinci": "Eray", "kanal": "eray",
           "sure_sn": 600.0, "tarih": "2026-12-15", "oyun": "CS2", "baslik": "CS2", "kategoriler": ["CS2"],
           "t0_epoch": 1700000000}
    CUMLE = [{"bas": 82.0, "bit": 115.0, "metin": "Bak şimdi profesyonel atış geliyor, kendi bombama öldüm."}]
    YANIT = {"veri": {"anlar": [{"bas_sn": 82.0, "bit_sn": 115.0, "puan": 8, "baslik": "Kendi bombası",
                                 "kisa_aciklama": "Bir kaza oldu", "gerekce": "Komik"}]}}

    @classmethod
    def setUpClass(cls):
        import buyuk_model as bm
        import klip_konusma as kk
        import yayin_klip as yk
        cls.bm, cls.kk, cls.yk = bm, kk, yk

    def setUp(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dizin = pathlib.Path(d.name)

    def _katman(self, etkin, canli, model=None):
        cfg = {"konusma_cihaz": "cpu", "konusma": True, "yontem": "sinyal", "azami_klip": 3, "ses_olay": False,
               "konusma_kaynak_denetimi": False}
        dokumcu = mock.Mock(return_value=(list(self.CUMLE), []))
        with mock.patch.object(self.bm, "komixi_etkin_mi", return_value=etkin), \
             mock.patch.object(self.bm, "neon_metin", return_value=self.YANIT) as neon, \
             mock.patch.object(self.bm, "cagir", side_effect=AssertionError("canlı model çağrısı yok")):
            sec, rap = self.kk.katman(dict(self.VOD), [], self.dizin, cfg, "ffmpeg", lambda *_: "", canli=canli,
                                      model=model, dokumcu=dokumcu)
        return sec, rap, neon, dokumcu

    def test_biten_kick_vod_buyuk_modelde_model_cagirmaz_klip_secmez(self):
        for model in (None, mock.Mock(side_effect=AssertionError("model çağrılmamalı"))):
            with self.subTest(model=model is not None):
                sec, rap, neon, dokumcu = self._katman(True, canli=False, model=model)
                self.assertEqual((neon.call_count, dokumcu.call_count, sec), (0, 0, []))
                self.assertEqual(rap["durum"], self.kk.BUYUK_MODEL_VOD_DURUMU)
                self.assertNotIn("buyuk_model_vod", rap)

    def test_durum_youtube_kapisiyla_ayni(self):
        import klip_youtube as kyt
        self.assertEqual(self.kk.BUYUK_MODEL_VOD_DURUMU, kyt.BUYUK_MODEL_VOD_DURUMU)

    def test_anahtar_kapaliyken_biten_vod_eskisi_gibi_dokum_alir(self):
        _, rap, neon, dokumcu = self._katman(False, canli=False, model=lambda istem: "{}")
        self.assertEqual((neon.call_count, dokumcu.call_count), (0, 1))
        self.assertNotEqual(rap["durum"], self.kk.BUYUK_MODEL_VOD_DURUMU)

    def _analiz(self, etkin, onbellek=False):
        vayar = {**self.yk.AYAR_VARSAYILAN, "konusma": True}
        yol = self.dizin / "analiz" / "kick-finished.json"
        if onbellek:   # anahtar açılmadan önce yazılmış, geçerli eski analiz: büyük modda klip vermemeli
            yol.parent.mkdir(parents=True)
            yol.write_text(json.dumps({"klipler": [{"zirve_sn": 90}], "ayar": vayar, "konusma":
                                       {"durum": "açık"}, "konusma_surumu": self.kk.SURUM}), encoding="utf-8")
        once = yol.read_bytes() if onbellek else None
        with mock.patch.object(self.bm, "komixi_etkin_mi", return_value=etkin), \
             mock.patch.object(self.yk, "vod_hazirla", side_effect=lambda *a, **k: (dict(self.VOD), vayar)), \
             mock.patch.object(self.yk, "oyun_suzgeci", return_value=(True, None)), \
             mock.patch.object(self.yk, "ffmpeg_bul", return_value="ffmpeg"), \
             mock.patch.object(self.yk, "sohbet_al", side_effect=AssertionError("sohbet indirilmemeli")) as sohbet, \
             mock.patch.object(self.kk, "katman", side_effect=AssertionError("katman çağrılmamalı")):
            vod, sonuc = self.yk.analiz_komutu("kick:finished", self.dizin, {"yayincilar": []})
        return sonuc, sohbet, yol, once

    def test_biten_kick_vod_analiz_edilmis_ya_da_islenmis_sayilmaz(self):
        for onbellek in (False, True):
            with self.subTest(onbellek=onbellek):
                sonuc, sohbet, yol, once = self._analiz(True, onbellek)
                self.assertEqual((sonuc["klipler"], sonuc["konusma"]["durum"]), ([], self.kk.BUYUK_MODEL_VOD_DURUMU))
                self.assertEqual(sohbet.call_count, 0)
                self.assertNotIn("kick:finished", self.yk.durum_oku(self.dizin)["vod"])
                self.assertEqual(yol.read_bytes() if onbellek else yol.exists(), once if onbellek else False)

    def test_kes_komutu_kapali_yolu_hata_olarak_raporlar(self):
        vayar = {**self.yk.AYAR_VARSAYILAN, "konusma": True}
        with mock.patch.object(self.bm, "komixi_etkin_mi", return_value=True), \
             mock.patch.object(self.yk, "vod_hazirla", side_effect=lambda *a, **k: (dict(self.VOD), vayar)), \
             mock.patch.object(self.yk, "oyun_suzgeci", return_value=(True, None)), \
             mock.patch.object(self.yk, "sohbet_al", side_effect=AssertionError("sohbet indirilmemeli")):
            with self.assertRaisesRegex(self.yk.KlipHatasi, "canlı"):
                list(self.yk.kes_komutu("kick:finished", self.dizin, {"yayincilar": []}))
        self.assertNotIn("kick:finished", self.yk.durum_oku(self.dizin)["vod"])

    def _tara(self, etkin):
        yayinci = {"ad": "Eray", "kanal": "eray", "platform": "kick", "etkin": True,
                   "ayar": {**self.yk.AYAR_VARSAYILAN, "son_gun": 3}}
        v = {"canli": False, "baslangic_epoch": 1_700_000_000, "anahtar": "kick:finished", "tarih": "2026-12-15",
             "sure_sn": 600.0, "oyun": "CS2", "baslik": "CS2", "vod_url": "https://kick.example/v", "kategoriler": ["CS2"]}
        bos = {"yeni": [], "atlanan_islenmis": [], "youtube_atlanan": [], "youtube_kanallar": [], "hata": []}
        with mock.patch.object(self.bm, "komixi_etkin_mi", return_value=etkin), \
             mock.patch.object(self.yk, "kick_vodlar", return_value=[v]), \
             mock.patch.object(self.yk, "oyun_suzgeci", return_value=(True, None)), \
             mock.patch.object(self.yk.klip_youtube, "tara", return_value=bos):
            return self.yk.tara({"yayincilar": [yayinci]}, self.dizin, simdi=1_700_000_000 + 3600)

    def test_tarama_buyuk_modelde_biten_kick_vodunu_kuyruga_almaz(self):
        rapor = self._tara(True)
        self.assertEqual(rapor["yeni"], [])
        self.assertEqual(rapor["desteksiz"], [{"yayinci": "Eray", "platform": "kick", "anahtar": "kick:finished",
                                               "neden": self.kk.BUYUK_MODEL_CANLI_DISI}])

    def test_tarama_anahtar_kapaliyken_kick_vodu_eskisi_gibi_yeni(self):
        rapor = self._tara(False)
        self.assertEqual([v["anahtar"] for v in rapor["yeni"]], ["kick:finished"])
        self.assertEqual(rapor["desteksiz"], [])


import test_v4_e as v4e  # noqa: E402


class C01HizaliKlipSonJuri(v4e.Render):
    """Taban `test_f1_hizali_klip_juride_son_dosya_bekletmesine_dusmez`in v4 karşılığı (heyet-1 C01, A/E-08): ses hizası
    kesimi −4 sn kaydırır; gerçek `klip_kes` → R → F kenarı → `klip_juri.buyuk_model_denetle` → v4 hattı. Taban testin
    üç koşulu (neden ≠ son_dosya_dogrulanamadi, Neon oyu kanıtlı, onay) gerçek kanıt zinciriyle korunur."""

    BAS_REF = {"dosya": "bas.wav", "hedef_bas_sn": 100, "bas_sn": 0}
    IKINCI = {"puan": 7.0, "onay": True, "alinti": "Abi kendi bombama öldüm ya.", "espri_sn": 108.0,
              "kurulum_alintisi": "Bak şimdi profesyonel atış geliyor.", "kurulum_sn": 96.5,
              "gorsel_komedi": False, "gorsel_olaylar": [], "gerekce": "ikinci"}

    def kes_hizali(self, klip):
        hiza = [{"ofset_sn": o, "korelasyon": 0.99} for o in (4.0, 0.0)]
        with mock.patch.object(yk_.klip_konusma, "dalga_hizasi", side_effect=hiza):
            return self.kes(klip)

    def juri(self, paket):
        return kj_.buyuk_model_denetle(paket, mp4_yolu=self.hedef, ayar={"juri_min_puan": 4},
                                       clip_id=kbh_.kimlik(self.hedef))

    def test_hizali_klip_son_juride_son_dosya_bekletmesine_dusmez(self):
        klip = {**v4e.tkb._ornek_paket(), "konusma_ses_referansi": dict(self.BAS_REF)}
        bilgi = self.kes_hizali(klip)
        self.yanit["astra"] = dict(self.IKINCI)    # taban testteki ikinci görüş: hizalı saatlerde aynı alıntılar
        self.assertEqual((bilgi["ses_hizasi"]["kaydirma_sn"], klip["klip_baslangic_sn"]), (-4.0, 96.0))
        sonuc = self.juri(klip)
        self.assertNotEqual(sonuc.get("neden"), "son_dosya_dogrulanamadi", sonuc)
        neon = sonuc["koltuklar"]["neon"]
        self.assertIs(kj_._neon_oy_dogrula(neon, sonuc["paket"], 4)["kanitli"], True, neon)
        self.assertEqual((neon["kurulum_sn"], neon["espri_sn"]), (96.5, 108.0))      # oy dökümle aynı saatte
        self.assertEqual((sonuc["onay"], sonuc["neden"], sonuc["medya_sha256"]),
                         (True, "kanitli_juri", v4e._sha(self.hedef.read_bytes())))
        # Hizalama paketin saatlerini kaydırdığı için metin özeti değişir; I2 gereği ham R incelemesi F'de yeniden
        # kullanılmaz ve Neon F'yi kaydırılmış paketle bir kez daha inceler. Son iki çağrı F'nin jürisidir; Astra tek.
        self.assertEqual(self.cagrilar, ["gemini", "gemini", "codex"])

    def test_kaydirilmis_kanit_onaylanmaz(self):
        """Negatif kontrol: döküm eski (hizasız) saate geri itilirse aynı oy kanıtsız kalır, klip onaylanmaz."""
        klip = {**v4e.tkb._ornek_paket(), "konusma_ses_referansi": dict(self.BAS_REF)}
        self.kes_hizali(klip)
        self.yanit["astra"] = dict(self.IKINCI)
        kayik = {**klip, "dokum_cumleleri": [{**c, "bas": c["bas"] + 4.0, "bit": c["bit"] + 4.0}
                                             for c in klip["dokum_cumleleri"]]}
        sonuc = self.juri(kayik)
        self.assertIsNot(sonuc["onay"], True, sonuc)
        neon = (sonuc.get("koltuklar") or {}).get("neon")
        if neon is not None:
            self.assertIsNot(kj_._neon_oy_dogrula(neon, sonuc["paket"], 4)["kanitli"], True)
        self.assertNotIn("codex", self.cagrilar)   # ikinci görüş yalnız kanıtlı ilk koltuk için istenir


for _ad in [n for n in dir(v4e.Render) if n.startswith("test_")]:
    setattr(C01HizaliKlipSonJuri, _ad, None)
yk_, kj_, kbh_ = v4e.yk, v4e.kj, v4e.kbh


# ------------------------------------------------------------------ heyet-1 C02: tutulan okuyucu tutamacı
import os as _os  # noqa: E402
import tempfile as _tempfile  # noqa: E402
import threading as _threading  # noqa: E402

import klip_manifest as km_  # noqa: E402
import klip_sosyal as ks_  # noqa: E402
import v4_fikstur as fx_  # noqa: E402


@unittest.skipUnless(_os.name == "nt", "okuyucu tutamacının yeniden adlandırmayı engellemesi Windows'a özgü")
class C02TutulanTutamac(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(_tempfile.mkdtemp(prefix="v4c02-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.yol = self.tmp / "klipler.json"
        self.yol.write_bytes(ks_.e_json({**fx_.manifest({"d0": fx_.kucuk_oge("derleme", "d0")}), "rev": 5}).encode("utf-8"))

    def artir(self):
        return km_.guncelle("d0", lambda o: ({**o, "sayac": o.get("sayac", 0) + 1}, "ok"), yol=self.yol)

    def durum(self):
        m = km_.oku(self.yol)
        return m["rev"], m["ogeler"]["d0"].get("sayac", 0), sorted(p.name for p in self.tmp.iterdir() if p.suffix == ".tmp")

    def test_sinirli_sure_tutulan_tutamac_birakilinca_yazim_bir_kez_tamamlanir(self):
        tut = open(self.yol, "rb")                       # okuyucu: paylaşımlı silme izni yok → os.replace reddedilir
        zamanlayici = _threading.Timer(0.3, tut.close)
        zamanlayici.start()
        self.addCleanup(lambda: (zamanlayici.cancel(), tut.close()))
        self.assertEqual(self.artir(), "ok")
        self.assertTrue(tut.closed)                      # yazım gerçekten tutamaç kapanana dek bekledi
        self.assertEqual(self.durum(), (6, 1, []))

    def test_tekrar_suresi_tukenirse_dosya_degismez_ve_sonraki_yazim_tamamlanir(self):
        tut = open(self.yol, "rb")
        self.addCleanup(tut.close)
        once = self.yol.read_bytes()
        with mock.patch.object(bm_depo, "YAZMA_TEKRAR_SN", 0.2):
            with self.assertRaises(PermissionError):    # gürültülü ve geri alınabilir: çağıran bekletir, yutmaz
                self.artir()
        self.assertEqual((self.yol.read_bytes(), self.durum()), (once, (5, 0, [])))
        tut.close()
        self.assertEqual(self.artir(), "ok")
        self.assertEqual(self.durum(), (6, 1, []))


# ------------------------------------------------------------------ heyet-1 A/E-01: üretim hattında canlı saat
import datetime as _dt  # noqa: E402
import types as _types  # noqa: E402

import bm_sonuc as bs_  # noqa: E402


class _Saat:
    def __init__(self, t):
        self.t = float(t)

    def __call__(self):
        return self.t


class AE01CanliSaat(unittest.TestCase):
    T = 1797670800.0

    def setUp(self):
        self.tmp = pathlib.Path(_tempfile.mkdtemp(prefix="v4ae01-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.saat = _Saat(self.T)
        p = mock.patch.object(ks_, "buyuk_simdi", self.saat)
        p.start()
        self.addCleanup(p.stop)
        # üretim yolu: ortam() saatsiz çağrılır (klip_yayin.py: `ort = hat.ortam()` bir kez, tur boyunca)
        self.ort = kbh_.ortam(veri_dizin=self.tmp, manifest_yol=self.tmp / "klipler.json", b_ayar={}, anlik_kok=None)
        self.A = _types.SimpleNamespace(sha256="a" * 64)

    def kos(self, gecen, basari, asama="asama"):
        k = kbh_._Kos({"id": "saat"}, self.A, self.ort, {}, {}, {}, False)

        def is_(*_):
            self.saat.t = self.T + gecen                 # iş sürerken gerçek zaman ilerler
            return bs_.Sonuc.tamam(({"video": True}, None, [self.A.sha256])) if basari else bs_.Sonuc.gecici("yapay")
        s = kbh_._asama(k, asama, is_)
        kayit = bs_.oku(self.tmp)["kayitlar"][bs_.Kimlik("saat", self.A.sha256, asama, kbh_.KURAL_AD).anahtar]
        return s, kayit, k

    def test_suresi_dolan_talebin_basarisi_kabul_edilmez_ve_saklanmaz(self):
        s, kayit, k = self.kos(901, True)
        self.assertIsNot(s.durum, bs_.Durum.TAMAM)
        self.assertNotIn("asama", k.depo)
        self.assertNotIn("asama", kbh_._depo_oku(self.ort, "saat"))
        bitis = self.T + 240 + bs_.TALEP_EK_SN
        self.assertEqual((kayit["sayi"], kayit["son_epoch"], kayit["sonraki_epoch"]), (1, bitis, bitis + 900))

    def test_kisa_hatada_bekleme_hatanin_bittigi_andan_baslar(self):
        s, kayit, _ = self.kos(120, False)
        self.assertIs(s.durum, bs_.Durum.GECICI)
        self.assertEqual((kayit["son_epoch"] - self.T, kayit["sonraki_epoch"] - self.T, kayit["sayi"]), (120, 1020, 1))

    def test_suresi_icinde_basari_saklanir(self):
        s, kayit, k = self.kos(60, True)
        self.assertIs(s.durum, bs_.Durum.TAMAM)
        self.assertIn("asama", kbh_._depo_oku(self.ort, "saat"))
        self.assertEqual((kayit["sayi"], kayit["talep"]), (0, None))

    def test_reddedilen_bitis_basariyi_saklatmaz(self):
        with mock.patch.object(kbh_.bs, "deneme_bitir", return_value=False):
            s, _, k = self.kos(60, True)
        self.assertIsNot(s.durum, bs_.Durum.TAMAM)
        self.assertNotIn("asama", k.depo)
        self.assertNotIn("asama", kbh_._depo_oku(self.ort, "saat"))

    def test_gece_yarisini_gecen_gonderim_canli_saati_gorur(self):
        tz = _dt.timezone(_dt.timedelta(hours=3))
        self.saat.t = self.T = _dt.datetime(2026, 12, 20, 23, 59, 30, tzinfo=tz).timestamp()
        self.ort = kbh_.ortam(veri_dizin=self.tmp, manifest_yol=self.tmp / "klipler.json", b_ayar={}, anlik_kok=None)
        k = kbh_._Kos({"id": "saat"}, self.A, self.ort, {}, {}, {}, False)
        goren = {}

        def is_(kk_, g):
            self.saat.t = self.T + 60                    # İstanbul'da ertesi gün
            goren["gonderim"] = bs_._an(g.simdi)
            with mock.patch.object(kbh_.bm, "cagir", side_effect=lambda *a, **kw: goren.setdefault("cagir", kw["simdi"])):
                kk_.cagir("inceleme", "istem", g)
            return bs_.Sonuc.gecici("yapay")
        kbh_._asama(k, "asama", is_, ("neon",))
        self.assertEqual(goren, {"gonderim": self.T + 60, "cagir": self.T + 60})


# ------------------------------------------------------------------ heyet-1 A/E-04: kök ya da ata kavşağı
import subprocess as _subprocess  # noqa: E402
import time as _time  # noqa: E402

import bm_anlik as ba_  # noqa: E402


@unittest.skipUnless(_os.name == "nt", "mklink /J Windows'a özgü")
class AE04KokKavsagi(unittest.TestCase):
    D = "a" * 64

    def setUp(self):
        self.p = pathlib.Path(_tempfile.mkdtemp(prefix="v4ae04-"))
        self.addCleanup(self.temizle_tmp)

    def temizle_tmp(self):
        for j in sorted(self.p.rglob("*"), key=lambda x: -len(x.parts)):
            if j.is_junction():
                _os.rmdir(j)                              # kavşak kaldırılır, hedefine dokunulmaz
        __import__("shutil").rmtree(self.p, ignore_errors=True)

    def kavsak(self, bag, hedef):
        r = _subprocess.run(["cmd", "/c", "mklink", "/J", str(bag), str(hedef)], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def asil(self, dizin):
        (dizin / "aa").mkdir(parents=True)
        f = dizin / "aa" / f"{self.D}.mp4"
        f.write_bytes(b"asil kaynak")
        z = f.with_suffix(".iz")
        z.write_bytes(b"")
        eski = _time.time() - 40 * 86400
        _os.utime(z, (eski, eski))
        return f

    def test_kok_kavsagi_alimi_ve_temizligi_reddeder(self):
        f = self.asil(self.p / "kaynak")
        kok = self.p / "depo"
        self.kavsak(kok, self.p / "kaynak")
        self.assertFalse(ba_._kok_uygun(kok))
        r = ba_.temizle(set(), simdi=_time.time(), kok=kok)
        self.assertEqual((r["atlandi"], r["silinen"], f.exists()), (True, [], True))
        g = self.p / "girdi.mp4"
        g.write_bytes(b"canli")
        self.assertIsNot(ba_.al(g, kok=kok, simdi=_time.time()).durum, bs_.Durum.TAMAM)
        self.assertEqual(sorted(x.name for x in (self.p / "kaynak").iterdir()), ["aa"])

    def test_ata_kavsagi_temizligi_reddeder(self):
        f = self.asil(self.p / "gercek" / "depo")
        self.kavsak(self.p / "bag", self.p / "gercek")
        kok = self.p / "bag" / "depo"
        self.assertFalse(ba_._kok_uygun(kok))
        r = ba_.temizle(set(), simdi=_time.time(), kok=kok)
        self.assertEqual((r["atlandi"], r["silinen"], f.exists()), (True, [], True))

    def test_tarama_sonrasi_kavsaga_donen_alt_dizinde_silmez(self):
        asil = self.asil(self.p / "kaynak")
        kok = self.p / "depo"
        self.asil(kok)
        gercek_tara = ba_._tara

        def tara_sonra_degistir(k):
            sonuc = gercek_tara(k)
            (kok / "aa").rename(kok / "aa-eski")            # silme sınırından önce alt dizin kavşakla değişir
            self.kavsak(kok / "aa", self.p / "kaynak" / "aa")
            return sonuc
        with mock.patch.object(ba_, "_tara", tara_sonra_degistir):
            r = ba_.temizle(set(), simdi=_time.time(), kok=kok)
        self.assertTrue(asil.exists())
        self.assertEqual(r["silinen"], [])


# ------------------------------------------------------------------ heyet-1 A/E-06: arıza gerçek kalıcı dikişte
import builtins as _builtins  # noqa: E402
import errno as _errno  # noqa: E402
import json as _json  # noqa: E402
import sys as _sys  # noqa: E402

import bm_defter as bd_  # noqa: E402
import test_v4_l as l_  # noqa: E402

DIKISLER = ("yazma", "fsync", "degistir")


def _enospc():
    return OSError(_errno.ENOSPC, "No space left on device")


def _dikis_arizasi(dikis):
    """`bm_depo.yaz_atomik` içindeki gerçek dikişte ENOSPC: geçici dosyaya yazma, fsync ya da yer değiştirme."""
    if dikis == "fsync":
        return mock.patch.object(bm_depo.os, "fsync", side_effect=_enospc())
    if dikis == "degistir":
        return mock.patch.object(bm_depo, "degistir", side_effect=_enospc())
    gercek = _builtins.open

    class _Dolu:
        def __init__(s, dosya):
            s.f = dosya

        def __enter__(s):
            return s

        def __exit__(s, *_):
            s.f.close()

        def write(s, _b):
            raise _enospc()
    return mock.patch.object(_builtins, "open", lambda *a, **kw: _Dolu(gercek(*a, **kw)))


def _kinci_yazimda(k, dikis, yazilan, hedef=None):
    """k'ıncı kalıcı yazımda (ya da `hedef` adlı dosyanın her yazımında) `dikis` arızası."""
    asil = bm_depo.yaz_atomik

    def yaz(yol, veri):
        yazilan.append(pathlib.Path(yol).name)
        if (pathlib.Path(yol).name != hedef) if hedef else (len(yazilan) != k):
            return asil(yol, veri)
        with _dikis_arizasi(dikis):
            return asil(yol, veri)
    return mock.patch.object(bm_depo, "yaz_atomik", yaz)


class AE06AsamaDiskDolu(unittest.TestCase):
    """aşama çağrısı × disk dolu, gerçek dikişte (§8.4): KALICI yok, oy yazılmaz, deneme F4'e uyar, dörtte TIKANDI."""
    T = 1797670800.0

    def setUp(self):
        self.saat = _Saat(self.T)
        p = mock.patch.object(ks_, "buyuk_simdi", self.saat)
        p.start()
        self.addCleanup(p.stop)
        self.A = _types.SimpleNamespace(sha256="a" * 64)
        self.hazirla()

    def hazirla(self):
        self.tmp = pathlib.Path(_tempfile.mkdtemp(prefix="v4ae06-"))
        self.addCleanup(lambda t=self.tmp: __import__("shutil").rmtree(t, ignore_errors=True))
        self.ort = kbh_.ortam(veri_dizin=self.tmp, manifest_yol=self.tmp / "klipler.json", b_ayar={}, anlik_kok=None)

    def kos(self, cagrilar):
        k = kbh_._Kos({"id": "c"}, self.A, self.ort, {}, {}, {}, False)

        def is_(*_):
            cagrilar.append(self.saat.t)
            return bs_.Sonuc.tamam(({"video": True}, None, [self.A.sha256]))
        return kbh_._asama(k, "asama", is_)

    def kayit(self):
        return bs_.oku(self.tmp)["kayitlar"][bs_.Kimlik("c", self.A.sha256, "asama", kbh_.KURAL_AD).anahtar]

    def artik(self):
        return sorted(p.name for p in self.tmp.rglob("*.tmp"))

    def test_her_yazimin_her_dikisinde_kalici_yok_oy_yok_yeniden_kosu_bir_kez_tamamlar(self):
        temiz = []
        with _kinci_yazimda(0, "fsync", temiz):
            self.assertIs(self.kos([]).durum, bs_.Durum.TAMAM)
        self.assertEqual(len(temiz), 5, temiz)                 # talep (iz+depo), aşama deposu, bitiş (iz+depo)
        for k in range(1, len(temiz) + 1):
            for dikis in DIKISLER:
                with self.subTest(yazma=k, dosya=temiz[k - 1], dikis=dikis):
                    self.hazirla()
                    self.saat.t = self.T
                    cagrilar, yazilan = [], []
                    with _kinci_yazimda(k, dikis, yazilan):
                        s = self.kos(cagrilar)
                    self.assertIs(s.durum, bs_.Durum.GECICI, s)
                    self.assertLessEqual(len(cagrilar), 1)
                    self.assertNotIn("asama", kbh_._depo_oku(self.ort, "c"))
                    self.assertEqual(self.artik(), [])
                    self.saat.t = self.T + 240 + bs_.TALEP_EK_SN + 14400 + 1
                    self.assertIs(self.kos(cagrilar).durum, bs_.Durum.TAMAM)      # yeniden koşu tamamlar
                    self.assertLessEqual(len(cagrilar), 2)
                    self.assertIn("asama", kbh_._depo_oku(self.ort, "c"))
                    self.assertEqual((self.kayit()["sayi"], self.kayit()["talep"]), (0, None))

    def test_surekli_depo_dolulugu_sayili_dorduncu_hatada_tikanir(self):
        cagrilar, yazilan = [], []
        hedef = kbh_._depo_yol(self.ort, "c").name
        with _kinci_yazimda(None, "fsync", yazilan, hedef=hedef):
            for _ in range(6):
                s = self.kos(cagrilar)
                self.assertIs(s.durum, bs_.Durum.GECICI, s)
                self.saat.t += 240 + bs_.TALEP_EK_SN + 14400 + 1
        self.assertEqual(len(cagrilar), bs_.DENEME_TAVANI)       # gönderim sınırsız tekrarlanmaz
        self.assertEqual((s.neden, self.kayit()["sayi"]), ("tikandi", bs_.DENEME_TAVANI))
        self.assertEqual([t["asama"] for t in bs_.tikananlar(veri_dizin=self.tmp)], ["asama"])
        self.assertNotIn("asama", kbh_._depo_oku(self.ort, "c"))
        self.assertEqual(self.artik(), [])


    def test_suresi_dolan_basari_asama_deposuna_hic_yazilmaz(self):
        yazilan = []
        k = kbh_._Kos({"id": "c"}, self.A, self.ort, {}, {}, {}, False)

        def is_(*_):
            self.saat.t = self.T + 240 + bs_.TALEP_EK_SN + 1          # iş talebin süresini aştı
            return bs_.Sonuc.tamam(({"video": True}, None, [self.A.sha256]))
        with _kinci_yazimda(0, "fsync", yazilan):
            s = kbh_._asama(k, "asama", is_)
        self.assertIsNot(s.durum, bs_.Durum.TAMAM)
        self.assertNotIn(kbh_._depo_yol(self.ort, "c").name, yazilan)   # geri alma gerekmeden: hiç yazılmaz


class AE06GecisDiskDolu(l_.TL10GecisCiti):
    """geçiş × disk dolu, gerçek dikişte: k'ıncı yazım ENOSPC ile düşer; asla açık değil, yeniden koşu tamamlar."""

    def test_her_yazimin_her_dikisinde_disk_dolu_acik_degil_yeniden_kosu_tamamlar(self):
        sira = ["butce.json", bd_.DEFTER_AD, bd_.IZ_AD]
        for k in (1, 2, 3):
            for dikis in DIKISLER:
                with self.subTest(yazma=k, dikis=dikis):
                    self.ham_yaz({bd_.DEFTER_AD: None, bd_.IZ_AD: None, "butce.json": None})
                    self.M.write_bytes(_json.dumps(self._v1(2)).encode("utf-8"))
                    once, yazilan = self.ham(), []
                    with _kinci_yazimda(k, dikis, yazilan), self.assertRaises(OSError) as h_:
                        self.kur()
                    self.assertEqual(h_.exception.errno, _errno.ENOSPC)
                    self.assertEqual(yazilan, sira[:k])
                    yarim = self.ham()
                    self.assertEqual(yarim[sira[k - 1]], once[sira[k - 1]], "düşen yazım hedefi değiştirdi")
                    self.assertEqual(sorted(p.name for p in self.vd.rglob("*.tmp")), [])
                    self.assertNotEqual(self.durum(), "acik")
                    if k > 1:
                        self.hic_hak_yok(f"{k}. yazım disk dolu", simdi=l_.T0 + 60)
                    self.kur()                                                   # yeniden koşu tamamlar
                    for ad in sira[:k - 1]:
                        self.assertEqual(self.ham()[ad], yarim[ad], f"yeniden koşu var olan {ad} dosyasını yeniden yazdı")
                    self.assertEqual((self.defter()["toplam"]["neon"], self.durum()), (2, "acik"))
                    self.doldur(4)
                    self.assertFalse(self.izin(), "aktarılan 2 + 4 = 6: yedinci hak verildi")


for _ad in [a for a in dir(l_.TL10GecisCiti) if a.startswith("test_") and a not in AE06GecisDiskDolu.__dict__]:
    setattr(AE06GecisDiskDolu, _ad, None)

_OLDUR_MANIFEST = r"""
import os, pathlib, sys
sys.path.insert(0, sys.argv[1])
import bm_depo, klip_manifest as km
def olu(*_a, **_k):
    os._exit(9)
if sys.argv[3] == "fsync":
    os.fsync = olu
else:
    bm_depo.degistir = olu
km.guncelle("d0", lambda o: ({**o, "sayac": o.get("sayac", 0) + 1}, "ok"), yol=pathlib.Path(sys.argv[2]))
"""


class AE06ManifestYazimOlumu(C02TutulanTutamac):
    """manifest yazımı × süreç ölümü, yazımın ortasında (yer değiştirmeden önce): dosya eski ve geçerli kalır."""
    test_sinirli_sure_tutulan_tutamac_birakilinca_yazim_bir_kez_tamamlanir = None
    test_tekrar_suresi_tukenirse_dosya_degismez_ve_sonraki_yazim_tamamlanir = None

    def test_yazim_ortasinda_olum_eski_gecerli_dosya_birakir_sonraki_yazim_tamamlanir(self):
        for dikis in ("fsync", "degistir"):
            with self.subTest(dikis=dikis):
                once, (rev, sayac, _) = self.yol.read_bytes(), self.durum()
                r = _subprocess.run([_sys.executable, "-B", "-c", _OLDUR_MANIFEST, str(kbh_.ARACLAR if hasattr(
                    kbh_, "ARACLAR") else pathlib.Path(kbh_.__file__).parent), str(self.yol), dikis],
                    capture_output=True, text=True, timeout=120)
                self.assertEqual(r.returncode, 9, r.stderr[-300:])
                self.assertEqual(self.yol.read_bytes(), once)              # yarım yazım görünmez
                self.assertEqual(self.durum()[:2], (rev, sayac))           # sıkı okuma geçer
                self.assertEqual(self.artir(), "ok")                       # kilit ölümle bırakıldı
                self.assertEqual(self.durum()[:2], (rev + 1, sayac + 1))


# ----------------------------------------------------------------------------------------- A/E-10 (heyet-1)
import defter_gonder as dg  # noqa: E402
import subprocess as _sp  # noqa: E402
import copy  # noqa: E402


class AE10DefterNesil(unittest.TestCase):
    """Üretimdeki geri-bağlama taşıyıcısı (iş akışı commit'i + defter_gonder.gonder) gerçek yerel git ile: CI bağlantıyı
    yazarken bilgisayar aynı kaydı yeniden onaylarsa eski neslin bağlantısı yeni onaya metin birleştirmesiyle yapışmamalı
    (O2/X2); başka kayıttaki eşzamanlı değişiklik korunur, zorlamasız itilir, rev tekdüze artar."""
    URL = "https://www.youtube.com/shorts/YT-gen1"

    def g(self, d, *a):
        return _sp.run(["git", "-C", str(d), *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()

    def setUp(self):
        self.tmp = pathlib.Path(__import__("tempfile").mkdtemp(prefix="ae10-"))
        self.addCleanup(lambda t=self.tmp: __import__("shutil").rmtree(t, ignore_errors=True))
        for ad, deger in (("BEKLEMELER", (0, 0, 0, 0, 0)), ("_hata_notu", lambda m: self.notlar.append(m))):
            p = mock.patch.object(dg, ad, deger); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(dg.time, "sleep", lambda s: None); p.start(); self.addCleanup(p.stop)
        self.notlar = []

    def kur(self, ayar):
        o = self.tmp / "origin.git"
        _sp.run(["git", "init", "-q", "--bare", "-b", "main", str(o)], check=True)
        pc = self.tmp / "pc"
        _sp.run(["git", "init", "-q", "-b", "main", str(pc)], check=True)
        for d in (pc,):
            for k, v in (("core.autocrlf", "false"), ("user.name", "p"), ("user.email", "p@x"), ("commit.gpgsign", "false")):
                self.g(d, "config", k, v)
        (pc / "data").mkdir(); (pc / "sosyal").mkdir()
        m = ks.bos_manifest(); m["ogeler"] = {"k4": fx_.oge4(), "diger": fx_.kucuk_oge(kimlik="diger")}; m["rev"] = 1
        (pc / "data/klipler.json").write_bytes(ks.e_json(m).encode())
        (pc / "sosyal/gonderilenler.json").write_text("{}\n", encoding="utf-8")
        if ayar is not None:
            (pc / "sosyal/ayarlar.json").write_text(ayar, encoding="utf-8")
        self.g(pc, "add", "-A"); self.g(pc, "commit", "-qm", "taban")
        self.g(pc, "remote", "add", "origin", str(o)); self.g(pc, "push", "-q", "origin", "main")
        ci = self.tmp / "ci"
        _sp.run(["git", "clone", "-q", str(o), str(ci)], check=True, capture_output=True)
        for k, v in (("core.autocrlf", "false"), ("user.name", "c"), ("user.email", "c@x"), ("commit.gpgsign", "false")):
            self.g(ci, "config", k, v)
        # CI: üretim yazıcısıyla nesil 1'e bağlar, iş akışı gibi yalnız bu dosyaları ekleyip commitler
        self.assertTrue(km.baglanti_yaz(ci / "data/klipler.json", "k4", "youtube", self.URL, niyet=ko.niyet_kimligi(fx_.oge4())))
        (ci / "sosyal/gonderilenler.json").write_text(json.dumps({"yt|k4": {"durum": "tamam", "url": self.URL, "id": "k4"}}) + "\n")
        self.g(ci, "add", "sosyal/gonderilenler.json", "data/klipler.json"); self.g(ci, "commit", "-qm", "sosyal: gönderi kaydı")
        return o, pc, ci

    def pc_degis(self, pc, oge_id, fn):
        km.guncelle(oge_id, fn, yol=pc / "data/klipler.json")
        self.g(pc, "add", "data/klipler.json"); self.g(pc, "commit", "-qm", "pc"); self.g(pc, "push", "-q", "origin", "main")
        return self.g(pc, "rev-parse", "HEAD")

    def ana(self, o):
        return json.loads(self.g(o, "show", "main:data/klipler.json"))

    @staticmethod
    def yeniden_onay(e):
        e = copy.deepcopy(e); e["onay"]["nesil"] = 2; e["metin"] = {**(e.get("metin") or {}), "baslik": "Yeni"}
        return e, True

    def test_yeniden_onayda_eski_nesil_baglantisi_yapismaz(self):
        o, pc, ci = self.kur('{"buyuk_model": {"komixi_etkin": true}}\n')
        self.pc_degis(pc, "k4", self.yeniden_onay)
        self.assertEqual(dg.gonder(ci, "t1"), 0)
        k4 = self.ana(o)["ogeler"]["k4"]
        self.assertEqual(k4["onay"]["nesil"], 2)
        self.assertIsNone(k4.get("youtube"))                                   # gen-1 adresi gen-2 onayına yapışmadı
        self.assertIn(self.URL, [s.get("url") for s in k4["buyuk"]["sahipsiz_video"]])   # yüklenen video kaybolmadı
        self.assertEqual(self.ana(o)["rev"], 3)                                 # 1 → pc 2 → yeniden uygulama 3
        self.assertEqual(json.loads(self.g(o, "show", "main:sosyal/gonderilenler.json"))["yt|k4"]["durum"], "tamam")
        self.assertTrue(any("onay nesli" in n and self.URL in n for n in self.notlar), self.notlar)

    def test_baska_kayit_degisirse_ikisi_de_korunur_zorlamasiz(self):
        o, pc, ci = self.kur('{"buyuk_model": {"komixi_etkin": true}}\n')
        pc_bas = self.pc_degis(pc, "diger", lambda e: ({**e, "sure": 41.0}, True))
        self.assertEqual(dg.gonder(ci, "t1"), 0)
        son = self.ana(o)
        self.assertEqual(son["ogeler"]["k4"]["youtube"], self.URL)
        self.assertEqual(son["ogeler"]["k4"]["buyuk"]["baglanti_nesil"], 1)
        self.assertEqual(son["ogeler"]["diger"]["sure"], 41.0)
        self.assertEqual(son["rev"], 3)
        _sp.run(["git", "-C", str(o), "merge-base", "--is-ancestor", pc_bas, "main"], check=True)   # zorlamasız
        self.assertEqual(self.g(o, "for-each-ref", "refs/heads/sosyal-defter-bekleyen/"), "")

    def test_ayar_okunamazsa_guvenli_yol(self):
        o, pc, ci = self.kur('{"buyuk_model": {"komixi_etkin": "evet"}}\n')   # belirsiz anahtar
        self.pc_degis(pc, "k4", self.yeniden_onay)
        self.assertEqual(dg.gonder(ci, "t1"), 0)
        self.assertIsNone(self.ana(o)["ogeler"]["k4"].get("youtube"))

    def test_anahtar_kapaliyken_eski_tasiyici_aynen(self):
        o, pc, ci = self.kur('{"buyuk_model": {"komixi_etkin": false}}\n')
        self.pc_degis(pc, "diger", lambda e: ({**e, "sure": 41.0}, True))
        with mock.patch.object(dg, "_ana_dala_gonder", wraps=dg._ana_dala_gonder) as eski:
            self.assertEqual(dg.gonder(ci, "t1"), 0)
        eski.assert_called_once_with(ci)
        self.assertEqual(self.ana(o)["ogeler"]["k4"]["youtube"], self.URL)

    def test_defter_cakisinca_yedek_dal_baglantiyi_tasir(self):
        o, pc, ci = self.kur('{"buyuk_model": {"komixi_etkin": true}}\n')
        (pc / "sosyal/gonderilenler.json").write_text('{"baska": {"durum": "tamam"}}\n', encoding="utf-8")
        self.g(pc, "commit", "-qam", "pc defter"); self.g(pc, "push", "-q", "origin", "main")
        self.assertEqual(dg.gonder(ci, "t1"), 1)                               # metin çakışması: yedek dal
        dal = self.g(o, "for-each-ref", "--format=%(refname:short)", "refs/heads/sosyal-defter-bekleyen/")
        self.assertTrue(dal)
        yedek = json.loads(self.g(o, "show", f"{dal}:data/klipler.json"))
        self.assertEqual(yedek["ogeler"]["k4"]["youtube"], self.URL)
