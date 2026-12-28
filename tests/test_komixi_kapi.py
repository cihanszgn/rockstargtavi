"""Regression tests for Komixi automatic private upload gate fixes."""
from __future__ import annotations

import copy
import pathlib
import sys
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_sonuc as bs  # noqa: E402
import klip_buyuk_hat as kbh  # noqa: E402
import klip_kanit as kk  # noqa: E402
import klip_kurgu  # noqa: E402
import klip_oyun as ko  # noqa: E402
import klip_yayin as ky  # noqa: E402
import test_v4_e as e  # noqa: E402
import test_v4_h as h  # noqa: E402


class KurguSureVeSaat(h._Hat):
    """Silence-edited MP4 clips must validate against their post-kurgu duration, not raw VOD span."""

    def test_kurgu_kesimli_klip_beklenen_sureyi_korunan_araliklardan_alir(self):
        # Raw VOD span is 37.67s, kurgu removed 6.40s of silence -> edited MP4 is 31.27s.
        paket = copy.deepcopy(self.o["paket"])
        paket["klip_baslangic_sn"] = 100.0
        paket["klip_bitis_sn"] = 137.67
        paket["video"] = {
            "sure_sn": 31.32,
            "kurgu": {
                "surum": 1,
                "kaynak_araligi": [100.0, 137.67],
                "korunan_araliklar": [[0.0, 10.0], [16.4, 37.67]],
                "cikarilan_sn": 6.4,
            },
        }
        self.o["paket"] = paket
        # fx.C2 is at source 121.0 (raw rel 21.0); after 6.4s silence cut at [10.0, 16.4], it plays at 14.6s in edited MP4.
        self.yanit["inceleme"] = {**h.INCELEME, "espri_sn": 14.6}

        gorulen = {}

        def sahte_yokla(anlik, *, beklenen_sure_sn=None):
            gorulen["prob"] = beklenen_sure_sn
            # Real klip_kanit tolerance check against actual MP4 duration (31.32s)
            if beklenen_sure_sn is not None and abs(31.32 - float(beklenen_sure_sn)) > kk._tolerans(float(beklenen_sure_sn)):
                return bs.Sonuc.gecici("sure_paketle_uyusmuyor")
            return bs.Sonuc.tamam({"video": True, "ses": True, "sure_sn": 31.32, "kare": 939, "ornek": 100})

        def sahte_kareler(anlik, cikti, *, sure_sn, paket=None, bulucu=None):
            gorulen["kareler"] = sure_sn
            return bs.Sonuc.tamam(kk.KareSeti((), (), dict(h.GORUNUR)))

        def sahte_kolaj(anlik, sure_sn, cikti):
            gorulen["kolaj"] = sure_sn
            return self._turet(anlik, "kolaj", "kolaj_6", ".jpg", pathlib.Path(cikti).parent)

        with mock.patch.object(kk, "akis_yokla", sahte_yokla), \
             mock.patch.object(kk, "kareler", sahte_kareler), \
             mock.patch.object(kk, "kolaj", sahte_kolaj):
            s = self.hat()

        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertAlmostEqual(gorulen["prob"], 31.27, places=2)
        self.assertAlmostEqual(gorulen["kareler"], 31.27, places=2)
        self.assertAlmostEqual(gorulen["kolaj"], 31.27, places=2)

    def test_kurgulu_ama_gercekten_yarim_mp4_hala_sure_paketle_uyusmuyor_verir(self):
        paket = copy.deepcopy(self.o["paket"])
        paket["klip_baslangic_sn"] = 100.0
        paket["klip_bitis_sn"] = 137.67
        paket["video"] = {
            "sure_sn": 31.32,
            "kurgu": {
                "surum": 1,
                "korunan_araliklar": [[0.0, 10.0], [16.4, 37.67]],
                "cikarilan_sn": 6.4,
            },
        }
        self.o["paket"] = paket
        # fx.C2 is at source 121.0 (raw rel 21.0); after 6.4s silence cut at [10.0, 16.4], it plays at 14.6s in edited MP4.
        self.yanit["inceleme"] = {**h.INCELEME, "espri_sn": 14.6}

        def sahte_yokla(anlik, *, beklenen_sure_sn=None):
            # Truncated MP4: only 12.0s instead of expected 31.27s
            if beklenen_sure_sn is not None and abs(12.0 - float(beklenen_sure_sn)) > kk._tolerans(float(beklenen_sure_sn)):
                return bs.Sonuc.gecici("sure_paketle_uyusmuyor")
            return bs.Sonuc.tamam({"video": True, "ses": True, "sure_sn": 12.0, "kare": 360, "ornek": 100})

        with mock.patch.object(kk, "akis_yokla", sahte_yokla):
            s = self.hat()

        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "sure_paketle_uyusmuyor"))

    def test_kurgusuz_ham_klip_kaynak_araligini_kullanir(self):
        paket = copy.deepcopy(self.o["paket"])
        paket["klip_baslangic_sn"] = 100.0
        paket["klip_bitis_sn"] = 130.0
        paket.pop("video", None)
        self.o["paket"] = paket

        gorulen = {}

        def sahte_yokla(anlik, *, beklenen_sure_sn=None):
            gorulen["prob"] = beklenen_sure_sn
            return bs.Sonuc.tamam({"video": True, "ses": True, "sure_sn": 30.0, "kare": 900, "ornek": 100})

        with mock.patch.object(kk, "akis_yokla", sahte_yokla):
            s = self.hat()

        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertAlmostEqual(gorulen["prob"], 30.0, places=2)

    def test_kurgu_saat_eslemesi_neon_goruntusu_ve_oy_dogrulamayi_hizalar(self):
        import klip_juri as kj
        paket = {
            "yayinci": "Eray",
            "oyun": "CS2",
            "klip_baslangic_sn": 100.0,
            "klip_bitis_sn": 137.67,
            "dokum_cumleleri": [
                {"bas": 100.5, "bit": 102.5, "metin": "Bak şimdi profesyonel atış geliyor."},
                {"bas": 130.0, "bit": 133.0, "metin": "Abi kendi bombama öldüm ya."},
            ],
            "video": {
                "sure_sn": 31.27,
                "kurgu": {
                    "surum": 1,
                    "korunan_araliklar": [[0.0, 10.0], [16.4, 37.67]],
                    "cikarilan_sn": 6.4,
                },
            },
        }
        satirlar = ko._goreli_dokum_satirlari(paket)
        self.assertEqual(len(satirlar), 2)
        # Setup before silence cut stays at [0.5, 2.5]; punchline after 6.4s silence cut maps to [23.6, 26.6].
        self.assertAlmostEqual(satirlar[0]["bas"], 0.5, places=2)
        self.assertAlmostEqual(satirlar[1]["bas"], 23.6, places=2)
        self.assertAlmostEqual(satirlar[1]["bit"], 26.6, places=2)

        # Neon watches the 31.27s edited video and reports punchline at edited-video 23.6s.
        ham = {
            **h.INCELEME,
            "kurulum_alintisi": "Bak şimdi profesyonel atış geliyor.",
            "kurulum_sn": 0.5,
            "alinti": "Abi kendi bombama öldüm ya.",
            "espri_sn": 23.6,
        }
        inc = ko._inceleme_paketi_kur(
            ham, {"oyun": "CS2"}, paket, None,
            model_adi="gemini/gemini-4-neon", sure_sn=31.27, cagri_sure_sn=1.0, onbellek=False,
        )
        # Mapped back to source VOD clock (100.0 + 30.0 = 130.0) so oy_dogrula matches dokum_cumleleri!
        self.assertAlmostEqual(inc["juri_oyu"]["kurulum_sn"], 100.5, places=2)
        self.assertAlmostEqual(inc["juri_oyu"]["espri_sn"], 130.0, places=2)
        dog = kj._neon_oy_dogrula(inc["juri_oyu"], paket, 4.0)
        self.assertIs(dog["kanitli"], True, dog)
        self.assertIs(dog["onay"], True, dog)


class KurulumIstemiVeSurum(h._Hat):
    """_neon_klip_istemi must instruct Neon on the first-3s setup rule, and ISTEM_SURUMU bump invalidates stale v1 rejections."""

    def test_neon_klip_istemi_ilk_uc_saniye_kurulum_kuralini_acikca_bildirir(self):
        istem = ko._neon_klip_istemi(
            {"kisa_ad": "Eray", "oyun": "CS2"},
            self.o["paket"],
            30.0,
            ko._goreli_dokum_satirlari(self.o["paket"]),
        )
        self.assertIn("0 <= kurulum_sn <= 3", istem)

    def test_istem_surumu_artinca_eski_v1_kurulum_reddi_yeniden_degerlendirilir(self):
        self.assertGreaterEqual(kbh.ISTEM_SURUMU, 2)
        orta = "Al al al ya yer var balık av malzemeleri diye yer var"
        self.o["paket"]["dokum_cumleleri"].insert(1, {"bas": 107.45, "bit": 111.0, "metin": orta})
        # Simulate a clip rejected under old ISTEM_SURUMU=1 (Neon returned kurulum_sn=7.45 because prompt lacked 0..3s rule)
        with mock.patch.object(kbh, "ISTEM_SURUMU", 1):
            self.yanit["inceleme"] = {**h.INCELEME, "kurulum_alintisi": orta, "kurulum_sn": 7.45}
            s1 = self.hat()
            self.assertEqual((s1.durum, s1.neden), (bs.Durum.KALICI, "kurulum_ilk_uc_saniyede_degil"))
            self.assertEqual(kbh.uygunluk(self.o, None, ort=self.ort()).sinif, "REDDEDILDI")

        # Under current ISTEM_SURUMU (>=2), stale v1 inceleme cache is invalidated -> clip becomes DEGERLENDIR again
        self.assertEqual(kbh.uygunluk(self.o, None, ort=self.ort()).sinif, "DEGERLENDIR")
        # With fixed prompt, Neon returns setup within 0..3s -> clip passes!
        self.yanit["inceleme"] = dict(h.INCELEME)
        s2 = self.hat(h.T0 + 60)
        self.assertIs(s2.durum, bs.Durum.TAMAM, s2.neden)


class OncelikSizmasiVeGeciciHata(e._Erken):
    """_buyuk_yedek mutating o['_oncelik']='backfill' must not leak into _buyuk_sec and throttle new clips to 3/run."""

    def test_yedek_sonrasi_yeni_klipler_backfill_tavanina_takilmaz(self):
        # Create 5 brand-new clips (no ESKI_KARAR in manifest).
        ids = [self.klip(ad) for ad in "abcde"]
        ogeler = self.ogeler()
        m = self.manifest()
        # Production sequence in _otomatik_tur: eksik_kaynak_denetimi_tamamla -> otomatik_sec on the SAME ogeler list.
        ky.eksik_kaynak_denetimi_tamamla(ogeler, m, e.SOSYAL, {"ayar": {"konusma_kaynak_denetimi": True}})
        # _buyuk_yedek evaluated 3 clips (backfill cap) and stamped _oncelik='backfill' on all ogeler via hat.aday(yeniden=True).
        secilen, notlar = ky.otomatik_sec(
            ogeler, m, {"klip": {"otomatik_gizli": True, "gizli_gunluk_en_fazla": 6, "komixi_gunluk_toplam": 8}},
            {}, "2026-12-21", self.kayar,
        )
        # All 5 brand-new clips must be evaluated and approved (not throttled to 3 by leaked _oncelik='backfill').
        self.assertEqual(len(secilen), 5, f"expected 5 new clips selected, got {len(secilen)}: {notlar}")
        self.assertEqual(sorted(o["id"] for o in secilen), sorted(ids))
        # None of them are old-decision clips, so 'eski kararlı klip ... yeniden değerlendirildi' must not count them.
        self.assertFalse(any("eski kararlı klip" in n for n in notlar), notlar)

    def test_aday_yeni_klipte_onceki_backfill_onceligini_temizler(self):
        i = self.klip("a")
        o = self.oge(i)
        self.assertIs(kbh.aday(o, None, yeniden=True, ort=self.ort()), True)
        self.assertEqual(o.get("_oncelik"), "backfill")
        # Calling aday with yeniden=False on the same dict (no ESKI_KARAR) must clear _oncelik.
        self.assertIs(kbh.aday(o, {"tur": "klip", "otomatik": True}, yeniden=False, ort=self.ort()), True)
        self.assertNotIn("_oncelik", o)

    def test_gecici_neon_hatasi_klibi_kalici_oldurmez_sonraki_turda_dener(self):
        i = self.klip("a")
        self.yanit["inceleme"] = h._hata()
        m = self.manifest()
        ogeler = self.ogeler()
        _, notlar = ky.eksik_kaynak_denetimi_tamamla(ogeler, m, e.SOSYAL, {"ayar": {"konusma_kaynak_denetimi": True}})
        self.assertTrue(any("inceleme tamamlanamadı" in n and "Neon" not in n for n in notlar), notlar)
        # Must NOT write permanent otomatik_red to manifest; class becomes BEKLIYOR_TEKRAR.
        self.assertNotIn("otomatik_red", self.d(i) or {})
        self.assertEqual(self.sn(i), "BEKLIYOR_TEKRAR")
        # After backoff expires (15 min = 900s), clip becomes DEGERLENDIR again and succeeds when Neon recovers.
        self.yanit["inceleme"] = dict(h.INCELEME)
        with mock.patch.object(kbh, "ortam", lambda simdi=None, **ek: self.ort(h.T0 + 1000)):
            self.assertEqual(kbh.uygunluk(self.oge(i), self.d(i), ort=self.ort(h.T0 + 1000)).sinif, "DEGERLENDIR")
            secilen, _ = self.sec()
        self.assertEqual(secilen, [i])


if __name__ == "__main__":
    unittest.main()
