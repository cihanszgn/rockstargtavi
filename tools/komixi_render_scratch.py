"""One temporary render workspace: checked HLS writes and bounded own FFmpeg children."""
from __future__ import annotations
import pathlib,tempfile,contextlib,shutil,subprocess,time,stat,contextvars
from komixi_audio_cache import CacheBlocked,MAX_TEMP,RESERVE_D,RESERVE_C,MIB,_direct
HLS_LIMIT=256*MIB
CHILD_LIMIT=32*MIB
CHILD_STOP=MAX_TEMP-64*MIB
_ACTIVE=contextvars.ContextVar("komixi_render_scratch",default=None)
def current_budget():return _ACTIVE.get()
class ScratchBudget:
    def __init__(self,root,max_bytes=MAX_TEMP):
        self.root=pathlib.Path(root);self.limit=max_bytes;self.input_used=0
    def used(self):
        total=0
        for p in self.root.rglob('*'):
            s=p.lstat()
            if getattr(s,'st_file_attributes',0)&0x400 or p.is_symlink():raise CacheBlocked('render scratch link')
            if stat.S_ISREG(s.st_mode):total+=s.st_size
            elif not stat.S_ISDIR(s.st_mode):raise CacheBlocked('render scratch special file')
        return total
    def before_write(self,n):
        if type(n) is not int or n<0 or self.input_used+n>HLS_LIMIT or self.used()+n>self.limit:
            raise CacheBlocked('render HLS bounded scratch exhausted')
        self.input_used+=n
    def reserve_copy(self,n):
        if type(n) is not int or n<0 or self.used()+n>self.limit:raise CacheBlocked("render snapshot copy budget")
    def check(self):
        if self.used()>self.limit:raise CacheBlocked('render scratch size exceeded')
    def run_ffmpeg(self,args,*,outputs,cwd=None,timeout=1200,**kwargs):
        # Only declared outputs and exact job-owned paths. FFmpeg size limit is approximate;
        # watchdog reserves generous headroom and only kills this owned child on growth.
        cwd=pathlib.Path(cwd or self.root);cmd=list(args)
        targets=[]
        for name in outputs:
            q=(cwd/pathlib.Path(name)).absolute()
            if '..' in q.parts or self.root.resolve() not in q.resolve().parents or q.exists() and q.is_symlink():raise CacheBlocked('render output outside owned scratch')
            token=str(name)
            matches=[j for j,x in enumerate(cmd) if str(x)==token]
            if len(matches)!=1:raise CacheBlocked('exact FFmpeg output token unavailable')
            targets.append((matches[0],q))
        if not targets or self.used()+len(targets)*CHILD_LIMIT>=CHILD_STOP:raise CacheBlocked('render child reservation exhausted')
        for j,_ in sorted(targets,reverse=True):cmd[j:j]=['-fs',str(CHILD_LIMIT)]
        if kwargs.pop('capture_output',False):kwargs.update(stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        child=subprocess.Popen(cmd,cwd=str(cwd),**kwargs)
        end=time.monotonic()+timeout
        try:
            while True:
                try:
                    out,err=child.communicate(timeout=.05)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic()>=end or self.used()>CHILD_STOP or any(q.exists() and q.stat().st_size>CHILD_LIMIT+MIB for _,q in targets):
                        raise CacheBlocked('owned FFmpeg child exceeded render reservation')
            self.check()
            if any(q.exists() and q.stat().st_size>CHILD_LIMIT+MIB for _,q in targets):raise CacheBlocked('owned FFmpeg output exceeded size bound')
            return subprocess.CompletedProcess(cmd,child.returncode,out,err)
        finally:
            if child.poll() is None:
                child.kill();child.communicate()
@contextlib.contextmanager
def temporary_render():
    from drive_runtime import SCRATCH
    root=pathlib.Path(SCRATCH)
    if not root.is_dir() or not _direct(root):raise CacheBlocked('dedicated temporary render scratch unavailable')
    if shutil.disk_usage(root).free<RESERVE_D+MAX_TEMP or shutil.disk_usage(pathlib.Path('C:/')).free<RESERVE_C:raise CacheBlocked('temporary render disk reserve')
    with tempfile.TemporaryDirectory(prefix='komixi-render-',dir=root) as path:
        d=pathlib.Path(path);budget=ScratchBudget(d)
        token=_ACTIVE.set(budget)
        try:yield d,budget
        finally:_ACTIVE.reset(token)
