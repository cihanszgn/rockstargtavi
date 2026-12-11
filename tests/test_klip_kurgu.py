"""Real word timestamps protect speech while internal acoustic silence is removed."""
import pathlib
import sys
import unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import klip_kurgu as k


class KurguTesti(unittest.TestCase):
    def test_hizalama_dokum_ve_kelime_saatini_birlikte_tasir(self):
        original = {'bas': 105, 'bit': 107, 'metin': 'İşte!'}
        clip = {'dokum_cumleleri': [original], 'dokum_kelimeleri': [dict(original)]}
        k.dokum_saat_esle(clip, 100, 20, 89.6, 20)
        self.assertAlmostEqual(clip['dokum_cumleleri'][0]['bas'], 94.6)
        self.assertAlmostEqual(clip['dokum_kelimeleri'][0]['bas'], 94.6)
        self.assertEqual(original['bas'], 105)

    def test_sessizlik_kelimeyi_ve_dis_uclari_kesmez(self):
        words = [{'bas': 102, 'bit': 104, 'metin': 'Merhaba.'}]
        keep = k.kesim_araliklari(100, 124, [(0, 5), (8, 10), (23, 24)], words, minimum=18)
        self.assertEqual(keep[0][0], 0)
        self.assertEqual(keep[-1][1], 24)
        self.assertTrue(any(a <= 2 and b >= 4 for a, b in keep))
        self.assertGreaterEqual(sum(b-a for a, b in keep), 18)
        self.assertFalse(any(a <= 9 <= b for a, b in keep))

    def test_zaman_gercek_kesim_haritasini_izler(self):
        keep = [(0, 2), (4, 10)]
        self.assertAlmostEqual(k.zaman_cevir(5, keep), 3)
        self.assertIsNone(k.zaman_cevir(3, keep))

    def test_sessizlik_yanlis_pozitifinde_ic_kelime_korunur(self):
        words = [{'bas': 110, 'bit': 111, 'metin': 'Dur!'}]
        keep = k.kesim_araliklari(100, 130, [(8, 14)], words)
        self.assertTrue(any(a <= 9.88 and b >= 11.12 for a, b in keep))
        self.assertIsNotNone(k.zaman_cevir(10.5, keep))
        self.assertIsNone(k.zaman_cevir(9, keep))
        self.assertIsNone(k.zaman_cevir(13, keep))

    def test_genis_harfler_guvenli_piksel_genisligini_asmaz(self):
        words = [{'bas': i*.3, 'bit': i*.3+.2, 'metin': 'MMMMMMMM'} for i in range(8)]
        events = k.altyazi_olaylari(words, 0, [(0, 10)])
        self.assertTrue(events)
        self.assertTrue(all(k._font().getlength(line) <= 870 for e in events for line in e['satirlar']))

    def test_dokumsuz_konusma_guvenle_kirpilmaz(self):
        self.assertEqual(k.kesim_araliklari(0, 30, [(3, 7)], []), [(0, 30)])

    def test_altyazi_kelime_zamanini_korur_iki_satiri_asmaz(self):
        words = [{'bas': 100+i*.5, 'bit': 100+i*.5+.4, 'metin': word}
                 for i, word in enumerate('Şimdi bu gerçekten çok komik bir Türkçe altyazı örneği oluyor'.split())]
        events = k.altyazi_olaylari(words, 100, [(0, 20)])
        self.assertEqual(events[0]['bas'], 0)
        self.assertAlmostEqual(events[-1]['bit'], words[-1]['bit']-100)
        self.assertTrue(all(len(e['satirlar']) <= 2 for e in events))
        self.assertTrue(all(len(line) <= 30 for e in events for line in e['satirlar']))

    def test_cikarilan_aralik_sonrasi_altyazi_kayar(self):
        words = [{'bas': 105, 'bit': 106, 'metin': 'İşte!'}]
        event = k.altyazi_olaylari(words, 100, [(0, 2), (4, 10)])[0]
        self.assertEqual((event['bas'], event['bit']), (3, 4))

    def test_uzun_tek_kelime_ve_ass_komutu_tasma_yapmaz(self):
        words = [{'bas': 0, 'bit': 1, 'metin': '{\\pos(0,0)}'+'a'*80}]
        events = k.altyazi_olaylari(words, 0, [(0, 2)])
        self.assertTrue(all(len(line) <= 30 for e in events for line in e['satirlar']))
        self.assertNotIn('\\pos', k.ass_yaz(events))

    def test_altyazi_kamera_ve_markanin_ustundedir(self):
        self.assertIn(',100,100,955,1', k.ass_yaz([]))
        self.assertIn(',100,100,600,1', k.ass_yaz([], 600))

    def test_eski_paket_saatini_bir_kez_hizalar(self):
        package = {'klip_baslangic_sn': 90, 'klip_bitis_sn': 110,
                   'konusma_plan_araligi': [100, 120],
                   'dokum_cumleleri': [{'bas': 102, 'bit': 104, 'metin': 'Merhaba'}],
                   'dokum_kelimeleri': [{'bas': 102, 'bit': 104, 'metin': 'Merhaba'}]}
        k.paket_dokumunu_hazirla(package, None, None)
        self.assertEqual(package['dokum_kelimeleri'][0]['bas'], 92)
        self.assertEqual(package['dokum_cumleleri'][0]['bit'], 94)
        k.paket_dokumunu_hazirla(package, None, None)
        self.assertEqual(package['dokum_kelimeleri'][0]['bas'], 92)


if __name__ == '__main__':
    unittest.main()
