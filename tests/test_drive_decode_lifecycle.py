import unittest,tempfile,pathlib,wave,base64,types
from unittest import mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_lease_store import *
from drive_decode_lifecycle import DecodeLifecycle
import klip_konusma as k
import komixi_audio_cache as ac

class DecodeTest(unittest.TestCase):
    def test_actual_decoder_budget_then_private_receipt_and_checkpoint(self):
        with tempfile.TemporaryDirectory() as d:
            r=pathlib.Path(d)
            for n in ('control','scratch','mount','work'):(r/n).mkdir()
            folder=r/'work'/'dokum'/'kick-fixture';folder.mkdir(parents=True)
            sk=Ed25519PrivateKey.generate();disk=lambda _:types.SimpleNamespace(free=100*1024**3)
            store=LeaseStore(control=r/'control',scratch=r/'scratch',mount=r/'mount',owner='owner',parent='folder',public_key=sk.public_key(),c_drive='x',scratch_drive='y',disk_usage=disk)
            pol=ac.Policy(r/'work',r/'managed-temp',r/'work',r/'managed-temp',reserve_c=1,reserve_d=2,max_job=8*ac.MIB,max_total=16*ac.MIB,max_temp=2*ac.MIB,max_tour=12*ac.MIB,tour='b'*32,disk_usage=disk)
            life=DecodeLifecycle(store,pol);plan=life.plan(folder,'a'*20+'.wav',30,0,30);calls=[]
            def sign(doc):
                doc={**doc,'issued':100,'expires':200};return {'payload':doc,'signature':base64.b64encode(sk.sign(canonical(doc))).decode()}
            cap=sign({'kind':'decode_admission','plan_sha256':digest(plan),'owner':'owner','parent':'folder','quota_free':10**8,'reserve':1024})
            def ff(cmd,**kw):
                calls.append(cmd);self.assertEqual(cmd[-1],'pipe:1');return types.SimpleNamespace(returncode=0,stdout=b'\0\0'*(30*16000),stderr=b'')
            def decode(path,budget):return k.ses_al('unused','synthetic',0,30,path,budget=budget)
            with mock.patch.object(k.subprocess,'run',ff):
                with self.assertRaises(ac.CacheBlocked):life.prepare(plan,None,decode,now=100)
                self.assertEqual(calls,[])
                doc=life.prepare(plan,cap,decode,now=100)
                self.assertEqual(len(calls),1)
            req=doc['request'];c=req['chunk'];path=pathlib.Path(doc['generated'])
            self.assertTrue(path.exists())
            journal=r/'managed-temp'/'.rounds'/('b'*32+'.json');self.assertTrue(journal.exists())
            adm=sign({'kind':'admission','request_sha256':digest(req),'owner':'owner','parent':'folder','quota_free':10**8,'reserve':1024})
            store.publish(req,adm,now=100)
            rec=sign({'kind':'receipt','request_sha256':digest(req),'owner':'owner','parent':'folder','private':True,'file_id':'file','size':c['size'],'sha256':c['sha256'],'md5':c['md5']})
            with self.assertRaises(ac.CacheBlocked):life.complete(doc,rec,lambda _:False,now=100,lease_refs=0,queued_local_consumers=0)
            self.assertTrue(path.exists());self.assertTrue(store.state.exists())
            out=r/'work'/'checkpoint.json'
            def checkpoint(ref):atomic(out,ref);return True
            original_unlink=pathlib.Path.unlink
            def crash_after_lease_release(p,*a,**kw):
                if p==path:raise OSError('synthetic process failure')
                return original_unlink(p,*a,**kw)
            with mock.patch.object(pathlib.Path,'unlink',crash_after_lease_release):
                with self.assertRaises(ac.CacheBlocked):life.complete(doc,rec,checkpoint,now=100,lease_refs=0,queued_local_consumers=0)
            self.assertFalse(store.state.exists());self.assertTrue(path.exists());self.assertTrue(life.journal.exists())
            ref=life.complete(doc,rec,checkpoint,now=100,lease_refs=0,queued_local_consumers=0)
            self.assertEqual(read(out),ref);self.assertFalse(path.exists());self.assertFalse(store.state.exists());self.assertFalse(life.journal.exists());self.assertTrue((r/'mount'/(c['key']+'.wav')).exists())
