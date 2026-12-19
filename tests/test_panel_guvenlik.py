"""İçerik paneli: parola özeti, oturum, giriş sınırı, CSRF, girişsiz erişim, güvenlik başlıkları."""
import pathlib
import re
import sys

import pytest

pytest.importorskip("starlette")
pytest.importorskip("jinja2")
pytest.importorskip("multipart")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from starlette.testclient import TestClient  # noqa: E402

from panel import auth  # noqa: E402
from panel.app import uygulama  # noqa: E402
from test_panel_veri import ornek_depo  # noqa: E402

PAROLA = "deneme-parola-123456"
_OZET = auth.ozet_uret(PAROLA, n=2 ** 12)   # testte hızlı: düşük maliyet


@pytest.fixture()
def istemci(tmp_path, monkeypatch):
    kok = ornek_depo(tmp_path / "depo")
    veri = tmp_path / "veri"
    veri.mkdir()
    monkeypatch.setenv("PANEL_REPO_KOK", str(kok))
    monkeypatch.setenv("PANEL_VERI", str(veri))
    monkeypatch.setenv("PANEL_SIFRE_HASH", _OZET)
    monkeypatch.setenv("PANEL_ARKA_PLAN", "0")
    monkeypatch.setenv("PANEL_GUVENLI_CEREZ", "1")
    with TestClient(uygulama(), base_url="https://testserver") as c:
        yield c


def jeton(html: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def giris_yap(c, parola=PAROLA, ip="10.0.0.1"):
    j = jeton(c.get("/giris").text)
    return c.post("/giris", data={"csrf": j, "parola": parola}, headers={"x-forwarded-for": ip}, follow_redirects=False)


# ---------------------------------------------------------------- parola özeti ve oturum
def test_parola_ozeti():
    o = auth.ozet_uret("gizli-parola-xyz", n=2 ** 12)
    assert o.startswith("scrypt:") and "gizli-parola-xyz" not in o
    assert auth.ozet_dogrula("gizli-parola-xyz", o)
    assert not auth.ozet_dogrula("gizli-parola-xyZ", o)
    assert not auth.ozet_dogrula("x", "bozuk$kayit") and not auth.ozet_dogrula("x", "")
    assert auth.ozet_uret("a", n=2 ** 12) != auth.ozet_uret("a", n=2 ** 12)   # tuz her seferinde farklı


def test_oturum_ac_bul_kapat(tmp_path):
    o = auth.Oturumlar(tmp_path, _OZET)
    belirtec, csrf = o.ac()
    assert o.bul(belirtec) == csrf and o.say() == 1
    assert o.bul("uydurma") is None and o.bul(None) is None
    # veritabanında belirtecin kendisi değil özeti durur
    assert belirtec.encode() not in (tmp_path / "panel.db").read_bytes()
    o.kapat(belirtec)
    assert o.bul(belirtec) is None


def test_parola_degistirme_tum_oturumlari_kapatir(tmp_path):
    o = auth.Oturumlar(tmp_path, _OZET)
    eski, _ = o.ac()
    o.parola_degistir("yepyeni-parola-987654")
    assert o.parola_dogru("yepyeni-parola-987654") and not o.parola_dogru(PAROLA)
    assert o.bul(eski) is None


def test_kilit_ip_ve_genel_sinir():
    k = auth.Kilit(ip_sinir=3, genel_sinir=5, pencere=60)
    for _ in range(3):
        assert k.bekleme("a", 100.0) == 0
        k.hata("a", 100.0)
    assert 0 < k.bekleme("a", 100.0) <= 61
    assert k.bekleme("b", 100.0) == 0
    k.hata("b", 100.0)
    k.hata("c", 100.0)
    assert k.bekleme("d", 100.0) > 0          # toplam sınır doldu: herkes bekler
    assert k.bekleme("d", 161.0) == 0         # pencere geçti
    k.basari("a")


# ---------------------------------------------------------------- giriş akışı
def test_girissiz_sayfa_yonlenir_api_401(istemci):
    r = istemci.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/giris"
    for yol in ("/ctrl-agame", "/komixi", "/ayarlar", "/saglik", "/sifre"):
        assert istemci.get(yol, follow_redirects=False).status_code == 303
    for yol in ("/api/overview", "/api/ctrl/posts", "/api/komixi/channel", "/api/komixi/clips", "/api/health"):
        assert istemci.get(yol).status_code == 401
    assert istemci.get("/kapak/" + "a" * 32).status_code == 401


def test_dogru_giris_ve_cerez(istemci):
    r = giris_yap(istemci)
    assert r.status_code == 303 and r.headers["location"] == "/"
    cerez = r.headers["set-cookie"].lower()
    assert "httponly" in cerez and "secure" in cerez and "samesite=strict" in cerez
    assert istemci.get("/").status_code == 200
    j = istemci.get("/api/overview").json()
    assert j["kanal_sayilari"]["ctrl_agame_instagram"] == 2
    assert j["kanal_sayilari"]["komixi_youtube"] == 1  # Özel video ve defter kaydı sayılmaz.


def test_giris_csrfsiz_reddedilir(istemci):
    istemci.get("/giris")
    r = istemci.post("/giris", data={"parola": PAROLA}, follow_redirects=False)
    assert r.status_code == 403
    r = istemci.post("/giris", data={"csrf": "uydurma", "parola": PAROLA}, follow_redirects=False)
    assert r.status_code == 403
    assert istemci.get("/", follow_redirects=False).status_code == 303


def test_capraz_site_giris_reddedilir(istemci):
    j = jeton(istemci.get("/giris").text)
    r = istemci.post("/giris", data={"csrf": j, "parola": PAROLA}, headers={"sec-fetch-site": "cross-site"},
                     follow_redirects=False)
    assert r.status_code == 403


def test_yanlis_giris_sinirlanir_429(istemci):
    durumlar = [giris_yap(istemci, "yanlis-parola", ip="10.9.9.9").status_code for _ in range(6)]
    assert durumlar[:4] == [401] * 4 and durumlar[4:] == [429, 429]
    r = giris_yap(istemci, PAROLA, ip="10.9.9.9")          # doğru parola da bekletilir
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert giris_yap(istemci, PAROLA, ip="10.1.1.1").status_code == 303   # başka adres etkilenmez


def test_x_forwarded_for_en_sagdaki_alinir(istemci):
    # istemcinin eklediği sahte ilk değer sınırı atlatamaz: en sağdaki (vekilin eklediği) sayılır
    for i in range(5):
        j = jeton(istemci.get("/giris").text)
        istemci.post("/giris", data={"csrf": j, "parola": "yanlis"}, headers={"x-forwarded-for": f"1.1.1.{i}, 10.7.7.7"},
                     follow_redirects=False)
    assert giris_yap(istemci, PAROLA, ip="9.9.9.9, 10.7.7.7").status_code == 429


# ---------------------------------------------------------------- girişli POST'larda CSRF
def test_cikis_ve_sifre_csrfsiz_403(istemci):
    giris_yap(istemci)
    assert istemci.post("/cikis", data={}, follow_redirects=False).status_code == 403
    r = istemci.post("/sifre", data={"eski": PAROLA, "yeni": "x" * 14, "tekrar": "x" * 14}, follow_redirects=False)
    assert r.status_code == 403
    assert istemci.get("/").status_code == 200          # oturum hâlâ açık, parola değişmedi


def test_cikis_csrf_ile_oturumu_kapatir(istemci):
    giris_yap(istemci)
    j = jeton(istemci.get("/").text)
    r = istemci.post("/cikis", data={"csrf": j}, follow_redirects=False)
    assert r.status_code == 303
    assert istemci.get("/", follow_redirects=False).status_code == 303


def test_sifre_degistirme(istemci):
    giris_yap(istemci)
    j = jeton(istemci.get("/sifre").text)
    kisa = istemci.post("/sifre", data={"csrf": j, "eski": PAROLA, "yeni": "kisa", "tekrar": "kisa"})
    assert kisa.status_code in (200, 400) and "yepyeni" not in kisa.text
    yanlis = istemci.post("/sifre", data={"csrf": j, "eski": "yanlis", "yeni": "yepyeni-parola-111", "tekrar": "yepyeni-parola-111"})
    assert yanlis.status_code in (200, 400, 401)
    r = istemci.post("/sifre", data={"csrf": j, "eski": PAROLA, "yeni": "yepyeni-parola-111", "tekrar": "yepyeni-parola-111"},
                     follow_redirects=False)
    assert r.status_code in (200, 303)
    istemci.cookies.clear()
    assert giris_yap(istemci, PAROLA).status_code == 401
    assert giris_yap(istemci, "yepyeni-parola-111").status_code == 303


# ---------------------------------------------------------------- başlıklar, kapak yolu, sayfalar
def test_guvenlik_basliklari(istemci):
    r = istemci.get("/giris")
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp or "default-src 'self'" in csp
    assert "unsafe-inline" not in csp.split("script-src")[-1].split(";")[0]
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store" and "server" not in r.headers


def test_kapak_yolu_kacamaz(istemci):
    giris_yap(istemci)
    for yol in ("/kapak/../../etc/passwd", "/kapak/..%2f..%2fetc%2fpasswd", "/kapak/ABCDEF", "/kapak/" + "g" * 32):
        r = istemci.get(yol)
        assert r.status_code == 404 or r.headers.get("content-type", "").startswith("image/svg"), yol
        assert b"root:" not in r.content


def test_butun_sayfalar_acilir_ve_kacislar(istemci):
    giris_yap(istemci)
    for yol in ("/", "/ctrl-agame", "/ctrl-agame?bolum=sira", "/ctrl-agame?platform=instagram&tur=REELS&gun=7",
                "/ctrl-agame?ara=%3Cscript%3Ealert(1)%3C/script%3E", "/ctrl-agame?sayfa=-5", "/komixi",
                "/komixi?gorunurluk=private", "/komixi?bolum=klipler&durum=elendi", "/kaynaklar", "/ayarlar", "/saglik",
                "/sifre", "/api/health", "/yoklama"):
        r = istemci.get(yol)
        assert r.status_code == 200, yol
        assert "<script>alert(1)" not in r.text
