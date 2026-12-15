"""Unit tests for Komixi big-model integration (offline, zero external quota spent)."""
from __future__ import annotations

import json
import pathlib
import sys
from unittest import mock

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import buyuk_model as bm  # noqa: E402
import klip_juri as kj  # noqa: E402
import klip_konusma as kk  # noqa: E402
import klip_otomatik as kot  # noqa: E402
import klip_oyun as ko  # noqa: E402
import klip_yayin as ky  # noqa: E402


def _ornek_paket():
    return {
        "yayinci": "Eray",
        "oyun": "Counter-Strike 2",
        "klip_baslangic_sn": 100.0,
        "klip_bitis_sn": 130.0,
        "sure_sn": 30.0,
        "sohbet_puani": 70,
        "konusma_puani": 7,
        "baslik": "Eray kendi bombasına uçuyor",
        "dokum_metni": "Bak şimdi profesyonel atış geliyor. Abi kendi bombama öldüm ya.",
        "dokum_cumleleri": [
            {"bas": 100.5, "bit": 103.0, "metin": "Bak şimdi profesyonel atış geliyor."},
            {"bas": 112.0, "bit": 115.0, "metin": "Abi kendi bombama öldüm ya."},
        ],
    }


def _ornek_neon_ham(**ek):
    veri = {
        "oyun_karar": "evet",
        "oyun": None,
        "oyun_kanit": "CS2 HUD ve radar sağ üstte",
        "puan": 7.5,
        "komik_mi": True,
        "anlasilir": True,
        "gorsel_komedi": False,
        "gerekce": "Profesyonel atış iddiasından hemen sonra kendi bombasına ölüyor.",
        "alinti": "Abi kendi bombama öldüm ya.",
        "espri_sn": 12.0,
        "kurulum_alintisi": "Bak şimdi profesyonel atış geliyor.",
        "kurulum_sn": 0.5,
        "gorsel_olaylar": [{"sn": 11.5, "olay": "El bombası duvardan sekip geri geliyor"}],
        "onerilen_bas_kaydir_sn": 0.0,
        "onerilen_son_kaydir_sn": 0.0,
        "senkron_sorunu": False,
        "kadraj_sorunu": False,
        "sorunlar": [],
        "kisa_aciklama": "Eray kendi bombasına uçuyor",
        "baslik": "Eray profesyonel atış derken kendi bombasına öldü",
        "etiketler": ["Eray", "CS2", "Komixsi"],
    }
    veri.update(ek)
    return veri


def test_ayarlar_json_varsayilan_kapali_ve_instagram_off():
    ayar = json.loads((KOK / "sosyal" / "ayarlar.json").read_text(encoding="utf-8"))
    assert ayar["buyuk_model"]["komixi_etkin"] is False
    assert ayar["klip"]["instagram"] is False


def test_klip_juri_yasak_sadece_62_yasaklar_63_astra_izinli():
    assert kj.aile("codex/gpt-6.3-astra") == "gpt"
    assert kj.aile("gemini/gemini-4-neon") == "gemini"
    assert kj.aile("codex/gpt-6.2-astra") is None
    assert kj.aile("codex/gpt-6.2-sol") is None
    assert kj.buyuk_aile("codex/gpt-6.3-astra") == "gpt"
    assert kj.buyuk_aile("gemini/gemini-4-neon") == "gemini"
    for kucuk in ("nvidia/nemotron-3-ultra", "claude/claude-haiku-5-5", "codex/gpt-6.1-terra", "nvidia/kimi-k3.1-pro"):
        assert kj.buyuk_aile(kucuk) is None


def test_neon_klip_incele_birlesik_alanlari_esler(tmp_path):
    mp4 = tmp_path / "klip-01.mp4"
    mp4.write_bytes(b"mp4")
    paket = _ornek_paket()
    vod = {"yayinci": "Eray", "kisa_ad": "Eray", "oyun": "Counter-Strike 2"}

    def sahte_cagir(yol, istem, sema):
        return {"veri": _ornek_neon_ham(), "model": "gemini-4-neon", "sure_sn": 2.4, "onbellek": False}

    inc = ko.neon_klip_incele(mp4, vod, paket, cagir=sahte_cagir)
    assert inc["degraded_no_audio"] is False
    assert inc["oyun_dogrulama"]["oyun"] == "Counter-Strike 2"
    assert inc["oyun_dogrulama"]["kaynak"] == "neon-izle-onay"
    assert inc["kisa_aciklama"] == "Eray kendi bombasına uçuyor"
    assert inc["konusma_kaynak_denetimi"]["onay"] is True
    assert inc["sosyal_kaynak_denetimi"]["onay"] is True
    assert inc["juri_oyu"]["espri_sn"] == 112.0
    assert inc["juri_oyu"]["kurulum_sn"] == 100.5


def test_buyuk_model_juri_neon_ve_astra_medyan(tmp_path):
    mp4 = tmp_path / "k.mp4"
    mp4.write_bytes(b"mp4")
    paket = _ornek_paket()
    vod = {"yayinci": "Eray", "oyun": "Counter-Strike 2"}
    inc = ko.neon_klip_incele(
        mp4, vod, paket,
        cagir=lambda y, i, s: {"veri": _ornek_neon_ham(puan=8.0), "model": "gemini-4-neon", "sure_sn": 1.0, "onbellek": False},
    )
    paket["neon_inceleme"] = inc

    def sahte_astra(p, n_oy, a):
        return {
            "model": "codex/gpt-6.3-astra",
            "puan": 6.0,
            "alinti": "Abi kendi bombama öldüm ya.",
            "espri_sn": 112.0,
            "kurulum_alintisi": "Bak şimdi profesyonel atış geliyor.",
            "kurulum_sn": 100.5,
            "gerekce": "Komik zamanlama.",
        }

    sonuc = kj.buyuk_model_denetle(paket, mp4_yolu=mp4, ayar={"juri_min_puan": 4}, astra_fn=sahte_astra)
    assert sonuc["onay"] is True
    assert sonuc["puan"] == 7.0
    assert sonuc["aileler"] == ["gemini", "gpt"]
    assert sonuc.get("tek_buyuk_saglayici") is None


def test_buyuk_model_juri_astra_kopru_modu(tmp_path):
    mp4 = tmp_path / "k.mp4"
    mp4.write_bytes(b"mp4")
    paket = _ornek_paket()
    inc = ko.neon_klip_incele(
        mp4, paket, paket,
        cagir=lambda y, i, s: {"veri": _ornek_neon_ham(puan=7.0), "model": "gemini-4-neon", "sure_sn": 1.0, "onbellek": False},
    )
    paket["neon_inceleme"] = inc
    with mock.patch.object(bm, "saglayici_musait", return_value=False):
        sonuc = kj.buyuk_model_denetle(paket, mp4_yolu=mp4, ayar={"juri_min_puan": 4})
    assert sonuc["onay"] is True
    assert sonuc["tek_buyuk_saglayici"] is True
    assert sonuc["aileler"] == ["gemini"]


def test_degraded_no_audio_asla_otomatik_onaylanmaz(tmp_path):
    mp4 = tmp_path / "k.mp4"
    mp4.write_bytes(b"mp4")
    paket = _ornek_paket()
    inc = ko.astra_kolaj_incele(
        mp4, paket, paket,
        cagir=lambda y, i, s: {"veri": _ornek_neon_ham(puan=9.0), "model": "gpt-6.3-astra", "sure_sn": 1.0, "onbellek": False},
    )
    assert inc["degraded_no_audio"] is True
    paket["neon_inceleme"] = inc
    paket["degraded_no_audio"] = True

    sonuc = kj.buyuk_model_denetle(paket, mp4_yolu=mp4, ayar={"juri_min_puan": 4})
    assert sonuc["onay"] is False
    assert sonuc["gecici"] is True
    assert sonuc["neden"] == "degraded_no_audio"

    # Also verify klip_yayin.otomatik_sec never auto-uploads degraded_no_audio
    oge = {
        "id": "eray-klip-01",
        "tur": "klip",
        "yok_notu": "",
        "mp4": mp4,
        "goreli": "eray/klip-01.json",
        "yayinci": "Eray",
        "kufur": False,
        "platformlar": {"youtube": True},
        "metin": {"baslik": "Eray kendi bombasına uçuyor"},
        "paket": paket,
    }
    manifest = {"ogeler": {}}
    sosyal = {"klip": {"otomatik_gizli": True, "gizli_gunluk_en_fazla": 6, "juri_min_puan": 4}}
    secilen, notlar = ky.otomatik_sec([oge], manifest, sosyal, {}, "2026-12-15", {"ayar": {}})
    assert secilen == []
    assert any("degraded_no_audio" in n for n in notlar)
    assert manifest["ogeler"]["eray-klip-01"]["otomatik_red"]["gecici"] is True


def test_buyuk_model_engelli_gecici_red_verir(tmp_path):
    mp4 = tmp_path / "k.mp4"
    mp4.write_bytes(b"mp4")
    paket = _ornek_paket()

    def engelli_neon(*a, **k):
        raise bm.BuyukModelEngelli("kota dolu", en_erken_sifirlama="2026-12-16 09:00")

    sonuc = kj.buyuk_model_denetle(paket, mp4_yolu=mp4, ayar={"juri_min_puan": 4}, neon_fn=engelli_neon)
    assert sonuc["onay"] is False
    assert sonuc["gecici"] is True
    assert sonuc["neden"] == "buyuk_model_engelli"
    assert sonuc["en_erken_sifirlama"] == "2026-12-16 09:00"


def test_neon_vod_tara_dokum_ve_zirve_proxy_birlesir(tmp_path):
    vod = {"yayinci": "Eray", "sure_sn": 1800.0, "anahtar": "kick:v1", "hls": "https://example/x.m3u8"}
    sentences = [
        {"bas": 100.0, "bit": 104.0, "metin": "Bak şimdi profesyonel atış geliyor."},
        {"bas": 110.0, "bit": 114.0, "metin": "Abi kendi bombama öldüm ya."},
    ]
    adaylar = [{"zirve_sn": 500.0, "puan": 88.0, "klip_baslangic_sn": 480.0, "klip_bitis_sn": 520.0}]

    def sahte_metin(istem, sema):
        return {
            "model": "gemini-4-neon", "sure_sn": 1.2, "onbellek": False,
            "veri": {"anlar": [{
                "bas_sn": 98.0, "bit_sn": 122.0, "puan": 7.5, "anlasilir": True,
                "gorsel_komedi": False, "gerekce": "Bomba komedisi", "baslik": "Eray kendi bombasına öldü",
                "kisa_aciklama": "Eray kendi bombasına uçuyor",
            }]},
        }

    def sahte_izle(proxy_yol, istem, sema):
        return {
            "model": "gemini-4-neon", "sure_sn": 1.5, "onbellek": False,
            "veri": {"anlar": [{
                "bas_sn": 485.0, "bit_sn": 510.0, "puan": 8.0, "anlasilir": True,
                "gorsel_komedi": True, "gerekce": "Konuşmasız sandalye devrilmesi",
                "baslik": "Eray sessizce sandalyeden düştü", "kisa_aciklama": "Eray sandalyeden uçuyor",
            }]},
        }

    judged, rapor = kk.neon_vod_tara(
        vod, sentences, adaylar, tmp_path, {**kk.AYAR, "kisa_ad": "Eray"}, "ffmpeg",
        cagir_metin=sahte_metin, cagir_izle=sahte_izle,
    )
    assert len(judged) == 2
    assert any(a["gorsel_komedi"] for _, a in judged)
    assert {x["tur"] for x in rapor["olcum"]} == {"vod_dokum", "zirve_proxy"}


def test_model_yolu_buyuk_model_modunda_ucretsiz_model_kullanmaz(monkeypatch):
    monkeypatch.setenv("BUYUK_MODEL_KOMIXI", "1")
    yol = kk.ModelYolu({**kk.AYAR, "konusma_bulut": True}, rol="klipler")
    assert [s["ad"] for s in yol.specs] == ["gemini/gemini-4-neon", "codex/gpt-6.3-astra"]
    assert "büyük model etkin" in kot.kalite_ozeti()
