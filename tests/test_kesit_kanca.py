"""Kesit açılış kancası kartı: ölçülen geometri (gerçek ffmpeg çıktısından) ve kart düzeni.

Kartın satır arası, kutu yüksekliği, ortalanması, dengeli satır bölümü ve görüntü alanıyla çakışmaması
gerçek çıktı karesinden ölçülür: aynı kaynak kancalı ve kancasız üretilir, fark alanı kartın kendisidir.
"""
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import kesit_uret as ku  # noqa: E402
import klip_stil  # noqa: E402

FF = shutil.which("ffmpeg")
ffmpeg_gerek = pytest.mark.skipif(FF is None, reason="ffmpeg yok")

UST_GUVENLI = 150          # Shorts üst çubuğu (yayin_klip DUZEN['aciklama']['ust_sinir'] ile aynı)
ALTYAZI_UST = 1920 - 955 - 150   # altyazı bloğunun (2 satır) üst sınırına pay


def _uret(komut):
    subprocess.run([FF, "-y", "-v", "error", *komut], check=True, timeout=180)


def _kare(mp4, an=1.0):
    r = subprocess.run([FF, "-v", "error", "-ss", f"{an}", "-i", str(mp4), "-frames:v", "1", "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True, check=True, timeout=120)
    return np.frombuffer(r.stdout, np.uint8).reshape(1920, 1080, 3).astype(np.int16)


def _kaynak(yol, tur):
    """yatay: 1280x720 keskin desen; bantli: 1080x1920, üst 430 px düz bulanık bant (önceden işlenmiş klip gibi);
    tam: 1080x1920 baştan sona keskin desen (bulanık alan yok); duz: bantli gibi ama bant tek renk gri
    (yakınlaşmada görüntünün üst kenarı kesin ölçülsün diye)."""
    if tur == "yatay":
        vf, giris = "null", "testsrc2=s=1280x720:r=30:d=2"
    elif tur == "bantli":
        giris = "testsrc2=s=1080x1920:r=30:d=2"
        vf = "split[a][b];[a]crop=1080:430:0:0,boxblur=40:2[u];[b][u]overlay=0:0"
    elif tur == "duz":
        giris = "testsrc2=s=1080x1920:r=30:d=2"
        vf = "drawbox=x=0:y=0:w=1080:h=430:color=0x808080:t=fill"
    else:
        vf, giris = "null", "testsrc2=s=1080x1920:r=30:d=2"
    _uret(["-f", "lavfi", "-i", giris, "-filter_complex", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-crf", "16", str(yol)])


def _cikti(tmp, kaynak, kanca, ad, stil="B", yerlesim="bulanik", efekt="sade", vurgular=()):
    cikti = tmp / f"{ad}.mp4"
    ku.cikti_uret(kaynak, cikti, bilgi=ku.ffprobe_bilgi(kaynak), bas=0.0, bit=2.0, yerlesim=yerlesim,
                  efekt=efekt, vurgular=list(vurgular), olaylar=[], kanca=kanca, stil=stil, calisma=tmp / f"w-{ad}")
    return cikti


def _olc(tmp, tur, kanca, stil="B", yerlesim="bulanik", efekt="sade", vurgular=(), an=1.0):
    kaynak = tmp / f"k-{tur}.mp4"
    if not kaynak.exists():
        _kaynak(kaynak, tur)
    # Tam ekranda kadraj da değişir. Aynı kadrajda saydam kartla karşılaştır.
    with pytest.MonkeyPatch.context() as mp:
        if tur == "tam":
            ciz = ku.kanca_karti

            def saydam(*args):
                kart = ciz(*args)
                kart["resim"].putalpha(0)
                return kart

            mp.setattr(ku, "kanca_karti", saydam)
        yok = _kare(_cikti(tmp, kaynak, kanca if tur == "tam" else "", f"{tur}-bos",
                           stil, yerlesim, efekt, vurgular), an)
    var = _kare(_cikti(tmp, kaynak, kanca, f"{tur}-kanca", stil, yerlesim, efekt, vurgular), an)
    fark = np.abs(var - yok).max(axis=2) > 60
    satir = np.where(fark.sum(axis=1) >= 20)[0]          # kodlayıcı gürültüsü tek tük piksel; kart geniş alan
    assert len(satir), "kart görünmüyor"
    y0 = y1 = int(satir[0])
    for s in satir[1:]:                                   # ilk bitişik blok = kart
        if s - y1 > 3:
            break
        y1 = int(s)
    sutun = np.where(fark[y0:y1 + 1].sum(axis=0) >= 6)[0]
    x0, x1 = int(sutun[0]), int(sutun[-1])
    # yazı pikselleri: B stilinde koyu kutu üstünde beyaz yazı
    beyaz = (var[y0:y1 + 1, x0:x1 + 1].min(axis=2) > 200)
    satirlar, bas = [], None
    dolu = beyaz.sum(axis=1) >= 2
    for i, d in enumerate(list(dolu) + [False]):
        if d and bas is None:
            bas = i
        elif not d and bas is not None:
            if i - bas >= 4:
                satirlar.append((bas, i - 1))
            bas = None
    hatlar = []
    for a, b in satirlar:
        cols = np.where(beyaz[a:b + 1].any(axis=0))[0]
        hatlar.append({"y0": y0 + a, "y1": y0 + b, "x0": x0 + int(cols[0]), "x1": x0 + int(cols[-1])})
    zemin = np.median(yok[:100].reshape(-1, 3), axis=0)              # "duz" kaynakta bant tek renk (flaşla açılabilir)
    sapma = np.abs(yok - zemin).max(axis=2).max(axis=1)
    return {"kutu": (x0, y0, x1, y1), "satirlar": hatlar, "goruntu_ust": int(np.argmax(sapma > 30))}


def _ortak(o, satir_sayisi):
    x0, y0, x1, y1 = o["kutu"]
    s = o["satirlar"]
    assert len(s) == satir_sayisi, s
    assert y0 >= UST_GUVENLI, o
    assert y1 <= ALTYAZI_UST, o
    assert abs((x0 + x1) / 2 - 540) <= 6, o                       # kutu ortada
    for h in s:
        assert abs((h["x0"] + h["x1"]) / 2 - 540) <= 8, (h, o)     # her satır ortada (sola yaslı değil)
    boy = np.mean([h["y1"] - h["y0"] for h in s])                 # satır mürekkep yüksekliği (~büyük harf)
    for a, b in zip(s, s[1:]):
        assert 0 < b["y0"] - a["y1"] <= 0.5 * boy, ("satır arası boşluk çok büyük", a, b, boy)
    ic = s[-1]["y1"] - s[0]["y0"]
    assert (y1 - y0) - ic <= 0.9 * boy, ("kutu yazıdan çok yüksek", o, boy)
    if len(s) > 1:
        g = [h["x1"] - h["x0"] for h in s]
        assert min(g) / max(g) >= 0.45, ("dengesiz satır / öksüz kelime", g)


@ffmpeg_gerek
def test_onceden_bantli_dikey_kaynakta_kart_bulanik_bantta_kompakt_ortali(tmp_path):
    o = _olc(tmp_path, "bantli", "Bu ekip hiç ayrılmasın ama...")
    _ortak(o, 2)
    assert o["kutu"][3] <= 430, ("kart görüntünün üstüne biniyor", o)


@ffmpeg_gerek
@pytest.mark.parametrize("efekt,an", [("nabiz", 1.07), ("tepki", 1.0)])   # en büyük yakınlaşma anları
def test_yakinlasan_efektte_kart_goruntuye_binmez(tmp_path, efekt, an):
    # Vurgu anında (en büyük yakınlaşma ve sarsıntı) görüntünün üst kenarı yukarı çıkar;
    # kart kenarın en kötü konumunun da üstünde kalmalı.
    o = _olc(tmp_path, "duz", "Bu ekip hiç ayrılmasın ama...", efekt=efekt, vurgular=[1.0], an=an)
    _ortak(o, len(o["satirlar"]))
    assert 0 < o["goruntu_ust"] < 420, ("vurgu anı yakalanmadı", o)
    assert o["kutu"][3] <= o["goruntu_ust"], ("kart yakınlaşan görüntünün üstüne biniyor", o)


@ffmpeg_gerek
def test_yatay_kaynakta_kart_bulanik_ust_alanda(tmp_path):
    o = _olc(tmp_path, "yatay", "Bu ekip hiç ayrılmasın ama sonunda ayrıldılar işte")
    _ortak(o, len(o["satirlar"]))
    assert 1 <= len(o["satirlar"]) <= 3
    assert o["kutu"][3] <= 656, ("kart görüntünün üstüne biniyor", o)   # 16:9 → görüntü 656..1264


@ffmpeg_gerek
def test_bulanik_alan_yoksa_kart_guvenli_ustte_ve_altyaziya_binmez(tmp_path):
    o = _olc(tmp_path, "tam", "Şimdi ne olacak?")
    _ortak(o, 1)


# ---------------------------------------------------------------- kart düzeni (PIL, ffmpeg gerekmez)
METINLER = ["Bak şuna!", "Bu ekip hiç ayrılmasın ama...", "Ğüşiöç İĞÜŞÖÇ ığdır çağrı şölen öğütücü",
            "Muvaffakiyetsizleştiricileştiriveremeyebileceklerimizdenmişsinizcesine",
            "Bunu kimse beklemiyordu ama oldu işte, herkes şaşırdı kaldı"]


def _fontlar():
    belge = klip_stil.yukle()
    return [t["kimlik"] for t in belge["yazi_tipleri"]]


@pytest.mark.parametrize("metin", METINLER)
@pytest.mark.parametrize("font", _fontlar())
@pytest.mark.parametrize("stil", ["A", "B", "C"])
def test_kart_metni_aynen_korur_ve_sinirlar_icinde(metin, font, stil):
    s = klip_stil.stil_bul(stil)
    s["aciklama"]["yazi_tipi"] = font
    k = ku.kanca_karti(metin, s, ust_bant=430)
    assert "".join(k["satirlar"]).replace(" ", "") == metin.replace(" ", "")     # kısaltma/harf kaybı yok
    if not metin.startswith("Muvaffak"):
        assert " ".join(k["satirlar"]) == metin                              # sözcükler bölünmez
    assert 1 <= len(k["satirlar"]) <= 3
    x, y = k["x"], k["y"]
    w, h = k["resim"].size
    assert x >= 0 and x + w <= 1080 and y >= UST_GUVENLI - k["golge_pay"]
    assert y + h <= ALTYAZI_UST
    assert abs(k["kutu"][0] + k["kutu"][2] - 1080) <= 2                      # kutu yatay ortada
    for (a0, a1), (b0, b1) in zip(k["murekkep"], k["murekkep"][1:]):
        assert 0 < b0 - a1 <= 0.35 * k["boyut"], (k["satirlar"], k["murekkep"], k["boyut"])
    if len(k["satirlar"]) > 1 and len(metin.split()) > 1:
        g = k["genislikler"]
        assert min(g) / max(g) >= 0.4, (k["satirlar"], g)


def test_kart_bantta_yer_varsa_banda_yoksa_guvenli_uste():
    s = klip_stil.stil_bul("B")
    k = ku.kanca_karti("Bu ekip hiç ayrılmasın ama...", s, ust_bant=430)
    assert k["kutu"][3] <= 430 - 12 and k["bantta"]
    k2 = ku.kanca_karti("Bu ekip hiç ayrılmasın ama...", s, ust_bant=None)
    assert not k2["bantta"] and k2["kutu"][1] >= UST_GUVENLI and k2["kutu"][3] <= ALTYAZI_UST
    k3 = ku.kanca_karti("Bu ekip hiç ayrılmasın ama...", s, ust_bant=200)   # bant çok dar: güvenli üst
    assert not k3["bantta"]


def test_kart_satir_sonu_karakteri_yazmaz(tmp_path):
    """Kök neden: kanca.txt Windows'ta metin kipinde CRLF yazılıyordu; ffmpeg drawtext \\r'yi de satır sonu
    sayıp iki satır arasına boş satır koyuyordu. Kart artık PNG; satırlarda satır sonu karakteri olamaz."""
    s = klip_stil.stil_bul("B")
    k = ku.kanca_karti("Bu ekip\r\nhiç ayrılmasın\n ama...", s, ust_bant=430)
    assert all("\r" not in x and "\n" not in x for x in k["satirlar"])
    assert " ".join(k["satirlar"]) == "Bu ekip hiç ayrılmasın ama..."


def test_uzun_sozcuk_hece_sinirindan_bolunur():
    # Satıra sığmayan sözcük harf ortasından değil hece sınırından bölünür (tire eklenmez, metin aynı).
    assert ku._heceler("Muvaffakiyetsizleştiricileştiriveremeyebileceklerimizdenmişsinizcesine") == [
        "Mu", "vaf", "fa", "ki", "yet", "siz", "leş", "ti", "ri", "ci", "leş", "ti", "ri", "ve", "re", "me",
        "ye", "bi", "le", "cek", "le", "ri", "miz", "den", "miş", "si", "niz", "ce", "si", "ne"]
    assert ku._heceler("şiir") == ["şi", "ir"] and ku._heceler("İğdır") == ["İğ", "dır"]
    soz = "Muvaffakiyetsizleştiricileştiriveremeyebileceklerimizdenmişsinizcesine"
    sinir, k = set(), 0
    for h in ku._heceler(soz):
        k += len(h)
        sinir.add(k)
    for font in _fontlar():
        st = klip_stil.stil_bul("B")
        st["aciklama"]["yazi_tipi"] = font
        kart = ku.kanca_karti(soz, st, 430)
        assert "".join(kart["satirlar"]) == soz
        k = 0
        for satir in kart["satirlar"][:-1]:
            k += len(satir)
            assert k in sinir, (font, kart["satirlar"])


@ffmpeg_gerek
def test_tam_kare_kartin_altinda_eksiksiz(tmp_path):
    kaynak = tmp_path / "tam.mp4"
    _kaynak(kaynak, "tam")
    metin = "Bu ekip hiç ayrılmasın ama..."
    kart = ku.kanca_karti(metin, klip_stil.stil_bul("B"), None)
    kare = _kare(_cikti(tmp_path, kaynak, metin, "sonuc"))
    ust = kart["kutu"][3] + ku.KART["goruntu_boslugu"]
    ust += ust % 2
    gen = 2 * round((1920 - ust) * 9 / 32)
    sol = (1080 - gen) // 2
    from PIL import Image
    beklenen = Image.fromarray(_kare(kaynak).astype(np.uint8)).resize((gen, 1920 - ust))
    fark = np.abs(kare[ust:, sol:sol + gen] - np.asarray(beklenen))
    assert fark.mean() < 8
    assert kart["kutu"][1] == UST_GUVENLI and 52 <= kart["boyut"] <= 64
