import contextlib
import copy
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import haber_oto  # noqa: E402
import video_ses_yardimci as yardimci  # noqa: E402
import video_uret as v  # noqa: E402

KIMLIK = 'ornek-oyun-yama-2026-11-15'
METIN = ("Ornek Oyun'un 2. sezon yaması 1 Aralık'ta PC ve PlayStation için çıkıyor. "
         "Tüfeğin hasarı 40'tan 32'ye iniyor, maçlarda oyuncu sınırı 64 oluyor.")


def haber():
    return {'id': KIMLIK, 'tarih': '2026-11-15', 'oyun': 'Ornek Oyun', 'tur': 'guncelleme',
            'platform': ['PC', 'PlayStation'],
            'kaynaklar': [{'ad': 'Ornek geliştirici blogu', 'url': 'https://example.com/blog/yama-notlari',
                           'tarih': '2026-11-15'}],
            'diller': {'tr': {'baslik': "Ornek Oyun yaması 1 Aralık'ta geliyor", 'ozet': 'Yeni sezon yaması duyuruldu.',
                              'metin': METIN}}}


def senaryo():
    return {
        'id': KIMLIK, 'dil': 'tr', 'fps': 30, 'boyut': [1080, 1920], 'sablon_surumu': 1,
        'okunus': {},
        'sahneler': [
            {'sablon': 'baslik',
             'anlatim': "Ornek Oyun'un ikinci sezon yaması 1 Aralık'ta PC ve PlayStation için geliyor.",
             'veri': {'ust_etiket': '2. sezon', 'baslik': "Ornek Oyun yaması 1 Aralık'ta", 'vurgu': ["1 Aralık'ta"]},
             'alt_kart': {'simge': 'guncelleme', 'baslik': 'ORNEK OYUN', 'alt': '2. SEZON YAMASI'},
             'maskot': {'hareket': 'bas'}},
            {'sablon': 'kaynak',
             'anlatim': 'Geliştiricinin blog yazısına göre yama notları yayımlandı ve değişiklikler oldukça büyük.',
             'veri': {'kaynak': 0, 'alinti': "Yama 1 Aralık'ta PC ve PlayStation için çıkıyor."},
             'alt_kart': {'simge': 'kaynak', 'baslik': 'RESMÎ KAYNAK', 'alt': 'GELİŞTİRİCİ BLOGU'},
             'maskot': {'hareket': 'tara'}},
            {'sablon': 'yama_fark',
             'anlatim': "Tüfeğin hasarı 40'tan 32'ye iniyor, bu yüzden yakın mesafede daha dikkatli oynamak gerekecek.",
             'veri': {'baslik': 'Silah dengesi',
                      'satirlar': [{'ad': 'Tüfek hasarı', 'eski': '40', 'yeni': '32', 'tetik': 'hasarı'}]},
             'alt_kart': {'simge': 'yama', 'baslik': 'TÜFEĞE DÜŞÜŞ', 'alt': "HASAR 40'TAN 32'YE"},
             'maskot': {'hareket': 'bas'}},
            {'sablon': 'platform',
             'anlatim': 'Yama PC ve PlayStation için geliyor, maçlarda oyuncu sınırı da 64 kişiye çıkıyor.',
             'veri': {'baslik': 'Platformlar', 'sayilar': [{'deger': '64', 'etiket': 'OYUNCU', 'tetik': '64'}]},
             'alt_kart': {'simge': 'platform', 'baslik': 'PC VE PLAYSTATION', 'alt': '64 OYUNCU'},
             'maskot': {'hareket': 'zipla'}},
            {'sablon': 'tarih',
             'anlatim': "Takviminize not edin: yama 1 Aralık'ta yükleniyor ve sunucular kısa süre kapalı kalacak.",
             'veri': {'etiket': 'Yama günü', 'tarih': '1 Aralık', 'not': 'Sunucular kısa süre kapalı kalacak.'},
             'alt_kart': {'simge': 'takvim', 'baslik': 'YAMA GÜNÜ', 'alt': '1 ARALIK'},
             'maskot': {'hareket': 'zipla'}},
            {'sablon': 'kapanis',
             'anlatim': "Bütün yama notları ve ayrıntılar sitemizde, Control A Game'de.",
             'veri': {'cagri': 'Bütün ayrıntılar sitede'},
             'alt_kart': {'simge': 'site', 'baslik': 'CTRL+A GAME', 'alt': 'CTRL-AGAME.COM'},
             'maskot': {'hareket': 'bas'}},
        ]}


def hatalar(sen, h=None):
    """Senaryonun hata listesi; senaryo geçerliyse test başarısız olur."""
    try:
        v.senaryo_hazirla(sen, h or haber(), 'tr')
    except v.SenaryoHatasi as e:
        return e.hatalar
    raise AssertionError('SenaryoHatasi bekleniyordu')


def sahte_sinirlar(tts, bas=0.3, kelime=0.4, ara=1.0):
    """Seslendiricinin vereceği gibi noktalamasız kelime sınırları; sahneler arasında durak."""
    sinirlar, t = [], bas
    for satir in tts.split('\n'):
        for k in satir.split():
            k = k.strip(v.NOKTALAMA)
            if k:
                sinirlar.append({'k': k, 'b': round(t, 3), 's': round(t + kelime, 3)})
                t += kelime
        t += ara
    return sinirlar


class Kosucu:
    """subprocess.run yerine: komutu kaydeder, isteğe göre dosya yazar; kabuk hiç kullanılmaz."""

    def __init__(self, yap=None, kod=0):
        self.cagrilar, self.yap, self.kod = [], yap, kod

    def __call__(self, komut, **kw):
        self.cagrilar.append((komut, kw))
        if self.yap:
            self.yap(komut)
        return subprocess.CompletedProcess(komut, self.kod, stdout='', stderr='hata ayrıntısı')


def ses_yaz(komut):
    pathlib.Path(komut[-2]).write_bytes(b'ID3')
    pathlib.Path(komut[-1]).write_text(json.dumps({'olaylar': [
        {'metin': 'dünya', 'bas': 5_000_000, 'sure': 3_000_000},
        {'metin': 'Merhaba', 'bas': 1_000_000, 'sure': 4_000_000},
        {'metin': ' ', 'bas': 0, 'sure': 1}]}), encoding='utf-8')


class GecerlilikTests(unittest.TestCase):
    def test_ornek_senaryo_gecer_ve_duz_yazimla_seslendirilir(self):
        hazir = v.senaryo_hazirla(senaryo(), haber(), 'tr')
        self.assertEqual([s['sablon'] for s in hazir['sahneler']],
                         ['baslik', 'kaynak', 'yama_fark', 'platform', 'tarih', 'kapanis'])
        # Ses adları kendi yazımıyla okur; site adı söylenir, adres okunmaz.
        self.assertIn('PlayStation', hazir['tts'])
        self.assertIn("sitemizde, Control A Game'de.", hazir['tts'])
        self.assertNotIn('nokta', hazir['tts'])
        self.assertNotIn('ctrl-agame', hazir['tts'].lower())
        self.assertTrue(v.EN_KISA <= hazir['tahmini_sure'] <= v.EN_UZUN)
        # okunus gerekirse yine çalışır: yalnız seslendirmeye gider, altyazı yazılan kelimeyi gösterir.
        s = senaryo()
        s['okunus'] = {'PlayStation': 'Pleysteyşın'}
        okunuslu = v.senaryo_hazirla(s, haber(), 'tr')
        self.assertIn('Pleysteyşın', okunuslu['tts'])
        self.assertNotIn('PlayStation', okunuslu['tts'])
        self.assertIn('PlayStation', okunuslu['sahneler'][0]['kelimeler'])
        platform = hazir['sahneler'][3]['veri']
        self.assertEqual([p['ad'] for p in platform['platformlar']], ['PC', 'PLAYSTATION'])
        self.assertEqual(platform['pencere'], 'ORNEK OYUN')
        tarih = hazir['sahneler'][4]['veri']
        self.assertEqual((tarih['gun_bas'], tarih['ay'], tarih['yil']), (1, 12, 2026))
        self.assertEqual(tarih['yil_metin'], '2026', 'yıl haberin kendi tarihinden gelir')
        h = haber()
        h['tarih'] = '2026-12-20'
        h['diller']['tr']['metin'] = METIN.replace("1 Aralık'ta", "1 Ocak'ta")
        s = senaryo()
        for sahne in s['sahneler']:
            sahne['anlatim'] = sahne['anlatim'].replace("1 Aralık'ta", "1 Ocak'ta")
        s['sahneler'][0]['veri']['baslik'] = "Ornek Oyun yaması 1 Ocak'ta"
        s['sahneler'][0]['veri']['vurgu'] = ["1 Ocak'ta"]
        s['sahneler'][1]['veri']['alinti'] = "Yama 1 Ocak'ta PC ve PlayStation için çıkıyor."
        s['sahneler'][4]['veri']['tarih'] = '1 Ocak'
        s['sahneler'][4]['alt_kart']['alt'] = '1 OCAK'
        s['id'] = h['id']
        tarih = v.senaryo_hazirla(s, h, 'tr')['sahneler'][4]['veri']
        self.assertEqual((tarih['yil'], tarih['yil_metin']), (2027, ''), 'haberde geçmeyen yıl ekrana yazılmaz')
        self.assertEqual(hazir['sahneler'][0]['veri']['ust_etiket'], '2. SEZON')

    def test_gercek_senaryolar_haber_metniyle_tutarli(self):
        if not v.ICERIK.exists():
            self.skipTest('data/icerik.json yok')
        icerik = {x['id']: x for x in v.haberler()}
        dosyalar = sorted(v.SENARYO.glob('*.json'))
        self.assertGreaterEqual(len(dosyalar), 2)
        for yol in dosyalar:
            kimlik, dil = yol.stem.rsplit('-', 1)
            with self.subTest(yol.name):
                if kimlik not in icerik:
                    self.skipTest(f'{kimlik} haberi yok')
                self.assertEqual(v.senaryo_dosyasi_denetle(yol, icerik[kimlik], dil), [])

    def test_haberde_olmayan_sayi_reddedilir(self):
        s = senaryo()
        s['sahneler'][2]['veri']['satirlar'][0]['yeni'] = '99'
        self.assertIn('sahneler[2].veri.satirlar[0].yeni: "99" sayısı haber metninde yok', hatalar(s))
        s = senaryo()
        s['sahneler'][1]['anlatim'] += ' Oyuncu sayısı 120 bine çıktı.'
        self.assertTrue(any('"120" sayısı haber metninde yok' in e for e in hatalar(s)))
        s = senaryo()
        s['okunus']['PlayStation'] = 'Pleysteyşın 5'
        self.assertTrue(any(e.startswith('okunus.PlayStation') and '"5"' in e for e in hatalar(s)))

    def test_yazili_sayi_haber_metninde_sayilir(self):
        # Gerçek aday (model-6, tr): metin "ilk üç bölümü" diyor; sahne rakam "3" yazdı. Aynı değer.
        haber_ = {'oyun': 'Monster Hunter Wilds', 'tarih': '2026-12-04T00:00:00+00:00',
                  'diller': {'tr': {'baslik': 'Monster Hunter Wilds', 'ozet': '',
                                    'metin': 'Demo, karakter oluşturma ile ilk üç bölümü içeriyor.'}}}
        d = v.Denetci(haber_, 'tr')
        d.sayi('y', 'ilk 3 bölüm')
        self.assertEqual(d.hatalar, [])
        d.sayi('y', 'ilk 7 bölüm')
        self.assertTrue(any('"7" sayısı haber metninde yok' in e for e in d.hatalar))
        # Sıradan kelimeler sayıya dönüşmez: "bir" metinde varsa 1 kabul edilmez.
        # Haberdeki "15.000" anlatımda "15 bin", "1.500.000" ise "1,5 milyon" söylenebilir.
        d3 = v.Denetci({'oyun': 'X', 'tarih': '', 'diller': {'tr': {'metin': '15.000 NPC ve 1.500.000 oyuncu.'}}}, 'tr')
        d3.sayi('y', '15 bin NPC, 1,5 milyon oyuncu')
        self.assertEqual(d3.hatalar, [])
        d3.sayi('y', '16 bin NPC')
        self.assertTrue(any('"16" sayısı' in e for e in d3.hatalar))
        d2 = v.Denetci({'oyun': 'X', 'tarih': '', 'diller': {'tr': {'metin': 'Bir oyuncu ile oynanır.'}}}, 'tr')
        d2.sayi('y', 'bir 1 oyuncu')
        self.assertTrue(any('"1" sayısı' in e for e in d2.hatalar))

    def test_web_adresi_seslendirilmez(self):
        for anlatim in ("Bütün ayrıntılar ctrl-agame.com'da.", 'Ayrıntılar www.ornek.net adresinde.',
                        'Notlar https://example.com/blog sayfasında.', "Ayrıntılar kontrol ey geym nokta kom'da."):
            s = senaryo()
            s['sahneler'][5]['anlatim'] = anlatim
            with self.subTest(anlatim):
                self.assertTrue(any(e.startswith('sahneler[5].anlatim: web adresi') for e in hatalar(s)))
        # okunusla sokulan adres de yakalanır: seslendirmeye giden metin denetlenir.
        s = senaryo()
        s['okunus'] = {'Control A Game': 'kontrol ey geym nokta kom'}
        self.assertTrue(any(e.startswith('sahneler[5].anlatim: web adresi') for e in hatalar(s)))
        for temiz in ('Sürüm 1.5 bugün EA app üzerinden geliyor.', "MBZ-19 ve ACS12 Siege'in yeni silahları."):
            self.assertIsNone(v.WEB_ADRESI.search(temiz), temiz)

    def test_tarih_haberde_aynen_gecmeli(self):
        s = senaryo()
        s['sahneler'][4]['veri']['tarih'] = '2 Aralık'
        self.assertIn('sahneler[4].veri.tarih: "2 Aralık" haber metninde aynen geçmiyor', hatalar(s))
        s['sahneler'][4]['veri']['tarih'] = 'yakında'
        self.assertTrue(any('gün ve ay adı olmalı' in e for e in hatalar(s)))

    def test_yapi_hatalari(self):
        s = senaryo()
        s['calistir'] = 'rm -rf /'
        self.assertIn('senaryo.calistir: bilinmeyen alan', hatalar(s))
        s = senaryo()
        s['sahneler'] = s['sahneler'][1:]
        self.assertIn('sahneler: ilk sahne baslik, son sahne kapanis olmalı', hatalar(s))
        s = senaryo()
        s['sahneler'] = s['sahneler'][:2]
        self.assertEqual(hatalar(s), ['sahneler: 3–9 sahnelik liste olmalı'])
        s = senaryo()
        s['id'] = 'baska-haber'
        self.assertTrue(any(e.startswith('id: haber kimliğiyle aynı olmalı') for e in hatalar(s)))
        s = senaryo()
        s['sahneler'][2]['sablon'] = 'video_oynat'
        self.assertTrue(any(e.startswith('sahneler[2].sablon: şunlardan biri olmalı') for e in hatalar(s)))
        s = senaryo()
        s['sahneler'][2]['veri']['satirlar'][0]['tetik'] = 'zırh'
        self.assertTrue(any('"zırh" bu sahnenin anlatımında geçmiyor' in e for e in hatalar(s)))
        s = senaryo()
        s['sahneler'][0]['maskot']['hareket'] = 'uc'
        self.assertTrue(any(e.startswith('sahneler[0].maskot.hareket') for e in hatalar(s)))
        s = senaryo()
        s['sablon_surumu'] = v.SABLON_SURUMU + 1
        self.assertTrue(any(e.startswith('sablon_surumu: şunlardan biri olmalı') for e in hatalar(s)))
        for surum in v.OKUNAN_SURUMLER:
            s['sablon_surumu'] = surum
            v.senaryo_hazirla(s, haber(), 'tr')

    def test_tasma_ve_uzunluk_sinirlari(self):
        s = senaryo()
        s['sahneler'][0]['alt_kart']['baslik'] = 'ORNEK OYUN İKİNCİ SEZON YAMASI GELİYOR'
        self.assertTrue(any(e.startswith('sahneler[0].alt_kart.baslik: en çok 26 karakter') for e in hatalar(s)))
        s = senaryo()
        s['sahneler'][3]['veri']['sayilar'][0]['etiket'] = 'AZAMİOYUNCUKAPASİTESİ'
        self.assertIn('sahneler[3].veri.sayilar[0].etiket: "AZAMİOYUNCUKAPASİTESİ" kelimesi alana sığmıyor', hatalar(s))
        s = senaryo()
        s['sahneler'][1]['veri']['alinti'] = ' '.join(['Yama notları uzun bir açıklama içeriyor.'] * 4)
        self.assertTrue(any(e.startswith('sahneler[1].veri.alinti: en çok 150 karakter') for e in hatalar(s)))
        s = senaryo()
        for sahne in s['sahneler']:
            sahne['anlatim'] = sahne['anlatim'].split()[0] + ' ' + sahne['anlatim'].split()[-1]
        for sahne in s['sahneler']:
            for oge in sahne['veri'].get('satirlar', []) + sahne['veri'].get('sayilar', []):
                oge.pop('tetik', None)
        self.assertTrue(any(e.startswith('sahneler: tahmini süre') for e in hatalar(s)))

    def test_zamanlama_alanlari_yok_sayilir_uyari_verir(self):
        s = senaryo()
        s['sahneler'][1]['bas'] = 3.0
        s['sahneler'][1]['maskot']['konum'] = [10, 10]
        uyarilar = v.senaryo_hazirla(s, haber(), 'tr')['uyarilar']
        self.assertIn('sahneler[1].bas: zamanlamadan hesaplanır, yazılan değer yok sayıldı', uyarilar)
        self.assertTrue(any('maskot.konum' in u for u in uyarilar))

    def test_kanca_ve_kisa_sure_uyarilari(self):
        self.assertEqual(v.EN_KISA, 15.0)
        self.assertEqual(v.KUYRUK, 0.7)
        self.assertEqual(v.KELIME_ARALIGI['tr'], (35, 65))
        self.assertEqual(v.KELIME_ARALIGI['en'], (55, 95))
        # Kısa (~18-24 sn) ve vurgulu senaryo hatasız ve kanca uyarısız geçer.
        kisa = copy.deepcopy(senaryo())
        kisa['sahneler'] = [kisa['sahneler'][0], kisa['sahneler'][2], kisa['sahneler'][-1]]
        hazir = v.senaryo_hazirla(kisa, haber(), 'tr')
        self.assertTrue(15.0 <= hazir['tahmini_sure'] <= 35.0)
        self.assertFalse(any('kanca' in u or 'vurgu' in u for u in hazir['uyarilar']), hazir['uyarilar'])
        # Boş vurgu ve uzun açılış anlatımı hata değil uyarı üretir.
        uyarili = copy.deepcopy(kisa)
        uyarili['sahneler'][0]['veri']['vurgu'] = []
        uyarili['sahneler'][0]['anlatim'] = (
            "Ornek Oyun'un ikinci sezon yaması 1 Aralık'ta PC ve PlayStation için çıkıyor "
            "ve silah dengesiyle birlikte oyuncu sınırı tamamen yenileniyor."
        )
        uyarilar = v.senaryo_hazirla(uyarili, haber(), 'tr')['uyarilar']
        self.assertTrue(any('veri.vurgu boş' in u for u in uyarilar), uyarilar)
        self.assertTrue(any('ilk 2 sn kancası' in u for u in uyarilar), uyarilar)
        # 40 sn üzeri senaryo geriye dönük geçerlidir ama süre uyarısı verir.
        uzun = copy.deepcopy(senaryo())
        uzun['sahneler'][1]['anlatim'] += ' ' + ' '.join(['Yeni sezon detayları geliştirici blogunda açıklandı.'] * 4)
        uzun_hazir = v.senaryo_hazirla(uzun, haber(), 'tr')
        self.assertGreater(uzun_hazir['tahmini_sure'], v.HEDEF_SURE_UST)
        self.assertTrue(any('20–35 sn' in u for u in uzun_hazir['uyarilar']), uzun_hazir['uyarilar'])

    def test_senaryo_oku_kimligi_yol_olarak_kullanmaz(self):
        for kimlik, dil in (('../../etc/passwd', 'tr'), ('ornek-oyun', 'tr/../x'), ('A b', 'tr')):
            with self.assertRaises(v.SenaryoHatasi):
                v.senaryo_oku(kimlik, dil, pathlib.Path(tempfile.gettempdir()))

    def test_bozuk_json_hata_listesi_verir(self):
        with tempfile.TemporaryDirectory() as t:
            yol = pathlib.Path(t) / f'{KIMLIK}-tr.json'
            yol.write_text('{bozuk', encoding='utf-8')
            sonuc = v.senaryo_dosyasi_denetle(yol, haber(), 'tr')
            self.assertEqual(len(sonuc), 1)
            self.assertIn('JSON okunamadı', sonuc[0])


class MetinTests(unittest.TestCase):
    def test_turkce_buyuk_harf(self):
        self.assertEqual(v.tr_upper('dereceli ikiye ayrılıyor'), 'DERECELİ İKİYE AYRILIYOR')
        self.assertEqual(v.tr_upper('battle pass', 'en'), 'BATTLE PASS')

    def test_okunus_eki_ve_noktalamayi_korur(self):
        self.assertEqual(v.okunus_uygula(['Rainbow', 'Six', "Siege'in", 'yeni'], {'Rainbow Six Siege': 'Reynbou Siks Siyc'}),
                         [([0, 1, 2], "Reynbou Siks Siyc'in"), ([3], 'yeni')])
        self.assertEqual(v.okunus_uygula(['Steam,'], {'Steam': 'Stiim'}), [([0], 'Stiim,')])
        self.assertEqual(v.okunus_uygula(['steam', 'Steamy'], {'Steam': 'Stiim'}), [([0], 'steam'), ([1], 'Steamy')])

    def test_kapanis_site_adini_soylemeli(self):
        s = senaryo()
        s['sahneler'][-1]['anlatim'] = 'Bütün yama notları ve ayrıntılar sitemizde yayında.'
        self.assertTrue(any('sitenin adını' in str(h) for h in hatalar(s)))

    def test_pencere_basligi(self):
        D = v.Denetci(haber(), 'tr')
        self.assertEqual(v._pencere(D, 'platform', {'baslik': 'PLATFORMLAR'}), 'ORNEK OYUN')
        self.assertEqual(v._pencere(D, 'kaynak', {'alan': 'example.com'}), 'example.com')
        self.assertEqual(v._pencere(D, 'maddeler', {'baslik': 'DOC YENİLENİYOR'}), 'DOC YENİLENİYOR')
        self.assertTrue(v._pencere(D, 'maddeler', {'baslik': 'Ç' * 80}).endswith('…'))


class ZamanlamaTests(unittest.TestCase):
    def test_kelime_sahne_ve_altyazi_zamanlari(self):
        hazir = v.senaryo_hazirla(senaryo(), haber(), 'tr')
        sinirlar = sahte_sinirlar(hazir['tts'])
        z = v.zamanla(hazir, sinirlar, sinirlar[-1]['s'] + 0.5)
        kel = z['kelimeler']
        self.assertEqual(len(kel), hazir['kelime_sayisi'])
        for a, b in zip(kel, kel[1:]):
            self.assertLessEqual(a['b'], b['b'])
            self.assertLess(a['b'], a['s'])
        sahneler = z['sahneler']
        self.assertEqual(sahneler[0]['bas'], 0.0)
        for a, b in zip(sahneler, sahneler[1:]):
            self.assertEqual(a['bit'], b['bas'])
            self.assertLess(a['bas'], a['bit'])
        self.assertEqual(sahneler[-1]['bit'], z['sure'])
        self.assertGreaterEqual(z['sure'], kel[-1]['s'] + v.KUYRUK)
        # sahne, ilk sözünden ONDEN kadar önce açılır
        ilk_soz = sahneler[2]['altyazi'][0]['b']
        self.assertAlmostEqual(sahneler[2]['bas'], ilk_soz - v.ONDEN, places=3)
        satir = sahneler[2]['veri']['satirlar'][0]
        self.assertTrue(sahneler[2]['bas'] <= satir['goster'] <= sahneler[2]['bit'])
        self.assertNotIn('tetik', satir)
        A = v.duzen()['altyazi']
        self.assertLessEqual(A['en_cok_kelime'], 6)
        sira = []
        for p in z['parcalar']:
            idx = [i for s in p['satirlar'] for i in s]
            self.assertLessEqual(len(p['satirlar']), 2)
            self.assertLessEqual(len(idx), A['en_cok_kelime'])
            self.assertLessEqual(p['b'], p['s'])
            self.assertLessEqual(p['s'], p['bitis'] + 1e-9)
            sira += idx
        self.assertEqual(sira, list(range(len(kel))), 'her kelime bir kez ve sırayla altyazıda')
        sahne_no = [si for si, s in enumerate(hazir['sahneler']) for _ in s['kelimeler']]
        for p in z['parcalar']:
            idx = [i for s in p['satirlar'] for i in s]
            self.assertEqual(len({sahne_no[i] for i in idx}), 1, 'altyazı parçası sahne sınırını aşmaz')
        vtt = v.vtt_yaz(kel, z['parcalar'])
        self.assertTrue(vtt.startswith('WEBVTT\n\n'))
        self.assertEqual(vtt.count(' --> '), len(z['parcalar']))

    def test_gosterim_zamanlari_gec_ve_ters_tetikte_denetimden_once_oturur(self):
        # 1) Son tetik sahnenin %95'inde: kart 0.92 denetiminden en az 0.5 sn önce açılmalı (es/fr gta-vi maddeler)
        kel = ['bir', 'iki', 'uc', 'dort', 'son']
        zam = [{'k': k, 'b': 20.0 + i * 2.3, 's': 20.0 + i * 2.3 + 0.4} for i, k in enumerate(kel)]
        ogeler = [{'metin': 'A', 'tetik': 'iki'}, {'metin': 'B', 'tetik': 'son'}]
        v._gosterim_zamanlari(ogeler, kel, zam, 20.0, 30.0)
        self.assertAlmostEqual(ogeler[0]['goster'], 22.3, places=3)
        self.assertLessEqual(ogeler[1]['goster'], 20.0 + 10.0 * 0.92 - 0.5 + 1e-9)
        self.assertLessEqual(ogeler[1]['goster'], 30.0 - 0.85 + 1e-9)
        # 2) İlk tetik ikinciden sonra ve sahne sonunda (mlb-the-show-27 tr): ilk öge ikinciyi tavana sıkıştırmaz
        ogeler_ters = [{'metin': 'A', 'tetik': 'son'}, {'metin': 'B', 'tetik': 'dort'}]
        v._gosterim_zamanlari(ogeler_ters, kel, zam, 20.0, 26.0)
        self.assertLess(ogeler_ters[0]['goster'], ogeler_ters[1]['goster'])
        self.assertLessEqual(ogeler_ters[1]['goster'], 20.0 + 6.0 * 0.92 - 0.5 + 1e-9)

    def test_altyazi_kirma_cezasi(self):
        self.assertEqual(v.kirma_cezasi('750', 'mermi'), v.KIRILMAZ, 'sayı birimden ayrılmaz')
        self.assertEqual(v.kirma_cezasi('11.', 'yılın'), v.KIRILMAZ, 'sıra sayısı kelimesinden ayrılmaz')
        self.assertEqual(v.kirma_cezasi('atıyor,', 'şarjör'), 0.0, 'noktalamada kırmak bedava')
        self.assertEqual(v.kirma_cezasi('yeni', 'silah'), 0.8)
        self.assertGreater(v.kirma_cezasi('ve', 'Jäger'), v.kirma_cezasi('Thunderbird', 've'), 'bağlaçta bitmek pahalı')
        self.assertGreater(v.kirma_cezasi('sunucular', 'de'), v.kirma_cezasi('sunucular', 'kapalı'), 'ekle başlamak pahalı')
        self.assertLess(v.kirma_cezasi('2,', '3'), v.KIRILMAZ, 'sayı dizisi gerekirse kırılabilir')

    def test_altyazi_parcalari_ortalama_ve_sinirlar(self):
        metin = ('Yeni hafif makineli MBZ-19 dakikada 750 mermi atıyor, 64 mermilik şarjör taşıyor ve 33 hasar veriyor. '
                 'Warden, Thunderbird ve Jäger kullanabilecek.')
        kel = [{'k': k, 'b': round(i * 0.35, 3), 's': round(i * 0.35 + 0.3, 3), 'sahne': 0} for i, k in enumerate(metin.split())]
        parcalar = v.parcalara_bol(kel)
        A = v.duzen()['altyazi']
        boylar = []
        for p in parcalar:
            idx = [i for s in p['satirlar'] for i in s]
            self.assertLessEqual(len(p['satirlar']), A['en_cok_satir'])
            self.assertLessEqual(len(idx), A['en_cok_kelime'])
            boylar.append(len(idx))
        self.assertTrue(3 <= sum(boylar) / len(boylar) <= 5, boylar)
        sonlar = [kel[p['satirlar'][-1][-1]]['k'] for p in parcalar]
        self.assertIn('veriyor.', sonlar, 'cümle sonu parçayı bitirir')
        for a, b in zip(parcalar, parcalar[1:]):
            self.assertLess(v.kirma_cezasi(kel[a['satirlar'][-1][-1]]['k'], kel[b['satirlar'][0][0]]['k']), v.KIRILMAZ)

    def test_vtt_html_kacisi(self):
        kel = [{'k': '<b>', 'b': 0.0, 's': 0.5}, {'k': 'A&B', 'b': 0.5, 's': 1.0}]
        vtt = v.vtt_yaz(kel, [{'b': 0.0, 's': 1.0, 'bitis': 1.2, 'satirlar': [[0, 1]]}])
        self.assertIn('00:00:00.000 --> 00:00:01.200', vtt)
        self.assertIn('&lt;b&gt; A&amp;B', vtt)

    def test_sesle_hizala(self):
        kel = [{'k': 'a', 'b': 0.0, 's': 0.5}, {'k': 'b', 'b': 0.5, 's': 1.0}, {'k': 'c', 'b': 1.6, 's': 2.5}]
        yeni = v.sesle_hizala(kel, [(1.1, 2.0)])
        self.assertEqual([(w['b'], w['s']) for w in yeni], [(0.1, 0.6), (0.6, 1.1), (2.0, 2.6)])
        self.assertEqual(kel[0]['b'], 0.0, 'girdi değişmez')
        self.assertEqual(v.sesle_hizala(kel, []), kel)
        # durakla kelime bitişi arasındaki fark mantıksızsa sabit kayma uygulanmaz
        uzak = v.sesle_hizala(kel, [(1.6, 2.0)])
        self.assertEqual((uzak[0]['b'], uzak[0]['s']), (0.0, 0.5))
        # kayma en çok 0.25 sn
        tek = v.sesle_hizala([{'k': 'a', 'b': 0.0, 's': 0.5}], [(0.78, 1.2)])
        self.assertEqual(tek[0]['b'], 0.25)

    def test_olaylar_saniyeye_cevrilir(self):
        ham = {'olaylar': [{'metin': 'b', 'bas': 20_000_000, 'sure': 5_000_000},
                           {'metin': 'a', 'bas': 10_000_000, 'sure': 5_000_000}, {'metin': ' ', 'bas': 0, 'sure': 1}]}
        self.assertEqual(v.olaylari_kelimeye(ham), [{'k': 'a', 'b': 1.0, 's': 1.5}, {'k': 'b', 'b': 2.0, 's': 2.5}])

    def araliklar_esit(self, bulunan, beklenen):
        self.assertEqual(len(bulunan), len(beklenen))
        for x, y in zip(bulunan, beklenen):
            if y is None:
                self.assertIsNone(x)
            else:
                self.assertAlmostEqual(x[0], y[0], places=6)
                self.assertAlmostEqual(x[1], y[1], places=6)

    def test_turkce_sayi_okunusu(self):
        for n, soz in ((0, 'sıfır'), (11, 'on bir'), (100, 'yüz'), (750, 'yedi yüz elli'), (1000, 'bin'),
                       (1500, 'bin beş yüz'), (2026, 'iki bin yirmi altı'), (64000, 'altmış dört bin')):
            self.assertEqual(v.sayi_oku_tr(n), soz)
        self.assertEqual(v._soz_norm('1.500', 'tr'), 'binbeşyüz', 'binlik ayırıcılı sayı tek sayıdır')
        self.assertEqual(v._soz_norm("11.", 'tr'), 'onbir')
        self.assertEqual(v._soz_norm("750'ye", 'tr'), 'yediyüzelliye')
        self.assertEqual(v._soz_norm('750', None), '750', 'dili tanınmayan metne dokunulmaz')

    def test_sayi_okunusu_en_es_fr(self):
        for n, en, es, fr in ((750, 'seven hundred fifty', 'setecientos cincuenta', 'sept cent cinquante'),
                              (2026, 'two thousand twenty-six', 'dos mil veintiséis', 'deux mille vingt-six'),
                              (80, 'eighty', 'ochenta', 'quatre-vingts'),
                              (200, 'two hundred', 'doscientos', 'deux cents'),
                              (64, 'sixty-four', 'sesenta y cuatro', 'soixante-quatre'),
                              (100, 'one hundred', 'cien', 'cent')):
            self.assertEqual(v.sayi_oku_en(n), en)
            self.assertEqual(v.sayi_oku_es(n), es)
            self.assertEqual(v.sayi_oku_fr(n), fr)
        self.assertEqual(v.yil_oku_en(2026), 'twenty twenty-six')
        self.assertEqual(v.sira_oku_en(21), 'twenty-first')
        self.assertEqual(v._soz_norm('750 rounds', 'en'), 'sevenhundredfiftyrounds')
        self.assertEqual(v._soz_norm('1,500', 'en'), 'onethousandfivehundred')
        self.assertEqual(v._soz_norm('1.500', 'es'), 'milquinientos')
        self.assertEqual(v._soz_norm('1.500', 'fr'), 'millecinqcents')
        self.assertEqual(v._soz_norm('3,5', 'fr'), 'troisvirgulecinq')
        self.assertEqual(v._soz_norm('750', 'tr'), 'yediyüzelli', 'Türkçe davranış değişmedi')

    def test_dil_kurali_tablosu_ve_kapanis(self):
        self.assertEqual(v.dil_kurali('tr'), v.dil_kurali(None))
        self.assertEqual(v.dil_kurali('xx'), v.dil_kurali('tr'), 'bilinmeyen dil Türkçe kuralına düşer')
        self.assertEqual(v.BAGLI_SON, v.DIL_KURALI['tr']['bagli_son'])
        for dil in ('tr', 'en', 'es', 'fr'):
            c = v.kapanis_cumlesi(dil)
            self.assertIn(v.SITE_ADI, c, f'{dil}: kapanışta site adı söylenir')
            self.assertNotIn('.com', c)
            self.assertNotIn('ctrl-agame', c.lower(), f'{dil}: web adresi seslendirilmez')
            self.assertTrue(v.site_adi_var(c))
        self.assertFalse(v.site_adi_var('Bütün ayrıntılar sitede.'))

    def test_dil_kuralina_gore_bagli_kelime(self):
        self.assertGreater(v.kirma_cezasi('the', 'rifle', 'en'), v.kirma_cezasi('rifle', 'the', 'en'),
                           'İngilizcede "the" satır sonunda kalmaz')
        self.assertGreater(v.kirma_cezasi('de', 'armas', 'es'), v.kirma_cezasi('armas', 'de', 'es'),
                           'İspanyolcada "de" satır sonunda kalmaz')
        self.assertGreater(v.kirma_cezasi('le', 'fusil', 'fr'), v.kirma_cezasi('fusil', 'le', 'fr'),
                           'Fransızcada "le" satır sonunda kalmaz')
        self.assertEqual(v.kirma_cezasi('yeni', 'silah', 'tr'), 0.8)

    def test_fransizca_kesme_okunusu(self):
        okunus = {'Operation': 'Opereyşın'}
        self.assertEqual(v.okunus_uygula(["l'Operation"], okunus, dil='fr'), [([0], "l'Opereyşın")])
        self.assertEqual(v.okunus_uygula(["d'Operation,"], okunus, dil='fr'), [([0], "d'Opereyşın,")])
        self.assertEqual(v.okunus_uygula(["Operation"], okunus, dil='fr'), [([0], 'Opereyşın')])
        self.assertEqual(v.okunus_uygula(["l'Operation"], okunus, dil='tr'), [([0], "l'Operation")],
                         'kesme ayırma yalnız Fransızcada')

    def test_roma_rakami_sozcukle_okunur(self):
        def oku(metin, dil):
            return ' '.join(b[1] for b in v.yazim_oku(v.okunus_uygula(metin.split(), {}, dil=dil), dil))
        self.assertEqual(oku("Crusader Kings III'ün yeni paketi, Final Fantasy XIV'te (GTA VI).", 'tr'),
                         "Crusader Kings üç'ün yeni paketi, Final Fantasy on dört'te (GTA altı).")
        self.assertEqual(oku("Final Fantasy XIV's Road and Crusader Kings III", 'en'),
                         "Final Fantasy fourteen's Road and Crusader Kings three")
        self.assertEqual(oku('Final Fantasy XIV, Grand Theft Auto VI', 'es'), 'Final Fantasy catorce, Grand Theft Auto seis')
        self.assertEqual(oku('Final Fantasy XIV', 'fr'), 'Final Fantasy quatorze')
        self.assertEqual(oku('Final Fantasy XIV', 'de'), 'Final Fantasy 14', 'sayı okuyucusu olmayan dilde rakam')
        # Tek harfler ad ya da sürümdür; Roma rakamı olmayan büyük harf dizileri de değişmez.
        ayni = 'Xbox Series X|S ve X, V, I, MIX, XL, IIII, VX'
        self.assertEqual(oku(ayni, 'tr'), ayni)
        self.assertEqual([v.roma_degeri(x) for x in ('II', 'IV', 'IX', 'XIV', 'XIX', 'XXXIX', 'X', 'XL', 'vi')],
                         [2, 4, 9, 14, 19, 39, None, None, None])

    def test_turkce_birim_sozcukle_okunur(self):
        def oku(metin, dil='tr'):
            return ' '.join(b[1] for b in v.yazim_oku(v.okunus_uygula(metin.split(), {}, dil=dil), dil))
        self.assertEqual(oku('Steam Machine 2TB listesi kapandı; 512GB modeli açıldı.'),
                         'Steam Machine iki terabayt listesi kapandı; beş yüz on iki gigabayt modeli açıldı.')
        # Ek harf okunuşuna göre yazılmış olabilir (GB'ye); "gigabayt"a uyan ek takılır.
        self.assertEqual(oku("512GB'a geçiş, 2 TB'ye geçiş, 16 GB'lik bellek"),
                         'beş yüz on iki gigabayta geçiş, 2 terabayta geçiş, 16 gigabaytlık bellek')
        self.assertEqual(oku('GB ve TB kısaltmaları'), 'GB ve TB kısaltmaları', 'sayıya bağlı olmayan kısaltma değişmez')
        self.assertEqual(oku('the 512GB model', 'en'), 'the 512GB model', 'İngilizce ses birimi doğru okuyor')
        # Senaryodaki okunus önce gelir.
        self.assertEqual(' '.join(b[1] for b in v.yazim_oku(v.okunus_uygula(['512GB'], {'512GB': 'yarım terabayt'}), 'tr')),
                         'yarım terabayt')

    def test_sozcukler_arasindaki_egik_cizgi_okunmaz(self):
        def oku(metin, dil):
            return ' '.join(b[1] for b in v.yazim_oku(v.okunus_uygula(metin.split(), {}, dil=dil), dil))
        self.assertEqual(oku('las colas Solo/Duo, 24/7 y PS4/PS5', 'es'), 'las colas Solo Duo, 24/7 y PS4/PS5')

    def test_yazim_oku_yalniz_sese_gider(self):
        s = senaryo()
        s['sahneler'][0]['anlatim'] = "Ornek Oyun II'nin ikinci sezon yaması 1 Aralık'ta PC ve PlayStation için geliyor."
        h = v.senaryo_hazirla(s, haber(), 'tr')
        self.assertIn("Ornek Oyun iki'nin", h['tts'])
        self.assertIn("II'nin", h['sahneler'][0]['kelimeler'], 'altyazı yazılan kelimeyi gösterir')

    def test_hizala_birim_kisaltmasini_esler(self):
        # Konuşma tanıma "512 GB" de verse "beş yüz on iki gigabayt" da verse söylenen birimle aynı harflere iner.
        self.assertEqual(v._soz_norm('512 gb', 'tr'), v._soz_norm('beş yüz on iki gigabayt', 'tr'))
        self.assertEqual(v._soz_norm("2TB'a", 'tr'), v._soz_norm('iki terabayta', 'tr'))

    def test_hizala_tanimadaki_sozlu_sayilari_esler(self):
        # Konuşma tanıma rakamı sözle yazar; iki taraf aynı çevrildiği için "750" üç tanıma kelimesine oturur.
        tani = [{'k': 'dakikada', 'b': 0.0, 's': 0.5}, {'k': 'yedi', 'b': 0.5, 's': 0.7}, {'k': 'yüz', 'b': 0.7, 's': 0.9},
                {'k': 'elli', 'b': 0.9, 's': 1.2}, {'k': 'mermi', 'b': 1.2, 's': 1.6}]
        birimler = ['dakikada', '750', 'mermi']
        self.araliklar_esit(v.hizala(birimler, tani, 'tr'), [(0.0, 0.5), (0.5, 1.2), (1.2, 1.6)])
        self.araliklar_esit(v.hizala(birimler, tani), [(0.0, 0.5), None, (1.2, 1.6)])

    def test_hizala_birlesik_tanima_kelimesini_ara_birimlere_boler(self):
        # "EA app, Steam, Epic" tek kelime ("eapic") duyuldu: iki uç arasındaki birimler o sürede söylenmiştir.
        tani = [{'k': 'eapic', 'b': 1.0, 's': 3.6}]
        self.araliklar_esit(v.hizala(['EA', 'app,', 'Steam,', 'Epic'], tani, 'tr'),
                            [(1.0, 1.4), (1.4, 2.0), (2.0, 3.0), (3.0, 3.6)])

    def test_duraklara_yerlestir(self):
        d = [(2.0, 2.5)]
        self.araliklar_esit(v._duraklara_yerlestir([(2.1, 2.9)], d), [(2.5, 2.9)])      # durakta başlayan, durak bitince
        self.araliklar_esit(v._duraklara_yerlestir([(1.5, 2.2)], d), [(1.5, 2.0)])      # durağa taşan, durak başında biter
        self.araliklar_esit(v._duraklara_yerlestir([(1.8, 2.8)], d), [(1.8, 2.8)])      # durağı kapsayan (MBZ-19) olduğu gibi
        self.araliklar_esit(v._duraklara_yerlestir([(1.0, 2.0), (2.6, 3.0)], d), [(1.0, 2.0), (2.5, 3.0)])  # geç başlayan
        self.araliklar_esit(v._duraklara_yerlestir([(1.0, 1.85), (2.5, 3.0)], d), [(1.0, 2.0), (2.5, 3.0)])  # erken biten
        self.araliklar_esit(v._duraklara_yerlestir([(1.0, 1.6), (2.9, 3.2)], d), [(1.0, 1.6), (2.9, 3.2)])   # 0,25 sn'den uzak
        self.assertEqual(v._duraklara_yerlestir([(1.0, 1.6)], ()), [(1.0, 1.6)])

    def test_sessizlikler_bolunmus_duragi_birlestirir(self):
        stderr = ('[silencedetect @ 0] silence_start: -0.01\n[silencedetect @ 0] silence_end: 0.2 | silence_duration: 0.21\n'
                  'silence_start: 12.09\nsilence_end: 12.98 | silence_duration: 0.89\n'
                  'silence_start: 12.99\nsilence_end: 13.53 | silence_duration: 0.54\n'
                  'silence_start: 20.0\nsilence_end: 20.3 | silence_duration: 0.3\n')
        cagrilar = []

        def kos(komut, **kw):
            cagrilar.append(komut)
            return subprocess.CompletedProcess(komut, 0, '', stderr)

        with patch.object(v, '_node', return_value='node'), patch.object(v, '_kos', kos):
            self.assertEqual(v.sessizlikler(pathlib.Path('ses.mp3')), [(0.0, 0.2), (12.09, 13.53), (20.0, 20.3)])
        self.assertIn(f'silencedetect=noise={v.DURAK_DB}dB:d={v.DURAK_SN}', cagrilar[0])

    def test_tanima_sonlarini_kirp(self):
        kel = [{'k': 'a', 'b': 1.0, 's': 2.15}, {'k': 'b', 'b': 2.5, 's': 3.0},
               {'k': 'c', 'b': 3.05, 's': 5.0},   # birleşik tanıma kelimesi: içindeki durakta kesilmez
               {'k': 'd', 'b': 5.1, 's': 6.3}, {'k': 'e', 'b': 6.32, 's': 7.0}]  # durak kelime ortasında
        yeni = v.tanima_sonlarini_kirp(kel, [(2.0, 2.5), (3.5, 3.8), (6.2, 6.6)])
        self.assertEqual([(w['b'], w['s']) for w in yeni], [(1.0, 2.0), (2.5, 3.0), (3.05, 5.0), (5.1, 6.3), (6.32, 7.0)])
        self.assertEqual(kel[0]['s'], 2.15, 'girdi değişmez')
        self.assertEqual(v.tanima_sonlarini_kirp([{'k': 'a', 'b': 1.98, 's': 2.1}], [(2.0, 2.5)])[0]['s'], 2.03)

    def test_sesle_hizala_durak_oncesinden_gelen_kelimeyi_tasimaz(self):
        # Durağı çok önceden başlayıp içine alan birleşik tanıma kelimesi durak sonrasına çekilmez.
        self.assertEqual(v.sesle_hizala([{'k': 'epic', 'b': 1.0, 's': 3.0}], [(2.0, 2.3)])[0]['b'], 1.0)
        self.assertEqual(v.sesle_hizala([{'k': 'epic', 'b': 1.95, 's': 3.0}], [(2.0, 2.3)])[0]['b'], 2.3)

    def test_zamanla_duraklari_kullanir(self):
        hazir = v.senaryo_hazirla(senaryo(), haber(), 'tr')
        sinirlar = sahte_sinirlar(hazir['tts'])
        n = len(hazir['sahneler'][0]['kelimeler'])
        son, ilk = sinirlar[n - 1]['s'], sinirlar[n]['b']
        duraklar = [(son + 0.1, ilk - 0.1)]
        duz = v.zamanla(hazir, sinirlar, sinirlar[-1]['s'] + 0.5)['kelimeler']
        z = v.zamanla(hazir, sinirlar, sinirlar[-1]['s'] + 0.5, duraklar)['kelimeler']
        self.assertEqual((duz[n - 1]['s'], duz[n]['b']), (round(son, 3), round(ilk, 3)), 'durak verilmezse değişmez')
        self.assertEqual((z[n - 1]['s'], z[n]['b']), (round(son + 0.1, 3), round(ilk - 0.1, 3)))
        self.assertEqual([(w['b'], w['s']) for w in z[:n - 1]], [(w['b'], w['s']) for w in duz[:n - 1]])


def baslik_sahnesi(son_soz=4.632, bit=5.733):
    """R6 haberinin başlık sahnesi zamanları (edge sesi): son söz `son_soz`ta biter, sahne `bit`te kayar."""
    kel = [('Rainbow', 0.296, 0.733), ('Six', 0.733, 0.92), ("Siege'in", 0.92, 1.357), ('yeni', 1.357, 1.62),
           ('sezonu', 1.62, 2.02), ('Operation', 2.02, 2.65), ('Vital', 2.65, 3.0), ('Signal,', 3.0, 3.42),
           ('1', 3.595, 3.664), ("Aralık'ta", 3.664, 4.22), ('geliyor.', 4.22, 4.632)]
    olcek = son_soz / 4.632
    return {'sablon': 'baslik', 'bas': 0.0, 'bit': bit,
            'veri': {'baslik': "Operation Vital Signal 1 Aralık'ta geliyor", 'tuslar': ['R', 'S', 'S'],
                     'vurgu': [{'metin': "1 Aralık'ta", 'goster': round(3.595 * olcek, 3)}]},
            'altyazi': [{'k': k, 'b': round(b * olcek, 3), 's': round(s * olcek, 3)} for k, b, s in kel]}


class KapakTests(unittest.TestCase):
    # Şablonlardaki giriş süreleri (video/src): kapak bunların hepsinden sonra, pencere kaymadan önce alınmalı.
    SABIT_GIRIS = max(0.3,                     # ilk pencere belirir (kamera.ts sahneKaymasi)
                      0.4,                     # marka şeridi (UstSerit)
                      0.3,                     # alt bilgi kartı (AltKart)
                      0.15 + 0.08 * 5 + 0.3,   # en çok 6 çip, yaylı belirme ~0.3 sn'de oturur (Baslik)
                      0.1 + 0.06 * 3 + 0.3,    # tuşların belirmesi
                      0.2 + 0.3)               # kehribar şerit

    def kontrol(self, sahne, fps=30):
        kare = v.kapak_karesi(sahne, fps)
        an = kare / fps
        self.assertIsInstance(kare, int)
        self.assertGreater(kare, 0, 'ilk kare boş zemindir')
        self.assertLess(an, sahne['bit'] - 0.05, 'pencere kaymaya başlamadan önce')
        return an

    def test_kapak_karesi_baslik_girisinden_sonra(self):
        s = baslik_sahnesi()
        an = self.kontrol(s)
        self.assertGreaterEqual(an, self.SABIT_GIRIS)
        self.assertGreaterEqual(an, s['altyazi'][-1]['s'] + 0.25, 'son başlık kelimesi yerine oturmuş')
        vurgu = s['veri']['vurgu'][0]
        self.assertGreaterEqual(an, vurgu['goster'] + 0.07 + 0.16, 'vurgu kutusu dolmuş')
        self.assertGreaterEqual(an, s['bit'] - 0.6, 'kamera bütün başlığı gösteriyor (baslikKamera)')
        self.assertEqual(v.kapak_karesi(s, 30), v.kapak_karesi(copy.deepcopy(s), 30), 'kararlı')

    def test_kapak_karesi_kisa_ve_sona_dayanan_baslik(self):
        # Anlatım sahne sonuna dayanırsa kare yine pencere kaymadan öncedir (şablon kapakta başlığı tam çizer).
        dayanan = baslik_sahnesi(son_soz=5.6, bit=5.733)
        self.assertLessEqual(self.kontrol(dayanan), dayanan['bit'] - 0.1 + 1e-9)
        # Sabit girişlerden kısa sahne olmaz (sonraki sahne en az 0.8 sn sonra başlar) ama olursa da sahne içinde kalır.
        kisa = baslik_sahnesi(son_soz=0.6, bit=0.9)
        self.assertLessEqual(self.kontrol(kisa), 0.8 + 1e-9)

    def test_props_kapak_karesini_tasir(self):
        hazir = v.senaryo_hazirla(senaryo(), haber(), 'tr')
        sinirlar = sahte_sinirlar(hazir['tts'])
        z = v.zamanla(hazir, sinirlar, sinirlar[-1]['s'] + 0.5)
        props = v.props_kur(haber(), 'tr', hazir, z)
        s = z['sahneler'][0]
        an = props['kapak_kare'] / props['fps']
        self.assertGreaterEqual(an, self.SABIT_GIRIS)
        self.assertGreaterEqual(an, s['altyazi'][-1]['s'] + 0.25)
        self.assertGreaterEqual(an, s['bit'] - 0.6)
        self.assertLess(an, s['bit'])

    def test_kapak_ayri_still_kompozisyonundan_cizilir(self):
        # renderStill bileşene seçilen kompozisyonun props'unu verir: `kapak` alanı ancak ayrı kompozisyonla ulaşır.
        kok = (v.VIDEO / 'src' / 'Kok.tsx').read_text(encoding='utf-8')
        render = (v.VIDEO / 'render.mjs').read_text(encoding='utf-8')
        self.assertIn('<Still', kok)
        self.assertIn('id="HaberKapak"', kok)
        self.assertIn("id: 'HaberKapak'", render)
        self.assertNotIn('kapak: true', render)


class AnahtarManifestTests(unittest.TestCase):
    AYAR ={'saglayici': 'edge', 'konusmaci': 'tr-TR-AhmetNeural', 'hiz': '+0%', 'paket': 'edge-tts==7.3.1'}

    def test_anahtar_kararli_ve_degisikliğe_duyarli(self):
        h, s = haber(), senaryo()
        k = v.anahtar(h, 'tr', s, self.AYAR)
        self.assertRegex(k, r'^[0-9a-f]{12}$')
        ters = json.loads(json.dumps(dict(reversed(list(h.items())))))
        self.assertEqual(v.anahtar(ters, 'tr', copy.deepcopy(s), dict(reversed(list(self.AYAR.items())))), k)
        h2 = haber()
        h2['diller']['tr']['metin'] += ' Ek bilgi.'
        self.assertNotEqual(v.anahtar(h2, 'tr', s, self.AYAR), k)
        self.assertNotEqual(v.anahtar(h, 'tr', s, {**self.AYAR, 'konusmaci': 'tr-TR-EmelNeural'}), k)
        s2 = senaryo()
        s2['sahneler'][1]['anlatim'] += ' Ek.'
        self.assertNotEqual(v.anahtar(h, 'tr', s2, self.AYAR), k)
        with patch.object(v, 'SABLON_SURUMU', v.SABLON_SURUMU + 1):
            self.assertNotEqual(v.anahtar(h, 'tr', s, self.AYAR), k)

    def test_manifest_youtube_instagram_ve_bilinmeyen_alanlari_korur(self):
        with tempfile.TemporaryDirectory() as t:
            yol = pathlib.Path(t) / 'videolar.json'
            m = v.manifest_oku(yol)
            self.assertEqual(m, {'surum': 1, 'taban': v.TABAN, 'videolar': {}})
            m['videolar'] = {'x': {'tr': {'anahtar': 'eski', 'youtube': 'https://youtu.be/abc', 'instagram': 'ig',
                                          'site_alani': 1}}}
            v.manifest_guncelle(m, 'x', 'tr', {'anahtar': 'yeni', 'sure': 30.0})
            v.manifest_guncelle(m, 'y', 'tr', {'anahtar': 'ilk'})
            v.manifest_yaz(m, yol)
            okunan = v.manifest_oku(yol)
            self.assertEqual(okunan['videolar']['x']['tr'], {'anahtar': 'yeni', 'sure': 30.0, 'youtube': 'https://youtu.be/abc',
                                                              'instagram': 'ig', 'site_alani': 1})
            self.assertEqual(okunan['videolar']['y']['tr'], {'anahtar': 'ilk', 'youtube': '', 'instagram': ''})
            self.assertEqual(yol.read_text(encoding='utf-8'),
                             json.dumps(okunan, ensure_ascii=False, indent=1, sort_keys=True) + '\n')
            yol.write_text('[]', encoding='utf-8')
            with self.assertRaises(v.UretimHatasi):
                v.manifest_oku(yol)

    def test_onay_yalniz_ayni_anahtarda_kalir(self):
        m = {'videolar': {'x': {'tr': {'anahtar': 'a1', 'onay': True, 'youtube': 'yt'}}}}
        v.manifest_guncelle(m, 'x', 'tr', {'anahtar': 'a1', 'sure': 30.0})  # aynı içerik --zorla ile yeniden üretildi
        self.assertIs(m['videolar']['x']['tr']['onay'], True)
        v.manifest_guncelle(m, 'x', 'tr', {'anahtar': 'b2', 'sure': 31.0})  # yeni ses/senaryo: yeniden onay gerekir
        self.assertNotIn('onay', m['videolar']['x']['tr'])
        self.assertEqual(m['videolar']['x']['tr']['youtube'], 'yt')
        m['videolar']['x']['tr']['onay'] = False
        v.manifest_guncelle(m, 'x', 'tr', {'anahtar': 'c3'})
        self.assertNotIn('onay', m['videolar']['x']['tr'])

    def test_beklet_yeni_anahtarla_kalkar_ve_video_yok_sayilir(self):
        import video_site as vs
        kayit = {'anahtar': 'a1', 'sure': 40, 'mp4_1080': 'x-tr-a1-1080.mp4', 'mp4_720': 'x-tr-a1-720.mp4',
                 'mp4_540': 'x-tr-a1-540.mp4', 'kapak': 'x-tr-a1-kapak.jpg', 'vtt': 'x-tr-a1.vtt'}
        m = {'surum': 1, 'taban': 'https://medya.ctrl-agame.com/v/', 'onay_gerekli': False, 'videolar': {}}
        v.manifest_guncelle(m, 'x', 'tr', dict(kayit))
        self.assertIsNotNone(vs.bul(m, 'x', 'tr'))
        m['videolar']['x']['tr']['beklet'] = True
        self.assertIsNone(vs.bul(m, 'x', 'tr'))
        v.manifest_guncelle(m, 'x', 'tr', dict(kayit))  # aynı anahtar: hatalı video hâlâ bekler
        self.assertIsNone(vs.bul(m, 'x', 'tr'))
        v.manifest_guncelle(m, 'x', 'tr', dict(kayit, anahtar='a2'))
        self.assertNotIn('beklet', m['videolar']['x']['tr'])
        self.assertIsNotNone(vs.bul(m, 'x', 'tr'))

    def test_depodaki_manifest_sozlesmeye_uyar(self):
        if not v.MANIFEST.exists():
            self.skipTest('data/videolar.json yok')
        m = v.json_oku(v.MANIFEST)
        # 'onay_gerekli' isteğe bağlıdır: false ise videolar onay beklemeden yayımlanır (Cio'nun kararı, 2026-11-17)
        self.assertEqual(set(m) - {'onay_gerekli'}, {'surum', 'taban', 'videolar'})
        self.assertEqual((m['surum'], m['taban']), (1, 'https://medya.ctrl-agame.com/v/'))
        alanlar = {'anahtar', 'sure', 'mp4_1080', 'mp4_720', 'mp4_540', 'kapak', 'vtt', 'uretildi', 'youtube', 'instagram'}
        for kimlik, diller in m['videolar'].items():
            for dil, g in diller.items():
                with self.subTest(f'{kimlik}-{dil}'):
                    # 'onay' isteğe bağlıdır: Cio onaylayınca tools/video_site.py yazar.
                    # 'beklet' isteğe bağlıdır: hatalı video yeniden üretilene dek sitede ve paylaşımda yok sayılır.
                    self.assertEqual(set(g) - {'onay', 'beklet'}, alanlar)
                    k = g['anahtar']
                    self.assertEqual(g['mp4_1080'], f'{kimlik}-{dil}-{k}-1080.mp4')
                    self.assertEqual(g['vtt'], f'{kimlik}-{dil}-{k}.vtt')
                    self.assertRegex(
                        g['kapak'],
                        rf'^{re.escape(kimlik)}-{re.escape(dil)}-{re.escape(k)}-kapak(?:-[0-9a-f]{{6}})?\.jpg$',
                    )

    def test_video_ayari_varsayilanlari(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(v.video_ayari(pathlib.Path(t) / 'yok.json'),
                             {'ses': 'azure', 'konusmaci': {}, 'yukleme_hedefi': '', 'gunluk_en_fazla': 2, 'hype_esigi': 7,
                              'klon': None, 'gemini': None})

    def test_video_ayari_hype_esigi_dosyadan_okunur(self):
        with tempfile.TemporaryDirectory() as t:
            yol = pathlib.Path(t) / 'ayarlar.json'
            yol.write_text(json.dumps({'video': {'hype_esigi': 9}}), encoding='utf-8')
            self.assertEqual(v.video_ayari(yol)['hype_esigi'], 9)


class HypeTests(unittest.TestCase):
    def test_hype_yeterli(self):
        self.assertTrue(v.hype_yeterli({'otomasyon': {}}, 7))
        self.assertTrue(v.hype_yeterli({'otomasyon': {'hype': 7}}, 7))
        self.assertTrue(v.hype_yeterli({'otomasyon': {'hype': 9}}, 7))
        self.assertFalse(v.hype_yeterli({'otomasyon': {'hype': 6}}, 7))
        self.assertFalse(v.hype_yeterli({'otomasyon': {'hype': True}}, 1))
        self.assertFalse(v.hype_yeterli({'otomasyon': {'hype': '9'}}, 7))

    def test_bekleyenler_hype_esik_altini_atlar(self):
        bugun = date(2026, 11, 16)
        with tempfile.TemporaryDirectory() as t, Ortam(t, manifest={'surum': 1, 'taban': v.TABAN, 'videolar': {}}):
            icerik = pathlib.Path(t) / 'icerik.json'
            x = haber()
            x['otomasyon'] = {'hype': 3}
            icerik.write_text(json.dumps([x], ensure_ascii=False), encoding='utf-8')
            self.assertEqual(v.bekleyenler('tr', bugun=bugun, cikti=lambda m: None, motor='remotion'), [])
            x['otomasyon']['hype'] = 7
            icerik.write_text(json.dumps([x], ensure_ascii=False), encoding='utf-8')
            self.assertEqual(v.bekleyenler('tr', bugun=bugun, cikti=lambda m: None, motor='remotion'), [KIMLIK])

    def test_bekleyenler_reel_esigindeki_haberi_uretim_kuyruguna_alar(self):
        # 2026-12-05 (Cio): Reels eşiği 4, Shorts eşiği 6. hype 4-5 haberi Shorts'e girmese de Reels adayıdır:
        # render kuyruğu en düşük eşiğe (4) göre çalışır, sıra yine yüksek hype önce.
        bugun = date(2026, 11, 16)
        with tempfile.TemporaryDirectory() as t, Ortam(
                t, ayar={'ses': 'edge', 'hype_esigi': 6, 'hype_esigi_reel': 4, 'hype_esigi_short': 6},
                manifest={'surum': 1, 'taban': v.TABAN, 'videolar': {}}):
            icerik = pathlib.Path(t) / 'icerik.json'
            x = haber()
            x['otomasyon'] = {'hype': 5}
            icerik.write_text(json.dumps([x], ensure_ascii=False), encoding='utf-8')
            self.assertEqual(v.bekleyenler('tr', bugun=bugun, cikti=lambda m: None, motor='remotion'), [KIMLIK])
            x['otomasyon']['hype'] = 3
            icerik.write_text(json.dumps([x], ensure_ascii=False), encoding='utf-8')
            self.assertEqual(v.bekleyenler('tr', bugun=bugun, cikti=lambda m: None, motor='remotion'), [])

    def test_uretim_esigi_en_dusuk_esiki_alir(self):
        for video, beklenen in (({}, 7), ({'hype_esigi': 6}, 6),
                                ({'hype_esigi': 6, 'hype_esigi_reel': 4}, 4),
                                ({'hype_esigi': 6, 'hype_esigi_reel': 4, 'hype_esigi_short': 6}, 4),
                                ({'hype_esigi': 9, 'hype_esigi_reel': 4, 'hype_esigi_short': 8}, 4),
                                ({'hype_esigi': 6, 'hype_esigi_reel': '4'}, 6),
                                ({'hype_esigi': 6, 'hype_esigi_short': True}, 6)):
            with self.subTest(video=video):
                self.assertEqual(v.uretim_esigi({'video': video}), beklenen)


class Ortam:
    """uret/bekleyenler için geçici depo: içerik, senaryo, ayar ve manifest yolları test klasörüne yönlenir."""

    def __init__(self, t, ayar=None, manifest=None):
        self.t = pathlib.Path(t)
        (self.t / 'senaryo').mkdir()
        (self.t / 'icerik.json').write_text(json.dumps([haber()], ensure_ascii=False), encoding='utf-8')
        (self.t / 'senaryo' / f'{KIMLIK}-tr.json').write_text(json.dumps(senaryo(), ensure_ascii=False), encoding='utf-8')
        (self.t / 'ayarlar.json').write_text(json.dumps({'video': ayar or {'ses': 'edge'}}), encoding='utf-8')
        if manifest is not None:
            v.manifest_yaz(manifest, self.t / 'videolar.json')
        self.yamalar = [patch.object(v, ad, self.t / dosya) for ad, dosya in
                        (('ICERIK', 'icerik.json'), ('SENARYO', 'senaryo'), ('AYARLAR', 'ayarlar.json'),
                         ('MANIFEST', 'videolar.json'), ('GECICI', 'tmp'), ('CIKTI', 'cikti'))]

    def __enter__(self):
        for y in self.yamalar:
            y.start()
        return self

    def __exit__(self, *a):
        for y in reversed(self.yamalar):
            y.stop()


def kayit(k, gun='2026-11-15'):
    taban = f'{KIMLIK}-tr-{k}'
    return {'anahtar': k, 'sure': 40.0, 'mp4_1080': f'{taban}-1080.mp4', 'mp4_720': f'{taban}-720.mp4',
            'mp4_540': f'{taban}-540.mp4', 'kapak': f'{taban}-kapak.jpg', 'vtt': f'{taban}.vtt',
            'uretildi': f'{gun}T10:00:00+03:00', 'youtube': '', 'instagram': ''}


class Durdu(Exception):
    pass


def durdur(komut, **kw):
    raise Durdu(komut)


class BekleyenOyunTests(unittest.TestCase):
    simdi = datetime(2026, 11, 16, 12, tzinfo=timezone.utc)

    def sec(self, t, haberler, *, aralik=None, videolar=None, simdi=None, dil='tr'):
        manifest = {'surum': 1, 'taban': v.TABAN, 'videolar': videolar or {}}
        with Ortam(t, manifest=manifest):
            v.AYARLAR.write_text(json.dumps({'video': {'ses': 'edge', 'hype_esigi': 6}, **(aralik or {})}), encoding='utf-8')
            v.ICERIK.write_text(json.dumps(haberler), encoding='utf-8')
            for h in haberler:
                s = dict(senaryo(), id=h['id'], dil=dil)
                s['sahneler'][0]['veri']['tuslar'] = ['W']
                (v.SENARYO / f"{h['id']}-{dil}.json").write_text(json.dumps(s), encoding='utf-8')
            return v.bekleyenler(dil, cikti=lambda *_: None, motor='remotion', simdi=simdi or self.simdi)

    def test_gemini_baslangicindan_once_eklenen_haber_videoya_girmez(self):
        """Cio, 2026-12-25: yeni ses yalnız yayına alındıktan sonra eklenen haberlerle başlar."""
        def h(kimlik, eklenme, tarih='2026-11-16'):
            o = {'hype': 9} | ({'eklenme': eklenme} if eklenme else {})
            metin = haber()['diller']['tr']
            return dict(haber(), id=kimlik, oyun=kimlik, tarih=tarih, otomasyon=o, diller={'tr': metin, 'en': metin})
        liste = [h('once', '2026-11-16T13:59:59+03:00'), h('sonra', '2026-11-16T11:00:00+00:00'),
                 h('saatsiz-ayni-gun', None), h('saatsiz-onceki', None, '2026-11-15')]
        gemini = {'diller': ['tr'], 'konusmaci': 'tr-TR-Iapetus:gemini-3.8-flash-tts'}
        temel = {'ses': 'edge', 'hype_esigi': 6}
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(self.sec(t, liste, aralik={'video': {**temel, 'gemini': {
                **gemini, 'baslangic': '2026-11-16T14:00:00+03:00'}}}), ['sonra'])
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(len(self.sec(t, liste, aralik={'video': {**temel, 'gemini': gemini}})), 4)
        # Kesim sesin kendisine bağlı değildir: Gemini listesi boşken, Vlk'ya dönülmüşken, başka dilde de geçerlidir.
        klon = {'diller': ['tr'], 'surum': 'vlk-harman-1', 'kuyruk': 'a@b.example:/k', 'etkin': True}
        kesim = {**gemini, 'baslangic': '2026-11-16T14:00:00+03:00'}
        for ad, dil, video in (('boş liste', 'tr', {'gemini': {**kesim, 'diller': []}}),
                               ('vlk', 'tr', {'gemini': kesim, 'klon': klon}), ('en', 'en', {'gemini': kesim})):
            with self.subTest(ad), tempfile.TemporaryDirectory() as t, patch.object(v, 'senaryo_hazirla'):
                self.assertEqual(self.sec(t, liste, dil=dil, aralik={'video': {**temel, 'ses': 'azure', **video}}), ['sonra'])
        for bozuk in ('dün', '2026-11-16', '2026-11-16T14:00:00', 5):
            with self.subTest(bozuk=bozuk), tempfile.TemporaryDirectory() as t, self.assertRaises(v.UretimHatasi):
                self.sec(t, liste, aralik={'video': {**temel, 'gemini': {**gemini, 'baslangic': bozuk}}})

    def test_bekletilen_eski_sesli_video_baslangictan_once_olsa_da_yeniden_siraya_girer(self):
        """Cio, 2026-12-26: yayına çıkmamış Vlk videosu Iapetus ile yeniden yapılır."""
        x = dict(haber(), id='eski-haber', oyun='Warframe', tarih='2026-11-16',
                 otomasyon={'hype': 9, 'eklenme': '2026-11-16T10:00:00+03:00'})
        video = {'ses': 'azure', 'hype_esigi': 6, 'gemini': {
            'diller': ['tr'], 'konusmaci': 'tr-TR-Iapetus:gemini-3.8-flash-tts', 'baslangic': '2026-11-16T14:00:00+03:00'}}
        s = dict(senaryo(), id=x['id'], dil='tr')
        s['sahneler'][0]['veri']['tuslar'] = ['W']
        yeni, *eskiler = v.hazir_anahtarlar(v.seslendirici('azure', '', 'tr', x['id'], gemini=video['gemini']), x, 'tr', s, None)
        for ad, k, beklet, beklenen in (('eski ses', eskiler[-1], True, [x['id']]), ('tanınmayan anahtar', 'baska', True, [x['id']]),
                                        ('yeni sesle yapılıp bekletilen', yeni, True, []), ('yayındaki eski ses', eskiler[-1], False, [])):
            with self.subTest(ad), tempfile.TemporaryDirectory() as t:
                rec = dict(kayit(k), uretildi=self.simdi.isoformat(), **({'beklet': True} if beklet else {}))
                self.assertEqual(self.sec(t, [x], aralik={'video': video, 'ayni_oyun_ara_saat': 72},
                                          videolar={x['id']: {'tr': rec}}), beklenen)
        # uret de eski sesli bekletilen videoyu hazır saymaz; ayrım hazır sayılan iki anahtar arasındadır.
        self.assertTrue(v.yeniden_yapilacak({'anahtar': eskiler[-1], 'beklet': True}, yeni))
        self.assertFalse(v.yeniden_yapilacak({'anahtar': yeni, 'beklet': True}, yeni))
        self.assertFalse(v.yeniden_yapilacak({'anahtar': eskiler[-1]}, yeni))
        self.assertFalse(v.yeniden_yapilacak(None, yeni))

    def test_gta_oncelikli_ayni_oyunun_en_yuksek_hype_haberi_rendera_girer(self):
        x = dict(haber(), id='warframe-ilk', oyun='Warframe', tarih='2026-11-14', otomasyon={'hype': 9})
        y = dict(haber(), id='warframe-yeni', oyun=' warframe ', tarih='2026-11-16', otomasyon={'hype': 7})
        z = dict(haber(), id='warframe-son', oyun='WARFRAME', tarih='2026-11-16', otomasyon={'hype': 8})
        gta = dict(haber(), id='rockstar-yama', oyun='Grand Theft Auto VI', otomasyon={'hype': 6})
        diger = dict(haber(), id='baska-oyun', oyun='Başka Oyun', otomasyon={'hype': 8})
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(self.sec(t, [x, y, z, gta, diger], aralik={'ayni_oyun_ara_saat': 72}),
                             [gta['id'], x['id'], diger['id']])

    def test_manifest_ayni_dil_icin_ve_oyunun_kendi_saat_araliginda_sayilir(self):
        x = dict(haber(), id='warframe-ilk', oyun='Warframe')
        y = dict(x, id='warframe-yeni')
        gta = dict(haber(), id='rockstar-ilk', oyun='GTA VI')
        yeni_gta = dict(gta, id='rockstar-yeni', oyun='GTA 6')
        aralik = {'ayni_oyun_ara_saat': 72, 'ayni_oyun_ara_saat_ana_konu': 20}
        onceki = dict(kayit('eski'), uretildi=(self.simdi - timedelta(hours=20)).isoformat())
        for etiket, dil, rec, beklenen in (
            ('aynı dil', 'tr', onceki, [yeni_gta['id']]),
            ('başka dil', 'en', onceki, [yeni_gta['id'], y['id']]),
            ('bozuk tarih', 'tr', dict(onceki, uretildi='geçersiz'), [yeni_gta['id'], y['id']]),
        ):
            with self.subTest(etiket=etiket), tempfile.TemporaryDirectory() as t:
                # Eski videonun senaryosu/anahtarı uygun olmasa da oyun aralığına girer.
                eski = dict(x, tarih='2026-11-01')
                eski_gta = dict(gta, tarih='2026-11-01')
                self.assertEqual(self.sec(t, [eski, y, eski_gta, yeni_gta], aralik=aralik,
                                          videolar={x['id']: {dil: rec}, gta['id']: {'tr': onceki}}), beklenen)

    def test_ayar_kapaliyken_veya_oyun_yokken_iki_haber_de_rendera_girer(self):
        for aralik, oyun in (({}, 'Warframe'), ({'ayni_oyun_ara_saat': 0}, 'Warframe'), ({'ayni_oyun_ara_saat': 72}, '')):
            with self.subTest(aralik=aralik, oyun=oyun), tempfile.TemporaryDirectory() as t:
                x = dict(haber(), id='ilk', oyun=oyun)
                y = dict(x, id='son')
                self.assertEqual(self.sec(t, [x, y], aralik=aralik), [y['id'], x['id']])


class UretTests(unittest.TestCase):
    def setUp(self):
        # Bu sınıf eski (Remotion) yolun anahtarını sınar; Hyperframes anahtarı tests/test_video_hf.py'de.
        self.k = v.anahtar(haber(), 'tr', senaryo(), v.seslendirici('edge', '', 'tr', KIMLIK).ayar())

    def test_hazir_video_yeniden_uretilmez(self):
        with tempfile.TemporaryDirectory() as t, Ortam(t, manifest={'surum': 1, 'taban': v.TABAN,
                                                                     'videolar': {KIMLIK: {'tr': kayit(self.k)}}}), \
                patch.object(v, '_calistir', durdur):
            mesaj = []
            sonuc = v.uret(KIMLIK, 'tr', yukle=True, cikti=mesaj.append, motor='remotion')
        self.assertEqual(sonuc['anahtar'], self.k)
        self.assertIn(f'atlandı: {KIMLIK} tr zaten hazır (anahtar {self.k})', mesaj)
        self.assertIn('yükleme atlandı: sosyal/ayarlar.json içinde video.yukleme_hedefi boş', mesaj)

    def test_degisen_anahtar_yeniden_uretir(self):
        with tempfile.TemporaryDirectory() as t, Ortam(t, manifest={'surum': 1, 'taban': v.TABAN,
                                                                     'videolar': {KIMLIK: {'tr': kayit('eskieskieski')}}}), \
                patch.object(v, '_calistir', durdur), patch.object(v.shutil, 'which', return_value='uv'):
            with self.assertRaises(Durdu) as c:
                v.uret(KIMLIK, 'tr', cikti=lambda m: None, motor='remotion')
            komut = c.exception.args[0]
            girdi = json.loads((pathlib.Path(t) / 'tmp' / 'ses').glob('*/tts-girdi.json').__next__().read_text('utf-8'))
        self.assertIn('edge-tts==7.3.1', komut)
        self.assertIn("Control A Game'de.", girdi['metin'])
        self.assertNotIn('nokta', girdi['metin'])

    def test_bekleyenler_ve_gunluk_sinir(self):
        bugun = date(2026, 11, 16)
        with tempfile.TemporaryDirectory() as t, Ortam(t, manifest={'surum': 1, 'taban': v.TABAN, 'videolar': {}}):
            self.assertEqual(v.bekleyenler('tr', bugun=bugun, cikti=lambda m: None, motor='remotion'), [KIMLIK])
            self.assertEqual(v.bekleyenler('tr', bugun=date(2026, 11, 25), cikti=lambda m: None, motor='remotion'), [])
        dolu = {'surum': 1, 'taban': v.TABAN, 'videolar': {'baska-haber': {'tr': kayit('aaaaaaaaaaaa', '2026-11-16')}}}
        with tempfile.TemporaryDirectory() as t, Ortam(t, ayar={'ses': 'edge', 'gunluk_en_fazla': 1}, manifest=dolu):
            self.assertEqual(v.bekleyenler('tr', gunluk=True, bugun=bugun, cikti=lambda m: None, motor='remotion'), [])
            self.assertEqual(v.bekleyenler('tr', gunluk=False, bugun=bugun, cikti=lambda m: None, motor='remotion'), [KIMLIK])
        hazir = {'surum': 1, 'taban': v.TABAN, 'videolar': {KIMLIK: {'tr': kayit(self.k)}}}
        with tempfile.TemporaryDirectory() as t, Ortam(t, manifest=hazir):
            self.assertEqual(v.bekleyenler('tr', bugun=bugun, cikti=lambda m: None, motor='remotion'), [])

    def test_kota_dil_basina_sayilir(self):
        # Türkçede kota dolu; İngilizce kendi kotasını bağımsız kullanır.
        bugun = date(2026, 11, 16)
        dolu = {'surum': 1, 'taban': v.TABAN, 'videolar': {'a': {'tr': kayit('a' * 12, '2026-11-16')},
                                                          'b': {'tr': kayit('b' * 12, '2026-11-16')}}}
        with tempfile.TemporaryDirectory() as t, Ortam(t, ayar={'ses': 'edge', 'gunluk_en_fazla': 2}, manifest=dolu):
            self.assertEqual(v.bugun_uretilen_dil(v.manifest_oku(), 'tr', bugun), 2)
            self.assertEqual(v.bugun_uretilen_dil(v.manifest_oku(), 'en', bugun), 0)
            self.assertEqual(v.bekleyenler('tr', gunluk=True, bugun=bugun, cikti=lambda m: None, motor='remotion'), [])
            self.assertEqual(v.bekleyenler('tr', gunluk=False, bugun=bugun, cikti=lambda m: None, motor='remotion'), [KIMLIK])

    def test_dogrula_cikis_kodu(self):
        with tempfile.TemporaryDirectory() as t, Ortam(t):
            mesaj = []
            self.assertEqual(v.dogrula(KIMLIK, 'tr', cikti=mesaj.append), 0)
            self.assertTrue(mesaj[-1].startswith(f'geçerli: {KIMLIK}-tr (6 sahne'))
            mesaj = []
            self.assertEqual(v.dogrula('olmayan-haber', 'tr', cikti=mesaj.append), 1)
            self.assertTrue(mesaj[0].startswith('hata: senaryo yok'))


class YuklemeTests(unittest.TestCase):
    def test_bos_hedef_atlanir(self):
        mesaj = []
        self.assertFalse(v.yukle_dosyalar([pathlib.Path('yok.mp4')], '', mesaj.append))
        self.assertEqual(mesaj, ['yükleme atlandı: sosyal/ayarlar.json içinde video.yukleme_hedefi boş'])

    def test_gecersiz_hedef_reddedilir(self):
        for hedef in ('-oProxyCommand=calc:/x', 'kullanici@sunucu:/yol; rm -rf /', 'sunucu', 'a b:/c', '$(id):/v'):
            with self.subTest(hedef), self.assertRaises(v.UretimHatasi):
                v.yukle_dosyalar([], hedef, lambda m: None)

    def test_scp_liste_argumaniyla_cagrilir(self):
        with tempfile.TemporaryDirectory() as t:
            dosyalar = [pathlib.Path(t) / 'a-1080.mp4', pathlib.Path(t) / 'a.vtt']
            for d in dosyalar:
                d.write_bytes(b'x')
            kosucu = Kosucu()
            with patch.object(v, '_calistir', kosucu), patch.object(v.shutil, 'which', return_value='scp'):
                self.assertTrue(v.yukle_dosyalar(dosyalar, 'medya@sunucu.example:/srv/v/', lambda m: None))
                with self.assertRaises(v.UretimHatasi):
                    v.yukle_dosyalar(dosyalar + [pathlib.Path(t) / 'eksik.jpg'], 'medya@sunucu.example:/srv/v/',
                                     lambda m: None)
        komut, kw = kosucu.cagrilar[0]
        self.assertEqual(komut, ['scp', '-q', '-B', '--', *map(str, dosyalar), 'medya@sunucu.example:/srv/v/'])
        self.assertNotIn('shell', kw)
        self.assertEqual(len(kosucu.cagrilar), 1)


class SeslendirmeTests(unittest.TestCase):
    def test_konusmaci_secimi(self):
        self.assertEqual(v.seslendirici('edge', 'tr-TR-AhmetNeural', 'en').konusmaci, 'en-US-AndrewNeural')
        self.assertEqual(v.seslendirici('azure', 'tr-TR-EmelNeural', 'tr').konusmaci, 'tr-TR-EmelNeural')
        self.assertEqual(v.seslendirici('edge', '', 'tr').konusmaci, 'tr-TR-AhmetNeural')
        self.assertEqual(v.seslendirici('edge', '', 'tr').ayar()['paket'], 'edge-tts==7.3.1')
        with self.assertRaises(v.UretimHatasi):
            v.seslendirici('google', '', 'tr')
        with self.assertRaises(v.UretimHatasi):
            v.seslendirici('edge', 'tr-TR-Ahmet;calc', 'tr')
        self.assertEqual(v.seslendirici('azure', 'tr-TR-Aydin:MAI-Voice-2.1', 'tr').konusmaci, 'tr-TR-Aydin:MAI-Voice-2.1')
        for kotu in ('tr-TR-Aydin:MAI;calc', 'tr-TR-Aydin:', 'tr-TR-Aydin:MAI-Voice-2.', "tr-TR-Aydin:MAI'><x",
                     'tr-TR-Aydin:MAI Voice', 'tr-TR-Aydin', 'tr-TR-Aydin:-MAI'):
            with self.subTest(kotu), self.assertRaises(v.UretimHatasi):
                v.seslendirici('azure', kotu, 'tr')

    def test_depodaki_ses_ayari_gecerli_ve_aynen_kullanilir(self):
        if not v.AYARLAR.exists():
            self.skipTest('sosyal/ayarlar.json yok')
        ayar = v.video_ayari()
        self.assertEqual(set(ayar['konusmaci']), {'tr', 'en', 'es', 'fr', 'de', 'nl', 'zh'},
                         'her dilin kendi 3 sesli listesi var')
        for dil, liste in ayar['konusmaci'].items():
            self.assertEqual(len(liste), 3, f'{dil}: üç ses')
            self.assertEqual(len(set(liste)), 3, f'{dil}: sesler birbirinden farklı')
            for hid in ('a', 'b', 'c', 'd', 'e', 'f'):
                self.assertIn(v.seslendirici(ayar['ses'], ayar['konusmaci'], dil, hid).konusmaci, liste,
                              f'{dil}: ayardaki ses varsayılana düşmeden kullanılır')
        self.assertEqual(ayar['konusmaci']['tr'][0], 'tr-TR-Aydin:MAI-Voice-2.1', 'Türkçe mevcut ses değişmedi')

    def test_konusmaci_dil_basina_secilir(self):
        harita = {'tr': 'tr-TR-Aydin:MAI-Voice-2.1', 'en': 'en-US-GuyNeural', 'es': 'es-ES-AlvaroNeural'}
        for dil, ad in harita.items():
            self.assertEqual(v.seslendirici('azure', harita, dil).konusmaci, ad)
        self.assertEqual(v.seslendirici('azure', harita, 'fr').konusmaci, v.VARSAYILAN_KONUSMACI['fr'],
                         'haritada olmayan dil varsayılana düşer')
        with tempfile.TemporaryDirectory() as t:
            yol = pathlib.Path(t) / 'a.json'
            yol.write_text(json.dumps({'video': {'konusmaci': 'tr-TR-Aydin:MAI-Voice-2.1'}}), encoding='utf-8')
            self.assertEqual(v.video_ayari(yol)['konusmaci'], {'tr': ['tr-TR-Aydin:MAI-Voice-2.1']},
                             'eski tek değerli biçim kendi dilinin sesi olarak okunur')

    def test_azure_sinirsiz_ses_zamanlari_tanimadan_alir(self):
        # MAI sesi kelime sınırı göndermez: mp3 WAV'a açılır, aynı yardımcı `tani` kipinde çalışır, durak önündeki
        # tanıma bitişleri kırpılır. Metin ve anahtar hiçbir komuta girmez; tanımaya metin de gitmez.
        metin = 'Merhaba $(calc) dünya'
        ffmpeg_cagrilari = []

        def yap(komut):
            if komut[9] == 'azure':
                pathlib.Path(komut[-2]).write_bytes(b'ID3')
                pathlib.Path(komut[-1]).write_text(json.dumps({'olaylar': []}), encoding='utf-8')
            else:
                pathlib.Path(komut[-1]).write_text(json.dumps({'olaylar': [
                    {'metin': 'dünya', 'bas': 12_000_000, 'sure': 4_000_000},
                    {'metin': 'merhaba', 'bas': 1_000_000, 'sure': 8_500_000}]}), encoding='utf-8')

        def sahte_ffmpeg(*arg):
            ffmpeg_cagrilari.append(arg)
            pathlib.Path(arg[-1]).write_bytes(b'RIFF')

        kosucu = Kosucu(yap)
        with patch.dict(os.environ, {'AZURE_SPEECH_KEY': 'sahte-anahtar-123', 'AZURE_SPEECH_REGION': 'northeurope'}), \
                tempfile.TemporaryDirectory() as t, patch.object(v, '_calistir', kosucu), \
                patch.object(v.shutil, 'which', return_value='uv'), patch.object(v, 'ffmpeg', sahte_ffmpeg), \
                patch.object(v, 'sessizlikler', return_value=[(0.8, 1.2)]):
            klasor = pathlib.Path(t) / 'ses'
            ses, kel = v.seslendirici('azure', 'tr-TR-Aydin:MAI-Voice-2.1', 'tr').seslendir(metin, klasor)
            tts_girdi = json.loads((klasor / 'tts-girdi.json').read_text(encoding='utf-8'))
            tani_girdi = json.loads((klasor / 'tani-girdi.json').read_text(encoding='utf-8'))
        self.assertEqual([k[9] for k, _ in kosucu.cagrilar], ['azure', 'tani'])
        komut, kw = kosucu.cagrilar[1]
        self.assertEqual(komut[:9], ['uv', 'run', '--quiet', '--no-project', '--with',
                                     'azure-cognitiveservices-speech==1.53.1', 'python', '-I', str(v.YARDIMCI)])
        self.assertEqual(komut[10:], [str(klasor / 'tani-girdi.json'), str(klasor / 'tani.wav'),
                                      str(klasor / 'tani-olaylar.json')])
        self.assertNotIn('shell', kw)
        for k, _ in kosucu.cagrilar:
            self.assertFalse(any('calc' in a or 'sahte-anahtar' in a for a in k))
        self.assertEqual(ffmpeg_cagrilari, [('-i', str(ses), '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le',
                                             str(klasor / 'tani.wav'))])
        self.assertEqual(tts_girdi['konusmaci'], 'tr-TR-Aydin:MAI-Voice-2.1')
        self.assertEqual(tani_girdi, {'dil': 'tr-TR'})
        self.assertEqual(kel, [{'k': 'merhaba', 'b': 0.1, 's': 0.8}, {'k': 'dünya', 'b': 1.2, 's': 1.6}])

    def test_azure_tanima_basarisizsa_hata_verir(self):
        def kosucu(komut, **kw):
            if komut[9] == 'azure':
                pathlib.Path(komut[-2]).write_bytes(b'ID3')
                pathlib.Path(komut[-1]).write_text(json.dumps({'olaylar': []}), encoding='utf-8')
                return subprocess.CompletedProcess(komut, 0, '', '')
            return subprocess.CompletedProcess(komut, 1, '', 'Azure konuşma tanıma başarısız: kota')

        with patch.dict(os.environ, {'AZURE_SPEECH_KEY': 'x', 'AZURE_SPEECH_REGION': 'northeurope'}), \
                tempfile.TemporaryDirectory() as t, patch.object(v, '_calistir', kosucu), \
                patch.object(v.shutil, 'which', return_value='uv'), \
                patch.object(v, 'ffmpeg', lambda *a: pathlib.Path(a[-1]).write_bytes(b'RIFF')), \
                self.assertRaises(v.UretimHatasi) as c:
            v.seslendirici('azure', 'tr-TR-Aydin:MAI-Voice-2.1', 'tr').seslendir('Merhaba', pathlib.Path(t))
        self.assertIn('azure konuşma tanıma başarısız', str(c.exception))
        self.assertIn('kota', str(c.exception))

    def test_azure_ortam_degiskeni_yoksa_durur(self):
        with patch.dict(os.environ):
            os.environ.pop('AZURE_SPEECH_KEY', None)
            os.environ.pop('AZURE_SPEECH_REGION', None)
            with tempfile.TemporaryDirectory() as t, patch.object(v, '_calistir', durdur), \
                    self.assertRaises(v.UretimHatasi) as c:
                v.seslendirici('azure', '', 'tr').seslendir('Merhaba', pathlib.Path(t))
        self.assertIn('AZURE_SPEECH_KEY', str(c.exception))

    def test_azure_sahte_kosucuyla_metin_dosyadan_gider(self):
        metin = 'Merhaba $(calc) `id` ; dünya'
        kosucu = Kosucu(ses_yaz)
        with patch.dict(os.environ, {'AZURE_SPEECH_KEY': 'sahte-anahtar-123', 'AZURE_SPEECH_REGION': 'westeurope'}), \
                tempfile.TemporaryDirectory() as t, patch.object(v, '_calistir', kosucu), \
                patch.object(v.shutil, 'which', return_value='uv'):
            ses, kel = v.seslendirici('azure', '', 'tr').seslendir(metin, pathlib.Path(t) / 'ses')
            girdi = (pathlib.Path(t) / 'ses' / 'tts-girdi.json').read_text(encoding='utf-8')
            self.assertTrue(ses.exists())
        komut, kw = kosucu.cagrilar[0]
        self.assertEqual(komut[:9], ['uv', 'run', '--quiet', '--no-project', '--with',
                                     'azure-cognitiveservices-speech==1.53.1', 'python', '-I', str(v.YARDIMCI)])
        self.assertEqual(komut[9], 'azure')
        self.assertNotIn('shell', kw)
        self.assertFalse(any(metin in a or 'sahte-anahtar' in a for a in komut))
        self.assertEqual(json.loads(girdi), {'metin': metin, 'konusmaci': 'tr-TR-AhmetNeural', 'hiz': '+0%', 'dil': 'tr-TR'})
        self.assertNotIn('sahte-anahtar', girdi)
        self.assertEqual(kel, [{'k': 'Merhaba', 'b': 0.1, 's': 0.5}, {'k': 'dünya', 'b': 0.5, 's': 0.8}])

    def test_basarisiz_seslendirme_hata_verir(self):
        with tempfile.TemporaryDirectory() as t, patch.object(v, '_calistir', Kosucu(kod=1)), \
                patch.object(v.shutil, 'which', return_value='uv'), self.assertRaises(v.UretimHatasi) as c:
            v.seslendirici('edge', '', 'tr').seslendir('Merhaba', pathlib.Path(t))
        self.assertIn('edge seslendirme başarısız', str(c.exception))

    def test_azure_mai_1007_hatasinda_neural_sese_duser(self):
        denenen = []

        def kosucu(komut, **kw):
            girdi = json.loads(pathlib.Path(komut[-3]).read_text(encoding='utf-8'))
            denenen.append(girdi['konusmaci'])
            if ':MAI-' in girdi['konusmaci']:
                return subprocess.CompletedProcess(
                    komut, 1, '',
                    'Azure seslendirme başarısız: Error code: 1007. Detail="Bad MAI Request: {"error":{"code":"invalid_request"')
            pathlib.Path(komut[-2]).write_bytes(b'ID3')
            pathlib.Path(komut[-1]).write_text(json.dumps({
                'olaylar': [{'metin': 'Hello', 'bas': 1_000_000, 'sure': 3_000_000}],
            }), encoding='utf-8')
            return subprocess.CompletedProcess(komut, 0, '', '')

        with patch.dict(os.environ, {'AZURE_SPEECH_KEY': 'x', 'AZURE_SPEECH_REGION': 'northeurope'}), \
                tempfile.TemporaryDirectory() as t, patch.object(v, '_calistir', kosucu), \
                patch.object(v.shutil, 'which', return_value='uv'):
            sesci = v.seslendirici('azure', 'en-US-Ethan:MAI-Voice-2.1', 'en')
            ses, kel = sesci.seslendir('Xbox Series X|S', pathlib.Path(t))
            self.assertTrue(ses.exists())
            self.assertEqual(denenen, ['en-US-Ethan:MAI-Voice-2.1', v.VARSAYILAN_KONUSMACI['en']])
            self.assertEqual(sesci.konusmaci, 'en-US-Ethan:MAI-Voice-2.1', 'manifest anahtarı değişmez')
            self.assertEqual(kel, [{'k': 'Hello', 'b': 0.1, 's': 0.4}])


def tanima_sonucu(*kelimeler, neden='tanindi'):
    """Tanıyıcının `recognized` olayı: Detailed biçimli JSON (100 ns birim)."""
    sozler = [{'Word': k, 'Offset': b, 'Duration': s} for k, b, s in kelimeler]
    return SimpleNamespace(result=SimpleNamespace(reason=neden, json=json.dumps({'NBest': [{'Words': sozler}]})))


class SahteSdk:
    """azure-cognitiveservices-speech arayüzünün yardımcıda kullanılan kısmı (seslendirme ve konuşma tanıma)."""

    SpeechSynthesisOutputFormat = SimpleNamespace(Audio24Khz96KBitRateMonoMp3='mp3-24k')
    ResultReason = SimpleNamespace(SynthesizingAudioCompleted='tamam', RecognizedSpeech='tanindi')
    OutputFormat = SimpleNamespace(Detailed='ayrintili')
    CancellationReason = SimpleNamespace(EndOfStream='akis_bitti', Error='hata')

    def __init__(self, sonuc='tamam', sinirlar=True, tanima=(), iptal='akis_bitti', biter=True):
        sdk = self
        self.kayit = {}
        self.audio = SimpleNamespace(AudioOutputConfig=lambda filename: SimpleNamespace(filename=filename),
                                     AudioConfig=lambda filename: SimpleNamespace(filename=filename))

        class SpeechConfig:
            def __init__(self, subscription, region):
                sdk.kayit['abonelik'] = (subscription, region)
                sdk.kayit['ayar'] = self

            def set_speech_synthesis_output_format(self, bicim):
                sdk.kayit['bicim'] = bicim

            def request_word_level_timestamps(self):
                sdk.kayit['kelime_zamani'] = True

        class SpeechSynthesizer:
            def __init__(self, speech_config, audio_config):
                sdk.kayit['dosya'] = audio_config.filename
                self._dinleyiciler = []
                self.synthesis_word_boundary = SimpleNamespace(connect=self._dinleyiciler.append)

            def speak_ssml_async(self, ssml):
                sdk.kayit['ssml'] = ssml
                olaylar = (SimpleNamespace(text='Merhaba', audio_offset=1_000_000, duration=timedelta(milliseconds=400),
                                           boundary_type='SpeechSynthesisBoundaryType.Word'),
                           SimpleNamespace(text=',', audio_offset=5_000_000, duration=timedelta(0),
                                           boundary_type='SpeechSynthesisBoundaryType.Punctuation'))
                for olay in olaylar if sinirlar else ():
                    for d in self._dinleyiciler:
                        d(olay)
                return SimpleNamespace(get=lambda: SimpleNamespace(
                    reason=sonuc, cancellation_details=SimpleNamespace(error_details='kota bitti')))

        class SpeechRecognizer:
            def __init__(self, speech_config, audio_config):
                sdk.kayit['wav'] = audio_config.filename
                self._d = {'recognized': [], 'canceled': [], 'session_stopped': []}
                for ad, liste in self._d.items():
                    setattr(self, ad, SimpleNamespace(connect=liste.append))

            def _ates(self, ad, olay):
                for d in self._d[ad]:
                    d(olay)

            def start_continuous_recognition(self):
                if not biter:
                    return
                for olay in tanima:
                    self._ates('recognized', olay)
                self._ates('canceled', SimpleNamespace(cancellation_details=SimpleNamespace(
                    reason=iptal, error_details='kota bitti' if iptal != 'akis_bitti' else '')))
                self._ates('session_stopped', SimpleNamespace())

            def stop_continuous_recognition(self):
                sdk.kayit['durdu'] = True

        self.SpeechConfig, self.SpeechSynthesizer, self.SpeechRecognizer = SpeechConfig, SpeechSynthesizer, SpeechRecognizer


class KlonSesTests(unittest.TestCase):
    """Türkçe videoların klon sesi: metin sunucudaki dosya kuyruğuna gider, mp3 gelir; gelmezse Azure sesi okur."""
    KLON = {'etkin': True, 'diller': ['tr'], 'surum': 'deneme-1', 'kuyruk': 'yukle@medya.example:/srv/kuyruk',
            'bekleme_sn': 60, 'en_az_eslesme': 0.7}
    KONUSMACI = 'tr-TR-Aydin:MAI-Voice-2.1'

    VLK = {**KLON, 'zaman': 'whisper', 'azure_yedek': False}

    def calistir(self, metin, durumlar, tanilan=('merhaba', 'dünya'), klon=None, anahtarsiz=False):
        """durumlar: her durum yoklamasına sırayla verilen yanıt (None = sonuç henüz yok)."""
        durumlar, kayit = list(durumlar), {'istek': [], 'kip': [], 'paket': [], 'uyku': 0}

        def kosucu(komut, **kw):
            kod = 0
            if komut[1] == '-q':  # scp
                kaynak, hedef = komut[-2], komut[-1]
                if '/istek/' in hedef:
                    kayit['istek'].append(json.loads(pathlib.Path(kaynak).read_text(encoding='utf-8')))
                elif kaynak.endswith('.json'):
                    d = durumlar.pop(0) if durumlar else None
                    if d is None:
                        kod = 1
                    else:
                        pathlib.Path(hedef).write_text(json.dumps(d), encoding='utf-8')
                else:
                    pathlib.Path(hedef).write_bytes(b'ID3klon')
            else:
                kayit['kip'].append(komut[9])
                kayit['paket'].append(komut[5])
                if komut[9] == 'azure':
                    pathlib.Path(komut[-2]).write_bytes(b'ID3azure')
                    olaylar = [{'metin': 'merhaba', 'bas': 1_000_000, 'sure': 4_000_000}]
                else:
                    olaylar = [{'metin': k, 'bas': (i + 1) * 5_000_000, 'sure': 4_000_000}
                               for i, k in enumerate(tanilan)]
                pathlib.Path(komut[-1]).write_text(json.dumps({'olaylar': olaylar}), encoding='utf-8')
            return subprocess.CompletedProcess(komut, kod, stdout='', stderr='')

        def uyu(_):
            kayit['uyku'] += 1

        ortam = {} if anahtarsiz else {'AZURE_SPEECH_KEY': 'sahte-anahtar-123', 'AZURE_SPEECH_REGION': 'northeurope'}
        with patch.dict(os.environ, ortam), tempfile.TemporaryDirectory() as t, patch.object(v, '_calistir', kosucu), \
                patch.object(v, 'GECICI', pathlib.Path(t) / 'tmp'), patch.object(v, '_uyu', uyu), \
                patch.object(v.shutil, 'which', return_value='arac'), \
                patch.object(v, 'ffmpeg', lambda *a: pathlib.Path(a[-1]).write_bytes(b'RIFF')), \
                patch.object(v, 'sessizlikler', return_value=[]), contextlib.redirect_stderr(io.StringIO()):
            if anahtarsiz:
                os.environ.pop('AZURE_SPEECH_KEY', None)
                os.environ.pop('AZURE_SPEECH_REGION', None)
            sesci = v.seslendirici('azure', self.KONUSMACI, 'tr', klon=klon or self.KLON)
            try:
                ses, kel = sesci.seslendir(metin, pathlib.Path(t) / 'ses')
            except v.KlonErtelendi as e:
                kayit.update(ertelendi=str(e), sesci=sesci,
                             kapali=(pathlib.Path(t) / 'tmp' / 'klon-kapali').exists())
                return kayit
            kayit.update(ses=ses.read_bytes(), kel=kel, sesci=sesci,
                         kapali=(pathlib.Path(t) / 'tmp' / 'klon-kapali').exists())
            if kayit['kapali']:  # aynı çalışmadaki sonraki video sunucuyu yeniden beklemez
                once = kayit['uyku']
                sesci.seslendir(metin, pathlib.Path(t) / 'ses2')
                kayit['ikinci_bekleme'] = kayit['uyku'] - once
        return kayit

    def test_klon_metni_okunusu_yazar(self):
        for girdi, beklenen in (
                ("SP'den 2 SP'ye çıktı.", "es pi'den iki es pi'ye çıktı."),
                ('GTA VI 2026’da geliyor.', "ci ti ey altı iki bin yirmi altı'da geliyo."),
                # Konuşma dili (Cio, 2026-12-07): ses kitap okur gibi değil, konuşur gibi okusun.
                ('Bir şey değil, burada bakacağız.', 'Bi şey diil, burda bakıcaz.'),
                ('Oyuncular 1 dakika bekliyorlar; geliyorum, yorum yazıyoruz.',
                 'Oyuncular bi dakka bekliyolar; geliyorum, yorum yazıyoruz.'),
                ('Başlayacağız, göreceğim, yiyeceğim; bir oyun, nerede?', 'Başlıycaz, görücem, yiycem; bi oyun, nerde?'),
                ('Yama 3.4 geldi, puan 8,5.', 'Yama üç nokta dört geldi, puan sekiz virgül beş.'),
                ('Fiyat 1.000 TL, %15 indirim.', 'Fiyat bin lira, yüzde on beş indirim.'),
                ('CTRL+A GAME sunar.\nPS5 ve PC için.', 'Kontrol Ey Geym sunar.\npi es beş ve pi si için.'),
                ('RESMEN duyuruldu, YENİ oyun.', 'RESMEN duyuruldu, YENİ oyun.')):
            with self.subTest(girdi):
                self.assertEqual(v.klon_metni(girdi, 'tr'), beklenen)

    def test_klon_metni_baska_dilde_turkce_okunus_eklemez(self):
        self.assertEqual(v.klon_metni('GTA VI arrives in 2026 on PS5 , says CTRL+A GAME', 'en'),
                         'GTA VI arrives in twenty twenty-six on PS five, says CTRL+A GAME')
        self.assertEqual(v.klon_metni('Version 3.4 is out', 'en'), 'Version three point four is out')
        self.assertNotIn('ci ti ey', v.klon_metni('GTA VI llega', 'es'))

    def test_klon_metni_yabanci_adi_turkce_okunusla_yazar(self):
        # Cio (2026-12-24): Vlk "Fortnite"ı Türkçe harf harf okuyordu. Sözlükteki ad okunduğu gibi yazılır, ek korunur.
        for girdi, beklenen in (
                ("Fortnite iş birliği iptal.", "Fortnayt iş birliği iptal."),
                ("Fortnite'ta yeni sezon, FORTNITE'ın haritası.", "Fortnayt'ta yeni sezon, Fortnayt'ın haritası."),
                ("Xbox ve PlayStation'da, Steam’de.", "Eksboks ve Pleysteyşın'da, Stim'de."),
                # Uzun anahtar önce: "Call of Duty" tek tek kelimelere bölünmeden eşleşir.
                ("Call of Duty: Black Ops 7 çıktı.", "Kol ov Düti: Blek Ops yedi çıktı."),
                ("Tamamı sitemizde, Control A Game'de.", "Tamamı sitemizde, Kontrol Ey Geym'de.")):
            with self.subTest(girdi):
                self.assertEqual(v.klon_metni(girdi, 'tr'), beklenen)

    def test_klon_metni_okunusu_kelime_icinde_degistirmez(self):
        # "TL" → "lira" kelimenin içinde de eşleşiyor, "Battlefield" → "Batliraefield" oluyordu (129 senaryonun 36'sı).
        for girdi in ('Battlefield', 'Castle', 'Atlas', 'Little', 'Nightlife'):
            with self.subTest(girdi):
                self.assertNotIn('lira', v.klon_metni(f'{girdi} bugün çıktı.', 'tr'))
        self.assertEqual(v.klon_metni('Fiyat 950TL, eski fiyat 1.000 TL.', 'tr'),
                         'Fiyat dokuz yüz elli lira, eski fiyat bin lira.')
        # Sözlükteki "Game" başka bir kelimenin parçasını değiştirmez.
        self.assertIn('Gameloft', v.klon_metni('Gameloft duyurdu.', 'tr'))

    def test_klon_okunus_sozlugu_dosyadan_okunur_bozuksa_yerlesik_kalir(self):
        with tempfile.TemporaryDirectory() as t:
            yol = pathlib.Path(t) / 'klon-okunus.json'
            yol.write_text(json.dumps({'okunus': {'Ornek Oyun': 'Örnek Oyın', 'Bos': '', 'Sayi': 3}}), encoding='utf-8')
            sozluk = v.klon_okunus_oku(yol)
            self.assertEqual(sozluk['Ornek Oyun'], 'Örnek Oyın')
            self.assertNotIn('Bos', sozluk)
            self.assertNotIn('Sayi', sozluk)
            self.assertEqual(sozluk['TL'], 'lira')
            yol.write_text('{bozuk', encoding='utf-8')
            self.assertEqual(v.klon_okunus_oku(yol), v.KLON_OKUNUS)
            self.assertEqual(v.klon_okunus_oku(pathlib.Path(t) / 'yok.json'), v.KLON_OKUNUS)

    def test_klon_okunus_dosyasi_gecerli(self):
        ham = json.loads((ROOT / 'otomasyon' / 'klon-okunus.json').read_text(encoding='utf-8'))
        sozluk = ham['okunus']
        self.assertGreater(len(sozluk), 100)
        for k, deger in sozluk.items():
            with self.subTest(k):
                self.assertTrue(k.strip() == k and k and isinstance(deger, str) and deger.strip() == deger and deger)
                # Okunuş Türkçe okunacak: q, w, x kalmamalı; rakam ve büyük harfli kısaltma başka kurala takılmasın.
                self.assertIsNone(re.search(r'[qwxQWX0-9]', deger), deger)
                self.assertIsNone(v._KLON_BUYUK.search(deger), deger)
        # Büyük/küçük harf farkıyla yinelenen anahtar olmasın (hangisinin geçerli olduğu belirsizleşir).
        self.assertEqual(len({k.casefold() for k in sozluk}), len(sozluk))

    def test_klon_yalniz_ayardaki_dilde_ve_azure_ile_secilir(self):
        tr = v.seslendirici('azure', self.KONUSMACI, 'tr', klon=self.KLON)
        self.assertIsInstance(tr, v.KlonSes)
        azure = v.seslendirici('azure', self.KONUSMACI, 'tr')
        self.assertNotIsInstance(azure, v.KlonSes)
        self.assertNotIsInstance(v.seslendirici('azure', 'en-US-GuyNeural', 'en', klon=self.KLON), v.KlonSes)
        self.assertNotIsInstance(v.seslendirici('edge', '', 'tr', klon=self.KLON), v.KlonSes)
        self.assertEqual(tr.ayar(), {**azure.ayar(), 'klon': 'deneme-1'})
        # Klon açılmadan önce Azure sesiyle üretilmiş video hazır sayılır: arşiv baştan üretilmez.
        self.assertIn(azure.ayar(), tr.eski_ayarlar())
        # Klon kapanınca da klonla üretilmiş video hazır sayılır (yeniden yayınlanmaz).
        self.assertIn({**azure.ayar(), 'klon': 'vlk-harman-1'}, azure.eski_ayarlar())
        haber, senaryo = {'id': 'h1', 'baslik': 'B'}, {'sahneler': []}
        with patch.object(v, 'anahtar', lambda h, d, s, a, e=None: json.dumps(a, sort_keys=True)):
            yeni, *eskiler = v.hazir_anahtarlar(tr, haber, 'tr', senaryo, None)
            eski = v.hazir_anahtarlar(azure, haber, 'tr', senaryo, None)[0]
            self.assertIn(eski, eskiler)
        self.assertNotEqual(yeni, eski)

    def test_klon_sesi_kuyruktan_gelir(self):
        k = self.calistir('Merhaba dünya', [None, None, {'durum': 'tamam', 'sure_sn': 2.0}])
        self.assertEqual(k['ses'], b'ID3klon')
        self.assertEqual([w['k'] for w in k['kel']], ['merhaba', 'dünya'])
        self.assertEqual(k['istek'], [{'metin': 'Merhaba dünya', 'dil': 'tr'}])
        self.assertEqual(k['kip'], ['tani'], 'Azure seslendirmesi çağrılmaz, yalnız kelime zamanı için tanıma')
        self.assertEqual(k['uyku'], 2)
        self.assertFalse(k['kapali'])

    def test_kalite_kapisi_kucuk_tanima_farkini_gecirir(self):
        # Tanıma birkaç harfi farklı duyar, eki ayırır: harf düzeyinde benzerlik eşiği geçer (eski ölçüm 0.00 veriyordu).
        k = self.calistir('Merhaba dünya, bugün 2 yeni oyun var.', [{'durum': 'tamam'}],
                          ('merhaba', 'dünyaa', 'bugün', 'iki', 'yeni', 'oyun', 'var'), klon=self.VLK, anahtarsiz=True)
        self.assertEqual(k['ses'], b'ID3klon')

    def test_hazir_sonuc_icin_istek_yeniden_birakilmaz(self):
        k = self.calistir('Merhaba dünya', [{'durum': 'tamam'}])
        self.assertEqual((k['istek'], k['uyku'], k['ses']), ([], 0, b'ID3klon'))

    def test_sunucu_hatasi_ve_bozuk_ses_azureye_duser(self):
        for ad, durumlar, tanilan in (('sunucu hatası', [{'durum': 'hata', 'neden': 'model'}], ('merhaba', 'dünya')),
                                      ('sayıklama', [{'durum': 'tamam'}], ('bambaşka', 'sözler', 'burada'))):
            with self.subTest(ad):
                k = self.calistir('Merhaba dünya', durumlar, tanilan)
                self.assertEqual(k['ses'], b'ID3azure')
                self.assertEqual(k['kip'][-1], 'azure')
                self.assertEqual(k['sesci'].konusmaci, self.KONUSMACI)
                self.assertFalse(k['kapali'], 'tek videonun hatası sonraki videoların klonunu kapatmaz')

    def test_zaman_asiminda_azure_ve_sonraki_video_beklemez(self):
        k = self.calistir('Merhaba dünya', [], klon={**self.KLON, 'bekleme_sn': 0})
        self.assertEqual(k['ses'], b'ID3azure')
        self.assertTrue(k['kapali'])
        self.assertEqual(len(k['istek']), 1)
        self.assertEqual(k['ikinci_bekleme'], 0)

    def test_vlk_zamani_whisperla_azure_anahtarsiz_olculur(self):
        k = self.calistir('Merhaba dünya', [{'durum': 'tamam'}], klon=self.VLK, anahtarsiz=True)
        self.assertEqual(k['ses'], b'ID3klon')
        self.assertEqual([w['k'] for w in k['kel']], ['merhaba', 'dünya'])
        self.assertEqual(k['kip'], ['whisper'], 'Azure hiç çağrılmaz: zamanlar yerel tanımadan')
        self.assertEqual(k['paket'], [v.WHISPER_PAKETI])

    def test_vlk_gelmezse_azureye_dusmez_video_ertelenir(self):
        for ad, durumlar, tanilan, klon in (
                ('sunucu hatası', [{'durum': 'hata', 'neden': 'model'}], ('merhaba', 'dünya'), self.VLK),
                ('sayıklama', [{'durum': 'tamam'}], ('bambaşka', 'sözler', 'burada'), self.VLK),
                ('zaman aşımı', [], ('merhaba', 'dünya'), {**self.VLK, 'bekleme_sn': 0})):
            with self.subTest(ad):
                k = self.calistir('Merhaba dünya', durumlar, tanilan, klon=klon, anahtarsiz=True)
                self.assertIn('sonraki çalışmaya kaldı', k['ertelendi'])
                self.assertNotIn('azure', k['kip'])
                self.assertEqual(k['kapali'], ad == 'zaman aşımı')

    def test_ertelenen_video_cikis_kodu_3(self):
        # main stderr'i utf-8'e çevirir (reconfigure): gerçek metin akışı verilir.
        for hata_sinifi, kod, onek in ((v.KlonErtelendi, 3, 'uyarı:'), (v.UretimHatasi, 2, 'hata:')):
            with self.subTest(kod):
                akis = io.TextIOWrapper(io.BytesIO(), encoding='utf-8')
                with patch.object(v, 'uret', side_effect=hata_sinifi('olmadı')), \
                        contextlib.redirect_stderr(akis), contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO())):
                    self.assertEqual(v.main(['uret', '--id', 'x', '--dil', 'tr']), kod)
                akis.flush()
                self.assertTrue(akis.buffer.getvalue().decode('utf-8').startswith(onek))

    def test_kuyruk_adresi_komut_secenegi_olamaz(self):
        for kotu in ('-oProxyCommand=calc:/x', 'sunucu', 'a@b:/yol; rm -rf', 'a b@c:/x'):
            with self.subTest(kotu), self.assertRaises(v.UretimHatasi):
                v.KlonSes(self.KONUSMACI, 'tr', {**self.KLON, 'kuyruk': kotu})._kuyruk()

    def test_klon_kapaninca_klonlu_video_hazir_sayilir(self):
        haber = {'id': 'x', 'diller': {'tr': {'baslik': 'B', 'ozet': 'O', 'metin': 'M'}}}
        klon = v.KlonSes(self.KONUSMACI, 'tr', {**self.KLON, 'surum': 'vlk-harman-1'})
        azure = v.AzureSes(self.KONUSMACI, 'tr')
        eski = v.anahtar(haber, 'tr', {}, klon.ayar(), None)
        gecerli = v.hazir_anahtarlar(azure, haber, 'tr', {}, None)
        self.assertIn(eski, gecerli, 'Vlk ile çıkan video Azure sesine dönünce yeniden üretilmez')
        self.assertEqual(gecerli[0], v.anahtar(haber, 'tr', {}, azure.ayar(), None))

    def test_depodaki_klon_ayari_gecerli(self):
        if not v.AYARLAR.exists():
            self.skipTest('sosyal/ayarlar.json yok')
        klon = v.video_ayari()['klon']
        if klon is None:
            self.skipTest('klon ses kapalı')
        self.assertEqual(klon['diller'], ['tr'], 'klon ses yalnız Türkçe videolarda (Cio, 2026-12-07)')
        self.assertRegex(klon['kuyruk'], v.HEDEF)
        self.assertLessEqual(klon['bekleme_sn'], 1800)
        self.assertEqual((klon['zaman'], klon['azure_yedek']), ('whisper', False),
                         'Türkçe videolar yalnız Vlk sesiyle, Azure\'suz (Cio, 2026-12-23)')
        with tempfile.TemporaryDirectory() as t:
            yol = pathlib.Path(t) / 'a.json'
            yol.write_text(json.dumps({'video': {'klon': {'diller': ['tr']}}}), encoding='utf-8')
            self.assertIsNone(v.video_ayari(yol)['klon'], 'eksik klon ayarı kapalı sayılır')


class YardimciTests(unittest.TestCase):
    GIRDI = {'metin': "A <b> & C'", 'konusmaci': 'tr-TR-AhmetNeural', 'hiz': '+0%', 'dil': 'tr-TR'}

    def test_azure_sahte_sdk(self):
        sdk = SahteSdk()
        with patch.dict(os.environ, {'AZURE_SPEECH_KEY': 'sahte', 'AZURE_SPEECH_REGION': 'westeurope'}):
            olaylar = yardimci.azure(self.GIRDI, 'ses.mp3', sdk=sdk)
        self.assertEqual(olaylar, [{'metin': 'Merhaba', 'bas': 1_000_000, 'sure': 4_000_000}])
        self.assertEqual(sdk.kayit['abonelik'], ('sahte', 'westeurope'))
        self.assertEqual((sdk.kayit['bicim'], sdk.kayit['dosya']), ('mp3-24k', 'ses.mp3'))
        self.assertIn('A &lt;b&gt; &amp; C', sdk.kayit['ssml'])
        self.assertNotIn('<b>', sdk.kayit['ssml'])
        self.assertIn("<voice name='tr-TR-AhmetNeural'>", sdk.kayit['ssml'])

    def test_azure_iptal_ve_eksik_anahtar(self):
        with patch.dict(os.environ, {'AZURE_SPEECH_KEY': 'sahte', 'AZURE_SPEECH_REGION': 'westeurope'}), \
                self.assertRaises(SystemExit) as c:
            yardimci.azure(self.GIRDI, 'ses.mp3', sdk=SahteSdk(sonuc='iptal'))
        self.assertIn('kota bitti', str(c.exception))
        with patch.dict(os.environ):
            os.environ.pop('AZURE_SPEECH_KEY', None)
            with self.assertRaises(SystemExit):
                yardimci.azure(self.GIRDI, 'ses.mp3', sdk=SahteSdk())

    def test_azure_mai_sesi_sinirsiz_doner(self):
        sdk = SahteSdk(sinirlar=False)
        with patch.dict(os.environ, {'AZURE_SPEECH_KEY': 'sahte', 'AZURE_SPEECH_REGION': 'northeurope'}):
            olaylar = yardimci.azure({**self.GIRDI, 'konusmaci': 'tr-TR-Aydin:MAI-Voice-2.1'}, 'ses.mp3', sdk=sdk)
        self.assertEqual(olaylar, [])
        self.assertIn("<voice name='tr-TR-Aydin:MAI-Voice-2.1'>", sdk.kayit['ssml'])

    def test_ssml_dik_cizgi_ve_kontrol_temizler(self):
        xml = yardimci.ssml({'metin': 'PS5 and Xbox Series X|S\x00!\nNext.', 'konusmaci': 'en-US-Ethan:MAI-Voice-2.1'})
        self.assertIn('Xbox Series X S!\nNext.', xml)
        self.assertNotIn('|', xml)
        self.assertNotIn('\x00', xml)

    def test_whisper_kelime_zamanlarini_tani_bicimiyle_verir(self):
        kayit = {}

        class SahteModel:
            def __init__(self, ad, **kw):
                kayit['model'] = (ad, kw)

            def transcribe(self, yol, **kw):
                kayit['tanima'] = (yol, kw)
                k = lambda w, b, s: SimpleNamespace(word=w, start=b, end=s)
                return iter([SimpleNamespace(words=[k(' dünya', 1.2, 1.5)]),
                             SimpleNamespace(words=[k(' Merhaba', 0.1, 0.5), k('  ', 0.5, 0.6), k(' 2026', 0.6, 0.9),
                                                    k("'da", 0.9, 1.1)])]), None

        with patch.dict(os.environ):
            os.environ.pop('VIDEO_WHISPER_MODEL', None)
            with patch.object(yardimci, '_wav_oku', lambda yol: f'dizi:{yol}'):
                olaylar = yardimci.whisper({'dil': 'tr-TR'}, 'tani.wav', model_sinifi=SahteModel)
        self.assertEqual(olaylar, [{'metin': 'Merhaba', 'bas': 1_000_000, 'sure': 4_000_000},
                                   {'metin': "2026'da", 'bas': 6_000_000, 'sure': 5_000_000},
                                   {'metin': 'dünya', 'bas': 12_000_000, 'sure': 3_000_000}])
        self.assertEqual(kayit['model'], ('medium', {'device': 'cpu', 'compute_type': 'int8'}))
        self.assertEqual(kayit['tanima'][0], 'dizi:tani.wav')
        self.assertEqual((kayit['tanima'][1]['language'], kayit['tanima'][1]['word_timestamps']), ('tr', True))

    def test_tani_kelime_zamanlarini_sirali_verir(self):
        sdk = SahteSdk(tanima=(tanima_sonucu(('dünya', 12_000_000, 3_000_000)),
                               tanima_sonucu(('boş', 0, 1), neden='eslesmedi'),
                               tanima_sonucu(('merhaba', 1_000_000, 4_000_000), ('güzel', 6_000_000, 2_000_000))))
        with patch.dict(os.environ, {'AZURE_SPEECH_KEY': 'sahte', 'AZURE_SPEECH_REGION': 'northeurope'}):
            olaylar = yardimci.tani({'dil': 'tr-TR'}, 'tani.wav', sdk=sdk)
        self.assertEqual(olaylar, [{'metin': 'merhaba', 'bas': 1_000_000, 'sure': 4_000_000},
                                   {'metin': 'güzel', 'bas': 6_000_000, 'sure': 2_000_000},
                                   {'metin': 'dünya', 'bas': 12_000_000, 'sure': 3_000_000}])
        ayar = sdk.kayit['ayar']
        self.assertEqual((ayar.speech_recognition_language, ayar.output_format), ('tr-TR', 'ayrintili'))
        self.assertTrue(sdk.kayit['kelime_zamani'])
        self.assertEqual((sdk.kayit['abonelik'], sdk.kayit['wav']), (('sahte', 'northeurope'), 'tani.wav'))
        self.assertTrue(sdk.kayit['durdu'])

    def test_tani_hata_zaman_asimi_ve_eksik_anahtar(self):
        with patch.dict(os.environ, {'AZURE_SPEECH_KEY': 'sahte', 'AZURE_SPEECH_REGION': 'northeurope'}):
            with self.assertRaises(SystemExit) as c:
                yardimci.tani({'dil': 'tr-TR'}, 'tani.wav', sdk=SahteSdk(iptal='hata'))
            self.assertIn('kota bitti', str(c.exception))
            with self.assertRaises(SystemExit) as c:
                yardimci.tani({'dil': 'tr-TR'}, 'tani.wav', sdk=SahteSdk(biter=False), bekleme=0.01)
            self.assertIn('bitmedi', str(c.exception))
        with patch.dict(os.environ):
            os.environ.pop('AZURE_SPEECH_KEY', None)
            with self.assertRaises(SystemExit):
                yardimci.tani({'dil': 'tr-TR'}, 'tani.wav', sdk=SahteSdk())

    def test_main_bos_sinir_yalniz_azurede_kabul(self):
        with tempfile.TemporaryDirectory() as t:
            girdi, olay = pathlib.Path(t) / 'girdi.json', pathlib.Path(t) / 'olay.json'
            girdi.write_text(json.dumps({'metin': 'a', 'konusmaci': 'tr-TR-Aydin:MAI-Voice-2.1'}), encoding='utf-8')
            bos = lambda g, s: []  # noqa: E731
            with patch.dict(yardimci.SAGLAYICILAR, {'azure': bos, 'edge': bos, 'tani': bos}):
                yardimci.main(['azure', str(girdi), 'ses.mp3', str(olay)])
                self.assertEqual(json.loads(olay.read_text(encoding='utf-8')),
                                 {'saglayici': 'azure', 'konusmaci': 'tr-TR-Aydin:MAI-Voice-2.1', 'olaylar': []})
                for saglayici, mesaj in (('edge', 'kelime sınırı gelmedi'), ('tani', 'seste kelime tanınmadı')):
                    with self.subTest(saglayici), self.assertRaises(SystemExit) as c:
                        yardimci.main([saglayici, str(girdi), 'ses.mp3', str(pathlib.Path(t) / 'yok.json')])
                    self.assertIn(mesaj, str(c.exception))

    def test_yardimci_bilinmeyen_saglayiciyi_reddeder(self):
        with self.assertRaises(SystemExit):
            yardimci.main(['python', 'a.json', 'b.mp3', 'c.json'])


class HaberOtoTests(unittest.TestCase):
    def test_senaryo_denetle(self):
        with tempfile.TemporaryDirectory() as t:
            klasor = pathlib.Path(t)
            self.assertEqual(haber_oto.senaryo_denetle(haber(), klasor), [])
            (klasor / f'{KIMLIK}-tr.json').write_text(json.dumps(senaryo(), ensure_ascii=False), encoding='utf-8')
            self.assertEqual(haber_oto.senaryo_denetle(haber(), klasor), [])
            s = senaryo()
            s['sahneler'][2]['veri']['satirlar'][0]['yeni'] = '99'
            (klasor / f'{KIMLIK}-tr.json').write_text(json.dumps(s, ensure_ascii=False), encoding='utf-8')
            hata = haber_oto.senaryo_denetle(haber(), klasor)
            self.assertEqual(hata, [f'{KIMLIK}-tr.json: sahneler[2].veri.satirlar[0].yeni: "99" sayısı haber metninde yok'])

    def test_hazirla_bozuk_senaryolu_haberi_yayimlamaz(self):
        from test_haber_oto import NOW, article
        with tempfile.TemporaryDirectory() as t, patch.object(haber_oto, 'SENARYO', pathlib.Path(t)):
            self.assertEqual(len(haber_oto.hazirla([], [article()], NOW)[1]), 1)
            (pathlib.Path(t) / 'oyun-yama-1-tr.json').write_text(
                json.dumps({'id': 'oyun-yama-1', 'dil': 'tr', 'sahneler': []}), encoding='utf-8')
            with self.assertRaises(ValueError) as c:
                haber_oto.hazirla([], [article()], NOW)
        self.assertIn('video senaryosu', str(c.exception))
        self.assertIn('3–9 sahnelik', str(c.exception))



# guvenli.mjs kuralını sentetik ölçümlerle çalıştırır: ölçüm JSON'u stdin'den gelir, modülün yolu argümandır.
GUVENLI_KOSUCU = ("import {pathToFileURL} from 'node:url';"
                  "const {denetle} = await import(pathToFileURL(process.argv[1]).href);"
                  "let girdi = ''; for await (const p of process.stdin) girdi += p;"
                  "const {olcumler, guvenli} = JSON.parse(girdi);"
                  "process.stdout.write(JSON.stringify(denetle(olcumler, guvenli)));")


class GuvenliAlanTests(unittest.TestCase):
    def setUp(self):
        self.g = v.duzen()['guvenli']
        # Sentetik ölçüm deneyi Remotion çalıştırmaz; yalnız Node gerekir.
        import shutil
        node = shutil.which('node')
        if not node:
            self.skipTest('Node bulunamadı')
        p = patch.object(v, '_node', return_value=node)
        p.start()
        self.addCleanup(p.stop)

    def denetle(self, olcumler):
        r = subprocess.run([shutil.which('node'), '--input-type=module', '-e', GUVENLI_KOSUCU, str(v.VIDEO / 'guvenli.mjs')],
                           input=json.dumps({'olcumler': olcumler, 'guvenli': self.g}), capture_output=True,
                           text=True, encoding='utf-8', timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_kural_karenin_disini_ve_dugme_rayini_yakalar(self):
        g = self.g
        oge = lambda metin, x0, y0, x1, y1: {'tur': 'yazi', 'metin': metin, 'x0': x0, 'y0': y0, 'x1': x1, 'y1': y1}
        olcumler = [
            {'kare': 0, 'ogeler': [oge('içeride', g['sol'], g['ust'], g['sag'], g['ust'] + 40),
                                   oge('raydan önce', 600, 1200, g['ray_x'], 1260),
                                   oge('rayın üstünde', 700, 800, 950, g['ray_y'])]},
            {'kare': 1, 'ogeler': [oge('solda', g['sol'] - 3, 500, 300, 540)]},
            {'kare': 2, 'ogeler': [oge('rayda', 700, 1100, g['ray_x'] + 12, 1160)]},
            {'kapak': True, 'ogeler': [oge('altta', 100, 1450, 400, g['alt'] + 6), oge('solda', g['sol'] - 9, 500, 300, 540)]},
        ]
        r = self.denetle(olcumler)
        self.assertEqual((r['kare_sayisi'], r['oge_sayisi'], r['ihlalli_kare'], r['ihlal_sayisi']), (4, 7, 3, 4))
        bulunan = {(i['metin'], i['yon']): (i['kareler'], i['en_cok']) for i in r['ihlaller']}
        self.assertEqual(bulunan, {('solda', 'sol'): ([1, 'kapak'], 9), ('rayda', 'ray'): ([2], 12),
                                   ('altta', 'alt'): (['kapak'], 6)})

    def test_alt_kart_ve_altyazi_platform_arayuzunden_uzak(self):
        # YouTube uygulamasında ölçülen kanal adı/başlık bandı (y >= 1534) ve sağ düğme rayı (x >= 906, y >= 1046)
        # güvenli sınırların dışında kalır; kart ve altyazı kutusu bu sınırların içindedir.
        d = v.duzen()
        g, kart, a = d['guvenli'], d['kart'], d['altyazi']
        self.assertLessEqual(g['alt'], 1534)
        self.assertLessEqual(g['ray_x'], 906)
        self.assertLessEqual(g['ray_y'], 1046)
        self.assertGreaterEqual(kart['sol'], g['sol'])
        self.assertLessEqual(kart['sol'] + kart['genislik'], g['ray_x'])
        self.assertLessEqual(kart['ust'] + kart['yukseklik'], g['alt'])
        self.assertGreaterEqual(a['merkez_x'] - a['en_genis_kutu'] / 2, g['sol'])
        self.assertLessEqual(a['merkez_x'] + a['en_genis_kutu'] / 2, g['ray_x'])
        self.assertLessEqual(d['sahne']['alt'], kart['ust'])

    def test_ihlal_uretimi_durdurur(self):
        rapor = {'kare_sayisi': 3, 'oge_sayisi': 9, 'ihlalli_kare': 1, 'ihlal_sayisi': 2,
                 'ihlaller': [{'tur': 'yazi', 'metin': 'Steam', 'yon': 'sol', 'kareler': [4, 5], 'kare_sayisi': 2,
                               'en_cok': 7.5, 'ornek': None}]}

        def kos(komut, **kw):
            pathlib.Path(komut[komut.index('--denetle') + 1]).write_text(json.dumps(rapor), encoding='utf-8')
            return subprocess.CompletedProcess(komut, 3, '', '')

        with tempfile.TemporaryDirectory() as t, patch.object(v, '_calistir', kos), patch.object(v, '_node', lambda: 'node'):
            with self.assertRaises(v.UretimHatasi) as c:
                v.guvenli_denetle(pathlib.Path(t), cikti=lambda m: None)
            self.assertIn("2 ihlal ('Steam' sol 2 kare, en çok 7.5 px)", str(c.exception))
            rapor.update(ihlal_sayisi=0, ihlalli_kare=0, ihlaller=[])
            mesaj = []
            v.guvenli_denetle(pathlib.Path(t), cikti=mesaj.append)
        self.assertEqual(mesaj, ['güvenli alan denetimi: 3 ölçüm, 9 öğe, ihlal yok'])


class SenaryoOnarTests(unittest.TestCase):
    """Modelsiz onarım: kusurlu ama kurtarılabilir alanlar düşer; uydurma sayı ya da olgu geçmez."""

    def _onar(self, sen, h=None):
        return v.senaryo_onar(sen, h or haber(), 'tr')

    def test_gecerli_senaryo_aynen_doner(self):
        sen = senaryo()
        onarilan, notlar = self._onar(sen)
        self.assertEqual(onarilan, sen)
        self.assertEqual(notlar, [])

    def test_bilinmeyen_veri_alani_silinir(self):
        sen = senaryo()
        sen['sahneler'][0]['veri']['gizli_alan'] = 'x'
        onarilan, notlar = self._onar(sen)
        self.assertNotIn('gizli_alan', onarilan['sahneler'][0]['veri'])
        self.assertTrue(any('bilinmeyen alan silindi (gizli_alan)' in n for n in notlar))
        v.senaryo_hazirla(onarilan, haber(), 'tr')

    def test_gecersiz_tuslar_varsayilana_doner(self):
        sen = senaryo()
        sen['sahneler'][0]['veri']['tuslar'] = ['ABCD', 'E', 'F', 'G', 'H']
        onarilan, notlar = self._onar(sen)
        self.assertNotIn('tuslar', onarilan['sahneler'][0]['veri'])
        self.assertTrue(any('tuşlar geçersiz' in n for n in notlar))
        v.senaryo_hazirla(onarilan, haber(), 'tr')

    def test_gecerli_tuslar_korunur(self):
        sen = senaryo()
        sen['sahneler'][0]['veri']['tuslar'] = ['O', 'T']
        onarilan, notlar = self._onar(sen)
        self.assertEqual(onarilan['sahneler'][0]['veri']['tuslar'], ['O', 'T'])
        self.assertEqual(notlar, [])

    def test_anlatimda_gecmeyen_tetik_kaldirilir(self):
        sen = senaryo()
        sen['sahneler'][2]['veri']['satirlar'][0]['tetik'] = 'tufekle'
        onarilan, notlar = self._onar(sen)
        self.assertNotIn('tetik', onarilan['sahneler'][2]['veri']['satirlar'][0])
        self.assertTrue(any('"tufekle" anlatımda geçmiyor' in n for n in notlar))
        v.senaryo_hazirla(onarilan, haber(), 'tr')

    def test_platform_listesinde_olmayan_ve_fazla_platform_dusurulur(self):
        h = haber()
        h['platform'] = ['PC', 'PlayStation', 'Xbox', 'Switch', 'Mac']
        sen = senaryo()
        sen['sahneler'][3]['veri']['platformlar'] = ['PC', 'Atari', 'PlayStation', 'Xbox', 'Switch', 'Mac']
        onarilan, notlar = self._onar(sen, h)
        self.assertEqual(onarilan['sahneler'][3]['veri']['platformlar'], ['PC', 'PlayStation', 'Xbox', 'Switch'])
        self.assertTrue(any('Atari haberin platformlarında yok' in n for n in notlar))
        self.assertTrue(any('Mac fazla' in n for n in notlar))
        v.senaryo_hazirla(onarilan, h, 'tr')

    def test_haberde_olmayan_sayi_kutusu_dusurulur(self):
        sen = senaryo()
        sen['sahneler'][3]['veri']['sayilar'] = [{'deger': '99', 'etiket': 'OYUNCU', 'tetik': '64'}]
        onarilan, notlar = self._onar(sen)
        self.assertEqual(onarilan['sahneler'][3]['veri']['sayilar'], [])
        self.assertTrue(any('sayı kutusu (99)' in n for n in notlar))
        v.senaryo_hazirla(onarilan, haber(), 'tr')

    def test_haberde_olan_sayi_kutusu_korunur(self):
        sen = senaryo()
        onarilan, notlar = self._onar(sen)
        self.assertEqual(onarilan['sahneler'][3]['veri']['sayilar'][0]['deger'], '64')
        self.assertEqual(notlar, [])

    def test_onarim_uydurma_sayiyi_gecirmez(self):
        # Kaynak alıntısındaki uydurma sayı onarım kapsamında değil: onarım onu silmez, denetim yine reddeder.
        sen = senaryo()
        sen['sahneler'][1]['veri']['alinti'] = 'Yama 77 kişiye ulaşıyor.'
        onarilan, _ = self._onar(sen)
        self.assertEqual(onarilan['sahneler'][1]['veri']['alinti'], 'Yama 77 kişiye ulaşıyor.')
        with self.assertRaises(v.SenaryoHatasi) as ctx:
            v.senaryo_hazirla(onarilan, haber(), 'tr')
        self.assertTrue(any('"77" sayısı haber metninde yok' in e for e in ctx.exception.hatalar))

    def test_tasan_ust_etiket_ve_kart_basligi_olgusuz_etiketle_degisir(self):
        # Gerçek tur (2026-12-06 21:58 UTC, super-vl): "ust_etiket: en çok 32 karakter (59)", "2 satıra taşıyor",
        # "alt_kart.baslik: en çok 26 karakter (30)". Kısaltma anlamı değiştirebilir ("... İDDİASI" düşer);
        # onun yerine olgu taşımayan etiket (oyunun adı, sığmazsa site etiketi) konur.
        sen = senaryo()
        sen['sahneler'][0]['veri']['ust_etiket'] = 'Ornek Oyun ikinci sezon yaması bütün platformlarda iddiası'
        sen['sahneler'][2]['alt_kart']['baslik'] = 'TÜFEĞİN HASARINDA BÜYÜK DÜŞÜŞ'
        sen['sahneler'][3]['alt_kart']['alt'] = 'PC VE PLAYSTATION İÇİN AYNI GÜN BİRLİKTE GELİYOR'
        self.assertTrue(hatalar(sen))
        onarilan, notlar = self._onar(sen)
        self.assertEqual(onarilan['sahneler'][0]['veri']['ust_etiket'], 'ORNEK OYUN')
        self.assertEqual(onarilan['sahneler'][2]['alt_kart']['baslik'], 'ORNEK OYUN')
        self.assertEqual(onarilan['sahneler'][3]['alt_kart']['alt'], 'CTRL+A GAME')
        self.assertTrue(any('ust_etiket' in n for n in notlar))
        self.assertTrue(any('alt_kart.baslik' in n for n in notlar))
        v.senaryo_hazirla(onarilan, haber(), 'tr')

    def test_sigmayan_oyun_adi_yerine_site_etiketi(self):
        h = haber()
        h['oyun'] = 'Ornek Oyun Uzun Adlı Genişletilmiş Sürüm Koleksiyonu'
        sen = senaryo()
        sen['sahneler'][0]['veri']['ust_etiket'] = 'x' * 40
        onarilan, _ = self._onar(sen, h)
        self.assertEqual(onarilan['sahneler'][0]['veri']['ust_etiket'], 'CTRL+A GAME')

    def test_sigan_etiket_degismez(self):
        sen = senaryo()
        onarilan, notlar = self._onar(sen)
        self.assertEqual(onarilan['sahneler'][0]['veri']['ust_etiket'], '2. sezon')
        self.assertEqual(notlar, [])

    def test_site_adi_olmayan_kapanisa_dilin_kapanis_cumlesi_eklenir(self):
        # Gerçek tur: "sahneler[3].anlatim: kapanış anlatımı sitenin adını söylemeli". Sabit cümle eklenir, olgu eklenmez.
        sen = senaryo()
        sen['sahneler'][-1]['anlatim'] = 'Bütün yama notları ve ayrıntılar sitemizde.'
        self.assertTrue(hatalar(sen))
        onarilan, notlar = self._onar(sen)
        self.assertEqual(onarilan['sahneler'][-1]['anlatim'],
                         'Bütün yama notları ve ayrıntılar sitemizde. ' + v.kapanis_cumlesi('tr'))
        self.assertTrue(any('kapanış' in n for n in notlar))
        v.senaryo_hazirla(onarilan, haber(), 'tr')

    def test_onarim_girdiyi_degistirmez(self):
        sen = senaryo()
        sen['sahneler'][0]['veri']['tuslar'] = ['ABCD']
        kopya = copy.deepcopy(sen)
        self._onar(sen)
        self.assertEqual(sen, kopya)

    def test_uctan_uca_onarim_sonra_denetim_gecer(self):
        sen = senaryo()
        sen['sahneler'][0]['veri']['tuslar'] = ['ABCD', 'E', 'F', 'G', 'H']
        sen['sahneler'][0]['veri']['gizli'] = 1
        sen['sahneler'][2]['veri']['satirlar'][0]['tetik'] = 'tufekle'
        sen['sahneler'][3]['veri']['platformlar'] = ['PC', 'Atari']
        sen['sahneler'][3]['veri']['sayilar'] = [{'deger': '99', 'etiket': 'OYUNCU'}]
        self.assertTrue(hatalar(sen))
        onarilan, notlar = self._onar(sen)
        self.assertGreaterEqual(len(notlar), 5)
        sonuc = v.senaryo_hazirla(onarilan, haber(), 'tr')
        self.assertEqual(sonuc['sahneler'][3]['veri']['platformlar'][0]['ad'], 'PC')

    def test_senaryo_dosyasi_denetle_gevsemez(self):
        # Onarım senaryo_dosyasi_denetle'nin yerine geçmez: onarılmamış dosya hâlâ hata döndürür.
        sen = senaryo()
        sen['sahneler'][3]['veri']['sayilar'] = [{'deger': '99', 'etiket': 'OYUNCU'}]
        with tempfile.TemporaryDirectory() as d:
            yol = pathlib.Path(d) / 'senaryo.json'
            yol.write_text(json.dumps(sen, ensure_ascii=False), encoding='utf-8')
            self.assertTrue(v.senaryo_dosyasi_denetle(yol, haber(), 'tr'))


if __name__ == '__main__':
    unittest.main()
