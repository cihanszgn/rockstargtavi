import pathlib,tempfile,types,unittest,base64,json
from unittest import mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import klip_konusma as k,komixi_audio_cache as ac
from drive_lease_store import LeaseStore,canonical,digest,read
from drive_decode_lifecycle import DecodeLifecycle
class EndList(unittest.TestCase):
 def test_exact_ended_tail_only(self):
  v={'sure_sn':23833,'canli':False}; seg=[{'bas':23825.683,'bit':23832.317}]; self.assertEqual(k.confirmed_hls_end(v,'#EXT-X-ENDLIST\n',seg),23832.317)
  for other,text,end in [({'canli':True},'#EXT-X-ENDLIST',23832.317),({},'#EXTM3U',23832.317),({},'#EXT-X-ENDLIST',23830),({},'#EXT-X-ENDLIST',23834)]:
   self.assertEqual(k.confirmed_hls_end({**v,**other},text,[{'bit':end}]),23833)
 def test_real_dokum_plan_changes_exact_last_window(self):
  with tempfile.TemporaryDirectory() as d:
   seen=[]
   class Life:
    def plan(self,folder,name,seconds,start,end):seen.append((name,seconds,start,end));return {}
    def acquire(self,*a,**kw):raise ac.CacheBlocked('bounded fixture stops before bytes')
   v={'sure_sn':23833,'canli':False,'platform':'kick','anahtar':'kick:fixture','t0_epoch':0,'kaynak':'fixture'}
   def run(text):
    with mock.patch.object(k,'ucuz_hls',return_value=('fixture',1)),mock.patch.object(k,'hls_bolumleri',return_value=[{'bas':23825.683,'bit':23832.317,'kesinti':False}]):
     with self.assertRaises(ac.CacheBlocked):k.dokum_al(v,[(23700,23833)],pathlib.Path(d),{'konusma_parca_sn':300,'konusma_cihaz':'cpu'},'unused',lambda _:text,nokta=lambda **kw:None,drive_lifecycle=Life(),drive_broker=object())
   run('#EXT-X-ENDLIST');run('#EXTM3U');self.assertEqual(seen[0][2:],(23685,23832.317));self.assertEqual(seen[1][2:],(23685,23833));self.assertNotEqual(seen[0][0],seen[1][0])
 def test_internal_gap_still_produces_reserved_sanitized_evidence(self):
  with tempfile.TemporaryDirectory() as root:
   r=pathlib.Path(root)
   for n in ('control','scratch','mount','work'):(r/n).mkdir()
   folder=r/'work'/'dokum'/'kick-fixture';folder.mkdir(parents=True)
   sk=Ed25519PrivateKey.generate();disk=lambda _:types.SimpleNamespace(free=100*1024**3)
   store=LeaseStore(control=r/'control',scratch=r/'scratch',mount=r/'mount',owner='owner',parent='folder',public_key=sk.public_key(),c_drive='x',scratch_drive='y',disk_usage=disk)
   pol=ac.Policy(r/'work',r/'managed-temp',r/'work',r/'managed-temp',reserve_c=1,reserve_d=2,max_job=8*ac.MIB,max_total=16*ac.MIB,max_temp=2*ac.MIB,max_tour=12*ac.MIB,tour='b'*32,disk_usage=disk)
   life=DecodeLifecycle(store,pol);plan=life.plan(folder,'a'*20+'.wav',30,0,30)
   doc={'kind':'decode_admission','plan_sha256':digest(plan),'owner':'owner','parent':'folder','quota_free':10**8,'reserve':1024,'issued':100,'expires':200};cap={'payload':doc,'signature':base64.b64encode(sk.sign(canonical(doc))).decode()}
   src={'bolumler':[{'bas':0,'bit':10,'url':'never','kesinti':False},{'bas':11,'bit':30,'url':'never','kesinti':False}]}
   def fake_group(*a,**kw):return b'\x01\0'*16000*3,None
   with mock.patch.object(k,'dilim_indir',return_value=None),mock.patch.object(k,'_grup_coz',side_effect=fake_group):
    with self.assertRaises(ac.CacheBlocked):life.prepare(plan,cap,lambda path,budget:k.ses_zamanli('unused',src,0,30,path,budget=budget),now=100)
   x=read(life.journal);self.assertEqual(x['state'],'reserved');self.assertEqual(x['failure']['ranges'],[[10,11,'coverage']]);self.assertEqual(x['failure']['gap_count'],1);self.assertFalse(store.state.exists());self.assertTrue(pathlib.Path(x['failure']['partial']).is_file());self.assertNotIn('never',json.dumps(x))
 def test_stale_worker_and_cache_isolated_and_alignment_prefers_current(self):
  import klip_ses_olay as so
  with tempfile.TemporaryDirectory() as d:
   root=pathlib.Path(d);audio=root/'owned.wav';audio.write_bytes(b'fixture');calls=[]
   class Life:
    def plan(self,folder,name,seconds,start,end):return (start,end)
    def acquire(self,*a,**kw):return {'legacy':str(audio)},None
   def asr(audio,model,device,worker,**kw):
    calls.append(str(worker));return {'segmentler':[{'kelimeler':[{'bas':20.,'bit':21.,'metin':'current'}]}],'olcum':{},'model':'fixture','cihaz':'cpu'}
   v={'sure_sn':61,'canli':False,'platform':'kick','anahtar':'kick:fixture','t0_epoch':0,'kaynak':'fixture'}
   def run(text):
    with mock.patch.object(k,'ucuz_hls',return_value=('fixture',1)),mock.patch.object(k,'hls_bolumleri',return_value=[{'bas':0,'bit':60.317,'kesinti':False}]):
     return k.dokum_al(v,[(0,61)],root,{'konusma_parca_sn':30,'konusma_cihaz':'cpu'},'unused',lambda _:text,nokta=lambda **kw:None,calistir=asr,drive_lifecycle=Life(),drive_broker=object())
   _,m=run('#EXTM3U');self.assertEqual(len(calls),3)
   old=[pathlib.Path(x['parca_yolu']) for x in m];before=[x.read_bytes() for x in old]
   # Simulated crash worker remains only at old longer final path.
   old[2].unlink();worker=old[2].with_suffix('.worker.json');worker.write_text('{"segmentler":[],"olcum":{},"model":"stale","cihaz":"cpu"}',encoding='utf8');stale=worker.read_bytes()
   _,m2=run('#EXT-X-ENDLIST');self.assertEqual(len(calls),5)
   new=[pathlib.Path(x['parca_yolu']) for x in m2];self.assertEqual(new[0],old[0]);self.assertTrue(m2[0]['onbellek']);self.assertNotEqual(new[1],old[1]);self.assertNotEqual(new[2],old[2]);self.assertEqual(old[0].read_bytes(),before[0]);self.assertEqual(old[1].read_bytes(),before[1]);self.assertEqual(worker.read_bytes(),stale)
   self.assertEqual(json.loads(new[1].read_text())['aralik'],[30,60]);self.assertEqual(json.loads(new[1].read_text())['endlist_window'],[15,60.317]);self.assertEqual(json.loads(new[2].read_text())['aralik'],[60,60.317])
   parts=so.wav_parcalari(root/'dokum'/'kick-fixture',v,k.imza,preferred_tail=[str(new[1]),str(new[2])]);self.assertEqual([p['cekirdek'] for p in parts],[(0,30),(30,60),(60,60.317)])
   _,m3=run('#EXT-X-ENDLIST');self.assertEqual(len(calls),5);self.assertTrue(all(x['onbellek'] for x in m3))
