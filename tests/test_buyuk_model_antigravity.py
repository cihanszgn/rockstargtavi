"""Offline regressions for the subscription Neon transport."""
import pathlib
import sys
import json
import pytest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import buyuk_model as bm


@pytest.mark.parametrize('tree_kill_unavailable', [False, True])
def test_acp_inherited_stdout_cannot_extend_timeout(tmp_path, monkeypatch, tree_kill_unavailable):
    """A grandchild owns the read pipe even after its parent has been killed.

    The second case also requires bounded cleanup when Windows tree cleanup fails.
    All children are local Python sleepers, never model processes.
    """
    import subprocess
    import time
    import bm_antigravity as ag
    if tree_kill_unavailable:
        def no_tree_kill(*args, **kwargs):
            raise OSError('taskkill unavailable')
        monkeypatch.setattr(ag.subprocess, 'run', no_tree_kill)
    # The grandchild itself announces that it owns stdout. Wait inside Popen, before
    # _oturum starts its timeout, so a slow spawn cannot skip the inherited-pipe case.
    ready, release = tmp_path / 'ready', tmp_path / 'release'
    grandchild = """
import pathlib, time
print("holding stdout", flush=True)
pathlib.Path("ready").touch()
deadline = time.monotonic() + 7
while not pathlib.Path("release").exists() and time.monotonic() < deadline:
    time.sleep(0.02)
"""
    child = (
        "import subprocess, sys, time; "
        f"subprocess.Popen([sys.executable, '-S', '-c', {grandchild!r}], stdout=sys.stdout); "
        "time.sleep(30)"
    )
    cmd = [sys.executable, '-S', '-c', child]
    popen = subprocess.Popen
    start = None

    def prepared(args, **kwargs):
        nonlocal start
        process = popen(args, **kwargs)
        if args == cmd:  # taskkill also uses Popen
            deadline = time.monotonic() + 10
            while not ready.exists():
                if process.poll() is not None or time.monotonic() >= deadline:
                    process.kill()
                    process.wait(timeout=2)
                    pytest.fail('grandchild did not acquire stdout')
                time.sleep(0.01)
            start = time.monotonic()  # _oturum starts its timeout only after Popen returns
        return process

    monkeypatch.setattr(ag.subprocess, 'Popen', prepared)
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            ag._oturum(cmd, tmp_path, [{'type': 'text', 'text': 'hi'}], 0.4)
        assert ready.exists()
        # 0.4 s timeout + 0.8 s cleanup deadline + Windows teardown slack.
        assert time.monotonic() - start < 3.0
    finally:
        release.touch()  # promptly release a surviving helper even if tree cleanup failed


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
      def kill(self):pass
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
      def kill(self):pass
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


# ------------------------------------------------------------------ kapi3: v4 gonderim contract
import datetime as _dt
import os as _os

_T0 = _dt.datetime(2026, 12, 19, 12, 0, tzinfo=_dt.timezone(_dt.timedelta(hours=3))).timestamp()
_OK_SEMA = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok'], 'additionalProperties': False}


class _Sayan:
    def __init__(self, ic):
        self.ic, self.alinan, self.geri_verilen = ic, [], []

    def al(self, s):
        r = self.ic.al(s); self.alinan.append((s, r)); return r

    def geri(self, s, *, iade=True):
        r = self.ic.geri(s, iade=iade); self.geri_verilen.append((s, iade, r)); return r


@pytest.fixture
def v4(tmp_path, monkeypatch):
    import bm_goc as bg
    import bm_sonuc as bs
    for k in list(_os.environ):
        if k.startswith('BUYUK_MODEL_'):
            monkeypatch.delenv(k)
    monkeypatch.setenv('KOTA_DURUMU_YOLU', str(tmp_path / 'board.json'))
    monkeypatch.setattr(bm, 'kota_py_yolu', lambda: None)
    bg.kur(tmp_path, simdi=_T0, denetim=False)
    assert (tmp_path / 'defter.json').exists() and (tmp_path / 'defter-iz.json').exists()
    kimlik = bs.Kimlik('klip1', 'a' * 64, 'inceleme', '4')
    izin = bs.deneme_al(kimlik, veri_dizin=tmp_path, simdi=_T0, saglayicilar=('neon',))
    assert izin.var
    g = _Sayan(bs.Gonderim(kimlik, izin.talep_id, veri_dizin=tmp_path, simdi=_T0))

    def sayac():
        d = json.loads((tmp_path / 'denemeler.json').read_text(encoding='utf-8'))
        return d['gonderimler'].get(kimlik.gonderim_anahtari, {}).get('neon', 0)

    def harcanan():
        return bm.butce_ozeti(veri_dizin=tmp_path, simdi=_T0)['toplam']['neon']

    return type('V4', (), {'vd': tmp_path, 'g': g, 'sayac': staticmethod(sayac), 'harcanan': staticmethod(harcanan)})


def test_v4_live_402_switches_to_subscription_in_same_call_without_double_count(v4):
    calls = []

    def runner(**kw):
        calls.append(kw['saglayici'])
        if kw['saglayici'] == 'gemini':
            raise bm.BuyukModelHatasi('HTTP 402: Your prepayment credits are depleted')
        return '{"ok":true}', {}

    r = bm.cagir('komixi_klip_incele', 'timed transcript', sema=_OK_SEMA, veri_dizin=v4.vd, simdi=_T0,
                 calistirici=runner, onbellek=False, retry_bekle_sn=0, yedek_izin=False, tek_gonderim=True,
                 gonderim=v4.g)
    assert (r['saglayici'], r['model'], r['veri']) == ('antigravity', bm.NEON_MODEL, {'ok': True})
    assert calls == ['gemini', 'antigravity']
    assert v4.sayac() == 1          # one model dispatch for this claim
    assert v4.harcanan() == 1       # the billing refusal is not a second budget unit


@pytest.mark.parametrize('oncelik', ['backfill', 'komixi'])
def test_v4_subscription_neon_review_appears_in_komixi_budget_line(v4, oncelik):
    """Live 16:02 symptom: an Antigravity Neon clip review (re-reviews run on the `backfill` tier) was charged to the
    shared Neon ledger, yet the end-of-run line printed "neon: harcanan 0" because it read only the `komixi` tier."""
    import klip_gozetim as kg

    def runner(**kw):
        if kw['saglayici'] == 'gemini':
            raise bm.BuyukModelHatasi('HTTP 402: Your prepayment credits are depleted')
        return '{"ok":true}', {}

    r = bm.cagir('komixi_klip_incele', 'timed transcript', sema=_OK_SEMA, veri_dizin=v4.vd, simdi=_T0,
                 calistirici=runner, onbellek=False, retry_bekle_sn=0, yedek_izin=False, tek_gonderim=True,
                 gonderim=v4.g, oncelik=oncelik)
    assert r['saglayici'] == 'antigravity'
    ozet = bm.butce_ozeti(veri_dizin=v4.vd, simdi=_T0)
    assert ozet['toplam']['neon'] == 1 and ozet['oncelikler'][oncelik]['neon'] == 1   # the ledger counts it
    lines = []
    kg.butce_gunlugu(lines.append, veri_dizin=v4.vd, simdi=_T0)
    line = lines[-1]
    assert line.startswith('Komixi bütçesi: neon: harcanan 1 ('), line
    assert f"{'geri dolgu' if oncelik == 'backfill' else 'komixi'} 1" in line, line
    sub = bm.butce_ozeti(veri_dizin=v4.vd, simdi=_T0, ayar={'_neon_transport_tavan': 20})['oncelik_kalan']
    assert f"Antigravity kalan komixi {sub['komixi']['neon']} / geri dolgu {sub['backfill']['neon']}" in line, line


def test_v4_402_transfer_is_single_use(v4):
    """A dispatched antigravity failure after the switch stays counted and never re-opens a third dispatch."""
    calls = []

    def runner(**kw):
        calls.append(kw['saglayici'])
        if kw['saglayici'] == 'gemini':
            raise bm.BuyukModelHatasi('HTTP 402: Your prepayment credits are depleted')
        raise bm.BuyukModelHatasi('model said nothing useful')

    with pytest.raises(bm.BuyukModelHatasi):
        bm.cagir('komixi_klip_incele', 'x', sema=_OK_SEMA, veri_dizin=v4.vd, simdi=_T0, calistirici=runner,
                 onbellek=False, retry_bekle_sn=0, yedek_izin=False, tek_gonderim=True, gonderim=v4.g)
    assert calls == ['gemini', 'antigravity']
    assert v4.sayac() == 1
    assert v4.harcanan() == 1
    assert not v4.g.ic.al('neon')    # the receipt is spent; no further dispatch under this claim


@pytest.mark.parametrize('failure', ['pre_send', 'budget_denied'])
def test_v4_transferred_receipt_is_not_refunded_by_subscription_local_failure(v4, failure):
    """The subscription may return its own budget, never the already-sent API request's receipt."""
    calls = []

    def runner(**kw):
        calls.append(kw['saglayici'])
        if kw['saglayici'] == 'gemini':
            raise bm.BuyukModelHatasi('HTTP 402: Your prepayment credits are depleted')
        raise bm._GonderimOncesiHata('subscription executable unavailable')

    with pytest.raises(bm.BuyukModelHatasi):
        bm.cagir('komixi_klip_incele', 'x', sema=_OK_SEMA, veri_dizin=v4.vd, simdi=_T0,
                 calistirici=runner, onbellek=False, retry_bekle_sn=0, yedek_izin=False,
                 tek_gonderim=True, gonderim=v4.g,
                 ayar={'antigravity_gunluk_tavan': 0} if failure == 'budget_denied' else None)
    assert calls == (['gemini'] if failure == 'budget_denied' else ['gemini', 'antigravity'])
    assert v4.harcanan() == 0
    assert v4.sayac() == 1  # API did leave the machine; the claim cannot become an uncounted wait
    assert v4.g.geri_verilen == []
    assert not v4.g.ic.al('neon')


def test_v4_transferred_receipt_cannot_be_reused_for_schema_retry(v4):
    """Even callers permitting JSON retries cannot dispatch twice using the single transferred receipt."""
    calls = []

    def runner(**kw):
        calls.append(kw['saglayici'])
        if kw['saglayici'] == 'gemini':
            raise bm.BuyukModelHatasi('HTTP 402: Your prepayment credits are depleted')
        return '{"ok":"not a boolean"}', {}

    with pytest.raises(bm.BuyukModelHatasi):
        bm.cagir('komixi_klip_incele', 'x', sema=_OK_SEMA, veri_dizin=v4.vd, simdi=_T0,
                 calistirici=runner, onbellek=False, retry_bekle_sn=0, yedek_izin=False,
                 tek_gonderim=False, gonderim=v4.g)
    assert calls == ['gemini', 'antigravity']
    assert v4.sayac() == 1
    assert v4.harcanan() == 1
    assert not v4.g.ic.al('neon')


def test_v4_402_without_subscription_seat_keeps_receipt_refunds_budget(v4):
    """Non-Komixi roles never gain the subscription seat; the 402 still does not spend a budget unit."""
    calls = []

    def runner(**kw):
        calls.append(kw['saglayici'])
        raise bm.BuyukModelHatasi('HTTP 402: Your prepayment credits are depleted')

    with pytest.raises(bm.BuyukModelEngelli):
        bm.cagir('news_test', 'x', sema=_OK_SEMA, veri_dizin=v4.vd, simdi=_T0, calistirici=runner,
                 onbellek=False, retry_bekle_sn=0, yedek_izin=False, tek_gonderim=True, gonderim=v4.g)
    assert calls == ['gemini']
    assert v4.harcanan() == 0
    assert v4.sayac() == 1   # a request did leave; the claim's single receipt stays spent


@pytest.mark.parametrize('saglayici', ['gemini', 'antigravity'])
def test_prompt_schema_transports_accept_optional_null_fields(tmp_path, monkeypatch, saglayici):
    """Both prompt-schema Neon transports get the same schema text, so both accept null optional fields."""
    import klip_juri as kj
    reply = {'puan': 8, 'onay': True, 'alinti': 'q', 'espri_sn': 3, 'kurulum_alintisi': 's', 'kurulum_sn': 1,
             'gerekce': 'g', 'gorsel_komedi': None}
    seen = []

    def runner(**kw):
        seen.append(kw['prompt'])
        return json.dumps(reply), {}

    veri, _ = bm._tek_saglayici_cagir(saglayici, bm.NEON_MODEL, 'p', medyalar=[], gorseller=[],
                                      sema=kj.ASTRA_IKINCI_GORUS_SEMA, timeout=5, proxy=False, proxy_yukseklik=480,
                                      proxy_fps=None, sadece_ses=False, retry_bekle_sn=0, calistirici=runner,
                                      tek_gonderim=True)
    assert veri == reply
    assert bm._sema_talimati(kj.ASTRA_IKINCI_GORUS_SEMA) in seen[0]


class _StalledPipe:
    """stdin of a child that never reads: write blocks until the child is killed (then the pipe breaks)."""

    def __init__(self, killed):
        self.killed = killed

    def write(self, data):
        if not self.killed.wait(5):          # cap so an unfixed transport fails the test instead of hanging it
            return len(data)
        raise BrokenPipeError('child killed')

    def flush(self):
        pass

    def close(self):
        pass


class _SilentStdout:
    def __init__(self, killed):
        self.killed = killed

    def __iter__(self):
        self.killed.wait(10)
        return iter(())

    def close(self):
        pass


def test_acp_stalled_stdin_write_times_out_and_kills_child(tmp_path, monkeypatch):
    import threading
    import time as _time
    import subprocess as _sp
    import bm_antigravity as ag
    killed = threading.Event()

    class Process:
        def __init__(self):
            self.stdin, self.stdout, self.kills = _StalledPipe(killed), _SilentStdout(killed), 0

        def kill(self):
            self.kills += 1
            killed.set()

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0

    process = Process()
    monkeypatch.setattr(ag.subprocess, 'Popen', lambda *a, **kw: process)
    t0 = _time.monotonic()
    with pytest.raises(_sp.TimeoutExpired):
        ag._oturum(['agy'], tmp_path, [{'type': 'text', 'text': 'x' * 4_000_000}], 0.5)
    assert _time.monotonic() - t0 < 3
    assert process.kills >= 1


_CAPS = {'id': 1, 'result': {'agentCapabilities': {'promptCapabilities': {'image': True, 'audio': True}}}}
_HAPPY = [_CAPS, {'id': 2, 'result': {'sessionId': 's'}}, {'id': 3, 'result': {}}, {'id': 4, 'result': {}},
          {'method': 'session/update', 'params': {'update': {'sessionUpdate': 'agent_message_chunk',
                                                             'content': {'type': 'text', 'text': '{"ok":true}'}}}},
          {'id': 5, 'result': {'stopReason': 'end_turn'}}]


def _acp(monkeypatch, lines):
    import io
    import bm_antigravity as ag
    raw = '\n'.join(x if isinstance(x, str) else json.dumps(x) for x in lines) + '\n'

    class _Keep(io.StringIO):
        def close(self):      # keep what was sent readable after the transport closes its pipe
            pass

    class Process:
        stdin = _Keep()
        stdout = io.StringIO(raw)

        def terminate(self):
            pass

        def kill(self):
            pass

        def wait(self, timeout=None):
            return 0

    process = Process()
    monkeypatch.setattr(ag.subprocess, 'Popen', lambda *a, **kw: process)
    return ag, process


def test_acp_ignores_non_object_json_noise_lines(tmp_path, monkeypatch):
    noise = ['123', '"hello"', '[]', 'null', 'not json']
    ag, _ = _acp(monkeypatch, [*noise, _HAPPY[0], *noise, *_HAPPY[1:]])
    raw, _meta = ag._oturum(['agy'], tmp_path, [{'type': 'text', 'text': 'x'}], 2)
    assert raw == '{"ok":true}'


@pytest.mark.parametrize('envelope', [{'id': 1, 'error': 'boom'}, {'id': 1, 'result': None},
                                      {'id': 1, 'result': 'text'}, {'id': 1, 'error': None}])
def test_acp_malformed_envelope_is_a_cli_error(tmp_path, monkeypatch, envelope):
    ag, _ = _acp(monkeypatch, [envelope])
    with pytest.raises(bm.BuyukModelCliHatasi):
        ag._oturum(['agy'], tmp_path, [{'type': 'text', 'text': 'x'}], 2)


def _msg(text):
    return {'method': 'session/update', 'params': {'update': {'sessionUpdate': 'agent_message_chunk',
                                                              'content': {'type': 'text', 'text': text}}}}


@pytest.mark.parametrize('tail', [
    [_msg('{"ok":true}'), {'id': 5, 'result': {'stopReason': 'max_tokens'}}],          # cut-off turn
    [_msg('{"ok":true}'), {'id': 5, 'result': {'stopReason': 'cancelled'}}],
    [_msg('{"ok":true}'), {'id': 5, 'result': {}}],                                     # no stop reason
    [_msg('   '), {'id': 5, 'result': {'stopReason': 'end_turn'}}],                     # empty answer
    [{'id': 'perm', 'method': 'session/request_permission', 'params': {}},              # denied tool request
     _msg('{"ok":true}'), {'id': 5, 'result': {'stopReason': 'end_turn'}}],
    [{'id': 'fs', 'method': 'fs/read_text_file', 'params': {}},
     _msg('{"ok":true}'), {'id': 5, 'result': {'stopReason': 'end_turn'}}],
])
def test_acp_incomplete_or_denied_turn_fails_closed(tmp_path, monkeypatch, tail):
    ag, process = _acp(monkeypatch, [*_HAPPY[:4], *tail])
    with pytest.raises(bm.BuyukModelHatasi, match='tamamlanmadı'):
        ag._oturum(['agy'], tmp_path, [{'type': 'text', 'text': 'x'}], 2)


@pytest.mark.parametrize('caps,kind', [({'image': False, 'audio': True}, 'image'), ({'image': True}, 'audio'),
                                       ({'image': 'yes', 'audio': True}, 'image'), ({}, 'audio')])
def test_acp_requires_explicit_media_capability(tmp_path, monkeypatch, caps, kind):
    init = {'id': 1, 'result': {'agentCapabilities': {'promptCapabilities': caps}}}
    ag, process = _acp(monkeypatch, [init, *_HAPPY[1:]])
    content = [{'type': 'text', 'text': 'x'}, {'type': kind, 'mimeType': 'x/y', 'data': ''}]
    with pytest.raises(bm.BuyukModelHatasi, match=f'Antigravity {kind} girdisini desteklemiyor'):
        ag._oturum(['agy'], tmp_path, content, 2)
    sent = [json.loads(l) for l in process.stdin.getvalue().splitlines() if l.strip()]
    assert [m.get('method') for m in sent] == ['initialize']     # nothing beyond the handshake left the machine


def test_acp_text_only_prompt_needs_no_media_capability(tmp_path, monkeypatch):
    init = {'id': 1, 'result': {'agentCapabilities': {'promptCapabilities': {}}}}
    ag, _ = _acp(monkeypatch, [init, *_HAPPY[1:]])
    assert ag._oturum(['agy'], tmp_path, [{'type': 'text', 'text': 'x'}], 2)[0] == '{"ok":true}'


def test_mime_types_are_explicit_for_known_images(tmp_path):
    import bm_antigravity as ag
    for ext, mime in (('.webp', 'image/webp'), ('.png', 'image/png'), ('.jpg', 'image/jpeg'),
                      ('.jpeg', 'image/jpeg'), ('.gif', 'image/gif'), ('.wav', 'audio/wav')):
        f = tmp_path / f'x{ext}'
        f.write_bytes(b'data')
        assert ag._blok(f, 'audio' if ext == '.wav' else 'image')['mimeType'] == mime


@pytest.mark.parametrize('name', ['x.xyz', 'x', 'x.heic'])
def test_unknown_media_type_fails_before_send(tmp_path, name):
    import bm_antigravity as ag
    f = tmp_path / name
    f.write_bytes(b'data')
    with pytest.raises(bm._GonderimOncesiHata):
        ag._blok(f, 'image')


def _subscription_only(v4, monkeypatch):
    import bm_antigravity as ag
    bm._gercek_kota_kaydet_epoch('gemini', bm.NEON_MODEL, 'HTTP 402', veri_dizin=v4.vd, simdi=_T0, pano_yaz=False)
    monkeypatch.setattr(ag, 'komut', lambda: ['agy'])

    def no_spawn(*a, **kw):
        raise AssertionError('nothing may be spawned after a local preparation failure')

    monkeypatch.setattr(ag.subprocess, 'Popen', no_spawn)


@pytest.mark.parametrize('case', ['missing_image', 'no_ffmpeg'])
def test_local_preparation_failures_refund_budget_and_dispatch(v4, monkeypatch, case):
    _subscription_only(v4, monkeypatch)
    medya, gorseller = [], []
    if case == 'missing_image':
        gorseller = [v4.vd / 'gone.png']
    else:
        clip = v4.vd / 'clip.mp4'
        clip.write_bytes(b'video')
        medya = [clip]

        def no_ffmpeg():
            raise bm.BuyukModelHatasi('ffmpeg bulunamadı')
        monkeypatch.setattr(bm, 'ffmpeg_yolu', no_ffmpeg)
    with pytest.raises(bm.BuyukModelYerelHata):
        bm.cagir('komixi_klip_incele', 'x', medya=medya, gorseller=gorseller, sema=_OK_SEMA, veri_dizin=v4.vd,
                 simdi=_T0 + 1, onbellek=False, retry_bekle_sn=0, yedek_izin=False, tek_gonderim=True, gonderim=v4.g)
    assert v4.harcanan() == 0
    assert v4.sayac() == 0
    assert v4.g.geri_verilen == [('neon', True, True)]


def test_popen_bad_executable_refunds_budget_and_dispatch(v4, monkeypatch):
    """WinError 193 is a spawn failure: no child/request exists to consume either reservation."""
    import bm_antigravity as ag
    _subscription_only(v4, monkeypatch)

    def bad_executable(*args, **kwargs):
        raise OSError(193, '%1 is not a valid Win32 application')

    monkeypatch.setattr(ag.subprocess, 'Popen', bad_executable)
    with pytest.raises(bm.BuyukModelYerelHata):
        bm.cagir('komixi_klip_incele', 'x', sema=_OK_SEMA, veri_dizin=v4.vd, simdi=_T0 + 1,
                 onbellek=False, retry_bekle_sn=0, yedek_izin=False, tek_gonderim=True, gonderim=v4.g)
    assert v4.harcanan() == 0
    assert v4.sayac() == 0
    assert v4.g.geri_verilen == [('neon', True, True)]


# ------------------------------------------------- P2-10: billing exhaustion seen in ANY active cooldown record

def _board(v4, *records):
    rows = [{'provider': p, 'model': m, 'until': bm._yerel_zaman_str(_T0 + h * 3600), 'note': n}
            for p, m, h, n in records]
    pathlib.Path(_os.environ['KOTA_DURUMU_YOLU']).write_text(json.dumps(rows), encoding='utf-8')


@pytest.mark.parametrize('layout', ['local_402_board_longer_429', 'board_402_and_longer_board_429',
                                    'api_local_402_board_longer_429'])
def test_billing_exhaustion_found_behind_a_longer_ordinary_cooldown(v4, layout):
    """A longer non-402 cooldown must not mask a 402 record: the masked case never reached the subscription seat."""
    if layout == 'local_402_board_longer_429':
        bm._gercek_kota_kaydet_epoch('gemini', bm.NEON_MODEL, 'HTTP 402', veri_dizin=v4.vd, simdi=_T0, pano_yaz=False)
        _board(v4, ('gemini', bm.NEON_MODEL, 10, 'usage limit 429'))
    elif layout == 'board_402_and_longer_board_429':
        _board(v4, ('gemini', bm.NEON_MODEL, 6, 'HTTP 402 prepayment credits are depleted'),
               ('gemini', '*', 10, 'usage limit 429'))
    else:
        bm._gercek_kota_kaydet_epoch('gemini-api', bm.NEON_MODEL, 'HTTP 402', veri_dizin=v4.vd, simdi=_T0,
                                     pano_yaz=False)
        _board(v4, ('gemini-api', bm.NEON_MODEL, 10, 'usage limit 429'))
    calls = []

    def runner(**kw):
        calls.append(kw['saglayici'])
        return '{"ok":true}', {}

    r = bm.cagir('komixi_klip_incele', 'x', sema=_OK_SEMA, veri_dizin=v4.vd, simdi=_T0 + 60, calistirici=runner,
                 onbellek=False, retry_bekle_sn=0, yedek_izin=False, tek_gonderim=True, gonderim=v4.g)
    assert calls == ['antigravity'] and r['saglayici'] == 'antigravity'


def test_ordinary_cooldown_alone_never_opens_the_subscription_seat(v4):
    _board(v4, ('gemini', bm.NEON_MODEL, 10, 'usage limit 429'))
    calls = []
    with pytest.raises(bm.BuyukModelHatasi):
        bm.cagir('komixi_klip_incele', 'x', sema=_OK_SEMA, veri_dizin=v4.vd, simdi=_T0 + 60,
                 calistirici=lambda **kw: calls.append(kw) or ('{"ok":true}', {}), onbellek=False, retry_bekle_sn=0,
                 yedek_izin=False, tek_gonderim=True, gonderim=v4.g)
    assert calls == []
