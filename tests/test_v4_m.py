"""neon-astra v4 adım 4 — `bm_anlik` çekirdeği: T-M1 (tek giriş), T-M3 (depo girdisi satırları), T-M5 (eksik medya),
`cikar`, `canli_esit` ve §8.3 düzeneğinin giriş / aşama sınırı satırları.

Bütün depolar geçici dizindedir. Beklenen değerler plandan (TASARIM-v4 §2 M1–M5, §3.6, §4.1) ve `hashlib`'ten gelir.
"""
import hashlib
import os
import pathlib
import re
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_anlik as ba  # noqa: E402
import bm_sonuc as bs  # noqa: E402
import klip_kanit as kk  # noqa: E402
import v4_fikstur as fx  # noqa: E402
import yaris_duzenegi as yd  # noqa: E402

# bs.Durum her kullanımda çözülür: test_v4_f bm_sonuc'u yeniden yükler, modül düzeyi kopya bayatlar


def _serbest_sil(yol):
    for p in pathlib.Path(yol).rglob("*"):
        try:
            os.chmod(p, stat.S_IWRITE | stat.S_IREAD)
        except OSError:
            pass
    shutil.rmtree(yol, True)


class Taban(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="v4m-"))
        y = mock.patch.object(ba, "_bos_alan", lambda kok: 1 << 50)   # sınama diski dolu olsa da taban kuralına takılmaz
        y.start()
        self.addCleanup(y.stop)
        self.addCleanup(_serbest_sil, self.tmp)
        self.depo = self.tmp / "depo"
        self.canli = self.tmp / "klip" / "a.mp4"
        self.canli.parent.mkdir()
        self.canli.write_bytes(yd.A)

    def al(self, yol=None):
        return ba.al(yol or self.canli, kok=self.depo)

    def girdiler(self):
        return sorted(p for p in self.depo.rglob("*.mp4") if p.parent.name != "karantina")

    def karantina(self):
        return sorted((self.depo / "karantina").glob("*")) if (self.depo / "karantina").is_dir() else []


class TekGiris(Taban):
    """T-M1."""

    def test_al_icerik_adresli_salt_okunur_girdi_dondurur(self):
        s = self.al()
        self.assertIs(s.durum, bs.Durum.TAMAM)
        a = s.deger
        d = hashlib.sha256(yd.A).hexdigest()
        self.assertEqual((a.sha256, a.boyut), (d, len(yd.A)))
        self.assertEqual(pathlib.Path(a.yol), self.depo / d[:2] / f"{d}.mp4")      # §4.1 ad tablosu
        self.assertEqual(pathlib.Path(a.yol).read_bytes(), yd.A)
        self.assertFalse(os.access(a.yol, os.W_OK), "girdi salt okunur olmalı")
        self.assertTrue((self.depo / d[:2] / f"{d}.iz").is_file())
        self.assertEqual((self.depo / d[:2] / f"{d}.iz").stat().st_size, 0)
        self.assertEqual(self.canli.read_bytes(), yd.A, "kaynağa dokunulmaz")
        self.assertEqual(list((self.depo / "gecici").glob("*")), [], "temiz bitişte geçici dosya kalmaz")

    def test_ayni_baytlar_tek_girdi_farkli_baytlar_ayri_girdi(self):
        ilk = self.al().deger
        kopya = self.tmp / "klip" / "kopya.mp4"
        kopya.write_bytes(yd.A)
        self.assertEqual(self.al(kopya).deger, ilk)
        self.assertEqual(len(self.girdiler()), 1)
        baska = self.tmp / "klip" / "b.mp4"
        baska.write_bytes(yd.B)
        b = self.al(baska).deger
        self.assertEqual(b.sha256, hashlib.sha256(yd.B).hexdigest())
        self.assertEqual(len(self.girdiler()), 2)

    def test_tutamac_degismezdir(self):
        a = self.al().deger
        with self.assertRaises(Exception):
            a.sha256 = "0" * 64

    def test_depodaki_bozuk_girdi_karantinaya_alinir_ve_yeniden_kopyalanir(self):
        a = self.al().deger
        yd._girdi_kalici_degis(a.yol)
        s = self.al()
        self.assertIs(s.durum, bs.Durum.TAMAM)
        self.assertEqual(pathlib.Path(s.deger.yol).read_bytes(), yd.A)
        k = self.karantina()
        self.assertEqual(len(k), 1)
        self.assertRegex(k[0].name, r"^[0-9a-f]{64}\.\d+\.[0-9a-f]{8}\.mp4$")
        self.assertTrue(k[0].name.startswith(a.sha256))

    def test_kaynak_kopya_sirasinda_degisirse_medya_yaziliyor(self):
        for ad, eylem in (("buyudu", lambda y: open(y, "ab").write(b"ek")), ("ayni_boy", yd._ayni_boy_ayni_mtime)):
            with self.subTest(ad):
                self.canli.write_bytes(yd.A)
                with yd.acilista(ba, self.canli, 2, eylem) as durum:
                    s = self.al()
                self.assertTrue(durum["oldu"], "eylem ikinci açılıştan önce çalışmalı")
                self.assertEqual((s.durum, s.neden, s.deger), (bs.Durum.GECICI, "medya_yaziliyor", None))
                self.assertEqual(self.girdiler(), [])
                self.assertEqual(list((self.depo / "gecici").glob("*")), [], "temiz hatada kendi geçici dosyası silinir")

    def test_depo_adlari_ad_tablosundaki_desenlerle_uretilir(self):
        a = self.al().deger
        adlar = {p.name for p in self.depo.rglob("*") if p.is_file()}
        self.assertEqual(adlar, {f"{a.sha256}.mp4", f"{a.sha256}.iz", "anlik.lock"})


class EksikMedya(Taban):
    """T-M5: yok / dizin / sıfır bayt / okunamıyor → tutamaç yok, bs.Durum.GECICI; depoda iz kalmaz."""

    def _bekle(self, s):
        self.assertEqual((s.durum, s.neden, s.deger), (bs.Durum.GECICI, bs.MEDYA_YOK, None))
        self.assertEqual(self.girdiler(), [])

    def test_olmayan_yol(self):
        self._bekle(self.al(self.tmp / "yok.mp4"))

    def test_dizin(self):
        self._bekle(self.al(self.tmp / "klip"))

    def test_sifir_bayt(self):
        bos = self.tmp / "klip" / "bos.mp4"
        bos.write_bytes(b"")
        self._bekle(self.al(bos))

    def test_okunamayan_dosya(self):
        asil = ba._ac

        def reddet(yol, *a, **k):
            if os.path.basename(str(yol)) == "a.mp4":
                raise PermissionError(13, "erişim yok")
            return asil(yol, *a, **k)

        ba._ac = reddet
        self.addCleanup(setattr, ba, "_ac", asil)
        self._bekle(self.al())

    def test_ozetsiz_kayit_hicbir_tutamac_icin_gecerli_degildir(self):
        a = self.al().deger
        g = fx.girdi("prob", [a.sha256])
        kayit = kk.asama_kaydi("prob", kk.METIN_YALNIZ, g, {"video": True}, None, simdi=fx.SIMDI)
        self.assertIsNone(kayit["medya_sha256"])
        self.assertFalse(kk.gecerli(kayit, "prob", a, g))
        self.assertFalse(kk.gecerli(kayit, "prob", kk.METIN_YALNIZ, g), "yalnız-metin kaydı yeniden kullanılmaz")
        tam = kk.asama_kaydi("prob", a, g, {"video": True}, None, simdi=fx.SIMDI)
        self.assertEqual(tam["medya_sha256"], a.sha256)
        self.assertTrue(kk.gecerli(tam, "prob", a, g))
        self.assertFalse(kk.gecerli({**tam, "medya_sha256": None}, "prob", a, g))


class Sandvic(Taban):
    """T-M3 depo girdisi satırları: açılış ve kapanış doğrulaması; uyuşmazlık → `AnlikBozuldu` + karantina."""

    def test_degismeyen_girdide_asama_calisir_ve_iz_tazelenir(self):
        a = self.al().deger
        iz = pathlib.Path(a.yol).with_suffix(".iz")
        os.utime(iz, (1, 1))
        with ba.kullan(a) as yol:
            self.assertEqual(pathlib.Path(yol).read_bytes(), yd.A)
        self.assertGreater(iz.stat().st_mtime, 1_000_000)
        self.assertEqual(self.karantina(), [])

    def test_iz_dosyasi_yoksa_simdiki_zamanla_olusturulur(self):
        a = self.al().deger
        iz = pathlib.Path(a.yol).with_suffix(".iz")
        iz.unlink()
        with ba.kullan(a):
            pass
        self.assertTrue(iz.is_file())

    def test_asamadan_once_degisen_girdi_asamayi_baslatmaz(self):
        a = self.al().deger
        yd._girdi_kalici_degis(a.yol)
        calisti = []
        with self.assertRaises(ba.AnlikBozuldu):
            with ba.kullan(a):
                calisti.append(1)
        self.assertEqual(calisti, [], "açılış doğrulaması geçmeden aşama gövdesi çalışmamalı")
        self.assertFalse(pathlib.Path(a.yol).exists())
        self.assertEqual(len(self.karantina()), 1)

    def test_asama_sirasinda_degisen_girdi_sonucu_dusurur(self):
        a = self.al().deger
        with self.assertRaises(ba.AnlikBozuldu):
            with ba.kullan(a) as yol:
                yd._girdi_kalici_degis(yol)
        self.assertFalse(pathlib.Path(a.yol).exists())
        self.assertEqual(len(self.karantina()), 1)

    def test_silinen_girdi_anlik_yok(self):
        a = self.al().deger
        yd._girdi_sil(a.yol)
        with self.assertRaises(ba.AnlikYok):
            with ba.kullan(a):
                self.fail("gövde çalışmamalı")
        a2 = self.al().deger
        with self.assertRaises(ba.AnlikYok):
            with ba.kullan(a2) as yol:
                yd._girdi_sil(yol)

    def test_asama_siniri_bozulmayi_gecici_medya_degisti_olarak_siniflar(self):
        a = self.al().deger

        def asama():
            with ba.kullan(a) as yol:
                yd._girdi_kalici_degis(yol)
                return bs.Sonuc.tamam({"onay": True})

        s = bs.calistir("inceleme", asama)
        self.assertEqual((s.durum, s.neden, s.deger), (bs.Durum.GECICI, "medya_degisti", None))

    def test_govdedeki_hata_dogrulama_hatasiyla_ortulmez(self):
        a = self.al().deger
        with self.assertRaises(KeyError):
            with ba.kullan(a):
                raise KeyError("asama hatasi")


class CikarVeCanli(Taban):
    def test_cikar_hedefe_ayni_baytlari_yazar(self):
        a = self.al().deger
        hedef = self.tmp / "cikti" / "x.mp4"
        hedef.parent.mkdir()
        ba.cikar(a, hedef)
        self.assertEqual(hedef.read_bytes(), yd.A)
        self.assertTrue(os.access(hedef, os.W_OK), "dışarı çıkan kopya salt okunur değildir")

    def test_cikar_hedef_ozeti_tutmazsa_hata_verir_ve_hedefi_birakmaz(self):
        a = self.al().deger
        hedef = self.tmp / "x.mp4"
        asil = ba._ac

        class Bozan:
            def __init__(self, f):
                self.f = f

            def write(self, veri):
                return self.f.write(b"\0" * len(veri))

            def __getattr__(self, ad):
                return getattr(self.f, ad)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return self.f.__exit__(*a)

        def sarmal(yol, kip="r", *a_, **k):
            f = asil(yol, kip, *a_, **k)
            return Bozan(f) if "w" in kip and str(yol).endswith("x.mp4") else f

        ba._ac = sarmal
        self.addCleanup(setattr, ba, "_ac", asil)
        with self.assertRaises(ba.AnlikBozuldu):
            ba.cikar(a, hedef)
        self.assertFalse(hedef.exists())

    def test_canli_esit(self):
        a = self.al().deger
        self.assertEqual((ba.canli_esit(a, self.canli).durum, ba.canli_esit(a, self.canli).deger), (bs.Durum.TAMAM, True))
        self.canli.write_bytes(yd.B)
        self.assertEqual(ba.canli_esit(a, self.canli).deger, False)
        self.canli.unlink()
        s = ba.canli_esit(a, self.canli)
        self.assertEqual((s.durum, s.neden, s.deger), (bs.Durum.GECICI, bs.MEDYA_YOK, None))


class YarisSatirlari(Taban):
    """§8.3: giriş sınırı × sekiz canlı yol eylemi; aşama sınırı × iki depo girdisi eylemi."""

    def test_giris_sinirinda_canli_dosya_degisirse_karisik_bayt_girmez(self):
        izinli = {yd.ozet(yd.A), yd.ozet(yd.B), yd.ozet(yd.B_UZUN)}
        for ad, eylem in yd.CANLI_EYLEMLER.items():
            for kacinci in (1, 2):
                with self.subTest(eylem=ad, acilis=kacinci):
                    _serbest_sil(self.depo)
                    self.canli.write_bytes(yd.A)
                    with yd.acilista(ba, self.canli, kacinci, eylem) as durum:
                        s = self.al()
                    self.assertTrue(durum["oldu"])
                    self.assertEqual(yd.depo_tutarli(self.depo), [])
                    if s.durum is bs.Durum.TAMAM:
                        if kacinci == 1:        # eylem okumadan önce bitti: girdi = dosyanın o andaki tam hali
                            self.assertEqual(s.deger.sha256, yd.dosya_ozeti(self.canli))
                        else:
                            self.assertIn(s.deger.sha256, izinli)
                        self.assertEqual(yd.dosya_ozeti(s.deger.yol), s.deger.sha256)
                    else:
                        self.assertIs(s.durum, bs.Durum.GECICI)
                        self.assertIsNone(s.deger)
                        self.assertEqual(self.girdiler(), [])
                    if kacinci == 2 and ad != "A->B->A":
                        self.assertIs(s.durum, bs.Durum.GECICI, "kopya sırasında değişen kaynak tutamaç vermez")

    def test_asama_sinirinda_depo_girdisi_degisirse_gozlenen_ozet_hukme_baglanmaz(self):
        for ad, eylem in yd.DEPO_EYLEMLERI.items():
            for an in ("once", "sirasinda"):
                with self.subTest(eylem=ad, an=an):
                    _serbest_sil(self.depo)
                    a = self.al().deger
                    gozlem = yd.Gozlem()
                    hukum = []
                    if an == "once":
                        eylem(a.yol)

                    def asama():
                        with ba.kullan(a) as yol:
                            if an == "sirasinda":
                                eylem(yol)
                            if pathlib.Path(yol).exists():
                                gozlem.oku(yol)
                            sonuc = bs.Sonuc.tamam({"medya_sha256": a.sha256})
                        hukum.append(sonuc)
                        return sonuc

                    s = bs.calistir("inceleme", asama)
                    self.assertIs(s.durum, bs.Durum.GECICI)
                    self.assertEqual(hukum, [], "bozulan girdiyle üretilen sonuç sınırdan geçmez")
                    self.assertEqual(yd.depo_tutarli(self.depo), [])

    def test_degismeyen_girdide_gozlenen_ozet_tutamacin_ozetidir(self):
        a = self.al().deger
        gozlem = yd.Gozlem()
        with ba.kullan(a) as yol:
            gozlem.oku(yol)
        self.assertEqual(yd.gozlem_bagli(gozlem, a.sha256), [])
        self.assertEqual(yd.gozlem_bagli(gozlem, "f" * 64), [a.sha256])


if __name__ == "__main__":
    unittest.main()
