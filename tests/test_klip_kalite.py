"""Görünürlük, bağımsız alıntı jürisi ve İstanbul günlük toplam sınırı."""
import json
import pathlib
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock
import numpy as np
import pytest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import klip_gorunurluk as kg
import klip_juri as kj
import klip_sosyal as ks
import klip_yayin as ky
import sosyal_yayinla as sy


def paket():
    return {'klip_baslangic_sn': 100, 'klip_bitis_sn': 130, 'dokum_metni': 'Türkiye doğsun diye dua ettim Sonuç Kongo çıktı',
            'dokum_cumleleri': [{'bas': 100, 'bit': 102, 'metin': 'Türkiye doğsun diye dua ettim'},
                               {'bas': 110, 'bit': 112, 'metin': 'Sonuç Kongo çıktı'}]}


def oy(model='opencode/deepseek-v4.1-flash-free', **ek):
    return {'model': model, 'puan': 8, 'alinti': 'Sonuç Kongo çıktı', 'espri_sn': 110,
            'kurulum_alintisi': 'Türkiye doğsun diye dua ettim', 'kurulum_sn': 100, **ek}


@pytest.mark.parametrize('yuzlu,alan,onay', [(8,.02,True),(7,.02,False),(10,.009,False),(8,.01,True)])
def test_klip_son_kare_esikleri(yuzlu, alan, onay):
    # Eşikler bütün son tuvale göredir: panel bölgesine oranlı yüz, panelin tuval payıyla ölçeklenir.
    frames=[np.zeros((192,108,3), dtype=np.uint8)]*10
    plan={'kamera_plani': {'duzen': 'kamera'}}
    x0,y0,x1,y1=kg.bolge(plan,192,108); pay=(x1-x0)*(y1-y0)/(192*108)
    detector=lambda frames: [[(.5,.5,.2,alan/.2/pay,.95)]]*yuzlu+[[]]*(10-yuzlu)
    assert kg.kareleri_denetle(frames, plan, detector)['onay'] is onay


def test_klip_kamera_yalniz_son_panel():
    kare=np.zeros((1920,1080,3), dtype=np.uint8)
    kare[1030:1450] = 255
    def detector(frames):
        assert frames[0].shape[:2] == (420,1080)
        assert frames[0].min() == 255
        return [[(.5,.5,.3,.3,.99)]]
    assert kg.kareleri_denetle([kare], {'kamera_plani': {'duzen':'kamera'}}, detector)['onay']


def test_klip_bozuk_mp4_kapali(tmp_path):
    f=tmp_path/'x.mp4'; f.write_bytes(b'bozuk')
    assert kg.denetle(f,{})['neden'] == 'yayinci_gorunmuyor'


@pytest.mark.parametrize('degisiklik,neden', [({'alinti':'ben aslında hiç söylemedim'},'alinti_dokumde_yok'),
    ({'espri_sn':130},'zaman_kesit_disinda'),({'espri_sn':105},'alinti_dokumde_yok'),
    ({'kurulum_sn':110,'kurulum_alintisi':'Sonuç Kongo çıktı'},'kurulum_ilk_uc_saniyede_degil'),
    ({'puan':True},'gecersiz_puan'),({'puan':float('nan')},'gecersiz_puan')])
def test_klip_hayali_oy_reddi(degisiklik,neden):
    p=paket(); result=kj.oy_dogrula(oy(**degisiklik),p['dokum_cumleleri'],100,130)
    assert not result['onay']
    assert result['neden'] == neden


def test_klip_fuzzy_normalize():
    assert kj.benzerlik('SONUC KONGO CIKTI!', 'Sonuç Kongo çıktı') == 1
    assert kj.benzerlik('Sonuç Kongo çıktıı','Sonuç Kongo çıktı') >= .85
    assert kj.benzerlik('Burada bambaşka cümle var','Sonuç Kongo çıktı') < .85


def test_klip_iki_farkli_aile_sart():
    p=paket()
    assert not kj.sonuc_uret([oy(),oy('opencode/deepseek-diger')],p)['onay']
    assert not kj.sonuc_uret([oy(puan=3),oy('nvidia/nemotron',puan=2)],p)['onay']  # medyan 2.5 < 4
    assert not kj.sonuc_uret([oy(),oy('nvidia/nemotron',puan=6)],p,esik=7.5)['onay']  # medyan 7 < ayardaki eşik
    assert not kj.sonuc_uret([oy('nvidia/meta/llama-5'),oy('nvidia/nemotron')],p)['onay']  # onaysız aile oy kullanamaz
    assert not kj.sonuc_uret([oy('codex/gpt-6.2-sol'),oy('nvidia/nemotron')],p)['onay']  # yasak model
    assert kj.sonuc_uret([oy(),oy('nvidia/nemotron')],p)['onay']
    p['juri']=kj.sonuc_uret([oy(),oy('nvidia/nemotron')],p)
    assert kj.gecerli(p)
    p['klip_bitis_sn']=105
    assert not kj.gecerli(p)


def test_klip_juri_kota_hemen_soguturur_zaman_asimi_uc_kezde(tmp_path):
    health=tmp_path/'h.json'
    specs=[{'ad':'opencode/deepseek-v4.1-flash-free','tur':'opencode'},{'ad':'nvidia/nemotron','tur':'nvidia'}]
    def call(spec,prompt):
        if 'deepseek' in spec['ad']: raise subprocess.TimeoutExpired('model',180)
        return 'Free usage limit reached'
    real=kj.saglik_yaz
    with mock.patch.object(kj,'saglik_yaz',side_effect=lambda m,ok,hata='':real(m,ok,hata,health)),mock.patch.object(kj,'saglik_oku',return_value={}):
        assert not kj.denetle(paket(),cagir=call,specs=specs)['onay']
    data=json.loads(health.read_text(encoding='utf-8'))
    assert data['nvidia/nemotron']['bekle_bitis']>data['nvidia/nemotron']['son_deneme']      # kota: hemen soğur
    d=data['opencode/deepseek-v4.1-flash-free']
    assert d['sonuc']=='timeout' and d['bekle_bitis']==0                                      # tek zaman aşımı soğutmaz
    for _ in range(2): real('opencode/deepseek-v4.1-flash-free',False,'180 sn zaman aşımı',health)
    data=json.loads(health.read_text(encoding='utf-8'))
    assert data['opencode/deepseek-v4.1-flash-free']['bekle_bitis']>0                         # art arda 3 altyapı arızası
    assert kj.sirala(specs,data)==[]


def test_klip_juri_icerik_reddi_soguturmaz(tmp_path):
    health=tmp_path/'h.json'
    for _ in range(5): kj.saglik_yaz('nvidia/nemotron',False,'JSONDecodeError: Expecting value',health)
    kj.saglik_yaz('nvidia/nemotron',False,'OpenCode çıktısı token sınırında kesildi',health)
    d=json.loads(health.read_text(encoding='utf-8'))['nvidia/nemotron']
    assert d['bekle_bitis']==0 and d['ust_uste_altyapi']==0


def test_klip_juri_opencode_kotasi_alti_saat_soguturur(tmp_path):
    health=tmp_path/'h.json'
    kj.saglik_yaz('opencode/deepseek-v4.1-flash-free',False,'429 retry-after 25000',health)
    d=json.loads(health.read_text(encoding='utf-8'))['opencode/deepseek-v4.1-flash-free']
    assert d['bekle_bitis']-d['son_deneme']>=6*3600-1


def test_klip_juri_gecici_5xx_bir_kez_yeniden_denenir(tmp_path):
    specs=[{'ad':'nvidia/nemotron','tur':'nvidia'},{'ad':'opencode/deepseek-v4.1-flash-free','tur':'opencode'}]
    cevap=json.dumps({'puan':8,'alinti':'Sonuç Kongo çıktı','espri_sn':110,'kurulum_alintisi':'Türkiye doğsun diye dua ettim','kurulum_sn':100})
    cagrilar=[]
    def call(spec,prompt):
        cagrilar.append(spec['ad'])
        if spec['ad']=='nvidia/nemotron' and cagrilar.count(spec['ad'])==1: raise RuntimeError('HTTP 503 service unavailable')
        return cevap
    with mock.patch.object(kj,'saglik_yaz'),mock.patch.object(kj,'saglik_oku',return_value={}):
        sonuc=kj.denetle(paket(),cagir=call,specs=specs)
    assert sonuc['onay'] and cagrilar.count('nvidia/nemotron')==2
    assert {o['aile'] for o in sonuc['oylar']}=={'nemotron','deepseek'}


def test_klip_juri_tek_aile_ag_cagirmaz_ve_nedeni_yazar():
    with mock.patch.object(kj,'saglik_oku',return_value={}):
        call=mock.Mock()
        specs=[{'ad':'nvidia/nvidia/nemotron-3-ultra-550b-a55b','tur':'nvidia'},{'ad':'nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b','tur':'nvidia'}]
        sonuc=kj.denetle(paket(),cagir=call,specs=specs)
        assert not sonuc['onay'] and sonuc['gecici'] and 'nemotron' in sonuc['hata']
        call.assert_not_called()


def test_klip_juri_eksik_aile_ag_cagirmaz():
    with mock.patch.object(kj,'saglik_oku',return_value={}):
        call=mock.Mock()
        sonuc=kj.denetle(paket(),cagir=call,specs=[{'ad':'nvidia/stepfun-ai/step-5-preview','tur':'nvidia'}])
        assert not sonuc['onay'] and sonuc['gecici']
        call.assert_not_called()


def test_klip_saglik_son_basariya_gore():
    specs=[{'ad':'opencode/deepseek-v4.1-flash-free','tur':'opencode'},{'ad':'nvidia/nemotron','tur':'nvidia'}]
    assert kj.sirala(specs,{'nvidia/nemotron':{'son_basarili':5}})[0]['ad']=='nvidia/nemotron'
    assert kj.sirala(specs,{'opencode/deepseek-v4.1-flash-free':{'son_basarili':8}})[0]['ad']=='opencode/deepseek-v4.1-flash-free'


def test_klip_istanbul_gun_ve_ortak_sinir():
    assert sy.komixi_gun('2026-12-04T22:01:00Z') == '2026-12-05'
    records={f'k{i}|klip|youtube|short':{'hesap':'klip','sosyal_tur':'klip','durum':'tamam',
               'niyet_zamani':t,'gizli':i==0} for i,t in enumerate(['2026-12-04T22:01:00Z','2026-12-05T10:00:00Z'])}
    assert sy.komixi_bugunku_sayi(records,'2026-12-05')==2
    assert sy.komixi_bugunku_sayi(records,'2026-12-04')==0


def test_klip_eski_onay_sosyal_kapidan_gecemez():
    assert not ks.kalite_gecerli({'tur':'klip','onay':{'ozet':'eski'}})


def test_klip_gorunurluk_reddi_onayi_siler():
    o={'id':'x','goreli':'x.json'};m={'ogeler':{'x':{'onay':{'ozet':'x'}}}}
    ky.kalite_reddi(o,m,{'onay':False,'neden':'yayinci_gorunmuyor'},otomatik=True)
    assert 'onay' not in m['ogeler']['x']
    assert m['ogeler']['x']['otomatik_red']['neden']=='yayinci_gorunmuyor'
    ky.kalite_reddi(o,m,{'onay':False,'neden':'juri_yetersiz','juri':{'gecici':True}},otomatik=True)
    assert m['ogeler']['x']['otomatik_red']['gecici']


def test_klip_onay_yolu_son_video_reddini_kaydeder(tmp_path):
    o = {'id':'x', 'tur':'klip', 'goreli':'x.json', 'paket':paket(), 'mp4':tmp_path/'x.mp4',
         'metin':{'baslik':'Temiz başlık', 'aciklama':'Kaynak', 'etiketler':[]}}
    m = {'ogeler':{}}
    with mock.patch.object(kg,'denetle',return_value={'onay':False,'neden':'yayinci_gorunmuyor'}), \
         mock.patch.object(kj,'denetle') as jury:
        with pytest.raises(ky.Hata,match='yayinci_gorunmuyor'):
            ky.onayla_bir(o,[o],m,None,{},otomatik=True)
    jury.assert_not_called()
    assert 'onay' not in m['ogeler']['x']
    assert m['ogeler']['x']['otomatik_red']['neden']=='yayinci_gorunmuyor'


def test_klip_yukleme_ikinci_kapi_scp_oncesi_durdurur(tmp_path):
    metin={'baslik':'Temiz başlık','aciklama':'Kaynak','etiketler':[]}
    o={'id':'x','tur':'klip','goreli':'x.json','paket':paket(),'mp4':tmp_path/'x.mp4',
       'json':tmp_path/'x.json','metin':metin}
    m={'ogeler':{'x':{'tur':'klip','onay':{'ozet':'eski','zaman':'2026-12-05T10:00:00Z',
                                       'metin_ozeti':ks.metin_ozeti(metin)},'metin':metin}}}
    args=SimpleNamespace(manifest=str(tmp_path/'m.json'),hedef=None,idler=[],kuru=False)
    with mock.patch.object(ky,'tara',return_value=[o]),mock.patch.object(ks,'yukle',return_value=m), \
         mock.patch.object(ks,'kaydet'),mock.patch.object(ky,'ozet_onay',return_value='eski'), \
         mock.patch.object(ky,'ayar_oku',return_value={}), \
         mock.patch.object(kg,'denetle',return_value={'onay':False,'neden':'yayinci_gorunmuyor'}) as gate, \
         mock.patch.object(ky,'scp_yukle') as upload:
        assert ky.komut_yukle(args)==1
    gate.assert_called_once()
    upload.assert_not_called()
    assert 'onay' not in m['ogeler']['x']
    assert m['ogeler']['x']['otomatik_red']['neden']=='yayinci_gorunmuyor'
