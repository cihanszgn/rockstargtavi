"""Klip puanlama zinciri (Cio, 2026-12-27: "Claude ile neon arasına codexi de ekle astra olsun"):

Neon varsa Neon + Astra. Neon yoksa Astra (genel sınır) + Opus (`claude_min_puan`). İkisi de yoksa Opus, tek oy
kuralıyla. Bir hakem iki koltuğa birden oturmaz, aynı klip sürümü için kimseye iki kez sorulmaz.

Hiçbir test gerçek model CLI'ı ya da ffmpeg çalıştırmaz (`test_v4_h._Hat` sahteleri).
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import json
import pathlib
import sys
import unittest
from unittest import mock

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
        self.astra_oyu_bekliyor(bm._KotaHatasi("limit", cli_metni="usage limit reached", bitis=T0 + 2 * SAAT, modeller=(OPUS, SONNET)))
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
        self.astra_oyu_bekliyor(bm._KotaHatasi("limit", cli_metni="usage limit reached", bitis=T0 + 20 * SAAT, modeller=(OPUS, SONNET)))
        self.yanit["kopru"] = {**h.IKINCI, "puan": 7}            # köprü genel notla (7) geçer, Claude'unkiyle değil
        ilk, ikinci = self.koltuklar(self.hat(T0 + 12 * SAAT + 60))
        self.assertEqual((ilk["model"], ikinci["model"], ikinci["kopru"]), (ASTRA, NEON, True))
        self.assertEqual(self.modeller.count(C_ASTRA), 1)

    def test_astranin_gonderim_tavani_claudeun_koltugunu_kapatmaz(self):
        self.neon_dolu()
        self.puanlar(7, 6)
        with mock.patch.dict(bs.GONDERIM_TAVANI, astra=1):      # Astra'nın oyu bu klipteki son gönderimidir
            self.assertEqual([k["model"] for k in self.koltuklar(self.hat())], [ASTRA, OPUS])
        self.assertEqual(self.modeller, [C_ASTRA, C_OPUS])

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

SEMA = {"type": "object", "properties": {"puan": {"type": "number"}}, "required": ["puan"], "additionalProperties": False}
CLAUDE_DOLU = bm._KotaHatasi("limit", cli_metni="usage limit reached", bitis=T0 + 200 * SAAT, modeller=(OPUS, SONNET))
BOZUK_CEVAP = '{"puan": "bilmiyorum, please log in again"}'
GECICI_ARIZA = ("HTTP 500 server error", "codex CLI zaman aşımı (240 sn, 1 deneme)")
KALICI_ARIZA = (("codex exec failed: 401 Unauthorized: Please log in again", "giris"),
                ("Your access token could not be refreshed. Please log out and sign in again.", "giris"),
                ("Not logged in. Run `codex login`.", "giris"),
                ("The model `gpt-6.3-astra` does not exist or you do not have access to it.", "model"),
                ("The 'gpt-6.3-astra' model is not supported when using Codex with a ChatGPT account.", "model"),
                ("The 'gpt-6.3-astra' model requires a newer version of Codex.", "model"))


class AstraArizali(_Zincir):
    """Astra'nın kota olmayan arızası: ilk koltuğu Claude alır, Astra ikinci koltukta beklenir, klip Astra yüzünden
    TIKANDI olmaz, tek oy açılmaz (kural: sistem kendiliğinden geçer)."""

    def setUp(self):
        super().setUp()
        self.astra_hatasi, asil = None, self.model

        def model(**kw):
            if kw["saglayici"] == "codex" and self.astra_hatasi is not None:
                self.modeller.append((kw["saglayici"], kw["model"]))
                if isinstance(self.astra_hatasi, str):
                    return self.astra_hatasi, {}
                raise self.astra_hatasi
            return asil(**kw)
        self.model = model

    def neon_dolu(self, simdi=T0):
        for s, metin in (("gemini", "HTTP 402: Your prepayment credits are depleted"), ("antigravity", "HTTP 429 quota exhausted")):
            bm._gercek_kota_kaydet_epoch(s, NEON, metin, veri_dizin=self.vd, simdi=simdi, pano_yaz=False,
                                         bitis=T0 + 400 * SAAT)

    def arizali(self, metin, ilk=8, ikinci=8):
        self.neon_dolu()
        self.puanlar(ilk, ikinci)
        self.astra_hatasi = metin if metin == BOZUK_CEVAP else bm.BuyukModelHatasi(metin)

    def sayilar(self):
        return {a.split("|")[2]: k["sayi"] for a, k in bs.oku(self.vd)["kayitlar"].items() if k["sayi"]}

    def turlar(self, bas, adet=9):
        """Üç saatlik turlar; klip hiçbirinde bitmiş, elenmiş ya da takılmış olmamalı."""
        for n in range(adet):
            t = bas + n * 3 * SAAT
            self.bekler(self.hat(t), t=t)
            self.assertNotEqual(self.sinif(t=t), "TIKANDI", f"tur {n}")
        return t

    def baska_klip(self, ad):
        self.o = {**self.o, "id": ad, "mp4": self.dosya(f"{ad}.mp4", ad.encode() * 300)}
        self.modeller.clear()

    def test_gecici_ariza_ikinci_kez_olunca_ayni_cagrida_claude_ilk_koltuga_oturur(self):
        for metin in GECICI_ARIZA:
            with self.subTest(metin):
                self.setUp()
                self.arizali(metin)
                self.bekler(self.hat())
                self.assertEqual((self.modeller, self.sayilar()), ([C_ASTRA], {}))     # arıza klibin denemesi değildir
                self.bekler(self.hat(T0 + 901), t=T0 + 901)
                self.assertEqual(self.modeller, [C_ASTRA, C_ASTRA, C_OPUS])
                depo = kbh._depo_oku(self.ort(), "klip-1")
                self.assertEqual(depo["inceleme"]["sonuc"]["model"], OPUS)
                self.assertNotIn("juri_astra", depo)
                self.assertEqual(self.sayilar(), {})             # ikinci koltuk sorulmadı: sayılmış deneme yok

    def test_kendiliginden_duzelmeyen_ariza_ilk_seferde_claudea_gecer_ve_sayilmaz(self):
        for metin, tur in KALICI_ARIZA:
            with self.subTest(metin):
                self.setUp()
                self.arizali(metin)
                self.bekler(self.hat())
                self.assertEqual((self.modeller, self.sayilar()), ([C_ASTRA, C_OPUS], {}))
                self.assertEqual(bm.astra_arizasi(self.vd)["tur"], tur)
                self.assertEqual(bm.butce_ozeti(veri_dizin=self.vd, simdi=T0)["toplam"].get("astra", 0), 0)

    def test_klip_astra_yuzunden_hic_takilmaz_astra_duzelince_surer(self):
        for metin in (*GECICI_ARIZA, KALICI_ARIZA[0][0], BOZUK_CEVAP):
            with self.subTest(metin):
                self.setUp()
                self.arizali(metin)
                son = self.turlar(T0)
                self.assertEqual(self.modeller.count(C_OPUS), 1)
                self.assertLessEqual(self.modeller.count(C_ASTRA), 10)
                self.astra_hatasi = None
                ilk, ikinci = self.koltuklar(self.hat(son + 6 * SAAT))
                self.assertEqual((ilk["model"], ikinci["model"], self.modeller[-1]), (OPUS, ASTRA, C_ASTRA))
                self.assertIsNone(bm.astra_arizasi(self.vd))    # cevap verince arıza kaydı kalkar

    def test_neon_donerse_ikinci_koltugu_neon_doldurur(self):
        self.arizali(KALICI_ARIZA[0][0])
        self.bekler(self.hat())
        self.neon_acil()
        ilk, ikinci = self.koltuklar(self.hat(T0 + 3 * SAAT))
        self.assertEqual((ilk["model"], ikinci["model"], ikinci["kopru"]), (OPUS, NEON, True))

    def test_ariza_tek_oyu_acmaz(self):
        """Tek oy açık, Neon'un dönüşü günler sonra, Claude geçme puanını verdi: arıza hak dolması sayılmaz."""
        for metin in (GECICI_ARIZA[0], KALICI_ARIZA[0][0], KALICI_ARIZA[3][0]):
            with self.subTest(metin):
                self.setUp()
                self.arizali(metin, ilk=9)
                for t in (T0, T0 + 901, T0 + 1000, T0 + 3 * SAAT):
                    self.bekler(self.hat(t), t=t)
                self.assertIsNone(kbh._depo_oku(self.ort(), "klip-1").get("tek_oy"))

    def test_sonraki_klipler_arizali_astraya_sormaz_sure_dolunca_yine_sorulur(self):
        self.arizali(KALICI_ARIZA[0][0])
        self.bekler(self.hat())
        for n in (2, 3):
            self.baska_klip(f"klip-{n}")
            self.bekler(self.hat(T0 + 60 * n), t=T0 + 60 * n)
            self.assertEqual((self.modeller, self.sayilar()), ([C_OPUS], {}))
        self.baska_klip("klip-4")
        self.astra_hatasi = None
        self.assertEqual([k["model"] for k in self.koltuklar(self.hat(T0 + 3 * SAAT))], [ASTRA, OPUS])

    def test_gecici_ariza_da_sonraki_klibi_astraya_sordurmaz(self):
        self.arizali(GECICI_ARIZA[0])
        self.hat()
        self.hat(T0 + 901)
        self.baska_klip("klip-2")
        self.bekler(self.hat(T0 + 960), t=T0 + 960)
        self.assertEqual((self.modeller, self.sayilar()), ([C_OPUS], {}))

    def test_bozuk_cevap_yalniz_kendi_klibini_etkiler(self):
        """Astra'nın bir klibe verdiği bozuk cevap öteki kliplerin hakemini kapatmaz."""
        self.arizali(BOZUK_CEVAP)
        self.hat()
        self.bekler(self.hat(T0 + 901), t=T0 + 901)
        self.assertEqual(self.modeller, [C_ASTRA, C_ASTRA, C_OPUS])            # bu klip Astra'yı 4 saat bekler
        self.assertIsNone(bm.astra_arizasi(self.vd))
        self.astra_hatasi = None
        self.baska_klip("klip-2")
        self.koltuklar(self.hat(T0 + 960))
        self.assertEqual(self.modeller, [C_ASTRA, C_OPUS])

    def test_hep_hata_verdiren_klip_her_tur_astrayi_kapatmaz(self):
        """Arıza klibin kendisindeyse sıradaki turda önce ötekiler sorar; o klip bir tur bekler."""
        self.arizali(GECICI_ARIZA[1])
        self.hat()
        self.hat(T0 + 901)
        for saat, sorulan in ((3, []), (6, [C_ASTRA]), (9, []), (12, [C_ASTRA])):
            with self.subTest(saat=saat):
                t = T0 + saat * SAAT + 901
                self.modeller.clear()
                self.bekler(self.hat(t), t=t)
                self.assertEqual(self.modeller, sorulan)
                if not sorulan:                                  # bu klip beklerken Astra ötekilere açık
                    self.assertTrue(bm.astra_devralabilir("komixi_klip_incele", ayar=self.ayar, veri_dizin=self.vd, simdi=t))

    def test_ikinci_koltukta_da_takilmaz(self):
        """İlk oyu Neon verdi, sonra Neon'un hakkı bitti; Astra arızalı."""
        for metin in (GECICI_ARIZA[0], KALICI_ARIZA[0][0]):
            with self.subTest(metin):
                self.setUp()
                self.puanlar(8, 8)
                self.ilk_cagridan_sonra(self.neon_dolu)
                self.astra_hatasi = bm.BuyukModelHatasi(metin)
                self.bekler(self.hat())
                self.assertEqual((self.modeller, self.sayilar()), ([C_NEON, C_ASTRA], {}))
                son = self.turlar(T0 + 3 * SAAT)
                self.assertNotIn(C_OPUS, self.modeller)
                self.astra_hatasi = None
                self.assertEqual([k["model"] for k in self.koltuklar(self.hat(son + 6 * SAAT))], [NEON, ASTRA])

    def test_claude_da_yoksa_klip_bekler_sayilmaz(self):
        self.arizali(KALICI_ARIZA[0][0])
        self.claude_hatasi = bm._KotaHatasi("limit", cli_metni="usage limit reached", bitis=T0 + 200 * SAAT, modeller=(OPUS, SONNET))
        self.turlar(T0)
        self.assertEqual((self.modeller.count(C_OPUS), self.sayilar()), (1, {}))   # klibi Claude'a Astra'nın arızası getirdi

    def test_claude_yedek_kapaliyken_eski_kural(self):
        self.ayar = {**cy.ASTRALI, "claude_yedek": False}
        self.puanlar(8, 8)
        self.ilk_cagridan_sonra(self.neon_dolu)
        self.astra_hatasi = bm.BuyukModelHatasi(KALICI_ARIZA[0][0])
        self.bekler(self.hat())
        self.assertEqual(self.sayilar(), {"juri_astra": 1})
        self.assertIsNone(bm.astra_arizasi(self.vd))


class AstraPayi(AstraArizali):
    """Astra'nın günlük payını kendi arızaları bitirdiyse bu kota değildir: tek oy açılmaz (2026-12-27 heyeti)."""

    def setUp(self):
        super().setUp()
        self.ayar = {**cy.ASTRALI, "astra_gunluk_tavan": 4}         # Komixi'nin payı: 2 çağrı

    def astra_satiri(self, t):
        with self.assertRaises(bm.BuyukModelEngelli) as h_:
            bm.cagir("komixi_juri_ikinci", "x", sema=SEMA, tercih="astra", yedek_izin=False,
                     ayar=self.ayar, veri_dizin=self.vd, simdi=t, onbellek=False, calistirici=self.model)
        return h_.exception.saglayicilar[f"codex/{ASTRA}"]["durum"]

    def tek_oy_yok(self, t):
        self.bekler(self.hat(t), t=t)
        self.assertIsNone(kbh._depo_oku(self.ort(t), self.o["id"]).get("tek_oy"))

    def test_payi_arizayla_biten_astra_tek_oyu_acmaz(self):
        for metin in (BOZUK_CEVAP, *GECICI_ARIZA):
            with self.subTest(metin):
                self.setUp()
                self.arizali(metin, ilk=9, ikinci=9)
                self.tek_oy_yok(T0)
                self.tek_oy_yok(T0 + 901)
                self.assertEqual(bm.butce_ozeti(veri_dizin=self.vd, simdi=T0 + 901)["toplam"]["astra"], 2)
                for n, t in ((2, T0 + 3 * SAAT), (3, T0 + 6 * SAAT)):
                    self.baska_klip(f"klip-{n}")
                    self.tek_oy_yok(t)
                    self.assertNotIn(C_ASTRA, self.modeller)
                self.assertEqual(self.astra_satiri(T0 + 6 * SAAT), "butce_ariza")

    def test_taramanin_arizasi_da_payi_arizali_yapar(self):
        """Madde 2'den beri Astra tarama adımlarına da bakıyor; oradaki yeniden deneme de aynı paydan harcar."""
        iyi = json.dumps({"puan": 5})
        for ad, yanitlar in (("zaman aşımı", None), ("ilk cevap bozuk, ikincisi iyi", ["bozuk", iyi])):
            with self.subTest(ad):
                self.setUp()
                self.ayar = {**cy.ASTRALI, "astra_gunluk_tavan": 7}  # pay 4, taramanınki 2
                self.neon_dolu()

                def tarama(**kw):
                    if kw["saglayici"] == "claude":
                        return iyi, {}
                    if yanitlar is None:
                        raise bm.BuyukModelHatasi(GECICI_ARIZA[1])
                    return yanitlar.pop(0), {}
                for _ in range(2):
                    bm.cagir("komixi_sohbet_tara", "x", sema=SEMA, ayar=self.ayar, veri_dizin=self.vd, simdi=T0, onbellek=False,
                             retry_bekle_sn=0, calistirici=tarama)
                self.assertEqual(bm.butce_ozeti(veri_dizin=self.vd, simdi=T0)["toplam"]["astra"], 2)
                self.ayar = {**self.ayar, "astra_gunluk_tavan": 4}   # pay bitti
                self.puanlar(9, 9)
                self.tek_oy_yok(T0 + 60)

    def test_isle_biten_pay_tek_oyu_yine_acar(self):
        """Arızasız dolan pay gerçek haktır; dünkü arıza da bugünü kapatmaz."""
        for dun in (False, True):
            with self.subTest(dun=dun):
                self.setUp()
                self.neon_dolu()
                t = T0
                if dun:
                    self.arizali(BOZUK_CEVAP)
                    self.hat()
                    self.assertEqual(self.modeller, [C_ASTRA])
                    self.astra_hatasi, t = None, T0 + 24 * SAAT
                self.puanlar(8, 8)
                for n in (1, 2):
                    self.baska_klip(f"is-{n}")
                    self.koltuklar(self.hat(t + n))
                self.puanlar(9, 9)
                self.baska_klip("is-3")
                k = self.koltuklar(self.hat(t + 60))
                self.assertEqual((k[0]["model"], k[1]["bos"]), (OPUS, True))
                self.assertEqual(k[1]["neden"]["astra"][f"codex/{ASTRA}"]["durum"], "butce_doldu")

    def test_okunamayan_ariza_gunu_tek_oyu_kapali_tutar(self):
        (self.vd / "astra-ariza-gun.json").write_text("{", encoding="utf-8")
        self.ayar = cy.ACIK                                          # Astra'nın hakkı 0
        self.neon_dolu()
        self.puanlar(9, 9)
        self.tek_oy_yok(T0)

    def test_dogrulayici_arizayla_biten_payi_kabul_etmez(self):
        self.ayar = cy.ACIK
        self.neon_dolu()
        self.puanlar(9, 9)
        oge = self.oto_kayit(self.hat().deger)
        satir = oge["kalite"]["juri"]["koltuklar"]["astra"]["neden"]["astra"][f"codex/{ASTRA}"]
        self.assertEqual((satir["durum"], self.dogrula(oge)), ("butce_doldu", ""))
        satir["durum"] = "butce_ariza"
        self.assertNotEqual(self.dogrula(cy._yeniden_muhurle(oge)), "")

    def test_bozuk_cevap_alan_klip_dort_saat_yeniden_sormaz(self):
        """Claude da yokken yarım saatlik turlar: 6 klip Astra'nın 39 çağrısını 3 saatte bitiriyordu."""
        self.ayar = cy.ASTRALI
        self.arizali(BOZUK_CEVAP)
        self.claude_hatasi = CLAUDE_DOLU
        for tur in range(8):
            for n in range(6):
                self.o = {**self.o, "id": f"klip-{n}", "mp4": self.dosya(f"klip-{n}.mp4", b"%d" % n * 300)}
                t = T0 + tur * 1800 + n
                self.bekler(self.hat(t), t=t)
        self.assertEqual(self.modeller.count(C_ASTRA), 12)           # klip başına iki: ilki ve 15 dakika sonraki
        self.astra_hatasi = self.claude_hatasi = None
        t = T0 + 5 * SAAT
        self.assertEqual(self.sinif(t=t), "DEGERLENDIR")
        self.modeller.clear()
        self.hat(t)
        self.assertEqual(self.modeller[0], C_ASTRA)

    def test_bekleme_yalniz_o_dosyanindir_ve_dort_saati_asmaz(self):
        self.ayar = cy.ASTRALI
        self.arizali(BOZUK_CEVAP)
        self.hat()
        self.hat(T0 + 901)
        self.astra_hatasi, t = None, T0 + 960
        eski = self.o
        self.modeller.clear()
        self.o = {**eski, "mp4": self.dosya("yeniden.mp4", b"yeni" * 90)}   # aynı klip yeniden üretildi
        self.koltuklar(self.hat(t))
        self.assertEqual(self.modeller, [C_ASTRA, C_OPUS])
        depo = {"astra_ariza": {"medya_sha256": "a", "bekle_epoch": t + 4 * SAAT}}
        self.assertEqual([kbh._astra_bekle(depo, *k) for k in (("a", t), ("b", t), ("a", t - 1), ("a", t + 4 * SAAT))],
                         [t + 4 * SAAT, None, None, None])       # ileri kaymış bir saatin yazdığı bekleme de geçersizdir

    def test_eski_sayac_ucteyken_astra_arizasi_klibi_bitirmez(self):
        sha = hashlib.sha256(pathlib.Path(self.mp4).read_bytes()).hexdigest()
        for metin in (BOZUK_CEVAP, *GECICI_ARIZA, KALICI_ARIZA[0][0]):
            for claude in (None, CLAUDE_DOLU):
                with self.subTest(metin, claude=claude):
                    self.setUp()
                    self.ayar = cy.ASTRALI
                    kimlik = bs.Kimlik("klip-1", sha, "inceleme", kbh.KURAL_AD)
                    for n in range(3):                               # eski kod: her arıza sayılı bir deneme ve gönderim
                        an = T0 - 40 * SAAT + n * 10 * SAAT
                        izin = bs.deneme_al(kimlik, veri_dizin=self.vd, simdi=an)
                        self.assertTrue(bs.gonderim_al(kimlik, izin.talep_id, "astra", veri_dizin=self.vd, simdi=an))
                        bs.deneme_bitir(kimlik, izin.talep_id, bs.Sonuc.gecici("hata:BuyukModelHatasi"), veri_dizin=self.vd, simdi=an)
                    self.arizali(metin)
                    self.claude_hatasi = claude
                    self.bekler(self.hat(T0))
                    son = self.turlar(T0 + 901)
                    self.assertEqual(self.sayilar().get("inceleme", 0), 3 if claude else 0)
                    self.astra_hatasi = self.claude_hatasi = None
                    self.koltuklar(self.hat(son + 200 * SAAT))


for _ad in [n for n in dir(AstraArizali) if n.startswith("test_")]:
    setattr(AstraPayi, _ad, None)


class KarisikSurum(_Zincir):
    """Bir tur sürerken kod değişirse yeni hat eski `buyuk_model` ile çalışabilir: klip bekler, deneme sayılmaz."""

    def test_karisik_surumde_deneme_sayilmaz(self):
        self.puanlar(8, 8)
        with mock.patch.object(kbh, "SURUM_UYUMLU", False):
            s = self.hat()
        self.bekler(s)
        self.assertEqual((s.neden, self.modeller, [k for k in bs.oku(self.vd)["kayitlar"].values() if k["sayi"]]), ("surum_karisik", [], []))
        self.koltuklar(self.hat(T0 + 1))

    def test_uyum_cagrinin_imzasindan_okunur(self):
        self.assertIs(kbh.SURUM_UYUMLU, True)
        self.assertFalse(kbh._surum_uyumlu(lambda rol, prompt, *, tek_gonderim=False, gonderim=None: None))
        self.assertFalse(kbh._surum_uyumlu(lambda rol, prompt, *, astra_ariza=False: None))


ASTRA_SOZLERI = (
    ("giris", ("Your session has expired. Run codex to authenticate.", "Your access token has expired",
               "Failed to refresh token: 400 Bad Request: refresh_token_reused", "Codex account has no refresh token; sign in again",
               "unexpected status 401 Unauthorized: Missing bearer or basic authentication in header")),
    ("model", ("invalid model: gpt-6.3-astra", "Unknown model `gpt-6.3-astra`", '{"code": "model_not_found"}',
               "model not found: gpt-6.3-astra", "The requested model 'gpt-6.3-astra' does not exist.")),
    ("hata", ("invalid model output: stream disconnected before completion",
              "The model stream for this response was not found, please retry",
              "The model could not process this image: format not supported",
              "Model metadata for `gpt-6.3-astra` not found. Defaulting to fallback metadata; stream disconnected",
              "Failed to refresh token: error sending request for url", "Failed to refresh token: 503 Service Unavailable",
              "Selected model is at capacity. Please try a different model.")))


class ArizaMetni(unittest.TestCase):
    """Yanlış okunan metin Astra'yı bütün kliplere kapatır ya da süresi dolan girişi gizler."""

    def test_sozler(self):
        for tur, metinler in (*ASTRA_SOZLERI, *((t, (m,)) for m, t in KALICI_ARIZA), *(("hata", (m,)) for m in GECICI_ARIZA)):
            for metin in metinler:
                with self.subTest(metin):
                    e = bm.BuyukModelHatasi("Astra hatası")
                    e.__cause__ = bm.BuyukModelCliHatasi("codex hatası", cli_metni=metin)
                    self.assertEqual(bm._astra_ariza_turu(e), tur)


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
