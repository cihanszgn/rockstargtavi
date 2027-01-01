import unittest,tempfile,pathlib,types,time,json,hashlib,wave
from unittest import mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import drive_runtime as dr
from drive_receipt_contract import DriveHold
from drive_lease_store import read,atomic,media
from drive_mailbox import Verifier,serve_request
import komixi_audio_cache as ac
import klip_konusma as k
import yayin_klip as y

class RuntimeTest(unittest.TestCase):
    def test_default_and_youtube_never_build_drive(self):
        vod={'platform':'youtube'}
        with mock.patch.object(dr,'production_bundle',side_effect=AssertionError('must not route')):
            self.assertEqual(y._drive_katman(vod,pathlib.Path('unused'),{'audio_cache_drive':True}),{})
            self.assertEqual(y._drive_render(vod,pathlib.Path('unused'),{},{}),{})
        self.assertEqual(dr.production_bundle(vod,pathlib.Path('unused'),{'audio_cache_drive':True}),None)
        self.assertEqual(y._drive_katman({'platform':'kick'},pathlib.Path('unused'),{}),{})
        with self.assertRaises(ac.CacheBlocked):dr.production_bundle({'platform':'kick'},pathlib.Path('unused'),{'audio_cache_drive':True})
    def test_runtime_actual_mailbox_decode_checkpoint_restore_and_stale_hold(self):
        with tempfile.TemporaryDirectory() as d:
            r=pathlib.Path(d)
            for n in ('work','control','scratch','mount'):(r/n).mkdir()
            mailbox=r/'control'/'mailbox';mailbox.mkdir()
            disk=lambda _:types.SimpleNamespace(free=100*1024**3)
            def policy(tour):
                return ac.Policy(r/'work',r/'managed',r/'work',r/'managed',reserve_c=1,reserve_d=2,max_job=8*ac.MIB,max_total=16*ac.MIB,max_temp=2*ac.MIB,max_tour=12*ac.MIB,tour=tour,disk_usage=disk)
            sk=Ed25519PrivateKey.generate()
            p=policy('a'*32)
            def build(hold=False):return dr.build_bundle(work=r/'work',policy=p,control=r/'control',scratch=r/'scratch',mount=r/'mount',mailbox=mailbox,owner='owner',parent='folder',public_key=sk.public_key(),hold=hold,disk_usage=disk,mount_guard=lambda:'fixture-mapping')
            bundle=build();calls=[]
            vod={'platform':'kick','anahtar':'kick:fixture','t0_epoch':100,'sure_sn':30,'kaynak':'synthetic'}
            cfg={'konusma_parca_sn':30,'konusma_cihaz':'cpu','audio_cache_drive':True,'audio_cache_drive_hold':False}
            common={'shared':False,'trashed':False,'ownerId':'owner','permissions':[{'type':'user','role':'owner','id':'owner'}]}
            class Remote:
                def account(self):return {'ownerId':'owner','storageQuota':{'limit':10**9,'usage':0}}
                def resolve(self,parent,name):return [name] if (r/'mount'/name).exists() else []
                def metadata(self,file_id):
                    if file_id=='folder':return {**common,'id':'folder','mimeType':'application/vnd.google-apps.folder','canAddChildren':True}
                    path=r/'mount'/file_id;m=media(path)
                    return {**common,'id':file_id,'name':file_id,'parents':['folder'],'mimeType':'audio/wav','canDownload':True,'size':m['size'],'sha256Checksum':m['sha256'],'md5Checksum':m['md5']}
            verifier=Verifier(Remote(),sk,'owner','folder',reserve=1024)
            def pump():
                for req in mailbox.glob('*.request.json'):
                    answer=req.with_name(req.name.replace('.request.json','.answer.json'))
                    if not answer.exists():
                        try:serve_request(mailbox,req,verifier)
                        except DriveHold:pass
            def ff(cmd,**kw):
                calls.append('decode');return types.SimpleNamespace(returncode=0,stdout=b'\0\0'*(30*16000),stderr=b'')
            def asr(*args,**kw):
                calls.append('asr');return {'segmentler':[{'kelimeler':[{'bas':1.,'bit':2.,'metin':'fixture.'}]}],'olcum':{},'model':'fixture','cihaz':'cpu'}
            def run():
                with mock.patch.object(dr,'production_bundle',return_value=bundle):
                    kwargs=y._drive_katman(vod,r/'work',cfg);kwargs.pop('drive_resolver')
                    return k.dokum_al(vod,[(0,30)],r/'work',cfg,'unused',lambda _:'',calistir=asr,nokta=lambda **kw:None,**kwargs)
            with mock.patch.object(k,'ucuz_hls',return_value=('fixture',100)),mock.patch.object(k,'hls_bolumleri',return_value=[]),mock.patch.object(k.subprocess,'run',ff):
                for n in range(6):
                    try:_,m=run();break
                    except ac.CacheBlocked:pump()
                else:self.fail('mailbox did not progress')
                self.assertEqual(calls,['decode','asr']);self.assertEqual(bundle.lifecycle.inspect_stale(),'idle')
                meta=json.loads(pathlib.Path(m[0]['parca_yolu']).read_text(encoding='utf8'));ref=meta['ses_drive_ref']
                self.assertFalse(list((r/'managed').rglob('*.wav')));self.assertFalse(list((r/'scratch').glob('*.wav')))
                clip={'konusma_ses_referansi':{'drive_audio':ref}}
                with mock.patch.object(dr,'production_bundle',return_value=bundle):
                    resolver=y._drive_render(vod,r/'work',cfg,clip)['drive_resolver']
                with self.assertRaises(ac.CacheBlocked):
                    with resolver.open(ref):pass
                pump()
                with resolver.open(ref) as path:self.assertTrue(path.exists())
                self.assertFalse(path.exists())
                self.assertEqual(bundle.lifecycle.inspect_stale(),'idle')
                # Crash state is visible and no automatic breaking/removal.
                atomic(bundle.lifecycle.journal,{'state':'reserved','nonce':'fixture'})
                self.assertEqual(bundle.lifecycle.inspect_stale(),'reserved-incomplete-hold')
                plan=bundle.lifecycle.plan(r/'work'/'dokum'/'kick-fixture','b'*20+'.wav',1,0,1)
                with self.assertRaises(ac.CacheBlocked):bundle.lifecycle.acquire(plan,bundle.broker,lambda *_:self.fail('must not decode'),now=int(time.time()))
                self.assertTrue(bundle.lifecycle.journal.exists())
    def test_default_hold_no_decode_and_legacy_local_read(self):
        with tempfile.TemporaryDirectory() as d:
            r=pathlib.Path(d);(r/'work'/'dokum'/'kick-case'/'ses').mkdir(parents=True);(r/'control').mkdir()
            p=ac.Policy(r/'work',r/'managed',r/'work',r/'managed',disk_usage=lambda _:types.SimpleNamespace(free=100*1024**3),hold=True)
            life=dr.LegacyOnly(r/'work',p,'owner','folder',r/'control')
            folder=r/'work'/'dokum'/'kick-case';name='a'*20+'.wav';plan=life.plan(folder,name,1,0,1)
            with self.assertRaises(ac.CacheBlocked):life.acquire(plan,None,None)
            old=folder/'ses'/name
            with wave.open(str(old),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000);f.writeframes(b'\0\0'*16000)
            self.assertEqual(life.acquire(plan,None,None),({'legacy':str(old)},None))
            self.assertFalse((r/'managed').exists())
