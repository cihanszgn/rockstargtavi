import base64,copy,datetime as dt,hashlib,json,pathlib,tempfile,time,unittest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from drive_lease_store import canonical,digest,MAX_CHUNK
from drive_mp4_archive import DriveArchive,descriptor
import komixi_yukleme_temizlik as k
ID='fake-source-20261228-abcd-klip-01';VID='Abcdef01234';CHANNEL='UCsynthetic_test'
def mp4(tag):return b'\x00\x00\x00\x18ftypisom'+tag
def sha(b):return hashlib.sha256(b).hexdigest()
class FakeDrive:
    def __init__(self,key):self.key=key;self.records={};self.calls=[];self.private=True;self.fail_verify=False;self.wrong_id=False;self.wrong_hash=False
    def rpc(self,mode,req,raw=None):
        self.calls.append(mode);rid=req['key']
        if mode=='archive_upload':
            assert rid not in self.records;assert sha(raw)==req['sha256'];self.records[rid]=raw
        if rid not in self.records:return None
        if mode=='archive_verify' and self.fail_verify:return None
        now=int(time.time());p={'kind':'mp4_archive_receipt','request_sha256':digest(req),'archive_key':rid,'owner':req['owner'],'parent':req['parent'],'private':self.private,'file_id':('wrong' if self.wrong_id else 'file-'+rid),'size':req['size'],'sha256':('0'*64 if self.wrong_hash else req['sha256']),'md5':req['md5'],'role':req['role'],'clip':req['clip'],'issued':now,'expires':now+60}
        return {'payload':p,'signature':base64.b64encode(self.key.sign(canonical(p))).decode()}
class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=pathlib.Path(self.tmp.name)/'cikti';self.d=self.root/'fake-source-20261228-abcd';self.d.mkdir(parents=True)
        self.f=self.d/'klip-01.mp4';self.c=self.d/'klip-01.temiz.mp4';self.f.write_bytes(mp4(b'final'));self.c.write_bytes(mp4(b'clean'));self.fs=sha(self.f.read_bytes());self.cs=sha(self.c.read_bytes())
        (self.d/'klip-01.json').write_text(json.dumps({'dosya':self.f.name}));(self.d/'klip-01.temiz.json').write_text(json.dumps({'temiz_sha256':self.cs,'yazili_sha256':self.fs}))
        s=self.fs
        self.e={'tur':'klip','hesap':'komixi','onay':{'otomatik':True,'gizli':True,'nesil':1,'medya_sha256':s,'video_sha256':s},'yayinda':{'hesap':'komixi','onay_nesil':1,'medya_sha256':s,'video_sha256':s},'kalite':{'medya_sha256':s},'buyuk':{'onay_nesil':1,'baglanti_nesil':1},'youtube':'https://www.youtube.com/shorts/'+VID}
        r={'id':ID,'hesap':'komixi','sosyal_tur':'klip','temizlik_adayi':True,'kimlik':VID,'url':self.e['youtube'],'durum':'tamam','gizli':True,'platform':'youtube','bicim':'short','medya_sha256':s,'onay_nesil':1}
        self.rsp={'items':[{'id':VID,'snippet':{'channelId':CHANNEL},'status':{'privacyStatus':'private','uploadStatus':'processed'}}]};r['temizlik_kaniti']=k.youtube_receipt(r,self.rsp,dt.datetime.now(dt.timezone.utc),expected_channel=CHANNEL);self.l={'key':r}
        self.row={'kimlik':ID,'video_sha256':s,'durum':'yayinda','youtube_url':self.e['youtube']}
        self.key=Ed25519PrivateKey.generate();self.b=FakeDrive(self.key);self.a=DriveArchive(self.b,self.key.public_key(),'owner','parent',disk_free=lambda:100*1024**3)
        self.auth=[];self.yt=True;self.pending=False
    def run_gate(self,archive=None,**kw):
        v={'authorize':lambda identity:self.auth.append(identity) or True,'lease':lambda:True,'pending':lambda:self.pending,'expected_channel':CHANNEL,'verify_current':lambda *_:self.yt,'archive':archive}
        v.update(kw)
        return k.cleanup_after_authorization(self.root,ID,self.e,self.e,self.l,self.row,**v)
    def test_no_drive_keeps_both(self):
        self.assertEqual(self.run_gate(),{});self.assertFalse(self.auth);self.assertTrue(self.f.exists() and self.c.exists())
        self.assertEqual(k.cleanup(self.root,ID,self.e,self.l,fresh_persisted_origin=True,lease=lambda:True,pending=lambda:False,dry_run=False),{})
    def test_public_before_archive_no_call(self):
        self.yt=False;self.assertEqual(self.run_gate(self.a),{});self.assertEqual(self.b.calls,[])
    def test_wrong_or_nonprivate_drive_holds(self):
        self.b.private=False;self.assertEqual(self.run_gate(self.a),{});self.assertTrue(self.f.exists() and self.c.exists());self.assertFalse(self.auth)
    def test_failure_fresh_verify_holds(self):
        self.b.fail_verify=True;self.assertEqual(self.run_gate(self.a),{});self.assertTrue(self.f.exists() and self.c.exists())
    def test_exact_two_variants_and_marker(self):
        self.assertEqual(self.run_gate(self.a),{'klip-01.mp4':'deleted','klip-01.temiz.mp4':'deleted'})
        m=json.loads((self.d/'klip-01.temizlik.json').read_text());self.assertEqual(m['surum'],2);self.assertEqual(len(m['drive_archives']),2);self.assertEqual(len(self.b.records),2)
        self.c.write_bytes(mp4(b'clean'));self.assertEqual(self.run_gate(self.a),{'klip-01.mp4':'already_absent','klip-01.temiz.mp4':'deleted'});self.assertEqual(len(self.b.records),2)
    def test_current_privacy_lost_after_freeze(self):
        def auth(_):self.yt=False;return True
        self.assertEqual(self.run_gate(self.a,authorize=auth),{'klip-01.mp4':'held','klip-01.temiz.mp4':'held'});self.assertTrue(self.f.exists() and self.c.exists())
    def test_remote_receipt_lost_after_freeze(self):
        def auth(_):self.b.fail_verify=True;return True
        self.assertEqual(self.run_gate(self.a,authorize=auth),{'klip-01.mp4':'held','klip-01.temiz.mp4':'held'});self.assertTrue(self.f.exists() and self.c.exists())
    def test_old_missing_final_no_archive_holds_clean(self):
        self.f.unlink();self.assertEqual(self.run_gate(self.a),{});self.assertTrue(self.c.exists());self.assertEqual(self.b.calls,[])
    def test_bound_no_large_or_low_disk(self):
        self.a.disk_free=lambda:1;self.assertEqual(self.run_gate(self.a),{});self.assertEqual(self.b.calls,[])
        self.assertTrue(self.f.exists())
    def test_changed_hash_before_delete_holds(self):
        def auth(_):self.f.write_bytes(mp4(b'changed'));return True
        self.assertEqual(self.run_gate(self.a,authorize=auth),{});self.assertTrue(self.f.exists() and self.c.exists())
if __name__=='__main__':unittest.main()
class Budget(unittest.TestCase):
    def test_at_most_four_new_archive_variants_per_sync(self):
        key=Ed25519PrivateKey.generate();b=FakeDrive(key);a=DriveArchive(b,key.public_key(),'owner','parent',disk_free=lambda:100*1024**3)
        with tempfile.TemporaryDirectory() as t:
            p=pathlib.Path(t)/'fixture.mp4'
            for i in range(5):
                raw=mp4(str(i).encode());p.write_bytes(raw);h=sha(raw);identity={'id':f'fake-source-klip-{i+1:02d}','video_id':VID,'channel_id':CHANNEL,'media_sha256':h,'generation':1}
                proof=a.ensure(p,h,identity,'final')
                self.assertEqual(proof is not None,i<4)
            self.assertEqual(b.calls.count('archive_upload'),4)
