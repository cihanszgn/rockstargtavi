"""Explicit final-only Hype execution context. Ordinary scheduler never sets it."""
import os, re, json, pathlib, time, secrets, hashlib, stat
from drive_lease_store import require, digest, regular, identity
from komixi_prepost_claim import VOD,ANALYSIS,readiness,verify_acceptance,validate_claim,candidate_id
from komixi_final_only_context import FinalOnlyContext,FinalOnlyArchiveBroker
_scope=None
_PIN={'vod':VOD,'analysis_sha256':ANALYSIS}
def set_scope(auth,pin):
    global _scope
    require(_scope is None and pin==_PIN and isinstance(auth,str) and re.fullmatch(r'[a-f0-9]{64}',auth),'explicit one-time Hype authorization digest')
    _scope=auth
def active_scope():return _scope
def _archive(work,cfg,verify):
    from drive_mp4_archive import temporary_archive
    a=temporary_archive(work,cfg,verified_identity=verify)
    require(a is not None,'existing owner archive identity unavailable')
    return a
def _deny(_):raise RuntimeError('readiness is not sender authority')
def _gate(social,*,allow_existing):
    import komixi_local_origin as o
    d,a,origin=o.local_ready_preflight(social,allow_existing=allow_existing)
    h=origin.head()
    require(origin.release_head(d['origin_revision'],h)==h and origin.head()==h,'current exact release/guard ancestry')
    return d,a,origin
def _context(social,work,cfg):
    require(_scope is not None,'explicit final-only scope missing')
    d,a,origin=_gate(social,allow_existing=False)
    ar=_archive(work,cfg,_deny)
    require(ar.broker.activation==d['activation'],'same protected sealed identity')
    return FinalOnlyContext(broker=ar.broker,server_key=ar.key,sender_key=ar.sender_key,activation=d['activation'],owner=ar.owner,parent=ar.parent,recovery_pin=_PIN,authorization_sha256=_scope),d,a
def readiness_hint(social,work,cfg):
    # Parent/child initial route is read-only; no fake lock or render permission.
    ctx,d,a=_context(social,work,cfg)
    require(a is None,'new final-only scan requires unbound candidate')
    ctx._identity()
    nonce=secrets.token_hex(32)
    doc={'kind':'komixi-final-only-ready-v1','nonce':nonce}
    s={'owner':ctx.owner,'parent':ctx.parent,'nonce':nonce,'authorization_sha256':_scope}
    env=ctx.broker.rpc('final_only_ready',doc)
    readiness(env,ctx.server_key,ctx.a,int(time.time()),s)
    _gate(social,allow_existing=False)
    readiness(env,ctx.server_key,ctx.a,int(time.time()),s)
    return True
def _producer_lease(work,owned=None):
    import klip_kilit as kk
    info=kk.sahip_bilgisi(pathlib.Path(work)) or {}
    if owned is not None:
        return owned.elde is True and info.get('pid')==os.getpid() and info.get('nesil')==owned.nesil and kk._ayni(info.get('pid'),info.get('dogum'))
    # Exact supervised child from the existing parent or direct own lock.
    return bool(info.get('nesil') and kk._ayni(info.get('pid'),info.get('dogum')) and (info['pid']==os.getpid() or kk.alt_surec(info)))
def prepare_render(social,work,cfg,pin):
    require(pin==_PIN and _scope is not None and _producer_lease(work),'actual protected exact Hype producer lease')
    ctx,d,a=_context(social,work,cfg)
    require(a is None,'already selected final-only')
    gate=lambda:bool(_gate(social,allow_existing=False))
    lease=lambda:_producer_lease(work)
    ctx.ready_for_cache_only_render(actual_origin_gate=gate,lease=lease)
    return ctx.before_render_effect(actual_origin_gate=gate,lease=lease)
def _record_path(d):
    import yt_private_session as protected
    return protected._directory()/('final-only-'+d['epoch']+'.dpapi')
def _read_record(d):
    import yt_private_session as protected
    path=_record_path(d);st=path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and not getattr(st,'st_file_attributes',0)&0x400 and 0<st.st_size<=65536,'exact protected final-only receipt')
    protected._owner_acl(path,directory=False)
    raw=path.read_bytes();end=path.lstat()
    require((st.st_ino,st.st_size,st.st_mtime_ns)==(end.st_ino,end.st_size,end.st_mtime_ns),'protected accepted receipt changed')
    data=json.loads(protected._open(raw))
    require(isinstance(data,dict) and set(data)=={'epoch','ready','claim','accepted','scope'} and data['epoch']==d['epoch'],'exact protected accepted record')
    return data
def _write_record(d,ctx):
    import yt_private_session as protected
    data=dict(epoch=d['epoch'],ready=ctx.ready,claim=ctx.claim,accepted=ctx.accepted,scope=ctx.scope)
    raw=protected._seal(json.dumps(data,sort_keys=True,separators=(',',':')).encode())
    path=_record_path(d)
    with path.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    protected._owner_acl(path,directory=False)
    require(_read_record(d)==data,'durable accepted receipt readback')
def _pair(work,cid,selection):
    import komixi_yukleme_temizlik as cleanup
    from drive_lease_store import MAX_CHUNK
    paths=cleanup.paths(pathlib.Path(work)/'cikti',cid,selection['identity']['medya_sha256'])
    require(len(paths)==2 and paths[1][0].name.endswith('.temiz.mp4'),'exact dual canonical media')
    result={}
    for j,(f,sha) in enumerate(paths):
        q=regular(f);st=identity(q);n=q.stat().st_size
        require(12<=n<=MAX_CHUNK,'bounded variant')
        raw=q.read_bytes();h=hashlib.sha256(raw).hexdigest()
        require(identity(q)==st and len(raw)==n and raw[4:8]==b'ftyp' and h==sha,'exact actual media')
        result['final' if j==0 else 'clean']=dict(sha256=h,md5=hashlib.md5(raw,usedforsecurity=False).hexdigest(),size=n)
    return result
class SenderContext:
    def __init__(self,social,work,cfg,owned):
        self.social=social;self.work=work;self.owned=owned
        self.ctx,self.d,self.authority=_context(social,work,cfg)
        require(self.authority is not None and not _record_path(self.d).exists() and _producer_lease(work,owned),'fresh one-pair sender only')
        candidate_id(self.authority.candidate_id)
    def begin(self,lease):
        combined=lambda:lease() is True and _producer_lease(self.work,self.owned)
        gate=lambda:bool(_gate(self.social,allow_existing=False))
        cid=self.ctx.claim_exact_pair(social=self.social,work=self.work,actual_origin_gate=gate,lease=combined)
        require(cid==self.authority.candidate_id,'exact selected candidate')
        _write_record(self.d,self.ctx)
    def post(self,lease,sender,record):
        import komixi_local_origin as o
        combined=lambda:lease() is True and _producer_lease(self.work,self.owned)
        def gate():
            d,a,origin=_gate(self.social,allow_existing=True)
            require(a==self.authority and d['selection']==self.d['selection'] and sender.authority==a,'current exact origin intent')
            sender.confirm(record)
            p=signature_claim(self.ctx)
            head=origin.head()
            changes=origin.api('compare/'+p['origin_revision']+'...'+head)
            require(changes.get('status')=='ahead' and changes.get('ahead_by')==1 and changes.get('total_commits')==1 and changes.get('merge_base_commit',{}).get('sha')==p['origin_revision'],'exact single origin CAS transition')
            files=changes.get('files')
            require(isinstance(files,list) and len(files)==1 and files[0].get('filename')=='sosyal/gonderilenler.json' and files[0].get('status')=='modified','only exact private ledger CAS')
            current,_=origin.read_ledger()
            require(current.get(sender.key)==record and digest({k:v for k,v in current.items() if k!=sender.key})==p['origin_ledger_sha256'] and origin.head()==head,'exact claimed ledger preserved')
            require(digest(o._selection_read(d,'render'))==p['render_sha256'] and digest(o._selection_read(d,'selection'))==p['selection_sha256'],'exact current protected render/selection')
            return {'origin_revision':head,'origin_ledger_sha256':digest(current)}
        def sign_current(payload):
            from komixi_sender_attestation import _key
            from drive_lease_store import canonical
            import base64
            key,_=_key(self.d['activation'])
            return {'payload':payload,'signature':base64.b64encode(key.sign(canonical(payload))).decode()}
        cid=self.authority.candidate_id
        require(_read_record(self.d)==dict(epoch=self.d['epoch'],ready=self.ctx.ready,claim=self.ctx.claim,accepted=self.ctx.accepted,scope=self.ctx.scope),'same durable accepted record')
        return self.ctx.require_before_youtube_post(current_candidate=cid,actual_pair=lambda:_pair(self.work,cid,self.d['selection']),actual_origin_gate=gate,lease=combined,sign_current=sign_current)
def signature_claim(ctx):
    return ctx.historical_claim()
def sender_context(social,work,cfg,owned):return SenderContext(social,work,cfg,owned)
def archive_for_cleanup(archive,d):
    # No explicit process CLI needed for later panel cleanup: durable exact DPAPI
    # acceptance, same current descriptor and existing actual cleanup proofs.
    from komixi_local_origin import _selection_read
    from klip_coverage import is_reserved_recovery_id
    if not isinstance(d.get('selection'),dict) or not is_reserved_recovery_id(d['selection'].get('candidate_id')):return archive
    p=_record_path(d)
    if not p.exists():raise RuntimeError('reserved recovery archive requires exact accepted receipt')
    r=_selection_read(d,'render')
    require(isinstance(r,dict) and 'bounded_recovery' in r and r.get('candidate_id')==d['selection']['candidate_id'],'reserved recovery archive requires exact sealed render')
    rec=_read_record(d)
    archive.broker=FinalOnlyArchiveBroker(broker=archive.broker,server_key=archive.key,sender_key=archive.sender_key,activation=d['activation'],ready=rec['ready'],claim=rec['claim'],accepted=rec['accepted'],scope=rec['scope'])
    p=archive.broker._historical()
    require(p['release_revision']==d['origin_revision'] and d['selection']['candidate_id']==p['candidate_id'] and digest(r)==p['render_sha256'] and digest(d['selection'])==p['selection_sha256'],'same current protected selection/release')
    return archive
