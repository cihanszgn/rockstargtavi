import datetime, hashlib, json, os, pathlib, tempfile, unittest, io, urllib.error, urllib.request
from unittest.mock import patch
import sosyal_yayinla as sy
import yt_private_session as yps
import klip_kanit_oku as ko

VID="abcdefghijk"
CHAN="UCfixture_private"
URL="https://www.googleapis.com/upload/youtube/v3/videos?upload_id=synthetic_receipt_only"
MEDIA=b"synthetic-mp4-fixture"
NOW=datetime.datetime(2026,12,31,tzinfo=datetime.timezone.utc)
INTENT={"id":"fixture-clip-01","onay_nesil":1,"medya_sha256":hashlib.sha256(MEDIA).hexdigest(),"boyut":len(MEDIA),"metin_ozeti":"a"*64,
        "durum":"niyet","gizli":True,"sosyal_tur":"klip","platform":"youtube","bicim":"short","hesap":"klip"}
CLIP={"id":INTENT["id"],"sosyal_tur":"klip","otomatik_gizli":True,"diller":{"tr":{"baslik":"Fixture","yt_aciklama":"Fixture","etiketler":[]}}}
NEWS={"id":"fixture-news","diller":{"tr":{"baslik":"Fixture","ozet":"Example","etiketler":[]}},"kaynaklar":[]}
SIR={"CLIENT_ID":"fixture","CLIENT_SECRET":"fixture","REFRESH_TOKEN":"fixture"}

class Ag:
    def __init__(self, *, lost=False, status=200, privacy="private", upload="processed", channel=CHAN):
        self.calls=[];self.lost=lost;self.status=status;self.privacy=privacy;self.upload=upload;self.channel=channel
    def yayinda_mi(self,*a):return True
    def ham(self,method,url,**kw):
        self.calls.append((method,url,kw))
        if method=="POST":return 200,{"location":URL},""
        if method=="PUT" and kw.get("govde")==b"":
            if self.status in (404,410):raise sy.PaylasimHatasi(f"HTTP {self.status}")
            if self.status==308:return 308,{"range":"bytes=0-2"},""
            return 200,{},json.dumps({"id":VID})
        if method=="PUT":
            if self.lost:raise sy.PaylasimHatasi("synthetic lost response")
            return 200,{},json.dumps({"id":VID})
        raise AssertionError("unexpected external call")
    def istek(self,method,url,**kw):
        self.calls.append((method,url,kw))
        if method=="POST":return 200,{"access_token":"fixture"}
        return 200,{"items":[{"id":VID,"snippet":{"channelId":self.channel},"status":{"privacyStatus":self.privacy,"uploadStatus":self.upload}}]}

class PrivateReceipt(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=r"C:\Users\cihan\AppData\Local\Temp" if os.name=="nt" else None)
        self.addCleanup(self.tmp.cleanup)
        self.env=patch.dict(os.environ,{"KOMIXI_PRIVATE_SESSION_DIR":self.tmp.name});self.env.start();self.addCleanup(self.env.stop)
        self.assertTrue(yps.ready())
        self.rec=dict(INTENT)
        self.video={}
        for obj,name,val in [(sy,"_buyuk_durum",False),(sy,"ig_video_adresi","https://example.invalid/fixture"),(sy,"kesit_bayt_denetle",None)]:
            q=patch.object(obj,name,return_value=val);q.start();self.addCleanup(q.stop)
    def publish(self,ag,x=CLIP,ayar=None,**kw):
        return sy.yt_paylas(ag,SIR,"tr",x,"",ayar or {"youtube":{"gizlilik":"public"}},lambda **d:self.rec.update(d),self.video,
                            bayt=MEDIA,tok="fixture",private_required=True,private_intent=self.rec,**kw)
    def test_effective_komixi_private_payload_and_protected_handle(self):
        ag=Ag();result=self.publish(ag)
        first=ag.calls[0];self.assertEqual(first[0],"POST");self.assertIn("notifySubscribers=false",first[1])
        body=json.loads(first[2]["govde"])
        self.assertEqual(body["status"]["privacyStatus"],"private");self.assertNotIn("publishAt",body["status"])
        self.assertNotIn("oturum",self.rec);self.assertNotIn(URL,json.dumps(self.rec));self.assertEqual(result["kimlik"],VID)
        self.assertEqual(yps.load(self.rec["oturum_ref"],self.rec),URL)
        with self.assertRaises(yps.SessionHold):yps.load(self.rec["oturum_ref"],{**self.rec,"onay_nesil":2})
        if os.name=="nt":self.assertNotIn(URL.encode(),next(pathlib.Path(self.tmp.name).glob("*.session")).read_bytes())
    def test_no_insert_missing_or_conflicting_metadata(self):
        for x in ({**CLIP,"otomatik_gizli":False},{k:v for k,v in CLIP.items() if k!="otomatik_gizli"}):
            ag=Ag()
            with self.assertRaises(sy.PaylasimHatasi):self.publish(ag,x)
            self.assertEqual(ag.calls,[])
        for status in ({"privacyStatus":"public"},{"privacyStatus":"private","publishAt":"future"},{}):
            ag=Ag()
            with patch.object(sy,"yt_govde",return_value={"status":status}),self.assertRaises(sy.PaylasimHatasi):self.publish(ag)
            self.assertEqual(ag.calls,[])
    def test_planned_vlk_news_private_route_is_independent(self):
        # Real news body generator, independent explicit route configuration; shared public cannot be silently overridden.
        ag=Ag()
        with patch.object(sy,"yt_baslik",return_value="Fixture"),patch.object(sy,"yt_aciklama",return_value="Fixture"),patch.object(sy,"yt_etiketler",return_value=[]):
            with self.assertRaises(sy.PaylasimHatasi):self.publish(ag,NEWS)
            self.assertEqual(ag.calls,[])
            self.rec.update(id=NEWS["id"],hesap="tr",sosyal_tur="haber")
            self.publish(ag,NEWS,{"youtube":{"gizlilik":"private"}})
            body=json.loads(ag.calls[0][2]["govde"])
            self.assertEqual(body["status"]["privacyStatus"],"private");self.assertNotIn("publishAt",body["status"])
            self.assertTrue(body["status"]["containsSyntheticMedia"]);self.assertIn("notifySubscribers=false",ag.calls[0][1])
    def test_lost_final_response_recover_original_exact_session(self):
        ag=Ag(lost=True)
        with self.assertRaises(sy.PaylasimHatasi):self.publish(ag)
        self.assertNotIn("temizlik_kaniti",self.rec)
        result,r=sy._yt_oturum(ag,self.rec)
        self.assertEqual(result,{"durum":"tamam","url":f"https://www.youtube.com/shorts/{VID}"});self.assertEqual(r["kimlik"],VID)
        self.assertEqual(sum(c[0]=="POST" for c in ag.calls),1)
        self.assertEqual(ag.calls[-1][2]["basliklar"]["Content-Range"],f"bytes */{len(MEDIA)}")
        self.assertTrue(sy.yt_private_owner_verified(ag,SIR,self.rec,VID,NOW,expected_channel=CHAN))
        self.assertNotIn("temizlik_kaniti",self.rec)
        for ag2 in (Ag(privacy="public"),Ag(upload="uploaded"),Ag(channel="UCwrong")):
            self.assertFalse(sy.yt_private_owner_verified(ag2,SIR,self.rec,VID,NOW,expected_channel=CHAN))
    def test_expired_missing_or_mismatched_session_never_reopens(self):
        ag=Ag(lost=True)
        with self.assertRaises(sy.PaylasimHatasi):self.publish(ag)
        for code in (404,410):
            a=Ag(status=code);state,_=sy._yt_oturum(a,self.rec)
            self.assertEqual(state,"bilinmiyor")
            self.assertEqual(ko.gonderim_karari({},self.rec,state,{},NOW).tur,"BEKLE")
            self.assertEqual(sum(c[0]=="POST" for c in a.calls),0)
        a=Ag();state,_=sy._yt_oturum(a,{**self.rec,"onay_nesil":2})
        self.assertEqual(state,"bilinmiyor");self.assertEqual(a.calls,[])
        state,_=sy._yt_oturum(a,INTENT);self.assertEqual(state,"bilinmiyor");self.assertEqual(a.calls,[])
    def test_actual_reconcile_waits_for_owner_processing_then_binds_once(self):
        ag=Ag(lost=True,upload="uploaded")
        with self.assertRaises(sy.PaylasimHatasi):self.publish(ag)
        original=sy.yt_private_owner_verified
        row={"k":self.rec}
        persisted=[]
        with patch.object(sy,"_buyuk_durum",return_value=True),patch.object(sy,"hesap_sirri",return_value=SIR),patch.object(
                sy,"yt_private_owner_verified",side_effect=lambda a,s,r,v,t:original(a,s,r,v,t,expected_channel=CHAN)),patch.object(
                sy,"buyuk_eylem",return_value=ko.Eylem("BAGLA","",f"https://www.youtube.com/shorts/{VID}",None)),patch.object(
                sy,"_buyuk_bagla",return_value=(True,None)) as bind:
            sy.uzlastir(ag,row,{}, {},None,lambda:persisted.append(dict(self.rec)),NOW,klip_yolu=None,buyuk=True)
            self.assertEqual(self.rec["durum"],"niyet");self.assertEqual(bind.call_count,0)
            self.assertNotIn("temizlik_kaniti",self.rec)
            self.assertEqual(self.rec["bekleyen_url"],f"https://www.youtube.com/shorts/{VID}")
            ag.upload="processed"
            sy.uzlastir(ag,row,{}, {},None,lambda:persisted.append(dict(self.rec)),NOW,klip_yolu=None,buyuk=True)
            self.assertEqual(self.rec["durum"],"tamam");self.assertEqual(bind.call_count,1)
            self.assertEqual(self.rec["kimlik"],VID);self.assertNotIn("temizlik_kaniti",self.rec)
            self.assertEqual(sum(c[0]=="POST" and "uploadType=resumable" in c[1] for c in ag.calls),1)
            self.assertEqual(sum(c[0]=="PUT" and c[2].get("govde")==b"" for c in ag.calls),1)
            self.assertTrue(all(URL not in json.dumps(r) for r in persisted))
    def test_private_intent_mismatch_fails_before_insert(self):
        ag=Ag()
        self.rec["id"]="wrong"
        with self.assertRaises(sy.PaylasimHatasi):self.publish(ag)
        self.assertEqual(ag.calls,[])
        self.rec.update(id=CLIP["id"],medya_sha256="b"*64)
        with self.assertRaises(sy.PaylasimHatasi):self.publish(ag)
        self.assertEqual(ag.calls,[])
    def test_legacy_location_and_malformed_range_fail_closed(self):
        for url in ("http://www.googleapis.com/upload/youtube/v3/videos?upload_id=x",
                    "https://evil.example/upload/youtube/v3/videos?upload_id=x",
                    "https://www.googleapis.com/elsewhere?upload_id=x",
                    "https://www.googleapis.com/upload/youtube/v3/videos"):
            ag=Ag();state,_=sy._yt_oturum(ag,{**INTENT,"oturum":url})
            self.assertEqual(state,"bilinmiyor");self.assertEqual(ag.calls,[])
        for headers in ({},{"range":"bytes=0-2,bytes=4-5"},{"range":"nonsense"},{"range":f"bytes=0-{len(MEDIA)-1}"},{"range":"bytes=0-999"}):
            ag=Ag()
            ag.ham=lambda *a,**kw:(308,headers,"")
            state,_=sy._yt_oturum(ag,{**INTENT,"oturum":URL})
            self.assertEqual(state,"bilinmiyor")
    def test_off_mode_preserves_private_unknown_and_manual_hold_blocks_new_claim(self):
        ag=Ag(lost=True)
        with self.assertRaises(sy.PaylasimHatasi):self.publish(ag)
        before=dict(self.rec);writes=[]
        sy.uzlastir(ag,{"k":self.rec},{},{},None,lambda:writes.append(True),NOW,buyuk=False)
        self.assertEqual(self.rec,before);self.assertEqual(writes,[])
        legacy={**INTENT,"id":"legacy","durum":"elle_bak","oturum":URL}
        sy.uzlastir(ag,{"legacy":legacy},{},{},None,lambda:writes.append(True),NOW,buyuk=False)
        self.assertEqual(legacy["oturum"],URL);self.assertEqual(legacy["boyut"],len(MEDIA));self.assertEqual(writes,[])
        path=pathlib.Path(self.tmp.name)/"ledger.json"
        path.write_text(json.dumps({"legacy":legacy}),encoding="utf-8")
        self.assertFalse(sy._sahiplen(path,{},["key","old"],{**INTENT,"id":"fresh"}))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")),{"legacy":legacy})
    def test_fresh_lock_blocks_other_private_intent_from_stale_snapshot(self):
        path=pathlib.Path(self.tmp.name)/"ledger.json"
        first={**INTENT,"id":"first"};second={**INTENT,"id":"second"}
        stale1={};stale2={}
        self.assertTrue(sy._sahiplen(path,stale1,["key1","legacy1"],first))
        self.assertFalse(sy._sahiplen(path,stale2,["key2","legacy2"],second))
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")),{"key1":first})
    def test_private_api_never_follows_redirect_or_forwards_authorization(self):
        for code in (301,302,303,307,308):
            for method,api in (("POST","ham"),("PUT","ham"),("GET","istek")):
                seen=[]
                class Opener:
                    def open(self,req,timeout):
                        seen.append(req.full_url)
                        raise urllib.error.HTTPError(req.full_url,code,"redirect",{"Location":"https://evil.invalid","Range":"bytes=0-2"},io.BytesIO(b"synthetic secret"))
                with patch.object(urllib.request,"build_opener",side_effect=lambda cls:(self.assertIs(cls,sy.ks.YonlendirmeYok),Opener())[1]),patch.object(
                        urllib.request,"urlopen",side_effect=AssertionError("unscoped network forbidden")):
                    if code==308 and method=="PUT":
                        status,headers,_=sy.Ag().ham(method,URL,private=True)
                        self.assertEqual(status,308);self.assertIn("location",headers)
                    else:
                        with self.assertRaises(sy.PaylasimHatasi) as ex:
                            getattr(sy.Ag(),api)(method,URL,private=True,basliklar={"Authorization":"Bearer synthetic"})
                        self.assertNotIn("synthetic",str(ex.exception));self.assertNotIn("evil.invalid",str(ex.exception))
                    self.assertEqual(seen,[URL])
        handler=sy.ks.YonlendirmeYok()
        self.assertIsNone(handler.redirect_request(None,None,302,None,None,"https://evil.invalid"))
    def test_308_incomplete_is_not_completed(self):
        ag=Ag(lost=True,status=308)
        with self.assertRaises(sy.PaylasimHatasi):self.publish(ag)
        state,s=sy._yt_oturum(ag,self.rec)
        self.assertEqual(state,"bilinmiyor");self.assertIsNone(s);self.assertNotIn("temizlik_kaniti",self.rec)
