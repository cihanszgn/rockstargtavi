"""Okunurluk kuralı (panel/stil_kurallari.okunurluk): yazının gerçek zemine (stilin kartı ya da kontur) karşı
kontrastı ve vurgulanan kelimenin yazıdan ayrılıp ayrılmadığı. Kayıt engellenmez; uyarı ve tek dokunuşluk öneri."""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from panel import stil_kurallari as sk  # noqa: E402

STIL = {s["kimlik"]: s for s in json.loads((ROOT / "otomasyon" / "stiller.json").read_text(encoding="utf-8"))["stiller"]}


def test_kontrast_wcag_formulu():
    assert round(sk.kontrast("#FFFFFF", "#000000"), 1) == 21.0
    assert sk.kontrast("#FFD400", "#FFD400") == 1.0
    assert round(sk.kontrast("#0B0D17", "#FFD54A"), 1) == round(sk.kontrast("#FFD54A", "#0B0D17"), 1)


def test_stillerin_kendi_renkleri_uyari_vermez():
    for k in "ABC":
        assert sk.okunurluk(STIL[k], {}) == [], k


def test_sari_kartta_sari_yazi_uyarir_ve_okunur_renk_onerir():
    (u,) = sk.okunurluk(STIL["A"], {"kanca": {"renk": "#FFD400"}})
    assert u["alan"] == "kanca" and "zor okunur" in u["metin"]
    assert u["oneri"]["ad"] == "yazi_kanca_renk"
    assert sk.kontrast(u["oneri"]["deger"], "#FFD54A") >= sk.OKUNUR_EN_AZ
    assert sk.okunurluk(STIL["A"], {"kanca": {"renk": u["oneri"]["deger"]}}) == []


def test_yari_saydam_kartta_en_kotu_zemin_hesaplanir():
    # B'nin kartı %84 opak: altındaki video açık renkliyse beyaz kart üstünde beyaz yazı okunmaz.
    (u,) = sk.okunurluk(STIL["B"], {"kanca": {"zemin_renk": "#FFFFFF"}})
    assert u["alan"] == "kanca"


def test_zeminsiz_stilde_koyu_yazi_konturda_kaybolur():
    (u,) = sk.okunurluk(STIL["C"], {"kanca": {"renk": "#0B0D17", "zemin_renk": "#FFFFFF"}})
    assert u["alan"] == "kanca" and u["oneri"]["deger"] == "#FFFFFF"


def test_altyazi_rengi_ve_vurgu_yakinligi():
    us = sk.okunurluk(STIL["B"], {"altyazi": {"renk": "#000000"}})
    assert [u["alan"] for u in us] == ["altyazi"] and us[0]["oneri"]["ad"] == "yazi_altyazi_renk"
    (u,) = sk.okunurluk(STIL["B"], {"altyazi": {"vurgu_renk": "#FFFFFF"}})          # yazı da beyaz
    assert u["alan"] == "vurgu" and u["oneri"]["ad"] == "yazi_altyazi_vurgu_renk"
    assert sk.renk_farki(u["oneri"]["deger"], "#FFFFFF") >= sk.VURGU_FARK_EN_AZ
    assert sk.okunurluk(STIL["B"], {"altyazi": {"vurgu_renk": "#FFF8E0"}})[0]["alan"] == "vurgu"   # çok yakın
