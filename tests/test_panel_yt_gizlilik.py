"""Çevrimdışı gizlilik sınırları. Yalnız uydurma kayıtlar ve bellek içi HTTP."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from starlette.testclient import TestClient

from panel import app, data_loader as dl, dogrula, yayinda
from test_panel_guvenlik import _OZET, giris_yap
from test_panel_veri import ornek_depo, yaz

YT = "ctrl_agame_youtube"
KX = "komixi_youtube"
VID = "AbCdEfGhIjK"
BAG = "oyun-test|tr|youtube|short"


def zaman(saat=0):
    return (datetime.now(timezone.utc) - timedelta(hours=saat)).isoformat(timespec="seconds")


def kanal(an, *satir):
    return {"durum": "tamam", "guncelleme": an, "kanal_kimligi": "UCctrl", "ogeler": list(satir)}


def video(an, kimlik=VID, baslik="Açık", **ek):
    return {"kimlik": kimlik, "kanal_kimligi": "UCctrl", "gorunurluk": "public", "gorunurluk_olculdu": an, "baslik": baslik,
            "aciklama": baslik + " bilgi", "etiketler": [baslik], **ek}


@pytest.fixture
def depo(tmp_path):
    kok = ornek_depo(tmp_path / "depo")
    an = zaman(1)
    kl = json.loads((kok / yayinda.KANAL).read_text(encoding="utf-8"))
    kl["guncelleme"] = an
    kl["hesaplar"][YT] = kanal(an, video(an))
    kl["hesaplar"][KX] = dict(kanal(an, video(an, "YTAAAAAAAA1", "Komixi açık", kanal_kimligi="UCkomixi")),
                              kanal_kimligi="UCkomixi")
    yaz(kok / yayinda.KANAL, kl)
    yaz(kok / yayinda.DEFTER, {BAG: {"kimlik": VID, "id": "oyun-test", "durum": "tamam", "dil": "tr",
                                    "platform": "youtube", "bicim": "short"}})
    return kok, kl


@pytest.fixture
def istemci(depo, tmp_path, monkeypatch):
    kok, _ = depo
    for k, v in {"PANEL_REPO_KOK": str(kok), "PANEL_VERI": str(tmp_path / "veri"), "PANEL_ARKA_PLAN": "0",
                 "PANEL_SIFRE_HASH": _OZET, "PANEL_GUVENLI_CEREZ": "1", "PANEL_YAZICI_KUYRUK": ""}.items():
        monkeypatch.setenv(k, v)
    p = app.panel_olustur()
    with TestClient(app.uygulama(p), base_url="https://testserver") as c:
        assert giris_yap(c).status_code == 303
        c.panel = p
        yield c


def test_yalniz_ayni_turda_tekil_acik_satirlar_listelenir(depo, istemci):
    kok, kl = depo
    an = kl["guncelleme"]
    for hesap in (YT, KX):
        prefix = "A" if hesap == YT else "B"
        rows = kl["hesaplar"][hesap]["ogeler"]
        for n, durum in enumerate(("private", "unlisted", None, "", "unknown")):
            row = video(an, prefix + str(n)*10, "SIR")
            if durum is None:
                del row["gorunurluk"]
            else:
                row["gorunurluk"] = durum
            rows.append(row)
        rows.extend([video(zaman(48), prefix+"5"*10, "SIR"), video(an, prefix+"6"*10, "SIR"),
                     video(an, prefix+"6"*10, "SIR", gorunurluk="private"), video(None, prefix+"7"*10, "SIR"),
                     video(an, "XX123456789", "SIR")])
    yaz(kok / yayinda.KANAL, kl)
    istemci.panel.yeniden_yukle()
    for hesap, api, baslik in ((YT, "/api/ctrl/posts", "Açık"), (KX, "/api/komixi/channel", "Komixi açık")):
        for url in (api, "/yayinda?hesap=" + hesap):
            r = istemci.get(url)
            assert r.status_code == 200 and baslik in r.text
            assert "SIR" not in r.text
        assert "Aramaya uyan gönderi yok" in istemci.get(f"/yayinda?hesap={hesap}&q=SIR").text
    assert istemci.get("/yayinda/duzenle?kimlik=" + VID).status_code == 200
    assert "GTA VI" in istemci.get("/api/ctrl/posts").text
    assert istemci.panel.veri.kanal_sayisi(KX) == 1


@pytest.mark.parametrize("durum,an", [
    ("tamam", zaman(27)), ("tamam", zaman(-1)), ("tamam", "bozuk"),
    ("tamam", None), ("hata", zaman()), ("tam", zaman()), ("", zaman()),
])
def test_bayat_veya_dogrulanmamis_liste_formu_acmaz(depo, istemci, durum, an):
    kok, kl = depo
    kl["guncelleme"] = an
    kl["hesaplar"][YT] = dict(kanal(an, video(an)), durum=durum)
    yaz(kok / yayinda.KANAL, kl)
    assert istemci.get("/yayinda/duzenle?kimlik=" + VID).status_code == 404
    assert dl.yukle(kok).kanal_sayisi(YT) == 0


def test_gizli_klip_ve_defterden_metin_geri_gelmez(depo, istemci):
    kok, kl = depo
    kl["hesaplar"][KX]["ogeler"][0]["gorunurluk"] = "private"
    yaz(kok / yayinda.KANAL, kl)
    yaz(kok / yayinda.DEFTER, {"x": {"platform": "youtube", "kimlik": "YTAAAAAAAA1", "hesap": "klip",
                                     "gizli": True, "not": "SIR", "url": "https://youtu.be/YTAAAAAAAA1"}})
    istemci.panel.yeniden_yukle()
    v = istemci.panel.veri
    dl.yt_olcum_uygula(v, {"YTAAAAAAAA1": {"durum": "acik", "zaman": zaman()}})
    for url in ("/api/komixi/channel", "/api/komixi/clips", "/komixi", "/komixi?bolum=klipler"):
        r = istemci.get(url)
        assert r.status_code == 200
        assert all(x not in r.text for x in ("Komik an", "SIR", "k1.jpg", "youtu.be/YTAAAAAAAA1"))
    g, = v.hesap(KX)
    assert g.kaynak == "defter" and not g.liste_sonrasi and not g.kapak
    assert not dl.suz([g], ara="Komik an")
    assert any(k.durum == "hazir" and k.kapak.endswith("k3.jpg") for k in v.klipler)


def test_yayin_gecmisinde_eski_ve_yeni_metin_saklanmaz(istemci):
    d = istemci.panel.denetim
    sid = "a" * 32
    k = {"tur": "yayin_guncelle", "alanlar": {"baslik": "SIR"}}
    d.ekle({"id": sid, "kim": "test", "olusturma": zaman(), "dosya": dogrula.KOMUT, "tur": "komut",
            "komut": k}, ip="test", eylem="yayin", ozet="SIR", mesaj="SIR")
    d.sonuclandir(sid, {"durum": "tamam", "mesaj": "SIR"})
    with sqlite3.connect(d.yol) as db:
        assert "SIR" not in str(db.execute("SELECT * FROM denetim").fetchall())
        db.execute("UPDATE denetim SET ozet='SIR', mesaj='SIR', yamalar=?", (json.dumps(k),))
    assert d.bul(sid)["durum"] == "tamam" and "SIR" not in str(d.bul(sid))
    for url in ("/api/history", "/gecmis", "/yayinda?islem=" + sid):
        r = istemci.get(url)
        assert r.status_code == 200 and "SIR" not in r.text


def test_kapali_sonuc_ve_celisen_hedef_gosterilmez(depo, istemci):
    kok, _ = depo
    sid = "b" * 32
    s = {"oge": "oyun-test", "durum": "tamam", "zaman": zaman(), "ayrinti": "SIR",
         "yayin": {"kimlik": "SIR12345678", "islem": "guncelle", "yazildi": True, "sonraki": {"baslik": "SIR"}}}
    yaz(kok / dogrula.SONUC, {"sonuclar": {sid: s, "c" * 32: s}})
    yaz(kok / dogrula.KOMUT, {"komutlar": [{"id": sid, "tur": "yayin_guncelle", "oge": "oyun-test", "kimlik": VID}]})
    for url in ("/yayinda", "/yayinda/duzenle?kimlik=" + VID):
        r = istemci.get(url)
        assert r.status_code == 200 and "SIR" not in r.text



HEDEF = "d" * 32


def onizle(kok, c, geri):
    from test_panel_yazma import jeton
    if geri:
        s = {"id": HEDEF, "oge": "oyun-test", "ad": "youtube", "dil": "tr", "durum": "tamam", "zaman": zaman(),
             "yayin": {"islem": "guncelle", "kimlik": VID, "yazildi": True,
                       "onceki": {"baslik": "Önce"}, "sonraki": {"baslik": "Sonra"}}}
        yaz(kok / dogrula.SONUC, {"sonuclar": {HEDEF: s}})
    csrf = jeton(c.get("/yayinda").text)
    url = "/yayinda/geri-al" if geri else "/yayinda/onizle"
    r = c.post(url, data={"csrf": csrf, "hedef": HEDEF, "kimlik": VID, "baslik": "Yeni", "aciklama": "Açık bilgi"},
               follow_redirects=False)
    return csrf, r


@pytest.mark.parametrize("geri", [False, True])
@pytest.mark.parametrize("degisim", ["gecerli", "gizli", "cift", "yanlis", "kanal", "eksik", "metin", "komut"])
def test_onaydan_hemen_once_yeniden_dogrula(depo, istemci, geri, degisim):
    from test_panel_yazma import jeton
    kok, kl = depo
    csrf, r = onizle(kok, istemci, geri)
    assert r.status_code == 200
    j = jeton(r.text, "jeton")
    p = istemci.panel
    o = p.onizlemeler[j]
    if degisim == "gecerli":
        assert yayinda.onay_al(p, o["komut"], o["yayin_kaniti"]) is None
        yayinda.onay_birak(p, o["komut"], None)
        return
    if degisim == "gizli":
        kl["hesaplar"][YT]["ogeler"][0]["gorunurluk"] = "unlisted"
        yaz(kok / yayinda.KANAL, kl)
    if degisim in ("cift", "yanlis"):
        d = json.loads((kok / yayinda.DEFTER).read_text("utf-8"))
        if degisim == "cift":
            d["xyz|klip|youtube|short"] = dict(d[BAG], hesap="klip")
        else:
            d[BAG]["id"] = "yanlis"
        yaz(kok / yayinda.DEFTER, d)
    if degisim in ("kanal", "eksik"):
        deger = "UCother" if degisim == "kanal" else ""
        yaz(kok / yayinda.MARKA, {"hesaplar": {"tr": {"youtube_kanal_kimligi": deger}}})
    if degisim == "metin":
        if geri:
            s = json.loads((kok / dogrula.SONUC).read_text("utf-8"))
            s["sonuclar"][HEDEF]["yayin"]["onceki"]["baslik"] = "Farklı"
            yaz(kok / dogrula.SONUC, s)
        else:
            kl["hesaplar"][YT]["ogeler"][0]["baslik"] = "Farklı"
            yaz(kok / yayinda.KANAL, kl)
    if degisim == "komut":
        o["komut"]["dil"] = "klip"
    r = istemci.post("/onay", data={"csrf": csrf, "jeton": j}, follow_redirects=False)
    assert r.status_code == 303 and "uyari=Video" in r.headers["location"]
    assert not p.denetim.liste()


@pytest.mark.parametrize("geri", [False, True])
def test_kanal_kimligi_olmadan_jeton_yok(depo, istemci, geri):
    kok, _ = depo
    yaz(kok / yayinda.MARKA, {})
    _, r = onizle(kok, istemci, geri)
    assert r.status_code in (400, 404) and not istemci.panel.onizlemeler
    assert json.loads((kok / yayinda.MARKA).read_text("utf-8")) == {}



def test_yeni_tur_yalniz_taze_satiri_yazar(tmp_path):
    from test_sosyal_olcum_kanal import so

    class Ag(so.SahteAg):
        def istek(self, method, url, **kwargs):
            if "/playlistItems?" in url:
                if "pageToken" in url:
                    raise so.sy.PaylasimHatasi("offline")
                return 200, {"items": [{"contentDetails": {"videoId": VID}}], "nextPageToken": "2"}
            return super().istek(method, url, **kwargs)

    paths = {k: tmp_path / (k + ".json") for k in (
        "kayit_yolu", "manifest_yolu", "ayar_yolu", "olcum_yolu", "ozet_yolu", "kanal_liste_yolu")}
    marka = {"hesaplar": {"tr": {"youtube_kanal_kimligi": "UCctrl"}}}
    yaz(tmp_path / "marka-kimlik.json", marka)
    path = paths["kanal_liste_yolu"]
    eski = zaman(1)
    yaz(path, {"hesaplar": {YT: kanal(eski, video(eski, "LG123456789", "SIR"))}})
    yaz(paths["olcum_yolu"], {"gonderiler": {"youtube|LG123456789": {"platform": "youtube", "url": "SIR", "bicim": "short"},
                                              "instagram|ig": {"platform": "instagram", "bicim": "reel"}}})
    sir = {"YT_TR_" + k: "sahte" for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")}
    simdi = datetime.now(timezone.utc)
    so.calistir(**paths, tum=sir, ag=Ag(), simdi=simdi)
    kl = json.loads(path.read_text("utf-8"))
    assert "SIR" not in str(kl) and kl["hesaplar"][YT]["durum"] == "kismi"
    row, = dl.kanal_hesaplari(kl, marka)[YT]["ogeler"]
    assert row["kimlik"] == VID and row["gorunurluk_olculdu"] == kl["guncelleme"]
    assert json.loads(paths["olcum_yolu"].read_text("utf-8"))["gonderiler"] == {"instagram|ig": {"platform": "instagram", "bicim": "reel"}}
    so.calistir(**paths, tum={}, ag=None, simdi=simdi)
    assert VID not in path.read_text("utf-8")


@pytest.mark.parametrize("durum", ["duplicate", "missing", "rejected", "foreign"])
def test_celisen_olcum_iki_sorguda_da_kapanir(durum):
    from test_sosyal_olcum_kanal import so

    class Ag(so.SahteAg):
        def istek(self, method, url, **kwargs):
            if "/videos?" in url:
                row = {"id": VID, "snippet": {"channelId": "UCctrl"}, "status": {"privacyStatus": "public"}}
                return 200, {"items": {"duplicate": [row, row], "missing": [],
                    "rejected": [dict(row, status=dict(row["status"], uploadStatus="rejected"))],
                    "foreign": [dict(row, id="XX123456789")]}[durum]}
            if "/playlistItems?" in url:
                return 200, {"items": [{"contentDetails": {"videoId": VID}}]}
            return super().istek(method, url, **kwargs)

    log = so.Gunluk([])
    sir = {k: "sahte" for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")}
    _, stats = so.youtube_olc(Ag(), sir, "tr", [{"kimlik": VID}], log, [], zaman(), "UCctrl")
    assert not stats and VID in log.kapali
    log = so.Gunluk([])
    rows, _, _ = so.youtube_kanal_listele(Ag(), sir, "tr", log, [], "UCctrl")
    assert not rows and VID in log.kapali



def test_onbellek_bayatlayinca_kanal_ve_klip_metinleri_kapanir(istemci, monkeypatch):
    class Saat(datetime):
        @classmethod
        def now(cls, tz=None):
            return super().now(tz) + timedelta(hours=27)

    assert "Komik an" in istemci.get("/api/komixi/clips").text
    monkeypatch.setattr(dl, "datetime", Saat)
    for url, kapali in (("/api/ctrl/posts", "Açık bilgi"), ("/api/komixi/channel", "Komixi açık"),
                        ("/api/komixi/clips", "Komik an")):
        r = istemci.get(url)
        assert r.status_code == 200 and kapali not in r.text
    assert "GTA VI" in istemci.get("/api/ctrl/posts").text
    g, = istemci.panel.veri.hesap(YT)
    assert g.kaynak == "defter" and g.kimlik == VID and not g.baslik
    assert any(k.durum == "hazir" and k.kapak.endswith("k3.jpg") for k in istemci.panel.veri.klipler)


@pytest.mark.parametrize("oge", ["oyun-test", "farkli"])
def test_eski_sonucun_serbest_metni_ve_yanlis_bagi_gosterilmez(depo, istemci, oge):
    kok, _ = depo
    s = {"oge": oge, "durum": "tamam", "zaman": zaman(), "ayrinti": "SIR",
         "ad": "youtube", "dil": "tr", "yayin": {"kimlik": VID, "islem": "guncelle", "yazildi": True,
         "onceki": {"baslik": "Önce"}, "sonraki": {"baslik": "Sonra" if oge == "oyun-test" else "SIR"}}}
    yaz(kok / dogrula.SONUC, {"sonuclar": {HEDEF: s}})
    for url in ("/yayinda", "/yayinda/duzenle?kimlik=" + VID):
        r = istemci.get(url)
        assert r.status_code == 200 and "SIR" not in r.text
        if oge == "oyun-test":
            assert "Sonra" in r.text


@pytest.mark.parametrize("geri", [False, True])
def test_onay_gecerli_komutu_tek_kez_iletir(depo, istemci, monkeypatch, geri):
    from test_panel_yazma import jeton

    kok, _ = depo
    p = istemci.panel
    iletilen = []
    yaz(kok / dogrula.KOMUT, {"komutlar": []})
    if not geri:
        yaz(kok / dogrula.SONUC, {"sonuclar": {}})
    monkeypatch.setattr(p.yazici, "durum", lambda: (True, ""))
    monkeypatch.setattr(p.yazici, "gonder", lambda i: iletilen.append(i) or {"durum": "bekliyor"})
    csrf, r = onizle(kok, istemci, geri)
    form = {"csrf": csrf, "jeton": jeton(r.text, "jeton")}
    r = istemci.post("/onay", data=form, follow_redirects=False)
    assert r.status_code == 303 and len(iletilen) == 1, r.headers.get("location")
    k = iletilen[0]["komut"]
    assert k["kimlik"] == VID and k["tur"] == ("yayin_geri_al" if geri else "yayin_guncelle")
    assert istemci.post("/onay", data=form, follow_redirects=False).status_code == 410
    assert len(iletilen) == 1 and len(p.denetim.liste()) == 1
    assert all(t not in str(p.denetim.liste()) for t in ("Önce", "Sonra", "Yeni"))


@pytest.mark.parametrize("alan", ["ad", "dil", "oge"])
def test_hedef_kaydi_eksilirse_geri_alma_iptal(depo, istemci, alan):
    from test_panel_yazma import jeton

    kok, _ = depo
    csrf, r = onizle(kok, istemci, True)
    yol = kok / dogrula.SONUC
    d = json.loads(yol.read_text("utf-8"))
    del d["sonuclar"][HEDEF][alan]
    yaz(yol, d)
    r = istemci.post("/onay", data={"csrf": csrf, "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    assert r.status_code == 303 and "uyari=Video" in r.headers["location"]
    assert not istemci.panel.denetim.liste()


@pytest.mark.parametrize("durum", ["cift_kanal", "video_hatasi", "sayac_hatasi"])
def test_iki_kaynakta_celiskili_video_dosyaya_yazilmaz(tmp_path, durum):
    from test_sosyal_olcum_kanal import so
    from test_yayin_duzenle import defter

    class Ag(so.SahteAg):
        kanal = "UCctrl"

        def istek(self, method, url, **kwargs):
            if "/channels?" in url:
                kod, d = super().istek(method, url, **kwargs)
                d["items"][0]["id"] = self.kanal
                return kod, d
            if "/playlistItems?" in url:
                return 200, {"items": [{"contentDetails": {"videoId": VID}}]}
            if "/videos?" in url:
                if (durum == "video_hatasi" and "contentDetails" in url) or (durum == "sayac_hatasi" and "contentDetails" not in url):
                    raise so.sy.PaylasimHatasi("offline")
                sahip = self.kanal
                if "contentDetails" in url:
                    self.kanal = "UCkomixi"
                return 200, {"items": [{"id": VID, "status": {"privacyStatus": "public"},
                                        "snippet": {"channelId": sahip, "title": "SIR"}, "statistics": {"viewCount": "42"}}]}
            return super().istek(method, url, **kwargs)

    paths = {k: tmp_path / (k + ".json") for k in (
        "kayit_yolu", "manifest_yolu", "ayar_yolu", "olcum_yolu", "ozet_yolu", "kanal_liste_yolu")}
    yaz(paths["kayit_yolu"], defter(zaman=zaman(1)))
    yaz(tmp_path / "marka-kimlik.json", {"hesaplar": {
        "tr": {"youtube_kanal_kimligi": "UCctrl"}, "klip": {"youtube_kanal_kimligi": "UCkomixi"}}})
    hesaplar = ["TR", "KLIP"] if durum == "cift_kanal" else ["TR"]
    sir = {f"YT_{h}_{k}": "sahte" for h in hesaplar for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")}
    so.calistir(**paths, tum=sir, ag=Ag(), simdi=datetime.now(timezone.utc))
    for key in ("olcum_yolu", "ozet_yolu", "kanal_liste_yolu"):
        sonuc = paths[key].read_text("utf-8")
        assert VID not in sonuc and "SIR" not in sonuc


@pytest.mark.parametrize("geri", [False, True])
@pytest.mark.parametrize("durum", ["CORRUPT", "isleniyor ", "bekle", "kismi", "gonderilmedi", "iptal", "isleniyor"])
def test_duzenleme_sonucu_gecersiz_veya_bekliyorsa_onay_yok(depo, istemci, monkeypatch, geri, durum):
    from test_panel_yazma import jeton

    kok, _ = depo
    p = istemci.panel
    monkeypatch.setattr(p.yazici, "durum", lambda: (True, ""))
    monkeypatch.setattr(p.yazici, "gonder", lambda _: pytest.fail("Geçersiz veya bekleyen sonuçla yazıcıya ulaştı"))
    csrf, r = onizle(kok, istemci, geri)
    assert r.status_code == 200
    sid = "c" * 32
    komut = {"id": sid, "tur": "yayin_guncelle", "oge": "oyun-test", "ad": "youtube", "dil": "tr",
             "kimlik": VID, "son": zaman(-1)}
    yaz(kok / dogrula.KOMUT, {"komutlar": [komut]})
    yol = kok / dogrula.SONUC
    sonuclar = json.loads(yol.read_text("utf-8"))["sonuclar"] if geri else {}
    sonuclar[sid] = {"oge": "oyun-test", "ad": "youtube", "dil": "tr", "durum": durum, "zaman": zaman()}
    yaz(yol, {"sonuclar": sonuclar})
    r = istemci.post("/onay", data={"csrf": csrf, "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    assert r.status_code == 303 and "uyari=" in r.headers["location"]
    assert not p.denetim.liste() and not yayinda._bellek(p)["onaylanan"]


@pytest.mark.parametrize("geri", [False, True])
def test_ilgisiz_gecerli_yayin_sonuclari_onayi_engellemez(depo, istemci, geri):
    from test_panel_yazma import jeton

    kok, _ = depo
    _, r = onizle(kok, istemci, geri)
    assert r.status_code == 200
    onizleme = istemci.panel.onizlemeler[jeton(r.text, "jeton")]
    yol = kok / dogrula.SONUC
    sonuclar = json.loads(yol.read_text("utf-8"))["sonuclar"] if geri else {}
    durumlar = ("tamam", "atlandi", "hata", "elle_bak", "isleniyor", "suresi_doldu", "iptal", "kismi", "gonderilmedi")
    for i, durum in enumerate(durumlar):
        sonuclar[f"{i:032x}"] = {"oge": f"kesit-{i}", "dil": "tr", "ad": "instagram_reel", "durum": durum}
    yaz(yol, {"sonuclar": sonuclar})
    assert yayinda.onay_al(istemci.panel, onizleme["komut"], onizleme["yayin_kaniti"]) is None
    yayinda.onay_birak(istemci.panel, onizleme["komut"], None)


@pytest.mark.parametrize("geri", [False, True])
@pytest.mark.parametrize("dosya", [dogrula.KOMUT, dogrula.SONUC])
@pytest.mark.parametrize("bozuk", [b"{", b"null", b"{}", b"\xff", b'{"komutlar":[null],"sonuclar":{"x":null}}',
    b'{"komutlar":[{"id":"x","tur":"yayin_guncelle","kimlik":""}],"sonuclar":{"x":{"durum":"tamam","yayin":{}}}}'])
def test_okunamayan_gecmis_onayi_durdurur(depo, istemci, monkeypatch, geri, dosya, bozuk):
    from test_panel_yazma import jeton

    kok, _ = depo
    p = istemci.panel
    monkeypatch.setattr(p.yazici, "durum", lambda: (True, ""))
    monkeypatch.setattr(p.yazici, "gonder", lambda _: pytest.fail("Geçersiz geçmiş yazıcıya ulaştı"))
    csrf, r = onizle(kok, istemci, geri)
    assert r.status_code == 200
    (kok / dosya).write_bytes(bozuk)
    r = istemci.post("/onay", data={"csrf": csrf, "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    assert r.status_code == 303 and "uyari=" in r.headers["location"]
    assert not p.denetim.liste() and not yayinda._bellek(p)["onaylanan"]


@pytest.mark.parametrize("url", [
    "https://www.youtube.com/shorts/XB123456789?next=https://youtu.be/AB123456789",
    "https://www.youtube.com/watch?next=https://youtu.be/AB123456789&v=XB123456789",
    "https://youtube.com/watch?v=AB123456789&v=XB123456789",
    "https://youtube.com/watch?v=AB123456789&%76=XB123456789",
    "https://youtube.com/shorts/AB123456789?v=XB123456789",
    "https://youtu.be/AB123456789X", "https://youtu.be/AB123456789/other",
    "https://notyoutube.com/watch?v=AB123456789", "https://evil@youtu.be/AB123456789",
    "https://example.org/#https://youtu.be/AB123456789",
])
def test_ic_ice_ve_belirsiz_url_gizli_klibi_acmaz(url):
    from test_sosyal_olcum_kanal import so

    k = dl.klip_coz("k", {"youtube": url, "metin": {"baslik": "SIR"}}, "", {"AB123456789": "public"}, True)
    assert k.baslik != "SIR" and not k.youtube_kimlik and not dl.yt_kimlik(url)
    assert not so.yt_kimligi(url)


@pytest.mark.parametrize("url", ["https://youtu.be/AB123456789?si=xyz",
    "https://www.youtube.com/watch?v=AB123456789&t=20", "https://youtube.com/shorts/AB123456789"])
def test_tekil_youtube_url(url):
    from test_sosyal_olcum_kanal import so

    assert dl.yt_kimlik(url) == so.yt_kimligi(url) == "AB123456789"


@pytest.mark.parametrize("durum", ["", "acik"])
def test_dogrulanmamis_defter_yalniz_kayit_olarak_kalir(depo, durum):
    kok, _ = depo
    yaz(kok / yayinda.DEFTER, {"y": {"platform": "youtube", "kimlik": "ZZ123456789", "zaman": zaman()}})
    v = dl.yukle(kok)
    if durum:
        dl.yt_olcum_uygula(v, {"ZZ123456789": {"durum": durum, "zaman": zaman()}})
    simdi = datetime.now(timezone.utc)
    h = next(h for h in dl.ozet(v, simdi)["hesaplar"] if h["anahtar"] == YT)
    assert h["defter_yalniz"] == 1 and h["son_7_gun"] == h["liste_sonrasi"] == 0
    assert h["son"] is None and any(g.kimlik == "ZZ123456789" for g in v.hesap(YT))
    assert next(s for s in dl.yayin_seridi(v, simdi)["satirlar"] if s["anahtar"] == YT)["toplam"] == 0


def olcum_yollari(tmp_path):
    return {k: tmp_path / (k + ".json") for k in (
        "kayit_yolu", "manifest_yolu", "ayar_yolu", "olcum_yolu", "ozet_yolu", "kanal_liste_yolu")}


@pytest.mark.parametrize("hata", ["bozuk_ig", "ozet", "olcum_yaz"])
def test_hata_eski_katalogu_geri_getirmez(tmp_path, monkeypatch, hata):
    from test_sosyal_olcum_kanal import so

    yollar = olcum_yollari(tmp_path)
    an = zaman(1)
    yol = yollar["kanal_liste_yolu"]
    marka = {"hesaplar": {"klip": {"youtube_kanal_kimligi": "UCkomixi"}}}
    yaz(tmp_path / "marka-kimlik.json", marka)
    eski = kanal(an, video(an, baslik="CACHED", kanal_kimligi="UCkomixi"))
    eski["kanal_kimligi"] = "UCkomixi"
    yaz(yol, {"guncelleme": an, "hesaplar": {KX: eski,
        "ctrl_agame_instagram": {"ogeler": [{"kimlik": "ig"}]}}})
    assert dl.kanal_hesaplari(json.loads(yol.read_text("utf-8")), marka)[KX]["toplam"] == 1
    yaz(yollar["olcum_yolu"], {"gonderiler": {"instagram|ig": {
        "platform": "instagram", "bicim": "reel", "son": {"views": 12}}}})
    if hata == "ozet":
        def dur(*args):
            raise RuntimeError("sahte")
        monkeypatch.setattr(so, "ozet_yaz", dur)
    elif hata == "olcum_yaz":
        yaz(yollar["olcum_yolu"], {"gonderiler": {"youtube|old": {"platform": "youtube"}}})
        from pathlib import Path
        asil = Path.write_text

        def engelle(self, *args, **kwargs):
            if self == yollar["olcum_yolu"]:
                raise OSError("sahte")
            return asil(self, *args, **kwargs)
        monkeypatch.setattr(Path, "write_text", engelle)
    try:
        so.calistir(**yollar, tum={}, ag=None, simdi=datetime.now(timezone.utc))
    except (RuntimeError, OSError):
        assert hata != "bozuk_ig"
    sonuc = json.loads(yol.read_text("utf-8"))
    assert "CACHED" not in str(sonuc) and sonuc["hesaplar"][KX]["ogeler"] == []
    assert sonuc["hesaplar"]["ctrl_agame_instagram"]["ogeler"] == [{"kimlik": "ig"}]


@pytest.mark.parametrize("kanal,sahip", [("UCkomixi", "UCother"), ("UCkomixi", "UCkomixi"),
    ("yanlis_olcum", "UCctrl"), ("yanlis_liste", "UCctrl"),
    (None, "UCctrl"), ("UCctrl", None), ("UCctrl", "UCother"), ("UCctrl", "UCctrl")])
@pytest.mark.parametrize("ayar", ["UCctrl", "", "cift"])
def test_elle_baglanan_hesap_ve_video_sahibi_birlikte_gerekir(tmp_path, kanal, sahip, ayar):
    from test_sosyal_olcum_kanal import so

    class Ag(so.SahteAg):
        def istek(self, method, url, **kwargs):
            if "/playlistItems?" in url:
                return 200, {"items": [{"contentDetails": {"videoId": VID}}]}
            kod, d = super().istek(method, url, **kwargs)
            if "/channels?" in url:
                if kanal in ("yanlis_olcum", "yanlis_liste"):
                    yanlis = (kanal == "yanlis_olcum") == ("statistics" in url)
                    d["items"][0]["id"] = "UCother" if yanlis else "UCctrl"
                else:
                    d["items"][0]["id"] = kanal
            if "/videos?" in url:
                d["items"][0]["snippet"].update(channelId=sahip, title="MARKER")
            return kod, d

    yollar = olcum_yollari(tmp_path)
    yol = tmp_path / "marka-kimlik.json"
    yaz(yol, {"hesaplar": {"tr": {"youtube_kanal_kimligi": ayar if ayar != "cift" else "UCctrl"},
                           "klip": {"youtube_kanal_kimligi": "UCctrl" if ayar == "cift" else "UCkomixi"}}})
    once = yol.read_bytes()
    yaz(yollar["kayit_yolu"], {BAG: {"kimlik": VID, "platform": "youtube", "durum": "tamam", "hesap": "tr"}})
    sir = {"YT_TR_" + k: "sahte" for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN")}
    o, _, _ = so.calistir(**yollar, tum=sir, ag=Ag(), simdi=datetime.now(timezone.utc))
    metin = yollar["kanal_liste_yolu"].read_text("utf-8")
    izin = ayar == kanal == sahip == "UCctrl"
    assert ("MARKER" in metin) == izin and ("youtube|" + VID in o["gonderiler"]) == izin
    assert yol.read_bytes() == once
    if kanal in ("yanlis_liste", "yanlis_olcum"):
        assert all("youtube|tr" not in k["hesaplar"] for k in o["kayitlar"])


@pytest.mark.parametrize("platform", ["youtube", "instagram"])
@pytest.mark.parametrize("sayfalar", [("A", "A"), ("A", "B", "A")])
def test_dongu_kismi_liste_ve_uyari_uretir(platform, sayfalar):
    from test_sosyal_olcum_kanal import so

    sir = {k: "sahte" for k in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN", "USER_ID", "TOKEN")}
    siradaki = iter(sayfalar)

    class Ag(so.SahteAg):
        def istek(self, method, url, **kwargs):
            if "/playlistItems?" in url:
                return 200, {"items": [{"contentDetails": {"videoId": VID}}], "nextPageToken": next(siradaki)}
            if "/media?" in url:
                return 200, {"data": [{"id": "ig"}], "paging": {"next": "url", "cursors": {"after": next(siradaki)}}}
            return super().istek(method, url, **kwargs)

    hatalar = []
    log = so.Gunluk([])
    if platform == "youtube":
        sonuc = so.youtube_kanal_listele(Ag(), sir, "tr", log, hatalar, "UCctrl")
    else:
        sonuc = so.instagram_kanal_listele(Ag(), sir, "tr", "v27.0", log, hatalar)
    rows, durum, hata = sonuc
    assert len(rows) == 1 and durum == "kismi" and hata and hatalar


@pytest.mark.parametrize("alan", ["kanal", "video", "eksik", "degisti"])
def test_kayitli_kanal_bagi_her_okumada_dogrulanir(depo, istemci, alan):
    kok, kl = depo
    h = kl["hesaplar"][YT]
    if alan == "kanal":
        h["kanal_kimligi"] = "UCother"
    elif alan == "video":
        h["ogeler"][0]["kanal_kimligi"] = "UCother"
    elif alan == "eksik":
        h["ogeler"][0].pop("kanal_kimligi")
    else:
        yaz(kok / yayinda.MARKA, {"hesaplar": {"tr": {"youtube_kanal_kimligi": "UCother"},
                                              "klip": {"youtube_kanal_kimligi": "UCkomixi"}}})
    yaz(kok / yayinda.KANAL, kl)
    v = dl.yukle(kok)
    assert v.kanal_sayisi(YT) == 0 and v.kanal_sayisi(KX) == 1
    assert v.kanal_sayisi("ctrl_agame_instagram") == 2
    assert any(g.kaynak == "defter" and not g.baslik for g in v.hesap(YT))
    assert istemci.get("/yayinda/duzenle?kimlik=" + VID).status_code == 404


def test_katalog_yazilamazsa_hata_gizlenmez(tmp_path, monkeypatch):
    from pathlib import Path
    from test_sosyal_olcum_kanal import so

    def engelle(self, hedef):
        raise PermissionError("sahte")

    monkeypatch.setattr(Path, "replace", engelle)
    with pytest.raises(so.KatalogHatasi):
        so._liste_yaz(tmp_path / "liste.json", {}, zaman(), so.Gunluk([]))
    assert not list(tmp_path.iterdir())
