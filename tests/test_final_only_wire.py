import unittest,types,json,copy
from unittest.mock import patch
from test_prepost_claim import Test as ContractFixture,NOW,sign
from drive_lease_store import DriveHold
import drive_runtime as rt,drive_direct as dd,komixi_local_origin as lo,komixi_final_only_route as route
class Wire(ContractFixture):
 def test_exact_wire(self):
  calls=[]
  def run(command,**kw):
   calls.append(json.loads(kw['input']))
   return types.SimpleNamespace(returncode=0,stdout=b'{}')
  direct=dd.DirectBroker(['fake'])
  with patch.object(dd.subprocess,'run',side_effect=run):
   direct.rpc('final_only_archive_upload',{'descriptor':{}},b'x',activation=self.a,extension_acceptance={'payload':{}})
   direct.rpc('identity',activation=self.a)
   with self.assertRaises(DriveHold):direct.rpc('archive_upload',{},b'x',activation=self.a,extension_acceptance={})
   with self.assertRaises(DriveHold):direct.rpc('final_only_archive_receipt',{},activation=self.a)
  self.assertEqual(set(calls[0]),{'mode','doc','data','synthetic','activation','extension_acceptance'})
  self.assertEqual(set(calls[1]),{'mode','doc','activation'})
 def test_signed_nested_temp(self):
  calls=[]
  class Fake:
   def rpc(_,mode,*arg,**kw):calls.append((mode,arg,kw));return self.ready
  b=rt.TemporaryBroker(Fake(),lambda:NOW,self.a,self.d.public_key())
  self.assertEqual(b.rpc('final_only_ready',{'kind':'komixi-final-only-ready-v1'}),self.ready)
  self.assertEqual(calls[0][2],{'activation':self.a})
  self.ready=sign(self.d,{**self.rp,'activation':{**self.a,'activation_id':'b'*32}})
  with self.assertRaises(DriveHold):b.rpc('final_only_ready',{})
 def test_exact_release_tree(self):
  o=object.__new__(lo.GhOrigin);o.pins={'tools/a.py':'b'*40};o.head=lambda:'d'*40
  def api(path,**kw):
   if path.startswith('compare/'):return {'status':'ahead','merge_base_commit':{'sha':'a'*40}}
   if path.startswith('git/commits/'):return {'sha':path.rsplit('/',1)[-1],'tree':{'sha':'c'*40}}
   return {'sha':'c'*40,'truncated':False,'tree':[{'path':'tools/a.py','sha':'b'*40,'type':'blob','mode':'100644'}]}
  o.api=api;self.assertEqual(o.release_head('a'*40,'d'*40),'d'*40)
  def truncated(path,**kw):
   x=api(path,**kw)
   if path.startswith('git/trees/'):x['truncated']=True
   return x
  o.api=truncated
  with self.assertRaises(lo.LocalHold):o.release_head('a'*40,'d'*40)
  def divergent(path,**kw):
   if path.startswith('compare/'):return {'status':'diverged','merge_base_commit':{'sha':'a'*40}}
   return api(path,**kw)
  o.api=divergent
  with self.assertRaises(lo.LocalHold):o.release_head('a'*40,'d'*40)
 def test_actual_critical_guard_closure_and_drift(self):
  import pathlib,hashlib
  need={'tools/komixi_audio_cache.py','tools/drive_decode_lifecycle.py','tools/drive_alignment.py','tools/drive_mailbox.py','tools/drive_mount_mapping.py','tools/drive_reserved_recovery.py'}
  self.assertTrue(need<=lo.GhOrigin.GUARDS)
  root=pathlib.Path(lo.__file__).resolve().parent.parent
  def blob(name):
   data=(root/name).read_bytes()
   return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
  pins={n:blob(n) for n in lo.GhOrigin.GUARDS}
  with patch.object(lo.shutil,'which',return_value='fixture-gh'):
   lo.GhOrigin(pins)
   for name in need:
    with self.assertRaises(lo.LocalHold):lo.GhOrigin({**pins,name:'0'*40})
  o=object.__new__(lo.GhOrigin);o.pins=pins
  tree=[{'path':n,'sha':v,'type':'blob','mode':'100644'} for n,v in pins.items()]
  def api(path,**kw):
   if path.startswith('git/commits/'):return {'sha':'d'*40,'tree':{'sha':'c'*40}}
   return {'sha':'c'*40,'truncated':False,'tree':tree}
  o.api=api;o.guard_tree('d'*40)
  for name in need:
   e=next(v for v in tree if v['path']==name);old=e['sha'];e['sha']='0'*40
   with self.assertRaises(lo.LocalHold):o.guard_tree('d'*40)
   e['sha']=old
 def test_reserved_cleanup_never_falls_back(self):
  import pathlib,tempfile
  d={'selection':{'candidate_id':self.cid}}
  with tempfile.TemporaryDirectory() as t:
   p=pathlib.Path(t)/'missing.dpapi'
   with patch.object(route,'_record_path',return_value=p):
    with self.assertRaises(RuntimeError):route.archive_for_cleanup(object(),d)
    p.write_bytes(b'synthetic')
    with patch.object(lo,'_selection_read',return_value=None):
     with self.assertRaises(DriveHold):route.archive_for_cleanup(object(),d)
  self.assertIs(route.archive_for_cleanup(self,{'selection':{'candidate_id':'ordinary-clip'}}),self)
 def test_scope_exact_only(self):
  with patch.object(route,'_scope',None):
   for bad in (None,{'vod':'wrong','analysis_sha256':route.ANALYSIS}):
    with self.assertRaises(DriveHold):route.set_scope('a'*64,bad)
   self.assertIsNone(route.active_scope())
   route.set_scope('a'*64,{'vod':route.VOD,'analysis_sha256':route.ANALYSIS})
   self.assertEqual(route.active_scope(),'a'*64)
   with self.assertRaises(DriveHold):route.set_scope('b'*64,{'vod':route.VOD,'analysis_sha256':route.ANALYSIS})
from test_youtube_private_receipt import PrivateReceipt,Ag
import sosyal_yayinla as sy
class Post(PrivateReceipt):
 def test_final_only_denial_before_actual_insert(self):
  ag=Ag();calls=[]
  with self.assertRaises(sy.PaylasimHatasi):self.publish(ag,final_only_post=lambda:calls.append('checked') or False)
  self.assertEqual(calls,['checked']);self.assertEqual(ag.calls,[])
 def test_final_only_actual_insert_once(self):
  ag=Ag();calls=[]
  self.publish(ag,final_only_post=lambda:calls.append('checked') or True)
  self.assertEqual(calls,['checked']);self.assertEqual([m for m,_,_ in ag.calls],['POST','PUT'])
