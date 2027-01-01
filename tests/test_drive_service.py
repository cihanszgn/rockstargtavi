import unittest,tempfile,pathlib,types,base64,io,wave,hashlib,sqlite3
from unittest.mock import patch
from dataclasses import asdict
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PrivateFormat,NoEncryption
from drive_receipt_contract import Chunk,DriveHold
from drive_lease_store import canonical
import drive_service as svc
class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name);self.key=Ed25519PrivateKey.generate()
        self.keypath=self.root/'signer.key';self.keypath.write_bytes(self.key.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption()))
        self.a={'owner':'owner','parent':'folder','mode':'production','grant_kind':'personal','owner_email':'x@example.invalid','activation_id':'fixture','version':1}
        self.free=20*1024**3;self.uploads=[];self.objects={};self.ambiguous=False
        out=io.BytesIO();pcm=b'\1\0'*(16000*2)
        with wave.open(out,'wb') as f:f.setparams((1,2,16000,0,'NONE','not compressed'));f.writeframes(pcm)
        self.raw=out.getvalue();self.c=asdict(Chunk('a'*64,len(self.raw),hashlib.sha256(self.raw).hexdigest(),hashlib.md5(self.raw,usedforsecurity=False).hexdigest(),hashlib.sha256(pcm).hexdigest(),0,2))
        self.doc={'kind':'pending','owner':'owner','parent':'folder','chunk':self.c,'nonce':'b'*64,'created':1}
        self.patches=[patch.object(svc,'ROOT',self.root),patch.object(svc,'activation',return_value=self.a),patch.object(svc,'fresh',side_effect=lambda _:('fake',self.free)),patch.object(svc,'local_file',side_effect=lambda p:p),patch.object(svc,'db_open',side_effect=self.db),patch.object(svc,'get',return_value={'ids':['file-id']}),patch.object(svc,'upload',side_effect=self.upload),patch.object(svc,'exact',side_effect=self.exact)]
        for p in self.patches:p.start()
    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()
    def db(self):
        db=sqlite3.connect(self.root/'journal.db');db.execute('CREATE TABLE IF NOT EXISTS ops(key TEXT PRIMARY KEY, req TEXT UNIQUE, fid TEXT UNIQUE, name TEXT, size INTEGER, state TEXT)');db.execute('CREATE TABLE IF NOT EXISTS archives(key TEXT PRIMARY KEY, req TEXT UNIQUE, fid TEXT UNIQUE, name TEXT, size INTEGER, state TEXT)');db.commit();return db
    def upload(self,t,a,fid,name,raw):self.uploads.append(fid);self.objects[fid]=raw
    def exact(self,t,a,c,fid,name):
        if self.ambiguous:raise DriveHold('uncertain')
        raw=self.objects[fid];svc.validate_pcm(raw,c);return raw
    def go(self,mode,doc=None,raw=None,synthetic=False):
        x={'mode':mode,'doc':doc}
        if raw is not None:x.update(data=base64.b64encode(raw).decode(),synthetic=synthetic)
        return svc.run(x)
    def test_one_upload_replay_and_restore(self):
        self.assertIsNone(self.go('receipt',self.doc))
        r=self.go('upload',self.doc,self.raw);self.assertEqual(r['payload']['file_id'],'file-id')
        self.assertEqual(self.go('receipt',self.doc)['payload']['file_id'],'file-id')
        self.go('upload',self.doc,self.raw);self.assertEqual(len(self.uploads),1)
        p=self.go('restore',{'kind':'drive-audio-v1','chunk':self.c});self.assertEqual(base64.b64decode(p['data']),self.raw)
    def test_lost_response_reconciles_same_id(self):
        self.ambiguous=True
        with self.assertRaises(DriveHold):self.go('upload',self.doc,self.raw)
        with self.assertRaises(DriveHold):self.go('upload',self.doc,self.raw)
        self.assertEqual(len(self.uploads),1)
        self.ambiguous=False;self.assertEqual(self.go('receipt',self.doc)['payload']['file_id'],'file-id')
    def test_quota_hold_before_reserve(self):
        self.free=1
        with self.assertRaises(DriveHold):self.go('upload',self.doc,self.raw)
        self.assertEqual(self.uploads,[])
    def test_owner_and_synthetic_rejected(self):
        with self.assertRaises(DriveHold):self.go('upload',{**self.doc,'owner':'other'},self.raw)
        with self.assertRaises(DriveHold):self.go('upload',self.doc,self.raw,True)
        self.assertEqual(self.uploads,[])
    def test_unknown_mode_no_auth(self):
        with patch.object(svc,'fresh') as fr:
            with self.assertRaises(DriveHold):self.go('delete',self.doc)
            fr.assert_not_called()
    def test_bad_pcm_rejected(self):
        raw=self.raw[:-20]
        with self.assertRaises(DriveHold):self.go('upload',self.doc,raw)
        self.assertEqual(self.uploads,[])
    def test_conflicting_request_key_hold(self):
        self.go('upload',self.doc,self.raw)
        with self.assertRaises(DriveHold):self.go('upload',{**self.doc,'nonce':'x'},self.raw)
        self.assertEqual(len(self.uploads),1)
if __name__=='__main__':unittest.main()

