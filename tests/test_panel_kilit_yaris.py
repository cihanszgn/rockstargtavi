import concurrent.futures
import json
import pathlib
import sys
import threading
import time
import subprocess
import os

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import klip_kilit as kl


def test_dead_owner_recovery_has_exactly_one_owner(tmp_path, monkeypatch):
    """Both contenders observed the dead owner before either replaces it."""
    (tmp_path / kl.PAKET_KILIT_ADI).write_text(json.dumps({'pid': 2147483647}), encoding='utf-8')
    observed = threading.Barrier(2)
    finished = threading.Barrier(2)
    a_acquired = threading.Event()
    local = threading.local()
    original = kl._bayat_mi
    entered = threading.Barrier(2)
    def stale(path, seconds):
        try:
            entered.wait(timeout=.2)
        except threading.BrokenBarrierError:
            pass
        result = original(path, seconds)
        try:
            observed.wait(timeout=.2)
        except threading.BrokenBarrierError:
            pass
        if local.name == 'B' and result:
            a_acquired.wait(timeout=.2)
        return result
    monkeypatch.setattr(kl, '_bayat_mi', stale)
    def contender(name):
        local.name = name
        lock = kl.PaketKilidi(tmp_path, name)
        try:
            try:
                lock.al()
                acquired = True
                if name == 'A': a_acquired.set()
            except kl.KilitDolu:
                acquired = False
            finished.wait(timeout=5)
            return acquired
        finally:
            lock.birak()
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        results = list(pool.map(contender, ['A', 'B']))
    assert sum(results) == 1, results


def test_running_legacy_owner_is_respected(tmp_path):
    path = tmp_path / kl.PAKET_KILIT_ADI
    path.write_text(json.dumps({'pid': os.getpid(), 'sahip': 'eski günlük iş'}), encoding='utf-8')
    old = time.time() - 86400
    os.utime(path, (old, old))
    with pytest.raises(kl.KilitDolu):
        kl.PaketKilidi(tmp_path, 'yeni panel').al()
    assert json.loads(path.read_text(encoding='utf-8'))['sahip'] == 'eski günlük iş'


def test_killed_owner_releases_os_guard(tmp_path):
    script = ('import sys,time; import klip_kilit as k; '
              'lock=k.PaketKilidi(sys.argv[1], "child").al(); '
              'print("ready",flush=True); time.sleep(60)')
    child = subprocess.Popen([sys.executable, '-c', script, str(tmp_path)],
                             env={**os.environ, 'PYTHONPATH': str(pathlib.Path(kl.__file__).parent)},
                             stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == 'ready'
        with pytest.raises(kl.KilitDolu):
            kl.PaketKilidi(tmp_path, 'blocked').al()
        child.kill()
        child.wait(timeout=10)
        with kl.PaketKilidi(tmp_path, 'recovered'):
            with pytest.raises(kl.KilitDolu):
                kl.PaketKilidi(tmp_path, 'second').al()
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=10)


def test_old_command_timestamp_cannot_steal_live_guard(tmp_path):
    import panel_komut as pk
    path = tmp_path / pk.KILIT_AD
    with pk.Kilit(path) as first:
        assert first.alindi
        old = time.time() - 86400
        os.utime(path, (old, old))
        with pk.Kilit(path) as second:
            assert not second.alindi
    with pk.Kilit(path) as recovered:
        assert recovered.alindi
