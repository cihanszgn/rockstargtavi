"""Katalog ve gerçek FFmpeg ile kare bütünlüğü kontrolleri."""
import json
import random
from fractions import Fraction
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import kesit_efekt as ke

IDLER = [e["id"] for e in ke.efektler()]
HAREKETLI = ["nabiz", "tepki", "isaret"]
G, Y = 180, 320
BOY = G * Y


def test_katalog():
    liste = ke.efektler()
    assert 5 <= len(liste) <= 7
    assert len({e["id"] for e in liste}) == len(liste)
    assert [e["id"] for e in liste if e["varsayilan"]] == ["nabiz"]
    assert all(e["ad"] and e["aciklama"] and len(e["aciklama"]) <= 100 for e in liste)
    assert ke.filtre("sade", 1, 90, 160, 30, []) == "null"
    with pytest.raises(ValueError, match="Bilinmeyen"):
        ke.filtre("yok", 1, 90, 160, 30, [])


@pytest.mark.parametrize("kimlik", IDLER)
def test_vurgu_temizligi(kimlik):
    def zincir(anlar):
        return ke.filtre(kimlik, 2, 90, 160, 30, anlar)

    # Sırasız, yinelenen, aralık dışı ve bitişe çok yakın vurgular aynı sonucu verir.
    assert zincir([2, 1, -1, 0, 1, 0.1, 0, 4, 1.9]) == zincir([0, 1])
    for anlar in ([], [0], [1.99], list(range(-5, 5))):
        z = zincir(anlar)
        assert z and all(c not in z for c in "[];")


def test_vurgu_araligi_flas_siniri():
    # Her vurgu en çok bir flaş/sarsma: saniyede 3'ten az olmalı.
    anlar = ke._anlar(59, [random.Random(1).uniform(0, 59) for _ in range(300)])
    assert all(b - a >= ke.ARALIK for a, b in zip(anlar, anlar[1:]))
    assert len(anlar) <= ke.EN_COK
    for bas in range(59):
        assert sum(bas <= a < bas + 1 for a in anlar) < 3


@pytest.mark.parametrize("kimlik", IDLER)
def test_komut_uzunlugu(kimlik):
    # Windows komut satırı 32767 karakter; zincir payın çok altında kalmalı.
    anlar = [i * 0.5 for i in range(120)] + [random.Random(2).uniform(0, 59) for _ in range(60)]
    assert len(ke.filtre(kimlik, 59, 1080, 1920, 60, anlar)) < 12000


def _kareler(kimlik, sure=1.6, fps=25, anlar=(0.4,), kaynak="gray"):
    zincir = ke.filtre(kimlik, sure, G, Y, fps, anlar)
    girdi = f"{kaynak}=s={G}x{Y}:d={sure}:r={fps}" if kaynak == "testsrc2" else \
        f"color={kaynak}:s={G}x{Y}:d={sure}:r={fps}"
    veri = subprocess.check_output([
        "ffmpeg", "-v", "error", "-threads", "4", "-filter_threads", "4",
        "-f", "lavfi", "-i", girdi,
        "-vf", zincir + ",format=yuv420p,extractplanes=y", "-threads", "4",
        "-f", "rawvideo", "-pix_fmt", "gray", "-"
    ])
    return [veri[i:i + BOY] for i in range(0, len(veri), BOY)]


@pytest.mark.parametrize("kimlik", IDLER)
def test_siyah_kenar_yok(kimlik):
    # Düz gri kaynakta yakınlaşma ve sarsma sırasında hiçbir pikselde siyah kenar olmaz.
    kareler = _kareler(kimlik, anlar=(0.0, 0.8))
    assert len(kareler) == 40
    sinir = 60 if kimlik != "isaret" else 80   # turkuaz çerçeve griden açık
    assert all(min(k) > sinir for k in kareler)


@pytest.mark.parametrize("kimlik", HAREKETLI)
def test_gorunur_ve_geri_doner(kimlik):
    # Desenli kaynakta: vurgudan önce ve sonra kare birebir aynı, vurgu sırasında belirgin farklı.
    sade = _kareler("sade", kaynak="testsrc2")
    efekt = _kareler(kimlik, kaynak="testsrc2")
    assert len(sade) == len(efekt) == 40
    assert efekt[:10] == sade[:10]                 # 0.0-0.36 sn
    assert efekt[27:] == sade[27:]                 # 1.08 sn ve sonrası
    fark = sum(abs(a - b) for a, b in zip(efekt[11], sade[11])) / BOY
    assert fark > 4, fark


def test_tepki_sarsar():
    # Sarsma sırasında görüntü kayar: ardışık iki karenin farkı sadeden büyük.
    sade = _kareler("sade", kaynak="testsrc2")
    tepki = _kareler("tepki", kaynak="testsrc2")
    def hareket(k, i):
        return sum(abs(a - b) for a, b in zip(k[i], k[i + 1])) / BOY
    assert hareket(tepki, 11) > hareket(sade, 11) + 3


def test_isaret_ortayi_kapatmaz():
    kareler = _kareler("isaret")
    assert kareler[0] != kareler[10]
    assert kareler[0] == kareler[-1]
    orta = (Y // 2) * G + G // 2
    assert kareler[10][orta] == kareler[0][orta]
    assert kareler[10][Y // 2 * G] > kareler[0][Y // 2 * G]   # sol kenar parlar


def test_gece_renk_degistirir():
    sade = _kareler("sade", kaynak="testsrc2", anlar=())
    gece = _kareler("gece", kaynak="testsrc2", anlar=())
    assert sum(abs(a - b) for a, b in zip(gece[5], sade[5])) / BOY > 1.5   # parlaklık; asıl değişim renkte


@pytest.mark.parametrize("renk", ["0x101010", "0x1c1c1c", "0x2a2a2a", "0x404040"])
def test_gece_karanlik_ekrani_koyulastirmaz(renk):
    # Gece "gölgeleri açar": karanlık sohbet ekranı gibi koyu karede ortalama parlaklık düşmemeli.
    sade = _kareler("sade", kaynak=renk, anlar=())
    gece = _kareler("gece", kaynak=renk, anlar=())
    g, s = sum(gece[5]) / BOY, sum(sade[5]) / BOY
    assert g >= s, (renk, g, s)


def _olc(yol):
    veri = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
        "-show_entries", "stream=width,height,avg_frame_rate,nb_read_frames",
        "-of", "json", str(yol)]))["streams"][0]
    return veri["width"], veri["height"], veri["avg_frame_rate"], int(veri["nb_read_frames"])


@pytest.mark.parametrize("kimlik", IDLER)
@pytest.mark.parametrize("sure,fps", [(2, 30), (2, 60), (59, 30), (3, "30000/1001")])
def test_boyut_hiz_sure_korunur(tmp_path, kimlik, sure, fps):
    sayi = float(Fraction(str(fps)))
    anlar = [0, sure - 0.3, sure, sure / 2] + [i * 0.37 for i in range(60)]
    zincir = ke.filtre(kimlik, sure, 216, 384, sayi, anlar)
    kaynak, cikti = tmp_path / "k.mp4", tmp_path / "c.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-threads", "4", "-f", "lavfi", "-i",
                    f"testsrc2=s=216x384:d={sure}:r={fps}", "-c:v", "libx264", "-preset",
                    "ultrafast", "-pix_fmt", "yuv420p", str(kaynak)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-threads", "4", "-filter_threads", "4",
                    "-i", str(kaynak), "-vf", zincir, "-c:v", "libx264", "-preset",
                    "ultrafast", "-threads", "4", str(cikti)], check=True)
    assert _olc(cikti) == _olc(kaynak)

@pytest.mark.parametrize("kimlik,son", [("nabiz", 5.36), ("tepki", 5.56)])
def test_donus_payi(kimlik, son):
    def filtre(an):
        return ke.filtre(kimlik, 6, G, Y, 30, [an])

    assert filtre(son) != "null"
    assert filtre(son + 0.006) == "null"
    assert filtre(5.75) == "null"
    assert ke.filtre(kimlik, 6, G, Y, 60, [son + 0.01]) != "null"
    assert _kareler(kimlik, 6, 30, (son, 5.75), "testsrc2")[-1] == _kareler("sade", 6, 30, (), "testsrc2")[-1]
