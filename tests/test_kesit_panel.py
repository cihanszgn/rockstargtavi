"""Faz D sunucu tarafı (panel/kesit.py): telefondan/PC'den kendi kesimini yükleme (5 MB parça + SHA-256, kaldığı yerden
sürdürme, boyut sınırı, 5 GB disk tabanı, UUID ad, ffprobe), taslak oluşturma ve bilgisayar işine bağlama, iş sonucunu
taslağa işleme, düzenleme, sürümler ve ajan uçları. Gerçek hesap, ağ ve gerçek bilgisayar yok."""
import hashlib
import json
import os
import pathlib
import re
import sys

import pytest

pytest.importorskip("starlette")
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from panel import app as A, kesit, komixi_c  # noqa: E402
from test_panel_yazma import giris, jeton, ortam  # noqa: E402,F401

ANAHTAR = "deneme-ajan-anahtari-" + "k" * 30
YETKI = {"Authorization": "Bearer " + ANAHTAR}
PARCA = 1024


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def parmak(b: bytes, boy: int = PARCA) -> str:
    """Tarayıcının hesapladığı parmak izi: 5 MB parçaların SHA-256 özetlerinin art arda SHA-256'sı (telefon tüm
    dosyayı belleğe almadan hesaplar). Dosyanın gerçek SHA-256'sını sunucu birleştirirken kendisi hesaplar."""
    return hashlib.sha256(b"".join(hashlib.sha256(b[i:i + boy]).digest() for i in range(0, len(b), boy))).hexdigest()


@pytest.fixture()
def kc(tmp_path, monkeypatch, request):
    monkeypatch.setenv("KOMIXI_AJAN_OZET", sha(ANAHTAR.encode()))
    monkeypatch.setattr(kesit, "PARCA", PARCA)
    monkeypatch.setattr(kesit, "AZAMI_BAYT", 64 * 1024)
    # Entegrasyondan önce iş türü Merkez'e tanıtılmamış olabilir; test bunu kendisi ekler.
    if "kesit_isle" not in komixi_c.IS_TURLERI:
        monkeypatch.setattr(komixi_c, "AGIR", komixi_c.AGIR + ("kesit_isle",))
        monkeypatch.setattr(komixi_c, "IS_TURLERI", komixi_c.IS_TURLERI + ("kesit_isle",))
    monkeypatch.setattr(kesit, "ffprobe_oku", lambda yol: {"sure": 42.0, "genislik": 1920, "yukseklik": 1080,
                                                            "fps": 30.0, "ses": True, "bicim": "mp4"})
    c, _, _ = request.getfixturevalue("ortam")
    ic = c.app
    while not hasattr(ic, "router"):      # güvenlik başlığı ara katmanını aç
        ic = ic.app
    if "/kesit" not in {getattr(r, "path", None) for r in ic.routes}:
        ic.router.routes[0:0] = kesit.rotalar(A.girisli)
    c.ic = ic
    giris(c)
    d = kesit.depo(c.app)
    d.disk_bos = lambda: 100 * 10 ** 9
    return c


def csrf(c):
    return jeton(c.get("/kesit").text)


def jh(c, ek=None):
    h = {"x-csrf-token": csrf(c), "content-type": "application/json"}
    h.update(ek or {})
    return h


def baslat(c, veri: bytes, kanal="ctrl-agame", ad="telefon kesimi.mp4", **ek):
    govde = {"ad": ad, "boyut": len(veri), "parmak_izi": parmak(veri), "kanal": kanal}
    govde.update(ek)
    return c.post("/api/kesit/yukleme", content=json.dumps(govde), headers=jh(c))


def parca_koy(c, kimlik, no, bayt, h=None, ozet=None):
    hh = {"x-csrf-token": h or csrf(c), "x-parca-sha256": ozet or sha(bayt),
          "content-type": "application/octet-stream"}
    return c.put(f"/api/kesit/yukleme/{kimlik}/{no}", content=bayt, headers=hh)


def hepsini_yukle(c, veri: bytes, **ek):
    r = baslat(c, veri, **ek)
    assert r.status_code == 200, r.text
    v = r.json()
    h = csrf(c)
    for no in range(v["parca_sayisi"]):
        assert parca_koy(c, v["id"], no, veri[no * PARCA:(no + 1) * PARCA], h).status_code == 200
    return v


def bitir(c, kimlik):
    return c.post(f"/api/kesit/yukleme/{kimlik}/bitir", content="{}", headers=jh(c))


VERI = os.urandom(PARCA * 3 + 100)


# ---------------------------------------------------------------- giriş ve CSRF
def test_girissiz_sayfa_ve_api_reddedilir(kc):
    kc.post("/cikis", data={"csrf": csrf(kc)})
    assert kc.get("/kesit", follow_redirects=False).status_code == 303
    assert kc.post("/api/kesit/yukleme", content="{}", headers={"content-type": "application/json"}).status_code == 401
    assert kc.put("/api/kesit/yukleme/x/0", content=b"x").status_code == 401


def test_csrf_olmadan_ya_da_capraz_siteden_yukleme_reddedilir(kc):
    v = baslat(kc, VERI).json()
    r = kc.put(f"/api/kesit/yukleme/{v['id']}/0", content=VERI[:PARCA],
               headers={"x-parca-sha256": sha(VERI[:PARCA])})
    assert r.status_code == 403
    r = parca_koy(kc, v["id"], 0, VERI[:PARCA])
    assert r.status_code == 200
    h = jh(kc, {"sec-fetch-site": "cross-site"})
    assert kc.post("/api/kesit/yukleme", content=json.dumps({"ad": "a.mp4", "boyut": 10, "parmak_izi": "0" * 64,
                                                               "kanal": "komixi"}), headers=h).status_code == 403


# ---------------------------------------------------------------- başlatma denetimleri
def test_ayni_ham_video_farkli_hedefte_ayri_taslak_olur(kc):
    v = hepsini_yukle(kc, VERI, platformlar=["instagram"])
    ilk = bitir(kc, v["id"]).json()["taslak"]
    d = kesit.depo(kc.app)
    r = baslat(kc, VERI, kanal="komixi", platformlar=["instagram"])
    assert r.status_code == 200
    ikinci = r.json()["taslak"]
    assert ikinci != ilk
    assert d.taslak(ilk)["hedef"] == {"kanal": "ctrl-agame", "platformlar": ["instagram"]}
    assert d.taslak(ikinci)["hedef"] == {"kanal": "komixi", "platformlar": ["youtube"]}
    assert d.ham_yolu(ikinci).read_bytes() == VERI
    assert os.path.samefile(d.ham_yolu(ilk), d.ham_yolu(ikinci))
    # Aynı markanın başka hedefi de ayrı; sıra farkı ise aynı hedef kümesi.
    ucuncu = baslat(kc, VERI, platformlar=["youtube", "instagram"]).json()["taslak"]
    assert ucuncu not in (ilk, ikinci)
    tekrar = baslat(kc, VERI, platformlar=["instagram", "youtube"]).json()["taslak"]
    assert tekrar == ucuncu


def test_ilk_is_kuyruga_yazilamazsa_yeniden_acilista_kurtarilir(kc, monkeypatch):
    v = hepsini_yukle(kc, VERI)
    d, m = kesit.depo(kc.app), komixi_c.merkez(kc.ic)
    kok = m.kok
    gercek = m.is_ekle

    def ariza(*a, **kw):
        raise OSError("fixture queue unavailable")

    monkeypatch.setattr(m, "is_ekle", ariza)
    try:
        d.tamamla(v["id"], is_kur=lambda t, mod: kesit.is_kur(m, d, t, mod))
    except OSError:
        pass
    monkeypatch.setattr(m, "is_ekle", gercek)
    # Süreç belleğini değil yalnız diskteki belgeleri kullan.
    d, m = kesit.Depo(d.kok), komixi_c.Merkez(kok)
    kesit.uzlastir(m, d)
    ilk = m.isler(oge="kesit:" + v["id"])
    assert len(ilk) == 1
    assert d.taslak(v["id"])["is"]["id"] == ilk[0]["id"]
    d, m = kesit.Depo(d.kok), komixi_c.Merkez(kok)
    kesit.uzlastir(m, d)
    assert [i["id"] for i in m.isler(oge="kesit:" + v["id"])] == [ilk[0]["id"]]


def test_ilk_is_bitmis_olsa_da_kayip_taslak_baglantisi_kopya_is_acmaz(kc):
    v = hepsini_yukle(kc, VERI)
    tid = bitir(kc, v["id"]).json()["taslak"]
    d, m = kesit.depo(kc.app), komixi_c.merkez(kc.ic)
    i = m.is_al(True)
    assert m.is_bitti(i["id"], {}, i.get("jeton"))
    t = d.taslak(tid)
    t["is"] = None  # Kuyruk yazıldıktan sonra taslağın yazılamadığı çökme penceresi.
    d.kaydet(t)
    d, m = kesit.Depo(d.kok), komixi_c.Merkez(m.kok)
    kesit.uzlastir(m, d)
    assert [j["id"] for j in m.isler(oge="kesit:" + tid)] == [i["id"]]
    assert d.taslak(tid)["is"]["id"] == i["id"]


def test_ilk_is_arizasinda_video_korunur_turkce_durumla_tekrar_denenir(kc, monkeypatch):
    v = hepsini_yukle(kc, VERI)
    m = komixi_c.merkez(kc.ic)
    gercek = m.is_ekle
    monkeypatch.setattr(m, "is_ekle", lambda *a, **kw: (_ for _ in ()).throw(OSError("fixture")))
    r = bitir(kc, v["id"])
    assert r.status_code == 200
    tid = r.json()["taslak"]
    assert kesit.depo(kc.app).ham_yolu(tid).read_bytes() == VERI
    assert "kendiliğinden yeniden denenecek" in kc.get(f"/kesit/{tid}").text
    monkeypatch.setattr(m, "is_ekle", gercek)
    assert bitir(kc, v["id"]).status_code == 200
    assert len(m.isler(oge="kesit:" + tid)) == 1
    assert kesit.depo(kc.app).taslak(tid)["hata"] == ""




def test_baslatma_boyut_ozet_kanal_ve_disk_denetimi_turkce(kc):
    r = c_ = baslat(kc, b"x" * (64 * 1024 + 1))
    assert r.status_code == 413 and "büyük" in r.json()["mesaj"]
    r = kc.post("/api/kesit/yukleme", content=json.dumps({"ad": "a.mp4", "boyut": 0, "parmak_izi": "0" * 64,
                                                           "kanal": "komixi"}), headers=jh(kc))
    assert r.status_code == 400 and "boş" in r.json()["mesaj"]
    r = kc.post("/api/kesit/yukleme", content=json.dumps({"ad": "a.mp4", "boyut": 5, "parmak_izi": "zz",
                                                           "kanal": "komixi"}), headers=jh(kc))
    assert r.status_code == 400
    assert baslat(kc, VERI, kanal="tiktok").status_code == 400
    kesit.depo(kc.app).disk_bos = lambda: 5 * 10 ** 9 + 10
    r = baslat(kc, VERI)
    assert r.status_code == 507 and "5 GB" in r.json()["mesaj"]
    del c_


def test_dosya_adi_diskte_kullanilmaz_yalniz_uuid(kc):
    v = hepsini_yukle(kc, VERI, ad="../../etc/passwd .mp4")
    assert re.fullmatch(r"[0-9a-f]{32}", v["id"])
    t = bitir(kc, v["id"]).json()
    kok = kesit.depo(kc.app).kok
    adlar = [p.name for p in kok.rglob("*") if p.is_file()]
    assert not any("passwd" in a for a in adlar)
    ham = kesit.depo(kc.app).ham_yolu(t["taslak"])
    assert re.fullmatch(r"[0-9a-f]{32}\.mp4", ham.name)


# ---------------------------------------------------------------- parçalar ve sürdürme
def test_bozuk_parca_reddedilir_dogrusu_kabul_edilir(kc):
    v = baslat(kc, VERI).json()
    assert v["parca_bayt"] == PARCA and v["parca_sayisi"] == 4
    r = parca_koy(kc, v["id"], 0, VERI[:PARCA], ozet="0" * 64)
    assert r.status_code == 400 and "bozuk" in r.json()["mesaj"]
    assert parca_koy(kc, v["id"], 0, VERI[:PARCA - 1]).status_code == 400      # eksik boy
    assert parca_koy(kc, v["id"], 9, VERI[:PARCA]).status_code == 400          # aralık dışı
    assert parca_koy(kc, "a" * 32, 0, VERI[:PARCA]).status_code == 404
    assert parca_koy(kc, v["id"], 3, VERI[3 * PARCA:]).status_code == 200      # son parça kısa olabilir


def test_baglanti_koparsa_ayni_dosya_secilince_kaldigi_yerden_surer(kc):
    v = baslat(kc, VERI).json()
    h = csrf(kc)
    for no in (0, 2):
        parca_koy(kc, v["id"], no, VERI[no * PARCA:(no + 1) * PARCA], h)
    v2 = baslat(kc, VERI).json()       # sayfa yenilendi, aynı dosya yeniden seçildi
    assert v2["id"] == v["id"] and v2["alinan"] == [0, 2]
    d = kc.get(f"/api/kesit/yukleme/{v['id']}").json()
    assert d["alinan"] == [0, 2] and d["eksik"] == [1, 3]
    r = bitir(kc, v["id"])
    assert r.status_code == 409 and "eksik" in r.json()["mesaj"]


# ---------------------------------------------------------------- bitirme
def test_bitirince_taslak_olusur_ve_bilgisayar_isi_kurulur(kc):
    v = hepsini_yukle(kc, VERI)
    r = bitir(kc, v["id"])
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["adres"] == f"/kesit/{t['taslak']}"
    tas = kesit.depo(kc.app).taslak(t["taslak"])
    assert tas["ham"]["sha256"] == sha(VERI) and tas["ham"]["sure"] == 42.0
    assert tas["hedef"] == {"kanal": "ctrl-agame", "platformlar": ["youtube"]}
    isler = [i for i in komixi_c.merkez(kc.ic).isler(adet=50) if i["tur"] == "kesit_isle"]
    assert len(isler) == 1 and isler[0]["veri"]["taslak"] == t["taslak"]
    assert kesit.depo(kc.app).ham_yolu(t["taslak"]).read_bytes() == VERI
    # parçalar birleştikten sonra parça klasörü kalmaz; ham dosya kalır
    assert not list(kesit.depo(kc.app).kok.rglob("*.parca"))
    # ikinci bas: aynı taslak, ikinci iş yok
    t2 = bitir(kc, v["id"]).json()
    assert t2["taslak"] == t["taslak"]
    assert len([i for i in komixi_c.merkez(kc.ic).isler(adet=50) if i["tur"] == "kesit_isle"]) == 1
    # aynı dosya yeniden yüklenmek istenirse mevcut taslak gösterilir
    assert baslat(kc, VERI).json().get("taslak") == t["taslak"]


def test_video_okunamazsa_taslak_olusmaz_turkce_hata(kc, monkeypatch):
    def bozuk(yol):
        raise kesit.KesitHatasi("Video okunamadı: dosya bir video değil ya da bozuk.", 400)
    monkeypatch.setattr(kesit, "ffprobe_oku", bozuk)
    v = hepsini_yukle(kc, VERI)
    r = bitir(kc, v["id"])
    assert r.status_code == 400 and "Video okunamadı" in r.json()["mesaj"]
    assert kesit.depo(kc.app).taslaklar() == []


def test_toplam_ozet_tutmazsa_reddedilir(kc):
    v = baslat(kc, VERI).json()
    bozuk = bytearray(VERI)
    bozuk[5] ^= 1
    h = csrf(kc)
    for no in range(v["parca_sayisi"]):
        p = bytes(bozuk[no * PARCA:(no + 1) * PARCA])
        assert parca_koy(kc, v["id"], no, p, h).status_code == 200
    r = bitir(kc, v["id"])
    assert r.status_code == 400 and "tutmuyor" in r.json()["mesaj"]


def test_komixi_hedefi_yalniz_youtube(kc):
    v = hepsini_yukle(kc, VERI, kanal="komixi", platformlar=["youtube", "instagram"])
    t = bitir(kc, v["id"]).json()
    assert kesit.depo(kc.app).taslak(t["taslak"])["hedef"] == {"kanal": "komixi", "platformlar": ["youtube"]}


def test_ctrl_agame_reels_secilebilir(kc):
    v = hepsini_yukle(kc, VERI, platformlar=["instagram"])
    t = bitir(kc, v["id"]).json()
    assert kesit.depo(kc.app).taslak(t["taslak"])["hedef"]["platformlar"] == ["instagram"]


# ---------------------------------------------------------------- iş sonucu → taslak
def _paket(kimlik, ai=True, mp4=b"video-1"):
    return {"taslak": kimlik, "secim": {"bas": 3.0, "bit": 40.5, "otomatik": True},
            "metin": ({"baslik": "Gerçek başlık", "aciklama": "Gerçek açıklama", "etiketler": ["#oyun"],
                       "kanca": "Bunu izle"} if ai else None),
            "ai": ({"durum": "tamam", "model": "m", "saglayici": "s", "neden": ""} if ai else
                   {"durum": "hata", "neden": "Büyük modellerin kotası dolu; metinleri elle yazın."}),
            "altyazi": [{"bas": 0.0, "bit": 1.5, "metin": "merhaba"}], "vurgular": [2.0],
            "surum": {"mp4": sha(mp4) + ".mp4", "poster": None, "sure": 37.5, "genislik": 1080, "yukseklik": 1920}}


def ajan_bitir(c, t, paket, mp4=b"video-1"):
    m = komixi_c.merkez(c.ic)
    assert c.put(f"/ajan/kesit/medya/{sha(mp4)}.mp4", content=mp4, headers=YETKI).status_code in (200, 201)
    pb = json.dumps(paket).encode()
    assert c.put(f"/ajan/kesit/medya/{sha(pb)}.json", content=pb, headers=YETKI).status_code in (200, 201)
    i = m.is_al(True)
    assert i and i["tur"] == "kesit_isle"
    assert m.is_bitti(i["id"], {"taslak": t, "paket": sha(pb) + ".json"}, i.get("jeton"))


def yeni_taslak(c, veri=VERI, **ek):
    v = hepsini_yukle(c, veri, **ek)
    return bitir(c, v["id"]).json()["taslak"]


def test_is_sonucu_taslaga_islenir_surum_olusur(kc):
    t = yeni_taslak(kc)
    ajan_bitir(kc, t, _paket(t))
    s = kc.get(f"/kesit/{t}")
    assert s.status_code == 200
    tas = kesit.depo(kc.app).taslak(t)
    assert tas["durum"] == "duzenle" and tas["metin"]["baslik"] == "Gerçek başlık"
    assert tas["surumler"][0]["mp4"] == sha(b"video-1") + ".mp4" and tas["etkin_surum"] == 1
    assert "Gerçek başlık" in s.text and f"/kesit/medya/{sha(b'video-1')}.mp4" in s.text
    assert kc.get(f"/kesit/medya/{sha(b'video-1')}.mp4").content == b"video-1"


def test_ai_basarisizsa_taslak_bos_metin_ve_nedenle_gelir(kc):
    t = yeni_taslak(kc)
    ajan_bitir(kc, t, _paket(t, ai=False))
    sayfa = kc.get(f"/kesit/{t}").text          # sonuç sayfa/API okunurken taslağa işlenir
    tas = kesit.depo(kc.app).taslak(t)
    assert tas["durum"] == "duzenle" and tas["metin"]["baslik"] == ""
    assert "kotası dolu" in sayfa


def test_pc_kapaliysa_sayfa_bunu_soyler(kc):
    t = yeni_taslak(kc)
    assert "Bilgisayar bağlantısı kesildi" in kc.get(f"/kesit/{t}").text


def test_medya_girissiz_verilmez(kc):
    t = yeni_taslak(kc)
    ajan_bitir(kc, t, _paket(t))
    kc.post("/cikis", data={"csrf": csrf(kc)})
    r = kc.get(f"/kesit/medya/{sha(b'video-1')}.mp4", follow_redirects=False)
    assert r.status_code in (303, 401)


# ---------------------------------------------------------------- düzenleme ve sürümler
def _form(c, t):
    s = c.get(f"/kesit/{t}").text
    return {"csrf": jeton(s), "rev": jeton(s, "rev")}


def test_ilk_sonuc_elle_kesimi_korur_ve_eski_onizleme_paylasilmaz(kc):
    t = yeni_taslak(kc)
    veri = dict(_form(kc, t), islem="kaydet", bas="1", bit="5", baslik="Benim başlığım",
                kanca="Benim kancam", yerlesim="bulanik", efekt="sade")
    assert kc.post(f"/kesit/{t}/islem", data=veri, follow_redirects=False).status_code == 303
    paket = dict(_paket(t), yerlesim="kirp", efekt="nabiz", secim={"bas": 0, "bit": 8})
    ajan_bitir(kc, t, paket)
    sayfa = kc.get(f"/kesit/{t}").text
    tas = kesit.depo(kc.app).taslak(t)
    assert tas["secim"] == {"bas": 1, "bit": 5, "otomatik": False}
    assert tas["metin"]["baslik"] == "Benim başlığım"
    assert tas["yerlesim"] == "bulanik" and tas["efekt"] == "sade"
    uygulanan = tas["surumler"][0]["ayar"]
    assert uygulanan["secim"] == {"bas": 0, "bit": 8, "otomatik": True}
    assert uygulanan["yerlesim"] == "kirp" and uygulanan["efekt"] == "nabiz"
    assert "Önizleme güncel değil" in sayfa and f'action="/kesit/{t}/paylas"' not in sayfa


def test_beklerken_duzenlenen_form_bitis_ve_cakismada_korunur(kc, tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    t = yeni_taslak(kc)
    yol = f"/kesit/{t}"
    hatalar, yukleme = [], []

    def karsila(route):
        req = route.request
        if not req.url.startswith("https://testserver/"):
            hatalar.append(req.url)
            return route.abort()
        if req.method == "POST" and req.url.endswith(yol + "/islem"):
            r = kc.post(yol + "/islem", content=req.post_data_buffer,
                        headers={"content-type": req.headers["content-type"]}, follow_redirects=False)
        elif req.method == "GET":
            if req.url == "https://testserver" + yol:
                yukleme.append(req.url)
            r = kc.get(req.url)
        else:
            hatalar.append(req.method)
            return route.abort()
        route.fulfill(status=r.status_code, body=r.content, content_type=r.headers.get("content-type", ""))

    with pw.sync_playwright() as p:
        b = p.chromium.launch(args=["--disable-gpu"])
        s = b.new_page(viewport={"width": 390, "height": 844}, service_workers="block")
        s.route("**/*", karsila)
        s.on("pageerror", lambda hata: hatalar.append(str(hata)))
        s.on("dialog", lambda d: d.accept())
        s.clock.install()
        s.goto("https://testserver" + yol)
        s.get_by_label("Başlık", exact=True).fill("Kendi başlığım")
        s.get_by_label("Başlangıç (sn)").fill("1")
        s.get_by_label("Bitiş (sn)").fill("5")
        ajan_bitir(kc, t, _paket(t))
        s.clock.fast_forward(8500)
        pw.expect(s.locator("[data-kirli-uyari]")).to_be_visible(timeout=3000)
        pw.expect(s.locator(".bas .rozet").first).to_contain_text("Düzenlemeye hazır")
        pw.expect(s.locator(".bas .rozet").first).to_have_class("rozet iyi")
        pw.expect(s.locator("[data-sirada]")).to_have_text("0")
        pw.expect(s.locator("[data-calisiyor]")).to_have_text("0")
        pw.expect(s.locator(".pc-not")).not_to_contain_text("Günlük klip")
        assert len(yukleme) == 1
        with s.expect_navigation() as yanit:
            s.get_by_role("button", name="Kaydet", exact=True).click()
        assert yanit.value.status == 409
        pw.expect(s.get_by_label("Başlık", exact=True)).to_have_value("Kendi başlığım")
        pw.expect(s.locator('textarea[name="aciklama"]')).to_have_value("Gerçek açıklama")
        pw.expect(s.get_by_label("Bitiş (sn)")).to_have_value("5.0")
        assert kesit.depo(kc.app).taslak(t)["metin"]["baslik"] == "Gerçek başlık"
        s.get_by_label("Güncel taslağı kontrol ettim", exact=False).check()
        s.screenshot(path=tmp_path / "cakisma-390.png")
        s.get_by_role("button", name="Kaydet", exact=True).click()
        son = kesit.depo(kc.app).taslak(t)
        assert son["metin"]["baslik"] == "Kendi başlığım" and son["metin"]["kanca"] == "Bunu izle"
        assert son["secim"] == {"bas": 1, "bit": 5, "otomatik": False}
        assert not hatalar
        b.close()


@pytest.mark.parametrize("mod", ["ilk", "yeniden"])
@pytest.mark.parametrize("olcum", [
    {"dogrulandi": False, "uyari": "AAC doğrulanamadı"},
    {"dogrulandi": True, "cikti_lufs": -2.5, "cikti_dbtp": -2.8},
    {"dogrulandi": True, "cikti_lufs": -14, "cikti_dbtp": 0.5},
])
def test_acik_guvensiz_ses_paketi_onizleme_olamaz(kc, mod, olcum):
    kimlik = yeni_taslak(kc)
    ajan_bitir(kc, kimlik, _paket(kimlik))
    kc.get(f"/kesit/{kimlik}")
    d = kesit.depo(kc.app)
    t = d.taslak(kimlik)
    once = len(t["surumler"])
    kesit._paket_uygula(d, t, mod, dict(_paket(kimlik), ses_olcumu=olcum))
    assert len(t["surumler"]) == once
    assert t["durum"] == "hata" and "Ses" in t["hata"]


@pytest.mark.parametrize("olcum", [None,
    {"dogrulandi": True, "cikti_lufs": -70, "cikti_dbtp": None},
    {"dogrulandi": True, "cikti_lufs": -65, "cikti_dbtp": -60},
    {"dogrulandi": True, "cikti_lufs": -14, "cikti_dbtp": -2.8},
])
def test_eski_ve_kasten_sessiz_ses_paketi_kabul(kc, olcum):
    kimlik = yeni_taslak(kc)
    ajan_bitir(kc, kimlik, _paket(kimlik))
    kc.get(f"/kesit/{kimlik}")
    d = kesit.depo(kc.app)
    t = d.taslak(kimlik)
    once = len(t["surumler"])
    paket = _paket(kimlik)
    if olcum is not None:
        paket["ses_olcumu"] = olcum
    kesit._paket_uygula(d, t, "yeniden", paket)
    assert len(t["surumler"]) == once + 1 and t["durum"] == "duzenle"


def test_metin_kaydi_ve_bayat_form_reddi(kc):
    t = yeni_taslak(kc)
    ajan_bitir(kc, t, _paket(t))
    f = _form(kc, t)
    veri = dict(f, islem="kaydet", baslik="Yeni başlık", aciklama="A", etiketler="#a #b", kanca="Kanca",
                altyazi_0="selam", bas="1", bit="30", stil="B", efekt="sade", yerlesim="bulanik")
    r = kc.post(f"/kesit/{t}/islem", data=veri, follow_redirects=False)
    assert r.status_code == 303
    tas = kesit.depo(kc.app).taslak(t)
    assert tas["metin"]["baslik"] == "Yeni başlık" and tas["metin"]["etiketler"] == ["#a", "#b"]
    assert tas["altyazi"][0]["metin"] == "selam" and tas["yerlesim"] == "bulanik"
    assert tas["secim"] == {"bas": 1.0, "bit": 30.0, "otomatik": False}
    r = kc.post(f"/kesit/{t}/islem", data=dict(veri, baslik="Bayat"), follow_redirects=False)
    assert r.status_code == 409
    assert kesit.depo(kc.app).taslak(t)["metin"]["baslik"] == "Yeni başlık"


def test_kesim_59_saniyeyi_gecemez_ve_emoji_kancada_reddedilir(kc):
    t = yeni_taslak(kc)
    f = _form(kc, t)
    r = kc.post(f"/kesit/{t}/islem", data=dict(f, islem="kaydet", bas="0", bit="70"), follow_redirects=False)
    assert r.status_code == 400 and "59" in r.text
    f = _form(kc, t)
    r = kc.post(f"/kesit/{t}/islem", data=dict(f, islem="kaydet", kanca="Vay \U0001F600"), follow_redirects=False)
    assert r.status_code == 400


def test_yeniden_isle_yeni_surum_eski_surume_donus(kc):
    t = yeni_taslak(kc)
    ajan_bitir(kc, t, _paket(t))
    f = _form(kc, t)
    assert kc.post(f"/kesit/{t}/islem", data=dict(f, islem="isle"), follow_redirects=False).status_code == 303
    i = [i for i in komixi_c.merkez(kc.ic).isler(adet=50) if i["tur"] == "kesit_isle" and i["durum"] == "bekliyor"]
    assert len(i) == 1 and i[0]["veri"]["mod"] == "yeniden"
    ajan_bitir(kc, t, _paket(t, mp4=b"video-2"), mp4=b"video-2")
    assert kc.get(f"/api/kesit/{t}").json()["etkin_surum"] == 2
    tas = kesit.depo(kc.app).taslak(t)
    assert [s["no"] for s in tas["surumler"]] == [1, 2] and tas["etkin_surum"] == 2
    # yeniden işleme sonucu kullanıcının düzenlediği metni ezmez
    f = _form(kc, t)
    r = kc.post(f"/kesit/{t}/islem", data=dict(f, islem="surum", surum="1"), follow_redirects=False)
    assert r.status_code == 303
    assert kesit.depo(kc.app).taslak(t)["etkin_surum"] == 1


# ---------------------------------------------------------------- ajan uçları
def test_ajan_ham_indirme_anahtar_ister_ve_aralik_destekler(kc):
    t = yeni_taslak(kc)
    assert kc.get(f"/ajan/kesit/{t}/ham").status_code == 401
    r = kc.get(f"/ajan/kesit/{t}/ham", headers=YETKI)
    assert r.status_code == 200 and r.content == VERI
    r = kc.get(f"/ajan/kesit/{t}/ham", headers=dict(YETKI, Range="bytes=10-19"))
    assert r.status_code == 206 and r.content == VERI[10:20]


def test_ajan_medya_ozet_ve_disk_denetimi(kc):
    assert kc.put(f"/ajan/kesit/medya/{'0' * 64}.mp4", content=b"x", headers=YETKI).status_code == 400
    assert kc.put(f"/ajan/kesit/medya/{sha(b'x')}.exe", content=b"x", headers=YETKI).status_code == 400
    assert kc.put(f"/ajan/kesit/medya/{sha(b'x')}.mp4", content=b"x").status_code == 401
    kesit.depo(kc.app).disk_bos = lambda: 5 * 10 ** 9
    assert kc.put(f"/ajan/kesit/medya/{sha(b'x')}.mp4", content=b"x", headers=YETKI).status_code == 507


def test_ham_dosya_asla_otomatik_silinmez(kc):
    t = yeni_taslak(kc)
    d = kesit.depo(kc.app)
    d.temizle(yas_sn=0)
    assert d.ham_yolu(t).exists()


# ---------------------------------------------------------------- kota dolunca metnin kendiliğinden yeniden denenmesi
def _kota_paketi(t, saat):
    p = _paket(t, ai=False)
    p["ai"] = {"durum": "bekliyor", "neden": "Büyük modellerin kotası şu an dolu.", "sifirlama": saat}
    return p


def test_kota_dolunca_sifirlama_gelince_yalniz_metin_isi_kurulur(kc, monkeypatch):
    import datetime as dt
    once = dt.datetime(2026, 12, 16, 14, 0).timestamp()
    monkeypatch.setattr(kesit.time, "time", lambda: once)
    t = yeni_taslak(kc)
    ajan_bitir(kc, t, _kota_paketi(t, "2026-12-16 14:39"))
    sayfa = kc.get(f"/kesit/{t}").text
    assert "Kendiliğinden yeniden denenecek: 2026-12-16 14:39" in sayfa
    d, m = kesit.depo(kc.app), komixi_c.merkez(kc.ic)
    sonra = dt.datetime(2026, 12, 16, 14, 45).timestamp()
    assert kesit.ai_yeniden(m, d, simdi=once) == 0
    assert kesit.ai_yeniden(m, d, simdi=sonra) == 1
    assert kesit.ai_yeniden(m, d, simdi=sonra + 10) == 0           # süren iş varken ikinci kez kurulmaz
    tas = d.taslak(t)
    assert tas["durum"] == "duzenle" and tas["is"]["mod"] == "metin"   # düzenleme açık kalır
    i = m.is_al(True)
    assert i["veri"]["mod"] == "metin" and "metin" not in i["veri"]["ayar"]
    pb = json.dumps({"taslak": t, "mod": "metin", "surum": None, "ai": {"durum": "tamam", "model": "gpt-6.3-astra",
                     "saglayici": "codex"}, "metin": {"baslik": "Sonradan", "aciklama": "a", "etiketler": [],
                                                       "kanca": "k"}}).encode()
    assert kc.put(f"/ajan/kesit/medya/{sha(pb)}.json", content=pb, headers=YETKI).status_code in (200, 201)
    assert m.is_bitti(i["id"], {"taslak": t, "paket": sha(pb) + ".json"}, i.get("jeton"))
    assert kc.get(f"/api/kesit/{t}").json()["etkin_surum"] == 1      # yeni sürüm yok
    tas = d.taslak(t)
    assert tas["metin"]["baslik"] == "Sonradan" and tas["ai"]["durum"] == "tamam" and len(tas["surumler"]) == 1


def test_elle_yazilan_metin_varsa_yeniden_denenmez(kc):
    t = yeni_taslak(kc)
    ajan_bitir(kc, t, _kota_paketi(t, "2026-12-16 14:39"))
    f = _form(kc, t)
    kc.post(f"/kesit/{t}/islem", data=dict(f, islem="kaydet", baslik="Benim", aciklama="", etiketler="", kanca="",
                                            altyazi_0="merhaba", bas="3", bit="40.5", stil="B", efekt="sade",
                                            yerlesim="bulanik"), follow_redirects=False)
    import datetime as dt
    assert kesit.ai_yeniden(komixi_c.merkez(kc.ic), kesit.depo(kc.app),
                            simdi=dt.datetime(2026, 12, 17).timestamp()) == 0

@pytest.mark.parametrize("bitmis", [False, True])
@pytest.mark.parametrize("ilk", [["youtube"], ["youtube", "instagram"]])
def test_yukleme_cakisma(kc, bitmis, ilk):
    v = hepsini_yukle(kc, VERI, platformlar=ilk)
    if bitmis:
        bitir(kc, v["id"])
    anahtar = "taslak" if bitmis else "id"
    if len(ilk) == 2:
        assert baslat(kc, VERI, platformlar=["youtube"]).json()[anahtar] == v["id"]
    else:
        r = baslat(kc, VERI, platformlar=["youtube", "instagram"]).json()
        assert "Instagram" in r["mesaj"] and "yalnız" in r["mesaj"]
        assert baslat(kc, VERI, platformlar=["instagram"]).json()[anahtar] == r[anahtar]
        if bitmis:
            assert kesit.depo(kc.app).taslak(r["taslak"])["hedef"]["platformlar"] == ["instagram"]
            assert "yalnız" in kc.get(r["adres"]).text


def test_bozuk_taslak_digerlerini_engellemez(kc):
    iyi = yeni_taslak(kc)
    bozuk = "ab" * 16
    yol = kesit.depo(kc.app).kok / "taslak" / (bozuk + ".json")
    veri = json.dumps({"id": bozuk, "durum": "isleniyor", "is": None, "surumler": [], "olusturma": "x"})
    yol.write_text(veri)
    for adres in ("/kesit", "/kesit/" + iyi, "/api/kesit/" + iyi):
        assert kc.get(adres).status_code == 200
    for adres in ("/kesit/" + bozuk, "/api/kesit/" + bozuk):
        r = kc.get(adres)
        assert r.status_code == 404 and "eksik" in r.text
    assert yol.read_text() == veri


def test_bitirmeden_once_hedef_degisti(kc):
    a = hepsini_yukle(kc, VERI, platformlar=["youtube"])
    b = hepsini_yukle(kc, VERI, platformlar=["instagram"])
    ilk = bitir(kc, a["id"]).json()["taslak"]
    d = kesit.depo(kc.app)
    t = d.taslak(ilk)
    t["hedef"]["platformlar"].append("instagram")
    d.kaydet(t)
    assert bitir(kc, b["id"]).json()["taslak"] == ilk
    assert len(d.taslaklar()) == 1


def test_geciken_parca_bitmis_yuklemeyi_yeniden_acmaz(kc, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    d = kesit.depo(kc.app)
    v = hepsini_yukle(kc, VERI)
    bekle, devam = Event(), Event()
    disk = d._disk

    def geciktir(boyut):
        if boyut == PARCA:
            bekle.set()
            assert devam.wait(10)
        disk(boyut)

    monkeypatch.setattr(d, "_disk", geciktir)
    with ThreadPoolExecutor(1) as havuz:
        parca = VERI[:PARCA]
        sonuc = havuz.submit(d.parca_koy, v["id"], 0, parca, sha(parca))
        try:
            assert bekle.wait(10)
            ilk = d.tamamla(v["id"])
        finally:
            devam.set()
        assert sonuc.result()["taslak"] == ilk["taslak"]
    assert d.durum(v["id"])["taslak"] == ilk["taslak"]


def test_paralel_yuklemeler_ayni_hedefi_ayirmaz(kc):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    d = kesit.depo(kc.app)
    basla = Barrier(2)

    def yukle(hedef):
        basla.wait(timeout=10)
        return d.baslat("x.mp4", len(VERI), parmak(VERI), "ctrl-agame", hedef)["id"]

    with ThreadPoolExecutor(2) as havuz:
        a, b = havuz.map(yukle, [["youtube"], ["youtube", "instagram"]])
    assert baslat(kc, VERI, platformlar=["youtube"]).json()["id"] == a
    assert baslat(kc, VERI, platformlar=["instagram"]).json()["id"] == b


def test_ayni_saniyede_acilan_taslaklarda_en_yenisi_once_gelir(kc, monkeypatch):
    """Taslak sırası `olusturma` (saniye) ile kuruluyordu; aynı saniyede açılan iki taslak dosya adı (rastgele UUID)
    sırasına düşüyordu ve aynı hedef kümesinin ikinci isteği bazen eski taslağa gidiyordu (2026-12-16 yayın öncesi
    ölçüm: 6 koşuda 2 düşüş)."""
    monkeypatch.setattr(kesit, "_simdi", lambda: 1_797_000_000.0)
    for i in range(8):
        veri = VERI[:-1] + bytes([i])
        v = hepsini_yukle(kc, veri, platformlar=["instagram"])
        ilk = bitir(kc, v["id"]).json()["taslak"]
        yeni = baslat(kc, veri, platformlar=["youtube", "instagram"]).json()["taslak"]
        assert yeni != ilk
        assert baslat(kc, veri, platformlar=["instagram", "youtube"]).json()["taslak"] == yeni


def test_stil_secimi_adla_gelir_ve_bos_stil_kanal_varsayilanini_secili_gosterir(kc):
    """Taslakta stil boşsa video kanalın varsayılan stiliyle (stiller.json → B) basılır; sayfa ilk seçeneği (A)
    seçili gösterirse yalnız başlığı düzeltip yeniden işleyen sahibin kanca kartı sessizce başka stile döner."""
    t = yeni_taslak(kc)
    ajan_bitir(kc, t, _paket(t))
    assert kesit.depo(kc.app).taslak(t)["stil"] == ""
    s = kc.get(f"/kesit/{t}").text
    secim = re.search(r'<select name="stil">(.*?)</select>', s, re.S).group(1)
    # Boş stil "Varsayılan (<kanal varsayılanının adı>)" olarak seçili görünür; dokunmadan kayıt stili boş bırakır
    # (kanal varsayılanı değişirse taslak onu izler). Stiller harfle değil adla listelenir.
    assert re.search(r'<option value="" selected>Varsayılan \(Koyu etiket\)</option>', secim), secim
    assert re.findall(r"selected", secim) == ["selected"]
    assert ">A<" not in secim and ">B<" not in secim and "Sarı etiket" in secim
