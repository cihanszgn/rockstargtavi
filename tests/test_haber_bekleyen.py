"""Yayın adımı düşerse (2026-12-22: yüklü sunucuda derleme zaman aşımı) onaylı haberler kaybolmaz."""
import pathlib
import unittest
from unittest.mock import patch

import test_haber_hatti as temel
h = temel.h

SENARYO = 'video/senaryo/onayli-tr.json'
ONAYLI = [{'id': 'onayli', 'otomasyon': {'hype': 5}}]


class BekleyenYayinTests(unittest.TestCase):
    setUp = temel.HatTests.setUp
    tearDown = temel.HatTests.tearDown

    def canli_hat(self):
        return h.Hat(self.root, deneme=False, config={'eleme': [], 'yazar': [], 'denetci': []})

    def tur(self, yayin, kontrol=None, taze=()):
        """Bir gerçek tur; taze: yazım aşamasının onayladığı haberler. (hat, tara, kod) döner."""
        hat = self.canli_hat()

        def isle(_):
            if taze:
                path = self.root / SENARYO
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'{"s": 1}\n')
            return list(taze)

        def yayinla(articles, token):
            yayin(hat, articles)

        with patch.object(hat, 'hazirlik'), patch.object(hat, 'tara', return_value={'kaynaklar': [], 'adaylar': []}) as tara, \
                patch.object(hat, 'ele', return_value=[]), patch.object(hat, 'adaylari_isle', side_effect=isle), \
                patch.object(hat, 'paket_kontrol', side_effect=kontrol or (lambda xs: xs)), \
                patch.object(hat, 'yayinla', side_effect=yayinla):
            kod = hat.calistir()
        return hat, tara, kod

    @staticmethod
    def zaman_asimi(hat, articles):
        raise TimeoutError('python: 240 sn zaman aşımı')

    def bekleyen(self):
        return self.canli_hat().state / 'bekleyen-yayin.json'

    def test_build_timeout_keeps_package_and_next_run_publishes_it_without_writing(self):
        hat, _, kod = self.tur(self.zaman_asimi, taze=ONAYLI)
        self.assertEqual(kod, 1)
        self.assertTrue(self.bekleyen().exists())
        self.assertFalse((self.root / SENARYO).exists())

        gorulen = {}

        def basari(hat, articles):
            gorulen['paket'] = articles
            gorulen['senaryo'] = (self.root / SENARYO).read_bytes()
            gorulen['dosya'] = h.oku(hat.state / 'onayli-paket.json')
            hat.committed = True

        hat, tara, kod = self.tur(basari)
        self.assertEqual(kod, 0)
        tara.assert_not_called()
        self.assertEqual(gorulen, {'paket': ONAYLI, 'senaryo': b'{"s": 1}\n', 'dosya': ONAYLI})
        self.assertEqual(hat.sonuc['onaylanan'], ['onayli'])
        self.assertFalse(self.bekleyen().exists())

    def test_package_rejected_by_current_checks_is_set_aside_and_run_continues(self):
        self.tur(self.zaman_asimi, taze=ONAYLI)

        def ret(_):
            raise h.AdayReddi('hazirla haberi reddetti')

        hat, tara, kod = self.tur(self.fail_if_called, kontrol=ret)
        self.assertEqual(kod, 0)
        tara.assert_called_once()
        self.assertFalse(self.bekleyen().exists())
        self.assertEqual(len(list(hat.state.glob('bekleyen-birakildi-*.json'))), 1)
        self.assertIn('reddetti', hat.sonuc['bekleyen_birakildi'])
        self.assertFalse((self.root / SENARYO).exists())

    def test_already_published_package_is_set_aside(self):
        self.tur(self.zaman_asimi, taze=ONAYLI)
        _, tara, _ = self.tur(self.fail_if_called, kontrol=lambda xs: [])
        tara.assert_called_once()
        self.assertFalse(self.bekleyen().exists())

    def test_retries_are_bounded(self):
        self.tur(self.zaman_asimi, taze=ONAYLI)
        for _ in range(h.BEKLEYEN_DENEME):
            _, tara, kod = self.tur(self.zaman_asimi)
            self.assertEqual(kod, 1)
            tara.assert_not_called()
        _, tara, kod = self.tur(self.fail_if_called)
        self.assertEqual(kod, 0)
        tara.assert_called_once()
        self.assertFalse(self.bekleyen().exists())

    def fail_if_called(self, hat, articles):
        self.fail('yayın çağrılmamalıydı')


class AnlikBellekTests(unittest.TestCase):
    setUp = temel.HatTests.setUp
    tearDown = temel.HatTests.tearDown

    def test_restore_does_not_hold_a_second_copy_of_the_tree(self):
        before = h.Anlik(self.root)
        (self.root / 'koru.txt').write_bytes(b'tampered')
        (self.root / 'yeni.txt').write_bytes(b'new')
        (self.root / 'data/icerik.json').unlink()
        with patch.object(before, 'dosyalar', side_effect=AssertionError('ikinci tam kopya')):
            self.assertEqual(set(before.koru(set())), {'koru.txt', 'yeni.txt', 'data/icerik.json'})
        self.assertEqual((self.root / 'koru.txt').read_bytes(), b'original\r\n')
        self.assertTrue((self.root / 'data/icerik.json').exists())
        self.assertFalse((self.root / 'yeni.txt').exists())


if __name__ == '__main__':
    unittest.main()
