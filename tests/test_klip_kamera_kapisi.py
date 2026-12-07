"""Yayıncı kamerası zorunlu kapısı (kamera_yok): gerçek Shorts kareleri ve sentetik kararlılık örnekleri.

Kareler tests/fixtures/kamera altındadır (540x960, %10..%90 zaman noktalarından 5 kare):
- olumlu-panel: tolunay-oren-20261129-ab99631b-klip-02, alt kamera panelinde yayıncı yüzü.
- olumsuz-oyun-karakteri: hype-20261123-085efba7-klip-02, GTA ara sahnesindeki karakter yüzleri.
- olumsuz-baska-kisi-videosu: tolunay-oren-20261125-7b945630-klip-03, izlenen videodaki başka bir kişi.
"""
import json
import pathlib
import sys

import numpy as np
import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / 'tools'))
import klip_gorunurluk as kg  # noqa: E402

ORNEK = KOK / 'tests' / 'fixtures' / 'kamera'
MODEL = KOK / 'otomasyon' / 'modeller' / 'face_detection_yunet_2023mar.onnx'
gercek_bulucu = pytest.mark.skipif(not MODEL.exists(), reason='YuNet modeli yok')


def ornek(ad):
    cv2 = pytest.importorskip('cv2')
    d = ORNEK / ad
    paket = json.loads((d / 'plan.json').read_text(encoding='utf-8'))
    kareler = [cv2.imread(str(d / f'{i}.jpg')) for i in range(5)]
    assert all(k is not None for k in kareler)
    return kareler, paket


@gercek_bulucu
def test_gercek_kamera_paneli_gecer():
    kareler, paket = ornek('olumlu-panel')
    sonuc = kg.kareleri_denetle(kareler, paket)
    assert sonuc['onay'] and sonuc['neden'] == 'gorunur'
    assert sonuc['yuz_orani'] >= kg.MIN_ORAN and sonuc['medyan_yuz_alani'] >= kg.MIN_ALAN


@gercek_bulucu
def test_gercek_panel_karartilinca_kamera_yok():
    kareler, paket = ornek('olumlu-panel')
    x0, y0, x1, y1 = kg.bolge(paket, *kareler[0].shape[:2])
    for k in kareler:
        k[y0:y1, x0:x1] = 0
    sonuc = kg.kareleri_denetle(kareler, paket)
    assert not sonuc['onay'] and sonuc['neden'] == 'kamera_yok'
    assert sonuc['ayrinti'] == 'yüz karelerin çoğunda yok'


@gercek_bulucu
@pytest.mark.parametrize('ad', ['olumsuz-oyun-karakteri', 'olumsuz-baska-kisi-videosu'])
def test_gercek_panelsiz_klip_kamera_yok(ad):
    """Yüz bulunsa bile (oyun karakteri, izlenen videodaki kişi) kamera paneli yoksa yayıncı kanıtı sayılmaz."""
    kareler, paket = ornek(ad)
    sonuc = kg.kareleri_denetle(kareler, paket)
    assert sonuc['yuz_orani'] > 0  # eski kapı bu yüzleri yayıncı sanıyordu
    assert not sonuc['onay'] and sonuc['neden'] == 'kamera_yok'
    assert sonuc['ayrinti'].startswith('kamera paneli yok')


@gercek_bulucu
def test_gercek_oyun_karakteri_buyuk_kamera_sayilsa_da_gecmez():
    """Düzen 'kamera_buyuk' dese bile küçük ve yer değiştiren oyun yüzü kapıdan geçmez."""
    kareler, _ = ornek('olumsuz-oyun-karakteri')
    sonuc = kg.kareleri_denetle(kareler, {'kamera_plani': {'duzen': 'tek', 'neden': 'kamera_buyuk'}})
    assert not sonuc['onay'] and sonuc['neden'] == 'kamera_yok'


def kareler10():
    return [np.zeros((192, 108, 3), dtype=np.uint8)] * 10


BUYUK = {'kamera_plani': {'duzen': 'tek', 'neden': 'kamera_buyuk'}}


def test_buyuk_kamera_sabit_yuz_gecer():
    bulucu = lambda kk: [[(.5, .4, .25, .25, .9)]] * len(kk)  # noqa: E731
    sonuc = kg.kareleri_denetle(kareler10(), BUYUK, bulucu)
    assert sonuc['onay'] and sonuc['sabit_oran'] == 1.0


def test_buyuk_kamera_gezen_yuz_kamera_yok():
    bulucu = lambda kk: [[(.1 + .08 * i, .5, .25, .25, .9)] for i in range(len(kk))]  # noqa: E731
    sonuc = kg.kareleri_denetle(kareler10(), BUYUK, bulucu)
    assert not sonuc['onay'] and sonuc['ayrinti'] == 'yüz yerinde durmuyor (kamera değil)'


def test_buyuk_kamera_kucuk_yuz_kamera_yok():
    bulucu = lambda kk: [[(.5, .4, .1, .1, .9)]] * len(kk)  # alan 0.01 < MIN_ALAN_TEK  # noqa: E731
    sonuc = kg.kareleri_denetle(kareler10(), BUYUK, bulucu)
    assert not sonuc['onay'] and sonuc['ayrinti'] == 'yüz çok küçük'


@pytest.mark.parametrize('neden', ['yuz_ortada', 'cok_yuz', 'celiskili_yuz', 'yuz_yok', 'sabit_simge', 'hata', None])
def test_panelsiz_duzenler_bulucuya_bakmadan_kamera_yok(neden):
    bulucu = lambda kk: [[(.5, .4, .3, .3, .99)]] * len(kk)  # noqa: E731
    sonuc = kg.kareleri_denetle(kareler10(), {'kamera_plani': {'duzen': 'tek', 'neden': neden}}, bulucu)
    assert not sonuc['onay'] and sonuc['neden'] == 'kamera_yok'
