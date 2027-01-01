"""Isolated production candidate. Requires approved Personal-mode grant and owner-only service config.
No credential provisioning, network operation, or public endpoint at import time."""
import os,sys,json,pathlib,time,hashlib,base64,sqlite3,urllib.parse,secrets,stat,wave,io,urllib.request,re
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_lease_store import canonical,digest,MAX_CHUNK,DriveHold,require,signed
from drive_receipt_contract import valid_chunk,Chunk
from drive_mp4_archive import validate_descriptor,sender_key,sender_proof,capacity_descriptor
ROOT=pathlib.Path(__file__).resolve().parent
API='https://www.googleapis.com/drive/v3'; UP='https://www.googleapis.com/upload/drive/v3';TOKEN='https://oauth2.googleapis.com/token'
SCOPE='https://www.googleapis.com/auth/drive.file'
FIELDS='id,name,parents,mimeType,size,sha256Checksum,md5Checksum,trashed,shared,ownedByMe,owners(permissionId),permissions(id,role,type)'
RESERVE=10*1024**3
TEMP_TESTING_ISSUED=1798609983
TEMP_TESTING_MAX_UNTIL=1799128383
TEMP_NEW_BYTES_LIMIT=1024**3
def temporary(a):return a.get('mode')=='temporary' and a.get('grant_kind')=='testing'
def temp_window(a):
    require(type(a.get('valid_until')) is int and TEMP_TESTING_ISSUED<a['valid_until']<=TEMP_TESTING_MAX_UNTIL and int(time.time())+120<a['valid_until'],'temporary grant expired or near expiry')
def temp_credential(a):
    temp_window(a)
    p=pathlib.Path.home()/'.local/share/komixi-drive-verifier-20261230/credential.json'
    parent=p.parent; ps=parent.stat();fs=p.stat()
    require(not parent.is_symlink() and parent==parent.resolve() and ps.st_uid==os.getuid() and stat.S_IMODE(ps.st_mode)==0o700 and p.is_file() and not p.is_symlink() and fs.st_uid==os.getuid() and stat.S_IMODE(fs.st_mode)==0o600 and fs.st_nlink==1 and int(fs.st_mtime)==TEMP_TESTING_ISSUED,'exact temporary prior credential')
    return p
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
OPENER=urllib.request.build_opener(NoRedirect())
def local_file(p):
    p=pathlib.Path(p)
    require(p.parent==ROOT and p.is_file() and not p.is_symlink(),'private service file')
    s=p.stat();require(s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1,'private service file ownership')
    return p
def activation():
    prod=(pathlib.Path.home()/'.local/share/komixi-drive-verifier-prod/runtime').resolve()
    tmp=(pathlib.Path.home()/'.local/share/komixi-drive-verifier-testing-temporary/runtime').resolve()
    s=ROOT.stat();require(ROOT in (prod,tmp) and ROOT==ROOT.resolve() and s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==0o700,'service directory')
    config_path=local_file(ROOT/'service-config.json'); raw=config_path.read_bytes();a=json.loads(raw)
    common={'version','mode','grant_kind','owner','parent','owner_email','activation_id'}
    require((ROOT==prod and set(a)==common and a['version']==1 and a['mode']=='production' and a['grant_kind']=='personal') or (ROOT==tmp and set(a)==common|{'valid_until'} and a['version']==2 and temporary(a)) or (ROOT==tmp and set(a)==common|{'valid_until','archive_allowed','sender_public_key'} and a['version']==3 and a['archive_allowed'] is True and temporary(a)),'explicit mode-specific activation required')
    if temporary(a):
        temp_window(a)
        a={**a,'runtime_seal_sha256':verify_temp_runtime(a,raw)}
        if a.get('archive_allowed') is True:sender_key(a['sender_public_key'])
    require(all(isinstance(a[k],str) and bool(a[k]) for k in ('owner','parent','owner_email','activation_id')),'activation identity')
    require(re.fullmatch(r'[A-Za-z0-9_-]{10,128}',a['parent']) and re.fullmatch(r'[a-f0-9]{32}',a['activation_id']),'activation identifier')
    return a
def verify_temp_runtime(a,raw=None):
    signer=local_file(ROOT/'signer.key');db=local_file(ROOT/'direct-ops.db');seal_path=local_file(ROOT/'runtime-seal.json')
    seal_raw=seal_path.read_bytes()
    if raw is None:raw=local_file(ROOT/'service-config.json').read_bytes()
    validate_temp_seal(a,raw,signer.read_bytes(),db.stat(),json.loads(seal_raw))
    return hashlib.sha256(seal_raw).hexdigest()
def validate_temp_seal(a,config_raw,signer_raw,db_stat,seal):
    expected={'version':1,'activation_id':a['activation_id'],'valid_until':a['valid_until'],'config_sha256':hashlib.sha256(config_raw).hexdigest(),'signer_sha256':hashlib.sha256(signer_raw).hexdigest(),'db_dev':db_stat.st_dev,'db_ino':db_stat.st_ino}
    require(seal==expected,'temporary runtime seal mismatch')
    return expected
def req(method,url,token=None,body=None,ctype='application/json',cap=MAX_CHUNK+65536):
    require(url.startswith(API+'/') or url.startswith(UP+'/') or url==TOKEN,'endpoint allowlist')
    h={'Accept':'application/json'}
    if token:h['Authorization']='Bearer '+token
    if body is not None:h['Content-Type']=ctype
    r=urllib.request.Request(url,data=body,headers=h,method=method)
    with OPENER.open(r,timeout=60) as res:
        raw=res.read(cap+1);require(len(raw)<=cap,'response cap');return raw
def get(url,t):return json.loads(req('GET',url,t,cap=256*1024))
def post(url,t,v):return json.loads(req('POST',url,t,json.dumps(v,separators=(',',':')).encode(),cap=256*1024))
def metadata(fid,t):return get(API+'/files/'+urllib.parse.quote(fid,safe='')+'?'+urllib.parse.urlencode({'fields':FIELDS}),t)
def private(m,owner):
    require(m.get('shared') is False and m.get('trashed') is False and m.get('ownedByMe') is True and [v.get('permissionId') for v in m.get('owners',[])]==[owner],'remote private owner')
    p=m.get('permissions');require(len(p or [])==1 and p[0].get('id')==owner and p[0].get('role')=='owner' and p[0].get('type')=='user','remote permissions')
def fresh(a):
    c=json.loads((temp_credential(a) if temporary(a) else local_file(ROOT/'credential.json')).read_text())
    require(c.get('scope')==SCOPE and c.get('owner_permission_id')==a['owner'],'credential scope/owner')
    form=urllib.parse.urlencode({'client_id':c['client_id'],'client_secret':c['client_secret'],'refresh_token':c['refresh_token'],'grant_type':'refresh_token'}).encode()
    t=json.loads(req('POST',TOKEN,body=form,ctype='application/x-www-form-urlencoded',cap=256*1024))
    require(set(t.get('scope','').split())=={SCOPE} and t.get('token_type','').lower()=='bearer' and t.get('access_token'),'exact refresh scope')
    token=t['access_token']; ab=get(API+'/about?fields=user(permissionId,emailAddress),storageQuota,maxUploadSize',token)
    require(ab.get('user',{}).get('permissionId')==a['owner'] and ab['user'].get('emailAddress','').casefold()==a['owner_email'].casefold(),'actual authorized account')
    lim=int(ab['storageQuota']['limit']); used=int(ab['storageQuota']['usage']);require(0<=used<=lim,'quota unavailable')
    # Existing remote file may be reconciled even if full. Admission checks reserve.
    m=metadata(a['parent'],token);private(m,a['owner']);require(m.get('id')==a['parent'] and m.get('mimeType')=='application/vnd.google-apps.folder','private namespace')
    return token,lim-used
def sign(k,d,until=None):
    now=int(time.time());d={**d,'issued':now,'expires':min(now+900,until) if until is not None else now+900}
    require(d['expires']>now,'receipt duration')
    return {'payload':d,'signature':base64.b64encode(k.sign(canonical(d))).decode()}
def validate_pcm(raw,c):
    require(len(raw)==c['size'] and len(raw)<=MAX_CHUNK and hashlib.sha256(raw).hexdigest()==c['sha256'] and hashlib.md5(raw,usedforsecurity=False).hexdigest()==c['md5'],'exact data')
    with wave.open(io.BytesIO(raw),'rb') as f:
        require((f.getnchannels(),f.getsampwidth(),f.getframerate(),f.getcomptype())==(1,2,16000,'NONE'),'PCM format')
        n=f.getnframes(); data=f.readframes(n);require(len(data)==n*2 and hashlib.sha256(data).hexdigest()==c['pcm_sha256'] and abs(n/16000-(c['end']-c['start']))<=1,'PCM digest/timeline')
def exact(t,a,c,fid,name):
    m=metadata(fid,t);private(m,a['owner'])
    expected={'id':fid,'name':name,'parents':[a['parent']],'size':str(c['size']),'sha256Checksum':c['sha256'],'md5Checksum':c['md5']}
    require(all(m.get(k)==v for k,v in expected.items()) and m.get('mimeType') in ('audio/wav','audio/x-wav','application/octet-stream'),'remote metadata')
    raw=req('GET',API+'/files/'+urllib.parse.quote(fid,safe='')+'?alt=media',t,cap=MAX_CHUNK);validate_pcm(raw,c);return raw
def upload(t,a,fid,name,raw,media_type='audio/wav'):
    boundary='komixi-'+secrets.token_hex(16)
    meta=json.dumps({'id':fid,'name':name,'parents':[a['parent']],'mimeType':media_type},separators=(',',':')).encode()
    body=(f'--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n'.encode()+meta+f'\r\n--{boundary}\r\nContent-Type: {media_type}\r\n\r\n'.encode()+raw+f'\r\n--{boundary}--\r\n'.encode())
    req('POST',UP+'/files?uploadType=multipart&fields=id',t,body,'multipart/related; boundary='+boundary,cap=256*1024)
def db_open(activation=None):
    path=ROOT/'direct-ops.db';require(not path.is_symlink(),'journal link')
    if activation is not None:
        require(verify_temp_runtime(activation)==activation['runtime_seal_sha256'],'temporary runtime changed')
        # No creation if the previously sealed journal disappears.
        db=sqlite3.connect(path.as_uri()+'?mode=rw',timeout=10,uri=True)
        try:require(verify_temp_runtime(activation)==activation['runtime_seal_sha256'],'temporary runtime changed')
        except Exception:db.close();raise
    else:
        if path.exists():local_file(path)
        db=sqlite3.connect(path,timeout=10)
    db.execute('PRAGMA synchronous=FULL')
    if activation is not None:
        try:validate_temp_db(db,activation)
        except Exception:db.close();raise
    else:
        db.execute('CREATE TABLE IF NOT EXISTS ops(key TEXT PRIMARY KEY, req TEXT UNIQUE, fid TEXT UNIQUE, name TEXT, size INTEGER, state TEXT)');db.execute('CREATE TABLE IF NOT EXISTS archives(key TEXT PRIMARY KEY, req TEXT UNIQUE, fid TEXT UNIQUE, name TEXT, size INTEGER, state TEXT)');db.commit()
    require(stat.S_IMODE(path.stat().st_mode)==0o600,'journal mode')
    return db
def validate_temp_db(db,a):
    # A sealed temporary DB is initialized once out of band. No DDL or
    # auto-recreate here, including a same-inode empty/truncated journal.
    expected={
        'ops':'CREATE TABLE ops(key TEXT PRIMARY KEY, req TEXT UNIQUE, fid TEXT UNIQUE, name TEXT, size INTEGER, state TEXT)',
        'archives':'CREATE TABLE archives(key TEXT PRIMARY KEY, req TEXT UNIQUE, fid TEXT UNIQUE, name TEXT, size INTEGER, state TEXT)',
        'runtime_identity':'CREATE TABLE runtime_identity(activation_id TEXT PRIMARY KEY, valid_until INTEGER NOT NULL)'}
    require(dict(db.execute("SELECT name,sql FROM sqlite_master WHERE type='table'"))==expected,'temporary journal schema missing or changed')
    require(db.execute("SELECT count(*) FROM sqlite_master WHERE type IN ('trigger','view')").fetchone()[0]==0,'temporary journal unexpected objects')
    require(db.execute('SELECT activation_id,valid_until FROM runtime_identity').fetchall()==[(a['activation_id'],a['valid_until'])],'temporary journal initialization proof')
    require(db.execute('PRAGMA integrity_check(1)').fetchall()==[('ok',)],'temporary journal integrity')
def exact_mp4(t,a,reqdoc,fid,name):
    m=metadata(fid,t);private(m,a['owner'])
    expected={'id':fid,'name':name,'parents':[a['parent']],'size':str(reqdoc['size']),'sha256Checksum':reqdoc['sha256'],'md5Checksum':reqdoc['md5']}
    require(all(m.get(k)==v for k,v in expected.items()) and m.get('mimeType') in ('video/mp4','application/octet-stream'),'remote MP4 metadata')
    raw=req('GET',API+'/files/'+urllib.parse.quote(fid,safe='')+'?alt=media',t,cap=MAX_CHUNK)
    validate_mp4(raw,reqdoc);return raw
def validate_mp4(raw,d):
    require(len(raw)==d['size'] and 12<=len(raw)<=MAX_CHUNK and raw[4:8]==b'ftyp' and hashlib.sha256(raw).hexdigest()==d['sha256'] and hashlib.md5(raw,usedforsecurity=False).hexdigest()==d['md5'],'exact MP4 bytes')
def unresolved(db):
    return db.execute("SELECT count(*) FROM ops WHERE state!='verified'").fetchone()[0]+db.execute("SELECT count(*) FROM archives WHERE state!='verified'").fetchone()[0]
def temp_total(db):
    total=0
    for t in ('ops','archives'):
        require(db.execute('SELECT COUNT(*) FROM '+t+" WHERE typeof(size)!='integer' OR size<=0 OR size>?",(MAX_CHUNK,)).fetchone()[0]==0,'temporary journal size')
        total+=db.execute('SELECT COALESCE(SUM(size),0) FROM '+t).fetchone()[0]
    return total
def temp_budget(db,size):
    total=temp_total(db)
    require(type(total) is int and 0<=total and total+size<=TEMP_NEW_BYTES_LIMIT,'temporary aggregate byte budget')
def temp_binding(a):
    binding={k:a[k] for k in ('activation_id','valid_until','runtime_seal_sha256')}
    if a.get('archive_allowed') is True:
        _,fingerprint=sender_key(a['sender_public_key']);binding.update(archive_allowed=True,sender_public_key_sha256=fingerprint)
    return binding
def archive_authorize(x,a,key):
    mode=x['mode'];d=x['doc'];temp_window(a);binding=temp_binding(a);sk,_=sender_key(a['sender_public_key'])
    require(isinstance(d,dict) and set(d)==({'descriptor','sender','current_sender','admission'} if mode=='archive_upload' else {'descriptor','sender'}),'temporary archive proof envelope')
    wrapped=d;d=wrapped['descriptor'];validate_descriptor(d)
    proof=sender_proof(wrapped['sender'],sk,binding,d['clip'],int(time.time()))
    require(proof['archive_variants'].get(d['role'])==d['sha256'],'sender exact variant hash')
    if mode=='archive_upload':
        now=int(time.time());current=sender_proof(wrapped['current_sender'],sk,binding,d['clip'],now)
        require(current['receipt_sha256']==proof['receipt_sha256'] and current['archive_variants']==proof['archive_variants'],'sender receipt identity changed')
        ticket=signed(wrapped['admission'],key.public_key(),now=now,kind='mp4_archive_admission')
        expected={'request_sha256':digest(d),'owner':a['owner'],'parent':a['parent'],'sender_sha256':digest(wrapped['sender']),**binding}
        require(all(ticket.get(k)==v for k,v in expected.items()) and ticket['expires']<=min(proof['expires'],a['valid_until']),'archive admission proof mismatch')
    return d,wrapped,proof,binding,sk
def final_only_present(a):
    return temporary(a) and (os.path.lexists(ROOT/'final-only-authorization.json') or any(os.path.lexists(ROOT/(prefix+a['activation_id']+'.json')) for prefix in ('final-only-prepost-','final-only-accepted-')))
def archive_op(x,db,a,token,qfree,key,extension=None):
    mode=x['mode'];d=x['doc'];temp=temporary(a)
    if temp:d,wrapped,proof,binding,sk=archive_authorize(x,a,key)
    validate_descriptor(d);require(d['owner']==a['owner'] and d['parent']==a['parent'],'archive owner')
    rq=digest(d);db.execute('BEGIN IMMEDIATE')
    row=db.execute('SELECT req,fid,name,state FROM archives WHERE key=?',(d['key'],)).fetchone()
    if extension is not None:
        extension.pair_budget(ROOT,a,binding,key.public_key(),sk,db,temp_total(db),unresolved(db),qfree,d,proof,int(time.time()),x['extension_acceptance'],new=(row is None and mode in ('archive_admission','archive_upload')))
    if mode=='archive_admission':
        require(temp and a.get('archive_allowed') is True and row is None,'new temporary archive admission')
        require(unresolved(db)==0 and qfree>=d['size']+RESERVE,'prior unresolved upload or quota')
        if extension is None:require(not final_only_present(a),'generic archive disabled during final-only hold');temp_budget(db,d['size'])
        db.rollback()
        return sign(key,{'kind':'mp4_archive_admission','request_sha256':rq,'owner':a['owner'],'parent':a['parent'],'sender_sha256':digest(wrapped['sender']),**binding},min(proof['expires'],a['valid_until']))
    if row:
        require(row[0]==rq,'archive identity conflict');_,fid,name,state=row;new=False
    elif mode in ('archive_receipt','archive_verify'):
        db.rollback();return None
    else:
        require(x.get('synthetic') is False,'synthetic denied by production')
        require(unresolved(db)==0 and qfree>=d['size']+RESERVE,'prior unresolved upload or quota')
        if temp and extension is None:
            require(not final_only_present(a),'generic archive disabled during final-only hold')
            temp_budget(db,d['size'])
        raw=base64.b64decode(x['data'],validate=True);validate_mp4(raw,d)
        fid=get(API+'/files/generateIds?count=1&space=drive&type=files',token)['ids'][0]
        require(isinstance(fid,str) and bool(fid),'generated archive identity')
        name='KOMIXI-MP4-'+d['key']+'.mp4';db.execute('INSERT INTO archives VALUES(?,?,?,?,?,?)',(d['key'],rq,fid,name,d['size'],'attempt_reserved'));new=True
    db.commit()
    if mode=='archive_upload' and new:
        if temp:
            dd,ww,pp,bb,ss=archive_authorize(x,a,key) # fresh original admission and sender before POST
            if extension is not None:
                db.execute('BEGIN IMMEDIATE')
                try:extension.pair_budget(ROOT,a,bb,key.public_key(),ss,db,temp_total(db),unresolved(db),qfree,dd,pp,int(time.time()),x['extension_acceptance'],new=False)
                finally:db.rollback()
                # Disk/DB checks are not permission to use an expired sender or grant.
                dd,ww,pp,bb,ss=archive_authorize(x,a,key)
                extension.claimed_descriptor(ROOT,a,bb,key.public_key(),ss,dd,pp,int(time.time()),x['extension_acceptance'])
                archive_authorize(x,a,key)
            else:require(not final_only_present(a),'generic archive disabled during final-only hold')
        try:upload(token,a,fid,name,raw,media_type='video/mp4')
        except Exception:pass
    exact_mp4(token,a,d,fid,name)
    db.execute("UPDATE archives SET state='verified' WHERE key=?",(d['key'],));db.commit()
    return sign(key,{'kind':'mp4_archive_receipt','request_sha256':rq,'archive_key':d['key'],'owner':a['owner'],'parent':a['parent'],'private':True,'file_id':fid,'size':d['size'],'sha256':d['sha256'],'md5':d['md5'],'role':d['role'],'clip':d['clip'],**(binding if temp else {})},a['valid_until'] if temp else None)

def validate_decode_absence(doc,a):
    require(isinstance(doc,dict) and set(doc)=={'kind','plan','nonce'} and doc['kind']=='decode-absence-v1' and isinstance(doc['nonce'],str) and re.fullmatch(r'[a-f0-9]{64}',doc['nonce']),'decode absence request')
    p=doc['plan'];require(isinstance(p,dict) and set(p)=={'kind','key','folder','name','seconds','start','end','owner','parent'} and p['kind']=='decode-plan' and p['owner']==a['owner'] and p['parent']==a['parent'],'decode absence plan owner')
    folder=pathlib.PureWindowsPath(p['folder']);name=p['name']
    require(folder.is_absolute() and folder.parent.name=='dokum' and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*',folder.name) and '..' not in folder.name and isinstance(name,str) and re.fullmatch(r'[a-f0-9]{20}\.wav',name),'decode absence plan path')
    require(type(p['start']) in (int,float) and type(p['end']) in (int,float) and type(p['seconds']) in (int,float) and 0<=p['start']<p['end'] and 0<p['seconds']<=330 and abs(p['end']-p['start']-p['seconds'])<.001,'decode absence timeline')
    require(p['key']==digest({'vod':folder.name,'name':name,'start':p['start'],'end':p['end'],'version':'drive-audio-v1'}),'decode absence key')
    return p
def run(x):
    final_modes=('final_only_ready','final_only_prepost','final_only_prepost_status','final_only_archive_admission','final_only_archive_upload','final_only_archive_receipt','final_only_archive_verify')
    require(isinstance(x,dict) and x.get('mode') in ('identity','capacity','admission','upload','receipt','reopen','restore','archive_receipt','archive_upload','archive_verify','archive_admission','archive_capacity','decode_absence',*final_modes),'operation')
    a=activation();mode=x['mode']; temp=temporary(a); extension=None
    if mode in final_modes:
        require(temp and a.get('archive_allowed') is True and x.get('activation')==temp_binding(a),'existing archive-enabled temporary activation required')
        import drive_final_only as extension
        key=Ed25519PrivateKey.from_private_bytes(local_file(ROOT/'signer.key').read_bytes())
        auth,policy=extension.authorization(ROOT,a,temp_binding(a),key.public_key(),int(time.time()))
        if mode=='final_only_ready':
            require(set(x)=={'mode','doc','activation'},'exact final-only readiness RPC')
            extension.ready_request(x['doc'])
        elif mode=='final_only_prepost':
            require(set(x)=={'mode','doc','activation'} and isinstance(x['doc'],dict) and set(x['doc'])=={'ready','claim'},'exact final-only prepost RPC')
            sk,_=sender_key(a['sender_public_key'])
            claim=extension.contract.validate_claim(x['doc']['claim'],ready=x['doc']['ready'],server_key=key.public_key(),sender_key=sk,a=temp_binding(a),now=int(time.time()),scope=extension.scope(x['doc']['ready'],a,auth,key.public_key()))
            require(claim['release_revision']==policy['origin_revision'],'exact approved immutable release pin')
        elif mode=='final_only_prepost_status':
            require(set(x)=={'mode','doc','activation'},'exact final-only status RPC')
            sk,_=sender_key(a['sender_public_key'])
            extension.status_request(ROOT,a,temp_binding(a),key.public_key(),sk,x['doc'],int(time.time()))
        else:
            expected={'mode','doc','activation','extension_acceptance','data','synthetic'} if mode=='final_only_archive_upload' else {'mode','doc','activation','extension_acceptance'}
            require(set(x)==expected,'exact dedicated final-only archive RPC')
            sk,_=sender_key(a['sender_public_key']);extension.stored_claim(ROOT,a,temp_binding(a),key.public_key(),sk,int(time.time()),x['extension_acceptance'])
            mode=mode.removeprefix('final_only_');x={**x,'mode':mode}
    if temp:
        temp_window(a)
        binding=temp_binding(a)
        require(x.get('activation')==binding,'temporary RPC activation/seal mismatch')
        require(not mode.startswith('archive_') or a.get('archive_allowed') is True,'temporary grant does not authorize MP4 archive or cleanup')
    else:require('activation' not in x and mode not in ('archive_admission','archive_capacity','decode_absence'),'temporary RPC not valid for Personal')
    if mode=='decode_absence':
        require(temp and a.get('archive_allowed') is True and set(x)=={'mode','doc','activation'},'exact temporary absence RPC')
        validate_decode_absence(x.get('doc'),a)
    if mode=='archive_capacity':
        require(temp and a.get('archive_allowed') is True and x.get('doc')==capacity_descriptor(a['owner'],a['parent']) and set(x)=={'mode','doc','activation'},'exact prospective archive capacity request')
    if temp and mode.startswith('archive_') and mode!='archive_capacity':
        key=Ed25519PrivateKey.from_private_bytes(local_file(ROOT/'signer.key').read_bytes());dd,ww,pp,bb,ss=archive_authorize(x,a,key)
        if extension is not None:extension.claimed_descriptor(ROOT,a,bb,key.public_key(),ss,dd,pp,int(time.time()),x['extension_acceptance'])
        token,qfree=fresh(a)
    else:
        token,qfree=fresh(a);key=Ed25519PrivateKey.from_private_bytes(local_file(ROOT/'signer.key').read_bytes())
    b={'owner':a['owner'],'parent':a['parent'],'quota_free':qfree,'reserve':RESERVE}
    def receipt(payload):return sign(key,{**payload,**binding} if temp else payload,a['valid_until'] if temp else None)
    if mode=='identity':
        identity={'kind':'direct_identity','owner':a['owner'],'parent':a['parent'],'grant_kind':a['grant_kind'],'mode':a['mode']}
        return receipt(identity)
    doc=x['doc'];require(isinstance(doc,dict) and doc.get('owner',a['owner'])==a['owner'] and doc.get('parent',a['parent'])==a['parent'],'request identity')
    db=db_open(a) if temp else db_open()
    try:
        if mode in ('final_only_ready','final_only_prepost','final_only_prepost_status'):
            db.execute('BEGIN IMMEDIATE')
            try:
                temp_window(a);now=int(time.time())
                if mode=='final_only_ready':return extension.ready(ROOT,a,binding,key,doc,temp_total(db),qfree,unresolved(db),now)
                sk,_=sender_key(a['sender_public_key'])
                if mode=='final_only_prepost_status':return extension.status(ROOT,a,binding,key,sk,doc,temp_total(db),qfree,unresolved(db),now)
                return extension.prepost(ROOT,a,binding,key,sk,doc,temp_total(db),qfree,unresolved(db),now)
            finally:db.rollback()
        if mode=='decode_absence':
            p=validate_decode_absence(doc,a);db.execute('BEGIN IMMEDIATE')
            try:
                temp_window(a);require(unresolved(db)==0 and db.execute('SELECT COUNT(*) FROM ops WHERE key=?',(p['key'],)).fetchone()[0]==0,'remote operation exists or unresolved')
                return receipt({'kind':'decode_absence','request_sha256':digest(doc),'plan_sha256':digest(p),'chunk_key':p['key'],'nonce':doc['nonce'],'remote_op_absent':True,'unresolved':0,'owner':a['owner'],'parent':a['parent']})
            finally:db.rollback()
        if mode=='archive_capacity':
            require(temp and a.get('archive_allowed') is True and doc==capacity_descriptor(a['owner'],a['parent']) and set(x)=={'mode','doc','activation'},'exact prospective archive capacity request')
            db.execute('BEGIN IMMEDIATE')
            try:
                temp_window(a);require(not final_only_present(a),'generic archive disabled during final-only hold');need=3*MAX_CHUNK
                require(unresolved(db)==0 and qfree>=RESERVE+need,'prior unresolved upload or quota')
                temp_budget(db,need);total=temp_total(db)
                return receipt({'kind':'mp4_archive_capacity','request_sha256':digest(doc),'required_bytes':need,'aggregate_used':total,'unresolved':0,**b})
            finally:db.rollback()
        if mode.startswith('archive_'):return archive_op(x,db,a,token,qfree,key,extension)
        if mode=='capacity':
            require(doc.get('kind')=='decode-plan' and 0<doc.get('seconds',0)<=330,'decode plan')
            require(unresolved(db)==0,'prior unresolved upload')
            if temp:
                require(not final_only_present(a),'new audio disabled during final-only hold');temp_budget(db,MAX_CHUNK)
            return receipt({'kind':'decode_admission','plan_sha256':digest(doc),**b})
        c=doc['chunk'];valid_chunk(Chunk(**c))
        if mode=='admission':
            if temp:
                require(not final_only_present(a),'new audio disabled during final-only hold');temp_budget(db,c['size'])
            return receipt({'kind':'admission','request_sha256':digest(doc),**b})
        if mode in ('upload','receipt'):
            require(doc.get('kind')=='pending' and doc.get('owner')==a['owner'] and doc.get('parent')==a['parent'],'pending request')
            rq=digest(doc);db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT req,fid,name,state FROM ops WHERE key=?',(c['key'],)).fetchone()
            if row:
                require(row[0]==rq,'distinct request under same immutable key');_,fid,name,state=row;new=False
            elif mode=='receipt':db.rollback();return None
            else:
                require(x.get('synthetic') is False,'test traffic not production')
                raw=base64.b64decode(x['data'],validate=True);validate_pcm(raw,c)
                require(unresolved(db)==0,'prior unresolved upload')
                require(qfree>=c['size']+RESERVE,'authoritative free quota')
                if temp:
                    temp_window(a)
                    require(not final_only_present(a),'new audio disabled during final-only hold');temp_budget(db,c['size'])
                fid=get(API+'/files/generateIds?count=1&space=drive&type=files',token)['ids'][0]
                require(isinstance(fid,str) and bool(fid),'generated identity')
                name='KOMIXI-AUDIO-'+c['key']+'.wav'
                db.execute('INSERT INTO ops VALUES(?,?,?,?,?,?)',(c['key'],rq,fid,name,c['size'],'attempt_reserved'));new=True
            db.commit()
            if mode=='upload' and new:
                if temp:temp_window(a);require(not final_only_present(a),'new audio disabled during final-only hold')
                try:upload(token,a,fid,name,raw)
                except Exception:pass
            # On any failure/404, HOLD. Do not issue a second create.
            exact(token,a,c,fid,name)
            db.execute("UPDATE ops SET state='verified' WHERE key=?",(c['key'],));db.commit()
            return receipt({'kind':'receipt','request_sha256':rq,'owner':a['owner'],'parent':a['parent'],'private':True,'file_id':fid,'size':c['size'],'sha256':c['sha256'],'md5':c['md5']})
        require(doc.get('kind')=='drive-audio-v1','restore reference')
        row=db.execute('SELECT fid,name,state FROM ops WHERE key=?',(c['key'],)).fetchone()
        require(row is not None and row[2]=='verified','unknown file')
        fid,name,_=row;raw=exact(token,a,c,fid,name)
        proof=receipt({'kind':'reopen','chunk_key':c['key'],'owner':a['owner'],'parent':a['parent'],'private':True,'file_id':fid,'size':c['size'],'sha256':c['sha256'],'md5':c['md5']})
        return {'proof':proof,'data':base64.b64encode(raw).decode()} if mode=='restore' else proof
    finally:db.close()
if __name__=='__main__':
    try:
        os.umask(0o077); cap=2*MAX_CHUNK+65536; raw=sys.stdin.buffer.read(cap+1);require(len(raw)<=cap,'request cap')
        print(json.dumps(run(json.loads(raw)),separators=(',',':')),flush=True)
    except Exception:raise SystemExit('DIRECT_PRODUCTION_HOLD')



