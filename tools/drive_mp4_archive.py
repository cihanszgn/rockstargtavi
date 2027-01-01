"""MP4 archive gate. Exact authenticated private Drive receipt required for each generated variant."""
import base64,hashlib,pathlib,re,shutil,time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from drive_lease_store import direct,regular,identity,digest,signed,signature_only,MAX_CHUNK,MIN_C,META,DriveHold,require,read
from drive_direct import DirectBroker
HEX=re.compile(r'[0-9a-f]{64}\Z')
CLIP=re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*-(?:klip|canli)-\d{2,4}\Z')
def valid_id(i):
    require(isinstance(i,dict) and set(i)=={'id','video_id','channel_id','media_sha256','generation'},'clip identity')
    require(bool(CLIP.fullmatch(i['id'])) and '..' not in i['id'] and bool(re.fullmatch(r'[A-Za-z0-9_-]{11}',i['video_id'])) and bool(re.fullmatch(r'UC[A-Za-z0-9_-]+',i['channel_id'])) and bool(HEX.fullmatch(i['media_sha256'])) and type(i['generation']) is int and i['generation']>=1,'clip identity')
def descriptor(i,role,sha,size,md5,owner,parent):
    valid_id(i)
    require(role in ('final','clean') and bool(HEX.fullmatch(sha)) and type(size) is int and 0<size<=MAX_CHUNK and bool(re.fullmatch(r'[0-9a-f]{32}',md5)),'bounded MP4 identity')
    if role=='final':require(sha==i['media_sha256'],'final generation hash')
    core={'kind':'mp4-archive-v1','clip':i,'role':role,'sha256':sha,'size':size,'md5':md5,'owner':owner,'parent':parent}
    return {**core,'key':digest(core)}
def validate_descriptor(req):
    require(isinstance(req,dict),'request')
    require(req==descriptor(req['clip'],req['role'],req['sha256'],req['size'],req['md5'],req['owner'],req['parent']),'deterministic key')
def sender_key(raw):
    data=base64.b64decode(raw,validate=True)
    require(len(data)==32,'sender public key')
    return Ed25519PublicKey.from_public_bytes(data),hashlib.sha256(data).hexdigest()
def sender_proof(envelope,key,activation,i,now):
    valid_id(i)
    p=signed(envelope,key,now=now,kind='komixi_sender_private_processed')
    require(isinstance(p,dict) and set(p)=={'kind','clip','privacy','upload_status','source','receipt_sha256','archive_variants','issued','expires',*activation},'sender proof schema')
    variants=p['archive_variants'];require(isinstance(variants,dict) and set(variants) in ({'final'},{'final','clean'}) and variants.get('final')==i['media_sha256'] and all(isinstance(h,str) and HEX.fullmatch(h) for h in variants.values()),'sender exact generated variants')
    expected={'clip':i,'privacy':'private','upload_status':'processed','source':'youtube.videos.list',**activation}
    require(all(p.get(k)==v for k,v in expected.items()) and type(p.get('issued')) is int and type(p.get('expires')) is int and 0<p['expires']-p['issued']<=60 and p['expires']<=activation['valid_until'] and isinstance(p.get('receipt_sha256'),str) and bool(HEX.fullmatch(p['receipt_sha256'])),'exact fresh sender proof')
    return p
class DriveArchive:
    def __init__(self,broker,key,owner,parent,clock=time.time,disk_free=None):
        self.broker=broker;self.key=key;self.owner=owner;self.parent=parent;self.clock=clock;self.disk_free=disk_free or (lambda:shutil.disk_usage('C:/').free);self.admitted_bytes=0;self.admitted_count=0
    def _proof(self,req,envelope):
        validate_descriptor(req);p=signed(envelope,self.key,now=int(self.clock()),kind='mp4_archive_receipt')
        expected={'request_sha256':digest(req),'archive_key':req['key'],'owner':self.owner,'parent':self.parent,'private':True,'size':req['size'],'sha256':req['sha256'],'md5':req['md5'],'role':req['role'],'clip':req['clip']}
        require(all(p.get(k)==v for k,v in expected.items()) and isinstance(p.get('file_id'),str) and bool(p['file_id']),'private MP4 receipt binding')
        return p
    def _admit(self,req):pass
    def _receipt(self,req):return self.broker.rpc('archive_receipt',req)
    def _upload(self,req,raw,admission):return self.broker.rpc('archive_upload',req,raw)
    def _verify_rpc(self,req):return self.broker.rpc('archive_verify',req)
    def ensure(self,path,sha,i,role):
        try:
            p=regular(path);st=identity(p);size=p.stat().st_size
            require(0<size<=MAX_CHUNK and self.disk_free()>=MIN_C+META,'archive cap/reserve')
            raw=p.read_bytes();require(identity(p)==st and len(raw)==size and hashlib.sha256(raw).hexdigest()==sha,'local MP4 changed')
            require(len(raw)>=12 and raw[4:8]==b'ftyp','MP4 header')
            req=descriptor(i,role,sha,size,hashlib.md5(raw,usedforsecurity=False).hexdigest(),self.owner,self.parent)
            envelope=self._receipt(req)
            if envelope is None:
                require(self.admitted_count<4 and self.admitted_bytes+size<=4*MAX_CHUNK,'archive per-sync budget')
                admission=self._admit(req)
                self.admitted_count+=1;self.admitted_bytes+=size # ambiguous upload remains conservatively charged
                envelope=self._upload(req,raw,admission)
            self._proof(req,envelope);return {'request':req,'receipt':envelope}
        except (OSError,ValueError,TypeError,KeyError,DriveHold):return None
    def verify(self,record,i,sha,role):
        try:
            req=record['request'];old=signature_only(record['receipt'],self.key)
            require(req['clip']==i and req['role']==role and req['sha256']==sha and req['owner']==self.owner and req['parent']==self.parent,'archive binding')
            # Historic proof only binds immutable ID; never authorize deletion by its age.
            require(old.get('kind')=='mp4_archive_receipt' and old.get('request_sha256')==digest(req) and old.get('private') is True and old.get('owner')==self.owner and old.get('parent')==self.parent,'stored receipt')
            p=self._proof(req,self._verify_rpc(req));return p.get('file_id')==old.get('file_id')
        except (OSError,ValueError,TypeError,KeyError,DriveHold):return False
def production_archive(work,cfg):
    """No activated direct Personal grant => no archive object, no MP4 deletion."""
    try:
        from drive_runtime import CONFIG,DIRECT_REMOTE_COMMAND
        from komixi_audio_cache import PRODUCTION_WORK
        work=direct(work);require(work==PRODUCTION_WORK,'canonical work')
        require(cfg.get('audio_cache_drive') is True and cfg.get('audio_cache_drive_hold') is False and cfg.get('audio_cache_hold') is True,'Drive held')
        c=read(work/CONFIG);require(c.get('version')==2 and c.get('transport')=='oracle-direct','direct activation')
        key=Ed25519PublicKey.from_public_bytes(base64.b64decode(c['public_key'],validate=True))
        ssh=shutil.which('ssh');require(bool(ssh),'SSH')
        broker=DirectBroker([ssh,'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=8','oracle',DIRECT_REMOTE_COMMAND])
        p=signed(broker.rpc('identity'),key,now=int(time.time()),kind='direct_identity')
        require(p.get('owner')==c['owner'] and p.get('parent')==c['parent'] and p.get('grant_kind')=='personal' and p.get('mode')=='production','verified direct identity')
        return DriveArchive(broker,key,c['owner'],c['parent'])
    except (OSError,ValueError,TypeError,KeyError,DriveHold):return None

def capacity_descriptor(owner,parent):
    return {'kind':'mp4-archive-capacity-v1','owner':owner,'parent':parent,'final_bytes':MAX_CHUNK,'clean_bytes':MAX_CHUNK,'audio_bytes':MAX_CHUNK}
class TemporaryDriveArchive(DriveArchive):
    """Only a new local sender receipt may enable this separate temporary path.
    verified_identity must be the owner-bound sender's authenticated private
    generation check, not the historical origin ledger or a cached boolean.
    Existing cleanup still requires current YouTube, fresh origin and lease.
    """
    def __init__(self,*args,verified_identity,sender_public_key,**kwargs):
        require(callable(verified_identity),'new sender identity verifier')
        super().__init__(*args,**kwargs)
        self.verified_identity=verified_identity
        self.sender_key,self.sender_fingerprint=sender_key(sender_public_key)
        require(self.broker.activation.get('sender_public_key_sha256')==self.sender_fingerprint,'sender key pin')
    def preflight(self):
        # Pure prospective check, never creates a reservation/upload ticket.
        try:
            req=capacity_descriptor(self.owner,self.parent)
            p=signed(self.broker.rpc('archive_capacity',req),self.key,now=int(self.clock()),kind='mp4_archive_capacity')
            need=3*MAX_CHUNK
            require(all(p.get(k)==v for k,v in {'request_sha256':digest(req),'owner':self.owner,'parent':self.parent,'required_bytes':need,**self.broker.activation}.items()),'archive capacity binding')
            require(type(p.get('aggregate_used')) is int and 0<=p['aggregate_used'] and p['aggregate_used']+need<=1024**3 and type(p.get('quota_free')) is int and type(p.get('reserve')) is int and p['reserve']==10*1024**3 and p['quota_free']>=p['reserve']+need and type(p.get('unresolved')) is int and p['unresolved']==0,'prospective archive budget')
            return True
        except (OSError,ValueError,TypeError,KeyError,DriveHold):return False
    def _live(self,i):
        valid_id(i)
        try:
            e=self.verified_identity(dict(i))
            sender_proof(e,self.sender_key,self.broker.activation,i,int(self.clock()))
            return e
        except Exception:raise DriveHold('fresh protected sender proof unavailable') from None
    def _proof(self,req,envelope):
        p=super()._proof(req,envelope)
        require(all(p.get(k)==v for k,v in self.broker.activation.items()),'temporary archive activation binding')
        return p
    def _admit(self,req):
        sender=self._live(req['clip'])
        admission=self.broker.rpc('archive_admission',{'descriptor':req,'sender':sender})
        p=signed(admission,self.key,now=int(self.clock()),kind='mp4_archive_admission')
        require(p.get('request_sha256')==digest(req) and p.get('owner')==self.owner and p.get('parent')==self.parent and p.get('sender_sha256')==digest(sender),'archive admission binding')
        return admission,sender
    def _receipt(self,req):return self.broker.rpc('archive_receipt',{'descriptor':req,'sender':self._live(req['clip'])})
    def _verify_rpc(self,req):return self.broker.rpc('archive_verify',{'descriptor':req,'sender':self._live(req['clip'])})
    def _upload(self,req,raw,admission):
        ticket,sender=admission
        current=self._live(req['clip'])
        return self.broker.rpc('archive_upload',{'descriptor':req,'sender':sender,'current_sender':current,'admission':ticket},raw)
    def ensure(self,path,sha,i,role):
        try:
            self._live(i)
            return super().ensure(path,sha,i,role)
        except (OSError,ValueError,TypeError,KeyError,DriveHold):return None
    def verify(self,record,i,sha,role):
        try:
            self._live(i)
            old=signature_only(record['receipt'],self.key)
            require(all(old.get(k)==v for k,v in self.broker.activation.items()),'not this temporary archive activation')
            if not super().verify(record,i,sha,role):return False
            self._live(i);return True
        except (OSError,ValueError,TypeError,KeyError,DriveHold):return False

def temporary_archive(work,cfg,*,verified_identity):
    """Explicit owner-approved marker v4 only; never fallback from Personal.
    Must be called by the new exclusive local sender/cleanup adapter, not
    ordinary historical panel cleanup. No activation provisioning here.
    """
    try:
        from drive_runtime import CONFIG,CONTROL,SCRATCH,TEMP_DIRECT_REMOTE_COMMAND,TEMP_TESTING_ISSUED,TEMP_TESTING_MAX_UNTIL,TemporaryBroker
        from komixi_audio_cache import PRODUCTION_WORK
        work=direct(work);require(work==PRODUCTION_WORK,'canonical work')
        require(callable(verified_identity),'new sender identity verifier')
        require(cfg.get('audio_cache_drive') is True and cfg.get('audio_cache_drive_hold') is False and cfg.get('audio_cache_hold') is True,'Drive held')
        c=read(direct(work/CONFIG))
        require(set(c)=={'version','owner','parent','public_key','scratch','control','transport','valid_until','activation_id','runtime_seal_sha256','archive_allowed','sender_public_key'} and c['version']==4 and c['transport']=='oracle-direct-temporary' and c['archive_allowed'] is True,'explicit archive activation')
        require(direct(c['control'])==direct(work/CONTROL) and direct(c['scratch'])==direct(SCRATCH),'Drive roots')
        require(isinstance(c['owner'],str) and bool(c['owner']) and re.fullmatch(r'[A-Za-z0-9_-]{10,128}',c['parent']),'owner/folder identity')
        require(type(c['valid_until']) is int and TEMP_TESTING_ISSUED<c['valid_until']<=TEMP_TESTING_MAX_UNTIL and int(time.time())+120<c['valid_until'],'temporary grant window')
        require(re.fullmatch(r'[a-f0-9]{32}',c['activation_id']) and re.fullmatch(r'[a-f0-9]{64}',c['runtime_seal_sha256']),'activation identity/seal')
        key=Ed25519PublicKey.from_public_bytes(base64.b64decode(c['public_key'],validate=True))
        ssh=shutil.which('ssh');require(bool(ssh),'SSH')
        binding={k:c[k] for k in ('activation_id','valid_until','runtime_seal_sha256','archive_allowed')}
        _,fingerprint=sender_key(c['sender_public_key']);binding['sender_public_key_sha256']=fingerprint
        broker=TemporaryBroker(DirectBroker([ssh,'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=8','oracle',TEMP_DIRECT_REMOTE_COMMAND]),time.time,binding,key)
        p=signed(broker.rpc('identity'),key,now=int(time.time()),kind='direct_identity')
        require(p.get('owner')==c['owner'] and p.get('parent')==c['parent'] and p.get('grant_kind')=='testing' and p.get('mode')=='temporary','verified temporary identity')
        return TemporaryDriveArchive(broker,key,c['owner'],c['parent'],verified_identity=verified_identity,sender_public_key=c['sender_public_key'])
    except (OSError,ValueError,TypeError,KeyError,DriveHold):return None
