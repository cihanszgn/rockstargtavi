"""neon-astra v4 adım 5 — anlık görüntü deposu kapasitesi ve temizliği (A1–A6; T-A1 … T-A11).

Bütün depolar geçici dizindedir; gerçek `D:\\komixi-anlik` köküne dokunulmaz. Sınırlar ve boş alan `bm_anlik`
dikişlerinden (`_sinirlar`, `_bos_alan`, `_birim_var`) verilir.
"""
import os
import pathlib
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import bm_anlik as ba  # noqa: E402
import bm_sonuc as bs  # noqa: E402
import yaris_duzenegi as yd  # noqa: E402

GUN = 86400.0
COK = 1 << 50
DURUM_ANAHTARLARI = {"boyut", "sinir", "bos_alan", "duraklatildi", "neden", "sabitli_boyut"}

OLDUREN = r"""
import os, sys
sys.path.insert(0, sys.argv[1])
import bm_anlik as ba
ba._bos_alan = lambda kok: 1 << 50
def oldur(kaynak, gecici, sha, n):
    with open(ba._uzun(gecici), "r+b") as g:
        g.write(b"yarim")
    os._exit(9)                      # kopyacı kopya ortasında ölür: temizlik kodu çalışmaz
ba._kopyala = oldur
ba.al(sys.argv[2], kok=sys.argv[3])
"""


def uzun(yol) -> str:
    return ba._uzun(yol)


def serbest_sil(yol):
    for kok, _, dosyalar in os.walk(uzun(yol)):
        for d in dosyalar:
            try:
                os.chmod(os.path.join(kok, d), stat.S_IWRITE | stat.S_IREAD)
            except OSError:
                pass
    shutil.rmtree(uzun(yol), ignore_errors=True)


class Taban(unittest.TestCase):
    AZAMI, TABAN = COK, 0

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="v4a-"))
        self.addCleanup(serbest_sil, self.tmp)
        self.kok = self.tmp / "depo"
        self.bos = COK
        self.yama(ba, "_sinirlar", lambda: (self.AZAMI, self.TABAN, 14 * GUN))
        self.yama(ba, "_bos_alan", lambda kok: self.bos)
        self.simdi = time.time()

    def yama(self, nesne, ad, deger):
        y = mock.patch.object(nesne, ad, deger)
        y.start()
        self.addCleanup(y.stop)

    def kaynak(self, ad, veri) -> pathlib.Path:
        yol = self.tmp / ad
        yol.write_bytes(veri)
        return yol

    def al(self, ad, veri):
        return ba.al(self.kaynak(ad, veri), kok=self.kok)

    def girdi(self, ad, veri, *, yas_gun=0.0) -> ba.Anlik:
        s = self.al(ad, veri)
        self.assertIs(s.durum, bs.Durum.TAMAM, s)
        if yas_gun:
            self.yaslandir(s.deger.yol.with_suffix(".iz"), yas_gun)
        return s.deger

    def yaslandir(self, yol, gun):
        an = self.simdi - gun * GUN
        os.utime(uzun(yol), (an, an))

    def dosyalar(self) -> set[str]:
        """Depodaki bütün düzenli dosyalar (kilit dosyası hariç), köke göreli."""
        cikti, kok = set(), uzun(self.kok)
        for ust, _, adlar in os.walk(kok):
            for a in adlar:
                g = os.path.relpath(os.path.join(ust, a), kok).replace("\\", "/")
                if g != ba.KILIT_AD:
                    cikti.add(g)
        return cikti

    def ad(self, anlik, uzanti=".mp4") -> str:
        return f"{anlik.sha256[:2]}/{anlik.sha256}{uzanti}"

    def temizle(self, referanslar):
        return ba.temizle(referanslar, simdi=self.simdi, kok=self.kok)

    def oldur(self, kaynak):
        r = subprocess.run([sys.executable, "-B", "-c", OLDUREN, str(KOK / "tools"), str(kaynak), str(self.kok)],
                           capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 9, r.stderr)


class Kapasite(Taban):
    """T-A1, T-A2, T-A4, T-A10 ve kök konumu."""
    AZAMI, TABAN = 2500, 10_000

    def test_es_zamanli_girisler_siniri_asamaz(self):
        asil, kapi, bekleyen, sonuc = ba._kopyala, threading.Event(), [], {}

        def bekleyen_kopya(*a):
            bekleyen.append(1)
            kapi.wait(20)
            return asil(*a)

        self.yama(ba, "_kopyala", bekleyen_kopya)
        kaynaklar = [self.kaynak(f"k{i}.mp4", bytes([65 + i]) * 1000) for i in range(3)]
        isler = [threading.Thread(target=lambda i=i, k=k: sonuc.__setitem__(i, ba.al(k, kok=self.kok)))
                 for i, k in enumerate(kaynaklar)]
        for t in isler:
            t.start()
        son = time.monotonic() + 20
        while len(bekleyen) + len(sonuc) < 3 and time.monotonic() < son:
            time.sleep(0.01)
        ayrilan = sum(os.path.getsize(self.kok / d) for d in self.dosyalar())
        kapi.set()
        for t in isler:
            t.join(20)
        self.assertLessEqual(ayrilan, self.AZAMI)                       # yer kullanılmadan önce ayrıldı (A2)
        self.assertEqual(sorted(s.durum.value for s in sonuc.values()), ["gecici", "tamam", "tamam"])
        self.assertEqual([s.neden for s in sonuc.values() if s.durum is bs.Durum.GECICI], ["anlik_depo_dolu"])
        self.assertEqual(ba.durum(self.kok)["boyut"], 2000)
        self.assertFalse([d for d in self.dosyalar() if d.startswith("gecici/")])

    def test_ayirmadan_sonra_buyuyen_kaynak_ayrilan_boyu_asamaz(self):
        kaynak, yazilan, asil = self.kaynak("k.mp4", b"A" * 1000), [], ba._ac

        class Sayan:
            def __init__(self, f):
                self.f = f

            def write(self, veri):
                yazilan.append(len(veri))
                return self.f.write(veri)

            def __getattr__(self, ad):
                return getattr(self.f, ad)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return self.f.__exit__(*a)

        def sarmal(yol, kip="r", *a, **k):
            if "gecici" in str(yol) and kip == "r+b":
                with open(kaynak, "ab") as f:                           # ayırmadan sonra kaynak büyür
                    f.write(b"B" * 700)
                return Sayan(asil(yol, kip, *a, **k))
            return asil(yol, kip, *a, **k)

        self.yama(ba, "_ac", sarmal)
        s = ba.al(kaynak, kok=self.kok)
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "medya_yaziliyor"))
        self.assertLessEqual(sum(yazilan), 1000)                         # kopyacı ayrılan boyla sınırlı (A6)
        self.assertEqual(self.dosyalar(), set())

    def test_bos_alan_tabani_duraklatir(self):
        self.bos = self.TABAN + 500
        s = self.al("buyuk.mp4", b"x" * 1000)                           # ayırmadan sonra boş alan tabanın altına iner
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "anlik_depo_dolu"))
        self.assertEqual(self.dosyalar(), set())
        self.assertIs(self.al("kucuk.mp4", b"y" * 400).durum, bs.Durum.TAMAM)
        self.bos = self.TABAN - 1
        d = ba.durum(self.kok)
        self.assertEqual(set(d), DURUM_ANAHTARLARI)
        self.assertEqual((d["duraklatildi"], d["neden"], d["bos_alan"], d["boyut"], d["sinir"]),
                         (True, "bos_alan_az", self.TABAN - 1, 400, self.AZAMI))

    def test_duraklama_yokken_durum_sayilari_verir(self):
        self.girdi("a.mp4", b"a" * 300)
        self.assertEqual(ba.durum(self.kok), {"boyut": 300, "sinir": self.AZAMI, "bos_alan": COK,
                                              "duraklatildi": False, "neden": None, "sabitli_boyut": 0})

    def test_hepsi_referansli_sinir_ustunde_giris_durur_hicbir_sey_silinmez(self):
        a = self.girdi("a.mp4", b"a" * 1300, yas_gun=20)
        b = self.girdi("b.mp4", b"b" * 1200, yas_gun=20)
        once = self.dosyalar()
        rapor = self.temizle({a.sha256, b.sha256})
        self.assertEqual((rapor["silinen"], self.dosyalar()), ([], once))
        s = self.al("c.mp4", b"c" * 10)
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "anlik_depo_dolu"))
        d = ba.durum(self.kok, referanslar={a.sha256, b.sha256})
        self.assertEqual((d["duraklatildi"], d["neden"], d["boyut"], d["sabitli_boyut"]),
                         (True, "anlik_depo_dolu", 2500, 2500))

    def test_birim_yoksa_giris_durur_ve_baska_yere_yazilmaz(self):
        self.yama(ba, "_birim_var", lambda kok: False)
        s = self.al("a.mp4", b"a" * 10)
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "anlik_depo_yok"))
        self.assertFalse(self.kok.exists())                              # yedek birim yok (A1)
        d = ba.durum(self.kok)
        self.assertEqual((d["duraklatildi"], d["neden"]), (True, "anlik_depo_yok"))
        self.assertTrue(self.temizle(set())["atlandi"])

    def test_kok_depo_agacinin_icinde_olamaz(self):
        ic = KOK / "otomasyon" / "v4a-anlik-olmamali"
        s = ba.al(self.kaynak("a.mp4", b"a" * 10), kok=ic)
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "anlik_depo_yok"))
        self.assertFalse(ic.exists())


class Temizlik(Taban):
    """T-A3, T-A7, T-A9, T-A11."""

    def test_yalniz_suresi_dolmus_ve_referanssiz_silinir(self):
        eski = self.girdi("eski.mp4", b"1" * 100, yas_gun=15)
        eski_ref = self.girdi("eski_ref.mp4", b"2" * 100, yas_gun=15)
        yeni = self.girdi("yeni.mp4", b"3" * 100, yas_gun=13)
        yeni_ref = self.girdi("yeni_ref.mp4", b"4" * 100, yas_gun=1)
        rapor = self.temizle({eski_ref.sha256, yeni_ref.sha256})
        self.assertEqual(self.dosyalar(), {self.ad(x, u) for x in (eski_ref, yeni, yeni_ref) for u in (".mp4", ".iz")})
        self.assertEqual((rapor["atlandi"], rapor["silinen"], rapor["silinen_bayt"], rapor["hata"], rapor["boyut"]),
                         (False, [self.ad(eski)], 100, [], 300))
        for ad, veri in (("eski.mp4", b"1"), ("eski_ref.mp4", b"2"), ("yeni.mp4", b"3"), ("yeni_ref.mp4", b"4")):
            self.assertEqual((self.tmp / ad).read_bytes(), veri * 100)   # asıllara dokunulmaz

    def test_kanitsiz_referans_kumesiyle_hicbir_sey_silinmez(self):
        self.girdi("eski.mp4", b"1" * 100, yas_gun=40)
        once = self.dosyalar()
        rapor = self.temizle(None)
        self.assertEqual(self.dosyalar(), once)
        self.assertEqual((rapor["atlandi"], rapor["neden"], rapor["silinen"]), (True, "referans_kanitsiz", []))

    def test_numaralandirmadan_sonra_gelen_kullanim_girdiyi_korur(self):
        eski = self.girdi("eski.mp4", b"1" * 100, yas_gun=15)
        asil = ba._tara

        def tara_sonra_kullan(kok):
            cikti = asil(kok)
            os.utime(uzun(eski.yol.with_suffix(".iz")), None)            # liste alındıktan sonra girdi kullanıldı
            return cikti

        self.yama(ba, "_tara", tara_sonra_kullan)
        rapor = self.temizle(set())
        self.assertEqual(rapor["silinen"], [])
        self.assertIn(self.ad(eski), self.dosyalar())

    def test_izi_olmayan_girdi_silinmez_izi_simdiyle_olusur(self):
        eski = self.girdi("eski.mp4", b"1" * 100)
        os.unlink(eski.yol.with_suffix(".iz"))
        self.assertEqual(self.temizle(set())["silinen"], [])
        self.assertAlmostEqual(os.stat(eski.yol.with_suffix(".iz")).st_mtime, self.simdi, delta=2)

    def test_her_ad_turu_kendi_yasiyla_eslesir(self):
        saglam = self.girdi("saglam.mp4", b"s" * 100)
        bozuk = self.girdi("bozuk.mp4", b"b" * 100)
        os.chmod(bozuk.yol, stat.S_IWRITE | stat.S_IREAD)
        bozuk.yol.write_bytes(b"x" * 100)
        with self.assertRaises(ba.AnlikBozuldu):
            with ba.kullan(bozuk):
                pass
        self.oldur(self.kaynak("yarim.mp4", b"y" * 100))                 # ölen kopyacının artığı
        (self.kok / "not.txt").write_bytes(b"n" * 7)
        (self.kok / saglam.sha256[:2] / "yabanci.mp4").write_bytes(b"n" * 5)
        once = self.dosyalar()
        turler = sorted(d.split("/")[0] if d.split("/")[0] in ("gecici", "karantina") else d.rsplit(".", 1)[-1]
                        for d in once)
        self.assertEqual(turler, ["gecici", "iz", "karantina", "mp4", "mp4", "txt"])
        self.assertEqual(ba.durum(self.kok)["boyut"], 100 + 100 + 100 + 7 + 5)   # artık da sınıra sayılır
        self.assertEqual((self.temizle(set())["silinen"], self.dosyalar()), ([], once))   # hepsi genç
        for d in once:
            self.yaslandir(self.kok / d, 15)
        rapor = self.temizle(set())
        yabanci = {"not.txt", f"{saglam.sha256[:2]}/yabanci.mp4"}
        self.assertEqual(self.dosyalar(), yabanci)                       # ad tablosu dışındaki dosyaya dokunulmaz (A5)
        self.assertEqual(set(rapor["yabanci"]), yabanci)
        self.assertEqual(sorted(rapor["silinen"]), sorted(d for d in once - yabanci if not d.endswith(".iz")))
        self.assertEqual((rapor["silinen_bayt"], rapor["boyut"]), (300, 12))

    def test_salt_okunur_girdi_silinir_acik_tutamac_raporlanir(self):
        serbest = self.girdi("serbest.mp4", b"1" * 100, yas_gun=15)
        tutulan = self.girdi("tutulan.mp4", b"2" * 100, yas_gun=15)
        self.assertFalse(os.stat(serbest.yol).st_mode & stat.S_IWRITE)
        with open(tutulan.yol, "rb"):
            rapor = self.temizle(set())
        self.assertEqual(rapor["silinen"], [self.ad(serbest)])
        self.assertEqual(rapor["hata"], [f"{self.ad(tutulan)}: PermissionError"])
        self.assertEqual(self.dosyalar(), {self.ad(tutulan), self.ad(tutulan, ".iz")})
        self.assertFalse(os.stat(tutulan.yol).st_mode & stat.S_IWRITE)   # silinemeyen girdi salt okunur kalır
        self.assertEqual(self.temizle(set())["silinen"], [self.ad(tutulan)])

    def test_baglanti_ve_kavsak_atlanir_ve_raporlanir(self):
        self.girdi("a.mp4", b"a" * 100)
        dis = self.tmp / "dis"
        dis.mkdir()
        sha = yd.ozet(b"dis")
        hedef = dis / f"{sha}.mp4"
        hedef.write_bytes(b"d" * 50)
        self.yaslandir(hedef, 30)
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.kok / sha[:2]), str(dis)], capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.addCleanup(lambda: os.path.lexists(self.kok / sha[:2]) and os.rmdir(self.kok / sha[:2]))
        rapor = self.temizle(set())
        self.assertTrue(hedef.exists())
        self.assertEqual((rapor["atlanan_bag"], rapor["silinen"]), ([sha[:2]], []))
        self.assertEqual(ba.durum(self.kok)["boyut"], 100)


class UzunYol(Taban):
    """T-A8."""

    def test_uzun_yol_ve_turkce_harfler(self):
        self.kok = self.tmp / "İıŞğ depo" / ("u" * 110) / ("v" * 110)
        kaynak_dizin = self.tmp / "Işık İ"
        kaynak_dizin.mkdir()
        kaynak = kaynak_dizin / "Çığ İı.mp4"
        kaynak.write_bytes(b"k" * 100)
        s = ba.al(kaynak, kok=self.kok)
        self.assertIs(s.durum, bs.Durum.TAMAM, s)
        self.assertGreater(len(str(s.deger.yol)), 300)
        with ba.kullan(s.deger) as yol:
            with open(uzun(yol), "rb") as f:
                self.assertEqual(f.read(), b"k" * 100)
        self.assertEqual(ba.durum(self.kok)["boyut"], 100)
        self.yaslandir(s.deger.yol.with_suffix(".iz"), 15)
        self.assertEqual(self.temizle(set())["silinen"], [self.ad(s.deger)])
        self.assertEqual(self.dosyalar(), set())


class Paylasim(Taban):
    """T-A5, T-A6."""

    def test_ayni_ozet_iki_giris_tek_girdi(self):
        asil, kapi, bekleyen, sonuc = ba._kopyala, threading.Event(), [], {}

        def bekleyen_kopya(*a):
            bekleyen.append(1)
            kapi.wait(20)
            return asil(*a)

        self.yama(ba, "_kopyala", bekleyen_kopya)
        kaynak = self.kaynak("k.mp4", b"k" * 1000)
        isler = [threading.Thread(target=lambda i=i: sonuc.__setitem__(i, ba.al(kaynak, kok=self.kok))) for i in (0, 1)]
        for t in isler:
            t.start()
        son = time.monotonic() + 20
        while len(bekleyen) < 2 and time.monotonic() < son:
            time.sleep(0.01)
        self.assertEqual(len(bekleyen), 2)                               # ikisi de kopyaya girdi: kimse kimseyi beklemedi
        kapi.set()
        for t in isler:
            t.join(20)
        self.assertEqual([s.durum for s in sonuc.values()], [bs.Durum.TAMAM] * 2)
        a = sonuc[0].deger
        self.assertEqual(self.dosyalar(), {self.ad(a), self.ad(a, ".iz")})
        self.assertEqual(yd.dosya_ozeti(a.yol), a.sha256)

    def test_olen_kopyaci_kimseyi_bekletmez_artigi_sayilir(self):
        kaynak = self.kaynak("k.mp4", b"k" * 1000)
        self.oldur(kaynak)
        artik = [d for d in self.dosyalar() if d.startswith("gecici/")]
        self.assertEqual(len(artik), 1)
        t0 = time.monotonic()
        s = ba.al(kaynak, kok=self.kok)
        self.assertIs(s.durum, bs.Durum.TAMAM, s)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(self.dosyalar(), {self.ad(s.deger), self.ad(s.deger, ".iz"), artik[0]})
        self.assertEqual(ba.durum(self.kok)["boyut"], 2000)
        self.assertEqual(self.temizle(set())["silinen"], [])             # artık yalnız 14 gün kuralıyla gider
        self.yaslandir(self.kok / artik[0], 15)
        self.assertEqual(self.temizle({s.deger.sha256})["silinen"], [])  # özeti referanslıysa o da kalır
        self.assertEqual(self.temizle(set())["silinen"], [artik[0]])

    def test_kopya_sirasinda_disk_dolarsa_kendi_gecicisini_siler(self):
        asil = ba._ac

        class Dolu:
            def __init__(self, f):
                self.f = f

            def write(self, veri):
                raise OSError(28, "No space left on device")

            def __getattr__(self, ad):
                return getattr(self.f, ad)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return self.f.__exit__(*a)

        self.yama(ba, "_ac", lambda yol, kip="r", *a, **k:
                  Dolu(asil(yol, kip, *a, **k)) if kip == "r+b" else asil(yol, kip, *a, **k))
        s = self.al("k.mp4", b"k" * 1000)
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "os_hatasi:OSError"))
        self.assertEqual(self.dosyalar(), set())


if __name__ == "__main__":
    unittest.main()
