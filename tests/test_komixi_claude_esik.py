"""`buyuk_model.claude_min_puan`: Claude koltuğunun ayrı geçme puanı (hazırlık; işlenmiş değer null).

Kural tek yerdedir (`klip_juri.koltuk_dogrula`): üretici ve GitHub'da da koşan doğrulayıcı onu çağırır. Her koltuk kendi
sınırını geçmelidir; Claude olmayan koltuk hep genel sınırdadır. Hiçbir test gerçek model CLI'ı çalıştırmaz.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import pathlib
import sys
import types
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_sonuc as bs  # noqa: E402
import gunluk_ozet as go  # noqa: E402
import klip_buyuk_hat as kbh  # noqa: E402
import klip_gozetim as kg  # noqa: E402
import klip_juri as kj  # noqa: E402
import klip_kanit_oku as ko  # noqa: E402
import klip_manifest as km  # noqa: E402
import test_komixi_claude_yedek as cy  # noqa: E402
import test_v4_h as h  # noqa: E402
from panel import settings_tr as st  # noqa: E402

T0, OPUS, SONNET, NEON, ASTRA = h.T0, cy.OPUS, cy.SONNET, cy.NEON, "gpt-6.3-astra"
YOK = object()
BOZUK = (YOK, None, True, False, "5.5", "", [], {}, float("nan"), float("inf"), -1, 10.5, 10 ** 400)


def _ayar(v=YOK, genel=7.0):
    return {"buyuk_model": {"komixi_etkin": True, **({} if v is YOK else {"claude_min_puan": v})},
            "klip": {"juri_min_puan": genel, "otomatik_kuyruk_gun": 3}}


class Kural(unittest.TestCase):
    def test_ayar_taban_5_tavan_genel_sinir(self):
        for v, beklenen in ((5.5, 5.5), (6, 6.0), (5, 5.0), (4.9, 5.0), (0, 5.0), (7, 7.0), (7.5, 7.0), (10, 7.0)):
            with self.subTest(v):
                self.assertEqual(kj.claude_esigi(_ayar(v), 7.0), beklenen)
        self.assertEqual(kj.claude_esigi(_ayar(5.5, genel=4.0), 4.0), 4.0)      # genel sınırın üstüne hiç çıkmaz

    def test_bos_ya_da_bozuk_deger_genel_sinirdir(self):
        for v in BOZUK:
            with self.subTest(repr(v)[:20]):
                self.assertEqual(kj.claude_esigi(_ayar(v), 7.0), 7.0)
        for ayar in (None, {}, {"buyuk_model": None}, {"buyuk_model": []}, []):
            with self.subTest(ayar):
                self.assertEqual(kj.claude_esigi(ayar, 7.0), 7.0)

    def test_koltuk_siniri(self):
        for model, muhur, simdi, beklenen in (
                (OPUS, 5.5, 5.5, 5.5), (SONNET, 5.5, 5.5, 5.5), (f"claude/{OPUS}", 5.5, 5.5, 5.5),
                (OPUS, 5.5, 6.5, 6.5),                      # sonradan yükseltildi: bugünkü geçerli
                (OPUS, 6.5, 5.5, 6.5),                      # sonradan indirildi: incelendiği günkü geçerli
                (OPUS, YOK, 5.5, 7.0),                      # ayar yokken incelenen oy genel sınırda kalır
                (OPUS, 5.5, None, 7.0), (OPUS, 3, 5.5, 5.5), (OPUS, 9, 5.5, 7.0), (OPUS, True, 5.5, 7.0),
                (NEON, 5.5, 5.5, 7.0), (ASTRA, 5.5, 5.5, 7.0), ("claude-opus-5-5", 5.5, 5.5, 7.0),
                ("claude-haiku-5-5", 5.5, 5.5, 7.0), (None, 5.5, 5.5, 7.0)):
            with self.subTest(model=model, muhur=muhur, simdi=simdi):
                oy = {"model": model, **({} if muhur is YOK else {"min_puan": muhur})}
                self.assertEqual(kj.koltuk_esigi(oy, 7.0, _ayar(simdi)), beklenen)


class _Esik(cy._Yedek):
    """Genel sınır 7; `self.deger` işlenmiş ayardaki `claude_min_puan`."""

    def setUp(self):
        super().setUp()
        self.deger, self.genel, self.ayar = 5.5, 7.0, cy.ASTRALI
        self.myol = self.tmp / "klipler.json"

    def ort(self, t=T0):
        return dataclasses.replace(super().ort(t), b_ayar=_ayar(self.deger, self.genel))

    def hat(self, t=T0, **ek):
        ort = self.ort(t)
        return kbh.hat(self.o, kbh._esik(ort), ort, **ek)

    def puan(self, ilk, ikinci=None):
        self.yanit["inceleme"] = {**h.INCELEME, "puan": ilk}
        for ad in ("kopru", "astra"):
            self.yanit[ad] = {**h.IKINCI, "puan": ilk if ikinci is None else ikinci}

    def claude(self, ilk, ikinci=8):
        """İlk koltuk Opus, ikinci koltuk Astra."""
        self.neon_dolu()
        self.astra_sonra()
        self.puan(ilk, ikinci)
        return self.hat()

    def oku(self, oge, deger=YOK):
        return ko._degerlendir(oge, _ayar(self.deger if deger is YOK else deger, self.genel), T0)

    def sinif(self, kayit=None):
        return kbh.uygunluk(self.o, kayit, ort=self.ort()).sinif

    def disk(self):
        return km.oku(self.myol)["ogeler"].get("klip-1")

    def yaz(self, oge):
        km.guncelle("klip-1", lambda e: (copy.deepcopy(oge), None), yol=self.myol)


class BosDeger(_Esik):
    """null = bugünkü davranış: aynı kayıt, aynı karar."""

    def test_bos_deger_kaydi_degistirmez(self):
        kayitlar = []
        for v in (YOK, None):
            self.setUp()
            self.deger = v
            s = self.claude(8, 7)
            self.assertIs(s.durum, bs.Durum.TAMAM)
            self.assertNotIn('"min_puan"', json.dumps(s.deger))
            self.assertEqual(self.oku(self.yayin_kaydi(copy.deepcopy(s.deger))), "")
            kayitlar.append({ad: {a: d for a, d in y.items() if a not in ("teslim", "sure_sn")} for ad, y in s.deger["juri"]["koltuklar"].items()})
        self.assertEqual(*kayitlar)

    def test_bos_degerde_6_9_elenir(self):
        self.deger = None
        s = self.claude(6.9)
        self.assertEqual((s.durum, s.neden, self.modeller), (bs.Durum.KALICI, "komedi_puani_dusuk", [("claude", OPUS)]))
        self.assertNotIn('"min_puan"', json.dumps(s.kanit))

    def test_islenmis_ayarda_sahibin_degerleri_gecerli_turdedir(self):
        """Hangisini seçtiği sahibin işi (null/6, true/false); burada yalnız kodun yok sayacağı bir değer yakalanır."""
        ayar = json.loads((KOK / "sosyal" / "ayarlar.json").read_text(encoding="utf-8"))
        b, genel = ayar["buyuk_model"], kj.esik_oku(ayar["klip"])
        for ad in ("claude_tek_oy", "claude_yedek", "biten_yayin"):
            self.assertIs(type(b[ad]), bool, ad)
        self.assertTrue(type(b["claude_gunluk_tavan"]) is int and b["claude_gunluk_tavan"] >= 0, b["claude_gunluk_tavan"])
        puan = b["claude_min_puan"]
        self.assertTrue(puan is None or type(puan) in (int, float) and kj.CLAUDE_TABAN <= puan <= genel, puan)

    def test_deger_yoksa_ya_da_bossa_genel_sinir_ve_iki_hakem(self):
        for b in ({}, {"claude_min_puan": None}, {"claude_min_puan": None, "claude_tek_oy": False}, {"claude_min_puan": 6}):
            with self.subTest(b):
                self.assertEqual(kj.claude_esigi({"buyuk_model": b}, 7), b.get("claude_min_puan") or 7)
                self.assertIs(kj.tek_oy_acik({"buyuk_model": b}), False)


class ClaudeVeAstra(_Esik):
    def test_ikisi_de_kendi_sinirini_gecince_onay_ve_yayin_kapisi_ayni_sonuc(self):
        s = self.claude(6, 7)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        k = s.deger["juri"]["koltuklar"]
        self.assertEqual((k["neon"]["min_puan"], s.deger["puan"]), (5.5, 6.5))
        self.assertNotIn("min_puan", k["astra"])
        self.assertEqual(s.deger["esikler"]["juri_min_puan"], 7.0)
        self.assertEqual(self.oku(self.yayin_kaydi(s.deger)), "")

    def test_biri_sinirin_altindaysa_ortanca_yetmez(self):
        s = self.claude(9, 6.9)                                    # ortanca 7.95
        self.assertIs(s.durum, bs.Durum.KALICI)
        self.assertIs(s.kanit["kalite"]["juri"]["onay"], False)

    def test_ilk_koltuk_sinirin_altindaysa_ikinciye_sorulmaz(self):
        s = self.claude(5.4, 9)
        self.assertEqual((s.durum, self.modeller), (bs.Durum.KALICI, [("claude", OPUS)]))

    def test_taban_5(self):
        for ilk, beklenen in ((4.9, bs.Durum.KALICI), (5, bs.Durum.TAMAM)):
            with self.subTest(ilk):
                self.setUp()
                self.deger = 2
                self.assertIs(self.claude(ilk, 9).durum, beklenen)


class KarisikJuri(_Esik):
    """Claude olmayan koltuk genel sınırın altındaysa klip hiçbir ayarla geçmez."""

    def test_neon_genel_sinirin_altindaysa_gecmez(self):
        self.puan(6.9, 10)
        self.assertEqual((self.hat().durum, len(self.modeller)), (bs.Durum.KALICI, 1))

    def test_neon_koprusu_genel_sinirda(self):
        for ikinci, beklenen in ((6.9, bs.Durum.KALICI), (7, bs.Durum.TAMAM)):
            with self.subTest(ikinci):
                self.setUp()
                self.ayar = cy.ACIK                                # Astra yok, Neon arada döndü
                self.ilk_cagridan_sonra(self.neon_acil)
                self.assertIs(self.claude(6, ikinci).durum, beklenen)
                self.assertEqual([m for _, m in self.modeller], [OPUS, NEON])

    def test_astra_genel_sinirin_altindaysa_gecmez(self):
        s = self.claude(6, 6.9)
        self.assertEqual([m for _, m in self.modeller], [OPUS, ASTRA])
        self.assertIs(s.durum, bs.Durum.KALICI)

    def test_dogrulayici_claude_olmayan_koltukta_ayri_siniri_tanimaz(self):
        oge = self.yayin_kaydi(self.claude(6, 7).deger)
        self.assertEqual(self.oku(oge), "")
        for ad, model, ek in (("neon", NEON, {}), ("astra", NEON, {"kopru": True}), ("astra", ASTRA, {})):
            with self.subTest(ad=ad, model=model):
                o = copy.deepcopy(oge)
                y = o["kalite"]["juri"]["koltuklar"][ad]
                y.update(model=model, puan=6, min_puan=5.5, **ek)
                y.pop("ses_dinlenmedi", None)
                self.assertEqual(self.oku(cy._yeniden_muhurle(copy.deepcopy(o))), "juri")
                y["puan"] = 7
                self.assertEqual(self.oku(cy._yeniden_muhurle(o)), "")


class AyarDegisince(_Esik):
    def test_yukseltme_yuklenmemis_klibi_model_cagirmadan_dusurur(self):
        kalite = self.claude(6).deger
        oge = self.yayin_kaydi(copy.deepcopy(kalite))
        cagri = len(self.modeller)
        for v, sinif, neden in ((5.5, "ONAY_GEREK", ""), (6, "ONAY_GEREK", ""), (6.5, "REDDEDILDI", "juri"),
                                (None, "REDDEDILDI", "juri"), ("bozuk", "REDDEDILDI", "juri")):
            with self.subTest(v):
                self.deger = v
                self.assertEqual((self.sinif(), self.oku(oge)), (sinif, neden))
        self.assertEqual(len(self.modeller), cagri)

    def test_indirme_elenmis_klibi_diriltmez(self):
        for ilk in (6.5, None):                                     # ayar varken elenen; ayar yokken elenen
            with self.subTest(ilk):
                self.setUp()
                self.deger = ilk
                self.assertIs(self.claude(6).durum, bs.Durum.KALICI)
                cagri = len(self.modeller)
                for v in (6, 5.5, 5):
                    self.deger = v
                    self.assertEqual(self.sinif(), "REDDEDILDI")
                    self.assertIs(self.hat().durum, bs.Durum.KALICI)
                self.assertEqual(len(self.modeller), cagri)

    def _aday(self, manifest=None):
        return kbh.aday(self.o, self.disk(), ort=self.ort(), manifest=manifest)

    def test_yukseltmeyle_dusen_klip_indirilince_dirilmez(self):
        """Ret kalıcı yazılır: onaylı, sırada bekleyen ya da sunucuya konmuş (YouTube'a gitmemiş) klip için aynı."""
        for durum in ("onayli", "yayinda", "onaysiz"):
            with self.subTest(durum):
                self.setUp()
                kalite = self.claude(6).deger
                oge = self.yayin_kaydi(copy.deepcopy(kalite))
                if durum != "yayinda":
                    oge.pop("yayinda")
                if durum == "onaysiz":
                    oge = {"tur": "klip", "otomatik": True}
                self.yaz(oge)
                self._aday()
                self.assertNotIn("otomatik_red", self.disk())
                self.deger = 6.5
                self.assertFalse(self._aday())
                e = self.disk()
                self.assertEqual((e["otomatik_red"]["claude_min_puan"], "onay" in e), (6.5, False))
                with mock.patch.object(kbh, "red_yaz") as yaz:       # her turda yeniden yazılmaz
                    self.assertFalse(self._aday())
                yaz.assert_not_called()
                self.deger = 5.5
                self.assertEqual((self.sinif(self.disk()), self._aday()), ("REDDEDILDI", False))
                if durum != "onaysiz":
                    self.assertEqual(self.oku({**oge, "otomatik_red": e["otomatik_red"]}), "geri_cekildi")

    def test_youtube_baglantili_klibe_dokunulmaz(self):
        oge = {**self.yayin_kaydi(self.claude(6).deger), "youtube": "https://youtu.be/x"}
        self.yaz(oge)
        self.deger = 6.5
        self._aday()
        self.assertEqual(self.disk(), oge)

    def test_ikinci_koltuk_beklerken_dusen_klip_de_dirilmez(self):
        self.neon_dolu()
        self.astra_sonra()
        self.puan(6)
        self.yanit["astra"] = cy.bm.BuyukModelHatasi("HTTP 500")
        self.assertIs(self.hat().durum, bs.Durum.GECICI)
        self.yaz({"tur": "klip", "otomatik": True})
        self.deger = 6.5
        self.assertFalse(self._aday())
        self.deger = 5.5
        self.assertEqual(self.sinif(self.disk()), "REDDEDILDI")

    def test_sahibin_yeniden_degerlendirmesi_yeni_oyla_gecebilir(self):
        self.claude(6)
        self.yaz({"tur": "klip", "otomatik": True})
        self.deger = 6.5
        self._aday()
        self.deger = 5.5
        kbh.yeni_tur("klip-1", "sahip", ort=self.ort())
        self.assertEqual(self.sinif(self.disk()), "DEGERLENDIR")
        self.assertIs(self.claude(6.2, 7).durum, bs.Durum.TAMAM)
        self.assertEqual(self.sinif(self.disk()), "ONAY_GEREK")

    def test_modelin_yazdigi_min_puan_sayilmaz(self):
        for ad, ilk, ikinci in (("ilk", {"puan": 6, "min_puan": 5}, {}), ("kopru", {}, {"puan": 6, "min_puan": 5})):
            with self.subTest(ad):
                self.setUp()
                self.deger, self.ayar = None, cy.ACIK
                self.neon_dolu()
                self.ilk_cagridan_sonra(self.neon_acil)
                self.yanit.update(inceleme={**h.INCELEME, **ilk}, kopru={**h.IKINCI, **ikinci})
                s = self.hat()
                self.assertIs(s.durum, bs.Durum.KALICI)
                self.assertNotIn('"min_puan"', json.dumps(s.kanit))


class TekKural(_Esik):
    """Üretici ile doğrulayıcı aynı oylara hep aynı cevabı verir."""

    def test_butun_puan_ve_ayar_ciftlerinde_ayni_karar(self):
        oge = self.yayin_kaydi(self.claude(8, 8).deger)
        paket = oge["kalite"]["juri"]["paket"]
        modeller = ((OPUS, ASTRA), (OPUS, NEON), (NEON, ASTRA), (NEON, NEON))
        gecen = 0
        for ilk, ikinci in modeller:
            for simdi in (None, 5, 5.5, 6.5, 9, "x"):
                for muhur in (YOK, 5.5, 6.5):
                    for p1, p2 in ((5, 5), (5.5, 5.5), (6.4, 9), (9, 6.4), (6.5, 7), (7, 6.5), (7, 7)):
                        o = copy.deepcopy(oge)
                        for ad, m, p in (("neon", ilk, p1), ("astra", ikinci, p2)):
                            y = o["kalite"]["juri"]["koltuklar"][ad]
                            y.update(model=m, puan=p)
                            y.pop("min_puan", None)
                            if muhur is not YOK:
                                y["min_puan"] = muhur
                            if not kj.claude_modeli(m):
                                y.pop("ses_dinlenmedi", None)
                            if ad == "astra" and m == NEON:
                                y["kopru"] = True
                        k = o["kalite"]["juri"]["koltuklar"]
                        ort = types.SimpleNamespace(b_ayar=_ayar(simdi))
                        kos = types.SimpleNamespace(jp=paket, esikler=o["kalite"]["esikler"], ort=ort, kayit=None)
                        uretici = all(x["kanitli"] and x["onay"] for x in (kbh._oy(kos, k["neon"]), kbh._oy(kos, k["astra"])))
                        oku = ko._degerlendir(cy._yeniden_muhurle(o), _ayar(simdi), T0) == ""
                        self.assertEqual(uretici, oku, (ilk, ikinci, simdi, muhur, p1, p2))
                        gecen += oku
                        for m, p in ((ilk, p1), (ikinci, p2)):
                            if oku and not kj.claude_modeli(m):
                                self.assertGreaterEqual(p, 7)
        self.assertGreater(gecen, 0)

    def test_iki_taraf_da_ortak_kurali_cagirir(self):
        oge = self.yayin_kaydi(self.claude(8, 8).deger)
        with mock.patch.object(kj, "koltuk_dogrula", return_value={"kanitli": False, "onay": False, "neden": "x"}) as m:
            self.assertEqual(self.oku(oge), "juri")
            self.assertIs(self.hat(kuru=True).durum, bs.Durum.KALICI)
        self.assertGreaterEqual(m.call_count, 2)


class Istemler(_Esik):
    def test_ayar_claude_istemlerini_degistirmez(self):
        """Puan ayardan etkilenmesin: isteme ayarın değeri girmez, 7-10 bandı sabittir."""
        gorulen = []
        for v in (None, 5.5, 6.5):
            self.setUp()
            self.deger = v
            istemler = []

            def model(_i=istemler, **kw):
                _i.append((kw["model"], kw["prompt"]))
                return cy._Yedek.model(self, **kw)
            self.model = model
            self.assertIs(self.claude(8, 8).durum, bs.Durum.TAMAM)
            gorulen.append(istemler)
        self.assertEqual([m for m, _ in gorulen[0]], [OPUS, ASTRA])
        self.assertEqual(gorulen[0], gorulen[1])
        self.assertEqual(gorulen[0], gorulen[2])


class Bildirimler(_Esik):
    def _metin(self, ozet):
        return kj.sinir_metni(ozet["sinir"], ozet["claude_sinir"])

    def _ozet(self, *kaliteler):
        return kg.red_ozeti({"ogeler": {str(i): {"kalite": k} for i, k in enumerate(kaliteler)}}, T0 + 60)

    def test_alarm_uygulanan_siniri_soyler(self):
        claude = self.claude(5, 5).kanit["kalite"]
        self.assertEqual(self._metin(self._ozet(claude)), "Claude için 5.5 (her hakem kendi sınırını geçmeli)")
        self.setUp()
        self.puan(6.5)
        neon = self.hat().kanit["kalite"]
        self.assertEqual(self._metin(self._ozet(neon)), "7")
        self.assertEqual(self._metin(self._ozet(neon, claude)), "7, Claude için 5.5 (her hakem kendi sınırını geçmeli)")
        self.setUp()
        self.deger = None
        self.assertEqual(self._metin(self._ozet(self.claude(5, 5).kanit["kalite"])), "7")

    def test_alarm_sonradan_yukseltilen_siniri_soyler(self):
        self.claude(6)
        self.yaz({"tur": "klip", "otomatik": True})
        self.deger = 6.5
        kbh.aday(self.o, self.disk(), ort=self.ort())
        ozet = kg.red_ozeti({"ogeler": {"klip-1": self.disk()}}, T0 + 60)
        self.assertEqual(self._metin(ozet), "Claude için 6.5 (her hakem kendi sınırını geçmeli)")

    def test_sinir_metni(self):
        ek = "Claude için 5.5 (her hakem kendi sınırını geçmeli)"
        for girdi, beklenen in (((7,), "7"), ((7, None), "7"), ((7, 7.0), "7"), ((7.0, 5.5), f"7, {ek}"),
                                ((None, 5.5), ek), ((None,), "None")):
            with self.subTest(girdi):
                self.assertEqual(kj.sinir_metni(*girdi), beklenen)

    def test_gunluk_ozet_gecerli_siniri_soyler(self):
        taban = {"bugun": 3, "tavan": 40, "neon_bitis": "27.12 23:00", "ucretli_kapali": False}
        for kim in ("neon", "claude", "yok"):
            self.assertIn(". Geçme puanı 7, Claude için 5.5 (her hakem kendi sınırını geçmeli)",
                          go._claude_satiri({**taban, "kim": kim, "sinir": kj.sinir_metni(7, 5.5)}))
        s = go._claude_satiri({**taban, "kim": "claude", "sinir": "7", "ucretli_kapali": True})
        self.assertIn("). Geçme puanı 7. Claude ücretli ek kullanım yüzünden kapalı", s)

    def test_panel_aciklamasi(self):
        grup, metin = st.ACIKLAMA["buyuk_model.claude_min_puan"]
        self.assertEqual(grup, "Yapay zekâ kullanımı")
        for parca in (f'"{st.deger_metni(None)}" yazıyorsa genel', "En az 5", "en çok genel"):
            self.assertIn(parca, metin)
        self.assertIn("buyuk_model.claude_min_puan", st.BASLIK)
        genel = st.ACIKLAMA["klip.juri_min_puan"][1]                  # tek oy ayarı açıkken iki aile sözü tutulmuyordu
        self.assertNotIn("aile", genel)
        self.assertIn("Her hakem kendi", genel)
        self.assertIn("\"%s\"" % st.BASLIK["buyuk_model.claude_tek_oy"], genel)
        self.assertFalse([a for a, (_, m) in st.ACIKLAMA.items() if "Neon" in m + st.BASLIK.get(a, "")])


if __name__ == "__main__":
    unittest.main()
