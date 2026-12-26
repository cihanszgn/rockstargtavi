"""Komixi hattında Claude yedeği (Cio, 2026-12-27): koltuklar, yayın doğrulayıcısı, dürüst kayıt, park edilmiş klipler.

Hiçbir test gerçek model CLI'ı ya da ffmpeg çalıştırmaz (`test_v4_h._Hat` sahteleri).
"""
from __future__ import annotations

import copy
import os
import pathlib
import sys
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_sonuc as bs  # noqa: E402
import buyuk_model as bm  # noqa: E402
import klip_buyuk_hat as kbh  # noqa: E402
import klip_juri as kj  # noqa: E402
import klip_kanit_oku as ko  # noqa: E402
import klip_oyun  # noqa: E402
import test_v4_f as f  # noqa: E402
import test_v4_h as h  # noqa: E402
import v4_fikstur as fx  # noqa: E402

T0, B_AYAR = h.T0, h.B_AYAR
OPUS, SONNET, NEON = "claude-opus-5-6", "claude-sonnet-5-6", "gemini-4-neon"
ACIK = {**f.AYAR, "astra_gunluk_tavan": 0, "claude_yedek": True, "claude_gunluk_tavan": 40}
KAPALI = {**ACIK, "claude_yedek": False}


class _Yedek(h._Hat):
    def setUp(self):
        super().setUp()
        self.ayar, self.modeller = ACIK, []
        y = mock.patch.dict(os.environ, {"BUYUK_MODEL_CLAUDE_BIN": sys.executable})   # var olan bir dosya; çalıştırılmaz
        y.start()
        self.addCleanup(y.stop)

    def model(self, **kw):
        self.modeller.append((kw["saglayici"], kw["model"]))
        y = getattr(self, "claude_hatasi", None)
        if kw["saglayici"] == "claude" and y is not None:
            raise y
        return super().model(**kw)

    def neon_dolu(self, simdi=T0):
        for s, metin in (("gemini", "HTTP 402: Your prepayment credits are depleted"), ("antigravity", "HTTP 429 quota")):
            bm._gercek_kota_kaydet_epoch(s, bm.NEON_MODEL, metin, veri_dizin=self.vd, simdi=simdi, pano_yaz=False,
                                         bitis=T0 + 6 * 3600)

    def claude_karari(self):
        self.neon_dolu()
        return self.olumlu()


def _yeniden_muhurle(oge):
    """Koltuk değiştirilmiş kaydı baştan mühürler: ret, mühürden değil koltuk kuralından gelsin."""
    k = oge["kalite"]
    for a in k["asamalar"]:
        if a["asama"].startswith("juri_"):
            a["sonuc_ozeti"] = ko._ozet(k["juri"]["koltuklar"][a["asama"][5:]])
    k["karar_imza"] = ko.karar_imza(k["asamalar"], k["esikler"], {"kalite": k["kural"], "juri": k["juri"]["kural"]})
    return fx.onay_muhurle(oge)


class Koltuklar(_Yedek):
    def test_neon_dolu_iki_koltugu_da_claude_doldurur_ve_kayit_yayin_kapisindan_gecer(self):
        kalite = self.claude_karari()
        self.assertEqual(self.modeller, [("claude", OPUS), ("claude", SONNET)])
        k = kalite["juri"]["koltuklar"]
        self.assertEqual((k["neon"]["model"], k["astra"]["model"], k["astra"]["kopru"]), (OPUS, SONNET, True))
        self.assertEqual((k["neon"]["ses_dinlenmedi"], k["astra"]["ses_dinlenmedi"]), (True, True))
        self.assertEqual(ko._degerlendir(self.yayin_kaydi(kalite), B_AYAR, T0), "")

    def test_neon_aciksa_claude_hic_kullanilmaz_ve_isaret_yazilmaz(self):
        k = self.olumlu()["juri"]["koltuklar"]
        self.assertEqual([m for _, m in self.modeller], [NEON, NEON])
        self.assertNotIn("ses_dinlenmedi", {**k["neon"], **k["astra"]})

    def test_neon_arada_biterse_yalniz_ikinci_koltuk_claude(self):
        asil = self.model

        def model(**kw):
            s = asil(**kw)
            self.neon_dolu()                                   # ilk inceleme Neon'un son hakkıydı
            return s
        self.model = model
        kalite = self.olumlu()
        k = kalite["juri"]["koltuklar"]
        self.assertEqual((k["neon"]["model"], k["astra"]["model"]), (NEON, SONNET))
        self.assertNotIn("ses_dinlenmedi", k["neon"])
        self.assertIs(k["astra"]["ses_dinlenmedi"], True)
        self.assertEqual(ko._degerlendir(self.yayin_kaydi(kalite), B_AYAR, T0), "")

    def test_dusuk_claude_puani_ret_olur_kapi_gevsemez(self):
        self.yanit["kopru"] = {**h.IKINCI, "onay": False, "puan": 1}
        self.neon_dolu()
        self.assertIs(self.hat().durum, bs.Durum.KALICI)

    def test_uydurma_alinti_claudeda_da_ret(self):
        self.yanit["inceleme"] = {**h.INCELEME, "alinti": "dökümde hiç geçmeyen bambaşka bir cümle"}
        self.neon_dolu()
        self.assertIs(self.hat().durum, bs.Durum.KALICI)


class Dogrulayici(_Yedek):
    def _neden(self, **degisim):
        oge = self.yayin_kaydi(copy.deepcopy(self.kalite))
        for ad, alanlar in degisim.items():
            koltuk = oge["kalite"]["juri"]["koltuklar"][ad]
            for a, v in alanlar.items():
                koltuk.pop(a, None) if v is None else koltuk.__setitem__(a, v)
        return ko._degerlendir(_yeniden_muhurle(oge), B_AYAR, T0)

    def setUp(self):
        super().setUp()
        self.kalite = self.claude_karari()

    def test_kontrol_yeniden_muhur_gecerli_kaydi_bozmaz(self):
        self.assertEqual(self._neden(), "")

    def test_iki_koltuk_ayni_claude_modeli_olamaz(self):
        for m in (OPUS, SONNET):
            with self.subTest(m):
                self.assertEqual(self._neden(neon={"model": m}, astra={"model": m}), "juri")
        self.assertEqual(self._neden(neon={"model": OPUS}, astra={"model": f"claude/{OPUS}"}), "juri")

    def test_claude_ikinci_koltukta_yalniz_kopru_olarak(self):
        for deger in (None, False, 1, "true"):
            with self.subTest(deger):
                self.assertEqual(self._neden(astra={"kopru": deger}), "juri")

    def test_izinli_iki_model_disindaki_claude_sayilmaz(self):
        for m in ("claude", "claude-opus-5-5", "claude-haiku-5-5", "claude-opus-5-6-x", "x-claude-opus-5-6",
                  "anthropic/claude-opus-5-6"):
            with self.subTest(m):
                self.assertEqual(self._neden(neon={"model": m}), "juri")
                self.assertEqual(self._neden(astra={"model": m}), "juri")

    def test_ses_dinlenmedi_isareti_olmayan_claude_oyu_sayilmaz(self):
        for ad in ("neon", "astra"):
            for deger in (None, False, 1):
                with self.subTest(ad=ad, deger=deger):
                    self.assertEqual(self._neden(**{ad: {"ses_dinlenmedi": deger}}), "juri")

    def test_eski_koltuk_kurallari_surer(self):
        neon = {"model": NEON, "ses_dinlenmedi": None}
        self.assertEqual(self._neden(neon=neon, astra=neon), "")                       # Neon + Neon köprüsü
        self.assertEqual(self._neden(neon=neon, astra={**neon, "kopru": None}), "juri")
        astra = {"model": "gpt-6.3-astra", "ses_dinlenmedi": None, "kopru": None}
        self.assertEqual(self._neden(neon=neon, astra=astra), "")
        self.assertEqual(self._neden(astra=astra), "")                                 # Opus + Astra
        self.assertEqual(self._neden(neon=astra), "juri")

    def test_aile_tam_adla_eslesir(self):
        for m in (OPUS, SONNET, f"claude/{OPUS}"):
            self.assertEqual(kj.buyuk_aile(m), "claude")
        for m in ("claude", "claude-opus-5-5", "claude-haiku-5-5", "claude-opus-5-6-x", "x/claude-opus-5-6",
                  "anthropic/claude-opus-5-6", None, ""):
            self.assertIsNone(kj.buyuk_aile(m), m)


class DurustKayit(_Yedek):
    def test_inceleme_paketi_gercek_modeli_ve_sesin_dinlenmedigini_yazar(self):
        self.claude_karari()
        inc = kbh._depo_oku(self.ort(), "klip-1")["inceleme"]["sonuc"]
        self.assertEqual((inc["model"], inc["ses_dinlenmedi"], inc["degraded_no_audio"]), (OPUS, True, False))
        self.assertIs(inc["juri_oyu"]["ses_dinlenmedi"], True)
        for ad in ("konusma_kaynak_denetimi", "sosyal_kaynak_denetimi"):
            self.assertEqual((inc[ad]["onay"], inc[ad]["model"]), (True, OPUS))
            self.assertNotIn("Neon", inc[ad]["neden"])
            self.assertIn("ses dinlenmedi", inc[ad]["neden"])

    def test_neon_klip_incele_gercek_saglayiciyi_yazar(self):
        yol = self.dosya("k.mp4", b"x")
        for saglayici, model, beklenen, isaret in (
                ("claude", OPUS, f"claude/{OPUS}", True), ("gemini", NEON, f"gemini/{NEON}", None),
                ("antigravity", NEON, f"antigravity/{NEON}", None), (None, NEON, f"gemini/{NEON}", None)):
            res = {"veri": dict(h.INCELEME), "model": model, **({"saglayici": saglayici} if saglayici else {})}
            with self.subTest(saglayici), mock.patch.object(klip_oyun, "_sure_olcum", return_value=40.0):
                p = klip_oyun.neon_klip_incele(yol, {"oyun": "X"}, self.o["paket"], {}, cagir=lambda *a, _r=res: _r)
                self.assertEqual((p["model"], p.get("ses_dinlenmedi")), (beklenen, isaret))


class ParkEdilmisKlip(_Yedek):
    """`sonraki_epoch` Neon'un dönüşüne kurulmuş klip, Claude devralabiliyorsa beklemeden değerlendirilir."""

    def _parkla(self):
        self.neon_dolu()
        self.ayar = KAPALI
        s = self.hat()
        self.assertEqual((s.durum, s.neden, self.modeller), (bs.Durum.GECICI, "saglayici_engelli", []))
        self.assertGreater(s.bekle_epoch, T0 + 3600)

    def _sinif(self, t):
        return kbh.uygunluk(self.o, {}, ort=self.ort(t)).sinif

    def test_claude_acilinca_park_edilmis_klip_ilerler(self):
        self._parkla()
        self.assertEqual(self._sinif(T0 + 60), "BEKLIYOR_KOTA")
        self.ayar = ACIK
        self.assertEqual(self._sinif(T0 + 60), "DEGERLENDIR")
        self.assertIs(self.hat(T0 + 60).durum, bs.Durum.TAMAM)

    def test_claude_da_doluysa_kapali_kalir_ve_oy_yazilmaz(self):
        self.neon_dolu()
        self.claude_hatasi = bm._KotaHatasi("usage limit reached", bitis=T0 + 7200, modeller=(OPUS, SONNET))
        s = self.hat()
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "saglayici_engelli"))
        self.assertNotIn("inceleme", kbh._depo_oku(self.ort(), "klip-1"))
        self.assertEqual(self._sinif(T0 + 60), "BEKLIYOR_KOTA")
        self.assertIs(self.hat(T0 + 60).durum, bs.Durum.GECICI)
        self.assertEqual(len(self.modeller), 1)                 # soğumadaki Claude yeniden aranmaz

    def test_gonderilmis_kota_hatasindan_sonra_kisa_bekleme_yine_uygulanir(self):
        """Sayılan bir deneme (gönderim yapıldı) kendi 15 dakikasını bekler; atlanan yalnız Neon'un dönüş saatidir."""
        self.ayar = KAPALI
        asil = self.model
        self.model = mock.Mock(side_effect=bm.BuyukModelHatasi("HTTP 429 usage limit"))
        s = self.hat()
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "saglayici_engelli"))
        self.model, self.ayar = asil, ACIK
        self.neon_dolu()
        self.assertEqual(self.hat(T0 + 60).neden, "bekleme")
        self.assertIs(self.hat(T0 + 901).durum, bs.Durum.TAMAM)

    def test_kota_disi_bekleme_atlanmaz(self):
        self.neon_dolu()
        self.claude_hatasi = bm.BuyukModelHatasi("HTTP 500")
        self.assertIs(self.hat().durum, bs.Durum.GECICI)
        self.claude_hatasi = None
        self.assertEqual(self.hat(T0 + 60).neden, "bekleme")

    def test_ikinci_koltukta_claude_siniri_bitince_neon_beklenmeden_tamamlanir(self):
        self.neon_dolu()
        self.yanit["kopru"] = bm._KotaHatasi("usage limit reached", bitis=T0 + 7200, modeller=(SONNET,))
        s = self.hat()
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "saglayici_engelli"))
        self.yanit["kopru"] = dict(h.IKINCI)
        self.assertIs(self.hat(T0 + 7100).durum, bs.Durum.GECICI)
        self.assertIs(self.hat(T0 + 7201).durum, bs.Durum.TAMAM)      # Neon'un dönüşü (T0 + 6 sa) beklenmedi
        self.assertEqual([m for _, m in self.modeller], [OPUS, SONNET, SONNET])


if __name__ == "__main__":
    unittest.main()
