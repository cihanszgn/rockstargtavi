import types, copy, datetime as dt, hashlib, json, os, pathlib, sys, tempfile, unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"tools"))
import komixi_yukleme_temizlik as k
ID="fake-source-20261228-abcd-klip-01"; VID="Abcdef01234"; CHANNEL="UCsynthetic_test"; SHA=hashlib.sha256(b"fake final").hexdigest(); CLEAN=hashlib.sha256(b"fake clean").hexdigest()
def data():
    e={"tur":"klip","hesap":"komixi","onay":{"otomatik":True,"gizli":True,"nesil":1,"medya_sha256":SHA,"video_sha256":SHA},
       "yayinda":{"hesap":"komixi","onay_nesil":1,"medya_sha256":SHA,"video_sha256":SHA},"kalite":{"medya_sha256":SHA},
       "buyuk":{"onay_nesil":1,"baglanti_nesil":1},"youtube":"https://www.youtube.com/shorts/"+VID}
    r={"id":ID,"hesap":"komixi","sosyal_tur":"klip","temizlik_adayi":True,"kimlik":VID,"url":e["youtube"],"durum":"tamam","gizli":True,"platform":"youtube","bicim":"short","medya_sha256":SHA,"onay_nesil":1}
    rsp={"items":[{"id":VID,"snippet":{"channelId":CHANNEL},"status":{"privacyStatus":"private","uploadStatus":"processed"}}]}
    r["temizlik_kaniti"]=k.youtube_receipt(r,rsp,dt.datetime.now(dt.timezone.utc),expected_channel=CHANNEL)
    return e,{"key":r},rsp
class TestCleanup(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=pathlib.Path(__file__).resolve().parents[1]);self.addCleanup(self.tmp.cleanup)
        self.root=pathlib.Path(self.tmp.name)/"cikti";self.d=self.root/"fake-source-20261228-abcd";self.d.mkdir(parents=True)
        self.f=self.d/"klip-01.mp4";self.c=self.d/"klip-01.temiz.mp4";self.f.write_bytes(b"fake final");self.c.write_bytes(b"fake clean")
        (self.d/"klip-01.json").write_text(json.dumps({"dosya":self.f.name}),encoding="utf8")
        (self.d/"klip-01.temiz.json").write_text(json.dumps({"temiz_sha256":CLEAN,"yazili_sha256":SHA}),encoding="utf8")
        (self.root/"original-vod.mp4").write_bytes(b"source original")
        self.e,self.l,self.rsp=data()
    def run_cleanup(self,**kw):
        return k.cleanup(self.root,ID,self.e,self.l,fresh_persisted_origin=kw.get("fresh",True),lease=kw.get("lease",lambda:True),pending=kw.get("pending",lambda:False),dry_run=kw.get("dry",False),remote_ready=kw.get("remote_ready",lambda *_:True))
    def test_actual_private_processed_proof(self):
        r=self.l["key"]; bad=copy.deepcopy(self.rsp);bad["items"][0]["status"]["privacyStatus"]="public"
        self.assertIsNone(k.youtube_receipt(r,bad,dt.datetime.now(dt.timezone.utc),expected_channel=CHANNEL))
        bad=copy.deepcopy(self.rsp);bad["items"][0]["status"]["uploadStatus"]="uploaded"
        self.assertIsNone(k.youtube_receipt(r,bad,dt.datetime.now(dt.timezone.utc),expected_channel=CHANNEL))
        self.assertEqual(k.proof(ID,self.e,self.l,fresh_persisted_origin=True),SHA)
    def test_old_ledger_holds(self):
        del self.l["key"]["temizlik_kaniti"];self.assertEqual(self.run_cleanup(),{});self.assertTrue(self.f.exists())
    def test_wrong_gen_hash_and_duplicate_hold(self):
        self.e["buyuk"]["baglanti_nesil"]=2;self.assertEqual(self.run_cleanup(),{})
        self.e["buyuk"]["baglanti_nesil"]=1;self.l["another"]={"id":ID,"durum":"niyet"};self.assertEqual(self.run_cleanup(),{})
    def test_nonfinal_pending_failed_rejected_hold(self):
        self.l["key"]["durum"]="niyet";self.assertEqual(self.run_cleanup(),{})
        self.l["key"]["durum"]="tamam";self.e.pop("onay");self.assertEqual(self.run_cleanup(),{})
    def test_lease_pending_or_stale_origin_holds(self):
        for kw in (dict(fresh=False),dict(lease=lambda:False),dict(pending=lambda:True)):
            self.assertEqual(self.run_cleanup(**kw),{})
        self.assertTrue(self.f.exists())
    def test_path_traversal_and_hardlinks_hold(self):
        self.assertEqual(k.paths(self.root,"../fake-source-klip-01",SHA),[])
        clone=self.root/"other.mp4";os.link(self.f,clone)
        self.assertEqual(self.run_cleanup(),{});self.assertTrue(clone.exists())
    def test_dry_run_no_delete(self):
        self.assertEqual(self.run_cleanup(dry=True),{"klip-01.mp4":"eligible_audit_only","klip-01.temiz.mp4":"eligible_audit_only"});self.assertTrue(self.f.exists())
    def test_hash_mismatch_holds_both(self):
        self.f.write_bytes(b"new render");self.assertEqual(self.run_cleanup(),{});self.assertTrue(self.c.exists())
    @unittest.skipUnless(os.name=="nt","Windows handle deletion")
    def test_delete_exact_media_and_retry_preserves_metadata(self):
        e0,l0=copy.deepcopy(self.e),copy.deepcopy(self.l)
        self.assertEqual(self.run_cleanup(),{"klip-01.mp4":"deleted","klip-01.temiz.mp4":"deleted"})
        self.assertEqual(self.run_cleanup(),{"klip-01.mp4":"already_absent","klip-01.temiz.mp4":"already_absent"})
        self.assertTrue((self.d/"klip-01.json").exists());self.assertTrue((self.d/"klip-01.temiz.json").exists());self.assertTrue((self.root/"original-vod.mp4").exists())
        self.assertEqual((self.e,self.l),(e0,l0))
    @unittest.skipUnless(os.name=="nt","Windows handle deletion")
    def test_crash_between_files_retry_clean(self):
        self.f.unlink() # fixture only: simulate prior verified delete followed by crash.
        self.assertEqual(self.run_cleanup(),{"klip-01.mp4":"already_absent","klip-01.temiz.mp4":"deleted"})
    @unittest.skipUnless(os.name=="nt","Windows handle deletion")
    def test_unbound_clean_variant_preserved(self):
        (self.d/"klip-01.temiz.json").write_text(json.dumps({"temiz_sha256":CLEAN,"yazili_sha256":"0"*64}),encoding="utf8")
        self.assertEqual(self.run_cleanup(),{"klip-01.mp4":"deleted"});self.assertTrue(self.c.exists())
    @unittest.skipUnless(os.name=="nt","Windows handle deletion")
    def test_open_in_use_holds_and_retry(self):
        # Existing opened handle denies delete access: no local bytes touched.
        with self.f.open("rb"):
            result=self.run_cleanup()
            self.assertEqual(result["klip-01.mp4"],"held")
            self.assertTrue(self.f.exists());self.assertTrue(self.c.exists())
        self.assertEqual(self.run_cleanup()["klip-01.mp4"],"deleted")
    def test_remote_library_metadata_survives_without_local_bytes(self):
        row=k.remote_library_row(ID,self.e,self.l,{"baslik":"fictional"}, "https://example.invalid/media",fresh_persisted_origin=True)
        self.assertEqual(row["kimlik"],ID)
        self.assertFalse(row["yerel_medya"]);self.assertFalse(row["duzenlenebilir"])
        self.assertEqual(row["youtube_url"],self.e["youtube"])
        self.l["key"].pop("temizlik_kaniti")
        self.assertIsNone(k.remote_library_row(ID,self.e,self.l,{},"",fresh_persisted_origin=True))
if __name__=="__main__":unittest.main()

class TestReceiptAdapter(unittest.TestCase):
    def test_normal_status_adapter_and_retry(self):
        from unittest import mock
        import sosyal_yayinla as sy
        e,l,rsp=data();r=l["key"];r["hesap"]=sy.KLIP_HESABI;r["temizlik_adayi"]=True;r.pop("temizlik_kaniti")
        now=dt.datetime.now(dt.timezone.utc)
        class Ag:
            def __init__(self):self.calls=[];self.response=copy.deepcopy(rsp);self.response["items"][0]["status"]["uploadStatus"]="uploaded"
            def istek(self,method,url,**kw):
                self.calls.append((method,url))
                return 200,self.response
        ag=Ag()
        with mock.patch.object(sy,"yt_erisim",return_value="fake-test-token"):
            self.assertFalse(sy.komixi_temizlik_dogrula(ag,{"fake":True},r,now,expected_channel=CHANNEL))
            self.assertEqual(r["durum"],"tamam");self.assertNotIn("temizlik_kaniti",r)
            ag.response=copy.deepcopy(rsp);ag.response["items"][0]["status"]["publishAt"]="2027-01-01T00:00:00Z"
            self.assertFalse(sy.komixi_temizlik_dogrula(ag,{"fake":True},r,now,expected_channel=CHANNEL))
            ag.response=copy.deepcopy(rsp)
            self.assertTrue(sy.komixi_temizlik_dogrula(ag,{"fake":True},r,now,expected_channel=CHANNEL))
            self.assertFalse(sy.komixi_temizlik_dogrula(ag,{"fake":True},r,now,expected_channel=CHANNEL))
            self.assertEqual(len(ag.calls),3)
            self.assertTrue(all(m=="GET" and "part=status,snippet&id=" in url for m,url in ag.calls))
    def test_auth_failure_and_historical_no_query(self):
        from unittest import mock
        import sosyal_yayinla as sy
        _,l,_=data();r=l["key"];r["hesap"]=sy.KLIP_HESABI;r.pop("temizlik_kaniti");r.pop("temizlik_adayi");now=dt.datetime.now(dt.timezone.utc)
        ag=mock.Mock()
        with mock.patch.object(sy,"yt_erisim",side_effect=sy.PaylasimHatasi("fixture auth fail")) as token:
            self.assertFalse(sy.komixi_temizlik_dogrula(ag,{"fake":True},r,now,expected_channel=CHANNEL));token.assert_not_called()
            r["temizlik_adayi"]=True
            self.assertFalse(sy.komixi_temizlik_dogrula(ag,{"fake":True},r,now,expected_channel=CHANNEL))
            self.assertEqual(r["durum"],"tamam");ag.istek.assert_not_called()

class TestQueueHandshake(TestCleanup):
    def test_actual_pipeline_server_queue_and_replay(self):
        import types, threading
        from unittest import mock
        from panel import komixi_c as pc
        import panel_ajan as pa
        root=self.root.parent; entry=self.e; ledger=self.l
        row={"kimlik":ID,"video_sha256":SHA,"durum":"yayinda","youtube_url":entry["youtube"],"imza":"a"*16,"goreli":"cikti/fake-source-20261228-abcd/klip-01.json"}
        manifest={"ogeler":{ID:entry}};belge={"ogeler":[copy.deepcopy(row)],"sayim":{"yayinda":1}}
        server=pc.Merkez(root/"server")
        server.ajan_acik=lambda:True;server.ajan["surum"]="faz-c-1+temizlik-drive-v2"
        server.kutuphane_yaz(belge)
        fake=types.SimpleNamespace(dur=threading.Event(),etkin={True:"",False:""},istemci=types.SimpleNamespace(temizlik_izni=lambda identity:server.temizlik_izni(identity,queue_clear=lambda _:True)))
        def git(*args):
            if args[0]=="fetch": return types.SimpleNamespace(returncode=0,stdout="")
            if args[0]=="rev-parse": return types.SimpleNamespace(returncode=0,stdout="a"*40)
            if args[0]=="show":
                v={"data/klipler.json":manifest,"sosyal/gonderilenler.json":ledger,"sosyal/panel-komut-kuyruk.json":{"komutlar":[]},"sosyal/ayarlar.json":{},"sosyal/marka-kimlik.json":{"hesaplar":{"klip":{"marka":"komixi","youtube_kanal_kimligi":CHANNEL}}}}[args[1].split(":",1)[1]]
                return types.SimpleNamespace(returncode=0,stdout=json.dumps(v))
            raise AssertionError(args)
        with mock.patch.object(pa.ky,"_git",side_effect=git),mock.patch.object(pa.ks,"yukle",return_value=manifest),mock.patch.object(pa,"gunluk"),mock.patch.object(k,"currently_private",return_value=True),mock.patch.object(pa.ky,"ayar_oku",return_value={"ayar":{}}),mock.patch("drive_mp4_archive.production_archive",return_value=types.SimpleNamespace(ensure=lambda p,h,i,r:{"fixture":h},verify=lambda *a:True)):
            # Authoritative pending server job prevents deletion even when local shared lock is free.
            job=server.is_ekle("onizleme",{"oge":ID})
            self.assertFalse(pa.Ajan.gizli_medya_temizle(fake,root,belge));self.assertTrue(self.f.exists());self.assertTrue(self.c.exists())
            server.is_iptal(job["id"])
            # Legacy pin or disconnected server also fails closed.
            server.ajan["surum"]="old-pin"
            self.assertFalse(pa.Ajan.gizli_medya_temizle(fake,root,belge));self.assertTrue(self.f.exists())
            server.ajan["surum"]="faz-c-1+temizlik-drive-v2"
            with pa.kl.Kilit(root,"fixture active worker"):
                self.assertFalse(pa.Ajan.gizli_medya_temizle(fake,root,belge));self.assertTrue(self.f.exists())
            self.assertTrue(pa.Ajan.gizli_medya_temizle(fake,root,belge))
            self.assertFalse(self.f.exists());self.assertFalse(self.c.exists())
            self.assertEqual(len(belge["ogeler"]),1);self.assertFalse(belge["ogeler"][0]["yerel_medya"])
            with self.assertRaises(ValueError):server.is_ekle("onizleme",{"oge":ID})
            # Server restart retains permanent freeze; local crash/replay retains marker and row.
            restarted=pc.Merkez(root/"server")
            self.assertTrue(restarted.temizlik_donuk(ID))
            self.assertFalse(pa.Ajan.gizli_medya_temizle(fake,root,belge))
            self.c.write_bytes(b"fake clean") # synthetic crash residue after prior final deletion
            self.assertTrue(pa.Ajan.gizli_medya_temizle(fake,root,belge));self.assertFalse(self.c.exists())
            self.assertEqual(len(k.cleaned_library_rows(self.root,manifest,set())),1)
            self.assertEqual(k.cleaned_library_rows(self.root,manifest,{ID}),[])
            marker=json.loads((self.d/"klip-01.temizlik.json").read_text(encoding="utf8"))
            self.assertNotIn("oturum",marker["ledger"])
    def test_server_denied_no_marker_or_bytes_removed(self):
        row={"kimlik":ID,"video_sha256":SHA,"durum":"yayinda","youtube_url":self.e["youtube"]}
        self.assertEqual(k.cleanup_after_authorization(self.root,ID,self.e,self.e,self.l,row,authorize=lambda x:False,lease=lambda:True,pending=lambda:False,expected_channel=CHANNEL,verify_current=lambda *_:True,archive=types.SimpleNamespace(ensure=lambda p,h,i,r:{"fixture":h},verify=lambda *a:True)),{})
        self.assertTrue(self.f.exists());self.assertFalse((self.d/"klip-01.temizlik.json").exists())

class TestReceiptMerge(unittest.TestCase):
    def test_receipt_enriches_same_completed_identity_only(self):
        import defter_gonder as dg
        _,l,_=data();a=copy.deepcopy(l);a["key"].pop("temizlik_kaniti")
        self.assertTrue(dg.defter_birlestir(a,l,buyuk=True));self.assertEqual(a,l)
        self.assertFalse(dg.defter_birlestir(a,l,buyuk=True))
        a=copy.deepcopy(l);a["key"].pop("temizlik_kaniti");a["key"]["kimlik"]="Another1234"
        self.assertFalse(dg.defter_birlestir(a,l,buyuk=True));self.assertNotIn("temizlik_kaniti",a["key"])
    def test_wrong_channel_receipt_rejected(self):
        _,l,rsp=data()
        self.assertIsNone(k.youtube_receipt(l["key"],rsp,dt.datetime.now(dt.timezone.utc),expected_channel="UCother"))

class TestCurrentPrivacy(unittest.TestCase):
    def test_private_recheck_reads_owner_and_current_visibility(self):
        from unittest import mock
        import youtube_kanal as yt
        _,l,rsp=data();r=l["key"]
        with mock.patch.object(yt,"erisim",return_value=("fake-token",True)),mock.patch.object(yt,"istek",return_value=(200,rsp)) as req:
            self.assertTrue(k.currently_private(r,CHANNEL))
            self.assertEqual(req.call_args.args[0],"GET")
            rsp["items"][0]["status"]["privacyStatus"]="public"
            self.assertFalse(k.currently_private(r,CHANNEL))
            self.assertFalse(k.currently_private(r,"UCother"))
        with mock.patch.object(yt,"erisim",side_effect=RuntimeError("fixture auth")):
            self.assertFalse(k.currently_private(r,CHANNEL))

class TestServerPublicationRace(unittest.TestCase):
    def test_same_lock_blocks_stale_confirmation_and_unknown_queue(self):
        from panel import komixi_c as pc
        with tempfile.TemporaryDirectory() as td:
            m=pc.Merkez(pathlib.Path(td));m.ajan_acik=lambda:True;m.ajan["surum"]="temizlik-drive-v2"
            row={"kimlik":ID,"video_sha256":SHA,"durum":"hazir","youtube_url":"https://www.youtube.com/shorts/"+VID,"imza":"x"*16,"baslik":"fake"}
            m.kutuphane_yaz({"ogeler":[row]})
            cmd={"oge":ID,"video_sha256":SHA,"imza":"x"*16,"metin_ozeti":pc.metin_ozeti(row)}
            identity={"id":ID,"video_id":VID,"channel_id":CHANNEL,"media_sha256":SHA,"generation":1}
            self.assertTrue(m.temizlik_paylas_onay_al(cmd))
            row["durum"]="yayinda";m.kutuphane_yaz({"ogeler":[row]})
            self.assertFalse(m.temizlik_izni(identity,queue_clear=lambda _:True))
            m.temizlik_paylas_onay_birak(cmd)
            self.assertFalse(m.temizlik_izni(identity))
            self.assertFalse(m.temizlik_izni(identity,queue_clear=lambda _:False))
            self.assertTrue(m.temizlik_izni(identity,queue_clear=lambda _:True))
            self.assertFalse(m.temizlik_paylas_onay_al(cmd))
    def test_strict_queue_snapshot_future_pending_writer(self):
        import types
        from unittest import mock
        from panel import komixi_c as pc, yazma as yz,dogrula as dg
        p=types.SimpleNamespace(denetim=types.SimpleNamespace(bekleyenler=lambda:[]))
        with mock.patch.object(yz,"_dosya_metni",return_value=None):self.assertFalse(pc.temizlik_kuyruk_bos(p,ID))
        def read(p,f):return json.dumps({"komutlar":[{"id":"c","oge":ID}]} if f==dg.KOMUT else {"sonuclar":{}})
        with mock.patch.object(yz,"_dosya_metni",side_effect=read):self.assertFalse(pc.temizlik_kuyruk_bos(p,ID))
        def read(p,f):return json.dumps({"komutlar":[]} if f==dg.KOMUT else {"sonuclar":{}})
        with mock.patch.object(yz,"_dosya_metni",side_effect=read):
            self.assertTrue(pc.temizlik_kuyruk_bos(p,ID));p.denetim.bekleyenler=lambda:["pending"]
            self.assertFalse(pc.temizlik_kuyruk_bos(p,ID))

