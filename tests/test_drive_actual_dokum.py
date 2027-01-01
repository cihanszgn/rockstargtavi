import unittest,tempfile,pathlib,base64,types,time,json
from unittest import mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_lease_store import *
from drive_decode_lifecycle import DecodeLifecycle
import klip_konusma as k
import komixi_audio_cache as ac
import klip_ses_olay as so
from drive_alignment import AlignmentResolver

class ActualDokum(unittest.TestCase):
    def test_pending_receipt_defers_then_resumes_actual_analysis_no_new_decode(self):
        with tempfile.TemporaryDirectory() as d:
            r=pathlib.Path(d)
            for n in ('control','scratch','mount','work'):(r/n).mkdir()
            sk=Ed25519PrivateKey.generate();disk=lambda _:types.SimpleNamespace(free=100*1024**3)
            store=LeaseStore(control=r/'control',scratch=r/'scratch',mount=r/'mount',owner='owner',parent='folder',public_key=sk.public_key(),c_drive='x',scratch_drive='y',disk_usage=disk)
            pol=ac.Policy(r/'work',r/'managed-temp',r/'work',r/'managed-temp',reserve_c=1,reserve_d=2,max_job=8*ac.MIB,max_total=16*ac.MIB,max_temp=2*ac.MIB,max_tour=12*ac.MIB,tour='b'*32,disk_usage=disk)
            life=DecodeLifecycle(store,pol,clock=time.time);calls=[];ready=[False]
            def sign(doc):
                now=int(time.time());doc={**doc,'issued':now,'expires':now+600};return {'payload':doc,'signature':base64.b64encode(sk.sign(canonical(doc))).decode()}
            def capacity(plan):return sign({'kind':'decode_admission','plan_sha256':digest(plan),'owner':'owner','parent':'folder','quota_free':10**8,'reserve':1024})
            def admission(req):return sign({'kind':'admission','request_sha256':digest(req),'owner':'owner','parent':'folder','quota_free':10**8,'reserve':1024})
            def receipt(req):
                if not ready[0]:return None
                c=req['chunk'];return sign({'kind':'receipt','request_sha256':digest(req),'owner':'owner','parent':'folder','private':True,'file_id':'file','size':c['size'],'sha256':c['sha256'],'md5':c['md5']})
            broker=types.SimpleNamespace(capacity=capacity,admission=admission,receipt=receipt)
            def ff(cmd,**kw):
                calls.append('decode');return types.SimpleNamespace(returncode=0,stdout=b'\0\0'*(30*16000),stderr=b'')
            def asr(*args,**kw):
                calls.append('asr');return {'segmentler':[{'kelimeler':[{'bas':1.,'bit':2.,'metin':'fixture.'}]}],'olcum':{},'model':'fixture','cihaz':'cpu'}
            vod={'platform':'kick','anahtar':'kick:fixture','t0_epoch':100,'sure_sn':30,'kaynak':'synthetic'}
            def run():return k.dokum_al(vod,[(0,30)],r/'work',{'konusma_parca_sn':30,'konusma_cihaz':'cpu'},'unused',lambda _: '',calistir=asr,nokta=lambda **kw:None,drive_lifecycle=life,drive_broker=broker)
            with mock.patch.object(k,'ucuz_hls',return_value=('fixture',100)),mock.patch.object(k,'hls_bolumleri',return_value=[]),mock.patch.object(k.subprocess,'run',ff):
                with self.assertRaises(ac.CacheBlocked):run()
                self.assertEqual(calls,['decode']);self.assertTrue(store.state.exists())
                ready[0]=True;_,m=run()
                self.assertEqual(calls,['decode','asr']);self.assertFalse(store.state.exists())
                meta=json.loads(pathlib.Path(m[0]['parca_yolu']).read_text(encoding='utf8'));self.assertIn('ses_drive_ref',meta);self.assertNotIn('ses_yolu',meta)
                self.assertFalse(list((r/'managed-temp').rglob('*.wav')));self.assertFalse(list((r/'scratch').glob('*.wav')))
                _,m2=run();self.assertEqual(calls,['decode','asr']);self.assertTrue(m2[0]['onbellek'])

                c=meta['ses_drive_ref']['chunk'];common={'owner':'owner','parent':'folder','private':True,'file_id':'file','size':c['size'],'sha256':c['sha256'],'md5':c['md5']}
                class Tag:
                    def create_stream(self):return types.SimpleNamespace(accept_waveform=lambda *a:None)
                    def compute(self,s):return []
                folder=r/'work'/'dokum'/'kick-fixture'
                with self.assertRaises(ac.CacheBlocked):so.zaman_cizelgesi(folder,vod,k.imza,etiketleyici=Tag())
                resolver=AlignmentResolver(store,lambda _:sign({'kind':'reopen','chunk_key':c['key'],**common}),lambda:int(time.time()))
                timeline=so.zaman_cizelgesi(folder,vod,k.imza,etiketleyici=Tag(),drive_resolver=resolver)
                self.assertEqual(len(timeline['ses_db']),30);self.assertTrue(all(v is not None for v in timeline['ses_db']))
                self.assertFalse(store.state.exists());self.assertFalse(list((r/'scratch').glob('*.wav')))
                self.assertEqual(calls,['decode','asr'])
