import ast,json,os,pathlib,sys,tempfile,time,types,unittest
from unittest.mock import patch
SRC=pathlib.Path(__file__).resolve().parents[1]/'tools/yayin_klip.py'
TREE=ast.parse(SRC.read_text(encoding='utf8'))
def node(name):return next(n for n in TREE.body if isinstance(n,ast.FunctionDef) and n.name==name)
class CacheBlocked(RuntimeError):pass
class KlipHatasi(RuntimeError):pass
def modules(**kw):
 m={}
 for name,fields in kw.items():
  o=types.ModuleType(name);o.__dict__.update(fields);m[name]=o
 return patch.dict(sys.modules,m)
AUTH=object()
def functions(names,**kw):
 n={'pathlib':pathlib,'json':json,'os':os,'time':time,'KlipHatasi':KlipHatasi,
    'http_json':lambda *a:None,'http_metin':lambda *a:None,
    'AYAR_VARSAYILAN':{'yontem':'sinyal','root_value':7},'YAYINCI_DOSYASI':pathlib.Path('unused'),'_KOMIXI_SCAN_AUTHORITY':AUTH}
 n.update(kw)
 names=list(dict.fromkeys([*names,'_protected_scan','_effective_producer_settings']))
 mod=ast.Module(body=[ast.ImportFrom(module='__future__',names=[ast.alias(name='annotations')],level=0,lineno=1,col_offset=0)]+[node(x) for x in names],type_ignores=[])
 exec(compile(ast.fix_missing_locations(mod),str(SRC),'exec'),n);return n

class Tests(unittest.TestCase):
 def setUp(self):
  self.m=modules(komixi_audio_cache={'CacheBlocked':CacheBlocked,'validate_clip_refs':lambda *a:None})
  self.m.start();self.addCleanup(self.m.stop)
 def cfg(self):
  raw={'ayar':{'root_value':11},'yayincilar':[{'ad':'Hype','platform':'kick','kanal':'hype','ayar':{'custom':1,'_komixi_local_temp':False}},{'ad':'Other','platform':'kick','kanal':'other','ayar':{'custom':2}},{'ad':'Third','platform':'youtube','youtube_kanallari':[{'kanal_id':'fake','tanitici':'third'}]}]}
  g=functions(['ayar_yukle','_protected_producer_settings'])
  with modules(json_guvenli={'oku':lambda p:json.dumps(raw)}):
   return g,g['ayar_yukle'](pathlib.Path('synthetic'))
 def test_all_registered_effective_copies(self):
  g,old=self.cfg();cfg=g['_protected_producer_settings'](old,'scan')
  self.assertIs(cfg['ayar']['_komixi_local_temp'],True)
  self.assertEqual([x['ayar']['_komixi_local_temp'] for x in cfg['yayincilar']],[True]*3)
  self.assertEqual([x['ayar'].get('custom') for x in cfg['yayincilar']],[1,2,None])
  self.assertNotIn('_komixi_local_temp',old['ayar'])
  self.assertIs(old['yayincilar'][0]['ayar']['_komixi_local_temp'],False)
  self.assertNotIn('_komixi_local_temp',old['yayincilar'][1]['ayar'])
  self.assertIsNot(cfg['yayincilar'][0]['ayar'],cfg['ayar'])
 def test_hosted_recover_no_change_unknown_denied(self):
  g,old=self.cfg();f=g['_protected_producer_settings']
  self.assertIs(f(old,'hosted'),old);self.assertIs(f(old,'recover'),old)
  for route in ('legacy','',None):
   with self.assertRaises(CacheBlocked):f(old,route)
  with self.assertRaises(CacheBlocked):f({'ayar':{},'yayincilar':[{'ayar':None}]},'scan')
 def test_actual_ended_resolver_registered_and_unknown(self):
  g,old=self.cfg();cfg=g['_protected_producer_settings'](old,'scan')
  v={'canli':False,'kanal':'hype'}
  n=functions(['vod_hazirla','yayinci_bul'],klip_youtube=types.SimpleNamespace(video_id=lambda *a:None),
              vod_coz=lambda x:('uuid',None),kick_vod_bilgi=lambda *a:dict(v),vod_t0_ekle=lambda *a:None)
  _,effective=n['vod_hazirla']('synthetic',cfg)
  self.assertIs(effective['_komixi_local_temp'],True);self.assertEqual(effective['custom'],1)
  v['kanal']='unknown'
  _,effective=n['vod_hazirla']('synthetic',cfg)
  self.assertIs(effective['_komixi_local_temp'],True)
 def test_actual_live_effective_copy(self):
  g,old=self.cfg();cfg=g['_protected_producer_settings'](old,'scan')
  seen=[]
  def check(vod,s):
   seen.append(s);return False,None
  n=functions(['canli_komutu'],canli_vod=lambda *a:{'anahtar':'kick:synthetic','baslik':'fixture','oyun':'fixture'},oyun_suzgeci=check)
  n['canli_komutu'](cfg,pathlib.Path('unused'),gecersiz={'konusma':True,'_komixi_local_temp':False},kesici=lambda *a:self.fail('unexpected render'))
  self.assertEqual(len(seen),2);self.assertTrue(all(s['_komixi_local_temp'] is True and s['konusma'] is True for s in seen))
 def test_actual_render_claim_fail_closed_before_ffmpeg(self):
  g,old=self.cfg();cfg=g['_protected_producer_settings'](old,'scan')
  n=functions(['klip_kes'])
  called=[]
  def claim(*a):
   called.append(a);raise RuntimeError('fixture denial')
  with modules(klip_sosyal={'buyuk_ayar':lambda:{}},komixi_local_origin={'render_claim':claim,'LocalHold':RuntimeError},buyuk_model={'komixi_etkin_mi':lambda:True}):
   with self.assertRaises(CacheBlocked):n['klip_kes']({'platform':'kick'},{},pathlib.Path('fixture/cikti/hype/klip-01.mp4'),'no-ffmpeg','no-font',cfg['yayincilar'][0]['ayar'])
  self.assertEqual(len(called),1)
 def test_alternate_non_kick_and_big_mode_denied(self):
  g,old=self.cfg();cfg=g['_protected_producer_settings'](old,'scan')
  n=functions(['klip_kes'])
  for platform,enabled in [('youtube',True),('kick',False)]:
   with modules(klip_sosyal={'buyuk_ayar':lambda:{}},komixi_local_origin={'render_claim':lambda *a:self.fail('unexpected claim'),'LocalHold':RuntimeError},buyuk_model={'komixi_etkin_mi':lambda:enabled}):
    with self.assertRaises(CacheBlocked):n['klip_kes']({'platform':platform},{},pathlib.Path('fixture/cikti/hype/klip-01.mp4'),'no-ffmpeg','no-font',cfg['yayincilar'][0]['ayar'])
 def test_old_root_only_assignment_reproduces_registered_bypass(self):
  _,cfg=self.cfg()
  cfg['ayar']={**cfg['ayar'],'_komixi_local_temp':True}
  v={'canli':False,'kanal':'other'}
  n=functions(['vod_hazirla','yayinci_bul'],klip_youtube=types.SimpleNamespace(video_id=lambda *a:None),
              vod_coz=lambda x:('uuid',None),kick_vod_bilgi=lambda *a:dict(v),vod_t0_ekle=lambda *a:None)
  _,effective=n['vod_hazirla']('synthetic',cfg)
  self.assertIs(cfg['ayar']['_komixi_local_temp'],True)
  self.assertNotIn('_komixi_local_temp',effective)

 def test_post_merge_override_and_hosted_injection(self):
  g,old=self.cfg();cfg=g['_protected_producer_settings'](old,'scan')
  f=g['_effective_producer_settings']
  for marker in (True,False,None):
   raw={'custom':9,'_komixi_local_temp':marker}
   out=f(cfg,raw,'kick')
   self.assertIs(out['_komixi_local_temp'],True);self.assertEqual(out['custom'],9)
  ordinary={'custom':9}
  self.assertIs(f(old,ordinary,'kick'),ordinary)
  with self.assertRaises(CacheBlocked):f(old,{'_komixi_local_temp':True},'kick')
  with self.assertRaises(CacheBlocked):f(cfg,{'_komixi_local_temp':False},'youtube')
  # A JSON-style forged string cannot equal the in-memory authority object.
  forged={**old,'_komixi_producer_authority':'scan'}
  with self.assertRaises(CacheBlocked):f(forged,{'_komixi_local_temp':True},'kick')
 def test_actual_analysis_postmerge_cannot_clear_marker(self):
  g,old=self.cfg();cfg=g['_protected_producer_settings'](old,'scan')
  seen=[]
  def game(v,a):seen.append(a);return False,None
  n=functions(['analiz_komutu'],vod_hazirla=lambda *a:({'platform':'kick','kategoriler':[],'baslik':'fixture'},{'custom':3,'_komixi_local_temp':False}),oyun_suzgeci=game)
  with self.assertRaises(KlipHatasi):n['analiz_komutu']('fixture',pathlib.Path('unused'),cfg,{'_komixi_local_temp':False})
  self.assertEqual(len(seen),1);self.assertIs(seen[0]['_komixi_local_temp'],True)
 def test_authenticated_youtube_rejected_before_metadata(self):
  g,old=self.cfg();cfg=g['_protected_producer_settings'](old,'scan')
  n=functions(['vod_hazirla'],klip_youtube=types.SimpleNamespace(video_id=lambda x:'fixture',bilgi=lambda *a:self.fail('unexpected metadata')))
  with self.assertRaises(CacheBlocked):n['vod_hazirla']('synthetic',cfg)
 def test_main_exact_route_order_and_no_manual_trigger(self):
  m=node('main');text=ast.unparse(m)
  self.assertIn("if a.komut in ('otomatik', 'canli') and (not getattr(a, 'kuru', False)):",text)
  self.assertLess(text.index('route = _lo.automatic_route'),text.index('ayar = _protected_producer_settings(ayar, route)'))
  self.assertLess(text.index('ayar = _protected_producer_settings(ayar, route)'),text.index("if route == 'recover':"))
  self.assertLess(text.index("if route == 'recover':"),text.index("if route == 'scan':"))
if __name__=='__main__':unittest.main(verbosity=2)
