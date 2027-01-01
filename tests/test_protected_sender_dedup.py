"""Offline exact-source sender regression, no provider, real media, or state mutation."""
import argparse, ast, copy, difflib, pathlib, re, sys, types, unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[1]
PARSER=argparse.ArgumentParser()
PARSER.add_argument('--social-source',type=pathlib.Path,default=ROOT/'tools/klip_sosyal.py')
PARSER.add_argument('--coverage-source',type=pathlib.Path,default=ROOT/'tools/klip_coverage.py')
A,EXTRA=PARSER.parse_known_args()
SOURCE=ROOT/'tools/klip_yayin.py'
BEFORE=ROOT.parent/'before/tools/klip_yayin.py'
CID='hype-20261230-01a2c840-klip-100101'
OLD='hype-20261230-01a2c840-klip-01'
class Hold(RuntimeError):pass
class Hata(RuntimeError):pass
def extract(path,names,env):
    tree=ast.parse(path.read_text(encoding='utf8'))
    fn=[x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name in names]
    assert {x.name for x in fn}==set(names)
    exec(compile(ast.Module(body=fn,type_ignores=[]),str(path),'exec'),env)
    return env

def family_guard():
    return extract(A.coverage_source,['no_legacy_family_in_origin'],{})['no_legacy_family_in_origin']

def reserved_guard():
    return extract(A.coverage_source,['is_reserved_recovery_id'],{})['is_reserved_recovery_id']

def scanner(path=SOURCE):
    social=extract(A.social_source,['guvenli','klip_id','aralik','ortusuyor','tr_kucuk'],{'re':re,'pathlib':pathlib,'difflib':difflib})
    social.update(klip_metni=lambda *a:{'baslik':'test','aciklama':'test','etiketler':[],'uyarilar':[]},kufur_var=lambda *a:False)
    ks=types.SimpleNamespace(**{k:v for k,v in social.items() if k!='__builtins__'})
    base=pathlib.Path('offline')/'cikti'/'hype-20261230-01a2c840'
    old=base/'klip-01.json'; new=base/'klip-100101.json'
    def payload():
        return {'yayinci':'Hype','vod_id':'01a2c840-1111-2222-3333-0123456789ab','vod_url':'https://example.invalid/vod/01a2c840-1111-2222-3333-0123456789ab','klip_baslangic_sn':2203.26,'klip_bitis_sn':2240.16,'video':{'genislik':1080,'yukseklik':1920},'yayin_tarihi':'2026-12-30','kanal_url':'https://example.invalid/hype','dokum_metni':'fixture text'}
    docs={old:payload(),new:payload()}; paths=[('klip',p,p.with_suffix('.mp4')) for p in docs]
    reads=[]
    def read(p):
        reads.append(p);return copy.deepcopy(docs.get(p))
    env={'pathlib':pathlib,'re':re,'ks':ks,'yk':types.SimpleNamespace(yayinci_kisa_ad=lambda *a:'Hype'),
         'kd':types.SimpleNamespace(oku=lambda *a:{}),'paket_dosyalari':lambda *_:paths,
         'json_oku':read,'oncelik':lambda *_:5,'duzenleme_uygula':lambda o:o.update(elle=[],platformlar={}),
         'Hata':Hata,'_buyuk_hat':lambda:None}
    f=extract(path,['tara','tekillestir','_sira_anahtari','onayla_bir','_protected_sender_candidate'] if path==SOURCE else ['tara','tekillestir','_sira_anahtari'],env)
    return f,ks,paths,docs,reads

class Tests(unittest.TestCase):
    def test_real_old_overlap_and_protected_exact_selection(self):
        f,ks,paths,docs,reads=scanner()
        self.assertTrue(ks.ortusuyor(*docs.values()))
        ordinary=f['tara'](pathlib.Path('offline'),{'ayar':{}})
        byid={x['id']:x for x in ordinary}
        self.assertEqual(set(byid),{OLD,CID})
        self.assertEqual(byid[OLD]['yok_notu'],'')
        self.assertTrue(byid[CID]['yok_notu'])
        reads.clear()
        selected=f['tara'](pathlib.Path('offline'),{'ayar':{}},local_candidate=CID)
        self.assertEqual([(x['id'],x['yok_notu']) for x in selected],[(CID,'')])
        self.assertEqual(reads,[paths[1][1]])
        self.assertEqual(len(docs),2)
    def test_missing_and_ambiguous_never_fallback(self):
        f,ks,paths,docs,reads=scanner()
        with self.assertRaises(Hata):f['tara'](pathlib.Path('offline'),{},local_candidate='missing')
        paths.append(paths[1]);reads.clear()
        with self.assertRaises(Hata):f['tara'](pathlib.Path('offline'),{},local_candidate=CID)
        self.assertEqual(reads,[]) # raw collision cannot be resolved by hidden/invalid metadata
        paths.pop(); docs.pop(paths[1][1])
        with self.assertRaises(Hata):f['tara'](pathlib.Path('offline'),{},local_candidate=CID)
    def test_actual_fresh_authority_and_origin_family_guard(self):
        f,*_=scanner(); guard=family_guard();calls=[]
        ledger={}
        class Adapter:
            def read_ledger(self):calls.append('fresh');return ledger,'sha'
        selection={'candidate_id':CID}
        authority=None
        def preflight(_):calls.append('preflight');return {'epoch':'fixture'},authority,Adapter()
        origin=types.SimpleNamespace(local_ready_preflight=preflight,_selection_read=lambda *_:selection,LocalHold=Hold)
        coverage=types.SimpleNamespace(no_legacy_family_in_origin=guard,is_reserved_recovery_id=reserved_guard())
        cache=types.SimpleNamespace(CacheBlocked=Hold)
        with patch.dict(sys.modules,{'komixi_local_origin':origin,'klip_coverage':coverage,'komixi_audio_cache':cache}):
            self.assertEqual(f['_protected_sender_candidate']({},CID),CID)
            self.assertEqual(calls,['preflight','fresh'])
            for prior in ({OLD+'|klip|youtube|short':{'durum':'yayinlandi'}},{'other':{'id':OLD,'durum':'yayinlandi'}},{CID+'|klip|youtube|short':{}}):
                ledger.clear();ledger.update(prior)
                with self.assertRaises(Hold):f['_protected_sender_candidate']({},CID)
            ledger.clear();selection['candidate_id']=OLD
            with self.assertRaises(Hold):f['_protected_sender_candidate']({},CID)
            selection['candidate_id']=CID;authority=types.SimpleNamespace(candidate_id=OLD)
            with self.assertRaises(Hold):f['_protected_sender_candidate']({},CID)
            authority=None;selection.clear()
            with self.assertRaises(Hold):f['_protected_sender_candidate']({},CID)
    def test_reserved_four_digit_protected_claim_and_origin(self):
        f,*_=scanner();cid='hype-20261230-01a2c840-klip-9901';record={'vod':'kick:01a2c840-39b0-7a7e-9b54-6dcab246a129','analysis_sha256':'a'*64,'number':9901,'plan_sha256':'b'*64};calls=[];ledger={}
        selection={'candidate_id':cid,'bounded_recovery':record}
        class Adapter:
            def read_ledger(self):calls.append('fresh');return ledger,'sha'
        origin=types.SimpleNamespace(local_ready_preflight=lambda _:({'epoch':'fixture'},None,Adapter()),_selection_read=lambda *_:selection,LocalHold=Hold)
        def context(work,candidate,proof):
            self.assertEqual((work,candidate,proof),('work',cid,record));calls.append('coverage');return proof
        coverage=types.SimpleNamespace(recovery_claim_context=context,no_legacy_family_in_origin=family_guard(),is_reserved_recovery_id=reserved_guard());cache=types.SimpleNamespace(CacheBlocked=Hold)
        with patch.dict(sys.modules,{'komixi_local_origin':origin,'klip_coverage':coverage,'komixi_audio_cache':cache}):
            self.assertEqual(f['_protected_sender_candidate']({},cid,'work'),cid);self.assertEqual(calls,['coverage','fresh'])
            ledger[OLD+'|klip|youtube|short']={};self.assertRaises(Hold,f['_protected_sender_candidate'],{},cid,'work')
            ledger.clear();self.assertRaises(Hold,f['_protected_sender_candidate'],{},cid)
            def deny(*a):raise Hold('coverage missing')
            coverage.recovery_claim_context=deny;self.assertRaises(Hold,f['_protected_sender_candidate'],{},cid,'work')
            # Reserved range without exact marker never follows ordinary path.
            selection.pop('bounded_recovery');calls.clear();self.assertRaises(Hold,f['_protected_sender_candidate'],{},cid);self.assertEqual(calls,[])
            ordinary=cid.replace('9901','9899');selection['candidate_id']=ordinary;self.assertEqual(f['_protected_sender_candidate']({},ordinary),ordinary);self.assertEqual(calls,[])
    def test_actual_approved_overlap_not_bypassed(self):
        f,ks,paths,docs,reads=scanner()
        chosen=f['tara'](pathlib.Path('offline'),{},local_candidate=CID)[0]
        ks.onay_gecerli=lambda _:True
        manifest={'ogeler':{OLD:{'tur':'klip','kaynak':copy.deepcopy(docs[paths[0][1]])}}}
        with self.assertRaises(Hata):f['onayla_bir'](chosen,[chosen],manifest,None,{},otomatik=True)
    def test_sender_auth_before_raw_filter_and_jury(self):
        tree=ast.parse(SOURCE.read_text(encoding='utf8'))
        f=ast.unparse(next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='_otomatik_tur'))
        self.assertLess(f.index('local_origin.local_ready_preflight'),f.index('_protected_sender_candidate(sosyal, local_candidate, d)'))
        self.assertLess(f.index('_protected_sender_candidate(sosyal, local_candidate, d)'),f.index('tara(d, ayar, local_candidate=local_candidate)'))
        self.assertLess(f.index('tara(d, ayar, local_candidate=local_candidate)'),f.index('otomatik_sec(ogeler'))
        self.assertIn('local_origin.bind_selected(sosyal, manifest, d, local_candidate)',f)
        self.assertIn('ogeler = tara(d, ayar)',f)
if __name__=='__main__':unittest.main(argv=[sys.argv[0],*EXTRA],verbosity=2)
