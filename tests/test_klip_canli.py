"""Canlı klip turu betiği: canlı yoksa kilit almaz, kilit doluysa atlar, takılan turu durdurur. Ağ ve model çağrısı yok."""
import json
import pathlib
import sys
import tempfile
import time
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))
import klip_canli as kc  # noqa: E402
import klip_kilit as kk  # noqa: E402
import klip_otomatik as ko  # noqa: E402
import yayin_klip as yk  # noqa: E402


class CanliTur(unittest.TestCase):
    def setUp(self):
        g = tempfile.TemporaryDirectory()
        self.addCleanup(g.cleanup)
        self.kok = pathlib.Path(g.name)
        ayar = self.kok / "ayar.json"
        ayar.write_text(json.dumps({"yayincilar": [
            {"ad": a, "kanal": a.lower(), "platform": p, "etkin": e, "youtube_kanallari": [{"kanal_id": "UC1"}]}
            for a, p, e in (("A", "kick", True), ("B", "kick", True), ("C", "kick", False), ("Y", "youtube", True))]}),
            encoding="utf-8")
        self.canli, self.cagri = {"A"}, []
        self.addCleanup(mock.patch.stopall)
        for ad, deger in (("AYAR", ayar), ("GUNLUK", self.kok / "gunluk"), ("CALISMA", self.kok / "calisma")):
            mock.patch.object(ko, ad, deger).start()
        self.hazir = mock.patch.object(ko, "panel_hazir_adimi", return_value={}).start()
        mock.patch.object(yk, "canli_vod", side_effect=self.vod).start()
        self.uyanik = mock.patch.object(kc.uyanik_tut, "uyanik").start()
        self.nobet = mock.patch.object(kc.klip_gozetim, "nobet_bildir").start()
        self.alarm = mock.patch.object(kc.klip_gozetim, "tur_sonu").start()
        self.buyuk = mock.patch.object(kc.ks, "_buyuk_mod", return_value=True).start()
        mock.patch.object(kc.klip_yayin, "gonderilenler_oku", return_value={}).start()
        self.yukle = mock.patch.object(kc.klip_yayin, "ana", return_value=0).start()
        mock.patch.object(kc, "BEKLEME_SN", 0).start()

    def vod(self, y, *a, **k):
        if y["ad"] in getattr(self, "bozuk", ()):
            raise yk.KlipHatasi("Kick okunamadı")
        return {"anahtar": "kick:1"} if y["ad"] in self.canli else None

    def calistir(self, rapor=None, rc=0, argv=()):
        def sahte(ad, log, komut=None, azami_sn=None, cikti=None):
            self.cagri.append((ad, komut, azami_sn, (ko.CALISMA / kk.KILIT_ADI).exists()))
            cikti.write(json.dumps([rapor or {"yayinci": ad, "durum": "tamam", "klipler": []}], indent=2).encode("utf-8"))
            return rc
        with mock.patch.object(ko, "yayinci_calistir", sahte):
            return kc.main(*argv)

    def log(self):
        return next((self.kok / "gunluk").glob("canli-*.log")).read_text(encoding="utf-8")

    def test_canli_yayin_yoksa_kilit_alinmaz_surec_acilmaz(self):
        self.canli = set()
        with mock.patch.object(kk, "Kilit", side_effect=AssertionError("kilit alınmamalı")):
            self.assertEqual(self.calistir(), 0)
        self.assertEqual((self.cagri, self.uyanik.call_count), ([], 0))
        self.assertIn("canlı yayın yok", self.log())

    def test_kuru_denemede_yalniz_canlilar_listelenir_hicbir_sey_uretilmez_ve_bildirilmez(self):
        self.canli = {"A", "B"}
        with mock.patch.object(kk, "Kilit", side_effect=AssertionError("kilit alınmamalı")), \
                mock.patch.object(kk, "CanliIstegi", side_effect=AssertionError("sıra istenmemeli")):
            self.assertEqual(self.calistir(argv=(["--kuru"],)), 0)
        self.assertEqual(self.cagri, [])
        for m in (self.uyanik, self.nobet, self.alarm, self.yukle, self.hazir):
            self.assertEqual(m.call_count, 0)
        self.assertFalse(ko.CALISMA.exists())
        self.assertRegex(self.log(), r"Kuru deneme: canlı olan: A, B;")

    def test_canli_tur_ayni_alarmi_besler_ve_devri_hemen_bildirir(self):
        import klip_yayin
        with mock.patch.object(klip_yayin, "otomatik_bekleyenler", return_value=["x", "y"]):
            self.canli = {"A", "B"}
            self.calistir()
        self.assertEqual(self.alarm.call_count, 1)
        self.assertEqual({k: self.alarm.call_args.kwargs[k] for k in ("calisma", "uygun", "hata_sayisi")},
                         {"calisma": ko.CALISMA, "uygun": 2, "hata_sayisi": 0})
        self.assertGreaterEqual(self.nobet.call_count, 3)           # başta ve her yayıncıdan sonra
        self.canli = set()
        self.calistir()                                              # canlı yokken de durum bildirilir
        self.assertEqual((self.alarm.call_count, self.nobet.call_count > 3), (2, True))
        self.buyuk.return_value, onceki = False, self.nobet.call_count
        self.calistir()                                              # otomatik yükleme kapalıyken alarm da yok
        self.assertEqual((self.alarm.call_count, self.nobet.call_count), (2, onceki))

    def test_yalniz_canli_kick_yayincisi_kilit_altinda_islenir(self):
        self.canli = {"A", "C", "Y"}
        self.assertEqual(self.calistir(), 0)
        (ad, komut, azami, kilitli), = self.cagri
        self.assertEqual((ad, kilitli), ("A", True))
        i = komut.index("canli")
        self.assertEqual(komut[i:], ["canli", "--kanal", "A", "--konusma", "--en-cok", kc.EN_COK_KLIP,
                                     "--sohbet-butcesi-sn", kc.SOHBET_BUTCESI_SN])
        self.assertEqual(komut[komut.index("--dizin") + 1], str(ko.CALISMA))
        self.assertFalse((ko.CALISMA / kk.KILIT_ADI).exists())

    def test_kilit_en_uzun_uretim_beklemesinden_once_birakilir(self):
        """3 saatlik tur kilidi en çok BEKLEME_SN bekler; canlı tur bundan uzun tutarsa o turun yayıncıları atlanır."""
        self.calistir()
        self.assertLess(self.cagri[0][2], ko.BEKLEME_SN - 300)

    def test_baska_is_calisiyorsa_atlanir_hata_sayilmaz(self):
        with kk.Kilit(ko.CALISMA, "günlük otomatik"):
            self.assertEqual(self.calistir(), 0)
        self.assertEqual(self.cagri, [])
        self.assertIn("başka iş çalışıyor (günlük otomatik)", self.log())

    def test_gunluk_turun_sirasi_varken_araya_girmez(self):
        ko.CALISMA.mkdir(parents=True)
        with kk.GunlukSirasi(ko.CALISMA, "baska-tur"):
            self.assertEqual(self.calistir(), 0)
        self.assertEqual(self.cagri, [])

    def test_yeni_klip_varsa_kutuphane_kilit_birakilinca_yazilir(self):
        self.hazir.side_effect = lambda *a: self.assertFalse((ko.CALISMA / kk.KILIT_ADI).exists())
        self.calistir()
        self.hazir.assert_not_called()
        self.calistir({"yayinci": "A", "durum": "tamam", "video_sn": 3600, "klipler": [{"dosya": "x/canli-01.mp4"}, {"hata": "h"}]})
        self.hazir.assert_called_once()
        self.assertIn("A: tamam, 1 yeni klip", self.log())

    def test_klip_ureten_canli_tur_kilit_birakilinca_bir_kez_gizli_yukler(self):
        klipli = {"yayinci": "A", "durum": "tamam", "klipler": [{"dosya": "x/canli-01.mp4"}]}
        self.canli, cagri = {"A", "B"}, []

        def ana(argv, *, sonuc):
            cagri.append((argv, (ko.CALISMA / kk.KILIT_ADI).exists()))
            return self.kod
        self.kod = 0
        with mock.patch.object(kc.klip_yayin, "ana", ana):
            self.calistir()
            self.assertEqual(cagri, [])                                  # klip yok: yükleme adımı da yok
            self.assertEqual(self.calistir(klipli), 0)
            self.assertEqual(cagri, [(["otomatik-gizli"], False)])
            self.kod = 1                                                 # yükleme hatası alarmı besler ve çıkışı 1 yapar
            self.assertEqual(self.calistir(klipli), 1)
            self.assertEqual(self.alarm.call_args.kwargs["hata_sayisi"], 1)
            self.buyuk.return_value = False
            self.calistir(klipli)                                        # otomatik yükleme kapalı: hiç çağrılmaz
        self.assertEqual(len(cagri), 2)

    def test_yayincilar_sirayla_doner(self):
        self.canli = {"A", "B"}
        self.calistir()
        self.assertEqual([c[0] for c in self.cagri], ["A", "B"])
        ko.sira_yaz("A", ko.CALISMA / kc.SIRA_ADI)
        self.cagri.clear()
        self.calistir()
        self.assertEqual([c[0] for c in self.cagri], ["B", "A"])
        self.assertFalse((ko.CALISMA / ko.SIRA_ADI).exists())      # 3 saatlik turun sırası bozulmaz

    def test_bir_kanal_okunamazsa_digeri_islenir_cikis_1(self):
        self.canli, self.bozuk = {"A", "B"}, ("A",)
        self.assertEqual(self.calistir(), 1)
        self.assertEqual([c[0] for c in self.cagri], ["B"])
        self.assertIn("HATA: A: Kick okunamadı", self.log())

    def test_surec_ya_da_yayin_hatasi_cikis_1(self):
        self.assertEqual(self.calistir(rc=-1000), 1)
        self.assertEqual(self.calistir({"yayinci": "A", "durum": "hata", "hata": "liste boş"}), 1)
        self.assertIn("liste boş", self.log())

    def test_model_bekleniyorsa_gunlukte_yazar_hata_sayilmaz(self):
        r = {"yayinci": "A", "durum": "engelli_bekliyor", "en_erken_sifirlama": "2026-12-28 09:06", "klipler": []}
        self.assertEqual(self.calistir(r), 0)
        self.assertIn("engelli_bekliyor (en erken 2026-12-28 09:06)", self.log())

    def _gercek_surec(self, kod, azami):
        log = ko.Gunluk(self.kok / "gunluk" / "canli-x.log")
        self.addCleanup(log.kapat)
        with mock.patch.object(kc, "AZAMI_SN", azami), \
                mock.patch.object(kc, "komut", return_value=[sys.executable, "-c", kod]), \
                kk.Kilit(ko.CALISMA, "canlı tur", devreder=True):
            return kc.yayinci_turu("A", log)

    def test_rapor_gunluge_dokulmez_ilerleme_satiri_gorunur(self):
        kod = ("import json,sys; print('  A canlı klip 1', file=sys.stderr); "
               "print(json.dumps([{'yayinci':'A','durum':'tamam','klipler':[{'dosya':'a.mp4'}],'konusma':{'dokum':['GIZLIDOKUM']}}],indent=2))")
        self.assertEqual(self._gercek_surec(kod, 60), (1, False))
        self.assertNotIn("GIZLIDOKUM", self.log())
        self.assertIn("canlı klip 1", self.log())

    def test_takilan_tur_durdurulur_ve_sonraki_canli_tur_kilitli_kalmaz(self):
        kod = (f"import sys,time,pathlib; sys.path.insert(0, {str(KOK / 'tools')!r}); import yayin_klip as yk\n"
               f"with yk.canli_kilidi(pathlib.Path({str(ko.CALISMA)!r})): time.sleep(600)")
        bas, kilit = time.monotonic(), ko.CALISMA / "canli.kilit"

        def kilide_kadar(*a):       # süre, süreç kilidini yazınca işlemeye başlar: yük altında açılış uzun sürebilir
            hazir = kilit.exists() and kilit.read_text()
            return 0. if hazir else min(180., time.monotonic() - bas)
        with mock.patch.object(kk, "devir_kredisi", kilide_kadar):
            self.assertEqual(self._gercek_surec(kod, 2), (0, True))
        self.assertLess(time.monotonic() - bas, 300)
        self.assertTrue(kilit.exists())                              # öldürülen süreç kilidini bırakamadı
        with yk.canli_kilidi(ko.CALISMA):                            # sahibi ölü: 3 saat beklenmez
            pass


if __name__ == "__main__":
    unittest.main()
