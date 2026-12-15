"""Faz C: otomasyon/stiller.json + tools/klip_stil.py + stil okuyan çizim/ASS kodu + temiz kesim yan kaydı."""
import copy
import hashlib
import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import klip_kurgu  # noqa: E402
import klip_stil  # noqa: E402
import yayin_klip as yk  # noqa: E402

# Faz C öncesi (sabit A/B/C çizim kodu) üretilen katmanların sha256'sı: stil dosyasına geçiş piksel değiştirmemeli.
ALTIN_KATMAN = {
    'A-kadraj': '950373cc513b41d38bb75d9a9cd9c0fe4e0acc964df7ab45155c01caccc44616',
    'A-kamera': '7e0d4599c712041893bdd1f7095d6ae2a111102828064e3f346b60b19dfce766',
    'B-kadraj': 'aafa6c6415142ccf7c2721d9d0a17684191b2ad12ec1e0ec5d0bab06d6a96e63',
    'B-kamera': 'a5994fdc64631e31db4cbeafe32ac5c72526d8b49c561cfcf61289a6a9db943f',
    'C-kadraj': '7cceeed2f2927773ee24eceb2c91167e830b1bac7c9c456ff6eb363ca4fe730c',
    'C-kamera': 'f1ee5f431d0c4b5709424e8b310be80061ff984a06a5e53ae6b6fffe71f01bc7',
}
METIN = 'Jahrein Çağrı ile İstanbul şakası yaptı'
METINLER = {'ad': 'Jahrein', 'oyun': 'Grand Theft Auto V', 'kaynak': 'Kaynak: kick.com/jahrein',
            'marka': 'CTRL+A GAME  ·  ctrl-agame.com'}
ESKI_ASS_STIL = ('Style: Default,Arial,56,&H0000DFFF,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,4,1,2,'
                 '100,100,955,1')


def _pil_var():
    try:
        import PIL  # noqa: F401
        return True
    except ImportError:
        return False


class StilDosyasiTesti(unittest.TestCase):
    def test_depodaki_dosya_gecerli_ve_lisansli(self):
        belge = json.loads((ROOT / 'otomasyon' / 'stiller.json').read_text(encoding='utf-8'))
        self.assertEqual(klip_stil.dogrula(belge), [])
        for t in belge['yazi_tipleri']:
            self.assertTrue(t['lisans'].strip(), t['kimlik'])
            if t.get('dosya'):
                self.assertTrue((ROOT / t['dosya']).is_file(), t['dosya'])
                self.assertTrue((ROOT / t['lisans_dosyasi']).is_file(), t['lisans_dosyasi'])

    def test_yerlesik_yedek_dosyadaki_abc_ile_ayni(self):
        belge = klip_stil.yukle(klip_stil.STILLER, onbellek=pathlib.Path('/yok'))
        for k in 'ABC':
            dosyada = klip_stil.stil_bul(k, belge)
            yedekte = klip_stil.stil_bul(k, klip_stil.YEDEK)
            for bolum in ('aciklama', 'alt', 'altyazi'):
                self.assertEqual(dosyada[bolum], yedekte[bolum], (k, bolum))
        self.assertEqual(klip_stil.dogrula(klip_stil.YEDEK), [])

    def test_dogrulama_hatalari_turkce(self):
        b = copy.deepcopy(klip_stil.YEDEK)
        b['stiller'][0]['aciklama']['kutu_renk'] = 'sari'
        b['yazi_tipleri'][0]['lisans'] = ''
        b['varsayilan']['komixi'] = 'Z'
        h = ' | '.join(klip_stil.dogrula(b))
        self.assertIn('#RRGGBB', h)
        self.assertIn('lisans', h)
        self.assertIn('varsayilan', h)
        b = copy.deepcopy(klip_stil.YEDEK)
        b['yazi_tipleri'][0]['dosya'] = '../../etc/x.ttf'
        self.assertIn('depo içinde', ' '.join(klip_stil.dogrula(b)))

    def test_onbellekte_yuksek_surum_kazanir_bozuk_yok_sayilir(self):
        with tempfile.TemporaryDirectory() as t:
            depo, onb = pathlib.Path(t) / 's.json', pathlib.Path(t) / 'o.json'
            depo.write_text(json.dumps(klip_stil.YEDEK), encoding='utf-8')
            yeni = copy.deepcopy(klip_stil.YEDEK)
            yeni['surum'] = 5
            yeni['varsayilan']['komixi'] = 'C'
            onb.write_text(json.dumps(yeni), encoding='utf-8')
            self.assertEqual(klip_stil.yukle(depo, onb)['varsayilan']['komixi'], 'C')
            onb.write_text('{bozuk', encoding='utf-8')
            self.assertEqual(klip_stil.yukle(depo, onb)['surum'], 1)
            depo.write_text('{}', encoding='utf-8')
            with self.assertRaises(klip_stil.StilHatasi):
                klip_stil.yukle(depo, onb)

    def test_stil_kimligi(self):
        self.assertEqual(klip_stil.stil_bul('b')['kimlik'], 'B')
        with self.assertRaises(klip_stil.StilHatasi):
            klip_stil.stil_bul('yok-boyle')
        self.assertEqual(klip_stil.ass_renk('#FFDF00'), '&H0000DFFF')


class YazilabilirlikTesti(unittest.TestCase):
    def setUp(self):
        try:
            import fontTools  # noqa: F401
        except ImportError:
            self.skipTest('fontTools yok')
        self.font = klip_stil.yazi_tipi_yolu('anton')

    def test_turkce_karakterler_yazilir(self):
        self.assertIsNone(klip_stil.metin_hatasi('ÇĞİÖŞÜ çğıiöşü “Kahve” 100% #1', self.font))

    def test_emoji_acik_iletiyle_reddedilir(self):
        h = klip_stil.metin_hatasi('Ferit güldü 😂', self.font, 'Açıklama')
        self.assertIn('emoji', h)
        self.assertIn('😂', h)
        self.assertTrue(h.startswith('Açıklama'))

    def test_eksik_harf_ve_denetim_karakteri(self):
        self.assertIn('yok', klip_stil.metin_hatasi('漢字', self.font))
        self.assertIn('denetim', klip_stil.metin_hatasi('a‮b', self.font))


@unittest.skipUnless(_pil_var(), 'Pillow yok')
class KatmanAltinTesti(unittest.TestCase):
    def test_abc_eski_cizimle_piksel_piksel_ayni(self):
        font = yk.aciklama_fontu()
        for stil in 'ABC':
            for duzen in ('kadraj', 'kamera'):
                ayar = {'klip_aciklama_stil': stil, 'duzen': duzen}
                a = yk.aciklama_duzeni(METIN, font, ayar, oyun_var=True)
                img = yk.aciklama_katmani(a, dict(METINLER))
                self.assertEqual(hashlib.sha256(img.tobytes()).hexdigest(), ALTIN_KATMAN[f'{stil}-{duzen}'],
                                 f'{stil}-{duzen}')

    def test_yeni_stil_renkleri_cizime_yansir(self):
        font = yk.aciklama_fontu()
        tanim = klip_stil.stil_bul('B')
        tanim['aciklama']['kutu_renk'] = '#FF0000'
        tanim['aciklama']['kutu_opaklik'] = 255
        a = yk.aciklama_duzeni(METIN, font, {'duzen': 'kadraj', '_stil_tanim': tanim})
        img = yk.aciklama_katmani(a, dict(METINLER))
        x0, y0, x1, y1 = a['kutular'][0]
        r, g, b, al = img.getpixel((int(x0) + 12, int((y0 + y1) / 2)))
        self.assertGreater(r, 200)
        self.assertLess(g, 40)

    def test_bolumler_ayri_cizilir(self):
        font = yk.aciklama_fontu()
        a = yk.aciklama_duzeni(METIN, font, {'duzen': 'kadraj', 'klip_aciklama_stil': 'A'})
        yalniz_alt = yk.aciklama_katmani(a, dict(METINLER), bolumler=('alt',))
        x0, y0, x1, y1 = a['kutular'][0]
        self.assertEqual(yalniz_alt.getpixel((int((x0 + x1) / 2), int((y0 + y1) / 2)))[3], 0)


class AssStilTesti(unittest.TestCase):
    OLAY = [{'kelimeler': [{'metin': 'Selam', 'bas': 0.0, 'bit': 0.4, 'satir': 0},
                           {'metin': 'çocuklar', 'bas': 0.4, 'bit': 0.9, 'satir': 0}]}]

    def test_varsayilan_eski_ciktiyla_bayt_bayt_ayni(self):
        eski = klip_kurgu.ass_yaz(self.OLAY, 955)
        self.assertIn(ESKI_ASS_STIL, eski)
        self.assertIn(r'{\c&H00DFFF&}Selam {\c&HFFFFFF&}çocuklar', eski)
        stilli = klip_kurgu.ass_yaz(self.OLAY, 955, klip_stil.stil_bul('B')['altyazi'])
        self.assertEqual(stilli, eski)

    def test_stil_rengi_ve_boyutu_ass_ye_gecer(self):
        ay = dict(klip_stil.stil_bul('A')['altyazi'], boyut=64, vurgu_renk='#00FF00', yazi_tipi='anton')
        ass = klip_kurgu.ass_yaz(self.OLAY, 900, ay)
        self.assertIn('Style: Default,Anton,64,&H0000FF00,', ass)
        self.assertIn(',900,1\n', ass)
        self.assertIn(r'{\c&H00FF00&}Selam', ass)
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(klip_kurgu.ass_filtresi('x.ass', ay, t), 'ass=x.ass:fontsdir=_yazi')
            self.assertTrue((pathlib.Path(t) / '_yazi' / 'Anton-Regular.ttf').is_file())
        self.assertEqual(klip_kurgu.ass_filtresi('x.ass', None, '.'), 'ass=x.ass')


class TemizKesimTesti(unittest.TestCase):
    def test_temiz_kapaliyken_suzgec_degismez_acikken_t_cikisi(self):
        font = yk.aciklama_fontu()
        for ayar in ({'duzen': 'kadraj'}, {'duzen': 'serit'}):
            for aciklama in (None, yk.aciklama_duzeni(METIN, font, ayar)):
                eski = yk.filtre_yaz(font, METINLER, ayar=ayar, aciklama=aciklama)
                yeni = yk.filtre_yaz(font, METINLER, ayar=ayar, aciklama=aciklama, temiz=True)
                self.assertNotIn('[t]', eski)
                self.assertIn('[v0]split=2[v0y][t0]', yeni)
                self.assertIn('[t0]setsar=1,format=yuv420p[t]', yeni)
                self.assertTrue(yeni.rstrip().endswith('[v]'))
                self.assertNotIn('\n[v0][1:v:0]', yeni)
                self.assertNotIn('\n[v0]drawtext', yeni)
                self.assertEqual(eski.count('drawtext'), yeni.count('drawtext'))

    def test_ffmpeg_iki_cikis_ayni_kodlayici(self):
        k = yk.ffmpeg_komutu('ff', 'k.m3u8', 12.5, 30, 'a.mp4', 'x', True, 'katman.png', temiz_cikti='t.mp4')
        self.assertEqual(k[-1], 'a.mp4')   # yazılı klip son çıktı kalır (çağıranlar son argümana bakar)
        ilk, ikinci = k[:k.index('t.mp4')], k[k.index('t.mp4') + 1:]
        self.assertEqual(ilk[ilk.index('-map') + 1], '[t]')
        self.assertEqual(ikinci[:4], ['-ss', '12.500', '-t', '30.000'])
        self.assertEqual(ikinci[ikinci.index('-map') + 1], '[v]')
        self.assertEqual(ilk[ilk.index('-c:v'):], ikinci[ikinci.index('-c:v'):-1])
        self.assertEqual(yk.ffmpeg_komutu('ff', 'k', 1, 2, 'a.mp4', 'x')[-1], 'a.mp4')

    def test_yan_kayit_ve_kaydet(self):
        kayit = yk.temiz_yan_kaydi(metinler={**METINLER, 'aciklama1': 'x'}, aciklama_metni=METIN, stil='B',
                                   ayar_k={'duzen': 'kamera', '_kamera_plan': {'duzen': 'kamera'}, 'yontem': 'sinyal'},
                                   oyun_var=True, olaylar=[{'kelimeler': []}], alt_pay=955, sure_sn=31.2)
        self.assertEqual(set(kayit['metinler']), {'ad', 'oyun', 'kaynak', 'marka'})
        self.assertNotIn('yontem', kayit['yerlesim_ayar'])
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            (t / 'klip-03.mp4').write_bytes(b'yazili')
            (t / 'gecici.mp4').write_bytes(b'temiz')
            hedef = yk.temiz_kaydet(t / 'gecici.mp4', t / 'klip-03.mp4', kayit)
            self.assertEqual(hedef.name, 'klip-03.temiz.mp4')
            yan = json.loads((t / 'klip-03.temiz.json').read_text(encoding='utf-8'))
            self.assertEqual(yan['temiz_sha256'], hashlib.sha256(b'temiz').hexdigest())
            self.assertEqual(yan['yazili_sha256'], hashlib.sha256(b'yazili').hexdigest())
            self.assertFalse(list(t.glob('*.tmp')))


if __name__ == '__main__':
    unittest.main()
