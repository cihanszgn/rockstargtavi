"""Faz D taslak sayfası: taslağa özel yazı görünümü (yazı tipi, boyut, renk, vurgu/zemin rengi, altyazı konumu).
Seçim yoksa her şey eskisi gibi ("Stilin ayarı"). Seçim sunucuda ortak kuralla (stil_kurallari.yazi_coz) doğrulanır,
işle bilgisayara gider, sürüme yazılır; eski bilgisayar programı seçimi bildirmezse panel uygulandı demez ve paylaşımı
durdurur. Gerçek hesap, ağ ve gerçek bilgisayar yok."""
import pathlib
import sys
from urllib.parse import unquote

import pytest

pytest.importorskip("starlette")
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from panel import kesit, komixi_c, repo  # noqa: E402
from test_kesit_panel import _form, _paket, ajan_bitir, kc, sha, yeni_taslak  # noqa: E402,F401
from test_kesit_panel_paylas import hazirlik_isleri, kuyruk, onayla, paylas  # noqa: E402
from test_panel_yazma import ortam  # noqa: E402,F401

SECIM = {"kanca": {"yazi_tipi": "archivo-genis", "boyut": 64, "renk": "#FFD400"},
         "altyazi": {"yazi_tipi": "anton", "boyut": 72, "renk": "#FFFFFF", "vurgu_renk": "#00E5FF",
                     "konum": "en-asagi"}}
FORM = {"yazi_kanca_yazi_tipi": "archivo-genis", "yazi_kanca_boyut": "64", "yazi_kanca_renk": "#ffd400",
        "yazi_kanca_zemin_renk": "", "yazi_altyazi_yazi_tipi": "anton", "yazi_altyazi_boyut": "72",
        "yazi_altyazi_renk": "ozel", "yazi_altyazi_renk_ozel": "#ffffff", "yazi_altyazi_vurgu_renk": "#00e5ff",
        "yazi_altyazi_konum": "en-asagi"}
BOS = {k: "" for k in FORM if not k.endswith("_ozel")}


@pytest.fixture()
def ko(kc, request):
    _, origin, _ = request.getfixturevalue("ortam")
    kc.origin = origin
    return kc


def bitti(c, t, paket, mp4=b"video-1"):
    ajan_bitir(c, t, paket, mp4)
    assert c.get(f"/kesit/{t}").status_code == 200          # sonuç sayfa okunurken taslağa işlenir


def hazir(c, **ek):
    t = yeni_taslak(c, **ek)
    bitti(c, t, _paket(t))
    return t


def gonder(c, t, islem="kaydet", **alan):
    return c.post(f"/kesit/{t}/islem", data=dict(_form(c, t), islem=islem, **alan), follow_redirects=False)


def bekleyen_is(c):
    return [i for i in komixi_c.merkez(c.ic).isler(adet=50) if i["tur"] == "kesit_isle" and i["durum"] == "bekliyor"]


def tas(c, t):
    return kesit.depo(c.app).taslak(t)


# ---------------------------------------------------------------- sayfa
def test_sayfa_yalniz_turkce_cizen_yazi_tiplerini_ve_yaklasik_gorunumu_sunar(kc):
    t = hazir(kc)
    s = kc.get(f"/kesit/{t}").text
    assert "Stilin ayarı" in s and "yaklaşık görünüm" in s
    for k in ("anton", "archivo-genis", "archivo-yari"):
        assert f'name="yazi_kanca_yazi_tipi" value="{k}"' in s, k
        assert f"/kesit/yazi-tipi/{k}" in s, k
    assert 'value="arial-kalin"' not in s           # sistem yazı tipi: denetlenemez, sunulmaz
    assert 'name="yazi_altyazi_konum"' in s


def test_yazi_tipi_dosyasi_yalniz_sunulan_tipler_icin_ve_giris_ister(kc):
    r = kc.get("/kesit/yazi-tipi/anton")
    assert r.status_code == 200 and r.content == (ROOT / "otomasyon/fontlar/Anton-Regular.ttf").read_bytes()
    assert r.headers["content-type"].startswith("font/")
    for kotu in ("arial-kalin", "yok", "..%2Fpanel"):
        assert kc.get(f"/kesit/yazi-tipi/{kotu}").status_code == 404, kotu
    kc.post("/cikis", data={"csrf": _form(kc, hazir(kc))["csrf"]})
    assert kc.get("/kesit/yazi-tipi/anton", follow_redirects=False).status_code == 303


def test_sunucunun_seyrek_kopyasi_yazi_tipi_dosyalarini_icerir():
    assert "/otomasyon/fontlar/*.ttf" in repo.SEYREK and "/tools/yazi/Archivo-*.ttf" in repo.SEYREK


# ---------------------------------------------------------------- kayıt ve doğrulama
def test_varsayilan_seciminde_is_ayarinda_yazi_yok(kc):
    t = hazir(kc)
    assert gonder(kc, t, "isle", **BOS).status_code == 303
    (i,) = bekleyen_is(kc)
    assert "yazi" not in i["veri"]["ayar"]
    assert not tas(kc, t).get("yazi")


def test_secim_kaydedilir_ve_isle_bilgisayara_gider(kc):
    t = hazir(kc)
    assert gonder(kc, t, "isle", **FORM).status_code == 303
    assert tas(kc, t)["yazi"] == SECIM
    (i,) = bekleyen_is(kc)
    assert i["veri"]["ayar"]["yazi"] == SECIM


def test_yazi_alani_olmayan_form_secimi_silmez(kc):
    t = hazir(kc)
    gonder(kc, t, **FORM)
    assert gonder(kc, t, baslik="Başka").status_code == 303
    assert tas(kc, t)["yazi"] == SECIM


@pytest.mark.parametrize("alan,deger,parca", [
    ("yazi_kanca_yazi_tipi", "arial-kalin", "artık listede yok"),
    ("yazi_altyazi_boyut", "300", "32–96"),
    ("yazi_altyazi_renk_ozel", "kirmizi", "#RRGGBB"),
    ("yazi_altyazi_konum", "tepe", "Altyazı konumu geçersiz"),
])
def test_gecersiz_secim_turkce_400_ve_taslak_degismez(kc, alan, deger, parca):
    t = hazir(kc)
    r = gonder(kc, t, **dict(FORM, **{alan: deger}))
    assert r.status_code == 400 and parca in r.text
    assert not tas(kc, t).get("yazi")


def test_bayat_formda_409_ve_yazi_degismez(kc):
    t = hazir(kc)
    f = _form(kc, t)
    assert gonder(kc, t, **FORM).status_code == 303
    r = kc.post(f"/kesit/{t}/islem", data=dict(f, islem="kaydet", **BOS), follow_redirects=False)
    assert r.status_code == 409
    assert tas(kc, t)["yazi"] == SECIM


# ---------------------------------------------------------------- bilgisayar sonucu, sürüm, paylaşım
def test_yeni_bilgisayar_secimi_surume_yazar_ve_paylasim_acik(kc):
    t = hazir(kc)
    gonder(kc, t, "isle", **FORM)
    bitti(kc, t, dict(_paket(t, mp4=b"video-2"), yazi=SECIM), mp4=b"video-2")
    x = tas(kc, t)
    assert x["surumler"][-1]["ayar"]["yazi"] == SECIM and not x["hata"]
    assert kesit.paylasim_engeli(kc.ic.state.panel, x) is None


def test_eski_bilgisayar_secimi_bildirmezse_uyari_ve_paylasim_durur(kc):
    t = hazir(kc)
    gonder(kc, t, "isle", **FORM)
    bitti(kc, t, _paket(t, mp4=b"video-2"), mp4=b"video-2")            # pakette "yazi" yok: eski program
    x = tas(kc, t)
    assert x["surumler"][-1]["ayar"]["yazi"] == {}
    assert "eski" in x["hata"] and "uygulanmadı" in x["hata"]
    s = kc.get(f"/kesit/{t}").text
    assert "uygulanmadı" in s
    assert kesit.yazi_bayat(x)
    assert "Önizleme güncel değil" in (kesit.paylasim_engeli(kc.ic.state.panel, x) or "")
    assert "Önizleme güncel değil" in s and f'action="/kesit/{t}/paylas"' not in s


def test_isledikten_sonra_yazi_degisirse_paylasim_durur(kc):
    t = hazir(kc)
    assert kesit.paylasim_engeli(kc.ic.state.panel, tas(kc, t)) is None
    gonder(kc, t, **FORM)
    x = tas(kc, t)
    assert kesit.yazi_bayat(x)
    assert "Önizleme güncel değil" in (kesit.paylasim_engeli(kc.ic.state.panel, x) or "")
    sayfa = kc.get(f"/kesit/{t}").text
    assert "Önizleme güncel değil" in sayfa and f'action="/kesit/{t}/paylas"' not in sayfa


def test_surume_donus_yaziyi_da_geri_getirir(kc):
    t = hazir(kc)                                                       # 1. sürüm: stilin ayarı
    gonder(kc, t, "isle", **FORM)
    bitti(kc, t, dict(_paket(t, mp4=b"video-2"), yazi=SECIM), mp4=b"video-2")
    assert gonder(kc, t, "surum", surum="1").status_code == 303
    assert tas(kc, t)["yazi"] == {}
    assert kesit.paylasim_engeli(kc.ic.state.panel, tas(kc, t)) is None
    assert gonder(kc, t, "surum", surum="2").status_code == 303
    assert tas(kc, t)["yazi"] == SECIM


def test_onaydan_sonra_yazi_degisince_bekleyen_paylasim_iptal(ko):
    t = hazir(ko)
    onayla(ko, paylas(ko, t).text)
    hedef = kuyruk(ko)[0]["id"]
    r = gonder(ko, t, **FORM)
    assert r.status_code == 303 and unquote(r.headers["location"]).startswith(f"/kesit/{t}?")
    assert "iptal istendi" in unquote(r.headers["location"])
    ip = kuyruk(ko, "komixi_iptal")
    assert len(ip) == 1 and ip[0]["hedef"] == hedef
    assert [k["id"] for k in kuyruk(ko)] == [hedef]
    pay = kesit.paylasim_durumu(ko.ic.state.panel, t)
    assert pay and pay["iptal"]["id"] == ip[0]["id"] and not pay["bitti"]
    # Farklı ikinci kayıt aynı bekleyen yayın için ikinci iptal komutu açmamalı.
    ikinci = gonder(ko, t, **dict(FORM, yazi_kanca_boyut="66"))
    assert ikinci.status_code == 303
    assert tas(ko, t)["yazi"]["kanca"]["boyut"] == 66
    tekrar = kuyruk(ko, "komixi_iptal")
    assert len(tekrar) == 1 and tekrar[0]["id"] == ip[0]["id"] and tekrar[0]["hedef"] == hedef
    assert [k["id"] for k in kuyruk(ko)] == [hedef]
    pay = kesit.paylasim_durumu(ko.ic.state.panel, t)
    assert pay and pay["komut"]["id"] == hedef and pay["iptal"]["id"] == ip[0]["id"] and not pay["bitti"]
    assert [i["durum"] for i in hazirlik_isleri(ko)] == ["iptal"]


def test_yaklasik_gorunum_formdaki_stil_secimini_izleyebilir(kc):
    """Önizleme kayıtlı stile değil formdaki 'Yazı stili' seçimine göre çizer; her stilin ayarı sayfadadır."""
    import html
    import json
    import re
    t = hazir(kc)
    s = kc.get(f"/kesit/{t}").text
    v = json.loads(html.unescape(re.search(r"data-yazi-gorunum='([^']*)'", s).group(1)))
    assert set(v["stiller"]) == {"A", "B", "C"}
    assert v["stiller"]["A"]["kanca"]["zemin_renk"] == "#FFD54A" and v["stiller"]["C"]["kanca"]["kutu"] is False
    assert "data-zemin-yok" in s


def _stil_secenekleri(s):
    import re
    m = re.search(r'<select name="stil">(.*?)</select>', s, re.S)
    return re.findall(r'<option value="([^"]*)"([^>]*)>([^<]*)</option>', m.group(1))


def test_kayitli_stil_yoksa_sayfa_uretecinin_kullanacagi_stili_gosterir(kc):
    """Kayıtlı stil yoksa üretici varsayılanı (B) kullanır; sayfa A göstermesin, dokunmadan kayıt çıktıyı değiştirmesin."""
    t = hazir(kc)
    assert tas(kc, t)["stil"] == ""
    sec = _stil_secenekleri(kc.get(f"/kesit/{t}").text)
    secili = [(v, ad) for v, ek, ad in sec if "selected" in ek]
    assert secili == [("", "Varsayılan (Koyu etiket)")]
    assert gonder(kc, t, stil="", **BOS).status_code == 303        # dokunmadan kaydet
    assert tas(kc, t)["stil"] == ""
    assert gonder(kc, t, "isle", stil="", **BOS).status_code == 303
    assert bekleyen_is(kc)[-1]["veri"]["ayar"]["stil"] == ""


def test_kayitli_stil_secili_kalir(kc):
    t = hazir(kc)
    assert gonder(kc, t, stil="A", **BOS).status_code == 303
    sec = _stil_secenekleri(kc.get(f"/kesit/{t}").text)
    assert [v for v, ek, _ in sec if "selected" in ek] == ["A"]
    assert gonder(kc, t, stil="", **BOS).status_code == 303          # varsayılana dönülebilir
    assert tas(kc, t)["stil"] == ""


def test_okunmayan_renk_kaydedilir_ama_sayfa_uyarir_ve_oneri_verir(kc):
    t = hazir(kc)
    r = gonder(kc, t, stil="A", **dict(BOS, yazi_kanca_renk="#FFD400"))
    assert r.status_code == 303                                    # kayıt engellenmez
    s = kc.get(f"/kesit/{t}").text
    assert "Kanca yazısı kartın zemininde zor okunur." in s
    assert 'data-oneri-ad="yazi_kanca_renk" data-oneri-deger="#000000"' in s
    assert "Yazıyı siyah yap" in s


def test_okunur_renklerde_uyari_yok(kc):
    t = hazir(kc)
    s = kc.get(f"/kesit/{t}").text
    assert "okunurluk-satir" not in s and "data-oneri-ad=" not in s


def test_onizleme_arkasinda_son_surumden_kanca_sonrasi_kare(kc):
    t = hazir(kc)
    s = kc.get(f"/kesit/{t}").text
    assert f'src="/kesit/medya/{sha(b"video-1")}.mp4#t=4.0"' in s and "data-izle-kare" in s
    assert "yaklaşık görünüm" in s


def test_onizleme_karesi_altyazili_ana_denk_gelmez_ve_surum_yoksa_yok():
    t = {"etkin_surum": 1, "surumler": [{"no": 1, "mp4": "a.mp4", "sure": 20}],
         "altyazi": [{"bas": 3.0, "bit": 5.0, "metin": "x"}, {"bas": 5.0, "bit": 6.5, "metin": "y"}]}
    k = kesit._onizleme_karesi(t)
    assert k["mp4"] == "a.mp4" and k["an"] >= 3.5 and not any(a["bas"] <= k["an"] < a["bit"] for a in t["altyazi"])
    assert kesit._onizleme_karesi({"surumler": []}) is None
    assert kesit._onizleme_karesi({"etkin_surum": 1, "surumler": [{"no": 1, "mp4": "a.mp4", "sure": 3}]})["an"] == 1.5


def test_surum_yoksa_onizleme_gri_gecisle_kalir(kc):
    t = yeni_taslak(kc)
    s = kc.get(f"/kesit/{t}").text
    assert "data-izle-kare" not in s and "yaklaşık görünüm" in s


def test_altyazi_yeri_daha_yukari_secenegi_var_ve_kaydedilir(kc):
    t = hazir(kc)
    s = kc.get(f"/kesit/{t}").text
    assert '<option value="yukari">Daha yukarı</option>' in s
    assert gonder(kc, t, yazi_altyazi_konum="yukari").status_code == 303
    y = kesit.depo(kc.app).taslak(t)
    assert y["yazi"]["altyazi"]["konum"] == "yukari"
    assert '<option value="yukari" selected>Daha yukarı</option>' in kc.get(f"/kesit/{t}").text
