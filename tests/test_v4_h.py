"""neon-astra v4 adım 9: `klip_buyuk_hat` — tek hat, `uygunluk`, bekleme listesi, son gün, erken dallar.

Hiçbir test gerçek model CLI'ı ya da ffmpeg çalıştırmaz: model `calistirici` sahtesidir, `klip_kanit` üreticileri
(yoklama, kareler, vekil, kolaj) gerçek geçici dosya yazan sahtelerle değiştirilir. Depolar geçici dizindedir.
"""
from __future__ import annotations

import copy
import hashlib
import json
import pathlib
import sys
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_anlik as ba  # noqa: E402
import bm_sonuc as bs  # noqa: E402
import buyuk_model as bm  # noqa: E402
import klip_buyuk_hat as kbh  # noqa: E402
import klip_kanit as kk  # noqa: E402
import klip_kanit_oku as ko  # noqa: E402
import klip_manifest as km  # noqa: E402
import test_v4_f as f  # noqa: E402
import test_v4_k as k7  # noqa: E402
import v4_fikstur as fx  # noqa: E402

T0 = f.T0
B_AYAR = {"buyuk_model": {"komixi_etkin": True}, "klip": {"juri_min_puan": 4.0, "otomatik_kuyruk_gun": 3}}
GORUNUR = {"surum": 2, "onay": True, "neden": "gorunur", "yuz_orani": 0.95, "medyan_yuz_alani": 0.04, "kare": 20}
INCELEME = {"oyun_karar": "evet", "oyun": "Potato Please", "oyun_kanit": "menü", "puan": 8, "komik_mi": True,
            "anlasilir": True, "gorsel_komedi": False, "gerekce": "kurulum ve espri net", "alinti": fx.C2,
            "espri_sn": 21.0, "kurulum_alintisi": fx.C1, "kurulum_sn": 1.0, "gorsel_olaylar": [],
            "onerilen_bas_kaydir_sn": 0, "onerilen_son_kaydir_sn": 0, "senkron_sorunu": False, "kadraj_sorunu": False,
            "sorunlar": [], "kisa_aciklama": "Eray patates yerine bıçağı soyuyor.", "baslik": "Bıçağı soydu",
            "etiketler": ["Eray"]}
IKINCI = {"puan": 7, "onay": True, "alinti": fx.C2, "espri_sn": 121.0, "kurulum_alintisi": fx.C1, "kurulum_sn": 101.0,
          "gorsel_komedi": False, "gorsel_olaylar": [], "gerekce": "söz kanıtı tutuyor"}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def ayni_ilk_hane(taban: bytes) -> tuple[bytes, bytes]:
    """İlk onaltılık hanesi aynı, tam özeti farklı iki içerik (T-M4)."""
    ilk = taban + b"#0"
    for i in range(1, 4096):
        aday = taban + b"#%d" % i
        if _sha(aday)[0] == _sha(ilk)[0]:
            return ilk, aday
    raise AssertionError("aday bulunamadı")


class _Hat(k7._Taban):
    def setUp(self):
        super().setUp()
        self.yanit = {"inceleme": dict(INCELEME), "astra": dict(IKINCI), "kopru": dict(IKINCI)}
        self.ses, self.gorunur, self.yerel = True, dict(GORUNUR), []
        for ad in ("akis_yokla", "kareler", "vekil", "kolaj"):
            y = mock.patch.object(kk, ad, getattr(self, "_" + ad))
            y.start()
            self.addCleanup(y.stop)
        self.mp4 = self.dosya("klip.mp4", b"klip-baytlari" * 300)
        self.o = {"id": "klip-1", "tur": "klip", "mp4": self.mp4, "paket": copy.deepcopy(fx.PAKET),
                  "metin": copy.deepcopy(fx.METIN), "yayinci": "Eraycan", "oyun": "Potato Please"}

    # --- sahte üreticiler: gerçek dosya, gerçek özet, gerçek kenar ---
    def _akis_yokla(self, anlik, *, beklenen_sure_sn=None):
        self.yerel.append("prob")
        return bs.Sonuc.tamam({"video": True, "ses": self.ses, "sure_sn": 40.0, "kare": 600, "ornek": 100})

    def _kareler(self, anlik, cikti, *, sure_sn, paket=None, bulucu=None):
        self.yerel.append("gorunurluk")
        return bs.Sonuc.tamam(kk.KareSeti((), (), dict(self.gorunur)))

    def _turet(self, anlik, tur, donusum, uzanti, dizin):
        veri = f"{tur}:{anlik.sha256}".encode()
        p = pathlib.Path(dizin) / f"{tur}-{anlik.sha256[:12]}{uzanti}"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(veri)
        self.yerel.append(tur)
        return bs.Sonuc.tamam(kk.Kanit(p, _sha(veri), tur, anlik.sha256, donusum, 1, ()))

    def _vekil(self, anlik, hedef_dizin, kaynak_ozeti, **kw):
        return self._turet(anlik, "vekil", "vekil_480", ".mp4", hedef_dizin)

    def _kolaj(self, anlik, sure_sn, cikti):
        return self._turet(anlik, "kolaj", "kolaj_6", ".jpg", pathlib.Path(cikti).parent)

    def model(self, **kw):
        if "oyun_karar" in kw["sema"]["properties"]:
            y = self.yanit["inceleme"]                      # ilk koltuk, kim doldurursa doldursun
        elif kw["saglayici"] == "claude":
            y = self.yanit.get("claude", self.yanit["astra"])
        else:
            y = self.yanit["astra" if kw["saglayici"] == "codex" else "kopru"]
        if isinstance(y, Exception):
            raise y
        return json.dumps(y, ensure_ascii=False), {}

    def ort(self, t=T0):
        return kbh.Ortam(veri_dizin=self.vd, anlik_kok=self.depo, manifest_yol=self.tmp / "klipler.json",
                         calisma=self.tmp / "is", ayar=getattr(self, "ayar", f.AYAR), b_ayar=B_AYAR, simdi=t,
                         calistirici=self.calistirici(self.model))

    def hat(self, t=T0, **ek):
        return kbh.hat(self.o, 4.0, self.ort(t), **ek)

    def olumlu(self, t=T0):
        s = self.hat(t)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        return s.deger

    def kayit(self, kalite):
        return {"tur": "klip", "hesap": "klip", "metin": copy.deepcopy(self.o["metin"]), "kalite": kalite,
                "platformlar": {"instagram": False, "youtube": True}}

    def yayin_kaydi(self, kalite):
        """Seal the actual jury result with offline approval and upload metadata."""
        d = kalite["medya_sha256"]
        oge = self.kayit(kalite)
        kalite["onay_ozeti"] = "ozet1"
        fixture = fx.oge4()
        oge["onay"] = {**fixture["onay"], "medya_sha256": d, "video_sha256": d}
        adlar = {r: km.uzak_ad("x", r, d) for r in ko.DOSYA_ROLLERI}
        oge["yayinda"] = {**fixture["yayinda"], **adlar, "medya_sha256": d, "video_sha256": d,
                           "dosyalar": {a: d for a in adlar.values()}}
        return fx.onay_muhurle(oge)


class HatKarar(_Hat):
    def test_kelime_kaniti_sessizligi_gecirir_kesilen_sozu_reddeder(self):
        import yayin_klip as yk
        words = [{"bas": 110.0, "bit": 110.53, "metin": "Sonuç"},
                 {"bas": 111.87, "bit": 112.3, "metin": " Kongo"},
                 {"bas": 112.4, "bit": 113.0, "metin": " çıktı"}]
        setup = "Türkiye doğsun diye dua ettim"
        p = self.o["paket"] = {
            "klip_baslangic_sn": 100.0, "klip_bitis_sn": 130.0,
            "dokum_cumleleri": [{"bas": 100.0, "bit": 102.0, "metin": setup},
                                {"bas": 110.0, "bit": 113.0, "metin": "Sonuç Kongo çıktı"}],
            "dokum_kelimeleri": words,
            "video": {"kurgu": {"korunan_araliklar": [[0, 10.8], [11.6, 30]]}}}
        quotes = {"alinti": "Sonuç Kongo çıktı", "kurulum_alintisi": setup}
        self.yanit["inceleme"] = {**INCELEME, **quotes, "espri_sn": 10.2, "kurulum_sn": 0.5}
        self.yanit["astra"] = {**IKINCI, **quotes, "espri_sn": 110.2, "kurulum_sn": 100.5}
        kalite = self.olumlu()
        self.assertEqual(kalite["juri"]["paket"]["dokum_kelimeleri"], words)
        self.assertTrue(ko.yayin_gecerli(self.yayin_kaydi(kalite), B_AYAR, T0).gecerli)
        neon = kalite["juri"]["koltuklar"]["neon"]

        def final():
            return yk._son_dosya_dogrula({**p, "neon_inceleme": {"juri_oyu": neon}},
                                         100, 30, {"juri_min_puan": 4}, 29.2)

        self.assertTrue(final()["onay"])
        # Only the word evidence changes. Cached approval must not hide a lost or unproven word.
        cut = {**words[1], "bas": 110.9, "bit": 111.5}
        for i, timing in enumerate(([words[0], cut, words[2]], [words[0], words[2]], None, 1), 1):
            with self.subTest(timing=timing):
                p["dokum_kelimeleri"] = timing
                r = self.hat(T0 + 60 * i)
                self.assertEqual((r.durum, r.neden), (bs.Durum.KALICI, "alinti_kurguda_kesildi"))
                self.assertEqual(final()["neden"], "alinti_kurguda_kesildi")

    def test_olumlu_karar_okuyucunun_kanit_denetimlerinden_gecer(self):
        kalite = self.olumlu()
        d = _sha(self.mp4.read_bytes())
        self.assertEqual((kalite["medya_sha256"], kalite["kural"], kalite["onay"]), (d, kbh.KURAL, True))
        self.assertEqual(self.cagrilar, ["gemini", "codex"])            # inceleme + Astra, başka gönderim yok
        self.assertEqual(kalite["juri"]["koltuklar"]["astra"]["teslim"]["tur"], "kolaj")   # Astra altı karelik kolajı görür
        oge = self.kayit(kalite)
        self.assertEqual(ko._degerlendir(oge, B_AYAR, T0), "onay_yok")
        # onay eklenince okuyucunun kural/özet/bağ/anahtar/imza/jüri/görünürlük denetimleri (2-7) geçer, mühürde durur
        oge["onay"] = {"zaman": "2026-12-19T12:00:00+03:00", "medya_sha256": d, "video_sha256": d}
        oge["yayinda"] = {"medya_sha256": d, "video_sha256": d}
        self.assertEqual(ko._degerlendir(oge, B_AYAR, T0), "muhur")

    def test_yeniden_baslatma_ayni_girdide_her_asamayi_yeniden_kullanir(self):   # T-F8-restart (a)
        ilk = self.olumlu()
        cagri, yerel = list(self.cagrilar), list(self.yerel)
        ikinci = self.olumlu(T0 + 60)
        self.assertEqual((self.cagrilar, self.yerel), (cagri, yerel))
        self.assertEqual(ikinci["karar_imza"], ilk["karar_imza"])

    def test_duzeltilen_dokum_model_asamalarini_yineler_yerel_asamalari_yeniden_kullanir(self):   # T-F8-restart (b)
        ilk = self.olumlu()
        self.o["paket"]["dokum_cumleleri"].append({"bas": 130.0, "bit": 132.0, "metin": "Yeni düzeltilmiş cümle burada"})
        ikinci = self.olumlu(T0 + 60)
        self.assertEqual(self.cagrilar, ["gemini", "codex", "gemini", "codex"])   # inceleme ve Astra yeniden
        self.assertEqual((self.yerel.count("prob"), self.yerel.count("gorunurluk")), (1, 1))  # anahtarı değişmeyenler
        self.assertNotEqual(ikinci["karar_imza"], ilk["karar_imza"])
        self.assertEqual(ko._degerlendir(self.kayit(ikinci), B_AYAR, T0), "onay_yok")

    def test_ilk_hanesi_ayni_baska_dosya_eski_asama_kayitlarini_kullanamaz(self):   # T-M4
        x1, x2 = ayni_ilk_hane(b"klip-m4" * 200)
        self.mp4.write_bytes(x1)
        self.olumlu()
        prob = kbh._depo_oku(self.ort(), "klip-1")["prob"]["kayit"]
        tutamac = lambda b: type("A", (), {"sha256": _sha(b)})()   # noqa: E731
        self.assertIs(kk.gecerli(prob, "prob", tutamac(x1), prob["girdi"]), True)
        self.assertIs(kk.gecerli(prob, "prob", tutamac(x2), prob["girdi"]), False)   # M-01: tam özet, ön ek değil
        self.mp4.write_bytes(x2)
        ikinci = self.olumlu(T0 + 60)
        self.assertEqual(ikinci["medya_sha256"], _sha(x2))
        self.assertEqual(self.cagrilar, ["gemini", "codex", "gemini", "codex"])
        self.assertEqual(self.yerel.count("prob"), 2)


ASTRA_YOK = {**f.AYAR, "astra_gunluk_tavan": 0}          # Astra bütçesi yok: gönderimsiz bekleme ("held")
ALAKASIZ = "Bu cümle dökümde hiç geçmiyor"


def _hata():
    return bm.BuyukModelHatasi("HTTP 503 Service Unavailable")


class KoltukTablosu(_Hat):
    """T-F5: kesinlik yalnız tamamlanmış koltuklardan (Astra tamam / bekliyor / hata × köprü tamam / kanıtsız / karşı / hata)."""

    def kos(self, astra, kopru=None, ayar=None):
        if ayar is not None:
            self.ayar = ayar
        self.yanit["astra"] = astra
        if kopru is not None:
            self.yanit["kopru"] = kopru
        return self.hat()

    def test_astra_karsi_oy_kalici_ret(self):
        s = self.kos({**IKINCI, "onay": False, "puan": 2})
        self.assertEqual((s.durum, s.neden), (bs.Durum.KALICI, "komedi_puani_dusuk"))
        self.assertEqual(self.cagrilar, ["gemini", "codex"])              # tamamlanan Astra koltuğu köprüye düşmez

    def test_astra_kanitsiz_alinti_kalici_ret(self):
        s = self.kos({**IKINCI, "alinti": ALAKASIZ})
        self.assertEqual((s.durum, s.neden), (bs.Durum.KALICI, "juri_yetersiz"))

    def test_astra_bekliyor_kopru_tamam_olumlu(self):
        s = self.kos(dict(IKINCI), dict(IKINCI), ASTRA_YOK)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual((s.deger["neden"], self.cagrilar), ("kanitli_juri_kopru", ["gemini", "gemini"]))
        koltuk = s.deger["juri"]["koltuklar"]["astra"]
        self.assertEqual((koltuk["kopru"], koltuk["teslim"]["tur"]), (True, "vekil"))
        oge = self.kayit(s.deger)
        d = s.deger["medya_sha256"]
        oge["onay"] = {"zaman": "2026-12-19T12:00:00+03:00", "medya_sha256": d, "video_sha256": d}
        oge["yayinda"] = {"medya_sha256": d, "video_sha256": d}
        self.assertEqual(ko._degerlendir(oge, B_AYAR, T0), "muhur")     # köprü koltuğu okuyucunun jüri denetiminden geçer

    def test_astra_hatasi_tamamlanan_kopru_sonucunu_beklemeye_cevirmez(self):   # A10, M-12
        for ad, kopru, beklenen in (
                ("kopru tamam", dict(IKINCI), (bs.Durum.TAMAM, None)),
                ("kopru kanitsiz", {**IKINCI, "alinti": ALAKASIZ}, (bs.Durum.KALICI, "kopru_ikinci_gecis_onaylamadi")),
                ("kopru karsi", {**IKINCI, "onay": False, "puan": 1}, (bs.Durum.KALICI, "kopru_ikinci_gecis_onaylamadi"))):
            with self.subTest(ad):
                self.setUp()
                s = self.kos(_hata(), kopru)
                self.assertEqual((s.durum, s.neden if s.durum is not bs.Durum.TAMAM else None), beklenen)
                self.assertEqual(self.cagrilar, ["gemini", "codex", "gemini"])   # sağlayıcı başına tek gönderim
                tekrar = self.hat(T0 + 5 * 3600)                                  # kesin: yeniden başlatma göndermez
                self.assertEqual((tekrar.durum, len(self.cagrilar)), (s.durum, 3))

    def test_astra_yok_ile_astra_hatasi_ayni_kanitsiz_kopruye_ayni_kesinligi_verir(self):   # A10 kontrolü
        kanitsiz = {**IKINCI, "alinti": ALAKASIZ}
        yok = self.kos(dict(IKINCI), kanitsiz, ASTRA_YOK)
        self.setUp()
        hata = self.kos(_hata(), kanitsiz)
        self.assertEqual((yok.durum, yok.neden), (hata.durum, hata.neden))
        self.assertIs(yok.durum, bs.Durum.KALICI)

    def test_kopru_hatasi_oy_yazmaz_gecicidir_sonraki_deneme_koltugu_bir_kez_doldurur(self):   # F3
        s = self.kos(dict(IKINCI), _hata(), ASTRA_YOK)
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "hata:BuyukModelHatasi"))
        self.assertNotIn("juri_astra", kbh._depo_oku(self.ort(), "klip-1"))        # başarısız deneme oy bırakmaz
        self.assertIn("inceleme", kbh._depo_oku(self.ort(), "klip-1"))            # önceki tamamlanan oy durur
        self.yanit["kopru"] = dict(IKINCI)
        erken = self.hat(T0 + 60)
        self.assertEqual((erken.durum, erken.neden), (bs.Durum.GECICI, "bekleme"))
        son = self.hat(T0 + 901)
        self.assertIs(son.durum, bs.Durum.TAMAM, son.neden)
        self.assertEqual(self.cagrilar, ["gemini", "gemini", "gemini"])           # T-F4b(ii): inceleme yinelenmedi

    def test_ikisi_de_bekliyorsa_sayilmayan_beklemedir(self):
        self.ayar = {**f.AYAR, "astra_gunluk_tavan": 0, "neon_gunluk_tavan": 0}
        self.yanit["astra"] = dict(IKINCI)
        once = self.hat()                                                           # inceleme bile gönderilemez
        self.assertEqual((once.durum, once.neden, self.cagrilar), (bs.Durum.GECICI, "butce_doldu", []))
        self.assertIsNotNone(once.bekle_epoch)
        self.assertEqual([x for x in bs.oku(self.vd)["kayitlar"].values() if x["sayi"]], [])

    def test_ilk_koltuk_onaylamazsa_ikinci_gorus_gonderilmez(self):
        self.yanit["inceleme"] = {**INCELEME, "puan": 2, "komik_mi": False}
        s = self.hat()
        self.assertEqual((s.durum, s.neden, self.cagrilar), (bs.Durum.KALICI, "komedi_puani_dusuk", ["gemini"]))

    def test_kurgulu_gorsel_klipte_astra_ve_kopru_olay_saati_kaynaga_eslenir(self):
        """P1-3: second seats (_astra, _kopru) watch the edited clip; visual sn must map to source time once."""
        gorsel_inc = {**INCELEME, "puan": 8, "alinti": "", "espri_sn": 0, "kurulum_alintisi": "", "kurulum_sn": 0,
                      "gorsel_komedi": True, "gorsel_olaylar": [{"sn": 13.0, "olay": "Bomba geri sekiyor"}]}
        gorsel_2 = {"puan": 8, "onay": True, "alinti": "", "espri_sn": 0, "kurulum_alintisi": "", "kurulum_sn": 0,
                    "gorsel_komedi": True, "gorsel_olaylar": [{"sn": 13.0, "olay": "Bomba geri sekiyor"}],
                    "gerekce": "komik"}
        for yol, ayar, beklenen_neden in (("astra", f.AYAR, "kanitli_juri"),
                                          ("kopru", ASTRA_YOK, "kanitli_juri_kopru")):
            with self.subTest(yol):
                self.setUp()
                self.o["paket"] = {"klip_baslangic_sn": 100.0, "klip_bitis_sn": 140.0, "dokum_cumleleri": [],
                                   "video": {"kurgu": {"korunan_araliklar": [[0.0, 10.0], [22.0, 40.0]]}}}
                self.yanit["inceleme"] = dict(gorsel_inc)
                s = self.kos(dict(gorsel_2), dict(gorsel_2), ayar)
                self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
                self.assertEqual(s.deger["neden"], beklenen_neden)
                koltuk2 = s.deger["juri"]["koltuklar"]["astra"]
                self.assertEqual(koltuk2["gorsel_olaylar"][0]["sn"], 25.0)
                # Publication reader validates both seats on the signed source clock.
                oge = self.kayit(s.deger)
                d = s.deger["medya_sha256"]
                oge["onay"] = {"zaman": "2026-12-19T12:00:00+03:00", "medya_sha256": d, "video_sha256": d}
                oge["yayinda"] = {"medya_sha256": d, "video_sha256": d}
                self.assertEqual(ko._degerlendir(oge, B_AYAR, T0), "muhur")
                # Restart reuses cached seat without double-mapping.
                tekrar = self.hat(T0 + 60)
                self.assertIs(tekrar.durum, bs.Durum.TAMAM, tekrar.neden)
                self.assertEqual(tekrar.deger["juri"]["koltuklar"]["astra"]["gorsel_olaylar"][0]["sn"], 25.0)

    def test_eski_gorsel_oy_astra_ve_koprude_tek_kez_kaynaga_cevrilir(self):
        self.o["paket"] = {"klip_baslangic_sn": 100.0, "klip_bitis_sn": 140.0, "dokum_cumleleri": [],
                           "video": {"kurgu": {"korunan_araliklar": [[0, 10], [22, 40]]}}}
        event = {"alinti": "", "kurulum_alintisi": "", "gorsel_komedi": True,
                 "gorsel_olaylar": [{"sn": 13.0, "olay": "Bomba geri sekiyor"}]}
        self.yanit["inceleme"] = {**INCELEME, **event}
        second = {**IKINCI, **event, "espri_sn": 125.0}
        for route, settings in (("astra", f.AYAR), ("kopru", ASTRA_YOK)):
            with self.subTest(route):
                self.o["id"] = "eski-" + route
                # Generate an authentic completed pre-migration stage, including its original digest.
                with mock.patch.object(kbh, "_ikinci_koltuk_saatle", lambda vote, paket: dict(vote)):
                    self.kos(second, second, settings)
                calls = list(self.cagrilar)
                cached = kbh._depo_oku(self.ort(), self.o["id"])["juri_astra"]["sonuc"]
                self.assertNotIn("gorsel_saat", cached)
                self.assertEqual(cached["gorsel_olaylar"][0]["sn"], 13.0)
                self.assertEqual(bool(cached.get("kopru")), route == "kopru")
                for n, dry in enumerate((True, False), 1):
                    result = self.hat(T0 + 60 * n, kuru=dry)
                    self.assertIs(result.durum, bs.Durum.TAMAM, result.neden)
                    seats = result.deger["juri"]["koltuklar"]
                    self.assertEqual(seats["neon"]["gorsel_olaylar"][0]["sn"], 25.0)
                    self.assertEqual(seats["astra"]["gorsel_olaylar"][0]["sn"], 25.0)
                    self.assertEqual(seats["astra"]["gorsel_saat"], "kaynak")
                    self.assertEqual((seats["astra"]["espri_sn"], seats["astra"]["kurulum_sn"]), (125, 101))
                    self.assertEqual(self.cagrilar, calls)
                    self.assertTrue(ko.yayin_gecerli(self.yayin_kaydi(result.deger), B_AYAR, T0).gecerli)

    def test_ikinci_koltuk_saatle_yinelenebilir_ve_soz_saatini_bozmaz(self):
        """P1-3: mapping second-seat visual timestamps is idempotent, preserves source speech clocks, and rejects OOB."""
        import klip_juri as kj
        jp = {"klip_baslangic_sn": 100.0, "klip_bitis_sn": 140.0, "dokum_cumleleri": [],
              "video": {"kurgu": {"korunan_araliklar": [[0.0, 10.0], [22.0, 40.0]]}}}
        oy = {"model": "gpt-6.3-astra", "puan": 8, "onay": True, "alinti": "", "espri_sn": 125.0,
              "kurulum_alintisi": "", "kurulum_sn": 101.0, "gorsel_komedi": True,
              "gorsel_olaylar": [{"sn": 13.0, "olay": "Bomba geri sekiyor"}], "gerekce": "komik"}
        bir = kbh._ikinci_koltuk_saatle(oy, jp)
        iki = kbh._ikinci_koltuk_saatle(bir, jp)
        self.assertEqual(bir["gorsel_olaylar"][0]["sn"], 25.0)
        self.assertEqual(iki["gorsel_olaylar"][0]["sn"], 25.0)
        self.assertEqual((bir["espri_sn"], bir["kurulum_sn"]), (125.0, 101.0))
        self.assertIs(kj._neon_oy_dogrula(bir, jp, 4)["kanitli"], True)
        # Out-of-bounds edited timestamp (35 s on a 28 s edited clip) must not clamp into the kept range.
        tasan = kbh._ikinci_koltuk_saatle({**oy, "gorsel_olaylar": [{"sn": 35.0, "olay": "Sonrası"}]}, jp)
        self.assertGreater(tasan["gorsel_olaylar"][0]["sn"], 40.5)
        self.assertIs(kj._neon_oy_dogrula(tasan, jp, 4)["kanitli"], False)


class ErkenSonlar(_Hat):
    """T-I2-early, T-F6, T-I4, T-E5: terminal sonuçlar kanıtlayan aşama anahtarına bağlıdır."""

    def test_sessiz_klip_kanitlayan_asamaya_bagli_kalicidir(self):          # T-F6 + T-I2-early
        self.ses = False
        s = self.hat()
        self.assertEqual((s.durum, s.neden, self.cagrilar), (bs.Durum.KALICI, "sessiz", []))
        prob = kbh._depo_oku(self.ort(), "klip-1")["prob"]["kayit"]
        self.assertEqual((s.kanit["medya_sha256"], s.kanit["asama"], s.kanit["anahtar"]),
                         (_sha(self.mp4.read_bytes()), "prob", prob["anahtar"]))
        self.o["paket"]["dokum_cumleleri"].append({"bas": 130.0, "bit": 132.0, "metin": "Sonradan eklenen cümle"})
        tekrar = self.hat(T0 + 60)                                           # değişen döküm sessizliği diriltmez
        self.assertEqual((tekrar.durum, tekrar.neden, self.yerel.count("prob"), self.cagrilar),
                         (bs.Durum.KALICI, "sessiz", 1, []))
        self.ses = True
        self.mp4.write_bytes(b"sesli-yeni-dosya" * 300)                      # değişen medya yeniden yargılanır
        self.assertIs(self.hat(T0 + 120).durum, bs.Durum.TAMAM)

    def test_kamera_yok_kanitlayan_asamaya_bagli_kalicidir(self):          # T-I2-early
        self.gorunur = {**GORUNUR, "onay": False, "neden": "kamera_yok", "yuz_orani": 0.0}
        s = self.hat()
        self.assertEqual((s.durum, s.neden, s.kanit["asama"], self.cagrilar), (bs.Durum.KALICI, "kamera_yok", "gorunurluk", []))
        self.assertEqual(s.kanit["anahtar"], kbh._depo_oku(self.ort(), "klip-1")["gorunurluk"]["kayit"]["anahtar"])
        self.o["paket"]["dokum_cumleleri"][0]["metin"] = "Düzeltilmiş ilk cümle burada"
        self.gorunur = dict(GORUNUR)                                         # üretici artık farklı dese de çağrılmaz
        tekrar = self.hat(T0 + 60)
        self.assertEqual((tekrar.durum, tekrar.neden, self.yerel.count("gorunurluk")), (bs.Durum.KALICI, "kamera_yok", 1))

    def test_bozuk_paket_beklemedir_deneme_yazmaz(self):                    # T-I4
        for ad, boz in (("cumle yok", lambda p: p.pop("dokum_cumleleri")),
                        ("zaman metin", lambda p: p.update(klip_bitis_sn="kırk")),
                        ("ters aralik", lambda p: p.update(klip_bitis_sn=p["klip_baslangic_sn"])),
                        ("cumle bozuk", lambda p: p["dokum_cumleleri"].append({"bas": "x"}))):
            with self.subTest(ad):
                self.o["paket"] = copy.deepcopy(fx.PAKET)
                boz(self.o["paket"])
                s = self.hat()
                self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "paket_bozuk"))
        self.o["paket"] = None
        self.assertEqual(self.hat().neden, "paket_bozuk")
        self.assertEqual((self.cagrilar, self.yerel, bs.oku(self.vd)["kayitlar"]), ([], [], {}))

    def test_eksik_dosya_dort_denemede_tikanir_onarim_yeni_kimliktir(self):   # T-E5 (hat payı)
        self.mp4.unlink()
        t = T0
        for i in range(4):
            s = self.hat(t)
            self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "medya_yok"), i)
            t += 5 * 3600
        s = self.hat(t)
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "tikandi"))
        self.assertEqual([(x["clip"], x["medya"], x["asama"]) for x in bs.tikananlar(veri_dizin=self.vd, simdi=t)],
                         [("klip-1", bs.MEDYA_YOK, "al")])
        self.mp4.write_bytes(b"onarilan-dosya" * 300)                       # onarım: yeni (klip, özet) kimliği
        self.assertEqual(kbh.hat(self.o, 4.0, self.ort(t), kuru=True).neden, "sirada")

    def test_kuru_calisma_is_yapmaz_talep_almaz(self):
        s = self.hat(kuru=True)
        self.assertEqual((s.durum, s.neden, self.cagrilar, self.yerel), (bs.Durum.GECICI, "sirada", [], []))
        self.assertEqual(bs.oku(self.vd)["kayitlar"], {})


GUN = 86400
SON = T0 + 3 * GUN


class _Uygun(_Hat):
    def setUp(self):
        super().setUp()
        self.myol = self.tmp / "klipler.json"

    def u(self, kayit=None, t=T0, **ek):
        return kbh.uygunluk(self.o, kayit, ort=self.ort(t), **ek)

    def sinif(self, kayit=None, t=T0):
        return self.u(kayit, t).sinif

    def onayli(self, kalite, otomatik=False, son=SON):
        """Elle kurulan mühürlü onay kaydı (`onay_kaydi`ndan bağımsız beklenen değer)."""
        d = kalite["medya_sha256"]
        e = self.kayit({**kalite, "onay_ozeti": "oz-1"})
        e["onay"] = {"zaman": "2026-12-19T12:00:00Z", "ozet": "oz-1", "medya_sha256": d, "video_sha256": d,
                     "nesil": 1, "metin_ozeti": ko._metin_ozeti(e["metin"])}
        if otomatik:
            e["otomatik"] = e["onay"]["otomatik"] = True
        e["buyuk"] = {"oto_son_epoch": son}
        e["onay"]["muhur"] = ko.onay_muhru(e)
        return e

    def yayinda(self, e):
        d = e["onay"]["medya_sha256"]
        adlar = {r: km.uzak_ad("klip-1", r, d) for r in ko.DOSYA_ROLLERI}
        e["yayinda"] = {"zaman": "2026-12-19T13:00:00Z", "yuklenen_ozet": "oz-1", "sure": 40.0, **adlar,
                        "medya_sha256": d, "video_sha256": d, "onay_nesil": 1, "boyut": 3900,
                        "dosyalar": {a: d for a in adlar.values()}}
        return e

    def satir(self):
        return kbh.bekleyenler(self.ort()).get("klip-1")


class SinifTablosu(_Uygun):
    """T-E1: saklı durum → sınıf; ilk eşleşen satır kazanır."""

    def test_kayitsiz_klip_siradadir_karardan_sonra_onay_bekler(self):
        self.assertEqual(self.u(), ("DEGERLENDIR", "sırada", None, SON))
        kalite = self.olumlu()
        u = self.u(self.kayit(kalite))
        self.assertEqual((u.sinif, u.neden, u.kalite["karar_imza"]), ("ONAY_GEREK", "onayın gerekiyor", kalite["karar_imza"]))
        self.assertEqual(self.cagrilar, ["gemini", "codex"])            # sınıflama hiçbir şey göndermez

    def test_muhurlu_onay_hazirdir_yuklenince_yayindadir(self):
        e = self.onayli(self.olumlu())
        self.assertEqual(self.sinif(e), "HAZIR")
        self.assertEqual(self.sinif(self.yayinda(e)), "YAYINDA")

    def test_muhru_bozulan_onay_yeniden_onay_ister(self):                # düzenlenen açıklama
        e = self.onayli(self.olumlu())
        e["metin"]["baslik"] = "Başka başlık"
        self.assertEqual(self.sinif(e), "ONAY_GEREK")

    def test_baska_kararin_onayi_hazir_sayilmaz(self):
        e = self.onayli(self.olumlu())
        self.o["paket"]["dokum_cumleleri"].append({"bas": 130.0, "bit": 132.0, "metin": "Yeni düzeltilmiş cümle burada"})
        self.assertEqual(self.sinif(e), "DEGERLENDIR")                  # güncel anahtarlar için mühürlü karar yok
        self.olumlu(T0 + 60)
        self.assertEqual(self.sinif(e), "ONAY_GEREK")                   # eski kararın onayı yeni karara taşınmaz

    def test_eski_elle_onay_olumlu_karardan_sonra_onay_ister(self):      # T-X6
        kalite = self.olumlu()
        d = kalite["medya_sha256"]
        e = self.kayit(kalite)
        e["onay"] = {"zaman": "2026-12-01T10:00:00Z", "ozet": "oz-0", "video_sha256": d}   # nesil/mühür yok
        self.assertEqual(self.sinif(e), "ONAY_GEREK")
        e["yayinda"] = {"zaman": "2026-12-01T11:00:00Z", "yuklenen_ozet": "oz-0", "sure": 40.0, "video_sha256": d,
                        "mp4_1080": "klip-1.mp4", "mp4_720": "a", "mp4_540": "b", "kapak": "c"}   # yüklenmiş-bekleyen
        self.assertEqual(self.sinif(e), "ONAY_GEREK")

    def test_olumsuz_sonlar(self):
        for ad, hazirla, beklenen in (
                ("sessiz", lambda: setattr(self, "ses", False), ("SESSIZ", "videoda ses yok")),
                ("kamera", lambda: self.gorunur.update(onay=False, neden="kamera_yok"), ("REDDEDILDI", "kamera_yok"))):
            with self.subTest(ad):
                self.mp4.write_bytes(ad.encode() * 500)
                hazirla()
                self.assertEqual(self.sinif(), "DEGERLENDIR")
                self.assertIs(self.hat().durum, bs.Durum.KALICI)
                self.assertEqual(self.u()[:2], beklenen)
                self.ses, self.gorunur = True, dict(GORUNUR)

    def test_bozuk_paket_ve_eksik_dosya(self):
        self.mp4.unlink()
        self.assertEqual(self.u()[:2], ("MEDYA_YOK", "video dosyası yok/okunamıyor"))
        self.o["paket"]["klip_bitis_sn"] = "kırk"
        self.assertEqual(self.u()[:2], ("PAKET_BOZUK", "klip bilgisi bozuk, yeniden üretilmeli"))   # 4, 5'ten önce

    def test_depo_duraklamissa_bekler(self):
        with mock.patch.object(ba, "_bos_alan", lambda kok: 0):
            self.assertEqual(self.u()[:2], ("BEKLIYOR_DEPO", "depo dolu/erişilemiyor"))

    def test_hata_sonrasi_tekrar_bekler_dort_hatada_tikanir(self):
        self.yanit["inceleme"] = _hata()
        t = T0
        for i in range(4):
            self.assertEqual(self.hat(t).neden, "hata:BuyukModelHatasi")
            u = self.u(t=t + 1)
            if i < 3:
                self.assertEqual(u.sinif, "BEKLIYOR_TEKRAR")
                self.assertRegex(u.neden, r"^tekrar denenecek \d\d:\d\d \(inceleme, hata:BuyukModelHatasi\)$")
            t += 4 * 3600 + 1
        self.assertEqual(u[:2], ("TIKANDI", "4 denemede olmadı: inceleme, hata:BuyukModelHatasi"))
        self.assertEqual(self.sinif(t=t + 30 * GUN), "SURESI_DOLDU")    # 3, 8'den önce

    def test_kota_beklemesi_ayri_siniftir(self):                         # T-F4c sınıfı
        self.ayar = {**f.AYAR, "neon_gunluk_tavan": 0}
        s = self.hat()
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "butce_doldu"))
        u = self.u(t=T0 + 1)
        self.assertEqual(u.sinif, "BEKLIYOR_KOTA")
        self.assertRegex(u.neden, r"^kota bekleniyor \d\d:\d\d \(inceleme, butce_doldu\)$")

    def test_yerel_hazirlik_engeli_ozet_ve_listede(self):                # T-F4c / B7 (liste metni)
        with mock.patch.object(kk, "vekil", lambda *a, **k: bs.Sonuc.gecici("ffmpeg_yok")):
            self.assertEqual(self.hat().neden, "yerel_hazirlik")
        u = self.u(t=T0 + 1)
        self.assertEqual(u.sinif, "BEKLIYOR_TEKRAR")
        self.assertEqual((self.satir()["sinif"], self.satir()["neden"]), ("BEKLIYOR_TEKRAR", u.neden))
        self.assertIn("inceleme, yerel_hazirlik", u.neden)               # sahibin listesinde aşama ve neden okunur
        self.assertEqual(self.cagrilar, [])

    def test_ortusen_kosullarda_ilk_satir_kazanir(self):
        e = self.yayinda(self.onayli(self.olumlu(), otomatik=True))
        gec = SON + 1
        cekilmis = {**e, "otomatik_red": True}
        self.assertEqual(self.sinif(cekilmis), "SAHIP_GERI_CEKTI")       # 1 > 2
        self.assertEqual(self.u(cekilmis)[1], "sen geri çektin")
        self.assertEqual(self.sinif(e, gec), "YAYINDA")                  # 2 > 3
        bekleyen = {k: v for k, v in e.items() if k != "yayinda"}
        self.assertEqual(self.sinif(bekleyen), "HAZIR")
        self.assertEqual(self.u(bekleyen, gec)[:2], ("SURESI_DOLDU", "süresi doldu, elle bakılmalı"))   # 3 > 12
        self.assertEqual(self.sinif({**bekleyen, "otomatik_red": True}, gec), "SAHIP_GERI_CEKTI")       # 1 > 3
        self.mp4.unlink()
        self.assertEqual(self.sinif(bekleyen, gec), "SURESI_DOLDU")      # 3 > 5
        self.assertEqual(self.sinif(bekleyen), "MEDYA_YOK")
        self.o["paket"] = None
        self.assertEqual(self.sinif(bekleyen, gec), "SURESI_DOLDU")      # 3 > 4
        self.assertEqual(self.sinif(bekleyen), "PAKET_BOZUK")            # 4 > 5

    def test_elle_onay_sure_dolunca_dusmez(self):
        e = self.onayli(self.olumlu())
        self.assertEqual(self.sinif(e, SON + 1), "HAZIR")


class SonGunVeListe(_Uygun):
    def yaz(self, ogeler):
        self.myol.write_text(json.dumps(fx.manifest(ogeler)), encoding="utf-8")
        return km.oku(self.myol)

    def son(self):
        return km.oku(self.myol)["ogeler"]["klip-1"]["buyuk"]["oto_son_epoch"]

    def test_son_gun_ilk_degerlendirmede_bir_kez_yazilir(self):          # E3
        m = self.yaz({})
        u = self.u(None, manifest=m)
        self.assertEqual((u.bitis_epoch, self.son()), (SON, SON))
        self.assertEqual((m["ogeler"]["klip-1"]["buyuk"], m["rev"]), ({"oto_son_epoch": SON}, km.oku(self.myol)["rev"]))
        self.assertIs(m["ogeler"]["klip-1"]["otomatik"], True)           # kayıt otomatik akışın kalır
        km.tam_yaz(m, self.myol)                                          # eldeki kopya bayatlamadı
        self.assertEqual(self.u(km.oku(self.myol)["ogeler"]["klip-1"], T0 + GUN).bitis_epoch, SON)
        self.u(None, T0 + 2 * GUN)                                       # bayat (boş) kayıtla gelen çağıran da yenisini yazamaz
        self.assertEqual(self.son(), SON)

    def test_baskasi_yazdiysa_eldeki_kopya_bayat_kalir(self):
        m = self.yaz({})
        km.guncelle("baska", lambda e: ({"tur": "klip"}, None), yol=self.myol)
        self.u(None, manifest=m)
        with self.assertRaises(km.ManifestDegisti):
            km.tam_yaz(m, self.myol)

    def test_sure_dolunca_onarilan_dosya_ve_okunur_onay_diriltmez(self):  # T-E2, M-47
        e = self.onayli(self.olumlu(), otomatik=True)
        self.yaz({"klip-1": e})
        self.assertEqual(self.sinif(e, SON), "HAZIR")
        self.mp4.unlink()
        self.assertEqual(self.sinif(e, SON + 1), "SURESI_DOLDU")
        self.mp4.write_bytes(b"klip-baytlari" * 300)                     # onarıldı; onay hâlâ okunur
        (self.vd / "bekleyenler.json").unlink()                          # taze kopya: bekleme listesi yok
        self.assertEqual(self.sinif(e, SON + 1), "SURESI_DOLDU")
        self.assertEqual(self.sinif(e, SON + 31 * GUN), "SURESI_DOLDU")
        self.assertEqual(self.son(), SON)

    def test_sureyi_ac_tek_dirilticidir(self):                           # T-E5 (canlandırma)
        self.yaz({})
        self.assertEqual(self.sinif(None, SON + 1), "DEGERLENDIR")       # ilk değerlendirme: son gün o an yazılır
        ilk = self.son()
        self.assertEqual(self.sinif(None, ilk + 1), "SURESI_DOLDU")
        self.assertEqual(kbh.sureyi_ac("klip-1", ort=self.ort(ilk + 1)), ilk + 1 + 3 * GUN)
        self.assertEqual(self.son(), ilk + 1 + 3 * GUN)
        self.assertEqual(self.sinif(km.oku(self.myol)["ogeler"]["klip-1"], ilk + 2), "DEGERLENDIR")

    def test_her_klibe_tek_satir_ilk_zaman_korunur(self):                # T-E3
        self.u()
        self.assertEqual(self.satir(), {"sinif": "DEGERLENDIR", "neden": "sırada", "medya_sha256": _sha(self.mp4.read_bytes()),
                                        "ilk_epoch": T0, "son_epoch": T0, "bitis_epoch": SON})
        self.mp4.unlink()
        self.u(t=T0 + 60)
        veri = json.loads((self.vd / "bekleyenler.json").read_text(encoding="utf-8"))
        self.assertEqual((veri["surum"], list(veri["kayitlar"])), (2, ["klip-1"]))
        self.assertEqual({k: self.satir()[k] for k in ("sinif", "medya_sha256", "ilk_epoch", "son_epoch")},
                         {"sinif": "MEDYA_YOK", "medya_sha256": None, "ilk_epoch": T0, "son_epoch": T0 + 60})

    def test_hazir_klip_listeden_cikar_otuz_gun_gorunmeyen_satir_silinir(self):
        self.u()
        self.o["id"] = "klip-2"
        self.u(t=T0 + 60)
        self.assertEqual(sorted(kbh.bekleyenler(self.ort())), ["klip-1", "klip-2"])
        self.u(t=T0 + 30 * GUN + 1)                                      # klip-1 otuz gündür değerlendirilmedi
        self.assertEqual(sorted(kbh.bekleyenler(self.ort())), ["klip-2"])
        self.o["id"] = "klip-1"
        e = self.onayli(self.olumlu())
        self.u(self.kayit(e["kalite"]))
        self.assertEqual(self.satir()["sinif"], "ONAY_GEREK")
        self.u(e)
        self.assertIsNone(self.satir())                                  # HAZIR: bekleyen değil

    def test_eksik_dosya_tavanda_tikanir_onarim_yeni_kimliktir(self):    # T-E5 (sınıf)
        self.mp4.unlink()
        t = T0
        for _ in range(4):
            self.hat(t)
            t += 4 * 3600 + 1
        self.assertEqual(self.u(t=t)[:2], ("TIKANDI", "4 denemede olmadı: al, medya_yok"))
        self.mp4.write_bytes(b"onarildi" * 300)
        self.assertEqual(self.sinif(t=t), "DEGERLENDIR")


# ================================================================================ dilim D: onay, yükleme, ret, yeni tur
import os  # noqa: E402

import test_v4_xm as xm  # noqa: E402
import test_v4_y as ty  # noqa: E402


class _Uretim(_Uygun):
    def setUp(self):
        super().setUp()
        self.uzak = xm.SahteUzak()
        self.b_ayar = B_AYAR

    def ort(self, t=T0):
        import dataclasses
        return dataclasses.replace(super().ort(t), b_ayar=self.b_ayar, b_ayar_oku=lambda: self.b_ayar)

    def yeni(self):
        """`klip_yayin.onayla_bir`in kurduğu kayıt alanları."""
        return {"tur": "klip", "paket": "cikti/x/klip-1.json", "yayinci": "Eraycan", "oyun": "Potato Please",
                "kanal_url": "https://kick.com/eray", "sure": 40.0, "yayin_tarihi": "2026-12-18",
                "metin": copy.deepcopy(self.o["metin"]), "platformlar": {"instagram": False, "youtube": True}}

    def onayla(self, elle=True, t=T0, **ek):
        return kbh.onay_kaydi(self.o, self.yeni(), "oz-1", elle=elle, ort=self.ort(t), **ek)

    def ff(self, rol, kaynak, hedef):
        pathlib.Path(hedef).write_bytes(b"turev-" + rol.encode())

    def yukle(self, t=T0):
        return kbh.yukle(self.o, self.ff, self.uzak, sure=40.0, ort=self.ort(t))

    def disk(self):
        return km.oku(self.myol)["ogeler"].get("klip-1")

    def dsinif(self, t=T0):
        return self.sinif(self.disk(), t)

    def hazir(self, elle=True, t=T0):
        self.olumlu(t)
        s = self.onayla(elle, t)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        return self.disk()


class OnayVeYukleme(_Uretim):
    def test_onay_muhurlu_kayit_yazar_yukleme_yayina_alir(self):
        s = self.onayla()
        self.assertEqual((s.durum, s.neden, self.disk().get("onay")), (bs.Durum.GECICI, "sinif:DEGERLENDIR", None))
        kalite = self.olumlu()
        self.assertEqual(self.dsinif(), "ONAY_GEREK")
        s = self.onayla()
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        e, d = self.disk(), _sha(self.mp4.read_bytes())
        onay = e["onay"]
        self.assertEqual((onay["nesil"], onay["ozet"], onay["medya_sha256"], onay["video_sha256"]), (1, "oz-1", d, d))
        self.assertEqual(onay["muhur"], ko.onay_muhru(e))
        self.assertEqual(onay["metin_ozeti"], ko._metin_ozeti(self.o["metin"]))
        self.assertEqual(("otomatik" in onay, onay["gizli"], "otomatik" in e), (False, True, False))
        self.assertEqual((e["hesap"], e["kalite"]["onay_ozeti"], e["kalite"]["karar_imza"]),
                         ("klip", "oz-1", kalite["karar_imza"]))
        self.assertEqual((e["buyuk"]["oto_son_epoch"], e["yayinci"], e["platformlar"]),
                         (SON, "Eraycan", {"instagram": False, "youtube": True}))
        self.assertNotIn("elle_kurtarma", e["kalite"])
        self.assertEqual(self.dsinif(), "HAZIR")
        s = self.yukle()
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        e = self.disk()
        self.assertEqual((e["yayinda"]["boyut"], e["yayinda"]["yuklenen_ozet"], e["yayinda"]["onay_nesil"]),
                         (len(self.mp4.read_bytes()), "oz-1", 1))
        self.assertEqual(ko.yayin_gecerli(e, B_AYAR, T0), ko.Karar(True, ""))
        self.assertEqual(self.uzak.son_adlar(), sorted(km.uzak_ad("klip-1", r, s_) for r, s_ in (
            ("mp4_1080", d), *((r, _sha(b"turev-" + r.encode())) for r in ko.DOSYA_ROLLERI[1:]))))
        self.assertEqual(self.dsinif(), "YAYINDA")
        self.assertEqual(self.cagrilar, ["gemini", "codex"])              # onay ve yükleme model çağırmaz

    def test_onayli_klibin_ikinci_onayi_nesil_artirmaz(self):
        self.hazir()
        once = self.disk()
        s = self.onayla()
        self.assertEqual((s.durum, s.neden, self.disk()), (bs.Durum.GECICI, "sinif:HAZIR", once))

    def test_geri_cekilen_klibi_yalniz_elle_onay_geri_getirir_baglantilar_korunur(self):
        self.hazir()

        def cek(e):
            e.pop("onay")
            e.update(otomatik_red=True, youtube="https://youtu.be/x", baglanti={"ham_sha256": "r" * 64})
            return e, None
        km.guncelle("klip-1", cek, yol=self.myol)
        s = self.onayla(elle=False)
        self.assertEqual((s.neden, "onay" in self.disk()), ("sinif:SAHIP_GERI_CEKTI", False))
        s = self.onayla(elle=True)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        e = self.disk()
        self.assertEqual((e["onay"]["nesil"], e.get("youtube"), e["buyuk"]["eski_baglanti"], e["baglanti"], "otomatik_red" in e),
                         (2, None, [{"alan": "youtube", "url": "https://youtu.be/x", "nesil": None}],
                          {"ham_sha256": "r" * 64}, False))   # nesil geri sarmaz; eski nesil bağlantısı yalnız geçmişte (B07/O2)
        self.assertEqual(e["onay"]["muhur"], ko.onay_muhru(e))

    def test_her_yeni_onay_yeni_nesildir(self):
        e = self.hazir()
        km.guncelle("klip-1", lambda k: ({**k, "metin": {**k["metin"], "baslik": "Yeni başlık"}}, None), yol=self.myol)
        self.assertEqual(self.dsinif(), "ONAY_GEREK")                   # mühür bozuldu
        self.o["metin"]["baslik"] = "Yeni başlık"
        self.assertIs(self.onayla().durum, bs.Durum.TAMAM)
        y = self.disk()
        self.assertEqual((y["onay"]["nesil"], y["metin"]["baslik"]), (e["onay"]["nesil"] + 1, "Yeni başlık"))
        self.assertEqual(y["onay"]["muhur"], ko.onay_muhru(y))

    def test_otomatik_onay_gizlidir_sure_dolunca_yazilmaz_elle_onay_yazilir(self):
        self.olumlu()
        self.assertEqual(self.sinif(None), "ONAY_GEREK")                  # son gün ilk değerlendirmede yazıldı
        s = self.onayla(elle=False, t=SON + 1)
        self.assertEqual((s.neden, "onay" in self.disk()), ("sinif:SURESI_DOLDU", False))
        self.assertIs(self.onayla(elle=False).durum, bs.Durum.TAMAM)
        e = self.disk()
        self.assertEqual((e["onay"]["otomatik"], e["onay"]["gizli"], e["otomatik"]), (True, True, True))
        self.assertEqual(self.dsinif(SON + 1), "SURESI_DOLDU")
        self.assertEqual(self.yukle(SON + 1).neden, "sinif:SURESI_DOLDU")
        self.assertIs(self.onayla(elle=True, t=SON + 1).durum, bs.Durum.TAMAM)
        e = self.disk()
        self.assertEqual((e["onay"]["nesil"], "otomatik" in e["onay"], e["buyuk"]["oto_son_epoch"]), (2, False, SON))
        self.assertEqual(self.dsinif(SON + 1), "HAZIR")

    def test_sureyi_ac_yeniden_muhurler_baska_yazici_son_gunu_degistiremez(self):      # B2 / T-E3
        self.hazir(elle=False)
        self.assertEqual(ko.yayin_gecerli(self.yayinda(copy.deepcopy(self.disk())), B_AYAR, SON + 1).neden,
                         "oto_suresi")
        # hiçbir başka yazıcı son günü değiştirmez: sınıflama, onay denemesi, yükleme denemesi, ret
        self.dsinif(SON + 1)
        self.onayla(elle=False, t=SON + 1)
        self.yukle(SON + 1)
        kbh.red_yaz(self.o, kbh.kalite(self.o, ort=self.ort(SON + 1)), ort=self.ort(SON + 1))
        e = self.disk()
        self.assertEqual((e["buyuk"]["oto_son_epoch"], e["onay"]["nesil"]), (SON, 1))
        yeni = kbh.sureyi_ac("klip-1", ort=self.ort(SON + 1))
        self.assertEqual(yeni, SON + 1 + 3 * GUN)
        e = self.disk()
        self.assertEqual((e["buyuk"]["oto_son_epoch"], e["onay"]["nesil"], e["onay"]["muhur"]),
                         (yeni, 1, ko.onay_muhru(e)))
        self.assertEqual(e["onay"]["metin_ozeti"], ko._metin_ozeti(e["metin"]))
        self.assertEqual(self.dsinif(SON + 1), "HAZIR")
        self.assertIs(self.yukle(SON + 1).durum, bs.Durum.TAMAM)

    def test_ortam_degiskeni_uretici_yazicilari_reddeder(self):                        # T-Y3 (üretici)
        self.hazir()
        once = self.disk()
        for deger, b_ayar in (("0", B_AYAR), ("1", {**B_AYAR, "buyuk_model": {"komixi_etkin": False}}),
                              ("", None)):
            with self.subTest(ortam=deger), mock.patch.dict(os.environ, {"BUYUK_MODEL_KOMIXI": deger}):
                self.b_ayar = b_ayar
                for s in (self.onayla(), self.yukle()):
                    self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "mod_uyusmazligi"))
                self.assertEqual((self.disk(), self.uzak.gonderimler), (once, []))
        self.b_ayar = B_AYAR
        self.assertEqual([(x["olay"], x["islem"]) for x in kbh.olaylar(self.ort())],
                         [("mod_uyusmazligi", "onay_kaydi"), ("mod_uyusmazligi", "yukle")] * 3)
        self.assertIs(self.yukle().durum, bs.Durum.TAMAM)

    def test_onaydan_sonra_degisen_dosya_yuklenmez(self):                              # T-M6
        self.hazir()
        self.mp4.write_bytes(b"baska-baytlar" * 300)
        s = self.yukle()
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "sinif:DEGERLENDIR"))
        self.assertEqual((self.uzak.gonderimler, "yayinda" in self.disk()), ([], False))
        s = self.onayla()                                                 # eski karar yeni baytlara onay yazdırmaz
        self.assertEqual((s.neden, self.disk()["onay"]["nesil"]), ("sinif:DEGERLENDIR", 1))

    def test_karari_degisen_klip_yeni_onaya_kadar_yuklenmez(self):
        self.hazir()
        self.o["paket"]["dokum_cumleleri"][0]["metin"] += " (düzeltildi)"
        s = self.yukle()
        self.assertEqual((s.neden, self.uzak.gonderimler, self.cagrilar), ("sinif:DEGERLENDIR", [], ["gemini", "codex"]))

    def test_yuklemeden_hemen_once_degisen_dosya_tamamlanmaz(self):                    # M6: tamamlama anındaki canlı dosya
        self.hazir()

        def ff(rol, kaynak, hedef):
            self.ff(rol, kaynak, hedef)
            self.mp4.write_bytes(b"baska-baytlar" * 300)
        s = kbh.yukle(self.o, ff, self.uzak, sure=40.0, ort=self.ort())
        self.assertEqual((s.durum, s.neden, "yayinda" in self.disk()), (bs.Durum.GECICI, "canli_degisti", False))

    def test_ret_yalniz_kanitla_yazilir(self):                                         # F6
        self.yanit["inceleme"] = _hata()
        k = kbh.kalite(self.o, ort=self.ort())
        self.assertEqual((k["onay"], k["gecici"], k["neden"]), (False, True, "hata:BuyukModelHatasi"))
        self.assertFalse(kbh.red_yaz(self.o, k, ort=self.ort()))
        self.assertNotIn("otomatik_red", self.disk() or {})
        self.ses = False
        self.mp4.write_bytes(b"sessiz-baytlar" * 300)
        k = kbh.kalite(self.o, ort=self.ort())
        self.assertEqual((k["onay"], k.get("gecici"), k["neden"], self.o["_kalite"]), (False, None, "sessiz", k))
        import datetime as dt
        import klip_sosyal as ks

        class _Donuk(dt.datetime):                   # heyet-1 C02: beklenen zaman testin kendisinden gelir
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 20, 8, 15, 30, tzinfo=tz)
        with mock.patch.object(ks, "datetime", _Donuk):
            self.assertTrue(kbh.red_yaz(self.o, k, otomatik=True, ort=self.ort()))
        e = self.disk()
        self.assertEqual(e["otomatik_red"], {"zaman": "2026-12-20T08:15:30Z", "neden": "sessiz",
                                             "medya_sha256": k["medya_sha256"], "asama": "prob",
                                             "anahtar": k["asamalar"][-1]["anahtar"]})
        self.assertEqual((e["kalite"]["karar_imza"], e["otomatik"], "onay" in e), (k["karar_imza"], True, False))
        self.assertEqual(self.dsinif(), "SESSIZ")
        for eksik in ("medya_sha256", "karar_imza", "asamalar"):
            with self.subTest(eksik=eksik):
                self.assertFalse(kbh.red_yaz(self.o, {a: v for a, v in k.items() if a != eksik}, ort=self.ort()))

    def test_ret_sahibin_geri_cekmesini_ve_onayini_ezmez(self):
        self.hazir()
        self.ses = False
        ret = {**self.disk()["kalite"], "onay": False, "neden": "sessiz"}
        self.assertFalse(kbh.red_yaz(self.o, ret, ort=self.ort()))        # olumlu karara bağlı onay duruyor: ret yazılmaz
        self.assertIn("onay", self.disk())
        km.guncelle("klip-1", lambda e: ({**e, "otomatik_red": True}, None), yol=self.myol)
        self.mp4.write_bytes(b"sessiz-baytlar" * 300)
        k = kbh.kalite(self.o, ort=self.ort())
        self.assertEqual((k["onay"], k["neden"]), (False, "sessiz"))
        self.assertFalse(kbh.red_yaz(self.o, k, ort=self.ort()))
        self.assertIs(self.disk()["otomatik_red"], True)

    def test_kalite_olumlu_karari_sozluk_olarak_verir(self):
        k = kbh.kalite(self.o, {"ayar": {}}, 9.5, ort=self.ort())         # çağıranın eşiği değil, işlenmiş eşik
        self.assertEqual((k["onay"], k["neden"], k["esikler"]["juri_min_puan"], k["kural"]),
                         (True, "kanitli_juri", 4.0, kbh.KURAL))
        self.assertIs(self.o["_kalite"], k)

    def test_kurtarma_yok_iki_komutu_soyler(self):                                     # T-Y4 (ileti)
        m = kbh.kurtarma_yok(self.o)
        for parca in ("klip-1", "kurtarma yok", "yeniden-degerlendir klip-1", "onayla klip-1"):
            self.assertIn(parca, m)


class YeniTur(_Uretim):
    def asamalar(self):
        return json.loads((self.vd / "asamalar" / "klip-1.json").read_text(encoding="utf-8"))

    def test_yeni_tur_once_asama_sonuclarini_arsivler(self):                           # B5 / T-F8b
        self.olumlu()
        ilk = self.asamalar()
        self.assertEqual(({k["tur"] for k in ilk["kayitlar"].values()}, sorted(ilk["kayitlar"])),
                         ({0}, ["gorunurluk", "inceleme", "juri_astra", "prob"]))
        with mock.patch.object(bs, "yeni_tur", side_effect=OSError("çöktü")), self.assertRaises(OSError):
            kbh.yeni_tur("klip-1", "sahip istedi", ort=self.ort())
        yarim = self.asamalar()
        self.assertEqual((yarim["kayitlar"], yarim["arsiv"]), ({}, {"1": ilk["kayitlar"]}))   # önce arşiv
        self.assertEqual(kbh.yeni_tur("klip-1", "sahip istedi", ort=self.ort()), 1)
        self.assertEqual(self.asamalar()["arsiv"], {"1": ilk["kayitlar"]})    # yinelenen arşiv boşla ezilmez
        self.assertEqual(self.dsinif(), "DEGERLENDIR")
        self.olumlu()
        self.assertEqual(self.cagrilar, ["gemini", "codex"] * 2)          # yeni turda yeniden değerlendirildi
        son = self.asamalar()
        self.assertEqual(({k["tur"] for k in son["kayitlar"].values()}, son["arsiv"]), ({1}, {"1": ilk["kayitlar"]}))
        self.assertEqual([g["tur"] for g in bs.oku(self.vd)["gecmis"]], [1])
        self.assertEqual({g["tur"] for g in bs.oku(self.vd)["gonderimler"].values()}, {1})

    def test_tikanan_klibi_yeni_tur_serbest_birakir(self):
        self.yanit["inceleme"] = _hata()
        t = T0
        for _ in range(4):
            self.hat(t)
            t += 5 * 3600
        self.assertEqual(self.sinif(None, t), "TIKANDI")
        self.assertEqual(kbh.yeni_tur("klip-1", "serbest bırak", ort=self.ort(t)), 1)
        self.assertEqual(self.sinif(None, t), "DEGERLENDIR")

    def test_canli_talep_varken_yeni_tur_arsivlemez(self):
        self.olumlu()
        once = self.asamalar()
        kimlik = bs.Kimlik("klip-1", _sha(self.mp4.read_bytes()), "inceleme", kbh.KURAL_AD)
        self.assertTrue(bs.deneme_al(kimlik, veri_dizin=self.vd, simdi=T0).var)
        self.assertIsNone(kbh.yeni_tur("klip-1", "erken", ort=self.ort()))
        self.assertEqual(self.asamalar(), once)


class HatKaydiYayin(ty.Y1Yayin):
    """T-Y1: hattın ÜRETTİĞİ kayıt (hat → onay_kaydi → yukle) gerçek seçici, zamanlanmış koşu ve elle komutla."""

    def uret(self, elle):
        h = _Uretim()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.h = h
        h.olumlu(fx.SIMDI)
        self.assertIs(h.onayla(elle, fx.SIMDI).durum, bs.Durum.TAMAM)
        self.assertIs(h.yukle(fx.SIMDI).durum, bs.Durum.TAMAM)
        e = h.disk()
        self.klip_yaz({"klip-1": e})
        ag = ty.GovdeAg()
        ag.indir = lambda url, azami=None: h.mp4.read_bytes()
        return e, ag

    def test_hat_kaydi_adaydir(self):
        e, _ = self.uret(elle=False)
        self.assertEqual(ko.yayin_gecerli(e, ty.ACIK, fx.SIMDI), ko.Karar(True, ""))
        self.assertEqual([a["id"] for a in ty.ks.adaylar(fx.manifest({"klip-1": e}), None)], ["klip-1"])

    def test_yalniz_anahtar_acik_otomatik_gonderim_sifir(self):
        _, ag = self.uret(elle=False)
        g, hata, _ = self.kos(ag, self.ayarlar(otomatik_gizli=False))
        self.assertEqual((g, hata, ag.govdeler, self.kayitlar()), (0, [], [], {}))

    def test_gizli_otomasyon_acik_tek_gizli_short_instagram_sifir(self):
        _, ag = self.uret(elle=False)
        g, hata, _ = self.kos(ag, self.ayarlar(otomatik_gizli=True), gizli_yuklenen=[])
        self.assertEqual((g, hata, ag.gizlilikler(), ag.instagram_cagrilari()), (1, [], ["private"], []))
        self.assertEqual(list(self.kayitlar()), ["klip-1|klip|youtube|short"])

    def test_zamanlanmis_cevrimdisi_kosu_ve_elle_komut(self):
        _, ag = self.uret(elle=True)
        self.kos(ag, self.ayarlar(otomatik_gizli=True, instagram=False), klip_yalniz=set())
        self.assertEqual((ag.govdeler, self.kayitlar()), ([], {}))
        self.kos(ag, self.ayarlar(otomatik_gizli=True, instagram=False), klip_yalniz={"klip-1"})
        self.assertEqual((len(ag.govdeler), list(self.kayitlar())), (1, ["klip-1|klip|youtube|short"]))

    def test_gonderimden_once_baytlar_dogrulanir_ve_boyut_yazilir(self):               # B1 (yazıcı payı)
        e, ag = self.uret(elle=True)
        self.assertEqual((e["yayinda"]["boyut"], e["yayinda"]["yuklenen_ozet"], e["onay"]["metin_ozeti"]),
                         (len(self.h.mp4.read_bytes()), e["onay"]["ozet"], ko._metin_ozeti(e["metin"])))
        ag.indir = lambda url, azami=None: b"baska-baytlar"
        self.kos(ag, self.ayarlar(otomatik_gizli=True, instagram=False), klip_yalniz={"klip-1"})
        self.assertEqual(ag.govdeler, [])
        ag.indir = lambda url, azami=None: self.h.mp4.read_bytes()
        self.kos(ag, self.ayarlar(otomatik_gizli=True, instagram=False), klip_yalniz={"klip-1"})
        self.assertEqual(len(ag.govdeler), 1)


for _ad in dir(ty.Y1Yayin):                       # taşınan sınıfın kendi testleri burada ikinci kez koşmaz
    if _ad.startswith("test_") and _ad not in HatKaydiYayin.__dict__:
        setattr(HatKaydiYayin, _ad, None)


class HamVeSonDosya(_Uretim):
    """Render erken dalları: ham R'nin incelemesi, R → F kenarı (M8, M9) ve yoldan jüri girişi."""

    SON = b"son-klip-baytlari" * 300

    def setUp(self):
        super().setUp()
        self.ham = self.dosya("ham_klip.mp4", b"HAM-KESIM" * 400)
        self.gecici = self.dosya("cikti.mp4", self.SON)
        self.mp4.unlink()                                      # render henüz son dosyayı yerleştirmedi

    def incele(self, t=T0):
        return kbh.ham_incele(self.ham, {"oyun": "Potato Please"}, self.o["paket"], "klip-1", son_dosya=False,
                              ort=self.ort(t))

    def bagla(self, kanitli=True, kontrol=None, t=T0):
        return kbh.son_dosya_bagla(self.gecici, self.mp4, "klip-1",
                                   kontrol or (lambda yol: {"kanitli": kanitli, "neden": None if kanitli else "espri_kesildi"}),
                                   ort=self.ort(t))

    def inceleme_ozeti(self, kalite):
        return next(a for a in kalite["asamalar"] if a["asama"] == "inceleme")["medya_sha256"]

    def test_ham_inceleme_hamin_vekilinde_bir_kez_yapilir(self):
        s = self.incele()
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual((s.deger["juri_oyu"]["puan"], s.deger["baslik"]), (8, "Bıçağı soydu"))
        self.assertEqual((self.cagrilar, self.yerel), (["gemini"], ["prob", "vekil"]))
        self.assertEqual(self.incele(T0 + 5).deger, s.deger)
        self.assertEqual(self.cagrilar, ["gemini"])            # F8: aynı ham, aynı döküm → saklı inceleme

    def test_ham_inceleme_iki_kenarla_son_dosyada_kabul_edilir(self):                  # T-M9-raw
        self.incele()
        s = self.bagla()
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        r, d = _sha(self.ham.read_bytes()), _sha(self.SON)
        self.assertEqual(s.deger["baglanti"], {"ham_sha256": r, "mp4_sha256": d, "kanitli": True, "neden": None})
        self.assertEqual(self.mp4.read_bytes(), self.SON)
        kalite = self.olumlu()
        self.assertEqual(self.cagrilar, ["gemini", "codex"])   # son dosya için ikinci inceleme gönderilmedi
        self.assertEqual((self.inceleme_ozeti(kalite), kalite["medya_sha256"]), (r, d))
        self.assertIs(self.onayla().durum, bs.Durum.TAMAM)
        e = self.disk()
        self.assertEqual({a: e["baglanti"][a] for a in ("ham_sha256", "mp4_sha256", "kanitli")},
                         {"ham_sha256": r, "mp4_sha256": d, "kanitli": True})
        self.assertEqual(self.dsinif(), "HAZIR")               # okuyucu iki kenarla kabul ediyor
        e["yayinda"] = {"medya_sha256": d, "video_sha256": d}      # okuyucunun 3. basamağını geçecek kadar
        e["baglanti"]["kanitli"] = False
        self.assertEqual(ko._degerlendir(e, B_AYAR, T0), "inceleme_bagi")

    def test_ham_inceleme_sessizlik_kurgusundan_sonra_da_son_dosyada_kabul_edilir(self):   # P2-5
        """Render writes `video.kurgu` AFTER the raw review. The raw record watched R on R's own (raw) clock, its vote
        is in absolute source seconds, and the jury stage re-checks it on F's edited clock; so the edit map must not
        invalidate the R -> F reuse (it did: a second Neon review per edited clip)."""
        self.incele()
        self.bagla()
        self.o["paket"]["video"] = {"kurgu": {"korunan_araliklar": [[0.0, 30.0], [32.0, 40.0]], "cikarilan_sn": 2.0}}
        kalite = self.olumlu()
        self.assertEqual(self.cagrilar, ["gemini", "codex"])
        self.assertEqual(self.inceleme_ozeti(kalite), _sha(self.ham.read_bytes()))

    def test_raw_review_cannot_approve_cut_punchline(self):
        self.incele()
        self.bagla()
        self.o['paket']['video'] = {'kurgu': {'korunan_araliklar': [[0, 20], [22, 40]], 'cikarilan_sn': 2.0}}
        s = self.hat()
        self.assertIs(s.durum, bs.Durum.KALICI, s)
        self.assertEqual(s.neden, 'espri_kurguda_kesildi')
        self.assertEqual(self.cagrilar, ['gemini'])  # lost first-seat evidence cannot trigger a second-seat send

    def test_kenarsiz_ya_da_kanitsiz_ham_inceleme_son_dosyada_yinelenir(self):         # T-M9-raw (ret satırları)
        for ad, yerlestir in (("kenar yok", lambda: self.mp4.write_bytes(self.SON)),
                              ("kanıtsız kenar", lambda: self.bagla(kanitli=False)),
                              ("başka son dosya", lambda: (self.bagla(), self.mp4.write_bytes(b"baska-son" * 300)))):
            with self.subTest(ad):
                self.incele()
                yerlestir()
                kalite = self.olumlu()
                self.assertEqual(self.cagrilar, ["gemini", "gemini", "codex"])
                self.assertEqual(self.inceleme_ozeti(kalite), kalite["medya_sha256"])
                self.assertNotIn("baglanti", kalite)
                self.cagrilar.clear()
                self.mp4.unlink()
                self.gecici.write_bytes(self.SON)
                kbh.yeni_tur("klip-1", "test", ort=self.ort())

    def test_duzeltilen_dokum_ham_incelemeyi_gecersiz_kilar(self):                     # I2
        self.incele()
        self.bagla()
        self.o["paket"]["dokum_cumleleri"].append({"bas": 130.0, "bit": 132.0, "metin": "Yeni düzeltilmiş cümle burada"})
        kalite = self.olumlu()
        self.assertEqual(self.cagrilar, ["gemini", "gemini", "codex"])
        self.assertEqual(self.inceleme_ozeti(kalite), kalite["medya_sha256"])

    def test_kenar_anlik_goruntunun_ozetini_tasir_sonradan_degisen_dosya_yerlesmez(self):   # T-M8, M-24
        self.incele()
        self.mp4.write_bytes(b"eski-render" * 300)             # önceki render hedefte duruyor
        gorulen = []

        def kontrol(yol):
            gorulen.append((pathlib.Path(yol) != self.gecici, pathlib.Path(yol).read_bytes() == self.SON))
            self.gecici.write_bytes(b"sonradan-degisen" * 300)  # kanıt denetiminden sonra takas (A1)
            return {"kanitli": True, "neden": None}
        s = self.bagla(kontrol=kontrol)
        self.assertEqual(gorulen, [(True, True)])              # denetim geçici yolda değil, anlık görüntüde
        self.assertEqual(s.deger["baglanti"]["mp4_sha256"], _sha(self.SON))
        self.assertEqual(self.mp4.read_bytes(), self.SON)      # yerleşen baytlar denetlenen baytlar

    def test_ham_incelemesi_olmayan_render_kenarsiz_yerlesir(self):
        s = self.bagla()
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual((s.deger["baglanti"], s.deger["kontrol"]["kanitli"]), (None, True))
        self.assertEqual(self.mp4.read_bytes(), self.SON)

    def test_okunamayan_gecici_dosya_yerlesmez_kenar_yazmaz(self):                     # M5
        self.incele()
        self.gecici.unlink()
        s = self.bagla()
        self.assertIs(s.durum, bs.Durum.GECICI)
        self.assertNotEqual(s.neden, "yazilmadi")
        self.assertFalse(self.mp4.exists())
        self.assertNotIn("baglanti", kbh._depo_oku(self.ort(), "klip-1"))

    def test_juri_yoldan_tek_giristen_hatti_kosar(self):
        self.mp4.write_bytes(self.SON)
        j = kbh.juri(self.o["paket"], self.mp4, "klip-1", ort=self.ort())
        self.assertEqual((j["onay"], j["kural"], j["medya_sha256"], sorted(j["koltuklar"])),
                         (True, kbh.KURAL, _sha(self.SON), ["astra", "neon"]))
        self.mp4.unlink()
        j = kbh.juri(self.o["paket"], self.mp4, "klip-1", ort=self.ort(T0 + 5))
        self.assertEqual((j["onay"], j["gecici"], j["kural"]), (False, True, kbh.KURAL))


class AdayVeHak(_Uretim):
    """E1 kapısı: seçici ve onarım/yedek döngüleri önce `uygunluk`a sorar; yeniden inceleme payı tur başına sınırlıdır."""

    def a(self, kayit=None, t=T0, **ek):
        return kbh.aday(self.o, kayit, ort=self.ort(t), **ek)

    def test_sirada_ve_onay_bekleyen_klip_adaydir(self):
        self.assertIs(self.a(), True)
        self.assertNotIn("_oncelik", self.o)
        self.assertEqual(self.o["_sinif"], "DEGERLENDIR")
        e = self.kayit(self.olumlu())
        self.assertIs(self.a(e), True)                                   # seçici onayı yazacak
        self.assertEqual(self.o["_sinif"], "ONAY_GEREK")                 # seçici tazelik süzgecini buna göre atlar
        self.assertIs(self.a(e, yeniden=True), False)                    # inceleme zaten var: yeniden izletilmez
        self.assertEqual(self.satir()["sinif"], "ONAY_GEREK")

    def test_reddedilen_geri_cekilen_ve_suresi_dolan_klip_aday_degildir(self):
        self.yanit["astra"] = {**IKINCI, "onay": False, "puan": 1}
        self.yanit["kopru"] = {**IKINCI, "onay": False, "puan": 1}
        s = self.hat()
        self.assertIs(s.durum, bs.Durum.KALICI)
        self.cagrilar.clear()
        for ad, kayit, t, sinif in (("ret", None, T0, "REDDEDILDI"),
                                    ("geri cekme", {"tur": "klip", "otomatik_red": True}, T0, "SAHIP_GERI_CEKTI"),
                                    ("sure", {"tur": "klip", "buyuk": {"oto_son_epoch": T0 - 1}}, T0, "SURESI_DOLDU")):
            with self.subTest(ad):
                self.assertIs(self.a(kayit, t), False)
                self.assertIs(self.a(kayit, t, yeniden=True), False)
                self.assertEqual(self.satir()["sinif"], sinif)
        self.assertEqual(self.cagrilar, [])

    def test_eski_karari_olan_klip_yedek_payindan_incelenir(self):
        for ad, kayit, ek in (("eski kalite", {"tur": "klip", "kalite": {"onay": True, "puan": 6}}, {}),
                              ("eski onay", {"tur": "klip", "onay": {"ozet": "x", "zaman": "z"}}, {}),
                              ("onarim dongusu", None, {"yeniden": True})):
            with self.subTest(ad):
                self.o.pop("_oncelik", None)
                self.assertIs(self.a(kayit, **ek), True)
                self.assertEqual(self.o.get("_oncelik"), "backfill")

    def test_yeniden_inceleme_tur_basina_uc_kliple_sinirlidir(self):
        sayac = {}
        yeni = {"id": "yeni"}
        eski = [{"id": f"e{i}", "_oncelik": "backfill"} for i in range(4)]
        self.assertEqual([kbh.yeniden_hak(o, sayac, ort=self.ort()) for o in eski], [True, True, True, False])
        self.assertIs(kbh.yeniden_hak(yeni, sayac, ort=self.ort()), True)          # yeni klip paya sayılmaz
        self.b_ayar = {**B_AYAR, "klip": {**B_AYAR["klip"], "goc_yeniden_inceleme_azami": 1}}
        self.assertEqual([kbh.yeniden_hak(o, {}, ort=self.ort()) for o in eski[:1]], [True])
        sayac = {}
        self.assertEqual([kbh.yeniden_hak(o, sayac, ort=self.ort()) for o in eski[:2]], [True, False])

    def test_yedek_onceligi_model_cagrisina_ulasir(self):
        gercek, gorulen = bm.cagir, []

        def cagir(*a, **kw):
            gorulen.append(kw.get("oncelik"))
            return gercek(*a, **kw)
        self.o["_oncelik"] = "backfill"
        with mock.patch.object(bm, "cagir", cagir):
            self.olumlu()
        self.assertEqual(set(gorulen), {"backfill"})
        gorulen.clear()
        self.ham = self.dosya("ham2.mp4", b"HAM-2" * 500)
        with mock.patch.object(bm, "cagir", cagir):
            s = kbh.ham_incele(self.ham, {"oyun": "Potato Please"}, self.o["paket"], "klip-9", oncelik="backfill",
                               son_dosya=False, ort=self.ort())
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual(set(gorulen), {"backfill"})

    def test_kimlik_paket_ve_medya_yolunda_aynidir(self):
        self.assertEqual(kbh.kimlik(pathlib.Path("cikti/2026-12-18-eray/klip-1.mp4")), "2026-12-18-eray-klip-1")
        self.assertEqual(kbh.kimlik(pathlib.Path("cikti/2026-12-18-eray/klip-1.json")), "2026-12-18-eray-klip-1")

    def test_kimliksiz_juri_cagrisi_reddedilir(self):
        k = kbh.juri(self.o["paket"], self.mp4, None, ort=self.ort())
        self.assertEqual((k["onay"], k["gecici"], k["neden"]), (False, True, "klip_kimligi_yok"))
        self.assertEqual((self.cagrilar, list(self.vd.glob("asamalar/*"))), ([], []))

# ================================================================================ dilim G: depo temizliği (§3.6)
GEC = T0 + 15 * GUN                                                      # saklama süresi (14 gün) dolmuş an


class Temizlik(_Uygun):
    def girdi(self, ad, t=T0):
        return ba.al(self.dosya(ad + ".mp4", ad.encode() * 300), kok=self.depo, simdi=t).deger.sha256

    def var(self, sha):
        return ba._girdi_yolu(self.depo, sha).exists()

    def yaz(self, ogeler):
        self.myol.write_text(json.dumps(fx.manifest(ogeler)), encoding="utf-8")

    def temizle(self, t=GEC):
        return kbh.temizlik(self.ort(t))

    def test_yalniz_referanssiz_eski_girdi_silinir(self):
        a, b, taze = self.girdi("a"), self.girdi("b"), self.girdi("taze", GEC - GUN)
        self.yaz({"klip-a": {"tur": "klip", "kalite": {"medya_sha256": a}}})
        r = self.temizle()
        self.assertEqual((r["atlandi"], self.var(a), self.var(b), self.var(taze)), (False, True, False, True))

    def test_yayinlanan_ve_geri_cekilen_kayit_ozet_tutmaz(self):
        a, b, c = self.girdi("a"), self.girdi("b"), self.girdi("c")
        self.yaz({"yayinda": {"tur": "klip", "youtube": "https://youtu.be/x", "onay": {"medya_sha256": a}},
                  "cekilen": {"tur": "klip", "otomatik_red": True, "kalite": {"medya_sha256": b}},
                  "bekleyen": {"tur": "klip", "onay": {"video_sha256": c}}})
        self.temizle()
        self.assertEqual([self.var(x) for x in (a, b, c)], [False, False, True])

    def test_bekleme_satiri_ozet_tutar(self):
        self.u()                                                         # satır + anlık kopya; kayıtta özet yok
        d = _sha(self.mp4.read_bytes())
        self.assertEqual((self.satir()["medya_sha256"], self.var(d)), (d, True))
        self.assertIs(self.temizle()["atlandi"], False)
        self.assertTrue(self.var(d))

    def test_deneme_kaydi_ozet_tutar_yayinlanan_klibinki_tutmaz(self):
        self.yanit["inceleme"] = _hata()
        self.hat()
        d = _sha(self.mp4.read_bytes())
        self.yaz({"baska": {"tur": "klip"}})
        self.temizle()
        self.assertTrue(self.var(d))
        self.yaz({"klip-1": {"tur": "klip", "youtube": "https://youtu.be/x"}})
        self.temizle()
        self.assertFalse(self.var(d))

    def test_kanit_yoksa_hicbir_sey_silinmez_neden_yazilir(self):        # §3.6: None = silme yok
        b = self.girdi("b")
        dolu = json.dumps(fx.manifest({"k": {"tur": "klip"}}))
        for ad, manifest, liste, deneme, neden in (
                ("manifest yok", None, None, None, "manifest_bos"),
                ("manifest bozuk", "{", None, None, "manifest_okunamadi"),
                ("liste bozuk", dolu, "{", None, "bekleyen_listesi_okunamadi"),
                ("deneme deposu bozuk", dolu, None, "{", "deneme_deposu_kapali")):
            with self.subTest(ad):
                for yol, icerik in ((self.myol, manifest), (self.vd / "bekleyenler.json", liste),
                                    (self.vd / "denemeler.json", deneme)):
                    yol.unlink(missing_ok=True)
                    if icerik is not None:
                        yol.parent.mkdir(parents=True, exist_ok=True)
                        yol.write_text(icerik, encoding="utf-8")
                r = self.temizle()
                self.assertEqual((r["atlandi"], r["neden"], self.var(b)), (True, neden, True))
                self.assertEqual(kbh.son_temizlik(self.ort())["neden"], neden)

    def test_son_rapor_ozet_icin_saklanir(self):
        a, b = self.girdi("a"), self.girdi("b")
        self.yaz({"klip-a": {"tur": "klip", "kalite": {"medya_sha256": a}}})
        self.temizle()
        self.assertEqual(kbh.son_temizlik(self.ort()),
                         {"epoch": GEC, "atlandi": False, "neden": None, "silinen": 1, "silinen_bayt": 300,
                          "hata": [], "referans": 1})
        self.assertIsNone(kbh.son_temizlik(kbh.Ortam(**{**self.ort().__dict__, "veri_dizin": self.tmp / "yok"})))

# ================================================================================ dilim H: günlük özet (§3.11, T-E4)
import dataclasses  # noqa: E402
import datetime  # noqa: E402

import gunluk_ozet as go  # noqa: E402

KOTA_NEDEN = "kota bekleniyor 14:00 (inceleme, butce_doldu)"


def _satir(sinif, neden, ilk=T0, medya="a" * 64):
    return {"sinif": sinif, "neden": neden, "medya_sha256": medya, "ilk_epoch": ilk, "son_epoch": T0, "bitis_epoch": SON}


class Ozet(_Uygun):
    """T-E4: günlük özetin büyük mod satırları ve sayıları (R10: her bekleme bir kez sayılır)."""

    SATIRLAR = {"k1": _satir("ONAY_GEREK", "onayın gerekiyor", T0 - 5), "k2": _satir("ONAY_GEREK", "onayın gerekiyor"),
                "k3": _satir("BEKLIYOR_KOTA", KOTA_NEDEN), "k4": _satir("TIKANDI", "4 denemede olmadı: al, medya_yok"),
                "k5": _satir("SURESI_DOLDU", "süresi doldu, elle bakılmalı"),
                "k6": _satir("MEDYA_YOK", "video dosyası yok/okunamıyor", medya=None),
                "k7": _satir("DEGERLENDIR", "sırada")}
    OGELER = {"k7": {"tur": "klip", "youtube": "https://youtu.be/yayinda"},
              "k8": {"tur": "klip", "buyuk": {"sahipsiz_video": [{"url": "https://youtu.be/s1"}, {"url": "https://youtu.be/s2"}]}}}

    def satirlar(self, kayitlar=None):
        self.vd.mkdir(parents=True, exist_ok=True)
        (self.vd / "bekleyenler.json").write_text(
            json.dumps({"surum": 2, "kayitlar": self.SATIRLAR if kayitlar is None else kayitlar}), encoding="utf-8")

    def oz(self, ogeler=None, t=T0):
        return kbh.ozet(self.ort(t), self.OGELER if ogeler is None else ogeler)

    def test_her_sinif_neden_ve_sonraki_adimla_sayilir(self):
        self.satirlar()
        oz = self.oz()
        self.assertEqual(oz["bekleyen"], {
            "BEKLIYOR_KOTA": {"adet": 1, "neden": KOTA_NEDEN, "sonraki": "kota açılınca kendiliğinden"},
            "MEDYA_YOK": {"adet": 1, "neden": "video dosyası yok/okunamıyor", "sonraki": "dosyayı onar"},
            "ONAY_GEREK": {"adet": 2, "neden": "onayın gerekiyor", "sonraki": "`onayla <id>`"},
            "SURESI_DOLDU": {"adet": 1, "neden": "süresi doldu, elle bakılmalı", "sonraki": "`sureyi-ac <id>`"},
            "TIKANDI": {"adet": 1, "neden": "4 denemede olmadı: al, medya_yok", "sonraki": "`yeniden-degerlendir <id>`"}})
        self.assertEqual((oz["bekleyen_klipler"], oz["tikanan"]), (["k1", "k2", "k3", "k6"], ["k4"]))   # k7 yayında: bayat satır

    def test_her_sinifin_sonraki_adimi_vardir(self):
        siniflar = set(kbh.NEDEN) | {"BEKLIYOR_KOTA", "BEKLIYOR_TEKRAR", "TIKANDI", "REDDEDILDI"}
        self.assertEqual(set(kbh.SONRAKI), siniflar - {"HAZIR", "YAYINDA"})
        self.assertEqual(set(kbh.BEKLEYEN_SINIF), {"BEKLIYOR_DEPO", "BEKLIYOR_KOTA", "BEKLIYOR_TEKRAR", "DEGERLENDIR",
                                                   "ONAY_GEREK", "MEDYA_YOK"})

    def test_sahipsiz_video_listesi(self):
        self.assertEqual(self.oz()["sahipsiz_video"], [{"clip": "k8", "url": "https://youtu.be/s1"},
                                                       {"clip": "k8", "url": "https://youtu.be/s2"}])

    def test_depo_durumu_dolunca_boyut_sayi_ve_en_eski_klip(self):
        self.u()                                                         # depo kurulur, klip-1 satırı T0
        self.assertEqual([self.oz()["depo"][k] for k in ("duraklatildi", "neden")], [False, None])
        self.satirlar({**self.SATIRLAR, **kbh.bekleyenler(self.ort())})
        with mock.patch.object(ba, "_sinirlar", lambda: (1, 0, 14 * 86400.0)):
            self.assertEqual(self.oz()["depo"], {"duraklatildi": True, "neden": "anlik_depo_dolu", "boyut": 3900,
                                                 "sinir": 1, "referans": 6, "en_eski": "k1"})   # k6 dosyasız, k7 yayında

    def test_temizlik_defter_engel_ve_mod_satirlari(self):
        self.u()
        oz = self.oz()
        self.assertEqual((oz["temizlik"], oz["defter"], oz["engel_okunamayan"], oz["mod_uyusmazligi"]),
                         (None, "acik", [], 0))
        self.myol.unlink()
        kbh.temizlik(self.ort())
        e = self.vd / "engeller"
        e.mkdir(parents=True, exist_ok=True)
        (e / "bozuk.json").write_text("{", encoding="utf-8")
        kapali = dataclasses.replace(self.ort(), b_ayar=None)
        for islem in ("onay", "yukle"):
            kbh._yazici(kapali, islem, self.o)
        kbh._olay(self.ort(), "baska_olay", "onay", "klip-1")
        oz = self.oz()
        self.assertEqual((oz["temizlik"]["neden"], oz["engel_okunamayan"], oz["mod_uyusmazligi"]),
                         ("manifest_bos", ["bozuk.json"], 2))
        with mock.patch.object(kbh.bm_defter, "durum", lambda vd, simdi=None: "defter_bozuk"):
            self.assertEqual(self.oz()["defter"], "defter_bozuk")

    # --- gunluk_ozet girişi ---
    def gunluk(self, acik=True, klipler=None):
        ayar = {"buyuk_model": {"komixi_etkin": acik, "anlik_dizini": str(self.depo)}}
        return go.ozet_hesapla(simdi=datetime.datetime.fromtimestamp(T0, go.IST_TZ), veri_dizin=self.vd, gonderilenler={},
                               klipler={"ogeler": self.OGELER if klipler is None else klipler}, videolar={}, icerik={},
                               ayarlar=ayar, yayin_durum={})

    def test_dugme_kapaliyken_ek_anahtar_ve_ek_sayim_yok(self):          # D2
        self.satirlar()
        oz = self.gunluk(acik=False)
        self.assertNotIn("buyuk_hat", oz)
        self.assertEqual(oz["kanallar"][0]["bekleyen"], 0)
        self.assertNotIn("Büyük hat", go.ozet_metni(oz))

    def test_dugme_acikken_her_bekleme_bir_kez_sayilir(self):            # R10
        self.satirlar()
        oz = self.gunluk(klipler={**self.OGELER, "k1": {"tur": "klip", "kuyruk": {"sira": 1}}})   # k1 iki kaynakta da var
        self.assertEqual(oz.get("buyuk_hat", {}).get("bekleyen_klipler"), ["k1", "k2", "k3", "k6"])
        k = oz["kanallar"][0]
        self.assertEqual((k["bekleyen"], k["neden"]),
                         (4, "geçici beklemede (BEKLIYOR_KOTA=1, MEDYA_YOK=1, ONAY_GEREK=2)"))

    def test_ozet_metni_buyuk_mod_satirlari(self):
        oz = self.gunluk(acik=False)
        taban = go.ozet_metni(oz)
        oz["buyuk_hat"] = {
            "bekleyen": {"BEKLIYOR_KOTA": {"adet": 1, "neden": KOTA_NEDEN, "sonraki": "kota açılınca kendiliğinden"},
                         "ONAY_GEREK": {"adet": 2, "neden": "onayın gerekiyor", "sonraki": "`onayla <id>`"}},
            "bekleyen_klipler": ["k1", "k2", "k3"], "tikanan": ["k4", "k9"],
            "sahipsiz_video": [{"clip": "k8", "url": "https://youtu.be/s1"}],
            "depo": {"duraklatildi": True, "neden": "anlik_depo_dolu", "boyut": 21 * 2 ** 30, "sinir": 20 * 2 ** 30,
                     "referans": 7, "en_eski": "k1"},
            "temizlik": {"epoch": T0, "atlandi": True, "neden": "manifest_bos", "silinen": 0, "silinen_bayt": 0,
                         "hata": ["ab/x.mp4: PermissionError"], "referans": 0},
            "defter": "defter_bozuk", "engel_okunamayan": ["bozuk.json"], "mod_uyusmazligi": 2}
        metin = go.ozet_metni(oz)
        self.assertEqual(metin[:len(taban)], taban)
        self.assertEqual(metin[len(taban):].split("\n")[1:], [
            "Büyük hat bekleyenler:",
            "  hakem hakkı dolduğu için bekleyen klip: 1 (kota açılınca kendiliğinden)",
            "  onay bekleyen klip: 2 (onayın gerekiyor → `onayla <id>`)",
            "Tıkanan klip (2): k4, k9",
            "Sahipsiz video (1): https://youtu.be/s1 (k8)",
            "UYARI: anlık depo duraklatıldı (anlik_depo_dolu): 21.0/20.0 GB, 7 referanslı klip, en eski: k1",
            "temizlik atlandı: manifest_bos",
            "UYARI: temizlikte silinemeyen dosya (1): ab/x.mp4: PermissionError",
            "UYARI: bütçe defteri kapalı: defter_bozuk",
            "UYARI: okunamayan engel olayı (1): bozuk.json",
            "UYARI: mod uyuşmazlığı reddi: 2"])
        oz["buyuk_hat"] = kbh.ozet(self.ort(), {})                       # sakin gün: ek satır yok
        self.assertEqual(go.ozet_metni(oz), taban)
