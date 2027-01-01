import unittest,tempfile,pathlib,types,wave,base64
from unittest import mock
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_lease_store import *
from drive_alignment import AlignmentResolver,aligned
from komixi_audio_cache import CacheBlocked
import klip_ses_olay as so

class MultiRef(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.r=pathlib.Path(self.tmp.name)
        for n in ('control','scratch','mount','work'):(self.r/n).mkdir()
        self.sk=Ed25519PrivateKey.generate();self.ready={'a'*64};self.calls=[]
        self.store=LeaseStore(control=self.r/'control',scratch=self.r/'scratch',mount=self.r/'mount',owner='owner',parent='folder',public_key=self.sk.public_key(),c_drive='x',scratch_drive='y',disk_usage=lambda _:types.SimpleNamespace(free=100*1024**3))
        self.refs=[]
        for ch,val,start in [('a',1000,0),('b',2000,3)]:
            path=self.r/(ch+'.wav')
            with wave.open(str(path),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000);f.writeframes(val.to_bytes(2,'little')*48000)
            m=media(path);c=Chunk(ch*64,m['size'],m['sha256'],m['md5'],m['pcm_sha256'],start,start+3)
            req=self.store.request(c,now=100);copy_exact(path,self.store.pending_path(req),req['chunk']);self.store.bind_pending(req)
            self.store.publish(req,self.sign({'kind':'admission','request_sha256':digest(req),'owner':'owner','parent':'folder','quota_free':10**8,'reserve':1024}),now=100)
            self.store.accept(req,self.sign({'kind':'receipt','request_sha256':digest(req),**self.common(c)}),now=100)
            self.store.release(req,lease_refs=0,queued_local_consumers=0,now=100)
            self.refs.append({'kind':'drive-audio-v1','chunk':asdict(c)})
    def tearDown(self):self.tmp.cleanup()
    def common(self,c):return {'owner':'owner','parent':'folder','private':True,'file_id':'file-'+c.key[0],'size':c.size,'sha256':c.sha256,'md5':c.md5}
    def sign(self,d):
        doc={**d,'issued':100,'expires':200};return {'payload':doc,'signature':base64.b64encode(self.sk.sign(canonical(doc))).decode()}
    def fresh(self,ref):
        c=Chunk(**ref['chunk']);self.calls.append(c.key)
        if c.key not in self.ready:return None
        self.ready.remove(c.key) # each signed authorization offered once
        return self.sign({'kind':'reopen','chunk_key':c.key,**self.common(c)})
    def resolver(self):return AlignmentResolver(self.store,self.fresh,lambda:100)
    def test_speech_multiref_restarts_without_reopening_first(self):
        parts=[{'drive_audio':self.refs[0],'cekirdek':[0,3],'sol':0},{'drive_audio':self.refs[1],'cekirdek':[3,6],'sol':3}]
        class Tag:
            def create_stream(self):return types.SimpleNamespace(accept_waveform=lambda *a:None)
            def compute(self,s):return []
        vod={'sure_sn':6};folder=self.r/'work'
        with mock.patch.object(so,'wav_parcalari',return_value=parts):
            with self.assertRaises(CacheBlocked):so.zaman_cizelgesi(folder,vod,lambda x:'fixture',etiketleyici=Tag(),drive_resolver=self.resolver())
            self.assertEqual(self.calls,['a'*64,'b'*64]);self.ready.add('b'*64)
            result=so.zaman_cizelgesi(folder,vod,lambda x:'fixture',etiketleyici=Tag(),drive_resolver=self.resolver())
            self.assertEqual(self.calls,['a'*64,'b'*64,'b'*64]);self.assertEqual(len(result['ses_db']),6)
            self.assertTrue(all(v is not None for v in result['ses_db']))
            self.assertLess(result['ses_db'][0],result['ses_db'][3])
        self.assertFalse(list((self.r/'scratch').glob('*.wav')))
    def test_first_last_alignment_retries_only_missing_ref(self):
        clip=self.r/'a.wav';calls=[]
        def calculate(ref,clip,expected,**kw):calls.append(expected);return {'ofset_sn':expected,'korelasyon':.9,'filtre_hz':1500}
        def run():
            resolver=self.resolver()
            first=aligned(calculate,self.refs[0],clip,0,resolver=resolver)
            last=aligned(calculate,self.refs[1],clip,3,resolver=resolver)
            return first,last
        with self.assertRaises(CacheBlocked):run()
        self.assertEqual(calls,[0]);self.ready.add('b'*64)
        first,last=run()
        self.assertEqual(calls,[0,3]);self.assertEqual(self.calls,['a'*64,'b'*64,'b'*64]);self.assertEqual(first['ofset_sn'],0);self.assertEqual(last['ofset_sn'],3)
        self.assertFalse(list((self.r/'scratch').glob('*.wav')))
