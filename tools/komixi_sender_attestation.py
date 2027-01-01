"""Windows-only local sender attestation; no provisioning at import, no bearer or key output.
Call provision_key only after separate owner-approved exact activation setup.
Call persist_processed only under the exclusive sender lease after the genuine
origin CAS. Archive reads require that immutable DPAPI receipt plus a fresh
authoritative origin read and authenticated YouTube status on every proof.
"""
import base64,hashlib,json,os,pathlib,re,stat,time
from datetime import datetime,timezone
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat,PrivateFormat,NoEncryption
from drive_lease_store import canonical,digest,require,DriveHold,regular,identity,MAX_CHUNK
from drive_mp4_archive import valid_id,sender_key
from komixi_local_private_policy import LocalAuthority,OLD_ID
import yt_private_session as storage
CHANNEL='UCzVytZKWyxzVWQnNyyhHk1Q'
HEX32=re.compile(r'[a-f0-9]{32}\Z')
HEX64=re.compile(r'[a-f0-9]{64}\Z')
def _dir():
    require(os.name=='nt' and not os.environ.get('GITHUB_ACTIONS'),'exclusive Windows sender only')
    storage.require_local_owner_storage()
    return storage._directory()
def _path(activation_id,suffix):
    require(isinstance(activation_id,str) and HEX32.fullmatch(activation_id),'sender activation id')
    return _dir()/('archive-'+activation_id+'-'+suffix)
def _read(path):
    st=path.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and not getattr(st,'st_file_attributes',0)&0x400 and 0<st.st_size<=32768,'protected sender file')
    storage._owner_acl(path,directory=False)
    raw=path.read_bytes();end=path.lstat()
    require((st.st_ino,st.st_size,st.st_mtime_ns)==(end.st_ino,end.st_size,end.st_mtime_ns),'sender file changed')
    return json.loads(storage._open(raw))
def _write(path,doc):
    # Exclusive create; ambiguous partial object holds, never replace/resign it.
    raw=storage._seal(canonical(doc))
    with path.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    require(path.lstat().st_nlink==1,'sender file link')
    storage._owner_acl(path,directory=False)
    require(_read(path)==doc,'protected sender readback')
def provision_key(activation_id):
    """Internal local key only; public key returned, private DPAPI protected."""
    path=_path(activation_id,'key.dpapi')
    require(not path.exists(),'existing activation key must not be replaced')
    key=Ed25519PrivateKey.generate()
    private=key.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption())
    public=key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
    encoded=base64.b64encode(public).decode()
    _write(path,{'version':1,'activation_id':activation_id,'created_at':int(time.time()),'private':base64.b64encode(private).decode(),'public':encoded})
    return encoded
def _key(activation):
    require(isinstance(activation,dict) and set(activation)=={'activation_id','valid_until','runtime_seal_sha256','archive_allowed','sender_public_key_sha256'} and activation['archive_allowed'] is True and HEX64.fullmatch(activation['runtime_seal_sha256']) and HEX64.fullmatch(activation['sender_public_key_sha256']) and type(activation['valid_until']) is int and int(time.time())+120<activation['valid_until']<=1799128383,'sender archive activation')
    obj=_read(_path(activation['activation_id'],'key.dpapi'))
    require(set(obj)=={'version','activation_id','created_at','private','public'} and obj['version']==1 and obj['activation_id']==activation['activation_id'] and type(obj['created_at']) is int and obj['created_at']<=int(time.time()),'sender key identity')
    key=Ed25519PrivateKey.from_private_bytes(base64.b64decode(obj['private'],validate=True))
    pub=key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
    _,pin=sender_key(obj['public'])
    require(base64.b64encode(pub).decode()==obj['public'] and pin==activation['sender_public_key_sha256'],'sender key pin')
    return key,obj['created_at']
def _receipt_path(activation,i):
    valid_id(i);require(i['id']!=OLD_ID,'historical ambiguous clip denied')
    return _path(activation['activation_id'],digest(i)+'.receipt.dpapi')
def _identity(row):
    q=row['temizlik_kaniti']
    i={k:q[k] for k in ('id','video_id','channel_id','media_sha256','generation')}
    valid_id(i);require(i['id']!=OLD_ID and i['channel_id']==CHANNEL,'new exact owner clip')
    require(row.get('id')==i['id'] and row.get('kimlik')==i['video_id'] and row.get('medya_sha256')==i['media_sha256'] and row.get('onay_nesil')==i['generation'],'processed row identity')
    require(q.get('privacy')=='private' and q.get('upload_status')=='processed' and q.get('source')=='youtube.videos.list','processed row receipt')
    return i
def _current(row,i):
    # Actual authenticated read only; never accept status supplied by caller.
    from sosyal_kurulum import yt_oku
    from sosyal_yayinla import Ag,yt_erisim
    from komixi_yukleme_temizlik import youtube_receipt
    sir=yt_oku('klip');require(isinstance(sir,dict),'protected YouTube account unavailable')
    ag=Ag();token=yt_erisim(ag,sir,private=True)
    headers={'Authorization':'Bearer '+token}
    _,channel=ag.istek('GET','https://www.googleapis.com/youtube/v3/channels?part=id&mine=true',basliklar=headers,zaman=30,private=True)
    require(isinstance(channel,dict) and isinstance(channel.get('items'),list) and len(channel['items'])==1 and channel['items'][0].get('id')==CHANNEL,'actual YouTube owner channel')
    _,response=ag.istek('GET','https://www.googleapis.com/youtube/v3/videos?part=status,snippet&id='+i['video_id'],basliklar=headers,zaman=30,private=True)
    q=youtube_receipt(row,response,datetime.now(timezone.utc),expected_channel=CHANNEL)
    require(isinstance(q,dict) and all(q.get(k)==v for k,v in i.items()),'actual current private processed YouTube owner')
def _origin(fresh_origin,i):
    require(callable(fresh_origin),'fresh origin reader required')
    row=fresh_origin(i['id'])
    require(isinstance(row,dict) and _identity(row)==i,'current exact origin sender row')
    return row
def _variants(i):
    from komixi_audio_cache import PRODUCTION_WORK
    from komixi_yukleme_temizlik import paths
    out={}
    for index,(path,sha) in enumerate(paths(PRODUCTION_WORK/'cikti',i['id'],i['media_sha256'])):
        if not path.exists():
            require(index!=0,'generated final missing');continue
        p=regular(path);st=identity(p);size=p.stat().st_size
        require(12<=size<=MAX_CHUNK,'generated variant size')
        with p.open('rb') as stream:
            require(stream.read(8)[4:8]==b'ftyp','generated MP4 header');stream.seek(0);h=hashlib.file_digest(stream,'sha256').hexdigest()
        require(identity(p)==st and h==sha,'generated variant hash changed')
        out['final' if index==0 else 'clean']=sha
    require(out.get('final')==i['media_sha256'],'exact generated final required')
    return out
def persist_processed(row,*,authority,activation,lease,fresh_origin):
    """Called by actual exclusive local sender only, after exact origin CAS."""
    require(callable(lease) and lease() is True,'exclusive sender lease')
    _,created=_key(activation)
    i=_identity(row)
    require(isinstance(authority,LocalAuthority) and authority.valid(i['id']),'actual new local sender authority')
    stamp=datetime.fromisoformat(row['temizlik_kaniti']['verified_at'])
    require(stamp.tzinfo is not None and created<=int(stamp.timestamp())<=int(time.time()),'processed receipt predates activation')
    expected=digest(row)
    current=_origin(fresh_origin,i)
    require(digest(current)==expected,'fresh origin exact row mismatch')
    _current(current,i)
    variants=_variants(i)
    p=_receipt_path(activation,i)
    current=_origin(fresh_origin,i)
    require(digest(current)==expected and digest(row)==expected and current['temizlik_kaniti']==row['temizlik_kaniti'] and lease() is True,'sender origin or lease changed after verification')
    _,same_created=_key(activation);require(same_created==created and lease() is True,'sender activation or lease changed')
    d={'version':1,'activation':activation,'identity':i,'epoch':authority.epoch,'origin_revision':authority.origin_revision,'row_sha256':expected,'receipt':current['temizlik_kaniti'],'archive_variants':variants}
    if p.exists():require(_read(p)==d,'immutable protected sender receipt conflict')
    else:_write(p,d)
    return True
def verify_and_sign(i,*,activation,lease,fresh_origin):
    """No unverified bool can authorize; return fresh signature or raise/hold."""
    require(callable(lease) and lease() is True,'exclusive sender lease')
    key,created=_key(activation)
    d=_read(_receipt_path(activation,i))
    require(d.get('version')==1 and d.get('activation')==activation and d.get('identity')==i and isinstance(d.get('epoch'),str) and HEX32.fullmatch(d['epoch']) and isinstance(d.get('origin_revision'),str) and re.fullmatch(r'[a-f0-9]{40}',d['origin_revision']),'protected sender receipt binding')
    row=_origin(fresh_origin,i)
    require(d.get('row_sha256')==digest(row) and d.get('receipt')==row['temizlik_kaniti'],'protected sender receipt changed')
    stamp=datetime.fromisoformat(d['receipt']['verified_at'])
    require(stamp.tzinfo is not None and created<=int(stamp.timestamp())<=int(time.time()),'protected receipt predates activation')
    _current(row,i)
    row=_origin(fresh_origin,i)
    require(d.get('row_sha256')==digest(row) and d.get('receipt')==row['temizlik_kaniti'] and lease() is True,'sender origin or lease changed after verification')
    now=int(time.time());require(now+120<activation['valid_until'],'sender activation expiry')
    p={'kind':'komixi_sender_private_processed','clip':i,'privacy':'private','upload_status':'processed','source':'youtube.videos.list','receipt_sha256':digest(d),'archive_variants':d['archive_variants'],**activation,'issued':now,'expires':min(now+60,activation['valid_until'])}
    return {'payload':p,'signature':base64.b64encode(key.sign(canonical(p))).decode()}
