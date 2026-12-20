"""neon-astra v4 adım 11 — süpürme: hata matrisi (§8.4) dizini + boş kalan hücreler, çok süreçli manifest yazımı (§8.5).

Üretim kodu değişmez; buradaki testler bitmiş hat üzerinde koşar. Model, ağ, ssh, yükleme yok.
"""
import errno
import importlib
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import bm_sonuc as bs  # noqa: E402
import hata_matrisi as hm  # noqa: E402
import klip_kanit_oku as ko  # noqa: E402
import klip_manifest as km  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import sosyal_yayinla as sy  # noqa: E402
import test_v4_xm as xm  # noqa: E402
import v4_fikstur as f  # noqa: E402
from test_v4_k import _sil  # noqa: E402

DOLU = OSError(errno.ENOSPC, "No space left on device")


class HataMatrisi(unittest.TestCase):
    def test_her_hucre_dolu_ve_var_olan_bir_teste_bagli(self):
        self.assertEqual(set(hm.HUCRE), {(a, h) for a in hm.ASAMALAR for h in hm.ARIZALAR})
        for hucre, liste in hm.HUCRE.items():
            self.assertTrue(liste, hucre)
            for t in liste:
                with self.subTest(hucre=hucre, test=t):
                    dosya, sinif, ad = t.split("::")
                    self.assertTrue((KOK / dosya).is_file(), dosya)
                    m = importlib.import_module(pathlib.Path(dosya).stem)
                    self.assertTrue(callable(getattr(getattr(m, sinif, None), ad, None)), t)


class ManifestArizasi(xm._Taban):
    def setUp(self):
        super().setUp()
        self.yaz({"k4": xm.onaysiz_yayin(f.oge4())})

    def test_disk_dolunca_manifest_degismez_artik_kalmaz_kilit_birakilir(self):
        once = self.yol.read_bytes()
        asil = os.replace

        def dolu(kaynak, hedef):                      # yalnız manifestin kendi yeniden adlandırması başarısız
            if pathlib.Path(hedef) == self.yol:
                raise DOLU
            return asil(kaynak, hedef)
        with mock.patch.object(km.os, "replace", side_effect=dolu):
            with self.assertRaises(OSError):
                self.degistir(lambda o: {**o, "beklet": True})
            with self.assertRaises(OSError):          # KALICI sonuç üretmez; çağıran bunu GECICI sayar (bm_sonuc.calistir)
                self.yayinla()
        self.assertIs(bs.siniflandir(DOLU).durum, bs.Durum.GECICI)
        self.assertEqual(self.yol.read_bytes(), once)
        self.assertEqual(sorted(p.name for p in self.yol.parent.iterdir() if p.suffix == ".tmp"), [])
        self.degistir(lambda o: {**o, "beklet": True})                    # kilit bırakılmış: sonraki yazım geçer
        self.assertEqual((self.disk()["rev"], self.oge()["beklet"]), (6, True))

    def test_uzak_disk_dolunca_ad_baglanmaz_yayinda_yazilmaz(self):
        def dolu(gecici_ad, veri):
            raise DOLU
        self.uzak.kanca = dolu
        once = self.yol.read_bytes()
        s = self.yayinla()
        self.assertEqual((s.durum, s.neden), (bs.Durum.GECICI, "aktarim"))
        self.assertEqual((self.uzak.son_adlar(), self.yol.read_bytes()), ([], once))
        self.uzak.kanca = None
        self.assertIs(self.yayinla().durum, bs.Durum.TAMAM)               # arıza geçince aynı klip tamamlanır
        self.assertEqual(len(self.uzak.son_adlar()), 4)


class GonderimArizasi(xm._Gonderici):
    def test_niyet_yazilamazsa_oturum_acilmaz(self):
        self.klip_yaz({"k4": self.oge()})
        once, ag = self.klip.read_bytes(), xm.OturumAg()
        with mock.patch.object(sy, "kayit_yaz", side_effect=DOLU):
            with self.assertRaises(OSError):
                self.kos(ag)
        self.assertEqual((ag.govdeler, ag.oturumlar), ([], {}))            # sayaç = gözlenen gönderim = 0
        self.assertEqual(self.klip.read_bytes(), once)
        g, hata, _ = self.kos(ag)                                          # arıza geçince tek gönderim
        self.assertEqual((g, hata, len(ag.govdeler)), (1, [], 1))


ISCI = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import klip_manifest as km
yol, oge, adet, basla = sys.argv[2], sys.argv[3], int(sys.argv[4]), float(sys.argv[5])
time.sleep(max(0.0, basla - time.time()))
tamam = 0
for _ in range(adet):
    try:
        km.guncelle(oge, lambda o: ({**o, "sayac": o.get("sayac", 0) + 1}, None), yol=yol)
        tamam += 1
    except PermissionError:      # Windows: okuyucu dosyayı açık tutarken yeniden adlandırma; yazım hiç olmadı
        pass
print(tamam)
"""


class ManifestStresi(unittest.TestCase):
    SUREC, ADET = 6, 12

    def test_cok_surecli_yazimda_her_gozlem_gecerli_sayilar_esit(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="v4s-"))
        self.addCleanup(_sil, tmp)
        yol = tmp / "klipler.json"
        ogeler = {k: f.kucuk_oge("derleme", k) for k in ("d0", "d1")}
        yol.write_bytes(ks.e_json({**f.manifest(ogeler), "rev": 5}).encode("utf-8"))
        basla = time.time() + 2.0
        isciler = [subprocess.Popen([sys.executable, "-B", "-c", ISCI, str(KOK / "tools"), str(yol), f"d{i % 2}",
                                     str(self.ADET), repr(basla)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                   for i in range(self.SUREC)]
        self.addCleanup(lambda: [p.kill() for p in isciler])
        gozlem, onceki, erisim = 0, 5, 0
        while any(p.poll() is None for p in isciler):
            try:
                ham = yol.read_bytes()
            except PermissionError:                   # Windows: yeniden adlandırma anında kilitsiz okuma; geçici, sayılır
                erisim += 1
                continue
            m = ko.manifest_coz(ham)                  # katı çözücü: yarım ya da bozuk bayt ManifestBozuk verir
            toplam = sum(o.get("sayac", 0) for o in m["ogeler"].values())
            self.assertEqual(m["rev"] - 5, toplam)
            self.assertGreaterEqual(m["rev"], onceki)
            gozlem, onceki = gozlem + 1, m["rev"]
        tamam = []
        for p in isciler:
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, err.decode("utf-8", "replace")[-400:])
            tamam.append(int(out.decode("ascii").strip()))
        son = km.oku(yol)
        self.assertEqual(son["rev"] - 5, sum(tamam))
        for k in ("d0", "d1"):
            self.assertEqual(son["ogeler"][k].get("sayac", 0), sum(t for i, t in enumerate(tamam) if f"d{i % 2}" == k))
        self.assertGreater(gozlem, 0)
        self.assertGreater(sum(tamam), 0)
        self.assertEqual(tamam, [self.ADET] * self.SUREC)   # heyet-1 C02: B08 tekrarıyla her işlem tam bir kez tamamlanır
        self.assertEqual(sorted(p.name for p in tmp.iterdir() if p.suffix == ".tmp"), [])
        print(f"\nmanifest stresi: {self.SUREC}x{self.ADET}, tamamlanan {sum(tamam)}, gozlem {gozlem}, erisim reddi {erisim}", file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
