"""Son MP4 için kapalı güvenli yayıncı kamerası kapısı (`kamera_yok`). Ağ kullanmaz.

Geçmek için: kamera paneli olan düzen (ya da tam kare kamera), karelerin büyük çoğunluğunda yüz, okunur yüz boyu ve
yerinde duran yüz (oyun karakteri/izlenen videodaki kişi gibi gezen yüzler kamera sayılmaz)."""
from __future__ import annotations

import hashlib
import math
import pathlib
import statistics
import subprocess
import tempfile

SURUM = 2
ARALIK_SN = 0.5
MIN_ORAN = 0.80
# İyi üç kamera örneğinde son tuvalin yaklaşık %1.4'ü; %0.3–0.6 yüzler okunamıyor.
MIN_ALAN = 0.01
# Kamera paneli olmayan (tek) düzende yalnız tam kare kamera ('kamera_buyuk') kabul edilir; yüz büyük olmalı.
MIN_ALAN_TEK = 0.03
# Yayıncı kamerası yerinde durur: en büyük yüzün merkezi, medyan merkezden bölge boyunun bu oranı içinde kalmalı.
YAKIN = 0.15
# 2026-12-07 ölçümü: 'tek' düzene düşen yayınlanmış Shorts'ta yüz oyun karakteri/izlenen videodaki kişi ya da
# kesilmiş küçük kamera çıktı (yuz_ortada, cok_yuz, celiskili_yuz...). Bu düzenler kameralı sayılmaz.
TEK_KABUL = ('kamera_buyuk',)


def dosya_imzasi(yol):
    h = hashlib.sha256()
    with open(yol, 'rb') as f:
        for parca in iter(lambda: f.read(1024 * 1024), b''):
            h.update(parca)
    return h.hexdigest()


def bolge(paket, h, w):
    """Kamera paneli son tuvalde: kaynak kamera kutusu burada kullanılmaz."""
    plan = paket.get('kamera_plani') or (paket.get('video') or {}).get('kamera') or {}
    if plan.get('duzen') != 'kamera':
        return 0, 0, w, h
    from yayin_klip import DUZEN
    k = DUZEN['kamera']
    bas = k['ust'] + k['icerik_h'] + k['bosluk']
    return 0, round(bas / DUZEN['yukseklik'] * h), w, round((bas + k['kamera_h']) / DUZEN['yukseklik'] * h)


def kareleri_denetle(kareler, paket, bulucu=None):
    """Sentetik karelerle de sınanır; alan her zaman bütün son tuvale göredir."""
    from klip_kamera import yuzleri_bul
    bulucu = bulucu or yuzleri_bul
    plan = paket.get('kamera_plani') or (paket.get('video') or {}).get('kamera') or {}
    panel = plan.get('duzen') == 'kamera'
    min_alan = MIN_ALAN if panel else MIN_ALAN_TEK
    alanlar, merkezler, toplam, bolgeler, katsayilar = [], [], 0, [], []
    for im in kareler:
        toplam += 1
        if im is None or not im.size:
            continue
        h, w = im.shape[:2]
        x0, y0, x1, y1 = bolge(paket, h, w)
        bolgeler.append(im[y0:y1, x0:x1])
        katsayilar.append((x1-x0) * (y1-y0) / (w*h))
    for yuzler, katsayi in zip(bulucu(bolgeler) if bolgeler else [], katsayilar):
        if yuzler:
            f = max(yuzler, key=lambda y: y[2] * y[3])
            alanlar.append(f[2] * f[3] * katsayi)
            merkezler.append((f[0], f[1]))
    oran = len(alanlar) / toplam if toplam else 0
    medyan = statistics.median(alanlar) if alanlar else 0
    if merkezler:
        mx, my = statistics.median(c[0] for c in merkezler), statistics.median(c[1] for c in merkezler)
        sabit = sum(abs(x - mx) <= YAKIN and abs(y - my) <= YAKIN for x, y in merkezler) / toplam
    else:
        sabit = 0
    duzen_uygun = panel or plan.get('neden') in TEK_KABUL
    # Kamera panelinin kendisi kaynak kameranın sabit kırpımıdır; yer kararlılığı yalnız panelsiz (tek) düzende aranır.
    sabit_ok = panel or sabit >= MIN_ORAN
    onay = toplam > 0 and duzen_uygun and oran >= MIN_ORAN and medyan >= min_alan and sabit_ok
    if onay:
        neden_ayrinti = None
    elif not duzen_uygun:
        neden_ayrinti = f"kamera paneli yok (düzen {plan.get('duzen') or '?'}: {plan.get('neden') or '?'})"
    elif oran < MIN_ORAN:
        neden_ayrinti = 'yüz karelerin çoğunda yok'
    elif medyan < min_alan:
        neden_ayrinti = 'yüz çok küçük'
    else:
        neden_ayrinti = 'yüz yerinde durmuyor (kamera değil)'
    return {'surum': SURUM, 'onay': onay, 'neden': 'gorunur' if onay else 'kamera_yok', 'ayrinti': neden_ayrinti,
            'duzen': plan.get('duzen'), 'duzen_nedeni': plan.get('neden'),
            'ornek_araligi_sn': ARALIK_SN, 'kare': toplam, 'yuzlu_kare': len(alanlar),
            'yuz_orani': round(oran, 6), 'medyan_yuz_alani': round(medyan, 6), 'sabit_oran': round(sabit, 6),
            'min_yuz_orani': MIN_ORAN, 'min_yuz_alani': min_alan}


def denetle(mp4, paket, ff=None):
    """0, 0.5, 1.0... sn; bozuk/eksik video veya model, kapıyı açamaz."""
    import cv2
    from yayin_klip import ffmpeg_bul
    yol = pathlib.Path(mp4)
    try:
        imza = dosya_imzasi(yol)
        cap = cv2.VideoCapture(str(yol))
        fps, n = cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT)
        cap.release()
        if fps <= 0 or n <= 0:
            raise ValueError('video süresi okunamadı')
        beklenen = math.ceil((n / fps) / ARALIK_SN - 1e-6)
        with tempfile.TemporaryDirectory(prefix='klip-gorunur-') as tmp:
            kos = subprocess.run([ff or ffmpeg_bul(), '-hide_banner', '-loglevel', 'error', '-y',
                '-i', str(yol), '-an', '-vf', 'fps=2:start_time=0,scale=540:-2', str(pathlib.Path(tmp) / '%05d.png')],
                capture_output=True, timeout=180)
            if kos.returncode:
                raise ValueError('son video kareleri okunamadı')
            dosyalar = sorted(pathlib.Path(tmp).glob('*.png'))
            sonuc = kareleri_denetle((cv2.imread(str(p)) for p in dosyalar), paket)
            if abs(len(dosyalar) - beklenen) > 1 or not dosyalar:
                raise ValueError('eksik kare örneklemesi')
        return {**sonuc, 'mp4_sha256': imza}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, cv2.error) as e:
        return {'surum': SURUM, 'onay': False, 'neden': 'yayinci_gorunmuyor', 'hata': str(e)[:300]}


if __name__ == '__main__':
    import argparse
    import json
    parser = argparse.ArgumentParser(description='Son MP4 görünürlük kuru denetimi; dosya değiştirmez.')
    parser.add_argument('paket', nargs='+', type=pathlib.Path)
    args = parser.parse_args()
    for p in args.paket:
        veri = json.loads(p.read_text(encoding='utf-8'))
        print(json.dumps({'paket': str(p), **denetle(p.with_suffix('.mp4'), veri)}, ensure_ascii=False))
