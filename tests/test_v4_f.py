"""neon-astra v4 adım 3 — `bm_sonuc` (sonuç, sınıflama, deneme talebi, gönderim tavanı) ve `cagir(tek_gonderim)`.

T-F2, T-F4a, T-F4b(i), T-F4c, T-F4d, T-F4e, T-F4f, T-F7. Bütün durum geçici dizinlerdedir; model çağrısı yoktur.
Beklenen değerler plandan (TASARIM-v4 §2 F2/F4/F7, §3.3, §4.4) gelir, üretim kodundan türetilmez.
"""
import builtins
import contextlib
import datetime
import importlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
ARACLAR = KOK / "tools"
sys.path.insert(0, str(ARACLAR))

import bm_depo  # noqa: E402
import bm_goc as bg  # noqa: E402
import bm_sonuc as bs  # noqa: E402
import buyuk_model as bm  # noqa: E402

IST = datetime.timezone(datetime.timedelta(hours=3))
T0 = datetime.datetime(2026, 12, 19, 12, 0, tzinfo=IST).timestamp()
DK, SAAT = 60, 3600
SHA = "a" * 64
YARIS = KOK / "tests" / "v4_oracle" / "deneme_yaris.py"
SEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
AYAR = {
    "neon_gunluk_tavan": 10, "astra_gunluk_tavan": 6,
    "oncelik_paylari": {"voice": 1.0, "news": 0.8, "komixi": 0.6, "backfill": 0.5},
    "oncelik_tabanlari": {"voice": 0.0, "news": 0.0, "komixi": 0.1, "backfill": 0.0},
}


def kimlik(asama="inceleme", clip="klip1", medya=SHA, kural="4"):
    return bs.Kimlik(clip, medya, asama, kural)


class DepoTaban(unittest.TestCase):
    def setUp(self):
        self.vd = pathlib.Path(tempfile.mkdtemp(prefix="v4f-"))
        self.addCleanup(shutil.rmtree, self.vd, True)

    # kısa yardımcılar ------------------------------------------------------------------------------------------
    def al(self, k, t, **ek):
        return bs.deneme_al(k, veri_dizin=self.vd, simdi=t, **ek)

    def gonder(self, k, tid, sag, t):
        return bs.gonderim_al(k, tid, sag, veri_dizin=self.vd, simdi=t)

    def bitir(self, k, tid, sonuc, t):
        return bs.deneme_bitir(k, tid, sonuc, veri_dizin=self.vd, simdi=t)

    def depo(self):
        return json.loads((self.vd / "denemeler.json").read_text(encoding="utf-8"))

    def kayit(self, k):
        return self.depo()["kayitlar"][k.anahtar]

    def sayac(self, k):
        g = self.depo()["gonderimler"].get(k.gonderim_anahtari, {})
        return g.get("neon", 0), g.get("astra", 0)


# ================================================================================================= T-F2
class _Bozuk(Exception):
    """Tanınmayan, yeni bir hata türü."""


class AnlikDepoDolu(Exception):
    pass


class AnlikDepoYok(Exception):
    pass


class AnlikBozuldu(Exception):
    pass


class TF2(unittest.TestCase):
    def test_bilinmeyen_her_hata_gecicidir_ve_sayilir(self):
        ornekler = [
            OSError("disk"), FileNotFoundError("yok"), PermissionError("izin"), RuntimeError("x"), ValueError("x"),
            KeyError("x"), ZeroDivisionError(), _Bozuk("yeni"), bm.BuyukModelHatasi("cli"),
            bm.BuyukModelCliHatasi("cli", cli_metni="x") if _cli_hatasi_kurulur() else bm.BuyukModelHatasi("cli2"),
            MemoryError(), AssertionError("x"), UnicodeDecodeError("utf-8", b"x", 0, 1, "bozuk"),
        ]
        for e in ornekler:
            with self.subTest(type(e).__name__):
                s = bs.siniflandir(e, simdi=T0)
                self.assertIs(s.durum, bs.Durum.GECICI)
                self.assertIsNone(s.bekle_epoch)      # bekleme değil: sayılan deneme
                self.assertTrue(s.neden)

    def test_zaman_asimi_gecicidir_kalici_degil(self):
        e = subprocess.TimeoutExpired(cmd=["gemini"], timeout=240)
        s = bs.siniflandir(e, simdi=T0)
        self.assertIs(s.durum, bs.Durum.GECICI)
        self.assertEqual(s.neden, "zaman_asimi")
        self.assertIsNone(s.bekle_epoch)

        def asama():
            raise e
        self.assertIs(bs.calistir("inceleme", asama, simdi=T0).durum, bs.Durum.GECICI)

    def test_hicbir_yerlesik_hata_kalici_siniflanmaz(self):
        sayi = 0
        for ad in dir(builtins):
            tur = getattr(builtins, ad)
            if not (isinstance(tur, type) and issubclass(tur, Exception)):
                continue
            try:
                e = tur("x")
            except Exception:  # noqa: BLE001 — tek argümanla kurulamayan türler
                continue
            sayi += 1
            self.assertIsNot(bs.siniflandir(e, simdi=T0).durum, bs.Durum.KALICI, ad)
        self.assertGreater(sayi, 40)

    def test_bekleme_siniflari_bekle_epoch_tasir(self):
        sifir = bm._ist_sonra_str(SAAT, T0)
        beklenen = bm._tarih_epoch(sifir)
        self.assertLess(abs(beklenen - (T0 + SAAT)), 61)
        satirlar = [
            ("kota", bm.BuyukModelEngelli("kota", en_erken_sifirlama=sifir), beklenen),
            ("butce", bm.BuyukModelButceDoldu("butce", en_erken_sifirlama=sifir), beklenen),
            ("kilit", bm.BuyukModelKilitMesgul("kilit"), T0 + 300),
            ("sifirlamasiz", bm.BuyukModelEngelli("kota"), T0 + SAAT),
            ("gecmis sifirlama", bm.BuyukModelEngelli("kota", en_erken_sifirlama=bm._ist_sonra_str(-SAAT, T0)), T0 + 300),
            ("anlik depo dolu", AnlikDepoDolu("dolu"), T0 + SAAT),
            ("anlik depo yok", AnlikDepoYok("yok"), T0 + SAAT),
        ]
        for ad, e, bekle in satirlar:
            with self.subTest(ad):
                s = bs.siniflandir(e, simdi=T0)
                self.assertIs(s.durum, bs.Durum.GECICI)
                self.assertEqual(s.bekle_epoch, bekle)

    def test_anlik_bozuldu_medya_degisti_ve_sayilir(self):
        s = bs.siniflandir(AnlikBozuldu("m3"), simdi=T0)
        self.assertEqual((s.durum, s.neden, s.bekle_epoch), (bs.Durum.GECICI, "medya_degisti", None))

    def test_kalici_yalniz_dolu_kanitla_kurulur(self):
        for bos in (None, "", "   ", {}, [], (), 0, False):
            with self.subTest(repr(bos)):
                with self.assertRaises(ValueError):
                    bs.Sonuc.kalici("ret", bos)
                with self.assertRaises(ValueError):
                    bs.Sonuc(bs.Durum.KALICI, neden="ret", kanit=bos)
        kanit = {"medya_sha256": SHA, "asama_anahtari": "x"}
        s = bs.Sonuc.kalici("ret", kanit)
        self.assertEqual((s.durum, s.kanit, s.neden), (bs.Durum.KALICI, kanit, "ret"))

    def test_calistir_asamanin_tek_istisna_siniridir(self):
        tamam = bs.Sonuc.tamam({"puan": 7}, "kanit")
        self.assertIs(bs.calistir("a", lambda: tamam), tamam)
        self.assertEqual((tamam.durum, tamam.deger, tamam.kanit), (bs.Durum.TAMAM, {"puan": 7}, "kanit"))
        kalici = bs.Sonuc.kalici("ret", "kanit")
        self.assertIs(bs.calistir("a", lambda: kalici), kalici)
        ham = bs.calistir("a", lambda: {"puan": 7})          # Sonuc dönmeyen aşama tamam sayılmaz
        self.assertIs(ham.durum, bs.Durum.GECICI)

        def patlar():
            raise _Bozuk("x")
        self.assertIs(bs.calistir("a", patlar).durum, bs.Durum.GECICI)

        def kesilir():
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            bs.calistir("a", kesilir)

    def test_kimlik_ayirici_ve_bos_parca_kabul_etmez(self):
        for parcalar in (("a|b", SHA, "x", "4"), ("", SHA, "x", "4"), ("a", SHA, "x", ""), ("a", SHA, "x|y", "4"),
                         ("a", None, "x", "4")):
            with self.subTest(parcalar):
                with self.assertRaises(ValueError):
                    bs.Kimlik(*parcalar)
        k = bs.Kimlik("a", bs.MEDYA_YOK, "alim", "4")
        self.assertEqual((k.anahtar, k.gonderim_anahtari), ("a|medya_yok|alim|4", "a|medya_yok|4"))


def _cli_hatasi_kurulur():
    try:
        bm.BuyukModelCliHatasi("cli", cli_metni="x")
        return True
    except TypeError:
        return False


# ================================================================================================= T-F4 (depo)
class TF4b(DepoTaban):
    def test_talep_kosmadan_once_sayilir_gonderimden_sonra_olum_sayili_kalir(self):
        k = kimlik()
        bg.kur(self.vd, simdi=T0, denetim=False)
        izin = self.al(k, T0, sure_sn=240)
        self.assertTrue(izin.var)
        self.assertTrue(izin.talep_id)
        kayit = self.kayit(k)                              # henüz hiçbir şey koşmadı: deneme şimdiden sayılı
        self.assertEqual(kayit["sayi"], 1)
        self.assertEqual(kayit["ilk_epoch"], T0)
        self.assertEqual(kayit["talep"], {"id": izin.talep_id, "bitis_epoch": T0 + 240 + 600, "gonderim": {}})

        self.assertTrue(self.gonder(k, izin.talep_id, "neon", T0 + 1))
        bm_defter = bm._bm_defter()
        bm_defter.ayir("neon", "komixi", simdi=T0 + 1, veri_dizin=self.vd, ayar=AYAR)
        # ... süreç gönderimden sonra öldü: deneme_bitir yok, iade yok.

        baska = self.al(k, T0 + 10)                        # talep canlıyken ikinci koşu başlamaz
        self.assertEqual((baska.var, baska.neden, baska.sonraki_epoch, baska.talep_id),
                         (False, "baska_kosu", T0 + 840, None))

        sonra = self.al(k, T0 + 841)                       # talep süresi doldu: sayılı deneme, 15 dk bekleme
        self.assertEqual((sonra.var, sonra.neden, sonra.sonraki_epoch), (False, "bekleme", T0 + 840 + 15 * DK))
        kayit = self.kayit(k)
        self.assertEqual((kayit["sayi"], kayit["talep"], kayit["son_neden"]), (1, None, "talep_suresi_doldu"))
        self.assertEqual(self.sayac(k), (1, 0))            # gönderim sayacı yerinde
        self.assertEqual(bm.butce_ozeti(veri_dizin=self.vd, ayar=AYAR, simdi=T0 + 841)["toplam"]["neon"], 1)

        yeniden = self.al(k, T0 + 840 + 15 * DK)
        self.assertTrue(yeniden.var)
        self.assertNotEqual(yeniden.talep_id, izin.talep_id)
        self.assertEqual(self.kayit(k)["sayi"], 2)


class TF4c(DepoTaban):
    def test_ucretli_hatadan_sonra_kota_beklemesi_bir_kez_sayilir_iade_yok(self):
        k = kimlik()
        izin = self.al(k, T0)
        self.assertTrue(self.gonder(k, izin.talep_id, "neon", T0))

        def asama():
            raise bm.BuyukModelEngelli("kota", en_erken_sifirlama=bm._ist_sonra_str(2 * SAAT, T0))
        sonuc = bs.calistir("inceleme", asama, simdi=T0 + 5)
        self.assertTrue(self.bitir(k, izin.talep_id, sonuc, T0 + 5))
        kayit = self.kayit(k)
        self.assertEqual((kayit["sayi"], kayit["talep"]), (1, None))
        self.assertEqual(kayit["sonraki_epoch"], sonuc.bekle_epoch)   # bekleme 15 dk'dan uzun: kota bitişi geçerli
        self.assertEqual(self.sayac(k), (1, 0))                       # gönderildi: sayaçtan iade yok
        self.assertFalse(self.bitir(k, izin.talep_id, sonuc, T0 + 6))  # ikinci bitiriş hiçbir şeyi değiştirmez
        self.assertEqual(self.kayit(k)["sayi"], 1)

    def test_gonderimsiz_bekleme_sayilmaz_ve_talebi_birakir(self):
        k = kimlik()
        t = T0
        for tur in range(10):                              # on kez üst üste bütçe/kota/kilit beklemesi
            izin = self.al(k, t)
            self.assertTrue(izin.var, tur)
            hata = (bm.BuyukModelButceDoldu("butce", en_erken_sifirlama=bm._ist_sonra_str(SAAT, t)),
                    bm.BuyukModelKilitMesgul("kilit"), AnlikDepoDolu("dolu"))[tur % 3]

            def asama(hata=hata):
                raise hata
            sonuc = bs.calistir("inceleme", asama, simdi=t)
            self.assertTrue(self.bitir(k, izin.talep_id, sonuc, t))
            kayit = self.kayit(k)
            self.assertEqual((kayit["sayi"], kayit["talep"]), (0, None), tur)
            self.assertEqual(kayit["sonraki_epoch"], sonuc.bekle_epoch)
            erken = self.al(k, sonuc.bekle_epoch - 1)
            self.assertEqual((erken.var, erken.neden, erken.sonraki_epoch), (False, "bekleme", sonuc.bekle_epoch))
            t = sonuc.bekle_epoch
        self.assertEqual(self.sayac(k), (0, 0))
        self.assertEqual(bs.tikananlar(veri_dizin=self.vd, simdi=t), [])

    def test_yerel_is_hatasi_gonderimsiz_de_sayilir(self):
        k = kimlik("prob")
        izin = self.al(k, T0)
        self.assertTrue(self.bitir(k, izin.talep_id, bs.siniflandir(OSError("ffprobe")), T0 + 3))
        kayit = self.kayit(k)
        self.assertEqual((kayit["sayi"], kayit["sonraki_epoch"], kayit["son_epoch"]), (1, T0 + 3 + 15 * DK, T0 + 3))   # bekleme hatanın bittiği andan sayılır (DAc9)


class TF4d(DepoTaban):
    def benzet(self, aralik_sn, asama_adlari, saat=24):
        """Kalıcı olarak bozuk aşamalar: her verilen denemede Neon ve Astra'ya birer gönderim dener, hep hata alır."""
        gonderim = {"neon": 0, "astra": 0}
        zamanlar = {a: [] for a in asama_adlari}
        for adim in range(int(saat * SAAT / aralik_sn) + 1):
            t = T0 + adim * aralik_sn
            for a in asama_adlari:
                k = kimlik(a)
                izin = self.al(k, t)
                if not izin.var:
                    continue
                zamanlar[a].append(t - T0)
                giden = 0
                for sag in ("neon", "astra"):
                    if self.gonder(k, izin.talep_id, sag, t):
                        gonderim[sag] += 1
                        giden += 1
                sonuc = (bs.Sonuc.gecici("model_hatasi") if giden
                         else bs.Sonuc.gecici("gonderim_tavani", bekle_epoch=t + SAAT))
                self.bitir(k, izin.talep_id, sonuc, t + 1)
        return gonderim, zamanlar, T0 + saat * SAAT

    def test_tek_asama_dort_denemede_tikanir(self):
        for aralik in (SAAT, 3 * SAAT, 7 * DK):
            with self.subTest(aralik=aralik):
                shutil.rmtree(self.vd, True)
                gonderim, zamanlar, son = self.benzet(aralik, ["inceleme"])
                z = zamanlar["inceleme"]
                self.assertEqual(len(z), 4)                        # dört deneme, sonra dur
                for i, bekleme in enumerate(bs.BEKLEMELER_SN):     # en az 15 dk / 1 sa / 4 sa, hata bitiminden
                    serbest = z[i] + 1 + bekleme                   # benzetim hatayı başlangıçtan 1 sn sonra bitirir
                    self.assertGreaterEqual(z[i + 1], serbest)
                    self.assertLess(z[i + 1] - aralik, serbest)    # zamanlayıcı ilk uygun tura yuvarlar
                self.assertEqual(gonderim, {"neon": 4, "astra": 4})
                izin = self.al(kimlik(), son)
                self.assertEqual((izin.var, izin.neden, izin.talep_id), (False, "tikandi", None))
                self.assertTrue(izin.tikandi)
                tik = bs.tikananlar(veri_dizin=self.vd, simdi=son)
                self.assertEqual([(x["clip"], x["asama"], x["neden"], x.get("saglayicilar")) for x in tik],
                                 [("klip1", "inceleme", "deneme_tavani", None),
                                  ("klip1", None, "gonderim_tavani", ["astra"])])

    def test_cok_asamada_gonderim_tavani_asilmaz(self):
        asamalar = ["inceleme", "juri", "kopru", "gorunurluk", "karar"]
        for aralik in (SAAT, 3 * SAAT):
            with self.subTest(aralik=aralik):
                shutil.rmtree(self.vd, True)
                gonderim, _z, son = self.benzet(aralik, asamalar)
                self.assertEqual(gonderim, {"neon": 8, "astra": 4})   # 5 aşama x 4 deneme = 20 isterdi
                self.assertEqual(self.sayac(kimlik()), (8, 4))
                for a in asamalar:
                    izin = self.al(kimlik(a), son)
                    self.assertFalse(izin.var, a)
                    self.assertTrue(izin.tikandi, a)
                    self.assertIn(izin.neden, ("tikandi", "gonderim_tavani"))
                nedenler = {x["neden"] for x in bs.tikananlar(veri_dizin=self.vd, simdi=son)}
                self.assertIn("gonderim_tavani", nedenler)

    def test_tek_saglayici_tavani_yalniz_o_saglayiciyi_kapatir(self):
        for i in range(4):                                         # Astra 4/4, Neon 0/8
            k = kimlik(f"a{i}")
            izin = self.al(k, T0)
            self.assertTrue(self.gonder(k, izin.talep_id, "astra", T0))
            self.bitir(k, izin.talep_id, bs.Sonuc.tamam(1, "k"), T0)
        k = kimlik("yeni")
        yalniz_astra = self.al(k, T0, saglayicilar=("astra",))
        self.assertEqual((yalniz_astra.var, yalniz_astra.neden, yalniz_astra.tikandi), (False, "gonderim_tavani", True))
        self.assertNotIn(k.anahtar, self.depo()["kayitlar"])       # reddedilen istek kayıt açmaz
        izin = self.al(k, T0)                                      # Neon'da yer var: aşama başlar
        self.assertTrue(izin.var)
        self.assertFalse(self.gonder(k, izin.talep_id, "astra", T0))
        self.assertTrue(self.gonder(k, izin.talep_id, "neon", T0))
        self.assertFalse(self.gonder(k, izin.talep_id, "bilinmeyen", T0))
        self.assertEqual(self.sayac(k), (1, 4))


class TF4f(DepoTaban):
    def basarisiz(self, k, t, sag="neon"):
        izin = self.al(k, t)
        self.assertTrue(izin.var, (k.asama, t - T0, izin))
        self.assertTrue(self.gonder(k, izin.talep_id, sag, t))
        self.assertTrue(self.bitir(k, izin.talep_id, bs.Sonuc.gecici("model_hatasi"), t))

    def test_basari_yeni_dokum_ve_yeniden_baslatma_tavani_sifirlamaz(self):
        k = kimlik("inceleme")
        self.basarisiz(k, T0)
        self.basarisiz(k, T0 + 15 * DK)
        self.basarisiz(k, T0 + 15 * DK + SAAT)
        t = T0 + 15 * DK + SAAT + 4 * SAAT
        izin = self.al(k, t)
        self.assertTrue(self.gonder(k, izin.talep_id, "neon", t))
        self.assertTrue(self.bitir(k, izin.talep_id, bs.Sonuc.tamam({"ok": True}, "kanit"), t))
        kayit = self.kayit(k)
        self.assertEqual((kayit["sayi"], kayit["sonraki_epoch"], kayit["talep"]), (0, 0, None))   # bekleme silindi
        self.assertEqual(self.sayac(k), (4, 0))                                                    # sayaç silinmedi

        k2 = kimlik("inceleme#dokum2")                     # düzeltilmiş döküm: yeni aşama anahtarı, aynı klip/medya/kural
        self.basarisiz(k2, t)
        self.basarisiz(k2, t + 15 * DK)
        self.basarisiz(k2, t + 15 * DK + SAAT)
        self.basarisiz(k2, t + 15 * DK + 5 * SAAT)
        self.assertEqual(self.sayac(k), (8, 0))
        importlib.reload(bs)                                # yeniden başlatma: bellekte hiçbir şey yok
        self.assertEqual(self.sayac(k), (8, 0))

        t3 = t + 30 * SAAT
        k3 = kimlik("inceleme#dokum3")
        ret = self.al(k3, t3, saglayicilar=("neon",))
        self.assertEqual((ret.var, ret.neden), (False, "gonderim_tavani"))
        izin3 = self.al(k3, t3)                             # Astra'da yer var diye başlasa da Neon gönderemez
        self.assertTrue(izin3.var)
        self.assertFalse(self.gonder(k3, izin3.talep_id, "neon", t3))
        izin1 = self.al(k, t3)                              # başarıyla bitmiş ilk aşama da Neon gönderemez
        self.assertTrue(izin1.var)
        self.assertFalse(self.gonder(k, izin1.talep_id, "neon", t3))
        self.assertEqual(self.sayac(k), (8, 0))

    def test_kalici_tamamlanmadan_sonra_olum_ayri_satir(self):
        k = kimlik("juri")
        izin = self.al(k, T0, sure_sn=240)
        self.assertTrue(self.gonder(k, izin.talep_id, "astra", T0))
        # aşama sonucu kalıcı yazıldı, deneme_bitir'den önce süreç öldü.
        bitis = T0 + 840
        yeni = self.al(k, bitis + 15 * DK)
        self.assertTrue(yeni.var)
        self.assertEqual(self.kayit(k)["sayi"], 2)
        # yeniden başlayan koşu saklı sonucu kullanır: gönderim yok, tamam.
        self.assertTrue(self.bitir(k, yeni.talep_id, bs.Sonuc.tamam("sakli", "kanit"), bitis + 15 * DK + 1))
        self.assertEqual(self.kayit(k)["sayi"], 0)
        self.assertEqual(self.sayac(k), (0, 1))

    def test_bayat_talep_gonderim_alamaz_ve_bitiremez(self):
        k = kimlik()
        eski = self.al(k, T0, sure_sn=60)
        bitis = T0 + 660
        self.assertFalse(self.gonder(k, eski.talep_id, "neon", bitis))        # süresi dolan talep (devralınmadan)
        self.assertTrue(self.gonder(k, eski.talep_id, "neon", bitis - 1))     # son canlı an
        yeni = self.al(k, bitis + 15 * DK)
        self.assertTrue(yeni.var)
        once = self.depo()
        self.assertFalse(self.gonder(k, eski.talep_id, "neon", bitis + 15 * DK + 1))
        self.assertFalse(self.gonder(k, "uydurma-kimlik", "neon", bitis + 15 * DK + 1))
        self.assertFalse(self.bitir(k, eski.talep_id, bs.Sonuc.tamam(1, "k"), bitis + 15 * DK + 1))
        self.assertFalse(bs.gonderim_geri(k, eski.talep_id, "neon", iade=True, veri_dizin=self.vd,
                                          simdi=bitis + 15 * DK + 1))
        self.assertEqual(self.depo(), once)
        self.assertTrue(self.gonder(k, yeni.talep_id, "neon", bitis + 15 * DK + 1))
        self.assertEqual(self.sayac(k), (2, 0))

    def test_gonderim_geri_yalniz_kanitli_iadeyle_ve_bir_kez(self):
        k = kimlik()
        izin = self.al(k, T0)
        self.assertTrue(self.gonder(k, izin.talep_id, "neon", T0))
        for kanitsiz in (False, None, 0, "evet", 1):
            self.assertFalse(bs.gonderim_geri(k, izin.talep_id, "neon", iade=kanitsiz, veri_dizin=self.vd, simdi=T0))
        self.assertEqual(self.sayac(k), (1, 0))
        self.assertFalse(bs.gonderim_geri(k, izin.talep_id, "astra", iade=True, veri_dizin=self.vd, simdi=T0))
        self.assertTrue(bs.gonderim_geri(k, izin.talep_id, "neon", iade=True, veri_dizin=self.vd, simdi=T0))
        self.assertEqual(self.sayac(k), (0, 0))
        self.assertEqual(self.kayit(k)["talep"]["gonderim"], {"neon": 0})
        self.assertFalse(bs.gonderim_geri(k, izin.talep_id, "neon", iade=True, veri_dizin=self.vd, simdi=T0))
        self.assertEqual(self.sayac(k), (0, 0))
        # gönderilmediği kanıtlanan deneme, beklemeyle biterse sayılmaz
        self.assertTrue(self.bitir(k, izin.talep_id, bs.Sonuc.gecici("butce", bekle_epoch=T0 + SAAT), T0 + 1))
        self.assertEqual(self.kayit(k)["sayi"], 0)


class TF4Depo(DepoTaban):
    def test_bozuk_depo_deneme_baslatmaz_ret_uretmez(self):
        k = kimlik()
        bozuklar = {
            "cop": b"{bozuk",
            "eski surum": json.dumps({"surum": 2, "kayitlar": {}, "gonderimler": {}, "gecmis": []}).encode(),
            "cift anahtar": b'{"surum": 3, "kayitlar": {}, "kayitlar": {}, "gonderimler": {}, "gecmis": []}',
            "eksik alan": json.dumps({"surum": 3, "kayitlar": {}}).encode(),
            "negatif sayac": json.dumps({"surum": 3, "kayitlar": {}, "gecmis": [],
                                         "gonderimler": {k.gonderim_anahtari: {"neon": -1, "astra": 0, "tur": 0}}}).encode(),
            "sayi tavan ustu": json.dumps({"surum": 3, "gonderimler": {}, "gecmis": [], "kayitlar": {k.anahtar: {
                "sayi": 9, "ilk_epoch": 0, "son_epoch": 0, "sonraki_epoch": 0, "son_neden": "", "talep": None}}}).encode(),
            "bos dosya": b"",
        }
        yol = self.vd / "denemeler.json"
        for ad, ham in bozuklar.items():
            with self.subTest(ad):
                yol.write_bytes(ham)
                izin = self.al(k, T0)
                self.assertEqual((izin.var, izin.neden, izin.talep_id, izin.tikandi), (False, "depo_bozuk", None, False))
                self.assertFalse(self.gonder(k, "x", "neon", T0))
                self.assertFalse(self.bitir(k, "x", bs.Sonuc.tamam(1, "k"), T0))
                with self.assertRaises(bs.DepoKapali):
                    bs.tikananlar(veri_dizin=self.vd, simdi=T0)
                with self.assertRaises(bs.DepoKapali):
                    bs.yeni_tur("klip1", "sahip", veri_dizin=self.vd, simdi=T0)
                self.assertEqual(yol.read_bytes(), ham)

    def test_kilitlenemeyen_depo_deneme_baslatmaz(self):
        k = kimlik()
        izin = self.al(k, T0)
        once = (self.vd / "denemeler.json").read_bytes()
        with mock.patch.object(bs, "KILIT_BEKLE_SN", 0.05), \
                bm_depo.kilit(bm_depo.kilit_yolu(self.vd / "denemeler.json"), 1.0):
            k2 = kimlik("juri")
            ret = self.al(k2, T0)
            self.assertEqual((ret.var, ret.neden, ret.talep_id), (False, "kilit_mesgul", None))
            self.assertFalse(self.gonder(k, izin.talep_id, "neon", T0))
        self.assertEqual((self.vd / "denemeler.json").read_bytes(), once)
        self.assertTrue(self.gonder(k, izin.talep_id, "neon", T0))

    def test_depo_semasi_plandaki_gibi(self):
        k = kimlik()
        izin = self.al(k, T0)
        self.gonder(k, izin.talep_id, "neon", T0)
        d = self.depo()
        self.assertEqual(set(d), {"surum", "kayitlar", "gonderimler", "gecmis"})
        self.assertEqual(d["surum"], 3)
        self.assertEqual(set(d["kayitlar"][f"klip1|{SHA}|inceleme|4"]),
                         {"sayi", "ilk_epoch", "son_epoch", "sonraki_epoch", "son_neden", "talep"})
        self.assertEqual(d["gonderimler"], {f"klip1|{SHA}|4": {"neon": 1, "astra": 0, "tur": 0}})
        self.assertEqual(d["gecmis"], [])

    def test_yeni_tur_beklemeyi_ve_tavani_acar_gecmise_yazar(self):
        k, diger = kimlik(), kimlik(clip="klip2")
        for kk in (k, diger):
            t = T0
            for bekle in (15 * DK, SAAT, 4 * SAAT, 0):
                izin = self.al(kk, t)
                self.gonder(kk, izin.talep_id, "neon", t)
                self.bitir(kk, izin.talep_id, bs.Sonuc.gecici("model_hatasi"), t)
                t += bekle
        son = T0 + 6 * SAAT
        self.assertEqual(self.al(k, son).neden, "tikandi")
        self.assertEqual(bs.yeni_tur("klip1", "sahip: yeniden-degerlendir", veri_dizin=self.vd, simdi=son), 1)
        d = self.depo()
        self.assertNotIn(k.anahtar, d["kayitlar"])
        self.assertEqual(d["gonderimler"][k.gonderim_anahtari], {"neon": 0, "astra": 0, "tur": 1})
        self.assertEqual(d["gecmis"], [{"clip": "klip1", "tur": 1, "neden": "sahip: yeniden-degerlendir", "epoch": son}])
        self.assertEqual(d["kayitlar"][diger.anahtar]["sayi"], 4)            # başka klip etkilenmez
        self.assertEqual(d["gonderimler"][diger.gonderim_anahtari], {"neon": 4, "astra": 0, "tur": 0})
        izin = self.al(k, son)
        self.assertTrue(izin.var)
        self.assertEqual(bs.yeni_tur("klip1", "x", veri_dizin=self.vd, simdi=son + 1), None)   # canlı talep varken olmaz
        self.assertEqual(len(self.depo()["gecmis"]), 1)
        self.bitir(k, izin.talep_id, bs.Sonuc.gecici("model_hatasi"), son + 2)
        self.assertEqual(bs.yeni_tur("klip1", "ikinci", veri_dizin=self.vd, simdi=son + 3), 2)
        with self.assertRaises(ValueError):
            bs.yeni_tur("klip1", "  ", veri_dizin=self.vd, simdi=son + 4)


class TF4a(DepoTaban):
    def kos(self, tur, asamalar):
        basla = time.time() + 2.0
        isciler = [subprocess.Popen([sys.executable, "-B", str(YARIS), str(ARACLAR), str(self.vd), tur, a,
                                     repr(basla), repr(T0)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                   for a in asamalar]
        cikti = []
        for p in isciler:
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, err.decode("utf-8", "replace")[-400:])
            cikti.append(int(out.decode("ascii").strip()))
        return cikti

    def test_ayni_asama_icin_yarisan_iscilerden_biri_kosar(self):
        for tur in range(2):
            with self.subTest(tur=tur):
                shutil.rmtree(self.vd, True)
                self.assertEqual(sum(self.kos("talep", ["ortak"] * 6)), 1)
                self.assertEqual(self.depo()["kayitlar"][f"klip-yaris|{'c' * 64}|ortak|4"]["sayi"], 1)

    def test_son_gonderim_hakki_icin_yarisanlardan_biri_gonderir(self):
        for tur in range(2):
            with self.subTest(tur=tur):
                shutil.rmtree(self.vd, True)
                for i in range(7):                                   # Neon 7/8: tek hak kaldı
                    k = bs.Kimlik("klip-yaris", "c" * 64, f"on{i}", "4")
                    izin = self.al(k, T0)
                    self.assertTrue(self.gonder(k, izin.talep_id, "neon", T0))
                    self.bitir(k, izin.talep_id, bs.Sonuc.tamam(1, "k"), T0)
                self.assertEqual(sum(self.kos("gonderim", [f"y{i}" for i in range(5)])), 1)
                self.assertEqual(self.depo()["gonderimler"][f"klip-yaris|{'c' * 64}|4"]["neon"], 8)


# ================================================================================================= T-F4e / T-F7 (cagir)
class SayanGonderim:
    """`bs.Gonderim` sarmalayıcısı: çağrıları sayar."""

    def __init__(self, ic):
        self.ic, self.alinan, self.geri_verilen = ic, [], []

    def al(self, saglayici):
        r = self.ic.al(saglayici)
        self.alinan.append((saglayici, r))
        return r

    def geri(self, saglayici, *, iade=True):
        r = self.ic.geri(saglayici, iade=iade)
        self.geri_verilen.append((saglayici, iade, r))
        return r


class CagirTaban(DepoTaban):
    def setUp(self):
        super().setUp()
        ortam = {k: v for k, v in os.environ.items() if not k.startswith("BUYUK_MODEL_")}
        ortam["KOTA_DURUMU_YOLU"] = str(self.vd / "bos_kota.json")
        yama = mock.patch.dict(os.environ, ortam, clear=True)
        yama.start()
        self.addCleanup(yama.stop)
        self.cagrilar = []

    def calistirici(self, davranis):
        def f(**kw):
            self.cagrilar.append(kw["saglayici"])
            return davranis(**kw)
        return f

    def cagir(self, davranis, **ek):
        ek.setdefault("onbellek", False)
        ek.setdefault("retry_bekle_sn", 0)
        return bm.cagir("juri", "puanla", sema=SEMA, ayar=AYAR, veri_dizin=self.vd, simdi=T0,
                        calistirici=self.calistirici(davranis), **ek)

    def kullanilan(self):
        return bm.butce_ozeti(veri_dizin=self.vd, ayar=AYAR, simdi=T0)["toplam"]


def _zaman_asimi(**kw):
    raise subprocess.TimeoutExpired(cmd=["cli"], timeout=1)


def _gecici_503(**kw):
    raise bm.BuyukModelHatasi("HTTP 503 Service Unavailable")


def _sema_disi(**kw):
    return '{"ok": "belki"}', {}


def _tamam(**kw):
    return '{"ok": true}', {}


def _gonderim_oncesi(**kw):
    raise bm._GonderimOncesiHata("ffmpeg hazırlık zaman aşımı")


class TF4e(CagirTaban):
    def test_tek_gonderim_ic_tekrari_kapatir(self):
        for ad, davranis in (("zaman asimi", _zaman_asimi), ("gecici 503", _gecici_503), ("sema disi", _sema_disi)):
            with self.subTest(ad):
                self.cagrilar.clear()
                once = self.kullanilan()["neon"]
                with self.assertRaises(bm.BuyukModelHatasi) as c:
                    self.cagir(davranis, yedek_izin=False, tek_gonderim=True)
                self.assertNotIsInstance(c.exception, bm.BuyukModelEngelli)   # aşamaya hata olarak döner, bekleme değil
                self.assertEqual(self.cagrilar, ["gemini"])                    # tek gönderim
                self.assertEqual(self.kullanilan()["neon"] - once, 1)         # tek rezervasyon
                self.assertIs(bs.siniflandir(c.exception, simdi=T0).bekle_epoch, None)

    def test_tek_gonderim_hatadan_sonra_yedek_saglayiciya_gecmez(self):
        with self.assertRaises(bm.BuyukModelHatasi):
            self.cagir(_gecici_503, tercih="astra", yedek_izin=True, tek_gonderim=True)
        self.assertEqual(self.cagrilar, ["codex"])
        self.assertEqual(self.kullanilan(), {"neon": 0, "astra": 1})

    def test_tek_gonderim_basarida_tek_cagri(self):
        r = self.cagir(_tamam, yedek_izin=False, tek_gonderim=True)
        self.assertEqual((r["veri"], r["saglayici"]), ({"ok": True}, "gemini"))
        self.assertEqual(self.cagrilar, ["gemini"])

    def test_varsayilan_davranis_degismedi_ic_tekrar_surer(self):
        for ad, davranis in (("zaman asimi", _zaman_asimi), ("gecici 503", _gecici_503), ("sema disi", _sema_disi)):
            with self.subTest(ad):
                self.cagrilar.clear()
                once = self.kullanilan()["neon"]
                with self.assertRaises(bm.BuyukModelEngelli):
                    self.cagir(davranis, yedek_izin=False)
                self.assertEqual(self.cagrilar, ["gemini", "gemini"])
                self.assertEqual(self.kullanilan()["neon"] - once, 2)


class TF7(CagirTaban):
    def setUp(self):
        super().setUp()
        bg.kur(self.vd, simdi=T0, denetim=False)
        self.k = kimlik("juri")
        self.izin = self.al(self.k, T0)
        self.kanca = SayanGonderim(bs.Gonderim(self.k, self.izin.talep_id, veri_dizin=self.vd, simdi=T0))

    def test_basarili_cagri_saglayici_basina_bir_gonderim_sayar(self):
        r = self.cagir(_tamam, tercih="astra", tek_gonderim=True, gonderim=self.kanca)
        self.assertEqual(r["saglayici"], "codex")
        self.assertEqual(self.kanca.alinan, [("astra", True)])
        self.assertEqual(self.kanca.geri_verilen, [])
        self.assertEqual(self.sayac(self.k), (0, 1))
        self.assertEqual(self.kayit(self.k)["talep"]["gonderim"], {"astra": 1})
        self.assertEqual(self.kullanilan(), {"neon": 0, "astra": 1})

    def test_gonderim_oncesi_hata_bir_kez_iade_eder_sayaci_bir_kez_dusurur(self):
        with self.assertRaises(bm.BuyukModelYerelHata):      # DAc3: yerel hata sağlayıcı beklemesi değildir
            self.cagir(_gonderim_oncesi, tercih="astra", yedek_izin=True, tek_gonderim=True, gonderim=self.kanca)
        self.assertEqual(self.cagrilar, ["codex", "gemini"])
        self.assertEqual(self.kanca.alinan, [("astra", True), ("neon", True)])
        self.assertEqual(self.kanca.geri_verilen, [("astra", True, True), ("neon", True, True)])
        self.assertEqual(self.sayac(self.k), (0, 0))
        self.assertEqual(self.kayit(self.k)["talep"]["gonderim"], {"astra": 0, "neon": 0})
        self.assertEqual(self.kullanilan(), {"neon": 0, "astra": 0})

    def test_gercek_hazirlik_zaman_asimi_sifir_gonderim_sifir_net_harcama(self):
        video = self.vd / "klip.mp4"
        video.write_bytes(b"\x00" * 64)

        @contextlib.contextmanager
        def sahte_ev():
            d = pathlib.Path(tempfile.mkdtemp(prefix="v4f-ev-"))
            try:
                yield d, d
            finally:
                shutil.rmtree(d, True)

        def hazirlik_patlar(*a, **kw):
            raise bm.BuyukModelHatasi("ffmpeg zaman aşımı (hazırlık)")

        with mock.patch.object(bm, "gemini_komutu", return_value=["gemini-yok"]), \
                mock.patch.object(bm, "_izole_gemini_home", sahte_ev), \
                mock.patch.object(bm, "medya_proxy_hazirla", hazirlik_patlar), \
                mock.patch.object(bm.subprocess, "run") as kos, mock.patch.object(bm.subprocess, "Popen") as ac:
            with self.assertRaises(bm.BuyukModelYerelHata) as c:
                bm.cagir("inceleme", "izle", medya=video, sema=SEMA, ayar=AYAR, veri_dizin=self.vd, simdi=T0,
                         onbellek=False, retry_bekle_sn=0, tek_gonderim=True, gonderim=self.kanca)
        self.assertEqual((kos.call_count, ac.call_count), (0, 0))          # CLI hiç başlatılmadı
        self.assertEqual(self.kanca.alinan, [("neon", True)])
        self.assertEqual(self.kanca.geri_verilen, [("neon", True, True)])
        self.assertEqual(self.sayac(self.k), (0, 0))
        self.assertEqual(self.kullanilan(), {"neon": 0, "astra": 0})
        # DAc3: yerel hazırlık hatası gönderimsiz ve bütçesiz ama SAYILAN bir denemedir
        sonuc = bs.siniflandir(c.exception, simdi=T0)
        self.assertEqual((sonuc.neden, sonuc.bekle_epoch), ("yerel_hazirlik", None))
        self.assertTrue(self.bitir(self.k, self.izin.talep_id, sonuc, T0 + 1))
        self.assertEqual(self.kayit(self.k)["sayi"], 1)
        # saf sağlayıcı beklemesi (gönderim yok) sayılmaz
        k2 = kimlik("juri", clip="klip2")
        iz2 = self.al(k2, T0)
        bekle = bs.calistir("juri", lambda: (_ for _ in ()).throw(bm.BuyukModelEngelli("x")), simdi=T0)
        self.assertTrue(self.bitir(k2, iz2.talep_id, bekle, T0 + 1))
        self.assertEqual(self.kayit(k2)["sayi"], 0)

    def test_tavandaki_saglayiciya_gonderilmez_butce_dusmez(self):
        for i in range(8):
            kk = kimlik(f"on{i}")
            iz = self.al(kk, T0)
            self.assertTrue(self.gonder(kk, iz.talep_id, "neon", T0))
            self.bitir(kk, iz.talep_id, bs.Sonuc.tamam(1, "k"), T0)
        with self.assertRaises(bm.BuyukModelEngelli) as c:
            self.cagir(_tamam, yedek_izin=False, tek_gonderim=True, gonderim=self.kanca)
        self.assertNotIsInstance(c.exception, bm.BuyukModelButceDoldu)
        self.assertEqual(self.cagrilar, [])
        self.assertEqual(self.kanca.alinan, [("neon", False)])
        self.assertEqual(self.kanca.geri_verilen, [])
        self.assertEqual(self.sayac(self.k), (8, 0))
        self.assertEqual(self.kullanilan(), {"neon": 0, "astra": 0})

    def test_tavandaki_saglayici_atlanir_yedek_bir_kez_gonderir(self):
        for i in range(4):
            kk = kimlik(f"on{i}")
            iz = self.al(kk, T0)
            self.assertTrue(self.gonder(kk, iz.talep_id, "astra", T0))
            self.bitir(kk, iz.talep_id, bs.Sonuc.tamam(1, "k"), T0)
        r = self.cagir(_tamam, tercih="astra", yedek_izin=True, tek_gonderim=True, gonderim=self.kanca)
        self.assertEqual(r["saglayici"], "gemini")
        self.assertEqual(self.cagrilar, ["gemini"])
        self.assertEqual(self.sayac(self.k), (1, 4))

    def test_bayat_taleple_gonderim_yapilmaz(self):
        kanca = SayanGonderim(bs.Gonderim(self.k, "bayat-kimlik", veri_dizin=self.vd, simdi=T0))
        with self.assertRaises(bm.BuyukModelEngelli):
            self.cagir(_tamam, tek_gonderim=True, gonderim=kanca)
        self.assertEqual(self.cagrilar, [])
        self.assertEqual(self.sayac(self.k), (0, 0))
        self.assertEqual(self.kullanilan(), {"neon": 0, "astra": 0})

    def test_butce_reddi_gonderim_sayacini_geri_verir(self):
        dar = dict(AYAR, neon_gunluk_tavan=0)
        with self.assertRaises(bm.BuyukModelButceDoldu):
            bm.cagir("juri", "puanla", sema=SEMA, ayar=dar, veri_dizin=self.vd, simdi=T0, onbellek=False,
                     yedek_izin=False, retry_bekle_sn=0, tek_gonderim=True, gonderim=self.kanca,
                     calistirici=self.calistirici(_tamam))
        self.assertEqual(self.cagrilar, [])
        self.assertEqual(self.kanca.alinan, [("neon", True)])
        self.assertEqual(self.kanca.geri_verilen, [("neon", True, True)])
        self.assertEqual(self.sayac(self.k), (0, 0))

    def test_gonderilen_hata_sayactan_dusmez(self):
        with self.assertRaises(bm.BuyukModelHatasi):
            self.cagir(_zaman_asimi, yedek_izin=False, tek_gonderim=True, gonderim=self.kanca)
        self.assertEqual(self.cagrilar, ["gemini"])
        self.assertEqual(self.kanca.geri_verilen, [])
        self.assertEqual(self.sayac(self.k), (1, 0))
        self.assertEqual(self.kullanilan(), {"neon": 1, "astra": 0})

    def test_gecis_yapilmamis_dizinde_kancali_cagri_reddedilir(self):
        # DAc7 / §3.4: kesilmemiş defterde büyük hat çağrısı `kurulmamis` bekler, hiçbir şey harcamaz
        vd2 = pathlib.Path(tempfile.mkdtemp(prefix="v4f-eski-"))
        self.addCleanup(shutil.rmtree, vd2, True)
        k = kimlik("juri")
        izin = bs.deneme_al(k, veri_dizin=vd2, simdi=T0)
        kanca = SayanGonderim(bs.Gonderim(k, izin.talep_id, veri_dizin=vd2, simdi=T0))
        with self.assertRaises(bm.BuyukModelKurulmamis):
            bm.cagir("juri", "puanla", sema=SEMA, ayar=AYAR, veri_dizin=vd2, simdi=T0, onbellek=False,
                     yedek_izin=False, retry_bekle_sn=0, tek_gonderim=True, gonderim=kanca,
                     calistirici=self.calistirici(_gonderim_oncesi))
        self.assertEqual((self.cagrilar, kanca.alinan, kanca.geri_verilen), ([], [], []))
        self.assertEqual(bm.butce_ozeti(veri_dizin=vd2, ayar=AYAR, simdi=T0)["toplam"]["neon"], 0)


if __name__ == "__main__":
    unittest.main()
