"""Staged mount transport, signed independent receipts and bounded local leases.
Not wired to live Komixi; no credential access or network API in this module."""
from __future__ import annotations
import base64, contextlib, hashlib, json, os, pathlib, re, secrets, shutil, stat, time, wave
from dataclasses import asdict
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature
from drive_receipt_contract import Chunk, DriveHold, valid_chunk, require

MAX_CHUNK=16*1024**2
MAX_TOUR=12*1024**3
MIN_C=25*1024**3
MIN_C_MOUNT=40*1024**3
MIN_SCRATCH=40*1024**3
META=64*1024
REPARSE=0x400

def canonical(doc):
    return json.dumps(doc,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode('ascii')
def digest(doc):return hashlib.sha256(canonical(doc)).hexdigest()
def direct(p):
    p=pathlib.Path(p).absolute()
    require(p==p.resolve(),'noncanonical path')
    for x in [p,*p.parents]:
        try:s=x.lstat()
        except FileNotFoundError:continue
        require(not stat.S_ISLNK(s.st_mode) and not getattr(s,'st_file_attributes',0)&REPARSE,'reparse path')
    return p
def regular(p):
    p=direct(p);s=p.lstat();require(stat.S_ISREG(s.st_mode) and s.st_nlink==1,'not private regular file');return p
def atomic(path,doc):
    path=direct(path);raw=canonical(doc);require(len(raw)<=META,'metadata too large')
    tmp=path.with_name(path.name+'.'+secrets.token_hex(8)+'.part')
    with tmp.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
def read(path):
    p=regular(path);require(p.stat().st_size<=META,'metadata too large')
    return json.loads(p.read_bytes())
def identity(path):
    s=regular(path).stat();return [s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]
def exact_unlink(path,expected):
    require(identity(path)==expected,"file identity changed");regular(path).unlink()
def media(path):
    try:return _media(path)
    except (wave.Error,EOFError) as e:raise DriveHold("malformed WAV") from e
def _media(path):
    p=regular(path);before=p.stat();require(0<before.st_size<=MAX_CHUNK,'size cap')
    with p.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
    with p.open('rb') as f:md5=hashlib.file_digest(f,'md5').hexdigest()
    with wave.open(str(p),'rb') as f:
        require((f.getnchannels(),f.getsampwidth(),f.getframerate(),f.getcomptype())==(1,2,16000,'NONE'),'PCM format')
        count=f.getnframes();require(0<count<=330*16000,'PCM duration')
        rem=count*2;h=hashlib.sha256()
        while rem:
            data=f.readframes(min(131072,rem//2));require(bool(data) and len(data)%2==0 and len(data)<=rem,'PCM truncated');h.update(data);rem-=len(data)
    after=p.stat();require((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns),'changed during read')
    return {'size':before.st_size,'sha256':sha,'md5':md5,'pcm_sha256':h.hexdigest(),'frames':count}
def matches(p,c):
    got=media(p);require(all(got[k]==c[k] for k in ('size','sha256','md5','pcm_sha256')),'media digest mismatch')
    require(abs(got['frames']/16000-(c['end']-c['start']))<=1,'timeline mismatch')
def signature_only(envelope,public_key):
    require(isinstance(envelope,dict) and set(envelope)=={'payload','signature'},'signature envelope')
    doc=envelope['payload']
    try:public_key.verify(base64.b64decode(envelope['signature'],validate=True),canonical(doc))
    except (InvalidSignature,ValueError,TypeError) as e:raise DriveHold('signature invalid') from e
    return doc
def signed(envelope,public_key,*,now,kind,future_skew=0):
    doc=signature_only(envelope,public_key)
    # Only direct reopen callers opt in to a measured, bounded two-second clock skew.
    require(type(future_skew) is int and (future_skew==0 or (future_skew==2 and kind=='reopen')),'receipt skew policy')
    require(doc.get('kind')==kind and type(doc.get('issued')) is int and type(doc.get('expires')) is int and doc['issued']<=now+future_skew and now<=doc['expires'] and doc['issued']<=doc['expires']<=doc['issued']+1800,'receipt time/kind')
    return doc
def copy_exact(src,dst,c):
    src=regular(src);dst=direct(dst)
    matches(src,c)
    if dst.exists():matches(dst,c);return
    # exclusive creation: ambiguous interrupted upload remains held, not replaced
    with src.open('rb') as a,dst.open('xb') as b:
        remaining=c['size']
        while remaining:
            data=a.read(min(256*1024,remaining));require(bool(data),'short source');b.write(data);remaining-=len(data)
        require(not a.read(1),'source grew');b.flush();os.fsync(b.fileno())
    matches(dst,c)
class LeaseStore:
    """One pending chunk globally; metadata survives restart. No auto stale-lock
    break, no mount-only eviction, no persistent local payload on successful release."""
    def __init__(self,*,control,scratch,mount,owner,parent,public_key,c_drive, scratch_drive,disk_usage=shutil.disk_usage,mount_guard=None,direct_transport=False):
        self.control=direct(control);self.scratch=direct(scratch);self.mount=None if direct_transport else direct(mount);self.direct_transport=bool(direct_transport)
        roots=(self.control,self.scratch) if direct_transport else (self.control,self.scratch,self.mount)
        require(len(set(roots))==len(roots) and not any(a in b.parents for a in roots for b in roots if a!=b),'overlapping roots')
        require(isinstance(public_key,Ed25519PublicKey),'pinned key required')
        for p in roots:require(p.is_dir(),'authorized root missing')
        self.owner=owner;self.parent=parent;self.key=public_key;self.c_drive=c_drive;self.scratch_drive=scratch_drive;self.disk_usage=disk_usage;self.mount_guard=mount_guard
        self.state=self.control/'pending.json';self.lock=self.control/'lease.lock';self.decode=self.control/'decode-pending.json'
    @contextlib.contextmanager
    def held(self):
        with self.guard(self.lock):yield
    @contextlib.contextmanager
    def guard(self,path):
        path=direct(path);token=secrets.token_hex(32)
        try:f=path.open('xb')
        except FileExistsError as e:raise DriveHold('lease busy or crash; reconcile') from e
        with f:f.write(token.encode('ascii'));f.flush();os.fsync(f.fileno())
        ident=identity(path)
        try:yield token
        finally:
            require(regular(path).read_bytes()==token.encode('ascii'),'lock ownership changed')
            exact_unlink(path,ident)
    def verify_mapping(self):
        return self.mount_guard() if self.mount_guard is not None else None
    def _free(self,need):
        require(0<=need<=MAX_CHUNK+META,'reservation size')
        c_need=MIN_C_MOUNT+need+META if self.mount_guard is not None else MIN_C+META
        require(self.disk_usage(self.c_drive).free>=c_need and self.disk_usage(self.scratch_drive).free>=MIN_SCRATCH+need,'local disk reserve')
    def _paths(self,key):
        require(bool(re.fullmatch(r'[a-f0-9]{64}',key)),'key')
        return direct(self.scratch/(key+'.wav')),None if self.direct_transport else direct(self.mount/(key+'.wav')),direct(self.control/(key+'.receipt.json'))
    def request(self,chunk:Chunk,*,now=None,decode_nonce=None):
        valid_chunk(chunk);now=int(time.time() if now is None else now)
        with self.held():
            local,remote,receipt=self._paths(chunk.key)
            if self.decode.exists():require(decode_nonce is not None and read(self.decode).get('nonce')==decode_nonce,'decode owner mismatch')
            if self.state.exists():
                old=read(self.state);require(old['chunk']==asdict(chunk),'one pending chunk limit');return old
            require(not local.exists(),'untracked scratch payload')
            require(not receipt.exists(),'already committed; use reopen')
            self._free(chunk.size+META)
            doc={'kind':'pending','owner':self.owner,'parent':self.parent,'chunk':asdict(chunk),'nonce':secrets.token_hex(32),'created':now}
            atomic(self.state,doc);return doc
    def pending_path(self,request):
        require(read(self.state)==request,'pending identity')
        return self._paths(request['chunk']['key'])[0]
    def bind_pending(self,request):
        with self.held():
            require(read(self.state)==request,'pending identity')
            local,_,_=self._paths(request['chunk']['key']);matches(local,request['chunk'])
            side=self.control/'pending-local.identity.json';doc={'request_sha256':digest(request),'identity':identity(local)}
            if side.exists():require(read(side)==doc,'pending local identity changed')
            else:atomic(side,doc)
    def publish(self,request,admission,*,now=None):
        now=int(time.time() if now is None else now)
        with self.held():
            require(read(self.state)==request,'pending identity')
            d=signed(admission,self.key,now=now,kind='admission')
            c=request['chunk'];require(d.get('request_sha256')==digest(request) and d.get('owner')==self.owner and d.get('parent')==self.parent,'admission binding')
            require(type(d.get('quota_free')) is int and type(d.get('reserve')) is int and d['reserve']>=0 and d['quota_free']>=c['size']+d['reserve'],'authoritative quota')
            local,remote,_=self._paths(c['key']);self._free(c['size']+META)
            mapping=self.verify_mapping();copy_exact(local,remote,c)
            require(self.verify_mapping()==mapping,'mapping changed during upload; hold')
            # still pending until independent signed metadata confirmation
    def accept(self,request,envelope,*,now=None):
        now=int(time.time() if now is None else now)
        with self.held():
            require(read(self.state)==request,'pending identity')
            d=signed(envelope,self.key,now=now,kind='receipt');c=request['chunk']
            require(d.get('request_sha256')==digest(request) and d.get('owner')==self.owner and d.get('parent')==self.parent and d.get('private') is True and d.get('file_id'),'receipt binding')
            require(d.get('size')==c['size'] and d.get('sha256')==c['sha256'] and d.get('md5')==c['md5'],'remote content evidence')
            local,remote,receipt=self._paths(c['key']);matches(local,c)
            if receipt.exists():
                old=signature_only(read(receipt),self.key)
                require(all(old.get(k)==d.get(k) for k in ('kind','request_sha256','owner','parent','private','file_id','size','sha256','md5')),'conflicting receipt')
                if read(receipt)!=envelope:atomic(receipt,envelope)
            else:atomic(receipt,envelope)
    def release(self,request,*,lease_refs,queued_local_consumers,now=None):
        now=int(time.time() if now is None else now)
        with self.held():
            require(read(self.state)==request,'pending identity')
            require(type(lease_refs) is int and lease_refs==0 and type(queued_local_consumers) is int and queued_local_consumers==0,'active references')
            c=request['chunk'];local,remote,receipt=self._paths(c['key'])
            d=signed(read(receipt),self.key,now=now,kind='receipt')
            require(d.get('request_sha256')==digest(request) and d.get('private') is True and d.get('owner')==self.owner and d.get('parent')==self.parent and d.get('sha256')==c['sha256'] and d.get('md5')==c['md5'] and d.get('size')==c['size'],'persisted receipt binding')
            # Crash after cleanup but before journal removal: idempotent.
            side=direct(self.control/'pending-local.identity.json')
            if local.exists():
                bound=read(side);require(bound.get('request_sha256')==digest(request),'pending local binding missing')
                matches(local,c);exact_unlink(local,bound['identity'])
            if side.exists():
                require(read(side).get('request_sha256')==digest(request),'pending local binding changed');exact_unlink(side,identity(side))
            self.state.unlink()
    def reopen(self,chunk:Chunk,fresh_receipt,*,now=None,consumer=None):
        now=int(time.time() if now is None else now);c=asdict(chunk);valid_chunk(chunk)
        with self.held():
            local,remote,receipt=self._paths(chunk.key)
            require(not self.decode.exists(),'decode pending')
            require(isinstance(consumer,str) and re.fullmatch(r'[a-f0-9]{64}',consumer),'consumer nonce missing')
            require(not self.state.exists(),'exclusive restore lease busy; reconcile')
            old=signature_only(read(receipt),self.key);d=signed(fresh_receipt,self.key,now=now,kind='reopen')
            require(old.get('kind')=='receipt' and old.get('owner')==self.owner and old.get('parent')==self.parent and old.get('sha256')==c['sha256'] and old.get('size')==c['size'],'historical receipt binding')
            require(d.get('file_id')==old.get('file_id') and d.get('chunk_key')==chunk.key and d.get('owner')==self.owner and d.get('parent')==self.parent and d.get('private') is True and d.get('size')==chunk.size and d.get('sha256')==chunk.sha256 and d.get('md5')==chunk.md5,'fresh reopen evidence')
            lease={'kind':'reopen','owner':self.owner,'parent':self.parent,'chunk':c,'evidence':fresh_receipt,'consumer':consumer}
            require(not local.exists(),'untracked scratch payload')
            mapping=self.verify_mapping()
            self._free(chunk.size+META);atomic(self.state,lease)
            self._free(chunk.size+META);copy_exact(remote,local,c)
            require(self.verify_mapping()==mapping,'mapping changed during restore; hold')
            lease['local_identity']=identity(local);atomic(self.state,lease);return local
    def release_reopen(self,*,lease_refs,queued_local_consumers,consumer=None,now=None):
        now=int(time.time() if now is None else now)
        with self.held():
            require(type(lease_refs) is int and lease_refs==0 and type(queued_local_consumers) is int and queued_local_consumers==0,'active references')
            lease=read(self.state);require(lease.get('kind')=='reopen' and consumer is not None and lease.get('consumer')==consumer,'reopen consumer mismatch')
            c=lease['chunk'];local,remote,receipt=self._paths(c['key'])
            d=signed(lease['evidence'],self.key,now=now,kind='reopen',future_skew=2 if self.direct_transport else 0)
            old=signature_only(read(receipt),self.key)
            require(d.get('file_id')==old.get('file_id') and d.get('chunk_key')==c['key'] and d.get('owner')==self.owner and d.get('parent')==self.parent and d.get('private') is True and d.get('size')==c['size'] and d.get('sha256')==c['sha256'] and d.get('md5')==c['md5'],'reopen release binding')
            if local.exists():
                matches(local,c);exact_unlink(local,lease["local_identity"])
            self.state.unlink()

