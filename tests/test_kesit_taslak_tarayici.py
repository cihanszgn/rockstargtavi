"""Kesit taslak sayfası gerçek tarayıcıda (Playwright'ın kendi Chromium'u, geçici profil, ağsız).
Sayfa ve dosyalar test istemcisinden (TestClient) gelir: konsol hatası, okunurluk uyarısı, satır düzeni ve
önizlemenin görünür kalması burada ölçülür."""
import pathlib
import sys

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
pytest.importorskip("starlette")
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_kesit_panel import kc  # noqa: E402,F401
from test_kesit_yazi_panel import hazir  # noqa: E402
from test_panel_yazma import ortam  # noqa: E402,F401


@pytest.fixture(scope="module")
def tarayici():
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch()
        except Exception as e:   # tarayıcı kurulu değilse atla
            pytest.skip(f"Playwright Chromium yok: {e}")
        yield b
        b.close()


def ac(tarayici, c, yol, genislik=390, yukseklik=844):
    """Sayfayı test istemcisi üzerinden açar; konsol hatalarını ve sayfa hatalarını toplar."""
    s = tarayici.new_page(viewport={"width": genislik, "height": yukseklik})
    s.hatalar = []
    s.on("pageerror", lambda e: s.hatalar.append(f"pageerror: {e}"))
    s.on("console", lambda m: m.type == "error" and s.hatalar.append(f"console: {m.text}"))

    def karsila(route):
        u = route.request.url.split("panel.test", 1)[1]
        r = c.get(u)
        tur = r.headers.get("content-type", "text/html")
        return route.fulfill(status=r.status_code, body=r.content, content_type=tur)
    s.route("http://panel.test/**", karsila)
    s.goto("http://panel.test" + yol)
    s.wait_for_load_state("load")
    return s


def test_taslak_sayfasinda_konsol_temiz(tarayici, kc):
    t = hazir(kc)
    s = ac(tarayici, kc, f"/kesit/{t}")
    s.wait_for_timeout(200)
    assert s.hatalar == []
    s.close()


SATIR_OLC = """sec => [...document.querySelectorAll(sec)].map(i => {
  const l = i.closest('label'), a = i.getBoundingClientRect(), b = l.getBoundingClientRect();
  return {ad: i.name, gen: a.width, yuk: b.height, sol: a.left - b.left, orta: Math.abs((a.top + a.height / 2) - (b.top + b.height / 2)),
          metin_sag: (() => { const r = document.createRange(); r.selectNodeContents(l); const k = [...r.getClientRects()].pop(); return k ? k.left >= a.right : false })()};
})"""


def _satirlar_duzgun(olcum):
    assert olcum, "ölçülecek seçenek yok"
    for o in olcum:
        assert o["gen"] <= 24, o            # kutucuk normal boyda
        assert o["yuk"] >= 44, o            # bütün satır dokunulabilir
        assert o["orta"] <= 3, o            # kutucuk yazıyla aynı satırda, üstünde değil
        assert o["sol"] <= 16 and o["metin_sag"], o   # kutucuk solda, yazı sağında


@pytest.mark.parametrize("genislik", [390, 1280])
def test_taslakta_secenek_kutulari_satir_duzeninde(tarayici, kc, genislik):
    t = hazir(kc)
    s = ac(tarayici, kc, f"/kesit/{t}", genislik)
    _satirlar_duzgun(s.evaluate(SATIR_OLC, "input[name=yerlesim], input[type=checkbox][name^=platform_]"))
    s.close()


def test_yukleme_sayfasinda_secenek_kutulari_satir_duzeninde(tarayici, kc):
    s = ac(tarayici, kc, "/kesit")
    _satirlar_duzgun(s.evaluate(SATIR_OLC, "#kesit-yukle input[type=radio], #kesit-yukle input[type=checkbox]"))
    assert s.hatalar == []
    s.close()


def _uyarilar(s):
    return s.evaluate("""() => [...document.querySelectorAll('[data-okunurluk] .okunurluk-satir')].map(p =>
        [p.dataset.alan, p.querySelector('button').dataset.oneriDeger])""")


def test_okunmayan_renk_canli_uyarir_ve_tek_dokunusla_duzelir(tarayici, kc):
    t = hazir(kc)
    s = ac(tarayici, kc, f"/kesit/{t}")
    s.evaluate("document.querySelector('details.yazi-gorunum').open = true")
    assert _uyarilar(s) == []
    s.select_option("select[name=stil]", "A")
    s.select_option("select[name=yazi_kanca_renk]", "#FFD400")
    assert _uyarilar(s) == [["kanca", "#000000"]]
    d = s.locator("[data-oneri-ad=yazi_kanca_renk]")
    assert d.inner_text() == "Yazıyı siyah yap" and d.bounding_box()["height"] >= 44
    d.click()
    assert s.input_value("select[name=yazi_kanca_renk]") == "#000000"
    assert _uyarilar(s) == []
    s.select_option("select[name=yazi_altyazi_vurgu_renk]", "#FFFFFF")       # yazı da beyaz
    assert _uyarilar(s) == [["vurgu", "#FFD400"]]
    assert s.hatalar == []
    s.close()


def test_canli_uyari_sunucu_kuraliyla_ayni(tarayici, kc):
    """kesit.js'deki hesap stil_kurallari.okunurluk ile aynı sonucu verir (aynı kural, iki yer)."""
    import itertools
    import json
    from panel import stil_kurallari as sk
    stiller = {x["kimlik"]: x for x in json.loads((ROOT / "otomasyon" / "stiller.json").read_text(encoding="utf-8"))["stiller"]}
    t = hazir(kc)
    s = ac(tarayici, kc, f"/kesit/{t}")
    renkler = ["#FFFFFF", "#FFD400", "#FFD54A", "#00E5FF", "#FF3B30", "#0B0D17", "#000000"]
    durum = 0
    for kim, (kr, zr, ar, vr) in itertools.product("ABC", itertools.islice(itertools.product(renkler, repeat=4), 0, None, 97)):
        s.evaluate("""([kim, kr, zr, ar, vr]) => {
          const f = document.querySelector('details.yazi-gorunum').closest('form');
          f.stil.value = kim; f.yazi_kanca_renk.value = kr; f.yazi_kanca_zemin_renk.value = zr;
          f.yazi_altyazi_renk.value = ar; f.yazi_altyazi_vurgu_renk.value = vr;
          f.stil.dispatchEvent(new Event('change', {bubbles: true}));
        }""", [kim, kr, zr, ar, vr])
        py = [[u["alan"], u["oneri"]["deger"]] for u in sk.okunurluk(
            stiller[kim], {"kanca": {"renk": kr, "zemin_renk": zr}, "altyazi": {"renk": ar, "vurgu_renk": vr}})]
        assert _uyarilar(s) == py, (kim, kr, zr, ar, vr)
        durum += 1
    assert durum >= 60
    s.close()


IZLE_OLC = """sec => {
  document.querySelector('details.yazi-gorunum').open = true;
  const el = document.querySelector(sec); el.scrollIntoView({block: 'center'});
  const r = x => { const b = x.getBoundingClientRect(); return {ust: b.top, alt: b.bottom, sol: b.left, sag: b.right}; };
  return {ekran: r(document.querySelector('[data-yazi-izle]')), kutu: r(document.querySelector('[data-yazi-izle-kutu]')),
          hedef: r(el), ayar: r(document.querySelector('.yazi-ayar')), basl: r(document.querySelector('.ust')),
          yuk: innerHeight, gen: innerWidth};
}"""
ALTYAZI_DENETIMLERI = ["select[name=yazi_altyazi_konum]", "select[name=yazi_altyazi_vurgu_renk]",
                       "select[name=yazi_altyazi_boyut]", "select[name=yazi_kanca_renk]"]


@pytest.mark.parametrize("yukseklik", [844, 667])
def test_telefonda_onizleme_altyazi_ayarlarinda_gorunur_ve_denetimi_ortmez(tarayici, kc, yukseklik):
    t = hazir(kc)
    s = ac(tarayici, kc, f"/kesit/{t}", 390, yukseklik)
    for sec in ALTYAZI_DENETIMLERI:
        o = s.evaluate(IZLE_OLC, sec)
        assert o["ekran"]["ust"] >= o["basl"]["alt"] - 1, (sec, o)       # başlık şeridinin altında
        assert o["ekran"]["alt"] <= o["yuk"], (sec, o)                    # ekranda görünüyor
        assert o["kutu"]["alt"] <= o["hedef"]["ust"], (sec, o)            # kaydırılan denetimi örtmüyor
        assert o["kutu"]["alt"] - o["basl"]["alt"] <= 0.45 * o["yuk"], (sec, o)   # ekranın yarısını kaplamıyor
    s.close()


def test_genis_ekranda_onizleme_ayarlarin_yaninda(tarayici, kc):
    t = hazir(kc)
    s = ac(tarayici, kc, f"/kesit/{t}", 1280, 900)
    for sec in ALTYAZI_DENETIMLERI:
        o = s.evaluate(IZLE_OLC, sec)
        assert o["ekran"]["sol"] >= o["ayar"]["sag"], (sec, o)           # ayarların sağında
        assert o["ekran"]["ust"] >= o["basl"]["alt"] - 1 and o["ekran"]["alt"] <= o["yuk"], (sec, o)
    s.close()


def test_satir_kurali_anahtar_ve_kutu_denetimlerini_bozmaz(tarayici, kc):
    """Genel seçenek satırı kuralı Komixi'nin açma-kapama anahtarlarına ve ayar tablosundaki kutulara dokunmaz."""
    s = ac(tarayici, kc, "/kesit")
    o = s.evaluate("""() => {
      const f = document.createElement('form'); f.className = 'form';
      f.innerHTML = '<label class="anahtar"><input type="checkbox" name="x"><span class="anahtar-iz"></span>Gizle</label>'
                  + '<label class="kutu"><input type="checkbox" name="y"></label>';
      document.querySelector('main').append(f);
      const a = f.querySelector('.anahtar'), ai = a.querySelector('input'), k = f.querySelector('.kutu input');
      const st = getComputedStyle(a);
      return {anahtar_gen: ai.getBoundingClientRect().width, anahtar_cerceve: st.borderTopWidth, anahtar_dolgu: st.paddingLeft,
              kutu_gen: k.getBoundingClientRect().width};
    }""")
    assert o == {"anahtar_gen": 44, "anahtar_cerceve": "0px", "anahtar_dolgu": "0px", "kutu_gen": 22}, o
    s.close()


@pytest.mark.parametrize("yol", ["/kesit", "/", "/ayarlar"])
def test_diger_sayfalarda_konsol_temiz(tarayici, kc, yol):
    s = ac(tarayici, kc, yol)
    s.wait_for_timeout(200)
    assert s.evaluate("document.querySelector('main') !== null")
    assert s.hatalar == []
    s.close()
