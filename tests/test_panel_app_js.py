"""panel/static/app.js tarayıcıda (Playwright'ın kendi Chromium'u, ağsız: istekler page.route ile karşılanır).

DA #9: bilgisayardaki iş bitince sayfa kendiliğinden yenileniyordu; yalnız stil formundaki değişiklik korunuyordu.
Artık her düzenlenebilir POST formunda kaydedilmemiş yazı yenilemeyi durdurur ve kullanıcıya söylenir."""
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

KOK = Path(__file__).resolve().parents[1]
APP_JS = (KOK / "panel" / "static" / "app.js").read_text(encoding="utf-8")
SAYFA = """<!doctype html><html><body><main id="icerik">
<ul><li data-is="aaaa" data-is-satir="aaaa" data-is-durum="calisiyor">Çalışıyor</li></ul>
<div data-pc-durum>Bilgisayar durumu</div>
<form method="post" action="/kaydet" id="f"><input type="hidden" name="csrf" value="x">
<textarea name="metin">eski</textarea><select name="stil"><option>A</option><option>B</option></select>
<button type="submit">Kaydet</button></form>
<form method="get" action="/ara" data-otomatik-gonder><select name="s"><option>1</option><option>2</option></select></form>
</main><script src="/static/app.js"></script></body></html>"""


@pytest.fixture(scope="module")
def tarayici():
    with sync_api.sync_playwright() as pw:
        try:
            b = pw.chromium.launch()
        except Exception as e:   # tarayıcı kurulu değilse (CI) atla
            pytest.skip(f"Playwright Chromium yok: {e}")
        yield b
        b.close()


def _ac(tarayici, durum="tamam"):
    s = tarayici.new_page()
    s.yukleme = 0

    def karsila(route):
        u = route.request.url
        if u.endswith("/static/app.js"):
            return route.fulfill(body=APP_JS, content_type="application/javascript")
        if route.request.is_navigation_request():
            s.yukleme += 1
        html = SAYFA
        if s.is_durum == "tamam":
            html = html.replace('data-is="aaaa" ', '').replace('data-is-durum="calisiyor"', '').replace('Çalışıyor', 'Tamamlandı')
        return route.fulfill(body=html, content_type="text/html")
    s.is_durum = "calisiyor"
    s.route("http://panel.test/**", karsila)
    s.clock.install()
    s.goto("http://panel.test/komixi/klip/kl1")
    return s


def test_is_bitince_temiz_sayfa_yenilenir(tarayici):
    s = _ac(tarayici)
    s.is_durum = "tamam"
    s.clock.run_for(3500)
    s.wait_for_timeout(300)
    assert s.yukleme == 2
    s.close()


def test_kaydedilmemis_yazi_varken_yenilenmez_ve_soylenir(tarayici):
    s = _ac(tarayici)
    s.fill("textarea[name=metin]", "yeni yazı")
    s.is_durum = "tamam"
    s.clock.run_for(3500)
    s.wait_for_timeout(300)
    assert s.yukleme == 1, "kaydedilmemiş yazı yenilemeyle silinmemeli"
    assert s.input_value("textarea[name=metin]") == "yeni yazı"
    uyari = s.locator("[data-kirli-uyari]")
    assert uyari.is_visible() and "kaydet" in uyari.inner_text().lower()
    # 'Sayfayı yenile' düğmesi kullanıcının isteğiyle yeniler (kaydedilmemiş yazı için onay sorar)
    s.on("dialog", lambda d: d.accept())
    with s.expect_navigation():
        uyari.locator("button").click()
    assert s.yukleme == 2
    s.close()


def test_select_degisikligi_de_kirli_sayilir_suzgec_formu_sayilmaz(tarayici):
    s = _ac(tarayici)
    # Yerinde kontrol et: GET gezinmesi yanlışlıkla konan kirli işaretini gizlemesin.
    s.eval_on_selector("form[method=get]", "form => form.addEventListener('submit', e => e.preventDefault())")
    s.select_option("form[method=get] select", "2")
    assert s.input_value("form[method=get] select") == "2"
    assert s.locator("form[data-kirli], [data-kirli-uyari]").count() == 0
    assert not s.evaluate("() => { const e = new Event('beforeunload', {cancelable: true}); window.dispatchEvent(e); return e.defaultPrevented; }")
    s.close()
    s = _ac(tarayici)
    s.select_option("#f select[name=stil]", "B")
    s.is_durum = "tamam"
    s.clock.run_for(3500)
    s.wait_for_timeout(300)
    assert s.yukleme == 1 and s.locator("[data-kirli-uyari]").is_visible()
    s.close()


def test_degisiklik_geri_alininca_temiz_sayilir(tarayici):
    s = _ac(tarayici)
    s.fill("textarea[name=metin]", "yeni")
    s.fill("textarea[name=metin]", "eski")
    s.is_durum = "tamam"
    s.clock.run_for(3500)
    s.wait_for_timeout(300)
    assert s.yukleme == 2
    s.close()


def test_sayfadan_ayrilirken_kaydedilmemis_yazi_sorulur_gonderirken_sorulmaz(tarayici):
    s = _ac(tarayici)
    s.fill("textarea[name=metin]", "yeni")
    assert s.evaluate("() => { const e = new Event('beforeunload', {cancelable: true}); window.dispatchEvent(e); return e.defaultPrevented; }")
    s.evaluate("() => document.getElementById('f').dispatchEvent(new Event('submit', {cancelable: true, bubbles: true}))")
    assert not s.evaluate("() => { const e = new Event('beforeunload', {cancelable: true}); window.dispatchEvent(e); return e.defaultPrevented; }")
    s.close()
