"""neon-astra v4 adım 7: `cagir` tutamaç girdileri (K1, M9 dikişi), `klip_kanit` kenarları ve aşama kayıtları (I2).

T-K1, T-M9 (ilk koşu), T-M9-raw (dikiş satırları), T-I2, T-I2-early, B7 (adım 7 payı).
Hiçbir test gerçek model CLI'ı çalıştırmaz: `subprocess.run` ve yalıtılmış Gemini evi sahteyle değiştirilir.
"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import pathlib
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_anlik as ba  # noqa: E402
import bm_sonuc as bs  # noqa: E402
import buyuk_model as bm  # noqa: E402
import gunluk_ozet as go  # noqa: E402
import klip_kanit as kk  # noqa: E402
import klip_kanit_oku as kko  # noqa: E402
import test_v4_da as da  # noqa: E402
import test_v4_f as f  # noqa: E402
import v4_fikstur as fx  # noqa: E402
import yaris_duzenegi as yd  # noqa: E402

T0 = f.T0
PNG = b"\x89PNG\r\n\x1a\n" + b"v4-adim7-gorsel" * 200


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


class _Taban(da._CagirDA):
    def setUp(self):
        super().setUp()
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="v4k-"))
        self.addCleanup(yd._serbest_sil if hasattr(yd, "_serbest_sil") else _sil, self.tmp)
        y = mock.patch.object(ba, "_bos_alan", lambda kok: 1 << 50)
        y.start()
        self.addCleanup(y.stop)
        self.depo = self.tmp / "depo"

    def dosya(self, ad, veri=PNG):
        p = self.tmp / ad
        p.write_bytes(veri)
        return p

    def anlik(self, ad="a.png", veri=PNG):
        s = ba.al(self.dosya(ad, veri), kok=self.depo)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        return s.deger

    def kanit(self, ebeveyn, ad="vekil.png", veri=PNG + b"vekil"):
        p = self.dosya(ad, veri)
        return kk.Kanit(p, _sha(veri), "vekil", ebeveyn.sha256, "vekil_480", 1, (15,))

    def duz(self, davranis, **ek):
        """Kancasız (hak talepsiz) çağrı: K1'i `gonderim` kuralından bağımsız ölçer."""
        return bm.cagir("juri", "puanla", sema=f.SEMA, ayar=f.AYAR, veri_dizin=self.vd, simdi=T0, retry_bekle_sn=0,
                        calistirici=self.calistirici(davranis), **ek)

    def onbellek(self):
        d = self.vd / "onbellek"
        return {p.name: p.read_bytes() for p in sorted(d.iterdir())} if d.is_dir() else {}


def _sil(yol):
    import os
    import shutil
    import stat

    def ac(fn, p, _):
        os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
        fn(p)
    shutil.rmtree(yol, onerror=ac)


class TK1(_Taban):
    """T-K1 — tutamaçlı çağrı yanıt önbelleğini okumaz, yazmaz; yol çağıranların önbelleği bayt bayt aynı kalır."""

    def test_tutamacli_cagri_onbellegi_okumaz_yazmaz_yol_onbellegi_ayni_kalir(self):
        yol = self.dosya("yol.png")
        a = self.anlik()                                            # aynı baytlar: içerik anahtarı çakışabilir
        self.duz(f._tamam, gorseller=[yol])                         # yol çağıranı önbelleği doldurur
        once = self.onbellek()
        self.assertEqual(len(once), 1)
        r = self.duz(f._tamam, gorseller=[a], onbellek=True)
        self.assertIs(r["onbellek"], False)                          # M-14: okumaz
        self.assertEqual(self.cagrilar, ["gemini", "gemini"])
        self.assertEqual(self.onbellek(), once)                      # M-14: yazmaz, başkasınınkine dokunmaz
        r = self.duz(f._tamam, gorseller=[a], onbellek=True)
        self.assertEqual((r["onbellek"], len(self.cagrilar)), (False, 3))
        self.assertIs(self.duz(f._tamam, gorseller=[yol])["onbellek"], True)   # yol çağıranı hâlâ önbellekten okur
        self.assertEqual(self.onbellek(), once)

    def test_bos_onbellekte_tutamacli_cagri_dosya_birakmaz(self):
        a = self.anlik()
        k = self.kanit(a)
        self.duz(f._tamam, gorseller=[a, k], onbellek=True)
        self.assertEqual(self.onbellek(), {})


class TM9(_Taban):
    """T-M9 (ilk koşu) — süreçten çıkan baytların özeti son dikişte alınır ve beklenen kenarla karşılaştırılır."""

    def test_tutamac_depo_yolundan_gonderilir_ozetler_sonucla_doner(self):
        a = self.anlik()
        k = self.kanit(a)
        gorulen = []

        def sahte(**kw):
            gorulen.extend(kw["gorseller"])
            return f._tamam()

        _, kanca = self.kanca(f.kimlik())
        r = self.cagri(sahte, kanca, gorseller=[a, k], yedek_izin=False)
        self.assertEqual([pathlib.Path(p) for p in gorulen], [pathlib.Path(a.yol), pathlib.Path(k.yol)])
        self.assertEqual(r.get("gonderilen_ozetler"), [a.sha256, k.sha256])
        self.assertEqual(self.defter()["toplam"]["neon"], 1)

    def test_yol_cagiraninin_sonucu_degismez(self):
        r = self.duz(f._tamam, gorseller=[self.dosya("yol.png")], onbellek=False)
        self.assertEqual(set(r), {"veri", "model", "saglayici", "onbellek", "sure_sn", "degraded", "yonlendirildi", "meta"})

    def test_bozuk_kanit_dikiste_reddedilir_gonderim_ve_butce_iade(self):
        a = self.anlik()
        k = self.kanit(a)
        pathlib.Path(k.yol).write_bytes(PNG + b"baska-baytlar")
        _, kanca = self.kanca(f.kimlik())
        with self.assertRaises(ba.AnlikBozuldu):
            self.cagri(f._tamam, kanca, gorseller=[a, k])            # yedek açık: yine de başka sağlayıcıya düşmez
        self.assertEqual(self.cagrilar, [])
        self.assertEqual((self.defter()["toplam"], self.defter()["acik"]), ({"neon": 0, "astra": 0}, {}))
        self.assertEqual(kanca.alinan, [("neon", True)])
        self.assertEqual([(s, i) for s, i, _ in kanca.geri_verilen], [("neon", True)])

    def test_bozuk_depo_girdisi_gonderimden_once_reddedilir(self):
        a = self.anlik()
        yd._girdi_kalici_degis(a.yol)
        _, kanca = self.kanca(f.kimlik())
        with self.assertRaises(ba.AnlikBozuldu):
            self.cagri(f._tamam, kanca, gorseller=[a])
        self.assertEqual((self.cagrilar, kanca.alinan), ([], []))

    def test_gonderim_sirasinda_degisen_girdi_sonucu_dusurur(self):
        a = self.anlik()

        def sahte(**kw):
            yd._girdi_kalici_degis(a.yol)
            return f._tamam()

        _, kanca = self.kanca(f.kimlik())
        with self.assertRaises(ba.AnlikBozuldu):
            self.cagri(sahte, kanca, gorseller=[a], yedek_izin=False)
        self.assertEqual(self.cagrilar, ["gemini"])
        self.assertEqual((self.defter()["toplam"]["neon"], self.defter()["acik"]), (1, {}))   # gönderildi: sayılır

    def test_yol_tutamac_karisimi_ve_sadece_ses_reddedilir(self):
        a = self.anlik()
        for ad, ek in (("karisik gorsel", {"gorseller": [a, self.dosya("yol.png")]}),
                       ("karisik medya", {"medya": self.dosya("m.png"), "gorseller": [a]}),
                       ("sadece ses", {"medya": [a], "sadece_ses": True})):
            with self.subTest(ad):
                _, kanca = self.kanca(f.kimlik(clip=ad))
                with self.assertRaises(bm.BuyukModelHatasi) as c:
                    self.cagri(f._tamam, kanca, **ek)
                self.assertNotIsInstance(c.exception, bm.BuyukModelEngelli)
                self.assertEqual((self.cagrilar, kanca.alinan), ([], []))

    def test_medya_tutamaci_medyayi_dusuren_yedege_gitmez(self):
        a = self.anlik()
        _, kanca = self.kanca(f.kimlik())
        with self.assertRaises(bm.BuyukModelYerelHata):
            self.cagri(f._gonderim_oncesi, kanca, medya=[a])         # yedek_izin varsayılanı açık
        self.assertEqual(self.cagrilar, ["gemini"])                   # Codex medyayı taşımaz: tutamaçla oraya düşülmez
        self.cagrilar.clear()
        _, kanca = self.kanca(f.kimlik(clip="vekil"))
        with self.assertRaises(bm.BuyukModelYerelHata):                # uzantısı video olmayan kanıt medyası da aynı
            self.cagri(f._gonderim_oncesi, kanca, medya=[self.kanit(a)])
        self.assertEqual(self.cagrilar, ["gemini"])
        _, kanca = self.kanca(f.kimlik(clip="astra"))
        with self.assertRaises(bm.BuyukModelHatasi):
            self.cagri(f._tamam, kanca, medya=[a], tercih="astra")
        self.assertEqual(self.cagrilar, ["gemini"])


class TM9Kosucu(_Taban):
    """T-M9 — gerçek CLI koşucularında dikiş, sürecin başlatılmasından hemen önce, sürece verilecek dosyalarla çalışır."""

    def setUp(self):
        super().setUp()
        self.is_dizini = self.tmp / "is"
        self.is_dizini.mkdir()

        @contextlib.contextmanager
        def ev(*a, **k):
            yield self.tmp / "ev", self.is_dizini

        def baslatma(*a, **k):
            raise AssertionError("CLI süreci başlatıldı")

        for hedef, deger in ((("_izole_gemini_home",), ev), (("gemini_komutu",), lambda *a, **k: ["sahte-gemini"]),
                             (("codex_komutu",), lambda *a, **k: ["sahte-codex"])):
            y = mock.patch.object(bm, hedef[0], deger)
            y.start()
            self.addCleanup(y.stop)
        y = mock.patch.object(bm.subprocess, "run", baslatma)
        y.start()
        self.addCleanup(y.stop)

    def _kanca(self, gorulen):
        def dikis(dosyalar):
            gorulen.extend((pathlib.Path(d), pathlib.Path(d).read_bytes()) for d in dosyalar)
            raise bm._GonderimOncesiHata("dikiş durdurdu")
        return dikis

    def test_gemini_kosucusu_dikisi_hazirlanan_kopyalarla_cagirir(self):
        p, q = self.dosya("bir.png"), self.dosya("iki.png", PNG + b"2")
        gorulen = []
        with self.assertRaises(bm._GonderimOncesiHata):
            bm._gemini_cli_calistir("p", medya_dosyalari=[p, q], proxy=False, dikis=self._kanca(gorulen))
        self.assertEqual([(d.parent, d.name, b) for d, b in gorulen],
                         [(self.is_dizini, "girdi_0.png", PNG), (self.is_dizini, "girdi_1.png", PNG + b"2")])

    def test_codex_kosucusu_dikisi_surece_verilen_dosyalarla_cagirir(self):
        p = self.dosya("bir.png")
        gorulen = []
        with self.assertRaises(bm._GonderimOncesiHata):
            bm._codex_cli_calistir("p", model=bm.ASTRA_MODEL, gorseller=[p], sema=None, timeout=5,
                                   dikis=self._kanca(gorulen))
        self.assertEqual(gorulen, [(p, PNG)])

    def test_cagir_gercek_kosucuda_bozuk_kaniti_sureci_baslatmadan_reddeder(self):
        a = self.anlik()
        for tercih in ("neon", "astra"):
            with self.subTest(tercih):
                k = self.kanit(a, ad=f"v-{tercih}.png")
                pathlib.Path(k.yol).write_bytes(PNG + b"degisti")
                _, kanca = self.kanca(f.kimlik(clip=tercih))
                with self.assertRaises(ba.AnlikBozuldu):
                    bm.cagir("juri", "puanla", sema=f.SEMA, ayar=f.AYAR, veri_dizin=self.vd, simdi=T0,
                             retry_bekle_sn=0, tek_gonderim=True, gonderim=kanca, gorseller=[k], tercih=tercih)
                self.assertEqual(self.defter()["toplam"], {"neon": 0, "astra": 0})


class TM9Ham(_Taban):
    """T-M9-raw (dikiş satırları) — kenar yalnız beklenen ebeveynin altında ve baytları kenarın özetini tutuyorsa geçer."""

    def setUp(self):
        super().setUp()
        self.r = self.anlik("ham.mp4", b"HAM-KAYNAK" * 300)
        self.fson = self.anlik("son.mp4", b"SON-KLIP" * 300)
        self.p = self.kanit(self.r, "vekil-r.mp4", b"VEKIL-R" * 100)

    def test_dogru_kenar_gecer(self):
        self.assertIsNone(kk.dikis_dogrula(self.p.yol, self.p, self.r))

    def test_baytlari_degisen_kanit_reddedilir(self):
        pathlib.Path(self.p.yol).write_bytes(b"baska")
        with self.assertRaises(ba.AnlikBozuldu):
            kk.dikis_dogrula(self.p.yol, self.p, self.r)

    def test_olmayan_dosya_reddedilir(self):
        with self.assertRaises(ba.AnlikBozuldu):
            kk.dikis_dogrula(self.tmp / "yok.mp4", self.p, self.r)

    def test_baska_klibin_gecerli_kaniti_reddedilir(self):
        baska = self.anlik("baska.mp4", b"BASKA-KLIP" * 300)
        pb = self.kanit(baska, "vekil-b.mp4", b"VEKIL-B" * 100)
        self.assertIsNone(kk.dikis_dogrula(pb.yol, pb, baska))       # kendi ebeveyninde geçerli
        with self.assertRaises(ba.AnlikBozuldu):                      # M-51
            kk.dikis_dogrula(pb.yol, pb, self.r)

    def test_son_klibin_vekili_hamin_vekili_diye_sunulamaz(self):
        pf = self.kanit(self.fson, "vekil-f.mp4", b"VEKIL-F" * 100)
        with self.assertRaises(ba.AnlikBozuldu):                      # F'nin kendi vekili, R'nin kenarı değil (M-51)
            kk.dikis_dogrula(pf.yol, pf, self.r)
        with self.assertRaises(ba.AnlikBozuldu):                      # R'nin kenar kaydı + F'nin vekil dosyası
            kk.dikis_dogrula(pf.yol, self.p, self.r)


class TI2(_Taban):
    """T-I2 — saklanan sonuç (olumlu ya da olumsuz) yalnız özet VE yeniden hesaplanan aşama anahtarı tutarsa kullanılır."""

    def _girdi(self, asama, a, k, **degis):
        ham = {"kural": dict(fx.KURAL4), "istem_surumu": 1, "girdi_ozetleri": [a.sha256, k.sha256],
               "metin_ozeti": fx.DOKUM_OZETI, "esikler": dict(fx.ESIKLER)}
        ham.update(degis)
        return kk.asama_girdisi(asama, **ham)

    def test_yeniden_kullanim_matrisi_ozet_anahtar_kural(self):
        a, b = self.anlik(), self.anlik("b.png", PNG + b"B")
        k = self.kanit(a)
        degisimler = {
            "kural": {"kural": {"tur": "buyuk", "surum": 5}},
            "istem_surumu": {"istem_surumu": 2},
            "girdi_ozetleri": {"girdi_ozetleri": [a.sha256, k.sha256, fx.h("ek")]},
            "metin_ozeti": {"metin_ozeti": fx.h("baska-dokum")},
            "esikler": {"esikler": {**fx.ESIKLER, "juri_min_puan": 6.0}},
        }
        for ad, sonuc in (("olumlu", {"onay": True}), ("olumsuz", {"onay": False, "neden": "konu_yok"})):
            g = self._girdi("inceleme", a, k)
            kayit = kk.asama_kaydi("inceleme", a, g, sonuc, k, simdi=fx.SIMDI)
            with self.subTest(ad, satir="ayni"):
                self.assertIs(kk.gecerli(kayit, "inceleme", a, self._girdi("inceleme", a, k)), True)
            with self.subTest(ad, satir="baska ozet"):
                self.assertIs(kk.gecerli(kayit, "inceleme", b, g), False)
            with self.subTest(ad, satir="baska asama"):
                self.assertIs(kk.gecerli(kayit, "juri_neon", a, self._girdi("juri_neon", a, k)), False)
            for alan, degis in degisimler.items():
                with self.subTest(ad, satir=alan):                    # M-29: olumsuz hüküm de anahtarsız kullanılmaz
                    self.assertIs(kk.gecerli(kayit, "inceleme", a, self._girdi("inceleme", a, k, **degis)), False)
            with self.subTest(ad, satir="kayit anahtari oynanmis"):
                oynanmis = copy.deepcopy(kayit)
                oynanmis["anahtar"] = fx.h("uydurma")
                self.assertIs(kk.gecerli(oynanmis, "inceleme", a, g), False)
            with self.subTest(ad, satir="kayit kurali oynanmis"):
                oynanmis = copy.deepcopy(kayit)
                oynanmis["kural"] = {"tur": "buyuk", "surum": 3}
                self.assertIs(kk.gecerli(oynanmis, "inceleme", a, g), False)

    def test_asama_girdisi_okuyucunun_alanlarini_ve_anahtarini_uretir(self):
        a = self.anlik()
        k = self.kanit(a)
        g = self._girdi("inceleme", a, k)
        self.assertEqual(g, fx.girdi("inceleme", [a.sha256, k.sha256]))
        self.assertEqual(kko.asama_anahtari("inceleme", g), fx.anahtar("inceleme", g))


class TI2Erken(_Taban):
    """T-I2-early — `SESSIZ` ve `kamera_yok` döküm değişince geçerli kalır; medya değişince yeniden yargılanır."""

    def test_erken_asamalar_dokume_bagli_degil_medyaya_bagli(self):
        a, b = self.anlik(), self.anlik("b.png", PNG + b"B")

        def girdi(asama, anlik, metin):
            return kk.asama_girdisi(asama, kural=dict(fx.KURAL4), istem_surumu=1, girdi_ozetleri=[anlik.sha256],
                                    metin_ozeti=metin, esikler=dict(fx.ESIKLER))

        for asama, sonuc in (("prob", {"video": True, "ses": False}), ("gorunurluk", {"kamera_yok": True})):
            with self.subTest(asama):
                g = girdi(asama, a, fx.DOKUM_OZETI)
                kayit = kk.asama_kaydi(asama, a, g, sonuc, None, simdi=fx.SIMDI)
                self.assertIs(kk.gecerli(kayit, asama, a, girdi(asama, a, fx.h("degisen-dokum"))), True)
                self.assertIs(kk.gecerli(kayit, asama, b, girdi(asama, b, fx.DOKUM_OZETI)), False)
                self.assertIs(kk.gecerli(kayit, asama, a, girdi(asama, b, fx.DOKUM_OZETI)), False)

    def test_model_asamasi_dokume_baglidir(self):
        a = self.anlik()
        k = self.kanit(a)
        for asama in kk.MODEL_ASAMALARI:
            with self.subTest(asama):
                g = kk.asama_girdisi(asama, kural=dict(fx.KURAL4), istem_surumu=1, girdi_ozetleri=[a.sha256, k.sha256],
                                     metin_ozeti=fx.DOKUM_OZETI, esikler=dict(fx.ESIKLER))
                self.assertEqual(g["metin_ozeti"], fx.DOKUM_OZETI)


class TF4cB7(_Taban):
    """B7 (adım 7 payı) — `yerel_hazirlik` / `kurulmamis` engeli engel defterine ve günlük özete sınıfıyla düşer."""

    def _ozet_metni(self, vd):
        ozet = go.ozet_hesapla(simdi=datetime.fromtimestamp(T0 + 60, timezone(timedelta(hours=3))), veri_dizin=vd, gonderilenler={},
                               klipler={}, videolar={}, icerik={}, ayarlar={}, yayin_durum={})
        return go.ozet_metni(ozet)

    def test_yerel_hazirlik_engeli_ozet_ve_listede(self):
        _, kanca = self.kanca(f.kimlik())
        with self.assertRaises(bm.BuyukModelYerelHata):
            self.cagri(f._gonderim_oncesi, kanca, tercih="astra")
        olaylar = bm._bm_engel().aktif(T0 + 60, veri_dizin=self.vd)
        self.assertEqual(len(olaylar), 1, olaylar)
        self.assertTrue(olaylar[0].neden.startswith("yerel_hazirlik: "), olaylar[0].neden)
        self.assertEqual((olaylar[0].hat, olaylar[0].oncelik, olaylar[0].butce_siniri), ("juri", "komixi", False))
        self.assertEqual(olaylar[0].bitis_epoch, T0 + bm.KILIT_MESGUL_SIFIRLAMA_SN)
        self.assertIn("Engelli: yerel_hazirlik: ", self._ozet_metni(self.vd))
        self.assertEqual(bm._bm_engel().aktif(T0 + bm.KILIT_MESGUL_SIFIRLAMA_SN + 1, veri_dizin=self.vd), [])

    def test_kurulmamis_engeli_ozet_ve_listede(self):
        vd2 = self.tmp / "kurulmamis-veri"
        vd2.mkdir()
        with self.assertRaises(bm.BuyukModelKurulmamis):
            bm.cagir("juri", "puanla", sema=f.SEMA, ayar=f.AYAR, veri_dizin=vd2, simdi=T0, retry_bekle_sn=0,
                     tek_gonderim=True, gonderim=object(), calistirici=self.calistirici(f._tamam))
        self.assertEqual(self.cagrilar, [])
        kayit = bm.engelli_oku(vd2)
        self.assertIsInstance(kayit, dict)
        self.assertTrue(kayit["neden"].startswith("kurulmamis: "), kayit)
        self.assertEqual((kayit["hat"], kayit["butce_siniri"]), ("juri", False))
        self.assertIn("Engelli: kurulmamis: ", self._ozet_metni(vd2))


if __name__ == "__main__":
    unittest.main()
