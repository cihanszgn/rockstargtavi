"""Gerçek panel şablonlarını geçici test deposu ile denetle."""
from html.parser import HTMLParser
import re
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_panel_veri import yaz
from test_panel_yazma import OGE, ayar, ayar_formu, giris, ortam  # noqa: E402,F401
from test_komixi_c import esitle, kortam, oge  # noqa: E402,F401
from test_panel_yayinda import V1, V3, yama  # noqa: E402,F401
from panel import app, duzenleyici, kesit  # noqa: E402
import test_kesit_panel as tk  # noqa: E402


class Yapi(HTMLParser):
    etiketler = {"nav", "main", "section", "form", "ul", "ol", "li", "dl", "dt", "dd", "a"}

    def __init__(self):
        super().__init__()
        self.acik = []
        self.kart = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.etiketler:
            if tag in {"form", "a", "main"}:
                assert tag not in self.acik, self.acik
            if tag == "ul" and "liste" in dict(attrs).get("class", "").split():
                assert "nav" not in self.acik, self.acik
                self.kart += 1
            self.acik.append(tag)

    def handle_endtag(self, tag):
        if tag in self.etiketler:
            assert self.acik and self.acik[-1] == tag, (self.acik, tag)
            self.acik.pop()


@pytest.fixture()
def sayfalar(kortam, monkeypatch):
    c, origin, depo = kortam
    import test_komixi_c
    monkeypatch.setattr(tk, "YETKI", {"Authorization": "Bearer " + test_komixi_c.ANAHTAR})
    monkeypatch.setattr(kesit, "ffprobe_oku", lambda yol: {"sure": 42.0, "genislik": 1920, "yukseklik": 1080,
                                                            "fps": 30.0, "ses": True, "bicim": "mp4"})
    c.ic = c.app
    while not hasattr(c.ic, "router"):
        c.ic = c.ic.app
    kesit.depo(c.app).disk_bos = lambda: 100 * 10 ** 9
    yaz(depo / "otomasyon/klip-yayincilar.json", {"yayincilar": [{"kanal": "ornek", "ad": "Örnek yayıncı"}]})
    yaz(depo / "video/senaryo/ornek.json", {"sahneler": [{"anlatim": "Yeni oyunları tanıyalım."}]})
    sonuc = {"giris": c.get("/giris").text}
    giris(c)
    esitle(c, oge("kl1", altyazi=[{"i": 0, "metin": "Uzun bir konuşma satırının tamamı telefonda da okunmalı.",
                                    "bas": 0.2, "bit": 1.4}]))
    kesit_t = tk.yeni_taslak(c, b"kesit-video" * 10)
    tk.ajan_bitir(c, kesit_t, tk._paket(kesit_t))
    for ad, yol in {
        "ctrl": "/ctrl-agame", "sira": "/ctrl-agame?bolum=sira", "genel": "/", "sifre": "/sifre",
        "komixi": "/komixi", "komixi_klip": "/komixi/klip/kl1", "komixi_stiller": "/komixi/stiller?duzenle=A",
        "komixi_kutuphane": "/komixi/kutuphane", "kaynaklar": "/kaynaklar", "kaynak_form": "/kaynaklar/duzenle",
        "ayarlar": "/ayarlar", "gecmis": "/gecmis", "saglik": "/saglik", "oge": "/ctrl-agame/oge?id=" + OGE,
        "duzenleyici": "/duzenleyiciler",
        **{ad: "/duzenleyiciler/" + ad for ad in duzenleyici.ADLAR},
        "hata": "/kaynaklar/duzenle?id=bilinmeyen",
        "kesit": "/kesit", "kesit_taslak": "/kesit/" + kesit_t,
    }.items():
        r = c.get(yol)
        assert r.status_code == (404 if ad == "hata" else 200), ad
        sonuc[ad] = r.text
    form = ayar_formu(sonuc["ayarlar"])
    form["en_eski_gun"] = "4" if ayar(origin, "en_eski_gun") != 4 else "6"
    r = c.post("/ayarlar/onizle", data=form)
    assert r.status_code == 200 and 'name="jeton"' in r.text
    sonuc["onizleme"] = r.text
    from test_tekrar_ui import taslak
    sonuc["tekrar_taslak"] = taslak()
    return sonuc


@pytest.fixture()
def yayinda_sayfalar(yama, ortam):  # noqa: F811
    """Paylaşılanı düzenleme sayfaları: düzenlenebilir video, geri alınabilir video, Instagram sekmesi, önizleme."""
    c, _, _ = ortam
    giris(c)
    sonuc = {}
    for ad, yol in {"yayinda": "/yayinda", "yayinda_ig": "/yayinda?hesap=ctrl_agame_instagram",
                    "yayinda_duzenle": "/yayinda/duzenle?kimlik=" + V1,
                    "yayinda_geri_al": "/yayinda/duzenle?kimlik=" + V3}.items():
        r = c.get(yol)
        assert r.status_code == 200, ad
        sonuc[ad] = r.text
    r = c.get("/yayinda/duzenle?kimlik=" + V1)
    jeton = re.search(r'name="csrf" value="([^"]+)"', r.text).group(1)
    r = c.post("/yayinda/onizle", data={"csrf": jeton, "kimlik": V1, "baslik": "Elden Ring disk sürümü " + "ş" * 60,
                                        "aciklama": "Uzun açıklama satırı telefonda kırılmalı. " * 20,
                                        "etiketler": "oyun, İnceleme"})
    assert r.status_code == 200 and 'name="jeton"' in r.text
    sonuc["onizleme_yayin"] = r.text
    return sonuc


YAYINDA_SABLONLARI = {"yayinda", "yayinda_duzenle"}   # ayrı depoda denetlenir: test_yayinda_sablon_yapisi


def yapi_denetle(sayfalar):
    for ad, html in sayfalar.items():
        denetim = Yapi()
        denetim.feed(html)
        denetim.close()
        assert not denetim.acik, (ad, denetim.acik)
        if ad == "ctrl":
            assert denetim.kart


def test_sablon_yapisi(sayfalar):
    yapi_denetle(sayfalar)
    assert {p.stem for p in (app.BURASI / "templates").glob("[!_]*.html")} <= set(sayfalar) | {"base"} | YAYINDA_SABLONLARI


def test_yayinda_sablon_yapisi(yayinda_sayfalar):
    yapi_denetle(yayinda_sayfalar)
    assert YAYINDA_SABLONLARI <= set(yayinda_sayfalar)
    assert 'action="/yayinda/geri-al"' in yayinda_sayfalar["yayinda_geri_al"]


def test_yayinda_telefon_genisligi(yayinda_sayfalar):
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        tarayici = p.chromium.launch()
        try:
            sayfa = tarayici.new_page(viewport={"width": 390, "height": 844}, locale="en-US")
            def yanit(route):
                yol = route.request.url.removeprefix("https://testserver/")
                if yol in yayinda_sayfalar:
                    route.fulfill(content_type="text/html; charset=utf-8", body=yayinda_sayfalar[yol])
                elif yol.startswith("static/") and (app.BURASI / yol).is_file():
                    route.fulfill(path=app.BURASI / yol)
                else:
                    route.abort()
            sayfa.route("**/*", yanit)
            for ad in yayinda_sayfalar:
                sayfa.goto("https://testserver/" + ad)
                sayfa.evaluate("document.fonts.ready")
                assert sayfa.evaluate("document.documentElement.scrollWidth <= innerWidth"), ad
        finally:
            tarayici.close()


def test_telefon_genisligi(sayfalar):
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        tarayici = p.chromium.launch()
        try:
            sayfa = tarayici.new_page(viewport={"width": 390, "height": 844}, locale="en-US")
            def yanit(route):
                yol = route.request.url.removeprefix("https://testserver/")
                if yol in sayfalar:
                    route.fulfill(content_type="text/html; charset=utf-8", body=sayfalar[yol])
                elif yol in {"static/app.css", "static/app.js", "static/tekrar.js", "static/archivo.woff2",
                             "static/simge.svg", "static/kapak-yok.svg"}:
                    route.fulfill(path=app.BURASI / yol)
                else:
                    route.abort()
            sayfa.route("**/*", yanit)
            for ad in sayfalar:
                sayfa.goto("https://testserver/" + ad)
                sayfa.evaluate("document.fonts.ready")
                assert sayfa.evaluate("document.documentElement.scrollWidth <= innerWidth"), ad
                if ad == "duzenleyici":
                    sayfa.locator(".menu summary").click()
                    assert sayfa.locator('nav a[href="/duzenleyiciler"]:visible').count() == 1
                if ad == "ctrl":
                    assert sayfa.locator("main ul.liste > li").count() == 4
                    assert not sayfa.locator("nav ul.liste").count()
                if ad == "komixi_klip":
                    alan = sayfa.locator('textarea[name="a_metin_0"]')
                    sayfa.locator(".altyazi-formu summary").first.click()
                    alan.fill("Bir")
                    kisa = alan.evaluate("e => e.offsetHeight")
                    alan.fill("Bu uzun satır telefonda da okunmalı. " * 2 + "\nSon.")
                    alan.press("Enter")
                    assert alan.evaluate("e => e.scrollHeight <= e.clientHeight && e.offsetHeight") > kisa
                    assert alan.evaluate("e => new FormData(e.form).get(e.name)") == (
                        "Bu uzun satır telefonda da okunmalı. " * 2 + " Son.")
                    gun = sayfa.locator("select#zaman")
                    gun.select_option(index=2)
                    sayfa.get_by_label("Saat", exact=True).select_option("19")
                    sayfa.get_by_label("Dakika", exact=True).select_option("05")
                    assert gun.evaluate("e => new FormData(e.form).get('zaman')") == gun.input_value() + "T19:05"
                    assert sayfa.locator(".zaman-ozet").inner_text() == (
                        gun.locator("option:checked").inner_text() + ", Türkiye saatiyle 19:05 sonrası.")
                    assert sayfa.evaluate("document.documentElement.scrollWidth <= innerWidth")
        finally:
            tarayici.close()


def test_sonraki_yayin():
    bilgi = app.sablon.get_template("_komixi.html").module.yayin_bilgisi
    assert not bilgi(None).strip()
    assert "Bekliyor" in bilgi({"zaman": None, "neden": "Bekliyor"})
    assert "17 Ara 2026, 01:05" in bilgi({"zaman": "2026-12-16T22:05:00Z"})
