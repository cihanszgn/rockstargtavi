"""neon-astra v4 §3.1: bm_depo sözleşmesi (sıkı okuma, atomik yazma, çekirdek kilidi altında güncelleme)."""
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest

TOOLS = pathlib.Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import bm_depo  # noqa: E402

TUTAN = r"""
import sys, time, pathlib
sys.path.insert(0, sys.argv[1])
import bm_depo
def fn(m):
    pathlib.Path(sys.argv[3]).write_text("aldim")
    time.sleep(float(sys.argv[4]))
    return None, None
bm_depo.kilitli_guncelle(pathlib.Path(sys.argv[2]), fn, bekle_sn=5)
"""


class Temel(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.d = pathlib.Path(self._tmp.name)
        self.yol = self.d / "depo.json"


class SikiOkuma(Temel):
    def test_gecerli_dosya_sozluk_ve_ham_baytlari_doner(self):
        ham = b'{"a": 1, "b": {"c": [1, 2]}}'
        self.yol.write_bytes(ham)
        self.assertEqual(bm_depo.oku_sikica(self.yol), ({"a": 1, "b": {"c": [1, 2]}}, ham))

    def test_dosya_yoksa_depo_yok(self):
        with self.assertRaises(bm_depo.DepoYok):
            bm_depo.oku_sikica(self.yol)

    def test_bozuk_icerikler_depo_bozuk(self):
        ornekler = {"bos": b"", "cop": b"{yarim", "liste": b"[1]", "sayi": b"7", "metin": b'"x"', "null": b"null",
                    "cift_anahtar": b'{"tarih": "2026-12-18", "tarih": "2026-12-19"}',
                    "ic_cift_anahtar": b'{"a": {"x": 1, "x": 2}}', "nan": b'{"a": NaN}', "sonsuz": b'{"a": Infinity}',
                    "utf8_degil": b'{"a": "\xff"}', "artik": b'{"a": 1} {"b": 2}'}
        for ad, ham in ornekler.items():
            with self.subTest(ad):
                self.yol.write_bytes(ham)
                with self.assertRaises(bm_depo.DepoBozuk):
                    bm_depo.oku_sikica(self.yol)


class AtomikYazma(Temel):
    def test_donen_baytlar_dosyadaki_baytlardir_ve_geri_okunur(self):
        veri = {"ad": "şğü", "n": 3}
        ham = bm_depo.yaz_atomik(self.yol, veri)
        self.assertEqual(self.yol.read_bytes(), ham)
        self.assertEqual(json.loads(ham.decode("utf-8")), veri)
        self.assertEqual(bm_depo.oku_sikica(self.yol), (veri, ham))

    def test_gecici_dosya_kalmaz(self):
        bm_depo.yaz_atomik(self.yol, {"a": 1})
        self.assertEqual(sorted(p.name for p in self.d.iterdir()), ["depo.json"])

    def test_yazilamayan_veri_eski_dosyayi_bozmaz_ve_artik_birakmaz(self):
        self.yol.write_bytes(b'{"eski": 1}')
        with self.assertRaises((TypeError, ValueError)):
            bm_depo.yaz_atomik(self.yol, {"a": object()})
        with self.assertRaises((TypeError, ValueError)):
            bm_depo.yaz_atomik(self.yol, {"a": float("nan")})
        self.assertEqual(self.yol.read_bytes(), b'{"eski": 1}')
        self.assertEqual(sorted(p.name for p in self.d.iterdir()), ["depo.json"])

    def test_sozluk_olmayan_veri_yazilmaz(self):
        with self.assertRaises((TypeError, ValueError)):
            bm_depo.yaz_atomik(self.yol, [1, 2])
        self.assertFalse(self.yol.exists())


class KilitliGuncelleme(Temel):
    def test_dosya_yokken_fn_none_alir_yeni_yazilir_sonuc_doner(self):
        gorulen = []

        def fn(m):
            gorulen.append(m)
            return {"n": 1}, "sonuc"

        self.assertEqual(bm_depo.kilitli_guncelle(self.yol, fn, bekle_sn=1), "sonuc")
        self.assertEqual(gorulen, [None])
        self.assertEqual(bm_depo.oku_sikica(self.yol)[0], {"n": 1})

    def test_var_olan_icerik_fn_e_verilir(self):
        self.yol.write_bytes(b'{"n": 4}')
        self.assertEqual(bm_depo.kilitli_guncelle(self.yol, lambda m: ({"n": m["n"] + 1}, m["n"]), bekle_sn=1), 4)
        self.assertEqual(bm_depo.oku_sikica(self.yol)[0], {"n": 5})

    def test_fn_none_donerse_dosya_baytlari_degismez(self):
        ham = b'{"n":   4}'
        self.yol.write_bytes(ham)
        self.assertEqual(bm_depo.kilitli_guncelle(self.yol, lambda m: (None, "dokunma"), bekle_sn=1), "dokunma")
        self.assertEqual(self.yol.read_bytes(), ham)

    def test_bozuk_dosyada_fn_depo_bozuk_nesnesi_alir_ve_dosya_kendiliginden_onarilmaz(self):
        self.yol.write_bytes(b"{yarim")
        gorulen = []
        bm_depo.kilitli_guncelle(self.yol, lambda m: (gorulen.append(m), (None, None))[1], bekle_sn=1)
        self.assertIsInstance(gorulen[0], bm_depo.DepoBozuk)
        self.assertEqual(self.yol.read_bytes(), b"{yarim")

    def test_fn_hata_verirse_dosya_degismez_ve_kilit_birakilir(self):
        self.yol.write_bytes(b'{"n": 4}')

        def patla(m):
            raise RuntimeError("fn hatasi")

        with self.assertRaises(RuntimeError):
            bm_depo.kilitli_guncelle(self.yol, patla, bekle_sn=1)
        self.assertEqual(self.yol.read_bytes(), b'{"n": 4}')
        self.assertEqual(bm_depo.kilitli_guncelle(self.yol, lambda m: (None, "serbest"), bekle_sn=1), "serbest")

    def test_kilit_dosyasi_yol_nokta_lock_tur_ve_silinmez(self):
        bm_depo.kilitli_guncelle(self.yol, lambda m: ({"n": 1}, None), bekle_sn=1)
        self.assertEqual(sorted(p.name for p in self.d.iterdir()), ["depo.json", "depo.json.lock"])

    def test_kilit_baska_surecteyken_kilit_alinamadi_fn_cagrilmaz_dosya_degismez(self):
        self.yol.write_bytes(b'{"n": 4}')
        isaret = self.d / "isaret.txt"
        p = subprocess.Popen([sys.executable, "-c", TUTAN, str(TOOLS), str(self.yol), str(isaret), "3"])
        try:
            for _ in range(500):
                if isaret.exists():
                    break
                threading.Event().wait(0.02)
            self.assertTrue(isaret.exists(), "tutan süreç kilidi alamadı")
            cagrildi = []
            with self.assertRaises(bm_depo.KilitAlinamadi):
                bm_depo.kilitli_guncelle(self.yol, lambda m: (cagrildi.append(1), ({"n": 99}, None))[1], bekle_sn=0.3)
            self.assertEqual(cagrildi, [])
            self.assertEqual(self.yol.read_bytes(), b'{"n": 4}')
        finally:
            p.wait(timeout=20)
        # tutan süreç bitince kilit çekirdekçe bırakılır: artık dosya kalsa da güncelleme yapılır
        self.assertEqual(bm_depo.kilitli_guncelle(self.yol, lambda m: ({"n": m["n"] + 1}, "tamam"), bekle_sn=2), "tamam")
        self.assertEqual(bm_depo.oku_sikica(self.yol)[0], {"n": 5})

    def test_olen_surecin_kilidi_kalmaz(self):
        isaret = self.d / "isaret.txt"
        p = subprocess.Popen([sys.executable, "-c", TUTAN, str(TOOLS), str(self.yol), str(isaret), "60"])
        for _ in range(500):
            if isaret.exists():
                break
            threading.Event().wait(0.02)
        p.kill()
        p.wait(timeout=20)
        self.assertEqual(bm_depo.kilitli_guncelle(self.yol, lambda m: ({"n": 1}, "aldim"), bekle_sn=3), "aldim")

    def test_es_zamanli_artirmalarda_kayip_guncelleme_olmaz(self):
        hatalar = []

        def isci():
            try:
                for _ in range(25):
                    bm_depo.kilitli_guncelle(self.yol, lambda m: ({"n": (m or {"n": 0})["n"] + 1}, None), bekle_sn=20)
            except Exception as e:  # noqa: BLE001
                hatalar.append(repr(e))

        isciler = [threading.Thread(target=isci) for _ in range(8)]
        for t in isciler:
            t.start()
        for t in isciler:
            t.join()
        self.assertEqual(hatalar, [])
        self.assertEqual(bm_depo.oku_sikica(self.yol)[0], {"n": 200})


if __name__ == "__main__":
    unittest.main()
