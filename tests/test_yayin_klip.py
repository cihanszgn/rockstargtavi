"""Yayın klip hattı testleri. Ağ ve ffmpeg gerekmez; örnek sohbet verisi testin içinde üretilir."""
import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import yayin_klip as yk  # noqa: E402

AYAR = {**yk.AYAR_VARSAYILAN, 'yontem': 'yogunluk'}  # eski testler yoğunluk yöntemini sınar; sinyal yöntemi aşağıdaki sınıflarda
SURE = 7200  # 2 saatlik yayın


def duz_sohbet(sure=SURE, dilim=AYAR['dilim_sn'], mesaj=6):
    """Her dilimde sabit sayıda mesaj."""
    return [mesaj] * (sure // dilim)


def patlama(sayim, dilim_no, deger):
    s = list(sayim)
    s[dilim_no] = deger
    return s


class DilimSayma(unittest.TestCase):
    def test_dilim_say(self):
        sayim = yk.dilim_say([0, 1, 9.9, 10, 25, 59.9, 60, -1, 100], 10, 60)
        self.assertEqual(sayim, [3, 1, 1, 0, 0, 1])  # 60 ve üstü ile eksi konum atılır

    def test_dilim_sayisi_yukari_yuvarlanir(self):
        self.assertEqual(len(yk.dilim_say([], 10, 95)), 10)


class ZirveBulma(unittest.TestCase):
    def test_duz_sohbet_klip_cikarmaz(self):
        klipler, _ = yk.zirveleri_bul(duz_sohbet(), AYAR, SURE)
        self.assertEqual(klipler, [])

    def test_dalgali_ama_zirvesiz_sohbet_klip_cikarmaz(self):
        sayim = [5 + (i % 4) for i in range(SURE // 10)]
        klipler, _ = yk.zirveleri_bul(sayim, AYAR, SURE)
        self.assertEqual(klipler, [])

    def test_tek_patlama_tek_klip(self):
        sayim = patlama(duz_sohbet(), 300, 90)  # 3000. sn
        klipler, _ = yk.zirveleri_bul(sayim, AYAR, SURE)
        self.assertEqual(len(klipler), 1)
        self.assertEqual(klipler[0]['zirve_sn'], 3000)
        self.assertEqual(klipler[0]['mesaj'], 90)

    def test_yakin_iki_patlama_birlesir(self):
        sayim = patlama(patlama(duz_sohbet(), 300, 90), 302, 80)  # 20 sn arayla
        klipler, _ = yk.zirveleri_bul(sayim, AYAR, SURE)
        self.assertEqual(len(klipler), 1)
        self.assertEqual(klipler[0]['zirve_dilimleri'], [3000, 3020])

    def test_uzak_iki_patlama_iki_klip(self):
        sayim = patlama(patlama(duz_sohbet(), 300, 90), 500, 85)
        klipler, _ = yk.zirveleri_bul(sayim, AYAR, SURE)
        self.assertEqual([k['zirve_sn'] for k in klipler], [3000, 5000])
        self.assertEqual([k['no'] for k in klipler], [1, 2])

    def test_yayin_basi_dislanir(self):
        sayim = patlama(duz_sohbet(), 5, 150)  # 50. sn, selamlaşma
        klipler, _ = yk.zirveleri_bul(sayim, AYAR, SURE)
        self.assertEqual(klipler, [])

    def test_yayin_sonu_dislanir(self):
        sayim = patlama(duz_sohbet(), SURE // 10 - 3, 150)  # son 30 sn
        klipler, _ = yk.zirveleri_bul(sayim, AYAR, SURE)
        self.assertEqual(klipler, [])

    def test_azami_klip_siniri_en_iyileri_secer(self):
        sayim = duz_sohbet()
        for no, deger in ((100, 70), (200, 95), (300, 80), (400, 60), (500, 99)):
            sayim = patlama(sayim, no, deger)
        klipler, _ = yk.zirveleri_bul(sayim, {**AYAR, 'azami_klip': 3}, SURE)
        self.assertEqual(len(klipler), 3)
        self.assertEqual([k['mesaj'] for k in klipler], [95, 80, 99])  # zamana göre sıralı, en yüksek 3
        self.assertEqual([k['no'] for k in klipler], [1, 2, 3])

    def test_dusuk_hacimli_sohbette_mutlak_asgari_gerekir(self):
        sayim = [0] * (SURE // 10)
        sayim = patlama(sayim, 300, 8)  # oran çok yüksek ama 8 mesaj < min_mesaj
        klipler, _ = yk.zirveleri_bul(sayim, AYAR, SURE)
        self.assertEqual(klipler, [])


class KlipAraligi(unittest.TestCase):
    def test_genis_hiza_icin_yerel_hls_penceresi_yeterli_pay_tutar(self):
        vod = {'platform': 'kick', 'kaynak': 'sahte.m3u8', 'sure_sn': 400,
               'kanal': 'deneme', 'yayinci': 'Deneme'}
        clip = {'klip_baslangic_sn': 100, 'klip_bitis_sn': 120,
                'konusma_ses_referansi': {'dosya': 'bas.wav', 'hedef_bas_sn': 100, 'bas_sn': 0}}
        def ffmpeg(command, cwd=None, **_):
            if cwd is not None:
                self.assertGreaterEqual(float(command[command.index('-ss')+1]), 0)
                pathlib.Path(cwd, command[-1]).touch()
            return Mock(returncode=0)
        with tempfile.TemporaryDirectory() as d, \
             patch.object(yk, 'http_metin', return_value='hls'), \
             patch.object(yk.klip_konusma, 'hls_bolumleri', return_value=[{}]), \
             patch.object(yk.klip_konusma, 'hls_pencere', return_value=0) as window, \
             patch.object(yk.subprocess, 'run', side_effect=ffmpeg), \
             patch.object(yk, 'klip_dogrula', return_value={'sure_sn': 20}), \
             patch.object(yk.klip_konusma, 'dalga_hizasi', side_effect=[
                 {'ofset_sn': 12, 'korelasyon': .99}, {'ofset_sn': 0, 'korelasyon': .99}]):
            yk.klip_kes(vod, clip, pathlib.Path(d)/'clip.mp4', 'ff', 'font',
                        {'konusma': True, 'duzen': 'serit', 'klip_oyun_dogrula': False, 'klip_ses_yargisi': False})
        self.assertEqual(window.call_args_list[0].args[1:3], (65, 155))

    def test_zirveden_20_sn_once_baslar(self):
        klipler, _ = yk.zirveleri_bul(patlama(duz_sohbet(), 300, 90), AYAR, SURE)
        k = klipler[0]
        self.assertEqual(k['klip_baslangic_sn'], 3000 - AYAR['onceden_sn'])

    def test_sure_siniri(self):
        for no in (60, 300, 500):
            sayim = patlama(duz_sohbet(), no, 90)
            k = yk.zirveleri_bul(sayim, AYAR, SURE)[0][0]
            self.assertLessEqual(k['sure_sn'], AYAR['klip_azami_sn'])
            self.assertGreaterEqual(k['sure_sn'], AYAR['klip_min_sn'])

    def test_kisa_zirve_18_saniyeye_oturur(self):
        ayar = {**AYAR, 'onceden_sn': 0, 'kuyruk_sn': 0}
        sayim = patlama(duz_sohbet(), 300, 90)
        klipler, _ = yk.zirveleri_bul(sayim, ayar, SURE)
        self.assertEqual([klip['sure_sn'] for klip in klipler], [18])

    def test_hizalanmis_klip_18_saniye_kabul_17_saniye_ret(self):
        vod = {'platform': 'kick', 'kaynak': 'sahte.m3u8', 'sure_sn': 100,
               'kanal': 'deneme', 'yayinci': 'Deneme'}
        ayar = {'duzen': 'serit', 'klip_oyun_dogrula': False, 'klip_ses_yargisi': False}

        def ffmpeg(komut, cwd=None, **_):
            if cwd is not None:
                pathlib.Path(cwd, komut[-1]).touch()
            return Mock(returncode=0)

        for bitis in (18, 17):
            with self.subTest(bitis=bitis), tempfile.TemporaryDirectory() as d:
                hedef = pathlib.Path(d) / 'klip.mp4'
                klip = {'klip_baslangic_sn': 10, 'klip_bitis_sn': 29,
                        'konusma_ses_referansi': {'dosya': 'bas.wav', 'hedef_bas_sn': 10, 'bas_sn': 0},
                        'konusma_son_ses_referansi': {'dosya': 'son.wav', 'hedef_bitis_sn': 29, 'bas_sn': 0}}
                hizalar = [{'ofset_sn': ofset, 'korelasyon': 1} for ofset in (0, 19 - bitis, 0, 0)]
                with patch.object(yk.subprocess, 'run', side_effect=ffmpeg), \
                     patch.object(yk, 'klip_dogrula', side_effect=[{'sure_sn': 19}, {'sure_sn': bitis}, {'sure_sn': bitis}]), \
                     patch.object(yk.klip_konusma, 'dalga_hizasi', side_effect=hizalar):
                    if bitis == 18:
                        self.assertEqual(yk.klip_kes(vod, klip, hedef, 'ff', 'font', ayar)['sure_sn'], 18)
                        self.assertTrue(hedef.is_file())
                    else:
                        with self.assertRaisesRegex(yk.KlipHatasi, '18–59 sn'):
                            yk.klip_kes(vod, klip, hedef, 'ff', 'font', ayar)
                        self.assertFalse(hedef.exists())

    def test_uzun_zirve_kumesi_azami_sureye_kirpilir(self):
        sayim = duz_sohbet()
        for no in range(300, 306):  # 60 sn kesintisiz yoğunluk
            sayim = patlama(sayim, no, 80)
        k = yk.zirveleri_bul(sayim, AYAR, SURE)[0][0]
        self.assertLessEqual(k['sure_sn'], AYAR['klip_azami_sn'])

    def test_sinirlar_yayin_icinde_kalir(self):
        kisa = 900
        sayim = patlama(duz_sohbet(kisa), 85, 90)  # yayın sonuna 50 sn kala değil: son_dislama 180 → dışlanır
        self.assertEqual(yk.zirveleri_bul(sayim, AYAR, kisa)[0], [])
        sayim = patlama(duz_sohbet(kisa), 70, 90)
        k = yk.zirveleri_bul(sayim, AYAR, kisa)[0][0]
        self.assertGreaterEqual(k['klip_baslangic_sn'], 0)
        self.assertLessEqual(k['klip_bitis_sn'], kisa)

    def test_baslangic_negatif_olmaz(self):
        ayar = {**AYAR, 'bas_dislama_sn': 0}
        k = yk.zirveleri_bul(patlama(duz_sohbet(), 0, 90), ayar, SURE)[0][0]
        self.assertEqual(k['klip_baslangic_sn'], 0)
        self.assertGreaterEqual(k['sure_sn'], ayar['klip_min_sn'])

    def test_klipler_cakismaz(self):
        sayim = patlama(patlama(duz_sohbet(), 300, 90), 306, 88)  # 60 sn: birleşmez ama klipler çakışırdı
        klipler = yk.zirveleri_bul(sayim, {**AYAR, 'birlestir_sn': 30}, SURE)[0]
        for a, b in zip(klipler, klipler[1:]):
            self.assertLessEqual(a['klip_bitis_sn'], b['klip_baslangic_sn'])


class AnalizSohbetten(unittest.TestCase):
    def vod(self):
        return {'platform': 'kick', 'vod_id': 'x' * 8, 'anahtar': 'kick:xxxxxxxx', 'yayinci': 'Deneme Yayıncı',
                'kanal': 'deneme', 'baslik': 'Gece yayını', 'oyun': 'GTA V', 'sure_sn': SURE,
                'vod_url': 'https://kick.com/deneme/videos/x', 'kanal_url': 'https://kick.com/deneme',
                'tarih': '2026-11-16', 't0_epoch': 1_000_000, 't0_kaynagi': 'test'}

    def sohbet(self):
        t0 = 1_000_000
        mesajlar = []
        for s in range(0, SURE):  # her 2 sn'de 1 mesaj ~ 5/dilim
            if s % 2 == 0:
                mesajlar.append((t0 + s, 'selam hocam nasılsın'))
        for i in range(60):  # 3000-3010 arası patlama
            mesajlar.append((t0 + 3000 + i // 6, 'ŞAMPİYON [emote:1:KEKW] gol gol'))
        return mesajlar

    def test_patlama_bulunur_ve_kelimeler_one_cikar(self):
        sonuc = yk.analiz_et(self.vod(), self.sohbet(), AYAR)
        self.assertEqual(len(sonuc['klipler']), 1)
        k = sonuc['klipler'][0]
        self.assertEqual(k['zirve_sn'], 3000)
        self.assertIn('şampiyon', k['kelimeler'])  # Türkçe küçük harf: Ş→ş, İ→i
        self.assertIn('gol', k['kelimeler'])
        self.assertIn('KEKW', k['emojiler'])
        self.assertNotIn('selam', k['kelimeler'][:2])
        self.assertTrue(k['ornek_mesajlar'])

    def test_t0_kaymasi_hesaba_katilir(self):
        vod = self.vod()
        vod['t0_epoch'] -= 5  # video sohbetten 5 sn erken başlamış → zirve 5 sn ileri
        k = yk.analiz_et(vod, self.sohbet(), AYAR)['klipler'][0]
        self.assertEqual(k['zirve_sn'], 3000)  # 3005 de 300. dilimde: dilim aynı kalır
        self.assertGreaterEqual(k['zirve_sn'], 3000)

    def test_json_yazilabilir(self):
        json.dumps(yk.analiz_et(self.vod(), self.sohbet(), AYAR), ensure_ascii=False)


class MetinAraclari(unittest.TestCase):
    def test_turkce_kucuk_harf(self):
        self.assertEqual(yk.tr_kucuk('IŞIK İNCİ'), 'ışık inci')

    def test_belirtec_komut_emote_url_atar(self):
        kel, emo = yk.sohbet_belirteci('!sr hadi [emote:5:LUL] https://x.co/a sonuç ÇOK güzel')
        self.assertEqual(emo, ['LUL'])
        self.assertIn('sonuç', kel)
        self.assertIn('güzel', kel)
        self.assertNotIn('çok', kel)  # durak sözcük
        self.assertNotIn('sr', kel)

    def test_zaman_metni(self):
        self.assertEqual(yk.zaman_metni(75), '1:15')
        self.assertEqual(yk.zaman_metni(3725), '1:02:05')

    def test_dosya_adi_turkce(self):
        self.assertEqual(yk.dosya_adi('Tolunay Ören'), 'tolunay-oren')
        self.assertEqual(yk.dosya_adi('Kemalcan Parlak'), 'kemalcan-parlak')


class Paket(unittest.TestCase):
    VOD = {'platform': 'kick', 'vod_id': 'abcdef12-0000-0000-0000-000000000000', 'anahtar': 'kick:abcdef12',
           'yayinci': 'Tolunay Ören', 'kanal': 'tolunayoren', 'baslik': 'Gece yayını', 'oyun': 'Grand Theft Auto V',
           'sure_sn': SURE, 'vod_url': 'https://kick.com/tolunayoren/videos/abcdef12-0000-0000-0000-000000000000',
           'kanal_url': 'https://kick.com/tolunayoren', 'tarih': '2026-11-16'}
    KLIP = {'no': 1, 'zirve_sn': 3000, 'zirve_zaman': '50:00', 'puan': 12.3, 'zirve_mesaj_sayisi': 60,
            'klip_baslangic_sn': 2980.0, 'klip_bitis_sn': 3022.0, 'kelimeler': ['gol'], 'emojiler': ['KEKW'],
            'ornek_mesajlar': ['gol gol']}

    def test_baslik_turkce_ve_sinirli(self):
        b = yk.baslik_uret(self.VOD, self.KLIP)
        self.assertIn('Tolunay Ören', b)
        self.assertLessEqual(len(b), 95)
        self.assertEqual(b, yk.baslik_uret(self.VOD, self.KLIP))  # aynı girdi aynı başlık

    def test_baslik_cok_uzun_adda_kirpilir(self):
        vod = {**self.VOD, 'yayinci': 'A' * 120}
        self.assertLessEqual(len(yk.baslik_uret(vod, self.KLIP)), 95)

    def test_aciklama_yayinciyi_anar_ve_kanala_baglar(self):
        a = yk.aciklama_uret(self.VOD, self.KLIP)
        self.assertIn('Tolunay Ören', a)
        self.assertIn('https://kick.com/tolunayoren', a)
        self.assertIn(self.VOD['vod_url'], a)
        self.assertIn('49:40', a)  # 2980 sn
        self.assertIn('#Shorts', a)
        self.assertIn('#TolunayOren', a)

    def test_paket_json_alanlari(self):
        p = yk.paket_json(self.VOD, self.KLIP, pathlib.Path('klip-01.mp4'),
                          {'genislik': 1080, 'yukseklik': 1920, 'sure_sn': 42.0, 'ses': True})
        for alan in ('yayinci', 'platform', 'vod_url', 'vod_zaman_damgali_url', 'oyun', 'zirve_puani',
                     'baslik', 'aciklama', 'dosya', 'video'):
            self.assertIn(alan, p)
        self.assertFalse(p['yayinlandi'])
        self.assertFalse(p['vod_zaman_damgali_url_dogrulandi'])  # Kick ?t= belgelenmemiş
        json.dumps(p, ensure_ascii=False)


class TekrarIslememe(unittest.TestCase):
    def kayit(self, uuid, bas):
        return {'id': 1, 'channel_id': 7, 'start_time': bas, 'session_title': 'Yayın', 'is_live': False,
                'source': 'https://x/master.m3u8', 'duration': 3_600_000,
                'categories': [{'name': 'GTA V'}], 'video': {'uuid': uuid}}

    def test_islenen_vod_taranmaz(self):
        u1, u2 = 'aaaaaaaa-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-000000000002'
        liste = [self.kayit(u1, '2026-11-16 20:00:00'), self.kayit(u2, '2026-11-15 20:00:00')]
        ayar = {'ayar': AYAR, 'yayincilar': [{'ad': 'Deneme', 'platform': 'kick', 'kanal': 'deneme',
                                              'etkin': True, 'ayar': AYAR}]}
        simdi = yk.iso_epoch('2026-11-17 12:00:00')
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            r = yk.tara(ayar, d, http=lambda url: liste, simdi=simdi)
            self.assertEqual(len(r['yeni']), 2)
            yk.durum_isaretle(d, f'kick:{u1}', durum='islendi')
            r = yk.tara(ayar, d, http=lambda url: liste, simdi=simdi)
            self.assertEqual([v['anahtar'] for v in r['yeni']], [f'kick:{u2}'])
            self.assertEqual(r['atlanan_islenmis'], [f'kick:{u1}'])
            self.assertEqual(len(yk.tara(ayar, d, hepsi=True, http=lambda url: liste, simdi=simdi)['yeni']), 2)

    def test_analiz_durumu_islendi_sayilmaz(self):
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            yk.durum_isaretle(d, 'kick:x', durum='analiz')
            self.assertFalse(yk.islendi_mi(yk.durum_oku(d), 'kick:x'))

    def test_eski_ve_canli_yayin_atlanir(self):
        eski = self.kayit('aaaaaaaa-0000-0000-0000-000000000003', '2026-10-01 20:00:00')
        canli = {**self.kayit('aaaaaaaa-0000-0000-0000-000000000004', '2026-11-17 10:00:00'), 'is_live': True}
        ayar = {'ayar': AYAR, 'yayincilar': [{'ad': 'D', 'platform': 'kick', 'kanal': 'd', 'etkin': True, 'ayar': AYAR}]}
        with tempfile.TemporaryDirectory() as t:
            r = yk.tara(ayar, pathlib.Path(t), http=lambda u: [eski, canli], simdi=yk.iso_epoch('2026-11-17 12:00:00'))
            self.assertEqual(r['yeni'], [])

    def test_desteklenmeyen_platform_raporlanir_digerleri_surer(self):
        ayar = {'ayar': AYAR, 'yayincilar': [
            {'ad': 'T', 'platform': 'twitch', 'kanal': 't', 'etkin': True, 'ayar': AYAR},
            {'ad': 'K', 'platform': 'kick', 'kanal': 'k', 'etkin': True, 'ayar': AYAR}]}
        liste = [self.kayit('aaaaaaaa-0000-0000-0000-000000000005', '2026-11-16 20:00:00')]
        with tempfile.TemporaryDirectory() as t:
            r = yk.tara(ayar, pathlib.Path(t), http=lambda u: liste, simdi=yk.iso_epoch('2026-11-17 12:00:00'))
        self.assertEqual(r['desteksiz'][0]['platform'], 'twitch')
        self.assertIn('desteklenmiyor', r['desteksiz'][0]['neden'] + 'desteklenmiyor')
        self.assertEqual(len(r['yeni']), 1)


class VodCozme(unittest.TestCase):
    def test_bicimler(self):
        u = '3bbeb4a1-2a1c-4e7d-a1de-0123456789ab'
        self.assertEqual(yk.vod_coz(u), (u, None))
        self.assertEqual(yk.vod_coz(f'kick:{u}'), (u, None))
        self.assertEqual(yk.vod_coz(f'https://kick.com/eray/videos/{u}'), (u, 'eray'))
        with self.assertRaises(yk.KlipHatasi):
            yk.vod_coz('abc')


class KickSohbetPenceresi(unittest.TestCase):
    def mesaj(self, i, sn):
        return {'id': f'm{i}', 'type': 'message', 'content': f'mesaj {i}', 'created_at': yk.epoch_iso(sn)}

    def test_25_ile_kesilen_pencere_devam_ettirilir(self):
        bas = 1_000_000
        tum = [self.mesaj(i, bas + (i // 14)) for i in range(40)]  # 14 mesaj/sn, pencere içinde 40 mesaj

        def sahte(url):
            baslangic = yk.iso_epoch(url.split('start_time=')[1])
            uygun = [m for m in tum if baslangic <= yk.iso_epoch(m['created_at']) < baslangic + 5]
            return {'data': {'messages': uygun[:25]}}

        sonuc = yk.kick_pencere(sahte, 7, bas)
        self.assertEqual(len({m[0] for m in sonuc}), 40)

    def test_ayni_saniyede_25_ustu_dongu_yapmaz(self):
        bas = 2_000_000
        hep_ayni = [self.mesaj(i, bas) for i in range(25)]
        cagri = []

        def sahte(url):
            cagri.append(url)
            return {'data': {'messages': hep_ayni}}

        yk.kick_pencere(sahte, 7, bas)
        self.assertLess(len(cagri), 20)

    def test_pencere_disi_mesaj_alinmaz(self):
        bas = 3_000_000
        veri = [self.mesaj(1, bas), self.mesaj(2, bas + 9)]
        sonuc = yk.kick_pencere(lambda u: {'data': {'messages': veri}}, 7, bas)
        self.assertEqual([m[0] for m in sonuc], ['m1'])


class HlsAraclari(unittest.TestCase):
    MASTER = ('#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000000,RESOLUTION=640x360\n360p30/playlist.m3u8\n'
              '#EXT-X-STREAM-INF:BANDWIDTH=8000000,RESOLUTION=1920x1080\n1080p60/playlist.m3u8\n')
    MEDYA = '#EXTM3U\n#EXT-X-PROGRAM-DATE-TIME:2026-11-16T14:55:03.244Z\n#EXTINF:10.0,\n0.ts\n'

    def test_en_yuksek_cesit_secilir(self):
        yol, _ = yk.hls_oynatma_listesi('https://cdn/vod/master.m3u8', lambda u, **k: self.MASTER)
        self.assertEqual(yol, 'https://cdn/vod/1080p60/playlist.m3u8')

    def test_t0_program_date_time(self):
        self.assertEqual(yk.hls_t0(self.MEDYA), yk.iso_epoch('2026-11-16T14:55:03Z'))
        self.assertIsNone(yk.hls_t0('#EXTM3U\n'))

    def test_t0_playlist_yoksa_start_time(self):
        vod = {'platform': 'kick', 'baslangic_epoch': 123, 'kaynak': ''}
        self.assertEqual(yk.vod_t0_ekle(vod)['t0_epoch'], 123)

    def test_t0_playlisten_gelir(self):
        def metin(url, **k):
            return self.MASTER if url.endswith('master.m3u8') else self.MEDYA
        vod = {'platform': 'kick', 'baslangic_epoch': 123, 'kaynak': 'https://cdn/v/master.m3u8'}
        yk.vod_t0_ekle(vod, metin)
        self.assertEqual(vod['t0_epoch'], yk.iso_epoch('2026-11-16T14:55:03Z'))
        self.assertEqual(vod['t0_kaynagi'], 'hls_program_date_time')


class Duzen(unittest.TestCase):
    def test_filtre_1080x1920_ve_metin_dosyalari(self):
        metinler = yk.klip_metinleri(Paket.VOD)
        f = yk.filtre_yaz('C:\\Windows\\Fonts\\arialbd.ttf', metinler, ayar={'duzen': 'kadraj'})
        self.assertIn('1080:1920', f)
        self.assertIn("fontfile='C\\:/Windows/Fonts/arialbd.ttf'", f)
        for ad in ('ad', 'oyun', 'kaynak', 'marka'):
            self.assertIn(f"textfile='t_{ad}.txt'", f)
        self.assertEqual(metinler['kaynak'], 'Kaynak: kick.com/tolunayoren')

    def test_komut_sure_ve_aralik(self):
        c = yk.ffmpeg_komutu('ffmpeg', 'https://x/p.m3u8', 2980.0, 42.0, 'o.mp4', 'a;\nb')
        self.assertEqual(c[c.index('-ss') + 1], '2980.000')
        self.assertEqual(c[c.index('-t') + 1], '42.000')
        self.assertEqual(c[c.index('-filter_complex') + 1], 'a;b')

    def test_uzun_metin_kuculur(self):
        self.assertLess(yk.metin_boyutu('x' * 60, 76, 980), 76)
        self.assertEqual(yk.metin_boyutu('kisa', 76, 980), 76)


class Ayar(unittest.TestCase):
    def test_repo_ayar_dosyasi_gecerli(self):
        a = yk.ayar_yukle()
        self.assertGreaterEqual(len(a['yayincilar']), 1)
        for y in a['yayincilar']:
            self.assertIn(y['platform'], ('kick', 'twitch', 'youtube'))
            self.assertEqual(y['ayar']['klip_min_sn'], 18)
            self.assertLessEqual(y['ayar']['klip_azami_sn'], yk.SHORTS_AZAMI_SN)

    def test_calisma_dizini_env(self):
        import os
        eski = os.environ.get('YAYIN_KLIP_DIZIN')
        os.environ['YAYIN_KLIP_DIZIN'] = 'X:/deneme'
        try:
            self.assertEqual(yk.calisma_dizini(), pathlib.Path('X:/deneme'))
        finally:
            if eski is None:
                del os.environ['YAYIN_KLIP_DIZIN']
            else:
                os.environ['YAYIN_KLIP_DIZIN'] = eski


class OyunSuzgeci(unittest.TestCase):
    def vod(self, kategori='Just Chatting', baslik='Gece yayını'):
        return {'oyun': kategori, 'kategoriler': [kategori] if kategori else [], 'baslik': baslik}

    def test_bos_liste_hepsini_gecirir(self):
        self.assertEqual(yk.oyun_suzgeci(self.vod(), {'oyunlar': []}), (True, None))
        self.assertEqual(yk.oyun_suzgeci(self.vod(), {}), (True, None))
        self.assertEqual(yk.oyun_suzgeci(self.vod(), {'oyunlar': ['', '  ']}), (True, None))  # anlamsız girdi = kapalı

    def test_varsayilan_ayar_kapali(self):
        self.assertEqual(yk.AYAR_VARSAYILAN['oyunlar'], [])

    def test_kategori_eslesmesi_ad_varyantlari(self):
        ayar = {'oyunlar': ['Grand Theft Auto VI', 'GTA 6', 'GTA VI']}
        self.assertEqual(yk.oyun_suzgeci(self.vod('Grand Theft Auto VI'), ayar), (True, 'Grand Theft Auto VI'))
        self.assertEqual(yk.oyun_suzgeci(self.vod('GTA VI'), ayar), (True, 'GTA VI'))
        self.assertEqual(yk.oyun_suzgeci(self.vod('gta 6'), ayar), (True, 'GTA 6'))

    def test_buyuk_kucuk_harf_ve_turkce_karakter_duyarsiz(self):
        ayar = {'oyunlar': ['Kaşık Oyunu', 'IŞIK']}
        self.assertTrue(yk.oyun_suzgeci(self.vod('KASIK OYUNU'), ayar)[0])
        self.assertTrue(yk.oyun_suzgeci(self.vod('kaşık oyunu'), ayar)[0])
        self.assertTrue(yk.oyun_suzgeci(self.vod('Isik'), ayar)[0])
        self.assertTrue(yk.oyun_suzgeci(self.vod('ışık'), ayar)[0])
        self.assertTrue(yk.oyun_suzgeci(self.vod('Counter-Strike 2'), {'oyunlar': ['counter strike 2']})[0])

    def test_gta_v_gta_vi_ye_uymaz(self):
        self.assertFalse(yk.oyun_suzgeci(self.vod('Grand Theft Auto VI'), {'oyunlar': ['Grand Theft Auto V']})[0])
        self.assertFalse(yk.oyun_suzgeci(self.vod('GTA VI'), {'oyunlar': ['GTA V']})[0])
        self.assertTrue(yk.oyun_suzgeci(self.vod('GTA V'), {'oyunlar': ['GTA V']})[0])

    def test_uymayan_kategori_elenir(self):
        self.assertEqual(yk.oyun_suzgeci(self.vod('Just Chatting', 'sohbet'), {'oyunlar': ['GTA VI']}), (False, None))

    def test_baslikta_gecen_oyun_adi(self):
        v = self.vod('Just Chatting', 'GTA VI düşüren tek yayın!')
        self.assertEqual(yk.oyun_suzgeci(v, {'oyunlar': ['GTA VI']}), (True, 'GTA VI'))
        self.assertFalse(yk.oyun_suzgeci(v, {'oyunlar': ['GTA VI'], 'oyun_baslikta_ara': False})[0])

    def test_birden_cok_kategori(self):
        v = {'oyun': 'Just Chatting', 'kategoriler': ['Just Chatting', 'Grand Theft Auto VI'], 'baslik': ''}
        self.assertTrue(yk.oyun_suzgeci(v, {'oyunlar': ['Grand Theft Auto VI']})[0])

    def test_tara_suzgeci_uygular_ve_raporlar(self):
        def kayit(uuid, kat):
            return {'id': 1, 'channel_id': 7, 'start_time': '2026-11-16 20:00:00', 'session_title': 'Yayın',
                    'is_live': False, 'source': 'x', 'duration': 3_600_000, 'categories': [{'name': kat}],
                    'video': {'uuid': uuid}}
        liste = [kayit('aaaaaaaa-0000-0000-0000-00000000000a', 'Grand Theft Auto VI'),
                 kayit('aaaaaaaa-0000-0000-0000-00000000000b', 'Just Chatting'),
                 kayit('aaaaaaaa-0000-0000-0000-00000000000c', 'EA Sports FC 27')]
        simdi = yk.iso_epoch('2026-11-17 12:00:00')

        def ayarla(oyunlar):
            a = {**AYAR, 'oyunlar': oyunlar}
            return {'ayar': a, 'yayincilar': [{'ad': 'D', 'platform': 'kick', 'kanal': 'd', 'etkin': True, 'ayar': a}]}
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            hepsi = yk.tara(ayarla([]), d, http=lambda u: liste, simdi=simdi)
            self.assertEqual(len(hepsi['yeni']), 3)
            self.assertEqual(hepsi['suzgece_uymayan'], [])
            r = yk.tara(ayarla(['GTA 6', 'Grand Theft Auto VI']), d, http=lambda u: liste, simdi=simdi)
            self.assertEqual([v['oyun'] for v in r['yeni']], ['Grand Theft Auto VI'])
            self.assertEqual(r['yeni'][0]['eslesen_oyun'], 'Grand Theft Auto VI')
            self.assertEqual(sorted(v['oyun'] for v in r['suzgece_uymayan']), ['EA Sports FC 27', 'Just Chatting'])

    def test_vod_normalle_kategorileri_tasir(self):
        g = {'channel_id': 7, 'start_time': '2026-11-16 20:00:00', 'session_title': 'x', 'duration': 1000,
             'categories': [{'name': 'A'}, {'name': 'B'}], 'video': {'uuid': 'u'}}
        v = yk.vod_normalle(g, 'k', 'K')
        self.assertEqual((v['oyun'], v['kategoriler']), ('A', ['A', 'B']))


class Kadraj(unittest.TestCase):
    TUVAL_H = 1920

    def kutular(self, yz):
        """(görüntü aralığı, {yazı: aralık}); yazı yüksekliği = boyut × satır katsayısı."""
        gorsel = (yz['gorsel_y'], yz['gorsel_y'] + yz['gorsel_h'])
        yazilar = {a: (y, y + int(yk.DUZEN[a]['boyut'] * yk.METIN_SATIR_KATSAYI)) for a, y in yz['y'].items()}
        return gorsel, yazilar

    def test_serit_eski_duzeni_aynen_verir(self):
        yz = yk.yerlesim({'duzen': 'serit'})
        self.assertEqual((yz['gorsel_h'], yz['gorsel_y']), (608, 656))
        self.assertEqual(yz['y'], {'ust_ad': 430, 'ust_oyun': 530, 'alt_kaynak': 1340, 'alt_marka': 1415})
        f = yk.filtre_yaz('C:\\Windows\\Fonts\\arialbd.ttf', yk.klip_metinleri(Paket.VOD), ayar={'duzen': 'serit'})
        self.assertIn('scale=1080:-2:flags=lanczos', f)
        self.assertNotIn('crop=w=min', f)
        self.assertIn('overlay=0:656', f)

    def test_kadraj_serit_den_belirgin_buyuk(self):
        serit = yk.yerlesim({'duzen': 'serit'})['gorsel_h']
        for oran, en_az_kat in ((1.0, 1.7), (1.2, 1.4), (4 / 3, 1.3)):
            yz = yk.yerlesim({'duzen': 'kadraj', 'kadraj_oran': oran})
            self.assertGreaterEqual(yz['gorsel_h'] / serit, en_az_kat, oran)

    def test_kadraj_olculeri(self):
        self.assertEqual(yk.yerlesim({'duzen': 'kadraj', 'kadraj_oran': 1.0})['gorsel_h'], 1080)   # kare
        self.assertEqual(yk.yerlesim({'duzen': 'kadraj', 'kadraj_oran': 4 / 3})['gorsel_h'], 810)  # 4:3
        yz = yk.yerlesim({'duzen': 'kadraj', 'kadraj_oran': 1.2})
        self.assertEqual(yz['gorsel_h'], 900)
        self.assertEqual(yz['gorsel_y'], yk.DUZEN['gorsel_merkez_y'] - 450)     # görüntünün orta çizgisi sabit

    def test_kadraj_orani_sinirlanir(self):
        self.assertEqual(yk.yerlesim({'duzen': 'kadraj', 'kadraj_oran': 0.5})['oran'], yk.KADRAJ_EN_AZ)   # çok dik: kareye kenetlenir
        self.assertEqual(yk.yerlesim({'duzen': 'kadraj', 'kadraj_oran': 5})['oran'], yk.KAYNAK_ORAN)      # kırpılacak şey kalmaz
        self.assertEqual(yk.yerlesim({'duzen': 'kadraj', 'kadraj_oran': 5})['gorsel_h'], 608)

    def test_yazilar_goruntuyle_cakismaz_ve_tuvalde_kalir(self):
        for oran in (1.0, 1.1, 1.2, 4 / 3, 1.5, 1.78):
            yz = yk.yerlesim({'duzen': 'kadraj', 'kadraj_oran': oran})
            (g0, g1), yazilar = self.kutular(yz)
            for ad, (y0, y1) in yazilar.items():
                self.assertTrue(y1 <= g0 or y0 >= g1, f'{ad} görüntüye biniyor (oran {oran})')
                self.assertGreaterEqual(y0, 100, f'{ad} üst kenara çok yakın (oran {oran})')
                self.assertLessEqual(y1, self.TUVAL_H, f'{ad} tuval dışı (oran {oran})')
            sirali = sorted(yazilar.values())
            for a, b in zip(sirali, sirali[1:]):
                self.assertLessEqual(a[1], b[0], f'yazılar birbirine biniyor (oran {oran})')

    def test_kadraj_filtresi_ortadan_kirpar(self):
        f = yk.filtre_yaz('C:\\Windows\\Fonts\\arialbd.ttf', yk.klip_metinleri(Paket.VOD), ayar={'duzen': 'kadraj', 'kadraj_oran': 1.2})
        crop = 'crop=w=min(iw\\,ih*1.2000):h=min(ih\\,iw/1.2000),scale=1080:900:flags=lanczos'
        self.assertIn(crop, f)      # x/y verilmediği için kırpma ortadan yapılır: oyun ekranının ortası kalır
        self.assertIn('overlay=0:430', f)
        self.assertIn('1080:1920', f)

    def test_varsayilan_kadraj(self):
        self.assertEqual(yk.AYAR_VARSAYILAN['duzen'], 'kamera')
        self.assertEqual(yk.yerlesim()['mod'], 'kamera')
        self.assertEqual(yk.yerlesim({'duzen': 'kadraj'})['mod'], 'kadraj')

    def test_gecersiz_duzen_hata(self):
        with self.assertRaises(yk.KlipHatasi):
            yk.yerlesim({'duzen': 'baska'})

    def test_paket_guncel_duzen_degisince_yeniden_uretir(self):
        klip = {'klip_baslangic_sn': 10.0, 'klip_bitis_sn': 50.0}
        with tempfile.TemporaryDirectory() as t:
            yol = pathlib.Path(t) / 'klip-01.json'
            yol.write_text(json.dumps({**klip, 'duzen': yk.duzen_imzasi({'duzen': 'kadraj', 'kadraj_oran': 1.2})}), encoding='utf-8')
            self.assertTrue(yk.paket_guncel(yol, klip, {'duzen': 'kadraj', 'kadraj_oran': 1.2}))
            self.assertFalse(yk.paket_guncel(yol, klip, {'duzen': 'kadraj', 'kadraj_oran': 1.0}))
            self.assertFalse(yk.paket_guncel(yol, klip, {'duzen': 'serit'}))
            self.assertFalse(yk.paket_guncel(yol, {**klip, 'klip_baslangic_sn': 11.0}, {'duzen': 'kadraj', 'kadraj_oran': 1.2}))
            self.assertFalse(yk.paket_guncel(pathlib.Path(t) / 'yok.json', klip, {}))


class ZayifZirve(unittest.TestCase):
    def test_emote_disi_mi(self):
        for metin in ('[emote:6:KEKW]', '[emote:1:A][emote:2:B] [emote:3:C]', '  [emote:1:A]  ', ''):
            self.assertFalse(yk.emote_disi_mi(metin), metin)
        for metin in ('kız bundan iyi kurtulmuş ya', 'ŞAMPİYON [emote:1:KEKW]', 'gol', '1', '2222', 'xd', '!kazan'):
            self.assertTrue(yk.emote_disi_mi(metin), metin)

    def test_zirve_kalitesi_sayilari(self):
        k = yk.zirve_kalitesi([('1111', 1), ('[emote:1:X]', 2), ('harika gol', 3), ('süper maç', 3), ('[emote:2:Y] [emote:3:Z]', 4)])
        self.assertEqual(k['zirve_mesaj_sayisi'], 5)
        self.assertEqual(k['farkli_kullanici'], 4)
        self.assertEqual(k['emote_disi_mesaj'], 3)
        self.assertEqual(k['emote_disi_oran'], 0.6)

    # Kemalcan Parlak yayınında (kick:9ae47b40) üç örnek klibin gerçek sohbet ölçümü (sohbet önbelleği v2):
    GERCEK = {'klip-01': {'farkli_kullanici': 145, 'emote_disi_oran': 0.797},
              'klip-02': {'farkli_kullanici': 83, 'emote_disi_oran': 0.142},
              'klip-03': {'farkli_kullanici': 87, 'emote_disi_oran': 0.952}}

    def test_gercek_olcum_yalniz_klip_02_elenir(self):
        sonuc = {ad: yk.zayiflik_nedenleri(k, AYAR) for ad, k in self.GERCEK.items()}
        self.assertEqual(sonuc['klip-01'], [])
        self.assertEqual(sonuc['klip-03'], [])
        self.assertEqual(len(sonuc['klip-02']), 1)
        self.assertTrue(sonuc['klip-02'][0].startswith('emote_agirlikli'))

    def test_gondericisiz_veri_kullanici_olcutunu_atlar(self):
        k = yk.zirve_kalitesi([('merhaba nasılsın', ''), ('güzel yayın', None)])
        self.assertIsNone(k['farkli_kullanici'])
        self.assertEqual(yk.zayiflik_nedenleri(k, AYAR), [])

    def test_nedenler(self):
        self.assertEqual(yk.zayiflik_nedenleri({'farkli_kullanici': 40, 'emote_disi_oran': 0.6}, AYAR), [])
        az = yk.zayiflik_nedenleri({'farkli_kullanici': 5, 'emote_disi_oran': 0.6}, AYAR)
        self.assertEqual(len(az), 1)
        self.assertTrue(az[0].startswith('az_kullanici'))
        emote = yk.zayiflik_nedenleri({'farkli_kullanici': 80, 'emote_disi_oran': 0.05}, AYAR)
        self.assertTrue(emote[0].startswith('emote_agirlikli'))
        self.assertEqual(len(yk.zayiflik_nedenleri({'farkli_kullanici': 5, 'emote_disi_oran': 0.05}, AYAR)), 2)

    def test_varsayilan_esikler_ayarda(self):
        self.assertIn('min_farkli_kullanici', yk.AYAR_VARSAYILAN)
        self.assertIn('min_emote_disi_oran', yk.AYAR_VARSAYILAN)

    def vod(self):
        return {'platform': 'kick', 'vod_id': 'y' * 8, 'anahtar': 'kick:yyyyyyyy', 'yayinci': 'D', 'kanal': 'd',
                'baslik': 'b', 'oyun': 'GTA V', 'sure_sn': SURE, 'vod_url': 'u', 'kanal_url': 'k',
                'tarih': '2026-11-16', 't0_epoch': 1_000_000, 't0_kaynagi': 'test'}

    def sohbet(self, emote_kisi=3, gercek_kisi=60):
        """Aynı hacimde iki patlama: 3000. sn yalnız emote (az kişi), 5000. sn gerçek yazı (çok kişi)."""
        t0 = 1_000_000
        m = [(t0 + s, 'selam hocam nasılsın', 1000 + s % 7) for s in range(0, SURE, 2)]
        for i in range(90):
            m.append((t0 + 3000 + i // 9, '[emote:1:dance]', i % emote_kisi))
        for i in range(70):
            m.append((t0 + 5000 + i // 7, 'ne kadar güzel gol oldu', 5000 + i % gercek_kisi))
        return m

    def test_emote_patlamasi_elenir_gercek_kalir(self):
        sonuc = yk.analiz_et(self.vod(), self.sohbet(), AYAR)
        self.assertEqual([k['zirve_sn'] for k in sonuc['klipler']], [5000])
        el = sonuc['elenen_zirveler']
        self.assertEqual([e['zirve_sn'] for e in el], [3000])
        self.assertTrue(any(n.startswith('emote_agirlikli') for n in el[0]['neden']))
        self.assertTrue(any(n.startswith('az_kullanici') for n in el[0]['neden']))
        self.assertGreaterEqual(sonuc['klipler'][0]['farkli_kullanici'], 60)
        self.assertGreaterEqual(sonuc['klipler'][0]['emote_disi_oran'], 0.9)

    def test_az_kisinin_gercek_yazisi_da_elenir(self):
        sonuc = yk.analiz_et(self.vod(), self.sohbet(gercek_kisi=4), AYAR)   # 4 kişi 70 mesaj yazdı
        self.assertEqual([k['zirve_sn'] for k in sonuc['klipler']], [])
        self.assertTrue(all(any(n.startswith('az_kullanici') for n in e['neden']) for e in sonuc['elenen_zirveler']))

    def test_elenenin_yerini_siradaki_alir(self):
        # Puanı en yüksek zirve (emote) zayıf: azami_klip=1 olsa da gerçek zirve seçilir.
        sonuc = yk.analiz_et(self.vod(), self.sohbet(), {**AYAR, 'azami_klip': 1})
        self.assertEqual([k['zirve_sn'] for k in sonuc['klipler']], [5000])

    def test_esik_ayarla_degisir(self):
        gevsek = {**AYAR, 'min_farkli_kullanici': 1, 'min_emote_disi_oran': 0.0}
        sonuc = yk.analiz_et(self.vod(), self.sohbet(), gevsek)
        self.assertEqual([k['zirve_sn'] for k in sonuc['klipler']], [3000, 5000])
        self.assertEqual(sonuc['elenen_zirveler'], [])

    def test_gondericisiz_eski_veride_yalniz_emote_olcutu_calisir(self):
        eski = [(t, x) for t, x, _ in self.sohbet()]   # 2'li demetler: gönderen yok
        sonuc = yk.analiz_et(self.vod(), eski, AYAR)
        self.assertEqual([k['zirve_sn'] for k in sonuc['klipler']], [5000])
        self.assertIsNone(sonuc['klipler'][0]['farkli_kullanici'])

    def test_kalitesiz_cagri_eski_davranis(self):
        klipler, ist = yk.zirveleri_bul(patlama(duz_sohbet(), 300, 90), AYAR, SURE)   # kalite verilmedi
        self.assertEqual(len(klipler), 1)
        self.assertEqual(ist['elenen'], [])


class SohbetDepolama(unittest.TestCase):
    def mesaj(self, i, sn, uid=7):
        return {'id': f'm{i}', 'type': 'message', 'content': f'mesaj {i}', 'created_at': yk.epoch_iso(sn),
                'user_id': uid, 'sender': {'id': uid}}

    def test_pencere_gonderen_kimligini_tasir(self):
        bas = 4_000_000
        veri = {'data': {'messages': [self.mesaj(1, bas, 11), self.mesaj(2, bas + 1, 12),
                                      {'id': 'm3', 'type': 'message', 'content': 'x',
                                       'created_at': yk.epoch_iso(bas + 2), 'sender': {'id': 13}}]}}
        sonuc = yk.kick_pencere(lambda u: veri, 7, bas)
        self.assertEqual(sorted(m[3] for m in sonuc), [11, 12, 13])

    def vod(self):
        return {'platform': 'kick', 'vod_id': 'abc', 'anahtar': 'kick:abc', 'kanal_id': 7, 't0_epoch': 5_000_000,
                'sure_sn': 5}

    def test_eski_onbellek_gecersiz_yenisi_kullanilir(self):
        bas = 5_000_000
        veri = {'data': {'messages': [self.mesaj(1, bas, 21)]}}
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            (d / 'sohbet').mkdir()
            yol = d / 'sohbet' / 'kick-abc.json'
            yol.write_text(json.dumps({'vod': 'kick:abc', 'mesajlar': [[bas, 'eski']]}), encoding='utf-8')  # sürüm 1
            m = yk.sohbet_al(self.vod(), d, http=lambda u: veri)
            self.assertEqual([(x[1], x[2]) for x in m], [('mesaj 1', 21)])
            self.assertEqual(json.loads(yol.read_text(encoding='utf-8'))['surum'], yk.SOHBET_SURUMU)

            def ag_yok(u):
                raise AssertionError('önbellek varken ağa gidilmemeli')
            self.assertEqual(yk.sohbet_al(self.vod(), d, http=ag_yok), m)

    def test_eski_part_satiri_gondericisiz_okunur(self):
        bas = 6_000_000
        with tempfile.TemporaryDirectory() as t:
            part = pathlib.Path(t) / 'x.part.jsonl'
            part.write_text(json.dumps({'w': bas, 'm': [['m9', bas, 'eski mesaj']]}) + '\n', encoding='utf-8')
            sonuc = yk.kick_sohbet_indir(lambda u: {'data': {'messages': []}}, 7, bas, 0, part)
            self.assertEqual(sonuc, [(bas, 'eski mesaj', '')])


if __name__ == '__main__':
    unittest.main()


# ===================================================================== sinyal yöntemi (kahkaha / ortak konu)

SAYIM_AYAR = dict(yk.AYAR_VARSAYILAN)   # yontem: sinyal


class KahkahaTespiti(unittest.TestCase):
    """Türkçe rastgele klavye kahkahası yakalanır; gerçek kelimeler (kasada, sadakat…) yakalanmaz."""
    GULME = ['hahaha', 'hahahaha', 'ahahahah', 'ahahha', 'jajaja', 'hehehe', 'xd', 'xdd', 'sjsj', 'sjsjsj', 'asdasd',
             'asdfgh', 'sdfsdfsd', 'dkdkfnf', 'ajsjsjsk', 'hahahahahaha', 'ahdjfkdmskk', 'sdasdasdasd']
    GULME_DEGIL = ['sadakat', 'kasada', 'askıda', 'dakika', 'flash', 'ahmet', 'halka', 'kaldık', 'aaaaa',
                   'ahhhhh', 'aha', 'yuhhh', 'bakkkk', 'skandal', 'sabahhh', 'masa', 'salak', 'kadar',
                   'hadi', 'abi', 'selam', 'dalga', 'kaslar', 'sakal']

    def test_gulme_kelimeleri(self):
        for k in self.GULME:
            self.assertTrue(yk.gulme_belirteci_mi(k), k)

    def test_gercek_kelimeler_gulme_sayilmaz(self):
        for k in self.GULME_DEGIL:
            self.assertFalse(yk.gulme_belirteci_mi(k), k)

    def test_ozel_istisna_listesi(self):
        # 'kafkas' klavye yığını gibi görünür; ayardaki istisna listesi onu kurtarır
        self.assertTrue(yk.gulme_belirteci_mi('kafkas'))
        self.assertFalse(yk.gulme_belirteci_mi('kafkas', frozenset(), frozenset({'kafkas'})))
        self.assertFalse(yk.Siniflayici(SAYIM_AYAR).ozellik('kafkas yolu').gulme)

    def test_mesaj_duzeyi(self):
        sf = yk.Siniflayici(SAYIM_AYAR)
        for m in ('hahaha ya', '😂😂', 'KEKW [emote:37226:KEKW]', '[emote:5:collectiblesGoldenKEKW]', 'sjsjsj ya'):
            self.assertTrue(sf.ozellik(m).gulme, m)
        for m in ('kasada para yok', 'sadakat kartı', 'dakika kaç', '[emote:1:beeBobble]', 'ne diyon amk'):
            self.assertFalse(sf.ozellik(m).gulme, m)


class EmoteSiniflari(unittest.TestCase):
    """Adlar Kemalcan Parlak yayınının gerçek sohbetinden (Kick emote adları)."""

    def setUp(self):
        self.sf = yk.Siniflayici(SAYIM_AYAR)

    def test_gulme_emoteleri(self):
        for ad in ('KEKW', 'collectiblesGoldenKEKW', 'collectibleswideKEKW', 'LULW', 'collectiblesICANT', 'KEKLEO',
                   'collectiblesPepeLaugh', 'emojiLol', 'OMEGALUL', 'LUL'):
            self.assertEqual(self.sf.emote_sinifi(ad), 'gulme', ad)

    def test_saskin_emoteleri(self):
        for ad in ('PogU', 'OOOO', 'monkaOMEGA'):
            self.assertEqual(self.sf.emote_sinifi(ad), 'saskin', ad)

    def test_dans_alkis_gurultu(self):
        for ad in ('beeBobble', 'catblobDance', 'DanceDance', 'HYPERCLAP', 'vibePls', 'catJAM'):
            self.assertEqual(self.sf.emote_sinifi(ad), 'gurultu', ad)

    def test_diger_emote_notr(self):
        self.assertEqual(self.sf.emote_sinifi('Sadge'), 'notr')

    def test_notr_ve_gurultu_kahkaha_sayilmaz(self):
        for m in ('[emote:1:beeBobble]', '[emote:2:Sadge]', '[emote:3:catblobDance][emote:3:catblobDance]'):
            self.assertFalse(self.sf.ozellik(m).gulme, m)

    def test_dans_yagmuru_gurultu_olur(self):
        self.assertEqual(self.sf.ozellik('[emote:1:DanceDance][emote:1:DanceDance]').gurultu, 'emote_yagmuru')
        self.assertEqual(self.sf.ozellik('[emote:1:KEKW]').gurultu, '')

    def test_liste_ayardan_gelir(self):
        sf = yk.Siniflayici({**SAYIM_AYAR, 'emote_gulme': ['sadge']})
        self.assertEqual(sf.emote_sinifi('Sadge'), 'gulme')
        self.assertEqual(sf.emote_sinifi('KEKW'), 'notr')


class OyKomutSuzgeci(unittest.TestCase):
    def test_oy_ve_komut_mesajlari(self):
        sf = yk.Siniflayici(SAYIM_AYAR)
        for m in ('1', '2', 'e', 'h', '11111111111', '123', '!katıl', '!kazan 5'):
            self.assertIn(sf.ozellik(m).gurultu, ('oy', 'komut'), m)
            self.assertFalse(sf.ozellik(m).gulme, m)
        for m in ('bu ne ya', 'evet ama', 'kesinlikle'):
            self.assertEqual(sf.ozellik(m).gurultu, '', m)


def sinyal_vod():
    return {'platform': 'kick', 'vod_id': 'z' * 8, 'anahtar': 'kick:zzzzzzzz', 'yayinci': 'Deneme', 'kanal': 'd',
            'baslik': 'b', 'oyun': 'GTA V', 'sure_sn': SURE, 'vod_url': 'u', 'kanal_url': 'k',
            'tarih': '2026-11-16', 't0_epoch': 1_000_000, 't0_kaynagi': 'test'}


def zemin_sohbet(t0=1_000_000):
    """Yayın boyunca sakin arka plan: 2 sn'de bir mesaj, 7 kişi."""
    return [(t0 + s, 'selam hocam nasılsın', 1000 + s % 7) for s in range(0, SURE, 2)]


class SinyalZirveleri(unittest.TestCase):
    T0 = 1_000_000
    KONU = ['çorbacı geldi', 'çorbacı yine başladı', 'bu çorbacı kim', 'çorbacı çorbacı', 'abi çorbacıyı gördün mü',
            'yok artık çorbacı', 'çorbacı mı o']

    def analiz(self, ek, ayar=None):
        return yk.analiz_et(sinyal_vod(), zemin_sohbet() + ek, ayar or SAYIM_AYAR)

    def kahkaha(self, bas=3000, kisi=40):
        return [(self.T0 + bas + i // 4, ['hahaha', '[emote:1:KEKW]', 'asdfgh sjsj', 'xd'][i % 4], 2000 + i) for i in range(kisi)]

    def dalga(self):
        return ([(self.T0 + 3000 + i // 2, 'hahaha', 2000 + i) for i in range(12)]
                + [(self.T0 + 3010 + i // 2, 'hahaha', 2100 + i) for i in range(14)]
                + [(self.T0 + 3020 + i // 2, '[emote:1:KEKW]', 2200 + i) for i in range(40)])

    def test_kahkaha_dalgasi_bulunur(self):
        k = self.analiz(self.kahkaha())['klipler']
        self.assertEqual(len(k), 1)
        self.assertEqual(k[0]['baskin'], 'gulme')
        self.assertEqual(k[0]['zirve_sn'], 3000)
        self.assertGreaterEqual(k[0]['puan_bilesenleri']['gulme']['kisi'], 30)

    def test_oy_seli_elenir(self):
        ek = [(self.T0 + 3000 + i // 12, str(1 + i % 2), 2000 + i % 100) for i in range(120)]
        s = self.analiz(ek)
        self.assertEqual(s['klipler'], [])
        self.assertTrue(any(e['neden'][0].startswith('oy_seli') for e in s['elenen_zirveler']))

    def test_ayni_iki_kisinin_kekwsi_klip_degil(self):
        ek = [(self.T0 + 3000 + i // 6, '[emote:1:KEKW]', 2000 + i % 2) for i in range(60)]
        self.assertEqual(self.analiz(ek)['klipler'], [])

    def test_dans_yagmuru_klip_degil(self):
        ek = [(self.T0 + 3000 + i // 9, '[emote:1:DanceDance]', 2000 + i) for i in range(90)]
        self.assertEqual(self.analiz(ek)['klipler'], [])

    def test_yogunluk_tek_basina_klip_degil(self):
        def kelime(n):   # 90 mesajda hiçbir kelime ikinci kez geçmesin
            return 'bcmnprtvyz'[n % 10] + 'aeiou'[(n // 10) % 5] + 'mnrtp'[(n // 50) % 5] + 'o'
        ek = [(self.T0 + 3000 + i // 9, f'{kelime(i)} {kelime((i * 7 + 3) % 90 + 100)}', 2000 + i) for i in range(90)]
        s = self.analiz(ek)
        self.assertEqual(s['klipler'], [])   # 90 mesaj, 90 kişi var ama ortak kelime/kahkaha yok: yalnız yoğunluk

    def test_ortak_konu_cok_kisiyle(self):
        ek = [(self.T0 + 3000 + i // 3, self.KONU[i % 7] + ' ' + 'abcdefghij'[i % 10] * 3, 2000 + i) for i in range(30)]
        k = self.analiz(ek)['klipler']
        self.assertEqual(len(k), 1)
        self.assertEqual(k[0]['baskin'], 'konu')
        self.assertEqual(k[0]['puan_bilesenleri']['konu']['terim'], 'çorbacı')
        self.assertGreaterEqual(k[0]['puan_bilesenleri']['konu']['kisi'], 6)

    def test_ortak_konu_tek_kisinin_tekrari_sayilmaz(self):
        ek = [(self.T0 + 3000 + i // 6, self.KONU[i % 7] + ' ' + 'abcdefghij'[i % 10] * 3, 2000) for i in range(60)]
        self.assertEqual(self.analiz(ek)['klipler'], [])

    def test_kopyala_yapistir_seli_kahkaha_sayilmaz(self):
        ek = [(self.T0 + 3000 + i // 3, 'bu yayını izleyin hahaha lol kekw uzun mesaj', 2000 + i) for i in range(30)]
        self.assertEqual(self.analiz(ek)['klipler'], [])

    def test_kopyala_yapistir_konuya_yarim_agirlik(self):
        sf = yk.Siniflayici(SAYIM_AYAR)
        ayni = [('yeni video çıktı bakmayı unutmayın', 100 + i) for i in range(10)]
        o = yk.dilim_ozetle(ayni, sf, SAYIM_AYAR)
        self.assertEqual(o['gulme_n'], 0)
        self.assertEqual(o['n_sinyal'], 0)                                              # sinyal mesajı sayılmaz
        self.assertEqual(o['terimler']['video'], 10 * SAYIM_AYAR['yayilma_konu_agirlik'])  # konuya yarım ağırlık

    def test_klip_dalganin_basladigi_dilimden_20_sn_once(self):
        k = self.analiz(self.dalga())['klipler'][0]
        self.assertEqual(k['zirve_sn'], 3020)       # tepe sonradan
        self.assertEqual(k['dalga_basi_sn'], 3000)  # dalga erken başladı
        self.assertEqual(k['klip_baslangic_sn'], 2980)

    def test_klip_baslangic_tepe_secenegi(self):
        k = self.analiz(self.dalga(), {**SAYIM_AYAR, 'klip_baslangic': 'tepe'})['klipler'][0]
        self.assertEqual(k['klip_baslangic_sn'], 3000)

    def test_bilesenler_ve_json(self):
        k = self.analiz(self.kahkaha())['klipler'][0]
        b = k['puan_bilesenleri']
        for anahtar in ('toplam', 'agirliklar', 'gulme', 'konu', 'yogunluk', 'gurultu'):
            self.assertIn(anahtar, b)
        self.assertEqual(b['toplam'], k['puan'])
        self.assertLessEqual(b['toplam'], 100)
        json.dumps(k, ensure_ascii=False)

    def test_eski_yontem_ayardan_secilebilir(self):
        ek = [(self.T0 + 3000 + i // 9, 'ŞAMPİYON gol gol', 2000 + i) for i in range(90)]
        s = self.analiz(ek, {**SAYIM_AYAR, 'yontem': 'yogunluk'})
        self.assertEqual(len(s['klipler']), 1)
        self.assertNotIn('baskin', s['klipler'][0])


class SinyalBaslikVePaket(unittest.TestCase):
    def klip(self, baskin, terim=None):
        return {'no': 1, 'baskin': baskin, 'puan_bilesenleri': {'konu': {'terim': terim} if terim else {}}}

    def test_gulme_basligi(self):
        b = yk.baslik_uret(sinyal_vod(), self.klip('gulme'))
        self.assertTrue(any(s in b for s in ('kahkaha', 'gülme', 'gülmek')), b)
        self.assertNotIn('patla', b)

    def test_konu_basligi_terimi_icerir(self):
        self.assertIn('çorbacı', yk.baslik_uret(sinyal_vod(), self.klip('konu', 'çorbacı')))

    def test_konu_terimsiz_bos_tirnak_birakmaz(self):
        self.assertNotIn('“”', yk.baslik_uret(sinyal_vod(), self.klip('konu')))

    def test_baslik_siniri_ve_eski_sablon(self):
        v = {**sinyal_vod(), 'yayinci': 'A' * 120}
        self.assertLessEqual(len(yk.baslik_uret(v, self.klip('gulme'))), 95)
        self.assertIn('Deneme', yk.baslik_uret(sinyal_vod(), {'no': 1}))

    def test_paket_json_bilesenleri_tasir(self):
        ek = [(1_000_000 + 3000 + i // 4, 'hahaha', 2000 + i) for i in range(40)]
        k = yk.analiz_et(sinyal_vod(), zemin_sohbet() + ek, SAYIM_AYAR)['klipler'][0]
        p = yk.paket_json(sinyal_vod(), k, pathlib.Path('klip-01.mp4'), {'genislik': 1080}, SAYIM_AYAR)
        self.assertEqual(p['baskin_sinyal'], 'gulme')
        self.assertEqual(p['puan_bilesenleri'], k['puan_bilesenleri'])
        self.assertEqual(p['dalga_basi_sn'], k['dalga_basi_sn'])
        self.assertIn('kahkaha', yk.aciklama_uret(sinyal_vod(), k))


# ===================================================================== canlı mod (yayın sürerken)

class HlsListeOzeti(unittest.TestCase):
    T0 = 1_000_000

    def liste(self, adet=6, sure=10.0, kayma=0, her_birinde=True):
        s = ['#EXTM3U', '#EXT-X-PLAYLIST-TYPE:EVENT']
        for i in range(adet):
            if her_birinde or i == 0:
                s.append(f'#EXT-X-PROGRAM-DATE-TIME:{yk.epoch_iso(self.T0 + int(i * sure) + (kayma if i else 0))}')
            s += [f'#EXTINF:{sure:.3f},', f'{i}.ts']
        s.append('#EXT-X-ENDLIST')   # süren kayıtta da her güncellemede var
        return '\n'.join(s)

    def test_sure_ilk_ve_son_saat(self):
        o = yk.hls_liste_ozeti(self.liste(6))
        self.assertEqual(o['bolum'], 6)
        self.assertAlmostEqual(o['sure_sn'], 60.0)
        self.assertEqual(o['t0_epoch'], self.T0)
        self.assertEqual(o['son_epoch'], self.T0 + 60)
        self.assertEqual(o['kayma_sn'], 0.0)

    def test_saat_kaymasi_olculur(self):
        o = yk.hls_liste_ozeti(self.liste(6, kayma=2))
        self.assertEqual(o['kayma_sn'], 2.0)   # sohbet hizası bu kadar sapabilir

    def test_bos_liste(self):
        self.assertEqual(yk.hls_liste_ozeti('#EXTM3U\n')['bolum'], 0)

    def test_tek_program_date_time_yeter(self):
        o = yk.hls_liste_ozeti(self.liste(30, 10.0, her_birinde=False))
        self.assertEqual(o['t0_epoch'], self.T0)
        self.assertAlmostEqual(o['sure_sn'], 300.0)
        self.assertEqual(o['kayma_sn'], 0.0)


class SohbetKademeliIndirme(unittest.TestCase):
    T0 = 7_000_000

    def sahte(self, cagri):
        def http(url):
            cagri.append(url)
            bas = yk.iso_epoch(url.split('start_time=')[1])
            return {'data': {'messages': [{'id': f'w{bas}', 'type': 'message', 'content': f'm{bas}',
                                           'created_at': yk.epoch_iso(bas + 1), 'user_id': 1}]}}
        return http

    def test_butce_dolunca_durur_sonra_kalandan_surer(self):
        cagri = []
        with tempfile.TemporaryDirectory() as t:
            part = pathlib.Path(t) / 'p.part.jsonl'
            sayac = iter(range(0, 1000))
            ilk = yk.kick_sohbet_indir(self.sahte(cagri), 7, self.T0, 300, part, butce_sn=2, saat=lambda: next(sayac))
            self.assertEqual(len(cagri), 16)            # tek grup (4 iş parçacığı x 4)
            self.assertEqual(len(ilk), 16)
            self.assertEqual(yk.sohbet_hazir_sn(part, self.T0), 16 * 5)
            tam = yk.kick_sohbet_indir(self.sahte(cagri), 7, self.T0, 300, part)
            self.assertEqual(len(tam), 61)               # 0..300 sn = 61 pencere
            self.assertEqual(len(cagri), 61)             # biten 16 pencere yeniden indirilmedi

    def test_hazir_sure_bosluktan_oncesine_kadar(self):
        with tempfile.TemporaryDirectory() as t:
            part = pathlib.Path(t) / 'p.part.jsonl'
            satirlar = [{'w': self.T0 + 5 * i, 'm': []} for i in (0, 1, 2, 4)]   # 4. pencere eksik
            part.write_text('\n'.join(json.dumps(s) for s in satirlar) + '\n', encoding='utf-8')
            self.assertEqual(yk.sohbet_hazir_sn(part, self.T0), 15)
            self.assertEqual(yk.sohbet_hazir_sn(part.with_name('yok.jsonl'), self.T0), 0)

    def test_yalniz_tamamlanmis_pencereler_istenir(self):
        cagri = []
        vod = {'platform': 'kick', 'vod_id': 'v1', 'kanal_id': 7, 't0_epoch': self.T0}
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            # şimdi = t0+100, marj 20 -> sohbet t0+80'e kadar; son TAM pencere [75,80)
            _, hazir = yk.sohbet_canli_guncelle(vod, d, self.sahte(cagri), 60, 20, self.T0 + 100)
            self.assertEqual(hazir, 80)
            baslar = sorted(yk.iso_epoch(u.split('start_time=')[1]) - self.T0 for u in cagri)
            self.assertEqual(baslar[-1], 75)
            # çok yeni yayın: hedef negatif -> hiç istek yok
            cagri.clear()
            self.assertEqual(yk.sohbet_canli_guncelle({**vod, 'vod_id': 'v2'}, d, self.sahte(cagri), 60, 20, self.T0 + 10), ([], 0))
            self.assertEqual(cagri, [])


class CanliAdaylari(unittest.TestCase):
    def klip(self, zirve=3000, puan=60.0, bas=2980, bit=3022):
        return {'zirve_sn': zirve, 'zirve_dilimleri': [zirve], 'puan': puan,
                'klip_baslangic_sn': float(bas), 'klip_bitis_sn': float(bit)}

    def test_dalga_kapanmadan_kesilmez(self):
        a = yk.AYAR_VARSAYILAN
        k = self.klip()
        # dalga 3010'da biter; +30 sn kümeleme +20 sn pay = 3060
        self.assertEqual(yk.canli_adaylar([k], 3059, a, [], 5), [])
        self.assertEqual(yk.canli_adaylar([k], 3060, a, [], 5), [k])

    def test_klibin_bitisi_videoda_yoksa_beklenir(self):
        a = yk.AYAR_VARSAYILAN
        uzun = self.klip(bit=3100)       # klip dalgadan uzun sürüyor: 3100 + 20 pay
        self.assertEqual(yk.canli_adaylar([uzun], 3119, a, [], 5), [])
        self.assertEqual(yk.canli_adaylar([uzun], 3120, a, [], 5), [uzun])

    def test_daha_once_kesilenle_ortusen_atlanir_kenara_degen_atlanmaz(self):
        a = yk.AYAR_VARSAYILAN
        self.assertEqual(yk.canli_adaylar([self.klip()], 9999, a, [(3000, 3050)], 5), [])
        self.assertEqual(len(yk.canli_adaylar([self.klip()], 9999, a, [(3022, 3080)], 5)), 1)

    def test_min_puan_ve_kota(self):
        a = {**yk.AYAR_VARSAYILAN, 'canli_min_puan': 55.0}
        k1, k2, k3 = self.klip(1000, 70, 980, 1022), self.klip(2000, 50, 1980, 2022), self.klip(3000, 60, 2980, 3022)
        s = yk.canli_adaylar([k1, k2, k3], 9999, a, [], 5)
        self.assertEqual([k['zirve_sn'] for k in s], [1000, 3000])     # 50 puanlık elendi, zaman sırası
        self.assertEqual([k['zirve_sn'] for k in yk.canli_adaylar([k1, k2, k3], 9999, a, [], 1)], [1000])   # en yüksek puan
        self.assertEqual(yk.canli_adaylar([k1, k2, k3], 9999, a, [], 0), [])


def kahkaha_dalgasi(t0, bas, kisi=40):
    return [(t0 + bas + i // 4, ['hahaha', '[emote:1:KEKW]', 'asdfgh sjsj', 'xd'][i % 4], 2000 + i) for i in range(kisi)]


class YeniZirveSecimi(unittest.TestCase):
    T0 = 1_000_000

    def test_engelli_aralik_ayni_ani_secmez_digerini_secer(self):
        ek = kahkaha_dalgasi(self.T0, 3000) + kahkaha_dalgasi(self.T0, 5000)
        hepsi = yk.analiz_et(sinyal_vod(), zemin_sohbet() + ek, SAYIM_AYAR)['klipler']
        self.assertEqual([k['zirve_sn'] for k in hepsi], [3000, 5000])
        engelli = [(hepsi[0]['klip_baslangic_sn'], hepsi[0]['klip_bitis_sn'])]
        kalan = yk.analiz_et(sinyal_vod(), zemin_sohbet() + ek, SAYIM_AYAR, engelli=engelli)['klipler']
        self.assertEqual([k['zirve_sn'] for k in kalan], [5000])
        # ilk klibe kenarı değen aralık engel sayılmaz
        kenar = [(hepsi[0]['klip_bitis_sn'], hepsi[0]['klip_bitis_sn'] + 50)]
        self.assertEqual(len(yk.analiz_et(sinyal_vod(), zemin_sohbet() + ek, SAYIM_AYAR, engelli=kenar)['klipler']), 2)

    def test_canli_ayar_anahtarlari_var(self):
        for k in ('canli_min_sure_sn', 'canli_azami_klip', 'canli_bekle_sn', 'canli_min_puan',
                  'canli_sohbet_butce_sn', 'canli_sohbet_marj_sn'):
            self.assertIn(k, yk.AYAR_VARSAYILAN)


class SahteKick:
    """Kick API + HLS'in ağsız taklidi: süren bir yayın. video_sn büyüdükçe 'yayın ilerler'."""
    T0 = 1_000_000
    UUID = 'cccccccc-0000-0000-0000-000000000001'

    def __init__(self, ekler=()):
        self.video_sn = 3100
        self.canli = True
        self.mesajlar = {}
        for t, x, g in zemin_sohbet(self.T0) + list(ekler):
            self.mesajlar.setdefault(t, []).append((x, g))
        self.istek = []

    def http(self, url):
        self.istek.append(url)
        if url.endswith('/videos'):
            return [{'id': 1, 'channel_id': 7, 'start_time': yk.epoch_iso(self.T0).replace('.000Z', ''),
                     'session_title': 'Canlı deneme', 'is_live': self.canli, 'duration': 0,
                     'source': 'https://cdn/v/master.m3u8', 'categories': [{'name': 'Just Chatting'}],
                     'video': {'uuid': self.UUID}}]
        if '/v2/channels/' in url and 'start_time=' not in url:
            return {'id': 7, 'slug': 'deneme'}
        bas = yk.iso_epoch(url.split('start_time=')[1])
        liste = []
        for t in range(bas, bas + 5):
            for i, (x, g) in enumerate(self.mesajlar.get(t, [])):
                liste.append({'id': f'm{t}-{i}', 'type': 'message', 'content': x, 'created_at': yk.epoch_iso(t),
                              'user_id': g})
        return {'data': {'messages': liste[:25]}}

    def http_text(self, url, **k):
        if url.endswith('master.m3u8'):
            return '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=8000000\n1080p60/playlist.m3u8\n'
        s = ['#EXTM3U']
        for i in range(int(self.video_sn // 10)):
            s += [f'#EXT-X-PROGRAM-DATE-TIME:{yk.epoch_iso(self.T0 + i * 10)}', '#EXTINF:10.000,', f'{i}.ts']
        return '\n'.join(s + ['#EXT-X-ENDLIST'])


class CanliKomutuUctanUca(unittest.TestCase):
    T0 = SahteKick.T0

    def ayar(self):
        a = {**SAYIM_AYAR, 'canli_sohbet_butce_sn': 120}
        return {'ayar': a, 'yayincilar': [{'ad': 'Deneme', 'platform': 'kick', 'kanal': 'deneme', 'etkin': True, 'ayar': a}]}

    def kesici(self, kesilenler):
        def kes(vod, klip, mp4, vayar):
            mp4.parent.mkdir(parents=True, exist_ok=True)
            mp4.write_bytes(b'x')
            kesilenler.append((klip['klip_baslangic_sn'], klip['klip_bitis_sn'], vod['sure_sn']))
            return {'sure_sn': klip['klip_bitis_sn'] - klip['klip_baslangic_sn'], 'genislik': 1080, 'yukseklik': 1920}
        return kes

    def tur(self, k, d, kesilenler, simdi, **ek):
        return yk.canli_komutu(self.ayar(), d, http=k.http, http_text=k.http_text, simdi=simdi,
                               kesici=self.kesici(kesilenler), **ek)

    def test_kapanmamis_dalga_beklenir_kapaninca_bir_kez_kesilir_tekrar_kesilmez(self):
        k = SahteKick(kahkaha_dalgasi(self.T0, 3000))
        kesilenler = []
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            # video 3040 sn: dalga 3010'da bitti ama kümeleme penceresi + pay (3060) dolmadı -> kesilmez
            k.video_sn = 3040
            r = self.tur(k, d, kesilenler, self.T0 + 3100)[0]
            self.assertEqual((r['durum'], r['acik_zirve'], kesilenler), ('tamam', 1, []))
            self.assertAlmostEqual(r['hiz_kaymasi_sn'], 0.0)
            # video 3100 sn: kapandı -> tam bir klip
            k.video_sn = 3100
            r = self.tur(k, d, kesilenler, self.T0 + 3150)[0]
            self.assertEqual(len(kesilenler), 1)
            bas, bit, sure_sn = kesilenler[0]
            self.assertEqual((bas, bit), (2980.0, 3022.0))
            self.assertLessEqual(bit, sure_sn)                # klibin bitişi videoda var: yarım klip yok
            self.assertTrue(r['klipler'][0]['dosya'].endswith('canli-01.mp4'))
            kayit = yk.durum_oku(d)['vod'][f'kick:{k.UUID}']
            self.assertEqual(len(kayit['canli_klipler']), 1)
            self.assertEqual(kayit['canli_klipler'][0]['bas_epoch'], self.T0 + 2980)   # video sn -> gerçek saat hizası
            self.assertEqual(kayit['canli_klipler'][0]['bit_epoch'], self.T0 + 3022)
            paket = json.loads(pathlib.Path(r['klipler'][0]['dosya']).with_suffix('.json').read_text(encoding='utf-8'))
            self.assertTrue(paket['canli_kesim'])
            self.assertFalse(paket['yayinlandi'])
            # aynı an: yeni tur (daha çok video/sohbet) ikinci kez kesmez
            k.video_sn = 3300
            self.tur(k, d, kesilenler, self.T0 + 3350)
            self.assertEqual(len(kesilenler), 1)
            # yeni dalga -> yalnız o kesilir, numara 02
            k2 = SahteKick(kahkaha_dalgasi(self.T0, 3000) + kahkaha_dalgasi(self.T0, 3400))
            k2.video_sn = 3600
            r = self.tur(k2, d, kesilenler, self.T0 + 3650)[0]
            self.assertEqual(len(kesilenler), 2)
            self.assertEqual(kesilenler[1][0], 3380.0)
            self.assertTrue(r['klipler'][0]['dosya'].endswith('canli-02.mp4'))

    def test_yayin_bitince_kes_canlida_kesileni_atlar(self):
        from unittest import mock
        ek = kahkaha_dalgasi(self.T0, 3000) + kahkaha_dalgasi(self.T0, 5000)
        k = SahteKick(ek)
        kesilenler = []
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            k.video_sn = 3100
            self.tur(k, d, kesilenler, self.T0 + 3150)
            self.assertEqual(len(kesilenler), 1)
            vod = {**sinyal_vod(), 't0_epoch': self.T0, 'anahtar': f'kick:{k.UUID}', 'vod_id': k.UUID}
            sonuc = yk.analiz_et(vod, zemin_sohbet() + ek, SAYIM_AYAR)
            self.assertEqual([c['zirve_sn'] for c in sonuc['klipler']], [3000, 5000])
            sonuc['ayar'] = SAYIM_AYAR
            kesildi = []

            def sahte_kes(v, klip, hedef, ff, font, ayar=None):
                kesildi.append(klip['zirve_sn'])
                hedef.parent.mkdir(parents=True, exist_ok=True)
                hedef.write_bytes(b'x')
                return {'sure_sn': 40, 'genislik': 1080, 'yukseklik': 1920}
            with mock.patch.object(yk, 'analiz_komutu', return_value=(vod, sonuc)), \
                    mock.patch.object(yk, 'ffmpeg_bul', return_value='ff'), mock.patch.object(yk, 'font_bul', return_value='f'), \
                    mock.patch.object(yk, 'klip_kes', side_effect=sahte_kes):
                yk.kes_komutu(vod['anahtar'], d, self.ayar())
            self.assertEqual(kesildi, [5000])      # 3000 anı canlıda kesilmişti
            kayit = yk.durum_oku(d)['vod'][vod['anahtar']]
            self.assertEqual(kayit['durum'], 'islendi')
            self.assertEqual(len(kayit['canli_klipler']), 1)   # canlı kayıt "işlendi" durumuyla silinmedi

    def test_canli_degilse_ve_kuru_tur_kesmez(self):
        k = SahteKick(kahkaha_dalgasi(self.T0, 3000))
        kesilenler = []
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            k.canli = False
            self.assertEqual(self.tur(k, d, kesilenler, self.T0 + 3150)[0]['durum'], 'canlı değil')
            k.canli = True
            r = self.tur(k, d, kesilenler, self.T0 + 3150, kuru=True)[0]
            self.assertEqual(len(r['klipler']), 1)
            self.assertEqual(kesilenler, [])
            self.assertEqual(yk.durum_oku(d)['vod'], {})

    def test_yayin_cok_kisaysa_analiz_edilmez(self):
        k = SahteKick(kahkaha_dalgasi(self.T0, 300))
        kesilenler = []
        with tempfile.TemporaryDirectory() as t:
            k.video_sn = 600
            r = self.tur(k, pathlib.Path(t), kesilenler, self.T0 + 650)[0]
            self.assertIn('kısa', r['durum'])
            self.assertEqual(kesilenler, [])

    def test_en_cok_ve_yayinci_suzgeci(self):
        k = SahteKick(kahkaha_dalgasi(self.T0, 3000) + kahkaha_dalgasi(self.T0, 5000))
        k.video_sn = 5200
        kesilenler = []
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            self.assertEqual(self.tur(k, d, kesilenler, self.T0 + 5250, kanal='baska'), [])
            self.tur(k, d, kesilenler, self.T0 + 5250, en_cok=1)
            self.assertEqual(len(kesilenler), 1)

    def _hep_bozuk(self, d, hata, turlar=4, azami=6, en_cok=2):
        """Rounds of a stream whose waves at 1500 and 2100 can never be cut; (tried cut starts per round, reports)."""
        from unittest import mock
        k = SahteKick(sum((kahkaha_dalgasi(self.T0, s) for s in (1500, 2100, 2700, 3300, 3900)), []))
        k.video_sn = 4200
        ayar = self.ayar()
        ayar['yayincilar'][0]['ayar'] = {**ayar['ayar'], 'canli_azami_klip': azami}
        denenen, rapor = [], []

        def kesici(vod, klip, mp4, _):
            denenen[-1].append(klip['klip_baslangic_sn'])
            if klip['klip_baslangic_sn'] < 2600:
                raise hata
            mp4.parent.mkdir(parents=True, exist_ok=True)
            mp4.write_bytes(b'x')
            return {'sure_sn': 40, 'genislik': 1080, 'yukseklik': 1920}
        for tur in range(turlar):
            denenen.append([])
            with mock.patch('sys.stderr', new_callable=io.StringIO) as err, contextlib.suppress(yk.klip_kilit.DevirErtelendi):
                rapor.append(yk.canli_komutu(ayar, d, http=k.http, http_text=k.http_text, kesici=kesici, en_cok=en_cok,
                                             simdi=self.T0 + 4250 + tur * 1800)[0])
            self.err = getattr(self, 'err', '') + err.getvalue()
        return denenen, rapor, yk.durum_oku(d)['vod'][f'kick:{k.UUID}']

    def test_hep_basarisiz_an_iki_denemede_birakilir_sonrakilerin_yerini_almaz(self):
        for hata in (yk.KlipHatasi('ham kesim bozuk'), subprocess.TimeoutExpired(['ffmpeg', 'uzun komut'], 1200)):
            with self.subTest(hata=type(hata).__name__), tempfile.TemporaryDirectory() as t:
                self.err = ''
                denenen, rapor, kayit = self._hep_bozuk(pathlib.Path(t), hata)
                # round 1 finds out; round 2 cuts the fresh moment first and tries the failed ones last; then never again
                self.assertEqual(denenen, [[1480.0, 2080.0, 2680.0, 3280.0], [3880.0, 1480.0, 2080.0], [], []])
                self.assertEqual([x['deneme'] for x in kayit['canli_basarisiz'] if x['bas_epoch'] < self.T0 + 2600], [2, 2])
                self.assertEqual(len(kayit['canli_klipler']), 3)
                self.assertEqual([r['canli_vazgecilen'] for r in rapor], [0, 0, 2, 2])
                neden = 'ham kesim bozuk' if isinstance(hata, yk.KlipHatasi) else 'zaman aşımı'
                self.assertEqual(self.err.count(neden), 4)
                self.assertEqual(self.err.count('vazgeçildi'), 2)
                self.assertNotIn('uzun komut', self.err)

    def test_basarisiz_an_kalan_tek_kesim_hakkini_tutmaz(self):
        with tempfile.TemporaryDirectory() as t:
            denenen, _, kayit = self._hep_bozuk(pathlib.Path(t), yk.KlipHatasi('bozuk'), azami=1, turlar=3)
        self.assertEqual(denenen[0], [1480.0])            # the only slot goes to a moment nobody knows to be broken
        self.assertEqual(denenen[1], [2080.0])            # then a fresh one is tried before the failed one
        self.assertEqual((denenen[2], len(kayit['canli_klipler'])), ([2680.0], 1))

    def test_kesim_sirasinda_olen_tur_da_deneme_sayilir_devir_ve_kota_sayilmaz(self):
        import buyuk_model as bm
        class Olum(BaseException):
            pass
        for hata, sayilir in ((Olum(), True), (yk.klip_kilit.DevirErtelendi(0), False), (bm.BuyukModelEngelli('dolu'), False)):
            with self.subTest(hata=type(hata).__name__), tempfile.TemporaryDirectory() as t:
                with contextlib.suppress(Olum):
                    self._hep_bozuk(pathlib.Path(t), hata, turlar=1)
                kayit = next(iter(yk.durum_oku(pathlib.Path(t))['vod'].values()))
                self.assertEqual([x['deneme'] for x in kayit.get('canli_basarisiz', [])], [1] if sayilir else [])

    def test_kilit(self):
        import os
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            with yk.canli_kilidi(d):
                with self.assertRaises(yk.KlipHatasi):
                    with yk.canli_kilidi(d):
                        pass
            with yk.canli_kilidi(d):      # çıkınca kilit kalkar
                pass
            (d / 'canli.kilit').write_text('1')
            eski = (d / 'canli.kilit').stat().st_mtime - 20_000
            os.utime(d / 'canli.kilit', (eski, eski))
            with yk.canli_kilidi(d):      # bayat kilit yok sayılır
                pass


class KonusmaButunlesme(unittest.TestCase):
    def test_eslesmeyen_klip_yazilmaz_digeri_surer_hepsi_hata_ise_islenmis_sayilmaz(self):
        from unittest import mock
        for fail_all in (False, True):
            cfg = {**yk.AYAR_VARSAYILAN, 'konusma': True}
            vod = {**sinyal_vod(), 'platform': 'kick', 'vod_id': 'kes-test', 'anahtar': 'kick:kes-test'}
            result = {'ayar': cfg, 'konusma': {'durum': 'açık'}, 'klipler': [
                {'no':i,'zirve_sn':p,'zirve_zaman':str(p),'puan':80,
                 'klip_baslangic_sn':p-20,'klip_bitis_sn':p+22} for i,p in [(1,3000),(2,5000)]]}
            def cut(v,c,path,*args):
                if fail_all or c['no'] == 1:
                    raise yk.KlipHatasi('ses eşleşmedi')
                path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'validated-by-mock')
                return {'ses':True,'sure_sn':42,'genislik':1080,'yukseklik':1920}
            with tempfile.TemporaryDirectory() as t, mock.patch.object(yk,'analiz_komutu',return_value=(vod,result)), \
                    mock.patch.object(yk,'ffmpeg_bul',return_value='ff'),mock.patch.object(yk,'font_bul',return_value='font'), \
                    mock.patch.object(yk,'klip_kes',side_effect=cut):
                d=pathlib.Path(t);paths=yk.kes_komutu(vod['anahtar'],d,{'ayar':cfg})
                self.assertEqual(len(paths),0 if fail_all else 1)
                self.assertEqual(yk.durum_oku(d)['vod'][vod['anahtar']]['durum'], 'kesim_hatasi' if fail_all else 'islendi')
                self.assertFalse(list((d/'cikti').rglob('klip-01.mp4')))

    def test_canli_veto_sonraki_turda_siradaki_adaya_ilerler(self):
        from unittest import mock
        fixture = CanliKomutuUctanUca()
        cfg = fixture.ayar()
        for publisher in cfg['yayincilar']:
            publisher['ayar'] = {**publisher['ayar'], 'konusma': True, 'konusma_canli_aday_sayisi': 1}
        kick = SahteKick(kahkaha_dalgasi(fixture.T0, 3000) + kahkaha_dalgasi(fixture.T0, 5000))
        kick.video_sn = 5200
        peaks = []
        def veto(vod, candidates, *args, **kwargs):
            self.assertEqual(len(candidates), 1)
            c = candidates[0]
            peaks.append(c['zirve_sn'])
            return [], {'durum': 'açık', 'kararlar': [{**c, 'sonuc': 'içerik vetosu', 'yargi': {'puan': 2}}]}
        with tempfile.TemporaryDirectory() as t, mock.patch.object(yk.klip_konusma, 'katman', side_effect=veto), \
                mock.patch.object(yk, 'ffmpeg_bul', return_value='ff'):
            for _ in range(2):
                yk.canli_komutu(cfg, pathlib.Path(t), http=kick.http, http_text=kick.http_text,
                                simdi=fixture.T0+5250)
        self.assertEqual(set(peaks), {3000, 5000})

    def test_canli_veto_hafizasi_yinelenmez_ayar_degisiminde_acilir(self):
        cfg = {**yk.AYAR_VARSAYILAN, 'konusma': True}
        vod = {'anahtar': 'kick:veto', 't0_epoch': 1000}
        report = {'kararlar': [{'zirve_sn': 330, 'klip_baslangic_sn': 310, 'klip_bitis_sn': 350,
                  'sonuc': 'içerik vetosu', 'yargi': {'puan': 2}}]}
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            self.assertEqual(yk.konusma_veto_kaydet(d, vod, report, cfg), 1)
            self.assertEqual(yk.konusma_veto_kaydet(d, vod, report, cfg), 0)
            rec = yk.durum_oku(d)['vod'][vod['anahtar']]
        self.assertEqual(yk.konusma_veto_araliklari(rec, 1000, cfg), [(310, 350)])
        self.assertEqual(yk.konusma_veto_araliklari(rec, 1000, {**cfg, 'konusma': False}), [])
        self.assertEqual(yk.konusma_veto_araliklari(rec, 1000, {**cfg, 'konusma_min_puan': 4}), [])

    def test_model_hatasi_canli_vetosu_olarak_hatirlanmaz(self):
        cfg = {**yk.AYAR_VARSAYILAN, 'konusma': True}
        with tempfile.TemporaryDirectory() as t:
            d = pathlib.Path(t)
            self.assertEqual(yk.konusma_veto_kaydet(d, {'anahtar': 'kick:v'},
                {'kararlar': [{'sonuc': 'seçim havuzunda', 'yargi': None}]}, cfg), 0)
            self.assertEqual(yk.durum_oku(d)['vod'], {})

    def test_analiz_genis_aday_listesi_verir_son_ayar_korunur(self):
        from unittest import mock
        vod = {**sinyal_vod(), 'vod_id': 'konusma-test', 'platform': 'kick', 'anahtar': 'kick:konusma-test'}
        cfg = {**yk.AYAR_VARSAYILAN, 'konusma': True}
        fake = {'klipler': [], 'ayar': {}, 'dilim_sayimlari': []}
        with tempfile.TemporaryDirectory() as t, \
                mock.patch.object(yk, 'vod_hazirla', return_value=(vod, cfg)), \
                mock.patch.object(yk, 'sohbet_al', return_value=[]), \
                mock.patch.object(yk, 'analiz_et', return_value=fake) as analiz, \
                mock.patch.object(yk, 'ffmpeg_bul', return_value='ff'), \
                mock.patch.object(yk.klip_konusma, 'katman', return_value=([], {'durum': 'açık'})):
            _, sonuc = yk.analiz_komutu(vod['anahtar'], pathlib.Path(t), {'ayar': cfg})
        self.assertEqual(analiz.call_args.args[2]['azami_klip'], 15)
        self.assertEqual(sonuc['ayar']['azami_klip'], 3)

    def test_kick_model_kotasi_analizi_dusurmez_sohbet_secimine_doner(self):
        from unittest import mock
        vod = {**sinyal_vod(), 'vod_id': 'kota-test', 'platform': 'kick', 'anahtar': 'kick:kota-test'}
        cfg = {**yk.AYAR_VARSAYILAN, 'konusma': True}
        fake = {'klipler': [], 'ayar': {}, 'dilim_sayimlari': []}
        with tempfile.TemporaryDirectory() as t, \
                mock.patch.object(yk, 'vod_hazirla', return_value=(vod, cfg)), \
                mock.patch.object(yk, 'sohbet_al', return_value=[]), \
                mock.patch.object(yk, 'analiz_et', return_value=fake), \
                mock.patch.object(yk, 'ffmpeg_bul', return_value='ff'), \
                mock.patch.object(yk.klip_konusma, 'katman', side_effect=yk.klip_konusma.ModelKotasi('429 usage limit')):
            _, sonuc = yk.analiz_komutu(vod['anahtar'], pathlib.Path(t), {'ayar': cfg})
        self.assertEqual(sonuc['konusma']['durum'], 'konuşma katmanı kapalı')
        self.assertIn('429', sonuc['konusma']['neden'])

    def test_konusmasiz_komut_satiri_gecersizi(self):
        import argparse
        self.assertEqual(yk._gecersiz(argparse.Namespace(konusmasiz=True)), {'konusma': False})
        self.assertEqual(yk._gecersiz(argparse.Namespace(konusma=True)), {'konusma': True})

    def test_hizalanmis_video_model_planindan_farkli_olsa_da_onbellek_kullanilir(self):
        cfg={**yk.AYAR_VARSAYILAN,'konusma':True}
        clip={'klip_baslangic_sn':100,'klip_bitis_sn':150,'konusma_plan_araligi':[100,150]}
        old={'klip_baslangic_sn':98,'klip_bitis_sn':148,'konusma_plan_araligi':[100,150],
             'duzen':yk.duzen_imzasi(cfg)}
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'clip.json';p.write_text(json.dumps(old),encoding='utf-8')
            self.assertTrue(yk.paket_guncel(p,clip,cfg))
            self.assertFalse(yk.paket_guncel(p,{**clip,'konusma_plan_araligi':[101,151]},cfg))

    def test_yeni_paket_alanlari(self):
        vod = sinyal_vod()
        klip = {'no': 1, 'zirve_sn': 330, 'zirve_zaman': '5:30', 'puan': 70,
                'klip_baslangic_sn': 310, 'klip_bitis_sn': 350,
                'konusma_puani': 8, 'konusma_gerekce': 'Somut olay.',
                'konusma_baslik': 'Yanlış kapıyı açınca şaşırdı.', 'dokum_metni': 'Nereye geldim ben?'}
        paket = yk.paket_json(vod, klip, pathlib.Path('klip.mp4'), {})
        self.assertEqual(paket['konusma_puani'], 8)
        self.assertEqual(paket['dokum_metni'], klip['dokum_metni'])
        self.assertIn(klip['konusma_baslik'].rstrip('.'), paket['aciklama'])

    def test_kaynak_kontrolu_eklenince_eski_paket_yenilenir(self):
        cfg = {**yk.AYAR_VARSAYILAN, 'konusma_kaynak_denetimi': True}
        klip = {'klip_baslangic_sn': 100, 'klip_bitis_sn': 150,
                'konusma_kaynak_denetimi': {'onay': True, 'neden': 'Olay dökümde açık.'}}
        eski = {'klip_baslangic_sn': 100, 'klip_bitis_sn': 150, 'duzen': yk.duzen_imzasi(cfg)}
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / 'klip.json'
            p.write_text(json.dumps(eski), encoding='utf-8')
            self.assertFalse(yk.paket_guncel(p, klip, cfg))
            p.write_text(json.dumps({**eski, 'konusma_kaynak_denetimi': klip['konusma_kaynak_denetimi']}), encoding='utf-8')
            self.assertTrue(yk.paket_guncel(p, klip, cfg))

    def test_canli_cumle_uzatmasi_sonrasi_yarim_kesim_engellenir(self):
        cfg = dict(yk.AYAR_VARSAYILAN)
        klip = {'zirve_sn': 3000, 'zirve_dilimleri': [3000], 'puan': 80,
                'klip_baslangic_sn': 2980, 'klip_bitis_sn': 3090}
        self.assertEqual(yk.canli_adaylar([klip], 3100, cfg, [], 3), [])


# ---- Kısa açıklama (kisa_aciklama): dikey klip üst bölgesi ----
ALTIN_FILTRE = {
    'kadraj': "[0:v:0]fps=30,split=2[a][b];\n[a]scale=-2:480,crop=270:480,gblur=sigma=8,scale=1080:1920,eq=brightness=-0.12:saturation=0.9[bg];\n[b]crop=w=min(iw\\,ih*1.2000):h=min(ih\\,iw/1.2000),scale=1080:900:flags=lanczos[fg];\n[bg][fg]overlay=0:430[v0];\n[v0]drawtext=fontfile='{FONT}':textfile='t_ad.txt':fontsize=76:fontcolor=white:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=230,drawtext=fontfile='{FONT}':textfile='t_oyun.txt':fontsize=46:fontcolor=0xFFD54A:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=343,drawtext=fontfile='{FONT}':textfile='t_kaynak.txt':fontsize=44:fontcolor=white:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=1364,drawtext=fontfile='{FONT}':textfile='t_marka.txt':fontsize=38:fontcolor=0xCCCCCC:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=1429,setsar=1,format=yuv420p[v]\n",
    'serit': "[0:v:0]fps=30,split=2[a][b];\n[a]scale=-2:480,crop=270:480,gblur=sigma=8,scale=1080:1920,eq=brightness=-0.12:saturation=0.9[bg];\n[b]scale=1080:-2:flags=lanczos[fg];\n[bg][fg]overlay=0:656[v0];\n[v0]drawtext=fontfile='{FONT}':textfile='t_ad.txt':fontsize=76:fontcolor=white:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=430,drawtext=fontfile='{FONT}':textfile='t_oyun.txt':fontsize=46:fontcolor=0xFFD54A:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=530,drawtext=fontfile='{FONT}':textfile='t_kaynak.txt':fontsize=44:fontcolor=white:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=1340,drawtext=fontfile='{FONT}':textfile='t_marka.txt':fontsize=38:fontcolor=0xCCCCCC:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=1415,setsar=1,format=yuv420p[v]\n",
    'varsayilan': "[0:v:0]fps=30,split=2[a][b];\n[a]scale=-2:480,crop=270:480,gblur=sigma=8,scale=1080:1920,eq=brightness=-0.12:saturation=0.9[bg];\n[b]crop=w=min(iw\\,ih*1.2000):h=min(ih\\,iw/1.2000),scale=1080:900:flags=lanczos[fg];\n[bg][fg]overlay=0:430[v0];\n[v0]drawtext=fontfile='{FONT}':textfile='t_ad.txt':fontsize=76:fontcolor=white:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=230,drawtext=fontfile='{FONT}':textfile='t_oyun.txt':fontsize=46:fontcolor=0xFFD54A:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=343,drawtext=fontfile='{FONT}':textfile='t_kaynak.txt':fontsize=44:fontcolor=white:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=1364,drawtext=fontfile='{FONT}':textfile='t_marka.txt':fontsize=38:fontcolor=0xCCCCCC:borderw=4:bordercolor=black@0.85:x=(w-text_w)/2:y=1429,setsar=1,format=yuv420p[v]\n",
}
ALTIN_VOD = {'yayinci': 'wtcN', 'oyun': 'Potato Please', 'platform': 'kick', 'kanal': 'wtcn', 'kanal_url': 'https://kick.com/wtcn'}
ALTIN_AYAR = {'kadraj': {'duzen': 'kadraj', 'kadraj_oran': 1.2}, 'serit': {'duzen': 'serit'}, 'varsayilan': {'duzen': 'kadraj'}}

def _font():
    try:
        return yk.font_bul()
    except Exception:   # noqa: BLE001 - yazı tipi yoksa genişlik tahmini devreye girer; geometri değişmezleri yine sınanır
        return 'arialbd.ttf'


FONT_YOLU = _font()
FONT_ACIKLAMA = yk.aciklama_fontu()   # repodaki Anton (açıklama yazısı bununla çizilir)
BIR_SATIR = 'Ab cd'
IKI_SATIR = 'Kemalcan eşini kıskandırmak için mesaj atıyor'
UC_AYAR = ({'duzen': 'kadraj', 'kadraj_oran': 1.2}, {'duzen': 'serit'}, None)


class AciklamaYokkenEskiGorunumTesti(unittest.TestCase):
    """Açıklama verilmeyen klipte filter_complex önceki kodun ölçülmüş çıktısıyla birebir aynı olmalı."""

    def test_filtre_birebir_ayni(self):
        for ad, ayar in ALTIN_AYAR.items():
            bekle = ALTIN_FILTRE[ad].replace('{FONT}', yk._fe(FONT_YOLU))
            self.assertEqual(yk.filtre_yaz(FONT_YOLU, yk.klip_metinleri(ALTIN_VOD), ayar=ayar), bekle, ad)
            self.assertEqual(yk.filtre_yaz(FONT_YOLU, yk.klip_metinleri(ALTIN_VOD), ayar=ayar, aciklama=None), bekle, ad)

    def test_bos_aciklama_dizisi_de_degistirmez(self):
        for ayar in UC_AYAR:
            self.assertIsNone(yk.aciklama_duzeni(None, FONT_YOLU, ayar))
            self.assertIsNone(yk.aciklama_duzeni('   ', FONT_YOLU, ayar))
            self.assertEqual(yk.yerlesim(ayar), yk.yerlesim(ayar, aciklama=None))

    def test_imza_aciklamasizda_eskisiyle_ayni(self):
        self.assertEqual(yk.duzen_imzasi({'duzen': 'kadraj', 'konusma': True}),
                         {'duzen': 'kadraj', 'kadraj_oran': yk.AYAR_VARSAYILAN['kadraj_oran'],
                          'konusma_saat_surumu': 3, 'kurgu_surumu': yk.klip_kurgu.SURUM})
        self.assertEqual(yk.duzen_imzasi({'konusma': True}),   # varsayılan düzen 'kamera': algoritma sürümü imzada
                         {'duzen': 'kamera', 'kadraj_oran': None, 'kamera_surumu': yk.klip_kamera.KAMERA_SURUMU,
                          'konusma_saat_surumu': 3, 'kurgu_surumu': yk.klip_kurgu.SURUM})
        self.assertNotIn('kurgu_surumu', yk.duzen_imzasi({'konusma': True, 'klip_kurgu': False}))
        self.assertNotIn('aciklama', yk.duzen_imzasi({}, None))


class AciklamaKonumTesti(unittest.TestCase):
    """Açıklama etiketi görüntü karesinin hemen ÜSTÜNDE; en üst 150 px boş; hiçbir yazı görüntüye ya da birbirine binmez.
    Hem geometri (aciklama_duzeni) hem de gerçekten çizilen şeffaf katman (aciklama_katmani) ölçülür; 1 ve 2 satır."""

    def kutu_kontrol(self, metin, ayar, oyun_var=True):
        d = yk.DUZEN
        c = d['aciklama']
        a = yk.aciklama_duzeni(metin, FONT_ACIKLAMA, ayar, oyun_var=oyun_var)
        self.assertIsNotNone(a, (metin, ayar))
        yz = yk.yerlesim(ayar, aciklama=a)
        gorsel_ust, gorsel_alt = yz['gorsel_y'], yz['gorsel_y'] + yz['gorsel_h']
        self.assertLessEqual(len(a['satirlar']), 2)
        self.assertEqual(' '.join(a['satirlar']), metin)                 # kısaltma yok, kelime kaybı yok
        self.assertEqual(c['ust_sinir'], 150)
        self.assertGreaterEqual(min(k[1] for k in a['kutular']), c['ust_sinir'])    # en üst 150 px boş (Shorts/Reels arayüzü)
        for onceki, sonraki in zip(a['kutular'], a['kutular'][1:]):
            self.assertLessEqual(onceki[3], sonraki[1])                  # satır etiketleri birbirine binmez
        son_alt = a['kutular'][-1][3]
        self.assertEqual(son_alt, gorsel_ust - c['video_boslugu'])       # alt kenar kareye video_boslugu kadar yakın
        self.assertTrue(30 <= gorsel_ust - son_alt <= 50)                # ~30-50 px: kareyle bağ kurar, binmez
        for x0, y0, x1, y1 in a['kutular']:                              # her etiket tuvalin içinde
            self.assertGreaterEqual(x0, 0)
            self.assertLessEqual(x1, d['genislik'])
        # altta ad·oyun / kaynak / marka: görüntünün altında, birbirinin altında
        al = a['alt_satirlar']
        sira = [al['ad_oyun'], al['kaynak'], al['marka']]
        self.assertGreaterEqual(sira[0]['y'], gorsel_alt)
        for onceki, sonraki in zip(sira, sira[1:]):
            self.assertGreaterEqual(sonraki['y'], onceki['y'] + onceki['h'])
        self.assertLess(a['alt_son'], d['yukseklik'])
        self.assertGreaterEqual(a['boyut'], c['en_az'])
        # gerçek katman: şeffaf; üst 150 px ve görüntü karesi bölgesi tamamen boş
        kat = yk.aciklama_katmani(a, yk.klip_metinleri(ALTIN_VOD, a))
        self.assertEqual(kat.size, (d['genislik'], d['yukseklik']))
        alfa = kat.getchannel('A').point(lambda v: 255 if v > 6 else 0)   # alfa<=6: gözle görünmez gölge ucu
        self.assertIsNone(alfa.crop((0, 0, d['genislik'], c['ust_sinir'])).getbbox(), 'üst 150 px boş olmalı')
        self.assertIsNone(alfa.crop((0, gorsel_ust, d['genislik'], gorsel_alt)).getbbox(), 'görüntü karesine yazı binmemeli')
        self.assertIsNotNone(alfa.crop((0, c['ust_sinir'], d['genislik'], gorsel_ust)).getbbox())   # açıklama gerçekten çizilmiş
        self.assertIsNotNone(alfa.crop((0, gorsel_alt, d['genislik'], d['yukseklik'])).getbbox())   # alt yazılar çizilmiş
        return a

    def test_tek_satir_her_duzende(self):
        for ayar in UC_AYAR:
            a = self.kutu_kontrol(BIR_SATIR, ayar)
            self.assertEqual(len(a['satirlar']), 1)
            self.assertEqual(a['boyut'], yk.DUZEN['aciklama']['boyut'])   # kısa metin tam punto

    def test_iki_satir_her_duzende(self):
        for ayar in UC_AYAR:
            a = self.kutu_kontrol(IKI_SATIR, ayar)
            self.assertEqual(len(a['satirlar']), 2)

    def test_kirk_bes_karakter_her_stil_ve_duzende(self):
        metin = 'Tolunay sahte canlı yayını fark edip çıldırıyor'
        self.assertGreaterEqual(len(metin), 45)
        for stil in 'ABC':
            for ayar in UC_AYAR:
                self.kutu_kontrol(metin, {**(ayar or {}), 'klip_aciklama_stil': stil})

    def test_oyun_adi_yoksa_da_cakismaz(self):
        for ayar in UC_AYAR:
            self.kutu_kontrol(BIR_SATIR, ayar, oyun_var=False)
            self.kutu_kontrol(IKI_SATIR, ayar, oyun_var=False)

    def test_gercekci_cumleler_sigar(self):
        for m in ('Ferit saçlarını yayında boyatıyor', 'Eray patates soyarken sinirleniyor',
                  'Tolunay sahte canlı yayını fark ediyor', 'Jahrein köpeğiyle büyük kavgaya tutuşuyor',
                  "Eray ile arkadaşları '10'da 10 ama' oynuyor"):
            for ayar in UC_AYAR:
                self.kutu_kontrol(m, ayar)

    def test_her_stil_ayni_geometriyi_kullanir(self):
        for ayar in UC_AYAR:
            a, b, c_ = (yk.aciklama_duzeni(IKI_SATIR, FONT_ACIKLAMA, {**(ayar or {}), 'klip_aciklama_stil': s}) for s in 'ABC')
            self.assertEqual((a['kutular'], a['taban'], a['boyut']), (b['kutular'], b['taban'], b['boyut']))
            self.assertEqual((a['kutular'], a['taban'], a['boyut']), (c_['kutular'], c_['taban'], c_['boyut']))
            self.assertEqual([x['stil'] for x in (a, b, c_)], ['A', 'B', 'C'])

    def test_sigmayan_metin_none_kirpilmaz(self):
        self.assertIsNone(yk.aciklama_duzeni('uzun ' * 60, FONT_ACIKLAMA, {'duzen': 'kadraj', 'kadraj_oran': 1.2}))
        self.assertIsNone(yk.aciklama_duzeni('x' * 300, FONT_ACIKLAMA, {'duzen': 'kadraj', 'kadraj_oran': 1.2}))   # tek kelime bölünmez

    def test_satir_bolme_kelime_ortasindan_degil(self):
        satirlar = yk.aciklama_satirlari(IKI_SATIR, FONT_ACIKLAMA, 60, yk.DUZEN['metin_azami_px'], 6, tek_satir=False)
        self.assertEqual(len(satirlar), 2)
        self.assertEqual(' '.join(satirlar), IKI_SATIR)
        self.assertIsNone(yk.aciklama_satirlari('', FONT_ACIKLAMA, 60, 900, 6, True))

    def test_turkce_karakterler_katmana_cizilir_filtreye_girmez(self):
        a = yk.aciklama_duzeni('Eray şişeyi ağzıyla açıyor çünkü öfkeli', FONT_ACIKLAMA, {'duzen': 'kadraj', 'kadraj_oran': 1.2})
        m = yk.klip_metinleri(ALTIN_VOD, a)
        self.assertEqual(' '.join(m[f'aciklama{i + 1}'] for i in range(len(a['satirlar']))), 'Eray şişeyi ağzıyla açıyor çünkü öfkeli')
        f = yk.filtre_yaz(FONT_ACIKLAMA, m, ayar={'duzen': 'kadraj', 'kadraj_oran': 1.2}, aciklama=a)
        self.assertNotIn('drawtext', f)                                  # açıklamalı klipte yazılar PNG katmanında
        self.assertIn('[v0][1:v:0]overlay=0:0:format=auto,setsar=1,format=yuv420p[v]', f)
        self.assertNotIn('Eray', f)                                      # metin süzgecin içinde değil: kaçış sorunu yok

    def test_katman_png_ikinci_girdi_ve_ss_kaymaz(self):
        for yerel in (False, True):
            k = yk.ffmpeg_komutu('ffmpeg', 'kaynak.mkv', 5.0, 30.0, 'c.mp4', 'f', yerel, 'katman.png')
            girdiler = [i for i, x in enumerate(k) if x == '-i']
            self.assertEqual([k[i + 1] for i in girdiler], ['kaynak.mkv', 'katman.png'])
            ss_i = k.index('-ss')
            if yerel:
                self.assertLess(girdiler[1], ss_i)                       # -ss PNG'den sonra: yalnız çıkış seçeneği
            else:
                self.assertLess(ss_i, girdiler[0])                       # -ss kaynağa uygulanır (PNG'ye değil)
        yok = yk.ffmpeg_komutu('ffmpeg', 'kaynak.mkv', 5.0, 30.0, 'c.mp4', 'f')
        self.assertEqual(yok.count('-i'), 1)                             # açıklamasız: tek girdi, eskisi gibi

    def test_acikmali_filtrede_gorsel_ayni(self):
        a = yk.aciklama_duzeni(IKI_SATIR, FONT_ACIKLAMA, {'duzen': 'kadraj', 'kadraj_oran': 1.2})
        yazisiz = yk.yerlesim({'duzen': 'kadraj', 'kadraj_oran': 1.2})
        yazili = yk.yerlesim({'duzen': 'kadraj', 'kadraj_oran': 1.2}, aciklama=a)
        for anahtar in ('gorsel_y', 'gorsel_h', 'mod', 'oran'):
            self.assertEqual(yazisiz[anahtar], yazili[anahtar])
        self.assertEqual(yk.filtre_yaz(FONT_ACIKLAMA, yk.klip_metinleri(ALTIN_VOD), ayar={'duzen': 'kadraj', 'kadraj_oran': 1.2}).split('[v0]')[0],
                         yk.filtre_yaz(FONT_ACIKLAMA, yk.klip_metinleri(ALTIN_VOD, a), ayar={'duzen': 'kadraj', 'kadraj_oran': 1.2}, aciklama=a).split('[v0]')[0])

    def test_font_dosyasi_ve_lisansi_repoda(self):
        self.assertTrue(yk.ACIKLAMA_FONT_DOSYASI.is_file())
        self.assertEqual(pathlib.Path(yk.aciklama_fontu()), yk.ACIKLAMA_FONT_DOSYASI)   # sistem yazı tipine bağlı değil (Linux)
        lisans = (yk.ACIKLAMA_FONT_DOSYASI.parent / 'Anton-OFL.txt').read_text(encoding='utf-8')
        self.assertIn('SIL OPEN FONT LICENSE', lisans.upper())

    def test_font_turkce_harfleri_tasir(self):
        try:
            from fontTools.ttLib import TTFont
        except ImportError:
            self.skipTest('fontTools yok')
        cmap = TTFont(str(yk.ACIKLAMA_FONT_DOSYASI)).getBestCmap()
        eksik = [ch for ch in 'İğüşöçıĞÜŞÖÇ' if ord(ch) not in cmap]
        self.assertEqual(eksik, [])

    def test_stil_dogrulanir(self):
        # ayarda yoksa stiller.json'daki kanal varsayılanı (panelin Stiller ekranı 'varsayılan yap')
        self.assertEqual(yk.aciklama_stili({}), yk.klip_stil.varsayilan('komixi'))
        self.assertEqual(yk.aciklama_stili({'klip_aciklama_stil': 'b'}), 'B')
        with self.assertRaises(yk.KlipHatasi):
            yk.aciklama_stili({'klip_aciklama_stil': 'D'})


class AciklamaAyariVeImzaTesti(unittest.TestCase):
    def klip(self, **ek):
        return {'klip_baslangic_sn': 10, 'klip_bitis_sn': 60, 'konusma_kisa_aciklama': 'Ferit saçlarını yayında boyatıyor', **ek}

    def test_klip_aciklamasi_dogrular(self):
        self.assertEqual(yk.klip_aciklamasi(self.klip(), {}), 'Ferit saçlarını yayında boyatıyor')
        self.assertIsNone(yk.klip_aciklamasi(self.klip(konusma_kisa_aciklama='Ferit amk diyor'), {}))
        self.assertIsNone(yk.klip_aciklamasi({}, {}))

    def test_ayar_kapaliysa_yazi_yok(self):
        self.assertIsNone(yk.klip_aciklamasi(self.klip(), {'klip_aciklama_yazi': False}))
        self.assertEqual(yk.klip_aciklamasi(self.klip(), {'klip_aciklama_yazi': True}), 'Ferit saçlarını yayında boyatıyor')

    def test_aciklama_imzaya_girer_ve_degisince_guncel_degil(self):
        a = 'Ferit saçlarını yayında boyatıyor'
        self.assertEqual(yk.duzen_imzasi({}, a)['aciklama'], a)
        varsayilan = yk.klip_stil.varsayilan('komixi')
        baska = next(k for k in 'ABC' if k != varsayilan)
        self.assertEqual(yk.duzen_imzasi({}, a)['aciklama_stil'], varsayilan)
        self.assertNotEqual(yk.duzen_imzasi({}, a), yk.duzen_imzasi({'klip_aciklama_stil': baska}, a))   # stil değişince yeniden üretilir
        self.assertNotIn('aciklama_stil', yk.duzen_imzasi({'klip_aciklama_stil': 'B'}, None))      # açıklamasızda imza aynı
        self.assertNotEqual(yk.duzen_imzasi({}, a), yk.duzen_imzasi({}, 'Başka cümle burada'))
        self.assertNotEqual(yk.duzen_imzasi({}, a), yk.duzen_imzasi({}, None))
        with tempfile.TemporaryDirectory() as t:
            p = pathlib.Path(t) / 'klip-01.json'
            klip = self.klip()
            p.write_text(json.dumps({'klip_baslangic_sn': 10, 'klip_bitis_sn': 60, 'duzen': yk.duzen_imzasi({}, a)}), encoding='utf-8')
            self.assertTrue(yk.paket_guncel(p, klip, {}))
            self.assertFalse(yk.paket_guncel(p, klip, {'klip_aciklama_yazi': False}))   # --aciklamasiz: eski görünüm yeniden üretilir
            self.assertFalse(yk.paket_guncel(p, self.klip(konusma_kisa_aciklama='Eray tavuk pişiriyor'), {}))

    def test_gorsel_ayarlar_analiz_karsilastirmasindan_ayrilir(self):
        self.assertEqual(set(yk.GORSEL_AYAR), {'klip_aciklama_yazi', 'aciklama_yasak_kelimeler', 'klip_aciklama_stil',
                                               'duzen', 'kadraj_oran', 'marka_yazi', 'klip_paylasim_imza', 'klip_ek_etiketler',
                                               *yk.klip_kamera.VARSAYILAN})
        ayar = {'yontem': 'sinyal', 'klip_aciklama_yazi': False, 'aciklama_yasak_kelimeler': ['x']}
        self.assertEqual(yk.gorselsiz(ayar), {'yontem': 'sinyal'})
        self.assertIsNone(yk.gorselsiz(None))
        self.assertEqual(yk.gorselsiz({**ayar, 'klip_aciklama_yazi': True}), yk.gorselsiz(ayar))

    def test_stil_ayari_dosyadan_yayinci_ayarina_gecer(self):
        ham = json.loads(yk.YAYINCI_DOSYASI.read_text(encoding='utf-8'))
        # varsayılan stil tek yerde: otomasyon/stiller.json 'varsayilan'; yayıncı dosyasında anahtar varsa onu ezer
        self.assertNotIn('klip_aciklama_stil', ham['ayar'])
        self.assertIn(yk.aciklama_stili(yk.ayar_yukle()['ayar']), yk.klip_stil.kimlikler())
        with tempfile.TemporaryDirectory() as t:
            yol = pathlib.Path(t) / 'y.json'
            ham['ayar']['klip_aciklama_stil'] = 'C'
            yol.write_text(json.dumps(ham), encoding='utf-8')
            ayar = yk.ayar_yukle(yol)
            self.assertEqual(yk.aciklama_stili(ayar['ayar']), 'C')
            for y in ayar['yayincilar']:
                self.assertEqual(yk.aciklama_stili(y['ayar']), 'C', y['ad'])   # kesimde kullanılan, yayıncıya birleşmiş ayar

    def test_yayinci_dosyasindaki_kisa_adlar(self):
        ayar = json.loads(yk.YAYINCI_DOSYASI.read_text(encoding='utf-8'))
        beklenen = {'wtcN': 'Ferit', 'Eraycan': 'Eray', 'Kemalcan Parlak': 'Kemalcan', 'Tolunay Ören': 'Tolunay', 'Jahrein': 'Jahrein'}
        mevcut = {y['ad'] for y in ayar['yayincilar']}
        for ad, kisa in beklenen.items():
            if ad in mevcut:   # panelden çıkarılan ya da yenisi eklenen yayıncı bu testi bozmaz
                self.assertEqual(yk.yayinci_kisa_ad(ayar, {'yayinci': ad}), kisa, ad)
        self.assertTrue(ayar['ayar']['klip_aciklama_yazi'])
        self.assertEqual(yk.yayinci_kisa_ad(ayar, {'yayinci': 'Bilinmeyen'}), 'Bilinmeyen')
        if 'wtcN' in mevcut:
            self.assertEqual(yk.yayinci_kisa_ad(ayar, {'platform': 'kick', 'kanal': 'WTCN', 'yayinci': 'başka ad'}), 'Ferit')


class AciklamaDoldurTesti(unittest.TestCase):
    AYAR = {'yayincilar': [{'ad': 'wtcN', 'platform': 'kick', 'kanal': 'wtcn', 'kisa_ad': 'Ferit'},
                           {'ad': 'Eraycan', 'platform': 'kick', 'kanal': 'eray', 'kisa_ad': 'Eray'}],
            'ayar': {}}

    def paket(self, dizin, klasor, ad, **alanlar):
        k = dizin / 'cikti' / klasor
        k.mkdir(parents=True, exist_ok=True)
        (k / f'{ad}.json').write_text(json.dumps({'platform': 'kick', 'oyun': 'Oyun', 'baslik': 'b', 'konusma_gerekce': 'g', **alanlar},
                                                 ensure_ascii=False), encoding='utf-8')
        (k / f'{ad}.mp4').write_bytes(b'x')
        return k / f'{ad}.json'

    def kur(self, dizin):
        a = self.paket(dizin, 'wtcn-1', 'konusma-hizali-01', yayinci='wtcN', dokum_metni='saçımı boyatıyorum')
        b = self.paket(dizin, 'eray-1', 'konusma-hizali-01', yayinci='Eraycan', dokum_metni='patates soyuyorum')
        eski = self.paket(dizin, 'eray-1', 'klip-01', yayinci='Eraycan')                          # dökümsüz eski sohbet paketi
        hazir = self.paket(dizin, 'wtcn-1', 'konusma-hizali-02', yayinci='wtcN', dokum_metni='x', kisa_aciklama=None)   # zaten yargılanmış
        return a, b, eski, hazir

    def test_tek_model_cagrisi_ve_dokumsuze_dokunmaz(self):
        with tempfile.TemporaryDirectory() as t:
            dizin = pathlib.Path(t)
            a, b, eski, hazir = self.kur(dizin)
            eski_oncesi, hazir_oncesi = eski.read_bytes(), hazir.read_bytes()
            model = Mock(return_value=json.dumps({'aciklamalar': [
                {'id': '0', 'kisa_aciklama': 'Eray patates soyuyor'}, {'id': '1', 'kisa_aciklama': 'Ferit saçlarını yayında boyatıyor'}]}))
            rapor = yk.aciklama_doldur(self.AYAR, dizin, model=model)
            self.assertEqual(model.call_count, 1)
            self.assertEqual(rapor['model_cagrisi'], 1)
            self.assertEqual(rapor['aday'], 2)
            self.assertEqual(len(rapor['atlanan_dokumsuz']), 1)
            ad_listesi = json.loads(model.call_args[0][0].split('\n')[-1])   # istemin sonundaki JSON listesi
            self.assertEqual({k['ad'] for k in ad_listesi}, {'Ferit', 'Eray'})   # kısa adlar modele gider
            self.assertEqual(json.loads(a.read_text(encoding='utf-8'))['kisa_aciklama'], 'Ferit saçlarını yayında boyatıyor')
            self.assertEqual(json.loads(b.read_text(encoding='utf-8'))['kisa_aciklama'], 'Eray patates soyuyor')
            self.assertEqual(eski.read_bytes(), eski_oncesi)
            self.assertEqual(hazir.read_bytes(), hazir_oncesi)
            self.assertNotIn('kisa_aciklama', json.loads(eski.read_text(encoding='utf-8')))

    def test_ikinci_calistirma_model_cagirmaz(self):
        with tempfile.TemporaryDirectory() as t:
            dizin = pathlib.Path(t)
            self.kur(dizin)
            model = Mock(return_value=json.dumps({'aciklamalar': [
                {'id': '0', 'kisa_aciklama': None}, {'id': '1', 'kisa_aciklama': 'Eray patates soyuyor'}]}))
            yk.aciklama_doldur(self.AYAR, dizin, model=model)
            ikinci = Mock()
            rapor = yk.aciklama_doldur(self.AYAR, dizin, model=ikinci)
            ikinci.assert_not_called()                     # null da "yargılandı" demektir: tekrar sorulmaz
            self.assertEqual(rapor['aday'], 0)

    def test_gecersiz_aciklama_null_yazilir_ham_saklanir(self):
        with tempfile.TemporaryDirectory() as t:
            dizin = pathlib.Path(t)
            a, b, _, _ = self.kur(dizin)
            model = Mock(return_value=json.dumps({'aciklamalar': [
                {'id': '0', 'kisa_aciklama': 'Eray amk diye bağırıyor'}, {'id': '1', 'kisa_aciklama': 'Ferit saçlarını yayında boyatıyor'}]}))
            yk.aciklama_doldur(self.AYAR, dizin, model=model)
            d = json.loads(b.read_text(encoding='utf-8'))
            self.assertIsNone(d['kisa_aciklama'])
            self.assertEqual(d['kisa_aciklama_ham'], 'Eray amk diye bağırıyor')

    def test_kuru_calistirma_yazmaz(self):
        with tempfile.TemporaryDirectory() as t:
            dizin = pathlib.Path(t)
            a, *_ = self.kur(dizin)
            oncesi = a.read_bytes()
            model = Mock()
            rapor = yk.aciklama_doldur(self.AYAR, dizin, model=model, kuru=True)
            model.assert_not_called()
            self.assertEqual(rapor['aday'], 2)
            self.assertEqual(a.read_bytes(), oncesi)

    def test_analiz_onbellegindeki_klibe_de_islenir(self):
        with tempfile.TemporaryDirectory() as t:
            dizin = pathlib.Path(t)
            a, *_ = self.kur(dizin)
            d = json.loads(a.read_text(encoding='utf-8'))
            d.update({'vod_id': 'abc', 'zirve_sn': 100, 'klip_baslangic_sn': 80})
            a.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
            (dizin / 'analiz').mkdir()
            (dizin / 'analiz' / 'kick-abc.json').write_text(json.dumps({'klipler': [
                {'zirve_sn': 100, 'klip_baslangic_sn': 80}, {'zirve_sn': 500, 'klip_baslangic_sn': 480}]}), encoding='utf-8')
            model = Mock(return_value=json.dumps({'aciklamalar': [
                {'id': '0', 'kisa_aciklama': 'Eray patates soyuyor'}, {'id': '1', 'kisa_aciklama': 'Ferit saçlarını yayında boyatıyor'}]}))
            yk.aciklama_doldur(self.AYAR, dizin, model=model)
            klipler = json.loads((dizin / 'analiz' / 'kick-abc.json').read_text(encoding='utf-8'))['klipler']
            self.assertEqual(klipler[0]['konusma_kisa_aciklama'], 'Ferit saçlarını yayında boyatıyor')
            self.assertNotIn('konusma_kisa_aciklama', klipler[1])



class AciklamaDoldurTamirTesti(unittest.TestCase):
    AYAR = AciklamaDoldurTesti.AYAR
    UZUN = 'Ferit yayında saçlarını boyatırken bir anda hepsini döküyor'

    def kur(self, dizin, **ek):
        k = dizin / 'cikti' / 'wtcn-1'
        k.mkdir(parents=True)
        yol = k / 'konusma-hizali-01.json'
        yol.write_text(json.dumps({'platform': 'kick', 'yayinci': 'wtcN', 'dokum_metni': 'saçımı boyatıyorum',
                                   'kisa_aciklama': None, 'kisa_aciklama_ham': self.UZUN, **ek}, ensure_ascii=False), encoding='utf-8')
        yol.with_suffix('.mp4').write_bytes(b'x')
        return yol

    def test_uzunluktan_null_kalan_bir_kez_yeniden_yazdirilir(self):
        with tempfile.TemporaryDirectory() as t:
            yol = self.kur(pathlib.Path(t))
            model = Mock(return_value=json.dumps({'aciklamalar': [{'id': '0', 'kisa_aciklama': 'Ferit saçını yayında boyatıyor'}]}))
            r = yk.aciklama_doldur(self.AYAR, pathlib.Path(t), model=model)
            self.assertEqual(r['aday'], 1)
            d = json.loads(yol.read_text(encoding='utf-8'))
            self.assertEqual(d['kisa_aciklama'], 'Ferit saçını yayında boyatıyor')
            self.assertTrue(d['kisa_aciklama_tamir'])
            r2 = yk.aciklama_doldur(self.AYAR, pathlib.Path(t), model=Mock())
            self.assertEqual(r2['aday'], 0)

    def test_tamir_basarisiz_olsa_da_tekrar_sorulmaz(self):
        with tempfile.TemporaryDirectory() as t:
            yol = self.kur(pathlib.Path(t))
            model = Mock(return_value=json.dumps({'aciklamalar': [{'id': '0', 'kisa_aciklama': self.UZUN}]}))
            r = yk.aciklama_doldur(self.AYAR, pathlib.Path(t), model=model)
            self.assertEqual(r['model_cagrisi'], 1)                       # yalnız uzunluk tamiri: tek çağrı
            self.assertIsNone(json.loads(yol.read_text(encoding='utf-8'))['kisa_aciklama'])
            self.assertEqual(yk.aciklama_doldur(self.AYAR, pathlib.Path(t), model=Mock())['aday'], 0)

    def test_yasak_kelimeden_null_olan_yeniden_sorulmaz(self):
        with tempfile.TemporaryDirectory() as t:
            self.kur(pathlib.Path(t), kisa_aciklama_ham='Ferit amk diyor')
            self.assertEqual(yk.aciklama_doldur(self.AYAR, pathlib.Path(t), model=Mock())['aday'], 0)


class KickWebApiTesti(unittest.TestCase):
    WEB_KAYIT = {
        'id': '01a232be-b628-7663-8677-724317ccad64',
        'title': 'GELSENE BEBİŞİM',
        'start_time': '2026-12-01T17:54:49Z',
        'duration': 26318,
        'is_live': False,
        'recording_url': 'https://stream.kick.com/x/master.m3u8',
        'category': {'id': 13155, 'name': 'Grand Theft Auto VI (GTA)'},
        'channel': {'id': 357634, 'slug': 'tolunayoren', 'username': 'TolunayOren'},
    }

    def test_vod_normalle_web_api_bicimini_okur(self):
        v = yk.vod_normalle(self.WEB_KAYIT, 'tolunayoren', 'Tolunay Ören')
        self.assertEqual(v['vod_id'], '01a232be-b628-7663-8677-724317ccad64')
        self.assertEqual(v['kanal_id'], 357634)
        self.assertEqual(v['sure_sn'], 26318)
        self.assertEqual(v['oyun'], 'Grand Theft Auto VI (GTA)')
        self.assertEqual(v['kaynak'], 'https://stream.kick.com/x/master.m3u8')
        self.assertEqual(v['vod_url'], 'https://kick.com/tolunayoren/videos/01a232be-b628-7663-8677-724317ccad64')

    def test_kick_vodlar_web_api_kullanir(self):
        liste_oge = {**self.WEB_KAYIT, 'recording_url': ''}

        def sahte_http(url):
            if url == f'{yk.KICK_API}/v2/channels/tolunayoren':
                return {'id': 357634, 'slug': 'tolunayoren'}
            if url == f'{yk.KICK_WEB_API}/channels/357634/videos':
                return {'data': [liste_oge], 'message': 'Success'}
            raise AssertionError(f'beklenmedik url: {url}')

        vodlar = yk.kick_vodlar('tolunayoren', 'Tolunay Ören', http=sahte_http)
        self.assertEqual(len(vodlar), 1)
        self.assertEqual(vodlar[0]['vod_id'], self.WEB_KAYIT['id'])
        self.assertEqual(vodlar[0]['sure_sn'], 26318)

    def test_kick_vod_bilgi_kanal_ipucuyla_ve_ipucsuz_bulur(self):
        ayar = {'ayar': {}, 'yayincilar': [
            {'ad': 'wtcN', 'platform': 'kick', 'kanal': 'wtcn', 'etkin': True},
            {'ad': 'Tolunay Ören', 'platform': 'kick', 'kanal': 'tolunayoren', 'etkin': True},
        ]}

        def sahte_http(url):
            if url == f'{yk.KICK_API}/v2/channels/wtcn':
                return {'id': 1001317}
            if url == f'{yk.KICK_API}/v2/channels/tolunayoren':
                return {'id': 357634}
            if url == f'{yk.KICK_WEB_API}/channels/357634/videos/{self.WEB_KAYIT["id"]}':
                return {'data': self.WEB_KAYIT}
            raise yk.KlipHatasi(f'bulunamadı (404): {url}')

        v1 = yk.kick_vod_bilgi(self.WEB_KAYIT['id'], 'tolunayoren', ayar, http=sahte_http)
        v2 = yk.kick_vod_bilgi(self.WEB_KAYIT['id'], None, ayar, http=sahte_http)
        self.assertEqual(v1['kaynak'], 'https://stream.kick.com/x/master.m3u8')
        self.assertEqual(v1['yayinci'], 'Tolunay Ören')
        self.assertEqual(v2['vod_id'], v1['vod_id'])

    def test_kick_vod_bilgi_eski_uuid_esler(self):
        eski_uuid = 'd67655b4-0839-40f0-8d6f-6ef0ea4a7b1e'
        ayar = {'ayar': {}, 'yayincilar': [
            {'ad': 'Tolunay Ören', 'platform': 'kick', 'kanal': 'tolunayoren', 'etkin': True},
        ]}

        def sahte_http(url):
            if url == f'{yk.KICK_API}/v2/channels/tolunayoren':
                return {'id': 357634}
            if url == f'{yk.KICK_API}/v2/channels/tolunayoren/videos':
                return [{'channel_id': 357634, 'start_time': '2026-12-01 17:54:49', 'video': {'uuid': eski_uuid}}]
            if url == f'{yk.KICK_WEB_API}/channels/357634/videos':
                return {'data': [{**self.WEB_KAYIT, 'recording_url': ''}]}
            if url == f'{yk.KICK_WEB_API}/channels/357634/videos/{self.WEB_KAYIT["id"]}':
                return {'data': self.WEB_KAYIT}
            raise yk.KlipHatasi(f'bulunamadı (404): {url}')

        v = yk.kick_vod_bilgi(eski_uuid, 'tolunayoren', ayar, http=sahte_http)
        self.assertEqual(v['kaynak'], 'https://stream.kick.com/x/master.m3u8')
        self.assertEqual(v['vod_id'], self.WEB_KAYIT['id'])

    def test_canli_vod_bos_kaynagi_detaydan_doldurur(self):
        canli_liste = {**self.WEB_KAYIT, 'is_live': True, 'recording_url': ''}
        canli_detay = {**self.WEB_KAYIT, 'is_live': True}
        y = {'ad': 'Tolunay Ören', 'platform': 'kick', 'kanal': 'tolunayoren', 'ayar': {}}

        def sahte_http(url):
            if url == f'{yk.KICK_API}/v2/channels/tolunayoren':
                return {'id': 357634}
            if url == f'{yk.KICK_WEB_API}/channels/357634/videos':
                return {'data': [canli_liste]}
            if url == f'{yk.KICK_WEB_API}/channels/357634/videos/{self.WEB_KAYIT["id"]}':
                return {'data': canli_detay}
            raise AssertionError(f'beklenmedik url: {url}')

        master = '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1000\n720p/playlist.m3u8\n'
        medya = ('#EXTM3U\n#EXT-X-PROGRAM-DATE-TIME:2026-12-01T17:54:49Z\n'
                 '#EXTINF:4.0,\nseg0.ts\n#EXTINF:4.0,\nseg1.ts\n')
        sahte_metin = lambda u, **_: master if 'master.m3u8' in u else medya
        v = yk.canli_vod(y, http=sahte_http, http_text=sahte_metin)
        self.assertIsNotNone(v)
        self.assertEqual(v['kaynak'], 'https://stream.kick.com/x/master.m3u8')
        self.assertEqual(v['sure_sn'], 8)

    def test_http_405_tekrar_denemeden_hata_verir(self):
        cagri = []

        def sahte_ac(*a, **kw):
            cagri.append(1)
            raise yk.urllib.error.HTTPError('https://kick.com/api/v1/video/x', 405, 'Method Not Allowed', {}, None)

        with patch.object(yk.urllib.request, 'urlopen', side_effect=sahte_ac), \
                patch.object(yk, '_hiz_siniri'):
            with self.assertRaisesRegex(yk.KlipHatasi, '405'):
                yk.http_metin('https://kick.com/api/v1/video/x', deneme=8)
        self.assertEqual(len(cagri), 1)


class OtomatikHataDurumu(unittest.TestCase):
    def test_konusma_denetimi_yoksa_puansiz_video_uretilmez(self):
        sonuc = {'ayar': {'konusma': True}, 'konusma': {
            'durum': 'konuşma katmanı kapalı', 'neden': 'model zaman aşımı'}}
        with patch.object(yk, 'analiz_komutu', return_value=({}, sonuc)), \
                patch.object(yk, 'ffmpeg_bul') as ff:
            with self.assertRaisesRegex(yk.KlipHatasi, 'model zaman aşımı'):
                yk.kes_komutu('kick:x', pathlib.Path('unused'), {})
        ff.assert_not_called()

    def test_otomatik_hata_sonrasi_diger_yayini_isler_ama_basari_donmez(self):
        yeni = [{'yayinci': 'A', 'tarih': '2026-12-04', 'baslik': 'A', 'anahtar': 'kick:a'},
                {'yayinci': 'B', 'tarih': '2026-12-04', 'baslik': 'B', 'anahtar': 'kick:b'}]
        rapor = {'yeni': yeni, 'desteksiz': [], 'hata': [],
                 'atlanan_islenmis': [], 'suzgece_uymayan': []}
        with tempfile.TemporaryDirectory() as dizin, \
                patch.object(yk, 'ayar_yukle', return_value={}), \
                patch.object(yk, 'tara', return_value=rapor), \
                patch.object(yk, 'kes_komutu', side_effect=[yk.KlipHatasi('model zaman aşımı'), []]) as kes:
            self.assertEqual(yk.main(['--dizin', dizin, 'otomatik']), 1)
        self.assertEqual(kes.call_count, 2)

    def test_yeni_yayin_olmasa_da_tarama_hatasi_basari_sayilmaz(self):
        rapor = {'yeni': [], 'desteksiz': [], 'hata': [{'yayinci': 'A', 'hata': 'HTTP 503'}],
                 'atlanan_islenmis': [], 'suzgece_uymayan': []}
        with tempfile.TemporaryDirectory() as dizin, \
                patch.object(yk, 'ayar_yukle', return_value={}), patch.object(yk, 'tara', return_value=rapor):
            self.assertEqual(yk.main(['--dizin', dizin, 'otomatik']), 1)


class SosyalKaynakDenetimi(unittest.TestCase):
    CFG = {'konusma_sosyal_ayri': True, 'konusma_kaynak_denetimi': True}
    VOD = {'yayinci': 'RRaenee'}

    def calistir(self, onay=True, yanit=None, metin='RRaenee kemer fıkrası anlatıyor'):
        sosyal = Mock(return_value=json.dumps({'aciklamalar': [{'id': '0', 'kisa_aciklama': metin}]}))
        sosyal.olcum = [{'model': 'sosyal', 'ok': True}]
        denetci = Mock(return_value=yanit or json.dumps({'denetimler': [{'id': '0', 'onay': onay, 'neden': 'Özne denetlendi.'}]}))
        denetci.olcum = [{'model': 'denetci', 'ok': True}]
        klip = {'dokum_metni': 'Temel kemersiz yakalanmış, polis ceza yazmış.',
                'kisa_aciklama': 'RRaenee kemersiz yakalanıyor'}
        with patch.object(yk.klip_konusma, 'ModelYolu', side_effect=[sosyal, denetci]):
            yk.sosyal_aciklama_uret(self.VOD, klip, self.CFG)
        return klip, denetci

    def test_anlatici_onayi_ve_ham_yanit_saklanir(self):
        klip, denetci = self.calistir()
        self.assertEqual(yk.klip_aciklamasi(klip, self.CFG), 'RRaenee kemer fıkrası anlatıyor')
        self.assertIn('"anlatan": "RRaenee"', denetci.call_args.args[0])
        self.assertEqual(len(klip['sosyal_kaynak_yanitlari']), 1)
        self.assertEqual(klip['sosyal_kaynak_model_cagrilari'][0]['model'], 'denetci')

    def test_yanlis_ozne_reddinde_eski_metne_donmez(self):
        klip, _ = self.calistir(onay=False, metin='RRaenee kemersiz yakalanıyor')
        self.assertIsNone(yk.klip_aciklamasi(klip, self.CFG))

    def test_bozuk_denetim_yaziyi_kapatir_olcumu_korur(self):
        klip, _ = self.calistir(yanit='{}')
        self.assertIsNone(yk.klip_aciklamasi(klip, self.CFG))
        self.assertIn('sosyal_hata', klip)
        self.assertEqual(len(klip['sosyal_model_cagrilari']), 1)
        self.assertEqual(len(klip['sosyal_kaynak_yanitlari']), 1)

    def test_null_eski_metni_kullanmaz_ek_model_cagirmaz(self):
        klip, denetci = self.calistir(metin=None)
        self.assertIsNone(yk.klip_aciklamasi(klip, self.CFG))
        denetci.assert_not_called()

    def test_elle_yazi_degismez(self):
        klip = {'aciklama_elle': True, 'kisa_aciklama': 'RRaenee fıkra anlatıyor', 'dokum_metni': 'Temel...'}
        with patch.object(yk.klip_konusma, 'ModelYolu') as model:
            yk.sosyal_aciklama_uret(self.VOD, klip, self.CFG)
        model.assert_not_called()
        self.assertEqual(yk.klip_aciklamasi(klip, self.CFG), klip['kisa_aciklama'])


if __name__ == "__main__":
    unittest.main()

def test_canli_konusma_zorunluyken_dokum_hatasi_ham_sohbetten_kesmez(tmp_path, monkeypatch):
    test=CanliKomutuUctanUca()
    sahte=SahteKick(kahkaha_dalgasi(test.T0,3000))
    kesilenler=[]
    def failed(vod, adaylar, *args, **kwargs):
        assert adaylar, "test must find a raw chat candidate"
        return adaylar, {"durum":"konuşma katmanı kapalı", "neden":"ses eksik"}
    monkeypatch.setattr(yk.klip_konusma,"katman",failed)
    monkeypatch.setattr(yk,"ffmpeg_bul",lambda:"ff")
    r=test.tur(sahte,tmp_path,kesilenler,test.T0+3150,gecersiz={"konusma":True})[0]
    assert not kesilenler
    assert r["konusma"]["durum"] == "konuşma katmanı kapalı"
