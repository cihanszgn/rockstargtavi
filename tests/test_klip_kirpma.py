import pathlib, sys, unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import klip_yayin as ky

class KirpmaTest(unittest.TestCase):
    def test_iki_aile_kurulumu_icin_baslangic_hesaplanir(self):
        paket = {'klip_baslangic_sn': 100, 'klip_bitis_sn': 140}
        juri = {'onay': False, 'oylar': [
            {'aile': 'step', 'neden': 'kurulum_ilk_uc_saniyede_degil', 'kurulum_sn': 110, 'espri_sn': 120},
            {'aile': 'deepseek', 'neden': 'kurulum_ilk_uc_saniyede_degil', 'kurulum_sn': 112, 'espri_sn': 120}]}
        self.assertEqual(ky.kirpma_baslangici(paket, juri), 110.5)

    def test_gec_kurulum_yeniden_kesilip_taze_juriye_gider(self):
        import json, tempfile
        from unittest import mock
        import klip_gorunurluk as kg
        import klip_juri as kj
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / 'klip.json'
            mp4 = path.with_suffix('.mp4')
            mp4.write_bytes(b'original')
            paket = {'klip_baslangic_sn': 100, 'klip_bitis_sn': 140,
                     'dokum_cumleleri': [{'bas': 111, 'bit': 113, 'metin': 'setup'}], 'dokum_metni': 'setup'}
            path.write_text(json.dumps(paket), encoding='utf8')
            o = {'json': path, 'mp4': mp4, 'paket': paket}
            eski = {'onay': False, 'oylar': [
                {'aile': 'step', 'neden': 'kurulum_ilk_uc_saniyede_degil', 'kurulum_sn': 110, 'espri_sn': 120},
                {'aile': 'deepseek', 'neden': 'kurulum_ilk_uc_saniyede_degil', 'kurulum_sn': 112, 'espri_sn': 120}]}
            def render(yol, ayar, dizin, yedek=None, secenek=None):
                p = json.loads(yol.read_text(encoding='utf8'))
                p['klip_baslangic_sn'] += secenek['bas_kaydir']
                p['klip_bitis_sn'] += secenek['son_kaydir']
                verilen.append(secenek)
                yol.write_text(json.dumps(p), encoding='utf8')
                mp4.write_bytes(b'trimmed')
            gorulen, verilen = [], []
            def vote(p, a):
                gorulen.append(dict(p))
                return {'onay': True, 'neden': 'ok', 'puan': 4, 'oylar': []}
            with mock.patch.object(ky.yk, 'paketten_uret', side_effect=render), \
                 mock.patch.object(kg, 'denetle', return_value={'onay': True, 'neden': 'ok'}), \
                 mock.patch.object(kj, 'denetle', side_effect=vote):
                sonuc = ky.kirp_ve_denetle(o, {}, eski, 4)
            self.assertTrue(sonuc['onay'])
            self.assertEqual(o['paket']['klip_baslangic_sn'], 110.5)
            self.assertEqual(verilen[0]['son_kaydir'], 0)
            self.assertNotIn('juri', gorulen[0])
            self.assertEqual((path.parent / '_kirpma_yedek' / path.name).read_text(encoding='utf8'), json.dumps(paket))
            self.assertEqual((path.parent / '_kirpma_yedek' / mp4.name).read_bytes(), b'original')


    def test_kisa_tek_aile_ve_daha_once_kirpilmis_atlanir(self):
        oy = lambda aile: {'aile': aile, 'neden': 'kurulum_ilk_uc_saniyede_degil', 'kurulum_sn': 110, 'espri_sn': 120}
        j = {'onay': False, 'oylar': [oy('step'), oy('deepseek')]}
        # Kısa kalan klip artık atlanmaz: bitiş uzatılarak kesilir (kirp_ve_denetle).
        self.assertEqual(ky.kirpma_baslangici({'klip_baslangic_sn': 100, 'klip_bitis_sn': 127}, j), 109.5)
        # Uzatma 59 sn tavanını aşacaksa atlanır.
        uzak = {'onay': False, 'oylar': [dict(oy('step'), kurulum_sn=150, espri_sn=160), dict(oy('deepseek'), kurulum_sn=150, espri_sn=160)]}
        self.assertIsNone(ky.kirpma_baslangici({'klip_baslangic_sn': 100, 'klip_bitis_sn': 158}, uzak))
        self.assertIsNone(ky.kirpma_baslangici({'klip_baslangic_sn': 100, 'klip_bitis_sn': 140}, {'oylar': [oy('step')]}))
        self.assertIsNone(ky.kirpma_baslangici({'klip_baslangic_sn': 100, 'klip_bitis_sn': 140, 'kirpma': {'neden': 'x'}}, j))

class AkisTest(__import__('test_klip_otomatik_gizli').OtomatikOnay):
    def test_otomatik_red_kirpma_yolunu_dener(self):
        from unittest import mock
        self.hazirla()
        red = {'onay': False, 'neden': 'juri_yetersiz', 'juri': {'onay': False, 'oylar': []}}
        with mock.patch.object(ky, 'kalite_denetle', return_value=red), mock.patch.object(ky, 'kirp_ve_denetle', return_value=None) as kirp:
            self.sec()
        kirp.assert_called_once()

class YedekTest(unittest.TestCase):
    def test_kirpma_yedegi_yeni_klip_sayilmaz(self):
        import tempfile
        import yayin_klip as yk
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            backup = root / 'cikti' / 'clip' / '_kirpma_yedek'
            backup.mkdir(parents=True)
            (backup / 'klip.json').write_text('{}')
            (backup / 'klip.mp4').write_bytes(b'video')
            self.assertEqual(yk.paket_yollari(root), [])

class KanitTest(unittest.TestCase):
    def test_kurulum_espriden_sonra_ise_yalniz_gec_baslangic_degil(self):
        p = {'klip_baslangic_sn': 100, 'klip_bitis_sn': 140}
        j = {'oylar': [{'aile': a, 'neden': 'kurulum_ilk_uc_saniyede_degil', 'kurulum_sn': 110, 'espri_sn': 109.8} for a in ('step', 'deepseek')]}
        self.assertIsNone(ky.kirpma_baslangici(p, j))


    def test_baska_oyun_esprisi_yeni_baslangictan_onceyse_atlanir(self):
        p = {'klip_baslangic_sn': 100, 'klip_bitis_sn': 140}
        j = {'oylar': [{'aile': a, 'neden': 'kurulum_ilk_uc_saniyede_degil', 'kurulum_sn': 110, 'espri_sn': 120} for a in ('step', 'deepseek')] + [{'aile': 'gpt', 'neden': 'kanitli', 'espri_sn': 105}]}
        self.assertIsNone(ky.kirpma_baslangici(p, j))
