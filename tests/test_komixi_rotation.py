import json, pathlib, sys, types
from unittest import mock
import pytest
import klip_otomatik as ko
NEWEST=ko.en_yeni_once  # shared guarded fixture replaces it for legacy tests

AD=['a','b','c','d','e','f','g']
ROWS=[{'yayinci':a,'anahtar':'vod-'+a,'oyun':c} for a,c in zip(AD,['CS2','CS2','Just Chatting','GTA RP','Party','IRL','Rust'])]

def test_fair_rotation_never_starves_and_ignores_unknown(tmp_path):
    p=tmp_path/'order.json'; seen=[]
    for _ in range(3):
        sel=ko.cesitli_sec(AD,ROWS+[{'yayinci':'new-unapproved','anahtar':'bad'}],azami=3,yol=p)
        assert len(sel)==len(set(sel))==3
        for a in sel: ko.sira_yaz(a,p)
        seen.extend(sel)
    assert set(seen[:7])==set(AD)

def test_category_preference_first_round(tmp_path):
    assert ko.cesitli_sec(AD,ROWS,azami=3,yol=tmp_path/'order')==['a','c','d']

def test_empty_metadata_and_duplicate(tmp_path):
    assert ko.cesitli_sec(AD,[],yol=tmp_path/'o')==[]
    assert ko.cesitli_sec(AD,[ROWS[0],ROWS[0]],yol=tmp_path/'o')==['a']

def test_runtime_metadata_path_and_bounded_fallback(tmp_path,monkeypatch):
    monkeypatch.setattr(ko,"en_yeni_once",NEWEST)
    monkeypatch.setattr(ko,'CALISMA',tmp_path)
    log=mock.Mock()
    with mock.patch.object(ko.subprocess,'run',return_value=types.SimpleNamespace(returncode=0,stdout=json.dumps({'yeni':ROWS}))) as run:
        assert ko.en_yeni_once(AD,log,cesitli=True,azami=2)==['a','c']
        assert ko.en_yeni_once(AD,log)==AD
        assert run.call_count==2
    with mock.patch.object(ko.subprocess,'run',side_effect=OSError('fixture')):
        assert ko.en_yeni_once(AD,log,cesitli=True,azami=2)==['a','b']

def test_positive_local_quota_only():
    import buyuk_model as bm, klip_gozetim as kg
    with mock.patch.object(bm,'veri_dizini',return_value=pathlib.Path('unused')),mock.patch.object(kg,'_neon_donusu',return_value=123),mock.patch.object(bm,'claude_devralabilir',return_value=False):
        assert ko.tarama_kota_engeli()
    with mock.patch.object(bm,'veri_dizini',return_value=pathlib.Path('unused')),mock.patch.object(kg,'_neon_donusu',return_value=None),mock.patch.object(bm,'claude_devralabilir',return_value=False):
        assert not ko.tarama_kota_engeli()
    with mock.patch.object(bm,'veri_dizini',side_effect=OSError('fixture')):
        assert not ko.tarama_kota_engeli()

def test_opt_in_and_never_more_than_three():
    assert ko.cesitlilik_ayar({})==0
    assert ko.cesitlilik_ayar({'buyuk_model':{'yayinci_cesitlilik':True,'yayinci_tur_azami':99}})==3

def test_metric_does_not_call_intent_or_legacy_verified():
    m={'ogeler':{'x':{'tur':'klip','yayinci':'a','onay':{'otomatik':True,'gizli':True}},'y':{'tur':'klip','yayinci':'a'}}}
    l={'x':{'id':'x','durum':'tamam','gizli':True,'kimlik':'id','medya_sha256':'sha','onay_nesil':1},'y':{'id':'y','durum':'niyet','gizli':True}}
    a=ko.cesitli_olcum(m,l,kalite_gecerli=lambda x:True); assert a['a']['kalite']=={'x','y'} and a['a']['kuyruk']=={'x'} and not a['a']['dogrulanmis_gizli']
    l['x']['temizlik_kaniti']={'source':'youtube.videos.list','privacy':'private','upload_status':'processed','video_id':'id','media_sha256':'sha','generation':1}
    assert ko.cesitli_olcum(m,l,kalite_gecerli=lambda x:True)['a']['dogrulanmis_gizli']=={'x'}

@pytest.mark.parametrize("capacity,quota,expected",[(2,False,['a','c']),(0,False,[]),(6,True,[])])
def test_actual_main_fixed_slots_keeps_private_tail(tmp_path,monkeypatch,capacity,quota,expected):
    import contextlib
    import klip_sosyal as ks, klip_gozetim as kg
    monkeypatch.setattr(ko,"en_yeni_once",NEWEST)
    cfg={"buyuk_model":{"komixi_etkin":True,"yayinci_cesitlilik":True,"yayinci_tur_azami":3}}
    monkeypatch.setattr(ks,"buyuk_ayar",lambda:cfg)
    monkeypatch.setattr(ko,"GUNLUK",tmp_path/"logs");monkeypatch.setattr(ko,"CALISMA",tmp_path/"work")
    monkeypatch.setattr(ko,"yayincilar",lambda:AD)
    monkeypatch.setattr(ko,"kapasite_kalan",lambda baseline:capacity)
    monkeypatch.setattr(ko,"tarama_kota_engeli",lambda:quota)
    monkeypatch.setattr(ko,"kalite_ozeti",lambda:"fixture")
    monkeypatch.setattr(ko,"panel_hazir_adimi",lambda *a:{})
    monkeypatch.setattr(ko.uyanik_tut,"uyanik",lambda *a,**kw:contextlib.nullcontext())
    monkeypatch.setattr(ko,"gorev_bekcisi",lambda *a:None)
    monkeypatch.setattr(ko.kk,"GunlukSirasi",lambda *a:contextlib.nullcontext())
    monkeypatch.setattr(ko.kk,"oncelige_yol_ver",lambda *a:None)
    for n in ("nobet_bildir","butce_gunlugu","tur_sonu"):monkeypatch.setattr(kg,n,lambda *a,**kw:None)
    scanned=[];tail=[]
    monkeypatch.setattr(ko,"yayinci_calistir",lambda ad,log,**kw:scanned.append((ad,kw['en_cok'])) or 0)
    monkeypatch.setattr(ko,"canli_klip_var",lambda *a:False)
    monkeypatch.setattr(ko,"gizli_yukle",lambda *a,**kw:tail.append(bool(kw.get('ara'))) or False)
    def proc(cmd,**kw):return types.SimpleNamespace(returncode=0,stdout='a'*40 if cmd[0]=='git' else json.dumps({'yeni':ROWS}))
    monkeypatch.setattr(ko.subprocess,"run",proc)
    assert ko.main([])==0
    assert scanned==[(ad,'1') for ad in expected]
    assert tail==[False]
