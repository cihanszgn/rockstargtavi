"""Zirve adımı (sohbet/kahkaha tepesinin 360p kesiti) seçmeli ek malzemedir; hakemi de öteki adımlarla aynı sıradadır.

27.12.2026 canlı turu: Astra 30 sn önce dökümü taramıştı, bu adımda ona hiç sorulmadı; Claude da kapalı sayıldığı için
dökümden bulunmuş anlar atıldı ve yayın saatlerce bekledi."""
import pathlib
import sys

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(KOK / "tools"), str(KOK / "tests")]

import buyuk_model as bm  # noqa: E402
import klip_konusma as kk  # noqa: E402
from test_bm_claude import ASTRALI, OPUS, SONNET, _cagir, _Kosucu, _neon_dolu, video  # noqa: E402,F401
from test_buyuk_model_antigravity import _T0, v4  # noqa: E402,F401

ASTRA_DOLU = bm._KotaHatasi("limit", cli_metni="You've hit your usage limit")


# ------------------------------------------------------------------------------------------------ hakem sırası
@pytest.mark.parametrize("rol", ["komixi_zirve_proxy", "komixi_klipler", "komixi_vod_tara", "komixi_klip_incele"])
@pytest.mark.parametrize("yedek", [False, True])
def test_her_komixi_adiminda_sira_neon_astra_claude(v4, video, rol, yedek):  # noqa: F811
    medya = [video] if rol in ("komixi_zirve_proxy", "komixi_klip_incele") else None
    k = _Kosucu(gemini=bm.BuyukModelHatasi("HTTP 402: Your prepayment credits are depleted"),
                antigravity=bm._KotaHatasi("limit", cli_metni="usage limit"), codex=ASTRA_DOLU)
    r = _cagir(v4.vd, k, rol, medya=medya, yedek_izin=yedek, ayar=ASTRALI)
    assert k.sira == ["gemini", "antigravity", "codex", "claude"]
    assert r["model"] == (OPUS if rol == "komixi_klip_incele" else SONNET)


def test_zirve_kesitini_neon_yokken_astra_izler(v4, video):  # noqa: F811
    _neon_dolu(v4.vd)
    k = _Kosucu()
    r = _cagir(v4.vd, k, "komixi_zirve_proxy", medya=[video], ayar=ASTRALI)
    assert (r["saglayici"], k.sira) == ("codex", ["codex"])


def test_zirve_kesiti_astranin_tarama_payini_asmaz(v4, video):  # noqa: F811
    """Tavan 10: Komixi payının yarısı taramaya. Pay bitince kesit Claude'a geçer, klip oyunun hakkı durur."""
    _neon_dolu(v4.vd)
    ayar = {**ASTRALI, "astra_gunluk_tavan": 10}
    sira = []
    for i in range(10):
        k = _Kosucu()
        _cagir(v4.vd, k, "komixi_zirve_proxy", medya=[video], ayar=ayar, simdi=_T0 + i)
        sira += k.sira
    astra = sira.count("codex")
    assert 0 < astra < 10 and sira == ["codex"] * astra + ["claude"] * (10 - astra)
    k = _Kosucu()
    _cagir(v4.vd, k, medya=[video], ayar=ayar, simdi=_T0 + 11)
    assert k.sira == ["codex"]


def test_ikinci_neon_koltuguna_kimse_vekil_olmaz(v4, video):  # noqa: F811
    _neon_dolu(v4.vd)
    k = _Kosucu()
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, k, "komixi_juri_ikinci_neon", medya=[video], ayar=ASTRALI)
    assert k.sira == []


def test_vekil_kapaliyken_zirveye_yalniz_neon_bakar(v4, video):  # noqa: F811
    _neon_dolu(v4.vd)
    k = _Kosucu()
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, k, "komixi_zirve_proxy", medya=[video], ayar={"claude_yedek": False})
    assert k.sira == []


# ------------------------------------------------------------------------------------------------ engelde eldeki anlar
VOD = {"yayinci": "Eray", "sure_sn": 1800.0, "anahtar": "kick:v1", "hls": "https://example/x.m3u8"}
CUMLELER = [{"bas": 100.0, "bit": 104.0, "metin": "Bak şimdi profesyonel atış geliyor."},
            {"bas": 110.0, "bit": 114.0, "metin": "Abi kendi bombama öldüm ya."},
            {"bas": 470.0, "bit": 474.5, "metin": "Sandalye kırılacak dikkat."},
            {"bas": 700.0, "bit": 704.0, "metin": "Pencere dışında kalan söz."}]
ADAYLAR = [{"zirve_sn": 500.0, "puan": 88.0, "klip_baslangic_sn": 480.0, "klip_bitis_sn": 520.0},
           {"zirve_sn": 900.0, "puan": 70.0, "klip_baslangic_sn": 880.0, "klip_bitis_sn": 920.0}]
AN = {"bas_sn": 98.0, "bit_sn": 122.0, "puan": 7.5, "anlasilir": True, "gorsel_komedi": False, "gerekce": "Bomba komedisi",
      "baslik": "Eray kendi bombasına öldü", "kisa_aciklama": "Eray kendi bombasına uçuyor"}


def _tara(tmp_path, anlar, izle):
    return kk.neon_vod_tara(VOD, CUMLELER, ADAYLAR, tmp_path, {**kk.AYAR, "kisa_ad": "Eray"}, "ffmpeg", cagir_izle=izle,
                            cagir_metin=lambda istem, sema: {"model": "m", "veri": {"anlar": anlar}})


def _engelli(cagrilar):
    def izle(yol, istem, sema):
        cagrilar.append(istem)
        raise bm.BuyukModelEngelli("hiçbir hakemin hakkı yok")
    return izle


def test_zirve_engellenirse_dokumden_bulunan_anlar_kalir(tmp_path, capsys):
    cagrilar = []
    judged, rapor = _tara(tmp_path, [AN], _engelli(cagrilar))
    assert [a["bas_sn"] for _, a in judged] == [98.0] and len(cagrilar) == 1       # ikinci zirve boşuna sorulmaz
    satirlar = [s for s in capsys.readouterr().err.splitlines() if "zirve" in s]
    assert len(satirlar) == 1 and "1 an" in satirlar[0] and "hakkı yok" in satirlar[0]
    assert [x["tur"] for x in rapor["olcum"]] == ["vod_dokum"]


def test_hic_an_yokken_zirve_engeli_yayini_bekletir(tmp_path):
    with pytest.raises(bm.BuyukModelEngelli):
        _tara(tmp_path, [], _engelli([]))


def test_zirve_istemi_pencerenin_sozlerini_kesite_gore_tasir(tmp_path):
    """Astra ile Claude kesitin sesini duymaz; söz onlara yazıyla gider. Kesit 440-560 sn: 470 → 30."""
    istemler = []

    def izle(yol, istem, sema):
        istemler.append(istem)
        return {"model": "m", "veri": {"anlar": []}}
    _tara(tmp_path, [AN], izle)
    assert "[30.0-34.5] Sandalye kırılacak" in istemler[0]
    assert "Pencere dışında" not in istemler[0] and "profesyonel" not in istemler[0]
    assert "<dokum>" not in istemler[1]                           # ikinci pencerede söz yok
