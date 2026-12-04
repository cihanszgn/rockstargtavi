"""Eksik yanıtla geçerli boş olayın karıştırılmaması için ölçüm sözleşmesi."""
import json
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import model_benchmark as b


class KlipOlcumu(unittest.TestCase):
    def test_eksik_yanit_dogru_red_sayilmaz(self):
        case = json.loads((b.ROOT / 'otomasyon/model-benchmark.json').read_text(encoding='utf-8'))['klipler']
        model = SimpleNamespace(spec={'ad': 'test'})
        for responses, expected in (([None] * 4, 0), ([[]] * 4, 2)):
            with patch.object(b.kk, 'toplu_yargi', return_value=responses):
                result = b.klipler_olc(case, model)
            self.assertEqual(result['dogru_bos_red'], expected)
            self.assertFalse(result['gecti'])
            self.assertEqual(result['sema'], expected == 2)

    def test_akis_istege_bagli_ve_olcum_ayari_aynen_tasinir(self):
        settings = {'temperature': .1, 'top_p': None, 'max_tokens': 16384}
        self.assertNotIn('stream', b.spec_icin('test', settings))
        self.assertTrue(b.spec_icin('test', {**settings, 'stream': True})['stream'])


if __name__ == '__main__':
    unittest.main()
