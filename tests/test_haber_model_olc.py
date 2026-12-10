import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import haber_model_olc as olc  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
YASAK = ('bolt-e4b', 'minimax', 'inkling', 'kimi', 'big-pickle', 'claude', 'codex', 'gemini', 'gpt-6.2', 'anthropic')


class OlcTests(unittest.TestCase):
    def test_server_chain_contains_only_the_five_approved_models_in_every_stage(self):
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        self.assertTrue(olc.zincir_onayli_mi(config))
        for stage in ('eleme', 'yazar', 'denetci'):
            names = [s['ad'] for s in config[stage]]
            self.assertTrue(names, stage)
            self.assertEqual(len(names), len(set(names)), stage)
            for name in names:
                self.assertIn(name, olc.ONAYLI_MODELLER)
                self.assertFalse(any(x in name.lower() for x in YASAK), name)
            if stage != 'eleme':
                # Aile ayrımı için en az iki aile gerekir (denetçi yazardan farklı aileden seçilir).
                self.assertGreaterEqual(len({s['aile'] for s in config[stage]}), 2)

    def test_stage_budgets_fit_the_turn_and_every_stage_can_fall_through(self):
        import haber_hatti as h
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        self.assertLessEqual(config['tur_saniye'], 2580)
        yazar_butcesi = config['tur_saniye'] - config['yayin_rezervi'] - config['denetim_rezervi'] - config['eleme_butcesi']
        self.assertGreaterEqual(yazar_butcesi, 900)
        for stage in ('eleme', 'yazar', 'denetci'):
            for spec in config[stage]:
                ceiling = 420 if stage == 'yazar' and spec.get('model') == 'nvidia/nemotron-3-ultra-550b-a55b' else h.ASAMA_EN_FAZLA_SANIYE[stage]
                self.assertLessEqual(spec['zaman_asimi'], ceiling, spec['ad'])
        # En az iki yazar modeli tam zaman aşımıyla (+ yaklaşık 20 sn sonlandırma payı) bütçeye sığar.
        en_uzun = max(s['zaman_asimi'] for s in config['yazar']) + 20
        self.assertGreaterEqual(yazar_butcesi // en_uzun, 2)

    def test_unapproved_model_cannot_be_measured_or_added_to_a_chain(self):
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        with self.assertRaises(ValueError):
            olc.olcum_ayari(config, 'nvidia/minimaxai/minimax-m3.1-flash')
        bad = json.loads(json.dumps(config))
        bad['yazar'].append({'ad': 'opencode/big-pickle', 'tur': 'opencode'})
        self.assertFalse(olc.zincir_onayli_mi(bad))

    def test_measurement_config_has_one_model_and_generous_timeouts(self):
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        ad = olc.ONAYLI_MODELLER[0]
        cfg = olc.olcum_ayari(config, ad)
        for stage in ('eleme', 'yazar', 'denetci'):
            self.assertEqual([s['ad'] for s in cfg[stage]], [ad])
            self.assertEqual(cfg[stage][0]['zaman_asimi'], olc.OLCUM_ZAMAN_ASIMI[stage])
        self.assertFalse(cfg['saglik_siralama'])

    def test_call_summary_tolerates_skipped_entries(self):
        calls = [{'tuttu': True, 'sure_saniye': 4.0}, {'tuttu': True, 'sure_saniye': 8.0},
                 {'tuttu': False, 'sonuc': 'timeout', 'sure_saniye': 90.0}, {'atlandi': 'sağlık/kota bekleme'}]
        summary = olc.cagri_ozeti(calls)
        self.assertEqual((summary['ok'], summary['medyan'], summary['en_yavas']), (2, 6.0, 8.0))
        self.assertEqual(summary['hatalar'], {'timeout': 1, 'sağlık/kota bekleme': 1})
        self.assertEqual(summary['tum_sureler'], [4.0, 8.0, 90.0])


if __name__ == '__main__':
    unittest.main()
