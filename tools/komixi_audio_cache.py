"""Komixi new audio cache routing; opt-in, no migration or eviction."""
from __future__ import annotations
import json, os, pathlib, re, shutil, stat, wave, uuid, tempfile, hashlib
GIB=2**30; MIB=2**20
PRODUCTION_WORK=pathlib.Path(r'C:\Cihan.Ai\.scratch\yayin-klip')
PRODUCTION_ROOT=pathlib.Path(r'D:\CioKomixiAudioCache')
MARKER='.komixi-audio-cache-v1.json'
ACTIVATION='.komixi-audio-d-activated-v1.json'
RESERVE_D=40*GIB; RESERVE_C=25*GIB; MAX_JOB=12*GIB; MAX_TOUR=12*GIB; MAX_TOTAL=64*GIB; MAX_TEMP=512*MIB
REPARSE=0x400; MAX_ENTRIES=50000; META_MIN=32768; ROW_LIMIT=2000
class CacheBlocked(RuntimeError): pass

def _direct(p):
    p=pathlib.Path(p).absolute()
    for x in [*reversed(p.parents),p]:
        try:s=x.lstat()
        except FileNotFoundError:continue
        except OSError as e:raise CacheBlocked('audio cache path unavailable') from e
        if stat.S_ISLNK(s.st_mode) or getattr(s,'st_file_attributes',0)&REPARSE:raise CacheBlocked('audio cache link/reparse denied')
    try:
        if p.resolve(strict=False)!=p:raise CacheBlocked('audio cache path not canonical')
    except OSError as e:raise CacheBlocked('audio cache path unavailable') from e
    return p

def _mkdir(p):
    p=_direct(p)
    try:p.mkdir(parents=True,exist_ok=True)
    except OSError as e:raise CacheBlocked('audio cache create denied') from e
    return _direct(p)

def _size(root):
    try:return _size_impl(root)
    except OSError as e:raise CacheBlocked('audio cache inventory unavailable') from e

def _size_impl(root):
    root=_direct(root)
    if not root.exists():return 0
    result=0;stack=[root];count=0
    while stack:
        with os.scandir(stack.pop()) as entries:
            for e in entries:
                count+=1
                if count>MAX_ENTRIES:raise CacheBlocked('audio cache inventory limit exceeded')
                st=e.stat(follow_symlinks=False)
                if stat.S_ISLNK(st.st_mode) or getattr(st,'st_file_attributes',0)&REPARSE:raise CacheBlocked('audio cache link/reparse denied')
                if stat.S_ISDIR(st.st_mode):stack.append(e.path)
                elif stat.S_ISREG(st.st_mode):
                    # Windows DirEntry.stat may return st_nlink=0; stat the actual file.
                    st=os.stat(e.path,follow_symlinks=False)
                    if st.st_nlink!=1:raise CacheBlocked('audio cache hardlink denied')
                    result+=st.st_size
                else:raise CacheBlocked('audio cache nonregular object')
    return result

def _pcm_format(p):
    with wave.open(str(p),'rb') as f:
        fmt=[f.getframerate(),f.getnchannels(),f.getsampwidth(),f.getnframes()]
        if fmt[:3]!=[16000,1,2] or fmt[3]<1:raise CacheBlocked('audio cache format/length mismatch')
        remaining=fmt[3]*2
        while remaining:
            data=f.readframes(min(131072,remaining//2))
            if not data or len(data)%2 or len(data)>remaining:raise CacheBlocked('audio cache truncated PCM length')
            remaining-=len(data)
        return fmt

def _wav_ok(p,seconds):
    p=_direct(p);s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:raise CacheBlocked('audio cache not a private regular file')
    try:
        fmt=_pcm_format(p)
        if not max(1,int((seconds-1)*16000))<=fmt[3]<=int((seconds+1)*16000):raise CacheBlocked('audio cache format/length mismatch')
    except (OSError,EOFError,wave.Error) as e:raise CacheBlocked('audio cache header unreadable') from e


def _atomic_json(path,doc):
    path=_direct(path)
    try:
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=path.parent,prefix=path.name+'.',suffix='.part',delete=False) as f:
            tmp=pathlib.Path(f.name);json.dump(doc,f);f.flush();os.fsync(f.fileno())
        _direct(path);os.replace(tmp,path)
    except OSError as e:raise CacheBlocked('audio receipt write failed; hold') from e

def _audio_receipt(p,*,write=False):
    p=_direct(p); marker=_direct(p.with_suffix(p.suffix+'.receipt.json'))
    try:
        before=p.stat()
        if before.st_nlink!=1 or not stat.S_ISREG(before.st_mode):raise ValueError('linked media')
        with p.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
        after=p.stat()
        if (before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):raise ValueError('media changed')
        fmt=_pcm_format(p)
        doc={'version':1,'sha256':digest,'bytes':before.st_size,'filename':p.name,'pcm':fmt}
        if write:
            if marker.exists():
                if marker.stat().st_nlink!=1 or json.loads(marker.read_text(encoding='utf8'))!=doc:raise ValueError('existing receipt mismatch')
            else:_atomic_json(marker,doc)
        elif not marker.is_file() or marker.stat().st_nlink!=1 or json.loads(marker.read_text(encoding='utf8'))!=doc:raise ValueError('receipt mismatch')
        return doc
    except (OSError,ValueError,TypeError,EOFError,wave.Error) as e:raise CacheBlocked('managed audio receipt missing/mismatched; preserve bytes') from e

class TourLedger:
    """One shared admission lock for all roots/tours. Reserve peak AND cumulative
    exposure before writes; crash or failure retains the full reservation."""
    def __init__(self,root,tour,limit):
        if not isinstance(tour,str) or not re.fullmatch(r'[a-f0-9]{32}',tour):raise CacheBlocked('unknown audio cache tour identity')
        self.root=root;self.tour=tour;self.limit=limit;self.path=root/'.rounds'/(tour+'.json')
    @staticmethod
    def read_path(path):
        path=_direct(path)
        if not path.exists():return {},None
        def unique(pairs):
            d=dict(pairs)
            if len(d)!=len(pairs):raise ValueError('duplicate ledger key')
            return d
        try:
            if path.stat().st_nlink!=1 or path.stat().st_size>2*MIB:raise ValueError('linked/oversized ledger')
            doc=json.loads(path.read_text(encoding='utf8'),object_pairs_hook=unique)
            limit=doc['limit'];rows=doc['reservations']
            if doc.get('version')!=3 or doc.get('tour')!=path.stem or type(limit) is not int or not 0<limit<=MAX_TOUR:raise ValueError('ledger identity')
            if not isinstance(rows,dict) or len(rows)>ROW_LIMIT or any(not re.fullmatch(r'[a-f0-9]{32}',k) or not isinstance(v,dict) or set(v)!={'bytes','complete','target','actual'} or type(v['bytes']) is not int or type(v['complete']) is not bool or type(v['actual']) is not int or not 0<=v['actual']<=v['bytes']<=limit or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*/[a-f0-9]{20}\.wav',v['target']) for k,v in rows.items()) or sum(v['bytes'] for v in rows.values())>limit:raise ValueError('ledger range')
            return rows,limit
        except (OSError,ValueError,TypeError,AttributeError,KeyError) as e:raise CacheBlocked('audio tour ledger invalid; hold') from e
    def _read(self):
        rows,limit=self.read_path(self.path)
        if limit is not None and limit!=self.limit:raise CacheBlocked('audio tour ledger invalid; hold')
        return rows
    def _doc(self,rows):return {'version':3,'tour':self.tour,'limit':self.limit,'reservations':rows}
    def _write(self,rows):_atomic_json(self.path,self._doc(rows))
    def outstanding(self):
        rows=[]
        for i,p in enumerate(self.path.parent.glob('*.json')):
            if i>=MAX_ENTRIES:raise CacheBlocked('audio ledger inventory limit')
            if not re.fullmatch(r'[a-f0-9]{32}',p.stem):raise CacheBlocked('unknown audio ledger; hold')
            values,_=self.read_path(p);rows.extend(v for v in values.values() if not v['complete'])
            if len(rows)>MAX_ENTRIES:raise CacheBlocked('audio outstanding limit')
        return rows
    def reserve(self,policy,target,wav_bytes):
        from klip_kilit import kisa_kilit,KilitDolu
        try:
            _mkdir(self.path.parent)
            with kisa_kilit(_direct(self.root/'.admission'),5):
                if target.exists():raise CacheBlocked('audio target appeared; retry read')
                identity=target.parent.parent.name+'/'+target.name
                rows=self._read();pending=self.outstanding()
                if any(not v['complete'] for v in rows.values()):raise CacheBlocked('audio tour budget pending reservation; hold')
                if any(v['target']==identity for v in pending):raise CacheBlocked('audio key already reserved; hold')
                # Inventory plus full outstanding exposures deliberately double counts
                # their already-written portion, never undercounts concurrent peak.
                job=_size(target.parent.parent);total=_size(self.root)
                reserved=sum(v['bytes'] for v in pending)
                job_reserved=sum(v['bytes'] for v in pending if v['target'].split('/')[0]==target.parent.parent.name)
                rid=uuid.uuid4().hex
                probe={**rows,rid:{'bytes':self.limit,'complete':False,'target':identity,'actual':self.limit}}
                meta=META_MIN+2*len(json.dumps(self._doc(probe),ensure_ascii=True).encode('utf8'))
                cap=min(policy.max_temp,policy.max_job-job-job_reserved-wav_bytes-meta,policy.max_total-total-reserved-wav_bytes-meta)
                if cap<2*wav_bytes:raise CacheBlocked('audio cache job/global budget full')
                cap=min(cap,self.limit-sum(v['bytes'] for v in rows.values())-wav_bytes-meta)
                if cap<2*wav_bytes or len(rows)>=ROW_LIMIT:raise CacheBlocked('audio scheduled tour budget full')
                policy._check_free(reserved+wav_bytes+cap+meta)
                rows[rid]={'bytes':wav_bytes+cap+meta,'complete':False,'target':identity,'actual':0};self._write(rows)
                return rid,cap,meta
        except (OSError,KilitDolu) as e:raise CacheBlocked('audio tour ledger busy; hold') from e
    def charge_transfer(self,policy,key,bytes_needed):
        """Conservative cumulative charge BEFORE external copy, never refunded
        for failures/crashes. Uses the SAME R4 global admission/tour ledger."""
        from klip_kilit import kisa_kilit,KilitDolu
        if not re.fullmatch(r'[a-f0-9]{64}',key) or type(bytes_needed) is not int or not 0<bytes_needed<=32*MIB:
            raise CacheBlocked('invalid external audio charge')
        try:
            _mkdir(self.path.parent)
            with kisa_kilit(_direct(self.root/'.admission'),5):
                rows=self._read();pending=self.outstanding()
                rid=uuid.uuid4().hex;meta=META_MIN+2*len(json.dumps(self._doc(rows),ensure_ascii=True).encode('utf8'))
                charge=bytes_needed+meta
                if len(rows)>=ROW_LIMIT or sum(v['bytes'] for v in rows.values())+charge>self.limit:
                    raise CacheBlocked('external audio cumulative tour budget full')
                if _size(self.root)+sum(v['bytes'] for v in pending)+charge>policy.max_total or charge>policy.max_job:
                    raise CacheBlocked('external audio global budget full')
                policy._check_free(sum(v['bytes'] for v in pending)+charge)
                rows[rid]={'bytes':charge,'complete':True,'target':'drive-'+key[:20]+'/'+key[:20]+'.wav','actual':bytes_needed};self._write(rows)
                return rid
        except (OSError,KilitDolu) as e:raise CacheBlocked('external audio ledger busy; hold') from e
    def abandon_exact(self,rid,prior,actual):
        """Retire only the exact failed reservation; full charged bytes never refunded."""
        from klip_kilit import kisa_kilit,KilitDolu
        if not isinstance(prior,dict) or set(prior)!={'bytes','complete','target','actual'} or prior['complete'] is not False or prior['actual']!=0 or type(actual) is not int or not 0<actual<=prior['bytes']:raise CacheBlocked('exact abandoned reservation identity')
        final={**prior,'complete':True,'actual':actual}
        try:
            with kisa_kilit(_direct(self.root/'.admission'),5):
                rows=self._read()
                if rows.get(rid)==final:return
                if rows.get(rid)!=prior:raise CacheBlocked('abandoned reservation changed')
                rows[rid]=final;self._write(rows)
        except (OSError,KilitDolu) as e:raise CacheBlocked('abandoned reservation held') from e
    def complete(self,rid,actual,charged):
        from klip_kilit import kisa_kilit,KilitDolu
        try:
            with kisa_kilit(_direct(self.root/'.admission'),5):
                rows=self._read()
                if rid not in rows or type(actual) is not int or type(charged) is not int or not 0<=actual<=charged<=rows[rid]['bytes']:raise CacheBlocked('invalid audio receipt')
                if rows[rid]['complete']:
                    if rows[rid]['actual']!=actual or rows[rid]['bytes']!=charged:raise CacheBlocked('audio receipt already completed with different bytes')
                    return
                rows[rid].update(bytes=charged,complete=True,actual=actual);self._write(rows)
        except (OSError,KilitDolu) as e:raise CacheBlocked('audio tour ledger busy; hold') from e

class Policy:
    def __init__(self,work,root,c_drive,d_drive,*,reserve_d=RESERVE_D,reserve_c=RESERVE_C,max_job=MAX_JOB,max_total=MAX_TOTAL,max_temp=MAX_TEMP,max_tour=MAX_TOUR,tour=None,hold=False,disk_usage=shutil.disk_usage):
        self.work=_direct(work);self.root=_direct(root);self.c_drive=pathlib.Path(c_drive);self.d_drive=pathlib.Path(d_drive)
        self.reserve_d=reserve_d;self.reserve_c=reserve_c;self.max_job=max_job;self.max_total=max_total;self.max_temp=max_temp;self.disk_usage=disk_usage;self.tour=tour or uuid.uuid4().hex;self.max_tour=max_tour;self.hold=hold
        if self.root==self.work or self.work in self.root.parents:raise CacheBlocked('audio cache must be separate')
        self.ready=False
    def _ensure_root(self):
        if self.ready:return
        if self.root.exists():
            try:
                marker=_direct(self.root/MARKER); v=json.loads(marker.read_text(encoding='utf8'))
                if marker.stat().st_nlink!=1 or v!={'version':1,'owner':'komixi-audio-cache'}:raise CacheBlocked('audio cache ownership unknown')
            except (OSError,ValueError,TypeError) as e:raise CacheBlocked('audio cache ownership unknown') from e
        else:
            self._check_free(META_MIN)
            _mkdir(self.root)
            try:
                with (self.root/MARKER).open('x',encoding='utf8') as f:json.dump({'version':1,'owner':'komixi-audio-cache'},f)
            except OSError as e:raise CacheBlocked('audio cache ownership creation failed') from e
        self.ready=True
        self.total=_size(self.root)
    def _check_free(self,need):
        try:
            if self.disk_usage(self.c_drive).free<self.reserve_c:raise CacheBlocked('C reserve insufficient')
            if self.disk_usage(self.d_drive).free<self.reserve_d+need:raise CacheBlocked('D reserve insufficient')
        except OSError as e:raise CacheBlocked('required audio cache drive unavailable') from e
    def path(self,folder,filename,seconds):
        folder=_direct(folder)
        if folder.parent!=self.work/'dokum' or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*',folder.name) or '..' in folder.name or not re.fullmatch(r'[a-f0-9]{20}\.wav',filename):raise CacheBlocked('invalid audio cache identity')
        old=_direct(folder/'ses'/filename);new=_direct(self.root/folder.name/'ses'/filename)
        if old.exists() and new.exists():raise CacheBlocked('duplicate C/D complete audio key')
        if old.exists():_wav_ok(old,seconds);return old,None
        if self.hold and not new.exists():raise CacheBlocked('audio cache acquisition paused; retain existing refs')
        self._ensure_root()
        if new.exists():_wav_ok(new,seconds);_audio_receipt(new);return new,None
        # Worst-case WAV output + bounded HLS temp per chunk, all on D.
        wav_bytes=int(seconds*32000)+65536
        ledger=TourLedger(self.root,self.tour,self.max_tour);rid,allowance,meta=ledger.reserve(self,new,wav_bytes)
        _mkdir(new.parent)
        return new,Chunk(self,new,wav_bytes,allowance,ledger,rid,meta,seconds)
class Chunk:
    def __init__(self,policy,target,wav_bytes,allowance,ledger,rid,meta,seconds):
        self.policy=policy;self.target=target;self.wav_bytes=wav_bytes;self.allowance=allowance;self.ledger=ledger;self.rid=rid;self.meta=meta;self.seconds=seconds;self.temp_written=0;self.final_written=False
    def complete(self,p):
        p=_direct(p)
        exact=self.target.with_suffix(f'.delikli-{self.rid}.wav')
        if p not in (self.target,exact):raise CacheBlocked('audio result outside D cache or incorrect identity')
        self.verify(p);_wav_ok(p,self.seconds)
        rec=_audio_receipt(p,write=True)
        self.ledger.complete(self.rid,rec['bytes'],rec['bytes']+self.temp_written+self.meta)
    def temp_capacity(self,td,target):
        used=_size(td)
        if target.exists():used-=target.stat().st_size
        cap=min(self.allowance-used,self.allowance-self.temp_written)
        if cap<=0:raise CacheBlocked('HLS temporary audio budget full')
        self.policy._check_free(cap+self.wav_bytes)
        return cap
    def group_capacity(self,seconds):
        # Managed decoder output is RAM only, never disk temp. Bound each
        # group's *actual* requested intersection, not the whole chunk per retry.
        if not 0<seconds<=self.seconds+.001:raise CacheBlocked('HLS group requested duration outside chunk')
        cap=min(self.wav_bytes,int(seconds*32000)+65536)
        if cap<int(seconds*32000):raise CacheBlocked('HLS group PCM bound insufficient')
        return cap
    def before_write(self,bytes_needed):
        if type(bytes_needed) is not int or bytes_needed<0 or self.temp_written+bytes_needed>self.allowance:raise CacheBlocked('HLS cumulative temporary audio budget full')
        self.policy._check_free(self.wav_bytes+bytes_needed)
        self.temp_written+=bytes_needed
    def before_final(self,bytes_needed):
        if self.final_written or not 0<bytes_needed<=self.wav_bytes:raise CacheBlocked('audio final write budget/identity')
        self.policy._check_free(bytes_needed+self.meta);self.final_written=True
    def publish(self,tmp,target):
        tmp=_direct(tmp);target=_direct(target)
        if target not in (self.target,self.target.with_suffix(f'.delikli-{self.rid}.wav')):raise CacheBlocked('audio target identity mismatch')
        expected_tmp=target.with_suffix(f'.{self.rid}.part.wav')
        if tmp!=expected_tmp or not self.final_written:raise CacheBlocked('audio temporary identity mismatch')
        if tmp.with_suffix(tmp.suffix+'.receipt.json').exists():raise CacheBlocked('managed temporary receipt collision; preserve')
        self.verify(tmp);_wav_ok(tmp,self.seconds)
        if target.exists() or target.with_suffix(target.suffix+'.receipt.json').exists():raise CacheBlocked('audio target/receipt collision; preserve')
        # Windows non-replacing rename is atomic. POSIX synthetic test path
        # uses an exclusive hardlink followed by removal of the generated temp.
        if os.name=='nt':tmp.rename(target)
        else:os.link(tmp,target);tmp.unlink()
    def verify(self,p):
        p=_direct(p)
        if p.parent!=self.target.parent:raise CacheBlocked('audio result outside D cache')
        if p.exists() and p.stat().st_size>self.wav_bytes:raise CacheBlocked('audio output budget exceeded')
        self.policy._check_free(0)

def _activation(work,root,*,create=False):
    # Tiny durable C metadata, written BEFORE granting any D acquisition.
    # D disconnection and rollback of both config flags cannot erase it.
    marker=_direct(work/ACTIVATION);doc={'version':1,'owner':'komixi-audio-cache','root':str(root)}
    try:
        st=marker.lstat()
    except FileNotFoundError:
        if not create:return False
        try:
            with marker.open('x',encoding='utf8') as f:
                json.dump(doc,f);f.flush();os.fsync(f.fileno())
        except FileExistsError:pass
        except OSError as e:raise CacheBlocked('audio activation marker write failed; hold') from e
        try:st=marker.lstat()
        except OSError as e:raise CacheBlocked('audio activation marker unavailable; hold') from e
    except OSError as e:raise CacheBlocked('audio activation marker unavailable; hold') from e
    try:
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>4096 or json.loads(marker.read_text(encoding='utf8'))!=doc:raise ValueError('activation identity')
    except (OSError,ValueError,TypeError) as e:raise CacheBlocked('audio activation marker invalid; hold') from e
    return True

def production_policy(dizin,cfg):
    enabled=cfg.get('audio_cache_d',False);hold=cfg.get('audio_cache_hold',False)
    if type(enabled) is not bool or type(hold) is not bool:raise CacheBlocked('invalid audio cache opt-in')
    canonical=pathlib.Path(dizin).absolute()==PRODUCTION_WORK
    if not enabled and not hold:
        if not canonical:return None
        if not _activation(PRODUCTION_WORK,PRODUCTION_ROOT):
            # Any older managed root also forces hold, never a silent C fallback.
            try:PRODUCTION_ROOT.lstat()
            except FileNotFoundError:return None
            except OSError as e:raise CacheBlocked('audio managed root unavailable; hold') from e
        hold=True
    # Opt-in is only for actual canonical managed work root, never fixture, alternate CLI alias or another project.
    if os.name!='nt' or not canonical:raise CacheBlocked('D audio policy requires canonical Komixi work root')
    from klip_kilit import sahip_bilgisi
    info=sahip_bilgisi(PRODUCTION_WORK) or {};tour=info.get('tur') or info.get('nesil')
    if not isinstance(tour,str) or not re.fullmatch(r'[a-f0-9]{32}',tour) or not info.get('pid'):raise CacheBlocked('audio cache requires active identifiable Komixi lock')
    policy=Policy(PRODUCTION_WORK,PRODUCTION_ROOT,pathlib.Path('C:/'),pathlib.Path('D:/'),tour=tour,hold=hold)
    if enabled and not hold:
        # Refuse if even the marker cannot be safely persisted. Legacy read hits
        # remain byte-for-byte intact, but no D write is authorized yet.
        try:
            if shutil.disk_usage(policy.c_drive).free<policy.reserve_c+META_MIN:raise CacheBlocked('C reserve insufficient for activation')
        except OSError as e:raise CacheBlocked('C activation reserve unavailable') from e
        _activation(PRODUCTION_WORK,PRODUCTION_ROOT,create=True)
    return policy

def is_managed(path):
    p=pathlib.Path(path).absolute();return PRODUCTION_ROOT in p.parents

def require_managed(path):
    p=pathlib.Path(path)
    if is_managed(p):
        _direct(p)
        try:
            if not p.is_file() or p.stat().st_nlink!=1:raise CacheBlocked('managed D audio reference unavailable')
            _audio_receipt(p)
        except OSError as e:raise CacheBlocked('managed D audio reference unavailable') from e
    return p

def validate_clip_refs(clip):
    for key in ('konusma_ses_referansi','konusma_son_ses_referansi'):
        ref=clip.get(key)
        if isinstance(ref,dict) and ref.get('dosya'):require_managed(ref['dosya'])
