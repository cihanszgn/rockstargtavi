"""Faz D panel paylaşımı: taslak sayfasından Paylaş / Zamanla / Şimdi paylaş -> onay sayfası -> kuyruğa TEK kesit_paylas
komutu + bilgisayara TEK 'kesit_hazirla' işi. Bekleyen paylaşım varken ikinci basış, iki ayrı onay sayfası, onaydan
sonra değişen metin ya da sürüm ve Komixi Reels reddedilir; iptal komutu hazırlık işini düşürür. Gerçek hesap yok."""
import json
import os
import pathlib
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

import pytest

pytest.importorskip("starlette")
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from panel import dogrula, kesit, komixi_c  # noqa: E402
from test_kesit_panel import PARCA, _form, _paket, ajan_bitir, csrf, kc, sha, yeni_taslak  # noqa: E402,F401
from test_panel_yazma import bas, git, jeton, ortam  # noqa: E402,F401

TR = timezone(timedelta(hours=3))


@pytest.fixture()
def ko(kc, request):
    _, origin, _ = request.getfixturevalue("ortam")
    kc.origin = origin
    return kc


def kuyruk(c, tur="kesit_paylas"):
    try:
        b = json.loads(git(c.origin, "show", f"main:{dogrula.KOMUT}"))
    except Exception:
        return []
    liste = b.get("komutlar") if isinstance(b, dict) else b
    return [k for k in liste or [] if k.get("tur") == tur]


def hazirlik_isleri(c):
    return [i for i in komixi_c.merkez(c.ic)._isler if i["tur"] == "kesit_hazirla"]


def hazir_taslak(c, **ek):
    t = yeni_taslak(c, **ek)
    ajan_bitir(c, t, _paket(t))
    return t


def paylas(c, t, kip="paylas", **ek):
    return c.post(f"/kesit/{t}/paylas", data={"csrf": csrf(c), "kip": kip, **ek}, follow_redirects=False)


def onayla(c, sayfa):
    return c.post("/onay", data={"csrf": jeton(sayfa), "jeton": jeton(sayfa, "jeton")}, follow_redirects=False)


def test_onay_sayfasi_tek_komut_ve_tek_hazirlik_isi(ko, monkeypatch):
    t = hazir_taslak(ko)
    r = paylas(ko, t)
    assert r.status_code == 200, r.text
    for parca in ("Gerçek başlık", "Gerçek açıklama", "#oyun", "YouTube Shorts", "Tahmini yayın"):
        assert parca in r.text, parca
    assert kuyruk(ko) == [] and hazirlik_isleri(ko) == []          # onaysız hiçbir şey yazılmaz
    r2 = onayla(ko, r.text)
    assert r2.status_code == 303
    ks = kuyruk(ko)
    assert len(ks) == 1
    k = ks[0]
    assert (k["oge"], k["kanal"], k["platformlar"], k["ad"], k["kip"], k["dil"]) == \
        ("kesit-" + t, "ctrl-agame", ["youtube"], "youtube", "paylas", "tr")
    assert "metin" not in k
    metin = {"baslik": "Gerçek başlık", "aciklama": "Gerçek açıklama", "etiketler": ["#oyun"]}
    assert k["metin_ozeti"] == dogrula._metin_ozeti(metin)
    monkeypatch.setenv("PANEL_YAYIN_OKUMA", "x"*40)
    url = "/ajan/kesit/yayin/" + k["id"]
    assert ko.get(url).status_code == 401
    yanit = ko.get(url, headers={"Authorization": "Bearer " + "x"*40})
    assert yanit.json() == metin and yanit.headers["cache-control"] == "no-store"
    assert (k["video_sha256"], k["surum_no"]) == (sha(b"video-1"), 1)
    isler = hazirlik_isleri(ko)
    assert len(isler) == 1
    v = isler[0]["veri"]
    assert (v["komut"], v["taslak"], v["mp4"], v["video_sha256"]) == (k["id"], t, sha(b"video-1") + ".mp4",
                                                                       sha(b"video-1"))
    # aynı onay jetonu ikinci kez: ikinci komut yok
    onayla(ko, r.text)
    assert len(kuyruk(ko)) == 1
    # bekleyen paylaşım varken yeni basış onay sayfası açmaz
    r3 = paylas(ko, t, "simdi")
    assert r3.status_code == 303 and "bekleyen" in unquote(r3.headers["location"])
    assert len(kuyruk(ko)) == 1 and len(hazirlik_isleri(ko)) == 1
    assert "Paylaşım komutu bekliyor" in ko.get(f"/kesit/{t}").text


def test_ig_only_onay_tam_metin_ve_sinir(ko, monkeypatch):
    t = hazir_taslak(ko, platformlar=["instagram"])
    assert ko.get(f"/kesit/{t}").status_code == 200  # apply the completed PC fixture first
    d = kesit.depo(ko.app)
    tas = d.taslak(t)
    tas["metin"].update(baslik="", aciklama="x"*2201, etiketler=[])
    d.kaydet(tas)
    r = paylas(ko,t)
    assert r.status_code == 303 and "2200" in unquote(r.headers["location"])
    tas["metin"]["aciklama"] = "  " + "x"*710 + "🔥 #son  "
    d.kaydet(tas)
    r = paylas(ko,t)
    assert r.status_code == 200 and "🔥 #son" in r.text
    assert onayla(ko,r.text).status_code == 303
    k = kuyruk(ko)[0]
    monkeypatch.setenv("PANEL_YAYIN_OKUMA","x"*40)
    resp = ko.get("/ajan/kesit/yayin/"+k["id"], headers={"Authorization":"Bearer "+"x"*40})
    assert resp.json() == {"baslik":"", "aciklama":tas["metin"]["aciklama"], "etiketler":[]}


def test_readiness_requires_auth_and_discloses_no_account(ko, monkeypatch):
    monkeypatch.setenv("PANEL_YAYIN_OKUMA","x"*40)
    path = "/ajan/kesit/yayin/hazir"
    assert ko.get(path).status_code == 401
    resp = ko.get(path, headers={"Authorization":"Bearer "+"x"*40})
    assert resp.status_code == 200
    assert resp.json() == {"surum":1, "hedef_ozeti":dogrula.yayin_hedef_ozeti(dogrula.yayin_belge(ko.ic.state.panel.kok, dogrula.AYAR))}
    assert resp.headers["cache-control"] == "no-store"
    ledger = ko.ic.state.panel.kok / dogrula.DEFTER
    ledger.write_text("{", encoding="utf8")
    failure = ko.get(path, headers={"Authorization":"Bearer "+"x"*40})
    assert failure.status_code == 503 and "hedef_ozeti" not in failure.text


def test_iki_onay_sayfasi_acilsa_da_tek_komut(ko):
    t = hazir_taslak(ko)
    s1, s2 = paylas(ko, t).text, paylas(ko, t, "simdi").text
    assert onayla(ko, s1).status_code == 303
    r = onayla(ko, s2)
    assert r.status_code == 303 and "bekleyen" in unquote(r.headers["location"])
    assert len(kuyruk(ko)) == 1 and len(hazirlik_isleri(ko)) == 1


def test_komixi_taslagi_yalniz_youtube_shorts(ko):
    t = hazir_taslak(ko, kanal="komixi", platformlar=["youtube", "instagram"])
    d = kesit.depo(ko.app)
    tas = d.taslak(t)
    tas["hedef"]["platformlar"] = ["youtube", "instagram"]      # diskte bozulmuş olsa bile
    d.kaydet(tas)
    r = paylas(ko, t)
    assert r.status_code == 200 and "Komixi" in r.text and "Instagram" not in r.text
    onayla(ko, r.text)
    k = kuyruk(ko)[0]
    assert (k["kanal"], k["platformlar"], k["ad"]) == ("komixi", ["youtube"], "youtube")


def test_ctrl_agame_reels_secilince_iki_hedef(ko):
    t = hazir_taslak(ko, platformlar=["youtube", "instagram"])
    r = paylas(ko, t)
    assert "Instagram Reels" in r.text
    onayla(ko, r.text)
    assert kuyruk(ko)[0]["platformlar"] == ["youtube", "instagram"]


def test_onizlemeden_sonra_metin_ya_da_surum_degisirse_paylasilmaz(ko):
    t = hazir_taslak(ko)
    r = paylas(ko, t)
    f = _form(ko, t)
    ko.post(f"/kesit/{t}/islem", data=dict(f, islem="kaydet", baslik="Başka başlık", aciklama="Gerçek açıklama",
                                            etiketler="#oyun"), follow_redirects=False)
    once = bas(ko.origin)
    r2 = onayla(ko, r.text)
    assert r2.status_code == 303 and "değişti" in unquote(r2.headers["location"])
    assert bas(ko.origin) == once and hazirlik_isleri(ko) == []
    # sürüm değişti (eski sürüme dönüş / yeni sürüm): onaylanan video bu değil
    r = paylas(ko, t)
    d = kesit.depo(ko.app)
    tas = d.taslak(t)
    tas["surumler"].append(dict(tas["surumler"][0], no=2, mp4=sha(b"video-2") + ".mp4", sha256=sha(b"video-2")))
    tas["etkin_surum"] = 2
    d.kaydet(tas)
    r2 = onayla(ko, r.text)
    assert "değişti" in unquote(r2.headers["location"]) and bas(ko.origin) == once


def test_paylasilamayan_taslaklar(ko):
    t2 = yeni_taslak(ko)
    ajan_bitir(ko, t2, _paket(t2, ai=False))             # yapay zekâ metni yok: başlık boş
    t = yeni_taslak(ko, veri=os.urandom(PARCA * 2))      # sürüm yok (bilgisayar henüz hazırlamadı)
    r = paylas(ko, t)
    assert r.status_code == 303 and "sürüm" in unquote(r.headers["location"])
    r = paylas(ko, t2)
    assert r.status_code == 303 and "Başlık" in unquote(r.headers["location"])
    r = paylas(ko, t2, "bilinmeyen")
    assert r.status_code == 303
    assert ko.post(f"/kesit/{'0' * 32}/paylas", data={"csrf": csrf(ko), "kip": "paylas"}).status_code == 404
    assert ko.post(f"/kesit/{t2}/paylas", data={"kip": "paylas"}).status_code == 403     # CSRF yok
    assert kuyruk(ko) == []


def test_zamanla_sinirlari_ve_tahmin(ko):
    t = hazir_taslak(ko)
    simdi = datetime.now(TR)
    for zaman in ("", "2020-01-01T10:00", (simdi + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M")):
        assert paylas(ko, t, "zamanla", zaman=zaman).status_code == 303, zaman
    z = (simdi + timedelta(hours=30)).replace(minute=0, second=0, microsecond=0)
    r = paylas(ko, t, "zamanla", zaman=z.strftime("%Y-%m-%dT%H:%M"))
    assert r.status_code == 200 and z.strftime("%d.%m.%Y %H:%M") in r.text
    onayla(ko, r.text)
    k = kuyruk(ko)[0]
    assert k["kip"] == "zamanla" and dogrula.zaman(k["zaman"]) == z.astimezone(timezone.utc)
    assert dogrula.zaman(k["son"]) > dogrula.zaman(k["zaman"])


def test_simdi_ve_pc_kapali_uyarisi(ko):
    t = hazir_taslak(ko)
    r = paylas(ko, t, "simdi")
    assert r.status_code == 200 and "bilgisayar kapalı" in r.text and "5–15 dakika" in r.text


def test_iptal_hazirligi_dusurur_yeniden_paylasimi_bekletir(ko):
    t = hazir_taslak(ko)
    onayla(ko, paylas(ko, t).text)
    hedef = kuyruk(ko)[0]["id"]
    r = ko.post(f"/kesit/{t}/paylasim_iptal", data={"csrf": csrf(ko)}, follow_redirects=False)
    assert r.status_code == 303
    ip = kuyruk(ko, "komixi_iptal")
    assert len(ip) == 1 and ip[0]["hedef"] == hedef and ip[0]["oge"] == "kesit-" + t
    assert [i["durum"] for i in hazirlik_isleri(ko)] == ["iptal"]
    assert "İptal istendi" in ko.get(f"/kesit/{t}").text
    assert paylas(ko, t).status_code == 303  # yayın akışının doğrulaması beklenir
    r = ko.post(f"/kesit/{t}/paylasim_iptal", data={"csrf": csrf(ko)}, follow_redirects=False)
    assert len(kuyruk(ko, "komixi_iptal")) == 1                    # iptal edilecek bekleyen yok


def test_onaydan_sonra_duzenleme_bekleyen_paylasimi_iptal_eder(ko):
    t = hazir_taslak(ko)
    onayla(ko, paylas(ko, t).text)
    hedef = kuyruk(ko)[0]["id"]
    f = _form(ko, t)
    # metni değiştirmeyen kaydet bekleyen paylaşıma dokunmaz
    r = ko.post(f"/kesit/{t}/islem", data=dict(f, islem="kaydet"), follow_redirects=False)
    assert r.status_code == 303 and kuyruk(ko, "komixi_iptal") == []
    assert [i["durum"] for i in hazirlik_isleri(ko)] == ["bekliyor"]
    f = _form(ko, t)
    r = ko.post(f"/kesit/{t}/islem", data=dict(f, islem="kaydet", baslik="Onaydan sonra değişti"),
                follow_redirects=False)
    assert r.status_code == 303
    assert "Bekleyen paylaşım için iptal istendi" in unquote(r.headers["location"])
    ip = kuyruk(ko, "komixi_iptal")
    assert len(ip) == 1 and ip[0]["hedef"] == hedef and ip[0]["oge"] == "kesit-" + t
    assert [i["durum"] for i in hazirlik_isleri(ko)] == ["iptal"]
    assert paylas(ko, t).status_code == 303  # iptal kesinleşmedi


def test_onaydan_sonra_surum_degisince_bekleyen_paylasim_iptal(ko):
    t = hazir_taslak(ko)
    assert ko.get(f"/kesit/{t}").status_code == 200
    d = kesit.depo(ko.app)
    tas = d.taslak(t)
    tas["surumler"].append(dict(tas["surumler"][0], no=2, mp4=sha(b"video-2") + ".mp4", sha256=sha(b"video-2")))
    d.kaydet(tas)
    onayla(ko, paylas(ko, t).text)
    hedef = kuyruk(ko)[0]["id"]
    f = _form(ko, t)
    r = ko.post(f"/kesit/{t}/islem", data=dict(f, islem="surum", surum="2"), follow_redirects=False)
    assert r.status_code == 303
    ip = kuyruk(ko, "komixi_iptal")
    assert len(ip) == 1 and ip[0]["hedef"] == hedef


def test_paylas_formu_taslak_sayfasinda(ko):
    t = hazir_taslak(ko)
    s = ko.get(f"/kesit/{t}").text
    assert f'action="/kesit/{t}/paylas"' in s and 'value="zamanla"' in s and 'value="simdi"' in s


def test_uygulama_kesit_rotalarini_ve_menu_bagini_icerir(ortam):
    c, _, _ = ortam
    ic = c.app
    while not hasattr(ic, "router"):
        ic = ic.app
    yollar = {getattr(r, "path", None) for r in ic.routes}
    assert {"/kesit", "/kesit/{kimlik}/paylas", "/kesit/{kimlik}/paylasim_iptal"} <= yollar
    assert {"kesit_isle", "kesit_hazirla"} <= set(komixi_c.AGIR)
    from test_panel_yazma import giris
    giris(c)
    assert 'href="/kesit"' in c.get("/").text


def eski_kopya(c):
    d = kesit.depo(c.app)
    ilk = hazir_taslak(c)
    c.get(f"/kesit/{ilk}")
    t = d.taslak(ilk)
    t["id"] = "ab" * 16
    t["hedef"]["platformlar"] = ["instagram", "youtube"]
    d.kaydet(t)
    return ilk, t


def test_onay_cakisma(ko):
    ilk, t = eski_kopya(ko)
    a, b = paylas(ko, ilk).text, paylas(ko, t["id"]).text
    assert onayla(ko, a).status_code == 303
    r = onayla(ko, b)
    assert "YouTube" in unquote(r.headers["location"])
    assert len(kuyruk(ko)) == 1
    assert paylas(ko, t["id"]).status_code == 303


def test_ayni_anda_cakisma(ko):
    ilk, t = eski_kopya(ko)
    p = ko.ic.state.panel
    def komut(kimlik, hedef):
        k = {"tur": "kesit_paylas", "oge": "kesit-" + kimlik, "kanal": "ctrl-agame", "platformlar": hedef,
                "video_sha256": sha(b"video-1"), "metin_ozeti": komixi_c.metin_ozeti(kesit.paylasim_metni(t))}
        dogrula.hedef_dondur(k, dogrula.yayin_belge(p.kok, dogrula.AYAR))
        return k
    a, b = komut(ilk, ["youtube"]), komut(t["id"], ["instagram", "youtube"])
    try:
        assert kesit.onay_al(p, a) is None
        assert "YouTube" in kesit.onay_al(p, b)
    finally:
        kesit.onay_birak(a)
        kesit.onay_birak(b)


def test_defter_cakisma(ko):
    ilk, t = eski_kopya(ko)
    p = ko.ic.state.panel
    yol = p.kok / "sosyal/gonderilenler.json"
    yol.parent.mkdir(exist_ok=True)
    for durum in ("niyet", "elle_bak", "tamam"):
        yol.write_text(json.dumps({"k": {"id": "kesit-" + ilk, "platform": "youtube", "durum": durum}}))
        assert "YouTube" in kesit.paylasim_engeli(p, t)
        t["hedef"]["platformlar"] = ["instagram"]
        assert kesit.paylasim_engeli(p, t) is None
        t["hedef"]["platformlar"] = ["youtube"]
    t["ham"]["sha256"] = sha(b"different")
    assert kesit.paylasim_engeli(p, t) is None


def test_hedef_degisince_bekleyen_onay_iptal(ko):
    t = hazir_taslak(ko)
    onayla(ko, paylas(ko, t).text)
    f = dict(_form(ko, t), islem="kaydet", platform_var="1", platform_instagram="1")
    ko.post(f"/kesit/{t}/islem", data=f, follow_redirects=False)
    assert len(kuyruk(ko, "komixi_iptal")) == 1


def test_komut_sonucunda_kesin_hata_yeniden_denenebilir(ko):
    ilk, t = eski_kopya(ko)
    onayla(ko, paylas(ko, ilk).text)
    kid = kuyruk(ko)[0]["id"]
    p = ko.ic.state.panel
    for durum in ("tamam", "belirsiz", "hata", "gonderilmedi"):
        (p.kok / dogrula.SONUC).write_text(json.dumps({"sonuclar": {kid: {"durum": durum}}}))
        engel = kesit.paylasim_engeli(p, t)
        if durum == "gonderilmedi":
            assert engel is None
        else:
            assert "YouTube" in engel


def test_deployment_gate_rejects_before_enqueue(ko, monkeypatch):
    t = hazir_taslak(ko)
    page = paylas(ko, t)
    assert page.status_code == 200
    before = bas(ko.origin)
    monkeypatch.setenv("PANEL_YAYIN_ETKIN", "0")
    result = onayla(ko, page.text)
    assert result.status_code == 400
    assert "Panelden sosyal" in result.text
    assert kuyruk(ko) == [] and hazirlik_isleri(ko) == []
    assert bas(ko.origin) == before
