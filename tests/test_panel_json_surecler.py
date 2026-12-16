import json
import os
from pathlib import Path
import subprocess
import sys
import pytest
from tools import json_guvenli

ROOT = Path(__file__).resolve().parents[1]


def test_streamer_read_modify_write_serializes_processes(tmp_path):
    yol = tmp_path / 'ayar.json'
    veri = json.loads((ROOT / 'otomasyon/klip-yayincilar.json').read_text(encoding='utf-8'))
    eski_ad = veri['yayincilar'][0]['ad']
    yol.write_text(json.dumps(veri), encoding='utf-8')
    env = dict(os.environ, KLIP_YAYINCILAR=str(yol), KLIP_YAYINCI_YEDEK=str(tmp_path / 'yedek'), PYTHONPATH=str(ROOT / 'tools'))
    kod = """import time, klip_yayincilar as k
def degistir(v):
    n = v['yayincilar'][0]['ad']
    time.sleep(.3)
    v['yayincilar'][0]['ad'] = n + 'x'
k.dosyayi_guncelle(degistir)
"""
    ps = [subprocess.Popen([sys.executable, '-c', kod], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(3)]
    for p in ps:
        out, err = p.communicate(timeout=30)
        assert p.returncode == 0, (out, err)
    assert json.loads(yol.read_text(encoding='utf-8'))['yayincilar'][0]['ad'] == eski_ad + 'xxx'


def test_nested_reader_and_writer_share_reentrant_process_guard(tmp_path):
    yol = tmp_path / 'ortak.json'
    yol.write_text('old', encoding='utf-8')
    yeni = tmp_path / 'yeni.json'
    yeni.write_text('new', encoding='utf-8')
    with json_guvenli.kilit(yol):
        assert json_guvenli.oku(yol) == 'old'
        json_guvenli.degistir(yeni, yol)
    assert json_guvenli.oku(yol) == 'new'


def test_permission_failure_is_not_replaced_by_empty_style(tmp_path, monkeypatch):
    from tools import klip_stil
    def hata(*a, **kw):
        raise PermissionError('denied')
    monkeypatch.setattr(json_guvenli, 'oku', hata)
    with pytest.raises(PermissionError):
        klip_stil._oku(tmp_path / 'stiller.json')
