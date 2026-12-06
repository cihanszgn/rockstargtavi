import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import site_derle as s  # noqa: E402


class IddiaRozetiTests(unittest.TestCase):
    def test_flagged_news_shows_label_in_every_language_and_plain_news_does_not(self):
        flagged = {'otomasyon': {'dogrulanmamis': True}}
        for dil in s.T:
            with self.subTest(dil=dil):
                html = s.iddia_rozet(dil, flagged)
                self.assertIn('rozet-iddia', html)
                self.assertIn(s.e(s.T[dil]['iddia']), html)
                self.assertEqual(s.iddia_rozet(dil, {'otomasyon': {}}), '')
                self.assertEqual(s.iddia_rozet(dil, {'otomasyon': {'dogrulanmamis': 'true'}}), '')
                self.assertEqual(s.iddia_rozet(dil, {}), '')


if __name__ == '__main__':
    unittest.main()
