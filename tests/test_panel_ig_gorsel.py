"""Offline image bridge, approval, delivery and ledger tests."""
import asyncio
import hashlib
import io
import json

import pytest
from PIL import Image

import test_kesit_paylas as base
import test_panel_tekrar as backend
from test_panel_tekrar import p as panel_fixture  # noqa: F401
from test_panel_ajan_kesit import ajan, ortam, pa  # noqa: F401
from test_panel_yayin_guvenligi import AN, dg_git, repo

dg, sy = base.dg, base.sy
CAPTION = "  onaylı #etiket\nİkinci satır!  "


def jpeg(i):
    b = io.BytesIO()
    Image.new("RGB", (320, 320), (i * 20, 55, 128)).save(b, "JPEG")
    return b.getvalue()


def digest(data):
    return hashlib.sha256(data).hexdigest()


DATA = {digest(blob): blob for blob in map(jpeg, range(11))}


def command(n=2, images=None):
    images = list(DATA)[:n] if images is None else images
    sha = digest(("ig-jpeg-v1:" + ",".join(images)).encode("ascii"))
    k = base.kkomut(platformlar=["instagram"], kip="simdi", sha=sha, poster=False, olusturma=AN,
                    metin=dict(baslik="", aciklama=CAPTION, etiketler=[]))
    return dict(k, ad="instagram_gorsel" if len(images) == 1 else "instagram_album", gorseller=images)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_IG_GORSEL_V1", "1")
    r = base.KesitPaylas()
    r.kayit = tmp_path / "ledger.json"
    r.kayit.write_text("{}")
    return r


class Ag(base.Ag):
    def __init__(self):
        super().__init__()
        self.posts = []
        self.owner = "17841"
        self.files = dict(DATA)
        self.fail = 0

    def indir(self, url, azami=None):
        self.indirilen_url.append(url)
        assert url.startswith(base.TABAN + "kesit-") and url.endswith(".jpg")
        return self.files[url[-68:-4]]

    def istek(self, method, url, **kw):
        if method == "GET" and "/me?" in url:
            return 200, {"id": self.owner}
        if method == "GET" and "fields=status_code" in url:
            return 200, {"status_code": "FINISHED"}
        if method == "GET" and "fields=permalink" in url:
            return 200, {}
        if method == "POST" and url.endswith(("/media", "/media_publish")):
            assert "/17841/" in url
            data = dict(kw["veri"])
            assert data.pop("access_token")
            self.posts.append((url.split("/")[-1], data))
            if self.fail == len(self.posts):
                raise TimeoutError("PRIVATE")
            return 200, {"id": str(100 + len(self.posts))}
        return super().istek(method, url, **kw)


@pytest.mark.parametrize("n", [1, 2, 10])
def test_order_caption_and_no_replay(rig, n):
    k, ag = command(n), Ag()
    assert dg.gorsel_ozeti(k["gorseller"]) == k["video_sha256"]
    assert not dg.komut_hatasi(k, yeni=True)
    assert base.pk.komut_gecerli({a:b for a,b in k.items() if a != "metin"})
    assert rig.paylas(k, ag)[0] == "tamam"
    urls = [base.TABAN + "kesit-" + s + ".jpg" for s in k["gorseller"]]
    if n == 1:
        assert ag.posts[:-1] == [("media", dict(image_url=urls[0], caption=CAPTION))]
    else:
        assert ag.posts[:-2] == [("media", dict(image_url=u, is_carousel_item="true")) for u in urls]
        assert ag.posts[-2] == ("media", dict(media_type="CAROUSEL", caption=CAPTION,
                                               children=",".join(str(101+i) for i in range(n))))
    assert ag.posts[-1] == ("media_publish", dict(creation_id=str(99+len(ag.posts))))
    assert all(ag.indirilen_url.count(url) >= 3 for url in urls)
    rec, = rig.kayitlar().values()
    assert rec["bicim"] == k["ad"][10:] and rec["ad"] == k["ad"] and rec["gorseller"] == k["gorseller"]
    assert "poster" not in rec and "onaylı" not in str(rec) and "https" not in str(rec)
    before = list(ag.posts)
    assert rig.paylas(k, ag)[0] != "tamam" and before == ag.posts


def test_schema_and_approval(rig):
    k = command()
    for bad in [command(0), command(11), dict(k, gorseller=k["gorseller"][::-1]), dict(k, ad="instagram_gorsel"),
                dict(k, ad="instagram_reel"), dict(k, poster="a"*64+".jpg"), dict(k, ham_sha256="b"*64),
                dict(k, gorseller=[None]), dict(k, kanal="komixi"), dict(k, platformlar=["youtube"]),
                dict(k, gorseller=None), dict(k, hesaplar={})]:
        assert dg.komut_hatasi(bad, yeni=True)
        assert not base.pk.komut_gecerli(bad)
        ag = Ag()
        assert rig.paylas(bad, ag)[0] != "tamam" and not ag.posts
    k["tekrar"] = dg.tekrar_izni(k, base.ID3, 2, base.ID2)
    changed = command(images=k["gorseller"][::-1])
    assert dg.komut_hatasi(dict(changed, tekrar=k["tekrar"]), yeni=True)


def test_capability_and_account(rig, monkeypatch):
    k, ag = command(), Ag()
    settings = rig.ayar_()
    secrets = {**base.SIRLAR, **base.KLIP_SIRLARI}
    ready = {"surum":1, "hedef_ozeti":dg.yayin_hedef_ozeti(settings)}
    monkeypatch.setattr(sy, "_panel_oku", lambda _: dict(ready))
    assert not sy.panel_yayin_hazir(settings, secrets, ag)
    ready["ig_gorsel_v1"] = True
    assert sy.panel_yayin_hazir(settings, secrets, ag)
    monkeypatch.delenv("PANEL_IG_GORSEL_V1")
    assert rig.paylas(k, ag)[0] == "bekle" and not ag.posts
    monkeypatch.setenv("PANEL_IG_GORSEL_V1", "1")
    ag.owner = "99999"
    assert rig.paylas(k, ag)[0] != "tamam" and not ag.posts


@pytest.mark.parametrize("step", [1, 2, 3, 4])
def test_ambiguous_never_resumed(rig, step):
    k, ag = command(), Ag()
    ag.fail = step
    assert rig.paylas(k, ag)[0] == "elle_bak"
    assert "PRIVATE" not in str(rig.kayitlar())
    assert rig.paylas(k, ag)[0] != "tamam" and len(ag.posts) == step


@pytest.mark.parametrize("count,step", [(1, 1), (1, 2), (2, 1), (2, 2), (2, 3), (2, 4)])
@pytest.mark.parametrize("cancel", [True, None])
def test_cancel_after_each_durable_intent(rig, count, step, cancel):
    k, ag, attempted = command(count), Ag(), []

    def save(key, rec):
        if rec["asama"] in ("gorsel_denendi", "yayim_denendi"):
            attempted.append(rec["asama"])
        return base.kaydet(rig.kayit)(key, rec)

    result = rig.paylas(k, ag, save=save, iptal_denetle=lambda _: cancel if len(attempted) == step else False)
    assert result[0] == ("iptal" if cancel else "gonderilmedi")
    rec, = rig.kayitlar().values()
    assert (rec["asama"], rec["durum"]) == ("durdu", "gonderilmedi")
    dg.yayin_kontrol(dict(k, id=base.ID2), [], {}, rig.kayitlar())
    assert len(ag.posts) == step - 1
    assert rig.paylas(k, ag)[0] != "tamam" and len(ag.posts) == step - 1


def test_integrity_and_type(rig):
    k, ag = command(), Ag()
    ag.files[k["gorseller"][1]] = DATA[k["gorseller"][0]]
    assert rig.paylas(k, ag)[0] != "tamam" and not ag.posts
    fake = b"\xff\xd8\xffgarbage\xff\xd9"
    ag.files[digest(fake)] = fake
    assert rig.paylas(command(images=[digest(fake)]), ag)[0] != "tamam" and not ag.posts
    assert not rig.kayitlar()


def job(k):
    return dict(oge="kesit:"+base.TASLAK, taslak=base.TASLAK, komut=k["id"], ad=k["ad"],
                gorseller=k["gorseller"], video_sha256=k["video_sha256"])


@pytest.mark.parametrize("n", [1, 2, 10])
def test_agent_authorized_transfer(rig, ortam, monkeypatch, n):
    k = command(n)
    i = pa.Istemci("https://panel.invalid", "fixture")
    calls = []

    def get(kid, sha):
        calls.append((kid, sha, len(ortam["scp"])))
        return DATA[sha]

    monkeypatch.setattr(i, "yayin_gorsel_al", get)
    assert ajan(i).is_kesit_hazirla(job(k)) == {"durum":"hazir"}
    assert [(name, sha) for name, sha, _ in ortam["scp"]] == [("kesit-"+s+".jpg", s) for s in k["gorseller"]]
    assert all((k["id"], sha, j) in calls for j, sha in enumerate(k["gorseller"]))
    assert ortam["tur"] == 1


def test_agent_abort(rig, ortam, monkeypatch):
    k = command()
    i = pa.Istemci("https://panel.invalid", "fixture")

    def revoked(kid, sha):
        if ortam["scp"]:
            raise pa.Kalici("inactive")
        return DATA[sha]

    monkeypatch.setattr(i, "yayin_gorsel_al", lambda kid, sha: b"corrupt")
    for bad in [job(k), dict(job(k), mp4="x"), dict(job(k), gorseller=k["gorseller"][::-1]),
                dict(job(k), komut="../bad"), dict(job(k), ad="instagram_gorsel")]:
        with pytest.raises(pa.Kalici):
            ajan(i).is_kesit_hazirla(bad)
    assert not ortam["scp"]
    monkeypatch.setattr(i, "yayin_gorsel_al", revoked)
    with pytest.raises(pa.Kalici):
        ajan(i).is_kesit_hazirla(job(k))
    assert len(ortam["scp"]) == 1 and not ortam["tur"]


def test_scoped_request_and_disable(rig, ortam, monkeypatch):
    k = command(1)
    i = pa.Istemci("https://panel.invalid", "fixture")
    sha = k["gorseller"][0]
    seen = []

    class Reply(io.BytesIO):
        status = 200

    class Opener:
        def open(self, req, timeout):
            seen.append(req.full_url)
            assert req.get_header("Authorization") == "Bearer fixture"
            return Reply(DATA[sha])

    def build(handler):
        assert handler().redirect_request() is None
        return Opener()

    monkeypatch.setattr(pa.urllib.request, "build_opener", build)
    assert i.yayin_gorsel_al(k["id"], sha) == DATA[sha]
    assert seen == [f"https://panel.invalid/ajan/kesit/yayin-gorsel/{k['id']}/{sha}.jpg"]
    monkeypatch.delenv("PANEL_IG_GORSEL_V1")
    with pytest.raises(pa.Kalici):
        ajan(i).is_kesit_hazirla(job(k))
    assert not ortam["scp"] and len(seen) == 1


@pytest.mark.parametrize("revoke_after", [None, 0, 1, 2])
def test_panel_job_to_agent_route(rig, panel_fixture, ortam, monkeypatch, revoke_after):
    """Run the actual panel approval, job and authenticated JPEG handler in memory."""
    p = panel_fixture
    p.komixi.ozet = digest(b"fixture")
    backend.image_catalog(p, 2)
    shas = backend.image_ledger(p, list(DATA.values())[:2])
    t, k = backend.image_approved(p)
    backend.kesit.paylasim_onaylandi(p, k, "test", dict(durum="bekliyor"))
    payload = p.komixi._isler[-1]["veri"]
    responses = []

    class Opener:
        def open(self, req, timeout):
            prefix = f"https://panel.invalid/ajan/kesit/yayin-gorsel/{k['id']}/"
            assert req.full_url.startswith(prefix) and req.full_url.endswith(".jpg")
            sha = req.full_url[len(prefix):-4]
            if revoke_after == len(ortam["scp"]):
                backend.tekrar._iptal_al(p, t["id"], k["id"])
            scope = dict(backend.request(p).scope, method="GET",
                         headers=[(b"authorization", req.get_header("Authorization").encode())],
                         path_params={"komut": k["id"], "sha256": sha})
            result = asyncio.run(backend.kesit.ajan_yayin_gorsel(backend.Request(scope)))
            responses.append(result.status_code)
            if result.status_code == 200:
                assert result.headers["cache-control"] == "private, no-store"
            reply = io.BytesIO(result.body)
            reply.status = result.status_code
            return reply

    monkeypatch.setattr(pa.urllib.request, "build_opener", lambda *args: Opener())
    agent = ajan(pa.Istemci("https://panel.invalid", "fixture"))
    if revoke_after is None:
        assert agent.is_kesit_hazirla(payload) == {"durum": "hazir"}
        assert responses == [200] * 5 and ortam["tur"] == 1
    else:
        with pytest.raises(pa.Kalici):
            agent.is_kesit_hazirla(payload)
        assert responses[-1] == 404 and not ortam["tur"]
    assert [(ad, sha) for ad, sha, _ in ortam["scp"]] == [
        ("kesit-" + s + ".jpg", s) for s in shas[:revoke_after]]


def test_generation_and_cas(rig, tmp_path):
    first, ag = command(), Ag()
    git, local, bare, queued = repo(tmp_path, first, rig.ayar_())
    rig.kayit = local / dg.DEFTER

    def send(k, q):
        return rig.paylas(k, ag, simdi=AN, save=dg_git.Rezervasyon(local, q))[0]

    assert send(first, queued) == "tamam"
    new = dict(first, id=base.ID2, oge="kesit-"+base.ID3, metin=dict(first["metin"], aciklama="NEW PRIVATE"))
    new["metin_ozeti"] = dg._metin_ozeti(new["metin"])
    new["tekrar"] = dg.tekrar_izni(new, first["id"], 2, "f"*32)
    saved = rig.kayitlar()
    rec, = saved.values()
    for field, value in (("ad","instagram_reel"), ("gorseller",first["gorseller"][::-1]), ("bicim","reel")):
        with pytest.raises(dg.Hata):
            dg.yayin_kontrol(new, [], {}, {"other":dict(rec, **{field:value})})
    q = local / dg.KOMUT
    public = dg.uygula(dg.KOMUT, q.read_text(encoding="utf8"), {"tur":"komut","komut":new}, kok=local)
    q.write_text(public, encoding="utf8")
    git(local, "commit", "-am", "synthetic approval")
    git(local, "push", "origin", "main")
    redacted = json.loads(public)["komutlar"][-1]
    assert "metin" not in redacted and send(new, redacted) == "tamam"
    assert send(new, redacted) != "tamam" and len(ag.posts) == 8
    ledger = git(bare, "show", "main:"+dg.DEFTER)
    assert "PRIVATE" not in ledger and "https" not in ledger
    assert {r["nesil"] for r in json.loads(ledger).values()} == {1, 2}


@pytest.mark.parametrize("step", [1, 2, 3, 4])
def test_no_provider_call_without_acknowledged_write(rig, step):
    k, ag = command(), Ag()
    calls = []

    def save(key, r):
        if r["asama"] in ("gorsel_denendi", "yayim_denendi"):
            calls.append(r["asama"])
        return False if len(calls) == step else base.kaydet(rig.kayit)(key, r)

    assert rig.paylas(k, ag, save=save)[0] == "elle_bak" and len(ag.posts) == step - 1
    assert rig.paylas(k, ag)[0] != "tamam" and len(ag.posts) == step - 1


@pytest.mark.parametrize("step", [1, 2, 3, 4])
@pytest.mark.parametrize("error", [OSError, sy.PaylasimHatasi, sy.http.client.IncompleteRead])
def test_redownload_failure_before_post(rig, step, error):
    k, ag = command(), Ag()

    def unavailable(*args, **kwargs):
        raise error(b"PRIVATE")

    def save(key, rec):
        if ((rec["asama"] == "gorsel_denendi" and rec["sira"] == step)
                or (rec["asama"] == "yayim_denendi" and step == 4)):
            ag.indir = unavailable
        return base.kaydet(rig.kayit)(key, rec)

    status, msg = rig.paylas(k, ag, save=save)
    assert status == "gonderilmedi" and "PRIVATE" not in str(msg)
    assert [p[0] for p in ag.posts] == ["media"] * (step - 1)
    rec, = rig.kayitlar().values()
    assert (rec["asama"], rec["durum"], rec["durdurma"]) == ("durdu", "gonderilmedi", "denetlenemedi")
    assert rig.paylas(k, ag)[0] != "tamam" and len(ag.posts) == step - 1


@pytest.mark.parametrize("step", [1, 2, 3, 4])
def test_changed_bytes_after_preflight(rig, step):
    k, ag = command(), Ag()
    idx = 1 if step == 2 else 0

    def save(key, rec):
        if ((rec["asama"] == "gorsel_denendi" and rec["sira"] == step)
                or (rec["asama"] == "yayim_denendi" and step == 4)):
            ag.files[k["gorseller"][idx]] = jpeg(10)
        return base.kaydet(rig.kayit)(key, rec)

    assert rig.paylas(k, ag, save=save)[0] != "tamam" and len(ag.posts) == step - 1


@pytest.mark.parametrize("result", ["PUBLISHED", "ERROR", "EXPIRED"])
def test_non_finished_container_holds(rig, monkeypatch, result):
    k, ag = command(), Ag()
    monkeypatch.setattr(sy, "ig_durum", lambda *_: result)
    assert rig.paylas(k, ag)[0] == "elle_bak" and len(ag.posts) == 1


def test_repeated_child_id_holds(rig, monkeypatch):
    k, ag = command(), Ag()
    original = ag.istek

    def duplicate(method, url, **kw):
        response = original(method, url, **kw)
        return (200, {"id":"101"}) if url.endswith("/media") else response

    monkeypatch.setattr(ag, "istek", duplicate)
    assert rig.paylas(k, ag)[0] == "elle_bak" and len(ag.posts) == 2


@pytest.mark.parametrize("error", [pa.ky.Hata, OSError, pa.subprocess.SubprocessError])
def test_agent_transient_transfer_rechecks_authority(rig, ortam, monkeypatch, error):
    k = command()
    i = pa.Istemci("https://panel.invalid", "fixture")
    calls = []

    def failed(*args):
        calls.append(1)
        raise error("PRIVATE")

    monkeypatch.setattr(i, "yayin_gorsel_al", lambda kid, sha: DATA[sha])
    monkeypatch.setattr(pa.ky, "scp_yukle", failed)
    with pytest.raises(pa.Gecici) as e:
        ajan(i).is_kesit_hazirla(job(k))
    assert "PRIVATE" not in str(e.value) and calls == [1] and not ortam["tur"]
    def revoked(*args):
        raise pa.Kalici("cancelled")
    monkeypatch.setattr(i, "yayin_gorsel_al", revoked)
    with pytest.raises(pa.Kalici):
        ajan(i).is_kesit_hazirla(job(k))
    assert calls == [1] and not ortam["tur"]


def test_agent_mid_transfer_transport_error_is_transient(rig, ortam, monkeypatch):
    k = command()
    i = pa.Istemci("https://panel.invalid", "fixture")

    def broken(kid, sha):
        if ortam["scp"]:
            raise pa.Gecici("failed")
        return DATA[sha]

    monkeypatch.setattr(i, "yayin_gorsel_al", broken)
    with pytest.raises(pa.Gecici):
        ajan(i).is_kesit_hazirla(job(k))
    assert len(ortam["scp"]) == 1 and not ortam["tur"]


@pytest.mark.parametrize("size,mode", [((319,319),"RGB"), ((320,600),"RGB"), ((1441,1441),"RGB"), ((320,320),"CMYK")])
def test_invalid_panel_jpeg(rig, size, mode):
    b = io.BytesIO()
    Image.new(mode, size).save(b,"JPEG")
    data = b.getvalue()
    ag = Ag()
    ag.files[digest(data)] = data
    assert rig.paylas(command(images=[digest(data)]), ag)[0] == "atlandi"
    assert not ag.posts and not rig.kayitlar()


def test_no_image_redirect(monkeypatch):
    def block(*args, **kwargs):
        raise AssertionError("unexpected default redirect transport")

    class Opener:
        def open(self, req, timeout):
            raise OSError("synthetic")

    def build(handler):
        assert handler().redirect_request() is None
        return Opener()

    monkeypatch.setattr(sy.urllib.request, "urlopen", block)
    monkeypatch.setattr(sy.urllib.request, "build_opener", build)
    with pytest.raises(sy.PaylasimHatasi):
        sy.Ag().indir(base.TABAN + "kesit-" + "a"*64 + ".jpg", azami=base.ks.JPEG_SINIR)


@pytest.mark.parametrize("error", [pa.ky.Hata, OSError, pa.subprocess.SubprocessError])
def test_trigger_fallback_after_transfer(rig, ortam, monkeypatch, error):
    i = pa.Istemci("https://panel.invalid", "fixture")
    monkeypatch.setattr(i, "yayin_gorsel_al", lambda kid, sha: DATA[sha])
    log = []
    monkeypatch.setattr(pa, "gunluk", log.append)

    def failed():
        raise error("PRIVATE")

    monkeypatch.setattr(pa.ky, "paylasim_turu_baslat", failed)
    assert ajan(i).is_kesit_hazirla(job(command())) == {"durum": "hazir"}
    assert len(ortam["scp"]) == 2 and len(log) == 1 and "PRIVATE" not in str(log)


@pytest.mark.parametrize("signal", [True, None, OSError])
def test_between_children(rig, signal):
    k, ag = command(3), Ag()

    def check(_):
        if not ag.posts:
            return False
        if signal is OSError:
            raise OSError("PRIVATE")
        return signal

    status, msg = rig.paylas(k, ag, iptal_denetle=check)
    assert status == ("iptal" if signal is True else "gonderilmedi")
    assert [p[0] for p in ag.posts] == ["media"] and "PRIVATE" not in str(msg)
    rec, = rig.kayitlar().values()
    assert (rec["asama"], rec["durum"]) == ("durdu", "gonderilmedi")
    assert rig.paylas(k, ag)[0] != "tamam" and len(ag.posts) == 1


@pytest.mark.parametrize("conflict", [False, True])
def test_concurrent_cancellation_releases_only_unchanged_owner(rig, tmp_path, conflict):
    k, ag = command(), Ag()
    git, local, bare, q = repo(tmp_path, k, rig.ayar_())
    rig.kayit = local / dg.DEFTER
    save = dg_git.Rezervasyon(local, q)

    def check(_):
        if not ag.posts:
            return False
        other = tmp_path / "other"
        git(tmp_path, "clone", str(bare), str(other))
        git(other, "config", "user.name", "race")
        git(other, "config", "user.email", "race@example.invalid")
        cancel = {**{a:q[a] for a in ("oge","dil","son","olusturma","kim")},
                  "id":"c"*32, "ad":"youtube", "hedef":q["id"], "tur":"komixi_iptal"}
        (other/dg.KOMUT).write_text(json.dumps({"komutlar":[q,cancel]}))
        if conflict:
            ledger = rig.kayitlar()
            next(iter(ledger.values()))["sahip"] = "d"*32
            (other/dg.DEFTER).write_text(json.dumps(ledger))
        git(other, "commit", "-am", "synthetic cancellation")
        git(other, "push", "origin", "main")
        return k["id"] in sy.panel_komut.uzak_iptal_hedefleri(local)

    status, _ = rig.paylas(k, ag, simdi=AN, save=save, iptal_denetle=check)
    assert status == ("elle_bak" if conflict else "iptal")
    assert [p[0] for p in ag.posts] == ["media"]
    rec, = json.loads(git(bare,"show","main:"+dg.DEFTER)).values()
    assert rec["asama"] == ("gorsel_denendi" if conflict else "durdu")
    if conflict:
        assert rec["sahip"] == "d"*32


@pytest.mark.parametrize("fault", ["missing_opt_in", "wrong_origin", "scp", "substitution", "success"])
def test_pc_preflight_without_dispatch(ortam, monkeypatch, capsys, fault):
    sent, read = {}, []
    monkeypatch.setattr(pa, "tek_kopya", lambda: pytest.fail("real agent"))
    monkeypatch.setattr(pa.ky, "paylasim_turu_baslat", lambda: pytest.fail("dispatch"))
    monkeypatch.setattr(pa.ky, "manifest_yolu", lambda: ortam["calisma"] / "manifest.json")
    monkeypatch.setattr(pa.ks, "yukle", lambda path: {"taban": "http://bad.invalid/" if fault == "wrong_origin"
                                                   else pa.ks.TABAN_VARSAYILAN})

    def transfer(local, target, name):
        if fault == "scp":
            raise pa.ky.Hata("PRIVATE")
        sent[name] = local.read_bytes()
        assert name == "kesit-" + digest(sent[name]) + ".jpg"

    class Opener:
        def open(self, url, timeout):
            name, = sent
            assert url == pa.ks.TABAN_VARSAYILAN + name
            read.append(name)
            data = sent[name]
            if fault == "substitution":
                data = data[:-4] + bytes([data[-4] ^ 1]) + data[-3:]
            reply = io.BytesIO(data)
            reply.status = 200
            return reply

    monkeypatch.setattr(pa.ky, "scp_yukle", transfer)
    monkeypatch.setattr(pa.urllib.request, "build_opener", lambda handler: Opener())
    args = ["gorsel-denetle"] + ([] if fault == "missing_opt_in" else ["--genel-deneme-onayi"])
    assert pa.main(args) == (0 if fault == "success" else 1)
    assert len(sent) == len(read) == int(fault in ("substitution", "success"))
    output = capsys.readouterr().out
    assert "PRIVATE" not in output and "https://" not in output


@pytest.mark.parametrize("signal", [True, None])
def test_last_guard_durable_queue_result(rig, tmp_path, signal):
    k, ag = command(1), Ag()
    git, local, bare, q = repo(tmp_path, k, rig.ayar_())
    rig.kayit = local / dg.DEFTER
    save = dg_git.Rezervasyon(local, q)

    def check(_):
        return signal if any(rec["asama"] == "yayim_denendi" for rec in rig.kayitlar().values()) else False

    def dispatch(_):
        return rig.paylas(k, ag, simdi=AN, save=save, iptal_denetle=check)

    def run():
        return sy.panel_komut.komutlari_isle(local/"sosyal", AN, dispatch, dry_run=False)

    expected = "iptal" if signal else "gonderilmedi"
    assert run()[0]["durum"] == expected
    assert run() == [] and [p[0] for p in ag.posts] == ["media"]
    assert sy.panel_komut.kurtar(local/"sosyal", q) == {"instagram": expected}
    rec, = json.loads(git(bare, "show", "main:"+dg.DEFTER)).values()
    assert (rec["asama"], rec["durum"]) == ("durdu", "gonderilmedi")
    assert rec["durdurma"] == ("iptal" if signal else "denetlenemedi")
