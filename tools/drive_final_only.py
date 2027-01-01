"""Candidate-bound temporary final-only extension. Source-only; no grant issuer.
Production provisioning requires explicit separate owner approval and exact immutable
authorization. Existing seal, signer, DB, credential, schemas and receipt formats stay.
"""
import base64,hashlib,json,os,pathlib,re,stat,time
from drive_lease_store import canonical,digest,signed,signature_only,require,MAX_CHUNK
from drive_mp4_archive import descriptor
import komixi_prepost_claim as contract

BASE=1024**3
EXTRA=64*1024**2
NEED=3*MAX_CHUNK
RESERVE=10*1024**3
AUTH_NAME='final-only-authorization.json'
MODES={'final_only_ready','final_only_prepost','final_only_prepost_status','final_only_archive_admission','final_only_archive_upload','final_only_archive_receipt','final_only_archive_verify'}
HEX64=re.compile(r'[0-9a-f]{64}\Z')
HEX40=re.compile(r'[0-9a-f]{40}\Z')
def claim_path(root,binding):
    return root/('final-only-prepost-'+binding['activation_id']+'.json')
def accepted_path(root,binding):
    return root/('final-only-accepted-'+binding['activation_id']+'.json')
def present(root,binding):
    # A symlink/damaged record is a hold, never an absent authorization.
    return os.path.lexists(root/AUTH_NAME) or os.path.lexists(claim_path(root,binding)) or os.path.lexists(accepted_path(root,binding))
def read_private(root,path):
    require(root==root.resolve() and root.is_dir() and not root.is_symlink() and path.parent==root,'final-only canonical root')
    rs=root.stat()
    if os.name!='nt': require(rs.st_uid==os.getuid() and stat.S_IMODE(rs.st_mode)==0o700,'final-only root owner')
    f=os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    with os.fdopen(f,'rb') as stream:
        s=os.fstat(stream.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<s.st_size<=32768 and not path.is_symlink(),'final-only immutable record type')
        if os.name!='nt': require(s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==0o600,'final-only record owner')
        raw=stream.read(32769); t=os.fstat(stream.fileno());u=path.stat()
        require(len(raw)==s.st_size and (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)==(t.st_dev,t.st_ino,t.st_size,t.st_mtime_ns)==(u.st_dev,u.st_ino,u.st_size,u.st_mtime_ns),'final-only record changed')
    doc=json.loads(raw);require(canonical(doc)==raw,'canonical final-only record');return doc

def exclusive_receipt(root,path,doc):
    raw=canonical(doc);require(len(raw)<=32768 and path.parent==root,'bounded accepted record')
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    if os.name!='nt':
        fd=os.open(root,os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    require(read_private(root,path)==doc,'accepted record exact readback')

def authorization(root,a,binding,key,now):
    e=read_private(root,root/AUTH_NAME); d=signature_only(e,key)
    expected={'kind':'komixi_final_only_authorized_v1','activation':binding,'owner':a['owner'],'parent':a['parent'],'vod':contract.VOD,'analysis_sha256':contract.ANALYSIS,'base_cap':BASE,'supplement_cap':EXTRA,'required_readiness_bytes':NEED,'one_pair':True,'no_new_audio':True,'archive_only':True}
    require(set(d)==set(expected)|{'origin_revision','issued','expires'} and all(d.get(k)==v for k,v in expected.items()),'exact separately approved final-only authorization')
    require(isinstance(d['origin_revision'],str) and HEX40.fullmatch(d['origin_revision']),'authorization origin pin')
    require(type(d['issued']) is int and type(d['expires']) is int and d['issued']<=now<d['expires']<=binding['valid_until']-120,'authorization expiry')
    return e,d

def signed_short(key,p,now,until):
    p={**p,'issued':now,'expires':min(now+60,until)}
    require(p['expires']>now,'final-only receipt expired')
    return {'payload':p,'signature':base64.b64encode(key.sign(canonical(p))).decode()}

def ready_request(doc):
    require(isinstance(doc,dict) and set(doc)=={'kind','nonce'} and doc['kind']=='komixi-final-only-ready-v1' and isinstance(doc['nonce'],str) and HEX64.fullmatch(doc['nonce']),'exact final-only readiness request')

def current_budget(total,qfree,unresolved):
    require(type(total) is int and 0<=total<=BASE and total+NEED<=BASE+EXTRA and type(qfree) is int and qfree>=RESERVE+NEED and type(unresolved) is int and unresolved==0,'actual final-only aggregate/quota/unresolved hold')

def ready(root,a,binding,key,doc,total,qfree,unresolved,now):
    ready_request(doc);e,d=authorization(root,a,binding,key.public_key(),now)
    require(not os.path.lexists(claim_path(root,binding)) and not os.path.lexists(accepted_path(root,binding)),'one pair already claimed')
    current_budget(total,qfree,unresolved)
    p={'kind':'komixi_final_only_ready_v1','activation':binding,'owner':a['owner'],'parent':a['parent'],'quota_free':qfree,'reserve':RESERVE,'required_readiness_bytes':NEED,'authorization_sha256':digest(e),'vod':contract.VOD,'analysis_sha256':contract.ANALYSIS,'base_cap':BASE,'supplement_cap':EXTRA,'required_pair_bytes':2*MAX_CHUNK,'aggregate_used':total,'archive_only':True,'no_new_audio':True,'one_pair':True,'unresolved':0,'nonce':doc['nonce']}
    return signed_short(key,p,now,d['expires'])

def scope(ready,a,auth,key):
    p=signature_only(ready,key)
    return {'owner':a['owner'],'parent':a['parent'],'nonce':p['nonce'],'authorization_sha256':digest(auth)}

def validate_ready_binding(e,p,a,binding,auth,total=None):
    require(p['activation']==binding and p['owner']==a['owner'] and p['parent']==a['parent'] and p['authorization_sha256']==digest(auth) and p['reserve']==RESERVE and p['required_readiness_bytes']==NEED,'readiness actual owner/authorization binding')
    current_budget(p['aggregate_used'],p['quota_free'],p['unresolved'])
    if total is not None:require(p['aggregate_used']==total,'aggregate changed after readiness')
def prepost(root,a,binding,key,sender,doc,total,qfree,unresolved,now):
    require(isinstance(doc,dict) and set(doc)=={'ready','claim'},'exact final-only claim request')
    e,d=authorization(root,a,binding,key.public_key(),now);current_budget(total,qfree,unresolved)
    sc=scope(doc['ready'],a,e,key.public_key());r=contract.readiness(doc['ready'],key.public_key(),binding,now,sc)
    validate_ready_binding(doc['ready'],r,a,binding,e,total)
    p=contract.validate_claim(doc['claim'],ready=doc['ready'],server_key=key.public_key(),sender_key=sender,a=binding,now=now,scope=sc)
    require(p['release_revision']==d['origin_revision'],'exact approved origin revision')
    before=int(time.time());ee,_=authorization(root,a,binding,key.public_key(),before);require(ee==e,'authorization changed before claim')
    record=contract.claim_once(root,doc['claim'],ready=doc['ready'],server_key=key.public_key(),sender_key=sender,a=binding,now=before,scope=sc)
    # Exclusive durable slot is consumed even if response creation or refresh fails.
    after=int(time.time());ee,_=authorization(root,a,binding,key.public_key(),after);require(ee==e,'authorization changed after claim')
    require(read_private(root,claim_path(root,binding))=={'version':1,**doc},'durable claim exact readback')
    accepted=contract.signed_acceptance(record,doc['claim'],doc['ready'],server_signer=key,sender_key=sender,a=binding,now=after,scope=sc)
    exclusive_receipt(root,accepted_path(root,binding),accepted)
    final_now=int(time.time());ee,_=authorization(root,a,binding,key.public_key(),final_now);require(ee==e,'authorization changed after acceptance')
    contract.verify_acceptance(accepted,doc['claim'],doc['ready'],server_key=key.public_key(),sender_key=sender,a=binding,now=final_now,scope=sc)
    return accepted

def stored_claim(root,a,binding,key,sender,now,accepted):
    e,d=authorization(root,a,binding,key,now)
    doc=read_private(root,claim_path(root,binding))
    require(isinstance(doc,dict) and set(doc)=={'version','ready','claim'} and doc['version']==1,'immutable one-pair record')
    # Historical proof verifies at its signed claim instant; it authorizes no new
    # candidate. Actual per-RPC authorization and sender proofs must be fresh.
    p=signature_only(doc['claim'],sender); issued=p['issued']
    require(type(issued) is int and d['issued']<=issued<=now,'historical claim time')
    sc=scope(doc['ready'],a,e,key);r=contract.readiness(doc['ready'],key,binding,issued,sc)
    validate_ready_binding(doc['ready'],r,a,binding,e)
    p=contract.validate_claim(doc['claim'],ready=doc['ready'],server_key=key,sender_key=sender,a=binding,now=issued,scope=sc)
    require(p['release_revision']==d['origin_revision'],'historical origin revision')
    stored=read_private(root,accepted_path(root,binding));require(stored==accepted,'exact previously returned durable acceptance')
    ac=signature_only(stored,key);when=ac['issued']
    require(type(when) is int and issued<=when<=now,'historical acceptance time')
    contract.verify_acceptance(stored,doc['claim'],doc['ready'],server_key=key,sender_key=sender,a=binding,now=when,scope=sc)
    return r,p

def status_request(root,a,binding,key,sender,doc,now):
    require(isinstance(doc,dict) and set(doc)=={'kind','nonce','extension_acceptance','current_proof'} and doc['kind']=='komixi-final-only-prepost-status-v1' and isinstance(doc['nonce'],str) and HEX64.fullmatch(doc['nonce']),'exact same-claim status request')
    r,p=stored_claim(root,a,binding,key,sender,now,doc['extension_acceptance'])
    c=signed(doc['current_proof'],sender,now=now,kind='komixi_final_only_prepost_status_request_v1')
    expected={'kind':'komixi_final_only_prepost_status_request_v1','activation':binding,'acceptance_sha256':digest(doc['extension_acceptance']),'candidate_id':p['candidate_id'],'generation':p['generation'],'release_revision':p['release_revision'],'render_sha256':p['render_sha256'],'selection_sha256':p['selection_sha256'],'variants_sha256':digest(p['variants']),'nonce':doc['nonce']}
    require(set(c)==set(expected)|{'origin_revision','origin_ledger_sha256','issued','expires'} and all(c.get(k)==v for k,v in expected.items()),'fresh same immutable candidate proof')
    require(isinstance(c['origin_revision'],str) and HEX40.fullmatch(c['origin_revision']) and isinstance(c['origin_ledger_sha256'],str) and HEX64.fullmatch(c['origin_ledger_sha256']),'fresh observed origin/ledger proof')
    require(c['issued']<=now<c['expires']<=min(c['issued']+60,binding['valid_until']-120),'fresh sender status proof')
    return r,p,c

def status(root,a,binding,key,sender,doc,total,qfree,unresolved,now):
    # Pure same-claim attestation only; no new slot, row, reservation or POST.
    e,d=authorization(root,a,binding,key.public_key(),now)
    r,p,c=status_request(root,a,binding,key.public_key(),sender,doc,now)
    current_budget(total,qfree,unresolved);require(total==r['aggregate_used'],'same no-archive/no-audio prePOST aggregate')
    n=int(time.time());ee,_=authorization(root,a,binding,key.public_key(),n);require(ee==e,'authorization changed before status signature')
    r2,p2,c2=status_request(root,a,binding,key.public_key(),sender,doc,n);require((r2,p2,c2)==(r,p,c),'same immutable current proof')
    out={'kind':'komixi_final_only_prepost_status_v1','activation':binding,'owner':a['owner'],'parent':a['parent'],'authorization_sha256':digest(e),'claim_sha256':doc['extension_acceptance']['payload']['claim_sha256'],'acceptance_sha256':digest(doc['extension_acceptance']),'current_proof_sha256':digest(doc['current_proof']),'candidate_id':p['candidate_id'],'generation':p['generation'],'variants_sha256':digest(p['variants']),'pair_bytes':sum(v['size'] for v in p['variants'].values()),'release_revision':p['release_revision'],'origin_revision':c['origin_revision'],'origin_ledger_sha256':c['origin_ledger_sha256'],'aggregate_used':total,'quota_free':qfree,'reserve':RESERVE,'nonce':doc['nonce']}
    return signed_short(key,out,n,min(d['expires'],c['expires'],binding['valid_until']-120))

def claimed_descriptor(root,a,binding,key,sender,d,proof,now,accepted):
    r,p=stored_claim(root,a,binding,key,sender,now,accepted);i=d['clip']
    require(i['id']==p['candidate_id'] and i['generation']==p['generation'] and i['media_sha256']==p['variants']['final']['sha256'],'exact claimed processed generation')
    require(proof['archive_variants']=={role:v['sha256'] for role,v in p['variants'].items()},'actual sender dual pair hashes')
    pair={}
    for role,v in p['variants'].items():
        pair[role]=descriptor(i,role,v['sha256'],v['size'],v['md5'],a['owner'],a['parent'])
    require(d==pair[d['role']],'exact claimed archive role/bytes')
    return r,pair

def pair_budget(root,a,binding,key,sender,db,total,unresolved,qfree,d,proof,now,accepted,*,new):
    """Called under existing SQLite BEGIN IMMEDIATE (and again before POST).
    Every existing pair reservation is charged even when ambiguous. Any other
    aggregate movement or different clip/generation/role blocks the extension.
    """
    r,pair=claimed_descriptor(root,a,binding,key,sender,d,proof,now,accepted)
    charged=0; outstanding=0
    for req in pair.values():
        row=db.execute('SELECT req,size,state FROM archives WHERE key=?',(req['key'],)).fetchone()
        if row:
            require(row[0]==digest(req) and row[1]==req['size'] and row[2] in ('verified','attempt_reserved'),'claimed archive row conflict')
            charged+=row[1]
            outstanding+=row[2]!='verified'
    require(type(total) is int and total-charged==r['aggregate_used'] and total<=BASE+EXTRA,'same sealed aggregate; no new audio or unrelated charge')
    need=d['size'] if new else 0
    require(total+need<=BASE+EXTRA and charged+need<=2*MAX_CHUNK,'candidate-bound one pair ceiling')
    if new:require(unresolved==0 and qfree>=RESERVE+need,'fresh pair admission quota/unresolved')
    else:require(unresolved==outstanding and outstanding<=1,'no unrelated unresolved reservation')
    return True
