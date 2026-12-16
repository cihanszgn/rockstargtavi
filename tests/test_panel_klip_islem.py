"""Kesinti ve disk hatasında klip ile yazı kaydı birlikte kalır."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import klip_yeniden as kr
import yayin_klip as yk


def paket(tmp_path):
    mp4 = tmp_path / 'klip-01.mp4'
    mp4.write_bytes(b'current video')
    temiz = tmp_path / 'source.mp4'
    temiz.write_bytes(b'clean video')
    kayit = yk.temiz_yan_kaydi(metinler={}, aciklama_metni='Eski', stil='B', ayar_k={},
                              oyun_var=False, olaylar=None, alt_pay=955, sure_sn=4)
    yk.temiz_kaydet(temiz, mp4, kayit)
    eski = b'previous video'
    sha = hashlib.sha256(eski).hexdigest()[:12]
    kl = kr.onceki_klasoru(mp4)
    kl.mkdir()
    (kl / f'{sha}.mp4').write_bytes(eski)
    return mp4, sha


def test_restore_sidecar_failure_keeps_previous_pair(tmp_path, monkeypatch):
    mp4, sha = paket(tmp_path)
    yan = kr.yan_kayit_yolu(mp4)
    before = (mp4.read_bytes(), yan.read_bytes())
    replace = os.replace
    failed = False
    def disk_full(src, dst):
        nonlocal failed
        if Path(dst) == yan and not failed:
            failed = True
            raise OSError('disk full')
        return replace(src, dst)
    monkeypatch.setattr(os, 'replace', disk_full)
    with pytest.raises(OSError, match='disk full'):
        kr.geri_al(mp4.with_suffix('.json'), sha)
    assert failed
    assert (mp4.read_bytes(), yan.read_bytes()) == before
    assert kr.yan_kayit_oku(mp4, sha_denetle=True)


@pytest.mark.parametrize('phase', ['renderer', 'validation'])
def test_renderer_or_validation_failure_preserves_pair(tmp_path, monkeypatch, phase):
    from test_klip_yeniden import _sentetik_klip, FF
    assert FF, 'ffmpeg is required for the renderer regression'
    path = _sentetik_klip(tmp_path)
    mp4 = path.with_suffix('.mp4')
    yan = kr.yan_kayit_yolu(mp4)
    before = (mp4.read_bytes(), yan.read_bytes())
    def fail(*args, **kwargs):
        raise (kr.YenidenHatasi('renderer failed') if phase == 'renderer' else yk.KlipHatasi('validation failed'))
    if phase == 'renderer':
        monkeypatch.setattr(kr, '_calistir', fail)
    else:
        monkeypatch.setattr(yk, 'klip_dogrula', fail)
    with pytest.raises(kr.YenidenHatasi):
        kr.isle(path, {'metin': 'Yeni yazı'}, FF)
    assert (mp4.read_bytes(), yan.read_bytes()) == before


def test_kill_between_replacements_recovers_previous_pair(tmp_path):
    mp4, sha = paket(tmp_path)
    yan = kr.yan_kayit_yolu(mp4)
    before = (mp4.read_bytes(), yan.read_bytes())
    script = '''import os,sys,pathlib
import klip_yeniden as kr
mp4=pathlib.Path(sys.argv[1]); original=os.replace
def crash(src,dst):
    original(src,dst)
    if pathlib.Path(dst)==mp4: os._exit(27)
os.replace=crash
kr.geri_al(mp4.with_suffix('.json'),sys.argv[2])
'''
    r = subprocess.run([sys.executable, '-c', script, str(mp4), sha],
                       env={**os.environ, 'PYTHONPATH': str(ROOT / 'tools')}, timeout=20)
    assert r.returncode == 27
    assert kr.yan_kayit_oku(mp4, sha_denetle=True)
    assert (mp4.read_bytes(), yan.read_bytes()) == before


def test_live_journal_owner_is_never_recovered(tmp_path):
    mp4, _ = paket(tmp_path)
    yan = kr.yan_kayit_yolu(mp4)
    before = (mp4.read_bytes(), yan.read_bytes())
    journal = kr.onceki_klasoru(mp4) / 'degisim.json'
    journal.write_text(json.dumps({'pid': os.getpid(), 'islem': 'a' * 32}), encoding='utf-8')
    import klip_kilit
    with pytest.raises(klip_kilit.KilitDolu):
        kr.yan_kayit_oku(mp4)
    assert (mp4.read_bytes(), yan.read_bytes()) == before
    assert journal.exists()
