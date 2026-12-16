"""Uzun iş sürerken bilgisayarın boşta uykuya geçmemesi (süreç kapsamlı güç isteği)."""
from __future__ import annotations

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))

import uyanik_tut as ut  # noqa: E402


class SahteApi:
    def __init__(self, olustur_hata=False):
        self.olaylar = []
        self.olustur_hata = olustur_hata

    def olustur(self, neden):
        if self.olustur_hata:
            raise OSError("güç isteği açılamadı")
        self.olaylar.append(("olustur", neden))
        return 77

    def ayarla(self, h):
        self.olaylar.append(("ayarla", h))

    def temizle(self, h):
        self.olaylar.append(("temizle", h))

    def kapat(self, h):
        self.olaylar.append(("kapat", h))


def test_is_basinda_alinir_basarida_birakilir():
    api = SahteApi()
    with ut.uyanik("Komixi günlük klip üretimi", api=api):
        assert api.olaylar == [("olustur", "Komixi günlük klip üretimi"), ("ayarla", 77)]
    assert api.olaylar[-2:] == [("temizle", 77), ("kapat", 77)]


def test_hata_olsa_da_birakilir():
    api = SahteApi()
    with pytest.raises(ValueError):
        with ut.uyanik("panel işi", api=api):
            raise ValueError("iş patladı")
    assert api.olaylar[-2:] == [("temizle", 77), ("kapat", 77)]


def test_istek_acilamazsa_is_yine_calisir():
    api = SahteApi(olustur_hata=True)
    calisti = []
    with ut.uyanik("panel işi", api=api):
        calisti.append(1)
    assert calisti == [1] and api.olaylar == []


def test_windows_disinda_hicbir_sey_yapmaz(monkeypatch):
    monkeypatch.setattr(ut.sys, "platform", "linux")
    assert ut.varsayilan_api() is None
    with ut.uyanik("panel işi"):
        pass


@pytest.mark.skipif(sys.platform != "win32", reason="yalnız Windows")
def test_gercek_windows_api_acip_kapatir():
    api = ut.varsayilan_api()
    h = api.olustur("Komixi test")
    try:
        api.ayarla(h)
        api.temizle(h)
    finally:
        api.kapat(h)
