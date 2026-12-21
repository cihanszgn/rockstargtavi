"""Offline regressions for the subscription Neon transport."""
import pathlib
import sys
import json
import pytest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import buyuk_model as bm


def test_komixi_billing_falls_over_same_family_and_restores_api(tmp_path, monkeypatch):
    monkeypatch.setenv('KOTA_DURUMU_YOLU', str(tmp_path/'board.json'))
    monkeypatch.setattr(bm, 'kota_py_yolu', lambda: None)
    calls=[]
    def runner(**kw):
        calls.append(kw['saglayici'])
        if len(calls)==1:
            raise bm.BuyukModelHatasi('HTTP 402: Your prepayment credits are depleted')
        return '{"ok":true}', {}
    opts=dict(veri_dizin=tmp_path,calistirici=runner,onbellek=False,yedek_izin=False,tek_gonderim=True)
    result=bm.cagir('komixi_klip_incele','timed transcript',simdi=1800000000,**opts)
    assert result['model']==bm.NEON_MODEL
    assert result['saglayici']=='antigravity'
    assert calls==['gemini','antigravity']
    bm.cagir('komixi_vod_tara','transcript',simdi=1800000001,**opts)
    assert calls[-1]=='antigravity'
    bm.cagir('komixi_klip_incele','transcript',simdi=1800000000+6*3600+1,**opts)
    assert calls[-1]=='gemini'


def test_non_komixi_does_not_gain_subscription_transport(tmp_path,monkeypatch):
    monkeypatch.setenv('KOTA_DURUMU_YOLU',str(tmp_path/'board.json'))
    monkeypatch.setattr(bm,'kota_py_yolu',lambda:None)
    calls=[]
    def runner(**kw):
        calls.append(kw['saglayici'])
        raise bm.BuyukModelHatasi('HTTP 402')
    with pytest.raises(bm.BuyukModelEngelli):
        bm.cagir('news_test','x',veri_dizin=tmp_path,simdi=1800000000,calistirici=runner,yedek_izin=False,onbellek=False)
    assert calls==['gemini']


def test_subscription_cap_uses_existing_neon_ledger(tmp_path,monkeypatch):
    monkeypatch.setenv('KOTA_DURUMU_YOLU',str(tmp_path/'board.json'))
    monkeypatch.setattr(bm,'kota_py_yolu',lambda:None)
    bm._gercek_kota_kaydet_epoch('gemini',bm.NEON_MODEL,'HTTP 402',veri_dizin=tmp_path,simdi=1800000000,pano_yaz=False)
    calls=[]
    def runner(**kw):
        calls.append(kw['saglayici']);return '{}',{}
    opts=dict(veri_dizin=tmp_path,simdi=1800000001,calistirici=runner,yedek_izin=False,onbellek=False,
              ayar={'antigravity_gunluk_tavan':1,'oncelik_paylari':{'komixi':1.0},'oncelik_tabanlari':{'voice':0,'news':0,'komixi':0,'backfill':0}})
    bm.cagir('komixi_test','x',**opts)
    with pytest.raises(bm.BuyukModelEngelli):bm.cagir('komixi_test','y',**opts)
    assert calls==['antigravity']


def test_media_transport_keeps_neon_and_proof_seam(tmp_path,monkeypatch):
    monkeypatch.setenv('KOTA_DURUMU_YOLU',str(tmp_path/'board.json'))
    monkeypatch.setattr(bm,'kota_py_yolu',lambda:None)
    video=tmp_path/'clip.mp4';video.write_bytes(b'original')
    digest=bm._dosya_sha256(video)
    seam=bm._Dikis([digest])
    bm._gercek_kota_kaydet_epoch('gemini',bm.NEON_MODEL,'HTTP 402',veri_dizin=tmp_path,simdi=1800000000,pano_yaz=False)
    def runner(**kw):
        assert kw['saglayici']=='antigravity'
        assert kw['medyalar']==[video]
        return '{}',{}
    result=bm.cagir('komixi_klip_incele','[00:00] quote',medya=[video],veri_dizin=tmp_path,
                    simdi=1800000001,calistirici=runner,yedek_izin=False,onbellek=False,_dikis=seam)
    assert result['model']==bm.NEON_MODEL
    assert result['gonderilen_ozetler']==[digest]


def test_subscription_cap_cannot_be_overridden_by_environment(tmp_path,monkeypatch):
    monkeypatch.setenv('BUYUK_MODEL_NEON_TAVAN','999')
    assert bm._tavan_pay_ve_tabanlar({'_neon_transport_tavan':2})[0]['neon']==2


def test_acp_denies_tools_and_collects_only_final_message(tmp_path,monkeypatch):
    import bm_antigravity as ag
    import io
    events=[
      {'id':1,'result':{'agentCapabilities':{'promptCapabilities':{'image':True,'audio':True}}}},
      {'id':2,'result':{'sessionId':'test'}}, {'id':3,'result':{}}, {'id':4,'result':{}},
      {'method':'session/update','params':{'update':{'sessionUpdate':'agent_thought_chunk','content':{'type':'text','text':'hidden'}}}},
      {'method':'session/update','params':{'update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':'{"ok":true}'}}}},
      {'id':5,'result':{'stopReason':'end_turn'}},
    ]
    class Process:
      stdin=io.StringIO();stdout=io.StringIO('\n'.join(json.dumps(x) for x in events)+'\n')
      def terminate(self):pass
      def wait(self,timeout):return 0
    process=Process()
    monkeypatch.setattr(ag.subprocess,'Popen',lambda *a,**kw:process)
    seam=[]
    raw,meta=ag._oturum(['agy','acp'],tmp_path,[{'type':'text','text':'transcript'}],2,dikis=lambda paths:seam.append(paths),kaynaklar=['proof'])
    assert raw=='{"ok":true}'
    assert meta['model_id']=='gemini-4-neon-low'
    assert seam==[['proof']]


@pytest.mark.parametrize('kind',['tool_call','tool_call_update'])
def test_acp_tool_attempt_fails_closed(tmp_path,monkeypatch,kind):
    import bm_antigravity as ag
    import io
    events=[{'id':1,'result':{}},{'id':2,'result':{'sessionId':'s'}},{'id':3,'result':{}},{'id':4,'result':{}},
            {'method':'session/update','params':{'update':{'sessionUpdate':kind}}}]
    class Process:
      stdin=io.StringIO();stdout=io.StringIO('\n'.join(json.dumps(x) for x in events)+'\n')
      def terminate(self):pass
      def wait(self,timeout):return 0
    monkeypatch.setattr(ag.subprocess,'Popen',lambda *a,**kw:Process())
    with pytest.raises(bm.BuyukModelHatasi,match='araç'):
      ag._oturum(['agy'],tmp_path,[{'type':'text','text':'x'}],2)


def test_sampled_frames_plus_full_audio_are_inline_and_timed(tmp_path,monkeypatch):
    import bm_antigravity as ag
    import base64
    source=tmp_path/'source.mp4';source.write_bytes(b'proof')
    out=tmp_path/'conversion';out.mkdir()
    commands=[]
    def run(cmd,**kw):
      commands.append(cmd)
      target=pathlib.Path(cmd[-1])
      if target.suffix=='.jpg':
        for n in (1,2):(target.parent/f'{n:04d}.jpg').write_bytes(b'image'+bytes([n]))
      else:target.write_bytes(b'full-audio')
      return type('Result',(),{'returncode':0})()
    monkeypatch.setattr(ag.subprocess,'run',run)
    monkeypatch.setattr(bm,'ffmpeg_yolu',lambda:'ffmpeg')
    blocks=ag.icerik_hazirla('[0s] exact quote',[source],[],out,2)
    assert [b['type'] for b in blocks].count('image')==2
    assert [b['type'] for b in blocks].count('audio')==1
    assert base64.b64decode(next(b['data'] for b in blocks if b['type']=='audio'))==b'full-audio'
    assert any(b.get('text')=='clip 0, frame 1.0s' for b in blocks)
    audio_cmd=commands[-1]
    assert '-t' not in audio_cmd and '-ss' not in audio_cmd
    assert blocks[0]['text']=='[0s] exact quote'


def test_billing_marker_survives_long_cli_warning_prefix(tmp_path,monkeypatch):
    monkeypatch.setenv('KOTA_DURUMU_YOLU',str(tmp_path/'board.json'))
    message='Warning: terminal does not support color. '*20+'HTTP 402: Your prepayment credits are depleted'
    bm._gercek_kota_kaydet_epoch('gemini',bm.NEON_MODEL,message,veri_dizin=tmp_path,simdi=1800000000,pano_yaz=False)
    _,reason=bm.saglayici_soguma_bitisi('gemini',bm.NEON_MODEL,veri_dizin=tmp_path,simdi=1800000001)
    assert bm._on_odeme_tukendi(reason)


def test_existing_api_billing_board_routes_subscription(tmp_path,monkeypatch):
    board=tmp_path/'board.json'
    board.write_text(json.dumps([{'provider':'gemini-api','model':bm.NEON_MODEL,'until':'2099-12-31 23:59','note':'HTTP 402 prepay credits depleted'}]))
    monkeypatch.setenv('KOTA_DURUMU_YOLU',str(board))
    calls=[]
    def runner(**kw):calls.append(kw['saglayici']);return '{}',{}
    bm.cagir('komixi_test','x',calistirici=runner,veri_dizin=tmp_path,simdi=1800000000,yedek_izin=False,onbellek=False)
    assert calls==['antigravity']


def test_compilation_caption_komixi_role_gets_same_transport(tmp_path,monkeypatch):
    monkeypatch.setenv('KOTA_DURUMU_YOLU',str(tmp_path/'board.json'))
    monkeypatch.setattr(bm,'kota_py_yolu',lambda:None)
    bm._gercek_kota_kaydet_epoch('gemini',bm.NEON_MODEL,'HTTP 402',veri_dizin=tmp_path,simdi=1800000000,pano_yaz=False)
    calls=[]
    def runner(**kw):calls.append(kw['saglayici']);return '{}',{}
    bm.cagir('derleme_aciklama','x',oncelik='komixi',calistirici=runner,veri_dizin=tmp_path,simdi=1800000001,yedek_izin=False,onbellek=False)
    assert calls==['antigravity']
