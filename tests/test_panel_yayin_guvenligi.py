"""Offline publication contract tests. No production repository or provider."""
import copy
import json
from datetime import datetime, timezone, timedelta

import pytest

from panel import dogrula as dg


AYAR = {"klip": {"youtube_kanal_kimligi": "UC" + "a"*22},
        "hesaplar": {"tr": {"youtube_kanal_kimligi": "UC" + "b"*22, "instagram_kullanici_kimligi": "123456789"}}}
AN = datetime.now(timezone.utc)


def cut(i="a", kanal="komixi", targets=("youtube",)):
    m = {"baslik": "PRIVATE DRAFT", "aciklama": "", "etiketler": []}
    k = dict(id=i*32, oge="kesit-"+i*32, tur="kesit_paylas", dil="tr", kanal=kanal,
             platformlar=list(targets), ad="youtube" if "youtube" in targets else "instagram_reel",
             kip="paylas", metin=m, metin_ozeti=dg._metin_ozeti(m), video_sha256="1"*64, ham_sha256=i*64,
             olusturma=AN.isoformat(), son=(AN+timedelta(days=1)).isoformat(), kim="test")
    dg.hedef_dondur(k, AYAR)
    return k


def test_writer_rechecks_across_flows_and_redacts(tmp_path):
    k = cut()
    other = dict(id="b"*32, oge="kl1", tur="komixi_paylas", imza="1"*16,
                 **{a:k[a] for a in ("dil","ad","kip","metin_ozeti","video_sha256","olusturma","son","kim")})
    dg.hedef_dondur(other, AYAR)
    (tmp_path/"sosyal").mkdir()
    (tmp_path/dg.AYAR).write_text(json.dumps(AYAR))
    def add(old, cmd):
        return dg.uygula(dg.KOMUT, old, {"tur":"komut","komut":cmd}, kok=tmp_path)
    with pytest.raises(dg.Hata):
        add(None, k)
    for bad in ("{", "[]", '{"k":"bad"}'):
        (tmp_path/dg.DEFTER).write_text(bad)
        with pytest.raises(dg.Hata):
            add(None, k)
    (tmp_path/dg.DEFTER).write_text("{}")
    q = add(None, k)
    with pytest.raises(dg.Hata):
        add(q, dict(k, video_sha256="3"*64))
    assert "PRIVATE" not in q and "metin" not in json.loads(q)["komutlar"][0]
    for status in (None, "isleniyor", "hata", "elle_bak", "tamam"):
        (tmp_path/dg.SONUC).write_text(json.dumps({"sonuclar":{k["id"]:{"durum":status}}}))
        with pytest.raises(dg.Hata):
            add(q, other)
    (tmp_path/dg.SONUC).write_text("[]")
    with pytest.raises(dg.Hata):
        add(q, other)
    (tmp_path/dg.SONUC).write_text(json.dumps({"sonuclar":{k["id"]:{"durum":"iptal"}}}))
    assert len(json.loads(add(q, other))["komutlar"]) == 2


def test_partial_disjoint_raw_and_account_alias():
    k = cut("a","ctrl-agame",("youtube","instagram"))
    r = {k["id"]:{"durum":"hata","hedefler":{"youtube":"tamam","instagram":"gonderilmedi"}}}
    dg.yayin_kontrol(cut("b","ctrl-agame",("instagram",)), [k], r, {})
    for new in (cut("b","ctrl-agame"), dict(cut("b","ctrl-agame"),video_sha256="2"*64, ham_sha256=k["ham_sha256"]),
                dict(cut("c"),hesaplar={"youtube":k["hesaplar"]["youtube"]})):
        with pytest.raises(dg.Hata):
            dg.yayin_kontrol(new, [k], r, {})
    dg.yayin_kontrol(cut("b"), [k], r, {})


def test_repost_bound_once_and_verified():
    k = cut()
    ledger = {"kl1|klip|youtube|short":dict(id=k["oge"],panel_komut=k["id"], platform="youtube",hesap="klip",
        hesap_kimligi=k["hesaplar"]["youtube"], durum="tamam", dogrulandi=True, kimlik="12345678901",
        video_sha256=k["video_sha256"], metin_ozeti=k["metin_ozeti"],nesil=1,gizlilik="public")}
    rec = next(iter(ledger.values()))
    n = cut("b")
    n["metin"]["baslik"] = "NEW PRIVATE DRAFT"
    n["metin_ozeti"] = dg._metin_ozeti(n["metin"])
    with pytest.raises(dg.Hata):
        dg.yayin_kontrol(n, [], {}, ledger)
    n["tekrar"] = dg.tekrar_izni(n, k["id"], 2, "f"*32)
    dg.yayin_kontrol(n, [k], {k["id"]:{"durum":"tamam"}}, ledger)
    for key in ("video_sha256","metin_ozeti","oge","ham_sha256"):
        changed = dict(n, **{key:"9"*64})
        with pytest.raises(dg.Hata):
            dg.yayin_kontrol(changed, [], {}, ledger)
    other_bytes = dict(n, video_sha256="9"*64, ham_sha256=k["ham_sha256"])
    other_bytes["tekrar"] = dg.tekrar_izni(other_bytes,k["id"],2,"e"*32)
    with pytest.raises(dg.Hata):
        dg.yayin_kontrol(other_bytes, [], {}, ledger)
    with pytest.raises(dg.Hata):
        dg.yayin_kontrol(n, [], {}, dict(ledger, busy=dict(rec, durum="niyet")))
    with pytest.raises(dg.Hata):
        dg.yayin_kontrol(n, [], {}, dict(ledger, busy=dict(rec, video_sha256="3"*64, id=n["oge"], nesil=0)))
    for field, value in [("id","c"*32),("video_sha256","3"*64),("metin_ozeti","4"*64),
                         ("hesaplar",{"youtube":"UC"+"z"*22}),("gizlilik","private")]:
        with pytest.raises(dg.Hata):
            dg.yayin_kontrol(dict(n,**{field:value}), [], {}, ledger)
    stale = dict(k,id="c"*32)
    stale["tekrar"] = dg.tekrar_izni(stale,k["id"],2,"e"*32)
    with pytest.raises(dg.Hata):
        dg.yayin_kontrol(stale, [n], {}, ledger)
    rec["dogrulandi"] = False
    with pytest.raises(dg.Hata):
        dg.yayin_kontrol(n, [], {}, ledger)

import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import defter_gonder as dg_git


def repo(tmp_path, command=None, settings=AYAR):
    local, bare = tmp_path/"clone", tmp_path/"origin.git"
    def git(where, *args):
        return subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True,
                              text=True, encoding="utf8").stdout.strip()
    bare.mkdir()
    local.mkdir()
    git(bare, "init", "--bare", "-b", "main")
    git(local, "init", "-b", "main")
    for a,b in [("user.name","test"),("user.email","test@example.invalid"),("commit.gpgsign","false")]:
        git(local, "config", a, b)
    git(local,"remote","add","origin",str(bare))
    (local/"sosyal").mkdir()
    k = dict(command or cut())
    k.pop("metin")
    for f,b in [(dg.AYAR, settings), (dg.KOMUT, {"komutlar":[k]}), (dg.DEFTER,{})]:
        (local/f).write_text(json.dumps(b))
    git(local,"add","sosyal")
    git(local,"commit","-m","fixture")
    git(local,"push","origin","main")
    return git, local, bare, k


def test_workflow_readiness_is_separate_and_restricted():
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load((Path(__file__).resolve().parents[1]/".github/workflows/sosyal.yml").read_text(encoding="utf8"))
    ready = workflow["jobs"]["panel_kontrol"]
    normal = workflow["jobs"]["paylas"]
    assert ready["permissions"] == {"contents":"read"}
    assert "inputs.panel_yayin_kontrol != true" in normal["if"]
    assert [x["run"] for x in ready["steps"] if "run" in x] == ["python tools/sosyal_yayinla.py --panel-yayin-kontrol"]
    for job in (ready, normal):
        route = next(x for x in job["steps"] if x.get("id") == "panel_ag")
        assert route["uses"].startswith("tailscale/github-action@")
        assert "--accept-routes=false" in route["with"]["args"]
    post = next(x for x in normal["steps"] if x.get("name") == "Paylaş")
    for key in ("PANEL_YAYIN_ETKIN", "PANEL_YAYIN_ADRESI", "PANEL_YAYIN_OKUMA"):
        assert "steps.panel_ag.outcome == 'success'" in post["env"][key]


def test_cli_readiness_does_not_publish(tmp_path, monkeypatch, capsys):
    import sosyal_yayinla as sy
    ayar = tmp_path/"settings"
    ayar.write_text(json.dumps(AYAR))
    monkeypatch.setattr(sy, "AYAR", ayar)
    monkeypatch.setattr(sy, "sirlari_oku", lambda: {})
    monkeypatch.setattr(sy, "calistir", lambda *a, **k: pytest.fail("publication"))
    monkeypatch.setattr(sy, "panel_yayin_hazir", lambda *a: True)
    assert sy.main(["--panel-yayin-kontrol"]) == 0
    monkeypatch.setattr(sy, "panel_yayin_hazir", lambda *a: False)
    assert sy.main(["--panel-yayin-kontrol"]) == 1
    assert "123456789" not in capsys.readouterr().out


def test_private_readiness_and_retrieval(monkeypatch):
    import http.client
    import sosyal_yayinla as sy
    from test_kesit_paylas import Ag, KesitPaylas, kkomut, SIRLAR, KLIP_SIRLARI
    a = KesitPaylas().ayar_()
    secrets = {**SIRLAR, **KLIP_SIRLARI}
    k = kkomut()
    requests = []
    class Fake:
        peer = "203.0.113.5"
        status = 200
        def __init__(self, host, port, timeout):
            assert host == "panel.example.ts.net" and port == 8448
            self.sock = self
        def connect(self): pass
        def getpeername(self): return (self.peer,8448)
        def request(self, method, path, headers):
            assert method == "GET" and headers["Authorization"] == "Bearer "+"x"*40
            requests.append(path)
        def getresponse(self): return self
        def read(self,n): return json.dumps(self.body).encode()
        def close(self): pass
    monkeypatch.setattr(http.client,"HTTPSConnection",Fake)
    monkeypatch.setenv("PANEL_YAYIN_OKUMA","x"*40)
    monkeypatch.setenv("PANEL_YAYIN_ADRESI","https://panel.example.ts.net:8448")
    monkeypatch.delenv("PANEL_YAYIN_ETKIN",raising=False)
    Fake.body = k["metin"]
    assert sy.panel_metni(k) is None
    monkeypatch.setenv("PANEL_YAYIN_ETKIN","1")
    assert sy.panel_metni(k) is None and not requests
    Fake.peer = "100.88.10.11"
    Fake.status = 302
    assert sy.panel_metni(k) is None and len(requests) == 1
    Fake.status = 200
    assert sy.panel_metni(k) == k["metin"]
    for url in ("https://panel.example.com:8448","https://panel.example.ts.net:8448/a","http://panel.example.ts.net:8448"):
        monkeypatch.setenv("PANEL_YAYIN_ADRESI",url)
        assert sy.panel_metni(k) is None
    assert len(requests) == 2
    monkeypatch.setenv("PANEL_YAYIN_ADRESI","https://panel.example.ts.net:8448")
    assert not sy.panel_yayin_hazir(a,secrets,Ag())
    Fake.body = {"surum":1,"hedef_ozeti":dg.yayin_hedef_ozeti(a)}
    assert sy.panel_yayin_hazir(a,secrets,Ag())
    monkeypatch.setenv("PANEL_YAYIN_ETKIN","kontrol")
    assert sy.panel_yayin_hazir(a,secrets,Ag())
    before = list(requests)
    assert sy.panel_metni(k) is None and requests == before
    monkeypatch.setenv("PANEL_YAYIN_ETKIN","1")
    duplicate = copy.deepcopy(a)
    duplicate["klip"]["youtube_kanal_kimligi"] = duplicate["hesaplar"]["tr"]["youtube_kanal_kimligi"]
    with pytest.raises(dg.Hata):
        dg.yayin_hedefleri(duplicate)
    assert not sy.panel_yayin_hazir(a,{},Ag())
    assert not sy.panel_yayin_hazir({},secrets,Ag())
    a["klip"]["youtube_kanal_kimligi"] = "UC"+"z"*22
    Fake.body["hedef_ozeti"] = dg.yayin_hedef_ozeti(a)
    assert not sy.panel_yayin_hazir(a,secrets,Ag())


def test_git_cas_and_stale_owner(tmp_path):
    git, local, bare, k = repo(tmp_path)
    other = tmp_path/"other"
    git(tmp_path,"clone",str(bare),str(other))
    git(other,"config","user.name","race")
    git(other,"config","user.email","race@example.invalid")
    key = k["oge"]+"|klip|youtube|short"
    rec = dict(id=k["oge"], panel_komut=k["id"], hesap="klip", dil="klip", platform="youtube", bicim="short",
               sosyal_tur="klip", durum="niyet", asama="ayrildi", sahip="f"*32, hesap_kimligi=k["hesaplar"]["youtube"],
               video_sha256=k["video_sha256"], ham_sha256=k["ham_sha256"], metin_ozeti=k["metin_ozeti"],
               gizlilik="public", nesil=1, niyet_zamani=AN.isoformat())
    save = dg_git.Rezervasyon(local,k)
    old = dg_git.Rezervasyon(other,k)
    assert save(key,dict(rec,oturum="SECRET")) is False
    assert save(key,rec) is True
    assert old(key,dict(rec,sahip="e"*32)) is False
    assert json.loads(git(bare,"show","main:"+dg.DEFTER)) == {key:rec}
    assert save(key,dict(rec,asama="yayim_denendi")) is True
    assert save(key,dict(rec,sahip="e"*32)) is False


def test_cancel_wins_even_after_final_result_push(tmp_path, monkeypatch):
    from test_kesit_paylas import Ag, KesitPaylas, kkomut
    rig = KesitPaylas()
    settings = rig.ayar_()
    first = kkomut(platformlar=["youtube"], kip="simdi", olusturma=AN)
    git, local, bare, queued = repo(tmp_path, first, settings)
    rig.kayit = local / dg.DEFTER
    ag = Ag()
    save = dg_git.Rezervasyon(local, queued)
    other = tmp_path/"other"
    git(tmp_path,"clone",str(bare),str(other))
    git(other,"config","user.name","race")
    git(other,"config","user.email","race@example.invalid")
    cancel = {**{a:queued[a] for a in ("oge","ad","dil","son","olusturma","kim")},
              "id":"c"*32, "hedef":queued["id"], "tur":"komixi_iptal"}
    (other/dg.KOMUT).write_text(json.dumps({"komutlar":[queued,cancel]}))
    git(other,"commit","-am","cancel")
    git(other,"push","origin","main")
    status = rig.paylas(first,ag,a=settings,simdi=AN,save=save)[0]
    assert status == "elle_bak" and not rig.yt_yuklemeleri(ag)
    (local/dg.SONUC).write_text(json.dumps({"sonuclar":{first["id"]:{"durum":status}}}))
    git(local,"add","sosyal")
    git(local,"commit","-m","result")
    monkeypatch.setattr(dg_git,"BEKLEMELER",())
    assert dg_git.gonder(local,"synthetic") == 0
    assert json.loads(git(bare,"show","main:"+dg.DEFTER)) == {}
    assert json.loads(git(bare,"show","main:"+dg.KOMUT))["komutlar"][-1] == cancel
    assert json.loads(git(bare,"show","main:"+dg.SONUC))["sonuclar"][first["id"]]["durum"] == status


def test_cas_rejects_ambiguous_ack(tmp_path, monkeypatch):
    git, local, bare, k = repo(tmp_path)
    save = dg_git.Rezervasyon(local,k)
    for ack in ("","=\tHEAD:refs/heads/main\t[up to date]", "ok", "!\tHEAD:refs/heads/main\t[rejected]"):
        assert not save.onay(ack,"1"*40)
    assert not save.onay(" \t"+"1"*40+":refs/heads/main\twrong","1"*40)


def test_backup_does_not_supersede_owner_or_lose_final():
    d = {"key":{"durum":"niyet","sahip":"a"}}
    assert not dg_git.defter_birlestir(d,{"key":{"durum":"tamam","sahip":"b"}})
    a = {"sonuclar":{"x":{"durum":"isleniyor"}}}
    assert dg_git.sonuc_birlestir(a,{"sonuclar":{"x":{"durum":"kismi","hedefler":{"youtube":"tamam"}}}})
    assert a["sonuclar"]["x"]["durum"] == "kismi"


def test_restart_and_late_cancel_use_ledger_not_missing_result(tmp_path):
    import panel_komut as pk
    k = cut()
    k.pop("metin")
    cancel = {**{a:k[a] for a in ("oge","ad","dil","son","olusturma","kim")},
              "id":"c"*32,"hedef":k["id"],"tur":"komixi_iptal"}
    (tmp_path/pk.KOMUT_AD).write_text(json.dumps({"komutlar":[k,cancel]}))
    (tmp_path/"gonderilenler.json").write_text(json.dumps({"x":{"panel_komut":k["id"],"platform":"youtube",
                                                              "durum":"niyet","asama":"yayim_denendi"}}))
    pk.komutlari_isle(tmp_path,AN,lambda _:pytest.fail("retry"),dry_run=False)
    s = pk.sonuclari_oku(tmp_path)
    assert s[cancel["id"]]["durum"] == "atlandi"
    assert s[k["id"]]["hedefler"] == {"youtube":"elle_bak"}
    assert s[k["id"]]["durum"] == "elle_bak"


@pytest.mark.parametrize("platform", ["instagram", "youtube"])
def test_durable_worker_repost_with_new_draft_and_caption(tmp_path, platform):
    from test_kesit_paylas import Ag, KesitPaylas, kkomut, ID2, ID3, METIN
    rig = KesitPaylas()
    settings = rig.ayar_()
    first = kkomut(kanal="komixi" if platform=="youtube" else "ctrl-agame", platformlar=[platform], kip="simdi", olusturma=AN)
    git, local, bare, queued = repo(tmp_path, first, settings)
    rig.kayit = local / dg.DEFTER
    ag = Ag()

    def send(cmd, redacted):
        return rig.paylas(cmd, ag, a=settings, simdi=AN, save=dg_git.Rezervasyon(local, redacted))[0]

    def add(cmd):
        q = local / dg.KOMUT
        new = dg.uygula(dg.KOMUT, q.read_text(encoding="utf8"), {"tur":"komut","komut":cmd}, kok=local)
        q.write_text(new, encoding="utf8")
        git(local, "commit","-am","synthetic approval")
        git(local, "push","origin","main")
        return json.loads(new)["komutlar"][-1]

    assert send(first, queued) == "tamam"
    saved = json.loads(git(bare, "show","main:"+dg.DEFTER))
    new = dict(first, id=ID2, oge="kesit-"+ID3, metin=dict(first["metin"], aciklama="NEW PRIVATE DRAFT"))
    new["metin_ozeti"] = dg._metin_ozeti(new["metin"])
    new["tekrar"] = dg.tekrar_izni(new, first["id"], 2, "f"*32)
    next_queued = add(new)
    assert send(new, next_queued) == "tamam"
    assert send(new, next_queued) != "tamam"
    ledger = json.loads(git(bare, "show","main:"+dg.DEFTER))
    assert len(ledger) == 2 and saved.items() <= ledger.items()
    assert {x["nesil"] for x in ledger.values()} == {1,2}
    assert {x["id"] for x in ledger.values()} == {first["oge"],new["oge"]}
    if platform == "instagram":
        assert len(rig.ig_kapsayicilari(ag)) == 2
        assert all(x["poster"] == first["poster"] for x in ledger.values())
    else:
        assert len(rig.yt_yuklemeleri(ag)) == 2
    stale = dict(new,id=ID3)
    stale["tekrar"] = dg.tekrar_izni(stale, first["id"], 2, "e"*32)
    with pytest.raises(dg.Hata):
        add(stale)
    for path in (dg.DEFTER, dg.KOMUT):
        public = git(bare, "show","main:"+path)
        assert "PRIVATE DRAFT" not in public and "https://" not in public and '"metin"' not in public


def test_missing_ledger_prevents_cancel_confirmation(tmp_path):
    import panel_komut as pk
    k = cut()
    k.pop("metin")
    cancel = {**{a:k[a] for a in ("oge","ad","dil","son","olusturma","kim")},
              "id":"c"*32,"hedef":k["id"],"tur":"komixi_iptal"}
    (tmp_path/pk.KOMUT_AD).write_text(json.dumps({"komutlar":[k,cancel]}))
    pk.komutlari_isle(tmp_path,AN,lambda _:pytest.fail("dispatch"),dry_run=False)
    s = pk.sonuclari_oku(tmp_path)
    assert s[cancel["id"]]["durum"] == "atlandi"
    assert s[k["id"]]["durum"] == "elle_bak"


@pytest.mark.parametrize("tur", ["simdi_paylas", "kesit_paylas", "komixi_paylas"])
def test_deployment_gate_rejects_valid_publication_requests(monkeypatch, tur):
    from panel.yazici_istemci import yeni_istek
    from test_komixi_paylas import kkomut
    if tur == "kesit_paylas":
        k = cut()
    elif tur == "komixi_paylas":
        k = kkomut()
    else:
        k = {"id":"a"*32, "tur":tur, "oge":"news", "dil":"tr", "ad":"x",
             "olusturma":AN.isoformat(), "son":(AN+timedelta(hours=6)).isoformat(), "kim":"test"}
    request = yeni_istek("komut_ekle", dg.KOMUT, "publish test", "test", komut=k)
    monkeypatch.delenv("PANEL_YAYIN_ETKIN", raising=False)
    dg.istek_dogrula(request)
    monkeypatch.setenv("PANEL_YAYIN_ETKIN", "0")
    with pytest.raises(dg.Hata, match="Panelden sosyal"):
        dg.istek_dogrula(request)
    monkeypatch.setenv("PANEL_YAYIN_ETKIN", "1")
    dg.istek_dogrula(request)


@pytest.mark.parametrize("tur", ["simdi_paylas", "yayin_guncelle", "yayin_geri_al"])
@pytest.mark.parametrize("flag", [None, "", "0", "1"])
@pytest.mark.parametrize("dry", [False, True])
def test_legacy_dispatch_gate_preserves_scheduled_news(tmp_path, monkeypatch, flag, dry, tur):
    import sosyal_yayinla as sy
    settings, content = tmp_path/"settings", tmp_path/"content"
    settings.write_text("{}")
    content.write_text("[]")
    monkeypatch.setattr(sy, "AYAR", settings)
    monkeypatch.setattr(sy, "ICERIK", content)
    monkeypatch.setattr(sy, "KOK", tmp_path)
    monkeypatch.setattr(sy, "elle_haberler", lambda *a: [])
    monkeypatch.setattr(sy.sk, "adaylar", lambda *a: [])
    monkeypatch.setattr(sy, "sirlari_oku", lambda: {})
    monkeypatch.setattr(sy, "yt_kapaklari_guncelle", lambda **kw: None)
    calls = []
    monkeypatch.setattr(sy, "panel_paylas", lambda *a, **kw: calls.append("panel") or ("tamam", ""))
    monkeypatch.setattr(sy, "calistir", lambda *a, **kw: calls.append("scheduled") or (0, [], []))
    monkeypatch.setattr(sy, "yayin_komutu_yurut",
                        lambda *a, **kw: calls.append("metadata") or ("tamam", {}))
    outcomes = []
    monkeypatch.setattr(sy.panel_komut, "komutlari_isle",
                        lambda path, now, run, **kw: outcomes.append(run({"tur":tur})))
    if flag is None:
        monkeypatch.delenv("PANEL_YAYIN_ETKIN", raising=False)
    else:
        monkeypatch.setenv("PANEL_YAYIN_ETKIN", flag)
    assert sy.main(["--kuru"] if dry else []) == 0
    metadata = tur != "simdi_paylas"
    allowed = metadata or dry or flag == "1"
    assert calls == (["metadata" if metadata else "panel", "scheduled"] if allowed else ["scheduled"])
    assert outcomes[0][0] == ("tamam" if allowed else "atlandi")
    if not allowed:
        assert "Panelden sosyal" in outcomes[0][1]


@pytest.mark.parametrize("tur", ["komixi_iptal", "yayin_guncelle", "yayin_geri_al"])
def test_deployment_gate_allows_cancel_and_metadata(monkeypatch, tur):
    from panel.yazici_istemci import yeni_istek
    from test_komixi_paylas import ikomut
    from test_yayin_komut import guncelle, geri_al
    k = {"komixi_iptal": ikomut, "yayin_guncelle": guncelle, "yayin_geri_al": geri_al}[tur]()
    k.update(olusturma=AN.isoformat(), son=(AN+timedelta(hours=6)).isoformat())
    request = yeni_istek("komut_ekle", dg.KOMUT, "allowed test", "test", komut=k)
    monkeypatch.setenv("PANEL_YAYIN_ETKIN", "0")
    dg.istek_dogrula(request)
