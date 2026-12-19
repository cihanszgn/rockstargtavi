"""neon-astra v4 adım 4 — `klip_kanit` yoklama ve kanıt üretimi: T-P1 (§8.2 uygunluk tablosu, gerçek ffmpeg),
T-P2 (vekil), T-P3 (kolaj ve görünürlük kareleri), T-F3 (teslim kanıtı yoksa oy kaydı yok).

Fikstürler koşu başında gerçek ffmpeg ile üretilir; ffmpeg yoksa testler ATLANMAZ, hata verir (plan: "executed").
Beklenen değerler plandan (TASARIM-v4 §2 P1–P4, §3.7, §8.2) gelir; kolaj beklentisi testte bağımsız çıkarılan karelerdir.
"""
import hashlib
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_anlik as ba  # noqa: E402
import bm_sonuc as bs  # noqa: E402
import buyuk_model as bm  # noqa: E402
import klip_kanit as kk  # noqa: E402
import klip_kanit_oku as kko  # noqa: E402
import v4_fikstur as fx  # noqa: E402

# bs.Durum her kullanımda çözülür: test_v4_f bm_sonuc'u yeniden yükler, modül düzeyi kopya bayatlar
FF = bm.ffmpeg_yolu()
DIZIN = None
V = ["-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=4"]
VK = ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
SES4 = ["-f", "lavfi", "-i", "sine=frequency=440:duration=4"]


def _ff(*arg):
    r = subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", *arg], capture_output=True)
    if r.returncode:
        raise RuntimeError(f"fikstür üretilemedi: {r.stderr[-300:]!r}")


def _serbest_sil(yol):
    for p in pathlib.Path(yol).rglob("*"):
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
    shutil.rmtree(yol, True)


def setUpModule():
    global DIZIN
    DIZIN = pathlib.Path(tempfile.mkdtemp(prefix="v4prob-"))
    d = DIZIN
    _ff(*V, *SES4, *VK, "-c:a", "aac", "-shortest", "-movflags", "+faststart", str(d / "sesli.mp4"))
    _ff(*V, *VK, str(d / "sessiz_akissiz.mp4"))
    _ff(*SES4, "-c:a", "aac", str(d / "yalniz_ses.mp4"))
    _ff("-f", "lavfi", "-i", "testsrc=size=160x120:rate=60:duration=0.016", *SES4, "-frames:v", "1", *VK, "-c:a", "aac",
        str(d / "tek_kare.mp4"))
    _ff("-f", "lavfi", "-i", "testsrc=size=160x120:rate=30:duration=2", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
        *VK, "-c:a", "aac", str(d / "iki_sn.mp4"))
    ham = (d / "sesli.mp4").read_bytes()
    (d / "yarim.mp4").write_bytes(ham[:len(ham) // 2])
    (d / "mdat_sonrasi.mp4").write_bytes(ham[:ham.index(b"mdat") + 12])
    _ff(*V, "-f", "lavfi", "-i", "sine=frequency=440:duration=8", *VK, "-c:a", "aac", str(d / "uzun_beyan.mp4"))
    (d / "metin.mp4").write_text("bu bir video değil\n" * 50, encoding="utf-8")
    (d / "sifir.mp4").write_bytes(b"")
    _ff(*V, "-f", "lavfi", "-i", "sine=frequency=440:duration=0.2", *VK, "-c:a", "aac", str(d / "ses_02.mp4"))
    _ff(*V, "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-af", "asetpts=PTS+2/TB", *VK, "-c:a", "aac",
        str(d / "gec_ses.mp4"))
    _ff(*V, *SES4, "-af", "aselect='not(between(t,1,2))'", *VK, "-c:a", "aac", str(d / "delik_ses.mp4"))
    _ff(*V, *SES4, "-vf", "select='lt(t,1)+gte(t,3)'", "-fps_mode", "passthrough", *VK, "-c:a", "aac", str(d / "seyrek.mp4"))
    _ff(*V, "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-shortest", *VK, "-c:a", "aac", str(d / "susan_ses.mp4"))


def tearDownModule():
    _serbest_sil(DIZIN)


class Taban(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="v4p-"))
        y = mock.patch.object(ba, "_bos_alan", lambda kok: 1 << 50)   # sınama diski dolu olsa da taban kuralına takılmaz
        y.start()
        self.addCleanup(y.stop)
        self.addCleanup(_serbest_sil, self.tmp)
        self.depo = self.tmp / "depo"

    def al(self, ad):
        return ba.al(DIZIN / ad, kok=self.depo)

    def yokla(self, ad, sure=4.0):
        s = self.al(ad)
        return kk.akis_yokla(s.deger, beklenen_sure_sn=sure) if s.durum is bs.Durum.TAMAM else s


class Uygunluk(Taban):
    """T-P1 — §8.2 tablosu."""

    def test_ffmpeg_gercekten_calisir(self):
        r = subprocess.run([FF, "-version"], capture_output=True)
        self.assertEqual(r.returncode, 0)

    def test_sesli_ve_susan_ses_tam_kaynak(self):
        for ad in ("sesli.mp4", "susan_ses.mp4"):
            with self.subTest(ad):
                s = self.yokla(ad)
                self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
                self.assertEqual((s.deger["video"], s.deger["ses"], s.deger["kare"]), (True, True, 40))
                self.assertAlmostEqual(s.deger["sure_sn"], 4.0, delta=0.1)
                self.assertGreaterEqual(s.deger["ornek"], int(3.5 * 44100))

    def test_ses_akisi_olmayan_kaynak_kanitli_sessizdir(self):
        s = self.yokla("sessiz_akissiz.mp4")
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual((s.deger["video"], s.deger["ses"], s.deger["kare"], s.deger["ornek"]), (True, False, 40, 0))

    def test_eksik_ve_bozuk_kaynaklar_gecicidir(self):
        satirlar = {
            "yalniz_ses.mp4": 4.0, "tek_kare.mp4": 4.0, "iki_sn.mp4": 2.0, "yarim.mp4": 4.0, "mdat_sonrasi.mp4": 4.0,
            "uzun_beyan.mp4": 4.0, "metin.mp4": 4.0, "sifir.mp4": 4.0, "olmayan.mp4": 4.0, "ses_02.mp4": 4.0,
            "gec_ses.mp4": 4.0, "delik_ses.mp4": 4.0, "seyrek.mp4": 4.0,
        }
        for ad, sure in satirlar.items():
            with self.subTest(ad):
                s = self.yokla(ad, sure)
                self.assertIs(s.durum, bs.Durum.GECICI, f"{ad}: {s.deger}")
                self.assertIsNone(s.deger)
                self.assertTrue(s.neden)

    def test_paket_zaman_cizelgesiyle_uyusmayan_kaynak_gecicidir(self):
        self.assertIs(self.yokla("sesli.mp4", 10.0).durum, bs.Durum.GECICI)
        self.assertIs(self.yokla("sesli.mp4", 4.3).durum, bs.Durum.TAMAM)

    def test_tek_seferlik_acilis_hatasi_gecicidir_sonra_tamam(self):
        """Hata hangi adımda olursa olsun (başlık / görüntü / ses) bs.Durum.GECICI'dir; "ses yok" sayılmaz. Sonraki deneme bs.Durum.TAMAM."""
        a = self.al("sesli.mp4").deger
        asil = kk._kos
        for adim in (1, 2, 3):
            with self.subTest(adim=adim):
                sayac = {"n": 0}

                def bir_kez_bozuk(cmd, zaman_asimi=180):
                    sayac["n"] += 1
                    if sayac["n"] == adim:
                        return subprocess.CompletedProcess(cmd, 1, b"", b"[in#0] Error opening input: Permission denied\n")
                    return asil(cmd, zaman_asimi)

                with mock.patch.object(kk, "_kos", bir_kez_bozuk):
                    s = kk.akis_yokla(a, beklenen_sure_sn=4.0)
                    self.assertIs(s.durum, bs.Durum.GECICI, s.deger)
                    self.assertIsNone(s.deger)
                    self.assertIn("Permission denied", s.neden)
                    s2 = kk.akis_yokla(a, beklenen_sure_sn=4.0)
                self.assertEqual((s2.durum, s2.deger["ses"]), (bs.Durum.TAMAM, True))

    def test_tanimsiz_ses_hatasi_sessizlik_kaniti_degildir(self):
        a = self.al("sessiz_akissiz.mp4").deger
        asil = kk._kos

        def baska_hata(cmd, zaman_asimi=180):
            if "0:a:0" in cmd:
                return subprocess.CompletedProcess(cmd, 1, b"", b"Conversion failed!\n")
            return asil(cmd, zaman_asimi)

        with mock.patch.object(kk, "_kos", baska_hata):
            s = kk.akis_yokla(a, beklenen_sure_sn=4.0)
        self.assertIs(s.durum, bs.Durum.GECICI)
        self.assertIn("Conversion failed", s.neden)

    def test_cikis_kodu_sifir_tek_basina_kanit_degildir(self):
        """Çıkış 0 + boş stderr ama tek kare satırı: P1 kare kanıtı olmadan kabul yok."""
        a = self.al("sesli.mp4").deger
        asil = kk._kos

        def kisa(cmd, zaman_asimi=180):
            r = asil(cmd, zaman_asimi)
            if "0:v:0" in cmd:
                satirlar = r.stdout.splitlines(keepends=True)
                bas = [s for s in satirlar if s.startswith(b"#")]
                return subprocess.CompletedProcess(cmd, 0, b"".join(bas + [s for s in satirlar if not s.startswith(b"#")][:1]), b"")
            return r

        with mock.patch.object(kk, "_kos", kisa):
            self.assertIs(kk.akis_yokla(a, beklenen_sure_sn=4.0).durum, bs.Durum.GECICI)

    def test_yoklama_deponun_anlik_goruntusunu_okur_ve_sandvic_dogrular(self):
        a = self.al("sesli.mp4").deger
        gorulen = []
        asil = kk._kos

        def izle(cmd, zaman_asimi=180):
            gorulen.append(cmd[cmd.index("-i") + 1])
            return asil(cmd, zaman_asimi)

        with mock.patch.object(kk, "_kos", izle):
            kk.akis_yokla(a, beklenen_sure_sn=4.0)
        self.assertEqual(set(gorulen), {str(a.yol)})
        os.chmod(a.yol, stat.S_IWRITE | stat.S_IREAD)
        with open(a.yol, "r+b") as f:
            f.seek(40)
            f.write(b"XX")
        self.assertEqual(kk.akis_yokla(a, beklenen_sure_sn=4.0).neden, "medya_degisti")


def _akis_sayisi(yol):
    r = subprocess.run([FF, "-hide_banner", "-i", str(yol)], capture_output=True)
    metin = r.stderr.decode("utf-8", "replace")
    return metin.count(": Video:"), metin.count(": Audio:")


class Vekil(Taban):
    """T-P2."""

    def _kaynak(self, ad):
        a = self.al(ad).deger
        return a, kk.akis_yokla(a, beklenen_sure_sn=4.0).deger

    def test_sesli_kaynagin_vekili_sesi_tasir(self):
        a, ozet = self._kaynak("sesli.mp4")
        s = kk.vekil(a, self.tmp / "v", ozet)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        k = s.deger
        self.assertEqual(_akis_sayisi(k.yol), (1, 1))
        self.assertEqual(k.sha256, hashlib.sha256(pathlib.Path(k.yol).read_bytes()).hexdigest())
        self.assertEqual((k.tur, k.ebeveyn_sha256, k.donusum, k.donusum_surumu), ("vekil", a.sha256, "vekil_480", 1))
        self.assertEqual(k.kayit(), {"tur": "vekil", "sha256": k.sha256, "ebeveyn_sha256": a.sha256,
                                     "donusum": "vekil_480", "donusum_surumu": 1})

    def test_sessiz_kaynagin_vekili_ses_tasimaz(self):
        a, ozet = self._kaynak("sessiz_akissiz.mp4")
        s = kk.vekil(a, self.tmp / "v", ozet)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        self.assertEqual(_akis_sayisi(s.deger.yol), (1, 0))

    def _elle(self, ad, *arg):
        hedef = self.tmp / ad
        _ff("-i", str(DIZIN / "sesli.mp4"), *arg, str(hedef))
        return kk.Kanit(hedef, hashlib.sha256(hedef.read_bytes()).hexdigest(), "vekil", "a" * 64, "vekil_480", 1, (15,))

    def test_vekil_beklenti_tablosu(self):
        _, sesli = self._kaynak("sesli.mp4")
        _, sessiz = self._kaynak("sessiz_akissiz.mp4")
        tam = ["-vf", "fps=15", *VK, "-c:a", "aac"]
        satirlar = {
            "uygun": (self._elle("uygun.mp4", *tam), sesli, bs.Durum.TAMAM),
            "sesi_dusmus": (self._elle("an.mp4", "-vf", "fps=15", *VK, "-an"), sesli, bs.Durum.GECICI),
            "fazladan_ses": (self._elle("fazla.mp4", *tam), sessiz, bs.Durum.GECICI),
            "az_kare": (self._elle("azkare.mp4", "-vf", "fps=5", *VK, "-c:a", "aac"), sesli, bs.Durum.GECICI),
            "kisa": (self._elle("kisa.mp4", "-t", "2", *tam), sesli, bs.Durum.GECICI),
            "kisa_ses": (self._elle("kisases.mp4", "-vf", "fps=15", *VK, "-af", "atrim=0:1", "-c:a", "aac"), sesli, bs.Durum.GECICI),
        }
        for ad, (kanit, kaynak, beklenen) in satirlar.items():
            with self.subTest(ad):
                s = kk.proxy_dogrula(kanit, kaynak)
                self.assertIs(s.durum, beklenen, s.neden)

    def test_akissiz_ve_bozuk_vekil_reddedilir(self):
        _, sesli = self._kaynak("sesli.mp4")
        for ad, veri in (("bos.mp4", b""), ("metin.mp4", b"vekil degil" * 40)):
            with self.subTest(ad):
                hedef = self.tmp / ad
                hedef.write_bytes(veri)
                kanit = kk.Kanit(hedef, hashlib.sha256(veri).hexdigest(), "vekil", "a" * 64, "vekil_480", 1, (15,))
                self.assertIs(kk.proxy_dogrula(kanit, sesli).durum, bs.Durum.GECICI)

    def test_uretimden_sonra_degisen_vekil_reddedilir(self):
        _, sesli = self._kaynak("sesli.mp4")
        kanit = self._elle("uygun.mp4", "-vf", "fps=15", *VK, "-c:a", "aac")
        self._elle("uygun.mp4", "-vf", "fps=15,hue=s=0", *VK, "-c:a", "aac")
        self.assertIs(kk.proxy_dogrula(kanit, sesli).durum, bs.Durum.GECICI)

    def test_tek_kare_kaynak_icin_vekil_uretilmez(self):
        a = self.al("tek_kare.mp4").deger
        self.assertIs(kk.akis_yokla(a, beklenen_sure_sn=4.0).durum, bs.Durum.GECICI)
        s = kk.vekil(a, self.tmp / "v", None)
        self.assertEqual((s.durum, s.deger), (bs.Durum.GECICI, None))

    def test_gercek_uretici_kaniti_okuyucudan_gecer_inceleme_vekili(self):
        """B4 (adım 4 payı): `vekil` üreticisinin kanıtı ve aşama kaydı, okuyucunun A12 koşullarını sağlar."""
        a, ozet = self._kaynak("sesli.mp4")
        k = kk.vekil(a, self.tmp / "v", ozet).deger
        g = fx.girdi("inceleme", [a.sha256, k.sha256])
        kayit = kk.asama_kaydi("inceleme", a, g, {"onay": True}, k, simdi=fx.SIMDI)
        self.assertEqual(kayit["anahtar"], kko.asama_anahtari("inceleme", g))
        self.assertEqual(kayit["kanit"], k.kayit())
        self.assertEqual(kayit["kanit"]["ebeveyn_sha256"], kayit["medya_sha256"])
        self.assertIn(kayit["kanit"]["sha256"], kayit["girdi"]["girdi_ozetleri"])
        self.assertIn(kayit["kanit"]["ebeveyn_sha256"], kayit["girdi"]["girdi_ozetleri"])
        self.assertEqual(kayit["sonuc_ozeti"], fx.ozet({"onay": True}))
        self.assertEqual(set(kayit), {"asama", "medya_sha256", "kural", "anahtar", "girdi", "sonuc_ozeti", "kanit", "dusuk", "zaman"})


class Kolaj(Taban):
    """T-P3."""

    def _kare(self, kaynak, t, hedef):
        _ff("-ss", f"{t:.3f}", "-i", str(kaynak), "-frames:v", "1", "-vf", "scale=360:-2", str(hedef))
        import cv2
        return cv2.imread(str(hedef))

    def test_kolaj_alti_zamanin_karesini_sirasiyla_tasir(self):
        import cv2
        import numpy as np
        a = self.al("sesli.mp4").deger
        s = kk.kolaj(a, 4.0, self.tmp / "k" / "kolaj6.png")
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        k = s.deger
        beklenen_zaman = tuple(round(4.0 * (i + 0.5) / 6, 3) for i in range(6))
        self.assertEqual(tuple(k.kareler), beklenen_zaman)
        self.assertEqual((k.tur, k.ebeveyn_sha256, k.donusum, k.donusum_surumu), ("kolaj", a.sha256, "kolaj_6", 1))
        self.assertEqual(k.sha256, hashlib.sha256(pathlib.Path(k.yol).read_bytes()).hexdigest())
        self.assertEqual(pathlib.Path(k.yol).read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        resim = cv2.imread(str(k.yol))
        h, w = resim.shape[0] // 2, resim.shape[1] // 3
        self.assertEqual(w, 360)
        kareler = [self._kare(DIZIN / "sesli.mp4", t, self.tmp / f"b{i}.png") for i, t in enumerate(beklenen_zaman)]
        self.assertEqual(len({kr.tobytes() for kr in kareler}), 6, "kare sayacı kaynağında altı kare birbirinden farklı")
        for i, kr in enumerate(kareler):
            with self.subTest(karo=i):
                self.assertTrue(np.array_equal(resim[(i // 3) * h:(i // 3 + 1) * h, (i % 3) * w:(i % 3 + 1) * w], kr))

    def _bozuk_birlestir(self, boz):
        asil = kk._birlestir

        def sarmal(ff, kare_yollari, cikti):
            asil(ff, kare_yollari, cikti)
            boz(pathlib.Path(cikti), list(kare_yollari), ff, asil)

        return mock.patch.object(kk, "_birlestir", sarmal)

    def test_bozuk_kolaj_gecicidir(self):
        def sifir(cikti, *_):
            cikti.write_bytes(b"")

        def kesik(cikti, *_):
            cikti.write_bytes(cikti.read_bytes()[:cikti.stat().st_size // 2])

        def yinelenen(cikti, kareler_, ff, asil):
            asil(ff, kareler_[:3] + [kareler_[0]] + kareler_[4:], cikti)

        def yok(cikti, *_):
            cikti.unlink()

        a = self.al("sesli.mp4").deger
        for ad, boz in (("sifir_bayt", sifir), ("kesik", kesik), ("yinelenen_karo", yinelenen), ("dosya_yok", yok)):
            with self.subTest(ad):
                with self._bozuk_birlestir(boz):
                    s = kk.kolaj(a, 4.0, self.tmp / ad / "kolaj6.png")
                self.assertEqual((s.durum, s.deger), (bs.Durum.GECICI, None))
                self.assertTrue(s.neden)

    def test_eksik_karo_gecicidir(self):
        a = self.al("sesli.mp4").deger
        asil = kk._kare_cikar
        n = {"i": 0}

        def dorduncu_yok(ff, yol, t, hedef):
            n["i"] += 1
            if n["i"] != 4:
                asil(ff, yol, t, hedef)

        with mock.patch.object(kk, "_kare_cikar", dorduncu_yok):
            s = kk.kolaj(a, 4.0, self.tmp / "e" / "kolaj6.png")
        self.assertEqual((s.durum, s.deger), (bs.Durum.GECICI, None))
        self.assertFalse((self.tmp / "e" / "kolaj6.png").exists(), "kabul edilmeyen kolaj yerinde bırakılmaz")

    def test_kolaj_hatasi_ve_zaman_asimi_gecicidir_sonra_basarir(self):
        a = self.al("sesli.mp4").deger
        for hata in (OSError("disk"), subprocess.TimeoutExpired("ffmpeg", 1)):
            with self.subTest(type(hata).__name__):
                with mock.patch.object(kk, "_kare_cikar", side_effect=hata):
                    s = bs.calistir("juri_astra", lambda: kk.kolaj(a, 4.0, self.tmp / "h" / "kolaj6.png"))
                self.assertEqual((s.durum, s.deger), (bs.Durum.GECICI, None))
        self.assertIs(kk.kolaj(a, 4.0, self.tmp / "h" / "kolaj6.png").durum, bs.Durum.TAMAM)


class GorunurlukKareleri(Taban):
    """T-P3 görünürlük satırları: her örnek çözülmeli, yüz modeli her kareye cevap vermeli."""

    PAKET = {"kamera_plani": {"duzen": "tek", "neden": "kamera_buyuk"}}

    @staticmethod
    def _bulucu(bolgeler):
        return [[(0.5, 0.5, 0.3, 0.3)] for _ in bolgeler]

    def test_tam_kare_seti(self):
        a = self.al("sesli.mp4").deger
        s = kk.kareler(a, self.tmp / "kr", sure_sn=4.0, paket=self.PAKET, bulucu=self._bulucu)
        self.assertIs(s.durum, bs.Durum.TAMAM, s.neden)
        ks = s.deger
        self.assertEqual(tuple(ks.zamanlar), tuple(i * 0.5 for i in range(8)))
        self.assertEqual(len(ks.yollar), 8)
        self.assertEqual((ks.sonuc["kare"], ks.sonuc["yuzlu_kare"], ks.sonuc["onay"]), (8, 8, True))

    def test_bir_ornek_eksikse_gecicidir(self):
        a = self.al("sesli.mp4").deger
        asil = kk._kos

        def bir_eksik(cmd, zaman_asimi=180):
            r = asil(cmd, zaman_asimi)
            for p in sorted(pathlib.Path(self.tmp / "kr").glob("*.png"))[-1:]:
                p.unlink()
            return r

        with mock.patch.object(kk, "_kos", bir_eksik):
            s = kk.kareler(a, self.tmp / "kr", sure_sn=4.0, paket=self.PAKET, bulucu=self._bulucu)
        self.assertEqual((s.durum, s.deger), (bs.Durum.GECICI, None))

    def test_bir_yuz_sonucu_eksikse_gecicidir(self):
        a = self.al("sesli.mp4").deger
        s = kk.kareler(a, self.tmp / "kr", sure_sn=4.0, paket=self.PAKET, bulucu=lambda b: self._bulucu(b)[:-1])
        self.assertEqual((s.durum, s.deger), (bs.Durum.GECICI, None))

    def test_okunamayan_kare_gecicidir(self):
        a = self.al("sesli.mp4").deger
        asil = kk._kos

        def biri_bozuk(cmd, zaman_asimi=180):
            r = asil(cmd, zaman_asimi)
            for p in sorted(pathlib.Path(self.tmp / "kr").glob("*.png"))[2:3]:
                p.write_bytes(b"png degil")
            return r

        with mock.patch.object(kk, "_kos", biri_bozuk):
            s = kk.kareler(a, self.tmp / "kr", sure_sn=4.0, paket=self.PAKET, bulucu=self._bulucu)
        self.assertEqual((s.durum, s.deger), (bs.Durum.GECICI, None))


class TeslimKaniti(Taban):
    """T-F3: kanıtı olmayan model aşaması için kayıt (oy) yazılmaz."""

    def test_teslim_kaniti_olmadan_oy_kaydi_yazilmaz(self):
        a = self.al("sesli.mp4").deger
        for asama in ("inceleme", "juri_neon", "juri_astra"):
            with self.subTest(asama):
                with self.assertRaises(kk.KanitYok):
                    kk.asama_kaydi(asama, a, fx.girdi(asama, [a.sha256]), {"onay": True, "puan": 4.5}, None, simdi=fx.SIMDI)

    def test_kanit_ebeveyni_tutamac_degilse_kayit_yazilmaz(self):
        a = self.al("sesli.mp4").deger
        yabanci = kk.Kanit(self.tmp / "x.png", "c" * 64, "kolaj", "d" * 64, "kolaj_6", 1, ())
        with self.assertRaises(kk.KanitYok):
            kk.asama_kaydi("juri_astra", a, fx.girdi("juri_astra", [a.sha256, "c" * 64]), {"onay": True}, yabanci, simdi=fx.SIMDI)

    def test_bozuk_gorsel_girdi_kanit_uretmez(self):
        a = self.al("sesli.mp4").deger
        with mock.patch.object(kk, "_birlestir", lambda ff, kareler_, cikti: pathlib.Path(cikti).write_bytes(b"")):
            s = kk.kolaj(a, 4.0, self.tmp / "k" / "kolaj6.png")
        self.assertEqual((s.durum, s.deger), (bs.Durum.GECICI, None))


class B4Ureticiler(Taban):
    """B4 (adım 7 payı): jüri vekili ve Astra kolajı — gerçek üreticinin kanıtı dikişten ve okuyucunun A12 koşullarından geçer."""

    def _dene(self, asama, a, k):
        self.assertIsNone(kk.dikis_dogrula(k.yol, k, a))
        g = kk.asama_girdisi(asama, kural=dict(fx.KURAL4), istem_surumu=1, girdi_ozetleri=[a.sha256, k.sha256],
                             metin_ozeti=kko._ozet(fx.PAKET), esikler=dict(fx.ESIKLER))
        kayit = kk.asama_kaydi(asama, a, g, {"onay": True, "puan": 7.5}, k, simdi=fx.SIMDI)
        # okuyucunun (klip_kanit_oku) aşama koşulları: alan kümesi, rol, anahtar, jüri dökümü, kanıt ve ebeveyni girdide
        self.assertEqual(set(kayit["girdi"]), set(kko.GIRDI_ALANLARI))
        self.assertEqual(kayit["girdi"]["rol"], asama)
        self.assertEqual(kayit["anahtar"], kko.asama_anahtari(asama, kayit["girdi"]))
        self.assertEqual(kayit["girdi"]["metin_ozeti"], kko._ozet(fx.PAKET))
        self.assertEqual(kayit["kanit"], k.kayit())
        self.assertEqual(kayit["kanit"]["ebeveyn_sha256"], kayit["medya_sha256"])
        self.assertIn(kayit["kanit"]["sha256"], kayit["girdi"]["girdi_ozetleri"])
        self.assertIn(kayit["kanit"]["ebeveyn_sha256"], kayit["girdi"]["girdi_ozetleri"])
        self.assertIs(kk.gecerli(kayit, asama, a, g), True)
        baska_paket = dict(fx.PAKET, klip_bitis_sn=141.0)                 # döküm/zamanlama değişti: jüri yeniden yargılar
        g2 = kk.asama_girdisi(asama, kural=dict(fx.KURAL4), istem_surumu=1, girdi_ozetleri=[a.sha256, k.sha256],
                              metin_ozeti=kko._ozet(baska_paket), esikler=dict(fx.ESIKLER))
        self.assertIs(kk.gecerli(kayit, asama, a, g2), False)
        pathlib.Path(k.yol).write_bytes(b"degisti")
        with self.assertRaises(ba.AnlikBozuldu):
            kk.dikis_dogrula(k.yol, k, a)

    def test_gercek_uretici_kaniti_okuyucudan_gecer_juri_neon_vekili(self):
        a = self.al("sesli.mp4").deger
        k = kk.vekil(a, self.tmp / "j", kk.akis_yokla(a, beklenen_sure_sn=4.0).deger).deger
        self._dene("juri_neon", a, k)

    def test_gercek_uretici_kaniti_okuyucudan_gecer_astra_kolaji(self):
        a = self.al("sesli.mp4").deger
        k = kk.kolaj(a, 4.0, self.tmp / "k" / "kolaj6.png").deger
        self._dene("juri_astra", a, k)


if __name__ == "__main__":
    unittest.main()
