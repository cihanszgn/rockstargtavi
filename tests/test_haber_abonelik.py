"""Denetçi rolünde abonelik girişli Claude Opus 5.6 (Cio, 2026-12-22). Bütün model çağrıları sahte; ağ yok."""
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import haber_hatti as h  # noqa: E402
from haber_model_saglik import sonuc_turu  # noqa: E402

OPUS = 'claude-opus-5-6'
NEMOTRON = 'nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b'
OPENCODE = 'opencode/nemotron-3.5-super-vl-free'
KARAR = json.dumps({'kararlar': [{'id': 'a', 'karar': 'onay', 'neden': 'uygun', 'hype': 8}]})


def sunucu():
    return h.oku(ROOT / 'otomasyon/modeller-sunucu.json')


def opus():
    return dict(sunucu()['denetci'][0])


def zarf(result, is_error=False, status=None):
    # Gerçek zarfta result'tan sonra uzun kullanım alanları gelir; hata metni kuyruk kesilince kaybolmamalı.
    return json.dumps({'type': 'result', 'is_error': is_error, 'api_error_status': status, 'result': result,
                       'modelUsage': {'x': 'y' * 3000}})


class AbonelikTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = pathlib.Path(self.temp.name)
        self.root, self.home = base / 'repo', base / 'home'
        (self.root / 'data').mkdir(parents=True)
        (self.home / '.claude').mkdir(parents=True)
        (self.home / '.claude/.credentials.json').write_text('{}', encoding='utf-8')
        (self.root / 'data/icerik.json').write_text('[]\n', encoding='utf-8')
        for args in [('init', '--initial-branch=main'), ('config', 'user.name', 'Test'),
                     ('config', 'user.email', 'test@example.invalid'), ('add', '.'), ('commit', '-m', 'fixture')]:
            subprocess.run(['git', *args], cwd=self.root, check=True, capture_output=True)
        self.hat = h.Hat(self.root, deneme=True, config=sunucu())
        self.sayac = self.hat.state / 'abonelik-sayac.json'
        for patcher in (patch.object(h, 'YENIDEN_DENEME_BEKLEME_SANIYE', 0),
                        patch.object(h.pathlib.Path, 'home', return_value=self.home)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def denetle(self, claude, writer=NEMOTRON):
        """Gerçek zincir ve model(); yalnız süreç çağrısı sahte. `claude` zarf metni veya istisna döndürür."""
        self.cagrilar = []
        gercek = h.calistir

        def sahte(argv, cwd, timeout, **kwargs):
            if argv[0] == 'git':
                return gercek(argv, cwd, timeout, **kwargs)
            if argv[0] == 'claude':
                self.cagrilar.append(OPUS)
                if isinstance(claude, BaseException):
                    raise claude
                return claude
            if '--nvidia-cagri' in argv:
                self.cagrilar.append(NEMOTRON)
                return KARAR
            self.cagrilar.append(OPENCODE)
            return json.dumps({'type': 'text', 'part': {'text': KARAR}}) + '\n'

        self.hat.haber_yazar_aile = {'a': 'nemotron'}
        self.hat.haber_yazar_ad = {'a': writer}
        with patch.object(h, 'calistir', side_effect=sahte), patch.object(self.hat, 'prompt', return_value='audit'):
            return self.hat.denetle([{'id': 'a', 'otomasyon': {'hype': 3}}])

    def hata_cikisi(self, text, status=None):
        exc = RuntimeError('claude (1): [claude-code:unrecognized_model] ...kuyruk')
        exc.stdout = zarf(text, True, status)
        return exc

    def test_server_auditor_order_and_entry(self):
        config = sunucu()
        self.assertEqual([s['ad'] for s in config['denetci']], [OPUS, NEMOTRON, OPENCODE])
        spec = config['denetci'][0]
        self.assertEqual((spec['tur'], spec['model'], spec['aile']), ('claude', OPUS, 'claude'))
        self.assertEqual((spec['abonelik_onay'], spec['gunluk_cagri_tavani']), ('Cio 2026-12-22', 24))
        self.assertLessEqual(spec['zaman_asimi'], h.ASAMA_EN_FAZLA_SANIYE['denetci'])
        self.assertLessEqual(spec['zaman_asimi'], config['denetim_rezervi'])
        self.assertTrue(config['ucretsiz_zincir'])
        self.assertFalse(self.hat.ucretsiz_disi(spec, 'denetci'))

    def test_exception_is_exactly_one_model_in_one_stage(self):
        spec = opus()
        for stage in ('yazar', 'eleme', None):
            self.assertTrue(self.hat.ucretsiz_disi(spec, stage), stage)
        other_komut = [*spec['komut']]
        other_komut[other_komut.index('--model') + 1] = 'claude-fable-5-2'
        for change in ({'model': 'claude-fable-5-2'}, {'abonelik_onay': 'Cio'}, {'abonelik_onay': None},
                       {'tur': 'codex'}, {'tur': 'nvidia'}, {'komut': other_komut}):
            self.assertTrue(self.hat.ucretsiz_disi(dict(spec, **change), 'denetci'), change)
        with patch.object(self.hat, 'model', return_value='{}') as run:
            self.assertIsNone(self.hat.zincir('yazar', [spec], '', lambda x: x))
        run.assert_not_called()

    def test_command_runs_in_sandbox_without_tools_mcp_or_keys(self):
        self.hat.config['librarian'] = {'command': 'kasa', 'args': []}

        def run(argv, cwd, timeout, *, env=None, stdin=None):
            self.assertEqual(argv[:4], ['claude', '-p', '--model', OPUS])
            for flag, value in (('--output-format', 'json'), ('--effort', 'medium'), ('--tools', ''), ('--setting-sources', '')):
                self.assertEqual(argv[argv.index(flag) + 1], value, flag)
            self.assertIn('--system-prompt', argv)
            for flag in ('--safe-mode', '--strict-mcp-config', '--disable-slash-commands', '--no-session-persistence'):
                self.assertIn(flag, argv)
            self.assertNotIn('--bare', argv)  # --bare abonelik girişini okumaz
            self.assertEqual(h.oku(pathlib.Path(argv[argv.index('--mcp-config') + 1])), {'mcpServers': {}})
            self.assertNotEqual(pathlib.Path(cwd), self.root)
            self.assertNotIn('ANTHROPIC_API_KEY', env)
            self.assertNotIn('CLAUDE_CODE_OAUTH_TOKEN', env)
            self.assertEqual(stdin, 'uzun istem' * 10000)
            return zarf('{"ok":true}')

        with patch.dict('os.environ', {'ANTHROPIC_API_KEY': 'x'}), patch.object(h, 'calistir', side_effect=run):
            h.os.environ.pop('CLAUDE_CODE_OAUTH_TOKEN', None)
            self.assertEqual(self.hat.model(opus(), 'uzun istem' * 10000), '{"ok":true}')

    def test_opus_verdict_is_used_first(self):
        self.assertEqual([x['id'] for x in self.denetle(zarf(KARAR))], ['a'])
        self.assertEqual(self.cagrilar, [OPUS])
        self.assertNotIn('denetci_ayni_aile', self.hat.sonuc)
        self.assertEqual(h.oku(self.sayac)['sayi'], 1)

    def test_claude_failures_are_classified_and_reach_free_backup(self):
        cases = [
            (self.hata_cikisi('OAuth token has expired · Please run /login', 401), 'service-error', False),
            (self.hata_cikisi('OAuth token revoked · Please run /login'), 'service-error', False),
            (self.hata_cikisi("You've hit your session limit · resets 3pm", 429), '429', True),
            (self.hata_cikisi('Claude AI usage limit reached|1766000000'), '429', True),
            (self.hata_cikisi('API Error: Overloaded', 529), '5xx', False),
            (zarf('API Error: Overloaded', True, 529), '5xx', False),
            (TimeoutError('claude: 150 sn zaman aşımı'), 'timeout', False),
        ]
        for claude, sonuc, kota in cases:
            with self.subTest(sonuc=sonuc, claude=str(getattr(claude, 'stdout', claude))[:120]):
                self.hat = h.Hat(self.root, deneme=True, config=sunucu())
                for name in ('model-saglik.json', 'model-kotalari.json', 'abonelik-sayac.json'):
                    (self.hat.state / name).unlink(missing_ok=True)
                self.hat.saglik.veri.clear()
                self.hat.kotalar.clear()
                # Yazar Nemotron Super VL: kendi metnini denetlemez, ücretsiz yedek OpenCode'dur.
                self.assertEqual([x['id'] for x in self.denetle(claude)], ['a'])
                self.assertEqual(self.cagrilar[-1], OPENCODE)
                self.assertNotIn(NEMOTRON, self.cagrilar)
                first = next(x for x in self.hat.sonuc['modeller'] if x.get('model') == OPUS)
                self.assertEqual(first['sonuc'], sonuc, first['neden'])
                self.assertEqual(OPUS in self.hat.kotalar, kota)
                self.assertTrue(self.hat.sonuc['denetci_ayni_aile'])

    def test_nvidia_backup_is_reached_when_it_did_not_write(self):
        self.denetle(self.hata_cikisi('API Error: Overloaded', 529), writer='nvidia/baska-yazar')
        self.assertIn(self.cagrilar[-1], (NEMOTRON, OPENCODE))
        self.assertEqual(self.cagrilar[0], OPUS)

    def test_daily_cap_skips_opus_with_reason_and_uses_free_chain(self):
        today = datetime.now(timezone.utc).date().isoformat()
        h.oto.json_yaz(self.sayac, {'gun': today, 'sayi': 24})
        self.assertEqual([x['id'] for x in self.denetle(zarf(KARAR))], ['a'])
        self.assertEqual(self.cagrilar, [OPENCODE])
        self.assertIn('günlük çağrı tavanı', self.hat.sonuc['modeller'][0]['atlandi'])
        self.assertEqual(h.oku(self.sayac)['sayi'], 24)

    def test_counter_resets_on_new_utc_day(self):
        h.oto.json_yaz(self.sayac, {'gun': '2000-01-01', 'sayi': 24})
        self.denetle(zarf(KARAR))
        self.assertEqual(self.cagrilar, [OPUS])
        self.assertEqual(h.oku(self.sayac), {'gun': datetime.now(timezone.utc).date().isoformat(), 'sayi': 1})

    def test_corrupt_counter_fails_closed(self):
        for text in ('{bozuk', '[]', '{"gun": "2000-01-01", "sayi": "3"}', '{"sayi": 1}'):
            with self.subTest(text=text):
                self.sayac.write_text(text, encoding='utf-8')
                self.assertEqual([x['id'] for x in self.denetle(zarf(KARAR))], ['a'])
                self.assertEqual(self.cagrilar, [OPENCODE])
                self.assertIn('sayacı bozuk', self.hat.sonuc['modeller'][-2]['atlandi'])
                self.assertEqual(self.sayac.read_text(encoding='utf-8'), text)

    def test_parallel_claims_never_exceed_cap(self):
        results = []
        spec = opus()
        threads = [threading.Thread(target=lambda: results.append(self.hat.abonelik_hakki(spec))) for _ in range(32)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((len(results), results.count(None)), (32, 24))
        self.assertEqual(h.oku(self.sayac)['sayi'], 24)

    def test_reserve_holds_one_opus_attempt_and_one_free_fallback(self):
        config = sunucu()
        opus_suresi = self.hat.cagri_suresi('denetci', config['denetci'][0])
        yedek = max(self.hat.cagri_suresi('denetci', s) for s in config['denetci'][1:])
        self.assertEqual(opus_suresi, 100)
        self.assertGreaterEqual(config['denetim_rezervi'], opus_suresi + yedek + 20)

    def butceli_denetle(self, butce, claude_suresi, claude, yedek=KARAR):
        """Sahte saat: Claude çağrısı `claude_suresi` sn harcar; kalan model bütçesi `butce` sn ile başlar."""
        kalan, cagrilar = [butce], []

        def model(spec, prompt):
            cagrilar.append(spec['ad'])
            if spec['tur'] == 'claude':
                kalan[0] -= claude_suresi
                if isinstance(claude, BaseException):
                    raise claude
                return claude
            return yedek

        self.hat.haber_yazar_aile = {'a': 'nemotron'}
        self.hat.haber_yazar_ad = {'a': NEMOTRON}
        with patch.object(self.hat, 'model', side_effect=model), patch.object(self.hat, 'prompt', return_value='audit'), \
                patch.object(self.hat, 'model_butcesi', side_effect=lambda: kalan[0]):
            return self.hat.denetle([{'id': 'a', 'otomasyon': {'hype': 3}}]), cagrilar

    def test_slow_opus_failure_still_leaves_time_for_the_fallback(self):
        for claude in (RuntimeError('Claude 529 overloaded'), 'bozuk çıktı'):
            with self.subTest(claude=str(claude)):
                self.hat = h.Hat(self.root, deneme=True, config=sunucu())
                self.hat.saglik.veri.clear()
                accepted, cagrilar = self.butceli_denetle(sunucu()['denetim_rezervi'], 100, claude)
                self.assertEqual(cagrilar, [OPUS, OPENCODE])
                self.assertEqual([x['id'] for x in accepted], ['a'])

    def test_opus_is_skipped_when_only_the_fallback_would_fit_after_it(self):
        accepted, cagrilar = self.butceli_denetle(150, 100, KARAR)
        self.assertEqual(cagrilar, [OPENCODE])
        self.assertEqual(len(accepted), 1)

    def test_opus_failure_is_not_masked_as_budget_exhaustion(self):
        accepted, cagrilar = self.butceli_denetle(105, 100, RuntimeError('Claude 529 overloaded'))
        self.assertEqual((accepted, cagrilar), ([], [OPUS]))
        self.assertIn('denetci', self.hat.model_zincir_hatalari)
        self.assertNotIn('butce_bitti', self.hat.sonuc)

    def sogut(self, *names):
        for name in names:
            for _ in range(3):
                self.hat.saglik.kaydet({'ad': name}, 'timeout', 1, 'denetci')

    def test_opus_cooldown_is_honoured_while_a_fallback_is_healthy(self):
        self.sogut(OPUS)
        accepted, cagrilar = self.butceli_denetle(1000, 1, KARAR)
        self.assertEqual(cagrilar, [OPENCODE])
        self.assertEqual(len(accepted), 1)

    def test_opus_stays_the_last_resort_when_everything_is_cooling(self):
        self.sogut(OPUS, NEMOTRON, OPENCODE)
        accepted, cagrilar = self.butceli_denetle(1000, 1, KARAR)
        self.assertEqual(cagrilar, [OPUS])
        self.assertEqual(len(accepted), 1)

    def test_cooling_fallback_does_not_hold_back_a_healthy_opus(self):
        self.sogut(NEMOTRON, OPENCODE)
        accepted, cagrilar = self.butceli_denetle(150, 1, KARAR)
        self.assertEqual(cagrilar, [OPUS])
        self.assertEqual(len(accepted), 1)

    def test_cooling_opus_is_the_last_resort_when_the_fallback_does_not_fit(self):
        self.sogut(OPUS)
        accepted, cagrilar = self.butceli_denetle(110, 1, KARAR)
        self.assertEqual(cagrilar, [OPUS])
        self.assertEqual(len(accepted), 1)

    def test_stderr_is_classified_even_when_the_envelope_has_another_result(self):
        exc = RuntimeError('claude (1): kuyruk')
        exc.stdout, exc.stderr = zarf('Execution error', True), 'OAuth token has expired · Please run /login'
        with patch.object(h, 'calistir', side_effect=exc), self.assertRaises(h.SaglayiciYok):
            self.hat.model(opus(), 'p')

    def test_non_string_result_is_a_provider_failure(self):
        for raw in (zarf(None), zarf(None, True), json.dumps({'type': 'result'}), zarf({'a': 1})):
            with self.subTest(raw=raw[:80]), patch.object(h, 'calistir', return_value=raw), \
                    self.assertRaises(RuntimeError):
                self.hat.model(opus(), 'p')
        self.assertEqual([x['id'] for x in self.denetle(zarf(None))], ['a'])
        self.assertEqual(self.cagrilar[-1], OPENCODE)

    def test_malformed_or_future_counter_date_fails_closed(self):
        for gun in ('corrupt-date', '', '20000101', '2999-01-01'):
            with self.subTest(gun=gun):
                h.oto.json_yaz(self.sayac, {'gun': gun, 'sayi': 24})
                self.assertIn('bozuk', self.hat.abonelik_hakki(opus()))
                self.assertEqual(h.oku(self.sayac), {'gun': gun, 'sayi': 24})

    def test_posix_lock_wait_is_bounded(self):
        class Fcntl:
            LOCK_EX, LOCK_NB = 2, 4
            calls = []

            @classmethod
            def flock(cls, handle, flags):
                cls.calls.append(flags)
                raise BlockingIOError('meşgul')

        clock = iter(range(0, 1000, 5))
        path = self.hat.state / 'x.kilit'
        with patch.dict(sys.modules, {'fcntl': Fcntl}), patch.object(h.time, 'monotonic', side_effect=lambda: next(clock)), \
                patch.object(h.time, 'sleep'), patch.object(h.os, 'name', 'posix'), self.assertRaises(OSError):
            with h.dosya_kilidi(path):
                pass
        self.assertEqual(set(Fcntl.calls), {Fcntl.LOCK_EX | Fcntl.LOCK_NB})

    def test_failed_process_keeps_full_stdout(self):
        with self.assertRaises(RuntimeError) as caught:
            h.calistir([sys.executable, '-c', 'import sys; print("E", file=sys.stderr); print("A"*4000); raise SystemExit(1)'], self.root, 20)
        self.assertEqual(caught.exception.stdout.strip(), 'A' * 4000)
        self.assertEqual(caught.exception.stderr.strip(), 'E')


if __name__ == '__main__':
    unittest.main()
