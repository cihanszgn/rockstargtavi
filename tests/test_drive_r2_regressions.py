import unittest, tempfile, pathlib, types, wave, base64, time
from unittest import mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_lease_store import *
from drive_alignment import AlignmentResolver
from drive_decode_lifecycle import DecodeLifecycle
from drive_mailbox import Mailbox,Verifier
from test_drive_receipt_contract import Fake
from komixi_audio_cache import Policy,CacheBlocked,TourLedger,MIB
from test_drive_lease_store import LeaseTest

class R2(unittest.TestCase):
    def test_nested_resolver_cannot_delete_first(self):
        fixture=LeaseTest();fixture.setUp()
        try:
            s=fixture.store();r=fixture.req(s);s.publish(r,fixture.adm(r),now=100);s.accept(r,fixture.rec(r),now=100);s.release(r,lease_refs=0,queued_local_consumers=0,now=100)
            resolver=AlignmentResolver(s,lambda _:fixture.fresh(),lambda:100)
            ref={'kind':'drive-audio-v1','chunk':asdict(fixture.c)}
            with resolver.open(ref) as p:
                with self.assertRaises(CacheBlocked):
                    with resolver.open(ref):pass
                self.assertTrue(p.exists())
                with self.assertRaises(DriveHold):s.release_reopen(lease_refs=0,queued_local_consumers=0,consumer='z'*64,now=100)
                self.assertTrue(p.exists())
            self.assertFalse(p.exists())
        finally:fixture.tearDown()
    def test_mailbox_expired_response_rotates_and_wrong_nonce_does_not_pass(self):
        with tempfile.TemporaryDirectory() as d:
            r=pathlib.Path(d);clock=[100];m=Mailbox(r,clock=lambda:clock[0]);remote=Fake();remote.file['name']='a'*64+'.wav';remote.resolve=lambda *a:['file']
            sk=Ed25519PrivateKey.generate();v=Verifier(remote,sk,'owner','folder',reserve=1024)
            c=Chunk('a'*64,1024,'a'*64,'b'*32,'d'*64,0,30)
            req={'kind':'pending','owner':'owner','parent':'folder','chunk':asdict(c),'nonce':'fixture'}
            self.assertIsNone(m.receipt(req));first=next(r.glob('*.request.json'));old=read(first)
            proof=v.process(old,now=100);atomic(first.with_name(first.name.replace('.request.json','.answer.json')),proof)
            self.assertEqual(m.receipt(req),proof)
            clock[0]=1001;self.assertIsNone(m.receipt(req))
            fresh=next(x for x in r.glob('*.request.json') if x!=first);self.assertNotEqual(read(fresh)['nonce'],old['nonce'])
            target=fresh.with_name(fresh.name.replace('.request.json','.answer.json'));atomic(target,proof)
            with self.assertRaises(DriveHold):m.receipt(req)
            atomic(target,v.process(read(fresh),now=1001));self.assertIsNotNone(m.receipt(req))
    def test_reopen_proof_consumed_once(self):
        with tempfile.TemporaryDirectory() as d:
            r=pathlib.Path(d);m=Mailbox(r,clock=lambda:100);remote=Fake();remote.file['name']='a'*64+'.wav';remote.resolve=lambda *a:['file']
            sk=Ed25519PrivateKey.generate();v=Verifier(remote,sk,'owner','folder',reserve=1024)
            c=Chunk('a'*64,1024,'a'*64,'b'*32,'d'*64,0,30);ref={'kind':'drive-audio-v1','chunk':asdict(c)}
            self.assertIsNone(m.fresh(ref));first=next(r.glob('*.request.json'));proof=v.process(read(first),now=100)
            atomic(first.with_name(first.name.replace('.request.json','.answer.json')),proof)
            self.assertEqual(m.fresh(ref),proof);self.assertIsNone(m.fresh(ref))
            self.assertEqual(len(list(r.glob('*.request.json'))),2)
    def test_malformed_wav_is_typed(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'bad.wav';p.write_bytes(b'broken')
            with self.assertRaises(DriveHold):media(p)
    def test_replaced_lock_is_preserved(self):
        fixture=LeaseTest();fixture.setUp()
        try:
            s=fixture.store()
            with self.assertRaises(DriveHold):
                with s.held():
                    s.lock.unlink();s.lock.write_bytes(b'new owner')
            self.assertEqual(s.lock.read_bytes(),b'new owner')
        finally:fixture.tearDown()
    def test_decode_owner_lost_reply_and_exact_cleanup(self):
        fixture=LeaseTest();fixture.setUp()
        try:
            s=fixture.store();r=fixture.root;(r/'work').mkdir();folder=r/'work'/'dokum'/'kick-fixture';folder.mkdir(parents=True)
            disk=lambda _:types.SimpleNamespace(free=100*1024**3)
            p=Policy(r/'work',r/'managed-temp',r/'work',r/'managed-temp',reserve_c=1,reserve_d=2,max_job=8*MIB,max_total=16*MIB,max_temp=2*MIB,max_tour=12*MIB,tour='c'*32,disk_usage=disk)
            life=DecodeLifecycle(s,p);plan=life.plan(folder,'a'*20+'.wav',1,0,1)
            cap=fixture.sign({'kind':'decode_admission','plan_sha256':digest(plan),'owner':'owner','parent':'folder','quota_free':10**8,'reserve':1024})
            calls=[];ready=[False];admissions=[]
            def decode(path,budget):
                calls.append(path)
                # Rival operation during first decode is denied.
                with self.assertRaises(CacheBlocked):life.prepare(plan,cap,lambda *_:self.fail('duplicate decoder'),now=100)
                budget.before_final(fixture.src.stat().st_size)
                tmp=path.with_suffix(f'.{budget.rid}.part.wav');tmp.write_bytes(fixture.src.read_bytes());budget.publish(tmp,path)
                return {'yol':str(path),'delikler':[]}
            def admission(req):
                admissions.append(1)
                if len(admissions)>1:raise DriveHold('quota now closed')
                return fixture.sign({'kind':'admission','request_sha256':digest(req),'owner':'owner','parent':'folder','quota_free':10**8,'reserve':1024})
            def receipt(req):
                if not ready[0]:return None
                c=req['chunk'];return fixture.sign({'kind':'receipt','request_sha256':digest(req),'owner':'owner','parent':'folder','private':True,'file_id':'file','size':c['size'],'sha256':c['sha256'],'md5':c['md5']})
            broker=types.SimpleNamespace(capacity=lambda _:cap,admission=admission,receipt=receipt)
            with self.assertRaises(CacheBlocked):life.acquire(plan,broker,decode,now=100)
            self.assertEqual(len(calls),1);self.assertEqual(len(admissions),1)
            ready[0]=True;doc,proof=life.acquire(plan,broker,decode,now=100)
            self.assertEqual(len(admissions),1)
            with self.assertRaises(CacheBlocked):life.acquire(plan,broker,decode,now=100)
            path=pathlib.Path(doc['generated']);sub=path.parent.parent/'other';sub.mkdir();sibling=sub/path.name;sibling.write_bytes(path.read_bytes())
            tampered={**doc,'generated':str(sibling)};atomic(life.journal,tampered)
            with self.assertRaises(CacheBlocked):life.complete(tampered,proof,lambda _:True,now=100,lease_refs=0,queued_local_consumers=0)
            self.assertTrue(sibling.exists());self.assertTrue(path.exists())
            atomic(life.journal,doc)
            life.complete(doc,proof,lambda _:True,now=100,lease_refs=0,queued_local_consumers=0)
            self.assertFalse(path.exists());self.assertTrue(sibling.exists())
            rows,_=TourLedger.read_path(p.root/'.rounds'/('c'*32+'.json'))
            self.assertEqual(len(rows),2);self.assertTrue(any(x['target'].startswith('drive-') for x in rows.values()))
        finally:fixture.tearDown()
    def test_legacy_before_broker_even_when_down(self):
        fixture=LeaseTest();fixture.setUp()
        try:
            s=fixture.store();r=fixture.root;(r/'work').mkdir();folder=r/'work'/'dokum'/'kick-fixture';(folder/'ses').mkdir(parents=True)
            path=folder/'ses'/('a'*20+'.wav');path.write_bytes(fixture.src.read_bytes())
            disk=lambda _:types.SimpleNamespace(free=100*1024**3)
            p=Policy(r/'work',r/'managed-temp',r/'work',r/'managed-temp',disk_usage=disk)
            life=DecodeLifecycle(s,p);plan=life.plan(folder,path.name,1,0,1)
            broker=types.SimpleNamespace(capacity=lambda _:self.fail('remote called'))
            self.assertEqual(life.acquire(plan,broker,lambda *_:self.fail('decoded'),now=100),({'legacy':str(path)},None))
        finally:fixture.tearDown()
