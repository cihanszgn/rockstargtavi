"""Source-only proposed final-only pre-POST claim. Not wired or authorized.
No key provisioning, cap change, new audio, network or production state at import.
All external proof must come from the existing approved owner/producer boundary.
"""
import base64,datetime,hashlib,json,os,pathlib,re,stat
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from drive_lease_store import canonical,digest,signed,signature_only,require,DriveHold,MAX_CHUNK
BASE=1024**3;EXTRA=64*1024**2;PAIR=2*MAX_CHUNK;READY_BYTES=3*MAX_CHUNK;RESERVE=10*1024**3
VOD='kick:01a2c840-39b0-7a7e-9b54-6dcab246a129'
ANALYSIS='6f594a543ae5443bff71c71544780928b21064a4915c0b7dfbbe8a05cf77fb04'
PREFIX='hype-20261230-01a2c840-klip-'
HEX64=re.compile(r'[a-f0-9]{64}\Z');HEX32=re.compile(r'[a-f0-9]{32}\Z');HEX40=re.compile(r'[a-f0-9]{40}\Z')
def _hash(s,rx=HEX64):
    require(isinstance(s,str) and rx.fullmatch(s),'exact proof digest')
    return s
def candidate_id(cid):
    require(isinstance(cid,str) and bool(re.fullmatch(re.escape(PREFIX)+r'99[0-9]{2}',cid)) and 9901<=int(cid.rsplit('-',1)[1])<=9999,'exact first bounded Hype candidate')
    return cid
def _activation(a,now):
    require(isinstance(a,dict) and set(a)=={'activation_id','valid_until','runtime_seal_sha256','archive_allowed','sender_public_key_sha256'} and a['archive_allowed'] is True,'existing activation binding')
    _hash(a['activation_id'],HEX32);_hash(a['runtime_seal_sha256']);_hash(a['sender_public_key_sha256'])
    require(type(now) is int and type(a['valid_until']) is int and now+120<a['valid_until']<=1799128383,'hard existing activation expiry')
def _sender_pin(key,a):
    raw=key.public_bytes(Encoding.Raw,PublicFormat.Raw)
    require(hashlib.sha256(raw).hexdigest()==a['sender_public_key_sha256'],'existing pinned internal sender key')
def variants(v):
    require(isinstance(v,dict) and set(v)=={'final','clean'},'exact final+clean pair')
    for role,x in v.items():
        require(isinstance(x,dict) and set(x)=={'sha256','md5','size'},'exact variant schema')
        _hash(x['sha256']);_hash(x['md5'],HEX32)
        require(type(x['size']) is int and 12<=x['size']<=MAX_CHUNK,'existing MP4 variant cap')
    require(sum(x['size'] for x in v.values())<=PAIR,'exact pair byte cap')
    return v
def readiness(envelope,server_key,a,now,scope):
    _activation(a,now)
    require(isinstance(scope,dict) and set(scope)=={'owner','parent','nonce','authorization_sha256'} and isinstance(scope['owner'],str) and bool(scope['owner']) and isinstance(scope['parent'],str) and bool(scope['parent']),'exact readiness owner/policy scope')
    _hash(scope['nonce']);_hash(scope['authorization_sha256'])
    p=signed(envelope,server_key,now=now,kind='komixi_final_only_ready_v1')
    fields={'kind','activation','vod','analysis_sha256','base_cap','supplement_cap','required_pair_bytes','required_readiness_bytes','aggregate_used','quota_free','reserve','owner','parent','authorization_sha256','archive_only','no_new_audio','one_pair','unresolved','nonce','issued','expires'}
    require(set(p)==fields and p['activation']==a and p['vod']==VOD and p['analysis_sha256']==ANALYSIS and p['base_cap']==BASE and p['supplement_cap']==EXTRA and p['required_pair_bytes']==PAIR and p['required_readiness_bytes']==READY_BYTES and all(p.get(k)==v for k,v in scope.items()),'exact final-only readiness binding')
    require(p['archive_only'] is True and p['no_new_audio'] is True and p['one_pair'] is True and type(p['unresolved']) is int and p['unresolved']==0,'final-only one-pair readiness')
    require(type(p['aggregate_used']) is int and 0<=p['aggregate_used']<=BASE and p['aggregate_used']+READY_BYTES<=BASE+EXTRA,'existing aggregate plus separately authorized allowance')
    require(type(p['quota_free']) is int and type(p['reserve']) is int and p['reserve']==RESERVE and p['quota_free']>=RESERVE+READY_BYTES,'final-only quota reserve')
    require(p['issued']<=now<p['expires']<=min(p['issued']+60,a['valid_until']-120),'fresh final-only readiness')
    _hash(p['nonce'])
    return p
def make_payload(*,ready,server_key,scope,render,selection,variant_bytes,ledger,authority,origin_revision,release_revision,a,now,lease):
    """Actual future caller supplies exact DPAPI render/selection and fresh locked
    authoritative origin, not a generic candidate approval or UI row."""
    from komixi_local_private_policy import OLD_ROW_SHA,LocalAuthority,blocks
    r=readiness(ready,server_key,a,now,scope)
    require(callable(lease) and lease() is True,'exclusive local sender lease')
    require(isinstance(render,dict) and set(render)=={'epoch','activation_id','candidate_id','bounded_recovery'} and isinstance(selection,dict) and set(selection)=={'epoch','activation_id','candidate_id','identity'},'protected render/selection schema')
    cid=candidate_id(render['candidate_id'])
    rr=render['bounded_recovery']
    require(isinstance(rr,dict) and set(rr)=={'vod','analysis_sha256','number','plan_sha256'} and rr['vod']==VOD and rr['analysis_sha256']==ANALYSIS and type(rr['number']) is int and rr['number']==int(cid.rsplit('-',1)[1]),'exact sealed recovery render')
    _hash(rr['plan_sha256'])
    require(render['activation_id']==selection['activation_id']==a['activation_id'] and selection['candidate_id']==cid and render['epoch']==selection['epoch'] and render['epoch']==a['activation_id'],'same protected candidate activation')
    ident=selection['identity'];require(isinstance(ident,dict) and set(ident)=={'platform','bicim','hesap','gizli','onay_nesil','medya_sha256','metin_ozeti','boyut'} and ident['platform']=='youtube' and ident['bicim']=='short' and ident['hesap']=='klip' and ident['gizli'] is True and type(ident['onay_nesil']) is int and ident['onay_nesil']>0,'exact private approved generation')
    v=variants(variant_bytes);require(ident['medya_sha256']==v['final']['sha256'] and ident['boyut']==v['final']['size'],'selected final media identity')
    require(isinstance(authority,LocalAuthority) and authority.epoch==render['epoch'] and authority.candidate_id==cid and authority.quarantine_sha==OLD_ROW_SHA and not blocks(ledger,cid,authority,datetime.datetime.fromtimestamp(now,datetime.timezone.utc)),'fresh exact local origin/old ambiguity')
    _hash(origin_revision,HEX40);_hash(release_revision,HEX40)
    require(authority.origin_revision==release_revision,'immutable approved release revision')
    # Existing exact Hype VOD aliases cannot be adopted or retried by new ID.
    require(isinstance(ledger,dict) and all(not (isinstance(k,str) and k.startswith(PREFIX) or isinstance(row,dict) and isinstance(row.get('id'),str) and row['id'].startswith(PREFIX)) for k,row in ledger.items()),'existing Hype origin ambiguity')
    require(lease() is True,'local lease changed')
    return {'kind':'komixi_final_only_prepost_v1','activation':a,'vod':VOD,'analysis_sha256':ANALYSIS,'readiness_sha256':digest(ready),'candidate_id':cid,'generation':ident['onay_nesil'],'render_sha256':digest(render),'selection_sha256':digest(selection),'origin_revision':origin_revision,'release_revision':release_revision,'origin_ledger_sha256':digest(ledger),'variants':v,'private_only':True,'issued':now,'expires':min(now+60,r['expires'],a['valid_until']-120)}
def sign_claim(payload,key):
    _sender_pin(key.public_key(),payload['activation'])
    return {'payload':payload,'signature':base64.b64encode(key.sign(canonical(payload))).decode()}
def validate_claim(envelope,*,ready,server_key,sender_key,a,now,scope):
    r=readiness(ready,server_key,a,now,scope);_sender_pin(sender_key,a)
    p=signed(envelope,sender_key,now=now,kind='komixi_final_only_prepost_v1')
    fields={'kind','activation','vod','analysis_sha256','readiness_sha256','candidate_id','generation','render_sha256','selection_sha256','origin_revision','release_revision','origin_ledger_sha256','variants','private_only','issued','expires'}
    require(set(p)==fields and p['activation']==a and p['vod']==VOD and p['analysis_sha256']==ANALYSIS and p['readiness_sha256']==digest(ready) and p['private_only'] is True,'exact pre-POST claim binding')
    candidate_id(p['candidate_id']);require(type(p['generation']) is int and p['generation']>=1,'exact candidate generation')
    for k in ('render_sha256','selection_sha256','origin_ledger_sha256'):_hash(p[k])
    _hash(p['origin_revision'],HEX40);_hash(p['release_revision'],HEX40);variants(p['variants'])
    require(r['issued']<=p['issued']<=now<p['expires']<=min(p['issued']+60,r['expires'],a['valid_until']-120),'fresh same readiness claim')
    return p

def claim_once(root,envelope,*,ready,server_key,sender_key,a,now,scope):
    """Synthetic/isolated storage seam only. Future production root must be
    exact existing owner-only sealed Oracle runtime. No DB schema mutation.
    A partial/conflicting file is a permanent hold, never reset."""
    p=validate_claim(envelope,ready=ready,server_key=server_key,sender_key=sender_key,a=a,now=now,scope=scope)
    root=pathlib.Path(root);require(root.is_absolute() and root.resolve()==root and root.is_dir() and not root.is_symlink(),'exact claim root')
    rootstat=root.stat()
    if os.name!='nt':require(rootstat.st_uid==os.getuid() and stat.S_IMODE(rootstat.st_mode)==0o700,'owner-only claim root')
    target=root/('final-only-prepost-'+a['activation_id']+'.json')
    doc={'version':1,'ready':ready,'claim':envelope};raw=canonical(doc);require(len(raw)<=32768,'bounded claim metadata')
    # O_EXCL reserves one immutable pair; any second candidate or replay is held.
    fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    if os.name!='nt':
        fd=os.open(root,os.O_RDONLY);os.fsync(fd);os.close(fd)
    st=target.lstat();require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and not getattr(st,'st_file_attributes',0)&0x400 and target.read_bytes()==raw,'immutable claim readback')
    return {'candidate_id':p['candidate_id'],'claim_sha256':digest(doc),'pair_bytes':sum(x['size'] for x in p['variants'].values())}

def build_from_owner_state(*,social,work,ready,server_key,scope,lease,clock):
    """Future exact DPAPI/current-origin caller; intentionally not wired or run.
    Exact reserved four-digit recovery namespace must be independently verified before actual use."""
    import komixi_local_origin as origin
    import komixi_sender_attestation as signer
    import komixi_yukleme_temizlik as cleanup
    from drive_lease_store import regular,identity
    require(lease() is True,'actual producer lease')
    d,authority,ad=origin.local_ready_preflight(social)
    require(authority is not None and d.get('selection') is not None,'exact protected selected candidate')
    render=origin._selection_read(d,'render');selection=origin._selection_read(d,'selection')
    cid=candidate_id(authority.candidate_id);require(render['candidate_id']==selection['candidate_id']==cid,'current protected render selection')
    from klip_coverage import recovery_claim_context
    require(recovery_claim_context(work,cid,render['bounded_recovery'])==render['bounded_recovery'],'actual sealed recovery plan and refs')
    a=d['activation'];i=selection['identity'];p=cleanup.paths(pathlib.Path(work)/'cikti',cid,i['medya_sha256'])
    require(len(p)==2 and p[1][0].name.endswith('.temiz.mp4'),'actual canonical dual variant paths')
    v={}
    for idx,(file,expected) in enumerate(p):
        q=regular(file);st=identity(q);n=q.stat().st_size
        require(12<=n<=MAX_CHUNK,'actual existing bounded MP4')
        data=q.read_bytes();require(identity(q)==st and len(data)==n and data[4:8]==b'ftyp','actual generated variant identity')
        h=hashlib.sha256(data).hexdigest();require(h==expected,'actual generated variant hash')
        v['final' if idx==0 else 'clean']={'sha256':h,'md5':hashlib.md5(data,usedforsecurity=False).hexdigest(),'size':n}
    head=ad.head();ledger,_=ad.read_ledger();require(ad.release_head(d['origin_revision'],head)==head and ad.head()==head and ad.mode()==('windows-local',d['epoch']) and not ad.active_hosted(),'actual fresh exclusive origin')
    key,_=signer._key(a)
    require(origin._selection_read(d,'render')==render and origin._selection_read(d,'selection')==selection and lease() is True,'protected state changed')
    p=make_payload(ready=ready,server_key=server_key,scope=scope,render=render,selection=selection,variant_bytes=v,ledger=ledger,authority=authority,origin_revision=head,release_revision=d['origin_revision'],a=a,now=int(clock()),lease=lease)
    return sign_claim(p,key)

def signed_acceptance(record,claim,ready,*,server_signer,sender_key,a,now,scope):
    """Server response only after exact immutable slot readback, not upload.
    Future service must pass record returned by claim_once (not caller data)."""
    key=server_signer.public_key();p=validate_claim(claim,ready=ready,server_key=key,sender_key=sender_key,a=a,now=now,scope=scope)
    require(record=={'candidate_id':p['candidate_id'],'claim_sha256':digest({'version':1,'ready':ready,'claim':claim}),'pair_bytes':sum(v['size'] for v in p['variants'].values())},'actual immutable claim receipt')
    out={'kind':'komixi_final_only_prepost_accepted_v1','activation':a,'candidate_id':p['candidate_id'],'generation':p['generation'],'claim_sha256':record['claim_sha256'],'variants_sha256':digest(p['variants']),'pair_bytes':record['pair_bytes'],'private_only':True,'issued':now,'expires':min(now+60,p['expires'])}
    return {'payload':out,'signature':base64.b64encode(server_signer.sign(canonical(out))).decode()}

def verify_acceptance(envelope,claim,ready,*,server_key,sender_key,a,now,scope):
    p=validate_claim(claim,ready=ready,server_key=server_key,sender_key=sender_key,a=a,now=now,scope=scope)
    r=signed(envelope,server_key,now=now,kind='komixi_final_only_prepost_accepted_v1')
    expected={'kind':'komixi_final_only_prepost_accepted_v1','activation':a,'candidate_id':p['candidate_id'],'generation':p['generation'],'claim_sha256':digest({'version':1,'ready':ready,'claim':claim}),'variants_sha256':digest(p['variants']),'pair_bytes':sum(v['size'] for v in p['variants'].values()),'private_only':True}
    require(set(r)==set(expected)|{'issued','expires'} and all(r.get(k)==v for k,v in expected.items()) and r['issued']<=now<r['expires']<=p['expires'],'exact accepted one-pair receipt')
    return r

