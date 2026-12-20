"""Offline repost drafts: synthetic bytes, catalog and writer repository only."""
import asyncio
import copy
import os
import sqlite3
import hashlib
import io
import json
import subprocess
import shutil
import sys
from pathlib import Path
from datetime import timedelta
from types import SimpleNamespace

import pytest
from starlette.requests import Request

from panel import app as A, dogrula as dg, kesit, komixi_c, tekrar, yayinda, denetim, yazici, yazici_istemci, yazma
from test_panel_yazma import ortam, giris, jeton, bas, git  # noqa: F401

VID = "AbCdEfGhIjK"
ACCOUNT = "ctrl_agame_youtube"
INFO = dict(sure=24.0, genislik=360, yukseklik=640, fps=30.0, ses=True, bicim="mp4")


def put(p, name, obj):
    path = p.kok / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf8")


def catalog(p, *, visibility="public", age=0, ig=False, status="tamam"):
    now = dg.iso(dg.simdi() - timedelta(hours=age))
    channel = "UC"+"b"*22
    put(p, "sosyal/marka-kimlik.json", {"hesaplar":{
        "tr":{"marka":"ctrl-agame","youtube_kanal_kimligi":channel},
        "klip":{"marka":"komixi","youtube_kanal_kimligi":"UC"+"a"*22}}})
    h = dict(platform="instagram" if ig else "youtube", hesap="ctrl_agame", dil="tr",
             kanal_kimligi=channel, hesap_kimligi="17841" if ig else channel,
             durum=status, guncelleme=now, ogeler=[dict(kimlik="12345" if ig else VID, kanal_kimligi=channel,
             baslik="Original", aciklama="Original description", gorunurluk=visibility,
             gorunurluk_olculdu=now, url="https://www.instagram.com/reel/abc/" if ig else "https://youtu.be/"+VID)])
    put(p, "sosyal/kanal-liste.json", dict(guncelleme=now, hesaplar={"ctrl_agame_instagram" if ig else ACCOUNT:h}))


def approved_media(p, data=b"synthetic approved bytes", *, title="Original", platform="youtube"):
    sha = hashlib.sha256(data).hexdigest()
    d = kesit.depo(p)
    (d.kok / "medya" / (sha+".mp4")).write_bytes(data)
    rec = dict(id="kesit-"+"a"*32, panel_komut="a"*32, platform=platform, hesap="tr", dil="tr",
               kimlik="12345" if platform == "instagram" else VID, durum="tamam", dogrulandi=True, video_sha256=sha, ham_sha256=sha,
               gizlilik="public", nesil=1, hesap_kimligi="17841" if platform == "instagram" else "UC"+"b"*22,
               metin_ozeti=dg._metin_ozeti(dict(baslik=title, aciklama="", etiketler=[])))
    if platform == "instagram":
        rec["poster"] = hashlib.sha256(b"approved poster").hexdigest()+".jpg"
        (d.kok/"medya"/rec["poster"]).write_bytes(b"approved poster")
    put(p, dg.DEFTER, {rec["id"]+"|tr|"+platform+("|reel" if platform == "instagram" else "|short"):rec})
    return sha


def replacement(p, data=b"replacement synthetic bytes", identifier="c"*32):
    sha = hashlib.sha256(data).hexdigest()
    d = kesit.depo(p)
    (d.kok/"medya"/(sha+".mp4")).write_bytes(data)
    poster = hashlib.sha256(b"poster").hexdigest()+".jpg"
    (d.kok/"medya"/poster).write_bytes(b"poster")
    t = kesit.yeni_taslak(identifier, dict(parmak_izi="test",boyut=len(data),kanal="ctrl-agame"), INFO, sha, "test")
    t.update(durum="duzenle", etkin_surum=1)
    t["surumler"] = [dict(no=1,mp4=sha+".mp4",sha256=sha,poster=poster,**INFO)]
    d.kaydet(t)
    return t


@pytest.fixture()
def p(tmp_path, monkeypatch):
    p = SimpleNamespace(kok=tmp_path/"repo",veri_klasor=tmp_path/"veri")
    p.komixi = komixi_c.Merkez(p.veri_klasor/"komixi", "")
    put(p, dg.AYAR, {"klip":{"youtube_kanal_kimligi":"UC"+"a"*22},
                      "hesaplar":{"tr":{"youtube_kanal_kimligi":"UC"+"b"*22,"instagram_kullanici_kimligi":"17841"}}})
    put(p, dg.DEFTER, {})
    monkeypatch.setattr(kesit, "ffprobe_oku", lambda path: dict(INFO))
    catalog(p)
    return p


def request(p, cookie="one"):
    return Request({"type":"http", "method":"POST", "path":"/tekrar", "headers":[(b"cookie",(A.CEREZ+"="+cookie).encode())],
                    "app":SimpleNamespace(state=SimpleNamespace(panel=p))})


def test_private_fresh_identity_and_immutable_original(p):
    sha = approved_media(p)
    original = (p.kok/dg.DEFTER).read_bytes()
    t = tekrar.yeni(p, ACCOUNT, VID)
    assert t["id"] != "a"*32 and t["medya"]["sha256"] == sha
    assert t["kaynak"]["medya_sha256"] == sha and t["kaynak"]["gorunurluk"] == "public"
    assert kesit.depo(p).taslaklar() == []
    tekrar.kaydet(p,t["id"],tekrar.rev(t),dict(baslik="Edited",aciklama="Changed",etiketler=["#oyun"]),["youtube"])
    assert (p.kok/dg.DEFTER).read_bytes() == original
    assert not (p.kok/dg.KOMUT).exists()
    changed = copy.deepcopy(t)
    changed["kaynak"]["kimlik"] = "different"
    with pytest.raises(dg.Hata, match="değiştirilemez"):
        tekrar.depo(p).yaz(changed)


def test_unavailable_unverified_or_changed_media_requires_replacement(p):
    sha = approved_media(p)
    (kesit.depo(p).kok/"medya"/(sha+".mp4")).write_bytes(b"changed bytes")
    t = tekrar.yeni(p,ACCOUNT,VID)
    assert t["medya"] is None and "yeni video" in t["hata"]
    with pytest.raises(dg.Hata,match="video"):
        tekrar.komut_hazirla(p,t,"youtube")
    for bad in ("https://example.invalid/video.mp4", "../source", "a"*32):
        with pytest.raises(dg.Hata):
            tekrar.degistir(p,t["id"],tekrar.rev(t),bad)
    s = replacement(p)
    t = tekrar.degistir(p,t["id"],tekrar.rev(t),s["id"])
    assert t["medya"]["sha256"] == kesit.etkin_surum(s)["sha256"]
    assert "tekrar" not in tekrar.komut_hazirla(p,t,"youtube")


@pytest.mark.parametrize("mutation", ["text","targets","media"])
def test_any_draft_change_invalidates_old_confirmation(p,mutation):
    approved_media(p)
    t = tekrar.yeni(p,ACCOUNT,VID)
    req = request(p)
    _, k, token = tekrar._onizleme(req,t["id"],tekrar.rev(t),"youtube")
    if mutation == "media":
        s = replacement(p)
        tekrar.degistir(p,t["id"],tekrar.rev(t),s["id"])
    else:
        tekrar.kaydet(p,t["id"],tekrar.rev(t),dict(t["metin"],baslik="Changed" if mutation=="text" else "Original"),
                      ["youtube","instagram"] if mutation=="targets" else ["youtube"])
    with pytest.raises(dg.Hata,match="Taslak değişti"):
        tekrar._onay_hazirla(req,t["id"],token)
    assert kesit.depo(p).taslak(k["oge"][6:]) is None


def test_latest_generation_double_confirmation_and_readonly_delivery(p):
    approved_media(p)
    t = tekrar.yeni(p,ACCOUNT,VID)
    req = request(p)
    _, k, token = tekrar._onizleme(req,t["id"],tekrar.rev(t),"youtube")
    assert k["tekrar"]["onceki"] == "a"*32 and k["tekrar"]["nesil"] == 2
    _, _, other = tekrar._onizleme(req,t["id"],tekrar.rev(t),"youtube")
    delivered = tekrar._onay_hazirla(req,t["id"],token)
    frozen = kesit.depo(p).taslak(delivered["oge"][6:])
    assert frozen["tekrar_kaynagi"] == t["id"] and frozen["durum"] == "tekrar_dondurulmus"
    assert kesit.depo(p).taslaklar() == []
    assert kesit.paylasim_engeli(p,frozen)
    assert delivered["gizlilik"] == "public" and not dg.komut_hatasi(delivered,yeni=True)
    queue = json.loads(dg.uygula(dg.KOMUT,None,{"tur":"komut_ekle","komut":delivered},kok=p.kok))
    assert queue["komutlar"][0]["tekrar"]["nesil"] == 2 and "metin" not in queue["komutlar"][0]
    for invalid in (token,other):
        with pytest.raises(dg.Hata):
            tekrar._onay_hazirla(req,t["id"],invalid)
    assert list(tekrar.depo(p).oku(t["id"])["onaylar"]) == [delivered["id"]]


def test_source_hidden_or_latest_success_changed_after_preview(p):
    approved_media(p)
    t = tekrar.yeni(p,ACCOUNT,VID)
    req = request(p)
    _, _, token = tekrar._onizleme(req,t["id"],tekrar.rev(t),"youtube")
    ledger = tekrar._kayitlar(p)
    ledger["new|tr|youtube|short"] = dict(next(iter(ledger.values())),nesil=2,panel_komut="b"*32)
    put(p,dg.DEFTER,ledger)
    with pytest.raises(dg.Hata,match="Son başarılı"):
        tekrar._onay_hazirla(req,t["id"],token)
    _, _, token = tekrar._onizleme(req,t["id"],tekrar.rev(t),"youtube")
    catalog(p,visibility="private")
    with pytest.raises(dg.Hata,match="herkese açık|listede doğrulanamadı"):
        tekrar._onay_hazirla(req,t["id"],token)


def test_owned_public_ig_independent_and_freshness(p):
    catalog(p,ig=True)
    assert tekrar.kaynak_acik(p,"ctrl_agame_instagram","12345")
    for options in (dict(visibility=""),dict(age=27),dict(status="kismi"),dict(visibility="private")):
        catalog(p,ig=True,**options)
        assert not tekrar.kaynak_acik(p,"ctrl_agame_instagram","12345")
    catalog(p,age=27)
    assert not tekrar.kaynak_acik(p,ACCOUNT,VID)


def test_unverified_ledger_bytes_never_reused_and_session_bound(p):
    approved_media(p)
    ledger = tekrar._kayitlar(p)
    next(iter(ledger.values()))["dogrulandi"] = False
    put(p,dg.DEFTER,ledger)
    t = tekrar.yeni(p,ACCOUNT,VID)
    assert t["medya"] is None
    t = tekrar.degistir(p,t["id"],tekrar.rev(t),replacement(p)["id"])
    _, _, token = tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"youtube")
    with pytest.raises(dg.Hata,match="süresi doldu"):
        tekrar._onay_hazirla(request(p,"another-session"),t["id"],token)


def test_komixi_replacement_approval_always_public_and_youtube_only(p):
    path = p.kok/"sosyal/kanal-liste.json"
    doc = json.loads(path.read_text(encoding="utf8"))
    h = doc["hesaplar"].pop(ACCOUNT)
    h.update(hesap="komixi",dil="klip",kanal_kimligi="UC"+"a"*22)
    h["ogeler"][0]["kanal_kimligi"] = h["kanal_kimligi"]
    doc["hesaplar"]["komixi_youtube"] = h
    put(p,"sosyal/kanal-liste.json",doc)
    t = tekrar.yeni(p,"komixi_youtube",VID)
    assert t["hedef"] == {"kanal":"komixi","platformlar":["youtube"]}
    t = tekrar.degistir(p,t["id"],tekrar.rev(t),replacement(p)["id"])
    with pytest.raises(dg.Hata,match="hedefi geçersiz"):
        tekrar.kaydet(p,t["id"],tekrar.rev(t),t["metin"],["instagram"])
    req = request(p)
    _, _, token = tekrar._onizleme(req,t["id"],tekrar.rev(t),"youtube")
    k = tekrar._onay_hazirla(req,t["id"],token)
    assert k["gizlilik"] == "public" and k["hesaplar"] == {"youtube":"UC"+"a"*22}
    assert not dg.komut_hatasi(k,yeni=True)
    h["ogeler"][0]["gorunurluk"] = "private"
    put(p,"sosyal/kanal-liste.json",doc)
    assert not tekrar.kaynak_acik(p,"komixi_youtube",VID)


def test_partial_targets_require_separate_approval_and_no_unknown_retry(p):
    approved_media(p)
    t = tekrar.yeni(p,ACCOUNT,VID)
    t = tekrar.degistir(p,t["id"],tekrar.rev(t),replacement(p)["id"])
    t = tekrar.kaydet(p,t["id"],tekrar.rev(t),t["metin"],["youtube","instagram"])
    req = request(p)
    _, _, token = tekrar._onizleme(req,t["id"],tekrar.rev(t),"youtube")
    yt = tekrar._onay_hazirla(req,t["id"],token)
    t = tekrar.depo(p).oku(t["id"])
    with pytest.raises(dg.Hata,match="sonucunu"):
        tekrar.komut_hazirla(p,t,"youtube")
    ig = tekrar.komut_hazirla(p,t,"instagram")
    assert ig["platformlar"] == ["instagram"] and yt["platformlar"] == ["youtube"]
    put(p,dg.SONUC,{"sonuclar":{yt["id"]:{"durum":"hata","hedefler":{"youtube":"elle_bak"}}}})
    with pytest.raises(dg.Hata):
        tekrar.komut_hazirla(p,t,"youtube")
    put(p,dg.SONUC,{"sonuclar":{yt["id"]:{"durum":"hata","hedefler":{"youtube":"gonderilmedi"}}}})
    assert tekrar.komut_hazirla(p,t,"youtube")["platformlar"] == ["youtube"]


@pytest.mark.parametrize("platform", ["youtube","instagram"])
def test_real_local_writer_and_authenticated_delivery(ortam,monkeypatch,platform):
    c, origin, _ = ortam
    p = c.panel
    monkeypatch.setattr(kesit,"ffprobe_oku",lambda path:dict(INFO))
    catalog(p)
    # A replacement uses the normal first-publish contract; no preexisting source bytes needed.
    t = tekrar.yeni(p,ACCOUNT,VID)
    t = tekrar.degistir(p,t["id"],tekrar.rev(t),replacement(p)["id"])
    before = bas(origin)
    assert c.get("/tekrar/"+t["id"],follow_redirects=False).status_code == 303
    giris(c)
    page = c.get("/tekrar/"+t["id"])
    csrf = jeton(page.text)
    catalog(p,visibility="private")
    hidden = c.get("/tekrar/"+t["id"])
    assert hidden.status_code == 409 and "Original description" not in hidden.text and VID not in hidden.text
    assert c.get(tekrar._medya_url(t)).status_code == 409
    catalog(p)
    response = c.post("/tekrar/"+t["id"]+"/kaydet",data={"csrf":csrf,"rev":tekrar.rev(t),
        "baslik":"Exact 🎮 YouTube title","aciklama":"Exact 🎮 caption\r\n#tag  kept\r\n",
        "etiketler":"two words\r\na,b\r\n#exact","platformlar":["youtube","instagram"]},follow_redirects=False)
    assert response.status_code == 303
    t = tekrar.depo(p).oku(t["id"])
    assert t["hedef"]["platformlar"] == ["youtube","instagram"]
    assert t["metin"] == dict(baslik="Exact 🎮 YouTube title",aciklama="Exact 🎮 caption\n#tag  kept\n",
                              etiketler=["two words","a,b","#exact"])
    url = tekrar._medya_url(t)
    assert c.get(url).content == b"replacement synthetic bytes"
    assert c.get(url.replace(t["medya"]["sha256"],"0"*64)).status_code == 409
    media = tekrar.depo(p).medya(t["medya"]["ad"])
    media.write_bytes(b"changed synthetic bytes")
    assert c.get(url).status_code == 409
    media.write_bytes(b"replacement synthetic bytes")
    r = c.post("/tekrar/"+t["id"]+"/paylas",data={"csrf":csrf,"rev":tekrar.rev(t),"platform":platform})
    assert r.status_code == 200 and bas(origin) == before
    token = jeton(r.text,"jeton")
    assert c.post("/onay",data={"csrf":csrf,"jeton":token}).status_code == 410
    r = c.post("/tekrar/"+t["id"]+"/onay",data={"csrf":csrf,"jeton":token},follow_redirects=False)
    assert r.status_code == 303, r.text
    queue = json.loads(git(origin,"show","main:"+dg.KOMUT))["komutlar"]
    assert len([x for x in queue if x.get("tur") == "kesit_paylas"]) == 1
    k = next(x for x in queue if x.get("tur")=="kesit_paylas")
    assert "metin" not in k and k["gizlilik"] == "public"
    frozen_id = k["oge"][6:]
    frozen = kesit.depo(p).taslak(frozen_id)
    assert frozen and frozen["tekrar_kaynagi"] == t["id"]
    snap = copy.deepcopy(frozen)
    for action in ("kaydet","isle","surum","sil","metin"):
        response = c.post("/kesit/"+frozen_id+"/islem",data={"csrf":csrf,"rev":kesit.Depo.rev(frozen),"islem":action},follow_redirects=False)
        assert response.status_code == 409
    assert kesit.depo(p).taslak(frozen_id) == snap
    before = bas(origin)
    response = c.post("/kesit/"+frozen_id+"/paylas",data={"csrf":csrf,"rev":kesit.Depo.rev(frozen),"kip":"paylas"},follow_redirects=False)
    assert response.status_code == 303 and bas(origin) == before
    monkeypatch.setenv("PANEL_YAYIN_OKUMA","x"*40)
    assert c.get("/ajan/kesit/yayin/"+k["id"]).status_code == 401
    response = c.get("/ajan/kesit/yayin/"+k["id"],headers={"authorization":"Bearer "+"x"*40})
    assert response.status_code == 200 and response.json() == tekrar._hedef_metni(t["metin"],platform)
    assert any(j["tur"] == "kesit_hazirla" and j["veri"]["komut"] == k["id"] for j in p.komixi._isler)
    assert c.post("/tekrar/"+t["id"]+"/onay",data={"csrf":csrf,"jeton":token}).status_code == 409
    current = tekrar.depo(p).oku(t["id"])
    media_url = tekrar._medya_url(current)
    # The temporary writer refreshes its tracked fixture catalog; inject a fresh measured source again.
    catalog(p)
    assert c.get(media_url).status_code == 200
    catalog(p,visibility="private")
    hidden = c.get("/tekrar/"+t["id"])
    assert hidden.status_code == 200 and "/iptal" in hidden.text
    for private in ("Exact 🎮 YouTube title","Exact 🎮 caption","two words",VID,current["medya"]["sha256"]):
        assert private not in hidden.text
    for editing in ("/kaydet","/degistir","/paylas"):
        assert "/tekrar/"+t["id"]+editing not in hidden.text
    assert c.get(media_url).status_code == 409
    assert c.post("/tekrar/"+t["id"]+"/iptal",data={"komut":k["id"]}).status_code == 403
    assert c.post("/tekrar/"+t["id"]+"/iptal",data={"csrf":csrf,"komut":"f"*32}).status_code == 409
    response = c.post("/tekrar/"+t["id"]+"/iptal",data={"csrf":csrf,"komut":k["id"]},follow_redirects=False)
    assert response.status_code == 303
    queue = json.loads(git(origin,"show","main:"+dg.KOMUT))["komutlar"]
    cancel = next(x for x in queue if x["tur"] == "komixi_iptal")
    assert cancel["hedef"] == k["id"] and cancel["oge"] == k["oge"]
    receipt = tekrar.depo(p).oku(t["id"])["onaylar"][k["id"]]
    assert tekrar._onay_durumu(p,k["id"],receipt) == "iptal_istendi"
    assert "İptal istendi. Sonuç bekleniyor." in c.get("/tekrar/"+t["id"]).text
    assert c.post("/tekrar/"+t["id"]+"/iptal",data={"csrf":csrf,"komut":k["id"]}).status_code == 409


def test_choosing_uploaded_media_even_same_bytes_requires_new_preview(p):
    sha = approved_media(p)
    t = tekrar.yeni(p,ACCOUNT,VID)
    _, _, token = tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"youtube")
    uploaded = replacement(p,data=b"synthetic approved bytes")
    t = tekrar.degistir(p,t["id"],tekrar.rev(t),uploaded["id"])
    assert t["medya"]["sha256"] == sha and t["medya"]["kaynak"] == "degistirme"
    with pytest.raises(dg.Hata,match="Taslak değişti"):
        tekrar._onay_hazirla(request(p),t["id"],token)


@pytest.mark.parametrize("field,value", [("hesap","foreign"),("dil","foreign"),("hesap_kimligi","UC"+"z"*22)])
def test_foreign_source_proof_never_reuses_media(p,field,value):
    approved_media(p)
    records = tekrar._kayitlar(p)
    next(iter(records.values()))[field] = value
    put(p,dg.DEFTER,records)
    t = tekrar.yeni(p,ACCOUNT,VID)
    assert t["medya"] is None and t["kaynak"]["kayit"] == {}


def test_immutable_proof_is_minimal_and_rechecked(p):
    approved_media(p)
    records = tekrar._kayitlar(p)
    rec = next(iter(records.values()))
    rec.update(oturum="synthetic-private-operation", islem="synthetic-private-lease")
    put(p,dg.DEFTER,records)
    t = tekrar.yeni(p,ACCOUNT,VID)
    assert set(t["kaynak"]["kayit"]) <= set(tekrar.KANIT_ALANLARI)
    assert "synthetic-private" not in json.dumps(t)
    _, _, token = tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"youtube")
    rec["panel_komut"] = "b"*32
    put(p,dg.DEFTER,records)
    with pytest.raises(dg.Hata,match="Kaynak yayın kanıtı"):
        tekrar._onay_hazirla(request(p),t["id"],token)
    assert not kesit.depo(p).taslaklar()


def test_verified_repost_ledger_namespace_reuses_source_without_operational_state(p):
    sha = approved_media(p)
    records = tekrar._kayitlar(p)
    key, record = next(iter(records.items()))
    parts = key.split("|")
    parts[0] += "@" + record["panel_komut"]
    put(p,dg.DEFTER,{"|".join(parts):record})
    t = tekrar.yeni(p,ACCOUNT,VID)
    assert t["medya"]["sha256"] == sha
    assert t["kaynak"]["defter_anahtar"] == "|".join(parts)


def test_current_account_mapping_cannot_rebind_original_source(p):
    approved_media(p)
    t = tekrar.yeni(p,ACCOUNT,VID)
    _, _, token = tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"youtube")
    settings = dg.yayin_belge(p.kok,dg.AYAR)
    settings["hesaplar"]["tr"]["youtube_kanal_kimligi"] = "UC"+"z"*22
    put(p,dg.AYAR,settings)
    with pytest.raises(dg.Hata,match="hesap kimliği"):
        tekrar._onay_hazirla(request(p),t["id"],token)


def test_ig_requires_actual_owner_and_preserves_exact_caption_and_poster(p):
    catalog(p,ig=True)
    sha = approved_media(p,platform="instagram")
    t = tekrar.yeni(p,"ctrl_agame_instagram","12345")
    assert t["medya"]["sha256"] == sha and t["medya"]["poster"]
    caption = "🎮 Başlık değil\n#oyun  😀  açıklama\n"
    shared = dict(baslik="Optional future YouTube title",aciklama=caption,etiketler=["two words","#exact,tag"])
    t = tekrar.kaydet(p,t["id"],tekrar.rev(t),shared,["instagram"])
    k = tekrar.komut_hazirla(p,t,"instagram")
    assert k["metin"] == dict(baslik="",aciklama=caption,etiketler=[])
    assert t["metin"] == shared and k["poster"] == t["medya"]["poster"]
    assert k["metin_ozeti"] == dg._metin_ozeti(k["metin"])
    _, _, token = tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"instagram")
    sent = tekrar._onay_hazirla(request(p),t["id"],token)
    assert not dg.komut_hatasi(sent,yeni=True)
    assert kesit.depo(p).taslak(sent["oge"][6:])["metin"] == {**sent["metin"],"kanca":""}
    doc = dg.yayin_belge(p.kok,"sosyal/kanal-liste.json")
    doc["hesaplar"]["ctrl_agame_instagram"].pop("hesap_kimligi")
    put(p,"sosyal/kanal-liste.json",doc)
    assert not tekrar.kaynak_acik(p,"ctrl_agame_instagram","12345")


def test_platform_limits_before_preview_and_blank_ig_title(p):
    catalog(p,ig=True)
    approved_media(p,platform="instagram")
    t = tekrar.yeni(p,"ctrl_agame_instagram","12345")
    t = tekrar.kaydet(p,t["id"],tekrar.rev(t),dict(baslik="",aciklama="😀"*2200,etiketler=[]),["instagram"])
    assert tekrar.komut_hazirla(p,t,"instagram")["metin"]["baslik"] == ""
    with pytest.raises(dg.Hata,match="2200"):
        tekrar.kaydet(p,t["id"],tekrar.rev(t),dict(t["metin"],aciklama="a"*2201),["instagram"])
    t["metin"]["aciklama"] = "a"*2201
    tekrar.depo(p).yaz(t)
    with pytest.raises(dg.Hata,match="2200"):
        tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"instagram")
    assert not getattr(p,"tekrar_onizlemeler",{})
    with pytest.raises(dg.Hata,match="Başlık boş"):
        tekrar.kaydet(p,t["id"],tekrar.rev(t),dict(baslik="",aciklama="",etiketler=[]),["youtube"])


def test_current_successful_edited_text_initializes_repost_with_original_tags(p,monkeypatch):
    approved_media(p)
    updated = dict(baslik="Updated 🎮",aciklama="Raw caption\n#tag",etiketler=["two words","a,b","#keep"])
    monkeypatch.setattr(yayinda,"islemler",lambda p:[dict(id="b"*32,kimlik=VID,durum="tamam",yazildi=True,
        zaman=dg.simdi()+timedelta(seconds=1),sonraki=updated)])
    t = tekrar.yeni(p,ACCOUNT,VID)
    assert t["metin"] == updated
    t = tekrar.kaydet(p,t["id"],tekrar.rev(t),t["metin"],["youtube"])
    assert tekrar.komut_hazirla(p,t,"youtube")["metin"] == updated


@pytest.mark.parametrize("status", ["sinir","red","kapali","cakisma","hata"])
def test_writer_definitive_rejection_releases_but_unknown_does_not(p,status):
    approved_media(p)
    t = tekrar.yeni(p,ACCOUNT,VID)
    _, _, token = tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"youtube")
    k = tekrar._onay_hazirla(request(p),t["id"],token)
    t = tekrar.depo(p).oku(t["id"])
    p.yazici = SimpleNamespace(sonuc=lambda kid:dict(durum=status))
    if status == "hata":
        assert tekrar._onay_durumu(p,k["id"],t["onaylar"][k["id"]]) == "belirsiz"
        with pytest.raises(dg.Hata,match="sonucunu"):
            tekrar.komut_hazirla(p,t,"youtube")
    else:
        assert tekrar._onay_durumu(p,k["id"],t["onaylar"][k["id"]]) == "gonderilmedi"
        assert tekrar.komut_hazirla(p,t,"youtube")["id"] != k["id"]


def test_cancellation_exact_receipt_pending_priority_and_terminal_release(p):
    approved_media(p)
    t = tekrar.yeni(p,ACCOUNT,VID)
    _, _, token = tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"youtube")
    k = tekrar._onay_hazirla(request(p),t["id"],token)
    t = tekrar.depo(p).oku(t["id"])
    assert tekrar._iptal_hedefi(p,t,k["id"]) == k
    with pytest.raises(dg.Hata):
        tekrar._iptal_al(p,t["id"],"f"*32)
    assert tekrar._iptal_al(p,t["id"],k["id"])[0] == k
    put(p,dg.SONUC,{"sonuclar":{k["id"]:{"durum":"isleniyor"}}})
    t = tekrar.depo(p).oku(t["id"])
    r = t["onaylar"][k["id"]]
    assert tekrar._onay_durumu(p,k["id"],r) == "iptal_istendi"
    with pytest.raises(dg.Hata):
        tekrar._iptal_al(p,t["id"],k["id"])
    for terminal in ("tamam","elle_bak","iptal"):
        put(p,dg.SONUC,{"sonuclar":{k["id"]:{"durum":terminal}}})
        assert tekrar._onay_durumu(p,k["id"],r) == terminal
        assert tekrar._iptal_hedefi(p,t,k["id"]) is None
    assert tekrar.komut_hazirla(p,t,"youtube")["platformlar"] == ["youtube"]


def writer(p, monkeypatch):
    queue = p.veri_klasor / "synthetic-writer"
    for name in ("istek", "isleniyor", "sonuc"):
        (queue / name).mkdir(parents=True, exist_ok=True)
    p.denetim = denetim.Denetim(p.veri_klasor)
    p.yazici = yazici_istemci.Istemci(queue)
    monkeypatch.setattr(p.yazici, "durum", lambda: (True, ""))
    original = p.yazici.gonder
    monkeypatch.setattr(p.yazici, "gonder", lambda i: original(i, bekle=0))
    return queue


def approved(p):
    approved_media(p)
    t = tekrar.yeni(p, ACCOUNT, VID)
    _, _, token = tekrar._onizleme(request(p), t["id"], tekrar.rev(t), "youtube")
    k = tekrar._onay_hazirla(request(p), t["id"], token)
    return t, k


def invoke(p, t, handler, form, monkeypatch):
    req = request(p)
    req.scope["path_params"] = {"kimlik": t["id"]}

    async def csrf(_):
        return form

    monkeypatch.setattr(A, "csrf_dogrula", csrf)
    return asyncio.run(handler(req))


def restart(p, monkeypatch):
    # Reload the actual durable receipt and audit; discard only process-local state.
    p.__dict__.pop("tekrar_depo", None)
    p.denetim = denetim.Denetim(p.veri_klasor)
    monkeypatch.setattr(tekrar, "_iptal_aktif", set())
    return tekrar.depo(p)


def fail_open(monkeypatch):
    original = os.open

    def denied(path, *args, **kwargs):
        if str(path).endswith(".yaziliyor"):
            raise PermissionError("synthetic queue permission")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", denied)
    return original


def test_approval_permission_before_enqueue_is_released_after_restart(p, monkeypatch):
    queue = writer(p, monkeypatch)
    approved_media(p)
    t = tekrar.yeni(p, ACCOUNT, VID)
    _, _, token = tekrar._onizleme(request(p), t["id"], tekrar.rev(t), "youtube")
    fail_open(monkeypatch)
    assert invoke(p, t, tekrar.onay, {"jeton": token}, monkeypatch).status_code == 303
    stored = restart(p, monkeypatch).oku(t["id"])
    kid, receipt = next(iter(stored["onaylar"].items()))
    assert receipt["durum"] == "gonderilmedi"
    assert p.denetim.bul(kid)["durum"] == "kapali"
    assert not list((queue / "istek").glob("*.json"))
    assert tekrar._onay_durumu(p, kid, receipt) == "gonderilmedi"
    assert tekrar.komut_hazirla(p, stored, "youtube")["id"] != kid


def test_approval_error_after_enqueue_preserves_unknown_hold_after_restart(p, monkeypatch):
    queue = writer(p, monkeypatch)
    approved_media(p)
    t = tekrar.yeni(p, ACCOUNT, VID)
    _, _, token = tekrar._onizleme(request(p), t["id"], tekrar.rev(t), "youtube")

    def uncertain(i):
        p.yazici.birak(i)
        raise PermissionError("synthetic error after queue publication")

    monkeypatch.setattr(p.yazici, "gonder", uncertain)
    assert invoke(p, t, tekrar.onay, {"jeton": token}, monkeypatch).status_code == 303
    stored = restart(p, monkeypatch).oku(t["id"])
    kid, receipt = next(iter(stored["onaylar"].items()))
    assert (queue / "istek" / (kid + ".json")).is_file()
    assert p.denetim.bul(kid)["durum"] == "hata"
    assert tekrar._onay_durumu(p, kid, receipt) == "belirsiz"
    with pytest.raises(dg.Hata, match="sonucunu"):
        tekrar.komut_hazirla(p, stored, "youtube")


def test_cancellation_pre_enqueue_permission_retry_uses_same_durable_command(p, monkeypatch):
    queue = writer(p, monkeypatch)
    t, k = approved(p)
    original_open = fail_open(monkeypatch)
    assert invoke(p, t, tekrar.iptal, {"komut": k["id"]}, monkeypatch).status_code == 303
    stored = restart(p, monkeypatch).oku(t["id"])
    receipt = stored["onaylar"][k["id"]]
    cancel = copy.deepcopy(receipt["iptal_komut"])
    assert receipt["iptal_istek"] == cancel["id"]
    assert receipt["iptal_durum"] == "gonderilmedi"
    assert not list((queue / "istek").glob("*.json"))
    assert tekrar._onay_durumu(p, k["id"], receipt) == "belirsiz"
    assert tekrar._iptal_hedefi(p, stored, k["id"]) == k
    monkeypatch.setattr(os, "open", original_open)
    assert invoke(p, t, tekrar.iptal, {"komut": k["id"]}, monkeypatch).status_code == 303
    stored = restart(p, monkeypatch).oku(t["id"])
    receipt = stored["onaylar"][k["id"]]
    assert receipt["iptal_komut"] == cancel
    files = list((queue / "istek").glob("*.json"))
    assert len(files) == 1 and json.loads(files[0].read_text("utf8"))["komut"] == cancel
    assert tekrar._onay_durumu(p, k["id"], receipt) == "iptal_istendi"
    assert tekrar._iptal_hedefi(p, stored, k["id"]) is None


@pytest.mark.parametrize("phase", ["intent", "preparing", "queued", "processing", "completed"])
def test_interrupted_cancellation_recovers_without_duplicate_command(p, monkeypatch, phase):
    queue = writer(p, monkeypatch)
    t, k = approved(p)
    tekrar._iptal_al(p, t["id"], k["id"])
    receipt = tekrar.depo(p).oku(t["id"])["onaylar"][k["id"]]
    cancel = copy.deepcopy(receipt["iptal_komut"])
    executed = []
    worker = yazici.Yazici(p.kok, queue, gonder=False)

    def process(i, yarim=False):
        executed.append(copy.deepcopy(i["komut"]))
        return {"id": i["id"], "durum": "tamam"}

    monkeypatch.setattr(worker, "isle", process)
    if phase == "preparing":
        (queue / "istek" / ("." + cancel["id"] + ".yaziliyor")).write_text("legacy partial", encoding="utf8")
        (queue / "istek" / ("." + cancel["id"] + ".orphan.yaziliyor")).write_text("partial", encoding="utf8")
    if phase not in ("intent", "preparing"):
        result = asyncio.run(yazma._yaz(request(p), dosya=dg.KOMUT, eylem="komixi_iptal",
            ozet="Synthetic cancellation", mesaj="synthetic", komut=cancel, istek_id=cancel["id"]))
        assert result["durum"] == "bekliyor"
    if phase == "processing":
        (queue / "istek" / (cancel["id"] + ".json")).replace(queue / "isleniyor" / (cancel["id"] + ".json"))
    if phase == "completed":
        assert worker.tur() == 1
    stored = restart(p, monkeypatch).oku(t["id"])
    if phase == "completed":
        assert tekrar._iptal_hedefi(p, stored, k["id"]) is None
    else:
        assert tekrar._iptal_hedefi(p, stored, k["id"]) == k
        assert invoke(p, t, tekrar.iptal, {"komut": k["id"]}, monkeypatch).status_code == 303
        assert worker.tur() == 1
    assert executed == [cancel]
    assert worker.tur() == 0
    stored = restart(p, monkeypatch).oku(t["id"])
    assert stored["onaylar"][k["id"]]["iptal_komut"] == cancel
    assert tekrar._onay_durumu(p, k["id"], stored["onaylar"][k["id"]]) == "iptal_istendi"
    with pytest.raises(dg.Hata, match="sonucunu"):
        tekrar.komut_hazirla(p, stored, "youtube")


@pytest.mark.parametrize("operation", ["ekle", "sonuclandir"])
def test_audit_failure_before_enqueue_is_proven_and_retryable(p, monkeypatch, operation):
    queue = writer(p, monkeypatch)
    t, k = approved(p)
    original = getattr(p.denetim, operation)

    def failed(*args, **kwargs):
        raise sqlite3.OperationalError("synthetic unavailable audit")

    monkeypatch.setattr(p.denetim, operation, failed)
    assert invoke(p, t, tekrar.iptal, {"komut": k["id"]}, monkeypatch).status_code == 303
    receipt = tekrar.depo(p).oku(t["id"])["onaylar"][k["id"]]
    cancel = copy.deepcopy(receipt["iptal_komut"])
    assert receipt["iptal_durum"] == "gonderilmedi"
    assert not list((queue / "istek").glob("*.json"))
    monkeypatch.setattr(p.denetim, operation, original)
    restart(p, monkeypatch)
    assert invoke(p, t, tekrar.iptal, {"komut": k["id"]}, monkeypatch).status_code == 303
    assert json.loads((queue / "istek" / (cancel["id"] + ".json")).read_text("utf8"))["komut"] == cancel


def test_failed_retry_cannot_release_an_earlier_unknown_cancellation(p, monkeypatch):
    writer(p, monkeypatch)
    t, k = approved(p)
    tekrar._iptal_al(p, t["id"], k["id"])
    restart(p, monkeypatch)
    fail_open(monkeypatch)
    assert invoke(p, t, tekrar.iptal, {"komut": k["id"]}, monkeypatch).status_code == 303
    stored = restart(p, monkeypatch).oku(t["id"])
    receipt = stored["onaylar"][k["id"]]
    assert receipt["iptal_durum"] == "gonderilmedi" and receipt["iptal_belirsiz"]
    assert tekrar._onay_durumu(p, k["id"], receipt) == "iptal_istendi"
    assert tekrar._iptal_hedefi(p, stored, k["id"]) == k
    with pytest.raises(dg.Hata, match="sonucunu"):
        tekrar.komut_hazirla(p, stored, "youtube")


@pytest.mark.parametrize("boundary", ["open", "write", "replace", "after_replace", "occupied"])
def test_writer_client_classifies_only_proven_pre_enqueue_failures(p, monkeypatch, boundary):
    queue = writer(p, monkeypatch)
    item = {"id": "d" * 32, "synthetic": True}
    target = queue / "istek" / (item["id"] + ".json")
    monkeypatch.setattr(yazici_istemci.secrets, "token_hex", lambda n: "e" * (n * 2))
    temporary = target.with_name("." + item["id"] + "." + "e" * 16 + ".yaziliyor")

    def denied(*args, **kwargs):
        raise PermissionError("synthetic")

    if boundary == "open":
        fail_open(monkeypatch)
    elif boundary == "write":
        monkeypatch.setattr(yazici_istemci.json, "dump", denied)
    elif boundary == "occupied":
        temporary.write_text("synthetic interrupted or concurrent owner", encoding="utf8")
    else:
        original = os.replace

        def replace(src, dst):
            if boundary == "after_replace":
                original(src, dst)
            raise PermissionError("synthetic queue boundary")

        monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(OSError) as caught:
        p.yazici.birak(item)
    assert isinstance(caught.value, yazici_istemci.KuyrugaBirakilmadi) == (boundary in ("open", "write"))
    assert target.exists() == (boundary == "after_replace")
    if boundary == "occupied":
        assert temporary.read_text("utf8") == "synthetic interrupted or concurrent owner"


@pytest.mark.parametrize("failure", ["audit_pre", "audit_post", "validation_audit"])
def test_audit_errors_preserve_dispatch_boundary(p, monkeypatch, failure):
    queue = writer(p, monkeypatch)
    t, k = approved(p)
    original_update = p.denetim.sonuclandir

    def failed(*args, **kwargs):
        raise sqlite3.OperationalError("synthetic")

    def update(kid, result):
        if result["durum"] != "bekliyor":
            failed()
        original_update(kid, result)

    if failure == "audit_pre":
        monkeypatch.setattr(p.denetim, "sinir_bekle", failed)
    elif failure == "validation_audit":
        monkeypatch.setattr(dg, "uygula", lambda *a, **kw: (_ for _ in ()).throw(dg.Hata("synthetic rejection")))
        monkeypatch.setattr(p.denetim, "ekle", failed)
    else:
        monkeypatch.setattr(p.denetim, "sonuclandir", update)

        def uncertain(i):
            p.yazici.birak(i)
            raise PermissionError("synthetic after queue")

        monkeypatch.setattr(p.yazici, "gonder", uncertain)
    result = asyncio.run(yazma._yaz(request(p), dosya=dg.KOMUT, eylem="tekrar",
        ozet="Synthetic", mesaj="synthetic", komut=k, istek_id=k["id"]))
    assert result["durum"] == {"audit_pre": "kapali", "audit_post": "hata", "validation_audit": "red"}[failure]
    assert (queue / "istek" / (k["id"] + ".json")).exists() == (failure == "audit_post")


def test_unreadable_audit_does_not_release_an_unknown_approval(p, monkeypatch):
    writer(p, monkeypatch)
    t, k = approved(p)
    stored = tekrar.depo(p).oku(t["id"])

    def failed(*args):
        raise sqlite3.OperationalError("synthetic unavailable audit")

    monkeypatch.setattr(p.denetim, "bul", failed)
    assert tekrar._onay_durumu(p, k["id"], stored["onaylar"][k["id"]]) == "belirsiz"
    with pytest.raises(dg.Hata, match="sonucunu"):
        tekrar.komut_hazirla(p, stored, "youtube")


IG = "ctrl_agame_instagram"


def jpeg(color="red", size=(640, 800), mode="RGB", orientation=None):
    from PIL import Image
    out = io.BytesIO()
    image = Image.new(mode, size, color)
    kw = {}
    if orientation:
        exif = Image.Exif()
        exif[274] = orientation
        kw["exif"] = exif
    image.save(out, "JPEG", **kw)
    return out.getvalue()


def image_catalog(p, count=1, *, age=0, **changes):
    catalog(p, ig=True, age=age)
    doc = dg.yayin_belge(p.kok, "sosyal/kanal-liste.json")
    row = doc["hesaplar"][IG]["ogeler"][0]
    row.update(tur="IMAGE" if count == 1 else "CAROUSEL_ALBUM", url="https://www.instagram.com/p/card/")
    if count > 1:
        row.update(album_durumu="tamam", cocuklar=[dict(id=str(900+i),tur="IMAGE") for i in range(count)])
    row.update(changes)
    put(p, "sosyal/kanal-liste.json", doc)


def image_ledger(p, bodies):
    shas = [hashlib.sha256(b).hexdigest() for b in bodies]
    for sha, body in zip(shas, bodies):
        (kesit.depo(p).kok / "medya" / (sha+".jpg")).write_bytes(body)
    rec = dict(id="kesit-"+"a"*32, panel_komut="a"*32, platform="instagram", hesap="tr", dil="tr",
               kimlik="12345", durum="tamam", dogrulandi=True, video_sha256=dg.gorsel_ozeti(shas),
               ham_sha256=dg.gorsel_ozeti(shas), gizlilik="public", nesil=1, hesap_kimligi="17841",
               ad="instagram_gorsel" if len(bodies)==1 else "instagram_album",
               bicim="gorsel" if len(bodies)==1 else "album", gorseller=shas)
    put(p,dg.DEFTER,{rec["id"]+"|tr|instagram|"+rec["bicim"]:rec})
    return shas


def image_approved(p):
    t = tekrar.yeni(p, IG, "12345")
    _, _, token = tekrar._onizleme(request(p), t["id"], tekrar.rev(t), "instagram")
    k = tekrar._onay_hazirla(request(p), t["id"], token)
    # Local writer-format queue serialization strips the private frozen text.
    body = dict(k)
    body.pop("metin")
    put(p,dg.KOMUT,{"komutlar":[body]})
    put(p,dg.SONUC,{"sonuclar":{}})
    return tekrar.depo(p).oku(t["id"]), k


@pytest.mark.parametrize("count", [1,2,10])
def test_native_jpeg_ordered_original_reuse_and_frozen_delivery(p,monkeypatch,count):
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p,count)
    bodies = [jpeg((n*20,40,60)) for n in range(count)]
    shas = image_ledger(p,bodies)
    t = tekrar.yeni(p,IG,"12345")
    assert t["medya_turu"] == "gorsel" and t["gorsel_adet"] == count and not t["hata"]
    assert [r["sha256"] for r in t["medya"]["gorseller"]] == shas
    assert t["kaynak"]["gorsel_kanit"] == dict(tur="dogrulanmis",gorseller=shas)
    assert not (p.kok/dg.KOMUT).exists() and kesit.depo(p).taslaklar() == []
    caption = "İstanbul ğüşiöç\n#oyun  🎮\n"
    t = tekrar.kaydet(p,t["id"],tekrar.rev(t),dict(baslik="Future title",aciklama=caption,etiketler=["kept"]),["instagram"])
    _, k, token = tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"instagram")
    k = tekrar._onay_hazirla(request(p),t["id"],token)
    assert not dg.komut_hatasi(k,yeni=True) and "poster" not in k and k["gorseller"] == shas
    assert k["metin"] == dict(baslik="",aciklama=caption,etiketler=[])
    frozen = kesit.depo(p).taslak(k["oge"][6:])
    assert frozen and frozen["medya_turu"] == "gorsel" and "mp4" not in kesit.etkin_surum(frozen)
    assert kesit.depo(p).taslaklar() == []
    queue = dict(k)
    queue.pop("metin")
    put(p,dg.KOMUT,{"komutlar":[queue]})
    put(p,dg.SONUC,{"sonuclar":{}})
    for sha, body in zip(shas,bodies):
        assert tekrar.teslim_gorseli(p,k["id"],sha) == body
    assert tekrar.teslim_gorseli(p,k["id"])["aciklama"] == caption
    kesit.paylasim_onaylandi(p,k,"test",dict(durum="bekliyor"))
    job = p.komixi._isler[-1]
    assert job["tur"] == "kesit_hazirla"
    assert job["veri"]["gorseller"] == shas and job["veri"]["ad"] == k["ad"]
    assert "mp4" not in job["veri"] and "poster" not in job["veri"]
    restart(p,monkeypatch)
    assert tekrar.teslim_gorseli(p,k["id"],shas[0]) == bodies[0]
    with pytest.raises(dg.Hata):
        tekrar._onay_hazirla(request(p),t["id"],token)


def test_native_images_default_off_and_catalog_type_order_closed(p,monkeypatch):
    monkeypatch.delenv("PANEL_IG_GORSEL_V1",raising=False)
    image_catalog(p,2)
    assert not tekrar.kaynak_acik(p,IG,"12345")
    with pytest.raises(dg.Hata,match="etkin"):
        tekrar.yeni(p,IG,"12345")
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    for changes in (dict(album_durumu="eksik"),dict(album_durumu="desteklenmiyor",cocuklar=[]),
                    dict(cocuklar=[dict(id="900",tur="IMAGE"),dict(id="901",tur="VIDEO")]),
                    dict(cocuklar=[dict(id="900",tur="IMAGE")]*2)):
        image_catalog(p,2,**changes)
        assert not tekrar.kaynak_acik(p,IG,"12345")
    image_catalog(p,2)
    image_ledger(p,[jpeg(),jpeg("blue")])
    t = tekrar.yeni(p,IG,"12345")
    _, _, token = tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"instagram")
    image_catalog(p,2,cocuklar=[dict(id="901",tur="IMAGE"),dict(id="900",tur="IMAGE")])
    with pytest.raises(dg.Hata,match="kanıtı değişti"):
        tekrar._onay_hazirla(request(p),t["id"],token)


@pytest.mark.parametrize("invalid", [b"not jpeg", b"\xff\xd8bad\xff\xd9", b"x"*(8*1024*1024+1),
                                      "trailer", "narrow", "wide", "ratio", "rotated", "cmyk", "png"])
def test_uploaded_images_validate_actual_jpeg_and_limits(p,monkeypatch,invalid):
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p)
    t = tekrar.yeni(p,IG,"12345")
    if isinstance(invalid,str):
        if invalid == "png":
            from PIL import Image
            out=io.BytesIO()
            Image.new("RGB",(640,800)).save(out,"PNG")
            data=out.getvalue()
        else:
            data = {"trailer":lambda:jpeg()+b"trailing", "narrow":lambda:jpeg(size=(319,350)),
                    "wide":lambda:jpeg(size=(1441,1441)), "ratio":lambda:jpeg(size=(640,1000)),
                    "rotated":lambda:jpeg(orientation=6), "cmyk":lambda:jpeg(0,mode="CMYK")}[invalid]()
    else:
        data=invalid
    with pytest.raises(dg.Hata):
        tekrar.gorsel_yukle(p,t["id"],tekrar.rev(t),[data])
    assert tekrar.depo(p).oku(t["id"])["medya"] is None and not (p.kok/dg.KOMUT).exists()


def test_missing_images_explicit_replacement_and_same_bytes_invalidate_preview(p,monkeypatch):
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p,2)
    bodies=[jpeg(),jpeg("blue")]
    shas=image_ledger(p,bodies)
    (kesit.depo(p).kok/"medya"/(shas[1]+".jpg")).unlink()
    t=tekrar.yeni(p,IG,"12345")
    assert t["medya"] is None and "JPEG" in t["hata"]
    with pytest.raises(dg.Hata):
        tekrar.gorsel_yukle(p,t["id"],tekrar.rev(t),[bodies[0]])
    t=tekrar.gorsel_yukle(p,t["id"],tekrar.rev(t),bodies[::-1])
    assert t["medya"]["kaynak"] == "degistirme"
    assert [r["sha256"] for r in t["medya"]["gorseller"]] == shas[::-1]
    with pytest.raises(dg.Hata):
        tekrar.kaydet(p,t["id"],tekrar.rev(t),t["metin"],["youtube"])
    with pytest.raises(dg.Hata):
        tekrar.degistir(p,t["id"],tekrar.rev(t),replacement(p)["id"])
    _, _, token=tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"instagram")
    t=tekrar.gorsel_yukle(p,t["id"],tekrar.rev(t),bodies[::-1])
    with pytest.raises(dg.Hata,match="Taslak değişti"):
        tekrar._onay_hazirla(request(p),t["id"],token)


def history(p, monkeypatch, old, new=None):
    """File-only synthetic Git fixture; no project repository is mutated."""
    git(p.kok,"init","--quiet")
    for k,v in (("user.name","fixture"),("user.email","fixture@example.invalid"),("commit.gpgsign","false"),("core.autocrlf","false")):
        git(p.kok,"config",k,v)
    path=p.kok/"kart"/"synthetic-card-tr-ig.jpg"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(old)
    git(p.kok,"add","kart")
    def commit(date):
        env={**os.environ,"GIT_AUTHOR_DATE":date,"GIT_COMMITTER_DATE":date}
        subprocess.run(["git","-C",str(p.kok),"commit","--quiet","-m","synthetic"],env=env,check=True,capture_output=True)
    commit("2026-12-17T10:00:00+00:00")
    if new:
        path.write_bytes(new)
        git(p.kok,"add","kart")
        commit("2026-12-18T10:00:00+00:00")
    rec=dict(id="synthetic-card",dil="tr",platform="instagram",bicim="gorsel",durum="tamam",kimlik="12345",
             icerik_dili="tr",zaman="2026-12-17T12:00:00+00:00")
    put(p,dg.DEFTER,{"synthetic-card|tr|instagram|gorsel":rec})
    return path


def test_historical_card_uses_dated_blob_not_current_card_or_tools(p,monkeypatch):
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p)
    old,new=jpeg(),jpeg("blue")
    path=history(p,monkeypatch,old,new)
    t=tekrar.yeni(p,IG,"12345")
    assert t["medya"]["kaynak"] == "tarihsel"
    row=t["medya"]["gorseller"][0]
    assert tekrar.depo(p).medya(row["ad"]).read_bytes() == old and path.read_bytes() == new
    proof=t["kaynak"]["gorsel_kanit"]
    assert proof["sha256"] == hashlib.sha256(old).hexdigest() and proof["blob"] and proof["commit"]
    context=tekrar._gorsel_baglam(t)
    assert context["gorsel_tarihsel"] and "kanıtlanmış değildir" in context["gorsel_aciklama"]
    assert "tekrar" not in tekrar.komut_hazirla(p,t,"instagram")


@pytest.mark.parametrize("available", [True, False])
def test_historical_lookup_in_isolated_panel_package(p,monkeypatch,tmp_path,available):
    old=jpeg()
    history(p,monkeypatch,old)
    rec=next(iter(tekrar._kayitlar(p).values()))
    if not available:
        rec["id"]="missing-card"
    package=tmp_path/"isolated"
    shutil.copytree(Path(tekrar.__file__).parent,package/"panel",ignore=shutil.ignore_patterns("__pycache__"))
    script="""
import json,sys
from pathlib import Path
from types import SimpleNamespace
from panel import tekrar
p=SimpleNamespace(kok=Path(sys.argv[1]),veri_klasor=Path(sys.argv[2]))
try:
    row,proof=tekrar._tarihsel_kart(p,json.loads(sys.argv[3]))
    assert proof['sha256']==row['sha256']
    print('historical JPEG verified')
except tekrar.dg.Hata:
    print('replacement JPEG required')
assert not any(n=='tools' or n.startswith('tools.') for n in sys.modules)
"""
    env={**os.environ,"PYTHONPATH":str(package),"PYTHONDONTWRITEBYTECODE":"1"}
    r=subprocess.run([sys.executable,"-c",script,str(p.kok),str(tmp_path/"private"),json.dumps(rec)],cwd=package,env=env,capture_output=True,text=True,timeout=30)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == ("historical JPEG verified" if available else "replacement JPEG required")


@pytest.mark.parametrize("mutation", ["no-history","too-old","missing-card","ambiguous","foreign","bad-time","bad-language"])
def test_legacy_missing_or_ambiguous_history_requires_upload(p,monkeypatch,mutation):
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p)
    path=history(p,monkeypatch,jpeg())
    ledger=tekrar._kayitlar(p)
    rec=next(iter(ledger.values()))
    if mutation=="no-history":
        # A repository path without .git, with a plausible current card, is insufficient.
        monkeypatch.setattr(tekrar.subprocess,"run",lambda *a,**k:SimpleNamespace(returncode=1,stdout=b""))
    elif mutation=="too-old": rec["zaman"]="2026-12-01T00:00:00+00:00"
    elif mutation=="missing-card": rec["id"]="missing-card"; ledger={"missing-card|tr|instagram|gorsel":rec}
    elif mutation=="ambiguous": ledger["duplicate|tr|instagram|gorsel"]=dict(rec,id="duplicate")
    elif mutation=="foreign": rec["hesap"]="klip"
    elif mutation=="bad-time": rec["zaman"]="invalid"
    elif mutation=="bad-language": rec["icerik_dili"]="../../outside"
    put(p,dg.DEFTER,ledger)
    t=tekrar.yeni(p,IG,"12345")
    assert t["medya"] is None and "JPEG" in t["hata"] and path.exists()
    t=tekrar.gorsel_yukle(p,t["id"],tekrar.rev(t),[jpeg("blue")])
    assert tekrar.komut_hazirla(p,t,"instagram")["gorseller"]


def test_private_turkish_overlay_keeps_original_and_invalidates_old_approval(p,monkeypatch):
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p)
    original=jpeg()
    image_ledger(p,[original])
    t=tekrar.yeni(p,IG,"12345")
    from panel import font_kurallari
    font=__import__("pathlib").Path(__file__).resolve().parents[1]/"fonts/oyun/oswald.woff2"
    assert not font_kurallari.turkce_eksik(font)
    monkeypatch.setattr(kesit,"yazi_tipleri",lambda p:([dict(kimlik="oswald",ad="Oswald",yol=str(font))],[]))
    _,_,token=tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"instagram")
    news=p.kok/"data"/"icerik.json"
    news.parent.mkdir(exist_ok=True)
    news.write_bytes(b"synthetic news unchanged")
    source=tekrar.depo(p).medya(t["medya"]["gorseller"][0]["ad"])
    settings=dict(metin="Türkçe İĞÜŞÖÇ ığüşöç",font="oswald",boyut=24,renk="#FFFFFF",konum="alt")
    t=tekrar.gorsel_duzenle(p,t["id"],tekrar.rev(t),0,settings)
    row=t["medya"]["gorseller"][0]
    assert row["sha256"] != row["orijinal_sha256"] and row["ayar"] == settings
    assert source.read_bytes() == original and news.read_bytes() == b"synthetic news unchanged"
    assert tekrar._gorsel_baglam(t)["gorseller"][0]["duzenlendi"]
    with pytest.raises(dg.Hata,match="Taslak değişti"):
        tekrar._onay_hazirla(request(p),t["id"],token)
    assert "tekrar" not in tekrar.komut_hazirla(p,t,"instagram")
    with pytest.raises(dg.Hata,match="yazı tipi"):
        tekrar.gorsel_duzenle(p,t["id"],tekrar.rev(t),0,dict(settings,font="../../system"))
    t=tekrar.gorsel_duzenle(p,t["id"],tekrar.rev(t),0,dict(settings,metin=""))
    assert t["medya"]["gorseller"][0]["sha256"] == hashlib.sha256(original).hexdigest()


@pytest.mark.parametrize("mutation", ["cancel-local","cancel-queue","terminal","expired","visibility","owner","order","bytes","capability","receipt","generation"])
def test_image_public_transfer_revalidates_every_active_approval(p,monkeypatch,mutation):
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p,2)
    bodies=[jpeg(),jpeg("blue")]
    shas=image_ledger(p,bodies)
    t,k=image_approved(p)
    assert tekrar.teslim_gorseli(p,k["id"],shas[0]) == bodies[0]
    if mutation=="cancel-local": tekrar._iptal_al(p,t["id"],k["id"])
    elif mutation=="cancel-queue":
        q=dg.yayin_belge(p.kok,dg.KOMUT)
        q["komutlar"].append(dict(tur="komixi_iptal",hedef=k["id"]))
        put(p,dg.KOMUT,q)
    elif mutation=="terminal": put(p,dg.SONUC,{"sonuclar":{k["id"]:{"durum":"tamam"}}})
    elif mutation=="expired":
        q=dg.yayin_belge(p.kok,dg.KOMUT)
        q["komutlar"][0]["son"]=dg.iso(dg.simdi()-timedelta(minutes=1))
        put(p,dg.KOMUT,q)
    elif mutation=="visibility": image_catalog(p,2,gorunurluk="private")
    elif mutation=="owner":
        doc=dg.yayin_belge(p.kok,"sosyal/kanal-liste.json")
        doc["hesaplar"][IG]["hesap_kimligi"]="999"
        put(p,"sosyal/kanal-liste.json",doc)
    elif mutation=="order": image_catalog(p,2,cocuklar=[dict(id="901",tur="IMAGE"),dict(id="900",tur="IMAGE")])
    elif mutation=="bytes": (kesit.depo(p).kok/"medya"/(shas[0]+".jpg")).write_bytes(b"changed")
    elif mutation=="capability": monkeypatch.delenv("PANEL_IG_GORSEL_V1")
    elif mutation=="receipt":
        t["onaylar"][k["id"]]["komut"]["hesaplar"]["instagram"]="999"
        tekrar.depo(p).yaz(t)
    elif mutation=="generation":
        ledger=tekrar._kayitlar(p)
        r=dict(next(iter(ledger.values())),kimlik="54321",panel_komut="b"*32,nesil=2,id="kesit-"+"b"*32)
        ledger[r["id"]+"|tr|instagram|album"]=r
        put(p,dg.DEFTER,ledger)
    with pytest.raises(dg.Hata):
        tekrar.teslim_gorseli(p,k["id"],shas[0])


def test_shallow_checkout_uses_only_explicit_local_history_archive(p,monkeypatch,tmp_path):
    old,new=jpeg(),jpeg("blue")
    history(p,monkeypatch,old,new)
    rec=next(iter(tekrar._kayitlar(p).values()))
    full=p.kok
    shallow=tmp_path/"shallow"
    subprocess.run(["git","clone","--quiet","--depth=1",full.as_uri(),str(shallow)],check=True,capture_output=True)
    p.kok=shallow
    with pytest.raises(dg.Hata): tekrar._tarihsel_kart(p,rec)
    monkeypatch.setenv("PANEL_KART_ARSIVI",str(full))
    row,proof=tekrar._tarihsel_kart(p,rec)
    assert tekrar.depo(p).medya(row["ad"]).read_bytes() == old
    assert proof["sha256"] == hashlib.sha256(old).hexdigest()
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p)
    put(p,dg.DEFTER,{"synthetic-card|tr|instagram|gorsel":rec})
    put(p,dg.AYAR,{"hesaplar":{"tr":{"instagram_kullanici_kimligi":"17841"}}})
    t,k=image_approved(p)
    monkeypatch.setenv("PANEL_KART_ARSIVI",str(tmp_path/"missing-archive"))
    assert tekrar.teslim_gorseli(p,k["id"],row["sha256"]) == old


def test_image_preparation_status_and_cancellation_stay_nonterminal(p,monkeypatch):
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p);image_ledger(p,[jpeg()])
    t,k=image_approved(p)
    r=t["onaylar"][k["id"]]
    assert tekrar._onay_durumu(p,k["id"],r) == "hazirlaniyor"
    assert tekrar._iptal_hedefi(p,t,k["id"])
    job=kesit._hazirlik_isi_ac(p,k,"fixture")
    assert job
    with p.komixi._k:
        next(j for j in p.komixi._isler if j["id"]==job["id"])["durum"]="hata"
    assert tekrar._onay_durumu(p,k["id"],r) == "hazirlik_hatasi"
    assert tekrar._iptal_hedefi(p,t,k["id"])
    image_catalog(p,age=30)
    assert tekrar._onay_durumu(p,k["id"],r) == "kaynak_bekliyor"
    with pytest.raises(dg.Hata): tekrar.teslim_gorseli(p,k["id"],k["gorseller"][0])
    r["iptal_veriliyor"]=True
    assert tekrar._onay_durumu(p,k["id"],r) == "iptal_istendi"
    put(p,dg.SONUC,{"sonuclar":{k["id"]:{"durum":"tamam"}}})
    assert tekrar._onay_durumu(p,k["id"],r) == "tamam"


def test_image_http_upload_preview_and_command_scoped_delivery(ortam,monkeypatch):
    c,_,_=ortam
    p=c.panel
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p)
    t=tekrar.yeni(p,IG,"12345")
    giris(c)
    csrf=jeton(c.get("/tekrar/"+t["id"]).text)
    upload="/tekrar/"+t["id"]+"/gorsel/yukle"
    body=jpeg()
    assert c.post(upload,data={"rev":tekrar.rev(t)},files={"dosyalar":("fixture.jpg",body,"image/jpeg")}).status_code==403
    response=c.post(upload,data={"csrf":csrf,"rev":tekrar.rev(t)},files={"dosyalar":("fixture.jpg",body,"image/jpeg")},follow_redirects=False)
    assert response.status_code==303,response.text
    t=tekrar.depo(p).oku(t["id"])
    url=tekrar._gorsel_baglam(t)["gorseller"][0]["medya_url"]
    assert c.get(url).content==body
    assert c.get(url.replace(tekrar.rev(t),"stale")).status_code==409
    _,_,token=tekrar._onizleme(request(p),t["id"],tekrar.rev(t),"instagram")
    k=tekrar._onay_hazirla(request(p),t["id"],token)
    queue=dict(k);queue.pop("metin")
    put(p,dg.KOMUT,{"komutlar":[queue]});put(p,dg.SONUC,{"sonuclar":{}})
    p.komixi.ozet=hashlib.sha256(b"synthetic-pc-token").hexdigest()
    pc={"authorization":"Bearer synthetic-pc-token"}
    read={"authorization":"Bearer "+"r"*40}
    monkeypatch.setenv("PANEL_YAYIN_OKUMA","r"*40)
    endpoint=f"/ajan/kesit/yayin-gorsel/{k['id']}/{k['gorseller'][0]}.jpg"
    assert c.get(endpoint).status_code==401
    assert c.get(endpoint,headers=read).status_code==401
    assert c.get(endpoint,headers=pc).content==body
    assert c.get("/ajan/kesit/yayin/hazir",headers=read).json()["ig_gorsel_v1"] is True
    assert c.get("/ajan/kesit/medya/"+k["gorseller"][0]+".jpg",headers=pc).status_code==404
    assert c.get("/kesit/medya/"+k["gorseller"][0]+".jpg").status_code==404
    image_catalog(p,gorunurluk="private")
    assert c.get(url).status_code==409
    assert c.get(endpoint,headers=pc).status_code==404
    assert c.get("/ajan/kesit/yayin/"+k["id"],headers=read).status_code==404
    hidden=c.get("/tekrar/"+t["id"])
    assert hidden.status_code==200 and "/iptal" in hidden.text
    assert "Original description" not in hidden.text
    monkeypatch.delenv("PANEL_IG_GORSEL_V1")
    assert "ig_gorsel_v1" not in c.get("/ajan/kesit/yayin/hazir",headers=read).json()


def test_corrupt_frozen_image_storage_is_skipped(p,monkeypatch):
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p);image_ledger(p,[jpeg()])
    _,k=image_approved(p)
    d=kesit.depo(p);kid=k["oge"][6:]
    t=d.taslak(kid);t["surumler"]=[None];d.kaydet(t)
    assert d.taslak(kid) is None


def test_explicit_oversized_album_reason(p,monkeypatch):
    monkeypatch.setenv("PANEL_IG_GORSEL_V1","1")
    image_catalog(p,11)
    with pytest.raises(dg.Hata,match="10'dan fazla"):
        tekrar.yeni(p,IG,"12345")
