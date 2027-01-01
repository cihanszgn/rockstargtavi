import unittest,tempfile,pathlib
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_mailbox import *
from drive_lease_store import signed
from test_drive_receipt_contract import Fake

class BrokerTest(unittest.TestCase):
    def test_nonblocking_exact_request_and_signed_remote(self):
        with tempfile.TemporaryDirectory() as p:
            path=pathlib.Path(p);m=Mailbox(path,clock=lambda:100);remote=Fake();remote.file['name']='a'*64+'.wav';remote.resolve=lambda parent,name:['file']
            sk=Ed25519PrivateKey.generate();v=Verifier(remote,sk,'owner','folder',reserve=1024)
            c=Chunk('a'*64,1024,'a'*64,'b'*32,'d'*64,0,30)
            req={'kind':'pending','owner':'owner','parent':'folder','chunk':c.__dict__,'nonce':'fixture'}
            self.assertIsNone(m.receipt(req));f=next(path.glob('*.request.json'));doc=read(f)
            remote.resolve=lambda *a:['file','collision']
            with self.assertRaises(DriveHold):v.process(doc,now=100)
            remote.resolve=lambda *a:['file'];answer=v.process(doc,now=100)
            atomic(path/f.name.replace('.request.json','.answer.json'),answer)
            got=m.receipt(req);self.assertEqual(signed(got,sk.public_key(),now=100,kind='receipt')['request_sha256'],digest(req))
            self.assertEqual(len(list(path.glob('*.request.json'))),1)
    def test_quota_and_privacy_fail_closed(self):
        remote=Fake();sk=Ed25519PrivateKey.generate();v=Verifier(remote,sk,'owner','folder',reserve=1024)
        plan={'owner':'owner','parent':'folder','seconds':30}
        remote.quota={}
        with self.assertRaises(DriveHold):v.process({'kind':'decode_admission','body':plan,'nonce':'a'*64,'created':100},now=100)
        remote.quota={'limit':100_000_000,'usage':0};remote.folder['shared']=True
        with self.assertRaises(DriveHold):v.process({'kind':'decode_admission','body':plan,'nonce':'a'*64,'created':100},now=100)
