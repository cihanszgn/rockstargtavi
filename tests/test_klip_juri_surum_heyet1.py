"""Heyet-1 regressions in the auto-publish selector: F5 (jury version in big-model mode) and F15 (the bridge
second-pass rejection is a jury rejection).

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
import klip_juri as kj  # noqa: E402
import klip_oyun as ko  # noqa: E402
import klip_yayin as ky  # noqa: E402
from test_komixi_buyuk_model import _ornek_paket  # noqa: E402


# ---------------------------------------------------------------------------------------------------------------
# F5: in big-model mode the stored jury entries carry BUYUK_SURUM (3); comparing with SURUM (2) re-judged every
# rejected clip on every run.
# ---------------------------------------------------------------------------------------------------------------

SOSYAL = {"klip": {"otomatik_gizli": True, "gizli_gunluk_en_fazla": 6, "juri_min_puan": 4}}


def _oge(tmp_path):
    mp4 = tmp_path / "k.mp4"
    mp4.write_bytes(b"mp4")
    return {"id": "eray-klip-01", "tur": "klip", "yok_notu": "", "mp4": mp4, "goreli": "eray/klip-01.json",
            "yayinci": "Eray", "kufur": False, "platformlar": {"youtube": True},
            "metin": {"baslik": "Eray kendi bombasına uçuyor"}, "paket": _ornek_paket()}


def _reddedilmis(surum):
    esik = ky.sy.klip_ayari(SOSYAL)["juri_min_puan"]
    return {"ogeler": {"eray-klip-01": {
        "tur": "klip", "paket": "eray/klip-01.json", "otomatik": True,
        "otomatik_red": {"zaman": ky.ks.simdi_iso(), "neden": "komedi_puani_dusuk", "ayrinti": "puan 2.0"},
        "kalite": {"surum": 1, "onay": False, "neden": "komedi_puani_dusuk",
                   "juri": {"surum": surum, "esik": esik, "onay": False, "neden": "komedi_puani_dusuk"}}}}}


RET = {"surum": 1, "onay": False, "neden": "komedi_puani_dusuk",
       "juri": {"surum": 3, "esik": 4, "onay": False, "neden": "komedi_puani_dusuk"}, "gorunurluk": {"onay": True}}


@pytest.mark.parametrize("buyuk_mod, kayit_surumu, yeniden_yargilanir", [
    (True, kj.BUYUK_SURUM, False),   # the defect: judged again every 3 h
    (True, kj.SURUM, True),          # an old small-model verdict is a changed rule in big-model mode
    (False, kj.SURUM, False),        # legacy mode unchanged
    (False, kj.BUYUK_SURUM, True),   # legacy mode unchanged
])
def test_f5_otomatik_sec_ayni_kuralla_reddedilmis_klibi_yeniden_yargilamaz(tmp_path, buyuk_mod, kayit_surumu,
                                                                           yeniden_yargilanir):
    manifest = _reddedilmis(kayit_surumu)
    with mock.patch.object(bm, "komixi_etkin_mi", return_value=buyuk_mod), \
         mock.patch.object(ky, "kalite_denetle", return_value=RET) as denetle, \
         mock.patch.object(ky, "kirp_ve_denetle", return_value=None):
        ky.otomatik_sec([_oge(tmp_path)], manifest, SOSYAL, {}, "2026-12-15", {"ayar": {}})
    assert denetle.call_count == (1 if yeniden_yargilanir else 0)


@pytest.mark.parametrize("buyuk_mod, kayit_surumu, yeniden_incelenir", [
    (True, kj.BUYUK_SURUM, False),
    (True, kj.SURUM, True),
])
def test_f5_eksik_kaynak_denetimi_ayni_kuralla_reddedilmis_klibe_neon_harcamaz(tmp_path, buyuk_mod, kayit_surumu,
                                                                               yeniden_incelenir):
    manifest = _reddedilmis(kayit_surumu)
    oge = _oge(tmp_path)
    oge["paket"].pop("neon_inceleme", None)
    with mock.patch.object(bm, "komixi_etkin_mi", return_value=buyuk_mod), \
         mock.patch.object(ko, "neon_klip_incele",
                           side_effect=bm.BuyukModelEngelli("sahte: çağrı sayılır")) as incele:
        ky.eksik_kaynak_denetimi_tamamla([oge], manifest, SOSYAL, {"ayar": {"konusma_kaynak_denetimi": True}})
    assert incele.call_count == (1 if yeniden_incelenir else 0)


# ---------------------------------------------------------------------------------------------------------------
# F15: the bridge second-pass rejection is a jury-score rejection -> re-candidate when the jury rule changes.
# ---------------------------------------------------------------------------------------------------------------

def test_f15_kopru_ikinci_gecis_reddi_juri_kurali_degisince_yeniden_aday_olur():
    kayit = {"otomatik": True, "otomatik_red": {"neden": "kopru_ikinci_gecis_onaylamadi"},
             "kalite": {"juri": {"surum": kj.BUYUK_SURUM, "esik": 4}}}
    assert "kopru_ikinci_gecis_onaylamadi" in ky.JURI_REDDI
    assert ky.juri_kurali_degisti(kayit, kj.BUYUK_SURUM, 5) is True      # threshold changed
    assert ky.juri_kurali_degisti(kayit, kj.BUYUK_SURUM, 4) is False     # same rule: stays rejected


def test_f15_juri_disi_retler_kalici_kalir():
    kayit = {"otomatik": True, "otomatik_red": {"neden": "kaynak_vetosu"},
             "kalite": {"juri": {"surum": kj.BUYUK_SURUM, "esik": 4}}}
    assert ky.juri_kurali_degisti(kayit, kj.BUYUK_SURUM, 5) is False
