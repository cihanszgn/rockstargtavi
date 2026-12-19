"""Kesit ve Komixi bekleme görünümü. Yalnız geçici panel, sahte ajan ve TestClient."""
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("starlette")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_panel_veri import ornek_depo  # noqa: E402
from test_panel_yazma import TestClient, _OZET, giris, panel_olustur, uygulama  # noqa: E402
from panel import kesit  # noqa: E402


@pytest.mark.parametrize("gun, beklenen", [(19, "00:32"), (18, "18.12.2026 00:32")])
def test_bekleme_baslangici_onceki_gunun_tarihini_de_gosterir(monkeypatch, gun, beklenen):
    from datetime import datetime
    from panel import komixi_c
    monkeypatch.setattr(komixi_c, "_simdi", lambda: datetime(2026, 12, 19, 1, tzinfo=komixi_c.TR).timestamp())
    i = {"tur": "kesit_isle", "durum": "calisiyor", "bekleme": {
        "beri": datetime(2026, 12, gun, 0, 32, tzinfo=komixi_c.TR).timestamp(), "neden": "Günlük klip üretimi"}}
    assert komixi_c._bekleme_metni(i).endswith("Bekleme başlangıcı " + beklenen + ".")


@pytest.fixture
def panel(tmp_path, monkeypatch):
    monkeypatch.setenv("PANEL_REPO_KOK", str(ornek_depo(tmp_path / "depo")))
    monkeypatch.setenv("PANEL_VERI", str(tmp_path / "veri"))
    monkeypatch.setenv("PANEL_ARKA_PLAN", "0")
    monkeypatch.setenv("PANEL_YAZICI_KUYRUK", "")
    monkeypatch.setenv("PANEL_SIFRE_HASH", _OZET)
    monkeypatch.setenv("KOMIXI_AJAN_OZET", "a" * 64)
    p = panel_olustur()
    with TestClient(uygulama(p), base_url="https://testserver") as c:
        giris(c)
        m = p.komixi
        d = kesit.depo(p)
        t = kesit.yeni_taslak("b" * 32, {"parmak_izi": "d" * 64, "boyut": 17, "kanal": "ctrl-agame"},
                             {"sure": 8, "genislik": 640, "yukseklik": 360, "fps": 30, "ses": True, "bicim": "mp4"},
                             "c" * 64, "test")
        t["metin"]["baslik"] = "Son virajda ne oldu?"
        d.kaydet(t)
        i = kesit.is_kur(m, d, t, "ilk")
        m.ws = object()
        m.son_mesaj = time.time()
        yield c, m, t["id"], i["id"]
        m.ws = None


def beklet(m, kimlik, **ek):
    m.bekleme_guncelle([{"id": kimlik, "beri": 1765848720, "neden": "Günlük klip üretimi", **ek}])


def test_eski_ajan_ve_kopuk_baglanti_kesin_calisiyor_demez(panel):
    c, m, t, i = panel
    m.is_al(True)
    assert "İş bilgisayara iletildi" in c.get('/kesit/' + t).text
    m.bekleme_guncelle([])
    assert "Bilgisayar videoyu hazırlıyor" in c.get('/kesit/' + t).text
    m.ws = None
    assert "Bilgisayar bağlantısı kesildi" in c.get('/kesit/' + t).text
    assert m.sira_ozeti() == {"bekliyor": 1, "calisiyor": 0}


@pytest.mark.parametrize('yol', ['/kesit', '/komixi/kutuphane'])
@pytest.mark.parametrize('sunucu_gecen_sn', [0, 46])
def test_liste_uzun_beklemede_yenilenir_ve_ag_kopmasini_gosterir(panel, yol, monkeypatch, sunucu_gecen_sn):
    pw = pytest.importorskip('playwright.sync_api')
    c, m, t, i = panel
    sunucu_an = [m.son_mesaj]
    monkeypatch.setattr(kesit.komixi_c, '_simdi', lambda: sunucu_an[0])
    m.is_al(True)
    kesik = [False]
    def yanitla(route):
        if kesik[0]:
            return route.fulfill(status=503, body='kesik')
        # Bu senaryo bağlı ajanı taklit eder; gerçek ajan 15 saniyede bir
        # durum yollar. Yavaş test makinesinde tek ilk kalp atışı eskimemeli.
        m.son_mesaj = sunucu_an[0]
        r = c.get(route.request.url)
        assert r.status_code == 200, (route.request.url, r.status_code, r.text[:200])
        if r.headers.get('content-type', '').startswith('text/html'):
            assert 'data-pc-durum' in r.text, (str(r.url), r.text[:200])
        route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get('content-type', ''))
    with pw.sync_playwright() as p:
        b = p.chromium.launch(args=['--disable-gpu'])
        s = b.new_page(service_workers='block')
        s.add_init_script('''
            window.__gecikmisYanitlar = [];
            window.__yanitiTut = false;
            window.__bekleyenYanit = 0;
            const asilFetch = window.fetch.bind(window);
            window.fetch = (...args) => {
                window.__bekleyenYanit++;
                return asilFetch(...args).then(response => {
                    if (!response.ok || response.redirected) {
                        window.__bekleyenYanit--;
                        return response;
                    }
                    const asilMetin = response.text.bind(response);
                    response.text = () => asilMetin().then(text => {
                        if (!window.__yanitiTut) return text;
                        return new Promise(resolve => window.__gecikmisYanitlar.push(() => resolve(text)));
                    }).finally(() => window.__bekleyenYanit--);
                    return response;
                }, error => { window.__bekleyenYanit--; throw error; });
            };
        ''')
        s.route('**/*', yanitla)
        s.clock.install()
        s.goto('https://testserver' + yol)
        def yanit_bekle():
            s.wait_for_function('window.__bekleyenYanit === 0')

        def ilerle(ms):
            s.clock.fast_forward(ms)
            # Fake-clock ilerlemesi ağ yanıtının/Promise zincirinin bitmesini
            # beklemez. Yeni yoklama, önceki yanıt tamamlandıktan sonra kurulur.
            yanit_bekle()

        assert s.evaluate('document.characterSet') == 'UTF-8'
        if yol == '/komixi/kutuphane':
            pw.expect(s.locator('main')).to_contain_text('Son işler')
        for _ in range(270):
            ilerle(10000)
        pw.expect(s.locator('[data-durum-eski]')).to_be_hidden()
        # Son eski yanıtı yeni durumdan sonra teslim ederek yavaş ağı ölç.
        s.evaluate('window.__yanitiTut = true')
        s.clock.fast_forward(16000)
        s.wait_for_function('window.__gecikmisYanitlar.length === 1')
        sunucu_an[0] += sunucu_gecen_sn
        beklet(m, i, oncelik=True)
        s.clock.fast_forward(10000)
        s.evaluate('''() => {
            window.__yanitiTut = false;
            window.__gecikmisYanitlar.splice(0).forEach(resolve => resolve());
        }''')
        yanit_bekle()
        ilerle(16000)
        pw.expect(s.locator('main')).to_contain_text('Öncelik istendi')
        kesik[0] = True
        for _ in range(3):
            ilerle(16000)
        pw.expect(s.locator('[data-durum-eski]')).to_be_visible()
        kesik[0] = False
        m.bekleme_guncelle([])
        ilerle(16000)
        pw.expect(s.locator('[data-durum-eski]')).to_be_hidden()
        pw.expect(s.locator('main')).not_to_contain_text('Öncelik istendi')
        assert s.locator('.pc-ust .rozet svg').count() == 1
        b.close()


def test_bekleme_yalniz_ilgili_kesitte_ve_guncel_ajan_bildirimiyle(panel):
    c, m, t, i = panel
    assert m.is_al(True)["id"] == i
    beklet(m, i, oncelik=True)
    taslak = c.get("/kesit/" + t).text
    assert "Öncelik istendi" in taslak and "04:32" in taslak
    assert "Bilgisayar videoyu hazırlıyor" not in taslak
    assert "Öncelik istendi" in c.get("/kesit").text
    kutuphane = c.get("/komixi/kutuphane").text
    # Genel bilgisayar notu yalnız nedeni söyler. Son işlerde kesitin kendi satırı ayrıntıyı verir.
    assert "Öncelik istendi" not in kutuphane.split("Son işler")[0]
    satir = kutuphane.split(f'data-is="{i}"')[1].split("</li>")[0]
    assert "Öncelik istendi" in satir and f'href="/kesit/{t}"' in satir
    for yol in ("/kesit", "/komixi/kutuphane"):
        sayfa = c.get(yol).text
        assert "Günlük klip üretimi" in sayfa and "Boşta" not in sayfa
        assert "Bilgisayarda hazırlanıyor" not in sayfa
    for ek in ({}, {"oncelik": "true"}, {"oncelik": 1}, {"oncelik": False}, {"neden": "Başka bir klip işi", "oncelik": True}):
        beklet(m, i, **ek)
        sayfa = c.get("/kesit/" + t).text
        assert "Öncelik" not in sayfa and "04:32" in sayfa
        assert "kendiliğinden başlayacak" not in sayfa
    for zaman in (False, -10, float("inf"), 10 ** 15):
        beklet(m, i, oncelik=True, beri=zaman)
        assert "Öncelik" not in c.get("/kesit/" + t).text
    beklet(m, i, oncelik=True)
    m.yeniden_baglandi([i + "." + m.is_bul(i)["jeton"]])
    assert "Öncelik" not in c.get("/kesit/" + t).text
    beklet(m, i, oncelik=True)
    m.ws = None
    assert "Öncelik" not in c.get("/kesit/" + t).text



def test_komixi_onizlemesi_kesit_onceligi_almaz(tmp_path):
    m = kesit.komixi_c.Merkez(tmp_path, "")
    i = m.is_ekle("onizleme", {"oge": "kl1"})
    m.is_al(True)
    beklet(m, i["id"], oncelik=True)
    assert "oncelik" not in m.is_bul(i["id"])["bekleme"]
    assert "Öncelik" not in kesit.komixi_c._is_ozeti(m.is_bul(i["id"]))["bekleme"]


@pytest.mark.parametrize("genislik", [390, 1280])
def test_acik_sayfada_bekleme_baslar_ve_kalkar(panel, tmp_path, genislik):
    pw = pytest.importorskip("playwright.sync_api")
    c, m, t, i = panel
    assert m.is_al(True)["id"] == i
    hatalar = []

    def yanitla(route):
        url = route.request.url
        if not url.startswith("https://testserver/") or route.request.method != "GET":
            hatalar.append(url)
            return route.abort()
        r = c.get(url)
        route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", ""))

    with pw.sync_playwright() as p:
        tarayici = p.chromium.launch(args=["--disable-gpu"])
        sayfa = tarayici.new_page(viewport={"width": genislik, "height": 844}, service_workers="block")
        sayfa.route("**/*", yanitla)
        sayfa.on("pageerror", lambda hata: hatalar.append(str(hata)))
        sayfa.clock.install()
        sayfa.goto("https://testserver/kesit/" + t)
        durum = sayfa.locator("[data-kesit-izle]")
        pw.expect(durum).to_contain_text("İş bilgisayara iletildi")
        beklet(m, i, oncelik=True)
        sayfa.clock.fast_forward(8500)
        pw.expect(durum).to_contain_text("Öncelik istendi", timeout=2500)
        pw.expect(sayfa.locator(".pc-not")).to_contain_text("Günlük klip üretimi")
        pw.expect(sayfa.locator(".pc-sayilar dd").first).to_have_text("1")
        pw.expect(sayfa.locator(".bas .rozet")).to_have_text("Sırada")
        sayfa.screenshot(path=tmp_path / f"sayfa-{genislik}.png")
        assert sayfa.evaluate("document.documentElement.scrollWidth <= innerWidth")
        m.bekleme_guncelle([])
        sayfa.clock.fast_forward(8500)
        pw.expect(durum).to_contain_text("Bilgisayar videoyu hazırlıyor")
        pw.expect(sayfa.locator(".pc-not")).not_to_contain_text("Günlük klip üretimi")
        m.ws = None
        sayfa.clock.fast_forward(8500)
        pw.expect(durum).to_contain_text("Bilgisayar bağlantısı kesildi")
        pw.expect(sayfa.locator(".pc-ust .rozet")).to_have_text("Bağlantı bekleniyor")
        assert not hatalar
        tarayici.close()
