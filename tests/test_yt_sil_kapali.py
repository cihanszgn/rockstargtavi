"""E0: E4'e kadar hiçbir iş akışı tetiği (dispatch) bir şey silemez.

Eski hata: sosyal.yml `deneme` ve `yt_sil` girdilerini birbirinden bağımsız ekliyordu; main() de `--yt-sil` dalını
`--dry-run`a bakmadan çalıştırıp DELETE gönderiyordu (deneme = gerçek silme).
"""
from __future__ import annotations

import pathlib
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import sosyal_yayinla as sy  # noqa: E402


def _sir_okunursa_patla(monkeypatch):
    def patla(*a, **k):
        raise AssertionError("sır okundu / ağa çıkıldı")
    monkeypatch.setattr(sy, "sirlari_oku", patla)
    monkeypatch.setattr(sy, "Ag", patla)


@pytest.mark.parametrize("ek", [["--dry-run"], ["--yt-kapak-guncelle"], ["--sayfa-bekle"], ["--yt-id", "AAAAAAAAAAA"]])
def test_yt_sil_baska_kipte_sir_okunmadan_reddedilir(monkeypatch, ek):
    _sir_okunursa_patla(monkeypatch)
    with pytest.raises(SystemExit) as e:
        sy.main(["--yt-sil", "AAAAAAAAAAA", *ek])
    assert e.value.code == 2


def test_sosyal_is_akisinda_silme_girdisi_yok():
    wf = yaml.safe_load((ROOT / ".github/workflows/sosyal.yml").read_text(encoding="utf-8"))
    tetik = wf.get("on", wf.get(True))
    girdiler = (tetik.get("workflow_dispatch") or {}).get("inputs") or {}
    assert "yt_sil" not in girdiler
    for is_ in wf["jobs"].values():
        for adim in is_.get("steps", []):
            assert "--yt-sil" not in str(adim.get("run", "")), adim.get("name")
            assert "yt_sil" not in str(adim.get("if", "")), adim.get("name")


def test_anahtar_kontrol_is_akisi_salt_okunur_modulu_calistirir():
    wf = yaml.safe_load((ROOT / ".github/workflows/anahtar-kontrol.yml").read_text(encoding="utf-8"))
    assert wf["permissions"] == {"contents": "read"}
    adimlar = wf["jobs"]["kontrol"]["steps"]
    calistir = [a for a in adimlar if "run" in a]
    assert len(calistir) == 1 and calistir[0]["run"].strip() == "python tools/anahtar_kontrol.py"
    ortam = calistir[0]["env"]
    for ad in ("IG_TR_TOKEN", "IG_TR_USER_ID", "YT_TR_REFRESH_TOKEN", "YT_KLIP_CLIENT_ID",
               "YT_KLIP_CLIENT_SECRET", "YT_KLIP_REFRESH_TOKEN"):
        assert ad in ortam, ad
    assert not any(ad.startswith("IG_KLIP") for ad in ortam), "Komixi Instagram kullanmaz"
