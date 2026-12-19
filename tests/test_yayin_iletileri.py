"""Kullanıcıya giden ileti gerçek nedeni söyler: kilit/bozuk defter kota dolu diye, öğe eşleşmesi 'aynı video' diye anlatılmaz."""
import json

import pytest
import test_yayin_duzenle as t
from test_yayin_duzenle import kimlik_dosyasi  # noqa: F401
from panel import paylasim_kurallari as pk

KOTA_DOLU = "kotasından pay ayrılamadı"


def _duzenleme(sira, zaman, kimlik=t.VID):
    return {"durum": "tamam", "oge": t.OGE, "ad": "youtube", "dil": "tr", "sira": sira, "zaman": zaman,
            "yayin": {"islem": "guncelle", "yazildi": True, "kimlik": kimlik,
                      "onceki": {"baslik": "Eski"}, "sonraki": {"baslik": "Yeni"}}}


def test_ayni_video_kimligi_eslesirse_ileti_ayni_video_der():
    s = {"a" * 32: _duzenleme(1, "2026-12-16T09:00:00+00:00"), "b" * 32: _duzenleme(2, "2026-12-16T09:01:00+00:00")}
    assert "aynı videoya" in pk.yayin_geri_engeli(s, "a" * 32, t.VID, t.OGE)


def test_kimliksiz_oge_eslesmesi_ayni_video_demez_kisa_uzun_belirsizligini_soyler():
    sonra = {"durum": "elle_bak", "oge": t.OGE, "ad": "youtube", "dil": "tr", "sira": 2,
             "zaman": "2026-12-16T09:01:00+00:00"}           # çöken iş: video kimliği yazılamamış
    s = {"a" * 32: _duzenleme(1, "2026-12-16T09:00:00+00:00"), "b" * 32: sonra}
    ileti = pk.yayin_geri_engeli(s, "a" * 32, t.VID, t.OGE)
    assert ileti and "aynı videoya" not in ileti
    assert "kısa" in ileti and "uzun" in ileti and "Studio" in ileti


def test_bozuk_sira_iletisi_sirayi_soyler():
    s = {"a" * 32: _duzenleme(3, "2026-12-16T10:00:00+00:00"), "b" * 32: _duzenleme("5", "2026-12-16T09:00:00+00:00")}
    ileti = pk.yayin_geri_engeli(s, "a" * 32, t.VID, t.OGE)
    assert ileti and "sıra" in ileti and "sonra" not in ileti


class _DoluKilit:
    def __init__(self, yol):
        self.alindi = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_kota_kilidi_alinamazsa_kota_dolu_demez(kimlik_dosyasi, monkeypatch):
    import panel_komut as pc
    monkeypatch.setattr(pc, "Kilit", _DoluKilit)
    yt = t.SahteYT()
    durum, sonuc = t.calistir(t.komut(baslik="Yeni"), yt, kimlik_dosyasi)
    assert durum == "atlandi" and yt.put_sayisi == 0
    assert KOTA_DOLU not in sonuc["ileti"] and "kilit" in sonuc["ileti"].lower()


@pytest.mark.parametrize("bozuk", ["53", -1, None, True])
def test_bozuk_kota_kaydi_kota_dolu_demez(kimlik_dosyasi, bozuk):
    import panel_komut as pc
    import yayin_duzenle as yd
    gun = yd._kota_gunu(t.SIMDI).isoformat()
    yol = kimlik_dosyasi.parent / pc.SONUC_AD
    yol.write_text(json.dumps({"surum": 1, "sonuclar": {}, "yayin_kota": {gun: {"x": bozuk}}}), encoding="utf-8")
    once = yol.read_text(encoding="utf-8")
    yt = t.SahteYT()
    durum, sonuc = t.calistir(t.komut(baslik="Yeni"), yt, kimlik_dosyasi)
    assert durum in ("atlandi", "hata") and yt.put_sayisi == 0
    assert KOTA_DOLU not in sonuc["ileti"] and "bozuk" in sonuc["ileti"]
    assert yol.read_text(encoding="utf-8") == once


def test_kota_gercekten_doluysa_kota_iletisi_kalir(kimlik_dosyasi):
    import panel_komut as pc
    import yayin_duzenle as yd
    gun = yd._kota_gunu(t.SIMDI).isoformat()
    dolu = {str(n): yd.ISLEM_BEDELI for n in range(yd.KOTA_UST // yd.ISLEM_BEDELI)}
    (kimlik_dosyasi.parent / pc.SONUC_AD).write_text(json.dumps({"surum": 1, "sonuclar": {}, "yayin_kota": {gun: dolu}}),
                                                     encoding="utf-8")
    yt = t.SahteYT()
    durum, sonuc = t.calistir(t.komut(baslik="Yeni"), yt, kimlik_dosyasi)
    assert durum == "atlandi" and yt.put_sayisi == 0 and KOTA_DOLU in sonuc["ileti"]
