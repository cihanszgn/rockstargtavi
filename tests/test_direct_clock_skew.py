import base64,pathlib,tempfile,types,unittest,wave
from unittest import mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_lease_store import signed,canonical,media,atomic,DriveHold
from drive_receipt_contract import Chunk
from drive_direct import DirectLeaseStore

class ClockSkew(unittest.TestCase):
    def setUp(self):
        self.sk=Ed25519PrivateKey.generate();self.pk=self.sk.public_key();self.now=100
    def envelope(self,kind='reopen',issued=102,expires=130,**fields):
        d=dict(kind=kind,issued=issued,expires=expires,**fields)
        return {'payload':d,'signature':base64.b64encode(self.sk.sign(canonical(d))).decode()}
    def test_exact_future_bound(self):
        for issued in (99,100,101,102):self.assertEqual(signed(self.envelope(issued=issued),self.pk,now=100,kind='reopen',future_skew=2)['issued'],issued)
        with self.assertRaises(DriveHold):signed(self.envelope(issued=103),self.pk,now=100,kind='reopen',future_skew=2)
    def test_expiry_stays_strict(self):
        for issued,expires in ((99,99),(102,101),(102,1903),(99,1899)):
            if (issued,expires)==(99,1899):continue
            with self.subTest(issued=issued,expires=expires),self.assertRaises(DriveHold):signed(self.envelope(issued=issued,expires=expires),self.pk,now=100,kind='reopen',future_skew=2)
        self.assertEqual(signed(self.envelope(issued=100,expires=100),self.pk,now=100,kind='reopen',future_skew=2)['expires'],100)
        self.assertEqual(signed(self.envelope(issued=99,expires=1899),self.pk,now=100,kind='reopen',future_skew=2)['expires'],1899)
    def test_kind_signature_types_and_policy(self):
        for e in (self.envelope(kind='receipt'),self.envelope(issued=True),self.envelope(expires='130')):
            with self.assertRaises(DriveHold):signed(e,self.pk,now=100,kind='reopen',future_skew=2)
        bad=self.envelope();bad['payload']['issued']=100
        with self.assertRaises(DriveHold):signed(bad,self.pk,now=100,kind='reopen',future_skew=2)
        for skew in (1,3,True,-1):
            with self.assertRaises(DriveHold):signed(self.envelope(),self.pk,now=100,kind='reopen',future_skew=skew)
        for kind in ('admission','receipt','capacity'):
            with self.assertRaises(DriveHold):signed(self.envelope(kind=kind),self.pk,now=100,kind=kind)
            with self.assertRaises(DriveHold):signed(self.envelope(kind=kind),self.pk,now=100,kind=kind,future_skew=2)
        with self.assertRaises(DriveHold):signed(self.envelope(),self.pk,now=100,kind='reopen')
    def test_direct_reopen_and_release_exact_identity(self):
        with tempfile.TemporaryDirectory() as td:
            r=pathlib.Path(td);[ (r/n).mkdir() for n in ('control','scratch','mount') ];src=r/'fixture.wav'
            with wave.open(str(src),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000);f.writeframes(b'\0\0'*16000)
            m=media(src);c=Chunk('a'*64,m['size'],m['sha256'],m['md5'],m['pcm_sha256'],0,1)
            fields=dict(file_id='file',chunk_key=c.key,owner='owner',parent='folder',private=True,size=c.size,sha256=c.sha256,md5=c.md5)
            proof=self.envelope(**fields);broker=mock.Mock();broker.rpc.return_value={'proof':proof,'data':base64.b64encode(src.read_bytes()).decode()}
            s=DirectLeaseStore(broker=broker,control=r/'control',scratch=r/'scratch',mount=r/'mount',owner='owner',parent='folder',public_key=self.pk,c_drive='x',scratch_drive='y',disk_usage=lambda _:types.SimpleNamespace(free=100*1024**3))
            atomic(s._paths(c.key)[2],self.envelope(kind='receipt',issued=1,expires=10,**fields))
            for field,value in [('owner','other'),('parent','other'),('file_id','other'),('chunk_key','b'*64),('sha256','b'*64),('md5','b'*32),('size',c.size+1),('private',False)]:
                bad={**fields,field:value}
                with self.subTest(field=field),self.assertRaises(DriveHold):s.reopen(c,self.envelope(**bad),now=100,consumer='c'*64)
            with self.assertRaises(DriveHold):s.reopen(c,proof,now=100,consumer='bad')
            self.assertFalse(s.state.exists());self.assertEqual(broker.rpc.call_count,0)
            with mock.patch('drive_direct.time.time',return_value=100):local=s.reopen(c,proof,now=100,consumer='c'*64)
            self.assertEqual(local.read_bytes(),src.read_bytes());self.assertEqual(broker.rpc.call_count,1)
            with self.assertRaises(DriveHold):s.release_reopen(lease_refs=0,queued_local_consumers=0,now=100,consumer='d'*64)
            self.assertTrue(local.exists())
            s.release_reopen(lease_refs=0,queued_local_consumers=0,now=100,consumer='c'*64)
            self.assertFalse(local.exists());self.assertFalse(s.state.exists())
if __name__=='__main__':unittest.main()
