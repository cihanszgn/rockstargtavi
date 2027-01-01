import unittest,tempfile,pathlib,time,base64,types
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_lease_store import canonical,DriveHold
from drive_runtime import build_direct_bundle
from komixi_audio_cache import Policy,CacheBlocked,MIB
class Factory(unittest.TestCase):
    def test_hold_never_contacts_remote(self):
        with tempfile.TemporaryDirectory() as t:
            r=pathlib.Path(t);(r/'control').mkdir();(r/'scratch').mkdir();(r/'work').mkdir()
            k=Ed25519PrivateKey.generate();p=Policy(r/'work',r/'managed',r,r,hold=True,tour='a'*32)
            b=types.SimpleNamespace(rpc=lambda *a:(_ for _ in ()).throw(AssertionError('network')))
            x=build_direct_bundle(work=r/'work',policy=p,control=r/'control',scratch=r/'scratch',owner='owner',parent='folder',public_key=k.public_key(),hold=True,broker=b)
            self.assertIsNone(x.resolver)
    def test_signed_identity_then_mountless_store(self):
        with tempfile.TemporaryDirectory() as t:
            r=pathlib.Path(t);(r/'control').mkdir();(r/'scratch').mkdir();(r/'work').mkdir()
            k=Ed25519PrivateKey.generate();p=Policy(r/'work',r/'managed',r,r,hold=True,tour='a'*32)
            def sign(owner='owner',grant='personal'):
                now=int(time.time());v={'kind':'direct_identity','owner':owner,'parent':'folder','grant_kind':grant,'mode':'production','issued':now,'expires':now+60}
                return {'payload':v,'signature':base64.b64encode(k.sign(canonical(v))).decode()}
            b=types.SimpleNamespace(rpc=lambda _:sign(),fresh=lambda _:None)
            args=dict(work=r/'work',policy=p,control=r/'control',scratch=r/'scratch',owner='owner',parent='folder',public_key=k.public_key(),hold=False,broker=b)
            x=build_direct_bundle(**args)
            self.assertIsNone(x.lifecycle.store.mount);self.assertFalse(p.hold)
            for envelope in (sign('wrong'),sign(grant='testing')):
                b.rpc=lambda _,e=envelope:e
                with self.assertRaises(DriveHold):build_direct_bundle(**args)
if __name__=='__main__':unittest.main()

class ProductionMarker(unittest.TestCase):
    def test_actual_v2_marker_rollback_and_no_legacy_fallback(self):
        from unittest.mock import patch
        import drive_runtime as dr
        from drive_lease_store import atomic
        from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
        with tempfile.TemporaryDirectory() as t:
            r=pathlib.Path(t);work=r/'work';work.mkdir();control=work/dr.CONTROL;control.mkdir();scratch=r/'scratch';scratch.mkdir()
            k=Ed25519PrivateKey.generate();p=Policy(work,r/'managed',r,r,hold=True,tour='a'*32)
            cfg={'version':2,'owner':'owner','parent':'folder1234567','public_key':base64.b64encode(k.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode(),'control':str(control),'scratch':str(scratch),'transport':'oracle-direct'}
            atomic(work/dr.CONFIG,cfg)
            with patch.object(dr,'PRODUCTION_WORK',work),patch.object(dr,'SCRATCH',scratch),patch.object(dr,'production_policy',return_value=p),patch.object(dr,'build_direct_bundle',side_effect=AssertionError('must not make remote contact')):
                x=dr.production_bundle({'platform':'kick'},work,{'audio_cache_drive':False,'audio_cache_drive_hold':True,'audio_cache_hold':True})
                self.assertIsNone(x.resolver)
                with self.assertRaises(CacheBlocked):dr.production_bundle({'platform':'kick'},work,{'audio_cache_drive':True,'audio_cache_drive_hold':False,'audio_cache_hold':False})
                self.assertIsNone(dr.production_bundle({'platform':'youtube'},work,{'audio_cache_drive':True}))
                with patch.object(dr,'build_direct_bundle',side_effect=DriveHold('offline')):
                    x=dr.production_bundle({'platform':'kick'},work,{'audio_cache_drive':True,'audio_cache_drive_hold':False,'audio_cache_hold':True})
                    self.assertIsNone(x.resolver)

