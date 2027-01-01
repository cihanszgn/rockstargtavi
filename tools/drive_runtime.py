"""Opt-in production wiring; no credential or external connector provisioning.
The independent verifier must answer mailbox requests with its pinned key.
The config is an owner-installed local activation receipt, not a project setting.
No config creation or fallback to another remote account."""
from dataclasses import dataclass
from types import SimpleNamespace
import pathlib,re,time,base64,shutil
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from drive_lease_store import LeaseStore,direct,read,DriveHold,require
from drive_decode_lifecycle import DecodeLifecycle
from drive_alignment import AlignmentResolver
from drive_mailbox import Mailbox
from drive_mount_mapping import MountGuard
from drive_direct import DirectBroker,DirectLeaseStore
from drive_lease_store import signed,signature_only,digest,MAX_CHUNK
from komixi_audio_cache import PRODUCTION_WORK,production_policy,CacheBlocked

CONFIG='.komixi-drive-activation-v1.json'
CONTROL='.komixi-drive-control-v1'
SCRATCH=pathlib.Path(r'D:\CioKomixiDriveScratch')

@dataclass
class DriveBundle:
    lifecycle:DecodeLifecycle
    broker:object
    resolver:object
    def katman_kwargs(self):
        return {'drive_lifecycle':self.lifecycle,'drive_broker':self.broker,'drive_resolver':self.resolver}

class HoldBroker:
    def capacity(self,*a):raise DriveHold('Drive acquisition held')
    admission=receipt=fresh=capacity

class LegacyOnly:
    """Offline/default hold can read verified existing local data, never acquire."""
    def __init__(self,work,policy,owner,parent,control):
        self.helper=DecodeLifecycle.__new__(DecodeLifecycle)
        self.helper.store=SimpleNamespace(owner=owner,parent=parent)
        self.helper.policy=policy;self.control=control
    def plan(self,*a):return self.helper.plan(*a)
    def acquire(self,plan,*a,**kw):
        try:
            old=direct(pathlib.Path(plan['folder'])/'ses'/plan['name'])
            # Existing C is independent of Drive intent. D could be the
            # interrupted decode itself; never expose it while ownership unknown.
            if not old.exists():
                require(self.control.is_dir(),'Drive control inaccessible')
                require(not (self.control/'decode-pending.json').exists() and not (self.control/'decode-operation.lock').exists(),'Drive pending intent; hold D read')
            existing=self.helper.existing(plan)
            if existing is not None:return existing,None
        except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('legacy audio held') from e
        raise CacheBlocked('Drive transport held; no new local audio')
    def reconcile_cached(self,*a,**kw):raise CacheBlocked('Drive reference unavailable during hold')

def build_bundle(*,work,policy,control,scratch,mount,mailbox,owner,parent,public_key,hold=True,clock=time.time,disk_usage=None,response_wait=0,mount_guard=None):
    """Reusable seam for authorized verifier and tiny end-to-end fixtures."""
    options={'disk_usage':disk_usage} if disk_usage else {}
    if not hold and mount_guard is None:raise CacheBlocked('signed mount mapping required before activation')
    store=LeaseStore(control=control,scratch=scratch,mount=mount,owner=owner,parent=parent,public_key=public_key,c_drive=policy.c_drive,scratch_drive=policy.d_drive,mount_guard=mount_guard,**options)
    require(direct(mailbox).parent==direct(control),'mailbox root identity')
    broker=HoldBroker() if hold else Mailbox(mailbox,clock=clock,response_wait=response_wait)
    policy.hold=bool(hold)
    life=DecodeLifecycle(store,policy,clock=clock)
    resolver=AlignmentResolver(store,broker.fresh,lambda:int(clock()),policy=policy)
    return DriveBundle(life,broker,resolver)

TEMP_TESTING_ISSUED=1798609983
TEMP_TESTING_MAX_UNTIL=1799128383  # six days max, conservatively before Google's Testing seven-day limit
TEMP_DIRECT_REMOTE_COMMAND='cd "$HOME/.local/share/komixi-drive-verifier-testing-temporary/runtime" && PYTHONDONTWRITEBYTECODE=1 python3 drive_service.py'
class TemporaryBroker:
    def __init__(self,broker,clock,activation,key,waiter=time.sleep):
        self.broker=broker;self.clock=clock;self.activation=dict(activation);self.key=key;self.waiter=waiter
    def rpc(self,mode,*args,extension_acceptance=None):
        require(int(self.clock())+120<self.activation['valid_until'],'temporary grant expired or near expiry')
        kinds={'identity':'direct_identity','capacity':'decode_admission','admission':'admission','upload':'receipt','receipt':'receipt','reopen':'reopen','restore':'reopen'}
        if self.activation.get('archive_allowed') is True:
            kinds.update(decode_absence='decode_absence',archive_capacity='mp4_archive_capacity',archive_admission='mp4_archive_admission',archive_receipt='mp4_archive_receipt',archive_upload='mp4_archive_receipt',archive_verify='mp4_archive_receipt')
            kinds.update(final_only_ready='komixi_final_only_ready_v1',final_only_prepost='komixi_final_only_prepost_accepted_v1',final_only_prepost_status='komixi_final_only_prepost_status_v1',
                         final_only_archive_admission='mp4_archive_admission',final_only_archive_upload='mp4_archive_receipt',
                         final_only_archive_receipt='mp4_archive_receipt',final_only_archive_verify='mp4_archive_receipt')
        dedicated=mode.startswith('final_only_archive_')
        require(mode in kinds and dedicated==(extension_acceptance is not None),'temporary RPC operation')
        forwarded={'extension_acceptance':extension_acceptance} if dedicated else {}
        ans=self.broker.rpc(mode,*args,activation=dict(self.activation),**forwarded)
        if ans is None and mode in ('receipt','archive_receipt','archive_verify','final_only_archive_receipt','final_only_archive_verify'):return None
        env=ans.get('proof') if isinstance(ans,dict) and mode=='restore' else ans
        # Verify actual signed envelope and exact activation before waiting.
        # Measured Windows/Oracle subsecond offset: wait until issued is no
        # longer in the future; never relax the existing strict time check.
        raw=signature_only(env,self.key)
        require(isinstance(raw,dict) and raw.get('kind')==kinds[mode] and type(raw.get('issued')) is int and type(raw.get('expires')) is int and raw['issued']<=raw['expires']<=raw['issued']+1800,'temporary RPC receipt time/kind')
        bound=(raw.get('activation')==self.activation if mode in ('final_only_ready','final_only_prepost','final_only_prepost_status') else all(raw.get(k)==v for k,v in self.activation.items()))
        require(bound and raw['expires']<=self.activation['valid_until'],'temporary RPC receipt binding')
        now=self.clock()
        if raw['issued']>int(now):
            gap=raw['issued']-now
            require(0<gap<=2.0,'temporary verifier clock ahead')
            self.waiter(min(2.0,gap+0.02))
        require(int(self.clock())+120<self.activation['valid_until'],'temporary grant expired or near expiry')
        proof=signed(env,self.key,now=int(self.clock()),kind=kinds[mode])
        return ans
    def capacity(self,p):
        # Only a new audio decode asks this path. Existing stored refs, pending
        # upload reconciliation, reopen and receipt do not need a new admission.
        if self.activation.get('archive_allowed') is True:
            from drive_mp4_archive import capacity_descriptor
            req=capacity_descriptor(p['owner'],p['parent'])
            env=self.rpc('archive_capacity',req)
            now=int(self.clock())
            proof=signed(env,self.key,now=now,kind='mp4_archive_capacity')
            headroom=3*MAX_CHUNK
            expected={'request_sha256':digest(req),'owner':p['owner'],'parent':p['parent'],'required_bytes':headroom,**self.activation}
            require(all(proof.get(k)==v for k,v in expected.items()),'exact prospective audio/archive headroom')
            require(type(proof.get('aggregate_used')) is int and 0<=proof['aggregate_used'] and proof['aggregate_used']+MAX_CHUNK+headroom<=1024**3 and type(proof.get('quota_free')) is int and type(proof.get('reserve')) is int and proof['reserve']==10*1024**3 and proof['quota_free']>=proof['reserve']+MAX_CHUNK+headroom and type(proof.get('unresolved')) is int and proof['unresolved']==0,'preserve final archive headroom before new audio')
            result=self.rpc('capacity',p)
            # Other authorized writes remain serialized by the existing
            # exclusive producer/panel lease; expiry never creates admission.
            require(int(self.clock())<proof['expires'],'audio/archive headroom expired')
            return result
        return self.rpc('capacity',p)
    def admission(self,p):return self.rpc('admission',p)
    def receipt(self,p):return self.rpc('receipt',p)
    def fresh(self,p):return self.rpc('reopen',p)
DIRECT_REMOTE_COMMAND='cd "$HOME/.local/share/komixi-drive-verifier-prod/runtime" && PYTHONDONTWRITEBYTECODE=1 python3 drive_service.py'
def build_direct_bundle(*,work,policy,control,scratch,owner,parent,public_key,hold,clock=time.time,disk_usage=None,broker=None,temporary_until=None,activation_id=None,runtime_seal_sha256=None,archive_allowed=False,sender_public_key=None):
    # No G mount, no C audio fallback, no arbitrary SSH target/config command.
    if hold:return DriveBundle(LegacyOnly(work,policy,owner,parent,control),HoldBroker(),None)
    options={'disk_usage':disk_usage} if disk_usage else {}
    temp=temporary_until is not None
    if temp:
        require(type(temporary_until) is int and TEMP_TESTING_ISSUED < temporary_until <= TEMP_TESTING_MAX_UNTIL and int(clock())+120<temporary_until,'temporary grant window')
        require(isinstance(activation_id,str) and re.fullmatch(r'[a-f0-9]{32}',activation_id) and isinstance(runtime_seal_sha256,str) and re.fullmatch(r'[a-f0-9]{64}',runtime_seal_sha256),'temporary activation identity/seal')
        binding={'activation_id':activation_id,'valid_until':temporary_until,'runtime_seal_sha256':runtime_seal_sha256}
        require(type(archive_allowed) is bool,'archive activation type')
        if archive_allowed:
            from drive_mp4_archive import sender_key
            _,fingerprint=sender_key(sender_public_key)
            binding.update(archive_allowed=True,sender_public_key_sha256=fingerprint)
    if broker is None:
        ssh=shutil.which('ssh')
        require(bool(ssh),'trusted SSH missing')
        broker=DirectBroker([ssh,'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=8','oracle',TEMP_DIRECT_REMOTE_COMMAND if temp else DIRECT_REMOTE_COMMAND])
    if temp:broker=TemporaryBroker(broker,clock,binding,public_key)
    identity=signed(broker.rpc('identity'),public_key,now=int(clock()),kind='direct_identity')
    require(identity.get('owner')==owner and identity.get('parent')==parent,'direct verifier identity')
    if temp:
        require(identity.get('grant_kind')=='testing' and identity.get('mode')=='temporary' and identity.get('valid_until')==temporary_until and all(identity.get(k)==v for k,v in binding.items()) and identity['expires']<=temporary_until,'temporary verifier identity/grant')
    else:require(identity.get('grant_kind')=='personal' and identity.get('mode')=='production','direct verifier identity/grant')
    store=DirectLeaseStore(broker=broker,control=control,scratch=scratch,mount=None,owner=owner,parent=parent,public_key=public_key,c_drive=policy.c_drive,scratch_drive=policy.d_drive,**options)
    policy.hold=False
    return DriveBundle(DecodeLifecycle(store,policy,clock=clock),broker,AlignmentResolver(store,broker.fresh,lambda:int(clock()),policy=policy))
def production_bundle(vod,dizin,cfg):
    if vod.get('platform')!='kick':return None
    enabled=cfg.get('audio_cache_drive',False);hold=cfg.get('audio_cache_drive_hold',True)
    if type(enabled) is not bool or type(hold) is not bool:raise CacheBlocked('invalid Drive audio opt-in')
    work=pathlib.Path(dizin).absolute()
    if work!=PRODUCTION_WORK:
        if enabled:raise CacheBlocked('Drive requires canonical Komixi workspace')
        return None
    try:
        marker=direct(work/CONFIG)
        if not marker.exists() and not enabled:return None
        require(marker.exists(),'Drive activation not provisioned')
        config=read(marker)
        v=config.get('version')
        require((v==1 and set(config)=={'version','owner','parent','public_key','mount','scratch','control'}) or (v==2 and set(config)=={'version','owner','parent','public_key','scratch','control','transport'} and config['transport']=='oracle-direct') or (v==3 and set(config)=={'version','owner','parent','public_key','scratch','control','transport','valid_until','activation_id','runtime_seal_sha256'} and config['transport']=='oracle-direct-temporary') or (v==4 and set(config)=={'version','owner','parent','public_key','scratch','control','transport','valid_until','activation_id','runtime_seal_sha256','archive_allowed','sender_public_key'} and config['transport']=='oracle-direct-temporary' and config['archive_allowed'] is True),'Drive activation schema')
        require(isinstance(config['owner'],str) and bool(config['owner']) and isinstance(config['parent'],str) and re.fullmatch(r'[A-Za-z0-9_-]{10,128}',config['parent']),'owner/folder identity')
        control=direct(config['control']);scratch=direct(config['scratch'])
        require(control==direct(work/CONTROL) and scratch==direct(SCRATCH),'Drive roots differ from approved exact roots')

        key=Ed25519PublicKey.from_public_bytes(base64.b64decode(config['public_key'],validate=True))
        # R4 supplies current canonical tour owner/lock. Never grant new R4
        # local fallback once the immutable Drive activation marker exists.
        policy=production_policy(work,{**cfg,'audio_cache_d':False,'audio_cache_hold':True})
        require(policy is not None,'Drive tour lock missing')
        if v in (2,3,4):
            require(cfg.get('audio_cache_hold') is True,'legacy C/D acquisition hold required')
            if not enabled or hold or not all(x.is_dir() for x in (control,scratch)):
                return DriveBundle(LegacyOnly(work,policy,config['owner'],config['parent'],control),HoldBroker(),None)
            if v in (3,4) and (type(config['valid_until']) is not int or not TEMP_TESTING_ISSUED<config['valid_until']<=TEMP_TESTING_MAX_UNTIL or int(time.time())+120>=config['valid_until']):
                return DriveBundle(LegacyOnly(work,policy,config['owner'],config['parent'],control),HoldBroker(),None)
            try:return build_direct_bundle(work=work,policy=policy,control=control,scratch=scratch,owner=config['owner'],parent=config['parent'],public_key=key,hold=False,**({'temporary_until':config['valid_until'],'activation_id':config['activation_id'],'runtime_seal_sha256':config['runtime_seal_sha256'],'archive_allowed':v==4,'sender_public_key':config.get('sender_public_key')} if v in (3,4) else {}))
            except DriveHold:return DriveBundle(LegacyOnly(work,policy,config['owner'],config['parent'],control),HoldBroker(),None)
        mount=direct(config['mount']);require(mount.drive.upper()=='G:' and mount.name not in ('','..'),'Drive mount root required')
        if not enabled or hold or not all(x.is_dir() for x in (control,scratch,mount,control/'mailbox')):
            return DriveBundle(LegacyOnly(work,policy,config['owner'],config['parent'],control),HoldBroker(),None)
        guard=MountGuard(mount,control/'mount-mapping.receipt.json',config['owner'],config['parent'],key)
        try:guard()
        except DriveHold:return DriveBundle(LegacyOnly(work,policy,config['owner'],config['parent'],control),HoldBroker(),None)
        return build_bundle(work=work,policy=policy,control=control,scratch=scratch,mount=mount,mailbox=control/'mailbox',owner=config['owner'],parent=config['parent'],public_key=key,hold=False,response_wait=3,mount_guard=guard)
    except (DriveHold,OSError,ValueError,TypeError,KeyError) as e:raise CacheBlocked('Drive activation held; no local fallback') from e

def katman_kwargs(vod,dizin,cfg):
    bundle=production_bundle(vod,dizin,cfg)
    return bundle.katman_kwargs() if bundle else {}

def render_kwargs(vod,dizin,cfg,clip):
    if not any(isinstance(clip.get(k),dict) and clip[k].get('drive_audio') for k in ('konusma_ses_referansi','konusma_son_ses_referansi')):return {}
    bundle=production_bundle(vod,dizin,cfg or {})
    if bundle is None or bundle.resolver is None:raise CacheBlocked('Drive audio activation unavailable; hold before render')
    return {'drive_resolver':bundle.resolver}





