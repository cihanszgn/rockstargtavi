"""neon-astra v4 — DA-ilk-sonuc (DAc1..DAc12) gerileme testleri, adım 0-3 kapsamı.

Her test `0e75ffab4e` üzerinde davranış nedeniyle kırmızıydı. Bütün durum geçici dizinlerdedir; model çağrısı yoktur.
Beklenen değerler plandan (TASARIM-v4 §2, §3.2-§3.4, §5.1, §13) gelir.
"""
import contextlib
import json
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_defter  # noqa: E402
import bm_depo  # noqa: E402
import bm_goc as bg  # noqa: E402
import bm_sonuc as bs  # noqa: E402
import buyuk_model as bm  # noqa: E402
import test_v4_f as f  # noqa: E402

T0, DK, SAAT = f.T0, f.DK, f.SAAT
kimlik = f.kimlik


# ================================================================================================= DAc9
class DAc9Saat(f.DepoTaban):
    def test_saat_kilit_altinda_okunur(self):
        k = kimlik()
        kilit_yolu = bm_depo.kilit_yolu(self.vd / "denemeler.json")
        gorulen = []

        def saat():
            try:
                with bm_depo.kilit(kilit_yolu, 0.05):
                    gorulen.append("acik")
            except bm_depo.KilitAlinamadi:
                gorulen.append("kilitli")
            return T0

        izin = bs.deneme_al(k, veri_dizin=self.vd, simdi=saat)
        self.assertTrue(izin.var)
        self.assertTrue(bs.gonderim_al(k, izin.talep_id, "neon", veri_dizin=self.vd, simdi=saat))
        self.assertTrue(bs.deneme_bitir(k, izin.talep_id, bs.Sonuc.gecici("x"), veri_dizin=self.vd, simdi=saat))
        self.assertEqual(gorulen, ["kilitli"] * 3)

    def test_suresi_dolan_talep_bitirilemez_deneme_sayili_kalir(self):
        k = kimlik()
        izin = self.al(k, T0, sure_sn=60)                    # talep T0+660'ta biter
        bitis = T0 + 660
        for sonuc in (bs.Sonuc.tamam(1, "k"), bs.Sonuc.gecici("butce", bekle_epoch=bitis + 5)):
            self.assertFalse(self.bitir(k, izin.talep_id, sonuc, bitis))
        kayit = self.kayit(k)
        self.assertEqual((kayit["sayi"], kayit["talep"], kayit["son_neden"]), (1, None, "talep_suresi_doldu"))
        self.assertEqual(kayit["sonraki_epoch"], bitis + 15 * DK)
        erken = self.al(k, bitis + 15 * DK - 1)
        self.assertEqual((erken.var, erken.neden), (False, "bekleme"))

    def test_bekleme_hatanin_bittigi_andan_sayilir(self):
        k = kimlik()
        izin = self.al(k, T0, sure_sn=600)                   # 1200 sn'lik talep
        self.assertTrue(self.gonder(k, izin.talep_id, "neon", T0))
        self.assertTrue(self.bitir(k, izin.talep_id, bs.Sonuc.gecici("model_hatasi"), T0 + 901))
        self.assertEqual(self.kayit(k)["sonraki_epoch"], T0 + 901 + 15 * DK)
        hemen = self.al(k, T0 + 902)
        self.assertEqual((hemen.var, hemen.neden, hemen.sonraki_epoch), (False, "bekleme", T0 + 901 + 15 * DK))
        self.assertTrue(self.al(k, T0 + 901 + 15 * DK).var)


# ================================================================================================= DAc10
class DAc10Tavan(f.DepoTaban):
    def doldur(self, sag, adet, clip="klip1"):
        for i in range(adet):
            k = kimlik(f"on-{sag}-{i}", clip=clip)
            izin = self.al(k, T0)
            self.assertTrue(self.gonder(k, izin.talep_id, sag, T0))
            self.bitir(k, izin.talep_id, bs.Sonuc.tamam(1, "k"), T0)

    def test_yerel_asama_gonderim_tavanina_takilmaz(self):
        self.doldur("neon", 8)
        self.doldur("astra", 4)
        izin = self.al(kimlik("gorunurluk"), T0, saglayicilar=())
        self.assertEqual((izin.var, izin.neden), (True, ""))
        model = self.al(kimlik("juri"), T0)
        self.assertEqual((model.var, model.neden), (False, "gonderim_tavani"))

    def test_tek_saglayici_tavani_sahip_listesinde_gorunur(self):
        self.doldur("astra", 4)
        satirlar = [x for x in bs.tikananlar(veri_dizin=self.vd, simdi=T0) if x["neden"] == "gonderim_tavani"]
        self.assertEqual([(x["clip"], x["asama"], x["saglayicilar"]) for x in satirlar], [("klip1", None, ["astra"])])

    def test_yeni_sayac_klibin_turunu_devralir(self):
        self.assertEqual(bs.yeni_tur("klip1", "sahip", veri_dizin=self.vd, simdi=T0), 1)
        self.doldur("neon", 1)
        self.doldur("neon", 1, clip="klip2")
        d = self.depo()["gonderimler"]
        self.assertEqual(d[kimlik().gonderim_anahtari], {"neon": 1, "astra": 0, "tur": 1})
        self.assertEqual(d[kimlik(clip="klip2").gonderim_anahtari], {"neon": 1, "astra": 0, "tur": 0})
        self.assertEqual(bs.yeni_tur("klip1", "ikinci", veri_dizin=self.vd, simdi=T0 + 1), 2)


# ================================================================================================= DAc7 (depo)
class DAc7Makbuz(f.DepoTaban):
    def test_talep_basina_saglayici_basina_tek_gonderim(self):
        k = kimlik()
        izin = self.al(k, T0)
        self.assertTrue(self.gonder(k, izin.talep_id, "neon", T0))
        self.assertFalse(self.gonder(k, izin.talep_id, "neon", T0))        # aynı talep ikinci kez gönderemez
        self.assertTrue(self.gonder(k, izin.talep_id, "astra", T0))
        self.assertEqual(self.sayac(k), (1, 1))
        self.assertEqual(self.kayit(k)["talep"]["gonderim"], {"neon": 1, "astra": 1})
        self.assertTrue(bs.gonderim_geri(k, izin.talep_id, "neon", iade=True, veri_dizin=self.vd, simdi=T0))
        self.assertFalse(self.gonder(k, izin.talep_id, "neon", T0))        # iade edilen makbuz yeniden açılmaz
        self.assertEqual(self.kayit(k)["talep"]["gonderim"], {"neon": 0, "astra": 1})

    def test_baska_talebin_gonderimi_iade_edilemez(self):
        eski = kimlik("juri")
        izin = self.al(eski, T0)
        self.assertTrue(self.gonder(eski, izin.talep_id, "astra", T0))     # gönderildi, bitti
        self.bitir(eski, izin.talep_id, bs.Sonuc.gecici("model_hatasi"), T0)
        yeni = self.al(eski, T0 + 15 * DK)
        self.assertTrue(self.gonder(eski, yeni.talep_id, "neon", T0 + 15 * DK))
        self.assertFalse(bs.gonderim_geri(eski, yeni.talep_id, "astra", iade=True, veri_dizin=self.vd,
                                          simdi=T0 + 15 * DK))
        self.assertEqual(self.sayac(eski), (1, 1))

    def test_gonderimi_iade_edilen_bekleme_sayilmaz_gonderilen_sayilir(self):
        k = kimlik()
        izin = self.al(k, T0)
        self.gonder(k, izin.talep_id, "neon", T0)
        bs.gonderim_geri(k, izin.talep_id, "neon", iade=True, veri_dizin=self.vd, simdi=T0)
        self.bitir(k, izin.talep_id, bs.Sonuc.gecici("butce", bekle_epoch=T0 + SAAT), T0 + 1)
        self.assertEqual(self.kayit(k)["sayi"], 0)
        izin = self.al(k, T0 + SAAT)
        self.gonder(k, izin.talep_id, "astra", T0 + SAAT)
        self.bitir(k, izin.talep_id, bs.Sonuc.gecici("butce", bekle_epoch=T0 + 2 * SAAT), T0 + SAAT + 1)
        self.assertEqual(self.kayit(k)["sayi"], 1)


class DAc7Tanik(f.DepoTaban):
    def dort_astra(self):
        k = kimlik()
        t = T0
        kopya = None
        for bekle in (15 * DK, SAAT, 4 * SAAT, 0):
            izin = self.al(k, t)
            self.assertTrue(self.gonder(k, izin.talep_id, "astra", t))
            self.bitir(k, izin.talep_id, bs.Sonuc.tamam(1, "k"), t)
            if kopya is None:
                kopya = (self.vd / "denemeler.json").read_bytes()
            t += bekle
        return k, t, kopya

    def kapali(self, k, t):
        izin = self.al(k, t)
        self.assertEqual((izin.var, izin.neden, izin.talep_id, izin.tikandi), (False, "depo_uyusmuyor", None, False))
        self.assertFalse(self.gonder(k, "x", "astra", t))
        with self.assertRaises(bs.DepoKapali):
            bs.tikananlar(veri_dizin=self.vd, simdi=t)

    def test_eski_kopyadan_geri_yuklenen_depo_yeni_gonderim_vermez(self):
        k, t, kopya = self.dort_astra()
        self.assertEqual(self.al(kimlik("yeni"), t, saglayicilar=("astra",)).neden, "gonderim_tavani")
        (self.vd / "denemeler.json").write_bytes(kopya)      # tek dosyanın kazara geri yüklenmesi (§1.1)
        self.kapali(kimlik("yeni"), t)
        self.assertEqual((self.vd / "denemeler.json").read_bytes(), kopya)

    def test_silinen_depo_ya_da_tanik_sifirdan_baslatmaz(self):
        for ad in ("denemeler.json", "denemeler-iz.json"):
            with self.subTest(ad):
                shutil.rmtree(self.vd, True)
                k, t, _ = self.dort_astra()
                (self.vd / ad).unlink()
                self.kapali(kimlik("yeni"), t)

    def test_tanik_plandaki_gibi_ve_yarim_yazma_kapatmaz(self):
        import hashlib
        k = kimlik()
        izin = self.al(k, T0)
        ilk = (self.vd / "denemeler.json").read_bytes()
        self.assertTrue(self.gonder(k, izin.talep_id, "neon", T0))
        iz = json.loads((self.vd / "denemeler-iz.json").read_text(encoding="utf-8"))
        son = (self.vd / "denemeler.json").read_bytes()
        self.assertEqual(iz, {"surum": 1, "ozet": hashlib.sha256(son).hexdigest(),
                              "onceki": hashlib.sha256(ilk).hexdigest()})
        (self.vd / "denemeler.json").write_bytes(ilk)        # tanık yazıldı, depo yazılamadan süreç öldü
        self.assertTrue(self.gonder(k, izin.talep_id, "neon", T0))   # o gönderim için izin dönmemişti
        self.assertEqual(self.sayac(k), (1, 0))


# ================================================================================ DAc3 DAc4 DAc7 (cagir)
class _CagirDA(f.CagirTaban):
    def setUp(self):
        super().setUp()
        bg.kur(self.vd, simdi=T0, denetim=False)
        bm_defter.kayit_sifirla()

    def kanca(self, k, t=T0):
        izin = bs.deneme_al(k, veri_dizin=self.vd, simdi=t)
        self.assertTrue(izin.var, izin)
        return izin, f.SayanGonderim(bs.Gonderim(k, izin.talep_id, veri_dizin=self.vd, simdi=t))

    def cagri(self, davranis, kanca, t=T0, **ek):
        ek.setdefault("onbellek", False)
        return bm.cagir("juri", "puanla", sema=f.SEMA, ayar=f.AYAR, veri_dizin=self.vd, simdi=t, retry_bekle_sn=0,
                        tek_gonderim=True, gonderim=kanca, calistirici=self.calistirici(davranis), **ek)

    def defter(self):
        return json.loads((self.vd / bm_defter.DEFTER_AD).read_bytes())


class DAc4Rezervasyon(_CagirDA):
    def test_gonderilen_cagrinin_hakki_kapanir_gec_iade_alamaz(self):
        _, kanca = self.kanca(kimlik())
        self.cagri(f._tamam, kanca, yedek_izin=False)
        self.assertEqual((self.defter()["toplam"]["neon"], self.defter()["acik"]), (1, {}))
        self.assertIs(bm._butce_iade_kanitli("neon", "komixi", veri_dizin=self.vd, ayar=f.AYAR, simdi=T0), False)
        self.assertEqual(self.defter()["toplam"]["neon"], 1)

    def test_gonderilen_hatali_cagrinin_hakki_da_kapanir(self):
        _, kanca = self.kanca(kimlik())
        with self.assertRaises(bm.BuyukModelHatasi):
            self.cagri(f._zaman_asimi, kanca, yedek_izin=False)
        self.assertEqual((self.defter()["toplam"]["neon"], self.defter()["acik"]), (1, {}))

    def test_ic_ice_iki_gonderilmeyen_cagrinin_ikisi_de_iade_edilir(self):
        _, dis = self.kanca(kimlik())
        _, ic = self.kanca(kimlik(clip="diger"))

        def ic_ice(**kw):
            with self.assertRaises(bm.BuyukModelHatasi):
                self.cagri(f._gonderim_oncesi, ic, yedek_izin=False)
            return f._gonderim_oncesi()

        with self.assertRaises(bm.BuyukModelHatasi):
            self.cagri(ic_ice, dis, yedek_izin=False)
        self.assertEqual((self.defter()["toplam"], self.defter()["acik"]), ({"neon": 0, "astra": 0}, {}))
        self.assertEqual([x[1:] for x in dis.geri_verilen + ic.geri_verilen], [(True, True), (True, True)])

    def test_dunku_cagrinin_iadesi_bugunun_harcamasini_almaz(self):
        import test_v4_l as l
        gece = l.TL6GeceYarisi.GECE
        an = [gece - 10]
        k_a, k_b = kimlik(), kimlik(clip="yenigun")

        def canli(k, davranis):
            izin = bs.deneme_al(k, veri_dizin=self.vd, simdi=an[0])
            kanca = f.SayanGonderim(bs.Gonderim(k, izin.talep_id, veri_dizin=self.vd, simdi=an[0]))
            try:
                return bm.cagir("juri", "puanla", sema=f.SEMA, ayar=f.AYAR, veri_dizin=self.vd, retry_bekle_sn=0,
                                onbellek=False, tek_gonderim=True, gonderim=kanca, yedek_izin=False,
                                calistirici=davranis)
            finally:
                self.kancalar.append(kanca)

        def gece_yarisi(**kw):
            an[0] = gece + 10
            canli(k_b, f._tamam)                      # B yeni günde gönderildi
            return f._gonderim_oncesi()               # A gönderilmeden düştü

        self.kancalar = []
        with mock.patch.object(bm_defter, "saat", lambda: an[0]), \
                mock.patch.object(bm, "saglayici_soguma_bitisi", return_value=(None, "")), \
                self.assertRaises(bm.BuyukModelHatasi):
            canli(k_a, gece_yarisi)
        d = self.defter()
        self.assertEqual((d["tarih"], d["toplam"]), ("2026-12-20", {"neon": 1, "astra": 0}))
        # A'nın iadesi kanıtlanamadı: gönderim sayacı düşmez (F7), B'nin sayacı yerinde
        self.assertEqual([x[:2] for x in self.kancalar[1].geri_verilen], [("neon", False)])
        self.assertEqual((self.sayac(k_a), self.sayac(k_b)), ((1, 0), (1, 0)))


class DAc7CagriSarti(_CagirDA):
    def test_gecis_yapilmamis_dizinde_cagri_kurulmamis_bekler_hicbir_sey_harcamaz(self):
        vd2 = pathlib.Path(tempfile.mkdtemp(prefix="v4da-eski-"))
        self.addCleanup(shutil.rmtree, vd2, True)
        k = kimlik("juri")
        izin = bs.deneme_al(k, veri_dizin=vd2, simdi=T0)
        kanca = f.SayanGonderim(bs.Gonderim(k, izin.talep_id, veri_dizin=vd2, simdi=T0))

        def cagri():
            return bm.cagir("juri", "puanla", sema=f.SEMA, ayar=f.AYAR, veri_dizin=vd2, simdi=T0, onbellek=False,
                            retry_bekle_sn=0, tek_gonderim=True, gonderim=kanca,
                            calistirici=self.calistirici(f._tamam))

        sonuc = bs.calistir("juri", cagri, simdi=T0)
        self.assertEqual((sonuc.durum, sonuc.neden), (bs.Durum.GECICI, "kurulmamis"))
        self.assertGreater(sonuc.bekle_epoch, T0)
        self.assertEqual((self.cagrilar, kanca.alinan), ([], []))
        self.assertEqual(bm.butce_ozeti(veri_dizin=vd2, ayar=f.AYAR, simdi=T0)["toplam"], {"neon": 0, "astra": 0})
        self.assertTrue(bs.deneme_bitir(k, izin.talep_id, sonuc, veri_dizin=vd2, simdi=T0 + 1))
        self.assertEqual(bs.oku(vd2)["kayitlar"][k.anahtar]["sayi"], 0)

    def test_gonderim_kancali_cagri_onbellegi_okumaz_yazmaz(self):
        bm.cagir("juri", "puanla", sema=f.SEMA, ayar=f.AYAR, veri_dizin=self.vd, simdi=T0, retry_bekle_sn=0,
                 calistirici=self.calistirici(f._tamam))          # kancasız çağrı önbelleği doldurur
        dosyalar = sorted(p.name for p in (self.vd / "onbellek").iterdir())
        self.assertEqual(len(dosyalar), 1)
        _, kanca = self.kanca(kimlik())
        r = self.cagri(f._tamam, kanca, onbellek=True, yedek_izin=False)
        self.assertIs(r["onbellek"], False)
        self.assertEqual((self.cagrilar, kanca.alinan), (["gemini", "gemini"], [("neon", True)]))
        (self.vd / "onbellek" / dosyalar[0]).unlink()
        _, kanca2 = self.kanca(kimlik(clip="diger"))
        self.cagri(f._tamam, kanca2, onbellek=True, yedek_izin=False)
        self.assertEqual(list((self.vd / "onbellek").iterdir()), [])


class DAc3YerelHata(_CagirDA):
    def test_yerel_hazirlik_hatasi_sayilir_gonderim_ve_butce_harcamaz_dortte_listelenir(self):
        k = kimlik()
        t = T0
        for j in range(4):
            t = T0 + j * 5 * SAAT
            izin, kanca = self.kanca(k, t)
            sonuc = bs.calistir("inceleme", lambda: self.cagri(f._gonderim_oncesi, kanca, t, tercih="astra"), simdi=t)
            self.assertEqual((sonuc.durum, sonuc.neden, sonuc.bekle_epoch), (bs.Durum.GECICI, "yerel_hazirlik", None))
            self.assertEqual(kanca.geri_verilen, [("astra", True, True), ("neon", True, True)])
            self.assertTrue(bs.deneme_bitir(k, izin.talep_id, sonuc, veri_dizin=self.vd, simdi=t))
            self.assertEqual(self.kayit(k)["sayi"], j + 1)
        self.assertEqual(self.sayac(k), (0, 0))
        self.assertEqual(bm.butce_ozeti(veri_dizin=self.vd, ayar=f.AYAR, simdi=t)["toplam"], {"neon": 0, "astra": 0})
        self.assertEqual([(x["clip"], x["asama"], x["neden"]) for x in bs.tikananlar(veri_dizin=self.vd, simdi=t)],
                         [("klip1", "inceleme", "deneme_tavani")])

    def test_yerel_hata_saglayici_engeli_degildir_tek_gonderimsiz_yol_degismez(self):
        _, kanca = self.kanca(kimlik())
        with self.assertRaises(bm.BuyukModelYerelHata) as c:
            self.cagri(f._gonderim_oncesi, kanca, yedek_izin=False)
        self.assertNotIsInstance(c.exception, bm.BuyukModelEngelli)
        with self.assertRaises(bm.BuyukModelEngelli):          # tek_gonderim olmayan eski yol aynı kalır
            bm.cagir("juri", "puanla", sema=f.SEMA, ayar=f.AYAR, veri_dizin=self.vd, simdi=T0, onbellek=False,
                     retry_bekle_sn=0, yedek_izin=False, calistirici=self.calistirici(f._gonderim_oncesi))


if __name__ == "__main__":
    unittest.main()
