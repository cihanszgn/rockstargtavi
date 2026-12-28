"""Komixi hattında Claude yedeği (Cio, 2026-12-27): koltuklar, yayın doğrulayıcısı, dürüst kayıt, park edilmiş klipler,
biten Kick yayını.

Hiçbir test gerçek model CLI'ı ya da ffmpeg çalıştırmaz (`test_v4_h._Hat` sahteleri).
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import pathlib
import sys
import tempfile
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
import klip_konusma as kk  # noqa: E402
import klip_oyun  # noqa: E402
from klip_otomatik import en_yeni_once  # noqa: E402  (conftest her testte ağsız sürümünü koyar; aslı burada denenir)
import test_v4_duz as duz  # noqa: E402
import test_v4_f as f  # noqa: E402
import test_v4_h as h  # noqa: E402
import test_yayin_klip as yt_  # noqa: E402
import v4_fikstur as fx  # noqa: E402
import yayin_klip as yk  # noqa: E402

T0, B_AYAR = h.T0, h.B_AYAR
OPUS, SONNET, NEON = "claude-opus-5-6", "claude-sonnet-5-6", "gemini-4-neon"
ACIK = {**f.AYAR, "astra_gunluk_tavan": 0, "claude_yedek": True, "claude_gunluk_tavan": 40}
ASTRALI = {**ACIK, "astra_gunluk_tavan": 60}             # ACIK: Astra'nın hakkı yok
KAPALI = {**ACIK, "claude_yedek": False}
ASTRA = "gpt-6.3-astra"


class _Yedek(h._Hat):
    def setUp(self):
        super().setUp()
        self.ayar, self.modeller = ACIK, []
        y = mock.patch.dict(os.environ, {"BUYUK_MODEL_CLAUDE_BIN": sys.executable,    # var olan bir dosya; çalıştırılmaz
                                         "BUYUK_MODEL_CODEX_BIN": sys.executable})
        y.start()
        self.addCleanup(y.stop)

    def model(self, **kw):
        self.modeller.append((kw["saglayici"], kw["model"]))
        y = getattr(self, "claude_hatasi", None)
        if kw["saglayici"] == "claude" and y is not None:
            raise y
        return super().model(**kw)

    def neon_dolu(self, simdi=T0):
        for s, metin in (("gemini", "HTTP 402: Your prepayment credits are depleted"), ("antigravity", "HTTP 429 quota exhausted")):
            bm._gercek_kota_kaydet_epoch(s, bm.NEON_MODEL, metin, veri_dizin=self.vd, simdi=simdi, pano_yaz=False,
                                         bitis=T0 + 6 * 3600)

    def astra_sonra(self):
        """Astra ilk koltuk sorulurken dolu, ilk oy gelince boş: ilk koltuğu Claude, ikinciyi Astra doldurur."""
        self.soguma("codex", T0 + 8 * 3600)

        def bosalt():
            yol = self.vd / "kota-soguma.json"
            kayitlar = json.loads(yol.read_text("utf-8")) if yol.exists() else {}
            yol.write_text(json.dumps({a: k for a, k in kayitlar.items() if not a.startswith("codex")}), "utf-8")
        self.ilk_cagridan_sonra(bosalt)

    def claude_karari(self):
        """İlk koltuk Claude (Neon ve Astra dolu), ikinci koltuk hakkı açılan Astra."""
        self.ayar = ASTRALI
        self.neon_dolu()
        self.astra_sonra()
        return self.olumlu()

    def soguma(self, saglayici, bitis, simdi=T0):
        model = bm.ASTRA_MODEL if saglayici == "codex" else bm.NEON_MODEL
        bm._gercek_kota_kaydet_epoch(saglayici, model, "HTTP 429 usage limit reached", veri_dizin=self.vd, simdi=simdi,
                                     pano_yaz=False, bitis=bitis)

    def neon_acil(self):
        (self.vd / "kota-soguma.json").unlink(missing_ok=True)

    def ilk_cagridan_sonra(self, fn):
        asil = self.model

        def model(**kw):
            s = asil(**kw)
            fn()
            return s
        self.model = model

    def sinif(self, t, kayit=None):
        return kbh.uygunluk(self.o, kayit or {}, ort=self.ort(t)).sinif


def _yeniden_muhurle(oge):
    """Koltuk değiştirilmiş kaydı baştan mühürler: ret, mühürden değil koltuk kuralından gelsin."""
    k = oge["kalite"]
    for a in k["asamalar"]:
        if a["asama"].startswith("juri_"):
            a["sonuc_ozeti"] = ko._ozet(k["juri"]["koltuklar"][a["asama"][5:]])
    k["karar_imza"] = ko.karar_imza(k["asamalar"], k["esikler"], {"kalite": k["kural"], "juri": k["juri"]["kural"]})
    return fx.onay_muhurle(oge)


class Koltuklar(_Yedek):
    def test_neon_dolu_ilk_koltugu_claude_ikinciyi_astra_doldurur_ve_kayit_yayin_kapisindan_gecer(self):
        kalite = self.claude_karari()
        self.assertEqual(self.modeller, [("claude", OPUS), ("codex", ASTRA)])
        k = kalite["juri"]["koltuklar"]
        self.assertEqual((k["neon"]["model"], k["astra"]["model"], k["neon"]["ses_dinlenmedi"]), (OPUS, ASTRA, True))
        self.assertNotIn("ses_dinlenmedi", k["astra"])
        self.assertEqual(ko._degerlendir(self.yayin_kaydi(kalite), B_AYAR, T0), "")

    def test_astra_yoksa_ikinci_koltuk_neon_koprusu(self):
        self.neon_dolu()
        self.ilk_cagridan_sonra(self.neon_acil)
        kalite = self.olumlu()
        self.assertEqual(self.modeller, [("claude", OPUS), ("gemini", NEON)])
        k = kalite["juri"]["koltuklar"]
        self.assertEqual((k["astra"]["model"], k["astra"]["kopru"]), (NEON, True))
        self.assertEqual(ko._degerlendir(self.yayin_kaydi(kalite), B_AYAR, T0), "")

    def test_neon_aciksa_claude_hic_kullanilmaz_ve_isaret_yazilmaz(self):
        k = self.olumlu()["juri"]["koltuklar"]
        self.assertEqual([m for _, m in self.modeller], [NEON, NEON])
        self.assertNotIn("ses_dinlenmedi", {**k["neon"], **k["astra"]})

    def test_neon_arada_biterse_claude_ikinci_koltuga_oturmaz(self):
        self.ilk_cagridan_sonra(self.neon_dolu)                # ilk inceleme Neon'un son hakkıydı
        self.assertIs(self.hat().durum, bs.Durum.GECICI)
        self.assertEqual(self.modeller, [("gemini", NEON)])
        self.assertEqual(self.sinif(T0 + 60), "BEKLIYOR_KOTA")

    def test_dusuk_claude_puani_ret_olur_kapi_gevsemez(self):
        self.yanit["inceleme"] = {**h.INCELEME, "puan": 1}
        self.neon_dolu()
        self.assertIs(self.hat().durum, bs.Durum.KALICI)

    def test_dusuk_ikinci_oy_ret_olur(self):
        self.yanit["astra"] = {**h.IKINCI, "onay": False, "puan": 1}
        self.ayar = ASTRALI
        self.neon_dolu()
        self.assertIs(self.hat().durum, bs.Durum.KALICI)

    def test_uydurma_alinti_claudeda_da_ret(self):
        self.yanit["inceleme"] = {**h.INCELEME, "alinti": "dökümde hiç geçmeyen bambaşka bir cümle"}
        self.neon_dolu()
        self.assertIs(self.hat().durum, bs.Durum.KALICI)


class IkinciKoltukBekler(_Yedek):
    """Cio'ya sorulacak ölçüm (2026-12-27): Sonnet iyi klibi kötüden ayırmıyor. İkinci koltuk Astra, sonra Neon; ikisi
    de yoksa klip elenmez, kota beklemesinde durur ve hangisi önce dönerse onunla sürer."""

    def _bekle(self, **donus):
        self.ayar = ASTRALI
        self.neon_dolu()
        for s, sn in donus.items():
            for saglayici in (("codex",) if s == "astra" else ("gemini", "antigravity")):
                self.soguma(saglayici, T0 + sn)
        s = self.hat()
        self.assertEqual((s.durum, s.neden, self.modeller), (bs.Durum.GECICI, "saglayici_engelli", [("claude", OPUS)]))
        self.assertNotIn("juri_astra", kbh._depo_oku(self.ort(), "klip-1"))
        return s

    def _donus(self, t, *beklenen):
        self.assertEqual(self.sinif(T0 + t - 120), "BEKLIYOR_KOTA")
        self.assertIs(self.hat(T0 + t - 120).durum, bs.Durum.GECICI)
        self.assertEqual(self.sinif(T0 + t + 120), "DEGERLENDIR")
        s = self.hat(T0 + t + 120)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual(self.modeller, [("claude", OPUS), *beklenen])       # Claude yeniden sorulmaz
        return s.deger["juri"]["koltuklar"]["astra"]

    def test_once_astra_donerse_astra_ile_surer(self):
        s = self._bekle(astra=2 * 3600)                                      # Neon T0 + 6 saatte
        self.assertAlmostEqual(s.bekle_epoch, T0 + 2 * 3600, delta=61)
        self._donus(2 * 3600, ("codex", ASTRA))

    def test_once_neon_donerse_neon_koprusuyle_surer(self):
        s = self._bekle(astra=20 * 3600)
        self.assertAlmostEqual(s.bekle_epoch, T0 + 6 * 3600, delta=61)
        self.assertIs(self._donus(6 * 3600, ("gemini", NEON))["kopru"], True)

    def test_astranin_gunluk_hakki_gece_yarisi_acilir(self):
        self.ayar = ACIK
        for s in ("gemini", "antigravity"):
            self.soguma(s, T0 + 40 * 3600)
        s = self.hat()
        self.assertEqual(s.durum, bs.Durum.GECICI)
        self.assertEqual(s.bekle_epoch, bm._tarih_epoch(bm._ist_yarin_gece_yarisi_str(T0)))

    def test_tazelik_siniri_gecince_klip_suresi_dolar(self):
        self._bekle(astra=5 * 3600)
        kayit = {"tur": "klip", "otomatik": True, "buyuk": {"oto_son_epoch": T0 + 3600}}
        self.assertEqual(self.sinif(T0 + 60, kayit), "BEKLIYOR_KOTA")
        self.assertEqual(self.sinif(T0 + 3601, kayit), "SURESI_DOLDU")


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

    def test_claude_ikinci_koltukta_hicbir_bicimde_sayilmaz(self):
        for m in (OPUS, SONNET, f"claude/{SONNET}"):
            for kopru in (None, True):
                for ses in (None, True):
                    for ilk in (OPUS, NEON):
                        with self.subTest(m=m, kopru=kopru, ses=ses, ilk=ilk):
                            neon = {"model": ilk, "ses_dinlenmedi": True if ilk == OPUS else None}
                            self.assertEqual(self._neden(neon=neon, astra={"model": m, "kopru": kopru, "ses_dinlenmedi": ses}),
                                             "juri")

    def test_izinli_iki_model_disindaki_claude_sayilmaz(self):
        for m in ("claude", "claude-opus-5-5", "claude-haiku-5-5", "claude-opus-5-6-x", "x-claude-opus-5-6",
                  "anthropic/claude-opus-5-6"):
            with self.subTest(m):
                self.assertEqual(self._neden(neon={"model": m}), "juri")
                self.assertEqual(self._neden(astra={"model": m}), "juri")

    def test_karisik_model_adi_hicbir_koltukta_sayilmaz(self):
        """Ad bütün olarak eşleşir: içinde izinli bir ad geçmesi yetmez; yalnız kendi sağlayıcısının öneki atılır."""
        for m in ("claude-haiku-5-5/gemini-4-neon", "claude/gemini-4-neon", f"{OPUS}/{NEON}", f"{NEON}/{OPUS}", "x/gemini-4-neon",
                  "gemini-4-neon-low", "gemini/gemini/gemini-4-neon", "codex/gemini-4-neon", "gemini/gpt-6.3-astra",
                  "claude-haiku-5-5/gpt-6.3-astra", "gpt-6.3-astra-mini", f"codex/{OPUS}", f"claude/claude/{OPUS}", [OPUS]):
            with self.subTest(m):
                self.assertIsNone(kj.buyuk_aile(m))
                for ad in ("neon", "astra"):
                    for ses in (None, True):
                        for kopru in (None, True):
                            self.assertEqual(self._neden(**{ad: {"model": m, "ses_dinlenmedi": ses, "kopru": kopru}}), "juri")
                self.assertEqual(kj.koltuk_esigi({"model": m, "min_puan": 5.5}, 7, {"buyuk_model": {"claude_min_puan": 5.5}}), 7)

    def test_ses_dinlenmedi_isareti_olmayan_claude_oyu_sayilmaz(self):
        for deger in (None, False, 1):
            with self.subTest(deger=deger):
                self.assertEqual(self._neden(neon={"ses_dinlenmedi": deger}), "juri")

    def test_oteki_koltuk_kurallari_surer(self):
        neon = {"model": NEON, "ses_dinlenmedi": None}
        kopru = {"model": NEON, "kopru": True}
        self.assertEqual(self._neden(neon=neon), "")                                   # Neon + Astra
        self.assertEqual(self._neden(neon=neon, astra=kopru), "")                      # Neon + Neon köprüsü
        self.assertEqual(self._neden(astra=kopru), "")                                 # Opus + Neon köprüsü
        for deger in (None, False, 1, "true"):
            self.assertEqual(self._neden(astra={**kopru, "kopru": deger}), "juri")
        self.assertEqual(self._neden(neon={"model": ASTRA, "ses_dinlenmedi": None}), "juri")

    def test_aile_tam_adla_eslesir(self):
        for m in (OPUS, SONNET, f"claude/{OPUS}"):
            self.assertEqual(kj.buyuk_aile(m), "claude")
        for m, a in ((NEON, "gemini"), (f"gemini/{NEON}", "gemini"), (f"antigravity/{NEON}", "gemini"),
                     ("gpt-6.3-astra", "gpt"), ("codex/gpt-6.3-astra", "gpt")):
            self.assertEqual(kj.buyuk_aile(m), a)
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
            self.assertEqual(inc[ad]["neden"], "Claude kare+döküm doğrulaması (ses dinlenmedi)")

    def test_neon_klip_incele_gercek_saglayiciyi_yazar(self):
        yol = self.dosya("k.mp4", b"x")
        for saglayici, model, beklenen, isaret in (
                ("claude", OPUS, f"claude/{OPUS}", True), ("codex", ASTRA, f"codex/{ASTRA}", True), ("gemini", NEON, f"gemini/{NEON}", None),
                ("antigravity", NEON, f"antigravity/{NEON}", None), (None, NEON, f"gemini/{NEON}", None)):
            res = {"veri": dict(h.INCELEME), "model": model, **({"saglayici": saglayici} if saglayici else {})}
            with self.subTest(saglayici), mock.patch.object(klip_oyun, "_sure_olcum", return_value=40.0):
                p = klip_oyun.neon_klip_incele(yol, {"oyun": "X"}, self.o["paket"], {}, cagir=lambda *a, _r=res: _r)
                self.assertEqual((p["model"], p.get("ses_dinlenmedi")), (beklenen, isaret))


class ParkEdilmisKlip(_Yedek):
    """`sonraki_epoch` Neon'un dönüşüne kurulmuş klip, Claude devralabiliyorsa beklemeden değerlendirilir."""

    def _parkla(self):
        self.neon_dolu()
        self.ayar = {**ASTRALI, "claude_yedek": False}
        s = self.hat()
        self.assertEqual((s.durum, s.neden, self.modeller), (bs.Durum.GECICI, "saglayici_engelli", []))
        self.assertGreater(s.bekle_epoch, T0 + 3600)

    def test_claude_acilinca_park_edilmis_klip_ilerler(self):
        self._parkla()
        self.assertEqual(self.sinif(T0 + 60), "BEKLIYOR_KOTA")
        self.ayar = ASTRALI
        self.assertEqual(self.sinif(T0 + 60), "DEGERLENDIR")
        self.assertIs(self.hat(T0 + 60).durum, bs.Durum.TAMAM)

    def test_claude_da_doluysa_kapali_kalir_ve_oy_yazilmaz(self):
        self.neon_dolu()
        self.claude_hatasi = bm._KotaHatasi("limit", cli_metni="usage limit reached", bitis=T0 + 7200, modeller=(OPUS, SONNET))
        s = self.hat()
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "saglayici_engelli"))
        self.assertNotIn("inceleme", kbh._depo_oku(self.ort(), "klip-1"))
        self.assertEqual(self.sinif(T0 + 60), "BEKLIYOR_KOTA")
        self.assertIs(self.hat(T0 + 60).durum, bs.Durum.GECICI)
        self.assertEqual(len(self.modeller), 1)                 # soğumadaki Claude yeniden aranmaz

    def test_gonderilmis_kota_hatasindan_sonra_kisa_bekleme_yine_uygulanir(self):
        """Sayılan bir deneme (gönderim yapıldı) kendi 15 dakikasını bekler; atlanan yalnız Neon'un dönüş saatidir."""
        self.ayar = KAPALI
        asil = self.model
        self.model = mock.Mock(side_effect=bm.BuyukModelHatasi("HTTP 429 usage limit reached"))
        s = self.hat()
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "saglayici_engelli"))
        self.model, self.ayar = asil, ASTRALI
        self.neon_dolu()
        self.assertEqual(self.hat(T0 + 60).neden, "bekleme")
        self.assertIs(self.hat(T0 + 901).durum, bs.Durum.TAMAM)

    def test_kota_disi_bekleme_atlanmaz(self):
        self.neon_dolu()
        self.claude_hatasi = bm.BuyukModelHatasi("HTTP 500")
        self.assertIs(self.hat().durum, bs.Durum.GECICI)
        self.claude_hatasi = None
        self.assertEqual(self.hat(T0 + 60).neden, "bekleme")

    def test_ilk_koltukta_claude_siniri_bitince_neon_beklenmeden_tamamlanir(self):
        self.ayar = ASTRALI
        self.neon_dolu()
        self.astra_sonra()
        self.claude_hatasi = bm._KotaHatasi("limit", cli_metni="usage limit reached", bitis=T0 + 7200, modeller=(OPUS,))
        s = self.hat()
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "saglayici_engelli"))
        self.claude_hatasi = None
        self.assertIs(self.hat(T0 + 7100).durum, bs.Durum.GECICI)
        self.assertIs(self.hat(T0 + 7201).durum, bs.Durum.TAMAM)      # Neon'un dönüşü (T0 + 6 sa) beklenmedi
        self.assertEqual([m for _, m in self.modeller], [OPUS, OPUS, ASTRA])


if __name__ == "__main__":
    unittest.main()


KICK = duz.B10CanliDisiKaynakKapali


class _BitenKick(yt_.SahteKick):
    """Yayın bittikten sonra aynı kaydın tekil adresi de okunur (kick_vod_bilgi)."""
    def http(self, url):
        if "/videos/" in url:
            return {**super().http("x/videos")[0], "duration": 6000 * 1000, "channel": {"slug": "deneme"}}
        return super().http(url)


class BitenKickYayini(unittest.TestCase):
    """Cio, 2026-12-27: canlı turun kaçırdığı biten Kick yayını büyük modelde de taranır; YouTube kapalı kalır (F13)."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dizin = pathlib.Path(d.name)
        self.bolum = {"komixi_etkin": True, "biten_yayin": True, "claude_yedek": True, "claude_gunluk_tavan": 40}
        for y in (mock.patch.object(bm, "sosyal_ayar_oku", side_effect=lambda *a: {"buyuk_model": self.bolum}),
                  mock.patch.object(bm, "cagir", side_effect=AssertionError("gerçek model çağrısı yok")),
                  mock.patch.dict(os.environ, {"BUYUK_MODEL_CLAUDE_BIN": sys.executable,
                                               "BUYUK_MODEL_VERI_DIZINI": str(self.dizin / "bm")})):
            y.start()
            self.addCleanup(y.stop)
        os.environ.pop("BUYUK_MODEL_KOMIXI", None)

    def _katman(self, vod=KICK.VOD, **ek):
        cfg = {"konusma_cihaz": "cpu", "konusma": True, "yontem": "sinyal", "azami_klip": 3, "ses_olay": False,
               "konusma_kaynak_denetimi": False}
        dokumcu = mock.Mock(return_value=(list(KICK.CUMLE), []))
        with mock.patch.object(bm, "neon_metin", return_value=KICK.YANIT) as neon:
            sec, rap = kk.katman(dict(vod), [], self.dizin, cfg, "ffmpeg", lambda *_: "", dokumcu=dokumcu, **ek)
        return sec, rap, neon, dokumcu

    def test_biten_kick_yayini_taranir_ve_aday_verir(self):
        sec, rap, neon, dokumcu = self._katman()
        self.assertEqual((rap["durum"], rap.get("buyuk_model_vod"), neon.call_count, dokumcu.call_count),
                         ("açık", True, 1, 1))
        self.assertEqual(neon.call_args.kwargs["rol"], "komixi_vod_tara")
        self.assertEqual([(k["konusma_baslik"], k["klip_baslangic_sn"] <= 82.0, k["klip_bitis_sn"] >= 115.0) for k in sec],
                         [("Kendi bombası", True, True)])

    def test_anahtar_kapali_eksik_ya_da_bozuksa_kapali_kalir(self):
        for deger in (False, None, "true", 1):
            with self.subTest(deger):
                self.bolum["biten_yayin"] = deger
                sec, rap, neon, dokumcu = self._katman()
                self.assertEqual((sec, rap["durum"], neon.call_count, dokumcu.call_count),
                                 ([], kk.BUYUK_MODEL_VOD_DURUMU, 0, 0))

    def test_youtube_ve_bilinmeyen_platform_anahtar_acikken_de_kapali(self):
        for p in ("youtube", "twitch", None):
            with self.subTest(p):
                sec, rap, neon, dokumcu = self._katman({**KICK.VOD, "platform": p})
                self.assertEqual((sec, rap["durum"], neon.call_count, dokumcu.call_count),
                                 ([], kk.BUYUK_MODEL_VOD_DURUMU, 0, 0))

    def test_en_yeni_yayin_once_taranir(self):
        """Claude'un günlük tarama payı sınırlı: hak eski yayına gitmeden en yeni yayın taranır."""
        def vod(n, gun):
            return {**KICK.VOD, "anahtar": f"kick:{n}", "vod_id": str(n), "canli": False, "baslangic_epoch": gun * 86400,
                    "tarih": f"g{gun}", "oyun": "", "baslik": "b", "vod_url": "u", "sure_sn": 10}
        liste = {"a": [vod(1, 10), vod(2, 12)], "b": [vod(3, 13), vod(4, 11)]}
        yy = [{"ad": k, "kanal": k, "platform": "kick", "etkin": True, "ayar": {**yk.AYAR_VARSAYILAN, "son_gun": 30}}
              for k in liste]
        bos = {"yeni": [], "atlanan_islenmis": [], "hata": [], "youtube_atlanan": 0, "youtube_kanallar": 0}
        with mock.patch.object(yk, "kick_vodlar", side_effect=lambda kanal, *_: liste[kanal]), \
             mock.patch.object(yk, "oyun_suzgeci", return_value=(True, None)), \
             mock.patch.object(yk.klip_youtube, "tara", return_value=bos):
            r = yk.tara({"yayincilar": yy, "ayar": {}}, self.dizin, simdi=14 * 86400)
        self.assertEqual([v["anahtar"] for v in r["yeni"]], ["kick:3", "kick:2", "kick:4", "kick:1"])

    def test_tur_en_yeni_yayini_olan_yayinciyla_baslar(self):
        import klip_otomatik as ko
        satir, cevap = [], {"yeni": [{"yayinci": "C"}, {"yayinci": "A"}, {"yayinci": "C"}]}
        log = mock.Mock(yaz=satir.append)
        with mock.patch.object(ko.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout=json.dumps(cevap))
            self.assertEqual(en_yeni_once(["A", "B", "C"], log), ["C", "A", "B"])
            self.assertEqual(run.call_args.args[0][-1], "tara")
            for bozuk in (mock.Mock(returncode=1, stdout=""), mock.Mock(returncode=0, stdout="{"),
                          subprocess.TimeoutExpired("x", 1), OSError("yok")):
                run.side_effect = [bozuk]
                self.assertEqual(en_yeni_once(["A", "B", "C"], log), ["A", "B", "C"])

    def test_youtube_analizi_kapali_kick_analizi_acik(self):
        vayar = {**yk.AYAR_VARSAYILAN, "konusma": True}
        for platform, kapali in (("youtube", True), ("kick", False)):
            vod = {**KICK.VOD, "platform": platform, "kanal_id": 7}
            with self.subTest(platform), \
                 mock.patch.object(yk, "vod_hazirla", side_effect=lambda *a, **k: (dict(vod), vayar)), \
                 mock.patch.object(yk, "oyun_suzgeci", return_value=(True, None)), \
                 mock.patch.object(yk, "ffmpeg_bul", return_value="ffmpeg"), \
                 mock.patch.object(yk, "sohbet_al", return_value=[]) as sohbet, \
                 mock.patch.object(yk, "analiz_et", return_value={"klipler": []}), \
                 mock.patch.object(kk, "katman", return_value=([], {"durum": "açık"})) as katman:
                _, sonuc = yk.analiz_komutu("kick:finished", self.dizin, {"yayincilar": []})
                self.assertEqual((sonuc["konusma"]["durum"] == kk.BUYUK_MODEL_VOD_DURUMU, sohbet.call_count, katman.call_count),
                                 (kapali, 0 if kapali else 1, 0 if kapali else 1))

    def _tara(self, simdi=1_700_000_000 + 3600):
        yayinci = {"ad": "Eray", "kanal": "eray", "platform": "kick", "etkin": True,
                   "ayar": {**yk.AYAR_VARSAYILAN, "son_gun": 3}}
        v = {"canli": False, "baslangic_epoch": 1_700_000_000, "anahtar": "kick:finished", "tarih": "2026-12-15",
             "sure_sn": 600.0, "oyun": "CS2", "baslik": "CS2", "vod_url": "https://kick.example/v", "kategoriler": ["CS2"]}
        yt = {"yeni": [{"yayinci": "Eray", "anahtar": "youtube:abc"}], "atlanan_islenmis": [], "youtube_atlanan": [],
              "youtube_kanallar": [], "hata": []}
        with mock.patch.object(yk, "kick_vodlar", return_value=[v]), \
             mock.patch.object(yk, "oyun_suzgeci", return_value=(True, None)), \
             mock.patch.object(yk.klip_youtube, "tara", return_value=yt):
            return yk.tara({"yayincilar": [yayinci]}, self.dizin, simdi=simdi)

    def test_tarama_biten_kick_yayinini_kuyruga_alir_youtube_almaz(self):
        r = self._tara()
        self.assertEqual([v["anahtar"] for v in r["yeni"]], ["kick:finished"])
        self.assertEqual([(v["platform"], v["anahtar"]) for v in r["desteksiz"]], [("youtube", "youtube:abc")])

    def test_kota_bekleyen_yayin_claude_devralabiliyorsa_beklemez(self):
        simdi = 1_700_000_000 + 3600
        yk.durum_isaretle(self.dizin, "kick:finished", durum="engelli_bekliyor", sifirlama_epoch=simdi + 7200)
        with mock.patch.object(bm, "claude_devralabilir", return_value=True) as devir:
            self.assertEqual([v["anahtar"] for v in self._tara(simdi)["yeni"]], ["kick:finished"])
            self.assertEqual(devir.call_args.args, ("komixi_vod_tara",))
        with mock.patch.object(bm, "claude_devralabilir", return_value=False):
            r = self._tara(simdi)
            self.assertEqual((r["yeni"], r["atlanan_islenmis"]), ([], ["kick:finished"]))

    def test_neon_tavani_dolduysa_claude_varken_beklenmez(self):     # Claude'un kendi sayacı var
        simdi = 1_700_000_000 + 3600
        yk.vod_engelli_isaretle(self.dizin, {"anahtar": "kick:finished", "yayinci": "x"},
                                bm.BuyukModelButceDoldu("tavan", en_erken_sifirlama=bm._ist_sonra_str(7200, simdi)))
        with mock.patch.object(bm, "claude_devralabilir", return_value=True):
            self.assertEqual([v["anahtar"] for v in self._tara(simdi)["yeni"]], ["kick:finished"])
        with mock.patch.object(bm, "claude_devralabilir", return_value=False):
            self.assertEqual(self._tara(simdi)["yeni"], [])

    def test_mesgul_defter_beklenir_claude_varken_de(self):         # çağrı o anda Claude'a hiç geçmez, kendisi biter
        simdi = 1_700_000_000 + 3600
        yk.vod_engelli_isaretle(self.dizin, {"anahtar": "kick:finished", "yayinci": "x"},
                                bm.BuyukModelKilitMesgul("mesgul", en_erken_sifirlama=bm._ist_sonra_str(300, simdi)))
        with mock.patch.object(bm, "claude_devralabilir", return_value=True):
            self.assertEqual(self._tara(simdi)["yeni"], [])
            self.assertEqual([v["anahtar"] for v in self._tara(simdi + 600)["yeni"]], ["kick:finished"])

    def _canli_sonra_biten(self, azami_klip):
        """Gerçek yol: canlı tur 3000. sn'yi keser → yayın biter → otomatik tarama → analiz → kesim."""
        T0 = yt_.SahteKick.T0
        ek = yt_.kahkaha_dalgasi(T0, 3000)
        k = _BitenKick(ek)
        vayar = {**yt_.SAYIM_AYAR, "canli_sohbet_butce_sn": 120, "konusma": False, "son_gun": 30, "azami_klip": azami_klip}
        ayar = {"ayar": vayar, "yayincilar": [{"ad": "Deneme", "platform": "kick", "kanal": "deneme", "etkin": True,
                                               "ayar": vayar}]}

        def kesici(vod, klip, mp4, _):
            mp4.parent.mkdir(parents=True, exist_ok=True)
            mp4.write_bytes(b"x")
            return {"sure_sn": 42, "genislik": 1080, "yukseklik": 1920}
        yk.canli_komutu(ayar, self.dizin, http=k.http, http_text=k.http_text, simdi=T0 + 3150, kesici=kesici)
        anahtar = f"kick:{k.UUID}"
        self.assertEqual(len(yk.durum_oku(self.dizin)["vod"][anahtar]["canli_klipler"]), 1)

        k.canli, k.video_sn = False, 6000
        vayar.update(konusma=True, konusma_cihaz="cpu", ses_olay=False, konusma_kaynak_denetimi=False,
                     konusma_zirve_proxy=False)
        cumle = [{"bas": 2985.0, "bit": 3020.0, "metin": "Canlıda kesilen an."},
                 {"bas": 4000.0, "bit": 4035.0, "metin": "Canlı turun kaçırdığı an."}]
        an = {"baslik": "A", "kisa_aciklama": None, "gerekce": "g"}
        yanit = {"veri": {"anlar": [{**an, "bas_sn": 2985.0, "bit_sn": 3020.0, "puan": 9.5},
                                    {**an, "baslik": "B", "bas_sn": 4000.0, "bit_sn": 4035.0, "puan": 7}]}}
        kesilen, gercek = [], yk.vod_hazirla

        def klip_kes(vod, klip, hedef, *a, **kw):
            kesilen.append(round(klip["klip_baslangic_sn"]))
            hedef.parent.mkdir(parents=True, exist_ok=True)
            hedef.write_bytes(b"x")
            return {"sure_sn": 40, "genislik": 1080, "yukseklik": 1920}
        bos = {"yeni": [], "atlanan_islenmis": [], "youtube_atlanan": [], "youtube_kanallar": [], "hata": []}
        with mock.patch.object(yk, "vod_hazirla", side_effect=lambda a, b: gercek(a, b, http=k.http, http_text=k.http_text)), \
             mock.patch.object(yk, "sohbet_al", return_value=yt_.zemin_sohbet(T0) + ek), \
             mock.patch.object(yk, "ffmpeg_bul", return_value="ff"), mock.patch.object(yk, "font_bul", return_value="f"), \
             mock.patch.object(yk, "klip_kes", side_effect=klip_kes), \
             mock.patch.object(yk.klip_youtube, "tara", return_value=bos), \
             mock.patch.object(kk, "dokum_al", side_effect=AssertionError("döküm sahte olmalı")), \
             mock.patch.object(kk.katman, "__defaults__", (*kk.katman.__defaults__[:-1], lambda *a: (cumle, []))), \
             mock.patch.object(bm, "neon_metin", return_value=yanit):
            yeni = yk.tara(ayar, self.dizin, http=k.http, simdi=T0 + 7000)["yeni"]
            self.assertEqual([v["anahtar"] for v in yeni], [anahtar])
            yk.kes_komutu(anahtar, self.dizin, ayar)
            tekrar = yk.tara(ayar, self.dizin, http=k.http, simdi=T0 + 7000)
        kayit = yk.durum_oku(self.dizin)["vod"][anahtar]
        self.assertEqual((tekrar["yeni"], tekrar["atlanan_islenmis"], kayit["durum"], len(kayit["canli_klipler"])),
                         ([], [anahtar], "islendi", 1))
        return kesilen

    def test_canlida_kesilen_an_bitince_ikinci_kez_kesilmez(self):
        kesilen = self._canli_sonra_biten(3)
        self.assertEqual(len(kesilen), 1)
        self.assertTrue(3950 <= kesilen[0] <= 4000, kesilen)

    def test_canlida_kesilen_an_kontenjan_da_yemez(self):
        kesilen = self._canli_sonra_biten(1)      # en yüksek puanlı an canlıda kesilmişti; sıradaki an girer
        self.assertEqual([3950 <= x <= 4000 for x in kesilen], [True], kesilen)


class NobetSatiri(_Yedek):
    """3 saatlik turun günlüğü: Neon hakkı bitince yerine kimin baktığı tek satırla görünür."""

    def gunluk(self, an, **kw):
        bm._gunluk_yaz(self.vd, {"zaman_utc": bm._utc_iso(an), "rol": "komixi_klip_incele", **kw})

    def satirlar(self, ayar=ACIK, simdi=T0):
        import klip_gozetim as kg
        out = []
        with mock.patch.object(bm, "buyuk_model_ayari", return_value=ayar):
            kg.butce_gunlugu(out.append, veri_dizin=self.vd, simdi=simdi)
        return [s for s in out if "Gemini hakkı" in s]

    def test_neon_dolu_claude_calisiyor_neon_donunce_satir_kalkar(self):
        self.assertEqual(self.satirlar(), [])
        self.neon_dolu()
        self.gunluk(T0, saglayici="claude", ok=True)
        satir, = self.satirlar()
        self.assertIn("yerine Claude bakıyor (bugün 0/40)", satir)
        self.gunluk(T0 + 7 * 3600, saglayici="gemini", ok=True)
        self.assertEqual(self.satirlar(simdi=T0 + 7 * 3600), [])

    def test_claude_da_yoksa_durdugu_yazilir(self):
        self.neon_dolu()
        self.gunluk(T0, olay="engelli", ok=False)
        self.assertIn("Claude da kullanılamıyor", self.satirlar(KAPALI)[0])

    def test_neon_dolu_opus_hata_veriyorsa_ikinci_hatada_haber_gider_ve_hakem_adi_verilmez(self):
        """Sahibin asıl şikâyeti: hiçbir klip değerlendirilmiyor, haber de yok."""
        import gunluk_ozet as go
        import klip_gozetim as kg
        for hata in (bm.BuyukModelHatasi("HTTP 500"), bm.BuyukModelHatasi("HTTP 404 model: not_found_error"), "bozuk"):
            with self.subTest(repr(hata)):
                self.setUp()
                self.ayar = ASTRALI
                for ad in ("gemini", "antigravity", "codex"):
                    self.soguma(ad, T0 + 100 * 3600)
                if hata == "bozuk":
                    self.yanit["inceleme"] = {"puan": "yedi"}
                else:
                    self.claude_hatasi = hata
                haber = []
                for saat, sinif in ((0, "BEKLIYOR_TEKRAR"), (0.3, "BEKLIYOR_TEKRAR"), (1.7, "BEKLIYOR_TEKRAR"), (7.3, "TIKANDI"), (55, "TIKANDI")):
                    t = T0 + saat * 3600
                    self.hat(t)
                    self.assertEqual(self.sinif(t), sinif)
                    with mock.patch.object(bm, "veri_dizini", return_value=self.vd), \
                            mock.patch.object(bm, "buyuk_model_ayari", return_value=self.ayar), \
                            mock.patch.object(kg, "_manifest_oku", return_value={"ogeler": {}}), \
                            mock.patch.object(kg, "_telegram", side_effect=lambda m: haber.append((saat, m)) or True):
                        kg.tur_sonu(calisma=self.vd / "calisma", cikti=lambda s: None, satirlar=[], bekliyor=0, simdi=t, kayit={})
                        kim, bitis = kg.degerlendiren(bm, self.vd, t)
                    self.assertEqual((kim, bitis), ("belirsiz", T0 + 100 * 3600))
                    self.assertTrue(go._claude_satiri({"kim": kim, "bugun": 1, "tavan": 40, "neon_bitis": kg._saat(bitis), "sinir": "7",
                                                       "ucretli_kapali": None}).startswith("Komixi'yi şu an değerlendiren yok: "))
                self.assertEqual([s for s, _ in haber], [0.3, 55])                    # günde bir; tek hata sessiz
                self.assertIn("incelemesi üst üste hata veren klip (yeniden denenecek): 1", haber[0][1])
                self.assertIn("4 denemede incelenemeyen klip (kendiliğinden düzelmez): 1", haber[1][1])
