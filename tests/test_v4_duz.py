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
