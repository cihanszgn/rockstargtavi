"""Signed mount-to-owner mapping, independent of quota/file receipts.
Only a bounded, explicitly approved synthetic canary may establish mapping.
The trusted signer is external; this module contains no credentials/network."""
from __future__ import annotations
import pathlib,os,stat,re,hashlib,secrets,base64,time,shutil
from drive_lease_store import direct,regular,identity,canonical,digest,read,atomic,signed
from drive_receipt_contract import DriveHold,require,private_owned

CANARY_MAX=4096
TTL=900
PREFIX='cio-mount-proof-'

def local_mount_identity(mount):
    """Windows exact mount/volume/logon-session identity; unknown is HOLD."""
    import ctypes,psutil
    from ctypes import wintypes as w
    p=direct(mount);s=p.stat()
    require(os.name=='nt' and p.is_dir() and s.st_ino>0,'mount identity unavailable')
    k=ctypes.windll.kernel32
    drive=str(p.drive)+'\\'
    serial=w.DWORD();length=w.DWORD();flags=w.DWORD()
    volume=ctypes.create_unicode_buffer(261);fs=ctypes.create_unicode_buffer(261)
    ok=k.GetVolumeInformationW(drive,volume,len(volume),ctypes.byref(serial),ctypes.byref(length),ctypes.byref(flags),fs,len(fs))
    session=w.DWORD()
    require(bool(ok) and bool(k.ProcessIdToSessionId(os.getpid(),ctypes.byref(session))) and serial.value>0,'volume/session identity unavailable')
    boot=int(psutil.boot_time())
    require(boot>0,'boot identity unavailable')
    return {'path':str(p),'dev':int(s.st_dev),'ino':int(s.st_ino),'volume_serial':int(serial.value),'session':int(session.value),'boot':boot,'filesystem':fs.value}

def validate_claim(claim,mount):
    require(isinstance(claim,dict) and set(claim)=={'path','dev','ino','volume_serial','session','boot','filesystem'},'mount claim fields')
    require(claim['path']==str(direct(mount)) and all(type(claim[k]) is int for k in ('dev','ino','volume_serial','session','boot')),'mount claim identity')
    require(claim['ino']>0 and claim['volume_serial']>0 and claim['boot']>0 and claim['session']>=0 and isinstance(claim['filesystem'],str) and claim['filesystem'],'mount claim values')

def drivefs_device(mount):
    """Native provider corroboration; never infer DriveFS from FAT32 alone."""
    import ctypes,psutil
    from ctypes import wintypes as w
    require(os.name=='nt','DriveFS platform')
    p=direct(mount);k=ctypes.windll.kernel32
    device=ctypes.create_unicode_buffer(1024);vol=ctypes.create_unicode_buffer(261);fs=ctypes.create_unicode_buffer(261)
    serial=w.DWORD();length=w.DWORD();flags=w.DWORD();session=w.DWORD()
    require(bool(k.QueryDosDeviceW(p.drive,device,len(device))) and bool(k.GetVolumeInformationW(p.drive+'\\',vol,len(vol),ctypes.byref(serial),ctypes.byref(length),ctypes.byref(flags),fs,len(fs))) and bool(k.ProcessIdToSessionId(os.getpid(),ctypes.byref(session))),'DriveFS provider unavailable')
    exes=set()
    for proc in psutil.process_iter(['name','exe']):
        if (proc.info['name'] or '').casefold()!='googledrivefs.exe':continue
        sid=w.DWORD()
        if proc.info['exe'] and k.ProcessIdToSessionId(proc.pid,ctypes.byref(sid)) and sid.value==session.value:
            exes.add(str(pathlib.Path(proc.info['exe']).absolute()))
    require(len(exes)==1,'DriveFS process identity unavailable')
    return {'device':device.value,'label':vol.value,'filesystem':fs.value,'volume_serial':serial.value,'session':session.value,'exe':next(iter(exes))}

def _drivefs_pin(mount,claim,pin,provider_probe):
    """Pin is supplied by a separately reviewed, trusted local deployment, not a plan/file."""
    require(isinstance(pin,dict) and set(pin)=={'claim','provider'} and pin['claim']==claim,'DriveFS root pin unavailable')
    validate_claim(claim,mount)
    expected=pin['provider'];actual=provider_probe(mount)
    require(isinstance(expected,dict) and set(expected)=={'device','label','filesystem','volume_serial','session','exe'} and actual==expected,'DriveFS provider pin mismatch')
    require(expected['label']=='Google Drive' and expected['filesystem']==claim['filesystem']=='FAT32' and expected['volume_serial']==claim['volume_serial']==claim['dev'] and expected['session']==claim['session'],'DriveFS volume identity')
    require(re.fullmatch(r'\\Device\\Volume\{[0-9a-fA-F-]{36}\}',expected['device']) and re.fullmatch(r'[A-Za-z]:\\Program Files\\Google\\Drive File Stream\\[0-9.]+\\GoogleDriveFS\.exe',expected['exe'],flags=re.I),'DriveFS provider identity')

def canary_local_read(mount,plan,*,identity_probe=local_mount_identity,mount_pin=None,provider_probe=drivefs_device):
    """Exact canary only. No media, metadata, or generic unlink privilege."""
    mount=direct(mount);raw=validate_plan(plan,mount);claim=plan['claim']
    require(identity_probe(mount)==claim,'mapping changed before read')
    target=direct(mount/plan['name']);require(target.parent==mount,'canary path escaped')
    first=target.lstat()
    zero=first.st_nlink==0
    if zero:_drivefs_pin(mount,claim,mount_pin,provider_probe)
    else:regular(target)
    def ident(s):
        require(stat.S_ISREG(s.st_mode) and s.st_nlink==(0 if zero else 1) and not getattr(s,'st_reparse_tag',0) and not getattr(s,'st_file_attributes',0)&0x400,'canary not ordinary file')
        require((not zero or s.st_dev==claim['dev']) and s.st_ino>0 and s.st_size==len(raw),'canary file identity')
        return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_nlink)
    initial=ident(first)
    with target.open('rb') as f:
        opened=ident(os.fstat(f.fileno()))
        # Windows filesystems can supply different creation timestamps in lstat vs fstat.
        # Compare stable object identity across views and all timestamps within each view.
        cross=lambda s:s[:4]+s[5:]
        require(cross(opened)==cross(initial),'canary changed before open')
        actual=f.read(CANARY_MAX+1)
        require(ident(os.fstat(f.fileno()))==opened,'canary changed during read')
    require(ident(target.lstat())==initial and actual==raw and identity_probe(mount)==claim,'canary readback/mapping changed')
    if zero:_drivefs_pin(mount,claim,mount_pin,provider_probe)
    return actual

def reconcile_canary(mount,plan,journal,*,explicit_approved=False,identity_probe=local_mount_identity,mount_pin=None,provider_probe=drivefs_device):
    """Read-only recovery of previously consumed exact nonce, never a second write."""
    require(explicit_approved is True,'reconciliation not authorized')
    require(read(journal)=={'plan':plan,'state':'consumed'},'missing exact consumed canary intent')
    return canary_local_read(mount,plan,identity_probe=identity_probe,mount_pin=mount_pin,provider_probe=provider_probe)

def canary_bytes(plan):
    # No account, path or other private metadata in the actual uploaded bytes.
    body={'kind':'mount-mapping-canary-v1','nonce':plan['nonce']}
    return canonical(body)

def make_plan(mount,owner,parent,*,identity_probe=local_mount_identity):
    claim=identity_probe(mount);validate_claim(claim,mount)
    nonce=secrets.token_hex(32)
    plan={'kind':'mount-mapping-canary-v1','owner':owner,'parent':parent,'claim':claim,'nonce':nonce,'name':PREFIX+nonce+'.bin'}
    raw=canary_bytes(plan);require(0<len(raw)<=CANARY_MAX,'canary size')
    return {**plan,'size':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'md5':hashlib.md5(raw).hexdigest()}

def validate_plan(plan,mount):
    require(isinstance(plan,dict) and set(plan)=={'kind','owner','parent','claim','nonce','name','size','sha256','md5'},'canary plan schema')
    require(plan['kind']=='mount-mapping-canary-v1' and re.fullmatch(r'[a-f0-9]{64}',plan['nonce']) and plan['name']==PREFIX+plan['nonce']+'.bin','canary identity')
    require(isinstance(plan['owner'],str) and plan['owner'] and isinstance(plan['parent'],str) and plan['parent'],'canary owner/parent')
    validate_claim(plan['claim'],mount);raw=canary_bytes(plan)
    require(0<len(raw)<=CANARY_MAX and plan['size']==len(raw) and plan['sha256']==hashlib.sha256(raw).hexdigest() and plan['md5']==hashlib.md5(raw).hexdigest(),'canary digest')
    return raw

def write_canary_once(mount,plan,journal,*,explicit_approved=False,identity_probe=local_mount_identity,space_probe=None,mount_pin=None,provider_probe=drivefs_device):
    """Never call for actual user media. Exclusive consumed intent before write.
    Failed/lost response requires reconciliation; no automatic second attempt."""
    require(explicit_approved is True,'mount canary not explicitly approved')
    local_free=space_probe() if space_probe is not None else shutil.disk_usage('C:/').free
    require(type(local_free) is int and local_free>=40*1024**3+CANARY_MAX+65536,'mount canary C reserve')
    mount=direct(mount);raw=validate_plan(plan,mount)
    require(identity_probe(mount)==plan['claim'],'mapping changed before canary')
    target=direct(mount/plan['name']);journal=direct(journal)
    require(not target.exists() and not journal.exists(),'canary collision or consumed')
    # Owner/operator has separately approved exactly this synthetic object.
    with journal.open('xb') as f:f.write(canonical({'plan':plan,'state':'consumed'}));f.flush();os.fsync(f.fileno())
    require(identity_probe(mount)==plan['claim'],'mapping changed before write')
    with target.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    require(canary_local_read(mount,plan,identity_probe=identity_probe,mount_pin=mount_pin,provider_probe=provider_probe)==raw,'canary readback/mapping changed')
    return target

def issue_mapping(plan,remote,private_key,*,now,explicit_approved=False):
    """Independent owner-scoped connector must actually read back the one
    synthetic object. Quota is deliberately NOT inferred or granted."""
    require(explicit_approved is True,'mount verification not authorized')
    # Connector may run on another host: validate canonical plan bytes without
    # probing its own filesystem; local path is revalidated by worker.
    require(plan.get('kind')=='mount-mapping-canary-v1' and re.fullmatch(r'[a-f0-9]{64}',plan.get('nonce','')) and plan.get('name')==PREFIX+plan['nonce']+'.bin','canary identity')
    raw=canary_bytes(plan)
    require(0<len(raw)<=CANARY_MAX and plan.get('size')==len(raw) and plan.get('sha256')==hashlib.sha256(raw).hexdigest() and plan.get('md5')==hashlib.md5(raw).hexdigest(),'canary digest')
    owner,parent=plan['owner'],plan['parent']
    require(remote.account().get('ownerId')==owner,'mapping account mismatch')
    folder=remote.metadata(parent);private_owned(folder,owner)
    require(folder.get('id')==parent and folder.get('mimeType')=='application/vnd.google-apps.folder','mapping folder identity')
    ids=remote.resolve(parent,plan['name'])
    require(isinstance(ids,list) and len(ids)==1 and bool(ids[0]),'mapping canary missing/ambiguous')
    row=remote.metadata(ids[0]);private_owned(row,owner,parent)
    require(row.get('id')==ids[0] and row.get('name')==plan['name'] and row.get('mimeType')=='application/octet-stream' and row.get('canDownload') is True,'mapping canary identity')
    require(row.get('size')==plan['size'] and row.get('sha256Checksum')==plan['sha256'] and row.get('md5Checksum')==plan['md5'],'mapping remote hash')
    require(remote.download(ids[0],max_bytes=CANARY_MAX)==raw,'mapping actual remote readback')
    payload={'kind':'mount_mapping','owner':owner,'parent':parent,'private':True,'file_id':ids[0],'plan':plan,'plan_sha256':digest(plan),'issued':now,'expires':now+TTL,'quota_status':'not_granted'}
    return {'payload':payload,'signature':base64.b64encode(private_key.sign(canonical(payload))).decode('ascii')}

class MountGuard:
    def __init__(self,mount,proof_path,owner,parent,key,*,clock=time.time,identity_probe=local_mount_identity,mount_pin=None,provider_probe=drivefs_device):
        self.mount=direct(mount);self.proof_path=direct(proof_path);self.owner=owner;self.parent=parent;self.key=key
        self.clock=clock;self.identity_probe=identity_probe;self.mount_pin=mount_pin;self.provider_probe=provider_probe
    def __call__(self):
        try:
            doc=signed(read(self.proof_path),self.key,now=int(self.clock()),kind='mount_mapping')
            require(doc['owner']==self.owner and doc['parent']==self.parent and doc.get('private') is True and doc.get('file_id') and doc.get('quota_status')=='not_granted','mapping proof binding')
            require(doc['expires']-doc['issued']<=TTL,'mapping proof expiry')
            plan=doc['plan'];raw=validate_plan(plan,self.mount)
            require(digest(plan)==doc['plan_sha256'] and plan['owner']==self.owner and plan['parent']==self.parent,'mapping plan binding')
            before=self.identity_probe(self.mount);validate_claim(before,self.mount)
            require(before==plan['claim'],'mount/volume/session remapped')
            require(canary_local_read(self.mount,plan,identity_probe=self.identity_probe,mount_pin=self.mount_pin,provider_probe=self.provider_probe)==raw,'mapping canary local mismatch')
            require(self.identity_probe(self.mount)==before,'mount changed during mapping check')
            return digest(doc)
        except (OSError,ValueError,TypeError,KeyError,ImportError,AttributeError) as e:raise DriveHold('mount mapping unavailable; no real bytes') from e
