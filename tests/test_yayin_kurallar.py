"""E1 ortak metin kuralları: yayındaki ctrl-agame YouTube videosunun başlık/açıklama/etiket düzenlemesi.

Panel (önizleme) ve iş akışı (tools/yayin_duzenle.py) aynı kuralı panel/paylasim_kurallari.py'den alır."""
from __future__ import annotations

import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from panel import paylasim_kurallari as pk  # noqa: E402


# --- başlık -----------------------------------------------------------------

def test_baslik_turkce_harflerle_100_karakter_gecer():
    # 100 karakter ama 200 bayt: YouTube başlık sınırı karakterdir.
    assert pk.yt_baslik_hatasi("ğ" * 100) is None


def test_baslik_101_karakter_reddedilir_ve_sayi_soylenir():
    h = pk.yt_baslik_hatasi("a" * 101)
    assert h and "101" in h and "100" in h


def test_bos_baslik_reddedilir():
    assert pk.yt_baslik_hatasi("   ")


def test_baslikta_satir_sonu_reddedilir():
    assert pk.yt_baslik_hatasi("bir\niki")


def test_baslikta_kose_parantez_reddedilir():
    assert pk.yt_baslik_hatasi("a <b> c")


# --- etiketler --------------------------------------------------------------

def test_etiketler_virgulle_ayrilir_bosluk_ve_tekrar_atilir():
    assert pk.yt_etiketleri_coz(" oyun, PS5 ,, oyun ,#şık haber\n") == ["oyun", "PS5", "şık haber"]


def test_etiketler_buyuk_kucuk_harf_tekrari_bir_kez_kalir():
    assert pk.yt_etiketleri_coz("Oyun, oyun") == ["Oyun"]


def test_etiket_toplami_500_icinde_gecer():
    # 10 etiket x 49 harf + 9 virgül = 499
    assert pk.yt_etiket_hatasi(["a" * 49] * 10) is None


def test_bosluklu_etiket_tirnak_payi_sayilir_ve_sinir_asilir():
    # 10 x (47 + 2 tırnak) + 9 virgül = 499 geçer; 48 harfle 509 olur, reddedilir.
    assert pk.yt_etiket_hatasi(["a b" + "c" * 44] * 10) is None
    h = pk.yt_etiket_hatasi(["a b" + "c" * 45] * 10)
    assert h and "500" in h


def test_etikette_kose_parantez_reddedilir():
    assert pk.yt_etiket_hatasi(["iyi", "<kötü>"])


# --- birleşik denetim -------------------------------------------------------

def test_metin_hatalari_aciklama_bayt_sinirini_turkce_harfte_yakalar():
    # 2600 'ş' = 2600 karakter ama 5200 bayt: karakter sınırını geçmez, bayt sınırını geçer.
    h = pk.yt_metin_hatalari({"aciklama": "ş" * 2600})
    assert len(h) == 1 and "bayt" in h[0]


def test_metin_hatalari_gecerli_alanlarda_bos():
    assert pk.yt_metin_hatalari({"baslik": "Çığ ÖĞÜŞ İı", "aciklama": "satır\nsatır", "etiketler": ["ğ"]}) == []


def test_metin_hatalari_aciklamada_kose_parantezi_reddeder():
    assert pk.yt_metin_hatalari({"aciklama": "a<b"})


def test_metin_hatalari_her_alani_ayri_bildirir():
    h = pk.yt_metin_hatalari({"baslik": "", "aciklama": "x" * 4901, "etiketler": ["a" * 501]})
    assert len(h) == 3


def test_metin_hatalari_bilinmeyen_alani_reddeder():
    assert pk.yt_metin_hatalari({"gorunurluk": "private"})


# --- özet (eşzamanlı düzenleme ve geri alma bunu karşılaştırır) ----------------

def test_ozet_turkce_harfin_birlesik_ve_ayrik_yazimini_ayni_sayar():
    ayrik = unicodedata.normalize("NFD", "Çağrı şöyle")
    assert ayrik != "Çağrı şöyle"
    assert pk.yt_alan_ozeti({"baslik": ayrik}) == pk.yt_alan_ozeti({"baslik": "Çağrı şöyle"})


def test_ozet_satir_sonu_bicimini_ayni_sayar():
    assert pk.yt_alan_ozeti({"aciklama": "a\r\nb"}) == pk.yt_alan_ozeti({"aciklama": "a\nb"})


def test_ozet_metin_degisince_degisir():
    assert pk.yt_alan_ozeti({"baslik": "a"}) != pk.yt_alan_ozeti({"baslik": "b"})


def test_ozet_alan_adini_da_kapsar():
    assert pk.yt_alan_ozeti({"baslik": "a"}) != pk.yt_alan_ozeti({"aciklama": "a"})


def test_ozet_etiket_sirasini_kapsar():
    assert pk.yt_alan_ozeti({"etiketler": ["a", "b"]}) != pk.yt_alan_ozeti({"etiketler": ["b", "a"]})


def test_ozet_64_hex():
    o = pk.yt_alan_ozeti({"baslik": "x"})
    assert len(o) == 64 and all(c in "0123456789abcdef" for c in o)
