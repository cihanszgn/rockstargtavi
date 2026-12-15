"""klip_yeniden: temiz kesimden yazıları yeniden basma, önizleme, sürüm geri alma ve yan dosyaların paket sayılmaması."""
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import klip_derleme  # noqa: E402
import klip_yeniden as kr  # noqa: E402
import yayin_klip as yk  # noqa: E402

try:
    FF = yk.ffmpeg_bul()
except Exception:   # noqa: BLE001
    FF = None

SURE = 4.0
METINLER = {'ad': 'Yayıncı', 'oyun': 'Oyun Çığ', 'kaynak': 'kick.com/yayinci', 'marka': 'Komixsi'}


def _kayit(sure=SURE, olaylar=None) -> dict:
    return yk.temiz_yan_kaydi(metinler=METINLER, aciklama_metni='Eski yazı', stil='B', ayar_k={'duzen': 'kadraj'},
                              oyun_var=True, olaylar=olaylar, alt_pay=955, sure_sn=sure)


def _sentetik_klip(klasor: pathlib.Path, olaylar=None) -> pathlib.Path:
    """1080x1920 renk deseni + 440 Hz ses: hem yazılı klip hem temiz kesim (ayrı kodlamalar)."""
    temiz = klasor / 'ham.mp4'
    subprocess.run([FF, '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
                    f'testsrc2=s=1080x1920:r=30:d={SURE}', '-f', 'lavfi', '-i', f'sine=frequency=440:d={SURE}',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-ar', '48000',
                    '-ac', '2', '-shortest', str(temiz)], check=True, timeout=120)
    mp4 = klasor / 'klip-01.mp4'
    shutil.copyfile(temiz, mp4)
    (klasor / 'klip-01.json').write_text('{"yayinci": "x"}', encoding='utf-8')
    yk.temiz_kaydet(temiz, mp4, _kayit(olaylar=olaylar))
    return klasor / 'klip-01.json'


class IstekTesti(unittest.TestCase):
    def test_eksikler_kayittan_dolar(self):
        n = kr.istek_dogrula({}, _kayit())
        self.assertEqual(n['metin'], 'Eski yazı')
        self.assertEqual(n['stil'], 'B')
        self.assertEqual((n['bas_sn'], n['bit_sn']), (0.0, SURE))
        self.assertEqual(n['boyut_carpan'], 1.0)

    def test_hatalar_turkce(self):
        kayit = _kayit()
        durumlar = {
            'Bilinmeyen alan': {'komut': 'rm'},
            'en çok 45 karakter': {'metin': 'a' * 46},
            '#RRGGBB': {'ozel': {'yazi_renk': 'red'}},
            'Stil bulunamadı': {'stil': 'YOK'},
            'en az 1 saniye': {'bas_sn': 2, 'bit_sn': 2.5},
            'Yazı boyutu': {'boyut_carpan': 3},
            'Dikey kaydırma': {'dikey_kayma': 9999},
            'Kenar çizgisi': {'ozel': {'kontur': 99}},
            'Kutu rengi boş': {'ozel': {'kutu_renk': ''}},
        }
        for beklenen, istek in durumlar.items():
            with self.subTest(beklenen=beklenen), self.assertRaises(kr.YenidenHatasi) as h:
                kr.istek_dogrula(istek, kayit)
            self.assertIn(beklenen, str(h.exception))

    def test_bosluklar_toplanir_renk_buyur(self):
        n = kr.istek_dogrula({'metin': '  iki   boşluk\n', 'ozel': {'yazi_renk': '#ffaa00'}}, _kayit())
        self.assertEqual(n['metin'], 'iki boşluk')
        self.assertEqual(n['ozel']['yazi_renk'], '#FFAA00')

    def test_emoji_acik_mesajla_reddedilir(self):
        n = kr.istek_dogrula({'metin': 'Harika an 😂'}, _kayit())
        with self.assertRaises(kr.YenidenHatasi) as h:
            kr.duzen_hesapla(n, _kayit())
        self.assertIn('emoji', str(h.exception).lower())

    def test_turkce_harfler_gecer(self):
        n = kr.istek_dogrula({'metin': 'Çığ düştü, şaşırdı: ÖĞÜŞİ ıi'}, _kayit())
        a, duzen, ayar = kr.duzen_hesapla(n, _kayit())
        self.assertTrue(a['satirlar'])

    def test_dikey_kayma_tuvalde_kalir(self):
        kayit = _kayit()
        a0, _, _ = kr.duzen_hesapla(kr.istek_dogrula({}, kayit), kayit)
        a1, duzen, _ = kr.duzen_hesapla(kr.istek_dogrula({'dikey_kayma': -400}, kayit), kayit)
        self.assertLess(a1['ust'], a0['ust'])
        self.assertGreaterEqual(a1['ust'], duzen['aciklama']['ust_sinir'])


class SuzgecTesti(unittest.TestCase):
    def test_tam_sure_enable_yok_kismi_var(self):
        n = {'bas_sn': 0, 'bit_sn': SURE}
        self.assertNotIn('enable', kr.suzgec('alt.png', 'aciklama.png', None, n, SURE))
        s = kr.suzgec('alt.png', 'aciklama.png', 'ass=altyazi.ass', {'bas_sn': 1, 'bit_sn': 3}, SURE)
        self.assertIn("enable='between(t,1.00,3.00)'", s)
        self.assertIn('[a2]ass=altyazi.ass[a3]', s)
        self.assertTrue(s.endswith('format=yuv420p[v]'))

    def test_metin_yoksa_tek_katman(self):
        s = kr.suzgec('alt.png', None, None, {'bas_sn': 0, 'bit_sn': SURE}, SURE)
        self.assertNotIn('[2:v]', s)


class YanDosyaTesti(unittest.TestCase):
    def test_paket_taramalari_yan_dosyalari_saymaz(self):
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            k = t / 'cikti' / 'yayinci-20261214-ab'
            (k / 'klip-01.onceki').mkdir(parents=True)
            for ad in ('klip-01.json', 'klip-01.mp4', 'klip-01.temiz.json', 'klip-01.temiz.mp4'):
                (k / ad).write_text('{}', encoding='utf-8')
            (k / 'klip-01.onceki' / 'abc.json').write_text('{}', encoding='utf-8')
            (k / 'klip-01.onceki' / 'abc.mp4').write_text('x', encoding='utf-8')
            self.assertEqual([p.name for p in yk.paket_yollari(t)], ['klip-01.json'])
            dosyalar, _ = klip_derleme.paket_dosyalari(t, {})
            self.assertEqual([p.name for p in dosyalar], ['klip-01.json'])
            self.assertTrue(yk.yan_dosya_mi(k / 'klip-01.temiz.json'))
            self.assertFalse(yk.yan_dosya_mi(k / 'klip-01.json'))

    def test_uygunluk_nedeni(self):
        self.assertIn('adresi', kr.temiz_uret_uygun({}))
        self.assertIn('eski klip', kr.temiz_uret_uygun({'vod_url': 'u', 'video': {'kurgu': {}}}))
        self.assertIsNone(kr.temiz_uret_uygun({'vod_url': 'u', 'video': {'kurgu': {
            'kaynak_araligi': [1, 2], 'korunan_araliklar': [[0, 1]]}}}))

    def test_bozuk_yan_kayit_yok_sayilir(self):
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            (t / 'klip-01.mp4').write_bytes(b'a')
            self.assertIsNone(kr.yan_kayit_oku(t / 'klip-01.mp4'))
            (t / 'klip-01.temiz.json').write_text('{bozuk', encoding='utf-8')
            self.assertIsNone(kr.yan_kayit_oku(t / 'klip-01.mp4'))

    def test_klip_degisince_eski_temiz_gecersiz(self):
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            (t / 'klip-01.mp4').write_bytes(b'yazili')
            (t / 'g.mp4').write_bytes(b'temiz')
            yk.temiz_kaydet(t / 'g.mp4', t / 'klip-01.mp4', _kayit())
            self.assertIsNotNone(kr.yan_kayit_oku(t / 'klip-01.mp4', sha_denetle=True))
            (t / 'klip-01.mp4').write_bytes(b'yeniden uretildi')   # temiz çıkmadan yeniden kesildi
            self.assertIsNone(kr.yan_kayit_oku(t / 'klip-01.mp4', sha_denetle=True))


@unittest.skipUnless(FF, 'ffmpeg yok')
class GercekIslemeTesti(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.t = pathlib.Path(self._t.name)
        olaylar = [{'bas': 0.5, 'bit': 2.0, 'satirlar': ['Çığ düştü'],
                    'kelimeler': [{'metin': 'Çığ', 'bas': 0.5, 'bit': 1.0, 'satir': 0},
                                  {'metin': 'düştü', 'bas': 1.0, 'bit': 2.0, 'satir': 0}]}]
        self.json = _sentetik_klip(self.t, olaylar=None)
        self.olaylar = olaylar

    def tearDown(self):
        self._t.cleanup()

    def test_isle_yeni_dosya_ses_ayni_ve_geri_al_bayt_bayt(self):
        mp4 = self.json.with_suffix('.mp4')
        ilk = hashlib.sha256(mp4.read_bytes()).hexdigest()
        s = kr.isle(self.json, {'metin': 'Yeni yazı: Çığ', 'stil': 'A', 'bas_sn': 1, 'bit_sn': 3}, FF)
        self.assertTrue(s['ses_ayni'])
        self.assertAlmostEqual(s['sure_sn'], SURE, delta=.15)
        self.assertEqual(hashlib.sha256(mp4.read_bytes()).hexdigest(), s['sha256'])
        self.assertNotEqual(s['sha256'], ilk)
        self.assertTrue(pathlib.Path(s['onceki']).name.startswith(ilk[:12]))
        kayit = kr.yan_kayit_oku(mp4, sha_denetle=True)
        self.assertIsNotNone(kayit)   # yan kayıt yeni klibe göre güncel
        self.assertEqual(kayit['duzenleme']['metin'], 'Yeni yazı: Çığ')
        self.assertEqual([v['sha12'] for v in kr.surumler(self.json)], [ilk[:12]])
        g = kr.geri_al(self.json, ilk[:12])
        self.assertEqual(g['sha256'], ilk)
        self.assertEqual(hashlib.sha256(mp4.read_bytes()).hexdigest(), ilk)
        self.assertEqual(len(kr.surumler(self.json)), 2)   # düzenlenmiş sürüm de saklandı
        self.assertIsNotNone(kr.yan_kayit_oku(mp4, sha_denetle=True))

    def test_kaydetmeden_isle_klibi_degistirmez(self):
        mp4 = self.json.with_suffix('.mp4')
        once = mp4.read_bytes()
        cikti = self.t / 'deneme.mp4'
        kr.isle(self.json, {'metin': ''}, FF, kaydet=False, cikti=cikti)
        self.assertEqual(mp4.read_bytes(), once)
        self.assertTrue(cikti.stat().st_size > 1000)
        self.assertFalse(kr.onceki_klasoru(mp4).exists())

    def test_onizleme_png_540x960(self):
        png = kr.onizle(self.json, {'metin': 'Önizleme'}, ff=FF)
        self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
        self.assertEqual(int.from_bytes(png[16:20], 'big'), 540)
        self.assertEqual(int.from_bytes(png[20:24], 'big'), 960)

    def test_altyazili_kayit_ve_stil_karesi(self):
        mp4 = self.json.with_suffix('.mp4')
        kayit = kr.yan_kayit_oku(mp4)
        kayit['altyazi'] = {'olaylar': self.olaylar, 'alt_pay': 955}
        kr._yan_kayit_yaz(mp4, kayit)
        png = kr.onizle(self.json, {}, saniye=1.2, ff=FF)
        self.assertEqual(png[:4], b'\x89PNG')
        stil = json.loads(json.dumps(yk._stil_belgesi()['stiller'][0]))
        stil['kimlik'] = 'DENEME'
        stil['aciklama']['yazi_renk'] = '#00FF00'
        self.assertEqual(kr.stil_kare(stil, self.json, ff=FF)[:4], b'\x89PNG')
        self.assertEqual(kr.stil_kare(stil, None, ff=FF)[:4], b'\x89PNG')

    def test_gecersiz_surum_kimligi(self):
        for k in ('../x', 'ABCDEF123456', ''):
            with self.subTest(k=k), self.assertRaises(kr.YenidenHatasi):
                kr.geri_al(self.json, k)

    def test_temiz_yoksa_acik_hata(self):
        (self.t / 'klip-01.temiz.json').unlink()
        with self.assertRaises(kr.YenidenHatasi) as h:
            kr.isle(self.json, {}, FF)
        self.assertIn('yalnız yazılı sürüm var', str(h.exception))


if __name__ == '__main__':
    unittest.main()
