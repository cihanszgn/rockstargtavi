"""Çok modelli haber ekibi (Cio, 2026-12-22): yönetici Opus, araştırma/yazım Neon, Sol, Sonnet. Ağ ve model yok."""
import json
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import haber_hatti as h  # noqa: E402

OPUS, SONNET, SOL, NEON = 'claude-opus-5-6', 'claude-sonnet-5-6', 'gpt-6.1-sol', 'gemini-4-neon'
NVIDIA_VL = 'nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b'
ACIK_VL = 'opencode/nemotron-3.5-super-vl-free'
MAKALE = 'r6-siege-operation-vital-signal-duyuruldu-2026-11-15'


def sunucu():
    return h.oku(ROOT / 'otomasyon/modeller-sunucu.json')


def giris(rol, ad):
    return dict(next(s for s in sunucu()[rol] if s['ad'] == ad), rol=rol)


def karar(kind='onay', oid='a', **ek):
    return json.dumps({'kararlar': [dict({'id': oid, 'karar': kind, 'neden': 'gerekçe', 'hype': 3}, **ek)]})


DUZELTME = [{'alan': 'metin', 'dil': 'tr', 'yanlis': 'eski', 'dogru': 'yeni'}]


class Taban(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = pathlib.Path(temp.name)
        self.root, self.home = base / 'repo', base / 'home'
        (self.root / 'data').mkdir(parents=True)
        (self.root / 'video/senaryo').mkdir(parents=True)
        (self.home / '.claude').mkdir(parents=True)
        (self.home / '.claude/.credentials.json').write_text('{}', encoding='utf-8')
        (self.home / '.codex').mkdir()
        (self.home / '.codex/auth.json').write_text('{}', encoding='utf-8')
        (self.root / 'data/icerik.json').write_text('[]\n', encoding='utf-8')
        (self.root / 'data/oyunlar.json').write_text('[]\n', encoding='utf-8')
        for args in [('init', '--initial-branch=main'), ('config', 'user.name', 'T'),
                     ('config', 'user.email', 't@example.invalid'), ('add', '.'), ('commit', '-m', 'fixture')]:
            subprocess.run(['git', *args], cwd=self.root, check=True, capture_output=True)
        for p in (patch.object(h.pathlib.Path, 'home', return_value=self.home),
                  patch.object(h, 'YENIDEN_DENEME_BEKLEME_SANIYE', 0)):
            p.start()
            self.addCleanup(p.stop)
        self.hat = h.Hat(self.root, deneme=True, config=sunucu())
        self.sayac = self.hat.state / 'abonelik-sayac.json'
        self.agy_girisli = True

    def surec(self, cevap):
        """Sahte süreç: git gerçek, agy giriş denetimi ayara göre, diğer her çağrı `cevap`."""
        gercek = h.calistir

        def sahte(argv, cwd, timeout, **kwargs):
            if argv[0] == 'git':
                return gercek(argv, cwd, timeout, **kwargs)
            if argv[:2] == ['agy', 'login']:
                if not self.agy_girisli:
                    raise RuntimeError('agy (1): Error: not signed in')
                return 'signed in'
            return cevap(argv, cwd, timeout, **kwargs)
        return patch.object(h, 'calistir', side_effect=sahte)


class AyarTests(Taban):
    def test_chains_and_caps(self):
        c = sunucu()
        adlar = {rol: [s['ad'] for s in c[rol]] for rol in ('eleme', 'arastirma', 'yazar', 'denetci')}
        self.assertEqual(adlar, {'eleme': [NEON, SOL, SONNET, NVIDIA_VL, ACIK_VL], 'arastirma': [SOL, SONNET],
                                 'yazar': [NEON, SOL, SONNET], 'denetci': [OPUS, SOL, NEON]})
        tavan = {(rol, s['ad']): s['gunluk_cagri_tavani'] for rol in adlar for s in c[rol] if s.get('abonelik_onay')}
        self.assertEqual(tavan, {('denetci', OPUS): 40, ('denetci', SOL): 60, ('denetci', NEON): 60,
                                 ('yazar', SONNET): 30, ('yazar', SOL): 60, ('yazar', NEON): 60,
                                 ('eleme', SONNET): 24, ('eleme', SOL): 60, ('eleme', NEON): 60,
                                 ('arastirma', SONNET): 12, ('arastirma', SOL): 60})
        self.assertNotIn('ultra', json.dumps(c))
        for rol in adlar:
            for spec in c[rol]:
                self.assertLessEqual(spec['zaman_asimi'], h.ASAMA_EN_FAZLA_SANIYE[rol], (rol, spec['ad']))

    def test_every_subscription_entry_is_allowed_only_in_its_own_role(self):
        c = sunucu()
        for rol in ('eleme', 'arastirma', 'yazar', 'denetci'):
            for spec in c[rol]:
                self.assertFalse(self.hat.ucretsiz_disi(spec, rol), (rol, spec['ad']))
        self.assertTrue(self.hat.ucretsiz_disi(giris('denetci', OPUS), 'yazar'))
        self.assertTrue(self.hat.ucretsiz_disi(giris('yazar', SONNET), 'denetci'))
        self.assertTrue(self.hat.ucretsiz_disi(giris('yazar', NEON), 'arastirma'))
        self.assertTrue(self.hat.ucretsiz_disi(giris('yazar', NEON), None))

    def test_exemption_checks_approval_and_isolation_flags(self):
        for rol, ad in (('yazar', SONNET), ('yazar', SOL), ('yazar', NEON), ('denetci', OPUS)):
            spec = giris(rol, ad)
            for degisik in (dict(spec, abonelik_onay='Cio'), dict(spec, komut=[*spec['komut'], '--dangerously-skip-permissions']),
                            dict(spec, komut=spec['komut'][:-2]), dict(spec, model='claude-fable-5-2'), dict(spec, tur='nvidia')):
                self.assertTrue(self.hat.ucretsiz_disi(degisik, rol), (rol, ad, degisik['komut']))
        spec = giris('yazar', SONNET)
        komut = list(spec['komut'])
        komut[komut.index('--tools') + 1] = 'Bash'
        self.assertTrue(self.hat.ucretsiz_disi(dict(spec, komut=komut), 'yazar'))

    def test_gpt_62_is_denied_even_outside_the_free_chain(self):
        self.hat.config = {}
        for ad in ('gpt-6.2-sol', 'gpt-6.2-astra'):
            spec = {'ad': 'x', 'model': ad, 'tur': 'codex', 'abonelik_onay': 'Cio 2026-12-22',
                    'komut': ['codex', '-a', 'never', 'exec', '--model', ad]}
            self.assertTrue(self.hat.ucretsiz_disi(spec, 'yazar'), ad)


class SaglayiciTests(Taban):
    def test_sonnet_writer_has_the_auditor_isolation_and_research_gets_only_web(self):
        gorulen = []

        def cevap(argv, cwd, timeout, **kwargs):
            gorulen.append(argv)
            return json.dumps({'type': 'result', 'is_error': False, 'result': '{}'})

        with self.surec(cevap):
            self.hat.model(giris('yazar', SONNET), 'p')
            self.hat.model(giris('arastirma', SONNET), 'p')
        yazar, ara = gorulen
        self.assertEqual(yazar[yazar.index('--tools') + 1], '')
        for bayrak in ('--safe-mode', '--strict-mcp-config', '--disable-slash-commands', '--no-session-persistence', '--no-chrome'):
            self.assertIn(bayrak, yazar)
        self.assertNotIn('--allowedTools', yazar)
        self.assertEqual(ara[ara.index('--tools') + 1], 'WebSearch,WebFetch')
        self.assertIn('WebSearch', ara[ara.index('--allowedTools') + 1].split(','))

    def test_codex_web_search_only_for_research(self):
        gorulen = []
        yanit = '{"type":"item.completed","item":{"type":"agent_message","text":"{}"}}\n{"type":"turn.completed"}'

        def cevap(argv, cwd, timeout, **kwargs):
            gorulen.append(argv)
            self.assertNotIn('OPENAI_API_KEY', kwargs['env'])
            return yanit

        with patch.dict('os.environ', {'OPENAI_API_KEY': 'x'}), self.surec(cevap):
            for rol in ('yazar', 'denetci', 'eleme', 'arastirma'):
                self.hat.model(giris(rol, SOL), 'p')
        self.assertEqual([next(a for a in argv if a.startswith('web_search=')) for argv in gorulen],
                         ['web_search="disabled"'] * 3 + ['web_search="live"'])

    def test_codex_expired_login_and_usage_limit(self):
        for metin, sinif in (('Your access token could not be refreshed. Please log out and sign in again.', h.SaglayiciYok),
                             ('You have hit your usage limit. Try again later.', RuntimeError)):
            hata = RuntimeError('codex (1): kuyruk')
            hata.stdout, hata.stderr = json.dumps({'type': 'error', 'message': metin}), ''

            def cevap(argv, cwd, timeout, **kwargs):
                raise hata

            with self.surec(cevap), self.assertRaises(sinif) as yakalanan:
                self.hat.model(giris('yazar', SOL), 'p')
            if sinif is RuntimeError:
                self.assertEqual(h.kota_suresi(str(yakalanan.exception)), 3600)
            # Aynı olay çıkış kodu 0 ile gelirse de aynı sınıfa düşer.
            with self.surec(lambda *a, **k: hata.stdout), self.assertRaises(sinif):
                self.hat.model(giris('yazar', SOL), 'p')

    def test_antigravity_call_is_isolated_and_reads_the_prompt_from_stdin(self):
        def cevap(argv, cwd, timeout, *, env=None, stdin=None):
            self.assertEqual(argv[:5], ['agy', '--model', NEON, '--effort', 'medium'])
            for bayrak in ('--no-server', '--sandbox', '--disable-slash-commands'):
                self.assertIn(bayrak, argv)
            for bayrak, deger in (('--input-format', 'stream-json'), ('--output-format', 'stream-json')):
                self.assertEqual(argv[argv.index(bayrak) + 1], deger)
            self.assertNotIn('--dangerously-skip-permissions', argv)
            ayar = h.oku(pathlib.Path(argv[argv.index('--settings') + 1]))
            for kural in ('command(*)', 'unsandboxed(*)', 'read_file(*)', 'write_file(*)', 'read_url(*)', 'execute_url(*)', 'mcp(*)'):
                self.assertIn(kural, ayar['permissions']['deny'])
            self.assertIs(ayar['useG1Credits'], False)
            self.assertNotEqual(pathlib.Path(cwd), self.root)
            self.assertNotIn('GEMINI_API_KEY', env)
            self.assertNotIn('NVIDIA_API_KEY', env)
            self.assertEqual(json.loads(stdin), {'event': 'user', 'message': {'content': 'istem\nmetni'}})
            self.assertTrue(stdin.endswith('\n'))
            return ('{"event":"init","init":{}}\n'
                    '{"event":"result","result":{"status":"SUCCESS","response":"{\\"ok\\":1}"}}\n')

        with patch.dict('os.environ', {'GEMINI_API_KEY': 'x', 'NVIDIA_API_KEY': 'y'}), self.surec(cevap):
            self.assertEqual(self.hat.model(giris('yazar', NEON), 'istem\nmetni'), '{"ok":1}')

    def test_antigravity_output_errors_are_classified(self):
        def zarf(hata):
            return json.dumps({'event': 'result', 'result': {'status': 'ERROR', 'response': '', 'error': hata}})

        with self.assertRaises(h.SaglayiciYok):
            h.agy_cikti(zarf('authentication failed or timed out'))
        with self.assertRaises(RuntimeError) as kota:
            h.agy_cikti(zarf('RESOURCE_EXHAUSTED: quota exceeded'))
        self.assertEqual(h.kota_suresi(str(kota.exception)), 3600)
        for ham in ('', 'düz metin', json.dumps({'event': 'init'}), zarf('boom')):
            with self.assertRaises(RuntimeError):
                h.agy_cikti(ham)
        # `--output-format json` zarfı da okunur.
        self.assertEqual(h.agy_cikti('{"status":"SUCCESS","response":"x"}'), 'x')

    def test_antigravity_not_signed_in_does_not_reserve_a_call(self):
        self.agy_girisli = False
        with self.surec(lambda *a, **k: self.fail('model çağrılmamalı')):
            self.assertIsNone(self.hat.zincir('yazar', [giris('yazar', NEON)], 'p', lambda x: x))
        self.assertFalse(self.sayac.exists())
        self.assertIn('oturum', self.hat.sonuc['modeller'][-1]['atlandi'])


class SayacTests(Taban):
    def test_legacy_flat_counter_becomes_the_opus_auditor_entry(self):
        gun = datetime.now(timezone.utc).date().isoformat()
        h.oto.json_yaz(self.sayac, {'gun': gun, 'sayi': 39})
        self.assertIsNone(self.hat.abonelik_hakki(giris('denetci', OPUS)))
        self.assertIn('tavanı', self.hat.abonelik_hakki(giris('denetci', OPUS)))
        self.assertIsNone(self.hat.abonelik_hakki(giris('yazar', SONNET)))
        self.assertEqual(h.oku(self.sayac), {'gun': gun, 'sayilar': {f'denetci/{OPUS}': 40, f'yazar/{SONNET}': 1}})

    def test_roles_have_separate_caps(self):
        for _ in range(12):
            self.assertIsNone(self.hat.abonelik_hakki(giris('arastirma', SONNET)))
        self.assertIsNotNone(self.hat.abonelik_hakki(giris('arastirma', SONNET)))
        self.assertIsNone(self.hat.abonelik_hakki(giris('yazar', SONNET)))

    def test_malformed_new_counter_fails_closed(self):
        gun = datetime.now(timezone.utc).date().isoformat()
        for veri in ({'gun': gun, 'sayilar': []}, {'gun': gun, 'sayilar': {'x': -1}}, {'gun': gun, 'sayilar': {'x': '1'}}):
            h.oto.json_yaz(self.sayac, veri)
            self.assertIn('bozuk', self.hat.abonelik_hakki(giris('yazar', SONNET)))
            self.assertEqual(h.oku(self.sayac), veri)

    def test_expired_login_gives_the_reserved_call_back(self):
        def cevap(argv, cwd, timeout, **kwargs):
            raise RuntimeError('codex (1): Your access token could not be refreshed. Please log out and sign in again.')

        with self.surec(cevap):
            self.assertIsNone(self.hat.zincir('yazar', [giris('yazar', SOL)], 'p', lambda x: x))
        self.assertEqual(h.oku(self.sayac)['sayilar'][f'yazar/{SOL}'], 0)


class ElemeTests(Taban):
    def test_big_models_get_one_batch_of_36_headlines(self):
        adaylar = [{'baslik': f'Oyun{i} surum {i}.0 guncellemesi yayinlandi kelime{i}', 'url': f'https://example.org/{i}'}
                   for i in range(40)]
        boylar = []

        def model(spec, prompt):
            parca = json.loads(prompt.split('\nADAYLAR:')[1])
            boylar.append((spec['ad'], len(parca)))
            return json.dumps({'kararlar': [{'aday_id': x['aday_id'], 'karar': 'al', 'hype': 5, 'neden': 'yeni'} for x in parca]})

        with patch.object(self.hat, 'model', side_effect=model), patch.object(self.hat, 'giris_kontrol'):
            self.hat.ele(adaylar)
        self.assertEqual(boylar, [(NEON, 36), (NEON, 4)])


class YoneticiTests(Taban):
    def denetle(self, cevaplar, yazarlar=(SONNET,), **ek):
        self.hat.haber_yazarlar = {'a': set(yazarlar)}
        self.hat.haber_yazar_aile = {'a': 'claude'}
        self.cagrilar = []

        def model(spec, prompt):
            self.cagrilar.append((spec['rol'], spec['ad']))
            value = cevaplar[spec['ad']]
            value = value.pop(0) if isinstance(value, list) else value
            if isinstance(value, Exception):
                raise value
            return value

        with patch.object(self.hat, 'model', side_effect=model), patch.object(self.hat, 'giris_kontrol'), \
                patch.object(self.hat, 'prompt', return_value='audit'):
            return self.hat.denetle([{'id': 'a', 'otomasyon': {'hype': 3}}], **ek)

    def test_opus_is_first_whatever_the_health_history_says(self):
        for _ in range(5):
            self.hat.saglik.kaydet({'ad': OPUS}, 'invalid JSON', 90, 'denetci')
            self.hat.saglik.kaydet({'ad': SOL}, 'ok', 1, 'denetci')
        self.hat.config['saglik_siralama'] = True
        self.assertTrue(self.denetle({OPUS: karar()}))
        self.assertEqual(self.cagrilar, [('denetci', OPUS)])

    def test_sonnet_article_is_managed_by_opus_and_recorded(self):
        self.assertTrue(self.denetle({OPUS: karar()}))
        self.assertTrue(self.hat.sonuc['denetci_ayni_aile'])

    def test_no_author_ever_audits_the_article(self):
        yok = RuntimeError('Claude 529 overloaded')
        self.assertEqual(self.denetle({OPUS: [yok, yok]}, yazarlar=(SOL, NEON)), [])
        self.assertEqual({ad for _, ad in self.cagrilar}, {OPUS})

    def test_backup_auditor_order_is_sol_then_neon(self):
        yok = RuntimeError('API 529 overloaded')
        self.assertTrue(self.denetle({OPUS: [yok, yok], SOL: [yok, yok], NEON: karar()}, yazarlar=(SONNET,)))
        self.assertEqual([ad for _, ad in self.cagrilar], [OPUS, OPUS, SOL, SOL, NEON])


class DuzeltTests(Taban):
    def setUp(self):
        super().setUp()
        now = datetime(2026, 11, 16, 14, tzinfo=timezone.utc)
        article = next(x for x in h.oku(ROOT / 'data/icerik.json') if x['id'] == MAKALE)
        for lang, content in article['diller'].items():
            metin = ' '.join(content['metin'].split())
            ayirac = '。' if lang == 'zh' else '. '
            content['metin'] = metin.replace(ayirac, ayirac.rstrip() + '\n\n', 1)
            content['etiketler'] = ['#RainbowSixSiege', '#Ubisoft', '#PC']
        article.setdefault('otomasyon', {}).update(hype=3, konu=MAKALE, teyit_turu='resmi',
            resmi_url=next(s['url'] for s in article['kaynaklar'] if h.oto.resmi(s['url'])),
            teyit_zamani=now.isoformat(), oyuncuya_fayda='Oyuncular yeni sezonun değişikliklerini öğrenir.')
        self.article = article
        self.aday = {'baslik': 'Rainbow Six Siege Operation Vital Signal', 'url': article['otomasyon']['resmi_url'],
                     'kaynak': 'x', 'tarih': now.isoformat(),
                     'kaynak_metni': json.dumps(article['diller'], ensure_ascii=False) + ' PC' * 200}
        self.validate = lambda xs: h.oto.hazirla([], xs, now=now, senaryo_klasoru=self.root / 'video/senaryo')[1]
        self.yazim = json.dumps({'durum': 'yazildi', 'haber': article, 'senaryolar': None})

    def isle(self, cevaplar):
        self.cagrilar, self.istemler = [], []

        def model(spec, prompt):
            self.cagrilar.append((spec['rol'], spec['ad']))
            self.istemler.append(prompt)
            value = cevaplar[spec['rol']].pop(0)
            if isinstance(value, Exception):
                raise value
            return value

        with patch.object(self.hat, 'model', side_effect=model), patch.object(self.hat, 'giris_kontrol'), \
                patch.object(self.hat, 'prompt', return_value='ISTEM'), \
                patch.object(self.hat, 'paket_kontrol', side_effect=self.validate) as self.paket:
            yazilan = self.hat.yaz(self.aday)
            self.assertIsNotNone(yazilan, self.hat.sonuc)
            return self.hat.denetle([yazilan])

    def test_one_correction_by_the_same_writer_then_second_audit(self):
        sonuc = self.isle({'yazar': [self.yazim, self.yazim], 'denetci': [
            karar('duzelt', MAKALE, duzeltmeler=DUZELTME), karar('onay', MAKALE)]})
        self.assertEqual([x['id'] for x in sonuc], [MAKALE])
        self.assertEqual(self.cagrilar, [('yazar', NEON), ('denetci', OPUS), ('yazar', NEON), ('denetci', OPUS)])
        self.assertIn('"yanlis": "eski"', self.istemler[2])
        self.assertEqual(self.paket.call_count, 2)  # düzeltilen haber tam paket doğrulamasından yeniden geçer

    def test_second_duzelt_is_a_rejection_without_asking_a_backup_auditor(self):
        sonuc = self.isle({'yazar': [self.yazim, self.yazim], 'denetci': [
            karar('duzelt', MAKALE, duzeltmeler=DUZELTME), karar('duzelt', MAKALE, duzeltmeler=DUZELTME)]})
        self.assertEqual(sonuc, [])
        self.assertEqual(len(self.cagrilar), 4)
        self.assertEqual(h.oku(self.hat.state / 'denetim.json')[0]['karar'], 'ret')

    def test_next_writer_corrects_when_the_first_fails_and_cannot_audit(self):
        sonuc = self.isle({'yazar': [self.yazim, RuntimeError('API 529 overloaded'), self.yazim], 'denetci': [
            karar('duzelt', MAKALE, duzeltmeler=DUZELTME), karar('onay', MAKALE)]})
        self.assertEqual([x['id'] for x in sonuc], [MAKALE])
        self.assertEqual([ad for rol, ad in self.cagrilar if rol == 'yazar'], [NEON, NEON, SOL])
        self.assertEqual(self.hat.haber_yazarlar[MAKALE], {NEON, SOL})

    def test_failed_correction_rejects_and_restores_the_draft_scenarios(self):
        taslak = self.root / f'video/senaryo/{MAKALE}-tr.json'
        with patch.object(h.oto, 'senaryo_onar', side_effect=lambda s, a, lang: (s, [])), \
                patch.object(h.oto, 'senaryo_dosyasi_denetle', return_value=[]):
            yazim = json.dumps({'durum': 'yazildi', 'haber': self.article, 'senaryolar': {'tr': {'sahneler': []}}})
            bozuk = json.dumps({'durum': 'atla', 'neden': 'düzeltemedim'})
            sonuc = self.isle({'yazar': [yazim, bozuk, bozuk, bozuk], 'denetci': [
                karar('duzelt', MAKALE, duzeltmeler=DUZELTME)]})
        self.assertEqual(sonuc, [])
        self.assertEqual(h.oku(taslak), {'sahneler': []})
        self.assertIn('düzeltme', self.hat.sonuc['atlanan'][-1]['neden'])

    def test_correction_rewrites_existing_scenario_files(self):
        with patch.object(h.oto, 'senaryo_onar', side_effect=lambda s, a, lang: (s, [])), \
                patch.object(h.oto, 'senaryo_dosyasi_denetle', return_value=[]):
            yaz = lambda n: json.dumps({'durum': 'yazildi', 'haber': self.article, 'senaryolar': {'tr': {'n': n}}})
            sonuc = self.isle({'yazar': [yaz(1), yaz(2)], 'denetci': [
                karar('duzelt', MAKALE, duzeltmeler=DUZELTME), karar('onay', MAKALE)]})
        self.assertTrue(sonuc)
        self.assertEqual(h.oku(self.root / f'video/senaryo/{MAKALE}-tr.json'), {'n': 2})

    def test_duzelt_without_concrete_corrections_is_invalid(self):
        sonuc = self.isle({'yazar': [self.yazim], 'denetci': [
            karar('duzelt', MAKALE), karar('duzelt', MAKALE, duzeltmeler=[]), karar('onay', MAKALE)]})
        self.assertTrue(sonuc)
        self.assertEqual([ad for rol, ad in self.cagrilar if rol == 'denetci'], [OPUS, OPUS, SOL])


class ArastirmaTests(Taban):
    RESMI = 'https://www.rockstargames.com/newswire/article/abc123/summer-heist-update'
    SAYFA = (b'<html><body><nav><a href="https://store.steampowered.com/app/1/menu">m</a></nav><article><p>'
             b'Summer heist update arrives. <a href="https://www.rockstargames.com/newswire/article/abc123/summer-heist-update">'
             b'official post</a> <a href="https://evil.example/x">x</a></p></article></body></html>')

    def aday(self, **ek):
        return dict({'baslik': 'GTA Online summer heist update arrives', 'url': 'https://www.ign.com/articles/summer-heist',
                     'kaynak': 'ign', 'kaynak_metni': ''}, **ek)

    def sahte_getir(self, url, izinli=None):
        self.istek.append(url)
        return url, b'<article><p>Summer heist update arrives in GTA Online with new vehicles.</p></article>'

    def test_official_links_are_read_from_the_article_body_only(self):
        self.assertEqual(h.oto.resmi_baglantilar(self.SAYFA.decode(), 'https://www.ign.com/a'), [self.RESMI])

    def test_page_link_is_used_without_any_model_call(self):
        self.istek = []
        aday = self.aday(resmi_baglantilar=[self.RESMI])
        with patch.object(h.oto, 'getir_guvenli', side_effect=self.sahte_getir), patch.object(self.hat, 'model') as model:
            self.hat.arastir(aday)
        model.assert_not_called()
        self.assertEqual(aday['resmi_url'], self.RESMI)
        self.assertIn('new vehicles', aday['ilgili_kaynaklar'][-1]['kaynak_metni'])
        self.assertEqual(aday['ilgili_kaynaklar'][-1]['kaynak_metni_url'], self.RESMI)

    def test_model_returns_urls_only_and_disallowed_ones_are_never_fetched(self):
        self.istek = []
        cevap = json.dumps({'urls': ['http://www.rockstargames.com/newswire/article/x', 'https://169.254.169.254/latest',
                                     self.RESMI]})
        aday = self.aday()
        with patch.object(h.oto, 'getir_guvenli', side_effect=self.sahte_getir), \
                patch.object(self.hat, 'model', return_value=cevap), patch.object(self.hat, 'giris_kontrol'):
            self.hat.arastir(aday)
        self.assertEqual(self.istek, [self.RESMI])
        self.assertEqual(aday['resmi_url'], self.RESMI)

    def test_at_most_two_research_calls_per_run(self):
        self.istek = []
        with patch.object(self.hat, 'model', return_value='{"urls":[]}') as model, patch.object(self.hat, 'giris_kontrol'):
            for i in range(4):
                self.hat.arastir(self.aday(url=f'https://www.ign.com/articles/{i}'))
        self.assertEqual(model.call_count, 2)

    def test_claims_from_the_model_are_not_accepted(self):
        with self.assertRaises(ValueError):
            h.arastirma_sema({'urls': [], 'bilgi': 'fiyat 70 dolar'})

    def test_unrelated_official_page_is_not_attached(self):
        aday = self.aday(resmi_baglantilar=[self.RESMI], baslik='Completely different zebra tournament schedule')
        self.istek = []
        with patch.object(h.oto, 'getir_guvenli', side_effect=self.sahte_getir), \
                patch.object(self.hat, 'model', return_value='{"urls":[]}'), patch.object(self.hat, 'giris_kontrol'):
            self.hat.arastir(aday)
        self.assertNotIn('resmi_url', aday)

    def test_redirects_are_checked_before_they_are_followed(self):
        self.assertTrue(h.oto.izinli_kaynak(self.RESMI))
        for kotu in ('http://www.rockstargames.com/newswire/article/x', 'https://evil.example/x', 'https://127.0.0.1/x'):
            self.assertFalse(h.oto.izinli_kaynak(kotu), kotu)
        yonlendirici = h.oto.IzinliYonlendirme(h.oto.izinli_kaynak)
        with self.assertRaises(ValueError):
            yonlendirici.redirect_request(None, None, 302, 'Found', {}, 'https://evil.example/x')

    def test_private_addresses_are_refused(self):
        with patch.object(h.oto.socket, 'getaddrinfo', return_value=[(2, 1, 6, '', ('10.0.0.5', 443))]):
            with self.assertRaises(ValueError):
                h.oto.getir_guvenli(self.RESMI)


class PanelTests(Taban):
    def test_panel_override_cannot_replace_the_free_chain(self):
        (self.root / 'otomasyon').mkdir()
        h.oto.json_yaz(self.root / 'otomasyon/modeller-sunucu.json', sunucu())
        h.oto.json_yaz(self.root / 'otomasyon/panel-modeller.json', {'haber': {'denetci': ['gpt-6.3-astra']}, 'klip': {}})
        hat = h.Hat(self.root, deneme=True, modeller='otomasyon/modeller-sunucu.json')
        self.assertEqual([s['ad'] for s in hat.config['denetci']], [OPUS, SOL, NEON])
        self.assertIn('panel', hat.sonuc['panel_yok_sayildi'])


class SureTests(Taban):
    def test_reserve_holds_audit_correction_and_second_audit(self):
        c = sunucu()
        denetim = max(self.hat.cagri_suresi('denetci', s) for s in c['denetci'])
        yazim = max(self.hat.cagri_suresi('yazar', s) for s in c['yazar'])
        self.assertEqual((yazim, denetim), (180, 100))
        self.assertGreaterEqual(c['denetim_rezervi'], denetim + yazim + denetim + 3 * 10)
        kalan = c['tur_saniye'] - c['yayin_rezervi'] - c['eleme_butcesi'] - c['denetim_rezervi']
        self.assertGreaterEqual(kalan, 2 * yazim)

    def test_new_article_does_not_start_without_room_for_the_whole_cycle(self):
        with patch.object(self.hat, 'model_butcesi', return_value=sunucu()['denetim_rezervi'] + 179):
            self.assertFalse(self.hat.yazar_sigar())
        with patch.object(self.hat, 'model_butcesi', return_value=sunucu()['denetim_rezervi'] + 181):
            self.assertTrue(self.hat.yazar_sigar())


class GirisUyariTests(Taban):
    def uyari(self, durum, onceki=None, now=None):
        return [(a, d, m) for a, d, m in h.izleme_karari(None, None, now or time.time(), 6, onceki or {}, durum)]

    def test_alarm_only_for_a_provider_that_worked_and_is_out_for_a_day(self):
        now = time.time()
        iso = lambda saat: datetime.fromtimestamp(now - saat * 3600, timezone.utc).isoformat()
        cikmis = {'calisti': iso(48), 'cikis': iso(25), 'son_hata': iso(1)}
        sonuc = self.uyari({'codex': cikmis}, now=now)
        self.assertEqual([(a, d) for a, d, _ in sonuc], [('giris-codex', 'yok')])
        self.assertIn('ssh -t oracle cio-ekip-giris', sonuc[0][2])
        self.assertEqual(self.uyari({'codex': cikmis}, {'giris-codex': 'yok'}, now), [])
        self.assertEqual(self.uyari({'codex': dict(cikmis, cikis=iso(23))}, now=now), [])
        self.assertEqual(self.uyari({'antigravity': {'cikis': iso(90), 'son_hata': iso(1)}}, now=now), [])
        duzeldi = self.uyari({'codex': {'calisti': iso(0), 'cikis': None}}, {'giris-codex': 'yok'}, now)
        self.assertEqual([(a, d) for a, d, _ in duzeldi], [('giris-codex', 'ok')])

    def test_state_is_recorded_from_real_calls(self):
        self.hat.giris_durumu('codex', True)
        self.hat.giris_durumu('codex', False)
        ilk = h.oku(self.hat.state / 'saglayici-durum.json')['codex']
        self.hat.giris_durumu('codex', False)
        sonra = h.oku(self.hat.state / 'saglayici-durum.json')['codex']
        self.assertEqual(ilk['cikis'], sonra['cikis'])
        self.assertTrue(sonra['calisti'])
        self.hat.giris_durumu('codex', True)
        self.assertIsNone(h.oku(self.hat.state / 'saglayici-durum.json')['codex']['cikis'])
        self.assertEqual(h.saglayici_durumu(self.root)['codex']['cikis'], None)


if __name__ == '__main__':
    unittest.main()
