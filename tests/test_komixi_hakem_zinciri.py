"""Klip puanlama zinciri (Cio, 2026-12-27: "Claude ile neon arasına codexi de ekle astra olsun"):

Neon varsa Neon + Astra. Neon yoksa Astra (genel sınır) + Opus (`claude_min_puan`). İkisi de yoksa Opus, tek oy
kuralıyla. Bir hakem iki koltuğa birden oturmaz, aynı klip sürümü için kimseye iki kez sorulmaz.

Hiçbir test gerçek model CLI'ı ya da ffmpeg çalıştırmaz (`test_v4_h._Hat` sahteleri).
"""
from __future__ import annotations

import copy
import datetime
import pathlib
import sys
import unittest

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_claude as bc  # noqa: E402
import bm_sonuc as bs  # noqa: E402
import buyuk_model as bm  # noqa: E402
import klip_buyuk_hat as kbh  # noqa: E402
import test_komixi_claude_yedek as cy  # noqa: E402
import test_komixi_tek_oy as to  # noqa: E402
import test_v4_h as h  # noqa: E402

T0, SAAT, DONUS = h.T0, to.SAAT, to.DONUS
OPUS, SONNET, NEON, ASTRA = cy.OPUS, cy.SONNET, cy.NEON, cy.ASTRA
C_OPUS, C_ASTRA, C_NEON = ("claude", OPUS), ("codex", ASTRA), ("gemini", NEON)


class _Zincir(to._TekOy):
    """Genel sınır 7, Claude'un sınırı 6, tek oy açık; Astra'nın hakkı var."""

    def setUp(self):
        super().setUp()
        self.deger = 6

    def puanlar(self, ilk, ikinci):
        self.puan(ilk, ikinci)
        self.yanit["claude"] = {**h.IKINCI, "puan": ikinci}

    def koltuklar(self, s):
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        k = s.deger["juri"]["koltuklar"]
        return k["neon"], k["astra"]

    def astra_oyu_bekliyor(self, hata):
        """Astra ilk koltukta geçti, Claude o anda cevap veremedi."""
        self.neon_dolu()
        self.puanlar(7, 6)
        self.claude_hatasi = hata
        s = self.hat()
        self.bekler(s)
        self.assertEqual(self.modeller[0], C_ASTRA)
        self.assertNotIn("juri_astra", kbh._depo_oku(self.ort(), "klip-1"))
        self.claude_hatasi = None
        return s


class Sira(_Zincir):
    def test_neon_varken_sira_degismez(self):
        self.puanlar(7, 7)
        ilk, ikinci = self.koltuklar(self.hat())
        self.assertEqual(self.modeller, [C_NEON, C_ASTRA])
        self.assertEqual((ilk["model"], ikinci["model"]), (NEON, ASTRA))
        self.assertNotIn("ses_dinlenmedi", {**ilk, **ikinci})

    def test_neon_yoksa_astra_ilk_opus_ikinci_koltukta(self):
        self.neon_dolu()
        self.puanlar(7, 6)
        s = self.hat()
        ilk, ikinci = self.koltuklar(s)
        self.assertEqual(self.modeller, [C_ASTRA, C_OPUS])
        self.assertEqual((ilk["model"], ilk["ses_dinlenmedi"], ikinci["model"]), (ASTRA, True, OPUS))
        self.assertNotIn("min_puan", ilk)                       # Astra genel sınırda
        self.assertEqual(ikinci["min_puan"], 6)                 # Claude kendi sınırında
        self.assertNotIn("kopru", ikinci)
        self.assertEqual(s.deger["juri"]["neden"], "kanitli_juri")
        self.assertEqual(self.dogrula(self.yayin_kaydi(s.deger)), "")
        inc = kbh._depo_oku(self.ort(), "klip-1")["inceleme"]["sonuc"]
        self.assertEqual((inc["model"], inc["ses_dinlenmedi"], inc["degraded_no_audio"]), (ASTRA, True, False))
        self.assertEqual(inc["konusma_kaynak_denetimi"]["neden"], "Astra kare+döküm doğrulaması (ses dinlenmedi)")

    def test_ikisi_de_kendi_sinirini_gecmeli_ilk_ret_kesindir(self):
        for ilk, ikinci, giden in ((6.9, 10, [C_ASTRA]), (10, 5.9, [C_ASTRA, C_OPUS])):
            with self.subTest(ilk=ilk, ikinci=ikinci):
                self.setUp()
                self.neon_dolu()
                self.puanlar(ilk, ikinci)
                self.assertIs(self.hat().durum, bs.Durum.KALICI)
                self.assertEqual((self.modeller, self.sinif()), (giden, "REDDEDILDI"))
                self.neon_acil()                                # Neon'un dönmesi kararı yeniden açmaz
                self.assertIs(self.hat(T0 + SAAT).durum, bs.Durum.KALICI)
                self.assertEqual(self.modeller, giden)

    def test_ikisi_de_yoksa_opus_tek_basina(self):
        s = self.tek_oy(6)
        ilk, ikinci = self.koltuklar(s)
        self.assertEqual((self.modeller, ilk["model"], ikinci["bos"]), ([C_OPUS], OPUS, True))
        self.assertEqual(s.deger["juri"]["neden"], "tek_oy_claude")

    def test_ikisi_de_yok_ama_biri_alti_saat_icinde_donecekse_beklenir(self):
        self.bekler(self.tek_oy(6, astra=5 * SAAT))
        self.assertEqual(self.modeller, [C_OPUS])

    def test_claude_yedek_kapaliyken_astra_ilk_koltuga_oturmaz(self):
        self.neon_dolu()
        self.ayar = {**cy.ASTRALI, "claude_yedek": False}
        self.assertIs(self.hat().durum, bs.Durum.GECICI)
        self.assertEqual(self.modeller, [])


class AstraOyVerdiClaudeYok(_Zincir):
    """Tek başına Astra oyu geçmez; Claude dönünce yalnız Claude'a sorulur."""

    def _tamamlanir(self, t):
        n = len(self.modeller)
        ilk, ikinci = self.koltuklar(self.hat(t))
        self.assertEqual((self.modeller[n:], ilk["model"], ikinci["model"]), ([C_OPUS], ASTRA, OPUS))
        self.assertEqual(self.modeller.count(C_ASTRA), 1)

    def test_kullanim_siniri(self):
        self.astra_oyu_bekliyor(bm._KotaHatasi("usage limit reached", bitis=T0 + 2 * SAAT, modeller=(OPUS, SONNET)))
        self.assertEqual(self.sinif(t=T0 + SAAT), "BEKLIYOR_KOTA")
        self.bekler(self.hat(T0 + SAAT), t=T0 + SAAT)
        self.assertEqual(self.modeller, [C_ASTRA, C_OPUS])      # soğuyan Claude yeniden aranmaz
        self.assertEqual(self.sinif(t=T0 + 2 * SAAT + 60), "DEGERLENDIR")   # Neon'un dönüşü (T0 + 12 sa) beklenmez
        self._tamamlanir(T0 + 2 * SAAT + 60)

    def test_hata_verirse_kisa_bekleyip_yine_claudea_sorulur(self):
        self.astra_oyu_bekliyor(bm.BuyukModelHatasi("HTTP 500 server error"))
        self.assertEqual(self.sinif(t=T0 + 60), "BEKLIYOR_TEKRAR")
        self.assertEqual(self.sinif(t=T0 + 901), "DEGERLENDIR")
        self._tamamlanir(T0 + 901)

    def test_gunluk_hak_bitince_gece_yarisi_surer(self):
        self.ayar = {**cy.ASTRALI, "claude_gunluk_tavan": 1}
        bc.hak_al(self.vd, 1, T0)
        self.neon_dolu()
        self.puanlar(7, 6)
        s = self.hat()
        self.bekler(s)
        self.assertEqual(self.modeller, [C_ASTRA])
        gece = bm._tarih_epoch(bm._ist_yarin_gece_yarisi_str(T0))
        self.assertLessEqual(s.bekle_epoch, gece + 60)
        self.assertEqual(self.sinif(t=T0 + 60), "BEKLIYOR_KOTA")
        self._tamamlanir(gece + 60)

    def test_ucretli_kapaliyken_bekler_acilinca_surer(self):
        self.neon_dolu()
        self.puanlar(7, 6)
        bc.ucretli_kapat(self.vd, "deneme", T0)
        self.bekler(self.hat())
        self.assertEqual(self.modeller, [C_ASTRA])
        bc.ucretli_ac(self.vd, T0 + 60)
        self._tamamlanir(T0 + 901)

    def test_neon_donerse_ikinci_koltugu_neon_doldurur(self):
        self.astra_oyu_bekliyor(bm._KotaHatasi("usage limit reached", bitis=T0 + 20 * SAAT, modeller=(OPUS, SONNET)))
        self.yanit["kopru"] = {**h.IKINCI, "puan": 7}            # köprü genel notla (7) geçer, Claude'unkiyle değil
        ilk, ikinci = self.koltuklar(self.hat(T0 + 12 * SAAT + 60))
        self.assertEqual((ilk["model"], ikinci["model"], ikinci["kopru"]), (ASTRA, NEON, True))
        self.assertEqual(self.modeller.count(C_ASTRA), 1)

    def test_astranin_gonderim_tavani_claudeun_koltugunu_kapatmaz(self):
        self.neon_dolu()
        self.puanlar(7, 6)
        self.yanit["inceleme"] = bm.BuyukModelHatasi("HTTP 500 server error")
        t = T0
        for bekleme in (901, 3601, 14401):                      # üç hata, dördüncü gönderim oy olur
            self.bekler(self.hat(t), t=t)
            t += bekleme
        self.puanlar(7, 6)
        self.assertEqual([k["model"] for k in self.koltuklar(self.hat(t))], [ASTRA, OPUS])
        self.assertEqual(self.modeller, [C_ASTRA] * 4 + [C_OPUS])

    def test_claudeun_cevabina_eklenen_alan_oya_girmez(self):
        self.neon_dolu()
        self.puanlar(7, 6)
        self.yanit["claude"].update(kopru=True, min_puan=1, ses_dinlenmedi=False, not_="x")
        s = self.hat()
        self.assertEqual(self.koltuklar(s)[1]["min_puan"], 6)
        self.assertFalse({"kopru", "ses_dinlenmedi", "not_"} & set(self.koltuklar(s)[1]))
        self.assertEqual(self.dogrula(self.yayin_kaydi(s.deger)), "")


class AstraBiterse(_Zincir):
    def _bitir(self):
        """Astra'nın sıradaki cevabı kota reddi."""
        asil = self.model

        def model(**kw):
            if kw["saglayici"] == "codex":
                self.modeller.append((kw["saglayici"], kw["model"]))
                donus = datetime.datetime.fromtimestamp(T0 + DONUS)
                raise bm.BuyukModelHatasi(f"usage limit reached, try again at {donus:%b} {donus.day}th, {donus:%Y %I:%M %p}")
            return asil(**kw)
        self.model = model

    def test_ilk_koltukta_kota_reddi_ayni_cagrida_claudea_gecer(self):
        self.neon_dolu()
        self.puanlar(6, 6)
        self._bitir()
        ilk, ikinci = self.koltuklar(self.hat())
        self.assertEqual((self.modeller, ilk["model"], ikinci["bos"]), ([C_ASTRA, C_OPUS], OPUS, True))

    def test_klipler_arasinda_biterse_sonraki_klip_astraya_sormaz(self):
        self.neon_dolu()
        self.puanlar(7, 6)
        self.koltuklar(self.hat())
        self.soguma("codex", T0 + DONUS)
        self.modeller.clear()
        self.o = {**self.o, "id": "klip-2", "mp4": self.dosya("klip2.mp4", b"baska-klip" * 300)}
        self.puanlar(6, 6)
        self.assertEqual(self.koltuklar(self.hat())[0]["model"], OPUS)
        self.assertEqual(self.modeller, [C_OPUS])

    def test_kendi_oyundan_sonra_biterse_opus_surer(self):
        self.neon_dolu()
        self.puanlar(7, 6)
        self.ilk_cagridan_sonra(lambda: self.soguma("codex", T0 + DONUS))
        self.assertEqual([k["model"] for k in self.koltuklar(self.hat())], [ASTRA, OPUS])
        self.assertEqual(self.modeller, [C_ASTRA, C_OPUS])

    def test_gunluk_payi_biterse_claudea_gecer(self):
        self.ayar = cy.ACIK                                     # Astra tavanı 0
        self.neon_dolu()
        self.puanlar(6, 6)
        self.hat()
        self.assertEqual(self.modeller, [C_OPUS])

    def test_yanit_hatasi_baskasina_gecmez_kisa_bekleyip_yine_sorulur(self):
        self.neon_dolu()
        self.puanlar(7, 6)
        self.yanit["inceleme"] = bm.BuyukModelHatasi("HTTP 500 server error")
        self.bekler(self.hat())
        self.assertEqual(self.modeller, [C_ASTRA])
        self.puanlar(7, 6)
        self.assertEqual([k["model"] for k in self.koltuklar(self.hat(T0 + 901))], [ASTRA, OPUS])


class EskiKayit(_Zincir):
    """Yeni sıra gelmeden önce beklemeye geçmiş klipler."""

    def test_claude_ilk_oyu_olan_klip_astra_ile_surer(self):
        self.tek = False
        self.bekler(self.tek_oy(6))
        self.assertEqual(self.modeller, [C_OPUS])
        self.puanlar(6, 7)
        ilk, ikinci = self.koltuklar(self.hat(T0 + DONUS + 120))
        self.assertEqual((self.modeller, ilk["model"], ikinci["model"]), ([C_OPUS, C_ASTRA], OPUS, ASTRA))

    def test_neon_ilk_oyu_olan_klip_astra_ile_surer_claude_oturmaz(self):
        self.puanlar(7, 7)
        self.soguma("codex", T0 + 2 * SAAT)
        self.ilk_cagridan_sonra(self.neon_dolu)
        self.bekler(self.hat())
        self.assertEqual(self.modeller, [C_NEON])
        self.bekler(self.hat(T0 + SAAT), t=T0 + SAAT)
        ilk, ikinci = self.koltuklar(self.hat(T0 + 2 * SAAT + 120))
        self.assertEqual((self.modeller, ilk["model"], ikinci["model"]), ([C_NEON, C_ASTRA], NEON, ASTRA))

    def test_oysuz_bekleyen_klibi_astra_alir_claude_kapaliyken_de(self):
        """Neon'un dönüşüne kurulmuş bekleme: ilk koltuğu alabilecek biri varken beklenmez."""
        self.neon_dolu()
        self.ayar = {**cy.ASTRALI, "claude_yedek": False}
        self.assertEqual(self.hat().neden, "saglayici_engelli")
        self.ayar = {**cy.ASTRALI, "claude_gunluk_tavan": 0}
        self.assertEqual(self.sinif(t=T0 + 60), "DEGERLENDIR")
        self.puanlar(7, 6)
        self.bekler(self.hat(T0 + 60), t=T0 + 60)
        self.assertEqual(self.modeller, [C_ASTRA])

    def test_ne_astra_ne_claude_varsa_bekleme_atlanmaz(self):
        self.neon_dolu()
        self.ayar = {**cy.ACIK, "claude_gunluk_tavan": 0}
        self.assertEqual(self.hat().neden, "saglayici_engelli")
        self.assertEqual(self.sinif(t=T0 + 60), "BEKLIYOR_KOTA")
        self.assertEqual(self.modeller, [])


class Dogrulayici(_Zincir):
    """Yayın kapısı ve GitHub aynı kuralı arar: iki ayrı aile, sırasıyla izinli çiftler."""

    def setUp(self):
        super().setUp()
        self.neon_dolu()
        self.puanlar(8, 8)
        self.oge = self.yayin_kaydi(copy.deepcopy(self.hat().deger))

    def sonuc(self, ilk: dict, ikinci: dict):
        oge = copy.deepcopy(self.oge)
        k = oge["kalite"]["juri"]["koltuklar"]
        for ad, ek in (("neon", ilk), ("astra", ikinci)):
            k[ad] = {a: d for a, d in {**k[ad], **ek}.items() if d is not None}
        return self.dogrula(cy._yeniden_muhurle(oge))

    def test_astra_opus_sirasi_gecer(self):
        self.assertEqual(self.sonuc({}, {}), "")

    def test_ayni_aile_iki_koltukta_reddedilir(self):
        for ad, ilk, ikinci in (("astra+astra", {}, {"model": ASTRA}), ("opus+opus", {"model": OPUS}, {}),
                                ("opus+sonnet", {"model": OPUS}, {"model": SONNET}),
                                ("neon+neon köprüsüz", {"model": NEON, "ses_dinlenmedi": None}, {"model": NEON})):
            with self.subTest(ad):
                self.assertEqual(self.sonuc(ilk, ikinci), "juri")

    def test_ikinci_koltukta_claude_yalniz_opus_ve_yalniz_astradan_sonra(self):
        for ad, ilk, ikinci in (("astra+sonnet", {}, {"model": SONNET}),
                                ("neon+opus", {"model": NEON, "ses_dinlenmedi": None}, {}),
                                ("işaretsiz astra+opus", {"ses_dinlenmedi": None}, {}),
                                ("astra+köprü işaretli opus", {}, {"kopru": True})):
            with self.subTest(ad):
                self.assertEqual(self.sonuc(ilk, ikinci), "juri")

    def test_bilinen_oteki_ciftler_gecer(self):
        for ad, ilk, ikinci in (("neon+astra", {"model": NEON, "ses_dinlenmedi": None}, {"model": ASTRA, "min_puan": None}),
                                ("opus+astra", {"model": OPUS}, {"model": ASTRA, "min_puan": None}),
                                ("neon+köprü", {"model": NEON, "ses_dinlenmedi": None}, {"model": NEON, "kopru": True}),
                                ("astra+köprü", {}, {"model": NEON, "kopru": True})):
            with self.subTest(ad):
                self.assertEqual(self.sonuc(ilk, ikinci), "")

    def test_ikinci_koltuktaki_claude_kendi_sinirinda_astra_genel_sinirda(self):
        self.assertEqual(self.sonuc({"puan": 7}, {"puan": 6}), "")
        self.assertEqual(self.sonuc({"puan": 6.9}, {"puan": 8}), "juri")
        self.assertEqual(self.sonuc({"puan": 7}, {"puan": 5.9}), "juri")

    def test_astra_tek_basina_gecmez(self):
        bos = {"bos": True, "neden": {"astra": {}, "neon": {}}}
        oge = copy.deepcopy(self.oge)
        oge["kalite"]["juri"]["koltuklar"]["astra"] = bos
        self.assertNotEqual(self.dogrula(cy._yeniden_muhurle(oge)), "")


if __name__ == "__main__":
    unittest.main()
