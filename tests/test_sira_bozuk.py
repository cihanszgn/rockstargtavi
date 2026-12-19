"""Bozuk `sira` (None, "5", True, eksi, kesirli) uzlaştırmayı durdurmaz, diğer kayıtları korur, geri almayı açmaz."""
import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import defter_gonder as dg  # noqa: E402
from panel import paylasim_kurallari as pk  # noqa: E402

BOZUK = [None, "5", True, -1, 2.5, [3]]
VID, OGE = "vid12345678", "oyun-yama-1"


@pytest.mark.parametrize("bozuk", BOZUK)
def test_yedekteki_bozuk_sira_uzlastirmayi_durdurmaz_digerlerini_tasir(bozuk):
    ana = {"sonuclar": {"a" * 32: {"sira": 1, "durum": "tamam"}}, "son_sira": 1}
    yedek = {"son_sira": bozuk, "sonuclar": {"b" * 32: {"sira": bozuk, "durum": "tamam"},
                                             "c" * 32: {"sira": 3, "durum": "tamam"},
                                             "d" * 32: "bozuk-kayit"},
             "yayin_kota": {"2026-12-16": {"e": 53}, "2026-12-17": "bozuk"}}
    assert dg.sonuc_birlestir(ana, yedek)
    assert set(ana["sonuclar"]) == {"a" * 32, "b" * 32, "c" * 32, "d" * 32}
    assert ana["sonuclar"]["b" * 32]["sira"] == bozuk          # kayıt olduğu gibi taşınır, düzeltilmez
    assert type(ana["son_sira"]) is int and ana["son_sira"] == 3
    assert ana["yayin_kota"]["2026-12-16"] == {"e": 53}


@pytest.mark.parametrize("bozuk", BOZUK)
def test_anadaki_bozuk_son_sira_gecerli_sayiyla_degisir(bozuk):
    ana = {"sonuclar": {"a" * 32: {"sira": 7, "durum": "tamam"}}, "son_sira": bozuk}
    yedek = {"son_sira": 2, "sonuclar": {"c" * 32: {"sira": 2, "durum": "tamam"}}}
    dg.sonuc_birlestir(ana, yedek)
    assert type(ana["son_sira"]) is int and ana["son_sira"] == 7
    assert set(ana["sonuclar"]) == {"a" * 32, "c" * 32}


def _duzenleme(sira, zaman):
    return {"durum": "tamam", "oge": OGE, "ad": "youtube", "dil": "tr", "sira": sira, "zaman": zaman,
            "yayin": {"islem": "guncelle", "yazildi": True, "kimlik": VID,
                      "onceki": {"baslik": "Eski"}, "sonraki": {"baslik": "Yeni"}}}


@pytest.mark.parametrize("bozuk", BOZUK)
def test_sonraki_islemin_bozuk_sirasi_geri_almayi_acmaz(bozuk):
    # Sonraki işlemin zamanı daha eski görünse bile sırası okunamıyorsa düzen bilinmez: geri alma kapalı kalır.
    hedef = "a" * 32
    sonuclar = {hedef: _duzenleme(3, "2026-12-16T10:00:00+00:00"),
                "b" * 32: _duzenleme(bozuk, "2026-12-16T09:00:00+00:00")}
    assert pk.yayin_geri_engeli(sonuclar, hedef, VID, OGE) is not None
    sonuclar.pop("b" * 32)
    assert pk.yayin_geri_engeli(sonuclar, hedef, VID, OGE) is None   # tek başına geri alınabilir


@pytest.mark.parametrize("bozuk", BOZUK)
def test_panel_komut_bozuk_son_sira_ile_durmaz_yeni_sira_gecerli(tmp_path, bozuk):
    import panel_komut as pc
    import test_yayin_duzenle as t
    k = t.komut(kid="f" * 32, baslik="Yeni")
    (tmp_path / pc.SONUC_AD).write_text(json.dumps({"son_sira": bozuk, "sonuclar": {
        "a" * 32: {"sira": 4, "durum": "tamam", "zaman": t.SIMDI.isoformat()},
        "b" * 32: {"sira": bozuk, "durum": "tamam", "zaman": t.SIMDI.isoformat()},
        "c" * 32: "bozuk-kayit"}}), encoding="utf-8")
    (tmp_path / pc.KOMUT_AD).write_text(json.dumps({"surum": 1, "komutlar": [k]}), encoding="utf-8")
    pc.komutlari_isle(tmp_path, t.SIMDI, lambda _k: ("tamam", "ok"), dry_run=False, cikti=lambda *_: None)
    belge = json.loads((tmp_path / pc.SONUC_AD).read_text(encoding="utf-8"))
    assert belge["sonuclar"]["f" * 32]["sira"] == 5
    assert {"a" * 32, "b" * 32, "c" * 32} <= set(belge["sonuclar"])
    assert type(belge["son_sira"]) is int and belge["son_sira"] == 5


def test_bozuk_hedef_kaydinda_iptal_durmaz_gonderilmedi_demez(tmp_path):
    import panel_komut as pc
    import test_yayin_duzenle as t
    iptal = {"id": "9" * 32, "tur": "komixi_iptal", "hedef": "c" * 32, "oge": "o", "dil": "tr", "ad": "youtube",
             "olusturma": t.SIMDI.isoformat(), "son": (t.SIMDI + timedelta(hours=6)).isoformat(), "kim": "cio"}
    (tmp_path / pc.SONUC_AD).write_text(json.dumps({"sonuclar": {"c" * 32: "bozuk-kayit"}}), encoding="utf-8")
    (tmp_path / pc.KOMUT_AD).write_text(json.dumps({"surum": 1, "komutlar": [iptal]}), encoding="utf-8")
    pc.komutlari_isle(tmp_path, t.SIMDI, lambda _k: ("tamam", "ok"), dry_run=False, cikti=lambda *_: None)
    s = json.loads((tmp_path / pc.SONUC_AD).read_text(encoding="utf-8"))["sonuclar"]
    assert s["c" * 32] == "bozuk-kayit"
    if "9" * 32 in s:
        assert "klip gönderilmedi" not in s["9" * 32]["ayrinti"] and s["9" * 32]["durum"] != "tamam"
