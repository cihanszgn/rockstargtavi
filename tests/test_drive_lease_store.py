import unittest,tempfile,pathlib,wave,base64,types
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_lease_store import *

class LeaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name)
        for n in ('control','scratch','mount'): (self.root/n).mkdir()
        self.sk=Ed25519PrivateKey.generate();self.src=self.root/'fixture.wav'
        with wave.open(str(self.src),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000);f.writeframes(b'\0\0'*16000)
        m=media(self.src);self.c=Chunk('a'*64,m['size'],m['sha256'],m['md5'],m['pcm_sha256'],0,1)
    def tearDown(self):self.tmp.cleanup()
    def store(self):return LeaseStore(control=self.root/'control',scratch=self.root/'scratch',mount=self.root/'mount',owner='owner',parent='folder',public_key=self.sk.public_key(),c_drive='x',scratch_drive='y',disk_usage=lambda _:types.SimpleNamespace(free=100*1024**3))
    def sign(self,d):
        p={**d,'issued':100,'expires':200};return {'payload':p,'signature':base64.b64encode(self.sk.sign(canonical(p))).decode()}
    def req(self,s):
        r=s.request(self.c,now=100);copy_exact(self.src,s.pending_path(r),r['chunk']);s.bind_pending(r);return r
    def adm(self,r):return self.sign({'kind':'admission','request_sha256':digest(r),'owner':'owner','parent':'folder','quota_free':10**8,'reserve':1024})
    def rec(self,r):return self.sign({'kind':'receipt','request_sha256':digest(r),'owner':'owner','parent':'folder','private':True,'file_id':'file','size':self.c.size,'sha256':self.c.sha256,'md5':self.c.md5})
    def fresh(self):return self.sign({'kind':'reopen','chunk_key':self.c.key,'owner':'owner','parent':'folder','private':True,'file_id':'file','size':self.c.size,'sha256':self.c.sha256,'md5':self.c.md5})
    def test_restart_idempotent_publish_receipt_and_reopen(self):
        s=self.store();r=self.req(s);s.publish(r,self.adm(r),now=100)
        s=self.store();self.assertEqual(s.request(self.c,now=101),r);s.publish(r,self.adm(r),now=101)
        remote=self.root/'mount'/(self.c.key+'.wav');before=remote.read_bytes()
        s.accept(r,self.rec(r),now=101);s=self.store()
        s.release(r,lease_refs=0,queued_local_consumers=0,now=101)
        self.assertFalse(s.state.exists());self.assertEqual(remote.read_bytes(),before)
        restored=s.reopen(self.c,self.fresh(),now=101,consumer="c"*64);self.assertEqual(restored.read_bytes(),before)
        with self.assertRaises(DriveHold):s.reopen(self.c,self.fresh(),now=101,consumer="d"*64)
        s.release_reopen(lease_refs=0,queued_local_consumers=0,now=101,consumer="c"*64);self.assertFalse(restored.exists())
    def test_mount_not_receipt_and_refs_block_release(self):
        s=self.store();r=self.req(s);s.publish(r,self.adm(r),now=100)
        with self.assertRaises((DriveHold,FileNotFoundError)):s.release(r,lease_refs=0,queued_local_consumers=0,now=100)
        s.accept(r,self.rec(r),now=100)
        with self.assertRaises(DriveHold):s.release(r,lease_refs=1,queued_local_consumers=0,now=100)
        self.assertTrue(s.pending_path(r).exists())
    def test_forged_stale_quota_and_collision(self):
        s=self.store();r=self.req(s);a=self.adm(r);a['payload']['quota_free']=0
        with self.assertRaises(DriveHold):s.publish(r,a,now=100)
        with self.assertRaises(DriveHold):s.publish(r,self.adm(r),now=201)
        remote=self.root/'mount'/(self.c.key+'.wav');remote.write_bytes(b'x')
        with self.assertRaises((DriveHold,EOFError,wave.Error)):s.publish(r,self.adm(r),now=100)
        self.assertEqual(remote.read_bytes(),b'x')
    def test_missing_or_tampered_remote_restore_fails(self):
        s=self.store();r=self.req(s);s.publish(r,self.adm(r),now=100);s.accept(r,self.rec(r),now=100);s.release(r,lease_refs=0,queued_local_consumers=0,now=100)
        remote=self.root/'mount'/(self.c.key+'.wav');raw=remote.read_bytes();remote.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
        with self.assertRaises(DriveHold):s.reopen(self.c,self.fresh(),now=100,consumer="c"*64)
        self.assertTrue(s.state.exists())
    def test_one_pending(self):
        s=self.store();r=self.req(s);other=Chunk('b'*64,self.c.size,self.c.sha256,self.c.md5,self.c.pcm_sha256,0,1)
        with self.assertRaises(DriveHold):s.request(other,now=100)

