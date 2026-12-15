"""Unit tests for tools/gunluk_ozet.py (DA 1 daily Telegram summary)."""
from __future__ import annotations

import datetime
import pathlib
import sys
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))

import buyuk_model as bm  # noqa: E402
import gunluk_ozet as go  # noqa: E402


def _temel_ayar():
    return {
        "en_eski_gun": 5,
        "gunluk_en_fazla": {"instagram": 4, "instagram_reel": 3, "youtube": 4},
        "hesaplar": {"tr": {"instagram": True, "instagram_reel": True, "youtube": True}},
        "klip": {"youtube": True, "instagram": False},
        "buyuk_model": {"neon_gunluk_tavan": 90, "astra_gunluk_tavan": 60},
    }


def test_gunluk_ozet_dort_kanali_sayar_ve_alarm_verir(tmp_path):
    simdi = datetime.datetime(2026, 12, 15, 19, 30, tzinfo=go.IST_TZ)
    gonderilenler = {
        "eray-klip-01|klip|youtube|short": {
            "platform": "youtube", "sosyal_tur": "klip", "durum": "tamam",
            "gizli": True, "zaman": "2026-12-15T10:00:00+00:00",
        },
        "gta6-haber|tr|instagram|gorsel": {
            "platform": "instagram", "sosyal_tur": "haber", "durum": "tamam",
            "zaman": "2026-12-15T09:00:00+00:00",
        },
        # CTRL IG Reels = 0, CTRL YT Video/Shorts = 0 -> ALARM at 19:30!
    }
    klipler = {
        "ogeler": {
            "k2": {"tur": "klip", "kuyruk": {"zaman": "2026-12-15T08:00:00Z", "puan": 70}},
        }
    }
    videolar = {
        "videolar": {
            "haber-1": {"tr": {"uretildi": "2026-12-15T11:00:00+03:00", "instagram": "", "youtube": ""}},
        }
    }
    icerik = {"haberler": [{"id": "haber-2", "tarih": "2026-12-15"}]}

    ozet = go.ozet_hesapla(
        simdi=simdi,
        alarm_saat=18,
        veri_dizin=tmp_path,
        gonderilenler=gonderilenler,
        klipler=klipler,
        videolar=videolar,
        icerik=icerik,
        ayarlar=_temel_ayar(),
    )
    kanallar = {k["ad"]: k for k in ozet["kanallar"]}
    assert kanallar["Komixi YT Shorts"]["paylasilan"] == 1
    assert kanallar["Komixi YT Shorts"]["bekleyen"] == 1
    assert kanallar["CTRL IG Kartlar"]["paylasilan"] == 1
    assert kanallar["CTRL IG Kartlar"]["bekleyen"] == 1
    assert kanallar["CTRL IG Reels"]["paylasilan"] == 0
    assert kanallar["CTRL IG Reels"]["bekleyen"] == 1
    assert kanallar["CTRL YT Video/Shorts"]["paylasilan"] == 0
    assert ozet["alarm_var"] is True
    assert set(ozet["alarmlar"]) == {"CTRL IG Reels", "CTRL YT Video/Shorts"}

    metin = go.ozet_metni(ozet)
    assert "ALARM" in metin
    assert "Komixi YT Shorts" in metin
    assert "Büyük model bütçe: Neon 0/90" in metin


def test_engelli_ve_degraded_no_audio_ozette_gorunur(tmp_path):
    simdi = datetime.datetime(2026, 12, 15, 14, 0, tzinfo=go.IST_TZ)
    bm.engelli_kaydet("komixi_klip_incele", "Neon+Astra kota dolu",
                      en_erken_sifirlama="2026-12-16 09:00", veri_dizin=tmp_path, simdi=simdi.timestamp())
    ozet = go.ozet_hesapla(
        simdi=simdi,
        alarm_saat=18,
        veri_dizin=tmp_path,
        gonderilenler={},
        klipler={"ogeler": {}},
        videolar={"videolar": {}},
        icerik={"haberler": []},
        ayarlar=_temel_ayar(),
    )
    assert ozet["alarm_var"] is False  # 14:00 < 18:00
    metin = go.ozet_metni(ozet)
    assert "2026-12-16 09:00" in metin
    assert "engelli" in metin.lower()


def test_kuru_mod_telegram_gondermez(capsys):
    with mock.patch("klip_yayin.telegram_gonder") as mock_tg:
        rc = go.main(["--kuru"])
    assert rc == 0
    mock_tg.assert_not_called()
    out = capsys.readouterr().out
    assert "Komixi YT Shorts" in out
    assert "CTRL IG Kartlar" in out
