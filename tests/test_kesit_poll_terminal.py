"""Offline browser regression for shared Komixi polling DOM contracts."""
from pathlib import Path

import pytest


@pytest.mark.parametrize("dirty", [False, True])
def test_komixi_terminal_banner_row_and_preview_have_distinct_identity(dirty):
    pw = pytest.importorskip("playwright.sync_api")
    script = (Path(__file__).parents[1] / "panel/static/app.js").read_text(encoding="utf-8")
    completed = [False]
    navigations, errors = [], []

    def respond(route):
        assert route.request.url == "https://testserver/komixi/klip/test"
        if route.request.is_navigation_request():
            navigations.append(route.request.url)
        banner = '' if completed[0] else '<div data-is="job" data-is-bildirim="job" data-is-durum="calisiyor">Waiting banner</div>'
        row = '<li data-is-satir="job">Completed row</li>' if completed[0] else '<li data-is-satir="job" data-is="job" data-is-durum="calisiyor">Working row</li>'
        preview = 'Finished preview' if completed[0] else 'Pending preview'
        html = f'''<!doctype html><main id="icerik">{banner}
        <div data-is-onizleme>{preview}</div>
        <form method="post"><label>Title<input name="baslik" value="Saved title"></label></form>
        <ul>{row}</ul><div data-pc-durum>Computer status</div></main><script>{script}</script>'''
        route.fulfill(status=200, content_type="text/html", body=html)

    with pw.sync_playwright() as p:
        browser = p.chromium.launch(args=["--disable-gpu"])
        page = browser.new_page(service_workers="block")
        page.route("**/*", respond)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.clock.install()
        page.goto("https://testserver/komixi/klip/test")
        page.clock.fast_forward(4000)
        pw.expect(page.locator("[data-is-bildirim]")).to_have_text("Waiting banner")
        assert page.locator("li").count() == 1
        if dirty:
            page.get_by_label("Title").fill("Unsaved title")
        completed[0] = True
        page.clock.fast_forward(9000)
        pw.expect(page.locator("[data-is-onizleme]")).to_have_text("Finished preview")
        pw.expect(page.locator("[data-is-satir]")).to_have_text("Completed row")
        assert page.locator("[data-is-bildirim]").count() == 0
        assert page.locator("li").count() == 1
        if dirty:
            pw.expect(page.get_by_label("Title")).to_have_value("Unsaved title")
            pw.expect(page.locator("[data-kirli-uyari]")).to_be_visible()
            assert len(navigations) == 1
        else:
            assert len(navigations) == 2
        assert not errors
        browser.close()
