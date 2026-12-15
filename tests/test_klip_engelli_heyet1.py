"""Heyet-1 regressions outside the cut path: F4 (a blocked big model must not be swallowed as a generic error)
and F13 (YouTube VOD big-model mode gated off until it uses the VOD scan path).

Offline: every model call is a fake; no CLI, no network, no shared quota board.
"""
from __future__ import annotations

import pathlib
import sys
from unittest import mock

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import buyuk_model as bm  # noqa: E402
import klip_konusma as kk  # noqa: E402
import klip_oyun as ko  # noqa: E402
import klip_youtube as kyt  # noqa: E402
import yayin_klip as yk  # noqa: E402

ENGELLER = [bm.BuyukModelEngelli, bm.BuyukModelButceDoldu, bm.BuyukModelKilitMesgul]
CUMLELER = [{"bas": 90.0, "bit": 95.0, "metin": "Eray kendi bombasına basıp havaya uçuyor."},
            {"bas": 96.0, "bit": 101.0, "metin": "Takım arkadaşları gülmekten konuşamıyor."}]


def _engelli_model(tur):
    def model(_istem):
        raise tur("büyük model dolu", en_erken_sifirlama="2026-12-16 09:00")
    return model


def _patlak_model(_istem):
    raise RuntimeError("geçici ağ hatası")


# ---------------------------------------------------------------------------------------------------------------
# F4: BuyukModelEngelli / ButceDoldu / KilitMesgul are RuntimeError subclasses; generic handlers must not eat them.
# ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("tur", ENGELLER)
def test_f4_yargi_al_engelli_hatasini_yutmaz(tur):
    with pytest.raises(tur):
        kk.yargi_al(CUMLELER, _engelli_model(tur), cfg=dict(kk.AYAR))


def test_f4_yargi_al_siradan_hatada_eskisi_gibi_none_doner():
    assert kk.yargi_al(CUMLELER, _patlak_model, cfg=dict(kk.AYAR)) is None


@pytest.mark.parametrize("tur", ENGELLER)
@pytest.mark.parametrize("tarama", [False, True])
def test_f4_toplu_yargi_engelli_hatasini_yutmaz(tmp_path, tur, tarama):
    with pytest.raises(tur):
        kk.toplu_yargi([CUMLELER], _engelli_model(tur), tmp_path, dict(kk.AYAR), tarama)


def test_f4_toplu_yargi_siradan_hatada_eskisi_gibi_yargisiz_doner(tmp_path):
    assert kk.toplu_yargi([CUMLELER], _patlak_model, tmp_path, dict(kk.AYAR)) == [None]


@pytest.mark.parametrize("tur", ENGELLER)
def test_f4_canli_konusma_katmani_engelde_acik_kalmaz(tmp_path, tur):
    """Live path: ModelYolu calls Neon directly in big-model mode. A blocked Neon used to end as
    'dil modeli geçerli yargı veremedi' and the chat-only candidates went on (fail-open)."""
    vod = {"anahtar": "kick:v-canli", "platform": "kick", "yayinci": "Eray", "sure_sn": 1800}
    adaylar = [{"zirve_sn": 95, "klip_baslangic_sn": 80, "klip_bitis_sn": 120, "puan": 6.0}]
    ayar = {"konusma": True, "konusma_cihaz": "cpu", "ses_olay": False, "azami_klip": 3}
    with mock.patch.object(bm, "komixi_etkin_mi", return_value=True), \
         mock.patch.object(bm, "neon_metin",
                           side_effect=tur("büyük model dolu", en_erken_sifirlama="2026-12-16 09:00")) as neon:
        with pytest.raises(tur):
            kk.katman(vod, adaylar, tmp_path, ayar, "ffmpeg", None, canli=True,
                      dokumcu=lambda *a, **k: (list(CUMLELER), []))
    assert neon.call_count == 1


@pytest.mark.parametrize("tur", ENGELLER)
def test_f4_ses_yargisi_engelde_sablon_metne_dusmez(tmp_path, tur):
    kelimeler = [{"bas": i * 0.5, "bit": i * 0.5 + 0.4, "metin": (" " if i else "") + w}
                 for i, w in enumerate("Eray kendi bombasına basıp havaya uçuyor arkadaşlar".split())]
    dok = lambda ses, model, cihaz, hedef, kucuk=None: {"segmentler": [{"kelimeler": kelimeler}], "model": "sahte"}  # noqa: E731
    with pytest.raises(tur):
        ko.ses_yargisi([100.0, 130.0], "Eray", tmp_path / "a.wav", tmp_path, {}, model=_engelli_model(tur), dok=dok)


def test_f4_ses_yargisi_siradan_hatada_eskisi_gibi_hata_durumu(tmp_path):
    kelimeler = [{"bas": i * 0.5, "bit": i * 0.5 + 0.4, "metin": (" " if i else "") + w}
                 for i, w in enumerate("Eray kendi bombasına basıp havaya uçuyor arkadaşlar".split())]
    dok = lambda ses, model, cihaz, hedef, kucuk=None: {"segmentler": [{"kelimeler": kelimeler}], "model": "sahte"}  # noqa: E731
    s = ko.ses_yargisi([100.0, 130.0], "Eray", tmp_path / "a.wav", tmp_path, {}, model=_patlak_model, dok=dok)
    assert s["durum"] == "hata"


@pytest.mark.parametrize("tur", ENGELLER)
def test_f4_sosyal_aciklama_engelde_tamamlanamadi_diye_isaretlenmez(tur):
    klip = {"dokum_metni": "Eray kendi bombasına basıp havaya uçuyor."}
    ayar = {"konusma_sosyal_ayri": True, "konusma_kaynak_denetimi": True}

    class Yol:
        olcum: list = []

        def __init__(self, *a, **k):
            pass

        def __call__(self, _istem):
            raise tur("büyük model dolu", en_erken_sifirlama="2026-12-16 09:00")

    with mock.patch.object(yk.klip_konusma, "ModelYolu", Yol):
        with pytest.raises(tur):
            yk.sosyal_aciklama_uret({"yayinci": "Eray"}, klip, ayar)
    assert "sosyal_kaynak_denetimi" not in klip


def test_f4_sosyal_aciklama_siradan_hatada_eskisi_gibi():
    klip = {"dokum_metni": "Eray kendi bombasına basıp havaya uçuyor."}
    ayar = {"konusma_sosyal_ayri": True, "konusma_kaynak_denetimi": True}

    class Yol:
        olcum: list = []

        def __init__(self, *a, **k):
            pass

        def __call__(self, _istem):
            raise RuntimeError("geçici ağ hatası")

    with mock.patch.object(yk.klip_konusma, "ModelYolu", Yol):
        yk.sosyal_aciklama_uret({"yayinci": "Eray"}, klip, ayar)
    assert klip["sosyal_kaynak_denetimi"] == {"onay": False, "neden": "Sosyal metin denetimi tamamlanamadı."}


def _yt_vod():
    return {"platform": "youtube", "vod_id": "abcdefghijk", "anahtar": "youtube:abcdefghijk", "yayinci": "Eray",
            "kanal": "eray", "sure_sn": 1800, "tarih": "2026-12-15", "oyun": "CS2", "baslik": "CS2 yayını",
            "t0_epoch": 1700000000, "_youtube_bilgi": {"id": "abcdefghijk"}}


@pytest.mark.parametrize("tur", ENGELLER)
def test_f4_youtube_analizinde_engel_vodu_bekletir(tmp_path, tur):
    vayar = {**yk.AYAR_VARSAYILAN, "konusma": True}
    hata = tur("büyük model dolu", en_erken_sifirlama="2026-12-16 09:00")
    with mock.patch.object(yk, "vod_hazirla", side_effect=lambda *a, **k: (_yt_vod(), vayar)), \
         mock.patch.object(yk, "ffmpeg_bul", return_value="ffmpeg"), \
         mock.patch.object(yk.klip_youtube, "analiz", side_effect=hata):
        uretilen = yk.kes_komutu("youtube:abcdefghijk", tmp_path, {"ayar": vayar, "yayincilar": []})
    assert uretilen == []
    kayit = yk.durum_oku(tmp_path)["vod"]["youtube:abcdefghijk"]
    assert kayit["durum"] == "engelli_bekliyor"
    assert kayit["en_erken_sifirlama"] == "2026-12-16 09:00"
    assert not list((tmp_path / "analiz").glob("*.json")) if (tmp_path / "analiz").exists() else True


def test_f4_youtube_analizinde_siradan_hata_eskisi_gibi_klip_hatasi(tmp_path):
    vayar = {**yk.AYAR_VARSAYILAN, "konusma": True}
    with mock.patch.object(yk, "vod_hazirla", side_effect=lambda *a, **k: (_yt_vod(), vayar)), \
         mock.patch.object(yk, "ffmpeg_bul", return_value="ffmpeg"), \
         mock.patch.object(yk.klip_youtube, "analiz", side_effect=RuntimeError("indirme koptu")):
        with pytest.raises(yk.KlipHatasi, match="YouTube analiz: indirme koptu"):
            yk.kes_komutu("youtube:abcdefghijk", tmp_path, {"ayar": vayar, "yayincilar": []})


# ---------------------------------------------------------------------------------------------------------------
# F13 (documented fallback): YouTube VOD analysis is gated off in big-model mode until it uses the VOD scan path.
# ---------------------------------------------------------------------------------------------------------------

def _yt_satirlar():
    # 1800 s VOD, 1200 s windows with 60 s overlap -> two scan windows hold captions
    return [{"bas": float(a), "bit": float(a) + 4.0, "metin": f"cümle {a}"} for a in (10, 400, 1300)]


def test_f13_buyuk_model_modunda_youtube_vod_analizi_model_cagirmaz(tmp_path):
    vod = {k: v for k, v in _yt_vod().items() if k != "_youtube_bilgi"}
    yanit = {"veri": "{}", "saglayici": "gemini", "model": "gemini-4-neon", "onbellek": False}
    with mock.patch.object(bm, "komixi_etkin_mi", return_value=True), \
         mock.patch.object(bm, "neon_metin", return_value=yanit) as neon, \
         mock.patch.object(kyt, "cift_kaynak_engeli", return_value=None), \
         mock.patch.object(kyt, "altyazi_al", return_value=(_yt_satirlar(), "tr")) as altyazi, \
         mock.patch.object(kyt, "whisper_dokum", return_value=([], [])) as whisper:
        sonuc = kyt.analiz(vod, {"heatmap": None}, tmp_path, {"konusma": True}, "ffmpeg", None)
    assert neon.call_count == 0          # was: one Neon call (or more) per window
    assert altyazi.call_count == 0 and whisper.call_count == 0
    assert sonuc["klipler"] == []
    assert sonuc["konusma"]["durum"] == kyt.BUYUK_MODEL_VOD_DURUMU
    assert sonuc["konusma"]["neden"] == kyt.BUYUK_MODEL_VOD_KAPALI
    assert "neon_vod_tara" in kyt.BUYUK_MODEL_VOD_KAPALI


def test_f13_kucuk_model_modunda_youtube_analizi_eskisi_gibi_calisir(tmp_path):
    vod = {k: v for k, v in _yt_vod().items() if k != "_youtube_bilgi"}
    with mock.patch.object(bm, "komixi_etkin_mi", return_value=False), \
         mock.patch.object(kyt, "cift_kaynak_engeli", return_value=None), \
         mock.patch.object(kyt, "altyazi_al", return_value=(_yt_satirlar(), "tr")), \
         mock.patch.object(kyt.k, "ModelYolu", return_value=lambda istem: "{}"), \
         mock.patch.object(kyt.k, "toplu_yargi", side_effect=lambda p, *a, **k: [None] * len(p)) as yargi:
        sonuc = kyt.analiz(vod, {"heatmap": None}, tmp_path, {"konusma": True}, "ffmpeg", None)
    assert yargi.call_count == 2
    assert sonuc["konusma"]["durum"] != kyt.BUYUK_MODEL_VOD_DURUMU


def test_f13_kapali_vod_islenmis_ya_da_analiz_edilmis_sayilmaz(tmp_path):
    vayar = {**yk.AYAR_VARSAYILAN, "konusma": True}
    with mock.patch.object(bm, "komixi_etkin_mi", return_value=True), \
         mock.patch.object(yk, "vod_hazirla", side_effect=lambda *a, **k: (_yt_vod(), vayar)), \
         mock.patch.object(yk, "ffmpeg_bul", return_value="ffmpeg"), \
         mock.patch.object(kyt, "cift_kaynak_engeli", return_value=None), \
         mock.patch.object(kyt, "altyazi_al", return_value=([], None)), \
         mock.patch.object(kyt, "whisper_dokum", return_value=([], [])):
        with pytest.raises(yk.KlipHatasi, match="neon_vod_tara"):
            yk.kes_komutu("youtube:abcdefghijk", tmp_path, {"ayar": vayar, "yayincilar": []})
    assert "youtube:abcdefghijk" not in yk.durum_oku(tmp_path)["vod"]
    assert not [p for p in tmp_path.rglob("*.json") if p.name != "durum.json"]


def _yt_tarama():
    return {"yeni": [{"yayinci": "Eray", "anahtar": "youtube:abcdefghijk", "tarih": "2026-12-15", "baslik": "CS2"}],
            "atlanan_islenmis": [], "youtube_atlanan": [], "youtube_kanallar": ["eray"], "hata": []}


def test_f13_tarama_buyuk_model_modunda_youtube_vodunu_kuyruga_almaz(tmp_path):
    with mock.patch.object(bm, "komixi_etkin_mi", return_value=True), \
         mock.patch.object(yk.klip_youtube, "tara", return_value=_yt_tarama()):
        rapor = yk.tara({"yayincilar": []}, tmp_path)
    assert rapor["yeni"] == []                    # must not take a `--en-cok` slot away from Kick VODs
    assert rapor["desteksiz"] == [{"yayinci": "Eray", "platform": "youtube", "anahtar": "youtube:abcdefghijk",
                                   "neden": kyt.BUYUK_MODEL_VOD_KAPALI}]


def test_f13_tarama_kucuk_model_modunda_youtube_vodu_eskisi_gibi_yeni(tmp_path):
    with mock.patch.object(bm, "komixi_etkin_mi", return_value=False), \
         mock.patch.object(yk.klip_youtube, "tara", return_value=_yt_tarama()):
        rapor = yk.tara({"yayincilar": []}, tmp_path)
    assert [v["anahtar"] for v in rapor["yeni"]] == ["youtube:abcdefghijk"]
    assert rapor["desteksiz"] == []
