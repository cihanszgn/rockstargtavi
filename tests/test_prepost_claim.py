import unittest,copy,base64,hashlib,tempfile,pathlib,concurrent.futures,threading
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from drive_lease_store import canonical,digest,DriveHold,MAX_CHUNK
import komixi_prepost_claim as m
import komixi_local_private_policy as policy
NOW=1799000000
def sign(key,p):return {'payload':p,'signature':base64.b64encode(key.sign(canonical(p))).decode()}
class Test(unittest.TestCase):
 def setUp(self):
  self.s=Ed25519PrivateKey.generate();self.d=Ed25519PrivateKey.generate()
  self.a={'activation_id':'a'*32,'valid_until':NOW+10000,'runtime_seal_sha256':'b'*64,'archive_allowed':True,'sender_public_key_sha256':hashlib.sha256(self.s.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).hexdigest()}
  self.cid=m.PREFIX+'9901';self.r={'epoch':self.a['activation_id'],'activation_id':self.a['activation_id'],'candidate_id':self.cid,'bounded_recovery':{'vod':m.VOD,'analysis_sha256':m.ANALYSIS,'number':9901,'plan_sha256':'f'*64}}
  self.i={'platform':'youtube','bicim':'short','hesap':'klip','gizli':True,'onay_nesil':1,'medya_sha256':'c'*64,'metin_ozeti':'test','boyut':24}
  self.selection={**{k:v for k,v in self.r.items() if k!='bounded_recovery'},'identity':self.i};self.variants={'final':{'sha256':'c'*64,'md5':'d'*32,'size':24},'clean':{'sha256':'e'*64,'md5':'f'*32,'size':25}}
  self.scope={'owner':'owner','parent':'parent','nonce':'1'*64,'authorization_sha256':'2'*64}
  self.rp={'kind':'komixi_final_only_ready_v1','activation':self.a,'vod':m.VOD,'analysis_sha256':m.ANALYSIS,'base_cap':m.BASE,'supplement_cap':m.EXTRA,'required_pair_bytes':m.PAIR,'required_readiness_bytes':m.READY_BYTES,'quota_free':20*1024**3,'reserve':m.RESERVE,**self.scope,'aggregate_used':1057332008,'archive_only':True,'no_new_audio':True,'one_pair':True,'unresolved':0,'nonce':'1'*64,'issued':NOW-1,'expires':NOW+30}
  self.ready=sign(self.d,self.rp);self.ledger={};self.auth=policy.LocalAuthority(self.a['activation_id'],self.cid,'a'*40,policy.OLD_ROW_SHA)
 def build(self,policy_ok=True):
  with patch.object(policy,'blocks',return_value=not policy_ok):
   return m.make_payload(ready=self.ready,server_key=self.d.public_key(),scope=self.scope,render=self.r,selection=self.selection,variant_bytes=self.variants,ledger=self.ledger,authority=self.auth,origin_revision='a'*40,release_revision='a'*40,a=self.a,now=NOW,lease=lambda:True)
 def claim(self):return m.sign_claim(self.build(),self.s)
 def validate(self,e):return m.validate_claim(e,ready=self.ready,server_key=self.d.public_key(),sender_key=self.s.public_key(),a=self.a,now=NOW,scope=self.scope)
 def test_exact_acceptance(self):
  c=self.claim()
  with tempfile.TemporaryDirectory() as t:
   p=m.claim_once(pathlib.Path(t),c,ready=self.ready,server_key=self.d.public_key(),sender_key=self.s.public_key(),a=self.a,now=NOW,scope=self.scope)
   e=m.signed_acceptance(p,c,self.ready,server_signer=self.d,sender_key=self.s.public_key(),a=self.a,now=NOW,scope=self.scope)
   self.assertEqual(m.verify_acceptance(e,c,self.ready,server_key=self.d.public_key(),sender_key=self.s.public_key(),a=self.a,now=NOW,scope=self.scope)['pair_bytes'],49)
   self.assertRaises(FileExistsError,m.claim_once,pathlib.Path(t),c,ready=self.ready,server_key=self.d.public_key(),sender_key=self.s.public_key(),a=self.a,now=NOW,scope=self.scope)
 def test_legacy_unbound_render_denied(self):
  self.r.pop('bounded_recovery');self.assertRaises(DriveHold,self.build)
 def test_wrong_render_plan_binding_denied(self):
  self.r['bounded_recovery']['number']=9902;self.assertRaises(DriveHold,self.build)
 def test_wrong_ready_key(self):
  self.ready=sign(self.s,self.rp);self.assertRaises(DriveHold,self.build)
 def test_wrong_candidate_legacy(self):
  self.r['candidate_id']=m.PREFIX+'01';self.assertRaises(DriveHold,self.build)
 def test_reserved_four_digit_namespace(self):
  self.assertEqual(m.candidate_id(m.PREFIX+'9999'),m.PREFIX+'9999')
  for bad in ('9900','9899','100101','10000','01'):
   self.assertRaises(DriveHold,m.candidate_id,m.PREFIX+bad)
 def test_wrong_signed_owner(self):
  self.ready=sign(self.d,{**self.rp,'owner':'other'});self.assertRaises(DriveHold,self.build)
 def test_wrong_authorization_digest(self):
  self.ready=sign(self.d,{**self.rp,'authorization_sha256':'3'*64});self.assertRaises(DriveHold,self.build)
 def test_wrong_nonce(self):
  self.ready=sign(self.d,{**self.rp,'nonce':'4'*64});self.assertRaises(DriveHold,self.build)
 def test_quota_reserve(self):
  self.ready=sign(self.d,{**self.rp,'quota_free':m.RESERVE+m.READY_BYTES-1});self.assertRaises(DriveHold,self.build)
 def test_required_readiness(self):
  self.ready=sign(self.d,{**self.rp,'required_readiness_bytes':m.PAIR});self.assertRaises(DriveHold,self.build)
 def test_wrong_vod(self):
  self.ready=sign(self.d,{**self.rp,'vod':'kick:other'});self.assertRaises(DriveHold,self.build)
 def test_no_new_audio_false(self):
  self.ready=sign(self.d,{**self.rp,'no_new_audio':False});self.assertRaises(DriveHold,self.build)
 def test_supplement_wrong(self):
  self.ready=sign(self.d,{**self.rp,'supplement_cap':m.EXTRA*2});self.assertRaises(DriveHold,self.build)
 def test_wrong_activation(self):
  self.ready=sign(self.d,{**self.rp,'activation':{**self.a,'runtime_seal_sha256':'0'*64}});self.assertRaises(DriveHold,self.build)
 def test_unresolved(self):
  self.ready=sign(self.d,{**self.rp,'unresolved':1});self.assertRaises(DriveHold,self.build)
 def test_clean_missing(self):
  self.variants.pop('clean');self.assertRaises(DriveHold,self.build)
 def test_variant_oversize(self):
  self.variants['clean']['size']=MAX_CHUNK+1;self.assertRaises(DriveHold,self.build)
 def test_final_changed(self):
  self.variants['final']['sha256']='9'*64;self.assertRaises(DriveHold,self.build)
 def test_existing_legacy_origin_alias(self):
  self.ledger[m.PREFIX+'01|klip|youtube|short']={'id':m.PREFIX+'01','durum':'tamam'};self.assertRaises(DriveHold,self.build)
 def test_ambiguous_origin_policy(self):self.assertRaises(DriveHold,self.build,False)
 def test_actual_old_quarantine_missing(self):
  # Without synthetic policy seam, real policy rejects absent exact legacy row.
  with self.assertRaises(DriveHold):m.make_payload(ready=self.ready,server_key=self.d.public_key(),scope=self.scope,render=self.r,selection=self.selection,variant_bytes=self.variants,ledger={},authority=self.auth,origin_revision='a'*40,release_revision='a'*40,a=self.a,now=NOW,lease=lambda:True)
 def test_claim_expiry(self):
  c=self.claim();self.assertRaises(DriveHold,m.validate_claim,c,ready=self.ready,server_key=self.d.public_key(),sender_key=self.s.public_key(),a=self.a,now=NOW+30,scope=self.scope)
 def test_wrong_sender_key(self):
  p=self.build();self.assertRaises(DriveHold,m.sign_claim,p,self.d)
 def test_concurrent_one_slot(self):
  c=self.claim();barrier=threading.Barrier(2)
  with tempfile.TemporaryDirectory() as t:
   def one(_):
    barrier.wait()
    try:m.claim_once(pathlib.Path(t),c,ready=self.ready,server_key=self.d.public_key(),sender_key=self.s.public_key(),a=self.a,now=NOW,scope=self.scope);return 'won'
    except FileExistsError:return 'held'
   with concurrent.futures.ThreadPoolExecutor(max_workers=2) as e:self.assertEqual(sorted(e.map(one,[1,2])),['held','won'])
 def test_wrong_acceptance_signature(self):
  c=self.claim()
  with tempfile.TemporaryDirectory() as t:
   p=m.claim_once(pathlib.Path(t),c,ready=self.ready,server_key=self.d.public_key(),sender_key=self.s.public_key(),a=self.a,now=NOW,scope=self.scope)
   e=m.signed_acceptance(p,c,self.ready,server_signer=self.d,sender_key=self.s.public_key(),a=self.a,now=NOW,scope=self.scope);e['signature']='invalid'
   self.assertRaises(DriveHold,m.verify_acceptance,e,c,self.ready,server_key=self.d.public_key(),sender_key=self.s.public_key(),a=self.a,now=NOW,scope=self.scope)
if __name__=='__main__':unittest.main(verbosity=2)


