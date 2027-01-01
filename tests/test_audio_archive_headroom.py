import unittest,base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_lease_store import canonical,digest,DriveHold,MAX_CHUNK
from drive_runtime import TemporaryBroker
from drive_mp4_archive import capacity_descriptor
NOW=1799000000
class Fake:
    def __init__(self,key,a,clock):
        self.key=key;self.a=a;self.clock=clock;self.calls=[];self.used=0
        self.quota=20*1024**3;self.unresolved=0;self.mutate=lambda p:p;self.delay=False
    def rpc(self,mode,*args,activation=None):
        self.calls.append(mode);assert activation==self.a
        p={'kind':{'archive_capacity':'mp4_archive_capacity','capacity':'decode_admission','receipt':'receipt','reopen':'reopen','admission':'admission'}[mode],**self.a,'issued':NOW-1,'expires':NOW+30}
        if mode=='archive_capacity':
            q=args[0];assert q==capacity_descriptor('owner','parent')
            p.update(request_sha256=digest(q),owner='owner',parent='parent',required_bytes=3*MAX_CHUNK,aggregate_used=self.used,quota_free=self.quota,reserve=10*1024**3,unresolved=self.unresolved)
            p=self.mutate(p)
        if mode=='capacity' and self.delay:self.clock[0]=NOW+30
        return {'payload':p,'signature':base64.b64encode(self.key.sign(canonical(p))).decode()}
class Test(unittest.TestCase):
    def setUp(self):
        self.k=Ed25519PrivateKey.generate();self.a={'activation_id':'b'*32,'valid_until':NOW+10000,'runtime_seal_sha256':'c'*64,'archive_allowed':True,'sender_public_key_sha256':'d'*64};self.now=[NOW];self.raw=Fake(self.k,self.a,self.now);self.b=TemporaryBroker(self.raw,lambda:self.now[0],self.a,self.k.public_key());self.plan={'owner':'owner','parent':'parent','kind':'decode-plan'}
    def capacity(self):return self.b.capacity(self.plan)
    def test_exact_boundary(self):
        self.raw.used=1024**3-4*MAX_CHUNK;self.capacity();self.assertEqual(self.raw.calls,['archive_capacity','capacity'])
    def test_one_byte_below_headroom(self):
        self.raw.used=1024**3-4*MAX_CHUNK+1;self.assertRaises(DriveHold,self.capacity);self.assertEqual(self.raw.calls,['archive_capacity'])
    def test_quota_boundary(self):
        self.raw.quota=10*1024**3+4*MAX_CHUNK;self.capacity()
        self.raw.quota-=1;self.assertRaises(DriveHold,self.capacity)
    def test_wrong_owner(self):
        self.raw.mutate=lambda p:{**p,'owner':'other'};self.assertRaises(DriveHold,self.capacity)
    def test_wrong_activation(self):
        self.raw.mutate=lambda p:{**p,'activation_id':'e'*32};self.assertRaises(DriveHold,self.capacity)
    def test_unresolved(self):
        self.raw.unresolved=1;self.assertRaises(DriveHold,self.capacity)
    def test_expired_after_capacity(self):
        self.raw.delay=True;self.assertRaises(DriveHold,self.capacity)
    def test_missing_aggregate(self):
        self.raw.mutate=lambda p:{k:v for k,v in p.items() if k!='aggregate_used'};self.assertRaises(DriveHold,self.capacity)
    def test_reopen_and_pending_unchanged(self):
        self.raw.used=1024**3;self.b.receipt({});self.b.fresh({});self.b.admission({});self.assertEqual(self.raw.calls,['receipt','reopen','admission'])
    def test_non_archive_temporary_unchanged(self):
        a={k:v for k,v in self.a.items() if k not in ('archive_allowed','sender_public_key_sha256')};raw=Fake(self.k,a,self.now);b=TemporaryBroker(raw,lambda:self.now[0],a,self.k.public_key());b.capacity(self.plan);self.assertEqual(raw.calls,['capacity'])
if __name__=='__main__':unittest.main(verbosity=2)
