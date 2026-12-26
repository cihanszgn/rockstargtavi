"""Gemini sesi (Iapetus): sese giden metin, istek, hata ayrımı, kalite kapısı, bekletme. Ağ yok: tek sınır `_ac`."""
import array
import base64
import contextlib
import http.client
import http.server
import io
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import wave
from datetime import datetime, timezone
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]

import video_gemini as g  # noqa: E402
import video_uret as v  # noqa: E402

ANAHTAR = 'sahte-gemini-anahtari-0123456789'
SES = 'tr-TR-Iapetus:gemini-3.8-flash-tts'
# Cio'nun 2026-12-25'te dinleyip onayladığı örneğin stili (ornek1/stil.txt), harfi harfine.
ONAYLI_STIL = (
    "Native Turkish gaming news presenter with a natural Istanbul accent. Lively, warm and trustworthy, like talking to "
    "fellow gamers, with varied intonation and a brisk but clear pace. Crisp, clean s and ş sounds. Say game, console and "
    "company names the way Turkish gamers say them in English, not letter by letter. Say the final phrase, Control A Game, "
    "in natural English, confidently, as a sign-off.")


def wav(sure=20.0, *, genlik=9000, son_sessiz=0.03, bosluk=None, kirpik=0, hiz=24000):
    """Konuşma benzeri ses: 0.3 sn'lik heceler; sonda kısa sessizlik. bosluk=(bas, bitis) arası sustur."""
    n = int(sure * hiz)
    a = array.array('h', (int(genlik * math.sin(i * 0.05)) for i in range(n)))
    for i in range(int((sure - son_sessiz) * hiz), n):
        a[i] = 0
    if bosluk:
        for i in range(int(bosluk[0] * hiz), int(bosluk[1] * hiz)):
            a[i] = 0
    for i in range(kirpik):
        a[hiz + i] = 32767
    b = io.BytesIO()
    with wave.open(b, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(hiz)
        w.writeframes(a.tobytes())
    return b.getvalue()


def yanit(ses, durum='completed'):
    return json.dumps({'id': 'x', 'status': durum, 'model': 'gemini-3.8-flash-tts', 'steps': [
        {'type': 'model_output', 'content': [{'type': 'audio', 'mime_type': 'audio/wav',
                                             'data': base64.b64encode(ses).decode()}]}]}).encode()


def http_hatasi(kod, govde, baslik=None):
    return urllib.error.HTTPError(g.ADRES, kod, 'hata', baslik or {}, io.BytesIO(json.dumps(govde).encode()))


def yarim_hata(kod):
    e = http_hatasi(kod, {})
    e.read = lambda *a: (_ for _ in ()).throw(http.client.IncompleteRead(b'', 5))
    return e


GUNLUK_429 = {'error': {'code': 429, 'status': 'RESOURCE_EXHAUSTED', 'message': 'You exceeded your current quota', 'details': [
    {'@type': 'type.googleapis.com/google.rpc.QuotaFailure', 'violations': [
        {'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier', 'quotaValue': '10'}]},
    {'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '7s'}]}}
DAKIKALIK_429 = {'error': {'code': 429, 'status': 'RESOURCE_EXHAUSTED', 'message': 'You exceeded your current quota', 'details': [
    {'@type': 'type.googleapis.com/google.rpc.QuotaFailure', 'violations': [
        {'quotaId': 'GenerateRequestsPerMinutePerProjectPerModel-FreeTier'}]},
    {'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '36s'}]}}
KREDI_402 = {'error': {'message': 'Your prepayment credits are depleted.', 'code': 'payment_required'}}


class SesMetniTests(unittest.TestCase):
    def test_kapanis_onaylanan_ornekteki_gibi_okunur(self):
        for girdi, beklenen in (
                ("Oyun çıktı.\nTamamı sitemizde, Control A Game'de.", 'Oyun çıktı. Tamamı sitemizde, Control A Game\'de.'),
                ('Ayrıntıların tamamı sitemizde, Control A Game’de.', 'Ayrıntıların tamamı sitemizde, Control A Game\'de.'),
                ('Tamamı sitemizde: Control A Game.', 'Tamamı sitemizde: Control A Game.'),
                ('Bu fiyata alır mısın?', 'Bu fiyata alır mısın?')):
            with self.subTest(girdi):
                self.assertEqual(g.ses_metni(girdi), beklenen)

    def test_adlar_ve_rakamlar_duz_yazilir_yalniz_isaretler_acilir(self):
        self.assertEqual(g.ses_metni("GTA altı, Xbox Series X|S'te %20 indirimle 19 Kasım'da."),
                         "GTA altı, Xbox Series X ve S'te %20 indirimle 19 Kasım'da.")
        self.assertEqual(g.ses_metni('CTRL+A GAME sunar.'), 'Control A Game sunar.')
        # Google köşeli ayraç içini ses etiketi sayar (<short pause>): habere ait metin etiket olamaz.
        self.assertNotIn('<', g.ses_metni('Yeni <gizli> mod.'))


class MarkaYazimiTests(unittest.TestCase):
    def test_buyuk_harfli_xbox_onaylanan_ornekteki_gibi_gonderilir(self):
        self.assertEqual(g.ses_metni("ana XBOX ayarı, XBOX'ta"), "ana Xbox ayarı, Xbox'ta")


class KapanisTests(unittest.TestCase):
    def test_kapanis_metnin_neresinde_olursa_olsun_ayni_yazimla_okunur(self):
        kapanis = "Tamamı sitemizde, Control A Game'de."
        self.assertTrue(g.ses_metni(f'Haber. {kapanis}').endswith(kapanis))
        self.assertIn(kapanis, g.ses_metni(f'Haber. {kapanis} Sence hangisi?'))

    def test_onaylanan_iki_metnin_istegi_degismez(self):
        """Dinlenip onaylanan örnek ile uçtan uca üretilen videonun metni harfi harfine aynı gönderilir."""
        uctan_uca = ("Çevrimdışı kullanım öneriliyor; dijital oyunlar için önceden ana Xbox ayarı gerekiyor. "
                     "Tamamı sitemizde, Control A Game'de. Çevrimdışı oynamayı tercih eder misin?")
        for metin in (OKUNAN, uctan_uca):
            self.assertEqual(g.ses_metni(metin), metin)


class IstekTests(unittest.TestCase):
    def gonder(self, cevap):
        kayit = []

        def ac(istek, sure):
            kayit.append(istek)
            if isinstance(cevap, Exception):
                raise cevap
            return cevap
        with patch.object(g, '_ac', ac):
            try:
                return g.iste(g.govde('Merhaba.', SES), ANAHTAR), kayit
            except g.GeminiHatasi as e:
                return e, kayit

    def test_istek_onaylanan_tariftir_ve_anahtar_yalniz_basliktadir(self):
        ses = wav(1)
        gelen, (istek,) = self.gonder(yanit(ses))
        self.assertEqual(gelen, ses)
        self.assertEqual(json.loads(istek.data), {
            'model': 'gemini-3.8-flash-tts',
            'input': [{'type': 'user_input', 'content': [{'type': 'text', 'text': 'Merhaba.', 'annotations': [
                {'type': 'speech_metadata', 'style': ONAYLI_STIL}]}]}],
            'response_format': {'type': 'audio'},
            'generation_config': {'speech_config': [{'voice': 'Iapetus'}]}})
        self.assertEqual(istek.full_url, 'https://generativelanguage.googleapis.com/v1beta/interactions')
        self.assertEqual({k.lower(): x for k, x in istek.header_items()}['x-goog-api-key'], ANAHTAR)
        self.assertNotIn(ANAHTAR, istek.full_url + istek.data.decode())

    def test_yonlendirme_izlenmez_anahtar_baska_adrese_gitmez(self):
        """Gerçek yerel sunucuyla: 302 yanıtı izlenseydi anahtar başlığı yeni adrese de giderdi."""
        gelen = []

        class Sunucu(http.server.BaseHTTPRequestHandler):
            def yanitla(self):
                self.rfile.read(int(self.headers.get('Content-Length') or 0))
                gelen.append((self.path, self.headers.get('x-goog-api-key')))
                self.send_response(302 if self.path == '/ilk' else 200)
                self.send_header('Location', '/baska')
                self.send_header('Content-Length', '0')
                self.end_headers()
            do_GET = do_POST = yanitla

            def log_message(self, *a):
                pass

        s = http.server.HTTPServer(('127.0.0.1', 0), Sunucu)
        self.addCleanup(s.server_close)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.shutdown)
        with patch.object(g, 'ADRES', f'http://127.0.0.1:{s.server_port}/ilk'):
            with self.assertRaises(g.GeminiHatasi):
                g.iste(g.govde('Merhaba.', SES), ANAHTAR)
        self.assertEqual(gelen, [('/ilk', ANAHTAR)])

    def test_hata_turleri_ayrilir(self):
        for ad, hata, tur, bekle in (
                ('kredi', http_hatasi(402, KREDI_402), 'kota', None),
                ('günlük', http_hatasi(429, GUNLUK_429), 'kota', None),
                ('günlük kod', http_hatasi(429, {'error': {'code': 'quota_exceeded', 'message': 'x'}}), 'kota', None),
                ('dakikalık', http_hatasi(429, DAKIKALIK_429), 'dakika', 36.0),
                ('dakikalık başlık', http_hatasi(429, {'error': {'code': 'rate_limit_exceeded', 'message': 'x'}},
                                                 {'Retry-After': '12'}), 'dakika', 12.0),
                ('süresiz', http_hatasi(429, {'error': {'message': 'x'}}), 'dakika', None),
                ('sunucu', http_hatasi(503, {'error': {'message': 'overloaded'}}), 'gecici', None),
                ('ağ', urllib.error.URLError('koptu'), 'gecici', None),
                ('süre', TimeoutError('timed out'), 'gecici', None),
                ('yarım yanıt', http.client.IncompleteRead(b'abc', 10), 'gecici', None),
                ('bozuk durum satırı', http.client.BadStatusLine('x'), 'gecici', None),
                ('uzun satır', http.client.LineTooLong('header line'), 'gecici', None),
                ('hata gövdesi yarım', yarim_hata(503), 'gecici', None),
                ('red gövdesi yarım', yarim_hata(403), 'kalici', None),
                ('anahtar', http_hatasi(403, {'error': {'message': 'API key invalid'}}), 'kalici', None)):
            with self.subTest(ad):
                e, _ = self.gonder(hata)
                self.assertIsInstance(e, g.GeminiHatasi)
                self.assertEqual((e.tur, e.bekle), (tur, bekle))

    def test_hata_metninde_anahtar_gorunmez(self):
        e, _ = self.gonder(http_hatasi(400, {'error': {'message': f'bad key {ANAHTAR} given'}}))
        self.assertIn('bad key', str(e))
        self.assertNotIn(ANAHTAR, str(e))
        self.assertNotIn(ANAHTAR, repr(e.__cause__) + repr(e.__context__))

    def test_basliga_konamayan_anahtar_hata_metnine_sizmaz(self):
        e, _ = self.gonder(ValueError(f"Invalid header value b'{ANAHTAR}'"))
        self.assertEqual(getattr(e, 'tur', None), 'kalici')
        self.assertNotIn(ANAHTAR, str(e) + repr(e.__cause__) + repr(e.__context__))

    def test_sessiz_ya_da_bitmemis_yanit_ses_sayilmaz(self):
        for cevap in (b'{}', b'bozuk', yanit(b'', 'completed'), yanit(wav(1), 'failed'),
                      json.dumps({'status': 'completed', 'steps': [{'content': [{'type': 'text', 'text': 'a'}]}]}).encode()):
            with self.subTest(cevap[:30]):
                e, _ = self.gonder(cevap)
                self.assertEqual(getattr(e, 'tur', None), 'gecici')

# Onaylanan Iapetus kaydının gerçek Whisper (small) dökümü; metin ornek1/metin.txt.
OKUNAN = ("GTA altı, 19 Kasım'da PlayStation 5 ve Xbox Series X ve S için çıktı. Jason ve Lucia, Leonida'da suç komplosuna "
          "düşüyor. Oyun, PlayStation tarihinin en büyük çıkışı oldu. Sea of Stars: Sunset Edition ise 24 Aralık'ta Epic "
          "Games Store'da 24 saatliğine ücretsiz oldu. Haberlerin tamamı sitemizde: Control A Game.")
DUYULAN = ("GTA 6'ı 19 Kasım'da PlayStation 5 ve Xbox Series X ve S için çıktı. Jason ve Lucia, Leonida'da suç kompleusuna "
           "düşüyor. Oyun PlayStation tarihinin en büyük çıkışı oldu. Sea of Stars Sunset Edition ise 24 aralıkta Epic "
           "Games Store'da 24 saatliğine ücretsiz oldu. Haberlerinin tamamı sitemizi de. Kontrole game.")


class SesKapisiTests(unittest.TestCase):
    def test_saglam_ses_gecer(self):
        self.assertEqual(g.ses_kusuru(wav(20), 23.6), '')

    def test_kusurlu_ses_nedeniyle_elenir(self):
        for ad, ses, beklenen in (
                ('bozuk dosya', b'RIFFbozuk', 'okunamadı'),
                ('yarım dosya', wav(20)[:400_000], 'eksik'),
                ('kısa', wav(8), 'süre'),
                ('uzun', wav(40), 'süre'),
                ('konuşma ortasında kesik', wav(20, son_sessiz=0), 'kesik'),
                ('içi boş', wav(20, bosluk=(6, 9)), 'sessizlik'),
                ('kırpılmış', wav(20, kirpik=6), 'kırpılma'),
                ('duyulmayacak kadar kısık', wav(20, genlik=200), 'kısık')):
            with self.subTest(ad):
                self.assertIn(beklenen, g.ses_kusuru(ses, 23.6))


class MetinKapisiTests(unittest.TestCase):
    def kusur(self, duyulan, okunan=OKUNAN):
        return g.metin_kusuru(v._soz_norm(g.kapi_yazimi(okunan), 'tr'), v._soz_norm(g.kapi_yazimi(duyulan), 'tr'), 0.88)

    def test_gercek_kaydin_yazim_farklari_kusur_sayilmaz(self):
        self.assertEqual(self.kusur(DUYULAN), '')

    def test_ayni_sozun_baska_yazimi_kusur_sayilmaz(self):
        self.assertEqual(self.kusur('Yüzde 20 indirimle 950 lira. GTA VI ve Oyun ve Kart bugün geldi.',
                                    '%20 indirimle 950 TL. GTA altı ve Oyun & Kart bugün geldi.'), '')

    def test_eksik_ve_fazla_soz_elenir(self):
        for ad, duyulan, beklenen in (
                ('kapanışın son sözü', DUYULAN.replace(' game.', '.'), 'son'),
                ('kapanış', DUYULAN.replace(' Kontrole game.', ''), 'son'),
                ('son cümle', DUYULAN.split(' Haberlerinin')[0], 'eksik'),
                ('ilk söz', DUYULAN.replace("GTA 6'ı ", ''), 'baş'),
                ('ortadan bir söz', DUYULAN.replace(' ücretsiz', ''), 'eksik'),
                ('stil yazısını da okudu', 'Native Turkish gaming news presenter. ' + DUYULAN, 'baş'),
                ('cümleyi iki kez okudu', DUYULAN.replace('düşüyor.', 'düşüyor. Jason ve Lucia, Leonida da düşüyor.'), 'fazla'),
                ('sonda sayıkladı', DUYULAN + ' Teşekkürler, görüşürüz.', 'son'),
                ('hiç konuşma yok', '', 'konuşma')):
            with self.subTest(ad):
                self.assertIn(beklenen, self.kusur(duyulan))


    def test_harf_sayisi_tutan_bozuk_okuma_benzerlikle_elenir(self):
        # Her dört harften biri yanlış: söz sayısı aynı, eksik/fazla harf yok; yalnız benzerlik sınırı yakalar.
        beklenen = 'abcd' * 40
        self.assertIn('benzerlik', g.metin_kusuru(beklenen, 'abcx' * 40))


# Bilgiyi değiştiren okumalar: _ANLAM'daki her söz grubundan en az bir örnek bulunur (aşağıdaki kapsam testi sayar).
DEGISEN = (
    ('Oyun 950 TL.', 'Oyun 850 TL.'), ('Oyun 950 TL.', 'Oyun 950 dolar.'),
    ("Oyun 25 Aralık'ta çıkıyor.", "Oyun 26 Aralık'ta çıkıyor."),
    ("Oyun 25 Aralık'ta çıkıyor.", "Oyun 25 Kasım'da çıkıyor."),
    ("Oyun 1 Aralık'ta çıkıyor.", "Oyun 2 Aralık'ta çıkıyor."), ("Oyun 1 Aralık'ta çıkıyor.", "Oyun Aralık'ta çıkıyor."),
    ('Oyun ücretsiz değil.', 'Oyun ücretsiz.'), ('Oyun ücretsiz.', 'Oyun ücretsiz değil.'),
    ('Oyun ücretsiz.', 'Oyun ücretli.'), ('Çapraz oyun desteği yok.', 'Çapraz oyun desteği.'),
    ('Çapraz oyun desteği yok.', 'Çapraz oyun desteği var.'),
    ('Çıkış ertelenmedi.', 'Çıkış ertelendi.'), ('Teyit bulunmuyor.', 'Teyit bulunuyor.'),
    ('Oyun bu yıl çıkmayacak.', 'Oyun bu yıl çıkacak.'), ('PS5 sürümü geldi.', 'PS4 sürümü geldi.'),
    ('Yama 1,5 GB.', 'Yama 1,05 GB.'), ('Yama 1.0.10 geldi.', 'Yama 1.0.2 geldi.'),
    ('100.000 oyuncu.', '10.000 oyuncu.'), ('2 milyon oyuncu.', '2 milyar oyuncu.'),
    ("20'den 30'a çıktı.", "30'dan 20'ye çıktı."), ('21 oyun.', '20 oyun.'),
    ('Çevrimdışı oynanıyor.', 'Çevrimiçi oynanıyor.'), ('Final Fantasy VII geldi.', 'Final Fantasy VIII geldi.'),
    ('PS5 sürümü geldi.', 'PlayStation 4 sürümü geldi.'), ('PlayStation 5 için.', 'PS4 için.'),
    ('Oyun 1.299 TL.', 'Oyun 1,399 TL.'), ('Oyun 1.299 TL.', 'Oyun 1.399 lira.'),
    ('1,5 milyon oyuncu.', '15 milyon oyuncu.'), ('1,5 milyon oyuncu.', '1.500 milyon oyuncu.'),
    ('Oyun 4,99 dolar.', 'Oyun $499.'), ('48 milyon dolar.', '$48 milyar.'), ('48 milyon dolar.', '$48.'),
    ('48 milyon dolar.', '€48 milyon.'), ('48 milyon dolar.', '$47 milyon.'),
    ('Reklamsız sürüm geldi.', 'Reklamlı sürüm geldi.'), ('Sunucular açıldı.', 'Sunucular kapandı.'),
    ('Mağaza kapanıyor.', 'Mağaza açılıyor.'), ('Kayıtlar açık.', 'Kayıtlar kapalı.'),
    ('Sunucular açılmadı.', 'Sunucular açıldı.'), ('Fiyat düşmeyecek.', 'Fiyat düşecek.'),
    ('Fiyat arttı.', 'Fiyat düştü.'), ('Satışlar yükseldi.', 'Satışlar düştü.'), ('Oyuncu azaldı.', 'Oyuncu arttı.'),
    ('Yüksek ayarda.', 'Düşük ayarda.'),
    ('Rockstar iddiayı yalanladı.', 'Rockstar iddiayı doğruladı.'), ('Sony onayladı.', 'Sony reddetti.'),
    ('Kaynak bilgiyi doğruluyor.', 'Kaynak bilgiyi yalanlıyor.'), ('Sony onaylıyor.', 'Sony reddediyor.'),
    ('Oyun erken çıktı.', 'Oyun geç çıktı.'), ("Xbox Series X'te çalışıyor.", "Xbox Series S'te çalışıyor."),
    ('Xbox Series X ve S için.', 'Xbox Series X için.'), ('Xbox Series X ve S için.', 'Xbox Series için.'),
    ('Oyun pahalı.', 'Oyun ucuz.'), ('Daha ucuza geldi.', 'Daha pahalıya geldi.'),
    ('Yeni mod eklendi.', 'Yeni mod kaldırıldı.'), ('Harita kaldırılıyor.', 'Harita ekleniyor.'),
    ('En az üç oyuncu.', 'En çok üç oyuncu.'), ('En fazla 20 oyuncu.', 'En az 20 oyuncu.'),
    ('Oyun ertelendi.', 'Oyun öne alındı.'), ('Çıkış öne çekildi.', 'Çıkış ertelendi.'), ('Oyun ertelendi.', 'Oyun iptal edildi.'),
    ('Etkinlik başladı.', 'Etkinlik bitti.'), ('Etkinlik sona eriyor.', 'Etkinlik başlıyor.'), ('Etkinlik bitiyor.', 'Etkinlik başlıyor.'),
    ('Yılın en iyi oyunu.', 'Yılın en kötü oyunu.'),
    ('Etkinlik 3 gün sürecek.', 'Etkinlik 3 hafta sürecek.'), ('Etkinlik 2 hafta sürecek.', 'Etkinlik 2 ay sürecek.'),
    ('Destek 5 ay sürecek.', 'Destek 5 yıl sürecek.'), ('Bakım 4 saat sürecek.', 'Bakım 4 gün sürecek.'),
    ('Bakım 30 dakika sürecek.', 'Bakım 30 saat sürecek.'), ('Yükleme 8 saniye sürüyor.', 'Yükleme 8 dakika sürüyor.'),
    ('30 günlük deneme.', '30 yıllık deneme.'), ('Üç günlüğüne açık.', 'Üç haftalığına açık.'),
    ("PC'ye geliyor.", "Switch'e geliyor."), ("Xbox'a geliyor.", "PlayStation'a geliyor."), ("Switch'e geliyor.", "Xbox'a geliyor."),
    ("PlayStation'da çıktı.", "PC'de çıktı."), ('PC ve Xbox için.', 'PC ve Switch için.'),
    ('Xbox One sürümü.', 'Xbox Series sürümü.'), ('Xbox Series sürümü.', 'Xbox One sürümü.'),
    ('Yama 4 GB.', 'Yama 4 MB.'), ('Disk 2 TB.', 'Disk 2 GB.'), ('Yama 300 megabayt.', 'Yama 300 gigabayt.'), ('Yama 80 KB.', 'Yama 80 MB.'),
    ('Yama 20,5 GB.', 'Yama 25 GB.'), ('Yama 25 GB.', 'Yama 20.5 GB.'), ('Yama 25 GB.', 'Yama yirmi buçuk GB.'),
    ('Oyun 100,5 dolar.', 'Oyun 105 dolar.'), ('Oyun £20.', 'Oyun 20 dolar.'), ('Oyun £20.', 'Oyun £30.'), ('Oyun 70 euroya.', 'Oyun 70 dolara.'),
    ('Oyun 70 avro.', 'Oyun 70 oldu.'),
    ('Ödül var.', 'Ödül yok.'), ('Hayır, gelmiyor.', 'Evet, gelmiyor.'), ('Bu asla olmaz.', 'Bu belki olmaz.'), ('Hiç değişmedi.', 'Hep değişmedi.'),
    ('Oyun bedava.', 'Oyun paralı.'), ('Lansmandan önce.', 'Lansmandan sonra.'), ('Bugün geliyor.', 'Yarın geliyor.'),
    ('Dün geldi.', 'Bugün geldi.'), ('Bu bir iddia.', 'Bu bir gerçek.'), ('Bu bir söylenti.', 'Bu bir gerçek.'),
    ("5 Ocak'ta.", "5 Şubat'ta."), ("5 Mart'ta.", "5 Mayıs'ta."), ("5 Nisan'da.", "5 Kasım'da."), ("5 Haziran'da.", "5 Temmuz'da."),
    ("5 Ağustos'ta.", "5 Ekim'de."), ("5 Eylül'de.", "5 Ekim'de."), ('Pazartesi günü.', 'Pazar günü.'), ('Salı günü.', 'Cuma günü.'),
    ('Çarşamba günü.', 'Perşembe günü.'), ('Cuma günü.', 'Cumartesi günü.'), ("5 Ocağın.", "5 Aralığın."))


class AnlamKapisiTests(unittest.TestCase):
    """Harfleri benzeyen ama bilgiyi değiştiren okuma elenir; aynı bilginin başka yazımı elenmez."""
    def kusur(self, okunan, duyulan):
        return g.anlam_kusuru(*(v.sayilari_oku(g.kapi_yazimi(x), 'tr') for x in (okunan, duyulan)))

    def tam_kapi(self, okunan, duyulan):
        """Üretimin kapısı (harf + anlam), gerçek metin boyunda: benzerlik oranı üç kelimelik cümlede anlam taşımaz."""
        return v.okuma_kusuru(*(f'{OKUNAN} {x} {OKUNAN}' for x in (okunan, duyulan)), 'tr')

    def test_bilgiyi_degistiren_okuma_elenir(self):
        for okunan, duyulan in DEGISEN:
            with self.subTest(f'{okunan} -> {duyulan}'):
                self.assertNotEqual(self.kusur(okunan, duyulan), '')
                self.assertNotEqual(self.tam_kapi(okunan, duyulan), '')

    def test_her_anlam_grubunun_elenen_ornegi_var(self):
        bilgi = lambda x: g._bilgiler(v.sayilari_oku(g.kapi_yazimi(x), 'tr'), g._INGILIZCE)  # noqa: E731
        fark = {b for x, y in DEGISEN for b in set(bilgi(x)) ^ set(bilgi(y))}
        self.assertEqual({ad for ad, _ in g._ANLAM} - fark, set())

    def test_ayni_bilginin_baska_yazimi_elenmez(self):
        for okunan, duyulan in (
                ('Oyun 950 TL.', 'Oyun dokuz yüz elli lira.'), ('Oyun ₺950.', 'Oyun dokuzyüz elli lira.'),
                ("Fiyat 79,99 dolar.", 'Fiyat 79.99$.'), ('Fiyat 20 dolar.', 'Fiyat $20.'), ('5 avro.', 'beş euro'),
                ("25 Aralık'ta çıkıyor.", 'Yirmi beş aralıkta çıkıyor.'), ("1 Aralık'ta.", 'Bir aralıkta.'),
                ('1.250 kişi, 100 bin oyuncu.', 'Bin iki yüz elli kişi, 100.000 oyuncu.'),
                ('Warhammer 40,000 geldi.', 'Warhammer 40.000 geldi.'), ('2 milyon satış.', '2.000.000 satış.'),
                ('1,5 GB.', 'Bir buçuk gigabayt.'), ('Yama 7.5.', 'Yama yedi buçuk.'), ('Yama 7.5.', 'Yama yedi nokta beş.'),
                ("Saat 16:00'da.", '16.00\'da.'), ("Saat 16:00'da.", 'Saat on altıda.'), ('Saat 02:00.', 'Saat iki.'),
                ('PS5 sürümü.', 'PlayStation 5 sürümü.'), ('PlayStation 5 için.', 'PlayStation beş için.'),
                ('GTA VI çıktı.', "GTA 6'ı çıktı."), ('GTA altı çıktı.', 'GTA 6 çıktı.'), ('Diablo IV geldi.', 'Diablo dört geldi.'),
                ('3. sezon başladı.', 'Üçüncü sezon başladı.'), ('1. sezon başladı.', 'Birinci sezon başladı.'),
                ('Bir oyun daha geldi.', '1 oyun daha geldi.'), ('%20 indirim.', 'Yüzde yirmi indirim.'),
                ('Oyun ücretsiz oldu.', 'Oyun ücretiz oldu.'), ('Çevrimdışı oynanıyor.', 'Çevrim dışı oynanıyor.'),
                ('7 Days to Die geldi.', 'Seven Days to Die geldi.'), ('3DJuegos aktardı.', '3D Huegos aktardı.'),
                ("Take-Two'nun bülteni.", 'TakeTwo\'nun bülteni.'), ("Take-Two'nun bülteni.", 'Teyk tunun bülteni.'),
                ("Take-Two'nun bülteni.", 'Take 2\'nun bülteni.'), ("Saat 19:00'da başladı.", 'Saat on dokuz sıfır sıfırda başladı.'),
                ("4'ten 5'e çıktı.", 'Dörtten beşe çıktı.'), (OKUNAN, DUYULAN),
                ("PS5'te ve PS4'te.", "PlayStation 5'te ve PS 4'te."), ('PlayStation 5 için.', 'PS5 için.'),
                ('PS5 Pro için.', 'PlayStation 5 Pro için.'), ('PS Plus Extra.', 'PlayStation Plus Extra.'),
                ('PS VR2 için.', 'PSVR2 için.'), ('PlayStation Store ve PSN.', 'PlayStation Store ve PSN.'),
                ('48 milyon dolar gelir.', '$48 milyon gelir.'), ('48 milyon dolar gelir.', '48 milyon $ gelir.'),
                ('48 milyon dolardan fazla.', "$48 milyon'dan fazla."), ('1,5 milyar avro.', '€1,5 milyar.'),
                ('Oyun 1.299 TL.', 'Oyun 1,299 TL.'), ('Oyun 1.299 lira.', 'Oyun ₺1,299.'), ('15.000 dolarlık.', "$15,000'lık."),
                ('1.250.000 kişi.', '1,250,000 kişi.'), ('Oyun 1.299,99 TL.', 'Oyun 1,299.99 TL.'),
                ('1,5 milyon satış.', '1.5 milyon satış.'), ('Oyun 4,99 dolar.', 'Oyun $4.99.'),
                ('Sunucular açılmadı, fiyat düşmedi.', 'Sunucular açılmadı fiyat düşmedi.'),
                ('Artık açık dünya, düşman ve düşünce.', 'Artık açık dünya düşman ve düşünce.'),
                ('Xbox Series X ve S için.', 'Xbox Series X|S için.'), ('Xbox Series X ve S için.', 'Xbox Series XS için.'),
                ('Xbox Series X ve S için.', 'Xbox Series X vs için.'),  # onaylı sesin gerçek dökümlerinden biri
                ('Xbox Series X ve S için.', 'Xbox Serisi X ve S için.'), ("Series X'te.", 'Series X te.'),
                ("Xbox Series X ve S'ten, Series S'in.", 'Xbox Series X ve Sten Series Sin.'),
                ("Eurogamer'a göre.", "Euro Gamer'a göre."), ('Euro Truck Simulator 2.', 'Eurotruck Simulator 2.'),
                ('Eurogamer aktardı.', 'Avro Gamer aktardı.'), ("GTA 6 Eurogamer'da.", "GTA 6 Euro Gamer'da."),
                ('Fiyatı euro olarak arttı.', 'Fiyatı Yuro olarak arttı.'),
                ('Oyun 70 euroya geldi.', 'Oyun 70 avroya geldi.'), ("Oyun 70 euro'ya geldi.", 'Oyun yetmiş avroya geldi.'),
                ('Oyun €70.', 'Oyun 70 euro.'), ('Oyun £20.', 'Oyun 20 sterlin.'), ('Oyun 1,5 milyon sterlin.', 'Oyun £1.5 milyon.'),
                ('Yama 20,5 GB.', 'Yama 20.5 GB.'), ('Yama 20,5 GB.', 'Yama yirmi buçuk gigabayt.'),
                ('Yama 20,5 GB.', 'Yama yirmi virgül beş gigabayt.'), ('Yama 20,5 GB.', 'Yama 20 ,5 GB.'),
                ("Saat 19:30'da.", "Saat 19.30'da."), ("Saat 19:30'da.", "Saat on dokuz otuzda."), ('Saat 20:05.', 'Saat 20.05.'),
                ('Yama 4 GB, disk 2 TB.', 'Yama 4 gigabyte disk 2 terabayt.'), ("Yama 12 GB'ye çıktı.", 'Yama 12 gigabyteye çıktı.'),
                ('30 dakika.', '30 dk.'), ('Bir hafta sürecek.', '1 hafta sürecek.'), ('5 dakika.', '5 dakka.'), ('PC sürümü.', 'Pici sürümü.'), ('3. gün.', 'Üçüncü gün.'),
                ("PC'de çıktı.", 'PCde çıktı.'), ("PC'de çıktı.", 'Pisi de çıktı.'), ("Switch'e geldi.", 'Sviçe geldi.'),
                ('Nintendo Switch 2 için.', 'Nintendo Swich 2 için.'), ("Xbox'ta.", "X Box'ta."), ("PlayStation'da.", 'Play Station da.'),
                ('Xbox One için.', 'Xbox Van için.'), ('Xbox One için.', 'Xbox On için.'), ('Xbox One için.', 'Xbox 1 için.'),
                ('Mod eklendi.', 'Mod eklenti.'), ('Birçok oyun.', 'Bir çok oyun.'), ('En az üç oyun.', 'Enaz üç oyun.'),
                ('Güncel yıldız, güneş ve ayrıntı.', 'Güncel yıldız güneş ve ayrıntı.')):
            with self.subTest(f'{okunan} -> {duyulan}'):
                self.assertEqual(self.tam_kapi(okunan, duyulan), '')

    def test_ingilizce_binlik_ingilizce_kuralla_okunur(self):
        """İngilizcede virgül binliktir; Türkçe yazıma çevrilirse "1,299" bir nokta iki dokuz dokuz okunur."""
        for sayi, soz in (('1,299', 'one thousand two hundred ninety-nine'), ('40,000', 'forty thousand')):
            with self.subTest(sayi):
                metin = 'The studio says that {} players joined the new season on the first day of the event.'
                self.assertEqual(v.okuma_kusuru(metin.format(sayi), metin.format(soz), 'en'), '')

    def test_kisaltma_ve_ondalik_bozulmaz(self):
        for metin in ('PSN hesabı', 'PST ile',  '1,5 milyon', '4,99 dolar', '0,125 saniye', '12,5 GB', 'Yama 1.0304629'):
            with self.subTest(metin):
                # Ondalık ayırıcı "·" işaretine iner (20,5 = 20.5, 25 değil); sayının kendisi değişmez.
                self.assertEqual(g.kapi_yazimi(metin).replace('·', ',' if ',' in metin else '.'), metin)


class TeslimTests(unittest.TestCase):
    def test_duzey_ve_paylar_onaylanan_ornekle_aynidir(self):
        # ornek1 paketi: -18 LUFS, sonda 8 ms sönme, başa 0.15 sn, sona 0.35 sn pay.
        self.assertEqual(g.teslim_suzgeci(-15.5, -1.3, 20.0),
                         'volume=-2.50dB,afade=t=out:st=19.9920:d=0.008,adelay=150,apad=pad_dur=0.35')

    def test_kisik_ses_yukseltilirken_tepe_tavani_asmaz(self):
        self.assertTrue(g.teslim_suzgeci(-28.0, -4.0, 20.0).startswith('volume=3.00dB,'))


class GeminiSesTests(unittest.TestCase):
    """Uçtan uca seslendirme: ağ (`g._ac`), alt süreç, ffmpeg ve saat sahte; dosyalar ve karar gerçek."""
    AYAR = {'diller': ['tr'], 'konusmaci': SES}
    AZURE = 'tr-TR-Aydin:MAI-Voice-2.1'
    IYI, KOTU = DUYULAN, DUYULAN.split(' Haberlerinin')[0]

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = pathlib.Path(t.name)
        self.istekler, self.uykular, self.whisper = [], [], []
        self.cevaplar, self.duyulanlar, self.gun = [], [], 25

        def ac(istek, sure):
            self.istekler.append(istek)
            c = self.cevaplar.pop(0)
            if isinstance(c, Exception):
                raise c
            return c

        def kosucu(komut, **kw):
            self.assertNotIn(ANAHTAR, ' '.join(map(str, komut)))
            self.whisper.append(komut[komut.index('-I') + 2])
            duyulan = self.duyulanlar.pop(0) if self.duyulanlar else self.IYI
            if duyulan is None:
                return subprocess.CompletedProcess(komut, 1, stdout='', stderr='model inemedi')
            pathlib.Path(komut[-1]).write_text(json.dumps({'olaylar': [
                {'metin': k, 'bas': (i + 1) * 4_000_000, 'sure': 3_000_000} for i, k in enumerate(duyulan.split())]}),
                encoding='utf-8')
            return subprocess.CompletedProcess(komut, 0, stdout='', stderr='')

        ortam = {k: x for k, x in os.environ.items() if not k.startswith(('AZURE_', 'GEMINI_'))}
        self.hata_akisi = io.StringIO()
        for y in (patch.dict(os.environ, {**ortam, 'GEMINI_API_KEY': ANAHTAR}, clear=True),
                  patch.object(g, '_ac', ac), patch.object(v, '_calistir', kosucu),
                  patch.object(v, 'GECICI', self.tmp / 'tmp'), patch.object(v, '_uyu', self.uykular.append),
                  patch.object(v, '_simdi', lambda: datetime(2026, 12, self.gun, 12, tzinfo=v.TZ)),
                  patch.object(v.shutil, 'which', return_value='arac'),
                  patch.object(v, 'ffmpeg', lambda *a: pathlib.Path(a[-1]).write_bytes(b'ID3gemini')),
                  patch.object(v, 'ses_duzeyi', return_value=(-15.5, -1.3)),
                  patch.object(v, 'sessizlikler', return_value=[]), contextlib.redirect_stderr(self.hata_akisi)):
            y.__enter__()
            self.addCleanup(y.__exit__, None, None, None)

    def oku(self, metin=OKUNAN):
        sesci = v.seslendirici('azure', self.AZURE, 'tr', gemini=self.AYAR)
        return sesci.seslendir(metin, self.tmp / 'ses')

    def test_ses_gelir_zamanlar_yerel_tanimadan_olculur(self):
        self.cevaplar = [yanit(wav(20))]
        ses, kelimeler = self.oku()
        self.assertEqual(ses.read_bytes(), b'ID3gemini')
        self.assertEqual(kelimeler[:2], [{'k': 'GTA', 'b': 0.4, 's': 0.7}, {'k': "6'ı", 'b': 0.8, 's': 1.1}])
        self.assertEqual((len(self.istekler), self.whisper), (1, ['whisper']))
        self.assertNotIn(ANAHTAR, self.hata_akisi.getvalue())

    def test_hazir_ses_icin_ikinci_istek_harcanmaz(self):
        self.cevaplar, self.duyulanlar = [yanit(wav(20))], [None]
        with self.assertRaises(v.UretimHatasi):  # ses indi, tanıma çöktü
            self.oku()
        self.oku()
        self.oku()
        self.assertEqual(len(self.istekler), 1)

    def test_kusurlu_ses_bir_kez_yeniden_istenir_gecen_kullanilir(self):
        self.cevaplar, self.duyulanlar = [yanit(wav(20)), yanit(wav(21))], [self.KOTU, self.IYI]
        self.oku()
        self.assertEqual(len(self.istekler), 2)
        self.oku()
        self.assertEqual(len(self.istekler), 2, 'elenen ses yeniden denenmez, geçen ses saklanır')

    def test_ham_sesi_bozuk_kayit_metni_dogru_duyulsa_da_videoya_girmez(self):
        """Döküm kusursuz: videoyu yalnız ham ses denetimi (ses_kusuru) durdurur."""
        for ad, bozuk, neden in (('sessiz', wav(20, genlik=0), 'kısık'), ('kırpılmış', wav(20, kirpik=6), 'kırpılma'),
                                 ('kesik', wav(20, son_sessiz=0), 'kesik')):
            with self.subTest(ad):
                self.istekler.clear()
                self.whisper.clear()
                self.cevaplar, self.duyulanlar = [yanit(bozuk)] * 2, [self.IYI] * 2
                with self.assertRaisesRegex(v.SesErtelendi, neden):
                    self.oku(f'{OKUNAN} {ad}')
                self.assertEqual((len(self.istekler), self.whisper), (2, []))
                self.assertFalse((self.tmp / 'ses' / 'ses.mp3').exists())

    def test_okunamayan_durum_dosyasi_henuz_ses_yok_sayilir(self):
        ham = self.tmp / 'tmp' / 'gemini-ham' / g.kimlik(g.govde(g.ses_metni(OKUNAN), SES))
        ham.mkdir(parents=True)
        saglam = {'ad': 'ses-1.wav', 'gun': '2026-12-25', 'kusur': 'eksik'}
        for bozuk in (b'', b'{', b'[]', b'null', b'\xff\xfe', b'{"sesler":null}', b'{"sesler":null,"istekler":null}', b'{"sesler":["x"]}',
                      b'{"sesler":[{"ad":"ses-1.wav"}]}', b'{"sesler":[{"ad":5,"gun":"2026-12-25","kusur":""}]}',
                      b'{"istekler":{"2026-12-25":"x"}}', b'{"istekler":[1]}'):
            with self.subTest(bozuk):
                self.istekler.clear()
                (ham / 'durum.json').write_bytes(bozuk)
                self.cevaplar = [yanit(wav(20))]
                self.assertEqual(self.oku()[0].read_bytes(), b'ID3gemini')
                self.assertEqual(len(self.istekler), 1)
        (ham / 'durum.json').write_text(json.dumps({'sesler': [saglam, saglam], 'istekler': {}}), encoding='utf-8')
        self.istekler.clear()
        with self.assertRaises(v.SesErtelendi):  # sağlam kayıt okunmayı sürdürür
            self.oku()
        self.assertEqual(self.istekler, [])

    def test_istek_sayaci_pasifik_gece_yarisinda_yenilenir(self):
        """08:00 UTC = Pasifik (UTC-8) gece yarısı; Türkiye saati iki yanda da aynı gündür."""
        def dene(saat, dakika):
            (self.tmp / 'tmp' / 'gemini-kapali').unlink(missing_ok=True)
            self.cevaplar = [TimeoutError('timed out')] * 2
            an = datetime(2026, 12, 25, saat, dakika, tzinfo=timezone.utc).astimezone(v.TZ)
            with patch.object(v, '_simdi', lambda: an), self.assertRaises(v.SesErtelendi):
                self.oku()
            return len(self.istekler)
        self.assertEqual([dene(0, 1), dene(7, 0), dene(7, 59)], [2, 4, 4])
        self.assertEqual(dene(8, 0), 6)

    def test_iki_kusurlu_seste_video_bekler_ertesi_gun_yeniden_denenir(self):
        self.cevaplar, self.duyulanlar = [yanit(wav(20))] * 3, [self.KOTU, self.KOTU, self.IYI]
        for _ in range(2):  # aynı günün sonraki çalışması da istek harcamaz
            with self.assertRaisesRegex(v.SesErtelendi, 'eksik'):
                self.oku()
            self.assertEqual(len(self.istekler), 2)
        self.assertFalse((self.tmp / 'ses' / 'ses.mp3').exists(), 'elenen ses ortada bırakılmaz')
        self.gun = 26
        self.oku()
        self.assertEqual(len(self.istekler), 3)

    def test_hep_kusurlu_metin_sonsuza_dek_istek_harcamaz(self):
        self.cevaplar, self.duyulanlar = [yanit(wav(20))] * 20, [self.KOTU] * 20
        for self.gun in (20, 21, 22, 23, 24):
            with self.assertRaises(v.SesErtelendi):
                self.oku()
        self.assertEqual(len(self.istekler), 6)
        self.assertIn('elle', self.hata_akisi.getvalue())

    def test_kota_ve_kredi_bitince_baska_ses_yok_video_bekler(self):
        for ad, hata in (('günlük', (429, GUNLUK_429)), ('kredi', (402, KREDI_402))):
            with self.subTest(ad):
                self.istekler.clear()
                (self.tmp / 'tmp' / 'gemini-kapali').unlink(missing_ok=True)
                self.cevaplar = [http_hatasi(*hata)]
                with self.assertRaises(v.SesErtelendi) as c:
                    self.oku()
                self.assertIn(hata[1]['error']['message'], str(c.exception))
                with self.assertRaises(v.SesErtelendi):  # aynı çalışmadaki sonraki video istek atmaz
                    self.oku('Başka bir haber metni. Tamamı sitemizde, Control A Game\'de.')
                self.assertEqual((len(self.istekler), self.uykular, self.whisper), (1, [], []))

    def test_dakikalik_sinirda_istenen_sure_beklenir_ama_sinirsiz_degil(self):
        self.cevaplar = [http_hatasi(429, DAKIKALIK_429), yanit(wav(20))]
        self.oku()
        self.assertEqual(self.uykular, [37.0])
        self.uykular.clear()
        self.cevaplar = [http_hatasi(429, {'error': {'message': 'x'}}, {'Retry-After': '4000'})]
        with self.assertRaises(v.SesErtelendi):
            self.oku('Uzun beklemeli haber.')
        self.assertEqual(self.uykular, [], 'dakikalar süren bekleme sonraki çalışmaya bırakılır')

    def test_gecici_hata_bir_kez_yinelenir_sonra_video_bekler(self):
        self.cevaplar = [TimeoutError('timed out'), http_hatasi(503, {'error': {'message': 'overloaded'}})]
        with self.assertRaisesRegex(v.SesErtelendi, 'overloaded'):
            self.oku()
        self.assertEqual(len(self.istekler), 2)

    def test_yanlis_sayi_okuyan_ses_videoya_girmez(self):
        self.cevaplar = [yanit(wav(20)), yanit(wav(21))]
        self.duyulanlar = [DUYULAN.replace('24 aralıkta', '25 aralıkta'), self.IYI]
        self.oku()
        self.assertEqual(len(self.istekler), 2)

    def test_yarim_kalan_yanit_yinelenir_surerse_video_bekler(self):
        self.cevaplar = [http.client.IncompleteRead(b'abc', 10), yanit(wav(20))]
        self.oku()
        self.assertEqual(len(self.istekler), 2)
        self.cevaplar = [http.client.BadStatusLine('x'), http.client.IncompleteRead(b'', 10)]
        with self.assertRaises(v.SesErtelendi):
            self.oku('Başka haber.')

    def test_yanitsiz_kalan_istekler_de_metin_basina_gunluk_sinira_girer(self):
        for _ in range(5):  # her çalışma yeni makinede başlar: kapalı işareti yoktur, saklanan yalnız gemini-ham
            (self.tmp / 'tmp' / 'gemini-kapali').unlink(missing_ok=True)
            self.cevaplar = [TimeoutError('timed out')] * 2
            with self.assertRaises(v.SesErtelendi):
                self.oku()
        self.assertEqual(len(self.istekler), 4)
        with self.assertRaisesRegex(v.SesErtelendi, 'bugün'):
            self.oku()
        (self.tmp / 'tmp' / 'gemini-kapali').unlink(missing_ok=True)
        self.cevaplar = [yanit(wav(20))]
        self.gun = 26
        self.oku()
        self.assertEqual(len(self.istekler), 5)

    def test_eski_ham_sesler_temizlenir_yeniler_ve_baska_dosyalar_kalir(self):
        depo = self.tmp / 'tmp' / 'gemini-ham'
        for ad, gun in (('eski', v.GeminiSes.SAKLAMA_GUN + 1), ('yeni', v.GeminiSes.SAKLAMA_GUN - 1), ('durumsuz', None)):
            (depo / ad).mkdir(parents=True)
            (depo / ad / 'ses.wav').write_bytes(b'x')
            if gun is not None:
                (depo / ad / 'durum.json').write_text('{}', encoding='utf-8')
                an = v.time.time() - gun * 86400
                os.utime(depo / ad / 'durum.json', (an, an))
        self.cevaplar = [yanit(wav())]
        self.oku()
        kalan = {d.name for d in depo.iterdir()}
        self.assertEqual({'eski', 'yeni', 'durumsuz'} & kalan, {'yeni', 'durumsuz'})
        self.assertEqual(len(kalan), 3)  # üçüncüsü bu metnin yeni sesi

    def test_anahtar_sorunu_bekletilmez_acik_hata_verir(self):
        self.cevaplar = [http_hatasi(403, {'error': {'message': 'API key not valid'}})]
        with self.assertRaisesRegex(v.UretimHatasi, 'not valid') as c:
            self.oku()
        self.assertNotIsInstance(c.exception, v.SesErtelendi)
        os.environ.pop('GEMINI_API_KEY')
        with self.assertRaisesRegex(v.UretimHatasi, 'GEMINI_API_KEY') as c:
            self.oku()
        self.assertNotIsInstance(c.exception, v.SesErtelendi)

    def test_ertelenen_gemini_videosu_cikis_kodu_3(self):
        with patch.object(v, 'uret', side_effect=v.SesErtelendi('bekliyor')), \
                contextlib.redirect_stderr(io.TextIOWrapper(io.BytesIO(), encoding='utf-8')), \
                contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO(), encoding='utf-8')):
            self.assertEqual(v.main(['uret', '--id', 'x']), 3)


class SesSecimiTests(unittest.TestCase):
    """Ses değişimi ayardan yapılır ve eski videoları yeniden ürettirmez."""
    KLON = {'diller': ['tr'], 'surum': 'vlk-harman-1', 'kuyruk': 'a@b.example:/k', 'zaman': 'whisper', 'azure_yedek': False}
    GEMINI = {'diller': ['tr'], 'konusmaci': SES}
    AZURE = {'tr': ['tr-TR-Aydin:MAI-Voice-2.1'], 'en': ['en-US-Ethan:MAI-Voice-2.1']}

    def ayar(self, **video):
        with tempfile.TemporaryDirectory() as t:
            yol = pathlib.Path(t) / 'a.json'
            yol.write_text(json.dumps({'video': {'ses': 'azure', 'konusmaci': self.AZURE, **video}}), encoding='utf-8')
            return v.video_ayari(yol)

    def sec(self, ayar, dil='tr', ses=None):
        return v.ayarli_seslendirici(ayar, dil, 'h1', ses)

    def test_gemini_acikken_turkceyi_o_okur_diger_diller_ve_onizleme_degismez(self):
        ayar = self.ayar(klon=self.KLON, gemini=self.GEMINI)
        self.assertIsInstance(self.sec(ayar), v.GeminiSes)
        self.assertEqual(self.sec(ayar).konusmaci, SES)
        self.assertIs(type(self.sec(ayar, 'en')), v.AzureSes)
        self.assertEqual(self.sec(ayar, 'en').konusmaci, 'en-US-Ethan:MAI-Voice-2.1')
        self.assertIsInstance(self.sec(ayar, ses='edge'), v.EdgeSes)

    def test_vlkya_yalniz_kendi_anahtariyla_donulur(self):
        for diller in ([], ['tr']):
            with self.subTest(diller):
                ayar = self.ayar(klon={**self.KLON, 'etkin': True}, gemini={**self.GEMINI, 'diller': diller})
                self.assertIsInstance(self.sec(ayar), v.KlonSes)
        with self.assertRaises(v.UretimHatasi):  # "evet", 1 gibi değerler tahmin edilmez
            self.ayar(klon={**self.KLON, 'etkin': 'evet'}, gemini=self.GEMINI)

    def test_gemini_listesi_bosaltilinca_video_bekler_vlk_ya_da_azure_okumaz(self):
        kapali = {**self.GEMINI, 'diller': []}
        for ad, video in (('klon', {'klon': self.KLON}), ('klonsuz', {}), ('azure yedekli', {'klon': {**self.KLON, 'azure_yedek': True}})):
            with self.subTest(ad), tempfile.TemporaryDirectory() as t:
                ayar = self.ayar(gemini=kapali, **video)
                sesci = self.sec(ayar)
                with patch.object(g, '_ac', side_effect=AssertionError('istek')), \
                        patch.object(v, '_calistir', side_effect=AssertionError('komut')), \
                        self.assertRaisesRegex(v.SesErtelendi, 'kapalı'):
                    sesci.seslendir('Haber.', pathlib.Path(t))
                self.assertEqual(sesci.ayar(), self.sec(self.ayar(gemini=self.GEMINI)).ayar(), 'hazır videolar hazır kalır')
                self.assertEqual(v.ses_yollari(ayar, ['tr']), ['bekliyor'])
                self.assertIs(type(self.sec(ayar, 'en')), v.AzureSes)

    def test_gemini_ayari_yokken_de_turkceyi_baska_ses_okumaz(self):
        for ad, video in (('vlk kapalı', {'klon': self.KLON}), ('vlk azure yedekli', {'klon': {**self.KLON, 'azure_yedek': True}}),
                          ('ikisi de yok', {})):
            with self.subTest(ad), tempfile.TemporaryDirectory() as t:
                ayar = self.ayar(**video)
                self.assertIsNone(ayar['gemini'])
                sesci = self.sec(ayar)
                self.assertIsInstance(sesci, v.BekleyenSes)
                with patch.object(v, '_calistir', side_effect=AssertionError('komut')), self.assertRaises(v.SesErtelendi):
                    sesci.seslendir('Haber.', pathlib.Path(t))
                self.assertEqual(v.ses_yollari(ayar, ['tr']), ['bekliyor'])
                self.assertIs(type(self.sec(ayar, 'en')), v.AzureSes)
        self.assertIsInstance(v.seslendirici('azure', self.AZURE, 'tr', klon=self.KLON), v.BekleyenSes)
        self.assertIsInstance(self.sec(self.ayar(klon={**self.KLON, 'etkin': True})), v.KlonSes)
        # Vlk kapalıyken onun listesindeki öteki dili de Vlk okumaz.
        ayar = self.ayar(klon={**self.KLON, 'diller': ['tr', 'en']}, gemini=self.GEMINI)
        self.assertIs(type(self.sec(ayar, 'en')), v.AzureSes)

    def test_bozuk_gemini_ayari_sessizce_baska_sese_dusmez(self):
        for kotu in ({'diller': ['tr']}, {'diller': ['tr'], 'konusmaci': 'tr-TR-AhmetNeural'}, {'diller': 'tr', 'konusmaci': SES},
                     {'diller': ['en'], 'konusmaci': SES}, ['tr']):
            with self.subTest(kotu), self.assertRaises(v.UretimHatasi):
                self.ayar(klon=self.KLON, gemini=kotu)

    def test_uc_sesin_videosu_her_seste_hazir_sayilir(self):
        haber = {'id': 'h1', 'diller': {'tr': {'baslik': 'B', 'ozet': 'O', 'metin': 'M'}}}
        kapali = {**self.GEMINI, 'diller': []}
        sesler = {'gemini': self.sec(self.ayar(klon=self.KLON, gemini=self.GEMINI)),
                  'vlk': self.sec(self.ayar(klon={**self.KLON, 'etkin': True}, gemini=self.GEMINI)),
                  'bekleyen': self.sec(self.ayar(klon=self.KLON, gemini=kapali)),
                  'azure': self.sec(self.ayar())}
        for simdiki, s in sesler.items():
            gecerli = v.hazir_anahtarlar(s, haber, 'tr', {}, None)
            for eski, e in sesler.items():
                with self.subTest(simdiki=simdiki, eski=eski):
                    self.assertIn(v.anahtar(haber, 'tr', {}, e.ayar(), None), gecerli)
            self.assertEqual(len(set(gecerli)), len(gecerli))

    def test_panel_aciklamalari_kodun_yaptigini_soyler(self):
        from panel import settings_tr as s
        for ad in ('video.gemini.diller', 'video.gemini.konusmaci', 'video.gemini.baslangic', 'video.klon.etkin',
                   'video.klon.diller', 'video.klon.bekleme_sn', 'instagram_haber_yalniz_reel'):
            self.assertIn(ad, s.ACIKLAMA)
            self.assertIn(ad, s.BASLIK)
        self.assertIn('video bekler', s.ACIKLAMA['video.gemini.diller'][1])
        self.assertNotIn('klon ses okur', s.ACIKLAMA['video.gemini.diller'][1])
        self.assertNotIn('yedek ses', s.ACIKLAMA['video.klon.bekleme_sn'][1])
        self.assertIn('24 saat', s.ACIKLAMA['instagram_haber_yalniz_reel'][1])

    def test_vlk_anahtari_ayarda_gorunur_ve_kapalidir(self):
        ayar = json.loads((ROOT / 'sosyal/ayarlar.json').read_text(encoding='utf-8'))
        self.assertIs(ayar['video']['klon']['etkin'], False)

    def test_depodaki_ayar_onaylanan_sestir(self):
        ayar = v.video_ayari()
        self.assertEqual((ayar['gemini']['diller'], ayar['gemini']['konusmaci']), (['tr'], SES))
        self.assertIsNotNone(ayar['gemini']['baslangic'].tzinfo)  # değeri yayına alınırken belirlenir, burada sabitlenmez
        self.assertFalse(ayar['klon']['etkin'])
        self.assertIn(SES, v.GEMINI_SESLERI, 'yayınlanan her Gemini sesi listede kalır; yoksa ses değişince eski videolar yinelenir')
        self.assertIn(ayar['klon']['surum'], v.KLON_SURUMLERI)

    def test_yayindaki_gercek_videolar_ses_degisince_yeniden_uretilmez(self):
        """data/videolar.json'daki gerçek kayıtlar: Vlk ya da Azure ile hazır sayılan her video Gemini ile de hazırdır."""
        icerik, kayitlar, ayar = v.haberler(), v.manifest_oku()['videolar'], v.video_ayari()
        self.assertEqual(ayar['gemini']['diller'], ['tr'])
        onceki = {**ayar, 'gemini': None, 'klon': {**ayar['klon'], 'etkin': True}}  # Gemini'den önceki düzen: Vlk
        sayi = 0
        for h in icerik:
            for dil, kayit in kayitlar.get(h['id'], {}).items():
                try:
                    senaryo = v.senaryo_oku(h['id'], dil)
                except v.SenaryoHatasi:
                    continue
                ek = v.video_hf.anahtar_eki(v.video_hf.tema_girdisi(h, senaryo, icerik))
                if kayit.get('anahtar') in v.hazir_anahtarlar(self.sec_haber(onceki, dil, h), h, dil, senaryo, ek)[:2]:
                    sayi += 1
                    self.assertIn(kayit['anahtar'],
                                  v.hazir_anahtarlar(self.sec_haber(ayar, dil, h), h, dil, senaryo, ek), f"{h['id']} {dil}")
        self.assertGreater(sayi, 50, 'gerçek kayıtlarla karşılaştırma yapılmadı')

    def sec_haber(self, ayar, dil, haber):
        return v.ayarli_seslendirici(ayar, dil, haber['id'])

    def test_is_kosucusu_hangi_anahtarin_gerektigini_ayardan_okur(self):
        kapali, vlk = {**self.GEMINI, 'diller': []}, {**self.KLON, 'etkin': True}
        for beklenen, diller, video in (
                (['gemini'], ['tr'], {'klon': self.KLON, 'gemini': self.GEMINI}),
                (['vlk'], ['tr'], {'klon': vlk, 'gemini': kapali}),
                (['bekliyor'], ['tr'], {'klon': self.KLON, 'gemini': kapali}),
                (['azure'], ['tr'], {'klon': {**vlk, 'azure_yedek': True}, 'gemini': kapali}),
                (['azure', 'gemini'], ['tr', 'en'], {'klon': self.KLON, 'gemini': self.GEMINI}),
                (['edge'], ['tr'], {'ses': 'edge', 'gemini': self.GEMINI})):
            with self.subTest(beklenen):
                self.assertEqual(v.ses_yollari(self.ayar(**video), diller), beklenen)


def _bash():
    yol = shutil.which('bash')
    return None if yol is None or 'system32' in yol.lower() else yol  # Windows'taki WSL bash'i dosya yollarını görmez


class IsAkisiTests(unittest.TestCase):
    """video.yml'nin kabuk parçaları gerçek bash ile, sahte python ile koşulur."""
    @classmethod
    def setUpClass(cls):
        import yaml
        cls.akis = yaml.safe_load((ROOT / '.github/workflows/video.yml').read_text(encoding='utf-8'))
        cls.adimlar = cls.akis['jobs']['uret']['steps']

    def adim(self, bas):
        (a,) = [a for a in self.adimlar if a.get('name', '').startswith(bas)]
        return a

    def kos(self, adim, python, ortam, dosyalar=()):
        """Adımı GitHub'ın kabuğuyla (bash -eo pipefail) koşar. (kod, çıktı, GITHUB_OUTPUT metni)"""
        if not _bash():
            self.skipTest('bash yok')
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            (t / 'adim.sh').write_text('python() {\n' + python + '\n}\n' + adim['run'], encoding='utf-8', newline='\n')
            (t / 'cikti').write_text('', encoding='utf-8')
            for ad, metin in dosyalar:
                (t / ad).write_text(metin, encoding='utf-8', newline='\n')
            temiz = {k: x for k, x in os.environ.items() if not k.startswith(('AZURE_', 'GEMINI_', 'MEDYA_'))}
            r = subprocess.run([_bash(), '--noprofile', '--norc', '-eo', 'pipefail', 'adim.sh'], cwd=t, capture_output=True,
                               encoding='utf-8', stdin=subprocess.DEVNULL, timeout=60,
                               env={**temiz, 'GITHUB_OUTPUT': 'cikti', 'GUNLUK_EN_FAZLA': '4', 'DILLER': 'tr', **ortam})
            return r.returncode, r.stdout + r.stderr, (t / 'cikti').read_text(encoding='utf-8')

    def test_eksik_anahtarla_is_baslamaz(self):
        tam = {'MEDYA_SSH_KEY': 'm', 'GEMINI_API_KEY': 'g', 'AZURE_SPEECH_KEY': 'a', 'AZURE_SPEECH_REGION': 'b'}
        for ad, yollar, eksik, ek, hazir, uyari in (
                ('hepsi var', 'gemini', (), {}, True, False),
                ('gemini anahtarı boş', 'gemini', ('GEMINI_API_KEY',), {}, False, True),
                ('gemini öteki dillerle', 'azure gemini', ('GEMINI_API_KEY',), {}, False, True),
                ('vlk gemini anahtarı istemez', 'vlk', ('GEMINI_API_KEY', 'AZURE_SPEECH_KEY'), {}, True, False),
                ('kapak yenileme ses istemez', 'gemini', ('GEMINI_API_KEY',), {'KAPAK_YENILE': 'true'}, True, False),
                ('azure bölgesi boş', 'azure', ('AZURE_SPEECH_REGION',), {}, False, False),
                ('sunucu anahtarı boş', 'gemini', ('MEDYA_SSH_KEY',), {}, False, False),
                ('sesi kapalı dil bekler', 'bekliyor', (), {}, False, True),
                ('kapalı dil ötekini durdurmaz', 'bekliyor vlk', (), {}, True, True)):
            with self.subTest(ad):
                kod, cikti, sonuc = self.kos(self.adim('Anahtarlar var mı'), f'echo {yollar}',
                                             {**{k: '' if k in eksik else x for k, x in tam.items()}, **ek})
                self.assertEqual(kod, 0, cikti)
                self.assertIn(f'hazir={str(hazir).lower()}\n', sonuc)
                self.assertEqual(sonuc.count('hazir='), 1)
                self.assertEqual('::warning::' in cikti, uyari, cikti)
                self.assertIn(f'yollar= {yollar} \n', sonuc)

    def test_cikis_3_isi_kirmizi_yapmaz_siradakine_gecer(self):
        python = '''case "$*" in
            "tools/video_site.py bugun"*) echo 0;;
            *"--id bekleyen "*) return 3;;
            *"--id bozuk "*) return 2;;
            *) echo "URETILDI $4";;
        esac'''
        uretim = self.adim('Videoları üret')
        for liste, kod, beklenen in (('bekleyen tr\nsaglam tr\n', 0, ('::warning::', 'URETILDI saglam')),
                                     ('bekleyen tr\nbozuk tr\nsaglam tr\n', 1, ('::error::', 'URETILDI saglam', 'HATA: 1 iş'))):
            with self.subTest(liste):
                sonuc, cikti, _ = self.kos(uretim, python, {'LISTE_HATASI': ''}, [('bekleyen.txt', liste)])
                self.assertEqual(sonuc, kod, cikti)
                for parca in beklenen:
                    self.assertIn(parca, cikti)

    def test_ertelenen_video_gunluk_haktan_dusmez(self):
        python = '''case "$*" in "tools/video_site.py bugun"*) echo 3;; *"--id bekleyen "*) return 3;; *) echo "URETILDI $4";; esac'''
        _, cikti, _ = self.kos(self.adim('Videoları üret'), python, {'LISTE_HATASI': ''},
                               [('bekleyen.txt', 'bekleyen tr\nbir tr\niki tr\n')])
        self.assertIn('URETILDI bir', cikti)
        self.assertNotIn('URETILDI iki', cikti)

    def test_bekleyen_video_her_gun_kota_yenilenince_yeniden_denenir(self):
        """DA 3 (2026-12-25): sesi gelmeyen video yeni haber beklemesin. Kota gece yarısı (Pasifik) sıfırlanır: yazın 07:00,
        kışın 08:00 UTC. Kod günü UTC-8'e göre sayar, o yüzden iki mevsimde de 08:00 UTC'den sonrası gerekir."""
        (zaman,) = self.akis[True]['schedule']  # YAML 1.1 "on" anahtarını True okur
        dakika, saat, *gunler = zaman['cron'].split()
        self.assertEqual(gunler, ['*'] * 3)
        self.assertTrue(0 < int(dakika) < 60 and int(saat) == 8, zaman)

    def test_zamanlanmis_calisma_push_ile_ayni_yoldan_gider(self):
        """schedule olayında inputs boştur: hiçbir adım elle başlatmanın yoluna (deneme, kapak yenileme) sapmaz."""
        metin = (ROOT / '.github/workflows/video.yml').read_text(encoding='utf-8')
        for olaya_bagli in ('github.event_name', 'github.event.', 'github.ref'):
            self.assertNotIn(olaya_bagli, metin)

        def kosar(adim, girdi):
            kosul = adim.get('if', 'True')
            kosul = re.sub(r'inputs\.\w+', girdi, kosul).replace('steps.kontrol.outputs.hazir', "'true'")
            kosul = kosul.replace('steps.kontrol.outputs.yollar', "' gemini '").replace('always()', 'True').replace('&&', 'and')
            kosul = re.sub(r"contains\((.+?), (.+?)\)", r'(\2 in \1)', re.sub(r"hashFiles\([^)]*\)", "'x'", kosul))
            return bool(eval(re.sub(r'\btrue\b(?!\')', 'True', kosul), {'__builtins__': {}}))

        zamanli = [a.get('name', a.get('uses')) for a in self.adimlar if kosar(a, 'None')]
        self.assertEqual(zamanli, [a.get('name', a.get('uses')) for a in self.adimlar if kosar(a, 'False')])
        self.assertEqual([a.get('name', a.get('uses')) for a in self.adimlar if a.get('name', a.get('uses')) not in zamanli],
                         ['Mevcut kapak afişlerini oyun görselleriyle yenile ve yükle',
                          'Klon ses isteklerini önceden bırak (Türkçe videolar sona alınır)'])

        ortam = {'MEDYA_SSH_KEY': 'm', 'GEMINI_API_KEY': 'g', 'KAPAK_YENILE': ''}
        kod, cikti, sonuc = self.kos(self.adim('Anahtarlar var mı'), 'echo gemini', ortam)
        self.assertEqual(kod, 0, cikti)
        self.assertIn('hazir=true\n', sonuc)
        kod, cikti, sonuc = self.kos(self.adim('Bekleyenleri listele'),
                                     '[ "$*" = "tools/video_uret.py bekleyenler --dil tr --arsiv" ] && echo bekleyen', {})
        self.assertEqual((kod, sonuc), (0, 'sayi=1\n'), cikti)
        self.assertIn('bekleyen tr', cikti)
        self.assertEqual(self.akis['env']['GUNLUK_EN_FAZLA'], '4')
        python = 'case "$*" in "tools/video_site.py bugun"*) echo 0;; *) echo "URETILDI $4";; esac'
        kod, cikti, _ = self.kos(self.adim('Videoları üret'), python, {'LISTE_HATASI': ''},
                                 [('bekleyen.txt', ''.join(f'haber{i} tr\n' for i in range(6)))])
        self.assertEqual((kod, cikti.count('URETILDI')), (0, 4), cikti)

    def test_ek_sinir_yalniz_o_calismanin_hakkini_artirir(self):
        python = 'case "$*" in "tools/video_site.py bugun"*) echo 2;; *) echo "URETILDI $4";; esac'
        liste = [('bekleyen.txt', ''.join(f'haber{i} tr\n' for i in range(12)))]
        for ek, kod, adet in (('', 0, 2), ('0', 0, 2), ('5', 0, 7), ('10', 0, 12), ('11', 1, 0), ('-1', 1, 0),
                              ('a[$(echo kotu >&2)]', 1, 0)):
            with self.subTest(ek=ek):
                sonuc, cikti, _ = self.kos(self.adim('Videoları üret'), python, {'LISTE_HATASI': '', 'EK_SINIR': ek}, liste)
                self.assertEqual((sonuc, cikti.count('URETILDI')), (kod, adet), cikti)
                self.assertNotIn('kotu', cikti)
        for a in self.adimlar:
            self.assertNotIn('inputs.ek_sinir', a.get('run', ''))  # girdi kabuğa yalnız ortam değişkeniyle geçer

    def test_ham_sesler_kodun_yazdigi_klasorden_saklanir(self):
        yol = (v.GECICI / 'gemini-ham').relative_to(ROOT).as_posix()
        al, sakla = self.adim('Hazır Gemini seslerini geri al'), self.adim('Gemini seslerini sakla')
        self.assertEqual((al['with']['path'], sakla['with']['path']), (yol, yol))
        self.assertEqual(al['with']['key'], sakla['with']['key'])
        self.assertTrue(al['with']['key'].startswith(al['with']['restore-keys']))
        self.assertEqual(sakla['if'], f"always() && hashFiles('{yol}/**') != ''")  # iş kırılsa da ödenen istek saklanır
        self.assertIn("contains(steps.kontrol.outputs.yollar, ' gemini ')", al['if'])

    def test_klon_istegi_yalniz_vlk_okurken_birakilir(self):
        self.assertIn("&& contains(steps.kontrol.outputs.yollar, ' vlk ')", self.adim('Klon ses isteklerini')['if'])

    def test_aciklamalar_bugunku_sesi_anlatir(self):
        metin = (ROOT / '.github/workflows/video.yml').read_text(encoding='utf-8')
        for eski in ("o videonun sesi Azure'dan alınır", 'Dört dil (tr en es fr)', 'Hyperframes + Azure Speech', '"Vlk her dilde"'):
            self.assertNotIn(eski, metin)

    def test_gemini_anahtari_yalniz_denetim_ve_uretim_adimina_verilir(self):
        metin = (ROOT / '.github' / 'workflows' / 'video.yml').read_text(encoding='utf-8')
        adimlar = [a.splitlines()[0] for a in metin.split('      - name: ')[1:] if 'secrets.GEMINI_API_KEY' in a]
        self.assertEqual(adimlar, ['Anahtarlar var mı', 'Videoları üret ve yükle (dil başına günlük sınıra kadar)'])
        self.assertEqual(metin.count('secrets.GEMINI_API_KEY'), 2)


if __name__ == '__main__':
    unittest.main()
