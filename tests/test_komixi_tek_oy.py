"""`buyuk_model.claude_tek_oy`: ikinci hakem (Astra ve Neon) kota yüzünden hiç yoksa Opus'un oyuyla GİZLİ yükleme.

İşlenmiş değer false; kararı Cio verir. Kural tek yerdedir (`klip_juri.tek_oy_gecerli`): üretici ve GitHub'da da koşan
doğrulayıcı onu çağırır. Hiçbir test gerçek model CLI'ı çalıştırmaz.
"""
from __future__ import annotations

import copy
import dataclasses
import datetime
import json
import pathlib
import sys
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_sonuc as bs  # noqa: E402
import buyuk_model as bm  # noqa: E402
import gunluk_ozet as go  # noqa: E402
import klip_buyuk_hat as kbh  # noqa: E402
import klip_juri as kj  # noqa: E402
import klip_kanit_oku as ko  # noqa: E402
import klip_kanit as kk  # noqa: E402
import klip_otomatik as kot  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import klip_yayin as ky  # noqa: E402
import sosyal_yayinla as sy  # noqa: E402
import test_komixi_claude_esik as ce  # noqa: E402
import test_komixi_claude_yedek as cy  # noqa: E402
import test_v4_e as te  # noqa: E402
import test_v4_h as h  # noqa: E402
import test_v4_y as ty  # noqa: E402
import v4_fikstur as fx  # noqa: E402
from panel import settings_tr as st  # noqa: E402

T0, OPUS, SONNET, NEON, ASTRA, YOK = h.T0, cy.OPUS, cy.SONNET, cy.NEON, cy.ASTRA, ce.YOK
SAAT = 3600
SINIR = 6 * SAAT                      # daha erken dönecek hakem beklenir
DONUS = 8 * SAAT                      # Astra'nın bu dosyadaki olağan dönüşü; Neon'unki 12 saat
CODEX, GEMINI, ANTIGRAVITY = f"codex/{ASTRA}", f"gemini/{NEON}", f"antigravity/{NEON}"
KREDI = "HTTP 402: Your prepayment credits are depleted"
KREDI_SATIRI = {"durum": "kota_soguma", "sayilmadi": "odeme_bitti"}
KAPALI_DEGERLER = (YOK, None, False, "true", 1, [True])
BOZUK_SAAT = (None, True, "", str(T0 + DONUS), [T0 + DONUS], float("nan"), float("inf"), -1, 0, T0, T0 + 300, T0 + SINIR,
              (T0 + DONUS) * 1000, 10 ** 400)


def _ayar(tek=True, puan=5.5, genel=7.0):
    a = ce._ayar(puan, genel)
    if tek is not YOK:
        a["buyuk_model"]["claude_tek_oy"] = tek
    return a


def _iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class _TekOy(ce._Esik, h._Uretim):
    """Genel sınır 7, Claude'un sınırı 5.5, tek oy açık."""

    def setUp(self):
        super().setUp()
        self.tek = True

    def ort(self, t=T0):
        b = _ayar(self.tek, self.deger, self.genel)
        return dataclasses.replace(super().ort(t), b_ayar=b, b_ayar_oku=lambda: b)

    def sinif(self, kayit=None, t=T0):
        return kbh.uygunluk(self.o, kayit or {}, ort=self.ort(t)).sinif

    def neon_dolu(self, simdi=T0):
        for s, metin in (("gemini", "HTTP 402: Your prepayment credits are depleted"), ("antigravity", "HTTP 429 quota exhausted")):
            bm._gercek_kota_kaydet_epoch(s, bm.NEON_MODEL, metin, veri_dizin=self.vd, simdi=simdi, pano_yaz=False,
                                         bitis=T0 + 12 * SAAT)

    def ikisi_dolu(self, astra=DONUS, simdi=T0):
        """Neon T0 + 12 saate, Astra T0 + `astra` saniyeye kadar kotada."""
        self.neon_dolu(simdi)
        self.soguma("codex", T0 + astra, simdi)

    def tek_oy(self, ilk=6, t=T0, astra=DONUS):
        self.ikisi_dolu(astra)
        self.puan(ilk)
        return self.hat(t)

    def kararli(self, ilk=6):
        s = self.tek_oy(ilk)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        return s.deger

    def oto_kayit(self, kalite=None):
        """Otomatik yolun yükleyip mühürlediği kayıt."""
        oge = self.yayin_kaydi(copy.deepcopy(self.kararli() if kalite is None else kalite))
        oge["buyuk"] = {"oto_son_epoch": T0 + SAAT}
        oge["onay"].update(otomatik=True, zaman=_iso(T0))
        return fx.onay_muhurle(oge)

    def dogrula(self, oge, ayar=None):
        return ko._degerlendir(oge, ayar or _ayar(self.tek, self.deger, self.genel), T0)

    def bekler(self, s, t=T0):
        self.assertIs(s.durum, bs.Durum.GECICI, s.neden)
        self.assertNotIn(self.sinif(t=t), ("ONAY_GEREK", "HAZIR", "REDDEDILDI"))


class Karar(_TekOy):

    def test_eski_belirsiz_429_sogumasi_tek_oy_kaniti_degil(self):
        self.neon_dolu()
        bm._gercek_kota_kaydet_epoch("codex", ASTRA, "HTTP 429", veri_dizin=self.vd, simdi=T0,
                                     pano_yaz=False, bitis=T0+DONUS)
        self.puan(8)
        self.bekler(self.hat(T0))
    def test_ikisi_de_kotadaysa_opus_oyuyla_onaylanir_ve_kayit_bunu_acikca_soyler(self):
        k = self.kararli()
        self.assertEqual(self.modeller, [("claude", OPUS)])
        self.assertEqual((k["juri"]["neden"], k["juri"]["onay"], k["puan"]), ("tek_oy_claude", True, 6))
        bos = k["juri"]["koltuklar"]["astra"]
        self.assertEqual(bos, {"bos": True, "neden": {
            "astra": {CODEX: {"durum": "kota_soguma", "donus_epoch": T0 + DONUS - 60}},
            "neon": {GEMINI: KREDI_SATIRI, ANTIGRAVITY: {"durum": "kota_soguma", "donus_epoch": T0 + 12 * SAAT - 60}}}})
        self.assertNotIn("juri_astra", kbh._depo_oku(self.ort(), "klip-1"))          # saklı bir ikinci oy yok
        self.assertEqual(self.hat(kuru=True).deger["karar_imza"], k["karar_imza"])
        self.assertEqual(self.dogrula(self.oto_kayit(k)), "")

    def test_gunluk_hak_bitince_de_sayilir(self):
        self.ayar = cy.ACIK                                                          # Astra'nın günlük hakkı 0
        self.neon_dolu()
        self.puan(6)
        s = self.hat()
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual({d["durum"] for d in s.deger["juri"]["koltuklar"]["astra"]["neden"]["astra"].values()}, {"butce_doldu"})

    def test_kapali_defter_dolu_hakem_sayilmaz(self):
        """Bozulan bütçe defteri o gün kimseye sordurmaz; bu, hakemin hakkının bittiğini göstermez."""
        for ad, dolan in (("astra sorulamadı", self.neon_dolu), ("neon sorulamadı", lambda: self.soguma("codex", T0 + DONUS))):
            with self.subTest(ad):
                self.tearDown()
                self.setUp()
                dolan()
                self.puan(6)
                (self.vd / "defter-iz.json").write_text("{}", encoding="utf-8")
                self.bekler(self.hat())
                self.assertEqual(self.modeller, [("claude", OPUS)])
                self.assertIsNone(kbh._depo_oku(self.ort(), "klip-1").get("tek_oy"))

    def test_otomatik_yol_gizli_yuklemeye_kadar_gider(self):
        self.kararli()
        s = self.onayla(elle=False)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual(self.dsinif(), "HAZIR")
        s = self.yukle()
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        e = self.disk()
        self.assertEqual((e["onay"]["otomatik"], e["onay"]["gizli"]), (True, True))
        eylem = ko.gonderim_karari(e, None, "bilinmiyor", _ayar(), T0)
        self.assertEqual((eylem.tur, eylem.niyet["gizli"]), ("YENI_NIYET", True))

    def test_ayar_tam_true_degilse_klip_bekler(self):
        oge = self.oto_kayit()
        for v in KAPALI_DEGERLER:
            with self.subTest(repr(v)):
                self.setUp()
                self.tek = v
                self.bekler(self.tek_oy())
                self.assertEqual(self.dogrula(oge), "tek_oy")

    def test_claude_min_puan_gecerli_degilse_ayarin_etkisi_yok(self):
        oge = self.oto_kayit(self.kararli(8))                                        # 8 genel sınırı da geçer
        for v in ce.BOZUK:
            with self.subTest(repr(v)[:20]):
                self.setUp()
                self.deger = v
                self.bekler(self.tek_oy(8))
                self.assertEqual(self.dogrula(oge), "tek_oy")

    def test_ilk_koltuk_kendi_sinirinin_altindaysa_elenir(self):
        s = self.tek_oy(5.4)
        self.assertEqual((s.durum, s.neden), (bs.Durum.KALICI, "komedi_puani_dusuk"))

    def test_ilk_koltuk_neonsa_klip_bekler(self):
        self.puan(9)
        self.ilk_cagridan_sonra(self.ikisi_dolu)
        self.bekler(self.hat())
        self.assertEqual([m for _, m in self.modeller], [NEON])


class IkinciOyVarsa(_TekOy):
    def test_dusuk_ikinci_oy_yine_eler(self):
        for ad in ("astra", "neon"):
            with self.subTest(ad):
                self.setUp()
                self.puan(9, 6.9)
                self.neon_dolu()
                if ad == "neon":
                    self.soguma("codex", T0 + DONUS)
                    self.ilk_cagridan_sonra(lambda: (self.neon_acil(), self.soguma("codex", T0 + DONUS)))
                else:
                    self.astra_sonra()
                s = self.hat()
                self.assertIs(s.durum, bs.Durum.KALICI, s.neden)
                self.assertEqual([m for _, m in self.modeller], [OPUS, ASTRA if ad == "astra" else NEON])

    def test_bekleyen_klibe_sonra_gelen_dusuk_oy_eler(self):
        self.tek = False
        self.bekler(self.tek_oy(6))
        self.yanit["astra"] = {**h.IKINCI, "puan": 4}
        t = T0 + DONUS + 120
        self.assertIs(self.hat(t).durum, bs.Durum.KALICI)
        self.tek = True
        self.assertIs(self.hat(t).durum, bs.Durum.KALICI)
        self.assertEqual(self.sinif(t=t), "REDDEDILDI")

    def test_onaylanmadan_donen_hakeme_sorulur(self):
        self.kararli()
        t = T0 + DONUS + 120
        self.assertEqual((self.sinif(t=t - 240), self.sinif(t=t)), ("BEKLIYOR_KOTA", "DEGERLENDIR"))
        self.yanit["astra"] = {**h.IKINCI, "puan": 8}
        s = self.hat(t)
        self.assertEqual((s.durum, self.modeller[1:]), (bs.Durum.TAMAM, [("codex", ASTRA)]))
        self.assertEqual(s.deger["juri"]["neden"], "kanitli_juri")

    def test_onaylanmis_klip_hakem_donunce_dusmez(self):
        self.kararli()
        self.assertIs(self.onayla(elle=False).durum, bs.Durum.TAMAM)
        self.assertEqual(self.dsinif(T0 + DONUS + SAAT), "HAZIR")


class SayilmayanNedenler(_TekOy):
    """Zaman aşımı, bozuk cevap, eksik dosya, sunucu hatası: klip bekler, tek oyla geçmez."""

    HATALAR = {"zaman_asimi": bm.subprocess.TimeoutExpired("x", 1), "sunucu": bm.BuyukModelHatasi("HTTP 500"),
               "bozuk_cevap": {"puan": "yedi"}, "dosya": FileNotFoundError("yok"), "yerel": bm.BuyukModelYerelHata("kurulum")}

    def test_astra_hata_verirse(self):
        for ad, hata in self.HATALAR.items():
            with self.subTest(ad):
                self.setUp()
                self.neon_dolu()
                self.astra_sonra()
                self.puan(6)
                self.yanit["astra"] = hata
                self.bekler(self.hat())

    def test_neon_koprusu_hata_verirse(self):
        for ad, hata in self.HATALAR.items():
            with self.subTest(ad):
                self.setUp()
                self.ikisi_dolu()
                self.puan(6)
                self.yanit["kopru"] = hata
                self.ilk_cagridan_sonra(lambda: (self.neon_acil(), self.soguma("codex", T0 + DONUS)))
                self.bekler(self.hat())

    def test_kolaj_dosyasi_yoksa(self):
        self.ikisi_dolu()
        self.puan(6)
        with mock.patch.object(kk, "kolaj", return_value=bs.Sonuc.gecici("kolaj_yok")):
            self.bekler(self.hat())

    def test_sonraki_deneme_baska_nedenle_duserse_eski_kota_kaydi_kullanilmaz(self):
        self.tek = False
        self.bekler(self.tek_oy())
        self.yanit["astra"] = bm.BuyukModelHatasi("HTTP 500")
        t = T0 + DONUS + 120
        self.bekler(self.hat(t), t)
        self.assertIsNone(kbh._depo_oku(self.ort(t), "klip-1").get("tek_oy"))        # kanıt hep son denemenindir
        self.tek = True
        self.bekler(self.hat(t + 60, kuru=True), t + 60)

    def test_yalniz_kota_durumlari_sayilir(self):
        def e(*durumlar, sinif=bm.BuyukModelEngelli):
            return sinif("x", saglayicilar={f"s{i}/m": {"durum": d} for i, d in enumerate(durumlar)})
        iyi = e("kota_soguma")
        for d in ("kota_soguma", "kota_hatasi", "butce_doldu"):
            self.assertEqual(kbh._bos_koltuk_nedeni(e(d), iyi), {"astra": {"s0/m": {"durum": d, "donus_epoch": None}},
                                                                 "neon": {"s0/m": {"durum": "kota_soguma", "donus_epoch": None}}})
        bozuk = bm.BuyukModelEngelli("x", saglayicilar={"s0/m": {"durum": "kota_soguma"}, "s1/m": "kota_soguma"})
        kotu = [bozuk, e(), e("hata"), e("gonderim_tavani"), e("butce_kilidi_mesgul"), e("defter_kapali"), e("ucretli_kapali"), e("kota_soguma", "hata"),
                e("kota_soguma", None), e("kota_soguma", sinif=bm.BuyukModelKurulmamis),
                e("butce_doldu", sinif=bm.BuyukModelKilitMesgul), bm.BuyukModelHatasi("x"), bm.BuyukModelYerelHata("x")]
        for x in kotu:
            with self.subTest(repr(x)):
                self.assertIsNone(kbh._bos_koltuk_nedeni(x, iyi))
                self.assertIsNone(kbh._bos_koltuk_nedeni(iyi, x))


class AyarSonradanDegisince(_TekOy):
    def test_kapaninca_yuklenmemis_klip_durur_elenmez_acilinca_surer(self):
        self.kararli()
        self.assertIs(self.onayla(elle=False).durum, bs.Durum.TAMAM)
        cagri = len(self.modeller)
        self.tek = False
        self.assertNotIn(self.dsinif(), ("HAZIR", "ONAY_GEREK", "REDDEDILDI"))
        self.assertIs(self.yukle().durum, bs.Durum.GECICI)
        kbh.aday(self.o, self.disk(), ort=self.ort())
        self.assertNotIn("otomatik_red", self.disk())
        self.tek = True
        self.assertEqual(self.dsinif(), "HAZIR")
        self.assertIs(self.yukle().durum, bs.Durum.TAMAM)
        self.assertEqual(ko.gonderim_karari(self.disk(), None, "bilinmiyor", _ayar(False), T0)[:2], ("DUR", "tek_oy"))
        self.assertEqual(len(self.modeller), cagri)

    def _sunucuda(self):
        """Tek oyla onaylanıp medya sunucusuna konmuş, YouTube'a henüz gitmemiş klip; sonra ayar kapanır."""
        self.kararli()
        self.assertIs(self.onayla(elle=False).durum, bs.Durum.TAMAM)
        self.assertIs(self.yukle().durum, bs.Durum.TAMAM)
        self.assertEqual(self.dsinif(), "YAYINDA")
        self.tek = False
        self.modeller.clear()

    def _tur(self, t):
        return kbh.aday(self.o, self.disk(), ort=self.ort(t))

    def test_kapaninca_sunucudaki_klip_ikinci_hakemi_bekler_evet_derse_yeni_onayla_cikar(self):
        self._sunucuda()
        self.assertFalse(self._tur(T0))
        self.assertEqual({i: s["sinif"] for i, s in kbh.bekleyenler(self.ort()).items()}, {"klip-1": "BEKLIYOR_KOTA"})
        t = T0 + DONUS + 60
        self.puan(6, 8)
        self.assertTrue(self._tur(t))
        self.assertIs(self.hat(t).durum, bs.Durum.TAMAM)
        self.assertEqual(self.modeller, [("codex", ASTRA)])                          # ilk oy saklı, yalnız ikinci hakem sorulur
        self.assertEqual((self.dsinif(t), self.onayla(elle=False, t=t).durum), ("ONAY_GEREK", bs.Durum.TAMAM))
        e = self.disk()
        self.assertEqual((e["onay"]["nesil"], "yayinda" in e, ko.tek_oylu(e), self.dsinif(t)), (2, False, False, "HAZIR"))
        self.assertIs(self.yukle(t).durum, bs.Durum.TAMAM)
        self.assertEqual(self.dsinif(t), "YAYINDA")
        self.assertEqual(ko.gonderim_karari(self.disk(), None, "bilinmiyor", self.ort(t).b_ayar, t).tur, "YENI_NIYET")

    def test_kapaninca_sunucudaki_klibe_ikinci_hakem_hayir_derse_elenir(self):
        self._sunucuda()
        t = T0 + DONUS + 60
        self.puan(6, 3)
        self.assertTrue(self._tur(t))
        s = self.hat(t)
        self.assertIs(s.durum, bs.Durum.KALICI)
        self.assertTrue(kbh.red_yaz(self.o, s.kanit["kalite"], otomatik=True, ort=self.ort(t)))
        self.assertNotIn("onay", self.disk())

    def test_ayar_yeniden_acilinca_sunucudaki_klip_kaldigi_yerden_gider(self):
        self._sunucuda()
        self.assertEqual(self.dsinif(), "BEKLIYOR_KOTA")
        self.tek = True
        self.assertEqual((self.dsinif(), self.disk()["onay"]["nesil"], self.modeller), ("YAYINDA", 1, []))

    def test_kapaninca_youtube_da_olan_ya_da_iki_oylu_klip_yerinde_kalir(self):
        self._sunucuda()
        e = {**self.disk(), "youtube": "https://youtu.be/x"}
        self.assertEqual(self.sinif(e), "YAYINDA")
        self.setUp()
        self.puan(8, 8)
        self.assertIs(self.hat().durum, bs.Durum.TAMAM)
        self.assertIs(self.onayla(elle=False).durum, bs.Durum.TAMAM)
        self.assertIs(self.yukle().durum, bs.Durum.TAMAM)
        self.tek = False
        self.assertEqual(self.dsinif(), "YAYINDA")

    def test_acilinca_bekleyen_klip_model_cagirmadan_ilerler(self):
        self.tek = False
        self.bekler(self.tek_oy())
        self.assertEqual(self.sinif(), "BEKLIYOR_KOTA")
        self.tek = True
        self.assertEqual((self.sinif(), self.modeller), ("ONAY_GEREK", [("claude", OPUS)]))

    def test_yukselen_claude_siniri_tek_oylu_klibi_de_kalici_eler(self):
        self.yaz(self.oto_kayit())
        self.deger = 6.5
        self.assertFalse(kbh.aday(self.o, self.disk(), ort=self.ort()))
        self.assertEqual(self.disk()["otomatik_red"]["claude_min_puan"], 6.5)

    def test_kanit_yalniz_o_dosya_ve_o_ilk_oy_icindir(self):
        self.kararli()
        kanit = kbh._depo_oku(self.ort(), "klip-1")["tek_oy"]
        for alan, v in (("medya_sha256", "a" * 64), ("ilk_oy", "b" * 64), ("neden", {**kanit["neden"], "astra": {"codex/m": "hata"}})):
            with self.subTest(alan=alan, v=v):
                kbh._depo_yaz(self.ort(), "klip-1", "tek_oy", {**kanit, alan: v})
                self.bekler(self.hat(kuru=True))
        kbh._depo_yaz(self.ort(), "klip-1", "tek_oy", kanit)
        self.assertEqual(self.sinif(), "ONAY_GEREK")

    def test_kanit_baska_dosyaya_ya_da_yeni_tura_gecmez(self):
        self.kararli()
        kbh.yeni_tur("klip-1", "sahip", ort=self.ort())
        self.assertEqual(self.sinif(), "DEGERLENDIR")
        self.setUp()
        self.kararli()
        self.mp4.write_bytes(b"baska-klip" * 300)
        self.assertEqual(self.sinif(), "DEGERLENDIR")


class YuklemeHakki(_TekOy, te._Erken):
    """Gerçek seçici: geçerliliği düşen onay günlük yükleme hakkını tutmaz, klip yeniden seçilebilir."""

    def setUp(self):
        self.an = T0
        super().setUp()

    def ort(self, t=None):
        return super().ort(self.an if t is None else t)

    def tur(self, kayit=None):
        m = self.manifest()
        secilen, _ = ky.otomatik_sec(self.ogeler(), m, te.SOSYAL, kayit or {}, "2026-12-19", self.kayar)
        ks.kaydet(m, self.myol)
        return [o["id"] for o in secilen]

    def bekleyen(self):
        return ky.otomatik_bekleyenler(self.manifest())

    def sunucuda(self):
        i = self.klip("a")
        self.ikisi_dolu()
        self.puan(6, 8)
        self.assertEqual((self.tur(), self.bekleyen()), ([i], [i]))
        self.assertIs(kbh.yukle(self.oge(i), self.ff, self.uzak, sure=40.0, ort=self.ort()).durum, bs.Durum.TAMAM)
        self.assertEqual((self.tur(), self.bekleyen()), ([], [i]))
        self.modeller.clear()
        return i

    def test_ayar_kapaninca_hak_bosalir_ikinci_hakem_donunce_yeniden_secilir(self):
        i = self.sunucuda()
        self.tek = False
        self.assertEqual((self.bekleyen(), self.tur(), self.modeller), ([], [], []))
        self.tek = True
        self.assertEqual((self.bekleyen(), self.tur()), ([i], []))
        self.tek, self.an = False, T0 + DONUS + 60
        self.assertEqual((self.tur(), self.modeller, self.bekleyen()), ([i], [("codex", ASTRA)], [i]))
        self.assertEqual((self.d(i)["onay"]["nesil"], ks.yayinda_gecerli(self.d(i))), (2, False))

    def test_gonderilmis_ya_da_gonderiliyor_olabilir_klip_ikinci_kez_onaylanmaz(self):
        i = self.sunucuda()
        self.tek, self.an = False, T0 + DONUS + 60
        kayit = lambda durum: {f"{i}|klip|youtube|short": {"id": i, "sosyal_tur": "klip", "hesap": "klip", "platform": "youtube",
                                                           "bicim": "short", "durum": durum, "gizli": True, "zaman": "2026-12-18T09:00:00Z"}}
        for durum in ("niyet", "tamam", "sahipsiz", "elle_bak"):
            with self.subTest(durum):
                self.assertEqual((self.tur(kayit(durum)), self.modeller, self.d(i)["onay"]["nesil"]), ([], [], 1))
        self.assertEqual((self.tur(kayit("birakildi")), self.d(i)["onay"]["nesil"]), ([i], 2))   # yükleme hiç bitmemişti

    def test_suresi_dolan_onay_hakki_tutmaz_ve_yeniden_secilmez(self):
        i = self.sunucuda()
        self.an = self.d(i)["buyuk"]["oto_son_epoch"]
        self.assertEqual(self.bekleyen(), [i])
        self.an += 1
        self.assertEqual((self.bekleyen(), self.tur(), self.modeller), ([], [], []))


class YalnizOtomatikGizli(_TekOy):
    def test_baska_karara_verilmis_onay_suresi_dolan_kaniti_tasimaz(self):
        self.kararli()
        self.assertIs(self.onayla(elle=False).durum, bs.Durum.TAMAM)
        t = T0 + DONUS + SAAT
        self.assertEqual(self.dsinif(t), "HAZIR")
        for ad in ("neon", "astra"):
            e = copy.deepcopy(self.disk())
            e["kalite"]["juri"]["koltuklar"][ad]["not"] = "baska"
            self.assertNotIn(self.sinif(e, t), ("HAZIR", "ONAY_GEREK"))
        e = self.disk()
        e["onay"] = None
        self.assertNotIn(self.sinif(e, t), ("HAZIR", "ONAY_GEREK"))

    def test_elle_onay_tek_oyla_yazilmaz(self):
        self.kararli()
        s = self.onayla(elle=True)
        self.assertEqual((s.durum, s.neden, self.disk().get("onay") if self.disk() else None),
                         (bs.Durum.GECICI, "tek_oy_yalniz_otomatik_gizli", None))
        self.assertIs(self.onayla(elle=False).durum, bs.Durum.TAMAM)

    def test_dogrulayici_elle_ya_da_acik_onayi_kabul_etmez(self):
        oge = self.oto_kayit()
        self.assertEqual(self.dogrula(oge), "")
        for alan in ("otomatik", "gizli"):
            for v in (YOK, None, False, 1, "true"):
                with self.subTest(alan=alan, v=repr(v)):
                    o = copy.deepcopy(oge)
                    o["onay"].pop(alan)
                    if v is not YOK:
                        o["onay"][alan] = v
                    self.assertEqual(self.dogrula(fx.onay_muhurle(o)), "tek_oy")


class DonusSaati(_TekOy):
    """Tek oy, erken dönecek hakem onay anından sonraki 6 saat içinde beklenmiyorsa yeter; yakınsa ya da belli değilse
    klip kotada bekler."""

    def bekler(self, s, t=T0):
        super().bekler(s, t)
        self.assertIn(s.neden, ("saglayici_engelli", "sirada"))                      # "sirada": iş yapmayan (kuru) bakış
        self.assertEqual(self.sinif(t=t), "BEKLIYOR_KOTA")

    def _hatalarla(self, astra, neon):
        """İki koltuk çağrısının verdiği satırlar; ilk koltuk her zamanki gibi Claude'dan."""
        self.ikisi_dolu()
        self.puan(6)
        asil = kbh._Kos.cagir

        def cagir(k, rol, *a, **kw):
            if not rol.startswith("komixi_juri_ikinci"):
                return asil(k, rol, *a, **kw)
            satirlar = neon if rol.endswith("neon") else astra
            raise bm.BuyukModelEngelli("x", en_erken_sifirlama=bm._ist_sonra_str(DONUS, T0), saglayicilar=satirlar)
        with mock.patch.object(kbh._Kos, "cagir", cagir):
            return self.hat()

    def test_yakin_donus_beklenir_uzak_donus_beklenmez(self):
        for ad in ("codex", "gemini"):
            for sn, onay in ((5 * 60, False), (SINIR - 120, False), (SINIR, False), (SINIR + 120, True)):
                with self.subTest(ad=ad, sn=sn):
                    self.setUp()
                    self.ikisi_dolu()
                    self.soguma(ad, T0 + sn)
                    self.puan(6)
                    s = self.hat()
                    if onay:
                        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
                        self.assertEqual(self.sinif(), "ONAY_GEREK")
                    else:
                        self.bekler(s)
                    self.assertEqual(self.modeller, [("claude", OPUS)])

    def test_kendi_gunluk_hakkimiz_sifirlanana_kadar_sayilir(self):
        self.assertEqual(bm._tarih_epoch(bm._ist_yarin_gece_yarisi_str(T0)), T0 + 12 * SAAT)
        for t, onay in ((T0 + 5 * SAAT, True), (T0 + 7 * SAAT, False)):
            with self.subTest(onay=onay):
                self.setUp()
                self.ayar = cy.ACIK                                                  # Astra'nın günlük hakkı 0
                for s in ("gemini", "antigravity"):
                    self.soguma(s, T0 + 48 * SAAT)
                self.puan(6)
                s = self.hat(t)
                if onay:
                    self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
                else:
                    self.bekler(s, t)

    def test_bekleyen_klibe_vakti_gelince_yeniden_bakilir(self):
        for cevap in (True, False):
            with self.subTest(cevap=cevap):
                self.setUp()
                self.bekler(self.tek_oy(astra=5 * 60))
                t = T0 + 7 * 60
                self.assertEqual(self.sinif(t=t), "DEGERLENDIR")
                if cevap:
                    self.yanit["astra"] = {**h.IKINCI, "puan": 8}
                else:
                    self.soguma("codex", t + DONUS, t)
                s = self.hat(t)
                self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
                self.assertEqual(s.deger["juri"]["neden"], "kanitli_juri" if cevap else "tek_oy_claude")

    def test_donus_saati_bilinmiyorsa_beklenir(self):
        uzak = {"durum": "kota_soguma", "sifirlama": bm._ist_sonra_str(DONUS, T0)}
        tam = {"a/m": uzak, "b/m": uzak}
        self.assertIs(self._hatalarla(tam, tam).durum, bs.Durum.TAMAM)
        for v in (YOK, None, "", "bilinmiyor"):
            eksik = {**tam, "b/m": {**uzak, "sifirlama": v}}
            if v is YOK:
                del eksik["b/m"]["sifirlama"]
            for satirlar in ((eksik, tam), (tam, eksik)):
                with self.subTest(v=repr(v), astra=satirlar[0] is eksik):
                    self.setUp()
                    self.bekler(self._hatalarla(*satirlar))

    def test_saati_yazmayan_kota_hatasinin_varsayilan_suresi_yakin_sayilir(self):
        """Hata metninde saat yoksa bekleme varsayımdır: 2 saat, 402'de tam 6 saat. Kredisi biten API'nin dışındaki satırlarda
        varsayım da sayılır."""
        t = T0 + 30                                                                  # yazılan saat dakikaya yukarı yuvarlanır
        for ad, metin in (("gemini", "HTTP 429 quota exhausted"), ("antigravity", "HTTP 429 quota exhausted"), ("antigravity", KREDI), ("codex", KREDI)):
            with self.subTest(ad=ad, metin=metin):
                self.setUp()
                self.ikisi_dolu()
                bm._gercek_kota_kaydet_epoch(ad, ASTRA if ad == "codex" else NEON, metin, veri_dizin=self.vd, simdi=t, pano_yaz=False)
                self.puan(6)
                self.bekler(self.hat(t), t)

    def _kredisiz(self, kayit, antigravity, astra):
        """Gemini API'nin kredisi bitmiş; ötekiler T0'dan bu kadar saniye sonra döner."""
        self.soguma("antigravity", T0 + antigravity)
        self.soguma("codex", T0 + astra)
        self.puan(6)
        if kayit == "pano":                                                          # ortak panodaki satır, normal sınırın altında
            pano = self.dosya("pano.json", json.dumps([{"provider": "gemini-api", "model": NEON, "note": "kredi bitti (402)",
                                                        "until": bm._yerel_zaman_str(T0 + SAAT)}]).encode())
            self.soguma("gemini", T0 + 2 * SAAT)
            with mock.patch.dict("os.environ", KOTA_DURUMU_YOLU=str(pano)):
                return self.hat()
        if kayit == "soguma":
            bm._gercek_kota_kaydet_epoch("gemini", NEON, KREDI, veri_dizin=self.vd, simdi=T0, pano_yaz=False)
        else:                                                                        # 402 ikinci koltuğun kendi çağrısında gelir
            self.yanit["kopru"] = bm.BuyukModelCliHatasi(KREDI, cli_metni=KREDI)
            self.soguma("gemini", T0 + DONUS)
            self.ilk_cagridan_sonra(lambda: self._kaydi_sil(GEMINI))
        return self.hat()

    def _kaydi_sil(self, ad):
        yol = self.vd / "kota-soguma.json"
        yol.write_text(json.dumps({a: d for a, d in json.loads(yol.read_text(encoding="utf-8")).items() if a != ad}), encoding="utf-8")

    def test_kredisi_biten_api_beklenmez_oteki_hakemlerin_saati_sayilir(self):
        for kayit in ("soguma", "canli", "pano"):
            for antigravity, astra, onay in ((27 * SAAT, 72 * SAAT, True), (3 * SAAT, 72 * SAAT, False), (72 * SAAT, 3 * SAAT, False)):
                with self.subTest(kayit=kayit, antigravity=antigravity, astra=astra):
                    self.setUp()
                    s = self._kredisiz(kayit, antigravity, astra)
                    if not onay:
                        self.bekler(s)
                        continue
                    self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
                    self.assertEqual(s.deger["juri"]["koltuklar"]["astra"]["neden"], {
                        "astra": {CODEX: {"durum": "kota_soguma", "donus_epoch": T0 + astra - 60}},
                        "neon": {GEMINI: {**KREDI_SATIRI, "durum": "kota_hatasi" if kayit == "canli" else "kota_soguma"},
                                 ANTIGRAVITY: {"durum": "kota_soguma", "donus_epoch": T0 + antigravity - 60}}})
                    self.assertEqual(self.dogrula(self.oto_kayit(s.deger)), "")

    def test_kredi_satirinin_disinda_saati_belli_olmayan_varsa_beklenir(self):
        uzak = {"durum": "kota_soguma", "sifirlama": bm._ist_sonra_str(27 * SAAT, T0)}
        kredi, belirsiz = {**uzak, "odeme_bitti": True}, {"durum": "kota_soguma", "sifirlama": None}
        for codex, antigravity, onay in ((uzak, uzak, True), (uzak, belirsiz, False), (belirsiz, uzak, False),
                                         (belirsiz, belirsiz, False), (kredi, kredi, False), (uzak, None, False)):
            with self.subTest(codex=codex, antigravity=antigravity):
                self.setUp()
                s = self._hatalarla({CODEX: codex}, {GEMINI: kredi, ANTIGRAVITY: antigravity})
                self.assertIs(s.durum, bs.Durum.TAMAM, s.neden) if onay else self.bekler(s)
        self.assertFalse(kj.donus_uzak({"neon": {GEMINI: KREDI_SATIRI}}, T0))        # sayılacak satır hiç kalmazsa da

    def test_kural_onay_aninda_aranir(self):
        self.kararli()
        for t, onay in ((T0 + 2 * SAAT, False), (T0 + SAAT, True)):                  # Astra T0 + 8 saatte
            s = self.onayla(elle=False, t=t)
            self.assertEqual((s.durum, s.neden), (bs.Durum.TAMAM, "") if onay else (bs.Durum.GECICI, "sinif:BEKLIYOR_KOTA"))
        self.assertEqual(self.disk()["onay"]["zaman"], _iso(T0 + SAAT))
        self.assertIs(self.yukle(T0 + 3 * SAAT).durum, bs.Durum.TAMAM)               # onaylı klip artık beklemez
        self.assertEqual(ko._degerlendir(self.disk(), _ayar(), T0 + DONUS + SAAT), "")

    def test_ayar_gec_acilirsa_kalan_sureye_bakilir(self):
        self.tek = False
        self.bekler(self.tek_oy())
        self.tek = True
        self.assertEqual((self.sinif(t=T0 + SAAT), self.sinif(t=T0 + 2 * SAAT)), ("ONAY_GEREK", "BEKLIYOR_KOTA"))

    def test_bozulan_onay_yerine_yenisi_eski_saate_gore_verilmez(self):
        self.kararli()
        self.assertIs(self.onayla(elle=False).durum, bs.Durum.TAMAM)
        e = self.disk()
        e["metin"]["baslik"] += " x"
        self.yaz(e)
        self.assertEqual((self.dsinif(T0 + SAAT), self.dsinif(T0 + 3 * SAAT)), ("ONAY_GEREK", "BEKLIYOR_KOTA"))
        self.assertEqual(self.onayla(elle=False, t=T0 + 3 * SAAT).neden, "sinif:BEKLIYOR_KOTA")

    def test_sakli_kanitta_bozuk_saat(self):
        self.kararli()
        kanit = kbh._depo_oku(self.ort(), "klip-1")["tek_oy"]
        for v in (YOK, *BOZUK_SAAT):
            if isinstance(v, float):
                continue                                                             # depo sonlu olmayan sayıyı yazmaz
            with self.subTest(repr(v)[:20]):
                k = copy.deepcopy(kanit)
                k["neden"]["astra"][CODEX] = {a: d for a, d in (("durum", "kota_soguma"), ("donus_epoch", v)) if d is not YOK}
                kbh._depo_yaz(self.ort(), "klip-1", "tek_oy", k)
                self.bekler(self.hat(kuru=True))


class HamdanGelen(_TekOy):
    """İnceleme ham kesimde, onay son dosyada: tek oylu kayıt da R → F kenarını taşır."""

    SON = h.HamVeSonDosya.SON
    incele, bagla = h.HamVeSonDosya.incele, h.HamVeSonDosya.bagla

    def test_ham_incelemeyle_tek_oy(self):
        self.ham = self.dosya("ham_klip.mp4", b"HAM-KESIM" * 400)
        self.gecici = self.dosya("cikti.mp4", self.SON)
        self.mp4.unlink()
        self.ikisi_dolu()
        self.puan(6)
        self.assertIs(self.incele().durum, bs.Durum.TAMAM)
        self.assertIs(self.bagla().durum, bs.Durum.TAMAM)
        s = self.hat()
        self.assertEqual((s.durum, s.neden, self.modeller), (bs.Durum.TAMAM, "", [("claude", OPUS)]))
        self.assertIs(self.onayla(elle=False).durum, bs.Durum.TAMAM)
        self.assertEqual(self.dsinif(), "HAZIR")
        self.assertIs(self.yukle().durum, bs.Durum.TAMAM)
        e = self.disk()
        self.assertEqual(self.dogrula(e), "")
        for alan, v in (("kanitli", False), ("ham_sha256", "a" * 64)):
            b = copy.deepcopy(e)
            b["baglanti"][alan] = v
            self.assertEqual(self.dogrula(b), "inceleme_bagi")


class Gonderim(ty.Y1Yayin):
    """Hattın ürettiği tek oylu kayıt, gerçek göndericide (sahte ağ)."""

    def uret(self):
        u = _TekOy()
        u.setUp()
        self.addCleanup(u.doCleanups)
        for s in ("gemini", "antigravity", "codex"):
            u.soguma(s, fx.SIMDI + DONUS, fx.SIMDI)
        u.puan(6)
        s = u.hat(fx.SIMDI)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertIs(u.onayla(False, fx.SIMDI).durum, bs.Durum.TAMAM)
        self.assertIs(u.yukle(fx.SIMDI).durum, bs.Durum.TAMAM)
        self.klip_yaz({"klip-1": u.disk()})
        ag = ty.GovdeAg()
        ag.indir = lambda url, azami=None: u.mp4.read_bytes()
        return ag

    def test_yalniz_ayar_acikken_ve_gizli_gider(self):
        ag = self.uret()
        for ayar in (_ayar(False), _ayar(YOK), _ayar(True, None)):
            self.anahtar(ayar)
            for yalniz in ({}, {"klip_yalniz": {"klip-1"}}):
                g, hata, _ = self.kos(ag, self.ayarlar(otomatik_gizli=True), gizli_yuklenen=[], **yalniz)
                self.assertEqual((g, ag.govdeler, self.kayitlar()), (0, [], {}))
        self.anahtar(_ayar())
        gizli = []
        g, hata, _ = self.kos(ag, self.ayarlar(otomatik_gizli=True), gizli_yuklenen=gizli)
        self.assertEqual((g, hata, ag.gizlilikler(), ag.instagram_cagrilari()), (1, [], ["private"], []))
        self.assertEqual([(x["id"], x["tek_oy"]) for x in gizli], [("klip-1", True)])
        self.assertIn("(tek oyla onaylandı: yalnız Claude)", ks.bildirim_metni(gizli))


for _ad in dir(ty.Y1Yayin):                       # taşınan sınıfın kendi testleri burada ikinci kez koşmaz
    if _ad.startswith("test_") and _ad not in Gonderim.__dict__:
        setattr(Gonderim, _ad, None)


class SahteKayit(_TekOy):
    """Koltuğu değiştirilmiş ve baştan mühürlenmiş kayıtlar: ret kuraldan gelir, mühürden değil."""

    def setUp(self):
        super().setUp()
        self.oge = self.oto_kayit()

    def _dene(self, degistir, muhurle=True):
        o = copy.deepcopy(self.oge)
        degistir(o)
        return self.dogrula(cy._yeniden_muhurle(o) if muhurle else o)

    def _koltuk(self, ad, **alanlar):
        def f(o):
            y = o["kalite"]["juri"]["koltuklar"][ad]
            for a, v in alanlar.items():
                y.pop(a, None) if v is YOK else y.__setitem__(a, v)
        return self._dene(f)

    def test_kontrol(self):
        self.assertEqual(self._dene(lambda o: None), "")

    def test_bos_koltuk_bicimi(self):
        def satir(durum="kota_soguma", **ek):
            return {"durum": durum, "donus_epoch": T0 + DONUS, **ek}
        neon = {"gemini/m": satir()}
        self.assertEqual(self._koltuk("astra", neden={"astra": {"codex/m": satir("butce_doldu")}, "neon": neon}), "")
        for neden in (YOK, None, {}, [], "kota", {"astra": neon}, {"neon": neon}, {"astra": {}, "neon": neon},
                      {"astra": neon, "neon": neon, "claude": neon}, {"astra": satir(), "neon": neon}, {"astra": [satir()], "neon": neon},
                      *({"astra": {"codex/m": s}, "neon": neon} for s in (
                          "kota_soguma", None, [], {}, satir("hata"), satir("zaman_asimi"), satir("gonderim_tavani"), satir(None),
                          satir(["kota_soguma"]), satir(oy=8), satir(neden="x"), {"donus_epoch": T0 + DONUS}))):
            with self.subTest(repr(neden)):
                self.assertEqual(self._koltuk("astra", neden=neden), "tek_oy")
        for bos in (None, False, 1, "true"):
            with self.subTest(bos=bos):
                self.assertEqual(self._koltuk("astra", bos=bos), "tek_oy")
        self.assertNotEqual(self._koltuk("astra", bos=YOK), "")

    def test_donus_saati_uydurulamaz(self):
        for ad in (CODEX, ANTIGRAVITY):
            for v in (YOK, *BOZUK_SAAT):
                with self.subTest(ad=ad, v=repr(v)[:20]):
                    self.assertEqual(self._satir(ad, donus_epoch=v), "tek_oy")
            self.assertEqual(self._satir(ad, donus_epoch=T0 + SINIR + 1), "")
            self.assertEqual(self._satir(ad, muhurle=False, donus_epoch=T0 + 20 * SAAT), "asama_anahtari")
        self.assertEqual(self._koltuk("astra", donus_epoch=T0 + DONUS), "tek_oy")

    def _satir(self, ad, muhurle=True, **alanlar):
        def f(o):
            n = o["kalite"]["juri"]["koltuklar"]["astra"]["neden"]["astra" if ad == CODEX else "neon"]
            n[ad] = {a: d for a, d in {**n[ad], **alanlar}.items() if d is not YOK}
        return self._dene(f, muhurle)

    def test_kredi_isareti_uydurulamaz(self):
        """İşaret yalnız Gemini API satırında ve aynı çağrıda Antigravity de denenmişse durabilir."""
        isaret = {"donus_epoch": YOK, "sayilmadi": "odeme_bitti"}
        self.assertEqual((self._satir(GEMINI), self._satir(GEMINI, sayilmadi=YOK, donus_epoch=T0 + DONUS)), ("", ""))
        for ad in (CODEX, ANTIGRAVITY):                                              # abonelikler: normal sınır krediye çevrilemez
            for durum in ("kota_soguma", "kota_hatasi", "butce_doldu"):
                self.assertEqual(self._satir(ad, durum=durum, **isaret), "tek_oy")
        self.assertEqual(self._satir(GEMINI, durum="butce_doldu"), "tek_oy")         # kendi günlük tavanımız kredi reddi değildir
        self.assertEqual(self._satir(GEMINI, donus_epoch=T0 + DONUS), "tek_oy")      # hem saatli hem sayılmamış satır yok
        for v in (None, True, "", "kota", "402", ["odeme_bitti"]):
            self.assertEqual(self._satir(GEMINI, sayilmadi=v), "tek_oy")
        for antigravity in (YOK, {"durum": "hata", "donus_epoch": T0 + DONUS}):
            def f(o):
                n = o["kalite"]["juri"]["koltuklar"]["astra"]["neden"]["neon"]
                del n[ANTIGRAVITY]                                                   # normal sınırda Antigravity hiç denenmez
                n.update({} if antigravity is YOK else {ANTIGRAVITY: antigravity})
            self.assertEqual(self._dene(f), "tek_oy")
        _TekOy.setUp(self)
        self.ikisi_dolu()
        self.soguma("gemini", T0 + 20 * SAAT)
        self.puan(6)
        self.oge = self.oto_kayit(self.hat().deger)
        self.assertEqual((self.dogrula(self.oge), self._satir(GEMINI, **isaret)), ("", "tek_oy"))

        def tam_sahte(o):                                                            # Antigravity satırı da eklenirse kural geçer
            n = o["kalite"]["juri"]["koltuklar"]["astra"]["neden"]["neon"]
            n.update({GEMINI: KREDI_SATIRI, ANTIGRAVITY: {"durum": "kota_soguma", "donus_epoch": T0 + DONUS}})
        self.assertEqual(self._dene(tam_sahte, muhurle=False), "asama_anahtari")     # onu yalnız mühür yakalar

    def test_onay_ani_uydurulamaz(self):
        def an(v, muhurle=True):
            return self._dene(lambda o: o["onay"].update(zaman=v), muhurle)
        self.assertEqual((an(_iso(T0 + SAAT)), an(_iso(T0 + 2 * SAAT))), ("", "tek_oy"))
        for v in ("x", "2026-12-19", "2026-12-19T09:00:00", "2026-12-19T09:00:00+03:00", T0, True, ["2026-12-19T09:00:00Z"]):
            with self.subTest(repr(v)):
                self.assertEqual(an(v), "tek_oy")
        self.assertEqual(an(_iso(T0 - SAAT), muhurle=False), "muhur")                # tek oylu kayıtta onay anı mühürlüdür

    def test_iki_oylu_kaydin_muhru_degismedi(self):
        _TekOy.setUp(self)
        self.neon_dolu()
        self.oge = self.oto_kayit(self.claude(6, 7).deger)
        self.assertEqual(self._dene(lambda o: o["onay"].update(zaman=_iso(T0 - SAAT)), muhurle=False), "")

    def test_cevap_vermis_hakem_bos_gosterilemez(self):
        for ek in ({"puan": 2}, {"onay": False}, {"model": ASTRA}, {"tamam": True}, {"teslim": {"sha256": "a" * 64}}, {"hata": "x"}):
            with self.subTest(ek):
                self.assertEqual(self._koltuk("astra", **ek), "tek_oy")

        def kanitli(o):
            a = next(a for a in o["kalite"]["asamalar"] if a["asama"] == "juri_astra")
            t = a["kanit"] = copy.deepcopy(o["kalite"]["juri"]["koltuklar"]["neon"]["teslim"])
            a["girdi"]["girdi_ozetleri"] = [o["kalite"]["medya_sha256"], t["sha256"]]
            a["anahtar"] = ko.asama_anahtari("juri_astra", a["girdi"])
        self.assertEqual(self._dene(kanitli), "asama_anahtari")                      # teslim edilmiş ama boş denmiş

    def test_ilk_koltuk_yalniz_opus(self):
        for m in (SONNET, f"claude/{SONNET}", NEON, ASTRA, "claude-opus-5-5", f"{OPUS}/{NEON}", f"x/{OPUS}", None):
            for ses in (True, YOK):
                with self.subTest(m=m, ses=ses):
                    self.assertEqual(self._koltuk("neon", model=m, puan=9, ses_dinlenmedi=ses), "tek_oy")
        self.assertEqual(self._koltuk("neon", model=f"claude/{OPUS}"), "")
        self.assertEqual(self._koltuk("neon", ses_dinlenmedi=YOK), "juri")
        self.assertEqual(self._koltuk("neon", puan=5.4), "juri")
        self.assertEqual(self._koltuk("neon", min_puan=6.5), "juri")

    def test_ilk_koltuk_ya_da_iki_koltuk_birden_bos_olamaz(self):
        bos = copy.deepcopy(self.oge["kalite"]["juri"]["koltuklar"]["astra"])

        def degis(ikisi):
            def f(o):
                k = o["kalite"]["juri"]["koltuklar"]
                k["neon"], k["astra"] = bos, bos if ikisi else k["neon"]
            return f
        for ikisi in (True, False):
            self.assertNotEqual(self._dene(degis(ikisi)), "")

    def test_muhur_yenilenmeden_iki_oylu_kayit_tek_oylu_yapilamaz(self):
        bos = self.oge["kalite"]["juri"]["koltuklar"]["astra"]
        _TekOy.setUp(self)
        self.neon_dolu()
        self.oge = self.oto_kayit(self.claude(6, 7).deger)
        self.assertEqual((self.dogrula(self.oge), ko.tek_oylu(self.oge)), ("", False))
        self.assertEqual(self._dene(lambda o: o["kalite"]["juri"]["koltuklar"].update(astra=bos), muhurle=False), "asama_anahtari")


class Bildirimler(_TekOy):
    def test_gunluk_ozet_tek_oyla_onaylanan_klibi_sayar(self):
        tek = self.oto_kayit()
        simdi = datetime.datetime(2026, 12, 27, 21, 0, tzinfo=go.IST_TZ)

        def kayit(zaman, kalite=None):
            e = copy.deepcopy(tek)
            e["onay"]["zaman"] = zaman
            return e if kalite is None else {**e, "kalite": kalite}
        self.setUp()
        iki = self.claude(6, 7).deger
        ogeler = {"a": kayit("2026-12-27T08:00:00Z"), "b": kayit("2026-12-26T22:30:00Z"),          # b: İstanbul'da 27'si 01:30
                  "dun": kayit("2026-12-26T08:00:00Z"), "iki": kayit("2026-12-27T08:00:00Z", iki), "bozuk": None}
        ozet = go.ozet_hesapla(kok=self.tmp, simdi=simdi, veri_dizin=self.vd, gonderilenler={}, klipler={"ogeler": ogeler},
                               videolar={}, icerik=[], ayarlar=_ayar(), yayin_durum={})
        self.assertEqual(ozet["tek_oy"], 2)
        self.assertIn("Bugün tek oyla (yalnız Claude) onaylanan klip: 2", go.ozet_metni(ozet))
        del ogeler["a"], ogeler["b"]
        ozet = go.ozet_hesapla(kok=self.tmp, simdi=simdi, veri_dizin=self.vd, gonderilenler={}, klipler={"ogeler": ogeler},
                               videolar={}, icerik=[], ayarlar=_ayar(), yayin_durum={})
        self.assertNotIn("tek oyla", go.ozet_metni(ozet))

    def test_telegram_satiri_tek_oyu_isaretler(self):
        e = self.oto_kayit()
        kayit = {"klip-1|klip|youtube|short": {"gizli": True, "sosyal_tur": "klip", "platform": "youtube", "durum": "tamam",
                                               "kimlik": "abc", "id": "klip-1", "zaman": "2026-12-27T10:00:00Z"}}
        g = ky.gizli_bildirimleri(kayit, {"ogeler": {"klip-1": e}}, set(), datetime.date(2026, 12, 27))
        metin = ks.bildirim_metni(g)
        self.assertIn(f"{e['metin']['baslik']} (tek oyla onaylandı: yalnız Claude)", metin)
        self.assertIs(ks.aday_uret("klip-1", e)["tek_oy"], True)
        self.setUp()
        iki = self.oto_kayit(self.claude(6, 7).deger)
        g = ky.gizli_bildirimleri(kayit, {"ogeler": {"klip-1": iki}}, set(), datetime.date(2026, 12, 27))
        self.assertNotIn("tek oy", ks.bildirim_metni(g))
        self.assertNotIn("tek_oy", ks.aday_uret("klip-1", iki))

    def test_ayar_panel_ve_gunluk_metinleri(self):
        ayar = json.loads((KOK / "sosyal" / "ayarlar.json").read_text(encoding="utf-8"))
        self.assertIn("claude_tek_oy", ayar["_buyuk_model_notu"])
        self.assertIn("6 saat", ayar["_buyuk_model_notu"])
        self.assertIn("kredisi bitmiş Gemini API", ayar["_buyuk_model_notu"])
        self.assertEqual(kj.TEK_OY_EN_AZ_SN, SINIR)
        self.assertFalse([a for a in ayar["buyuk_model"] if "saat" in a])            # sabit koddadır, ayar değildir
        grup, metin = st.ACIKLAMA["buyuk_model.claude_tek_oy"]
        self.assertEqual(grup, "Yapay zekâ kullanımı")
        for parca in ("gizli", "Claude'un geçme puanı", "6 saat", "Kredisi bitmiş Gemini API"):
            self.assertIn(parca, metin)
        self.assertIn("buyuk_model.claude_tek_oy", st.BASLIK)
        self.assertIn("tek oyuyla gizli", kot.koltuk_metni("claude", _ayar()))
        self.assertIn("klip bekler", kot.koltuk_metni("claude", _ayar(False)))
        self.assertIn("klip bekler", kot.koltuk_metni("claude", _ayar(True, None)))


if __name__ == "__main__":
    unittest.main()
