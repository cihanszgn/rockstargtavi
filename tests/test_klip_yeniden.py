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


def _olaylar():
    """İki konuşma altyazısı: ilkinde ASR hatası ('endört'), ikincisi tek kelime."""
    return [{'bas': 0.2, 'bit': 1.4, 'satirlar': ['endört dedi'],
             'kelimeler': [{'bas': 0.2, 'bit': 0.7, 'metin': 'endört', 'satir': 0},
                           {'bas': 0.8, 'bit': 1.4, 'metin': 'dedi', 'satir': 0}]},
            {'bas': 2.0, 'bit': 3.0, 'satirlar': ['tamam'],
             'kelimeler': [{'bas': 2.0, 'bit': 3.0, 'metin': 'tamam', 'satir': 0}]}]


def _onceki(kayit, **d):
    kayit['duzenleme'] = {'metin': 'Panelde yazılan', 'stil': 'A', 'ozel': {'yazi_renk': '#FFAA00'},
                          'boyut_carpan': 1.2, 'dikey_kayma': 40, 'bas_sn': 1.0, 'bit_sn': 3.0,
                          'zaman': '2026-12-16T10:00:00Z', **d}
    return kayit


class AltyaziDuzeltmeTesti(unittest.TestCase):
    """Konuşma altyazısı düzeltmesi: satır metni, gizleme, küçük zaman kayması (temiz kesimden yeniden basımda)."""

    def test_ayni_kelime_sayisi_zamanlari_korur(self):
        o = kr.altyazi_duzelt(_olaylar(), [{'i': 0, 'metin': 'ondört dedi'}], SURE)
        self.assertEqual([w['metin'] for w in o[0]['kelimeler']], ['ondört', 'dedi'])
        self.assertEqual([(w['bas'], w['bit']) for w in o[0]['kelimeler']], [(0.2, 0.7), (0.8, 1.4)])
        self.assertEqual(o[0]['satirlar'], ['ondört dedi'])
        self.assertEqual(o[1], _olaylar()[1])   # dokunulmayan satır aynen

    def test_farkli_kelime_sayisi_sureye_yayilir(self):
        o = kr.altyazi_duzelt(_olaylar(), [{'i': 0, 'metin': 'on dört dedi ya'}], SURE)
        k = o[0]['kelimeler']
        self.assertEqual([w['metin'] for w in k], ['on', 'dört', 'dedi', 'ya'])
        self.assertAlmostEqual(k[0]['bas'], 0.2)
        self.assertAlmostEqual(k[-1]['bit'], 1.4)
        for a, b in zip(k, k[1:]):
            self.assertLessEqual(a['bit'], b['bas'] + 1e-9)   # sıralı, üst üste binmez
        for w in k:
            self.assertGreater(w['bit'], w['bas'])
        self.assertGreater(k[1]['bit'] - k[1]['bas'], k[0]['bit'] - k[0]['bas'])   # uzun kelime daha uzun yanar
        self.assertEqual((o[0]['bas'], o[0]['bit']), (k[0]['bas'], k[-1]['bit']))

    def test_gizle_ve_kaydir(self):
        o = kr.altyazi_duzelt(_olaylar(), [{'i': 0, 'gizli': True}, {'i': 1, 'kayma': 0.5}], SURE)
        self.assertEqual(len(o), 1)
        self.assertEqual((o[0]['bas'], o[0]['bit']), (2.5, 3.5))
        # sınırda kırpılmaz, bütün olay sığacak kadar kayar (süre 4 sn)
        o = kr.altyazi_duzelt(_olaylar(), [{'i': 1, 'kayma': 1.0}, {'i': 0, 'kayma': -1.0}], SURE)
        self.assertEqual((o[1]['bas'], o[1]['bit']), (3.0, 4.0))
        self.assertAlmostEqual(o[0]['bas'], 0.0)
        self.assertAlmostEqual(o[0]['kelimeler'][1]['bas'], 0.6)

    def test_uzun_metin_iki_satira_sarilir_sigmayan_reddedilir(self):
        o = kr.altyazi_duzelt(_olaylar(), [{'i': 0, 'metin': 'bu cümle tek satıra kesinlikle sığmayacak kadar uzun'}], SURE)
        self.assertEqual(len(o[0]['satirlar']), 2)
        self.assertEqual({w['satir'] for w in o[0]['kelimeler']}, {0, 1})
        with self.assertRaises(kr.YenidenHatasi) as h:
            kr.altyazi_duzelt(_olaylar(), [{'i': 0, 'metin': 'kelime ' * 15}], SURE)
        self.assertIn('2. altyazı', str(h.exception).replace('1. altyazı', '2. altyazı'))
        self.assertIn('sığmıyor', str(h.exception))

    def test_ass_yeni_kelimeyi_yazar_eskiyi_yazmaz(self):
        kayit = _kayit(olaylar=_olaylar())
        n = kr.istek_dogrula({'altyazi': [{'i': 0, 'metin': 'on dört dedi'}]}, kayit)
        with tempfile.TemporaryDirectory() as tmp:
            kr.ass_yaz(kayit, kr.stil_tanimi(n), pathlib.Path(tmp), n)
            ass = (pathlib.Path(tmp) / 'altyazi.ass').read_text(encoding='utf-8-sig')
        self.assertIn('dört', ass)
        self.assertNotIn('endört', ass)
        self.assertEqual(ass.count('Dialogue:'), 4)   # 3 kelime + 'tamam'

    def test_ass_kendi_ass_kacisi_korunur(self):
        kayit = _kayit(olaylar=_olaylar())
        n = kr.istek_dogrula({'altyazi': [{'i': 1, 'metin': r'{\b1}kalın\N yok'}]}, kayit)
        with tempfile.TemporaryDirectory() as tmp:
            kr.ass_yaz(kayit, kr.stil_tanimi(n), pathlib.Path(tmp), n)
            ass = (pathlib.Path(tmp) / 'altyazi.ass').read_text(encoding='utf-8-sig')
        self.assertNotIn(r'{\b1}', ass)
        self.assertNotIn(r'kalın\N', ass)


class AltyaziIstekTesti(unittest.TestCase):
    def test_gecersiz_altyazi_istekleri_turkce(self):
        kayit = _kayit(olaylar=_olaylar())
        durumlar = {
            'liste olmalı': {'altyazi': 'x'},
            'Altyazı satırı bulunamadı': {'altyazi': [{'i': 5, 'metin': 'a'}]},
            'iki kez': {'altyazi': [{'i': 0, 'gizli': True}, {'i': 0, 'kayma': 0.2}]},
            'boş olamaz': {'altyazi': [{'i': 0, 'metin': '   '}]},
            'kayması': {'altyazi': [{'i': 0, 'kayma': 1.5}]},
            'Bilinmeyen altyazı alanı': {'altyazi': [{'i': 0, 'renk': 'x'}]},
            'Altyazı yüksekliği': {'altyazi_pay': 5000},
        }
        for beklenen, istek in durumlar.items():
            with self.subTest(beklenen=beklenen), self.assertRaises(kr.YenidenHatasi) as h:
                kr.istek_dogrula(istek, kayit)
            self.assertIn(beklenen, str(h.exception))
        with self.assertRaises(kr.YenidenHatasi) as h:
            kr.istek_dogrula({'altyazi': [{'i': 0, 'gizli': True}]}, _kayit())
        self.assertIn('konuşma altyazısı yok', str(h.exception))

    def test_yalniz_altyazi_istegi_yazi_ayarlarini_korur(self):
        kayit = _onceki(_kayit(olaylar=_olaylar()))
        n = kr.istek_dogrula({'altyazi': [{'i': 0, 'metin': 'on dört dedi'}]}, kayit)
        for k, v in (('metin', 'Panelde yazılan'), ('stil', 'A'), ('ozel', {'yazi_renk': '#FFAA00'}),
                     ('boyut_carpan', 1.2), ('dikey_kayma', 40), ('bas_sn', 1.0), ('bit_sn', 3.0)):
            self.assertEqual(n[k], v, k)
        self.assertEqual(n['altyazi'], [{'i': 0, 'metin': 'on dört dedi'}])
        self.assertNotIn('zaman', n)

    def test_altyazi_verilmezse_onceki_duzeltme_kalir_bos_liste_temizler(self):
        kayit = _onceki(_kayit(olaylar=_olaylar()), altyazi=[{'i': 1, 'gizli': True}], altyazi_pay=800)
        n = kr.istek_dogrula({'metin': 'Başka yazı'}, kayit)
        self.assertEqual(n['altyazi'], [{'i': 1, 'gizli': True}])
        self.assertEqual(n['altyazi_pay'], 800)
        n = kr.istek_dogrula({'altyazi': []}, kayit)
        self.assertEqual(n['altyazi'], [])
        self.assertEqual(n['metin'], 'Panelde yazılan')

    def test_bos_stil_simdiki_stili_korur(self):
        n = kr.istek_dogrula({'metin': 'x'}, _onceki(_kayit()))
        self.assertEqual(n['stil'], 'A')   # 'Klibin şimdiki stili' = son basımın stili, ilk kayıttaki değil
        self.assertEqual(kr.istek_dogrula({'metin': 'x'}, _kayit())['stil'], 'B')

    def test_geri_alinan_duzenleme_taban_sayilmaz(self):
        kayit = _kayit(olaylar=_olaylar())
        kayit['duzenleme'] = {'geri_alinan': 'abcdefabcdef', 'zaman': 'x'}
        n = kr.istek_dogrula({'altyazi': []}, kayit)
        self.assertEqual((n['metin'], n['stil']), ('Eski yazı', 'B'))


class KesimTesti(unittest.TestCase):
    """Klibi baştan/sondan kısaltma: yazısız kesimden; zamanlar özgün zaman çizgisinde tutulur."""

    def test_kesim_dogrulama(self):
        kayit = _kayit(olaylar=_olaylar())
        n = kr.istek_dogrula({'kes_bas': 1, 'kes_son': 0.5}, kayit)
        self.assertEqual((n['kes_bas'], n['kes_son']), (1.0, 0.5))
        for beklenen, istek in {'en az 2 saniye': {'kes_bas': 1.5, 'kes_son': 1},
                                'Baştan kesilecek': {'kes_bas': -1},
                                'kalan kısmında': {'metin': 'x', 'bas_sn': 0, 'bit_sn': 1.2, 'kes_bas': 1}}.items():
            with self.subTest(beklenen=beklenen), self.assertRaises(kr.YenidenHatasi) as h:
                kr.istek_dogrula(istek, kayit)
            self.assertIn(beklenen, str(h.exception))
        self.assertEqual(kr.istek_dogrula({'metin': 'x'}, kayit)['kes_bas'], 0)

    def test_cikis_olaylari_kesime_gore_kayar(self):
        kayit = _kayit(olaylar=_olaylar())
        n = kr.istek_dogrula({'kes_bas': 1.0, 'kes_son': 0.5}, kayit)
        o = kr.cikis_olaylari(kayit, n)
        self.assertEqual([w['metin'] for e in o for w in e['kelimeler']], ['dedi', 'tamam'])
        self.assertEqual((o[0]['kelimeler'][0]['bas'], o[0]['kelimeler'][0]['bit']), (0.0, 0.4))
        self.assertEqual((o[1]['bas'], o[1]['bit']), (1.0, 2.0))
        # önizleme özgün zaman çizgisinde: kesim uygulanmaz
        self.assertEqual(kr.cikis_olaylari(kayit, n, kesim=False)[0]['bas'], 0.2)

    def test_yazi_suzgeci_kesime_gore_kayar(self):
        n = {'bas_sn': 1.5, 'bit_sn': 3.0, 'kes_bas': 1.0, 'kes_son': 0.5}
        self.assertIn("between(t,0.50,2.00)", kr.suzgec('alt.png', 'a.png', None, kr.cikis_yazisi(n), 2.5))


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

    def test_surumler_yazisini_tasir_geri_donus_ayarlari_geri_getirir(self):
        """DA #11: listede her sürümün yazısı, kesimi ve zamanı; dönünce o sürümün ayarları taban olur."""
        mp4 = self.json.with_suffix('.mp4')
        ozgun = kr.yan_kayit_oku(mp4)['aciklama']['metin']
        ilk = hashlib.sha256(mp4.read_bytes()).hexdigest()[:12]
        kr.isle(self.json, {'metin': 'Birinci', 'stil': 'A', 'bas_sn': 0, 'bit_sn': 3, 'kes_bas': 0.5}, FF)
        birinci = hashlib.sha256(mp4.read_bytes()).hexdigest()[:12]
        kr.isle(self.json, {'metin': 'İkinci'}, FF)
        s = {v['sha12']: v for v in kr.surumler(self.json)}
        self.assertEqual(set(s), {ilk, birinci})
        self.assertEqual((s[ilk]['metin'], s[ilk]['kes_bas'], s[ilk]['kaynak']), (ozgun, 0, 'ozgun'))
        self.assertEqual((s[birinci]['metin'], s[birinci]['stil'], s[birinci]['kes_bas'], s[birinci]['kaynak']),
                         ('Birinci', 'A', 0.5, 'panel'))
        self.assertTrue(s[birinci]['kaydedildi'])
        kr.geri_al(self.json, birinci)
        kayit = kr.yan_kayit_oku(mp4, sha_denetle=True)
        self.assertEqual((kayit['duzenleme']['metin'], kayit['duzenleme']['geri_alinan']), ('Birinci', birinci))
        taban = kr._onceki_duzenleme(kayit)
        self.assertEqual((taban['metin'], taban['kes_bas']), ('Birinci', 0.5))
        self.assertNotIn('geri_alinan', taban)
        s = {v['sha12']: v for v in kr.surumler(self.json)}
        self.assertEqual(s[[k for k in s if k not in (ilk, birinci)][0]]['metin'], 'İkinci')   # dönülen de listede
        # özgün sürüme dönünce panel ayarı kalmaz (yazı yan kayıttaki özgün açıklamadır)
        kr.geri_al(self.json, ilk)
        kayit = kr.yan_kayit_oku(mp4, sha_denetle=True)
        self.assertEqual(kr._onceki_duzenleme(kayit), {})
        self.assertEqual(kayit['duzenleme']['geri_alinan'], ilk)

    def test_eski_surum_kaydi_olmadan_da_listelenir(self):
        mp4 = self.json.with_suffix('.mp4')
        kl = kr.onceki_klasoru(mp4)
        kl.mkdir()
        (kl / 'abcdefabcdef.mp4').write_bytes(b'x')
        (v,) = kr.surumler(self.json)
        self.assertEqual((v['sha12'], v['metin'], v['kaynak']), ('abcdefabcdef', None, ''))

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

    def test_kesim_ve_altyazi_duzeltmesi_gercek_basim(self):
        mp4 = self.json.with_suffix('.mp4')
        kayit = kr.yan_kayit_oku(mp4)
        kayit['altyazi'] = {'olaylar': _olaylar(), 'alt_pay': 955}
        kr._yan_kayit_yaz(mp4, kayit)
        s = kr.isle(self.json, {'metin': 'Yazı', 'bas_sn': 1.5, 'bit_sn': 3.0}, FF)
        self.assertTrue(s['ses_ayni'])
        s = kr.isle(self.json, {'kes_bas': 1.0, 'kes_son': 0.5}, FF)
        self.assertAlmostEqual(s['sure_sn'], 2.5, delta=.15)
        self.assertIsNone(s['ses_ayni'])   # kesilince ses yeniden kodlanır (kopya değil), süre denetlenir
        d = kr.yan_kayit_oku(mp4, sha_denetle=True)['duzenleme']
        self.assertEqual((d['metin'], d['kes_bas'], d['kes_son']), ('Yazı', 1.0, 0.5))
        s = kr.isle(self.json, {'altyazi': [{'i': 0, 'metin': 'on dört dedi'}]}, FF)
        self.assertAlmostEqual(s['sure_sn'], 2.5, delta=.15)   # kesim korunur
        d = kr.yan_kayit_oku(mp4, sha_denetle=True)['duzenleme']
        self.assertEqual(d['altyazi'], [{'i': 0, 'metin': 'on dört dedi'}])
        self.assertEqual(d['metin'], 'Yazı')
        s = kr.isle(self.json, {'kes_bas': 0, 'kes_son': 0}, FF)
        self.assertAlmostEqual(s['sure_sn'], SURE, delta=.15)
        self.assertTrue(s['ses_ayni'])
        png = kr.onizle(self.json, {'altyazi': [{'i': 0, 'metin': 'on dört dedi'}]}, saniye=1.0, ff=FF)
        self.assertEqual(png[:4], b'\x89PNG')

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
