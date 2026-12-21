"""Regression: ffmpeg infers the container from the output suffix; '<rol>.tmp' made it fail."""
import hashlib
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))

import bm_anlik  # noqa: E402
import klip_manifest  # noqa: E402

VERI = b"kaynak-baytlari"


class HazirlaUzantiTest(unittest.TestCase):
    def test_ara_dosyalar_ffmpeg_uzantisi_tasir(self):
        gorulen = {}

        def ff(rol, kaynak, hedef):
            gorulen[rol] = pathlib.Path(hedef).suffix
            pathlib.Path(hedef).write_bytes(rol.encode())

        anlik = types.SimpleNamespace(sha256=hashlib.sha256(VERI).hexdigest())
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(bm_anlik, "cikar", lambda a, yol: pathlib.Path(yol).write_bytes(VERI)):
            h = klip_manifest.hazirla("eraycan-20261214-abc-klip-02", anlik, ff, kok=pathlib.Path(td))
            for rol, (ad, _sha) in h.dosyalar.items():
                self.assertTrue((h.dizin / ad).is_file(), rol)
        self.assertEqual(gorulen, {"mp4_720": ".mp4", "mp4_540": ".mp4", "kapak": ".jpg"})


if __name__ == "__main__":
    unittest.main()
