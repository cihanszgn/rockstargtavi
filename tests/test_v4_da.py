"""neon-astra v4 — DA-ilk-sonuc (DAc1..DAc12) gerileme testleri, adım 0-3 kapsamı.

Her test `0e75ffab4e` üzerinde davranış nedeniyle kırmızıydı. Bütün durum geçici dizinlerdedir; model çağrısı yoktur.
Beklenen değerler plandan (TASARIM-v4 §2, §3.2-§3.4, §5.1, §13) gelir.
"""
import json
import pathlib
import shutil
import sys
import unittest

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_depo  # noqa: E402
import bm_sonuc as bs  # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
