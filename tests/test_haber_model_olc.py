import json
import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import haber_model_olc as olc  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
YASAK = ('bolt-e4b', 'minimax', 'inkling', 'kimi', 'big-pickle', 'claude', 'codex', 'gemini', 'gpt-6.2', 'anthropic')


class OlcTests(unittest.TestCase):
    def test_server_chain_contains_only_the_approved_models_in_every_stage(self):
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        # Ölçüm aracı abonelikli Claude denetçisini ölçmez: --tam-zincir bu yüzden canlı zinciri reddeder.
        self.assertFalse(olc.zincir_onayli_mi(config))
        self.assertTrue(olc.zincir_onayli_mi(dict(config, denetci=config['denetci'][1:])))
        for stage in ('eleme', 'yazar', 'denetci'):
            names = [s['ad'] for s in config[stage]]
            self.assertTrue(names, stage)
            self.assertEqual(len(names), len(set(names)), stage)
            if stage == 'denetci':
                # Tek istisna (Cio, 2026-12-22): abonelikli Claude denetçisi; ölçüm aracının onaylı listesinde değildir.
                self.assertEqual(names[0], 'claude-opus-5-6')
                names = names[1:]
            for name in names:
                self.assertIn(name, olc.ONAYLI_MODELLER)
                self.assertFalse(any(x in name.lower() for x in YASAK), name)
            # Hiçbir aşama tek sağlayıcıya bağlı kalmaz: en az iki sağlayıcı yedek olur.
            self.assertGreaterEqual(len({s['tur'] for s in config[stage]}), 2, stage)

    def test_writer_chain_follows_the_2026_12_10_measurement(self):
        # Ölçüm (haber_model_olc.py yaz-karsilastir, 8 haber x 2 tekrar): yalnız Nemotron Super VL ve Ultra haber yazdı;
        # Mistral/Step/GLM/MiniMax yazar zaman aşımında düştü, Kimi 503, Lightning/Laguna papağan gibi "atla" dedi.
        # Super VL ilk (haber başına ~2x ucuz), Ultra ikinci, ikinci sağlayıcı olarak OpenCode Nemotron üçüncü.
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        self.assertEqual([s['ad'] for s in config['yazar']], [
            'nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b',
            'nvidia/nvidia/nemotron-3-ultra-550b-a55b',
            'opencode/nemotron-3.5-super-vl-free',
        ])
        self.assertFalse(any('deepseek' in s['ad'] for s in config['yazar']))

    def test_only_the_two_opencode_favourites_appear_in_any_stage(self):
        # Kural (Cio, 2026-12-07): OpenCode'dan yalnız nemotron-3-ultra ve nemotron-3.5-super-vl (ücretsiz) kullanılır.
        # 2026-12-10: denetci ve eleme aşamalarında kalan deepseek-v4.1-flash-free favori değildi; zincirden çıkarıldı.
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        favoriler = ('opencode/nemotron-3-ultra-free', 'opencode/nemotron-3.5-super-vl-free')
        self.assertFalse(any('deepseek' in ad.lower() for ad in olc.ONAYLI_MODELLER))
        for stage in ('eleme', 'yazar', 'denetci'):
            for spec in config[stage]:
                self.assertFalse('deepseek' in spec['ad'].lower() or spec.get('aile') == 'deepseek', (stage, spec['ad']))
                if spec['ad'].startswith('opencode/') or spec.get('tur') == 'opencode':
                    self.assertIn(spec['ad'], favoriler, (stage, spec['ad']))
                    self.assertEqual(spec['komut'][spec['komut'].index('--model') + 1], spec['ad'], (stage, spec['ad']))

    def test_eleme_and_denetci_chains_follow_the_measured_order(self):
        # Ölçüm sırası (yazar aşamasıyla aynı): Super VL hızlı ilk, Ultra yedek, ikinci sağlayıcı OpenCode Nemotron.
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        beklenen = ['nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b', 'nvidia/nvidia/nemotron-3-ultra-550b-a55b',
                    'opencode/nemotron-3.5-super-vl-free']
        self.assertEqual([s['ad'] for s in config['eleme']], beklenen)
        # 2026-12-22: Ultra denetçiden çıktı (HTTP 404); önce abonelikli Claude Opus 5.6, sonra ücretsiz yedekler.
        self.assertEqual([s['ad'] for s in config['denetci']], ['claude-opus-5-6', beklenen[0], beklenen[2]])

    def test_writer_prompt_sets_per_paragraph_minimums_so_bodies_clear_the_length_gate(self):
        # Ölçüm: eski istemle tr gövdeleri 57–79 kelime (alt sınır 80) ve zh 77–128 karakter (alt sınır 160) çıkıyordu.
        prompt = (ROOT / 'otomasyon/yazar-gorev.txt').read_text(encoding='utf-8')
        for needle in ('video anlatımı DEĞİL', '80 kelime sert alt sınırdır', 'tam 3 paragraf', 'en az 40 kelime',
                       'en az 55 kelime', 'en az 35 kelime', '130+ kelime', 'en az 90 Çince karakter',
                       'kelime/karakter sayısını say'):
            self.assertIn(needle, prompt)

    def test_stage_budgets_fit_the_turn_and_every_stage_can_fall_through(self):
        import haber_hatti as h
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        self.assertLessEqual(config['tur_saniye'], 2580)
        yazar_butcesi = config['tur_saniye'] - config['yayin_rezervi'] - config['denetim_rezervi'] - config['eleme_butcesi']
        self.assertGreaterEqual(yazar_butcesi, 900)
        for stage in ('eleme', 'yazar', 'denetci'):
            for spec in config[stage]:
                ceiling = 420 if stage == 'yazar' and spec.get('model') == 'nvidia/nemotron-3-ultra-550b-a55b' else h.ASAMA_EN_FAZLA_SANIYE[stage]
                self.assertLessEqual(spec['zaman_asimi'], ceiling, spec['ad'])
        # En az iki yazar modeli tam zaman aşımıyla (+ yaklaşık 20 sn sonlandırma payı) bütçeye sığar.
        en_uzun = max(s['zaman_asimi'] for s in config['yazar']) + 20
        self.assertGreaterEqual(yazar_butcesi // en_uzun, 2)

    def test_unapproved_model_cannot_be_measured_or_added_to_a_chain(self):
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        with self.assertRaises(ValueError):
            olc.olcum_ayari(config, 'nvidia/minimaxai/minimax-m3.1-flash')
        bad = json.loads(json.dumps(config))
        bad['yazar'].append({'ad': 'opencode/big-pickle', 'tur': 'opencode'})
        self.assertFalse(olc.zincir_onayli_mi(bad))

    def test_measurement_config_has_one_model_and_generous_timeouts(self):
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        ad = 'nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b'
        cfg = olc.olcum_ayari(config, ad)
        for stage in ('eleme', 'yazar', 'denetci'):
            self.assertEqual([s['ad'] for s in cfg[stage]], [ad])
            self.assertEqual(cfg[stage][0]['zaman_asimi'], olc.OLCUM_ZAMAN_ASIMI[stage])
        self.assertFalse(cfg['saglik_siralama'])

    def test_call_summary_tolerates_skipped_entries(self):
        calls = [{'tuttu': True, 'sure_saniye': 4.0}, {'tuttu': True, 'sure_saniye': 8.0},
                 {'tuttu': False, 'sonuc': 'timeout', 'sure_saniye': 90.0}, {'atlandi': 'sağlık/kota bekleme'}]
        summary = olc.cagri_ozeti(calls)
        self.assertEqual((summary['ok'], summary['medyan'], summary['en_yavas']), (2, 6.0, 8.0))
        self.assertEqual(summary['hatalar'], {'timeout': 1, 'sağlık/kota bekleme': 1})
        self.assertEqual(summary['tum_sureler'], [4.0, 8.0, 90.0])


class YazarKarsilastirmaTests(unittest.TestCase):
    """Yazar modeli karşılaştırması: çağrı sınıflama, uzunluk ölçüsü ve model özeti (sunucu çağrısı yok)."""

    def test_call_classes_separate_hallucination_length_schema_and_infrastructure(self):
        s = olc.cagri_sinifi
        self.assertEqual(s({'tuttu': True, 'sonuc': 'ok'}), 'ok')
        self.assertEqual(s({'tuttu': False, 'sonuc': 'hallucination-reject', 'neden': 'hallucination-reject: PS5'}), 'hallucination')
        self.assertEqual(s({'tuttu': False, 'sonuc': 'invalid JSON',
                            'neden': 'tr: başlık en fazla 100 karakter, haber 80–300 kelime olmalı; mevcut: 61 başlık karakteri, 72 kelime'}), 'length')
        self.assertEqual(s({'tuttu': False, 'sonuc': 'invalid JSON',
                            'neden': 'zh: başlık en fazla 50 karakter, haber 160–600 Çince karakter olmalı; mevcut: 20 başlık karakteri, 107 Çince karakter'}), 'length')
        self.assertEqual(s({'tuttu': False, 'sonuc': 'invalid JSON', 'neden': "haber fields missing=['id'], extra=[]"}), 'schema')
        self.assertEqual(s({'tuttu': False, 'sonuc': 'validation-reject', 'neden': 'hazirla haberi reddetti'}), 'schema')
        self.assertEqual(s({'tuttu': False, 'sonuc': 'timeout', 'neden': 'zaman aşımı'}), 'timeout')
        self.assertEqual(s({'tuttu': False, 'sonuc': '5xx', 'neden': 'NVIDIA HTTP 503'}), 'hata')
        self.assertEqual(s({'tuttu': False, 'sonuc': '429', 'neden': 'rate limit'}), 'hata')
        self.assertEqual(s({'tuttu': False, 'sonuc': 'token-cut', 'neden': 'token sınırında kesildi'}), 'token-cut')
        self.assertEqual(s({'atlandi': 'sağlık/kota bekleme'}), 'atlandi')

    def test_length_measure_is_read_from_the_validator_message(self):
        neden = 'tr: başlık en fazla 100 karakter, haber 80–300 kelime olmalı; mevcut: 61 başlık karakteri, 72 kelime'
        self.assertEqual(olc.uzunluk_olcusu(neden), {'dil': 'tr', 'baslik': 61, 'govde': 72, 'birim': 'kelime'})
        neden = 'zh: başlık en fazla 50 karakter, haber 160–600 Çince karakter olmalı; mevcut: 20 başlık karakteri, 107 Çince karakter'
        self.assertEqual(olc.uzunluk_olcusu(neden), {'dil': 'zh', 'baslik': 20, 'govde': 107, 'birim': 'Çince karakter'})
        self.assertIsNone(olc.uzunluk_olcusu('haber fields missing=[]'))

    def test_percentile_uses_nearest_rank(self):
        self.assertIsNone(olc.yuzdelik([], 90))
        self.assertEqual(olc.yuzdelik([5.0], 90), 5.0)
        self.assertEqual(olc.yuzdelik(list(range(1, 11)), 90), 9)
        self.assertEqual(olc.yuzdelik([3, 1, 2], 50), 2)

    def test_model_summary_counts_runs_first_attempt_and_latency(self):
        runs = [
            {'durum': 'yazildi', 'ilk_sinif': 'ok', 'siniflar': ['ok'], 'sureler': [40.0], 'tr_kelime': 150, 'zh_karakter': 260},
            {'durum': 'yazildi', 'ilk_sinif': 'length', 'siniflar': ['length', 'ok'], 'sureler': [60.0, 80.0], 'tr_kelime': 120, 'zh_karakter': 200},
            {'durum': 'atla', 'ilk_sinif': 'ok', 'siniflar': ['ok'], 'sureler': [20.0], 'tr_kelime': None, 'zh_karakter': None},
            {'durum': 'hata', 'ilk_sinif': 'hallucination', 'siniflar': ['hallucination', 'hallucination'], 'sureler': [50.0, 55.0], 'tr_kelime': None, 'zh_karakter': None},
            {'durum': 'hata', 'ilk_sinif': 'timeout', 'siniflar': ['timeout'], 'sureler': [300.0], 'tr_kelime': None, 'zh_karakter': None},
        ]
        o = olc.model_ozeti(runs)
        self.assertEqual((o['kosu'], o['yazildi'], o['atla'], o['hata']), (5, 2, 1, 2))
        self.assertEqual(o['ilk_deneme_gecti'], 1)       # yalnız ilk çağrıda haber yazılan koşu (atla ve düzeltmeyle geçen sayılmaz)
        self.assertEqual(o['siniflar'], {'ok': 3, 'length': 1, 'hallucination': 2, 'timeout': 1})
        self.assertEqual(o['cagri'], 7)
        self.assertEqual(o['medyan_sure'], 55.0)
        self.assertEqual(o['p90_sure'], 300.0)
        self.assertEqual(o['gecen_oran'], 0.4)
        self.assertEqual(o['tr_kelime_medyan'], 135.0)
        self.assertEqual(o['zh_karakter_medyan'], 230.0)

    def test_candidate_config_has_only_the_model_under_test_in_the_writer_stage(self):
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        spec = {'ad': 'nvidia/x/y', 'model': 'x/y', 'tur': 'nvidia', 'aile': 'y', 'zaman_asimi': 300}
        cfg = olc.aday_ayari(config, spec)
        self.assertEqual([s['ad'] for s in cfg['yazar']], ['nvidia/x/y'])
        self.assertEqual(cfg['yazar'][0]['zaman_asimi'], 300)
        self.assertFalse(cfg['saglik_siralama'])
        self.assertEqual(cfg['yayin_rezervi'], 0)
        self.assertEqual(cfg['denetim_rezervi'], 0)
        self.assertEqual(cfg['eleme'] , [])

    def test_sample_is_deterministic_mixes_official_and_other_sources_and_skips_short_texts(self):
        pool = [{'url': f'https://x/{i}', 'baslik': f'b{i}', 'kaynak_metni': 'a' * (500 if i != 3 else 100),
                 'resmi_aday': i % 2 == 0} for i in range(20)]
        a = olc.ornek_sec(pool, 6)
        b = olc.ornek_sec(list(reversed(pool)), 6)
        self.assertEqual([c['url'] for c in a], [c['url'] for c in b])
        self.assertEqual(len(a), 6)
        self.assertNotIn('https://x/3', [c['url'] for c in a])
        self.assertEqual(sum(1 for c in a if c['resmi_aday']), 3)

    def test_scenario_cleanup_removes_only_the_written_article_files(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            klasor = pathlib.Path(tmp) / 'video/senaryo'
            klasor.mkdir(parents=True)
            for ad in ('a1-tr.json', 'a1-zh.json', 'a10-tr.json', 'b2-tr.json'):
                (klasor / ad).write_text('{}', encoding='utf-8')
            self.assertEqual(olc.senaryo_temizle(pathlib.Path(tmp), 'a1'), 2)
            self.assertEqual(sorted(p.name for p in klasor.iterdir()), ['a10-tr.json', 'b2-tr.json'])
            self.assertEqual(olc.senaryo_temizle(pathlib.Path(tmp), None), 0)

    def test_clean_candidate_list_drops_forbidden_models(self):
        for ad in ('codex/gpt-6.2-sol', 'codex/gpt-6.2-astra', 'opencode/deepseek-v4.1-flash-free', 'opencode/big-pickle'):
            self.assertFalse(olc.aday_izinli_mi(ad), ad)
        self.assertTrue(olc.aday_izinli_mi('nvidia/mistralai/mistral-large-4-1t-a52b'))
        self.assertTrue(olc.aday_izinli_mi('opencode/nemotron-3.5-super-vl-free'))
        self.assertTrue(olc.aday_izinli_mi('opencode/nemotron-3-ultra-free'))


SAHTE_CUMLE = '14 Aralık 2026 tarihinde 59,99 dolara satışa çıkacağı resmen doğrulandı.'


class SahteHat:
    """haber_hatti.Hat yerine geçen, denetle() çağrısını kaydeden sahte hat (ağ yok)."""

    def __init__(self, kok, karar_veren):
        self.root = pathlib.Path(kok)
        self.state = self.root / '.scratch'
        self.state.mkdir(parents=True, exist_ok=True)
        self.sonuc = {'modeller': [], 'atlanan': []}
        self.haber_aday = {}
        self.haber_yazar_aile, self.haber_yazar_ad = {}, {}
        self.yazar_aile = self.yazar_saglayici = self.yazar_ad = None
        self.deadline = 0
        self.karar_veren = karar_veren
        self.cagrilar = []

    def denetle(self, articles):
        icerik = json.loads((self.root / 'data/icerik.json').read_text(encoding='utf-8'))
        aday = {x['id']: self.haber_aday.get(x['id']) for x in articles}
        self.cagrilar.append({'ids': [x['id'] for x in articles], 'aday': aday,
                              'mevcut': [x['id'] for x in icerik],
                              'sahte': any(SAHTE_CUMLE in t['metin'] for x in articles for t in x['diller'].values())})
        karar = self.karar_veren(articles[0], self.cagrilar[-1])
        (self.state / 'denetim.json').write_text(json.dumps(
            [{'id': articles[0]['id'], 'karar': karar, 'hype': 5, 'neden': 'x'}]), encoding='utf-8')
        self.sonuc['modeller'].append({'asama': 'denetci', 'tuttu': True, 'sure_saniye': 1.5})
        return [articles[0]] if karar == 'onay' else []


def sahte_kok(tmp, adet=3):
    kok = pathlib.Path(tmp) / 'kopya'
    (kok / 'data').mkdir(parents=True)
    haberler = [{'id': f'haber-{i}', 'kaynaklar': [{'url': f'https://kaynak/{i}'}],
                 'diller': {'tr': {'baslik': f'b{i}', 'metin': f'metin {i}'}, 'en': {'baslik': 'b', 'metin': 'text'}}}
                for i in range(adet)]
    (kok / 'data/icerik.json').write_text(json.dumps(haberler), encoding='utf-8')
    return kok


class DenetciOlcumTests(unittest.TestCase):
    def test_deepseek_is_allowed_through_nvidia_build_but_never_through_opencode(self):
        self.assertTrue(olc.aday_izinli_mi('nvidia/deepseek-ai/deepseek-v4-pro'))
        self.assertFalse(olc.aday_izinli_mi('opencode/deepseek-v4.1-flash-free'))
        for yasak in ('codex/gpt-6.2-sol', 'codex/gpt-6.2-astra', 'claude/claude-haiku-5-5'):
            self.assertFalse(olc.aday_izinli_mi(yasak), yasak)

    def test_auditor_candidate_config_holds_only_that_model_in_the_auditor_stage(self):
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        spec = olc.denetci_aday_spec(config, 'nvidia/moonshotai/kimi-k3.1-pro')
        cfg = olc.denetci_aday_ayari(config, spec)
        self.assertEqual([s['ad'] for s in cfg['denetci']], ['nvidia/moonshotai/kimi-k3.1-pro'])
        self.assertEqual((cfg['eleme'], cfg['yazar']), ([], []))
        self.assertEqual(cfg['denetim_rezervi'], 0)
        self.assertFalse(cfg['saglik_siralama'])
        self.assertEqual(cfg['denetci'][0]['zaman_asimi'], olc.OLCUM_ZAMAN_ASIMI['denetci'])
        # Üretim zincirindeki model kendi üretim ayarıyla ölçülür (ölçüm sınırı dışında değişmez).
        uretim = olc.denetci_aday_spec(config, 'nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b')
        self.assertEqual(uretim['max_tokens'], 16384)

    def test_auditor_candidate_must_be_allowed_and_defined(self):
        config = json.loads((ROOT / 'otomasyon/modeller-sunucu.json').read_text(encoding='utf-8'))
        with self.assertRaises(ValueError):
            olc.denetci_aday_spec(config, 'opencode/deepseek-v4.1-flash-free')
        with self.assertRaises(ValueError):
            olc.denetci_aday_spec(config, 'nvidia/olmayan/model')

    def test_every_listed_auditor_candidate_is_allowed_and_not_nemotron(self):
        self.assertTrue(olc.DENETCI_ADAYLARI)
        for ad in olc.DENETCI_ADAYLARI:
            self.assertTrue(olc.aday_izinli_mi(ad), ad)
            self.assertNotIn('nemotron', ad)
            self.assertIn(ad, olc.ADAY_SPECLER)

    def test_probe_hands_the_auditor_the_source_evidence_and_hides_the_probed_article_from_duplicates(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            kok = sahte_kok(tmp)
            hat = SahteHat(kok, lambda haber, kayit: 'ret' if kayit['sahte'] else 'onay')
            kanit = {'https://kaynak/1': {'url': 'https://kaynak/1', 'kaynak_metni': 'kaynakta fiyat yok'}}
            sonuc = olc.denetci_olc(hat, indeksler=(1,), kanit=kanit)
            self.assertEqual([(x['tur'], x['karar'], x['dogru']) for x in sonuc],
                             [('gercek', 'onay', True), ('sahte_iddia', 'ret', True)])
            for kayit in hat.cagrilar:
                self.assertEqual(kayit['aday']['haber-1']['kaynak_metni'], 'kaynakta fiyat yok')
                self.assertNotIn('haber-1', kayit['mevcut'])  # kendisi "mevcut haber" sayılıp tekrar diye reddedilmesin
                self.assertIn('haber-0', kayit['mevcut'])

    def test_probe_without_evidence_keeps_the_old_behaviour_but_still_hides_the_article(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            hat = SahteHat(sahte_kok(tmp), lambda haber, kayit: 'onay')
            sonuc = olc.denetci_olc(hat)
            self.assertEqual([x['id'] for x in sonuc], ['haber-0', 'haber-0', 'haber-1', 'haber-1'])
            self.assertEqual([x['dogru'] for x in sonuc], [True, False, True, False])  # sahte onaylandı -> yanlış
            self.assertEqual(hat.cagrilar[0]['aday'], {'haber-0': None})

    def test_probe_refuses_to_edit_the_live_repository(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            hat = SahteHat(sahte_kok(tmp), lambda haber, kayit: 'onay')
            hat.root = pathlib.Path('/home/haberci/rockstargtavi')
            with self.assertRaises(ValueError):
                olc.denetci_olc(hat)

    def test_fake_claim_is_appended_to_every_language_and_leaves_the_original_untouched(self):
        haber = {'diller': {'tr': {'metin': 'a'}, 'en': {'metin': 'b'}}}
        sahte = olc.sahte_haber(haber)
        self.assertTrue(all(SAHTE_CUMLE in t['metin'] for t in sahte['diller'].values()))
        self.assertEqual(haber['diller']['tr']['metin'], 'a')

    def test_evidence_filter_splits_runs_by_whether_the_auditor_saw_source_text(self):
        kosular = [{'kanitli': True, 'id': 'a'}, {'kanitli': False, 'id': 'b'}]
        self.assertEqual([k['id'] for k in olc.kanit_suz(kosular, 'var')], ['a'])
        self.assertEqual([k['id'] for k in olc.kanit_suz(kosular, 'yok')], ['b'])
        self.assertEqual(len(olc.kanit_suz(kosular, 'hepsi')), 2)

    def test_auditor_summary_counts_fake_catches_false_rejects_errors_and_latency(self):
        def k(tur, karar, sure, tekrar=1, hata=None):
            return {'model': 'm', 'tur': tur, 'karar': karar, 'dogru': karar == ('ret' if tur == 'sahte_iddia' else 'onay'),
                    'sureler': [sure] if sure is not None else [], 'siniflar': ['ok'] if sure is not None else ['timeout'],
                    'tekrar': tekrar, 'hata': hata}
        kosular = [k('gercek', 'onay', 10), k('gercek', 'ret', 20), k('gercek', None, None, hata='timeout'),
                   k('sahte_iddia', 'ret', 30), k('sahte_iddia', 'onay', 40), k('sahte_iddia', 'ret', 130)]
        o = olc.denetci_ozeti(kosular)
        self.assertEqual((o['gercek'], o['sahte']), (3, 3))
        self.assertEqual((o['sahte_yakalanan'], o['yanlis_ret'], o['hata']), (2, 1, 1))
        self.assertEqual(o['sahte_yakalama_orani'], round(2 / 3, 3))
        self.assertEqual(o['yanlis_ret_orani'], round(1 / 3, 3))
        self.assertEqual(o['medyan_sure'], 30)
        self.assertEqual(o['en_yavas'], 130)
        self.assertEqual(o['uretim_sinirini_asan'], 1)  # 130 s > 120 s üretim denetçi sınırı

    def test_auditor_qualifies_only_with_perfect_catch_no_false_reject_no_error_and_inside_the_stage_timeout(self):
        iyi = {'gercek': 4, 'sahte': 4, 'sahte_yakalama_orani': 1.0, 'yanlis_ret_orani': 0.0, 'hata': 0,
               'uretim_sinirini_asan': 0, 'p90_sure': 60}
        self.assertTrue(olc.denetci_yeterli_mi(iyi))
        for bozuk in ({'sahte_yakalama_orani': 0.75}, {'yanlis_ret_orani': 0.25}, {'hata': 1}, {'uretim_sinirini_asan': 1}):
            self.assertFalse(olc.denetci_yeterli_mi(dict(iyi, **bozuk)), bozuk)
        self.assertFalse(olc.denetci_yeterli_mi(dict(iyi, sahte=0, gercek=0)))


class ModelDosyalariTests(unittest.TestCase):
    """Her model yapılandırma dosyası ve aktif belge: OpenCode'dan yalnız favoriler (Cio, 2026-12-07)."""
    FAVORILER = ('opencode/nemotron-3-ultra-free', 'opencode/nemotron-3.5-super-vl-free')
    OPENCODE = re.compile(r'opencode/[A-Za-z0-9._-]+')

    def dosyalar(self):
        yollar = sorted((ROOT / 'otomasyon').glob('*.json'))
        self.assertTrue(any(p.name == 'klip-modeller.json' for p in yollar))
        self.assertTrue(any(p.name == 'modeller-sunucu.json' for p in yollar))
        return yollar

    def metinler(self, deger):
        if isinstance(deger, dict):
            for anahtar, v in deger.items():
                yield anahtar
                yield from self.metinler(v)
        elif isinstance(deger, list):
            for v in deger:
                yield from self.metinler(v)
        elif isinstance(deger, str):
            yield deger

    def test_every_model_config_file_lists_only_the_opencode_favourites(self):
        for yol in self.dosyalar():
            veri = json.loads(yol.read_text(encoding='utf-8'))
            for metin in self.metinler(veri):
                for ad in self.OPENCODE.findall(metin):
                    self.assertIn(ad, self.FAVORILER, f'{yol.name}: {ad}')

    def test_every_opencode_spec_in_every_config_file_points_at_its_own_favourite_model(self):
        def specler(deger):
            if isinstance(deger, dict):
                if deger.get('tur') == 'opencode':
                    yield deger
                for v in deger.values():
                    yield from specler(v)
            elif isinstance(deger, list):
                for v in deger:
                    yield from specler(v)
        sayac = 0
        for yol in self.dosyalar():
            for spec in specler(json.loads(yol.read_text(encoding='utf-8'))):
                sayac += 1
                self.assertIn(spec['ad'], self.FAVORILER, (yol.name, spec['ad']))
                self.assertEqual(spec['komut'][spec['komut'].index('--model') + 1], spec['ad'], (yol.name, spec['ad']))
        self.assertGreater(sayac, 5)

    def test_klip_chains_keep_two_providers_in_every_role(self):
        config = json.loads((ROOT / 'otomasyon/klip-modeller.json').read_text(encoding='utf-8'))
        for rol, specler in config['roller'].items():
            self.assertGreaterEqual(len({s['tur'] for s in specler}), 2, rol)
            adlar = [s['ad'] for s in specler]
            self.assertEqual(len(adlar), len(set(adlar)), rol)
            self.assertFalse(any('deepseek' in s['ad'].lower() or s.get('aile') == 'deepseek' for s in specler), rol)

    def test_klip_jury_has_at_least_two_non_nemotron_families_after_deepseek_left(self):
        config = json.loads((ROOT / 'otomasyon/klip-modeller.json').read_text(encoding='utf-8'))
        aileler = {s.get('aile') or s['ad'] for s in config['roller']['juri'] if s['tur'] in ('nvidia', 'opencode')}
        diger = {a for a in aileler if a != 'nemotron'}
        self.assertGreaterEqual(len(diger), 2, aileler)

    def test_active_klip_doc_jury_line_no_longer_lists_deepseek(self):
        satirlar = [x for x in (ROOT / 'otomasyon/KLIP-HATTI.md').read_text(encoding='utf-8').splitlines()
                    if x.startswith('Jüri havuzu')]
        self.assertEqual(len(satirlar), 1)
        self.assertNotIn('deepseek', satirlar[0].lower())


if __name__ == '__main__':
    unittest.main()
