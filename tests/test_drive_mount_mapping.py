import unittest,tempfile,pathlib,types,base64
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_mount_mapping import *
from drive_lease_store import LeaseStore
from drive_decode_lifecycle import DecodeLifecycle
import komixi_audio_cache as ac

class MountMappingTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.r=pathlib.Path(self.tmp.name)
        for n in ('mount','control','scratch','work'):(self.r/n).mkdir()
        self.mount=self.r/'mount';self.clock=[100];self.sk=Ed25519PrivateKey.generate()
        self.claim={'path':str(self.mount),'dev':1,'ino':2,'volume_serial':3,'session':4,'boot':5,'filesystem':'fixture'}
        self.probe=lambda _:dict(self.claim)
        self.plan=make_plan(self.mount,'owner','parent',identity_probe=self.probe)
        self.raw=canary_bytes(self.plan)
        self.common={'shared':False,'trashed':False,'ownerId':'owner','permissions':[{'type':'user','role':'owner','id':'owner'}]}
        self.folder={**self.common,'id':'parent','mimeType':'application/vnd.google-apps.folder'}
        self.file={**self.common,'id':'file','name':self.plan['name'],'parents':['parent'],'mimeType':'application/octet-stream','canDownload':True,'size':len(self.raw),'sha256Checksum':self.plan['sha256'],'md5Checksum':self.plan['md5']}
        self.remote=types.SimpleNamespace(account=lambda:{'ownerId':'owner'},metadata=lambda id:self.folder if id=='parent' else self.file,resolve=lambda *a:['file'],download=lambda *a,**kw:self.raw)
        self.proof=self.r/'control'/'mapping.json'
    def tearDown(self):self.tmp.cleanup()
    def guard(self,owner='owner',parent='parent',mount=None):
        return MountGuard(mount or self.mount,self.proof,owner,parent,self.sk.public_key(),clock=lambda:self.clock[0],identity_probe=self.probe)
    def permit(self):
        write_canary_once(self.mount,self.plan,self.r/'control'/'canary-intent.json',explicit_approved=True,identity_probe=self.probe,space_probe=lambda:100*1024**3)
        e=issue_mapping(self.plan,self.remote,self.sk,now=100,explicit_approved=True);atomic(self.proof,e);return e
    def test_valid_one_time_synthetic_mapping_and_no_quota_grant(self):
        with self.assertRaises(DriveHold):write_canary_once(self.mount,self.plan,self.r/'control'/'canary-intent.json',identity_probe=self.probe)
        e=self.permit();self.assertEqual(e['payload']['quota_status'],'not_granted');self.assertTrue(self.guard()());self.assertNotIn(b'owner',self.raw);self.assertNotIn(b'parent',self.raw)
        with self.assertRaises(DriveHold):write_canary_once(self.mount,self.plan,self.r/'control'/'canary-intent.json',explicit_approved=True,identity_probe=self.probe,space_probe=lambda:100*1024**3)
    def test_c_reserve_blocks_even_synthetic_write(self):
        with self.assertRaises(DriveHold):write_canary_once(self.mount,self.plan,self.r/'control'/'canary-intent.json',explicit_approved=True,identity_probe=self.probe,space_probe=lambda:39*1024**3)
        self.assertFalse(list(self.mount.iterdir()))
    def test_wrong_account_folder_or_ambiguous_remote(self):
        self.remote.account=lambda:{'ownerId':'wrong'}
        with self.assertRaises(DriveHold):issue_mapping(self.plan,self.remote,self.sk,now=100,explicit_approved=True)
        self.remote.account=lambda:{'ownerId':'owner'};self.file['parents']=['wrong']
        with self.assertRaises(DriveHold):issue_mapping(self.plan,self.remote,self.sk,now=100,explicit_approved=True)
        self.file['parents']=['parent'];self.remote.resolve=lambda *a:['file','dup']
        with self.assertRaises(DriveHold):issue_mapping(self.plan,self.remote,self.sk,now=100,explicit_approved=True)
    def test_remap_session_expiry_and_wrong_local_bytes(self):
        self.permit();guard=self.guard()
        for key in ('volume_serial','session','boot','ino'):
            old=self.claim[key];self.claim[key]=old+1
            with self.assertRaises(DriveHold):guard()
            self.claim[key]=old
        with self.assertRaises(DriveHold):self.guard(owner='wrong')()
        with self.assertRaises(DriveHold):self.guard(parent='wrong')()
        self.clock[0]=1001
        with self.assertRaises(DriveHold):guard()
        self.clock[0]=100;(self.mount/self.plan['name']).write_bytes(b'wrong')
        with self.assertRaises(DriveHold):guard()
    def test_missing_mapping_stops_before_budget_decode_or_real_copy(self):
        disk=lambda _:types.SimpleNamespace(free=100*1024**3)
        st=LeaseStore(control=self.r/'control',scratch=self.r/'scratch',mount=self.mount,owner='owner',parent='parent',public_key=self.sk.public_key(),c_drive='x',scratch_drive='y',disk_usage=disk,mount_guard=self.guard())
        pol=ac.Policy(self.r/'work',self.r/'managed',self.r/'work',self.r/'managed',disk_usage=disk)
        life=DecodeLifecycle(st,pol);folder=self.r/'work'/'dokum'/'kick-case';folder.mkdir(parents=True)
        plan=life.plan(folder,'a'*20+'.wav',1,0,1)
        broker=types.SimpleNamespace(capacity=lambda _:self.fail('must not request quota before mapping'))
        with self.assertRaises(ac.CacheBlocked):life.acquire(plan,broker,lambda *_:self.fail('must not decode'),now=100)
        self.assertFalse((self.r/'managed').exists());self.assertFalse(life.journal.exists());self.assertFalse(list(self.mount.iterdir()))

    def test_drivefs_zero_link_only_pinned_mount_reconciles_once(self):
        self.claim.update(filesystem='FAT32',dev=3,volume_serial=3)
        self.plan=make_plan(self.mount,'owner','parent',identity_probe=self.probe);self.raw=canary_bytes(self.plan)
        target=self.mount/self.plan['name'];target.write_bytes(self.raw)
        journal=self.r/'control'/'canary-intent.json';atomic(journal,{'plan':self.plan,'state':'consumed'})
        provider={'device':r'\Device\Volume{042dcf0d-1a8b-3c45-87b7-1a3469d2a54b}','label':'Google Drive','filesystem':'FAT32','volume_serial':3,'session':4,'exe':r'C:\Program Files\Google\Drive File Stream\135.0.1.0\GoogleDriveFS.exe'}
        pin={'claim':dict(self.claim),'provider':dict(provider)}
        real_lstat=pathlib.Path.lstat;real_fstat=os.fstat
        mutate={'st_dev':3,'st_nlink':0,'st_reparse_tag':0,'st_file_attributes':128}
        def fake(s):
            fields={k:getattr(s,k) for k in ('st_mode','st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns','st_nlink')};fields.update(mutate);return types.SimpleNamespace(**fields)
        def lstat(p,*a,**kw):
            s=real_lstat(p,*a,**kw);return fake(s) if p==target else s
        def fstat(fd):return fake(real_fstat(fd))
        def check(**extra):return reconcile_canary(self.mount,self.plan,journal,explicit_approved=True,identity_probe=self.probe,provider_probe=lambda _:dict(provider),**extra)
        with patch.object(pathlib.Path,'lstat',lstat),patch('os.fstat',fstat):
            with self.assertRaises(DriveHold):check()
            self.assertEqual(check(mount_pin=pin),self.raw)
            with self.assertRaises(DriveHold):regular(target)
            with self.assertRaises(DriveHold):write_canary_once(self.mount,self.plan,journal,explicit_approved=True,identity_probe=self.probe,space_probe=lambda:100*1024**3,mount_pin=pin,provider_probe=lambda _:provider)
            for k,v in [('device',r'\Device\Volume{142dcf0d-1a8b-3c45-87b7-1a3469d2a54b}'),('label','Normal disk'),('filesystem','NTFS'),('session',99),('volume_serial',99),('exe',r'C:\fake.exe')]:
                old=provider[k];provider[k]=v
                with self.assertRaises(DriveHold):check(mount_pin=pin)
                provider[k]=old
            for k,v in [('st_reparse_tag',1),('st_file_attributes',0x400),('st_dev',99),('st_nlink',2)]:
                old=mutate[k];mutate[k]=v
                with self.assertRaises(DriveHold):check(mount_pin=pin)
                mutate[k]=old
            bad=dict(pin,claim=dict(pin['claim'],path=str(self.r/'other')))
            with self.assertRaises(DriveHold):check(mount_pin=bad)
        self.assertEqual(target.read_bytes(),self.raw)
        with self.assertRaises(DriveHold):reconcile_canary(self.mount,self.plan,journal,identity_probe=self.probe,mount_pin=pin)
        atomic(journal,{'plan':dict(self.plan,nonce='other'),'state':'consumed'})
        with self.assertRaises(DriveHold):check(mount_pin=pin)
