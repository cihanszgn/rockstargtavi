"""27.12.2026: bir HLS dilimi inmeyince ffmpeg onu çıkış kodu 0 ile atlıyor, sonraki ses öne kayıyordu.
Canlıda 7 saatlik yayın bu yüzden kapandı (317.24/330.00); kısa dilimde ise kayma hiç fark edilmiyordu.
Gerçek ffmpeg + 127.0.0.1 sunucusu; internet ve model yok."""
import contextlib
import http.server
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest
import wave
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import klip_konusma as k  # noqa: E402
import yayin_klip as yk  # noqa: E402

try:
    FF = yk.ffmpeg_bul()
except Exception:  # noqa: BLE001
    FF = None


def pcm(yol):
    import numpy as np
    with wave.open(str(yol)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(float)


def benzer(x, y, a, b):
    """İki sesin AYNI saniyelerdeki benzerliği (1 = aynı ses, aynı saat); ±50 ms çözücü payı bırakılır."""
    import numpy as np
    x, y = (np.convolve(v, np.ones(16)/16, 'same') for v in (x, y))
    x = x[int(a*16000):int(b*16000)]
    en = 0.
    for kay in range(-800, 801, 2):
        z = y[int(a*16000)+kay:int(b*16000)+kay]
        en = max(en, float(np.dot(x, z) / (np.linalg.norm(x)*np.linalg.norm(z) + 1)))
    return en


@unittest.skipUnless(FF, 'ffmpeg yok')
class GercekHls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gecici = tempfile.TemporaryDirectory(prefix='ses-dilimi-')
        cls.kok = pathlib.Path(cls.gecici.name)
        subprocess.run([FF, '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=160x90:r=10',
                        '-f', 'lavfi', '-i', 'anoisesrc=seed=7:r=48000:a=0.4', '-t', '144', '-c:v', 'libx264', '-preset',
                        'ultrafast', '-g', '10', '-c:a', 'aac', '-ac', '1', '-hls_time', '12', '-hls_list_size', '0',
                        '-hls_segment_filename', str(cls.kok/'%03d.ts'), str(cls.kok/'liste.m3u8')], check=True, timeout=120)
        cls.boz, cls.sayac = {}, {}
        dis = cls

        class Sunucu(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                ad = self.path.strip('/')
                dis.sayac[ad] = dis.sayac.get(ad, 0) + 1
                tur, kez = dis.boz.get(ad, (None, 0))
                veri = (dis.kok/ad).read_bytes()
                bozuk = tur and dis.sayac[ad] <= kez
                if bozuk and tur == '404':
                    return self.send_error(404)
                self.send_response(200)
                self.send_header('Content-Length', str(len(veri)))
                self.end_headers()
                self.wfile.write(veri[:len(veri)//2] if bozuk else veri)

        cls.sunucu = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Sunucu)
        threading.Thread(target=cls.sunucu.serve_forever, daemon=True).start()
        cls.url = f'http://127.0.0.1:{cls.sunucu.server_port}/liste.m3u8'
        cls.bolumler = k.hls_bolumleri(cls.url, (cls.kok/'liste.m3u8').read_text(encoding='utf-8'))
        cls.tam = cls.kok/'tam.wav'
        subprocess.run([FF, '-hide_banner', '-loglevel', 'error', '-y', '-i', str(cls.kok/'liste.m3u8'), '-vn', '-ac', '1',
                        '-ar', '16000', '-c:a', 'pcm_s16le', str(cls.tam)], check=True, timeout=60)

    @classmethod
    def tearDownClass(cls):
        cls.sunucu.shutdown()
        cls.sunucu.server_close()
        cls.gecici.cleanup()

    def setUp(self):
        self.boz.clear()
        self.sayac.clear()
        bekleme = patch.object(k, 'DILIM_BEKLE', (0, 0, 0), create=True)
        bekleme.start()
        self.addCleanup(bekleme.stop)

    def al(self, bas, bit):
        hedef = self.kok/f'{self.id().rsplit(".", 1)[1]}.wav'
        return hedef, k.ses_al(FF, {'url': self.url, 'bolumler': self.bolumler}, bas, bit, hedef)

    def test_inmeyen_dilim_sonraki_sesi_kaydirmaz(self):
        self.boz['003.ts'] = ('404', 99)
        hedef, r = self.al(0, 116)
        ses, tam = pcm(pathlib.Path(r.get('yol') or hedef)), pcm(self.tam)
        self.assertGreater(benzer(ses, tam, 1, 35), .9)
        self.assertGreater(benzer(ses, tam, 50, 115), .9, 'boşluktan sonraki ses kendi saatinde değil')
        self.assertEqual(float(abs(ses[int(36.2*16000):int(47.8*16000)]).max()), 0)
        self.assertEqual([[round(x) for x in d[:2]] for d in r['delikler']], [[36, 48]])
        self.assertIn('404', r['delikler'][0][2])
        self.assertFalse(hedef.exists(), 'eksik ses önbellekte tam ses sayılamaz')

    def test_sessiz_kayma_kalmaz(self):
        # Asıl tehlike: istenen aralığın ardındaki kuyruk eksik 12 sn'yi doldurur (Kick dilimi 10,9–14 sn), uzunluk denetimi hiçbir şey görmezdi.
        self.boz['003.ts'] = ('404', 99)
        hedef, r = self.al(0, 108.3)
        self.assertGreater(benzer(pcm(pathlib.Path(r.get('yol') or hedef)), pcm(self.tam), 50, 107), .9)

    def test_gecici_ag_hatasinda_dilim_yeniden_istenir(self):
        self.boz['003.ts'] = ('yarim', 1)
        hedef, r = self.al(0, 116)
        self.assertGreater(benzer(pcm(hedef), pcm(self.tam), 1, 115), .99)
        self.assertFalse(r.get('delikler'))

    def test_art_arda_kayiptan_sonra_gelen_dilimler_korunur(self):
        self.boz.update({f'{n:03d}.ts': ('404', 99) for n in (2, 3, 4, 5)})
        hedef, r = self.al(0, 116)
        self.assertGreater(benzer(pcm(pathlib.Path(r['yol'])), pcm(self.tam), 74, 115), .9)
        self.assertEqual(len(r['delikler']), 4)

    def test_yanit_vermeyen_sunucu_turu_saatlerce_tutmaz(self):
        saat = [0.]

        def asili(url, hedef):
            saat[0] += 70   # 3 deneme x 20 sn + beklemeler
            return 'TimeoutError: timed out'
        with patch.object(k, 'dilim_indir', side_effect=asili) as cagri, \
             patch.object(k, 'time', Mock(monotonic=lambda: saat[0])):
            _, r = self.al(0, 116)
        self.assertEqual(cagri.call_count, 3)
        self.assertEqual({d[2] for d in r['delikler']}, {'TimeoutError: timed out'})
        self.assertEqual(len(r['delikler']), 10)

    def test_dilim_tam_inip_sesi_kisaysa_da_saat_kaymaz(self):
        # Listenin söylediğinden kısa medya: grup tek parça çözülürse sonrası kayar.
        with patch.object(type(self), 'bolumler', [
                {**s, 'url': s['url'].replace('003.ts', 'kisa.ts')} for s in self.bolumler]):
            subprocess.run([FF, '-hide_banner', '-loglevel', 'error', '-y', '-i', str(self.kok/'003.ts'), '-t', '2', '-c',
                            'copy', '-copyts', str(self.kok/'kisa.ts')], check=True, timeout=30)
            hedef, r = self.al(0, 116)
        self.assertGreater(benzer(pcm(pathlib.Path(r['yol'])), pcm(self.tam), 50, 115), .9)
        self.assertEqual([[round(x) for x in d[:2]] for d in r['delikler']], [[36, 48]])

    def test_klip_ortasinda_dilim_eksikse_atlamali_klip_uretilmez(self):
        # Eskiden: sondaki 12 sn'lik kayma "süreyi kısalt" diye düzeltilir, ortası eksik klip bütün denetimlerden geçerdi.
        self.boz['003.ts'] = ('404', 99)
        vod = {'platform': 'kick', 'hls': self.url, 'kaynak': self.url, 'sure_sn': 144, 'kanal': 'd', 'yayinci': 'Deneme',
               'kisa_ad': 'Deneme', 'anahtar': 'kick:d', 'vod_id': 'd', 'baslik': 'd', 'oyun': None, 'vod_url': '',
               'tarih': '2026-12-27', 't0_epoch': 0}
        ref = {'dosya': str(self.tam), 'bas_sn': 0}
        klip = {'klip_baslangic_sn': 10, 'klip_bitis_sn': 70, 'zirve_sn': 40, 'zirve_zaman': '0:40',
                'konusma_ses_referansi': {**ref, 'hedef_bas_sn': 10}, 'konusma_son_ses_referansi': {**ref, 'hedef_bitis_sn': 70}}
        import buyuk_model
        with patch.object(buyuk_model, 'komixi_etkin_mi', return_value=False), \
             patch.object(yk, 'http_metin', return_value=(self.kok/'liste.m3u8').read_text(encoding='utf-8')), \
             self.assertRaises(yk.KlipHatasi) as hata:
            yk.klip_kes(vod, klip, self.kok/'klip.mp4', FF, yk.font_bul(), {
                **yk.AYAR_VARSAYILAN, 'konusma': True, 'duzen': 'kadraj', 'klip_aciklama_yazi': False, 'klip_kurgu': False,
                'klip_oyun_dogrula': False, 'klip_ses_yargisi': False, 'konusma_sosyal_ayri': False})
        self.assertIn('404', str(hata.exception))

    def test_yerel_pencere_aga_cikmaz(self):
        seek = k.hls_pencere(self.bolumler, 20, 40, self.kok/'pencere.m3u8', indir=True)
        self.assertAlmostEqual(seek, 8, delta=.1)
        self.assertNotIn('http', (self.kok/'pencere.m3u8').read_text(encoding='utf-8'))
        r = subprocess.run([FF, '-hide_banner', '-loglevel', 'error', '-y', '-protocol_whitelist', 'file', '-i',
                            str(self.kok/'pencere.m3u8'), '-ss', str(seek), '-t', '20', '-vn', '-ac', '1', '-ar', '16000',
                            str(self.kok/'pencere.wav')], capture_output=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(round(len(pcm(self.kok/'pencere.wav'))/16000, 1), 20)


class DokumDelikleri(unittest.TestCase):
    """dokum_al: bir pencerenin eksiği öteki saatleri atmaz, o aralıktan klip çıkmaz, sonraki tur yeniden dener."""
    LISTE = '#EXTM3U\n' + ''.join(f'#EXTINF:10.0,\n{i}.ts\n' for i in range(360))
    VOD = {'anahtar': 'kick:x', 't0_epoch': 1, 'sure_sn': 3600, 'kaynak': 'https://ornek.test/x.m3u8'}

    def kos(self, dizin, delikler):
        inen = []

        def indir(ff, kaynak, a, b, hedef):
            hedef.parent.mkdir(parents=True, exist_ok=True)
            d = [x for x in delikler if x[0] < b and x[1] > a]
            yol = hedef.with_suffix('.delikli.wav') if d else hedef
            yol.write_bytes(b'ses')
            inen.append((a, b))
            return {'onbellek': False, 'sure_sn': 1, 'delikler': d, 'yol': str(yol)}

        def calistir(audio, model, cihaz, worker, **kw):
            raw = {'segmentler': [{'kelimeler': [{'bas': 100, 'bit': 101, 'metin': pathlib.Path(audio).name + '.'}]}],
                   'olcum': {}, 'model': 'm', 'cihaz': 'cpu'}
            pathlib.Path(worker).parent.mkdir(parents=True, exist_ok=True)
            pathlib.Path(worker).write_text(json.dumps(raw), encoding='utf-8')
            return raw
        gunluk = io.StringIO()
        with patch.object(k, 'ucuz_hls', return_value=('https://ornek.test/x.m3u8', 1)), \
             contextlib.redirect_stderr(gunluk):
            cumle, olcum = k.dokum_al(self.VOD, [(0, 3600)], dizin, {'konusma_cihaz': 'cpu'}, 'ff', lambda u: self.LISTE,
                                      calistir=calistir, indir=indir, nokta=lambda **k_: None)
        return cumle, olcum, inen, gunluk.getvalue()

    def test_tek_kotu_pencere_yayini_dusurmez_ve_aralik_kapanir(self):
        with tempfile.TemporaryDirectory() as d:
            cumle, olcum, _, gunluk = self.kos(d, [[1000., 1012.5, 'HTTPError: 404']])
        self.assertEqual(len(cumle), 12)
        kapali = olcum[0]['hls_kesintileri']
        self.assertTrue(any(x <= 1000 and y >= 1012.5 for x, y in kapali), kapali)
        self.assertIn('HTTPError: 404', gunluk)

    def test_eksik_parca_onbellekte_tam_sayilmaz(self):
        with tempfile.TemporaryDirectory() as d:
            self.kos(d, [[1000., 1012.5, 'HTTPError: 404']])
            cumle, olcum, inen, _ = self.kos(d, [])
        self.assertEqual(inen, [(885, 1215)])               # yalnız eksik pencere yeniden iner
        self.assertFalse(any('delikli' in c['metin'] for c in cumle), 'eski eksik döküm kullanıldı')
        self.assertEqual(olcum[0]['hls_kesintileri'], [])

    def test_yayinin_buyuk_bolumu_eksikse_yayin_atlanir(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(RuntimeError) as hata:
            self.kos(d, [[600., 1100., 'URLError: timed out']])
        self.assertIn('timed out', str(hata.exception))


if __name__ == '__main__':
    unittest.main()

def test_hls_pencere_kapsama_disina_atlamaz(tmp_path):
    import pytest
    parts=[{"bas": 10.0, "bit": 22.0, "sure":12.0, "url":"local.ts", "kesinti":False}]
    for bas,bit in [(9.0,20.0),(11.0,23.0)]:
        with pytest.raises(RuntimeError,match="HLS"):
            k.hls_pencere(parts,bas,bit,tmp_path/"x.m3u8")
    assert not (tmp_path/"x.m3u8").exists()

def test_ses_pencere_kapsama_disini_tam_onbellek_yapmaz(tmp_path, monkeypatch):
    parts=[{"bas": 10.0, "bit": 22.0, "sure":12.0, "url":"local.ts", "kesinti":False}]
    monkeypatch.setattr(k,"dilim_indir",lambda *a: None)
    monkeypatch.setattr(k,"_grup_coz",lambda *a: (b"\0"*12*32000,None))
    hedef=tmp_path/"x.wav"
    r=k.ses_zamanli("fake",{"bolumler":parts},9.0,23.0,hedef)
    assert [(a,b) for a,b,_ in r["delikler"]] == [(9.0,10.0),(22.0,23.0)]
    assert not hedef.exists()

def test_yalniz_hls_eski_dokum_ve_ses_onbellekleri_yenilenir(tmp_path):
    test=DokumDelikleri()
    folder=tmp_path/"dokum"/"kick-x"
    cfg={**k.AYAR,"konusma_cihaz":"cpu"}
    signature=k.imza({"surum":k.SURUM,"model":cfg["konusma_kucuk_model"],"cihaz":"cpu",
        "yedek":cfg["konusma_kucuk_model"],"parca":cfg["konusma_parca_sn"],"t0":1})
    old=folder/signature/"00000.json"
    k.json_yaz(old,{"aralik":[0,300],"olcum":{},"kelimeler":[{"bas":1,"bit":2,"metin":"Eski."}]})
    audio=folder/"ses"/f"{k.imza([k.SURUM,1,0,315])}.wav"
    audio.parent.mkdir(parents=True,exist_ok=True);audio.write_bytes(b"old-clock")
    _,olcum,inen,_=test.kos(tmp_path,[])
    assert len(inen)==12 and inen[0]==(0,315)
    assert "hls3" in olcum[0]["parca_yolu"]
    assert old.exists() and audio.read_bytes()==b"old-clock"
    _,_,inen,_=test.kos(tmp_path,[])
    assert inen==[]
