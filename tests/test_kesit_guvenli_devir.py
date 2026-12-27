"""Only temporary directories, simulated workers and synthetic input."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import klip_kilit as kl
import klip_otomatik as ko


def test_old_future_and_pid_only_owners_cannot_grant(tmp_path, monkeypatch):
    with kl.Kilit(tmp_path, "daily", devreder=True):
        info = kl.sahip_bilgisi(tmp_path)
        assert kl.devir_destekli(info)
        assert not kl.devir_destekli({**info, "devir": 1})
        assert not kl.devir_destekli({**info, "devir": kl.DEVIR + 1})
        assert not kl.devir_destekli({**info, "dogum": "reused"})
        monkeypatch.setenv(kl.DEVIR_SAHIBI_ENV, str(os.getpid()))
        assert not kl.devir_destekli({"pid": os.getpid(), "devir": kl.DEVIR})


def until(predicate, timeout=45):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("deadline")


def test_independent_contender_cannot_take_live_cut_or_unreadable_grant(tmp_path):
    grant = tmp_path / kl.DEVIR_ADI
    grant.write_text(json.dumps({"kimlik": "live", "calisan": os.getpid(), "calisan_dogum": kl.dogum(os.getpid())}))
    with pytest.raises(kl.KilitDolu):
        with kl.Kilit(tmp_path, "manual"):
            pytest.fail("overlap")
    grant.write_text("{")
    with pytest.raises(kl.KilitDolu):
        kl.Kilit(tmp_path, "watcher").al()
    grant.write_text(json.dumps({"kimlik": "old", "calisan": os.getpid(), "calisan_dogum": "previous"}))
    with kl.Kilit(tmp_path, "new daily"):
        assert not grant.exists()


def test_manual_parent_death_and_living_grandchild(tmp_path):
    worker = """import subprocess,sys,time
p = subprocess.Popen([sys.executable,'-S','-c','import time;time.sleep(55)'])
open('grandchild','w').write(str(p.pid))
time.sleep(55)
"""
    parent = """import klip_kilit as kl,sys,time,pathlib,subprocess
d=pathlib.Path.cwd()
with kl.Kilit(d,'manual') as k:
    p=kl.isci_baslat(d,[sys.executable,'-S','-c',sys.argv[1]],env=dict(__import__('os').environ))
    open('worker','w').write(str(p.pid))
    p.wait(timeout=60)
"""
    p = subprocess.Popen([sys.executable, "-S", "-c", parent, worker], cwd=tmp_path,
                         env={**os.environ, "PYTHONPATH": str(TOOLS)})
    try:
        until(lambda: (tmp_path / "grandchild").exists() or p.poll() is not None)
        assert p.poll() is None
        p.kill()
        p.wait(timeout=4)
        grandchild = int((tmp_path / "grandchild").read_text())
        # Launcher death must reap its worker without a second operator cleanup.
        until(lambda: not kl.pid_canli(grandchild))
        with kl.Kilit(tmp_path, "after cleanup"):
            pass
    finally:
        if p.poll() is None:
            p.kill()
            p.wait(timeout=4)


def test_accepted_grant_survives_deadline_and_repeated_polls_need_real_progress(tmp_path):
    with kl.Kilit(tmp_path, "daily", devreder=True):
        n = kl.DevirNoktasi(tmp_path, basla_sn=3, azami_sn=.15, aralik=.01)
        with kl.OncelikIstegi(tmp_path, "owner") as req:
            assert req.iste()
            ready = threading.Event()
            def accept():
                until(req.izin)
                ready.set()
            t = threading.Thread(target=accept, daemon=True)
            t.start()
            with pytest.raises(kl.DevirErtelendi):
                n.nokta()
            assert ready.wait(30)
            assert json.loads((tmp_path / kl.DEVIR_ADI).read_text())["calisan"] == os.getpid()
        with kl.OncelikIstegi(tmp_path, "second") as second:
            assert second.iste()
            assert n.nokta() == n.nokta() == 0
            n.basla_sn, n.azami_sn = 2, 30                         # runs while the grant is still being flushed to disk
            assert n.nokta(tamamlandi=True) >= .5


@pytest.mark.parametrize("limit,held,survives", [(250, .8, True), (.1, 3, False)])
def test_waiting_round_outlasts_a_busy_short_lock_but_not_its_own_limit(tmp_path, monkeypatch, limit, held, survives):
    """A slow disk under the short lock ended the whole daily round after 5 s although it may wait `azami_sn`."""
    short, scale = kl.kisa_kilit, [1]
    monkeypatch.setattr(kl, "kisa_kilit", lambda path, wait=60.: short(path, wait / scale[0]))
    result = []

    def wait_for_cut():
        try:
            result.append(n.nokta())
        except BaseException as error:
            result.append(error)
    with kl.Kilit(tmp_path, "daily", devreder=True):
        n = kl.DevirNoktasi(tmp_path, basla_sn=30, azami_sn=max(30, limit), aralik=.01)
        with kl.OncelikIstegi(tmp_path, "cut") as request:
            assert request.iste()
            t = threading.Thread(target=wait_for_cut, daemon=True)
            t.start()
            until(request.izin)
            scale[0] = 25                                          # 5 s -> .2 s, only while the lock is held
            time.sleep(.1)
            with short(tmp_path / kl.DEVIR_ADI, 5):
                n.azami_sn = limit
                t.join(held)
                assert t.is_alive() == survives
            scale[0] = 1
        t.join(10)
    assert not t.is_alive()
    if survives and isinstance(result[0], BaseException):
        raise result[0]
    assert result[0] > 0 if survives else isinstance(result[0], kl.DevirErtelendi), result


def test_silent_worker_timeout_reaps_descendants(tmp_path, monkeypatch):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "yayin_klip.py").write_text(
        "import subprocess,sys,pathlib,time\n"
        "p=subprocess.Popen([sys.executable,'-S','-c','import time;time.sleep(30)'])\n"
        "pathlib.Path(__file__).with_suffix('.txt').write_text(str(p.pid))\n"
        "time.sleep(30)")
    monkeypatch.setattr(ko, "KOK", tmp_path)
    monkeypatch.setattr(ko, "CALISMA", tmp_path)
    monkeypatch.setattr(ko, "YAYINCI_ZAMAN_ASIMI", 8)
    log = ko.Gunluk(tmp_path / "out")
    try:
        with kl.Kilit(tmp_path, "daily", devreder=True):
            start = time.monotonic()
            assert ko.yayinci_calistir("silent", log) < 0
            assert time.monotonic() - start < 16
            assert not kl.pid_canli(int((tmp_path / "tools/yayin_klip.txt").read_text()))
    finally:
        log.kapat()


def test_verified_handover_credit_is_capped_and_fairness_crosses_publishers(tmp_path, monkeypatch):
    read_credit = kl.devir_kredisi
    reads = []
    def contended_credit(dizin, nesil):
        reads.append(nesil)
        if len(reads) % 3:
            raise kl.KilitDolu('synthetic transient credit contention')
        return read_credit(dizin, nesil)
    monkeypatch.setattr(kl, 'devir_kredisi', contended_credit)
    def credit(nesil):
        deadline = time.monotonic() + 10
        while True:
            try:
                return kl.devir_kredisi(tmp_path, nesil)
            except (kl.KilitDolu, PermissionError) as error:
                if time.monotonic() >= deadline:
                    raise AssertionError('credit remained unreadable') from error
                time.sleep(.02)
    monkeypatch.setattr(kl, 'DEVIR_AZAMI_SN', .3)
    tur = 'one-daily-round'
    with kl.Kilit(tmp_path, 'first publisher', devreder=True, tur=tur) as owner:
        # Grant acceptance and worker scheduling are not the .3s credit cap.
        n = kl.DevirNoktasi(tmp_path, basla_sn=30, azami_sn=45, aralik=.02)
        with kl.OncelikIstegi(tmp_path, 'cut') as request:
            assert request.iste()
            done = threading.Event()
            errors = []
            def yield_daily():
                try:
                    n.nokta()
                except BaseException as error:
                    errors.append(error)
                finally:
                    done.set()
            thread = threading.Thread(target=yield_daily)
            thread.start()
            try:
                until(request.izin, timeout=30)
                until(lambda: credit(owner.nesil) == .3, timeout=10)
                assert credit('other-generation') == 0
                request.birak()
                assert done.wait(30)
                assert not errors
                assert credit(owner.nesil) == .3
            finally:
                try:
                    request.birak()
                finally:
                    thread.join(30)
                    assert not thread.is_alive(), 'daily handover thread did not finish'
    with kl.Kilit(tmp_path, 'second publisher', devreder=True, tur=tur) as owner:
        assert credit(owner.nesil) == 0
        with kl.OncelikIstegi(tmp_path, 'another cut') as request:
            assert request.iste() is False  # total round budget survives owner generation changes


def test_expiry_cannot_be_accepted_after_grant_deadline(tmp_path):
    with kl.Kilit(tmp_path, 'daily', devreder=True):
        with kl.OncelikIstegi(tmp_path, 'cut') as request:
            assert request.iste()
            n = kl.DevirNoktasi(tmp_path, basla_sn=.05, aralik=.005)
            n.nokta()  # no accepting process: expiry revokes under the same short lock
            assert not request.izin()
            assert not (tmp_path / kl.DEVIR_ADI).exists()
            assert not (tmp_path / kl.KESIT).exists()


def test_terminal_cleanup_survives_transient_request_delete(tmp_path, monkeypatch):
    request = kl.OncelikIstegi(tmp_path, 'cut')
    request.dogrudan()
    kl._yaz_atomik(request.istek, {'kimlik': request.kimlik})
    unlink = Path.unlink
    attempts = []
    def flaky(path, *args, **kwargs):
        if path == request.istek and not attempts:
            attempts.append(True)
            raise PermissionError('transient synthetic sharing violation')
        return unlink(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'unlink', flaky)
    request.birak()
    assert attempts and not request.istek.exists()
    assert not (tmp_path / kl.KESIT).exists()


def test_orphan_cannot_continue_at_safe_boundary(tmp_path, monkeypatch):
    monkeypatch.setenv(kl.DEVIR_SAHIBI_ENV, 'lost-launcher-generation')
    with pytest.raises(kl.DevirErtelendi):
        kl.DevirNoktasi(tmp_path).nokta()


def test_final_credit_retries_transient_failure(tmp_path, monkeypatch):
    calls = []
    def credit(*args):
        calls.append(1)
        if len(calls) < 3:
            raise OSError('synthetic sharing violation')
        return 12.5
    monkeypatch.setattr(kl, 'devir_kredisi', credit)
    assert kl.son_devir_kredisi(tmp_path, 'generation', 2.) == 12.5
    assert len(calls) == 3


def test_daily_reservation_prevents_direct_cut_starvation_between_publishers(tmp_path):
    with kl.GunlukSirasi(tmp_path, 'round'):
        for _ in range(3):
            with pytest.raises(kl.KilitDolu, match='sırası'):
                kl.Kilit(tmp_path, 'another direct cut').al()
        with kl.Kilit(tmp_path, 'daily first', devreder=True, tur='round'):
            pass
        with pytest.raises(kl.KilitDolu):
            kl.Kilit(tmp_path, 'direct at publisher gap').al()
        with kl.Kilit(tmp_path, 'daily second', devreder=True, tur='round'):
            pass
    with kl.Kilit(tmp_path, 'after daily'):
        pass


@pytest.mark.parametrize('reason', ['klip sahipliği doğrulanamadı', 'önceki klip işi kapanıyor', 'başka bir panel işi'])
def test_distinct_wait_reasons(reason):
    import panel_ajan as pa
    assert pa._bekleme_neden(reason) == reason[0].upper() + reason[1:]


@pytest.mark.skipif(os.name != 'nt', reason='Windows job fault injection')
def test_wrong_job_name_cannot_terminate_another_synthetic_worker(tmp_path):
    import klip_agac
    script = """import klip_agac as a,klip_kilit as k,os,json,time,sys
tree=a.attach()
print(json.dumps(dict(agac=tree,pid=os.getpid(),dogum=k.dogum(os.getpid()),nesil='test')),flush=True)
time.sleep(30)
"""
    workers = [subprocess.Popen([sys.executable, '-S', '-c', script], stdout=subprocess.PIPE,
                               text=True, env={**os.environ, 'PYTHONPATH': str(TOOLS)}) for _ in range(2)]
    records = []
    try:
        records = [json.loads(p.stdout.readline()) for p in workers]
        bad = {**records[0], 'agac': records[1]['agac']}
        with pytest.raises(ValueError, match='not a member'):
            klip_agac.active(bad, True, terminate=True)
        assert all(p.poll() is None for p in workers)
    finally:
        for p in workers:
            if p.poll() is None:
                p.kill()
            p.wait(timeout=5)


@pytest.mark.skipif(os.name != 'nt', reason='Windows job fault injection')
def test_watcher_then_root_death_kernel_reaps_synthetic_grandchild(tmp_path):
    script = """import klip_agac as a,subprocess,sys,time,json
a.attach()
p=subprocess.Popen([sys.executable,'-S','-c','import time;time.sleep(30)'])
print(json.dumps([a._tree[2].pid,p.pid]),flush=True)
time.sleep(30)
"""
    root = subprocess.Popen([sys.executable, '-S', '-c', script], stdout=subprocess.PIPE,
                            text=True, env={**os.environ, 'PYTHONPATH': str(TOOLS)})
    try:
        watcher, child = json.loads(root.stdout.readline())
        # These PIDs originate solely from our still-live synthetic root.
        import ctypes as c
        k = c.WinDLL('kernel32', use_last_error=True)
        k.OpenProcess.restype = c.c_void_p
        handle = c.c_void_p(k.OpenProcess(1, False, watcher))
        assert handle
        try:
            assert k.TerminateProcess(handle, 123)
        finally:
            k.CloseHandle(handle)
        root.kill()
        root.wait(timeout=5)
        until(lambda: not kl.pid_canli(child))
    finally:
        if root.poll() is None:
            root.kill()
        root.wait(timeout=5)


def _synthetic_cut(veri, bridge, folder):
    target = folder / "synthetic.bin"
    bridge.ham_indir("synthetic", target, 4)
    return {"uploaded": bridge.medya_koy(target, "bin"), "worker": os.getpid()}


def test_cut_has_dedicated_supervised_worker_and_parent_only_bridge(tmp_path):
    import panel_ajan as pa
    folder = tmp_path / "cut"
    folder.mkdir()
    calls = []
    class Client:
        def kesit_ham_indir(self, name, target, size):
            calls.append(os.getpid())
            target.write_bytes(b"test")
        def kesit_medya_koy(self, target, ext):
            calls.append(os.getpid())
            assert target.read_bytes() == b"test"
            return "synthetic"
    request = kl.OncelikIstegi(tmp_path, "synthetic")
    with kl.Kilit(tmp_path, "synthetic"):
        request.dogrudan()
        try:
            result = pa._kesit_calistir({}, Client(), folder, tmp_path, request.kimlik, _synthetic_cut)
            assert result["worker"] != os.getpid()
            assert result["uploaded"] == "synthetic"
            assert calls == [os.getpid(), os.getpid()]
        finally:
            request.birak()
    with kl.Kilit(tmp_path, "next"):
        pass


def test_manual_silent_worker_has_bounded_timer_and_pipe_drain(tmp_path, monkeypatch):
    import klip_yayincilar as ky
    owner = kl.Kilit(tmp_path, "manual", devreder=True)
    owner.al()
    p = kl.isci_baslat(tmp_path, [sys.executable, "-c", "import time; time.sleep(60)"],
                      env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                      text=True, start_new_session=(os.name != "nt"))
    manual = ky.KlipCikar()
    manual.proc = p
    manual.dosya_kilidi = owner
    manual.durum = dict(durum="calisiyor", son_satir="", son_zaman=0, satir=0,
                        klip=0, paketler=[], uyarilar=[])
    monkeypatch.setattr(ky, "CIKAR_ZAMAN_ASIMI", .3)
    start = time.monotonic()
    try:
        manual._oku(p)
        assert time.monotonic() - start < 12
        assert manual.zaman_asimi
        assert manual.durum["durum"] == "hata"
        assert p.poll() is not None
        with kl.Kilit(tmp_path, "next"):
            pass
    finally:
        kl.isci_durdur(p)
        owner.birak()


def test_tree_delete_failure_still_persists_terminal_grant(tmp_path, monkeypatch):
    request = kl.OncelikIstegi(tmp_path, "cut")
    request.dogrudan()
    kl._yaz_atomik(request.yol, {"kimlik": request.kimlik, "calisan": os.getpid()})
    monkeypatch.setattr(kl, "_hesapla", lambda *a: None)
    def blocked(*a):
        raise PermissionError("synthetic tree deletion blocked")
    monkeypatch.setattr(kl, "_agac_dolu", blocked)
    with pytest.raises(PermissionError):
        request.birak()
    assert kl._oku_saglam(request.yol).get("bitti") is True
    assert kl._oku_saglam(tmp_path / kl.KESIT).get("bitti") is True


def test_existing_grant_wait_rechecks_launcher_authority(tmp_path, monkeypatch):
    kl._yaz_atomik(tmp_path / kl.DEVIR_ADI, {"kimlik": "existing"})
    point = kl.DevirNoktasi(tmp_path, yetkili=lambda: False)
    monkeypatch.setattr(point, "_bekle", lambda _: 1.5)
    with pytest.raises(kl.DevirErtelendi):
        point.nokta()


def test_manual_cleanup_failure_finalizes_and_releases_only_owner(tmp_path, monkeypatch):
    import klip_yayincilar as ky
    manual = ky.KlipCikar()
    released = []
    class Owner:
        def birak(self): released.append(True)
    manual.dosya_kilidi = Owner()
    manual.durum = {"durum": "calisiyor"}
    class Process:
        import io
        stdout = io.StringIO()
        klip_sahibi = (tmp_path, "synthetic")
        returncode = 0
        def poll(self): return 0
    monkeypatch.setattr(kl, "son_devir_kredisi", lambda *a: 0)
    monkeypatch.setattr(kl, "isci_durdur", lambda *a: (_ for _ in ()).throw(ValueError("guard retained")))
    kl._yaz_atomik(tmp_path / kl.ISCI, {"synthetic": "guard"})
    manual._oku(Process())
    assert manual.durum["durum"] == "hata"
    assert released == [True]
    assert kl._oku_saglam(tmp_path / kl.ISCI) == {"synthetic": "guard"}


def test_manual_previous_reader_does_not_release_successor(monkeypatch):
    import klip_yayincilar as ky
    manual = ky.KlipCikar()
    released = []
    class Owner:
        def __init__(self, name): self.name = name
        def birak(self): released.append(self.name)
    previous, successor = Owner("previous"), Owner("successor")
    manual.dosya_kilidi = previous
    def finish_and_start_next(proc):
        previous.birak()
        manual.dosya_kilidi = successor
    monkeypatch.setattr(manual, "_oku_ic", finish_and_start_next)
    manual._oku(object())
    assert released == ["previous"]
    assert manual.dosya_kilidi is successor


def test_source_verification_checks_between_retries_and_batches():
    import klip_konusma as k
    events = []
    class Model:
        specs = ["synthetic"]
        def __init__(self): self.calls = 0
        def __call__(self, prompt):
            self.calls += 1
            events.append("model")
            if self.calls == 1: return "invalid"
            ids = [str(i) for i in range(8)] if self.calls == 2 else ["8"]
            return json.dumps({"denetimler": [{"id": i,"onay":True,"neden":"synthetic"} for i in ids]})
    result = k.kaynak_denetimi([{"id":str(i)} for i in range(9)], Model(),
                              nokta=lambda **kw: events.append("done" if kw.get("tamamlandi") else "point"))
    assert len(result) == 9
    assert events == ["point", "model", "point", "model", "done", "point", "model", "done"]


def _synthetic_disconnected_cut(veri, bridge, folder):
    os._exit(0)


@pytest.mark.parametrize("permanent", [True, False])
def test_worker_bridge_preserves_error_class(tmp_path, permanent):
    import panel_ajan as pa
    class Client:
        def kesit_ham_indir(self, *a):
            raise (pa.Kalici if permanent else pa.Gecici)("synthetic upload rejection")
    request = kl.OncelikIstegi(tmp_path, "cut")
    with kl.Kilit(tmp_path, "synthetic"):
        request.dogrudan()
        try:
            with pytest.raises(pa.Kalici if permanent else pa.Gecici):
                pa._kesit_calistir({}, Client(), tmp_path, tmp_path, request.kimlik, _synthetic_cut)
        finally:
            request.birak()


def test_worker_eof_is_transient(tmp_path):
    import panel_ajan as pa
    request = kl.OncelikIstegi(tmp_path, "cut")
    with kl.Kilit(tmp_path, "synthetic"):
        request.dogrudan()
        try:
            with pytest.raises(pa.Gecici):
                pa._kesit_calistir({}, object(), tmp_path, tmp_path, request.kimlik, _synthetic_disconnected_cut)
        finally:
            request.birak()


def test_direct_live_render_yields_before_work_and_after_commit(tmp_path, monkeypatch):
    import test_yayin_klip as fixtures
    import yayin_klip as yk
    suite = fixtures.CanliKomutuUctanUca()
    kick = fixtures.SahteKick(fixtures.kahkaha_dalgasi(suite.T0, 3000))
    kick.video_sn = 3100
    events = []
    class Point:
        def nokta(self, tamamlandi=False):
            if tamamlandi:
                record = yk.durum_oku(tmp_path)['vod'][f'kick:{kick.UUID}']
                assert len(record['canli_klipler']) == 1
                assert list(tmp_path.rglob('canli-01.json'))
            events.append("committed" if tamamlandi else "before")
    monkeypatch.setattr(kl, 'devir_noktasi', lambda _: Point())
    render = suite.kesici([])
    def cut(*args):
        events.append("render")
        return render(*args)
    yk.canli_komutu(suite.ayar(), tmp_path, http=kick.http, http_text=kick.http_text,
                    simdi=suite.T0 + 3150, kesici=cut)
    assert events == ["before", "render", "committed"]
