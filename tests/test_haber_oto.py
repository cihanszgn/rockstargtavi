import http.client
import pathlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from datetime import datetime, timedelta, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import haber_oto as h

NOW = datetime(2026, 11, 15, 8, tzinfo=timezone.utc)

def article(oid='oyun-yama-1'):
    return {'id': oid, 'tarih': '2026-11-15', 'oyun': 'Oyun', 'tur': 'guncelleme',
            'kaynaklar': [{'url': 'https://blog.playstation.com/2026/11/15/game-patch/', 'ad': 'PlayStation Blog'}],
            'diller': {d: {'baslik': 'Yeni oyun yaması', 'ozet': 'Yama yayımlandı.',
                          'metin': '\n\n'.join(['游' * 80] * 2 if d == 'zh' else [' '.join(['Bilgi'] * 40)] * 2),
                          'etiketler': ['#Oyun', '#Yayinci', '#PC']} for d in h.DILLER},
            'otomasyon': {'konu': oid, 'resmi_url': 'https://blog.playstation.com/2026/11/15/game-patch/',
                          'teyit_zamani': NOW.isoformat(), 'oyuncuya_fayda': 'Kaydetme hatası giderildi; oyuncu yamasını kurabilir.',
                          'hype': 2}}  # canlı video eşiğinin (şu an 3) altı: senaryosuz yayımlanabilen örnek

class GunlukSinirTests(unittest.TestCase):
    def test_remaining_daily_slots_follow_the_turkish_day(self):
        def haber(eklenme):
            return {'otomasyon': {'eklenme': eklenme}}
        dolu = [haber('2026-11-15T06:21:00+03:00')] * 12
        self.assertEqual(h.gunluk_kalan([], NOW), 12)
        self.assertEqual(h.gunluk_kalan(dolu[:11] + [haber('2026-11-14T23:59:00+03:00'), {'tarih': '2026-11-15'}], NOW), 1)
        self.assertEqual(h.gunluk_kalan(dolu, NOW), 0)
        self.assertEqual(h.gunluk_kalan(dolu + dolu, NOW), 0)
        self.assertEqual(h.gunluk_kalan(dolu, datetime(2026, 11, 15, 20, 59, tzinfo=timezone.utc)), 0)
        self.assertEqual(h.gunluk_kalan(dolu, datetime(2026, 11, 15, 21, 0, tzinfo=timezone.utc)), 12)

    def test_missing_or_null_date_does_not_break_the_count(self):
        self.assertEqual(h.gunluk_kalan([{'otomasyon': {'eklenme': None}, 'tarih': None}, {'otomasyon': None}], NOW), 12)

    def test_cli_error_line_separates_infrastructure_from_a_rejected_story(self):
        import sqlite3
        for exc, altyapi in ((ValueError('haber tarihi eski'), False), (OSError('disk dolu'), True),
                             (sqlite3.OperationalError('database is locked'), True),
                             (json.JSONDecodeError('bozuk icerik.json', '', 0), True)):
            with self.subTest(exc=repr(exc)):
                satir = json.loads(h.hata_satiri(exc))
                self.assertEqual(satir['hata'], str(exc))
                self.assertEqual(satir.get('altyapi', False), altyapi)

    def test_wrongly_typed_story_is_a_rejection_not_a_crash(self):
        # Modelin yanlış türde alanı haberin kusurudur: düzeltme istenir. Süreç çökerse arıza sayılıyordu.
        def alan(**k):
            return dict(article(), **k)
        ic = lambda **k: alan(otomasyon=dict(article()['otomasyon'], **k))
        for ad, x in (('konu liste', ic(konu=['a'])), ('kaynaklar metin', alan(kaynaklar=['https://a.b/c'])),
                      ('kaynaklar sayi', alan(kaynaklar=5)), ('id liste', alan(id=['a'])), ('diller liste', alan(diller=[])),
                      ('tr metin', alan(diller=dict(article()['diller'], tr='metin'))), ('otomasyon metin', alan(otomasyon='x')),
                      ('kaynak url sayi', alan(kaynaklar=[{'ad': 'A', 'url': 5}]))):
            with self.subTest(ad=ad), patch.object(h, 'hype_esigi', return_value=7):
                with self.assertRaises(ValueError) as ret:
                    h.hazirla([], [x], NOW)
                self.assertNotIn('altyapi', json.loads(h.hata_satiri(ret.exception)))

    def test_lookup_error_in_a_new_story_is_a_rejection(self):
        for hata in (KeyError('tarih'), IndexError('list index out of range'), LookupError('alan yok')):
            with self.subTest(hata=repr(hata)), patch.object(h, 'yeni_haberler', side_effect=hata), \
                    self.assertRaisesRegex(ValueError, type(hata).__name__) as ret:
                h.hazirla([], [article()], NOW)
            self.assertNotIn('altyapi', json.loads(h.hata_satiri(ret.exception)))

    def test_corrupt_published_list_is_still_a_crash(self):
        # Sitedeki listenin bozukluğu yeni haberin suçu değildir.
        for bozuk in ([{'otomasyon': {}}], ['metin'], [{'id': 'a', 'kaynaklar': ['x']}]):
            with self.subTest(bozuk=bozuk), self.assertRaises((TypeError, KeyError, AttributeError)):
                h.hazirla(bozuk, [article()], NOW)

    def test_hazirla_drops_stories_beyond_the_daily_limit(self):
        dolu = [{'id': f'x-{i}', 'otomasyon': {'eklenme': '2026-11-15T06:21:00+03:00'}} for i in range(12)]
        with patch.object(h, 'hype_esigi', return_value=7):
            self.assertEqual(h.hazirla(dolu, [article()], NOW)[1], [])
            self.assertEqual([x['id'] for x in h.hazirla(dolu[:11], [article()], NOW)[1]], ['oyun-yama-1'])


class HypeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.klasor = pathlib.Path(self.temp.name)
        self.esik = patch.object(h, 'hype_esigi', return_value=7)
        self.esik.start()

    def tearDown(self):
        self.esik.stop()
        self.temp.cleanup()

    def haber(self, hype):
        x = article('hype-test')
        if hype is None:
            del x['otomasyon']['hype']
        else:
            x['otomasyon']['hype'] = hype
        return x

    def test_hype_eksik_veya_gecersiz_reddedilir(self):
        for hype in [None, 0, 11, '7', True]:
            with self.subTest(hype=hype), self.assertRaises(ValueError) as c:
                h.hazirla([], [self.haber(hype)], NOW, self.klasor)
            self.assertIn('otomasyon.hype: 1–10 arası tam sayı gerekli', str(c.exception))

    def test_dusuk_hype_senaryosuz_kabul_edilir(self):
        for hype in [3, 6]:
            with self.subTest(hype=hype):
                self.assertEqual(len(h.hazirla([], [self.haber(hype)], NOW, self.klasor)[1]), 1)

    def test_esige_ulasan_hype_senaryosuz_reddedilir(self):
        with self.assertRaises(ValueError) as c:
            h.hazirla([], [self.haber(7)], NOW, self.klasor)
        self.assertIn('otomasyon.hype eşiğe ulaştı', str(c.exception))

    def test_esige_ulasan_hype_gecerli_senaryoyla_kabul_edilir(self):
        for lang in h.DILLER:
            (self.klasor / f'hype-test-{lang}.json').write_text('{}', encoding='utf-8')
        with patch.object(h, 'senaryo_denetle', return_value=[]):
            self.assertEqual(len(h.hazirla([], [self.haber(7)], NOW, self.klasor)[1]), 1)

    def test_missing_locale_requires_explicit_drop_including_turkish(self):
        x = self.haber(7)
        for lang in h.DILLER:
            (self.klasor / f'hype-test-{lang}.json').write_text('{}', encoding='utf-8')
        with patch.object(h, 'senaryo_denetle', return_value=[]):
            (self.klasor / 'hype-test-fr.json').unlink()
            with self.assertRaisesRegex(ValueError, 'fr:'):
                h.hazirla([], [x], NOW, self.klasor)
            x['otomasyon']['senaryo_atlanan'] = {'fr': 'Tek düzeltme sonrası: geçersiz tarih'}
            self.assertEqual(len(h.hazirla([], [x], NOW, self.klasor)[1]), 1)
            (self.klasor / 'hype-test-tr.json').unlink()
            with self.assertRaisesRegex(ValueError, 'otomasyon.hype eşiğe ulaştı'):
                h.hazirla([], [x], NOW, self.klasor)
            x['otomasyon']['senaryo_atlanan']['tr'] = 'Tek düzeltme sonrası: senaryo eksik/nesne değil'
            self.assertEqual(len(h.hazirla([], [x], NOW, self.klasor)[1]), 1)
            x['otomasyon']['senaryo_atlanan']['tr'] = '   '
            with self.assertRaisesRegex(ValueError, 'otomasyon.hype eşiğe ulaştı'):
                h.hazirla([], [x], NOW, self.klasor)

class NewsTests(unittest.TestCase):
    def test_new_article_body_minimums_and_paragraphs(self):
        x = article()
        self.assertEqual(len(h.hazirla([], [x], NOW)[1]), 1)
        for lang, body, error in (
                ('tr', 'Bilgi ' * 39 + '\n\n' + 'Bilgi ' * 40, '80–300 kelime'),
                ('zh', '游' * 80 + '\n\n' + '游' * 79, '160–600 Çince karakter'),
                ('en', 'word ' * 80, '2–4 paragraf'),
                ('en', '\n\n'.join(['word ' * 16] * 5), '2–4 paragraf')):
            with self.subTest(lang=lang, error=error):
                x = article()
                x['diller'][lang]['metin'] = body
                with self.assertRaisesRegex(ValueError, error):
                    h.hazirla([], [x], NOW)

    def test_new_article_tags_are_required_and_shared_across_languages(self):
        for tags in (None, '#PC', ['#Oyun', '#PC'], ['#Oyun', '#Yayinci', '#PC', '#4', '#5', '#6', '#7'],
                     ['#Oyun', '#Yayinci', '#Play Station'], ['#Oyun', '#Yayinci', 123]):
            with self.subTest(tags=tags):
                x = article()
                if tags is None:
                    del x['diller']['en']['etiketler']
                else:
                    x['diller']['en']['etiketler'] = tags
                with self.assertRaisesRegex(ValueError, '3–6'):
                    h.hazirla([], [x], NOW)
        for tags, error in ((['#Oyun', '#PC', '#pc'], 'tekrarlanamaz'),
                            (['#Oyun', '#Yayinci', '#Xbox'], 'yedi dilde aynı')):
            x = article()
            x['diller']['en']['etiketler'] = tags
            with self.assertRaisesRegex(ValueError, error):
                h.hazirla([], [x], NOW)
        x = article()
        x['diller']['en']['etiketler'] = ['#pc', '#oyun', '#Yayinci']
        self.assertEqual(len(h.hazirla([], [x], NOW)[1]), 1)

    def test_raw_source_bodies_remain_internal_and_existing_content_is_preserved(self):
        new, old = article('new'), article('old')
        new['otomasyon']['kaynak_metinleri'] = [{'kaynak_metni': 'raw article body'}]
        old['otomasyon']['kaynak_metinleri'] = [{'kaynak_metni': 'already existing'}]
        public = h.yayin_verisi([new, old], [new])
        self.assertNotIn('kaynak_metinleri', public[0]['otomasyon'])
        self.assertIs(public[1], old)
        self.assertIn('kaynak_metinleri', new['otomasyon'])

    def test_python_source_timestamp_is_recent_read_evidence(self):
        x = article()
        x['otomasyon']['teyit_zamani'] = (NOW - timedelta(hours=3)).isoformat()
        url = x['otomasyon']['resmi_url']
        x['otomasyon']['kaynak_metinleri'] = [dict(url=url, kaynak_metni='Gerçek kaynak metni',
            kaynak_metni_url='https://blog.playstation.com/feed/', kaynak_metni_alani='content:encoded',
            kaynak_metni_zamani=NOW.isoformat())]
        self.assertEqual(len(h.hazirla([], [x], NOW)[1]), 1)
        x['otomasyon']['kaynak_metinleri'][0]['kaynak_metni_zamani'] = (NOW-timedelta(hours=3)).isoformat()
        with self.assertRaises(ValueError):
            h.hazirla([], [x], NOW)
    def test_followed_game_matching_uses_word_boundaries(self):
        self.assertFalse(h.oyun_eslesir('Trust keyboard sale', 'rust'))
        self.assertTrue(h.oyun_eslesir('Rust update', 'rust'))
        self.assertTrue(h.oyun_eslesir('New GTA 6 announcement', 'gta 6'))

    def test_date_prefilter_and_unknown(self):
        items = [{'baslik': '11/05/26 Old Nintendo', 'url': 'https://www.nintendo.com/us/whatsnew/old/'},
                 {'baslik': 'New', 'tarih': NOW.isoformat()}, {'baslik': 'Unknown'}]
        self.assertEqual([x['baslik'] for x in h.tarih_suz(items, NOW)], ['New', 'Unknown'])

    def test_atom_rdf_and_steam_official_parsers(self):
        atom = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>FFXIV patch</title><link href="https://na.finalfantasyxiv.com/lodestone/news/detail/a"/><published>2026-11-15T06:00:00Z</published></entry></feed>'
        source = {'id': 'ffxiv', 'ad': 'FFXIV', 'rss': 'https://example.org/feed'}
        with patch.object(h, 'getir', return_value=atom):
            status, items = h.kaynak_tara(source, NOW)
        self.assertEqual(status['adet'], 1)
        self.assertTrue(items[0]['resmi_aday'])
        rdf = b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/"><item><title>JP patch</title><link>https://game.watch.impress.co.jp/docs/a.html</link></item></rdf:RDF>'
        self.assertEqual(h.rss_oku(rdf, source, NOW)[0]['baslik'], 'JP patch')
        source = {'id': 'valve', 'ad': 'Valve', 'api': 'https://api.steampowered.com/a', 'bicim': 'steam', 'appid': 730}
        raw = {'appnews': {'newsitems': [{'title': 'Patch', 'gid': '123', 'date': int(NOW.timestamp()), 'feedname': 'steam_community_announcements'}, {'title': 'Press', 'feedname': 'pcgamer'}]}}
        with patch.object(h, 'getir', return_value=json.dumps(raw).encode()), \
                patch.object(h, 'steam_adresi', return_value='https://steamcommunity.com/games/CSGO/announcements/detail/456') as resolve:
            status, items = h.kaynak_tara(source, NOW)
        self.assertEqual(len(items), 1)
        self.assertTrue(h.resmi(items[0]['url']))
        resolve.assert_called_once_with('123')

    def test_primary_confirmation_requires_two_independent_named_reports(self):
        x = article()
        x['kaynaklar'] = [{'ad': 'IGN', 'url': 'https://www.ign.com/articles/interview'}, {'ad': 'VGC', 'url': 'https://www.videogameschronicle.com/news/interview/'}]
        x['otomasyon'].update(teyit_turu='birincil', resmi_url='', birincil_kaynak={'kisi': 'Jane Smith', 'gorev': 'Director', 'kurum': 'Studio', 'tur': 'roportaj', 'olgu': 'Yeni yamanın oyunculara sunulduğunu açıkladı.'}, capraz_kaynaklar=[s['url'] for s in x['kaynaklar']])
        for content in x['diller'].values():
            content['metin'] += ' IGN VGC'
        self.assertEqual(len(h.hazirla([], [x], NOW)[1]), 1)
        valid = json.loads(json.dumps(x))
        for field in ('kisi', 'gorev', 'kurum'):
            invalid = json.loads(json.dumps(valid)); del invalid['otomasyon']['birincil_kaynak'][field]
            with self.assertRaises(ValueError): h.hazirla([], [invalid], NOW)
        invalid = json.loads(json.dumps(valid)); invalid['otomasyon']['capraz_kaynaklar'].pop()
        with self.assertRaises(ValueError): h.hazirla([], [invalid], NOW)
        invalid = json.loads(json.dumps(valid)); invalid['diller']['fr']['metin'] = ' '.join(['Texte'] * 60)
        with self.assertRaises(ValueError): h.hazirla([], [invalid], NOW)
        invalid = json.loads(json.dumps(valid)); invalid['diller']['en']['baslik'] = 'New game reportedly leaked'
        with self.assertRaises(ValueError): h.hazirla([], [invalid], NOW)
        invalid = json.loads(json.dumps(valid))
        invalid['kaynaklar'][1] = {'ad': 'Eurogamer', 'url': 'https://www.eurogamer.net/report'}
        invalid['otomasyon']['capraz_kaynaklar'][1] = invalid['kaynaklar'][1]['url']
        with self.assertRaises(ValueError): h.hazirla([], [invalid], NOW)
        x['otomasyon']['birincil_kaynak']['tur'] = 'sizinti'
        with self.assertRaises(ValueError): h.hazirla([], [x], NOW)
        x['otomasyon']['birincil_kaynak']['tur'] = 'roportaj'
        x['kaynaklar'][1]['url'] = 'https://www.ign.com/articles/another'
        x['otomasyon']['capraz_kaynaklar'] = [s['url'] for s in x['kaynaklar']]
        with self.assertRaises(ValueError): h.hazirla([], [x], NOW)

    TEK_KAYNAK_METIN = {
        'tr': ('İddia: Oyun yeni yama alıyor', 'IGN’e göre yeni bir yama geliyor; bu iddia resmî olarak doğrulanmadı.'),
        'en': ('Rumor: Game is getting a new patch', 'According to IGN, a new patch is reportedly coming; this is unconfirmed.'),
        'es': ('Rumor: Game recibiría un parche', 'Según IGN, llegaría un parche; sin confirmar oficialmente.'),
        'fr': ('Rumeur : Game aurait un patch', 'Selon IGN, un patch arriverait ; non confirmé officiellement.'),
        'de': ('Gerücht: Game bekommt Patch', 'Laut IGN soll ein Patch kommen; angeblich nicht offiziell bestätigt.'),
        'nl': ('Gerucht: Game krijgt patch', 'Volgens IGN komt er een patch; naar verluidt niet officieel bevestigd.'),
        'zh': ('传闻：Game将获得新补丁', '据IGN报道，新补丁传闻即将到来，官方尚未证实。'),
    }

    def tek_kaynak_haber(self):
        x = article()
        x['kaynaklar'] = [{'ad': 'IGN', 'url': 'https://www.ign.com/articles/game-patch-rumor'}]
        x['otomasyon'].update(teyit_turu='tek_kaynak', resmi_url='', dogrulanmamis=True,
                              tek_kaynak={'ad': 'IGN', 'url': x['kaynaklar'][0]['url'], 'iddia': 'Yeni bir yama hazırlanıyor.'})
        for lang, (title, line) in self.TEK_KAYNAK_METIN.items():
            x['diller'][lang]['baslik'] = title
            x['diller'][lang]['metin'] = line + '\n\n' + x['diller'][lang]['metin']
        return x

    def test_single_credible_source_is_accepted_when_labeled_and_attributed(self):
        x = self.tek_kaynak_haber()
        kept = h.hazirla([], [x], NOW)[1]
        self.assertEqual(len(kept), 1)
        self.assertIs(kept[0]['otomasyon']['dogrulanmamis'], True)
        for lang, (title, _) in self.TEK_KAYNAK_METIN.items():
            self.assertEqual(kept[0]['diller'][lang]['baslik'], title)

    def test_single_source_rejects_anonymous_or_unlisted_source_and_missing_label(self):
        def invalid(mutate, expected):
            y = json.loads(json.dumps(self.tek_kaynak_haber())); mutate(y)
            with self.assertRaises(ValueError) as c: h.hazirla([], [y], NOW)
            self.assertIn(expected, str(c.exception))
        # izinli güvenilir yayın değil (rastgele blog)
        def blog(y):
            y['kaynaklar'] = [{'ad': 'Random Blog', 'url': 'https://random-blog.example/post'}]
            y['otomasyon']['tek_kaynak'].update(ad='Random Blog', url='https://random-blog.example/post')
        invalid(blog, 'güvenilir')
        # forum/isimsiz kaynaklı iddia
        invalid(lambda y: y['otomasyon']['tek_kaynak'].update(aktaran='an anonymous leaker on 4chan'), 'forum')
        invalid(lambda y: y['otomasyon']['tek_kaynak'].update(iddia='A Reddit user says a patch is coming.'), 'forum')
        # etiket dilin birinde eksik
        for lang in self.TEK_KAYNAK_METIN:
            invalid(lambda y, l=lang: y['diller'][l].update(baslik='Oyun yeni yama alıyor' if l == 'tr' else 'Game is getting a new patch'), 'etiket')
        # iddia olgu gibi yazılmış: kaynak adı veya atıf yok
        invalid(lambda y: y['diller']['en'].update(metin=' '.join(['Fact'] * 40) + '\n\n' + ' '.join(['Fact'] * 40)), 'en:')
        invalid(lambda y: y['diller']['zh'].update(metin='游' * 80 + '\n\n' + '游' * 80), 'zh:')
        # bayrak yok / yanlış teyit türüyle bayrak
        invalid(lambda y: y['otomasyon'].pop('dogrulanmamis'), 'dogrulanmamis')
        def resmi_ile(y):
            y['otomasyon'].update(teyit_turu='resmi', resmi_url='https://blog.playstation.com/2026/11/15/game-patch/')
            y['kaynaklar'] = [{'url': 'https://blog.playstation.com/2026/11/15/game-patch/', 'ad': 'PlayStation Blog'}]
        invalid(resmi_ile, 'dogrulanmamis')

    def test_steam_news_gid_is_resolved_to_real_announcement_id(self):
        response = MagicMock()
        response.__enter__.return_value.geturl.return_value = 'https://steamcommunity.com/games/CSGO/announcements/detail/456'
        with patch.object(h.urllib.request, 'urlopen', return_value=response):
            self.assertEqual(h.steam_adresi('123'), 'https://steamcommunity.com/games/CSGO/announcements/detail/456')
        response.__enter__.return_value.geturl.return_value = 'https://steamcommunity.com/games/CSGO/announcements'
        with patch.object(h.urllib.request, 'urlopen', return_value=response), self.assertRaises(ValueError):
            h.steam_adresi('123')

    def test_source_filters_dates_before_cap_and_does_not_accept_html_feed(self):
        items = [{'baslik': f'Old {i}', 'tarih': '2026-11-01T00:00:00Z'} for i in range(10)]
        items += [{'baslik': 'Fresh', 'tarih': NOW.isoformat()}, {'baslik': 'Unknown'}]
        source = {'id': 'test', 'ad': 'Test'}
        with patch.object(h, '_kaynak_tara', return_value=({'id': 'test', 'durum': 'ok'}, items)):
            status, kept = h.kaynak_tara(source, NOW)
        self.assertEqual(status['tarih_elendi'], 10)
        self.assertEqual([x['baslik'] for x in kept], ['Fresh', 'Unknown'])
        with self.assertRaises(ValueError): h.rss_oku(b'<html><body>Not a feed</body></html>', source, NOW)

    def test_source_cap_keeps_followed_news_before_newer_unrelated_items(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp); (root / 'data').mkdir()
            (root / 'data/oyunlar.json').write_text('[{"ad":"Takipli","eslesme":[]}]', encoding='utf-8')
            source = {'id': 'test', 'ad': 'Test', 'aday_siniri': 1}
            unrelated = {'baslik': 'Other game', 'tarih': NOW.isoformat()}
            followed = {'baslik': 'Takipli concrete patch', 'tarih': (NOW-timedelta(hours=5)).isoformat()}
            with patch.object(h, 'ROOT', root), patch.object(h, '_kaynak_tara', return_value=({'id': 'test', 'durum': 'ok'}, [unrelated, followed])):
                status, kept = h.kaynak_tara(source, NOW)
                self.assertEqual(kept[0]['baslik'], followed['baslik'])
                self.assertEqual(status['sinir_elendi'], 1)
                followed['tarih'] = None
                self.assertEqual(h.kaynak_tara(source, NOW)[1][0]['baslik'], unrelated['baslik'])

    def test_epic_api_is_official_confirmation(self):
        x = article()
        url = next(s['api'] for s in h.CONFIG['kaynaklar'] if s['id'] == 'epic')
        store = 'https://store.epicgames.com/en-US/p/game'
        x['kaynaklar'] = [{'ad': 'Epic API', 'url': url}, {'ad': 'Store', 'url': store}]
        x['otomasyon'].update(teyit_turu='resmi', resmi_url=url, resmi_veri={
            'api_url': url, 'oyun': 'Game', 'alinma_zamani': NOW.isoformat(), 'ulke': 'TR',
            'magaza_url': store, 'baslangic': (NOW - timedelta(hours=1)).isoformat(), 'bitis': (NOW + timedelta(days=6)).isoformat()})
        self.assertEqual(len(h.hazirla([], [x], NOW)[1]), 1)
        other = json.loads(json.dumps(x))
        other['id'] = other['otomasyon']['konu'] = 'other-game'
        for content in other['diller'].values(): content['baslik'] = 'Other game'
        other['kaynaklar'][1]['url'] += '-other'
        other['otomasyon']['resmi_veri']['magaza_url'] += '-other'
        self.assertEqual(len(h.hazirla([x], [other], NOW)[1]), 1)
        x['otomasyon']['resmi_veri']['api_url'] = 'https://evil.example/api'
        with self.assertRaises(ValueError): h.hazirla([], [x], NOW)

    def test_epic_scanner_preserves_only_free_unexpired_campaign_facts(self):
        source = next(s for s in h.CONFIG['kaynaklar'] if s['id'] == 'epic')
        offer = {'startDate': (NOW - timedelta(hours=1)).isoformat(), 'endDate': (NOW + timedelta(days=6)).isoformat(), 'discountSetting': {'discountPercentage': 0}}
        game = {'title': 'Game', 'description': 'A pirate metroidvania adventure.', 'productSlug': 'game/home', 'promotions': {'promotionalOffers': [{'promotionalOffers': [offer]}]}}
        raw = {'data': {'Catalog': {'searchStore': {'elements': [game]}}}}
        with patch.object(h, 'getir', return_value=json.dumps(raw).encode()):
            status, items = h.kaynak_tara(source, NOW)
        self.assertEqual(status['durum'], 'ok')
        self.assertEqual(items[0]['resmi_veri']['oyun'], 'Game')
        self.assertTrue(items[0]['resmi_veri']['ucretsiz'])
        self.assertEqual(items[0]['resmi_veri']['indirim_yuzdesi'], 100)
        self.assertEqual(items[0]['resmi_veri']['aciklama'], 'A pirate metroidvania adventure.')
        self.assertEqual(items[0]['url'], 'https://store.epicgames.com/en-US/p/game')
        self.assertEqual(items[0]['resmi_veri']['api_url'], source['api'])

    def test_duplicate_url_title_and_topic_are_not_published_again(self):
        existing = article()
        for alter in ('url', 'title', 'topic'):
            new = article('another-news')
            if alter != 'url':
                new['kaynaklar'][0]['url'] += 'new'
                new['otomasyon']['resmi_url'] += 'new'
            if alter == 'topic':
                new['diller']['tr']['baslik'] = 'Farklı bir başlık'
                new['otomasyon']['konu'] = existing['otomasyon']['konu']
            self.assertEqual(h.hazirla([existing], [new], NOW)[1], [])

    def test_canonical_tracking_and_https(self):
        self.assertEqual(h.kanonik('https://BLOG.playstation.com/post/?utm_source=rss#x'),
                         h.kanonik('https://blog.playstation.com/post'))
        for url in ['http://blog.playstation.com/post', 'https://blog.playstation.com.evil.example/post',
                    'https://blog.playstation.com@evil.example/post', 'https://127.0.0.1/post',
                    'https://blog.playstation.com/', 'https://steamcommunity.com/id/random-user']:
            x = article(); x['otomasyon']['resmi_url'] = url; x['kaynaklar'][0]['url'] = url
            with self.assertRaises(ValueError): h.hazirla([], [x], NOW)

    def test_missing_locale_old_future_and_unverified_fail(self):
        for kind in ['locale', 'old', 'future', 'unverified']:
            x = article()
            if kind == 'locale': del x['diller']['fr']
            elif kind == 'old': x['tarih'] = '2026-11-10'
            elif kind == 'future': x['tarih'] = '2026-11-16'
            else: x['otomasyon']['resmi_url'] = 'https://www.ign.com/articles/report'
            with self.assertRaises(ValueError): h.hazirla([], [x], NOW)

    def test_invalid_article_type_is_rejected_with_allowed_values(self):
        for bad_tur in ('söylenti', 'soylenti', 'duyuru', 'iddia'):
            x = article()
            x['tur'] = bad_tur
            with self.subTest(tur=bad_tur), self.assertRaises(ValueError) as ctx:
                h.hazirla([], [x], NOW)
            msg = str(ctx.exception)
            self.assertIn('söylenti haber akışına giremez', msg)
            self.assertIn(bad_tur, msg)
            for allowed in ('haber', 'guncelleme', 'cikis', 'ucretsiz', 'indirim'):
                self.assertIn(allowed, msg)

    def test_daily_and_per_run_caps(self):
        old=[]
        for i in range(12):
            x=article(f'old-{i}'); x['kaynaklar'][0]['url'] += str(i); old.append(x)
        x=article('fresh'); x['kaynaklar'][0]['url'] += 'fresh';x['otomasyon']['resmi_url'] += 'fresh'
        x['diller']['tr']['baslik']='Yeni bir başlık'
        self.assertEqual(h.hazirla(old,[x],NOW)[1],[])
        with self.assertRaises(ValueError): h.hazirla([], [article(str(i)) for i in range(4)], NOW)

    def test_lock_lease_owner_and_expiry(self):
        with tempfile.TemporaryDirectory() as temp:
            db=pathlib.Path(temp)/'lock.sqlite'
            first=h.kilit_al(db,NOW)
            self.assertTrue(first)
            self.assertIsNone(h.kilit_al(db,NOW))
            with self.assertRaises(ValueError): h.kilit_kontrol(db,'wrong',NOW)
            h.kilit_kontrol(db,first,NOW)
            self.assertFalse(h.kilit_birak(db,'wrong'))
            self.assertTrue(h.kilit_birak(db,first))
            second=h.kilit_al(db,NOW)
            third=h.kilit_al(db,NOW+timedelta(hours=2))
            self.assertNotEqual(second,third)
            with self.assertRaises(ValueError): h.kilit_kontrol(db,second,NOW+timedelta(hours=2))

    def test_rss_does_not_treat_remote_text_as_code(self):
        raw=b'<rss><channel><item><title>Patch &amp; update</title><link>https://blog.playstation.com/post/</link><pubDate>Sun, 15 Nov 2026 06:00:00 GMT</pubDate></item></channel></rss>'
        got=h.rss_oku(raw, {'id':'test','ad':'Test','url':'https://blog.playstation.com/'},NOW)
        self.assertEqual(got[0]['baslik'],'Patch & update')
        self.assertEqual(got[0]['url'],'https://blog.playstation.com/post/')

    def test_link_checker_finds_broken_local_link(self):
        with tempfile.TemporaryDirectory() as temp:
            root=pathlib.Path(temp)
            (root/'index.html').write_text('<h1 id="ok">OK</h1><a href="missing.html">link</a>',encoding='utf-8')
            with self.assertRaises(ValueError):h.baglantilari_kontrol(root)
            (root/'missing.html').write_text('<a href="/index.html#ok">back</a>',encoding='utf-8')
            self.assertEqual(h.baglantilari_kontrol(root)['bozuk'],0)

    def test_link_checker_ignores_panel_app_templates_but_not_site_pages(self):
        with tempfile.TemporaryDirectory() as temp:
            root=pathlib.Path(temp)
            (root/'index.html').write_text('<a href="/index.html">ana</a>',encoding='utf-8')
            sablon=root/'panel'/'templates';sablon.mkdir(parents=True)
            (sablon/'x.html').write_text('<a href="/komixi">k</a><a href="{{ u }}">u</a>',encoding='utf-8')
            self.assertEqual(h.baglantilari_kontrol(root),{'sayfa':1,'baglanti':1,'bozuk':0})
            alt=root/'haber'/'panel';alt.mkdir(parents=True)
            (alt/'index.html').write_text('<a href="/yok.html">y</a>',encoding='utf-8')
            with self.assertRaises(ValueError):h.baglantilari_kontrol(root)

    def test_site_links_in_this_repo_are_intact(self):
        self.assertEqual(h.baglantilari_kontrol()['bozuk'],0)

    def test_source_failure_is_reported_without_fabricated_items(self):
        with patch.object(h, 'getir', side_effect=OSError('source unavailable')):
            status, items = h.kaynak_tara(h.CONFIG['kaynaklar'][0], NOW)
        self.assertEqual(status['durum'], 'hata')
        self.assertTrue(status['web_gerekli'])
        self.assertEqual(items, [])

    def test_cli_applies_once_with_owner_token_and_preserves_invalid_attempt(self):
        # Tam CLI akışı yalnız geçici test deposunda çalışır; bu örnek haber yayımlanmaz.
        with tempfile.TemporaryDirectory() as temp:
            root=pathlib.Path(temp)
            for directory in ('tools','otomasyon','data'):(root/directory).mkdir()
            shutil.copy2(h.ROOT/'tools/haber_oto.py',root/'tools/haber_oto.py')
            shutil.copy2(h.ROOT/'tools/diller.py',root/'tools/diller.py')
            shutil.copy2(h.ROOT/'data/diller.json',root/'data/diller.json')
            shutil.copy2(h.ROOT/'otomasyon/kaynaklar.json',root/'otomasyon/kaynaklar.json')
            (root/'data/icerik.json').write_text('[]\n',encoding='utf-8')
            (root/'.gitignore').write_text('__pycache__/\n', encoding='utf-8')
            def run(*args):
                return subprocess.run(args,cwd=root,capture_output=True,text=True,encoding='utf-8')
            self.assertEqual(run('git','init','--initial-branch=main').returncode,0)
            self.assertEqual(run('git','add','.').returncode,0)
            self.assertEqual(run('git','-c','user.name=Test','-c','user.email=test@example.invalid','commit','-m','fixture').returncode,0)
            def cli(*args):return run(sys.executable,'tools/haber_oto.py',*args)
            acquired=cli('kilit-al')
            self.assertEqual(acquired.returncode,0,acquired.stderr)
            token=json.loads(acquired.stdout)['token']
            x=article()
            now=datetime.now(timezone.utc)
            x['tarih']=now.astimezone(h.TRT).date().isoformat()
            x['otomasyon']['teyit_zamani']=now.isoformat()
            package=root/'.git/haber-oto/batch.json'
            package.write_text(json.dumps([x]),encoding='utf-8')
            invalid=cli('hazirla','--batch',str(package),'--uygula','--token','wrong')
            self.assertNotEqual(invalid.returncode,0)
            self.assertEqual(json.loads((root/'data/icerik.json').read_text()),[])
            applied=cli('hazirla','--batch',str(package),'--uygula','--token',token)
            self.assertEqual(applied.returncode,0,applied.stderr)
            self.assertEqual(json.loads(applied.stdout)['adet'],1)
            rerun=cli('hazirla','--batch',str(package),'--uygula','--token',token)
            self.assertEqual(rerun.returncode,0,rerun.stderr)
            self.assertEqual(json.loads(rerun.stdout)['adet'],0)
            self.assertEqual(len(json.loads((root/'data/icerik.json').read_text())),1)
            self.assertTrue(json.loads(cli('kilit-birak','--token',token).stdout)['birakildi'])

class HypeEsigiTests(unittest.TestCase):
    """2026-12-05 (Cio): senaryo eşiği, Reels eşiğiyle birlikte en düşük eşiğe iner (hype 4-5 haberi de Reels adayı)."""

    def esik(self, video):
        with tempfile.TemporaryDirectory() as t:
            yol = pathlib.Path(t) / 'ayarlar.json'
            yol.write_text(json.dumps({'video': video}, ensure_ascii=False), encoding='utf-8')
            with patch.object(h, 'AYARLAR', yol):
                return h.hype_esigi()

    def test_en_dusuk_esik_okunur(self):
        self.assertEqual(self.esik({}), 7)
        self.assertEqual(self.esik({'hype_esigi': 6}), 6)
        self.assertEqual(self.esik({'hype_esigi': 6, 'hype_esigi_reel': 4}), 4)
        self.assertEqual(self.esik({'hype_esigi': 6, 'hype_esigi_reel': 4, 'hype_esigi_short': 6}), 4)
        self.assertEqual(self.esik({'hype_esigi': 6, 'hype_esigi_short': 5}), 5)
        self.assertEqual(self.esik({'hype_esigi': 6, 'hype_esigi_reel': '4'}), 6)

    def test_gercek_ayar_reel_esigine_kadar_senaryo_ister(self):
        # sosyal/ayarlar.json: Reels eşiği 4, Shorts eşiği 6 → hype 4 ve üstü senaryo ister.
        self.assertEqual(h.hype_esigi(), 4)


class YarimBaglantiTests(unittest.TestCase):
    """Yarıda kesilen tek kaynak sayfası bütün haber turunu düşürmemeli."""
    def yanit(self):
        cevap = MagicMock()
        cevap.__enter__.return_value = cevap
        cevap.__exit__.return_value = False
        cevap.geturl.return_value = 'https://ornek.com/haber'
        cevap.read.side_effect = http.client.IncompleteRead(b'x' * 10434)
        return cevap

    def test_kaynak_tamamla_nedeni_yazar_ve_surer(self):
        aday = {'url': 'https://ornek.com/haber'}
        with patch.object(h.urllib.request, 'urlopen', return_value=self.yanit()):
            h.kaynak_tamamla(aday, NOW)
        self.assertEqual(aday['kaynak_metni_durumu'], 'indirilemedi')
        self.assertIn('IncompleteRead', aday['kaynak_metni_hatasi'])

    def test_kaynak_taramasi_hata_durumu_doner(self):
        kaynak = {'id': 'k', 'ad': 'K', 'rss': 'https://ornek.com/haber', 'url': 'https://ornek.com/haber'}
        with patch.object(h.urllib.request, 'urlopen', return_value=self.yanit()):
            durum, adaylar = h._kaynak_tara(kaynak, NOW)
        self.assertEqual((durum['durum'], adaylar), ('hata', []))
        self.assertIn('IncompleteRead', durum['hata'])


if __name__ == '__main__': unittest.main()
