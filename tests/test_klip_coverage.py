import importlib.util, json, pathlib, sys, tempfile, unittest, types
root=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tools'))
# Pure helper tests deliberately use no live repository, network, credentials or audio.
stub=types.ModuleType('komixi_audio_cache')
class CacheBlocked(RuntimeError):pass
stub.CacheBlocked=CacheBlocked
stub.production_policy=lambda *a: (_ for _ in ()).throw(AssertionError('no legacy policy'))
stub.require_managed=lambda *a: (_ for _ in ()).throw(AssertionError('no local audio fallback'))
sys.modules['komixi_audio_cache']=stub
import klip_coverage as c

def peak(t,score=10):
 return dict(zirve_sn=t,puan=score,klip_baslangic_sn=t-10,klip_bitis_sn=t+10)
def clip(a,b):
 return dict(klip_baslangic_sn=a,klip_bitis_sn=b,no=1)
def result(cores,duration=16800,clips=(),*,path):
 import hashlib
 folder=path.parent.parent/'dokum'/'kick-synthetic'/'signature-hls3';folder.mkdir(parents=True,exist_ok=True)
 intervals=c.spans([(i*300,min((i+1)*300,duration)) for i in cores],duration)
 rows=[]
 for i in cores:
  a,b=i*300,min((i+1)*300,duration);start=max(0,a-15);end=min(duration,b+15)
  ref={'kind':'drive-audio-v1','chunk':{'key':hashlib.sha256(str(i).encode()).hexdigest(),'start':start,'end':end}}
  checkpoint=folder/f'{i:05d}.json';checkpoint.write_text(json.dumps({'aralik':[a,b],'ses_drive_ref':ref,'ses_bas_sn':start}),encoding='utf8')
  rows.append({'core':i,'path':str(checkpoint),'sha256':hashlib.sha256(checkpoint.read_bytes()).hexdigest(),'reference':ref})
 for item in clips:
  for name,target,field in (('konusma_ses_referansi',item['klip_baslangic_sn'],'hedef_bas_sn'),('konusma_son_ses_referansi',item['klip_bitis_sn'],'hedef_bitis_sn')):
   match=next((r['reference'] for r in rows if r['reference']['chunk']['start']<=target<=r['reference']['chunk']['end']),None)
   if match:item[name]={'drive_audio':match,'bas_sn':match['chunk']['start'],field:target}
 return {'konusma':{'tam_tarama':False,'bounded_coverage':{'cores':cores,'intervals':intervals,'effective_end':duration,'visual_proxy_intervals':[],'gaps':[],'cached_only':False,'receipts':rows,'valid_scout':True,'scout_invocations':1}},'klipler':list(clips)}

class Tests(unittest.TestCase):
 def test_long_fair(self):
  peaks=[peak(299),peak(309,9),peak(4200,8),peak(9000,7)]
  sel=c.plan(16800,peaks)
  self.assertEqual(len(sel),6);self.assertTrue({0,1}.issubset(sel))
  done=set(sel)
  while len(done)<56:
   chunk=c.plan(16800,peaks,done)
   self.assertTrue(chunk);self.assertLessEqual(len(chunk),6);self.assertFalse(done&set(chunk));done.update(chunk)
  self.assertEqual(done,set(range(56)))
 def test_no_chat(self):
  self.assertEqual(len(c.plan(16800,[])),6)
  self.assertEqual(c.plan(120,[]),[0])
 def test_bad_metadata(self):
  self.assertEqual(c.plan(600,[peak(float('nan')),peak(-10)]),[0,1])
  with self.assertRaises(ValueError):c.plan(float('inf'),[])
  with self.assertRaises(ValueError):c.plan(600,[],[2])
 def test_gaps(self):
  out=c.spans([(0,300),(300,600),(900,1000.3)],1000.3,[(299.5,300.5),(950,950)])
  self.assertEqual(out,[[0,299.5],[300.5,600],[900,950],[950,1000.3]])
  self.assertFalse(c.contains(out,290,310));self.assertFalse(c.contains(out,590,910))
  self.assertTrue(c.contains(out,301,350));self.assertFalse(c.contains(out,940,960))
 def test_word_groups(self):
  words=[{'bas':1,'bit':2},{'bas':299,'bit':301},{'bas':901,'bit':902}]
  self.assertEqual(c.safe_words(words,[(0,300),(900,1200)]),[[words[0]],[words[2]]])
 def test_receipts(self):
  rows={'x':{'aralik':[0,300],'ses_drive_ref':{'id':'x'}},'y':{'aralik':[300,420.3],'ses_drive_ref':{'id':'y'}}}
  ms=[{'parca_yolu':x} for x in rows]
  self.assertEqual(c.covered_cores(ms,[0,1],420.3,rows.__getitem__),[(0,300),(300,420.3)])
  for bad in [ms[:1],ms+[ms[0]]]:
   with self.assertRaises(ValueError):c.covered_cores(bad,[0,1],420.3,rows.__getitem__)
  rows['y']['delikler']=[[400,410]]
  with self.assertRaises(ValueError):c.covered_cores(ms,[0,1],420.3,rows.__getitem__)
 def test_clip_strict(self):
  with tempfile.TemporaryDirectory() as td:
   path=pathlib.Path(td)/'analiz'/'state.json'
   x=clip(20,45);r=result([0,3],clips=[x],path=path);scope=r['konusma']['bounded_coverage']
   self.assertTrue(c.approved_clip(x,scope))
   x['konusma_ses_referansi']['drive_audio']=scope['receipts'][1]['reference']
   self.assertFalse(c.approved_clip(x,scope))
   self.assertFalse(c.approved_clip(clip(290,310),scope))
   x.pop('konusma_son_ses_referansi');self.assertFalse(c.approved_clip(x,scope))
 def test_state_restart(self):
  vod={'anahtar':'kick:synthetic','t0_epoch':123,'sure_sn':16800}
  cfg={'a':True}
  with tempfile.TemporaryDirectory() as td:
   path=c.state_path(pathlib.Path(td)/'analiz'/'kick-synthetic.json')
   s=c.load_state(path,vod,cfg)
   c.reserve_model(path,s,vod,cfg)
   r=result([0,1],16800,[clip(20,45)],path=path)
   c.stage_result(path,s,r)
   self.assertEqual(r['klipler'][0]['no'],100101)
   loaded=c.load_state(path,vod,cfg);self.assertEqual(loaded['examined'],[]);self.assertIsNotNone(loaded['pending'])
   with self.assertRaises(CacheBlocked):c.stage_result(path,loaded,r)
   c.finish_result(path,loaded,r,produced=True)
   s=c.load_state(path,vod,cfg);self.assertEqual(s['examined'],[0,1]);self.assertEqual(s['sequence'],1)
   c.reserve_model(path,s,vod,cfg)
   r2=result([3],clips=[clip(920,945)],path=path)
   c.stage_result(path,s,r2);self.assertEqual(r2['klipler'][0]['no'],100201)
   self.assertNotEqual(r2['klipler'][0]['no'],r['klipler'][0]['no'])
   with self.assertRaises(CacheBlocked):c.load_state(path,vod,{'a':False})
 def test_nonproof(self):
  vod={'anahtar':'kick:synthetic','t0_epoch':123,'sure_sn':16800}
  with tempfile.TemporaryDirectory() as td:
   path=pathlib.Path(td)/'analiz'/'state.json';s=c.load_state(path,vod,{})
   r=result([0],path=path);r['konusma']['bounded_coverage']['valid_scout']=False
   with self.assertRaises(CacheBlocked):c.stage_result(path,s,r)
   self.assertFalse(path.exists())
   r=result([0],clips=[clip(290,310)],path=path)
   with self.assertRaises(CacheBlocked):c.stage_result(path,s,r)
   self.assertFalse(path.exists())
 def test_endlist_and_cumulative(self):
  vod={'anahtar':'kick:synthetic','t0_epoch':123,'sure_sn':601}
  with tempfile.TemporaryDirectory() as td:
   path=pathlib.Path(td)/'analiz'/'state.json';s=c.load_state(path,vod,{})
   c.reserve_model(path,s,vod,{})
   r=result([0],duration=599.7,path=path);c.stage_result(path,s,r);c.finish_result(path,c.load_state(path,vod,{}),r,produced=False)
   self.assertFalse(c.exhausted([0],599.7))
   self.assertEqual(c.plan(599.7,[],[0]),[1])
   s=c.load_state(path,vod,{})
   duplicate=result([0],duration=599.7,path=path)
   with self.assertRaises(CacheBlocked):c.stage_result(path,s,duplicate)
   c.reserve_model(path,s,vod,{})
   r2=result([1],duration=599.7,path=path);c.stage_result(path,s,r2);c.finish_result(path,c.load_state(path,vod,{}),r2,produced=False)
   s=c.load_state(path,vod,{});self.assertTrue(c.exhausted(s['examined'],599.7))
   self.assertFalse(c.exhausted(s['examined'],601))
   corrupted=json.loads(path.read_text());corrupted['history'][1]['effective_end']=600
   path.write_text(json.dumps(corrupted))
   with self.assertRaises(CacheBlocked):c.load_state(path,vod,{})

 def test_model_budget_no_refund(self):
  vod={'anahtar':'kick:synthetic','t0_epoch':123,'sure_sn':16800}
  cfg={'konusma_cagri_butcesi':2,'konusma_zirve_proxy_adet':2}
  with tempfile.TemporaryDirectory() as td:
   p=pathlib.Path(td)/'analiz'/'state.json';s=c.load_state(p,vod,cfg)
   self.assertEqual(c.reserve_model(p,s,vod,cfg),(6,3))
   s=c.load_state(p,vod,cfg)
   self.assertEqual(c.reserve_model(p,s,vod,cfg),(6,3))
   s=c.load_state(p,vod,cfg)
   with self.assertRaises(CacheBlocked):c.reserve_model(p,s,vod,cfg)
   self.assertEqual(s['model_reservations'],[3,3])
 def test_strict_malformed_history_pending(self):
  vod={'anahtar':'kick:synthetic','t0_epoch':123,'sure_sn':16800}
  cfg={}
  with tempfile.TemporaryDirectory() as td:
   path=pathlib.Path(td)/'analiz'/'state.json';s=c.load_state(path,vod,cfg);c.reserve_model(path,s,vod,cfg)
   r=result([0],clips=[clip(20,45)],path=path)
   c.stage_result(path,s,r)
   original=path.read_bytes()
   for corruption in ("outside","too-many","wrong-receipt","wrong-visual","wrong-cached-only"):
    x=json.loads(original);q=x['pending']['konusma']['bounded_coverage']
    if corruption=="outside":q['intervals']=[[0,301]]
    if corruption=="too-many":q['cores']=[0,1,2,3,4,5,6]
    if corruption=="wrong-receipt":q['receipts'][0]['reference']['chunk']['key']='f'*64
    if corruption=="wrong-visual":q['visual_proxy_intervals']=[[299,301]]
    if corruption=="wrong-cached-only":q['cached_only']=1
    path.write_text(json.dumps(x))
    with self.assertRaises(CacheBlocked):c.load_state(path,vod,cfg)
   path.write_bytes(original);loaded=c.load_state(path,vod,cfg);c.finish_result(path,loaded,r,produced=False)
   x=json.loads(path.read_text());x['history'][0]['intervals']=[[0,301]]
   path.write_text(json.dumps(x))
   with self.assertRaises(CacheBlocked):c.load_state(path,vod,cfg)
 def test_exact_resume_reconcile(self):
  with tempfile.TemporaryDirectory() as td:
   path=pathlib.Path(td)/'analiz'/'state.json'
   r=result([0],clips=[clip(20,45)],path=path)
   scope=r['konusma']['bounded_coverage'];folder=path.parent.parent/'dokum'/'kick-synthetic'
   key=scope['receipts'][0]['reference']['chunk']['key']
   class Lifecycle:
    def __init__(self):self.calls=[];self.correct=True
    def plan(self,*a):return {'key':key if self.correct else 'f'*64}
    def reconcile_cached(self,ref,broker,now):self.calls.append(ref)
   life=Lifecycle()
   c.reconcile_pending(r,folder,life,object(),lambda x:'fixture',2,123)
   self.assertEqual(life.calls,[scope['receipts'][0]['reference']])
   life.correct=False
   with self.assertRaises(CacheBlocked):c.reconcile_pending(r,folder,life,object(),lambda x:'fixture',2,123)
   life.correct=True
   checkpoint=pathlib.Path(scope['receipts'][0]['path']);checkpoint.write_text('{}')
   with self.assertRaises(CacheBlocked):c.reconcile_pending(r,folder,life,object(),lambda x:'fixture',2,123)
 def test_reserved_output_protection(self):
  with tempfile.TemporaryDirectory() as td:
   path=pathlib.Path(td)/'coverage.json'
   self.assertFalse(c.preserve_family(path,100101))
   path.write_text('invalid; fail closed')
   self.assertTrue(c.preserve_family(path,100101))
   self.assertFalse(c.preserve_family(path,99))
 def test_source_ast(self):
  import ast
  for n in ('klip_konusma.py','klip_ses_olay.py','yayin_klip.py'):
   ast.parse((root/'tools'/n).read_text(encoding='utf8'))
class Integration(unittest.TestCase):
 def test_real_scout_boundaries(self):
  import klip_konusma as k
  bm=types.ModuleType('buyuk_model');bm.NEON_MODEL='synthetic-no-network';sys.modules['buyuk_model']=bm
  original=k.analiz_noktasi;k.analiz_noktasi=lambda *a,**kw:None
  vod={'anahtar':'kick:fixture','sure_sn':1200,'yayinci':'Synthetic'}
  cfg={**k.AYAR,'konusma_zirve_proxy':False}
  sentences=[{'bas':20,'bit':45,'metin':'Test.'},{'bas':910,'bit':935,'metin':'Other.'}]
  row={'bas_sn':20,'bit_sn':45,'puan':8,'anlasilir':True,'gerekce':'Test','baslik':'Test'}
  calls=[]
  def call(prompt,schema):
   calls.append(prompt);return {'veri':{'anlar':[row]},'model':'fixture'}
  try:
   judged,report=k.neon_vod_tara(vod,sentences,[],pathlib.Path('.'),cfg,None,cagir_metin=call,bounded_intervals=[(0,300),(900,1200)])
   self.assertEqual(len(calls),1);self.assertIn('<observed_interval start="900" end="1200">',calls[0]);self.assertEqual(len(judged),1)
   row['bit_sn']=910
   with self.assertRaises(ValueError):k.neon_vod_tara(vod,sentences,[],pathlib.Path('.'),cfg,None,cagir_metin=call,bounded_intervals=[(0,300),(900,1200)])
   row.update(bit_sn=45,gorsel_komedi=True)
   with self.assertRaises(ValueError):k.neon_vod_tara(vod,sentences,[],pathlib.Path('.'),cfg,None,cagir_metin=call,bounded_intervals=[(0,300),(900,1200)])
   row.pop('gorsel_komedi')
   judged,_=k.neon_vod_tara(vod,sentences,[],pathlib.Path('.'),cfg,None,cagir_metin=lambda *a:{'veri':{'anlar':[]}},bounded_intervals=[(0,300),(900,1200)])
   self.assertEqual(judged,[])
  finally:k.analiz_noktasi=original
 def test_selected_audio_reads_no_unrelated_checkpoint(self):
  import klip_ses_olay as so
  with tempfile.TemporaryDirectory() as td:
   folder=pathlib.Path(td);path=folder/'signature'/'00000.json';path.parent.mkdir()
   path.write_text(json.dumps({'aralik':[0,300],'ses_drive_ref':{'kind':'drive-audio-v1'},'ses_bas_sn':0,'ses_surum':2}),encoding='utf8')
   # An unrelated invalid reference would fail ordinary enumeration, not selected mode.
   other=path.parent/'00001.json';other.write_text(json.dumps({'aralik':[300,600],'ses_drive_ref':{'bad':True},'ses_bas_sn':285}),encoding='utf8')
   vod={'sure_sn':600,'t0_epoch':123}
   parts=so.wav_parcalari(folder,vod,lambda x:'fixture',selected_paths=[str(path)])
   self.assertEqual(len(parts),1);self.assertEqual(parts[0]['cekirdek'],(0,300))
   with self.assertRaises(CacheBlocked):so.wav_parcalari(folder,vod,lambda x:'fixture')
   with self.assertRaises(CacheBlocked):so.wav_parcalari(folder,vod,lambda x:'fixture',selected_paths=[str(path),str(path)])

class CacheFirst(unittest.TestCase):
 def fixture(self,root_path,indices):
  import klip_konusma as k,hashlib
  vod={'platform':'kick','anahtar':'kick:synthetic','t0_epoch':123,'sure_sn':1800,'kaynak':'https://invalid.example/fixture'}
  cfg={**k.AYAR,'konusma_cihaz':'cpu','konusma_parca_sn':300}
  folder=root_path/'dokum'/'kick-synthetic'
  signature=k.imza({'surum':k.SURUM,'model':cfg['konusma_kucuk_model'],'cihaz':'cpu','yedek':cfg['konusma_kucuk_model'],'parca':300,'t0':123})
  path=folder/signature;path.mkdir(parents=True,exist_ok=True)
  class Lifecycle:
   def __init__(self):self.reconciled=[];self.acquired=[]
   def plan(self,folder,name,seconds,start,end):
    return {'key':hashlib.sha256(json.dumps([str(folder),name,start,end]).encode()).hexdigest()}
   def reconcile_cached(self,ref,broker,now):self.reconciled.append(ref)
   def acquire(self,plan,broker,decoder,now):
    self.acquired.append(plan);raise CacheBlocked('authoritative new admission held')
  life=Lifecycle()
  for i in indices:
   a,b=i*300,(i+1)*300;start=max(0,a-15);stop=min(1800,b+15)
   name=k.imza([k.SURUM,123,start,stop])+'.wav'
   key=life.plan(folder,name,stop-start,start,stop)['key']
   r={'kind':'drive-audio-v1','chunk':{'key':key,'start':start,'end':stop}}
   value={'aralik':[a,b],'ses_drive_ref':r,'ses_bas_sn':start,'kelimeler':[{'bas':a+20,'bit':a+21,'metin':'Test.'}],'olcum':{}}
   (path/f'{i:05d}.json').write_text(json.dumps(value),encoding='utf8')
  return k,vod,cfg,life,path
 def call(self,k,vod,cfg,life,root_path):
  from unittest.mock import patch
  with patch.object(k,'ucuz_hls',return_value=('fixture',100)),patch.object(k,'hls_bolumleri',return_value=[]),patch.object(k,'confirmed_hls_end',return_value=1800):
   return k.dokum_al(vod,[(0,1800)],root_path,cfg,None,lambda *a:'fixture',nokta=lambda **kw:None,
     drive_lifecycle=life,drive_broker=object(),bounded_plan={'candidates':[peak(1000)],'examined':[],'expected_end':None})
 def test_cached_only_three_existing_actual_dokum(self):
  with tempfile.TemporaryDirectory() as td:
   root_path=pathlib.Path(td);k,vod,cfg,life,_=self.fixture(root_path,[0,2,4])
   sentences,measurements=self.call(k,vod,cfg,life,root_path)
   scope=measurements[0]['bounded_coverage']
   self.assertEqual(scope['cores'],[0,2,4]);self.assertIs(scope['cached_only'],True)
   self.assertEqual(len(life.reconciled),3);self.assertEqual(life.acquired,[])
   self.assertEqual([s['bas'] for s in sentences],[20,620,1220])
 def test_cached_disappears_no_new_decode(self):
  from unittest.mock import patch
  with tempfile.TemporaryDirectory() as td:
   root_path=pathlib.Path(td);k,vod,cfg,life,path=self.fixture(root_path,[0])
   original=c.plan
   def after_probe(*a,**kw):
    selected=original(*a,**kw);(path/'00000.json').unlink();return selected
   with patch.object(c,'plan',side_effect=after_probe):
    with self.assertRaises(CacheBlocked):self.call(k,vod,cfg,life,root_path)
   self.assertEqual(life.acquired,[])
 def test_invalid_existing_cache_never_falls_back(self):
  with tempfile.TemporaryDirectory() as td:
   root_path=pathlib.Path(td);k,vod,cfg,life,path=self.fixture(root_path,[0]);(path/'00000.json').write_text('{}')
   with self.assertRaises(CacheBlocked):self.call(k,vod,cfg,life,root_path)
   self.assertEqual(life.acquired,[])
 def test_no_cache_calls_existing_admission_not_decoder(self):
  with tempfile.TemporaryDirectory() as td:
   root_path=pathlib.Path(td);k,vod,cfg,life,_=self.fixture(root_path,[])
   with self.assertRaises(CacheBlocked):self.call(k,vod,cfg,life,root_path)
   self.assertEqual(len(life.acquired),1);self.assertEqual(life.reconciled,[])
 def test_trusted_optin_authority_and_guard_closure(self):
  import ast
  base=root/'tools';tree=ast.parse((base/'yayin_klip.py').read_text(encoding='utf8'))
  funcs=[x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name in ('_protected_producer_settings','_protected_scan','_effective_producer_settings')]
  authority=object();ns={'_KOMIXI_SCAN_AUTHORITY':authority}
  exec(compile(ast.Module(body=funcs,type_ignores=[]),'fixture','exec'),ns)
  raw={'ayar':{'komixi_bounded_coverage':True},'yayincilar':[{'ayar':{}}]}
  scan=ns['_protected_producer_settings'](raw,'scan');effective=ns['_effective_producer_settings']
  self.assertNotIn('_komixi_bounded_coverage',effective(scan,{'_komixi_bounded_coverage':True},'kick'))
  scan['_komixi_bounded_coverage_authority']=authority
  self.assertIs(effective(scan,{'_komixi_bounded_coverage':False},'kick')['_komixi_bounded_coverage'],True)
  with self.assertRaises(CacheBlocked):effective(raw,{'_komixi_bounded_coverage':True},'kick')
  main=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='main')
  self.assertIn("route == 'scan' and a.komut == 'otomatik' and ((ayar.get('ayar') or {}).get('komixi_bounded_coverage') is True)",ast.unparse(main))
  text=ast.unparse(main);self.assertIn("if a.komut == 'tara' and getattr(a, 'bounded_scheduler', False):",text)
  self.assertLess(text.index('probe_route = _lo.automatic_route'),text.index("if probe_route != 'scan':"))
  self.assertLess(text.index("if probe_route != 'scan':"),text.index('probe_ayar = _protected_producer_settings'))
  self.assertLess(text.index('probe_ayar = _protected_producer_settings'),text.index('report = tara(probe_ayar'))
  self.assertLess(text.index('report = tara(probe_ayar'),text.index('genel = None'))
  origin=ast.parse((base/'komixi_local_origin.py').read_text(encoding='utf8'))
  guards=next(ast.literal_eval(x.value) for cls in origin.body if isinstance(cls,ast.ClassDef) and cls.name=='GhOrigin' for x in cls.body if isinstance(x,ast.Assign) and any(isinstance(q,ast.Name) and q.id=='GUARDS' for q in x.targets))
  self.assertEqual(len(guards),24);self.assertTrue({'tools/klip_coverage.py','tools/klip_ses_olay.py'}<=guards)
  release=ast.parse((root/'panel'/'sunucu'/'release_kontrol.py').read_text(encoding='utf8'))
  names=next(ast.literal_eval(x.value.args[0]) for x in release.body if isinstance(x,ast.Assign) and any(isinstance(q,ast.Name) and q.id=='WORKFLOW_ONLY' for q in x.targets))
  self.assertTrue({'tools/klip_coverage.py','tools/klip_ses_olay.py'}<=set(names))



class Scheduler(unittest.TestCase):
 def prepared(self,base,key,kind,*,duration=16800):
  vod={'anahtar':'kick:'+key,'t0_epoch':123,'sure_sn':duration,'vod_id':key}
  path=c.state_path(base/'analiz'/('kick-'+key+'.json'));cfg={'konusma':True,'_komixi_local_temp':True,'_komixi_bounded_coverage':True,'son_gun':20}
  state=c.load_state(path,vod,cfg)
  if kind=='first':return vod,cfg,path
  if kind=='budget':
   cap,cost=c.model_budget(duration,cfg)
   for _ in range(cap//cost):c.reserve_model(path,state,vod,cfg)
   return vod,cfg,path
  c.reserve_model(path,state,vod,cfg)
  cores=list(range(min(6,(__import__('math').ceil(duration/300))))) if kind=='exhausted' else [0]
  # Reuse actual strict receipt fixture but rename its synthetic VOD folder
  # and re-pin paths before the real checkpoint state writer.
  rr=result(cores,duration=duration,clips=[clip(20,45)] if kind in ('pending','rendered') else [],path=path)
  folder=base/'dokum'/('kick-'+key)
  old=base/'dokum'/'kick-synthetic';assert not folder.exists();old.rename(folder)
  for row in rr['konusma']['bounded_coverage']['receipts']:
   row['path']=str(folder/pathlib.Path(row['path']).parent.name/pathlib.Path(row['path']).name)
  c.stage_result(path,state,rr)
  if kind!='pending':c.finish_result(path,state,rr,produced=kind=='rendered')
  return vod,cfg,path
 def test_first_partial_exhausted_pending_rendered_budget(self):
  with tempfile.TemporaryDirectory() as td:
   b=pathlib.Path(td)
   for key,kind,want,duration in [('a','first','first',16800),('b','continuation','continuation',16800),('c','exhausted','partial_coverage_exhausted',900),('d','pending','bounded_pending_hold',16800),('e','rendered','bounded_terminal_hold',16800),('f','budget','bounded_model_budget_exhausted',16800)]:
    v,cfg,p=self.prepared(b,key,kind,duration=duration)
    self.assertEqual(c.inspect_election(p,v,cfg),want)
    if p.exists():
     before=p.read_bytes();self.assertEqual(c.inspect_election(p,v,cfg),want);self.assertEqual(p.read_bytes(),before)
     self.assertEqual(c.inspect_election(p,{**v,'sure_sn':duration+1},cfg),'bounded_state_hold')
 def test_exhausted_with_real_gap_is_not_full(self):
  with tempfile.TemporaryDirectory() as td:
   b=pathlib.Path(td);key='synthetic';v={'anahtar':'kick:'+key,'t0_epoch':123,'sure_sn':300};p=c.state_path(b/'analiz'/'kick-synthetic.json');cfg={}
   st=c.load_state(p,v,cfg);c.reserve_model(p,st,v,cfg);rr=result([0],duration=300,path=p)
   sc=rr['konusma']['bounded_coverage'];sc['gaps']=[[100,110]];sc['intervals']=[[0,100],[110,300]]
   c.stage_result(p,st,rr);c.finish_result(p,st,rr,produced=False)
   self.assertEqual(c.inspect_election(p,v,cfg),'partial_coverage_exhausted');self.assertIs(rr['konusma']['tam_tarama'],False)
   self.assertNotEqual(sc['intervals'],[[0,300]])
 def test_high_id_history_or_post_render_pending_fails_closed(self):
  with tempfile.TemporaryDirectory() as td:
   v,cfg,p=self.prepared(pathlib.Path(td),'rendered','rendered');raw=p.read_bytes()
   x=json.loads(raw);x['history'][0]['candidate_ids']=[100101.0];p.write_text(json.dumps(x))
   self.assertEqual(c.inspect_election(p,v,cfg),'bounded_state_hold')
   p.write_bytes(raw);self.assertEqual(c.inspect_election(p,v,cfg),'bounded_terminal_hold')
 def test_actual_tara_skips_partial_without_ordinary_regression(self):
  import ast,time
  base=root/'tools';tree=ast.parse((base/'yayin_klip.py').read_text(encoding='utf8'))
  names=('tara','islendi_mi','_protected_scan','_protected_producer_settings','_effective_producer_settings')
  funcs=[x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name in names]
  authority=object();ns={'_KOMIXI_SCAN_AUTHORITY':authority,'http_json':lambda *a:None,'pathlib':pathlib,'time':time,'gorselsiz':lambda x:x,'HATA_ARASI_SN':43200,'DESTEK_YOK':{},'KlipHatasi':RuntimeError,'engelli_bekliyor_mu':lambda *a:False,'durum_oku':lambda p:{'vod':{}},'oyun_suzgeci':lambda *a:(True,None)}
  ordinary_calls=[];empty={'yeni':[],'atlanan_islenmis':[],'hata':[],'youtube_atlanan':[],'youtube_kanallar':[]}
  ns['klip_youtube']=types.SimpleNamespace(tara=lambda *a:(ordinary_calls.append(1) or empty),buyuk_model_vod_kapali_mi=lambda *a:False)
  ns['klip_konusma']=types.SimpleNamespace(biten_yayin_kapali=lambda *a:False)
  exec(compile(ast.Module(body=funcs,type_ignores=[]),'fixture','exec'),ns)
  with tempfile.TemporaryDirectory() as td:
   b=pathlib.Path(td);rows=[]
   for i,(key,kind) in enumerate((('done','exhausted'),('pending','pending'),('rendered','rendered'),('partial','continuation'),('first','first'))):
    v,cfg,p=self.prepared(b,key,kind,duration=900 if kind=='exhausted' else 16800)
    rows.append({**v,'canli':False,'baslangic_epoch':1000000-i*60,'tarih':'fixture','oyun':'fixture','baslik':key,'vod_url':'fixture'})
   ns['kick_vodlar']=lambda *a:rows
   raw={'ayar':{'komixi_bounded_coverage':True},'yayincilar':[{'ad':'Owner','kanal':'owner','platform':'kick','etkin':True,'ayar':{'son_gun':20}}]}
   normal=ns['tara'](raw,b,simdi=1000001);self.assertEqual([x['anahtar'] for x in normal['yeni']],[v['anahtar'] for v in rows]);self.assertNotIn('atlanan_kismi',normal)
   scan=ns['_protected_producer_settings'](raw,'scan');scan['_komixi_bounded_coverage_authority']=authority
   actual=ns['tara'](scan,b,simdi=1000001,bounded_overrides={'konusma':True})
   self.assertEqual([x['anahtar'] for x in actual['yeni']],['kick:first','kick:partial'])
   self.assertEqual([x['durum'] for x in actual['atlanan_kismi']],['partial_coverage_exhausted','bounded_pending_hold','bounded_terminal_hold'])
   self.assertTrue(all(x['tam_tarama'] is False for x in actual['atlanan_kismi']));self.assertEqual(actual['atlanan_islenmis'],[]);self.assertEqual(ordinary_calls,[1])
 def test_actual_outer_probe_failure_and_no_eligible_fallback(self):
  import ast
  tree=ast.parse((root/'tools/klip_otomatik.py').read_text(encoding='utf8'));f=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='en_yeni_once')
  captured=[];response=types.SimpleNamespace(returncode=0,stdout='{"yeni": []}')
  proc=types.SimpleNamespace(run=lambda args,**kw:(captured.append(args) or response),DEVNULL=None,SubprocessError=RuntimeError)
  ns={'Gunluk':object,'sys':sys,'KOK':root,'AYAR':root/'cfg','CALISMA':root/'scratch','subprocess':proc,'json':json,'os':__import__('os'),'TARAMA_ZAMAN_ASIMI':1,'cesitli_sec':lambda *a,**kw:[]}
  exec(compile(ast.Module(body=[f],type_ignores=[]),'fixture','exec'),ns);log=types.SimpleNamespace(yaz=lambda x:None);plan=ns['en_yeni_once']
  self.assertEqual(plan(['A','B'],log,bounded_probe=True),[]);self.assertEqual(captured[-1][-1],'--bounded-scheduler')
  self.assertEqual(plan(['A','B'],log),['A','B']);self.assertEqual(captured[-1][-1],'tara')
  response.returncode=1;self.assertEqual(plan(['A','B'],log,bounded_probe=True),[]);self.assertEqual(plan(['A','B'],log),['A','B'])



class StrictRecovery(unittest.TestCase):
 def historical(self,td):
  import hashlib
  b=pathlib.Path(td);uid='01a2c840-39b0-7a7e-9b54-6dcab246a129';key='kick:'+uid
  vod={'anahtar':key,'vod_id':uid,'platform':'kick','yayinci':'Hype','t0_epoch':123,'sure_sn':1801}
  p=b/'analiz'/('kick-'+uid+'.json');p.parent.mkdir()
  folder=b/'dokum'/('kick-'+uid)/'sig';folder.mkdir(parents=True)
  doc={'vod':vod.copy(),'konusma_surumu':2,'konusma':{'tam_tarama':True,'durum':'a\u00e7\u0131k','dokum_olcumleri':[{'parca_yolu':str(folder/f'{i:05d}.json')} for i in range(5)]+[{'parca_yolu':str(folder/'00005-end-ab.json'),'endlist_window':[1485,1800]}]},'klipler':[{'no':1,'klip_baslangic_sn':321,'klip_bitis_sn':345,'zirve_sn':330,'konusma_puani':999,'dokum_metni':'never authority'}]}
  def save(v):
   p.write_text(json.dumps(v),encoding='utf8');return c.recovery_pin(uid,hashlib.sha256(p.read_bytes()).hexdigest())
  pin=save(doc)
  return p,doc,vod,pin,save
 def test_pinned_historical_ranges_only_and_wrong_source_hash(self):
  with tempfile.TemporaryDirectory() as td:
   p,doc,vod,pin,save=self.historical(td)
   actual=c.recovery_hints(p,pin,vod,2);self.assertEqual(actual,{'analysis_sha256':pin['analysis_sha256'],'required':[0,1],'effective_end':1800})
   self.assertEqual(set(actual),{'analysis_sha256','required','effective_end'})
   for changed in ({**vod,'t0_epoch':124},{**vod,'sure_sn':1802},{**vod,'yayinci':'Other'},{**vod,'anahtar':'kick:wrong'}):
    with self.assertRaises(CacheBlocked):c.recovery_hints(p,pin,changed,2)
   p.write_text('{}');self.assertRaises(CacheBlocked,c.recovery_hints,p,pin,vod,2)
   for key in ('tam_tarama','durum'):
    bad=json.loads(json.dumps(doc));bad['konusma'][key]=False;badpin=save(bad);self.assertRaises(CacheBlocked,c.recovery_hints,p,badpin,vod,2)
   bad=json.loads(json.dumps(doc));bad['konusma']['dokum_olcumleri'].pop(0);badpin=save(bad);self.assertRaises(CacheBlocked,c.recovery_hints,p,badpin,vod,2)
 def test_required_cached_no_fallback_even_no_cache_or_missing_core(self):
  from unittest.mock import patch
  t=CacheFirst()
  for existing,required in (([],[0]),([2],[0]),([0,2],[0,2])):
   with tempfile.TemporaryDirectory() as td:
    b=pathlib.Path(td);k,vod,cfg,life,_=t.fixture(b,existing)
    with patch.object(k,'ucuz_hls',return_value=('fixture',100)),patch.object(k,'hls_bolumleri',return_value=[]),patch.object(k,'confirmed_hls_end',return_value=1800):
     def invoke():return k.dokum_al(vod,[(0,1800)],b,cfg,None,lambda *a:'fixture',nokta=lambda **kw:None,drive_lifecycle=life,drive_broker=object(),bounded_plan={'candidates':[],'examined':[],'expected_end':1800,'recovery':{'analysis_sha256':'a'*64,'required':required,'effective_end':1800}})
     if set(required)<=set(existing):
      _,measure=invoke();self.assertEqual(measure[0]['bounded_coverage']['cores'],required)
     else:self.assertRaises(CacheBlocked,invoke)
    self.assertEqual(life.acquired,[])
 def test_one_attempt_reservation_and_prior_origin_family(self):
  with tempfile.TemporaryDirectory() as td:
   p,doc,vod,pin,save=self.historical(td);s=c.load_state(c.state_path(p),vod,{})
   c.recovery_new_attempt(s);c.reserve_model(c.state_path(p),s,vod,{})
   with self.assertRaises(CacheBlocked):c.recovery_new_attempt(c.load_state(c.state_path(p),vod,{}))
  prefix='hype-20261230-01a2c840-klip-';c.no_legacy_family_in_origin({'other|klip':{'id':'other'}},prefix)
  for ledger in ({prefix+'01|klip|youtube|short':{}},{'other':{'id':prefix+'01'}},{'old':{'id':prefix+'100101'}}):
   with self.assertRaises(CacheBlocked):c.no_legacy_family_in_origin(ledger,prefix)
 def test_authenticated_exact_vod_tara_only_even_old_processed(self):
  import ast,time
  tree=ast.parse((root/'tools/yayin_klip.py').read_text(encoding='utf8'));names=('tara','islendi_mi','_protected_scan','_protected_producer_settings','_effective_producer_settings')
  authority=object();ns={'_KOMIXI_SCAN_AUTHORITY':authority,'http_json':lambda *a:None,'pathlib':pathlib,'time':time,'gorselsiz':lambda x:x,'HATA_ARASI_SN':43200,'DESTEK_YOK':{},'KlipHatasi':RuntimeError,'engelli_bekliyor_mu':lambda *a:False,'durum_oku':lambda p:{'vod':{'kick:exact':{'durum':'islendi'}}},'oyun_suzgeci':lambda *a:(True,None)}
  empty={'yeni':[],'atlanan_islenmis':[],'hata':[],'youtube_atlanan':[],'youtube_kanallar':[]}
  ns['klip_youtube']=types.SimpleNamespace(tara=lambda *a:empty,buyuk_model_vod_kapali_mi=lambda *a:False);ns['klip_konusma']=types.SimpleNamespace(biten_yayin_kapali=lambda *a:False)
  ns['kick_vodlar']=lambda *a:[{'anahtar':'kick:'+s,'vod_id':s,'canli':False,'baslangic_epoch':123,'tarih':'fixture','sure_sn':1800,'oyun':'fixture','baslik':s,'vod_url':'fixture'} for s in ('other','exact')]
  exec(compile(ast.Module(body=[x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name in names],type_ignores=[]),'fixture','exec'),ns)
  raw={'ayar':{},'yayincilar':[{'ad':'Hype','kanal':'hype','platform':'kick','etkin':True,'ayar':{'son_gun':20}}]}
  with tempfile.TemporaryDirectory() as td:
   b=pathlib.Path(td);scan=ns['_protected_producer_settings'](raw,'scan');scan['_komixi_bounded_coverage_authority']=authority;scan['_komixi_cache_recovery']={'vod':'kick:exact','analysis_sha256':'a'*64}
   self.assertEqual([x['anahtar'] for x in ns['tara'](scan,b,simdi=124)['yeni']],['kick:other']) # forged recovery data ignored
   scan['_komixi_cache_recovery_authority']=authority
   self.assertEqual([x['anahtar'] for x in ns['tara'](scan,b,simdi=124)['yeni']],['kick:exact'])
   scan['_komixi_cache_recovery']['vod']='kick:absent';self.assertEqual(ns['tara'](scan,b,simdi=124)['yeni'],[])
 def test_actual_launcher_gates_and_original_route(self):
  import ast
  for n in ('yayin_klip.py','klip_otomatik.py'):
   t=ast.parse((root/'tools'/n).read_text(encoding='utf8'));main=ast.unparse(next(x for x in t.body if isinstance(x,ast.FunctionDef) and x.name=='main'))
   self.assertIn('bounded_cache_recovery',main);self.assertIn('analysis_sha',main)
   if n=='yayin_klip.py':
    self.assertLess(main.index('route = _lo.automatic_route'),main.index("ayar['_komixi_cache_recovery_authority'] = _KOMIXI_SCAN_AUTHORITY"))
    self.assertIn("if route != 'scan':",main);self.assertIn("[v['anahtar'] for v in rapor['yeni']] != [recovery_pin['vod']]",main)
   else:
    self.assertIn("if recovery_pin is not None and local_route != 'scan':",main)
    self.assertIn("if recovery_pin is None or local_origin.pending_render",main)
    self.assertIn("kk.Kilit(CALISMA",main);self.assertIn("yayinci_calistir(ad, log",main);self.assertIn("gizli_yukle(log, sonuc)",main)



class ReservedFourDigit(unittest.TestCase):
 def fixture(self,td):
  b=pathlib.Path(td);uid='01a2c840-39b0-7a7e-9b54-6dcab246a129';pin=c.recovery_pin(uid,'a'*64)
  v={'anahtar':'kick:'+uid,'t0_epoch':123,'sure_sn':1800,'vod_id':uid};p=c.state_path(b/'analiz'/('kick-'+uid+'.json'));cfg={'_komixi_cache_recovery_pin':pin}
  st=c.load_state(p,v,cfg);c.recovery_new_attempt(st);c.reserve_model(p,st,v,cfg)
  rr=result([0],duration=1800,clips=[clip(20,45)],path=p);scope=rr['konusma']['bounded_coverage'];scope['cached_only']=True
  old=b/'dokum'/'kick-synthetic';folder=b/'dokum'/('kick-'+uid);old.rename(folder)
  for row in scope['receipts']:row['path']=str(folder/pathlib.Path(row['path']).parent.name/pathlib.Path(row['path']).name)
  c.stage_result(p,st,rr);cid='hype-20261230-01a2c840-klip-9901';target=b/'cikti'/'hype-20261230-01a2c840'/'klip-9901.mp4';target.parent.mkdir(parents=True);rec=c.recovery_claim_record(pin,cid)
  return b,p,cfg,v,st,rr,pin,cid,target,rec
 def test_reserved_sequence_and_exact_pending_finalized_context(self):
  with tempfile.TemporaryDirectory() as td:
   b,p,cfg,v,st,rr,pin,cid,target,rec=self.fixture(td)
   self.assertEqual(rr['klipler'][0]['no'],9901);self.assertEqual(c.load_state(p,v,cfg)['pending']['klipler'][0]['no'],9901)
   sealed=c.recovery_claim_context(b,cid,rec,target=target);self.assertEqual({k:sealed[k] for k in rec},rec);self.assertTrue(c.valid_recovery_record(sealed,cid));self.assertFalse(c.valid_recovery_record(rec,cid))
   self.assertRaises(CacheBlocked,c.recovery_claim_context,b,cid,rec)
   self.assertRaises(CacheBlocked,c.recovery_claim_context,b,cid,rec,target=target.with_name('klip-9902.mp4'))
   for bad in ('hype-20261230-01a2c840-klip-09901','hype-20261230-01a2c840-canli-9901','hype-20261230-01a2c840-klip-9900','hype-20261230-ffffffff-klip-9901','hype-20261230-01a2c840-klip-100101'):
    self.assertRaises(ValueError,c.recovery_claim_record,pin,bad)
   c.finish_result(p,st,rr,produced=True);self.assertTrue(c.preserve_family(p,9901));self.assertFalse(c.preserve_family(p,9900));self.assertRaises(CacheBlocked,c.recovery_claim_context,b,cid,sealed)
   target.write_bytes(b'0000ftyp0000')
   meta={**rr['klipler'][0],'platform':'kick','vod_id':v['vod_id'],'yayinci':'Hype','kaynak_sure_sn':1800,'yayin_tarihi':'2026-12-30','dosya':target.name,'konusma_plan_araligi':[20,45]};target.with_suffix('.json').write_text(json.dumps(meta),encoding='utf8')
   self.assertEqual(c.recovery_claim_context(b,cid,sealed),sealed);self.assertRaises(CacheBlocked,c.recovery_claim_context,b,cid,rec)
   # Valid alternative same-core range and endpoint refs still must not replace sealed selected plan.
   other=json.loads(json.dumps(meta));other['konusma_plan_araligi']=[40,60];other['klip_baslangic_sn']=40;other['klip_bitis_sn']=60;other['konusma_ses_referansi']['hedef_bas_sn']=40;other['konusma_son_ses_referansi']['hedef_bitis_sn']=60
   self.assertTrue(c.approved_clip(other,rr['konusma']['bounded_coverage']));target.with_suffix('.json').write_text(json.dumps(other),encoding='utf8');self.assertRaises(CacheBlocked,c.recovery_claim_context,b,cid,sealed)
   for k,val in [('vod_id','wrong'),('dosya','klip-09901.mp4'),('klip_bitis_sn',301),('konusma_plan_araligi',[20,46])]:
    target.with_suffix('.json').write_text(json.dumps({**meta,k:val}),encoding='utf8');self.assertRaises(CacheBlocked,c.recovery_claim_context,b,cid,sealed)
   target.with_suffix('.json').write_text(json.dumps(meta),encoding='utf8')
   x=json.loads(p.read_text());x['history'][0]['candidate_ids']=[100101];p.write_text(json.dumps(x));self.assertRaises(CacheBlocked,c.recovery_claim_context,b,cid,sealed)
 def test_ordinary_cleanup_protection_unchanged_and_existing_archive_grammar(self):
  from drive_mp4_archive import descriptor,validate_descriptor,DriveHold
  from komixi_yukleme_temizlik import paths
  with tempfile.TemporaryDirectory() as td:
   b,p,cfg,v,st,rr,pin,cid,target,rec=self.fixture(td)
   target.with_suffix('.json').write_text(json.dumps({'dosya':target.name}),encoding='utf8');target.write_bytes(b'0000ftyp0000')
   self.assertEqual(paths(b/'cikti',cid,'a'*64),[(target,'a'*64)])
   i={'id':cid,'video_id':'A0123456789','channel_id':'UCowner','media_sha256':'a'*64,'generation':1}
   validate_descriptor(descriptor(i,'final','a'*64,12,'b'*32,'owner','parent'))
   for alias in (cid.replace('9901','09901'),cid.replace('9901','100101')):
    with self.assertRaises(DriveHold):descriptor({**i,'id':alias},'final','a'*64,12,'b'*32,'owner','parent')
    self.assertEqual(paths(b/'cikti',alias,'a'*64),[])
   normal=c.state_path(b/'analiz'/'kick-normal.json');normal.write_text(json.dumps({'identity':{'vod':'kick:normal'}}));self.assertFalse(c.preserve_family(normal,9901));self.assertTrue(c.preserve_family(normal,100101))
 def test_actual_owner_claim_wires_only_recovery_and_finalized_sender(self):
  import ast
  tree=ast.parse((root/'tools/komixi_local_origin.py').read_text(encoding='utf8'));f={x.name:ast.unparse(x) for x in tree.body if isinstance(x,ast.FunctionDef)}
  self.assertIn("set(v) == base | {'bounded_recovery'}",f['_selection_read'])
  self.assertIn('or reserved',f['_selection_read']);self.assertIn('is_reserved_recovery_id(cid) != (recovery_pin is not None)',f['render_claim']);self.assertIn("is_reserved_recovery_id(clip_id) != ('bounded_recovery' in render)",f['bind_selected'])
  self.assertLess(f['render_claim'].index('recovery_claim_context(work'),f['render_claim'].index("_selection_write(d, 'render', record)"))
  self.assertLess(f['bind_selected'].index('recovery_claim_context(work'),f['bind_selected'].index('kt.paths('))
  y=ast.parse((root/'tools/yayin_klip.py').read_text(encoding='utf8'));k=ast.unparse(next(x for x in y.body if isinstance(x,ast.FunctionDef) and x.name=='klip_kes'));self.assertIn("{'recovery_pin': pin} if pin is not None else {}",k)

if __name__=='__main__':unittest.main(verbosity=2)
