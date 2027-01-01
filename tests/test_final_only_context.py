import unittest,tempfile,pathlib,copy
from unittest.mock import patch
from test_prepost_claim import Test as ContractFixture,NOW,sign
import komixi_prepost_claim as m
import komixi_final_only_context as c
from drive_lease_store import DriveHold,digest,signature_only
class ContextTests(ContractFixture):
 def setUp(self):
  super().setUp();self.t=tempfile.TemporaryDirectory();self.calls=[];self.clock=[NOW];self.gate=True;self.lease=True;self.lost=False;self.status_drift=None;self.status_lost=False
  t=self;key=self.d
  class Broker:
   activation=t.a
   def rpc(self,mode,doc=None):
    t.calls.append(mode)
    if mode=='identity':
     return sign(key,{'kind':'direct_identity','owner':'owner','parent':'parent','mode':'temporary','grant_kind':'testing',**t.a,'issued':NOW-1,'expires':NOW+30})
    if mode=='final_only_ready':
     assert set(doc)=={'kind','nonce'} and doc['kind']=='komixi-final-only-ready-v1'
     t.scope={**t.scope,'nonce':doc['nonce']};t.ready=sign(key,{**t.rp,**t.scope});return t.ready
    if mode=='final_only_prepost':
     p=m.claim_once(pathlib.Path(t.t.name),doc['claim'],ready=doc['ready'],server_key=key.public_key(),sender_key=t.s.public_key(),a=t.a,now=t.clock[0],scope=t.scope)
     if t.lost:raise DriveHold('synthetic lost response')
     return m.signed_acceptance(p,doc['claim'],doc['ready'],server_signer=key,sender_key=t.s.public_key(),a=t.a,now=t.clock[0],scope=t.scope)
    if mode=='final_only_prepost_status':
     assert set(doc)=={'kind','nonce','extension_acceptance','current_proof'}
     p=signature_only(t.ctx.claim,t.s.public_key());a=signature_only(doc['extension_acceptance'],key.public_key());q=signature_only(doc['current_proof'],t.s.public_key())
     assert q['nonce']==doc['nonce'] and q['acceptance_sha256']==digest(doc['extension_acceptance'])
     if t.status_lost:raise DriveHold('synthetic status loss')
     out=dict(kind='komixi_final_only_prepost_status_v1',activation=t.a,owner='owner',parent='parent',authorization_sha256=t.scope['authorization_sha256'],claim_sha256=a['claim_sha256'],acceptance_sha256=digest(doc['extension_acceptance']),candidate_id=p['candidate_id'],generation=p['generation'],variants_sha256=digest(p['variants']),pair_bytes=sum(v['size'] for v in p['variants'].values()),release_revision=p['release_revision'],origin_revision=q['origin_revision'],origin_ledger_sha256=q['origin_ledger_sha256'],current_proof_sha256=digest(doc['current_proof']),aggregate_used=t.rp['aggregate_used'],quota_free=t.rp['quota_free'],reserve=m.RESERVE,nonce=doc['nonce'],issued=t.clock[0],expires=t.clock[0]+30)
     if t.status_drift:out.update(t.status_drift)
     return sign(key,out)
    raise AssertionError('unauthorized operation')
  self.b=Broker()
  self.ctx=c.FinalOnlyContext(broker=self.b,server_key=self.d.public_key(),sender_key=self.s.public_key(),activation=self.a,owner='owner',parent='parent',recovery_pin={'vod':m.VOD,'analysis_sha256':m.ANALYSIS},authorization_sha256=self.scope['authorization_sha256'],clock=lambda:self.clock[0])
 def tearDown(self):self.t.cleanup()
 def gates(self):return {'actual_origin_gate':lambda:self.gate,'lease':lambda:self.lease}
 def post_gates(self):
  return {'actual_origin_gate':lambda:{'origin_revision':'b'*40,'origin_ledger_sha256':'c'*64} if self.gate else False,'lease':lambda:self.lease,'sign_current':lambda doc:sign(self.s,doc)}
 def claim_ctx(self):
  with patch.object(c,'build_from_owner_state',side_effect=lambda **kw:self.claim()):
   return self.ctx.claim_exact_pair(social={},work='fixture',**self.gates())
 def test_ready_only_no_server_claim(self):
  self.assertTrue(self.ctx.ready_for_cache_only_render(**self.gates()));self.assertTrue(self.ctx.before_render_effect(**self.gates()))
  self.assertEqual(self.calls,['identity','final_only_ready']);self.assertIsNone(self.ctx.claim)
 def test_exact_prepost(self):
  self.ctx.ready_for_cache_only_render(**self.gates());self.assertEqual(self.claim_ctx(),self.cid)
  self.assertTrue(self.ctx.require_before_youtube_post(current_candidate=self.cid,actual_pair=lambda:self.variants,**self.post_gates()))
  self.assertEqual(self.calls,['identity','final_only_ready','identity','final_only_ready','final_only_prepost','final_only_prepost_status'])
 def test_no_lease_before_render(self):
  self.lease=False;self.assertRaises(DriveHold,self.ctx.ready_for_cache_only_render,**self.gates());self.assertEqual(self.calls,[])
 def test_lost_response_no_second_claim(self):
  self.lost=True;self.assertRaises(DriveHold,self.claim_ctx);self.assertIsNotNone(self.ctx.claim);self.assertIsNone(self.ctx.accepted)
  self.assertRaises(DriveHold,self.claim_ctx);self.assertEqual(self.calls.count('final_only_prepost'),1)
 def test_pair_drift_before_post(self):
  self.claim_ctx();p=copy.deepcopy(self.variants);p['clean']['sha256']='0'*64
  self.assertRaises(DriveHold,self.ctx.require_before_youtube_post,current_candidate=self.cid,actual_pair=lambda:p,**self.post_gates())
 def test_origin_drift_before_post(self):
  self.claim_ctx();self.gate=False
  self.assertRaises(DriveHold,self.ctx.require_before_youtube_post,current_candidate=self.cid,actual_pair=lambda:self.variants,**self.post_gates())
 def test_expired_acceptance_exact_fresh_status(self):
  self.claim_ctx();self.clock[0]=NOW+30
  self.assertTrue(self.ctx.require_before_youtube_post(current_candidate=self.cid,actual_pair=lambda:self.variants,**self.post_gates()))
  self.assertRaises(DriveHold,self.ctx.require_before_youtube_post,current_candidate=self.cid,actual_pair=lambda:self.variants,**self.post_gates())
  self.assertEqual(self.calls.count('final_only_prepost'),1);self.assertEqual(self.calls.count('final_only_prepost_status'),1)
 def test_status_requires_full_48mib_quota_headroom(self):
  self.claim_ctx();self.status_drift={'quota_free':m.RESERVE+m.READY_BYTES-1}
  self.assertRaises(DriveHold,self.ctx.require_before_youtube_post,current_candidate=self.cid,actual_pair=lambda:self.variants,**self.post_gates())
  self.assertEqual(self.calls.count('final_only_prepost_status'),1)
 def test_wrong_status_binding_no_second_check(self):
  self.claim_ctx();self.status_drift={'current_proof_sha256':'0'*64}
  self.assertRaises(DriveHold,self.ctx.require_before_youtube_post,current_candidate=self.cid,actual_pair=lambda:self.variants,**self.post_gates())
  self.assertRaises(DriveHold,self.ctx.require_before_youtube_post,current_candidate=self.cid,actual_pair=lambda:self.variants,**self.post_gates())
  self.assertEqual(self.calls.count('final_only_prepost_status'),1)
 def test_lost_status_no_second_check(self):
  self.claim_ctx();self.status_lost=True
  self.assertRaises(DriveHold,self.ctx.require_before_youtube_post,current_candidate=self.cid,actual_pair=lambda:self.variants,**self.post_gates())
  self.assertRaises(DriveHold,self.ctx.require_before_youtube_post,current_candidate=self.cid,actual_pair=lambda:self.variants,**self.post_gates())
  self.assertEqual(self.calls.count('final_only_prepost_status'),1)
 def test_current_origin_drift_after_status(self):
  self.claim_ctx();g=self.post_gates();values=iter(({'origin_revision':'b'*40,'origin_ledger_sha256':'c'*64},{'origin_revision':'d'*40,'origin_ledger_sha256':'c'*64}))
  g['actual_origin_gate']=lambda:next(values)
  self.assertRaises(DriveHold,self.ctx.require_before_youtube_post,current_candidate=self.cid,actual_pair=lambda:self.variants,**g)
 def test_status_expires_during_final_gate(self):
  self.claim_ctx();g=self.post_gates();c=[0]
  def gate():
   c[0]+=1
   if c[0]==2:self.clock[0]+=30
   return {'origin_revision':'b'*40,'origin_ledger_sha256':'c'*64}
  g['actual_origin_gate']=gate
  self.assertRaises(DriveHold,self.ctx.require_before_youtube_post,current_candidate=self.cid,actual_pair=lambda:self.variants,**g)

 def archive_broker(self):
  from drive_mp4_archive import descriptor
  self.claim_ctx();self.archive_calls=[]
  def transport(mode,doc,raw=None,*,extension_acceptance=None):
   self.archive_calls.append((mode,extension_acceptance));return {'synthetic':True}
  self.b.rpc=transport
  a=c.FinalOnlyArchiveBroker(broker=self.b,server_key=self.d.public_key(),sender_key=self.s.public_key(),activation=self.a,ready=self.ctx.ready,claim=self.ctx.claim,accepted=self.ctx.accepted,scope=self.ctx.scope,clock=lambda:self.clock[0])
  i={'id':self.cid,'video_id':'abc123def45','channel_id':'UCzVytZKWyxzVWQnNyyhHk1Q','generation':self.i['onay_nesil'],'media_sha256':self.variants['final']['sha256']}
  v=self.variants['clean'];req=descriptor(i,'clean',v['sha256'],v['size'],v['md5'],'owner','parent')
  return a,{'descriptor':req,'sender':{'synthetic':True}}
 def test_dedicated_archive_only_exact_pair(self):
  a,doc=self.archive_broker();self.clock[0]=NOW+35
  self.assertEqual(a.rpc('archive_verify',doc),{'synthetic':True})
  self.assertEqual(self.archive_calls,[('final_only_archive_verify',self.ctx.accepted)])
  self.assertRaises(DriveHold,a.rpc,'capacity',doc)
 def test_dedicated_archive_variant_drift(self):
  from drive_mp4_archive import descriptor
  a,doc=self.archive_broker();r=doc['descriptor'];doc['descriptor']=descriptor(r['clip'],'clean','0'*64,r['size'],r['md5'],'owner','parent')
  self.assertRaises(DriveHold,a.rpc,'archive_verify',doc);self.assertEqual(self.archive_calls,[])
 def test_dedicated_archive_raw_mismatch(self):
  a,doc=self.archive_broker();self.assertRaises(DriveHold,a.rpc,'archive_upload',doc,b'wrong');self.assertEqual(self.archive_calls,[])
 def test_dedicated_archive_expiry(self):
  a,doc=self.archive_broker();self.clock[0]=self.a['valid_until']-120
  self.assertRaises(DriveHold,a.rpc,'archive_verify',doc);self.assertEqual(self.archive_calls,[])
if __name__=='__main__':unittest.main(verbosity=2)

