"""YouTube sözleşmeleri: ağ, hesap, ASR/model çağrısı gerektirmez."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]/'tools'))
import klip_youtube as q
import klip_derleme as kd
import klip_konusma as k
import yayin_klip as y

INFO = {'id': 'abcdefghijk', 'channel_id': 'UCtest', 'uploader_id': '@Örnek',
        'channel': 'Örnek', 'title': 'Bir olay', 'upload_date': '20261118',
        'duration': 1300, 'live_status': 'not_live'}
CFG = {**y.AYAR_VARSAYILAN, **q.AYAR}
SETTINGS = {'ayar': CFG, 'yayincilar': [{'ad': 'Örnek', 'platform': 'kick', 'kanal': 'test',
    'etkin': True, 'ayar': CFG, 'youtube_kanallari': [{'kanal_id': 'UCtest', 'tanitici': 'Örnek'}]}]}


class KimlikVeSüzme(unittest.TestCase):
    def test_video_adresleri(self):
        for url in ('youtube:abcdefghijk', 'https://youtu.be/abcdefghijk?t=10',
                    'https://www.youtube.com/watch?v=abcdefghijk&list=x',
                    'https://youtube.com/live/abcdefghijk'):
            self.assertEqual(q.video_id(url), 'abcdefghijk')
        for url in ('https://evil.com/watch?v=abcdefghijk', 'youtube:bad', 'kick:abc'):
            self.assertIsNone(q.video_id(url))

    def test_liste_suzme_nedenleri(self):
        for extra, reason in [({'webpage_url': 'https://youtube.com/shorts/abcdefghijk'}, 'shorts'),
            ({'availability': 'subscriber_only'}, 'uyelere_ozel_veya_ozel'),
            ({'live_status': 'post_live'}, 'canli_veya_islenmemis'),
            ({'is_live': True}, 'canli_veya_islenmemis'),
            ({'duration': 299}, 'cok_kisa'), ({'duration': None}, 'sure_bilinmiyor'),
            ({'upload_date': None}, 'tarih_bilinmiyor'), ({'upload_date': '20260101'}, 'eski')]:
            self.assertEqual(q.atlama_nedeni({**INFO, **extra}, CFG, 1795046400), reason)
        self.assertIsNone(q.atlama_nedeni(INFO, CFG, 1795046400))

    def test_yan_kanallar_kapali_kick_kalir(self):
        # Canlı ayar dosyasına bağlı: Cio panelden yayıncı ekleyip çıkarınca bozulmamalı (sayılar sabit değil).
        ayar = y.ayar_yukle()
        kick = [p for p in ayar['yayincilar'] if p['platform'] == 'kick']
        self.assertGreaterEqual(len(kick), 1)
        self.assertGreaterEqual(len(ayar['yayincilar']), 1)
        for p in ayar['yayincilar']:
            self.assertIn(p['platform'], ('kick', 'youtube'))
            acik = [c for c in p.get('youtube_kanallari', []) if c['etkin']]
            self.assertEqual(q.yayin_kaydi(p), acik)          # yalnız etkin yan kanallar taranır

    def test_tara_tekrari_islenmisi_ve_sekmeleri(self):
        calls = []
        def get(url, **kwargs):
            calls.append(url)
            return {'entries': [INFO]} if kwargs.get('flat') else INFO
        with tempfile.TemporaryDirectory() as d:
            y.durum_isaretle(pathlib.Path(d), 'youtube:abcdefghijk', durum='islendi')
            r = q.tara(SETTINGS, d, simdi=1795046400, getir=get)
        self.assertEqual(r['yeni'], [])
        self.assertEqual(len(r['atlanan_islenmis']), 1)
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0].endswith('/videos') and calls[1].endswith('/streams'))

    def test_tara_tarih_flatte_yoksa_tekil_bilgi(self):
        flat = {k:v for k,v in INFO.items() if k != 'upload_date'}
        get = Mock(side_effect=[{'entries': [flat]}, INFO, {'entries': []}])
        with tempfile.TemporaryDirectory() as d:
            r = q.tara(SETTINGS, d, simdi=1795046400, getir=get)
        self.assertEqual(len(r['yeni']), 1)
        self.assertEqual(get.call_count, 3)


class AltyaziVeHeatmap(unittest.TestCase):
    def test_json3_kelime_ofsetleri_ve_html(self):
        r = q.altyazi_json3({'events': [{'tStartMs': 1000, 'dDurationMs': 3000,
            'segs': [{'utf8': 'Merhaba &amp;', 'tOffsetMs': 0}, {'utf8': 'dünya', 'tOffsetMs': 1200}]}]})
        self.assertEqual((r[0]['bas'], r[0]['bit']), (1, 4))
        self.assertEqual(r[0]['metin'], 'Merhaba & dünya')
        self.assertTrue(r[0]['altyazi'])

    def test_kayan_satir_gelecek_evente_tasmaz(self):
        r = q.altyazi_json3({'events': [
            {'tStartMs': 0, 'dDurationMs': 20000, 'segs': [{'utf8': 'bir'}]},
            {'tStartMs': 4000, 'dDurationMs': 1000, 'segs': [{'utf8': 'iki'}]}]})
        self.assertEqual(r[-1]['bit'], 5)
        self.assertEqual(q.altyazi_json3({'events': []}), [])

    def test_otomatik_turkce_oncelik(self):
        http = Mock(return_value=json.dumps({'events': [{'tStartMs': 0, 'dDurationMs': 1000, 'segs': [{'utf8': 'Türkçe'}]}]}))
        r, lang = q.altyazi_al({'automatic_captions': {'tr-orig': [{'ext':'json3','url':'orig'}],
            'tr': [{'ext':'json3','url':'tr'}]}}, http)
        self.assertEqual(lang, 'tr-orig')
        http.assert_called_once_with('orig')

    def test_bos_altyazi_whisper_gerektirir(self):
        self.assertEqual(q.altyazi_al({}, Mock()), ([], None))

    def test_heatmap_yerel_tepe_ve_mesafe(self):
        points = [{'start_time': i*10, 'end_time': (i+1)*10, 'value': v}
                  for i,v in enumerate([.1,.8,.2,.9,.2])]
        self.assertEqual(q.heatmap_tepeleri(points, mesafe=10), [{'sn':15.,'deger':.8},{'sn':35.,'deger':.9}])
        self.assertEqual(q.heatmap_tepeleri(points), [{'sn':35.,'deger':.9}])
        self.assertEqual(q.heatmap_tepeleri(None), [])


class PaketVeCiftKaynak(unittest.TestCase):
    def test_normalle_ve_paket(self):
        v=q.normalle(INFO, SETTINGS)
        c={'no':1,'zirve_sn':100, 'zirve_zaman':'1:40','puan':70,'klip_baslangic_sn':80,'klip_bitis_sn':120}
        p=y.paket_json(v,c,pathlib.Path('x.mp4'),{})
        self.assertEqual(p['platform'],'youtube')
        self.assertEqual(p['vod_id'],INFO['id'])
        self.assertEqual(p['vod_zaman_damgali_url'],'https://youtu.be/abcdefghijk?t=80')
        self.assertEqual(p['yayin_basligi'],'Bir olay')
        self.assertEqual(y.klip_metinleri(v)['kaynak'],'Kaynak: youtube.com/@Örnek')
        self.assertFalse(p['yayinlandi'])

    def test_tarih_sure_baslik_yakinsa_inceleme(self):
        a={'platform':'youtube','yayinci':'Test','sure_sn':10000,'tarih':'2026-11-18','baslik':'COD 4 final beyler'}
        b={**a,'platform':'kick','sure_sn':10050,'tarih':'2026-11-17'}
        self.assertEqual(q.ayni_yayin(a,b),'muhtemel_ayni_yayin_inceleme')
        self.assertEqual(q.ayni_yayin(a,{**b,'baslik':'başka bir oyun'}),'belirsiz')
        self.assertEqual(q.ayni_yayin(a,{**b,'yayinci':'Başka'}),'farkli')

    def test_kurgulu_kayit_dokum_ile_teklenir(self):
        text='Bugün arkadaşım bir kapı açtı ve içeriden bir adam çıktı sonra ikisi de şaşırıp bir süre güldü.'
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'cikti'/'test'/'klip-01.json'
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps({'platform':'kick','yayinci':'Örnek','dokum_metni':text}),encoding='utf-8')
            v=q.normalle(INFO, SETTINGS)
            self.assertEqual(q.metin_tekrar({'dokum_metni':text},v,d),str(p))
            self.assertIsNone(q.metin_tekrar({'dokum_metni':'Merhaba dünya'},v,d))

    def test_metin_tekrar_ve_tr_kucuk_none_dokumde_cokmez(self):
        text='Bugün arkadaşım bir kapı açtı ve içeriden bir adam çıktı sonra ikisi de şaşırıp bir süre güldü.'
        self.assertEqual(y.tr_kucuk(None), '')
        self.assertEqual(y.oyun_belirtecleri(None), [])
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'cikti'/'test'/'klip-01.json'
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps({'platform':'kick','yayinci':'Örnek','dokum_metni':None}),encoding='utf-8')
            v=q.normalle(INFO, SETTINGS)
            self.assertIsNone(q.metin_tekrar({'dokum_metni':text},v,d))
            self.assertIsNone(q.metin_tekrar({'dokum_metni':None},v,d))

    def test_referans_iki_ayri_ses_parcasi(self):
        item={'klip_baslangic_sn':290,'klip_bitis_sn':330}
        q.ses_referanslari(item,[{'aralik':[0,300],'youtube_ses':'a.wav','ses_bas_sn':0},
                                {'aralik':[300,600],'youtube_ses':'b.wav','ses_bas_sn':285}])
        self.assertEqual(item['konusma_ses_referansi']['dosya'],'a.wav')
        self.assertEqual(item['konusma_son_ses_referansi']['dosya'],'b.wav')


class Istemci(unittest.TestCase):
    def test_bot_engelinde_tek_geri_dusme(self):
        run=Mock(side_effect=[RuntimeError("Sign in to confirm you're not a bot"), {'id':'ok'}])
        value, client=q.istemciyle(run)
        self.assertEqual(client,'android,ios,tv')
        self.assertEqual(run.call_count,2)
        self.assertEqual(run.call_args[0][0]['extractor_args']['youtube']['player_client'],['android','ios','tv'])

    def test_normal_basari_yedek_yok(self):
        run=Mock(return_value={})
        self.assertEqual(q.istemciyle(run),({},'normal'))
        self.assertEqual(run.call_count,1)

    def test_uyelik_ve_ag_hatasi_bot_sayilmaz(self):
        for error in ('members-only', 'timed out'):
            run=Mock(side_effect=RuntimeError(error))
            with self.assertRaises(RuntimeError): q.istemciyle(run)
            self.assertEqual(run.call_count,1)

    def test_iki_istemci_de_engelliyse_hata(self):
        run=Mock(side_effect=RuntimeError('not a bot'))
        with self.assertRaises(RuntimeError):q.istemciyle(run)
        self.assertEqual(run.call_count,2)

    def test_gecici_indirme_hatasi_bir_kez_yeniden_denenir(self):
        islem=Mock(side_effect=[Exception('ffmpeg exited with code 3436169992'),'tamam'])
        with patch.object(q.time,'sleep'):
            self.assertEqual(q.dene(islem),'tamam')
        self.assertEqual(islem.call_count,2)

    def test_kalici_indirme_hatasi_runtimeerror_olur(self):
        islem=Mock(side_effect=Exception('ffmpeg exited with code 1'))
        with patch.object(q.time,'sleep'):
            with self.assertRaises(RuntimeError) as c: q.dene(islem)
        self.assertIn('ffmpeg',str(c.exception))
        self.assertEqual(islem.call_count,2)

    def test_uyelik_hatasi_yeniden_denenmez(self):
        islem=Mock(side_effect=Exception('Join this channel: members-only'))
        with self.assertRaises(RuntimeError): q.dene(islem)
        self.assertEqual(islem.call_count,1)


YAS_METIN=('ERROR: [youtube] abcdefghijk: Sign in to confirm your age. This video may be inappropriate '
           'for some users. Use --cookies-from-browser or --cookies for the authentication.')


class YasSiniri(unittest.TestCase):
    def test_yas_engeli_bot_sayilmaz(self):
        self.assertTrue(q.yas_engeli(RuntimeError(YAS_METIN)))
        self.assertFalse(q.bot_engeli(RuntimeError(YAS_METIN)))
        self.assertTrue(q.bot_engeli(RuntimeError("Sign in to confirm you're not a bot")))
        self.assertFalse(q.yas_engeli(RuntimeError("Sign in to confirm you're not a bot")))

    def test_cerez_yolu_env_ve_varsayilan(self):
        with tempfile.TemporaryDirectory() as d:
            with patch.dict(os.environ):
                os.environ['KLIP_YT_CEREZ']=str(pathlib.Path(d)/'ozel.txt')
                self.assertEqual(q.cerez_dosyasi(), pathlib.Path(d)/'ozel.txt')
                os.environ.pop('KLIP_YT_CEREZ')
                os.environ['LOCALAPPDATA']=d
                self.assertEqual(q.cerez_dosyasi(),
                    pathlib.Path(d)/'rockstargtavi-sosyal'/'youtube-cerez.txt')

    def test_yas_siniri_cerez_dosyasi_varsa_cookiefile_ile_bir_kez(self):
        with tempfile.TemporaryDirectory() as d:
            cerez=pathlib.Path(d)/'youtube-cerez.txt'
            cerez.write_text('# test sahte dosya\n', encoding='utf-8')
            run=Mock(side_effect=[RuntimeError(YAS_METIN), {'id':'ok'}])
            with patch.dict(os.environ, {'KLIP_YT_CEREZ': str(cerez)}):
                value, client=q.istemciyle(run)
        self.assertEqual((value, client), ({'id':'ok'}, 'cerez'))
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0][0][0], {})
        self.assertEqual(run.call_args_list[1][0][0], {'cookiefile': str(cerez)})

    def test_yas_siniri_cerez_dosyasi_yoksa_acik_hata_ve_yedek_yok(self):
        with tempfile.TemporaryDirectory() as d:
            yol=pathlib.Path(d)/'yok.txt'
            run=Mock(side_effect=[RuntimeError(YAS_METIN)])
            with patch.dict(os.environ, {'KLIP_YT_CEREZ': str(yol)}):
                with self.assertRaises(RuntimeError) as c: q.istemciyle(run)
        self.assertIn('çerez dosyası yok', str(c.exception))
        self.assertIn(str(yol), str(c.exception))
        self.assertEqual(run.call_count, 1)
        for call in run.call_args_list:
            self.assertNotIn('extractor_args', call[0][0])   # android/ios/tv yedeği çalışmadı

    def test_yas_siniri_android_yedeginde_de_cerezle(self):
        with tempfile.TemporaryDirectory() as d:
            cerez=pathlib.Path(d)/'c.txt'
            cerez.write_text('# test sahte dosya\n', encoding='utf-8')
            run=Mock(side_effect=[RuntimeError("Sign in to confirm you're not a bot"),
                                  RuntimeError(YAS_METIN), {'id':'ok'}])
            with patch.dict(os.environ, {'KLIP_YT_CEREZ': str(cerez)}):
                value, client=q.istemciyle(run)
        self.assertEqual((value, client), ({'id':'ok'}, 'cerez'))
        self.assertEqual(run.call_count, 3)
        self.assertEqual(run.call_args[0][0], {'cookiefile': str(cerez)})

    def test_bot_engeli_degismedi_yas_yok(self):
        # Mevcut bot davranışı: yalnız bot/403 için android/ios/tv yedeği, çerez denenmez.
        with tempfile.TemporaryDirectory() as d:
            with patch.dict(os.environ, {'KLIP_YT_CEREZ': str(pathlib.Path(d)/'c.txt')}):
                run=Mock(side_effect=[RuntimeError("Sign in to confirm you're not a bot"), {'id':'ok'}])
                value, client=q.istemciyle(run)
        self.assertEqual(client,'android,ios,tv')
        self.assertEqual(run.call_count,2)

    def test_yas_siniri_dene_yeniden_denemez(self):
        islem=Mock(side_effect=Exception(YAS_METIN))
        with patch.object(q.time,'sleep') as sl:
            with self.assertRaises(RuntimeError): q.dene(islem)
        self.assertEqual(islem.call_count,1)
        sl.assert_not_called()
        islem=Mock(side_effect=q.CerezDosyasiYok('yaş sınırlı video: çerez dosyası yok (x)'))
        with patch.object(q.time,'sleep') as sl:
            with self.assertRaises(RuntimeError) as c: q.dene(islem)
        self.assertEqual(islem.call_count,1)
        self.assertIn('çerez dosyası yok', str(c.exception))
        sl.assert_not_called()


class DerlemeYasSiniri(unittest.TestCase):
    def _sonuc(self, code, stdout='', stderr=''):
        return Mock(returncode=code, stdout=stdout, stderr=stderr)

    def test_ytdlp_calistir_yas_siniri_cerezle_bir_kez(self):
        with tempfile.TemporaryDirectory() as d:
            cerez=pathlib.Path(d)/'c.txt'
            cerez.write_text('# test sahte dosya\n', encoding='utf-8')
            calls=[self._sonuc(1, stderr=YAS_METIN), self._sonuc(0, stdout='{}')]
            with patch.dict(os.environ, {'KLIP_YT_CEREZ': str(cerez)}), \
                 patch.object(kd.subprocess, 'run', side_effect=calls) as run:
                out=kd.ytdlp_calistir(['--dump-single-json', 'https://www.youtube.com/watch?v=abcdefghijk'])
        self.assertEqual(out, '{}')
        self.assertEqual(run.call_count, 2)
        cmd=run.call_args_list[1][0][0]
        self.assertIn('--cookies', cmd)
        self.assertEqual(cmd[cmd.index('--cookies')+1], str(cerez))
        self.assertNotIn('--extractor-args', cmd)

    def test_ytdlp_calistir_yas_siniri_cerez_yoksa_acik_hata(self):
        with tempfile.TemporaryDirectory() as d:
            yol=pathlib.Path(d)/'yok.txt'
            with patch.dict(os.environ, {'KLIP_YT_CEREZ': str(yol)}), \
                 patch.object(kd.subprocess, 'run', side_effect=[self._sonuc(1, stderr=YAS_METIN)]) as run:
                with self.assertRaises(kd.DerlemeHatasi) as c:
                    kd.ytdlp_calistir(['--skip-download', 'https://www.youtube.com/watch?v=abcdefghijk'])
        self.assertIn('çerez dosyası yok', str(c.exception))
        self.assertIn(str(yol), str(c.exception))
        self.assertEqual(run.call_count, 1)

    def test_ytdlp_calistir_bot_engelinde_android_yedegi_degismedi(self):
        calls=[self._sonuc(1, stderr="ERROR: Sign in to confirm you're not a bot"), self._sonuc(0, stdout='ok')]
        with patch.object(kd.subprocess, 'run', side_effect=calls) as run:
            self.assertEqual(kd.ytdlp_calistir(['x']), 'ok')
        self.assertIn('youtube:player_client=android,ios,tv', run.call_args_list[1][0][0])


    def test_js_secenekleri_node_varsa_cozucu_ve_uzak_bilesen(self):
        with patch.object(q.shutil, 'which', return_value='C:/node.exe'):
            self.assertEqual(q.js_secenekleri(), {'js_runtimes': {'node': {}}, 'remote_components': ['ejs:github']})
        with patch.object(q.shutil, 'which', return_value=None):
            self.assertEqual(q.js_secenekleri(), {})

    def test_bilgi_opts_js_secenekleriyle_yt_dlp_ye_gider(self):
        import types
        gorulen = {}
        class Sahte:
            def __init__(self, opts): gorulen.update(opts)
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def extract_info(self, *a, **k): return {'id': 'x'}
        modul = types.SimpleNamespace(YoutubeDL=Sahte)
        with patch.dict(sys.modules, {'yt_dlp': modul}), patch.object(q.shutil, 'which', return_value='node'):
            q.bilgi('https://www.youtube.com/watch?v=abcdefghijk')
        self.assertEqual(gorulen['js_runtimes'], {'node': {}})
        self.assertEqual(gorulen['remote_components'], ['ejs:github'])

    def test_analiz_kaynak_denetimi_ve_dokum_cumleleri_ekler(self):
        rows = [{'bas': float(i), 'bit': float(i + 9), 'metin': f'Cümle {i} tamam.', 'tam': True, 'bas_tam': True}
                for i in range(0, 200, 10)]
        for row in rows:
            t = row['bas']
            row['kelimeler'] = [{'bas': t, 'bit': t + 2, 'metin': 'Cümle'},
                                {'bas': t + 3, 'bit': t + 5, 'metin': f' {int(t)}'},
                                {'bas': t + 6, 'bit': t + 9, 'metin': ' tamam.'}]
        vod = q.normalle({**INFO, 'duration': 200}, SETTINGS)
        anlar = [
            {'puan': 7, 'gerekce': 'İlk olay.', 'anlasilir': True, 'bas_cumle': 1, 'son_cumle': 4, 'baslik': 'İlk olay başlığı'},
            {'puan': 6, 'gerekce': 'İkinci olay.', 'anlasilir': True, 'bas_cumle': 10, 'son_cumle': 13, 'baslik': 'İkinci olay başlığı'},
        ]
        tarayici = Mock(return_value=json.dumps({'pencereler': [{'id': 0, 'anlar': anlar}]}))
        tarayici.olcum = []
        denetci = Mock(return_value=json.dumps({'denetimler': [
            {'id': '0', 'onay': True, 'neden': 'Dökümde var.'},
            {'id': '1', 'onay': False, 'neden': 'Dökümde yok.'},
        ]}))
        denetci.olcum = []
        def model_sec(cfg, rol='klipler'):
            return denetci if rol == 'dogrulama' else tarayici
        with tempfile.TemporaryDirectory() as d, \
                patch.object(q, 'altyazi_al', return_value=([], None)), \
                patch.object(q, 'whisper_dokum', return_value=(rows, [{'aralik': [0, 200], 'youtube_ses': 'a.wav', 'ses_bas_sn': 0}])), \
                patch.object(k, 'ModelYolu', side_effect=model_sec):
            sonuc = q.analiz(vod, {**INFO, 'duration': 200}, d,
                             {**CFG, 'konusma': True, 'konusma_kaynak_denetimi': True}, 'ff', Mock())
        self.assertEqual(len(sonuc['klipler']), 1)
        klip = sonuc['klipler'][0]
        self.assertTrue(klip['konusma_kaynak_denetimi']['onay'])
        self.assertTrue(klip['dokum_cumleleri'])
        self.assertEqual(klip['dokum_kelimeleri'], [w for row in rows[1:5] for w in row['kelimeler']])
        self.assertTrue(any(e['neden'] == 'kaynak_vetosu' for e in sonuc['elenen']))


if __name__ == '__main__':
    unittest.main()
