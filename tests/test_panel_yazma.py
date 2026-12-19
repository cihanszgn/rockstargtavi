"""İçerik paneli yazma yolları: ayar formu, önizleme → onay, geri al, kaynak aç/kapa, sıra işlemi, kilitler,
CSRF/giriş, hız sınırı ve "yazma kapalı" durumu. Gerçek yazıcı (panel/yazici.py) ayrı bir iş parçacığında
geçici çıplak bir depoya yazar; ağ ve gerçek hesap yok."""
import json
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time

import pytest

pytest.importorskip("starlette")
pytest.importorskip("jinja2")
pytest.importorskip("multipart")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from starlette.testclient import TestClient  # noqa: E402

from panel import auth, dogrula, yazici, yazma  # noqa: E402
from panel.app import panel_olustur, uygulama  # noqa: E402
from test_panel_veri import ornek_depo, yaz  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git yok")

PAROLA = "deneme-parola-123456"
_OZET = auth.ozet_uret(PAROLA, n=2 ** 12)
OGE = "deneme-oyun-yama-1"


def git(depo, *arg):
    return subprocess.run(["git", "-C", str(depo), *arg], capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout.strip()


def _depo_kur(tmp_path):
    tohum = ornek_depo(tmp_path / "tohum")
    for d in (dogrula.AYAR, dogrula.KAYNAK, dogrula.STIL):   # gerçek ayar, kaynak ve stil dosyaları (LF)
        (tohum / d).parent.mkdir(parents=True, exist_ok=True)
        (tohum / d).write_bytes((ROOT / d).read_bytes().replace(b"\r\n", b"\n"))
    a = json.loads((tohum / dogrula.AYAR).read_text(encoding="utf-8"))
    a["klip"]["youtube_kanal_kimligi"] = "UC" + "a"*22
    a["hesaplar"]["tr"].update(youtube_kanal_kimligi="UC" + "b"*22, instagram_kullanici_kimligi="17841")
    yaz(tohum / dogrula.AYAR, a)
    yaz(tohum / "data" / "icerik.json", [{"id": OGE, "baslik": "Deneme yaması", "tarih": "2026-12-15",
                                           "tur": "haber", "ozet": "Deneme"}])
    # The read-only display fixture also tests malformed rows. Writer scenarios need a valid ledger.
    ledger = json.loads((tohum / dogrula.DEFTER).read_text(encoding="utf-8"))
    assert ledger.pop("bozuk") == "metin"
    yaz(tohum / dogrula.DEFTER, ledger)
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "init", "--quiet", "-b", "main", str(tohum)], check=True)
    for k, v in (("core.autocrlf", "false"), ("user.name", "d"), ("user.email", "d@example.invalid"),
                 ("commit.gpgsign", "false")):
        git(tohum, "config", k, v)
    git(tohum, "add", "-A")
    git(tohum, "commit", "--quiet", "-m", "tohum")
    git(tohum, "push", "--quiet", str(origin), "main")
    klon = tmp_path / "yazici-depo"
    subprocess.run(["git", "clone", "--quiet", "-c", "core.autocrlf=false", str(origin), str(klon)], check=True)
    return origin, klon


@pytest.fixture()
def ortam(tmp_path, monkeypatch):
    origin, klon = _depo_kur(tmp_path)
    kuyruk = tmp_path / "kuyruk"
    (kuyruk / "istek").mkdir(parents=True)
    (kuyruk / "sonuc").mkdir()
    y = yazici.Yazici(klon, kuyruk)
    y.durum_yaz()
    dur = threading.Event()

    def dongu():
        while not dur.is_set():
            try:                     # yazici.main gibi: tek bozuk tur döngüyü düşürmez (Windows'ta okunan dosya
                y.tur()              # üzerine os.replace geçici olarak reddedilebilir)
            except OSError:
                pass
            time.sleep(0.05)

    t = threading.Thread(target=dongu, daemon=True)
    t.start()
    veri = tmp_path / "veri"
    veri.mkdir()
    for k, v in (("PANEL_REPO_KOK", str(klon)), ("PANEL_VERI", str(veri)), ("PANEL_SIFRE_HASH", _OZET),
                 ("PANEL_ARKA_PLAN", "0"), ("PANEL_GUVENLI_CEREZ", "1"), ("PANEL_YAZICI_KUYRUK", str(kuyruk))):
        monkeypatch.setenv(k, v)
    panel = panel_olustur()
    with TestClient(uygulama(panel), base_url="https://testserver") as c:
        c.panel = panel
        yield c, origin, klon
    dur.set()
    t.join(5)


def jeton(html: str, ad="csrf") -> str:
    return re.search(rf'name="{ad}" value="([^"]+)"', html).group(1)


def giris(c):
    j = jeton(c.get("/giris").text)
    r = c.post("/giris", data={"csrf": j, "parola": PAROLA}, headers={"x-forwarded-for": "10.0.0.9"}, follow_redirects=False)
    assert r.status_code == 303


def bas(origin):
    return git(origin, "rev-parse", "main")


def ayar(origin, *yol):
    d = json.loads(git(origin, "show", f"main:{dogrula.AYAR}"))
    for p in yol:
        d = d[p]
    return d


def ayar_formu(sayfa: str) -> dict:
    """Ayar sayfasındaki formun gönderilecek alanları (tarayıcının yaptığı gibi)."""
    form = {}
    bolum = sayfa[sayfa.index('action="/ayarlar/onizle"'):]
    bolum = bolum[:bolum.index("</form>")]
    for m in re.finditer(r"<input([^>]*)>", bolum):
        a = m.group(1)
        ad = re.search(r'name="([^"]+)"', a)
        if not ad:
            continue
        tip = (re.search(r'type="([^"]+)"', a) or [None, "text"])[1]
        deger = (re.search(r'value="([^"]*)"', a) or [None, ""])[1]
        if tip == "checkbox":
            if " checked" in a:
                form[ad.group(1)] = deger
        else:
            form[ad.group(1)] = deger
    for m in re.finditer(r'<select[^>]*name="([^"]+)"[^>]*>(.*?)</select>', bolum, re.S):
        sec = re.search(r'<option[^>]*value="([^"]*)"[^>]*selected', m.group(2))
        form[m.group(1)] = sec.group(1) if sec else ""
    return form


def onizle_onayla(c, adres, form, origin):
    once = bas(origin)
    r = c.post(adres, data=form, follow_redirects=False)
    assert r.status_code == 200, r.text[:500]
    assert bas(origin) == once                              # önizleme yazmaz
    j = jeton(r.text, "jeton")
    r2 = c.post("/onay", data={"csrf": form["csrf"], "jeton": j}, follow_redirects=False)
    assert r2.status_code == 303
    return r, r2


# ---------------------------------------------------------------- birim: form çözme
def test_ayar_formu_coz_saat_tr_to_utc_ve_bos_alan():
    eski = {"video_sessiz_saat_utc": {"bas": 21, "son": 6}, "en_eski_gun": 3}
    yeni, h = yazma.ayar_formu_coz({"video_sessiz_saat_utc.bas": "1", "en_eski_gun": "4"}, eski)
    assert not h and yeni["video_sessiz_saat_utc"]["bas"] == 22 and yeni["en_eski_gun"] == 4   # TR 01 = UTC 22
    _, h = yazma.ayar_formu_coz({"en_eski_gun": ""}, eski)
    assert h and "boş" in h[0]
    _, h = yazma.ayar_formu_coz({"en_eski_gun": "abc"}, eski)
    assert h and "sayı" in h[0]
    _, h = yazma.ayar_formu_coz({"video_sessiz_saat_utc.bas": "25"}, eski)
    assert h and "0–23" in h[0]


def test_ayar_formu_kilitli_alanlari_degistiremez():
    eski = {"klip": {"instagram": False, "otomatik_gizli": False}}
    yeni, _ = yazma.ayar_formu_coz({"klip.instagram": "1", "var:klip.instagram": "1", "klip.otomatik_gizli": "1",
                                    "var:klip.otomatik_gizli": "1"}, eski)
    assert yeni["klip"] == {"instagram": False, "otomatik_gizli": False}


# ---------------------------------------------------------------- güvenlik
def test_girissiz_yazma_yollari_kapali(ortam):
    c, origin, _ = ortam
    once = bas(origin)
    for yol in ("/ayarlar/onizle", "/onay", "/kaynaklar/ac-kapa", "/ctrl-agame/oge/islem", "/ctrl-agame/oge/onizle",
                "/gecmis/" + "a" * 32 + "/geri-al"):
        r = c.post(yol, data={"x": "1"}, follow_redirects=False)
        assert r.status_code == 401, (yol, r.status_code)
        assert "location" not in r.headers
    r = c.post("/api/settings", json={"degisiklikler": {"en_eski_gun": 4}})
    assert r.status_code == 401
    assert bas(origin) == once


def test_csrf_olmadan_yazma_403_commit_yok(ortam):
    c, origin, _ = ortam
    giris(c)
    once = bas(origin)
    form = ayar_formu(c.get("/ayarlar").text)
    form.pop("csrf")
    form["en_eski_gun"] = "4"
    assert c.post("/ayarlar/onizle", data=form, follow_redirects=False).status_code == 403
    assert c.post("/kaynaklar/ac-kapa", data={"id": "ign", "islem": "kapat"}).status_code == 403
    r = c.post("/api/settings", json={"degisiklikler": {"en_eski_gun": 4}})
    assert r.status_code == 403
    assert bas(origin) == once


# ---------------------------------------------------------------- ayarlar: önizleme → onay → geri al
def test_ayar_kaydet_ve_geri_al_uctan_uca(ortam):
    c, origin, klon = ortam
    giris(c)
    ilk = bas(origin)
    sayfa = c.get("/ayarlar").text
    assert "Kilitli" in sayfa or "kilitli" in sayfa
    form = ayar_formu(sayfa)
    eski = ayar(origin, "en_eski_gun")
    yeni = 4 if eski != 4 else 6
    form["en_eski_gun"] = str(yeni)
    r, r2 = onizle_onayla(c, "/ayarlar/onizle", form, origin)
    assert "en_eski_gun" in r.text                         # fark önizlemesi
    assert "islem=" in r2.headers["location"]
    sha = bas(origin)
    assert sha != ilk and ayar(origin, "en_eski_gun") == yeni
    assert git(origin, "diff", "--name-only", ilk, sha) == dogrula.AYAR
    gecmis = c.get("/api/history").json()["kayitlar"]
    assert gecmis[0]["commit"] == sha and gecmis[0]["durum"] == "tamam"
    # geri al: panelin kendi son değişikliği
    form2 = {"csrf": form["csrf"], "geri": "/ayarlar"}
    r3 = c.post(f"/gecmis/{gecmis[0]['id']}/geri-al", data=form2, follow_redirects=False)
    assert r3.status_code == 303
    assert ayar(origin, "en_eski_gun") == eski
    assert f"This reverts commit {sha}." in git(origin, "log", "-1", "--format=%B", "main")
    assert git(origin, "show", f"main:{dogrula.AYAR}") == git(origin, "show", f"{ilk}:{dogrula.AYAR}")


def test_gecersiz_ayar_onizlemede_durur_onay_dugmesi_yok(ortam):
    c, origin, _ = ortam
    giris(c)
    once = bas(origin)
    form = ayar_formu(c.get("/ayarlar").text)
    form["en_eski_gun"] = "-5"
    r = c.post("/ayarlar/onizle", data=form, follow_redirects=False)
    assert r.status_code == 400 and 'name="jeton"' not in r.text
    assert bas(origin) == once


def test_degisiklik_yoksa_kaydetmez(ortam):
    c, origin, _ = ortam
    giris(c)
    once = bas(origin)
    r = c.post("/ayarlar/onizle", data=ayar_formu(c.get("/ayarlar").text), follow_redirects=False)
    assert r.status_code == 303 and "uyari=" in r.headers["location"]
    assert bas(origin) == once


def test_onizleme_jetonu_bir_kez_kullanilir(ortam):
    c, origin, _ = ortam
    giris(c)
    form = ayar_formu(c.get("/ayarlar").text)
    eski = ayar(origin, "en_eski_gun")
    form["en_eski_gun"] = str(4 if eski != 4 else 6)
    r = c.post("/ayarlar/onizle", data=form)
    j = jeton(r.text, "jeton")
    assert c.post("/onay", data={"csrf": form["csrf"], "jeton": j}, follow_redirects=False).status_code == 303
    sha = bas(origin)
    assert c.post("/onay", data={"csrf": form["csrf"], "jeton": j}, follow_redirects=False).status_code == 410
    assert bas(origin) == sha


def test_api_ayar_kilitli_ve_izinsiz_alan(ortam):
    c, origin, _ = ortam
    giris(c)
    once = bas(origin)
    csrf = jeton(c.get("/ayarlar").text)
    for deg in ({"klip.instagram": True}, {"klip.otomatik_gizli": True}, {"buyuk_model": "x"}, {"en_eski_gun": 999}):
        r = c.post("/api/settings", json={"degisiklikler": deg}, headers={"x-csrf-token": csrf})
        assert r.status_code == 400, deg
    assert bas(origin) == once
    g = c.get("/api/settings").json()
    assert g["yazma"] is True and g["kilitli"] == {"klip.instagram": False, "klip.otomatik_gizli": False}


# ---------------------------------------------------------------- kaynaklar ve sıra
def test_kaynak_kapat_ac_silmez(ortam):
    c, origin, _ = ortam
    giris(c)
    kaynaklar = json.loads(git(origin, "show", f"main:{dogrula.KAYNAK}"))["kaynaklar"]
    kid = next(k["id"] for k in kaynaklar if not k.get("kapali"))
    csrf = jeton(c.get("/kaynaklar").text)
    assert c.post("/kaynaklar/ac-kapa", data={"csrf": csrf, "id": kid, "islem": "kapat"}, follow_redirects=False).status_code == 303
    sonra = json.loads(git(origin, "show", f"main:{dogrula.KAYNAK}"))["kaynaklar"]
    assert len(sonra) == len(kaynaklar) and next(k for k in sonra if k["id"] == kid)["kapali"] is True
    c.post("/kaynaklar/ac-kapa", data={"csrf": csrf, "id": kid, "islem": "ac"}, follow_redirects=False)
    son = json.loads(git(origin, "show", f"main:{dogrula.KAYNAK}"))["kaynaklar"]
    assert "kapali" not in next(k for k in son if k["id"] == kid)


def test_sira_ertele_ozel_dosyaya_yazar(ortam):
    c, origin, _ = ortam
    giris(c)
    csrf = jeton(c.get("/ayarlar").text)
    r = c.post("/ctrl-agame/oge/islem", data={"csrf": csrf, "id": OGE, "islem": "ertele", "saat": "6"},
               follow_redirects=False)
    assert r.status_code == 303
    ozel = json.loads(git(origin, "show", f"main:{dogrula.OZEL}"))
    assert "ertele_kadar" in ozel["ogeler"][OGE]


# ---------------------------------------------------------------- kapalı yazıcı ve hız sınırı
def test_yazici_yoksa_yazma_kapali_ve_commit_yok(ortam, monkeypatch):
    c, origin, _ = ortam
    giris(c)
    once = bas(origin)
    p = c.panel
    monkeypatch.setattr(p.yazici, "klasor", None)
    sayfa = c.get("/ayarlar").text
    assert "Yazma kapalı" in sayfa
    csrf = jeton(sayfa)
    r = c.post("/api/settings", json={"degisiklikler": {"en_eski_gun": 4}}, headers={"x-csrf-token": csrf})
    assert r.status_code == 503
    assert bas(origin) == once


def test_hiz_siniri(ortam, monkeypatch):
    c, origin, _ = ortam
    giris(c)
    from panel import denetim
    monkeypatch.setattr(denetim, "OTURUM_SINIR", (1, 600))
    csrf = jeton(c.get("/ayarlar").text)
    eski = ayar(origin, "en_eski_gun")
    a = c.post("/api/settings", json={"degisiklikler": {"en_eski_gun": 4 if eski != 4 else 6}},
               headers={"x-csrf-token": csrf})
    assert a.status_code == 200, a.text
    once = bas(origin)
    b = c.post("/api/settings", json={"degisiklikler": {"en_eski_gun": eski}}, headers={"x-csrf-token": csrf})
    assert b.status_code == 429
    assert bas(origin) == once


@pytest.mark.parametrize("yol", ["/ayarlar", "/kaynaklar", "/kaynaklar/duzenle", "/kaynaklar/duzenle?id=ign",
                                 "/gecmis", "/ctrl-agame?bolum=sira", f"/ctrl-agame/oge?id={OGE}"])
def test_sayfalar_acilir(ortam, yol):
    c, _, _ = ortam
    giris(c)
    r = c.get(yol)
    assert r.status_code == 200, (yol, r.text[:300])
    # Gezintide yalnız çalışan sayfalar var: "Yakında" diye pasif öğe kalmadı, paylaşılanı düzenleme açık.
    assert 'href="/yayinda"' in r.text and "etiket-yakinda" not in r.text
