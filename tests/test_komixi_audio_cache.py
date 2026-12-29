import pathlib,sys,wave,types,os,hashlib,json
from unittest import mock
import pytest
import komixi_audio_cache as ac
import klip_konusma as k
import yayin_klip as yk
NAME='a'*20+'.wav'
def wav(p,seconds=3):
 p.parent.mkdir(parents=True,exist_ok=True)
 with wave.open(str(p),'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000);f.writeframes(b'\0\0'*(16000*seconds))
@pytest.fixture
def setup(tmp_path):
 work=tmp_path/'C-work'; work.mkdir();folder=work/'dokum'/'kick-a';folder.mkdir(parents=True);root=tmp_path/'D-audio'
 def policy(**kw):return ac.Policy(work,root,tmp_path/'C-drive',tmp_path/'D-drive',reserve_c=1,reserve_d=2,max_job=20*ac.MIB,max_total=30*ac.MIB,max_temp=4*ac.MIB,disk_usage=lambda p:types.SimpleNamespace(free=200*ac.MIB),**kw)
 return work,folder,root,policy

def test_legacy_readonly_no_d_created(setup):
 work,folder,root,policy=setup;p=folder/'ses'/NAME;wav(p);before=p.read_bytes();assert policy().path(folder,NAME,3)==(p,None);assert p.read_bytes()==before and not root.exists()

def test_new_d_path_and_replay_no_c(setup):
 work,folder,root,policy=setup;p,b=policy().path(folder,NAME,3);assert root in p.parents and b is not None;assert not (folder/'ses'/NAME).exists();wav(p);b.complete(p);assert policy().path(folder,NAME,3)==(p,None)

def test_duplicate_key_holds_both(setup):
 _,folder,root,policy=setup;p,_=policy().path(folder,NAME,3);wav(p);old=folder/'ses'/NAME;wav(old)
 with pytest.raises(ac.CacheBlocked,match='duplicate'):policy().path(folder,NAME,3)
 assert p.exists() and old.exists()

def test_partial_legacy_does_not_become_complete(setup):
 _,folder,root,policy=setup;part=folder/'ses'/NAME.replace('.wav','.delikli.wav');wav(part);p,b=policy().path(folder,NAME,3);assert b and root in p.parents and part.exists()

def test_unknown_existing_d_root_denied(setup):
 _,folder,root,policy=setup;root.mkdir();(root/'unrelated').write_bytes(b'x')
 with pytest.raises(ac.CacheBlocked,match='ownership'):policy().path(folder,NAME,3)
 assert (root/'unrelated').read_bytes()==b'x'

def test_full_or_missing_d_no_c_write(setup):
 work,folder,root,_=setup
 for disk in (lambda p:types.SimpleNamespace(free=0),mock.Mock(side_effect=OSError('offline'))):
  pol=ac.Policy(work,root,work,root,disk_usage=disk)
  with pytest.raises(ac.CacheBlocked):pol.path(folder,NAME,3)
 assert not (folder/'ses'/NAME).exists() and not root.exists()

def test_legacy_hit_when_d_unavailable(setup):
 work,folder,root,_=setup;old=folder/'ses'/NAME;wav(old);pol=ac.Policy(work,root,work,root,disk_usage=mock.Mock(side_effect=OSError('offline')));assert pol.path(folder,NAME,3)==(old,None)

def test_global_and_job_cap(setup):
 work,folder,root,policy=setup;p,_=policy().path(folder,NAME,3);wav(p)
 for job,total in [(100,30*ac.MIB),(20*ac.MIB,100)]:
  pol=ac.Policy(work,root,work,root,max_job=job,max_total=total,reserve_c=1,reserve_d=2,disk_usage=lambda p:types.SimpleNamespace(free=200*ac.MIB))
  with pytest.raises(ac.CacheBlocked,match='budget'):pol.path(folder,'b'*20+'.wav',3)

def test_d_reserve_exact_default():assert ac.RESERVE_C>=25*ac.GIB and ac.RESERVE_D>=40*ac.GIB and ac.MAX_JOB<=12*ac.GIB and ac.MAX_TOUR<=12*ac.GIB

def test_hls_temp_on_d_and_no_network(setup):
 _,folder,root,policy=setup;target,budget=policy().path(folder,NAME,3);seen=[]
 def seg(url,p,**kw):
  assert root in p.parents and kw['max_bytes']>0 and kw['budget'] is budget; p.write_bytes(b'x');seen.append(p.parent)
 def group(ff,rows,bas,td,**kw):
  assert root in td.parents and kw['budget'] is budget;return b'\0\0'*(16000*3),None
 source={'bolumler':[{'bas':0,'bit':3,'sure':3,'kesinti':False,'url':'https://example.invalid/test.ts'}]}
 with mock.patch.object(k,'dilim_indir',seg),mock.patch.object(k,'_grup_coz',group):result=k.ses_zamanli('no-ffmpeg',source,0,3,target,budget=budget)
 assert pathlib.Path(result['yol'])==target and target.exists() and seen and not seen[0].exists();assert not (folder/'ses'/NAME).exists()

def test_segment_stream_byte_cap_before_write(tmp_path):
 class R:
  headers={}
  def __enter__(self):return self
  def __exit__(self,*a):pass
  def read(self,n):return b'12345678'
 p=tmp_path/'fixture.ts'
 with mock.patch.object(k.urllib.request,'urlopen',return_value=R()):
  with pytest.raises(ac.CacheBlocked,match='byte budget'):k.dilim_indir('https://example.invalid',p,max_bytes=5)
 assert p.stat().st_size==0

def test_storage_setting_not_analysis_identity():assert yk.gorselsiz({'audio_cache_d':True,'konusma':True})==yk.gorselsiz({'konusma':True})

def test_actual_asr_writes_d_tracks_reference_and_replays(setup):
 import klip_ses_olay as so
 work,folder,root,policy=setup; calls=[]
 vod={'anahtar':'kick:a','platform':'kick','t0_epoch':100,'sure_sn':30,'kaynak':'https://example.invalid'}
 def dl(ff,src,a,b,p,**kw):
  assert root in p.parents and kw['budget'] is not None; wav(p,int(b-a));calls.append('download');return {'sure_sn':0}
 def asr(p,model,device,target,**kw):
  assert root in p.parents;calls.append('asr');return {'segmentler':[{'kelimeler':[{'bas':1.,'bit':2.,'metin':'synthetic'}]}],'olcum':{},'model':'fixture','cihaz':'cpu'}
 with mock.patch.object(ac,'production_policy',return_value=policy()),mock.patch.object(ac,'PRODUCTION_ROOT',root),mock.patch.object(k,'ucuz_hls',return_value=('fixture',100)),mock.patch.object(k,'hls_bolumleri',return_value=[]):
  _,m=k.dokum_al(vod,[(0,30)],work,{'konusma_parca_sn':30,'konusma_cihaz':'cpu'},'no-ffmpeg',lambda _: '',calistir=asr,indir=dl,nokta=lambda **kw:None)
  assert calls==['download','asr'];meta=json.loads(pathlib.Path(m[0]['parca_yolu']).read_text(encoding='utf8'));p=pathlib.Path(meta['ses_yolu']);assert root in p.parents and p.exists();assert not any((folder/'ses').glob('*.wav'))
  _,m2=k.dokum_al(vod,[(0,30)],work,{'konusma_parca_sn':30,'konusma_cihaz':'cpu'},'no-ffmpeg',lambda _: '',calistir=asr,indir=dl,nokta=lambda **kw:None)
  assert calls==['download','asr'] and m2[0]['onbellek'] is True
  assert pathlib.Path(k.ses_referansi(vod,1.,m2)['dosya'])==p
  assert so.wav_parcalari(folder,vod,k.imza)[0]['wav']==p
  p.unlink() # generated synthetic fixture only; prove missing managed reference doesn't silently degrade
  with pytest.raises(ac.CacheBlocked):k.ses_referansi(vod,1.,m2)
  with pytest.raises(ac.CacheBlocked):so.wav_parcalari(folder,vod,k.imza)

def test_managed_cache_failure_is_not_optional_audio_omission(setup):
 _,folder,_,_=setup
 with mock.patch.object(k.klip_ses_olay,'zaman_cizelgesi',side_effect=ac.CacheBlocked('fixture managed audio missing')):
  with pytest.raises(ac.CacheBlocked):k.ses_katmani({'anahtar':'kick:a'},folder.parent.parent,{}, {})

def test_shared_tour_reservation_across_publishers_crash_and_replay(setup):
 work,folder,root,policy=setup;tour='e'*32;limit=4*ac.MIB
 p,b=policy(tour=tour,max_tour=limit).path(folder,NAME,3)
 ledger=root/'.rounds'/(tour+'.json');before=json.loads(ledger.read_text(encoding='utf8'));assert sum(v['bytes'] for v in before['reservations'].values())==limit
 second=work/'dokum'/'kick-b';second.mkdir()
 with pytest.raises(ac.CacheBlocked,match='tour budget'):policy(tour=tour,max_tour=limit).path(second,'b'*20+'.wav',3)
 # A new process sees held reservation after a hypothetical crash, no new C bytes.
 assert json.loads(ledger.read_text(encoding='utf8'))==before
 wav(p);b.complete(p);done=json.loads(ledger.read_text(encoding='utf8'));assert sum(v['bytes'] for v in done['reservations'].values())==p.stat().st_size+b.meta
 b.complete(p) # exact replay must not credit twice
 with pytest.raises(ac.CacheBlocked):b.ledger.complete(b.rid,0,0)
 assert policy(tour=tour,max_tour=limit).path(folder,NAME,3)==(p,None)
 assert json.loads(ledger.read_text(encoding='utf8'))==done
 q,c=policy(tour=tour,max_tour=limit).path(second,'b'*20+'.wav',3);assert c and q.parent!=p.parent
 assert sum(v['bytes'] for v in json.loads(ledger.read_text(encoding='utf8'))['reservations'].values())<=limit

def test_corrupt_tour_ledger_and_bounded_inventory_hold(setup,monkeypatch):
 _,folder,root,policy=setup;tour='f'*32;p,b=policy(tour=tour).path(folder,NAME,3)
 ledger=root/'.rounds'/(tour+'.json');ledger.write_text('{"bad":1}',encoding='utf8')
 with pytest.raises(ac.CacheBlocked,match='ledger invalid'):policy(tour=tour).path(folder,'b'*20+'.wav',3)
 assert not (folder/'ses'/NAME).exists()
 monkeypatch.setattr(ac,'MAX_ENTRIES',1)
 with pytest.raises(ac.CacheBlocked,match='inventory limit'):policy().path(folder,'c'*20+'.wav',3)

def test_cross_device_result_denied(setup):
 _,folder,root,policy=setup;p,b=policy().path(folder,NAME,3)
 # Legacy fixture stays as it is; cannot be committed as a D reservation.
 old=folder/'ses'/NAME;wav(old);before=old.read_bytes()
 with pytest.raises(ac.CacheBlocked,match='outside D'):b.complete(old)
 assert old.read_bytes()==before and not p.exists()

def test_production_tour_uses_stable_existing_lock(setup,monkeypatch):
 import klip_kilit as kk
 work,folder,root,policy=setup;monkeypatch.setattr(ac,'PRODUCTION_WORK',work);monkeypatch.setattr(ac,'PRODUCTION_ROOT',root)
 with mock.patch.object(kk,'sahip_bilgisi',return_value={'pid':123,'tur':'a'*32,'nesil':'b'*32}),mock.patch.object(ac.shutil,'disk_usage',return_value=types.SimpleNamespace(free=100*ac.GIB)):assert ac.production_policy(work,{'audio_cache_d':True}).tour=='a'*32
 with mock.patch.object(kk,'sahip_bilgisi',return_value=None):
  with pytest.raises(ac.CacheBlocked,match='active identifiable'):ac.production_policy(work,{'audio_cache_d':True})

def test_existing_legacy_youtube_route_unchanged_with_storage_flag(setup):
 import klip_youtube as yt,klip_kilit as kk
 work,folder,root,policy=setup;vod={'anahtar':'youtube:synthetic','sure_sn':30};calls=[]
 def download(v,a,b,p,ff,only):p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(b'fixture mkv');calls.append('download');return p,{}
 def run(cmd,**kw):wav(pathlib.Path(cmd[-1]),30);return types.SimpleNamespace(returncode=0)
 def asr(*a,**kw):return {'segmentler':[{'kelimeler':[{'bas':1.,'bit':2.,'metin':'fixture'}]}],'olcum':{},'model':'fixture','cihaz':'cpu'}
 cfg={'konusma_parca_sn':30,'konusma_model':'fixture','konusma_cihaz':'cpu','konusma_kucuk_model':'fixture','audio_cache_d':True}
 with mock.patch.object(kk,'devir_noktasi',return_value=types.SimpleNamespace(nokta=lambda **kw:None)),mock.patch.object(yt,'bolum_indir',download),mock.patch.object(yt.subprocess,'run',run),mock.patch.object(k,'dok_calistir',asr):
  _,m=yt.whisper_dokum(vod,[(0,30)],work,cfg,'no-ffmpeg');assert len(m)==1 and calls==['download']
  _,m2=yt.whisper_dokum(vod,[(0,30)],work,cfg,'no-ffmpeg');assert m2[0]['onbellek'] is True and calls==['download']
 assert not root.exists()

def test_managed_receipt_tamper_and_missing_hold(setup,monkeypatch):
 _,folder,root,policy=setup;p,b=policy().path(folder,NAME,3);wav(p)
 with pytest.raises(ac.CacheBlocked,match='receipt'):policy().path(folder,NAME,3)
 b.complete(p);assert policy().path(folder,NAME,3)==(p,None)
 monkeypatch.setattr(ac,'PRODUCTION_ROOT',root)
 raw=bytearray(p.read_bytes());raw[-1]=17;p.write_bytes(raw)
 with pytest.raises(ac.CacheBlocked,match='receipt'):ac.require_managed(p)
 assert p.exists()

def test_d_partial_attempt_does_not_overwrite_prior_partial(setup):
 _,folder,root,policy=setup;p,b1=policy().path(folder,NAME,3)
 # Missing last second, no actual media access; mock only segment decode.
 src={'bolumler':[{'bas':0,'bit':2,'sure':2,'kesinti':False,'url':'https://example.invalid'}]}
 with mock.patch.object(k,'dilim_indir',lambda *a,**kw:None),mock.patch.object(k,'_grup_coz',lambda *a,**kw:(b'\0\0'*(16000*2),None)):
  r1=k.ses_zamanli('no-ffmpeg',src,0,3,p,budget=b1);a=pathlib.Path(r1['yol']);b1.complete(a)
  p,b2=policy().path(folder,NAME,3);r2=k.ses_zamanli('no-ffmpeg',src,0,3,p,budget=b2);b=pathlib.Path(r2['yol']);b2.complete(b)
 assert a!=b and a.exists() and b.exists() and not p.exists();assert r1['delikler'] and r2['delikler']

def test_read_only_rollback_hold_preserves_existing_managed_refs(setup):
 _,folder,root,policy=setup;p,b=policy().path(folder,NAME,3);wav(p);b.complete(p)
 held=policy(hold=True)
 assert held.path(folder,NAME,3)==(p,None)
 with pytest.raises(ac.CacheBlocked,match='paused'):held.path(folder,'b'*20+'.wav',3)
 assert p.exists() and not (folder/'ses'/('b'*20+'.wav')).exists()
 assert yk.gorselsiz({'audio_cache_d':True,'audio_cache_hold':True,'konusma':True})==yk.gorselsiz({'konusma':True})

def test_cumulative_retry_bytes_never_refund(setup):
 work,folder,root,policy=setup;tour='1'*32;limit=2*ac.MIB;allow=0;count=0
 for i in range(12):
  try:p,b=policy(tour=tour,max_tour=limit).path(folder,f'{i:020x}.wav',3);b.before_write(350000);wav(p);b.complete(p);allow+=350000+p.stat().st_size+b.meta;count+=1
  except ac.CacheBlocked:break
 assert 0<count<6 and allow<=limit
 rows=json.loads((root/'.rounds'/(tour+'.json')).read_text())['reservations']
 assert sum(v['bytes'] for v in rows.values())>=allow

def test_global_peak_shared_distinct_tours(setup):
 work,folder,root,policy=setup;free=lambda p:types.SimpleNamespace(free=200*ac.MIB)
 def make():return ac.Policy(work,root,work,root,max_job=20*ac.MIB,max_total=ac.MIB,max_temp=512*1024,reserve_c=1,reserve_d=2,disk_usage=free)
 p,b=make().path(folder,NAME,3)
 other=work/'dokum'/'kick-b';other.mkdir()
 with pytest.raises(ac.CacheBlocked,match='budget'):make().path(other,'b'*20+'.wav',3)
 assert not p.exists()

def test_retries_count_and_exhaust_even_if_temp_deleted(setup):
 _,folder,root,policy=setup;p,b=policy().path(folder,NAME,3)
 b.before_write(b.allowance-100)
 with pytest.raises(ac.CacheBlocked,match='cumulative'):b.before_write(101)
 assert not p.exists()

def test_completion_exact_identity_duration_no_overwrite(setup):
 _,folder,root,policy=setup;p,b=policy().path(folder,NAME,3)
 other=p.with_name('unrelated.wav');wav(other,1)
 with pytest.raises(ac.CacheBlocked,match='identity'):b.complete(other)
 wav(p,1)
 with pytest.raises(ac.CacheBlocked,match='length'):b.complete(p)
 assert not p.with_suffix('.wav.receipt.json').exists() and other.exists()
 tmp=p.with_suffix(f'.{b.rid}.part.wav');wav(tmp);b.before_final(b.wav_bytes)
 with pytest.raises(ac.CacheBlocked,match='collision'):b.publish(tmp,p)
 assert p.exists() and tmp.exists()

def test_managed_alignment_and_early_cut_gate(setup,monkeypatch):
 _,folder,root,policy=setup;p,b=policy().path(folder,NAME,3);wav(p);b.complete(p)
 monkeypatch.setattr(ac,'PRODUCTION_ROOT',root)
 raw=bytearray(p.read_bytes());raw[-1]=17;p.write_bytes(raw)
 with pytest.raises(ac.CacheBlocked,match='receipt'):k.dalga_hizasi(p,p,0)
 clip={'konusma_ses_referansi':{'dosya':str(p)}}
 with mock.patch.object(yk.subprocess,'run') as run:
  with pytest.raises(ac.CacheBlocked,match='receipt'):yk.klip_kes({},clip,p.with_suffix('.mp4'),'no-ffmpeg','none')
  run.assert_not_called()

def test_cached_analysis_storage_gate(setup,monkeypatch):
 work,folder,root,policy=setup;p,b=policy().path(folder,NAME,3);wav(p);b.complete(p)
 monkeypatch.setattr(ac,'PRODUCTION_ROOT',root)
 p.unlink()
 vod={'platform':'kick','vod_id':'fixture'};cfg={'konusma':False};ay=work/'analiz'/'kick-fixture.json';ay.parent.mkdir();ay.write_text(json.dumps({'ayar':cfg,'klipler':[{'konusma_son_ses_referansi':{'dosya':str(p)}}]}))
 with mock.patch.object(yk,'vod_hazirla',return_value=(vod,cfg)),mock.patch.object(yk,'oyun_suzgeci',return_value=(True,None)),mock.patch.object(k,'biten_yayin_kapali',return_value=False),mock.patch.object(yk,'sohbet_al') as chat:
  with pytest.raises(ac.CacheBlocked,match='unavailable'):yk.analiz_komutu('fixture',work,cfg)
  chat.assert_not_called()

def test_truncated_header_length_never_receipted(setup):
 _,folder,root,policy=setup;p,b=policy().path(folder,NAME,3);wav(p);p.write_bytes(p.read_bytes()[:100])
 with pytest.raises(ac.CacheBlocked,match='truncated'):b.complete(p)
 assert not p.with_suffix('.wav.receipt.json').exists()
 with pytest.raises(ac.CacheBlocked,match='truncated'):policy().path(folder,NAME,3)

def test_automatic_storage_hold_preserves_attempt_and_pending_state(tmp_path):
 key='kick:a';v={'anahtar':key};old={'vod':{key:{'basladi_epoch':41,'guncellendi':'old','durum':'analiz','pending':['fixture']},'kick:b':{'durum':'pending'}}}
 yk.durum_yaz(tmp_path,old)
 with mock.patch.object(yk,'kes_komutu',side_effect=ac.CacheBlocked('disk hold')):
  with pytest.raises(ac.CacheBlocked):yk._otomatik_vod(tmp_path,v,'fixture',{}, {})
 assert yk.durum_oku(tmp_path)==old
 def checkpoint(*a,**kw):
  yk.durum_isaretle(tmp_path,key,checkpoint='retained');raise ac.CacheBlocked('disk hold')
 with mock.patch.object(yk,'kes_komutu',side_effect=checkpoint):
  with pytest.raises(ac.CacheBlocked):yk._otomatik_vod(tmp_path,v,'fixture',{}, {})
 row=yk.durum_oku(tmp_path)['vod'][key];assert row['checkpoint']=='retained' and row['basladi_epoch']==41 and 'hata_epoch' not in row

def test_managed_ffmpeg_overshoot_never_touches_disk(setup):
 _,folder,root,policy=setup;p,b=policy().path(folder,NAME,3)
 with mock.patch.object(k.subprocess,'run',return_value=types.SimpleNamespace(returncode=0,stdout=b'x'*(b.wav_bytes+2),stderr=b'')) as run:
  with pytest.raises(ac.CacheBlocked,match='exceeds bound'):k.ses_al('no-ffmpeg','synthetic',0,3,p,budget=b)
  cmd=run.call_args.args[0];assert cmd[-1]=='pipe:1' and str(p) not in cmd
 assert not p.exists() and not list(p.parent.glob('*.wav'))

def test_managed_ffmpeg_stream_fixture(setup):
 _,folder,root,policy=setup;p,b=policy().path(folder,NAME,3)
 src=folder/'synthetic.wav';wav(src)
 ff=yk.ffmpeg_bul()
 result=k.ses_al(ff,str(src),0,3,p,budget=b);b.complete(p)
 assert result['onbellek'] is False and p.exists()
 with wave.open(str(p),'rb') as f:assert f.getnframes()==48000 and f.readframes(48000)==b'\0\0'*48000

def test_d_activation_marker_persists_when_drive_absent_and_both_flags_false(setup,monkeypatch):
 import klip_kilit as kk
 work,folder,root,policy=setup
 monkeypatch.setattr(ac,'PRODUCTION_WORK',work);monkeypatch.setattr(ac,'PRODUCTION_ROOT',root)
 assert ac.production_policy(work,{}) is None
 with mock.patch.object(kk,'sahip_bilgisi',return_value={'pid':123,'tur':'a'*32}),mock.patch.object(ac.shutil,'disk_usage',return_value=types.SimpleNamespace(free=100*ac.GIB)):
  prod=ac.production_policy(work,{'audio_cache_d':True});assert not prod.hold
  marker=work/ac.ACTIVATION;assert marker.is_file() and marker.stat().st_size<4096 and not root.exists()
  # No D filesystem is mounted/created; no flags after rollback.
  held=ac.production_policy(work,{});assert held.hold
  with pytest.raises(ac.CacheBlocked,match='paused'):held.path(folder,NAME,3)
  assert not (folder/'ses'/NAME).exists() and not root.exists()
  marker.write_text('corrupt',encoding='utf8')
  with pytest.raises(ac.CacheBlocked,match='activation marker invalid'):ac.production_policy(work,{})

def test_marker_write_failure_blocks_activation(setup,monkeypatch):
 import klip_kilit as kk
 work,folder,root,policy=setup
 monkeypatch.setattr(ac,'PRODUCTION_WORK',work);monkeypatch.setattr(ac,'PRODUCTION_ROOT',root)
 with mock.patch.object(kk,'sahip_bilgisi',return_value={'pid':123,'tur':'a'*32}),mock.patch.object(ac.shutil,'disk_usage',return_value=types.SimpleNamespace(free=100*ac.GIB)),mock.patch.object(ac,'_activation',side_effect=ac.CacheBlocked('marker denied')):
  with pytest.raises(ac.CacheBlocked,match='marker denied'):ac.production_policy(work,{'audio_cache_d':True})
 assert not root.exists() and not (folder/'ses'/NAME).exists()

def test_publish_cannot_move_existing_managed_sibling(setup):
 _,folder,root,policy=setup
 a,one=policy().path(folder,NAME,3);wav(a);one.complete(a)
 b,two=policy().path(folder,'b'*20+'.wav',3);two.before_final(two.wav_bytes)
 original=a.read_bytes();receipt=a.with_suffix('.wav.receipt.json').read_bytes()
 with pytest.raises(ac.CacheBlocked,match='temporary identity'):two.publish(a,b)
 assert a.read_bytes()==original and a.with_suffix('.wav.receipt.json').read_bytes()==receipt and not b.exists()

def test_300s_nonaligned_hls_group_and_segment_fallback_no_false_hold(setup):
 work,folder,root,_=setup
 pol=ac.Policy(work,root,work,root,reserve_c=1,reserve_d=2,max_job=1*ac.GIB,max_total=2*ac.GIB,max_temp=512*ac.MIB,disk_usage=lambda p:types.SimpleNamespace(free=3*ac.GIB))
 p,b=pol.path(folder,NAME,300);calls=[]
 segments=[{'bas':i,'bit':i+6,'sure':6,'kesinti':False,'url':'https://example.invalid/s.ts'} for i in range(0,306,6)]
 def segment(url,target,**kw):
  kw['budget'].before_write(1024);target.write_bytes(b'x'*1024)
 def ff(cmd,**kw):
  seconds=float(cmd[cmd.index('-t')+1]);seek=float(cmd[cmd.index('-ss')+1]);cap=int(cmd[cmd.index('-fs')+1])
  calls.append((seconds,seek,cap))
  assert cmd[-1]=='pipe:1' and cap<=int(seconds*32000)+65536
  # Force group decode failure then exercise every segment on requested intersection.
  if len(calls)==1:return types.SimpleNamespace(returncode=1,stdout=b'',stderr=b'fixture group failure')
  return types.SimpleNamespace(returncode=0,stdout=b'\x01\x02'*round(seconds*16000),stderr=b'')
 with mock.patch.object(k,'dilim_indir',segment),mock.patch.object(k.subprocess,'run',ff):
  result=k.ses_zamanli('no-ffmpeg',{'bolumler':segments},1,301,p,budget=b)
 assert not result['delikler'] and calls[0][0:2]==(300,1) and calls[1][0:2]==(5,1) and calls[-1][0:2]==(1,0)
 assert len(calls)==52 and sum(x[0] for x in calls[1:])==300 and b.temp_written<ac.MIB
 b.complete(p)
 with wave.open(str(p),'rb') as f:
  assert f.getnframes()==300*16000 and f.readframes(1)==b'\x01\x02';f.setpos(f.getnframes()-1);assert f.readframes(1)==b'\x01\x02'

def test_real_synthetic_hls_nonaligned_pcm_window(setup):
 import subprocess
 work,folder,root,_=setup
 source=work/'synthetic-hls';source.mkdir()
 ff=yk.ffmpeg_bul();playlist=source/'source.m3u8'
 subprocess.run([ff,'-hide_banner','-loglevel','error','-f','lavfi','-i','anullsrc=r=16000:cl=mono',
  '-t','306','-c:a','aac','-b:a','24k','-f','hls','-hls_time','6','-hls_list_size','0',
  '-hls_segment_filename',str(source/'s%03d.ts'),str(playlist)],check=True,capture_output=True,timeout=30)
 # Use exactly advertised durations, never a remote media URL.
 segments=[];cursor=0.
 lines=playlist.read_text(encoding='utf8').splitlines()
 for i,line in enumerate(lines):
  if line.startswith('#EXTINF:'):
   duration=float(line.split(':',1)[1].rstrip(','));name=lines[i+1]
   segments.append({'bas':cursor,'bit':cursor+duration,'sure':duration,'kesinti':False,'url':name});cursor+=duration
 pol=ac.Policy(work,root,work,root,reserve_c=1,reserve_d=2,max_job=1*ac.GIB,max_total=2*ac.GIB,max_temp=512*ac.MIB,disk_usage=lambda p:types.SimpleNamespace(free=3*ac.GIB))
 p,b=pol.path(folder,NAME,300)
 def segment(name,target,**kw):
  raw=(source/name).read_bytes();kw['budget'].before_write(len(raw));target.write_bytes(raw)
 with mock.patch.object(k,'dilim_indir',segment):
  result=k.ses_zamanli(ff,{'bolumler':segments},1,301,p,budget=b)
 assert not result['delikler'];b.complete(p)
 with wave.open(str(p),'rb') as f:assert f.getnframes()==300*16000
 assert b.temp_written<10*ac.MIB
