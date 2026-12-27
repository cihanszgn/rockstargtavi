"""Worker process containment. Windows jobs include descendants even if they change process group."""
import ctypes as c
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import uuid


def _kernel():
    k = c.WinDLL("kernel32", use_last_error=True)
    for name in ("CreateJobObjectW", "OpenJobObjectW", "OpenProcess", "CreateEventW"):
        getattr(k, name).restype = c.c_void_p
    return k


def _check(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


def _count(k, job):
    # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION: 4 LARGE_INTEGER, 4 DWORD.
    data = (c.c_uint32 * 12)()
    _check(k.QueryInformationJobObject(job, 1, c.byref(data), c.sizeof(data), None))
    return data[10]


def _watch(job, root, ready, launcher=None):
    k = _kernel()
    _check(k.SetEvent(ready))
    handles = (c.c_void_p * (2 if launcher else 1))(root.value, *([launcher.value] if launcher else []))
    result = k.WaitForMultipleObjects(len(handles), handles, False, -1)
    _check(result in range(len(handles)))
    if _count(k, job):
        _check(k.TerminateJobObject(job, 125))
        while _count(k, job):
            time.sleep(.02)


def _kill_on_close(k, job):
    class Basic(c.Structure):
        _fields_ = [('process_time', c.c_int64), ('job_time', c.c_int64), ('flags', c.c_uint32),
                    ('min_ws', c.c_size_t), ('max_ws', c.c_size_t), ('active_limit', c.c_uint32),
                    ('affinity', c.c_size_t), ('priority', c.c_uint32), ('scheduling', c.c_uint32)]
    class Extended(c.Structure):
        _fields_ = [('basic', Basic), ('io', c.c_uint64 * 6), ('limits', c.c_size_t * 4)]
    limits = Extended()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    _check(k.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)))


def _member(k, job, pid):
    process = c.c_void_p(k.OpenProcess(0x1000, False, pid))
    _check(process)
    try:
        member = c.c_int()
        _check(k.IsProcessInJob(process, job, c.byref(member)))
        if not member.value:
            raise ValueError('process is not a member of the recorded job')
    finally:
        k.CloseHandle(process)


_lock = threading.Lock()
_tree = None


def attach():
    global _tree
    if os.name != "nt":
        if os.getpgrp() != os.getpid():
            os.setpgid(0, 0)
        return os.getpgrp()
    with _lock:
        if _tree:
            return _tree[0]
        k = _kernel()
        name = "Global\\Komixi-" + uuid.uuid4().hex
        job = c.c_void_p(k.CreateJobObjectW(None, name))
        _check(job)
        _kill_on_close(k, job)
        root = c.c_void_p(k.OpenProcess(0x100000, False, os.getpid()))
        ready = c.c_void_p(k.CreateEventW(None, True, False, None))
        launcher = None
        try:
            _check(root)
            _check(ready)
            launcher_pid = os.environ.get('KLIP_AGAC_BASLATAN_PID')
            if launcher_pid:
                import klip_kilit as kl
                if not kl._ayni(int(launcher_pid), os.environ.get('KLIP_AGAC_BASLATAN_DOGUM')):
                    raise RuntimeError('launcher identity changed')
                launcher = c.c_void_p(k.OpenProcess(0x100000, False, int(launcher_pid)))
                _check(launcher)
            handles = [job.value, root.value, ready.value] + ([launcher.value] if launcher else [])
            si = subprocess.STARTUPINFO(lpAttributeList={"handle_list": handles})
            for h in handles:
                os.set_handle_inheritable(h, True)
            watch = subprocess.Popen([sys.executable, "-B", "-S", __file__, "--watch", *map(str, handles)],
                                     startupinfo=si, close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.set_handle_inheritable(job.value, False)
            _check(k.WaitForSingleObject(ready, 5000) == 0)
            if watch.poll() is not None:
                raise RuntimeError('process watcher failed before readiness')
            _check(k.AssignProcessToJobObject(job, c.c_void_p(-1)))
            _tree = (name, job, watch)
            return name
        finally:
            if root:
                k.CloseHandle(root)
            if ready:
                k.CloseHandle(ready)
            if launcher:
                k.CloseHandle(launcher)
            if not _tree:
                k.CloseHandle(job)


def active(record, alive, terminate=False):
    """True while any member remains. A released resident panel agent itself is exempt."""
    tree = record["agac"]
    if os.name != "nt":
        import signal
        if tree != record["pid"] or type(tree) is not int or tree <= 1:
            raise ValueError("invalid process group")
        if terminate:
            os.killpg(tree, signal.SIGKILL)
        for p in Path("/proc").glob("[0-9]*/stat"):
            try:
                fields = p.read_bytes().rsplit(b") ", 1)[1].split()
            except (FileNotFoundError, ProcessLookupError):
                continue
            if int(fields[2]) == tree and fields[0] != b"Z":
                if not (alive and record.get("bitti") and int(p.parent.name) == tree):
                    return True
        return False
    if not isinstance(tree, str) or not tree.startswith("Global\\Komixi-"):
        raise ValueError("invalid job")
    k = _kernel()
    job = c.c_void_p(k.OpenJobObjectW(4 | (8 if terminate else 0), False, tree))
    if not job:
        if c.get_last_error() == 2 and not alive:
            return False
        raise c.WinError(c.get_last_error())
    try:
        if alive:
            _member(k, job, record['pid'])
        if terminate:
            if not alive:
                raise ValueError('cannot terminate an unverified root')
            _check(k.TerminateJobObject(job, 124))
        return _count(k, job) > int(bool(alive and record.get("bitti")))
    finally:
        k.CloseHandle(job)


def _worker():
    import klip_kilit as kl
    import runpy
    d = Path(sys.argv[1])
    args = sys.argv[2:]
    with kl.kisa_kilit(d / kl.DEVIR_ADI, 5):
        info = kl.sahip_bilgisi(d)
        if info and kl.alt_surec(info):
            kl.agac_kaydet(d, kl.ISCI, info["nesil"])
        elif izin := kl.canli_yetkisi(d):
            kl.agac_kaydet(d, kl.CANLI, izin)
        else:
            raise RuntimeError("kilit sahibi değişti")
    if args[:1] == [sys.executable] and Path(args[1]).name == "yayin_klip.py":
        sys.argv = args[1:]
        runpy.run_path(args[1], run_name="__main__")
        return 0
    return subprocess.call(args)


if __name__ == "__main__":
    if sys.argv[1] == "--watch":
        _watch(*(c.c_void_p(int(h)) for h in sys.argv[2:]))
    else:
        sys.exit(_worker())
