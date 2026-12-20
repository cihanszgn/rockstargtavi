"""sosyal_olcum kanal listesi dışa aktarımı: öz-sınama + kısmi liste birleşimi."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import sosyal_olcum as so  # noqa: E402


def test_selftest_gecer():
    assert so.selftest() == 0


def test_birlestir_tamam_yeni_listeyi_alir():
    eski = [{"kimlik": "a", "zaman": "1"}, {"kimlik": "b", "zaman": "2"}]
    yeni = [{"kimlik": "a", "zaman": "1"}]
    assert so.kanal_birlestir(yeni, "tamam", eski) == yeni  # silinen öğe düşer


def test_birlestir_kismi_eskileri_korur_yeni_onde():
    eski = [{"kimlik": "a", "zaman": "2026-01-01", "izlenme": 1}, {"kimlik": "b", "zaman": "2026-01-02"}]
    yeni = [{"kimlik": "a", "zaman": "2026-01-01", "izlenme": 5}, {"kimlik": "c", "zaman": "2026-01-03"}]
    out = so.kanal_birlestir(yeni, "kismi", eski)
    assert [x["kimlik"] for x in out] == ["c", "b", "a"]
    assert next(x for x in out if x["kimlik"] == "a")["izlenme"] == 5


def test_birlestir_hata_bos_ise_eskiyi_tutar():
    eski = [{"kimlik": "a", "zaman": "1"}]
    assert so.kanal_birlestir([], "hata", eski) == eski
    assert so.kanal_birlestir([], "hata", []) == []


def test_youtube_listesi_etiketleri_ve_turkce_metni_saklar(monkeypatch):
    """E1 düzenleme formu mevcut etiketleri bu listeden gösterir; etiketsiz video boş liste alır."""
    monkeypatch.setattr(so.sy, "yt_erisim", lambda ag, sir: "erisim-belirteci")

    class Ag:
        def istek(self, method, url, **_):
            assert method == "GET"
            if "/channels?" in url:
                return 200, {"items": [{"id": "UCctrl", "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}
            if "/playlistItems?" in url:
                return 200, {"items": [{"contentDetails": {"videoId": "AbCdEfGhIjK"}},
                                       {"contentDetails": {"videoId": "ZyXwVuTsRqP"}}]}
            return 200, {"items": [
                {"id": "AbCdEfGhIjK", "status": {"privacyStatus": "public"}, "snippet": {"channelId": "UCctrl", "title": "Şişli çığ", "description": "ğüşöç",
                                                  "tags": ["oyun", "İnceleme"]}, "contentDetails": {"duration": "PT30S"}},
                {"id": "ZyXwVuTsRqP", "status": {"privacyStatus": "public"}, "snippet": {"channelId": "UCctrl", "title": "b"}, "contentDetails": {"duration": "PT30S"}}]}

    ogeler, durum, _ = so.youtube_kanal_listele(Ag(), {}, "tr", so.Gunluk([]), [], "UCctrl")
    bul = {o["kimlik"]: o for o in ogeler}
    assert durum == "tamam"
    assert bul["AbCdEfGhIjK"]["etiketler"] == ["oyun", "İnceleme"] and bul["AbCdEfGhIjK"]["baslik"] == "Şişli çığ"
    assert bul["ZyXwVuTsRqP"]["etiketler"] == []


@pytest.mark.parametrize("dil", ["tr", "klip"])
@pytest.mark.parametrize("senaryo", ["tam", "eksik", "yanlis", "gecersiz", "kismi", "hata", "bos_yanit", "anahtarsiz", "token"])
def test_ig_kimligi_yalniz_dogrulanmis_tam_listede(tmp_path, capsys, dil, senaryo):
    from types import SimpleNamespace
    from panel import yayinda

    uid = "17840000000000123" if senaryo != "gecersiz" else "sahte-kimlik"
    token = uid if senaryo == "token" else "EAA-test-token-12345"
    ad = "ctrl_agame_instagram" if dil == "tr" else "komixi_instagram"
    yollar = {k: tmp_path / (k + ".json") for k in (
        "kayit_yolu", "manifest_yolu", "ayar_yolu", "olcum_yolu", "ozet_yolu", "kanal_liste_yolu")}
    yol = yollar["kanal_liste_yolu"] = tmp_path / yayinda.KANAL
    yol.parent.mkdir(parents=True, exist_ok=True)
    yol.write_text(json.dumps({"hesaplar": {ad: {"platform": "instagram", "hesap_kimligi": "17840000000000000",
        "ogeler": [{"kimlik": "eski"}]}}}), encoding="utf-8")

    class Ag(so.SahteAg):
        def istek(self, method, url, **kwargs):
            if "/media?" in url:
                if senaryo == "hata" or senaryo == "kismi" and "after=" in url:
                    raise so.sy.PaylasimHatasi("offline")
                if senaryo == "bos_yanit":
                    return 200, {}
            kod, d = super().istek(method, url, **kwargs)
            if "username" in d:
                if senaryo == "eksik":
                    d.pop("id")
                else:
                    d["id"] = "999" if senaryo == "yanlis" else uid
            if "/media?" in url:
                d["data"][0]["id"] = "12346" if "after=" in url else "12345"
                d["data"][0]["caption"] = uid + " " + token
            return kod, d

    sir = {"IG_" + dil.upper() + "_" + k: v for k, v in {"USER_ID": uid, "TOKEN": token}.items()}
    if senaryo == "anahtarsiz":
        sir = {}
    olcum, ozet, _ = so.calistir(**yollar, tum=sir, ag=Ag(), simdi=datetime.now(timezone.utc))
    kl = json.loads(yol.read_text("utf-8"))
    h = kl["hesaplar"][ad]
    panel_h = yayinda._hesap(SimpleNamespace(kok=tmp_path), ad)
    assert panel_h.get("hesap_kimligi") == (uid if senaryo == "tam" else None)
    if senaryo == "tam":
        assert {o["kimlik"] for o in panel_h["ogeler"]} == {"12345", "12346"}
        assert h.pop("hesap_kimligi") == uid
        assert h["durum"] == "tamam" and h["guncelleme"] == kl["guncelleme"] and h["toplam"] == 2
    else:
        assert "hesap_kimligi" not in h
    if senaryo in ("kismi", "hata", "bos_yanit", "anahtarsiz"):
        assert any(o["kimlik"] == "eski" for o in h["ogeler"])
    metin = json.dumps([kl, olcum]) + ozet + capsys.readouterr().out
    assert token not in metin and uid not in metin


class AlbumAg(so.SahteAg):
    def __init__(self, sayfalar, *, sahip="17840000000000123", album="730", kismi=False):
        super().__init__()
        self.sayfalar, self.sahip, self.album, self.kismi = sayfalar, sahip, album, kismi
        self.istekler = []

    def istek(self, method, url, **kwargs):
        from urllib.parse import parse_qs, urlsplit

        u = urlsplit(url)
        q = parse_qs(u.query)
        self.istekler.append((method, u, q))
        if u.path.endswith("/media"):
            d = {"data": [{"id": self.album, "media_type": "CAROUSEL_ALBUM", "media_product_type": "FEED"},
                          {"id": "731", "media_type": "IMAGE"},
                          {"id": "732", "media_type": "VIDEO", "media_product_type": "REELS"}]}
            if self.kismi:
                d["paging"] = {"next": "https://invalid.example/no-cursor"}
            return 200, d
        if u.path.endswith("/children"):
            sayfa = self.sayfalar[q.get("after", [None])[0]]
            if isinstance(sayfa, Exception):
                raise sayfa
            return 200, sayfa
        kod, d = super().istek(method, url, **kwargs)
        if "username" in d:
            d["id"] = self.sahip
        return kod, d


def album_olc(tmp_path, ag, *, anahtar=True):
    yollar = {k: tmp_path / (k + ".json") for k in (
        "kayit_yolu", "manifest_yolu", "ayar_yolu", "olcum_yolu", "ozet_yolu", "kanal_liste_yolu")}
    tum = {"IG_TR_USER_ID": "17840000000000123", "IG_TR_TOKEN": "EAA-sentetik-12345"} if anahtar else {}
    so.calistir(**yollar, tum=tum, ag=ag, simdi=datetime.now(timezone.utc))
    return json.loads(yollar["kanal_liste_yolu"].read_text("utf-8"))


def test_album_cocuklari_sirali_ve_yalniz_kimlik_tur(tmp_path):
    from panel import data_loader

    ag = AlbumAg({
        None: {"data": [{"id": "903", "media_type": "IMAGE", "media_url": "https://bad.invalid/signed"}],
               "paging": {"next": "https://bad.invalid/?access_token=private", "cursors": {"after": "ab+&?"}}},
        "ab+&?": {"data": [{"id": "101", "media_type": "IMAGE", "access_token": "private"},
                           {"id": "504", "media_type": "IMAGE"}]},
    })
    belge = album_olc(tmp_path, ag)
    h = belge["hesaplar"]["ctrl_agame_instagram"]
    assert h["durum"] == "tamam" and h["hesap_kimligi"] == "17840000000000123"
    assert [o["tur"] for o in h["ogeler"]] == ["CAROUSEL_ALBUM", "IMAGE", "REELS"]
    album, gorsel, reel = h["ogeler"]
    assert album["album_durumu"] == "tamam"
    assert album["cocuklar"] == [{"id": "903", "tur": "IMAGE"}, {"id": "101", "tur": "IMAGE"},
                                 {"id": "504", "tur": "IMAGE"}]
    assert not any("cocuklar" in o or "album_durumu" in o for o in [gorsel, reel])
    assert data_loader.kanal_hesaplari(belge)["ctrl_agame_instagram"]["ogeler"] == h["ogeler"]
    assert all(x not in json.dumps(belge) for x in ("bad.invalid", "private", "EAA-sentetik"))
    assert all(m == "GET" and u.scheme == "https" and u.netloc == "graph.facebook.com" for m, u, _ in ag.istekler)
    assert [(u.path, q["fields"], q.get("after")) for _, u, q in ag.istekler if u.path.endswith("/children")] == [
        ("/v27.0/730/children", ["id,media_type"], None), ("/v27.0/730/children", ["id,media_type"], ["ab+&?"])]


@pytest.mark.parametrize("tur", ["VIDEO", "REELS", "CAROUSEL_ALBUM"])
def test_album_karma_tur_desteklenmiyor(tmp_path, tur):
    ag = AlbumAg({None: {"data": [{"id": "903", "media_type": "IMAGE"}, {"id": "101", "media_type": tur}]}})
    h = album_olc(tmp_path, ag)["hesaplar"]["ctrl_agame_instagram"]
    album, gorsel, reel = h["ogeler"]
    assert album["album_durumu"] == "desteklenmiyor" and "cocuklar" not in album
    assert h["durum"] == "tamam" and h["hesap_kimligi"] and (gorsel["tur"], reel["tur"]) == ("IMAGE", "REELS")


@pytest.mark.parametrize("olay", [
    "tek", "bos", "ayni", "ebeveyn", "adres", "tur_yok", "bozuk", "hata", "izin", "imlecsiz",
    "dongu", "sinir", "bos_son", "bozuk_next", "hesap", "sayfa_tekrar", "bozuk_paging", "bozuk_imlec",
])
def test_album_eksik_gecersiz_veya_kismi_cocuklari_yaymaz(tmp_path, monkeypatch, capsys, olay):
    monkeypatch.setattr(so, "MAX_SAYFA_IG", 3)
    ilk, son = {"id": "903", "media_type": "IMAGE"}, {"id": "101", "media_type": "IMAGE"}
    sayfalar = {None: {"data": [ilk, son]}}
    if olay == "tek":
        sayfalar[None]["data"] = [ilk]
    elif olay == "bos":
        sayfalar[None]["data"] = []
    elif olay in ("ayni", "ebeveyn", "adres", "hesap"):
        son["id"] = {"ayni": "903", "ebeveyn": "730", "adres": "https://bad.invalid/",
                     "hesap": "17840000000000123"}[olay]
    elif olay == "tur_yok":
        son.pop("media_type")
    elif olay == "bozuk":
        sayfalar[None]["data"].append(None)
    else:
        def devam(imlec):
            return {"next": "https://bad.invalid/signed", "cursors": {"after": imlec}}

        sayfalar[None]["paging"] = devam("A")
        sayfalar["A"] = {"data": [{"id": "404", "media_type": "IMAGE"}]}
        if olay == "hata":
            sayfalar["A"]["error"] = {"message": "bad.invalid"}
        elif olay == "izin":
            sayfalar["A"] = so.sy.PaylasimHatasi("https://bad.invalid/signed")
        elif olay == "imlecsiz":
            del sayfalar[None]["paging"]["cursors"]
        elif olay in ("dongu", "sinir"):
            sayfalar["A"]["paging"] = devam("B")
            sayfalar["B"] = {"data": [{"id": "405", "media_type": "IMAGE"}],
                             "paging": devam("A" if olay == "dongu" else "C")}
        elif olay == "bos_son":
            sayfalar["A"]["data"] = []
        elif olay == "bozuk_next":
            sayfalar[None]["paging"]["next"] = False
        elif olay == "sayfa_tekrar":
            sayfalar["A"]["data"] = [ilk]
        elif olay == "bozuk_paging":
            sayfalar[None]["paging"] = []
        elif olay == "bozuk_imlec":
            sayfalar[None]["paging"] = devam(["X"])
    ag = AlbumAg(sayfalar)
    belge = album_olc(tmp_path, ag)
    h = belge["hesaplar"]["ctrl_agame_instagram"]
    album = h["ogeler"][0]
    assert album["album_durumu"] == "eksik" and "cocuklar" not in album
    assert h["durum"] == "tamam" and h["toplam"] == 3
    assert "bad.invalid" not in json.dumps(belge) + capsys.readouterr().out
    assert len([1 for _, u, _ in ag.istekler if u.path.endswith("/children")]) <= 3


@pytest.mark.parametrize("olay", ["sahip", "kismi", "anahtarsiz", "eski", "gecersiz_id", "bozuk_sayfa"])
def test_album_yalniz_tam_ve_dogrulanmis_hesaptan(tmp_path, olay):
    sayfalar = {None: {"data": [{"id": "903", "media_type": "IMAGE"}, {"id": "101", "media_type": "IMAGE"}]}}
    once = album_olc(tmp_path, AlbumAg(sayfalar))
    assert once["hesaplar"]["ctrl_agame_instagram"]["ogeler"][0]["album_durumu"] == "tamam"

    class Yenile(AlbumAg):
        def istek(self, method, url, **kwargs):
            kod, d = super().istek(method, url, **kwargs)
            if "/media?" in url and olay == "bozuk_sayfa":
                d["paging"] = {"next": False}
            return kod, d

    ag = Yenile(sayfalar, kismi=olay in ("kismi", "eski"))
    if olay == "sahip":
        ag.sahip = "123"
    elif olay == "eski":
        ag.album = "750"
    elif olay == "gecersiz_id":
        ag.album = "../bad?token"
    h = album_olc(tmp_path, ag, anahtar=olay != "anahtarsiz")["hesaplar"]["ctrl_agame_instagram"]
    assert all(not u.path.endswith("/children") for _, u, _ in ag.istekler)
    assert "cocuklar" not in json.dumps(h)
    assert any(o["tur"] == "CAROUSEL_ALBUM" for o in h["ogeler"])
    assert all(o["album_durumu"] == "eksik" for o in h["ogeler"] if o["tur"] == "CAROUSEL_ALBUM")
    if olay != "gecersiz_id":
        assert "hesap_kimligi" not in h


@pytest.mark.parametrize("olay", [
    "bayat", "zaman", "hesap", "dil", "sahip", "kismi", "gizli", "tekrar", "karma", "ek_alan", "eksik", "baska_tur",
])
def test_album_panel_okumada_gecersiz_kaniti_kaldirir(tmp_path, olay):
    from panel import data_loader

    belge = album_olc(tmp_path, AlbumAg({None: {"data": [
        {"id": "903", "media_type": "IMAGE"}, {"id": "101", "media_type": "IMAGE"}]}}))
    ad = "ctrl_agame_instagram"
    h = belge["hesaplar"][ad]
    o = h["ogeler"][0]
    if olay == "bayat":
        belge["guncelleme"] = h["guncelleme"] = "2020-01-01T00:00:00+00:00"
    elif olay == "zaman":
        h["guncelleme"] = "2020-01-01T00:00:00+00:00"
    elif olay == "hesap":
        h["hesap"] = "komixi"
    elif olay == "dil":
        h["dil"] = "klip"
    elif olay == "sahip":
        h.pop("hesap_kimligi")
    elif olay == "kismi":
        h["durum"] = "kismi"
    elif olay == "gizli":
        o["gorunurluk"] = "private"
    elif olay == "tekrar":
        o["cocuklar"][1]["id"] = "903"
    elif olay == "karma":
        o["cocuklar"][1]["tur"] = "VIDEO"
    elif olay == "ek_alan":
        o["cocuklar"][0]["media_url"] = "https://bad.invalid/signed"
    elif olay == "eksik":
        o["album_durumu"] = "eksik"
    elif olay == "baska_tur":
        o["tur"] = "IMAGE"
    okunan = data_loader.kanal_hesaplari(belge)[ad]["ogeler"]
    assert len(okunan) == 3 and "cocuklar" not in okunan[0] and okunan[0].get("album_durumu") != "tamam"
    assert [g["tur"] for g in okunan[1:]] == ["IMAGE", "REELS"]
    assert "cocuklar" in o


@pytest.mark.parametrize("olay", ["json", "kismi_http", "hesap_http", "liste_http", "tekrar", "sahip_id"])
def test_album_bozuk_yanit_saglam_gonderileri_etkilemez(tmp_path, olay):
    class Bozuk(AlbumAg):
        def istek(self, method, url, **kwargs):
            code, d = super().istek(method, url, **kwargs)
            if "/children?" in url:
                if olay == "json":
                    raise json.JSONDecodeError("invalid", "", 0)
                if olay == "kismi_http":
                    return 206, d
            if olay == "hesap_http" and "username" in d or olay == "liste_http" and "/media?" in url:
                return 206, d
            if olay == "tekrar" and "/media?" in url:
                d["data"].append({"id": "730", "media_type": "IMAGE"})
            return code, d

    ag = Bozuk({None: {"data": [{"id": "903", "media_type": "IMAGE"}, {"id": "101", "media_type": "IMAGE"}]}})
    if olay == "sahip_id":
        ag.album = ag.sahip
    h = album_olc(tmp_path, ag)["hesaplar"]["ctrl_agame_instagram"]
    assert "cocuklar" not in json.dumps(h)
    if olay in ("hesap_http", "liste_http", "tekrar", "sahip_id"):
        assert not any(u.path.endswith("/children") for _, u, _ in ag.istekler)
    if olay != "liste_http":
        assert [o["tur"] for o in h["ogeler"]] == ["CAROUSEL_ALBUM", "IMAGE", "REELS"]
        assert h["ogeler"][0]["album_durumu"] == "eksik"


@pytest.mark.parametrize("medya,urun", [(None, "FEED"), ("https://bad.invalid/signed", "FEED"),
                                        ("CAROUSEL_ALBUM", "REELS"), ("IMAGE", "REELS")])
def test_album_tur_celiskisi_gorsel_veya_reel_sayilmaz(tmp_path, medya, urun):
    class Celiski(AlbumAg):
        def istek(self, method, url, **kwargs):
            code, d = super().istek(method, url, **kwargs)
            if "/media?" in url:
                d["data"][0].update(media_type=medya, media_product_type=urun)
            return code, d

    ag = Celiski({})
    h = album_olc(tmp_path, ag)["hesaplar"]["ctrl_agame_instagram"]
    assert [o["tur"] for o in h["ogeler"]] == ["UNKNOWN", "IMAGE", "REELS"]
    assert "bad.invalid" not in json.dumps(h) and "cocuklar" not in json.dumps(h)
    assert all(not u.path.endswith("/children") for _, u, _ in ag.istekler)
