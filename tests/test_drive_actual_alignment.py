import unittest,tempfile,pathlib,wave,base64,types,random,array,json
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_lease_store import *
from drive_alignment import AlignmentResolver
import klip_konusma as k
from komixi_audio_cache import CacheBlocked

class ActualAlignment(unittest.TestCase):
    def test_actual_alignment_reopens_verified_remote_and_releases(self):
        with tempfile.TemporaryDirectory() as d:
            r=pathlib.Path(d)
            for n in ('control','scratch','mount'):(r/n).mkdir()
            key=Ed25519PrivateKey.generate()
            store=LeaseStore(control=r/'control',scratch=r/'scratch',mount=r/'mount',owner='owner',parent='folder',public_key=key.public_key(),c_drive='x',scratch_drive='y',disk_usage=lambda _:types.SimpleNamespace(free=100*1024**3))
            rng=random.Random(42);samples=array.array('h',(rng.randrange(-12000,12000) for _ in range(25*16000)))
            for path,data in ((r/'source.wav',samples),(r/'clip.wav',samples[5*16000:20*16000])):
                with wave.open(str(path),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000);f.writeframes(data.tobytes())
            m=media(r/'source.wav');c=Chunk('a'*64,m['size'],m['sha256'],m['md5'],m['pcm_sha256'],0,25)
            req=store.request(c,now=100);copy_exact(r/'source.wav',store.pending_path(req),req['chunk']);store.bind_pending(req)
            def sign(d):
                doc={**d,'issued':100,'expires':200};return {'payload':doc,'signature':base64.b64encode(key.sign(canonical(doc))).decode()}
            common={'owner':'owner','parent':'folder','private':True,'file_id':'file','size':c.size,'sha256':c.sha256,'md5':c.md5}
            store.publish(req,sign({'kind':'admission','request_sha256':digest(req),'owner':'owner','parent':'folder','quota_free':10**8,'reserve':1024}),now=100)
            store.accept(req,sign({'kind':'receipt','request_sha256':digest(req),**common}),now=100)
            store.release(req,lease_refs=0,queued_local_consumers=0,now=100)
            ref={'kind':'drive-audio-v1','chunk':asdict(c)}
            meta=r/'chunk.json';meta.write_text(json.dumps({'aralik':[0,25],'ses_bas_sn':0,'ses_drive_ref':ref}),encoding='utf8')
            selected=k.ses_referansi({'sure_sn':25},5,[{'parca_yolu':str(meta)}])
            self.assertEqual(selected['drive_audio'],ref);self.assertNotIn('dosya',selected)
            with self.assertRaises(CacheBlocked):k.dalga_hizasi(ref,r/'clip.wav',5)
            resolver=AlignmentResolver(store,lambda x:sign({'kind':'reopen','chunk_key':c.key,**common}),lambda:100)
            actual=k.dalga_hizasi(ref,r/'clip.wav',5,drive_resolver=resolver)
            legacy=k.dalga_hizasi(r/'source.wav',r/'clip.wav',5)
            self.assertEqual(actual,legacy);self.assertGreater(actual['korelasyon'],.95)
            self.assertFalse(store.state.exists());self.assertFalse((r/'scratch'/(c.key+'.wav')).exists())
            self.assertTrue((r/'mount'/(c.key+'.wav')).exists())

