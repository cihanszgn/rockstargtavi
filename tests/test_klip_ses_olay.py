import json
import math
import pathlib
import sys
import tempfile
import unittest
import wave

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import klip_konusma as k
import klip_ses_olay as so


def cizelge(n=600, gulme=None, heyecan=None, db=-30.0):
    return {'ses_db': [db] * n, 'gulme': gulme if gulme is not None else [0.0] * n,
            'heyecan': heyecan if heyecan is not None else [0.0] * n}


class Olay:
    def __init__(self, name, prob):
        self.name, self.prob = name, prob


class SahteAkis:
    def __init__(self):
        self.x = None

    def accept_waveform(self, sr, x):
        assert sr == 16000 and len(x) == 32000
        self.x = x


class SahteEtiketleyici:
    """Genliği 0.5'ten büyük pencereyi kahkaha sayar."""
    def __init__(self):
        self.cagri = 0

    def create_stream(self):
        return SahteAkis()

    def compute(self, st):
        self.cagri += 1
        yuksek = float(np.max(np.abs(st.x))) > .5
        return [Olay('Laughter', .9 if yuksek else .01), Olay('Shout', .0), Olay('Speech', .8)]


def wav_yaz(path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


class SesOlayTest(unittest.TestCase):
    def test_saniye_db(self):
        x = np.concatenate([np.full(16000, .1, np.float32), np.full(16000, .01, np.float32), np.zeros(8000, np.float32)])
        db = so.saniye_db(x)
        self.assertEqual(len(db), 2)
        self.assertAlmostEqual(float(db[0]), -20.0, places=1)
        self.assertAlmostEqual(float(db[1]), -40.0, places=1)

    def test_yukseklik_z_ani_artis(self):
        db = np.full(600, -30.0, np.float32) + np.random.default_rng(1).normal(0, 1, 600).astype(np.float32)
        db[300] = -10
        z = so.yukseklik_z(db, 300)
        self.assertGreater(z[300], 5)
        self.assertLess(abs(float(np.nanmedian(z))), 1)

    def test_yukseklik_z_sessizlik_tabani_bozmaz(self):
        db = np.full(400, -30.0, np.float32)
        db[:200] = -90   # sessizlik (−60 dB altı) tabana girmez
        z = so.yukseklik_z(db, 300)
        self.assertTrue(np.isfinite(z[300]))
        self.assertLess(abs(float(z[300])), 1)

    def test_ses_puani_kahkaha_agirlikli(self):
        g = [0.0] * 600
        g[200] = .8
        p, _ = so.ses_puani(cizelge(gulme=g))
        self.assertGreaterEqual(p[200], .6)
        self.assertGreaterEqual(p[201], .6)   # 3 sn yürüyen azami
        self.assertLess(p[100], .1)

    def test_ses_puani_model_yoksa_yalniz_yukseklik(self):
        c = cizelge(gulme=[None] * 600, heyecan=[None] * 600)
        c['ses_db'] = [-30.0 + (i % 3) * .5 for i in range(600)]
        c['ses_db'][400] = 0.0
        p, _ = so.ses_puani(c)
        self.assertEqual(int(np.argmax(p)) in (399, 400, 401), True)
        self.assertAlmostEqual(float(p[400]), 1.0)

    def test_tepeler_ayrim_ve_esik(self):
        p = np.zeros(1000, np.float32)
        p[100], p[130], p[500], p[800] = .9, .8, .7, .2
        self.assertEqual(so.tepeler(p, 5, .35, 90), [100, 500])
        self.assertEqual(so.tepeler(p, 1, .35, 90), [100])

    def test_kahkaha_sonu(self):
        g = [0.0] * 100
        for s in (51, 52, 53):
            g[s] = .6
        c = cizelge(100, gulme=g)
        self.assertEqual(so.kahkaha_sonu(c, 50.2, 6), 54.5)
        self.assertIsNone(so.kahkaha_sonu(cizelge(100), 50.2, 6))
        g[50:58] = [.6] * 8
        self.assertEqual(so.kahkaha_sonu(cizelge(100, gulme=g), 50.2, 3), 53.2)  # azami kuyruk

    def test_sonu_uzat_yeni_cumleye_girmez(self):
        rows = [{'bas': 10, 'bit': 30}, {'bas': 33, 'bit': 36}]
        self.assertEqual(so.sonu_uzat(rows, 10, 30.3, 35), 32.9)
        self.assertEqual(so.sonu_uzat(rows, 10, 30.3, 31.5), 31.5)
        self.assertEqual(so.sonu_uzat(rows, 10, 30.3, None), 30.3)
        self.assertEqual(so.sonu_uzat([{'bas': 10, 'bit': 30}], 10, 30, 80, maximum=59), 69)

    def test_bilesenler(self):
        g = [0.0] * 600
        g[205] = .7
        c = cizelge(gulme=g)
        p, z = so.ses_puani(c)
        comp = so.bilesenler(c, p, z, 180, 203, kuyruk=3)
        self.assertEqual(comp['gulme_azami'], .7)
        self.assertIn(comp['ses_zirve_sn'], (204, 205))
        self.assertIsNone(so.bilesenler(cizelge(gulme=g) | {'ses_db': [None] * 600}, p, z, 180, 203))

    def test_wav_parcalari_ve_cizelge_onbellek(self):
        with tempfile.TemporaryDirectory() as td:
            folder = pathlib.Path(td)
            vod = {'t0_epoch': 1000, 'sure_sn': 70}
            (folder / 'imzaX').mkdir()
            (folder / 'imzaX' / '00000.json').write_text(json.dumps({'aralik': [0, 40]}), encoding='utf-8')
            (folder / 'imzaX' / '00001.json').write_text(json.dumps({'aralik': [40, 70]}), encoding='utf-8')
            (folder / 'yargi').mkdir()
            (folder / 'yargi' / 'a.json').write_text('{"aralik": [0, 1]}', encoding='utf-8')
            x0 = np.full(55 * 16000, .05, np.float32)
            x0[20 * 16000:21 * 16000] = .9      # VOD 20. saniye: "kahkaha"
            wav_yaz(folder / 'ses' / (k.imza([1000, 0, 55]) + '.wav'), x0)
            x1 = np.full(45 * 16000, .05, np.float32)   # sol=25 → VOD 25..70
            wav_yaz(folder / 'ses' / (k.imza([1000, 25, 70]) + '.wav'), x1)
            parts = so.wav_parcalari(folder, vod, k.imza)
            self.assertEqual([p['cekirdek'] for p in parts], [(0, 40), (40, 70)])
            et = SahteEtiketleyici()
            c = so.zaman_cizelgesi(folder, vod, k.imza, etiketleyici=et)
            self.assertEqual(len(c['gulme']), 70)
            self.assertGreater(c['gulme'][20], .5)
            self.assertLess(c['gulme'][10], .1)
            self.assertIsNone(c['gulme'][0])           # pencere WAV dışına taşıyor
            self.assertAlmostEqual(c['ses_db'][20], -0.9, places=0)
            self.assertIsNotNone(c['ses_db'][60])
            n = et.cagri
            c2 = so.zaman_cizelgesi(folder, vod, k.imza, etiketleyici=et)
            self.assertEqual(et.cagri, n)              # önbellekten
            self.assertEqual(c2['gulme'], c['gulme'])

    def test_yeni_saatli_wav_eski_onbellege_tercih_edilir(self):
        with tempfile.TemporaryDirectory() as td:
            folder = pathlib.Path(td)
            vod = {'t0_epoch': 1000, 'sure_sn': 40}
            old = folder/'ses'/(k.imza([1000, 0, 40])+'.wav')
            fresh = folder/'ses'/'new-v2.wav'
            wav_yaz(old, np.full(40*16000, .01, np.float32))
            wav_yaz(fresh, np.full(40*16000, .1, np.float32))
            for name, row in [('a-legacy', {'aralik': [0, 40]}),
                              ('b-legacy-overlap', {'aralik': [10, 30]}),
                              ('z-current', {'aralik': [0, 40], 'ses_yolu': str(fresh),
                                             'ses_bas_sn': 0, 'ses_surum': 2})]:
                (folder/name).mkdir()
                (folder/name/'00000.json').write_text(json.dumps(row), encoding='utf-8')
            parts = so.wav_parcalari(folder, vod, k.imza)
            self.assertEqual([p['wav'] for p in parts], [fresh])
            c = so.zaman_cizelgesi(folder, vod, k.imza, etiketleyici=SahteEtiketleyici())
            self.assertAlmostEqual(c['ses_db'][20], -20, places=0)

    def test_cizelge_ses_yoksa_none(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(so.zaman_cizelgesi(pathlib.Path(td) / 'yok', {'t0_epoch': 1, 'sure_sn': 10}, k.imza))

    def test_model_yoksa_yalniz_yukseklik(self):
        with tempfile.TemporaryDirectory() as td:
            folder = pathlib.Path(td)
            vod = {'t0_epoch': 5, 'sure_sn': 30}
            (folder / 's').mkdir()
            (folder / 's' / '00000.json').write_text(json.dumps({'aralik': [0, 30]}), encoding='utf-8')
            wav_yaz(folder / 'ses' / (k.imza([5, 0, 30]) + '.wav'), np.full(30 * 16000, .1, np.float32))
            c = so.zaman_cizelgesi(folder, vod, k.imza, {'ses_model_dizini': str(folder / 'model-yok')})
            self.assertIn('FileNotFoundError', c['hata'])
            self.assertTrue(all(v is None for v in c['gulme']))
            self.assertAlmostEqual(c['ses_db'][5], -20.0, places=0)


def cumleler(baslar, sure=2.5):
    return [{'bas': float(b), 'bit': float(b) + sure, 'metin': f's{b}'} for b in baslar]


class KurulumCapaTest(unittest.TestCase):
    """18 sn asgari süre kısa olayı uzatırken başı kurulumun önüne itmemeli."""
    rows = cumleler(range(70, 140, 3))   # 70, 73, ... her 3 sn'de 2.5 sn cümle

    def test_eski_davranis_basi_one_kaydirabilir(self):
        a, b = k.sinira_oturt(self.rows, 100, 107.5)
        self.assertLess(a, 100 - 3)          # kurulum klip içinde 3 sn'den geç kalır

    def test_capa_basi_tutar_sonu_uzatir(self):
        a, b = k.sinira_oturt(self.rows, 100, 107.5, bas_agirlik=4.0, kurulum_pay=2.5)
        self.assertGreaterEqual(a, 100 - 2.5 - .35)
        self.assertGreaterEqual(b - a, 18)
        self.assertLessEqual(b - a, 59)

    def test_capa_sigmazsa_eski_aramaya_duser(self):
        rows = cumleler(range(70, 112, 3))   # 100'den sonra 18 sn dolduracak cümle yok
        a, b = k.sinira_oturt(rows, 100, 107.5, bas_agirlik=4.0, kurulum_pay=2.5)
        self.assertLess(a, 97.5)
        self.assertGreaterEqual(b - a, 18)


class KatmanSesTest(unittest.TestCase):
    def test_ses_adaylari_mevcut_adaylarin_yanini_atlar(self):
        p = np.zeros(4000, np.float32)
        p[500], p[1000], p[3000], p[3990] = .9, .8, .7, .9
        ses = ({}, p, np.zeros(4000, np.float32))
        mevcut = [{'klip_baslangic_sn': 980, 'klip_bitis_sn': 1010}]
        cfg = {**so.AYAR, 'ses_aday_sayisi': 5}
        out = k.ses_adaylari(ses, mevcut, {'sure_sn': 4000}, cfg)
        self.assertEqual([x['zirve_sn'] for x in out], [500.0, 3000.0])
        self.assertEqual(out[0]['kaynaklar'], ['ses'])
        self.assertEqual((out[0]['klip_baslangic_sn'], out[0]['klip_bitis_sn']), (470.0, 505.0))

    def test_ses_birlestir_puan(self):
        g = [0.0] * 600
        g[205] = 1.0
        c = cizelge(gulme=g)
        p, z = so.ses_puani(c)
        item = {'klip_baslangic_sn': 180, 'klip_bitis_sn': 204, 'puan': 45.5, 'sohbet_puani': 0, 'konusma_puani': 7}
        k.ses_birlestir(item, (c, p, z), {'ses_agirlik': .25})
        s = item['birlesik_puan']['ses']
        self.assertAlmostEqual(item['puan'], round(.75 * 45.5 + .25 * 100 * s, 3))
        self.assertEqual(item['birlesik_puan']['ses_oncesi'], 45.5)
        self.assertGreater(s, .5)

    def test_ses_katmani_onbellek_yoksa_none(self):
        with tempfile.TemporaryDirectory() as td:
            report = {}
            self.assertIsNone(k.ses_katmani({'anahtar': 'kick:x', 't0_epoch': 1, 'sure_sn': 10}, td, so.AYAR, report))
            self.assertEqual(report['ses_olay']['durum'], 'ses önbelleği yok')


if __name__ == '__main__':
    unittest.main()
