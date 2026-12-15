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
    """DA item 1: Astra unavailable -> requires fresh-context 2nd Neon pass with different prompt seed."""
    mp4 = tmp_path / "k.mp4"
    mp4.write_bytes(b"mp4")
    paket = _ornek_paket()
    inc = ko.neon_klip_incele(
        mp4, paket, paket,
        cagir=lambda y, i, s: {"veri": _ornek_neon_ham(puan=7.0), "model": "gemini-4-neon", "sure_sn": 1.0, "onbellek": False},
    )
    paket["neon_inceleme"] = inc
    tohumlar = []

    def sahte_ikinci_neon(p, n_oy, a, tohum):
        tohumlar.append(tohum)
        return {
            "model": "gemini/gemini-4-neon",
            "puan": 6.0,
            "onay": True,
            "alinti": "Abi kendi bombama öldüm ya.",
            "espri_sn": 112.0,
            "kurulum_alintisi": "Bak şimdi profesyonel atış geliyor.",
            "kurulum_sn": 100.5,
            "gerekce": "Bağımsız ikinci geçiş onayı.",
        }

    with mock.patch.object(bm, "saglayici_musait", return_value=False):
        sonuc = kj.buyuk_model_denetle(
            paket, mp4_yolu=mp4, ayar={"juri_min_puan": 4}, neon_ikinci_fn=sahte_ikinci_neon,
        )
    assert sonuc["onay"] is True
    assert sonuc["tek_buyuk_saglayici"] is True
    assert sonuc["kopru_ikinci_gecis"] is True
    assert sonuc["gecerli_oy"] == 2
    assert sonuc["puan"] == 6.5
    assert sonuc["aileler"] == ["gemini"]
    assert len(tohumlar) == 1 and tohumlar[0]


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
        # DA item 6: prompt MUST ask for PROXY-RELATIVE seconds; p_bas=440.0 added in code -> 485..510
        assert "PROXY-RELATIVE" in istem
        return {
            "model": "gemini-4-neon", "sure_sn": 1.5, "onbellek": False,
            "veri": {"anlar": [{
                "bas_sn": 45.0, "bit_sn": 70.0, "puan": 8.0, "anlasilir": True,
                "gorsel_komedi": True, "gerekce": "Konuşmasız sandalye devrilmesi",
                "baslik": "Eray sessizce sandalyeden düştü", "kisa_aciklama": "Eray sandalyeden uçuyor",
            }]},
        }

    judged, rapor = kk.neon_vod_tara(
        vod, sentences, adaylar, tmp_path, {**kk.AYAR, "kisa_ad": "Eray"}, "ffmpeg",
        cagir_metin=sahte_metin, cagir_izle=sahte_izle,
    )
    assert len(judged) == 2
    gorsel_aday = next(a for _, a in judged if a["gorsel_komedi"])
    assert gorsel_aday["bas_sn"] == 485.0 and gorsel_aday["bit_sn"] == 510.0
    assert {x["tur"] for x in rapor["olcum"]} == {"vod_dokum", "zirve_proxy"}


def test_model_yolu_buyuk_model_modunda_ucretsiz_model_kullanmaz(monkeypatch):
    monkeypatch.setenv("BUYUK_MODEL_KOMIXI", "1")
    yol = kk.ModelYolu({**kk.AYAR, "konusma_bulut": True}, rol="klipler")
    assert [s["ad"] for s in yol.specs] == ["gemini/gemini-4-neon", "codex/gpt-6.3-astra"]
    assert "büyük model etkin" in kot.kalite_ozeti()


def test_da1_kopru_gecersiz_ikinci_gecis_tek_oyla_onaylamaz(tmp_path):
    """DA item 1: single Neon vote NEVER approves when 2nd fresh-context Neon pass fails oy_dogrula."""
    mp4 = tmp_path / "k.mp4"
    mp4.write_bytes(b"mp4")
    paket = _ornek_paket()
    paket["neon_inceleme"] = ko.neon_klip_incele(
        mp4, paket, paket,
        cagir=lambda y, i, s: {"veri": _ornek_neon_ham(puan=8.0), "model": "gemini-4-neon", "sure_sn": 1.0, "onbellek": False},
    )

    def sahte_uydurma_ikinci(p, n_oy, a, tohum):
        return {
            "model": "gemini/gemini-4-neon",
            "puan": 9.0,
            "onay": True,
            "alinti": "Dökümde hiç olmayan uydurma cümle",
            "espri_sn": 112.0,
            "kurulum_alintisi": "Başka uydurma kurulum",
            "kurulum_sn": 100.5,
            "gerekce": "Uydurma.",
        }

    with mock.patch.object(bm, "saglayici_musait", return_value=False):
        sonuc = kj.buyuk_model_denetle(
            paket, mp4_yolu=mp4, ayar={"juri_min_puan": 4}, neon_ikinci_fn=sahte_uydurma_ikinci,
        )
    assert sonuc["onay"] is False
    assert sonuc["gecerli_oy"] == 1
    assert sonuc["neden"] == "juri_yetersiz"


def test_da2_neon_kirpma_kurulumu_kesmez_ve_oy_dogrula_yeniden_kosar():
    """DA item 2: onerilen_bas_kaydir_sn is clamped to <= kurulum_goreli_sn - 1.5 and re-checked with oy_dogrula."""
    import yayin_klip as yk

    # Case A: setup at +6.0s (abs 106.0), Neon requests +10.0s -> clamped to 4.5s (104.5), setup at +1.5s passes oy_dogrula!
    klip_a = {
        "klip_baslangic_sn": 100.0,
        "klip_bitis_sn": 135.0,
        "sure_sn": 35.0,
        "dokum_cumleleri": [
            {"bas": 106.0, "bit": 108.5, "metin": "Bak şimdi profesyonel atış geliyor."},
            {"bas": 118.0, "bit": 121.0, "metin": "Abi kendi bombama öldüm ya."},
        ],
    }
    inc_a = ko._inceleme_paketi_kur(
        _ornek_neon_ham(kurulum_sn=6.0, espri_sn=18.0, onerilen_bas_kaydir_sn=10.0),
        {"oyun": "Counter-Strike 2"}, klip_a, None,
        model_adi="gemini/gemini-4-neon", sure_sn=35.0, cagri_sure_sn=1.0, onbellek=False,
    )
    yeni_bas, yeni_sure, rapor_a = yk._neon_kirpma_uygula(klip_a, inc_a, 100.0, 35.0, 1800.0, {"juri_min_puan": 4})
    assert rapor_a["uygulandi"] is True
    assert yeni_bas == 104.5  # clamped to 100.0 + (6.0 - 1.5)
    assert yeni_bas <= 106.0  # setup preserved!
    assert rapor_a["dogrulama"]["kanitli"] is True

    # Case B: setup at +0.5s, Neon requests +8.0s -> clamped to 0.0 -> trim dropped!
    klip_b = _ornek_paket()
    inc_b = ko._inceleme_paketi_kur(
        _ornek_neon_ham(kurulum_sn=0.5, espri_sn=12.0, onerilen_bas_kaydir_sn=8.0),
        {"oyun": "Counter-Strike 2"}, klip_b, None,
        model_adi="gemini/gemini-4-neon", sure_sn=30.0, cagri_sure_sn=1.0, onbellek=False,
    )
    bas_b, sure_b, rapor_b = yk._neon_kirpma_uygula(klip_b, inc_b, 100.0, 30.0, 1800.0, {"juri_min_puan": 4})
    assert rapor_b["uygulandi"] is False
    assert bas_b == 100.0 and sure_b == 30.0


def test_da3_gorsel_komedi_konusma_yakininda_bypass_edemez():
    """DA item 3: visual path only accepted when no speech within +-2s; logs kanit_turu='gorsel'."""
    paket = _ornek_paket()  # speech at [100.5-103.0] and [112.0-115.0], clip [100.0-130.0]

    # Bad quote + gorsel_komedi=True with event at sn=13.0 (abs 113.0, inside speech!) -> REJECTED
    oy_bypass = {
        "model": "gemini/gemini-4-neon",
        "puan": 8.0,
        "alinti": "Uydurma söz",
        "espri_sn": 113.0,
        "kurulum_alintisi": "Uydurma kurulum",
        "kurulum_sn": 100.5,
        "gorsel_komedi": True,
        "gorsel_olaylar": [{"sn": 13.0, "olay": "Komik bakış"}],
    }
    res_bad = kj._neon_oy_dogrula(oy_bypass, paket, 4.0)
    assert res_bad["kanitli"] is False
    assert res_bad["onay"] is False

    # Same bad quote, but visual event at sn=25.0 (abs 125.0, >2s away from all speech) -> ACCEPTED as gorsel
    oy_sessiz = {**oy_bypass, "gorsel_olaylar": [{"sn": 25.0, "olay": "Sessizce sandalyeden düşüyor"}]}
    res_ok = kj._neon_oy_dogrula(oy_sessiz, paket, 4.0)
    assert res_ok["kanitli"] is True
    assert res_ok["onay"] is True
    assert res_ok["kanit_turu"] == "gorsel"


def test_da4_canli_turda_neon_vod_tara_atlanir(tmp_path):
    """DA item 4: neon_vod_tara is skipped on live rounds (canli=True)."""
    vod = {"yayinci": "Eray", "sure_sn": 1800.0, "anahtar": "kick:v1", "hls": "https://example/x.m3u8"}
    sentences = [{"bas": 100.0, "bit": 104.0, "metin": "Bak şimdi."}]
    adaylar = [{"zirve_sn": 102.0, "puan": 80.0, "klip_baslangic_sn": 90.0, "klip_bitis_sn": 120.0}]
    cagrilar = []

    judged, rapor = kk.neon_vod_tara(
        vod, sentences, adaylar, tmp_path, {**kk.AYAR, "kisa_ad": "Eray"}, "ffmpeg",
        canli=True,
        cagir_metin=lambda *a: cagrilar.append("metin"),
        cagir_izle=lambda *a: cagrilar.append("izle"),
    )
    assert judged == []
    assert cagrilar == []
    assert rapor.get("atlandi") == "canli_tur"


def test_da6_zirve_proxy_ofseti_kodda_ekler_ve_disi_ile_konusmasiz_adayi_eler():
    """DA item 6: proxy-relative + p_bas in code; reject outside [p_bas, p_bit]; drop speech without transcript."""
    sentences = [
        {"bas": 100.0, "bit": 104.0, "metin": "Bak şimdi profesyonel atış geliyor."},
        {"bas": 110.0, "bit": 114.0, "metin": "Abi kendi bombama öldüm ya."},
    ]
    cfg = {**kk.AYAR, "kisa_ad": "Eray"}

    # Proxy window [440, 560]:
    # 1) proxy-relative 20..45 -> 460..485 (visual) -> KEPT
    # 2) out-of-window / accidental absolute 480..510 (+440 = 920..950) -> REJECTED (never clamped to start!)
    # 3) negative / out-of-range -10..15 -> REJECTED
    proxy_anlar = [
        {"bas_sn": 20.0, "bit_sn": 45.0, "puan": 7.5, "anlasilir": True, "gorsel_komedi": True,
         "gerekce": "Komik düşüş", "baslik": "Eray sandalyeden düştü"},
        {"bas_sn": 480.0, "bit_sn": 510.0, "puan": 8.0, "anlasilir": True, "gorsel_komedi": True,
         "gerekce": "Mutlak verilmiş", "baslik": "Yanlış mutlak saniye"},
        {"bas_sn": -10.0, "bit_sn": 15.0, "puan": 8.0, "anlasilir": True, "gorsel_komedi": True,
         "gerekce": "Negatif", "baslik": "Negatif başlangıç"},
    ]
    res_p = kk._neon_vod_cevaplari_cevir(
        proxy_anlar, 1800.0, cfg, "neon_zirve_proxy",
        ofset_sn=440.0, pencere_aralik=(440.0, 560.0), cumleler=sentences,
    )
    assert len(res_p) == 1
    assert res_p[0][1]["bas_sn"] == 460.0 and res_p[0][1]["bit_sn"] == 485.0

    # Speech VOD scan: candidate at 700..725 has NO transcript sentence -> DROPPED; 98..120 -> KEPT
    vod_anlar = [
        {"bas_sn": 700.0, "bit_sn": 725.0, "puan": 8.0, "anlasilir": True, "gorsel_komedi": False,
         "gerekce": "Hayali konuşma", "baslik": "Dökümsüz hayali an"},
        {"bas_sn": 98.0, "bit_sn": 120.0, "puan": 7.0, "anlasilir": True, "gorsel_komedi": False,
         "gerekce": "Gerçek konuşma", "baslik": "Eray kendi bombasına öldü"},
    ]
    res_v = kk._neon_vod_cevaplari_cevir(
        vod_anlar, 1800.0, cfg, "neon_vod",
        ofset_sn=0.0, pencere_aralik=(0.0, 1800.0), cumleler=sentences,
    )
    assert len(res_v) == 1
    assert res_v[0][1]["bas_sn"] == 98.0


def test_da8_buyuk_model_engelli_vod_isaretler_ve_sifirlama_sonrasi_yeniden_dener(tmp_path):
    """DA item 8: BuyukModelEngelli marks VOD engelli_bekliyor with reset time and retries after reset."""
    import datetime
    import yayin_klip as yk

    vod = {"anahtar": "kick:vod123", "yayinci": "Eray"}
    exc = bm.BuyukModelEngelli("Neon+Astra dolu", en_erken_sifirlama="2026-12-16 09:00")
    yk.vod_engelli_isaretle(tmp_path, vod, exc)

    durum = yk.durum_oku(tmp_path)
    rec = durum["vod"]["kick:vod123"]
    assert rec["durum"] == "engelli_bekliyor"
    assert rec["en_erken_sifirlama"] == "2026-12-16 09:00"

    once = datetime.datetime(2026, 12, 15, 20, 0).timestamp()
    sonra = datetime.datetime(2026, 12, 16, 9, 5).timestamp()
    assert yk.engelli_bekliyor_mu(durum, "kick:vod123", simdi=once) is True
    assert yk.engelli_bekliyor_mu(durum, "kick:vod123", simdi=sonra) is False


def test_da9_mutlak_sn_her_zaman_bas_ekler():
    """DA item 9: _mutlak_sn always adds bas (never confuses relative 15s with absolute on bas=10..45)."""
    klip = {"klip_baslangic_sn": 10.0, "klip_bitis_sn": 45.0, "sure_sn": 35.0}
    inc = ko._inceleme_paketi_kur(
        _ornek_neon_ham(kurulum_sn=12.0, espri_sn=15.0),
        {"oyun": "Counter-Strike 2"}, klip, None,
        model_adi="gemini/gemini-4-neon", sure_sn=35.0, cagri_sure_sn=1.0, onbellek=False,
    )
    assert inc["juri_oyu"]["kurulum_sn"] == 22.0
    assert inc["juri_oyu"]["espri_sn"] == 25.0


def test_da11_astra_ikinci_goruse_alti_kare_kolaj_gider(tmp_path):
    """DA item 11: Astra 2nd opinion receives the 6-frame collage via images=."""
    mp4 = tmp_path / "k.mp4"
    mp4.write_bytes(b"mp4")
    paket = _ornek_paket()
    paket["neon_inceleme"] = ko.neon_klip_incele(
        mp4, paket, paket,
        cagir=lambda y, i, s: {"veri": _ornek_neon_ham(puan=8.0), "model": "gemini-4-neon", "sure_sn": 1.0, "onbellek": False},
    )
    gelen_images = []

    def sahte_kolaj(mp4_y, hedef_y, sure_s, **kw):
        pathlib.Path(hedef_y).write_bytes(b"jpg6")
        return pathlib.Path(hedef_y)

    def sahte_astra_yaz(prompt, images=None, schema=None, **kw):
        gelen_images.append(list(images or []))
        return {
            "model": bm.ASTRA_MODEL,
            "sure_sn": 1.1,
            "veri": {
                "puan": 7.0,
                "onay": True,
                "alinti": "Abi kendi bombama öldüm ya.",
                "espri_sn": 112.0,
                "kurulum_alintisi": "Bak şimdi profesyonel atış geliyor.",
                "kurulum_sn": 100.5,
                "gerekce": "Kolaj ve döküm tutarlı.",
            },
        }

    with mock.patch.object(bm, "saglayici_musait", return_value=True), \
         mock.patch.object(ko, "kolaj_olustur", side_effect=sahte_kolaj), \
         mock.patch.object(bm, "astra_yaz", side_effect=sahte_astra_yaz):
        sonuc = kj.buyuk_model_denetle(paket, mp4_yolu=mp4, ayar={"juri_min_puan": 4})

    assert sonuc["onay"] is True
    assert len(gelen_images) == 1 and len(gelen_images[0]) == 1
    assert gelen_images[0][0].name == "kolaj6.jpg"


def test_da4_katman_canli_turda_neon_vod_tara_cagirmaz(tmp_path):
    """DA item 4: katman(canli=True) skips neon_vod_tara even when buyuk_model_etkin=True."""
    vod = {"yayinci": "Eray", "sure_sn": 600.0, "anahtar": "kick:live1", "hls": "https://example/live.m3u8"}
    adaylar = [{"zirve_sn": 100.0, "puan": 80.0, "klip_baslangic_sn": 80.0, "klip_bitis_sn": 120.0}]
    cumleler = [{"bas": 82.0, "bit": 115.0, "metin": "Bak şimdi profesyonel atış geliyor, kendi bombama öldüm."}]

    def sahte_dokumcu(*a, **k):
        return cumleler, []

    class SahteModelYolu:
        def __init__(self, *a, **k):
            self.olcum = []
            self.specs = []
        def __call__(self, *a, **k):
            return json.dumps({
                "puan": 7, "anlasilir": True, "bas_id": 0, "bit_id": 0, "kufurlu": False,
                "gerekce": "Komik", "baslik": "Eray kendi bombasına öldü",
                "kisa_aciklama": "Eray kendi bombasına uçuyor",
            })

    with mock.patch.object(kk, "neon_vod_tara", side_effect=AssertionError("canli turda cagrilmamali")), \
         mock.patch.object(kk, "ModelYolu", SahteModelYolu):
        cfg = {**kk.AYAR, "azami_klip": 3, "konusma": True, "buyuk_model_etkin": True,
               "konusma_kaynak_denetimi": False, "konusma_toplu": False, "ses_olay": False}
        secilen, rapor = kk.katman(vod, adaylar, tmp_path, cfg, "ffmpeg", lambda u: "",
                                   canli=True, dokumcu=sahte_dokumcu)
    assert rapor.get("buyuk_model_vod") is None
    assert len(secilen) >= 1


def test_da8_analiz_ve_kes_buyuk_model_engelli_yakalar(tmp_path):
    """DA item 8: analiz_komutu and kes_komutu catch BuyukModelEngelli and record engelli_bekliyor."""
    import yayin_klip as yk

    vod = {
        "platform": "kick", "vod_id": "v-engelli", "anahtar": "kick:v-engelli",
        "yayinci": "Eray", "kanal": "eray", "sure_sn": 1800, "tarih": "2026-12-15",
        "oyun": "CS2", "kategoriler": ["CS2"], "baslik": "CS2 yayini", "t0_epoch": 1700000000,
    }
    vayar = {**yk.AYAR_VARSAYILAN, "konusma": True, "yontem": "sinyal"}

    with mock.patch.object(yk, "vod_hazirla", return_value=(vod, vayar)), \
         mock.patch.object(yk, "sohbet_al", return_value=[]), \
         mock.patch.object(yk, "analiz_et", return_value={"vod": vod, "klipler": []}), \
         mock.patch.object(yk, "ffmpeg_bul", return_value="ffmpeg"), \
         mock.patch.object(kk, "katman", side_effect=bm.BuyukModelEngelli("kota dolu", en_erken_sifirlama="2026-12-16 09:00")):
        uretilen = yk.kes_komutu("kick:v-engelli", tmp_path, {"ayar": vayar, "yayincilar": []})

    assert uretilen == []
    durum = yk.durum_oku(tmp_path)
    rec = durum["vod"]["kick:v-engelli"]
    assert rec["durum"] == "engelli_bekliyor"
    assert rec["en_erken_sifirlama"] == "2026-12-16 09:00"




# ---------------------------------------------------------------------------------------------------------------
# DA-b round 2 regressions (R1, S1, S3)
# ---------------------------------------------------------------------------------------------------------------
def _kopru_paketi(tmp_path, ilk_puan):
    mp4 = tmp_path / "k.mp4"
    mp4.write_bytes(b"mp4")
    paket = _ornek_paket()
    paket["neon_inceleme"] = ko.neon_klip_incele(
        mp4, paket, paket,
        cagir=lambda y, i, s: {"veri": _ornek_neon_ham(puan=ilk_puan), "model": "gemini-4-neon",
                               "sure_sn": 1.0, "onbellek": False},
    )
    return mp4, paket


def _gecerli_ikinci_oy(puan):
    return {
        "model": "gemini/gemini-4-neon",
        "puan": puan,
        "onay": puan >= 4,
        "alinti": "Abi kendi bombama öldüm ya.",
        "espri_sn": 112.0,
        "kurulum_alintisi": "Bak şimdi profesyonel atış geliyor.",
        "kurulum_sn": 100.5,
        "gerekce": "Bağımsız ikinci geçiş.",
    }


@pytest.mark.parametrize("ilk,ikinci", [(9.0, 0.0), (8.0, 1.0), (6.0, 3.0)])
def test_dab_r1_kopru_ikinci_gecis_kendi_onayi_olmadan_medyan_onaylamaz(tmp_path, ilk, ikinci):
    """R1 / owner decision 4: median 4.5 >= threshold 4, but the 2nd Neon pass itself rejects -> no approval."""
    mp4, paket = _kopru_paketi(tmp_path, ilk)
    with mock.patch.object(bm, "saglayici_musait", return_value=False):
        sonuc = kj.buyuk_model_denetle(
            paket, mp4_yolu=mp4, ayar={"juri_min_puan": 4},
            neon_ikinci_fn=lambda p, n, a, t: _gecerli_ikinci_oy(ikinci),
        )
    assert sonuc["gecerli_oy"] == 2
    assert sonuc["puan"] == 4.5
    assert sonuc["onay"] is False
    assert sonuc["neden"] == "kopru_ikinci_gecis_onaylamadi"


def test_dab_r1_astra_modunda_medyan_kurali_degismez(tmp_path):
    """R1 is bridge-only: with Astra available the ordinary 2-vote median still decides."""
    mp4, paket = _kopru_paketi(tmp_path, 9.0)
    astra = lambda *a, **k: {**_gecerli_ikinci_oy(0.0), "model": "openai/gpt-6.3-astra"}  # noqa: E731
    with mock.patch.object(bm, "saglayici_musait", return_value=True):
        sonuc = kj.buyuk_model_denetle(paket, mp4_yolu=mp4, ayar={"juri_min_puan": 4}, astra_fn=astra)
    assert sonuc.get("tek_buyuk_saglayici") is not True
    assert sonuc["onay"] is True and sonuc["puan"] == 4.5


def test_dab_s3_kopru_konusma_klibi_mp4_varken_neon_izler_ve_dinler(tmp_path):
    """S3: the bridge 2nd pass on a SPEECH clip must watch+listen the mp4 (neon_izle, onbellek=False), never
    read the transcript only (neon_metin)."""
    mp4, paket = _kopru_paketi(tmp_path, 7.0)
    izle = mock.Mock(return_value={"veri": _gecerli_ikinci_oy(6.0), "model": "gemini-4-neon", "sure_sn": 1.0})
    metin = mock.Mock(side_effect=AssertionError("neon_metin must not be used when the mp4 exists"))
    with mock.patch.object(bm, "saglayici_musait", return_value=False), \
            mock.patch.object(bm, "neon_izle", izle), mock.patch.object(bm, "neon_metin", metin):
        sonuc = kj.buyuk_model_denetle(paket, mp4_yolu=mp4, ayar={"juri_min_puan": 4})
    assert izle.call_count == 1 and metin.call_count == 0
    args, kwargs = izle.call_args
    assert pathlib.Path(args[0]) == mp4
    assert kwargs["onbellek"] is False
    assert "WATCH" in args[1] and "LISTEN" in args[1]
    assert sonuc["kopru_ikinci_gecis"] is True and sonuc["onay"] is True


def test_dab_s1_son_dosya_kanitsizsa_juri_bekletir_model_cagirmaz(tmp_path):
    """S1: son_dosya_dogrulama.kanitli False -> gecici hold, no model call, never auto-approved."""
    mp4, paket = _kopru_paketi(tmp_path, 9.0)
    paket["neon_inceleme"]["son_dosya_dogrulama"] = {"kanitli": False, "neden": "espri_kurguda_kesildi"}
    ikinci = mock.Mock(return_value=_gecerli_ikinci_oy(9.0))
    with mock.patch.object(bm, "saglayici_musait", return_value=False):
        sonuc = kj.buyuk_model_denetle(paket, mp4_yolu=mp4, ayar={"juri_min_puan": 4}, neon_ikinci_fn=ikinci)
    assert sonuc["onay"] is False and sonuc["gecici"] is True
    assert sonuc["neden"] == "son_dosya_dogrulanamadi"
    assert ikinci.call_count == 0


def _son_klip(tmp_path):
    _mp4, paket = _kopru_paketi(tmp_path, 7.0)
    return paket


def test_dab_s1_son_dosya_kurgu_haritasi_espriyi_kesince_kanitsiz(tmp_path):
    import yayin_klip as yk
    klip = _son_klip(tmp_path)
    # kurgu dropped 5..14 s of the raw clip -> punchline at relative 12 s is gone
    r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 21.0,
                              {"korunan_araliklar": [[0.0, 5.0], [14.0, 30.0]]})
    assert r["kanitli"] is False and r["neden"] == "espri_kurguda_kesildi"
    # a cut that keeps both moments maps them into the edited file
    r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 29.0,
                              {"korunan_araliklar": [[0.0, 5.0], [6.0, 30.0]]})
    assert r["kanitli"] is True and r["eslenen"]["espri_dosya_sn"] == 11.0
    assert r["eslenen"]["kurulum_dosya_sn"] == 0.5
    # no kurgu, but the rendered file is shorter than the punchline time
    r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 10.0, None)
    assert r["kanitli"] is False and r["neden"] == "espri_dosya_sonundan_sonra"
    r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 30.0, None)
    assert r["kanitli"] is True


def test_dab_s1_gorsel_kanitta_kurgu_atlanir_ve_olay_haritalanir():
    import yayin_klip as yk
    klip = {
        "klip_baslangic_sn": 100.0, "klip_bitis_sn": 130.0, "dokum_cumleleri": [],
        "neon_inceleme": {"juri_oyu": {"puan": 7.0, "gorsel_komedi": True,
                                       "gorsel_olaylar": [{"sn": 11.5, "olay": "Bomba sekip geri geliyor"}]}},
    }
    assert yk._gorsel_kanitli_mi(klip, 100.0, 30.0, {"juri_min_puan": 4}) is True
    konusma = _ornek_paket()
    konusma["neon_inceleme"] = {"juri_oyu": {**_gecerli_ikinci_oy(7.0)}}
    assert yk._gorsel_kanitli_mi(konusma, 100.0, 30.0, {"juri_min_puan": 4}) is False
    r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 20.0,
                              {"korunan_araliklar": [[0.0, 10.0], [20.0, 30.0]]})
    assert r["kanitli"] is False and r["neden"] == "gorsel_olay_dosyada_yok"
    r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 30.0, None)
    assert r["kanitli"] is True and r["eslenen"]["gorsel_olaylar_sn"] == [11.5]
