"""neon-astra v4 — DA-ilk-sonuc (DAc1..DAc12) gerileme testleri, adım 0-3 kapsamı.

Her test `0e75ffab4e` üzerinde davranış nedeniyle kırmızıydı. Bütün durum geçici dizinlerdedir; model çağrısı yoktur.
Beklenen değerler plandan (TASARIM-v4 §2, §3.2-§3.4, §5.1, §13) gelir.
"""
import contextlib
import io
import json
import subprocess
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
import test_v4_l as l  # noqa: E402
import klip_kanit_oku as kko  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import test_v4_x as x  # noqa: E402
import test_v4_y as y  # noqa: E402
import v4_fikstur as fx  # noqa: E402

_SUREC_LISTESI, _ESITLEME_KOKLERI = bg._surec_listesi, bg._esitleme_kokleri   # Temel yamalamadan önceki gerçekler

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


# ============================================================================================ DAc5 DAc6 (bm_goc)
class DAc5Geri(l.Temel):
    def _v1(self, neon):
        return l.TL10GecisCiti._v1(self, neon)

    def test_geri_kuru_reddedilir_hicbir_sey_tasinmaz(self):
        self.kur()
        self.doldur(2)
        once = self.ham()
        with mock.patch.object(bm, "veri_dizini", return_value=self.vd), \
                contextlib.redirect_stdout(io.StringIO()):
            kod = bg.main(["geri", "--kuru"])
        self.assertEqual(kod, 2)
        self.assertEqual(self.ham(), once)
        self.assertEqual(sorted(p.name for p in self.vd.iterdir() if p.name.startswith("_geri")), [])
        self.assertEqual(self.durum(), "acik")

    def test_ilgisiz_ayni_gun_v1_dosyasi_geri_almada_kapasite_kazandirmaz(self):
        self.M.write_bytes(json.dumps(self._v1(1)).encode("utf-8"))
        eski_v1 = self.M.read_bytes()
        self.kur()
        self.doldur(5)                                    # 1 aktarılan + 5 = 6/6
        self.M.write_bytes(eski_v1)                       # yedekten tek dosya geri kondu (neon=1)
        self.assertEqual(self.durum(), "gecis_bozuk")
        rapor = bg.geri(self.vd)
        disk = json.loads(self.M.read_bytes())
        self.assertEqual(disk, rapor["butce"], "rapor ile diskteki butce.json ayrıştı")
        self.assertEqual(disk["toplam"], {"neon": -1, "astra": -1})
        self.assertFalse(self.izin(simdi=T0), "ilgisiz v1 dosyası yedinci hakkı açtı")
        eski = l.dizi_kos(l.arsiv("da477336f0"), self.vd, [["ayir", "neon", "komixi", T0 + 60]])
        self.assertIsNot(eski[0][1], True, "geri almadan sonra eski sürüm yedinci hakkı verdi")

    def test_yarida_kalan_geri_yalniz_kendi_yazdigi_v1_ile_surer(self):
        self.kur()
        self.doldur(6)
        gercek = shutil.move
        with mock.patch.object(bg.shutil, "move", side_effect=OSError("güç kesildi")), self.assertRaises(OSError):
            bg.geri(self.vd)                              # v1 yazıldı, taşıma başlamadan öldü
        yazilan = self.M.read_bytes()
        self.assertEqual(json.loads(yazilan)["toplam"], {"neon": 6, "astra": 0})
        self.assertTrue(self.L.exists() and self.Z.exists())
        self.assertIs(gercek, shutil.move)
        rapor = bg.geri(self.vd)                          # yeniden koşu: günlükteki özetle doğrulanan v1 kalır
        self.assertEqual(self.M.read_bytes(), yazilan)
        self.assertEqual(rapor["butce"]["toplam"], {"neon": 6, "astra": 0})
        self.assertFalse(self.L.exists() or self.Z.exists() or (self.vd / bg.GERI_GUNLUK_AD).exists())
        self.assertFalse(self.izin(simdi=T0))

    def test_yazilan_v1_baytlari_dogrulanmadan_defter_tasinmaz(self):
        self.kur()
        self.doldur(3)
        gercek = bm_depo.yaz_atomik

        def bozuk_yaz(yol, veri):
            ham = gercek(yol, veri)
            if pathlib.Path(yol).name == "butce.json":
                pathlib.Path(yol).write_bytes(ham.replace(b'"neon": 3', b'"neon": 0'))
            return ham

        with mock.patch.object(bm_depo, "yaz_atomik", bozuk_yaz), self.assertRaises(bg.GocReddi):
            bg.geri(self.vd)
        self.assertTrue(self.L.exists() and self.Z.exists(), "doğrulanmayan v1 varken defter taşındı")


class DAc6Cit(l.Temel):
    def test_yeniden_citleme_isaretten_sonra_olse_de_gun_kapali_kalir(self):
        self.kur()
        self.doldur(2)
        self.M.unlink()                                   # işaret silindi
        self.assertEqual(self.durum(), "gecis_bozuk")
        gercek = bm_depo.yaz_atomik

        def bir_yaz_ol(yol, veri):
            gercek(yol, veri)
            raise RuntimeError("güç kesildi")

        with mock.patch.object(bm_depo, "yaz_atomik", bir_yaz_ol), self.assertRaises(RuntimeError):
            self.kur()                                    # yalnız işaret yazıldı
        self.assertEqual(json.loads(self.M.read_bytes())["aktarim"], "kapali")
        self.assertEqual(self.durum(), "kapali_gun")
        self.hic_hak_yok("yarım yeniden çit")
        self.kur()
        self.hic_hak_yok("yarım yeniden çit + yeniden koşu")
        self.saat[0] = T0 + l.GUN
        self.assertTrue(self.izin(), "ertesi gün açılmadı")

    def test_kapali_isaretin_bozuk_tarihi_depoyu_acmaz(self):
        self.kur()
        self.M.unlink()
        self.kur()
        i = json.loads(self.M.read_bytes())
        i["tasindi_epoch"] = "dün"
        self.M.write_bytes(json.dumps(i).encode("utf-8"))
        self.assertEqual(self.durum(), "gecis_bozuk")

    def _surecler(self, satirlar):
        cikti = "".join(f"{pid}\t{cmd}\n" for pid, cmd in satirlar)
        with mock.patch.object(bg.os, "name", "nt"), mock.patch.object(
                bg.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, cikti)):
            return [pid for pid, _ in _SUREC_LISTESI()]

    def test_goreli_yolla_calisan_depo_yazicisi_bulunur(self):
        kok = str(bm.KOK)
        bulunan = self._surecler([
            (123456, "python tools/klip_yayin.py"),
            (123457, f"python {kok}\\tools\\klip_yayin.py"),
            (123458, 'py -3.12 "tools\\klip_sosyal.py" --tur'),
            (123459, "python C:/baska/proje/app.py"),
            (123460, "python yok_boyle_dosya.py"),
        ])
        self.assertEqual(bulunan, [123456, 123457, 123458])

    def test_dogrulanamayan_esitleme_koku_gecisi_reddeder(self):
        bilgi = pathlib.Path(self._g.name) / "Dropbox"
        bilgi.mkdir()
        (bilgi / "info.json").write_text("{bozuk", encoding="utf-8")
        with mock.patch.dict(l.os.environ, {"APPDATA": self._g.name}), self.assertRaises(bg.GocReddi) as c:
            _ESITLEME_KOKLERI()
        self.assertIn("Dropbox", str(c.exception))

    def test_esitleme_klasoru_adli_yol_reddedilir(self):
        for ad in ("OneDrive - Sirket", "Dropbox", "Google Drive", "iCloudDrive"):
            with self.subTest(ad):
                vd = pathlib.Path(self._g.name) / ad / "bm"
                vd.mkdir(parents=True)
                with self.assertRaises(bg.GocReddi) as c:
                    bg.kur(vd)
                self.assertIn("eşitleme", str(c.exception))
                self.assertEqual(list(vd.iterdir()), [])


# ---------------------------------------------------------------- grup d: saf okuyucu ve anahtar (DAc1, DAc2, DAc8, DAc11)
def _okuyucu(o, simdi=fx.SIMDI):
    return kko.yayin_gecerli(o, x.ACIK, simdi)


def _gonderim(o, rec=None, oturum="yok"):
    return kko.gonderim_karari(o, rec, oturum, x.ACIK, fx.SIMDI)


TAMAM = {"durum": "tamam", "url": x.URL}


class DAc1TekKosul(unittest.TestCase):
    """Seçici ile gönderim kapısı aynı tek saf koşulu kullanır; son gün ve onay özeti mühre bağlıdır."""

    def test_bekletilen_eski_metinli_eski_yuklemeli_kayit_ne_secilir_ne_gonderilir(self):
        def beklet(o): o["beklet"] = True
        def metin(o): o["onay"]["metin_ozeti"] = fx.h("onaylanan eski metin")
        def yukleme(o): o["yayinda"]["yuklenen_ozet"] = "ozet0"
        for boz, neden in ((beklet, "beklet"), (metin, "metin"), (yukleme, "yayinda")):
            with self.subTest(neden):
                o = fx.oge4(otomatik=True)
                boz(o)
                self.assertEqual(_okuyucu(o), (False, neden))
                e = _gonderim(o)
                self.assertEqual((e.tur, e.neden, e.niyet), ("DUR", neden, None))

    def test_son_gun_muhre_baglidir(self):
        o = fx.oge4(otomatik=True)
        gec = fx.SIMDI + 7200
        self.assertEqual(_okuyucu(o, gec), (False, "oto_suresi"))
        o["buyuk"]["oto_son_epoch"] += 86400          # mühür yenilenmeden yalnız son gün ileri alındı
        self.assertEqual(_okuyucu(o, gec), (False, "muhur"))
        self.assertEqual(_okuyucu(fx.onay_muhurle(o), gec), (True, ""))   # sahip komutu yeniden mühürler

    def test_eski_onay_ozeti_muhre_baglidir(self):
        o = fx.oge4()
        o["onay"]["ozet"] = o["yayinda"]["yuklenen_ozet"] = o["kalite"]["onay_ozeti"] = "baska"
        self.assertEqual(_okuyucu(o), (False, "muhur"))


class DAc2Gonderim(unittest.TestCase):
    """Bağlama yalnız hesap, gizlilik, platform, biçim ve kimlik tutunca; belirsiz durum bekler; niyet tam şemadır."""

    def test_baska_hesap_gizlilik_ya_da_boyut_baglanmaz_sahipsiz_kalir(self):
        o = fx.oge4(otomatik=True)
        for ad, rec in (("hesap", x.niyet_kaydi(hesap="haber")), ("boyut", x.niyet_kaydi(boyut=999))):
            with self.subTest(ad):
                e = _gonderim(o, rec, TAMAM)
                self.assertEqual((e.tur, e.url), ("SAHIPSIZ", x.URL))
        acik = fx.oge4(otomatik=True)
        acik["onay"]["gizli"] = False                  # kayıt artık gizli onaylı değil; niyet gizli açılmıştı
        fx.onay_muhurle(acik)
        self.assertTrue(_okuyucu(acik).gecerli)
        e = _gonderim(acik, x.niyet_kaydi(), TAMAM)
        self.assertEqual((e.tur, e.url), ("SAHIPSIZ", x.URL))

    def test_tamamlanan_oturum_gecerli_adres_vermeden_baglanmaz_bekler(self):
        o = fx.oge4(otomatik=True)
        for url in (None, "", "http://youtube.com/shorts/YT1", 5):
            with self.subTest(url=url):
                e = _gonderim(o, x.niyet_kaydi(), {"durum": "tamam", "url": url})
                self.assertEqual((e.tur, e.url, e.niyet), ("BEKLE", None, None))
        rec = x.niyet_kaydi()
        rec.pop("oturum")
        self.assertEqual(_gonderim(o, rec, TAMAM).tur, "BEKLE")

    def test_belirsiz_ya_da_bozuk_oturum_ve_kayit_durumu_bekler(self):
        o = fx.oge4(otomatik=True)
        for oturum in (None, {"durum": None}, "tamamm", {"url": x.URL}, 7):
            with self.subTest(oturum=oturum):
                e = _gonderim(o, x.niyet_kaydi(), oturum)
                self.assertEqual((e.tur, e.niyet), ("BEKLE", None))
        for rec in (x.niyet_kaydi(durum="niyett"), x.niyet_kaydi(durum=None), "niyet", ["niyet"]):
            with self.subTest(rec=rec):
                e = _gonderim(o, rec, "bilinmiyor")
                self.assertEqual((e.tur, e.niyet), ("BEKLE", None))

    def test_yeni_niyet_tam_semadir_ve_kayit_olarak_geri_okunur(self):
        o = fx.oge4(otomatik=True)
        e = _gonderim(o)
        self.assertEqual((e.tur, e.url), ("YENI_NIYET", None))
        self.assertEqual(e.niyet, {"platform": "youtube", "bicim": "short", "hesap": "klip", "gizli": True, "onay_nesil": 1,
                                   "medya_sha256": fx.D, "metin_ozeti": fx.metin_ozeti(fx.METIN), "boyut": 1000})
        rec = {**e.niyet, "durum": "niyet", "oturum": "https://upload.test/oturum/9"}
        b = _gonderim(o, rec, TAMAM)
        self.assertEqual((b.tur, b.url), ("BAGLA", x.URL))
        self.assertEqual(_gonderim(o, rec, "eksik").tur, "BIRAK")
        self.assertEqual(_gonderim(o, rec, "bilinmiyor").tur, "BEKLE")

    def test_bayt_boyutu_pozitif_tam_sayi_degilse_kayit_gonderilmez(self):
        for boyut in ("yok", None, 0, -5, True, 1.5, "1000"):
            with self.subTest(boyut=boyut):
                o = fx.oge4(otomatik=True)
                if boyut == "yok":
                    o["yayinda"].pop("boyut")
                else:
                    o["yayinda"]["boyut"] = boyut
                self.assertEqual(_okuyucu(o), (False, "yayinda"))
                self.assertEqual(_gonderim(o).tur, "DUR")


def _asama(o, ad):
    return next(a for a in o["kalite"]["asamalar"] if a["asama"] == ad)


def _koltuk_teslimi(o, koltuk, teslim):
    """Koltuğun teslim kanıtını ve aşama kaydının beyan ettiği girdileri birlikte değiştirir, sonra yeniden mühürler."""
    o["kalite"]["juri"]["koltuklar"][koltuk]["teslim"] = dict(teslim)
    a = _asama(o, "juri_" + koltuk)
    a["kanit"] = dict(teslim)
    a["girdi"] = fx.girdi("juri_" + koltuk, [teslim["ebeveyn_sha256"], teslim["sha256"]])
    a["anahtar"] = fx.anahtar(a["asama"], a["girdi"])
    return y.yeniden(o)


class DAc8Kanit(unittest.TestCase):
    """Jüri paketi imzalı girdiye, her kanıt beyan edilen girdilere bağlıdır; Astra kolajı son klipten türeyebilir."""

    def test_imzali_girdiyle_uyusmayan_juri_paketi_gecmez(self):
        o = fx.oge4()
        o["kalite"]["juri"]["paket"]["dokum_cumleleri"][0]["bit"] += 0.25    # hiçbir mühür yenilenmedi
        self.assertEqual(_okuyucu(o), (False, "asama_anahtari"))

    def test_inceleme_kaniti_eksik_ya_da_yabanciysa_gecmez(self):
        for ad, kanit in (("eksik", None), ("yabanci", {**fx.teslim(), "sha256": fx.h("yabanci-vekil")}),
                          ("kaynaktan degil", {**fx.teslim(), "sha256": fx.h("d-vekili"), "ebeveyn_sha256": fx.D})):
            with self.subTest(ad):
                o = fx.oge4()
                _asama(o, "inceleme")["kanit"] = kanit
                self.assertEqual(_okuyucu(y.yeniden(o)), (False, "inceleme_bagi"))

    def test_son_klipten_turetilmis_astra_kolaji_kabul_edilir(self):
        kolaj = {"tur": "kolaj", "sha256": fx.h("v4-kolaj"), "ebeveyn_sha256": fx.D, "donusum": "kolaj_3x3", "donusum_surumu": 1}
        self.assertEqual(_okuyucu(_koltuk_teslimi(fx.oge4(), "astra", kolaj)), (True, ""))

    def test_asama_kaydinin_kaniti_koltugun_teslimi_degilse_gecmez(self):
        kolaj = {"tur": "kolaj", "sha256": fx.h("v4-kolaj"), "ebeveyn_sha256": fx.D, "donusum": "kolaj_3x3", "donusum_surumu": 1}
        o = _koltuk_teslimi(fx.oge4(), "astra", kolaj)                         # koltuk kolajı gördü
        a = _asama(o, "juri_astra")
        a["kanit"] = fx.teslim()                                              # aşama kaydı başka (geçerli) bir kanıt beyan ediyor
        a["girdi"] = fx.girdi("juri_astra", [fx.D, kolaj["sha256"], fx.R, fx.teslim()["sha256"]])
        a["anahtar"] = fx.anahtar("juri_astra", a["girdi"])
        self.assertEqual(_okuyucu(y.yeniden(o)), (False, "asama_anahtari"))

    def test_celiski_ve_neon_kaynak_bagi_denetimi_surer(self):
        ayni_vekil = {**fx.teslim(), "ebeveyn_sha256": fx.D}                  # P hem R'den hem D'den türemiş olamaz
        self.assertFalse(_okuyucu(_koltuk_teslimi(fx.oge4(), "astra", ayni_vekil)).gecerli)
        son_klipten = {**fx.teslim(), "sha256": fx.h("neon-d-vekili"), "ebeveyn_sha256": fx.D}
        self.assertEqual(_okuyucu(_koltuk_teslimi(fx.oge4(), "neon", son_klipten)), (False, "inceleme_bagi"))
        yabanci = {**fx.teslim(), "sha256": fx.h("beyansiz")}
        o = _koltuk_teslimi(fx.oge4(), "astra", yabanci)
        a = _asama(o, "juri_astra")
        a["girdi"] = fx.girdi("juri_astra", [fx.R, fx.P])                     # kanıt beyan edilen girdilerde yok
        a["anahtar"] = fx.anahtar("juri_astra", a["girdi"])
        self.assertEqual(_okuyucu(y.yeniden(o)), (False, "inceleme_bagi"))


class DAc11Anahtar(y.AnahtarDikisi, unittest.TestCase):
    """Anahtar bir geçişte bir kez okunur; bozuk ayar klipleri durdurur, derlemeyi bırakır; geçerli kapalı aynı kalır."""

    def setUp(self):
        self.dikis_kur()

    def secilen(self):
        return sorted(a["id"] for a in ks.adaylar(fx.manifest(fx.temel_ogeler()), None))

    def ham(self, veri: bytes):
        self.ayar_yolu.parent.mkdir(parents=True, exist_ok=True)
        self.ayar_yolu.write_bytes(veri)

    def test_cozulemeyen_ayar_dosyasi_klipleri_durdurur_derlemeyi_birakir(self):
        self.ham(b'{"buyuk_model": {"komixi_etkin": false}, "not": "\xff\xfe"}')
        self.assertEqual(self.secilen(), ["d1"])

    def test_yanlis_turde_ya_da_cift_anahtar_klipleri_durdurur(self):
        for ad, ham in (("metin", '{"buyuk_model": {"komixi_etkin": "true"}}'), ("sayi", '{"buyuk_model": {"komixi_etkin": 1}}'),
                        ("bos deger", '{"buyuk_model": {"komixi_etkin": null}}'), ("bolum liste", '{"buyuk_model": []}'),
                        ("cift anahtar", '{"buyuk_model": {"komixi_etkin": false, "komixi_etkin": true}}'),
                        ("cift bolum", '{"buyuk_model": {"komixi_etkin": true}, "buyuk_model": {"komixi_etkin": false}}')):
            with self.subTest(ad):
                self.ham(ham.encode())
                self.assertEqual(self.secilen(), ["d1"])

    def test_gecerli_kapali_anahtar_bugunku_secimi_korur(self):
        beklenen = sorted(a["id"] for a in y.BEKLENEN["adaylar"])
        self.assertIn("k-kurtarma4", beklenen)
        for ad, ham in (("kapali", '{"buyuk_model": {"komixi_etkin": false}}'), ("alan yok", '{"buyuk_model": {}}'), ("bolum yok", "{}")):
            with self.subTest(ad):
                self.ham(ham.encode())
                self.assertEqual(self.secilen(), beklenen)

    def test_bir_gecis_tek_ayar_goruntusu_kullanir(self):
        with mock.patch.object(ks, "buyuk_ayar", side_effect=[x.ACIK] + [y.KAPALI] * 50) as okuma:
            self.assertEqual(self.secilen(), ["d1", "k4", "k4-oto"])
        self.assertEqual(okuma.call_count, 1)


if __name__ == "__main__":
    unittest.main()
