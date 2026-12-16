"""Approval binds video bytes even when filesystem timestamps are preserved."""
import hashlib
import os
from unittest.mock import patch

import pytest
from test_panel_ajan import dizin, paylas, SahteIstemci, pa


def test_same_size_same_time_changed_video_is_rejected(paylas):
    path = paylas['oge']['mp4']
    paylas['veri']['video_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    st = path.stat()
    path.write_bytes(bytes(x ^ 1 for x in path.read_bytes()))
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    with pytest.raises(pa.Kalici, match='Video.*değişti'):
        pa.Ajan(SahteIstemci(), arka_plan=False).is_paylas_hazirla(paylas['veri'])
    assert paylas['cagri'] == []


def test_display_hash_is_cached_but_approval_hash_is_fresh(tmp_path):
    import komixi_kutuphane as kk
    p = tmp_path / 'clip.mp4'
    p.write_bytes(b'approved bytes')
    expected = hashlib.sha256(p.read_bytes()).hexdigest()
    assert kk.video_sha256(p) == expected
    with patch('builtins.open', side_effect=AssertionError('display reread')):
        assert kk.video_sha256(p) == expected
    st = p.stat()
    p.write_bytes(b'different data')
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert kk.video_sha256(p) == expected
    assert kk.video_sha256(p, taze=True) != expected
