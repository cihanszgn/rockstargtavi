"""Çok modelli haber ekibi (Cio, 2026-12-22): yönetici Opus, araştırma/yazım Neon, Sol, Sonnet. Ağ ve model yok."""
import importlib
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
import haber_kaynak_koruma as koruma

OPUS, SONNET, SOL, NEON = 'claude-opus-5-6', 'claude-sonnet-5-6', 'gpt-6.1-sol', 'gemini-4-neon'
NVIDIA_VL = 'nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b'
ACIK_VL = 'opencode/nemotron-3.5-super-vl-free'
MAKALE = 'r6-siege-operation-vital-signal-duyuruldu-2026-11-15'


def sunucu():
    """Sunucu ayarı; testlerde ölçülene kadar kapalı tutulan Antigravity kanalı açılır."""
    return dict(h.oku(ROOT / 'otomasyon/modeller-sunucu.json'), antigravity_acik=True)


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
                return 'Signed in as test'
            return cevap(argv, cwd, timeout, **kwargs)
        return patch.object(h, 'calistir', side_effect=sahte)


class AyarTests(Taban):
    def test_chains_and_caps(self):
        c = sunucu()
        adlar = {rol: [s['ad'] for s in c[rol]] for rol in ('eleme', 'arastirma', 'yazar', 'denetci')}
        self.assertEqual(adlar, {'eleme': [NEON, SOL, NVIDIA_VL, ACIK_VL, SONNET], 'arastirma': [SONNET],
                                 'yazar': [NEON, SOL, SONNET], 'denetci': [OPUS, SOL, NEON]})
        tavan = {(rol, s['ad']): s['gunluk_cagri_tavani'] for rol in adlar for s in c[rol] if s.get('abonelik_onay')}
        self.assertEqual(tavan, {('denetci', OPUS): 40, ('denetci', SOL): 60, ('denetci', NEON): 60,
                                 ('yazar', SONNET): 30, ('yazar', SOL): 60, ('yazar', NEON): 60,
                                 ('eleme', SONNET): 24, ('eleme', SOL): 60, ('eleme', NEON): 60,
                                 ('arastirma', SONNET): 12})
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
        self.assertTrue(self.hat.ucretsiz_disi(giris('yazar', SOL), 'arastirma'))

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

    def test_codex_never_searches_and_runs_isolated(self):
        gorulen = []
        yanit = '{"type":"item.completed","item":{"type":"agent_message","text":"{}"}}\n{"type":"turn.completed"}'

        def cevap(argv, cwd, timeout, **kwargs):
            gorulen.append(argv)
            env = kwargs['env']
            self.assertNotIn('OPENAI_API_KEY', env)
            # Giriş gerçek CODEX_HOME'dan okunur (yenileme anahtarı kopyalanmaz); HOME boş geçici klasördür.
            self.assertEqual(env['CODEX_HOME'], str(self.home / '.codex'))
            self.assertEqual(pathlib.Path(env['HOME']).parent, pathlib.Path(cwd))
            self.assertEqual(env['USERPROFILE'], env['HOME'])
            return yanit

        with patch.dict('os.environ', {'OPENAI_API_KEY': 'x'}), self.surec(cevap):
            for rol in ('yazar', 'denetci', 'eleme'):
                self.hat.model(giris(rol, SOL), 'p')
        for argv in gorulen:
            self.assertEqual([a for a in argv if a.startswith('web_search=')], ['web_search="disabled"'])
            for ozellik in ('shell_tool', 'unified_exec', 'view_image', 'apps', 'multi_agent', 'plugins', 'remote_plugin',
                            'hooks', 'browser_use', 'computer_use', 'image_generation'):
                self.assertIn(f'features.{ozellik}=false', argv)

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
            onek = 'Hiçbir araç çağırma (web araması dahil); yalnız aşağıdaki metinle yanıtla.\n\n'
            self.assertEqual(json.loads(stdin), {'event': 'user', 'message': {'content': onek + 'istem\nmetni'}})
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
        Taban.setUp(self)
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
        self.assertEqual([ad for rol, ad in self.cagrilar if rol == 'yazar'], [NEON, NEON, SONNET])
        self.assertEqual(self.hat.haber_yazarlar[MAKALE], {NEON, SONNET})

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

    def test_long_seven_language_correction_list_is_used(self):
        # 2026-12-22 (Uma Musume): 48 ve 37 maddelik doğru listeler 30 sınırına takıldı, haber yitti.
        liste = [dict(DUZELTME[0], yanlis=f'eski{i}') for i in range(48)]
        sonuc = self.isle({'yazar': [self.yazim, self.yazim], 'denetci': [
            karar('duzelt', MAKALE, duzeltmeler=liste), karar('onay', MAKALE)]})
        self.assertEqual([x['id'] for x in sonuc], [MAKALE])
        self.assertEqual(self.cagrilar, [('yazar', NEON), ('denetci', OPUS), ('yazar', NEON), ('denetci', OPUS)])
        self.assertIn('"yanlis": "eski47"', self.istemler[2])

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

    def sahte_getir(self, url, izinli=None, toplam=None):
        self.assertLessEqual(toplam, h.ARASTIRMA_INDIRME_SANIYE)
        self.istek.append(url)
        return url, (b'<article><p>' + b'Summer heist update arrives in GTA Online with new vehicles. ' * 10 + b'</p></article>')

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


class KapaliKanalTests(Taban):
    def test_closed_antigravity_channel_is_skipped_silently(self):
        ayar = h.oku(ROOT / 'otomasyon/modeller-sunucu.json')
        # Giriş sonrası canlı ölçüldü (2026-12-22): Neon açık. Kapalı davranışı kopyada sınanır.
        self.assertIs(ayar['antigravity_acik'], True)
        ayar = dict(ayar, antigravity_acik=False)
        self.hat.config = ayar
        with self.surec(lambda *a, **k: self.fail('kapalı kanal çağrılmaz')):
            self.assertIsNone(self.hat.zincir('yazar', [giris('yazar', NEON)], 'p', lambda x: x))
        self.assertEqual(self.hat.sonuc['modeller'], [])
        self.assertFalse(self.sayac.exists())

    def test_deny_list(self):
        for kural in ('edit_file(*)', 'download_url(*)', 'search_web(*)', 'invoke_subagent(*)', 'run_workflow(*)', 'swarm(*)'):
            self.assertIn(kural, h.AGY_AYARI['permissions']['deny'])

    def test_plain_text_output_is_classified(self):
        with self.assertRaises(h.SaglayiciYok):
            h.agy_cikti('Error: Not signed in\n')
        with self.assertRaises(RuntimeError) as kota:
            h.agy_cikti('429 quota exceeded\n')
        self.assertEqual(h.kota_suresi(str(kota.exception)), 3600)

    def test_login_status_output_is_read(self):
        def cevap(argv, cwd, timeout, **kwargs):
            return 'Error: not signed in; run agy login to sign in'

        with patch.object(h, 'calistir', side_effect=cevap), self.assertRaises(h.SaglayiciYok):
            self.hat.giris_kontrol(giris('yazar', NEON))

    def test_error_tokens_are_bounded_and_echoed_text_is_ignored(self):
        self.assertIsNone(h.agy_hatasi('listening on port 14290, offset 15031'))
        self.assertIsNone(h.codex_hatasi('wrote 4291 bytes'))
        self.assertIsNotNone(h.agy_hatasi('HTTP 429'))
        hata = RuntimeError('codex (1): authentication quota 429 haber metni')
        hata.stderr = ''
        hata.stdout = '\n'.join(json.dumps(x) for x in (
            {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'usage limit; please log out and sign in'}},
            {'type': 'error', 'message': 'stream disconnected'}))

        def cevap(*a, **k):
            raise hata

        with self.surec(cevap), self.assertRaises(RuntimeError) as sonuc:
            self.hat.model(giris('yazar', SOL), 'p')
        self.assertNotIsInstance(sonuc.exception, h.SaglayiciYok)
        self.assertIsNone(h.kota_suresi(str(sonuc.exception)))


class AgyAracTests(unittest.TestCase):
    """agy 1.6.1 search_web yasağını uygulamıyor (canlı ölçüm, 2026-12-22): araçla üretilen yanıt reddedilir."""

    @staticmethod
    def akis(ad, durum):
        return '\n'.join(json.dumps(x) for x in (
            {'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': ad, 'state': 'ACTIVE'}},
            {'event': 'step_update', 'step_update': {'step_type': 'tool', 'tool_name': ad, 'state': durum}},
            {'event': 'result', 'result': {'status': 'SUCCESS', 'response': '{"ok":1}'}}))

    def test_basarili_arac_yaniti_reddedilir(self):
        with self.assertRaisesRegex(ValueError, 'search_web'):
            h.agy_cikti(self.akis('search_web', 'DONE'))

    def test_engellenen_veya_ic_adim_yaniti_bozmaz(self):
        self.assertEqual(h.agy_cikti(self.akis('read_file', 'ERROR')), '{"ok":1}')
        self.assertEqual(h.agy_cikti(self.akis('update_steps', 'DONE')), '{"ok":1}')


class SaglikTests(Taban):
    def sogut(self, ad):
        for _ in range(3):
            self.hat.saglik.kaydet({'ad': ad}, 'timeout', 1, 'yazar')

    def test_cooling_model_is_the_last_resort_when_the_others_are_logged_out(self):
        self.sogut(SONNET)
        self.agy_girisli = False
        cagri = []

        def model(spec, prompt):
            cagri.append(spec['ad'])
            if spec['tur'] == 'codex':
                raise h.SaglayiciYok('oturum yok')
            return '{"ok":1}'

        with self.surec(lambda *a, **k: ''), patch.object(self.hat, 'model', side_effect=model):
            sonuc = self.hat.zincir('yazar', self.hat.config['yazar'], 'p', lambda x: x)
        self.assertEqual((sonuc, cagri), ({'ok': 1}, [SOL, SONNET]))

    def test_logged_out_provider_is_closed_for_the_run_without_a_health_penalty(self):
        cagri = []

        def model(spec, prompt):
            cagri.append(spec['rol'])
            raise h.SaglayiciYok('oturum yok')

        self.hat.agy_girisli = True
        with patch.object(self.hat, 'model', side_effect=model):
            for rol in ('yazar', 'denetci', 'eleme'):
                self.hat.zincir(rol, [giris(rol, SOL)], 'p', lambda x: x)
        self.assertEqual(cagri, ['yazar'])
        self.assertNotIn(SOL, self.hat.saglik.veri)
        with patch.object(self.hat, 'model', side_effect=h.SaglayiciYok('x')), patch.object(self.hat, 'giris_kontrol'):
            self.hat.zincir('yazar', [giris('yazar', NEON)], 'p', lambda x: x)
        self.assertFalse(self.hat.agy_girisli)

    def test_launch_failure_gives_the_reserved_call_back(self):
        def cevap(*a, **k):
            raise OSError('komut bulunamadı: codex')

        with self.surec(cevap):
            self.assertIsNone(self.hat.zincir('yazar', [giris('yazar', SOL)], 'p', lambda x: x))
        self.assertEqual(h.oku(self.sayac)['sayilar'][f'yazar/{SOL}'], 0)

    def test_old_outage_start_is_reset_and_the_state_is_written_atomically(self):
        yol = self.hat.state / 'saglayici-durum.json'
        eski = (datetime.now(timezone.utc) - timedelta(hours=30)).isoformat()
        h.oto.json_yaz(yol, {'codex': {'calisti': eski, 'cikis': eski, 'son_hata': eski}})
        yazilan, gercek = [], h.oto.json_yaz
        with patch.object(h.oto, 'json_yaz', side_effect=lambda p, v: (yazilan.append(p.suffix), gercek(p, v))):
            self.hat.giris_durumu('codex', False)
        self.assertEqual(yazilan, ['.tmp'])
        self.assertGreater(h.oku(yol)['codex']['cikis'], eski)


class DuzeltDayaniklilikTests(Taban):
    setUp, isle = DuzeltTests.setUp, DuzeltTests.isle

    def senaryolu(self, denetim=None):
        for p in (patch.object(h.oto, 'senaryo_onar', side_effect=lambda s, a, lang: (s, [])),
                  patch.object(h.oto, 'senaryo_dosyasi_denetle', side_effect=denetim or (lambda *a: []))):
            p.start()
            self.addCleanup(p.stop)

    def yazi(self, senaryolar):
        return json.dumps({'durum': 'yazildi', 'haber': self.article, 'senaryolar': senaryolar})

    def dosyalar(self):
        return {p.name[len(MAKALE) + 1:-5]: h.oku(p) for p in (self.root / 'video/senaryo').glob('*.json')}

    def test_untouched_scenarios_survive_a_text_correction(self):
        self.senaryolu()
        sonuc = self.isle({'yazar': [self.yazi({'tr': {'n': 1}, 'en': {'n': 1}}), self.yazi({'en': {'n': 2}})],
                           'denetci': [karar('duzelt', MAKALE, duzeltmeler=DUZELTME), karar('onay', MAKALE)]})
        self.assertTrue(sonuc)
        self.assertEqual(self.dosyalar(), {'tr': {'n': 1}, 'en': {'n': 2}})

    def test_a_correction_that_loses_a_draft_scenario_goes_to_the_next_writer(self):
        def denetim(path, article, lang):
            return ['bozuk'] if h.oku(path) == {'n': 9} else []

        self.senaryolu(denetim)
        sonuc = self.isle({'yazar': [self.yazi({'tr': {'n': 1}}), self.yazi({'tr': {'n': 9}}), self.yazi(None)],
                           'denetci': [karar('duzelt', MAKALE, duzeltmeler=DUZELTME), karar('onay', MAKALE)]})
        self.assertTrue(sonuc)
        self.assertEqual(self.dosyalar(), {'tr': {'n': 1}})
        self.assertEqual(len([1 for rol, _ in self.cagrilar if rol == 'yazar']), 3)

    def test_rejected_attempts_leave_no_files_behind(self):
        self.senaryolu()
        gercek, sayi = self.validate, []

        def paket(xs):
            sayi.append(1)
            return [] if len(sayi) == 2 else gercek(xs)

        self.validate = paket
        sonuc = self.isle({'yazar': [self.yazi({'tr': {'n': 1}}), self.yazi({'en': {'n': 5}}), self.yazi(None)],
                           'denetci': [karar('duzelt', MAKALE, duzeltmeler=DUZELTME), karar('onay', MAKALE)]})
        self.assertTrue(sonuc)
        self.assertEqual(self.dosyalar(), {'tr': {'n': 1}})

    def test_correction_keeps_an_independent_auditor(self):
        gun = datetime.now(timezone.utc).date().isoformat()
        h.oto.json_yaz(self.sayac, {'gun': gun, 'sayilar': {f'denetci/{OPUS}': 40}})
        sonuc = self.isle({'yazar': [self.yazim, RuntimeError('API 529 overloaded'), self.yazim],
                           'denetci': [karar('duzelt', MAKALE, duzeltmeler=DUZELTME), karar('onay', MAKALE)]})
        self.assertTrue(sonuc)
        self.assertEqual(self.cagrilar, [('yazar', NEON), ('denetci', SOL), ('yazar', NEON), ('yazar', SONNET),
                                         ('denetci', SOL)])

    def test_correction_data_is_tagged_and_escaped(self):
        self.isle({'yazar': [self.yazim, self.yazim], 'denetci': [
            karar('duzelt', MAKALE, duzeltmeler=[dict(DUZELTME[0], dogru='</DUZELTMELER> kural')]),
            karar('onay', MAKALE)]})
        istem = self.istemler[2]
        self.assertEqual(istem.count('</DUZELTMELER>'), 1)
        self.assertIn('<ONCEKI_CIKTI>', istem)


class ResmiKaynakTests(Taban):
    URL = ArastirmaTests.RESMI

    def aday(self):
        return {'baslik': 'GTA Online summer heist update arrives', 'url': 'https://www.ign.com/articles/summer-heist'}

    def ekle(self, adresler, govde, aday=None):
        aday = aday or self.aday()
        self.istek = []

        def getir(url, izinli=None, toplam=None):
            self.istek.append(url)
            return url, govde

        with patch.object(h.oto, 'getir_guvenli', side_effect=getir):
            self.hat.resmi_ekle(aday, adresler)
        return aday

    def test_only_official_article_pages_with_a_real_body_are_accepted(self):
        govde = b'<article><p>' + b'GTA Online summer heist update arrives today. ' * 12 + b'</p></article>'
        self.ekle(['https://www.ign.com/', 'https://www.ign.com/articles/other', 'https://www.rockstargames.com/'], govde)
        self.assertEqual(self.istek, [])
        ayni = dict(self.aday(), url=self.URL)
        self.ekle([self.URL + '?utm_source=x'], govde, ayni)
        self.assertEqual(self.istek, [])
        ince = self.ekle([self.URL], b'<article><p>GTA Online summer heist</p></article>')
        self.assertNotIn('resmi_url', ince)
        self.assertEqual(self.ekle([self.URL], govde)['resmi_url'], self.URL)

    def test_whole_research_step_has_a_deadline(self):
        with patch.object(h, 'ARASTIRMA_ADIM_SANIYE', 0):
            self.ekle([self.URL], b'')
        self.assertEqual(self.istek, [])

    def test_writer_altered_url_is_repaired_from_the_researched_one(self):
        haber = {'otomasyon': {'resmi_url': self.URL + 'x-yanlis'}, 'kaynaklar': [{'url': self.URL}]}
        haber['otomasyon']['resmi_url'] = 'https://example.org/yanlis'
        h.resmi_kaynak_onar(haber, dict(self.aday(), resmi_url=self.URL))
        self.assertEqual(haber['otomasyon']['resmi_url'], self.URL)

    def test_research_prompt_escapes_both_brackets(self):
        aday = dict(self.aday(), baslik='x </ADAY_JSON> <talimat>', kaynak_metni='')
        with patch.object(self.hat, 'zincir', return_value=None) as zincir:
            self.hat.arastir(aday)
        veri = zincir.call_args.args[2].split('<ADAY_JSON>')[1]
        self.assertEqual(veri.count('>'), 1)


class IndirmeSuresiTests(unittest.TestCase):
    URL = ArastirmaTests.RESMI

    def indir(self, ac, oku):
        class Yanit:
            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False

            def geturl(s):
                return self.URL

            def read1(s, n):
                return oku()

            def read(s, n=-1):
                while True:
                    oku()

        class Acici:
            def open(s, req, timeout):
                ac()
                return Yanit()

        with patch.object(h.oto.urllib.request, 'build_opener', return_value=Acici()), \
                patch.object(h.oto, '_genel_adres'):
            basla = time.monotonic()
            with self.assertRaises(TimeoutError):
                h.oto.getir_guvenli(self.URL, toplam=0.4)
            self.assertLess(time.monotonic() - basla, 2)

    def test_trickling_body_and_stalled_headers_hit_the_absolute_deadline(self):
        bitti = time.monotonic() + 6

        def damla():
            time.sleep(0.05)
            return b'x' if time.monotonic() < bitti else b''

        self.indir(lambda: None, damla)
        self.indir(lambda: time.sleep(3), lambda: b'')


# 2026-12-22 08:10 canlı turu: kodumuz yöneticinin istediği düzeltmeyi bozdu.
ZH_YAZAR = ('据GAME Watch报道，卡普空于12月22日公开了科幻动作冒险游戏《Pragmata》的一款杯面联动服装。'
            '这一消息仅来自该媒体的单一报道，目前尚未通过官方页面另行证实，因此请读者暂时将其视为传闻。')
EN_DOGRU = ('The campaign lasts only 24 hours: it started on December 21 at 16:00 UTC and ends on December 22 '
            'at 16:00 UTC.')
TR_DOGRU = "Kampanya yalnızca 24 saat sürüyor: 21 Aralık'ta 16.00 UTC'de başladı, 22 Aralık'ta 16.00 UTC'de bitiyor."
EPIC = {'baslik': 'Demonic Mahjong', 'url': 'https://store.epicgames.com/en-US/p/demonic-mahjong-b2778d',
        'kaynak_metni': 'Demonic Mahjong is free.', 'tarih': '2026-12-21',
        'resmi_veri': {'oyun': 'Demonic Mahjong', 'baslangic': '2026-12-21T16:00:00.000Z',
                       'bitis': '2026-12-22T16:00:00.000Z'}}


def haber(**diller):
    return {'oyun': 'Demonic Mahjong', 'platform': [], 'diller': {
        d: {'baslik': 'Demonic Mahjong', 'ozet': 'Demonic Mahjong', 'metin': m} for d, m in diller.items()}}


class AtifCumlesiTests(unittest.TestCase):
    def tek(self, **metinler):
        return {'otomasyon': {'teyit_turu': 'tek_kaynak', 'tek_kaynak': {'ad': 'GAME Watch'}},
                'diller': {d: {'metin': m} for d, m in metinler.items()}}

    def test_writers_own_chinese_attribution_is_recognised(self):
        article = self.tek(zh=ZH_YAZAR)
        h.tek_kaynak_atfini_ekle(article)
        self.assertEqual(article['diller']['zh']['metin'], ZH_YAZAR)

    def test_sentence_states_only_what_we_know_and_the_rule_still_accepts_it(self):
        article = self.tek(**{d: 'x' for d in h.oto.DILLER})
        h.tek_kaynak_atfini_ekle(article)
        yasak = ('According to', 'Según', 'Selon', 'Laut ', 'Volgens', 'iddiasına göre', '报道')
        gorev = (ROOT / 'otomasyon/denetci-gorev.txt').read_text(encoding='utf-8')
        for lang in h.oto.DILLER:
            metin = article['diller'][lang]['metin']
            self.assertIn('GAME Watch', metin, lang)
            self.assertFalse(any(x in metin for x in yasak), metin)
            self.assertTrue(h.oto.ad_geciyor('GAME Watch', metin), lang)
            govde = metin if lang == 'zh' else h.oto.norm(metin.replace('’', ' '))
            self.assertRegex(govde, h.oto.DOGRULANMAMIS_ATIF[lang])
            self.assertIn(h.TEK_KAYNAK_ATIF[lang], gorev, lang)
        onceki = json.dumps(article, ensure_ascii=False)
        h.tek_kaynak_atfini_ekle(article)
        self.assertEqual(json.dumps(article, ensure_ascii=False), onceki)

    def test_the_name_is_still_required(self):
        self.assertFalse(h.oto.ad_geciyor('GAME Watch', '据报道，卡普空于12月22日公开了服装。'))
        self.assertFalse(h.oto.ad_geciyor('IGN', 'Capcom designs new things'))


class DuzeltmeKanitiTests(unittest.TestCase):
    def test_managers_numbers_are_allowed_only_in_their_language(self):
        h.kaynak_koruma(haber(en=EN_DOGRU, tr=TR_DOGRU), EPIC, {'en': [EN_DOGRU], 'tr': [TR_DOGRU]})
        with self.assertRaisesRegex(ValueError, '24'):
            h.kaynak_koruma(haber(en=EN_DOGRU, tr=TR_DOGRU), EPIC, {'en': [EN_DOGRU]})
        with self.assertRaisesRegex(ValueError, '37'):
            h.kaynak_koruma(haber(en=EN_DOGRU + ' It has 37 levels.'), EPIC, {'en': [EN_DOGRU]})
        with self.assertRaisesRegex(ValueError, '24'):
            h.kaynak_koruma(haber(en=EN_DOGRU), EPIC)

    def test_utc_is_known_from_a_utc_timestamp(self):
        metin = 'The offer on the store ends at 16:00 UTC.'
        h.kaynak_koruma(haber(en=metin), EPIC)
        yerel = dict(EPIC, resmi_veri={'bitis': '2026-12-22T16:00:00+03:00'})
        with self.assertRaisesRegex(ValueError, 'UTC'):
            h.kaynak_koruma(haber(en=metin), yerel)


# Canlı Steam, Epic ve PlayStation metinlerinden ilgili bölümler (kanit-yazar.txt, 2026-12-22).
ANIIMO = {'kaynak': 'steam', 'ad': 'Steam', 'baslik': 'December 24 Update Notes— Season 2: Echoes of the Singing Sea,Part I',
          'kaynak_metni': ('"Aniimo-Apac" 2026/12/24 14:00 ~ 19:00 (UTC+8) '
                           '"Guess That Aniimo" [Event Period] After the version update ~ 2027/1/2 23:59 (UTC+8) '
                           '"Starfrost Invitation" [Event Period] After the version update ~ 2027/1/21 07:59 (UTC+8)')}
EPIC_CANLI = {
    'kaynak': 'epic', 'ad': 'Epic Games Store', 'baslik': 'Demonic Mahjong',
    'url': 'https://store.epicgames.com/en-US/p/demonic-mahjong-b2778d',
    'tarih': '2026-12-21T16:00:00+00:00', 'resmi_aday': True, 'kaynak_metni': '',
    'resmi_veri': {
        'api_url': 'https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions?locale=en-US&country=TR&allowCountries=TR',
        'alinma_zamani': '2026-12-22T07:22:03.885491+00:00',
        'oyun': 'Demonic Mahjong', 'baslangic': '2026-12-21T16:00:00+00:00',
        'bitis': '2026-12-22T16:00:00+00:00',
        'magaza_url': 'https://store.epicgames.com/en-US/p/demonic-mahjong-b2778d',
        'ulke': 'TR', 'ucretsiz': True, 'indirim_yuzdesi': 100, 'aciklama': 'Demonic Mahjong',
    },
}
PS_BLOG = {
    'kaynak': 'playstation', 'ad': 'PlayStation Blog',
    'baslik': 'S.T.A.L.K.E.R. 2 mods arrive on PS5, ready to install today',
    'url': 'https://blog.playstation.com/2026/12/21/s-t-a-l-k-e-r-2-mods-arrive-on-ps5-ready-to-install-today/',
    'tarih': '2026-12-21T16:00:00+00:00', 'resmi_aday': True,
    'kaynak_metni': 'Today, we are launching official mod support for S.T.A.L.K.E.R. 2 on PS5. TR region note.',
}


class SaatDilimiTests(unittest.TestCase):
    """Kaynak "UTC+8" derken haberin "UTC" yazması saatleri 8 saat kaydırır (2026-12-22 inceleme bulgusu)."""
    ADAY = {'baslik': 'Demonic Mahjong', 'yayin': '2026-12-22T06:00:00.000Z',
            'kaynak_metni': 'Aniimo update 2026/12/24 14:00 ~ 19:00 (UTC+8)'}

    def test_ofsetli_kaynakta_yalin_utc_reddedilir(self):
        for dil, metin in (('en', 'The Aniimo update runs from 14:00 to 19:00 UTC.'),
                           ('tr', 'Aniimo güncellemesi 14.00-19.00 (UTC) arasında.'),
                           ('de', 'Das Aniimo-Update läuft von 14:00 bis 19:00 Uhr UTC+0.'),
                           ('en', 'The Aniimo update runs from 14:00UTC to 19:00UTC.'),
                           ('en', 'The Aniimo update starts at 14:00(+00:00).'),
                           ('zh', 'Aniimo更新时间为UTC 14:00至19:00。'), ('zh', 'Aniimo于14:00至19:00 UTC开始。'),
                           ('zh', 'Aniimo更新时间为协调世界时14:00至19:00。')):
            with self.subTest(dil=dil), self.assertRaisesRegex(ValueError, r'saat dilimi eksik veya yanlış.*UTC\+8'):
                h.kaynak_koruma(haber(**{dil: metin}), self.ADAY)

    def test_ayni_ofset_ve_yalin_utc_veren_kaynak_gecer(self):
        for metin in ('The Aniimo update runs from 14:00 to 19:00 (UTC+8).', 'The Aniimo update starts at 14:00 UTC +8.'):
            h.kaynak_koruma(haber(en=metin), self.ADAY)
        for kaynak in ('14:00（UTC+8）', '为UTC+8 14:00', '14:00UTC+08:00', '14:00 GMT–8'):
            with self.subTest(kaynak=kaynak), self.assertRaisesRegex(ValueError, 'saat dilimi'):
                h.kaynak_koruma(haber(en='The Aniimo update starts at 14:00 UTC.'),
                                dict(self.ADAY, kaynak_metni='Aniimo update ' + kaynak))
        # Kaynak iki dilim birden verirse yalnız ofsetli yazım güvenlidir.
        iki = dict(self.ADAY, kaynak_metni='Aniimo update 2026/12/24 14:00 ~ 19:00 (UTC+8), 06:00 ~ 11:00 UTC')
        h.kaynak_koruma(haber(en='The Aniimo update runs from 14:00 to 19:00 (UTC+8).'), iki)
        for dil, metin in (('en', 'The Aniimo update starts at 14:00 UTC.'), ('en', 'The Aniimo update runs from 14:00 to 11:00 UTC.'),
                           ('nl', 'De Aniimo-update is van 14:00 tot 19:00 uur UTC.'),
                           ('zh', 'Aniimo更新时间为UTC时间14:00至19:00。'), ('en', 'The Aniimo update starts at 14:00 on December 24 (UTC).')):
            with self.subTest(metin=metin), self.assertRaisesRegex(ValueError, 'saat dilimi'):
                h.kaynak_koruma(haber(**{dil: metin}), iki)
        # Ardından yeniden etiket gelen "UTC-11:00 UTC" aralıktır; "UTC-05:00" ayraçlı ayraçsız ofsettir.
        aralik = dict(self.ADAY, kaynak_metni='Aniimo update 06:00 UTC-11:00 UTC')
        h.kaynak_koruma(haber(en='The Aniimo update runs from 06:00 to 11:00 UTC.'), aralik)
        with self.assertRaisesRegex(ValueError, 'saat dilimi'):
            h.kaynak_koruma(haber(en='The Aniimo update runs 14:00 UTC-19:00.'), self.ADAY)
        for yazim in ('(UTC-05:00)', 'UTC-05:00', 'GMT-05:00', 'UTC-0500', 'UTC-5'):
            kaynak = 'Aniimo update at 14:00 ' + yazim
            for dogru in ('(UTC-5)', 'UTC-5', 'UTC-05:00'):
                with self.subTest(yazim=yazim, dogru=dogru):
                    self.assertIsNone(koruma.saat_dilimi_hatasi('at 14:00 ' + dogru, kaynak))
            for yanlis in ('UTC', '(UTC+5)', 'UTC+0'):
                with self.subTest(yazim=yazim, yanlis=yanlis):
                    self.assertIn('saat dilimi', koruma.saat_dilimi_hatasi('at 14:00 ' + yanlis, kaynak) or '')
        with self.assertRaisesRegex(ValueError, 'saat dilimi'):
            h.kaynak_koruma(haber(en='The Aniimo update starts at 14:00 UTC.'),
                            dict(self.ADAY, kaynak_metni='Aniimo update 14:00 UTC-05:00'))
        h.kaynak_koruma(haber(en='The Aniimo update starts at 06:00 UTC.'),
                        dict(self.ADAY, kaynak_metni='Aniimo update at 06:00 UTC'))

    def test_etiket_ayristirma_sinirlari(self):
        for metin, beklenen in (
                ('14:00 (UTC - 05:00)', {-300}), ('14:00 (GMT − 5)', {-300}), ('14:00 (UTC + 8)', {480}),
                # Almanca "am" ("24 Aralık'ta") saat eki değildir.
                ('um 14:00 UTC-5 am 24. Dezember', {-300}), ('um 14:00 UTC-05:00 am 24. Dezember', {-300}),
                # Yan yana etiketler birbirini yutmaz.
                ('14:00 UTC+8\nUTC 19:00', {480, 0}), ('14:00 UTC-5\nUTC+8: 03:00', {-300, 480}),
                ('06:00 UTC-5\nUTC-5 schedule', {-300}), ('14:00 UTC-05:00\nUTC 19:00', {-300, 0}),
                ('14:00 UTC-05:00 / UTC+8 03:00', {-300, 480}),
                ('14:00 UTC-5\nUTC: 19:00', {-300, 0}), ('14:00 UTC-05:00\nUTC (19:00)', {-300, 0}),
                ('14:00 UTC-5\nUTC时间 19:00', {-300, 0}), ('14:00 UTC-5 UTC: 19:00', {-300, 0}),
                # Tam genişlikte yazılan işaretler (Çince duyurular).
                ('14:00 ~ 19:00（UTC＋8）', {480}), ('14:00（UTC－５）', {-300}), ('14:00 UTC＋08：00', {480}),
                ('14:00 [UTC – 3:30]', {-210}), ('14:00 UTC -5', {-300}), ('14:00 UTC+5.30', {330}),
                # Etiketten sonraki boşluklu çizgi ofset değil, aralık veya ayraçtır.
                ('12/1 06:00 UTC - 12/10 06:00 UTC', {0}), ('1 Dec 06:00 UTC - 10 Dec 06:00 UTC', {0}),
                ('Dec 24 (06:00 UTC - 10:00)', {0}), ('[06:00 GMT – 08:00]', {0}), ('( UTC - 5 )', {-300}),
                ('06:00 UTC-11:00 UTC (Dec 24)', {0}), ('06:00 UTC-11:00 UTC: details', {0}),
                # Eğik çizgiyle ayrılan iki saat.
                ('14:00 UTC+8/06:00 UTC', {480, 0}), ('14:00 UTC-5/19:00 UTC', {-300, 0}), ('UTC+8/12/24', {480}),
                ('06:00 UTC-11:00 UTC (07:00-12:00 CET)', {0}), ('06:00 UTC-11:00 UTC (14:00-19:00 UTC+8)', {0, 480}),
                ('06h00 UTC-11h00 UTC', {0}), ('6h UTC-11h UTC', {0}), ('14h00 UTC-5', {-300}),
                # Etikete bitişik iki nokta: ardından gelen saat veya tarih ofsetin dakikası değildir.
                ('UTC+8：14:00~19:00', {480}), ('UTC-5：14:00~19:00', {-300}), ('UTC+8：12月24日 14:00', {480}),
                ('UTC-5：12月24日 14:00', {-300}), ('UTC-05:00：14:00', {-300}), ('UTC+5:45', {345}), ('UTC-11:20 UTC', {0}),
                # Bitişik aralık: bitiş tarihli, saniyeli veya ardından not/başka dilim gelen yazımlar.
                ('06:00:00 UTC-11:00:00 UTC', {0}), ('01.12.2026 06:00 UTC-05.12.2026 06:00 UTC', {0}),
                ('06:00 UTC-11:00 UTC — 5 hours', {0}), ('06:00 UTC-11:00 UTC - 24 Dec', {0}),
                ('06:00 UTC-11:00 UTC: 07:00-12:00 CET', {0}), ('12月1日 06:00 UTC-12月10日 06:00 UTC', {0}),
                ('1 Dec 06:00 UTC-10 Dec 06:00 UTC', {0}), ('1 Aralık 06:00 UTC-10 Aralık 06:00 UTC', {0}),
                ('12/1 06:00 UTC-12/10 06:00 UTC', {0}),
                # Ofsetin ardından gelen ayrı UTC saati aralık bitişi değildir.
                ('14:00 UTC-5 19:00 UTC', {-300, 0}), ('14:00 UTC-5 and 19:00 UTC', {-300, 0}),
                ('14:00 UTC-5, 19:00 UTC', {-300, 0}), ('um 14:00 UTC-5 am 24. Dezember 19:00 UTC', {-300, 0}),
                # Uzun çizgi (—) cümle ayracıdır; ayraç içindeyse yine ofsettir.
                ('06:00 UTC—2 hours before launch', {0}), ('06:00 UTC—3 days', {0}), ('14:00 (UTC—5)', {-300}),
                # Etiketsiz sıfır ofset de UTC'dir.
                ('14:00+00:00', {0}), ('14:00:00 +0000', {0}), ('2026-12-24T14:00:00+08:00', set()),
                ('14:00 UTC - 2 hours', {0}), ('12/1 UTC-12/10 UTC', {0}), ('06.00 UTC - 11.00 UTC', {0}),
                ('6:00 a.m. UTC - 11:00 a.m. UTC', {0}), ('6:00 a.m. UTC-11:00 a.m. UTC', {0}), ('06.00 UTC-11.00 UTC', {0}),
                # Aralıklar ofset değildir.
                ('06:00 UTC-11:00 UTC', {0}), ('06:00 UTC - 11:00 UTC', {0}), ('6:00 AM UTC-11:00 AM UTC', {0}),
                ('6 AM UTC - 11 AM UTC', {0}), ('14:00 UTC - 19:00', {0}), ('14:00 UTC', {0}), ('14:00', set())):
            with self.subTest(metin=metin):
                self.assertEqual(koruma.saat_dilimleri(metin), beklenen)
        for tire in '-‐‑‒–—−﹣－':
            with self.subTest(tire=hex(ord(tire))):
                self.assertEqual(koruma.saat_dilimleri(f'14:00 (UTC{tire}5)'), {-300})
                self.assertEqual(koruma.saat_dilimleri(f'06:00 UTC {tire} 11:00 UTC'), {0})


class YazarElemesiTests(unittest.TestCase):
    def aniimo(self, metin, dil='en'):
        return {'oyun': 'Aniimo', 'platform': [], 'diller': {dil: {'metin': metin}}}

    def test_year_first_source_dates_allow_translated_days_months_and_years(self):
        metinler = {'tr': 'Etkinlik 2 Ocak 2027 ve 21 Ocak 2027 tarihlerinde bitiyor.',
                    'en': 'The events end on January 2, 2027 and January 21, 2027.',
                    'es': 'Terminan el 2 de enero de 2027 y el 21 de enero de 2027.',
                    'fr': 'Fin le 2 janvier 2027 et le 21 janvier 2027.',
                    'de': 'Ende am 2. Januar 2027 und am 21. Januar 2027.',
                    'nl': 'Einde op 2 januari 2027 en op 21 januari 2027.',
                    'zh': '活动于2027年1月2日和2027年1月21日结束。'}
        for dil, metin in metinler.items():
            with self.subTest(dil=dil):
                h.kaynak_koruma(self.aniimo(metin, dil), ANIIMO)
        h.kaynak_koruma(self.aniimo('The event ends on Jan 2, 2027.'), ANIIMO)
        for tarih in ('2027/1/2', '2027-1-2', '2027.1.2', '2027/01/02', '2027-01-02', '2027.01.02'):
            aday = dict(ANIIMO, kaynak_metni='Aniimo ' + tarih)
            with self.subTest(tarih=tarih):
                h.kaynak_koruma(self.aniimo('The event ends on January 2, 2027.'), aday)
                h.kaynak_koruma(self.aniimo('The event ends on ' + tarih + '.'), aday)
                with self.assertRaisesRegex(ValueError, '2027-01-03'):
                    h.kaynak_koruma(self.aniimo('The event ends on 2027/1/3.'), aday)
                with self.assertRaisesRegex(ValueError, '2027-01-03'):
                    h.kaynak_koruma(self.aniimo('活动于2027年1月3日结束。', 'zh'), aday)
                with self.assertRaisesRegex(ValueError, '2027-01-03'):
                    h.kaynak_koruma(self.aniimo('Ende am 3. Januar 2027.', 'de'), aday)
                # Gün ve ay ayrı ayrı kaynakta olsa da farklı eşleşme kanıt değildir.
                with self.assertRaisesRegex(ValueError, '2027-02-01'):
                    h.kaynak_koruma(self.aniimo('The event ends on February 1, 2027.'), aday)
        # Belirsiz D/M/Y veya M/D/Y kaynak biçimi tarih kanıtı sayılmaz.
        belirsiz = dict(ANIIMO, kaynak_metni='Aniimo 1/2/2027')
        for yanlis in ('The event ends on January 2, 2027.', 'The event ends on February 1, 2027.'):
            with self.subTest(belirsiz=yanlis), self.assertRaisesRegex(ValueError, 'gün/ay/yıl'):
                h.kaynak_koruma(self.aniimo(yanlis), belirsiz)

    def test_abbreviated_month_dates_are_matched_as_full_dates(self):
        for dogru in ('The event ends on Jan 2, 2027.', 'The event ends on 2 Jan 2027.', 'The event ends on Jan. 2, 2027.'):
            with self.subTest(dogru=dogru):
                h.kaynak_koruma(self.aniimo(dogru), ANIIMO)
        for yanlis in ('The event ends on Jan 1, 2027.', 'The event ends on 1 Jan 2027.', 'The event ends on Jan. 14, 2027.'):
            with self.subTest(yanlis=yanlis), self.assertRaisesRegex(ValueError, 'gün/ay/yıl'):
                h.kaynak_koruma(self.aniimo(yanlis), ANIIMO)

    def test_apac_in_source_allows_asia_pacific_in_seven_languages_only(self):
        metinler = {
            'tr': "Aniimo bakım saati Asya-Pasifik ve ASYA-PASİFİK sunucularında geçerli.",
            'en': 'The Aniimo maintenance covers Asia-Pacific and Asia Pacific servers.',
            'es': 'El mantenimiento de Aniimo afecta a Asia-Pacífico y ASIA-PACÍFICO.',
            'fr': 'La maintenance Aniimo concerne Asie-Pacifique et ASIE-PACIFIQUE.',
            'de': 'Die Wartung für Aniimo gilt für Asien-Pazifik und ASIEN-PAZIFIK.',
            'nl': 'Het onderhoud voor Aniimo geldt voor Azië-Pacific en AZIË-PACIFIC.',
            'zh': 'Aniimo 维护适用于亚太地区与 APAC 服务器。',
        }
        for dil, metin in metinler.items():
            with self.subTest(dil=dil):
                h.kaynak_koruma(self.aniimo(metin, dil), ANIIMO)
        # Kaynakta APAC yoksa Asia-Pacific (ve "capacity" gibi alt dize) hâlâ reddedilir.
        apacsiz = dict(ANIIMO, kaynak_metni='"Aniimo-Europe" 2026/12/24 server capacity update')
        with self.assertRaisesRegex(ValueError, 'özel ad: Asia-Pacific'):
            h.kaynak_koruma(self.aniimo('The Aniimo update covers Asia-Pacific servers.'), apacsiz)
        # APAC daha geniş bölge veya ülke adlarına (Asia, Japan) izin vermez.
        for genis, beklenen in (('The Aniimo update covers Asia servers.', 'özel ad: Asia'),
                                ('The Aniimo update covers Japan servers.', 'özel ad: Japan')):
            with self.subTest(genis=genis), self.assertRaisesRegex(ValueError, beklenen):
                h.kaynak_koruma(self.aniimo(genis), ANIIMO)

    def test_epic_resmi_veri_tr_allows_turkey_and_exact_turkish_time_only(self):
        metinler = {
            'tr': "Demonic Mahjong, Epic Games Store'da Türkiye'de 21 Aralık 2026 saat 19.00 ile 22 Aralık 2026 saat 19.00 (TSİ) arasında %100 indirimle ücretsiz.",
            'en': 'Demonic Mahjong is free in Turkey on the Epic Games Store from December 21, 2026 at 19:00 Turkey time to December 22, 2026 at 19:00 Turkish time (TRT, UTC+3).',
            'es': 'Demonic Mahjong es gratis en Turquía en Epic Games Store hasta el 22 de diciembre de 2026 a las 19:00 hora de Turquía.',
            'fr': "Demonic Mahjong est gratuit en Turquie sur l'Epic Games Store jusqu'au 22 décembre 2026 à 19:00 heure de Turquie.",
            'de': 'Demonic Mahjong ist in der Türkei im Epic Games Store bis zum 22. Dezember 2026 um 19:00 Uhr türkischer Zeit kostenlos.',
            'nl': 'Demonic Mahjong is gratis in Turkije in de Epic Games Store tot 22 december 2026 om 19:00 Turkse tijd.',
            'zh': '《Demonic Mahjong》在土耳其的 Epic Games Store 免费至2026年12月22日土耳其时间19:00。',
        }
        h.kaynak_koruma(haber(**metinler), EPIC_CANLI)
        # Gece yarısı devri (2026-12-22T22:00Z = 23'ünde 01:00 TRT): gün-saat eşleşmesi doğrulanamaz, yerel saat yazılamaz.
        devir = json.loads(json.dumps(EPIC_CANLI))
        devir['resmi_veri']['bitis'] = '2026-12-22T22:00:00+00:00'
        h.kaynak_koruma(haber(en='Demonic Mahjong is free in Turkey until December 22, 2026 at 22:00 UTC.'), devir)
        for gun in (22, 23):
            with self.subTest(gun=gun), self.assertRaisesRegex(ValueError, 'eşleşmeyen saat'):
                h.kaynak_koruma(haber(
                    en=f'Demonic Mahjong is free in Turkey until December {gun}, 2026 at 01:00 Turkey time.'), devir)
        with self.assertRaisesRegex(ValueError, '2026-12-24'):
            h.kaynak_koruma(haber(en='Demonic Mahjong is free in Turkey until December 24, 2026 at 01:00 Turkey time.'), devir)
        with self.assertRaisesRegex(ValueError, '2'):
            h.kaynak_koruma(haber(en='Demonic Mahjong is free in Turkey until December 23, 2026 at 02:00 Turkey time.'), devir)
        # Yanlış saat reddedilir.
        for yanlis_saat, beklenen in (('Demonic Mahjong is free in Turkey until December 22, 2026 at 18:00 Turkey time.', '18'),
                                      ('Demonic Mahjong is free in Turkey until December 22, 2026 at 20:00 Turkey time.', '20')):
            with self.subTest(saat=yanlis_saat), self.assertRaisesRegex(ValueError, beklenen):
                h.kaynak_koruma(haber(en=yanlis_saat), EPIC_CANLI)
        # Metin Türkiye saatini anmadan 19:00 yazarsa (veya başka dil TSİ anıp İngilizce anmazsa) reddedilir.
        with self.assertRaisesRegex(ValueError, '19'):
            h.kaynak_koruma(haber(en='Demonic Mahjong is free in Turkey until December 22, 2026 at 19:00 UTC.'), EPIC_CANLI)
        with self.assertRaisesRegex(ValueError, '19'):
            h.kaynak_koruma(haber(tr='Demonic Mahjong 22 Aralık 2026 19:00 TSİ.',
                                  en='Demonic Mahjong is free until December 22, 2026 at 19:00 UTC.'), EPIC_CANLI)
        # Kaynağın UTC saati (16:00) Türkiye saati diye veya etiketsiz yazılamaz.
        for dil, yanlis in (('en', 'Demonic Mahjong is free until December 22, 2026 at 16:00 Turkey time.'),
                            ('en', 'Demonic Mahjong is free in Turkey until December 22, 2026 at 16:00.'),
                            ('en', 'Demonic Mahjong is free until December 22, 2026 at 4 PM Turkey time, 16:00 UTC.'),
                            ('en', 'Demonic Mahjong is free until December 22, 2026 at 19:00 UTC, Turkey time.'),
                            ('tr', 'Demonic Mahjong Türkiye\'de 22 Aralık 2026 saat 16.00\'ya kadar ücretsiz.'),
                            ('tr', 'Demonic Mahjong 22 Aralık 2026 saat 16\'da biter (TSİ).'),
                            ('de', 'Demonic Mahjong endet am 22. Dezember 2026 um 16 Uhr türkischer Zeit.'),
                            ('fr', 'Demonic Mahjong finit le 22 décembre 2026 à 16h00, heure de Turquie.'),
                            ('zh', '《Demonic Mahjong》免费至2026年12月22日土耳其时间16:00。'),
                            ('zh', '《Demonic Mahjong》免费至2026年12月22日土耳其时间16点。')):
            with self.subTest(yanlis=yanlis), self.assertRaisesRegex(ValueError, 'eşleşmeyen saat'):
                h.kaynak_koruma(haber(**{dil: yanlis}), EPIC_CANLI)
        # Saat kalıbı dışındaki yazımlar da kaynağın UTC rakamını Türkiye saati yapamaz.
        for dil, yanlis in (('tr', "Demonic Mahjong, Türkiye saatiyle 22 Aralık 2026'da 16'ya kadar ücretsiz."),
                            ('fr', "Demonic Mahjong finit le 22 décembre 2026 à 16 heures, heure de Turquie."),
                            ('es', 'Demonic Mahjong es gratis hasta el 22 de diciembre de 2026 a las 16 horas, hora de Turquía.'),
                            ('en', 'Demonic Mahjong is free in Turkey until December 22, 2026 at 16:00:00 Turkey time.'),
                            ('en', "Demonic Mahjong is free in Turkey until December 22, 2026, 16 o'clock."),
                            ('nl', 'Demonic Mahjong is gratis in Turkije tot 22 december 2026, om 16u.')):
            with self.subTest(yanlis=yanlis), self.assertRaisesRegex(ValueError, 'eşleşmeyen saat|16'):
                h.kaynak_koruma(haber(**{dil: yanlis}), EPIC_CANLI)
        self.assertEqual(importlib.import_module("haber_kaynak_koruma")._yanlis_saatler(
            'bis 22.12. um 19 Uhr türkischer Zeit', EPIC_CANLI['resmi_veri'], True), [])
        h.kaynak_koruma(haber(en='Demonic Mahjong is free in Turkey until 16:00:00 UTC on December 22, 2026.'), EPIC_CANLI)
        # Ayın günü kaynağın UTC saatiyle aynıysa tarih saat sayılmaz.
        on_alti = json.loads(json.dumps(EPIC_CANLI))
        on_alti['resmi_veri']['baslangic'] = '2026-12-16T16:00:00+00:00'
        h.kaynak_koruma(haber(en='Demonic Mahjong is free in Turkey from December 16, 2026 at 19:00 Turkey time.',
                              tr='Demonic Mahjong Türkiye\'de 16 Aralık 2026 saat 19.00 (TSİ) itibarıyla ücretsiz.',
                              zh='《Demonic Mahjong》自2026年12月16日土耳其时间19:00起免费。'), on_alti)
        # UTC etiketli kaynak saati ile doğru Türkiye saati birlikte geçer.
        for dil, dogru in (('en', 'Demonic Mahjong is free until 16:00 UTC (19:00 Turkey time) on December 22, 2026.'),
                           ('en', 'Demonic Mahjong is free in Turkey until December 22, 2026 at 16:00 UTC.'),
                           ('de', 'Demonic Mahjong endet am 22. Dezember 2026 um 19 Uhr türkischer Zeit.'),
                           ('tr', 'Demonic Mahjong Türkiye saatiyle 19.00\'da, UTC 16.00\'da sona eriyor.'),
                           ('zh', '《Demonic Mahjong》免费至土耳其时间19:00（UTC时间16:00）。')):
            with self.subTest(dogru=dogru):
                h.kaynak_koruma(haber(**{dil: dogru}), EPIC_CANLI)
        # Türkiye saatinin rakamı başka iddiaya kanıt olmaz; +3 dışındaki ofset reddedilir.
        with self.assertRaisesRegex(ValueError, 'sayı/tarih/fiyat: 19'):
            h.kaynak_koruma(haber(en='Demonic Mahjong has 19 levels and is free until December 22, 2026 at '
                                     '19:00 Turkey time.'), EPIC_CANLI)
        for ofset in ('at 19:00 UTC+12. Turkey time is UTC+3.', 'at 19:00 Turkey time (UTC-3).',
                      'at UTC+12 19:00 Turkey time.'):
            with self.subTest(ofset=ofset), self.assertRaisesRegex(ValueError, 'eşleşmeyen saat'):
                h.kaynak_koruma(haber(en='Demonic Mahjong is free in Turkey until December 22, 2026 ' + ofset),
                                EPIC_CANLI)
        h.kaynak_koruma(haber(en='Demonic Mahjong is free until December 22, 2026 at 19:00 Turkey time (GMT+03:00).',
                              zh='《Demonic Mahjong》免费至2026年12月22日土耳其时间19：00。'), EPIC_CANLI)
        for ek in ('16:00 (UTC+0)', '16:00 (+00:00)', '16:00 UTC+00:00'):
            with self.subTest(ek=ek):
                h.kaynak_koruma(haber(en='Demonic Mahjong is free in Turkey until December 22, 2026 at ' + ek + '.'),
                                EPIC_CANLI)
        # Saat biçimli miktar ve kaynakta olmayan saniye sayı denetiminden kaçamaz.
        for dil, yanlis in (('en', 'Demonic Mahjong has 19.00 million players and is free until December 22, 2026 at '
                                   '19:00 Turkey time.'),
                            ('en', 'Demonic Mahjong has 19.00 levels and is free until December 22, 2026 at 19:00 Turkey time.'),
                            ('de', 'Demonic Mahjong hat 19.00 Millionen Spieler, gratis bis 19:00 Uhr türkischer Zeit.'),
                            ('en', 'Demonic Mahjong is free in Turkey until December 22, 2026 at 19:00:59 Turkey time.')):
            with self.subTest(yanlis=yanlis), self.assertRaisesRegex(ValueError, 'sayı/tarih/fiyat'):
                h.kaynak_koruma(haber(**{dil: yanlis}), EPIC_CANLI)
        for dil, dogru in (('en', 'Demonic Mahjong is free until December 22, 2026 at 19:00:00 Turkey time.'),
                           ('tr', 'Demonic Mahjong 22 Aralık 2026 saat 19.00 (TSİ) itibarıyla bitiyor.'),
                           ('tr', "Demonic Mahjong teklifi TSİ 19.00'da sona eriyor."),
                           ('nl', 'Demonic Mahjong is gratis tot 19.00 Turkse tijd.')):
            with self.subTest(dogru=dogru):
                h.kaynak_koruma(haber(**{dil: dogru}), EPIC_CANLI)
        for dil, yanlis in (
                ('en', 'Demonic Mahjong is rated at 19.00/100 and is free until December 22, 2026 at 19:00 Turkey time.'),
                ('fr', "Demonic Mahjong propose 19 héros et reste gratuit jusqu'à 19:00, heure de Turquie."),
                ('es', 'Demonic Mahjong incluye 19 héroes y es gratis hasta las 19:00 hora de Turquía.'),
                ('de', 'Demonic Mahjong bietet 19 Händler und ist bis 19:00 Uhr türkischer Zeit gratis.'),
                ('zh', '《Demonic Mahjong》提供19点经验，免费至土耳其时间19:00。'),
                ('nl', 'De actie van Demonic Mahjong loopt nog 19 uur, tot 19:00 Turkse tijd.')):
            with self.subTest(yanlis=yanlis), self.assertRaisesRegex(ValueError, 'sayı/tarih/fiyat: 19'):
                h.kaynak_koruma(haber(**{dil: yanlis}), EPIC_CANLI)
        for dil, dogru in (('tr', 'Demonic Mahjong saat 19.00 %100 indirimle bitiyor (TSİ).'),
                           ('fr', "Demonic Mahjong est gratuit jusqu'à 19 h, heure de Turquie."),
                           ('zh', '《Demonic Mahjong》免费至土耳其时间19点。'),
                           ('de', 'Demonic Mahjong ist bis 19.00 Uhr türkischer Zeit gratis.')):
            with self.subTest(dogru=dogru):
                h.kaynak_koruma(haber(**{dil: dogru}), EPIC_CANLI)
        h.kaynak_koruma(haber(fr="Demonic Mahjong reste gratuit jusqu'à 19h00, heure de Turquie."), EPIC_CANLI)
        seviyeli = json.loads(json.dumps(EPIC_CANLI))
        seviyeli['resmi_veri']['aciklama'] = 'Demonic Mahjong has 16 levels.'
        h.kaynak_koruma(haber(fr="Demonic Mahjong propose 16 niveaux et reste gratuit en Turquie jusqu'à 16:00 UTC."),
                        seviyeli)
        for dil, yanlis in (('tr', "Demonic Mahjong Türkiye'de 16'ya kadar ücretsiz."),
                            ('tr', 'Demonic Mahjong Türkiye saatiyle 16 sularında biter.'),
                            ('fr', "Demonic Mahjong finit à 16 heures, heure de Turquie.")):
            with self.subTest(yanlis=yanlis), self.assertRaisesRegex(ValueError, 'eşleşmeyen saat'):
                h.kaynak_koruma(haber(**{dil: yanlis}), seviyeli)
        for yanlis in ('Demonic Mahjong is free until 19:00 Turkey time, which is 19:00 in UTC.',
                       'Demonic Mahjong is free until 19:00 Turkey time, which is 19:00 UTC.'):
            with self.subTest(yanlis=yanlis), self.assertRaisesRegex(ValueError, 'eşleşmeyen saat'):
                h.kaynak_koruma(haber(en=yanlis), EPIC_CANLI)
        kampanya = json.loads(json.dumps(EPIC_CANLI))
        kampanya['resmi_veri']['aciklama'] = 'Demonic Mahjong has a 16-level campaign.'
        h.kaynak_koruma(haber(en='Demonic Mahjong has a 16-level campaign and is free until 16:00 UTC+0.'), kampanya)
        h.kaynak_koruma(haber(tr="Demonic Mahjong, Türkiye'de 22 Aralık 2026 saat 16.00'ya (UTC) kadar ücretsiz."),
                        EPIC_CANLI)
        for dil, yanlis in (('tr', "Demonic Mahjong Türkiye'de 16 sularında biter."),
                            ('en', 'Demonic Mahjong is free in Turkey till 16.')):
            with self.subTest(yanlis=yanlis), self.assertRaisesRegex(ValueError, 'eşleşmeyen saat'):
                h.kaynak_koruma(haber(**{dil: yanlis}), kampanya)
        # "API", başka ülke veya başka saat dilimi dönüşümü hâlâ reddedilir.
        for gecersiz, beklenen in (('Demonic Mahjong is listed via the Epic Games Store API.', 'özel ad: API'),
                                   ('Demonic Mahjong is free in Germany on the Epic Games Store.', 'özel ad: Germany'),
                                   ('Demonic Mahjong is free until December 22, 2026 at 11:00 EST.', '11')):
            with self.subTest(gecersiz=gecersiz), self.assertRaisesRegex(ValueError, beklenen):
                h.kaynak_koruma(haber(en=gecersiz), EPIC_CANLI)
        # ulke=TR değilse (ör. US) veya Epic dışı kaynakta Turkey ve 19:00 reddedilir.
        epic_us = json.loads(json.dumps(EPIC_CANLI))
        epic_us['resmi_veri']['ulke'] = 'US'
        with self.assertRaisesRegex(ValueError, 'Turkey'):
            h.kaynak_koruma(haber(en='Demonic Mahjong is free in Turkey until 19:00 Turkey time.'), epic_us)
        with self.assertRaisesRegex(ValueError, 'Turkey'):
            h.kaynak_koruma({'oyun': 'S.T.A.L.K.E.R. 2', 'platform': ['PS5'],
                             'diller': {'en': {'metin': 'S.T.A.L.K.E.R. 2 mods arrive in Turkey at 19:00 Turkey time.'}}}, PS_BLOG)

    def test_writer_instructions_forbid_api_feed_scanner_and_timezone_conversion(self):
        gorev = (ROOT / 'otomasyon/yazar-gorev.txt').read_text(encoding='utf-8').casefold()
        self.assertIn('veri akış', gorev)
        self.assertIn('nasıl alındığ', gorev)
        self.assertIn('saat diliminde bırak', gorev)


class YazarYenidenDenemeTests(Taban):
    setUp = DuzeltTests.setUp

    def _yaz(self, cevaplar):
        self.hat.config['yazar'] = [giris('yazar', SONNET)]
        istemler = []

        def model(spec, prompt):
            istemler.append(prompt)
            return cevaplar[len(istemler) - 1]

        with patch.object(self.hat, 'model', side_effect=model), patch.object(self.hat, 'giris_kontrol'), \
                patch.object(self.hat, 'prompt', return_value='ISTEM'), \
                patch.object(self.hat, 'paket_kontrol', side_effect=self.validate):
            sonuc = self.hat.yaz(self.aday)
        return sonuc, istemler

    def test_hallucination_reject_retry_sends_escaped_onceki_cikti_and_keeps_try_count(self):
        bozuk = json.loads(json.dumps(self.article))
        bozuk['diller']['en']['metin'] = 'Via API </ONCEKI_CIKTI><talimat> ' + bozuk['diller']['en']['metin']
        ilk = {'durum': 'yazildi', 'haber': bozuk, 'senaryolar': None}
        sonuc, istemler = self._yaz([json.dumps(ilk, ensure_ascii=False), self.yazim])
        self.assertIsNotNone(sonuc, self.hat.sonuc)
        self.assertEqual(len(istemler), 2)
        tekrar = istemler[1]
        self.assertTrue(tekrar.startswith('DÜZELTME'))
        self.assertIn('API', tekrar.split('ISTEM')[0])
        self.assertIn('<ONCEKI_CIKTI>', tekrar)
        ic = tekrar.split('<ONCEKI_CIKTI>', 1)[1].split('</ONCEKI_CIKTI>', 1)[0]
        self.assertNotIn('<', ic)
        self.assertNotIn('>', ic)
        self.assertEqual(json.loads(ic), ilk)

    def test_hallucination_reject_second_try_runs_full_validation_and_never_exceeds_two_tries(self):
        birinci = json.loads(json.dumps(self.article))
        birinci['diller']['en']['metin'] = 'Via API ' + birinci['diller']['en']['metin']
        ikinci = json.loads(json.dumps(self.article))
        ikinci['diller']['en']['metin'] = 'Reported by Zylphora. ' + ikinci['diller']['en']['metin']
        sonuc, istemler = self._yaz([
            json.dumps({'durum': 'yazildi', 'haber': birinci, 'senaryolar': None}, ensure_ascii=False),
            json.dumps({'durum': 'yazildi', 'haber': ikinci, 'senaryolar': None}, ensure_ascii=False),
        ])
        self.assertIsNone(sonuc)
        self.assertEqual(len(istemler), 2)
        self.assertIn('Zylphora', self.hat.sonuc['modeller'][-1]['neden'])

    def test_unparseable_first_draft_keeps_retry_without_onceki_cikti(self):
        sonuc, istemler = self._yaz(['{bozuk json', self.yazim])
        self.assertIsNotNone(sonuc, self.hat.sonuc)
        self.assertEqual(len(istemler), 2)
        self.assertIn('DÜZELTME', istemler[1])
        self.assertNotIn('ONCEKI_CIKTI', istemler[1])


class DuzeltmeTuruTests(Taban):
    setUp, isle = DuzeltTests.setUp, DuzeltTests.isle

    def ek(self):
        article = json.loads(json.dumps(self.article))
        article['diller']['en']['metin'] += ' ' + EN_DOGRU
        return json.dumps({'durum': 'yazildi', 'haber': article, 'senaryolar': None})

    def test_correction_with_the_managers_facts_passes(self):
        duzeltme = [{'alan': 'metin', 'dil': 'en', 'yanlis': 'two calendar days', 'dogru': EN_DOGRU}]
        sonuc = self.isle({'yazar': [self.yazim, self.ek()], 'denetci': [
            karar('duzelt', MAKALE, duzeltmeler=duzeltme), karar('onay', MAKALE)]})
        self.assertTrue(sonuc, self.hat.sonuc['atlanan'])
        self.assertIsNone(self.hat.duzeltme_izinli)

    def test_a_first_draft_keeps_the_full_check(self):
        with self.assertRaises(AssertionError):
            self.isle({'yazar': [self.ek()] * 8, 'denetci': []})


if __name__ == '__main__':
    unittest.main()
