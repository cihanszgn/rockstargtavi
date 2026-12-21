"""Real provider billing exhaustion must back off without spending live quota."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import buyuk_model as bm


@pytest.mark.parametrize('message', [
    'Gemini CLI exit 402',
    'Your prepayment credits are depleted',
    'HTTP 402: Your prepayment credits are depleted RESOURCE_EXHAUSTED',
])
def test_billing_exhaustion_is_quota_with_six_hour_cooldown(tmp_path, message):
    assert bm.kota_hatasi_mi(message)
    now = 1800000000.0
    until = bm._gercek_kota_kaydet_epoch(
        'gemini', bm.NEON_MODEL, message, veri_dizin=tmp_path, simdi=now, pano_yaz=False,
    )
    assert until == now + 6 * 3600
    assert bm.saglayici_soguma_bitisi('gemini', bm.NEON_MODEL, veri_dizin=tmp_path, simdi=now + 1)[0] == until


def test_ordinary_quota_keeps_default_two_hour_cooldown(tmp_path):
    now = 1800000000.0
    until = bm._gercek_kota_kaydet_epoch(
        'gemini', bm.NEON_MODEL, 'HTTP 429', veri_dizin=tmp_path, simdi=now, pano_yaz=False,
    )
    assert until == now + 2 * 3600
