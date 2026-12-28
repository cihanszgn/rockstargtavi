"""Faz C sunucu tarafı (panel/komixi_c.py): bilgisayar ajanı bağlantısı (Bearer + WebSocket), iş sırası (kira, yeniden
deneme, tekilleştirme, önbellek), medya yükleme (özet, kota, disk tabanı), kütüphane eşitleme, ekranlar, klip işlemleri,
paylaşım onayı ve stil düzenleme. Gerçek hesap, ağ ve gerçek bilgisayar yok; yazıcı geçici depoya yazar."""
import hashlib
import json
import pathlib
import re
import sys

import pytest

pytest.importorskip("starlette")
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from starlette.websockets import WebSocketDisconnect  # noqa: E402

from panel import dogrula, komixi_c  # noqa: E402
from test_panel_yazma import bas, giris, git, jeton, ortam  # noqa: E402,F401

ANAHTAR = "deneme-ajan-anahtari-" + "x" * 30
YETKI = {"Authorization": "Bearer " + ANAHTAR}


def imza_(kimlik):
    return hashlib.sha256(("i-" + kimlik).encode()).hexdigest()[:16]


def oge(kimlik, durum="bekliyor", **ek):
    o = {"kimlik": kimlik, "goreli": f"klipler/{kimlik}.mp4", "imza": imza_(kimlik), 'video_sha256': '0' * 64, "yayinci": "Eray", "oyun": "GTA V",
         "baslik": f"Başlık {kimlik}", "aciklama": "Açıklama", "etiketler": ["#Eray"], "sure_sn": 42.0,
         "boyut": [1080, 1920], "dikey": True, "juri_puani": 5.5, "durum": durum, "neden": "", "temiz": True,
         "temiz_neden": "", "temiz_uretilebilir": False, "yazi": {"metin": "Vay be", "stil": "B", "bas_sn": 0, "bit_sn": 3},
         "uretim": "2026-12-14T10:00:00Z", "surumler": [], "uyarilar": [], "medya": {}}
    o.update(ek)
    return o


def kutuphane(*ogeler):
    sayim = {}
    for o in ogeler:
        sayim[o["durum"]] = sayim.get(o["durum"], 0) + 1
    return {"ogeler": list(ogeler), "sayim": sayim, "paket_sayisi": len(ogeler), "olusturma": "2026-12-15T10:00:00Z"}


@pytest.fixture()
def kortam(tmp_path, monkeypatch, request):
    monkeypatch.setenv("KOMIXI_AJAN_OZET", hashlib.sha256(ANAHTAR.encode()).hexdigest())
    c, origin, klon = request.getfixturevalue("ortam")
    return c, origin, klon


def esitle(c, *ogeler):
    r = c.post("/ajan/kutuphane", content=json.dumps(kutuphane(*ogeler)), headers=YETKI)
    assert r.status_code == 200, r.text
    return r


def csrf_al(c, adres="/komixi/kutuphane"):
    return jeton(c.get(adres).text)


def test_card_says_second_judge_instead_of_approval(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge('kl1', durum_ad='İkinci hakemi bekliyor', onay_durumu='İkinci hakemi bekliyor'),
           oge('kl2', onay_durumu='Henüz onaylanmadı'))
    bir, iki = (re.search(r"<dt>Durum</dt><dd>(.*?)</dd>", c.get(f'/komixi/klip/{k}').text)[1] for k in ('kl1', 'kl2'))
    assert bir == 'İkinci hakemi bekliyor'
    assert 'Onay bekliyor' in iki and 'Henüz onaylanmadı' in iki


def test_detail_renders_next_publication_estimate_and_editor_links(kortam, monkeypatch):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge('kl1'))
    monkeypatch.setattr(komixi_c, 'sonraki_yayin', lambda *a: {'zaman': None, 'neden': 'Test yayın tahmini bekleniyor'})
    r = c.get('/komixi/klip/kl1')
    assert r.status_code == 200
    assert 'Test yayın tahmini bekleniyor' in r.text
    menu = c.get('/duzenleyiciler').text
    assert '/duzenleyiciler/font' in menu
    assert '/duzenleyiciler/tipografi' in menu


def rev_al(c, kimlik, ad):
    """Klip sayfasındaki formun gösterdiği sürüm (bayat form kaydı reddedilir, DA #8)."""
    m = re.search(rf'name="{ad}" value="([0-9a-f]+)"', c.get(f"/komixi/klip/{kimlik}").text)
    assert m, ad
    return m.group(1)


# ---------------------------------------------------------------- ajan yetkisi ve WebSocket
def test_ajan_uclari_anahtarsiz_reddedilir(kortam):
    c, _, _ = kortam
    assert c.post("/ajan/kutuphane", content="{}").status_code == 401
    assert c.post("/ajan/kutuphane", content="{}", headers={"Authorization": "Bearer yanlis"}).status_code == 401
    assert c.put("/ajan/medya/" + "0" * 64 + ".jpg", content=b"x").status_code == 401
    assert c.get("/ajan/medya-var?adlar=a").status_code == 401
    assert c.get("/ajan/stiller").status_code == 401
    with pytest.raises(WebSocketDisconnect) as e:
        with c.websocket_connect("/ajan/ws", headers={"Authorization": "Bearer yanlis"}) as ws:
            ws.receive_text()
    assert e.value.code == 4401


def test_ozet_yoksa_hicbir_anahtar_gecmez(tmp_path):
    m = komixi_c.Merkez(tmp_path, "")
    assert not m.anahtar_dogru("Bearer " + ANAHTAR)
    m = komixi_c.Merkez(tmp_path, "kisa")
    assert not m.anahtar_dogru("Bearer kisa")


def test_ws_merhaba_durum_is_al_bitir(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    j = csrf_al(c)
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "onizleme"}, follow_redirects=False)
    assert r.status_code == 303 and "is=" in r.headers["location"]
    with c.websocket_connect("/ajan/ws", headers=YETKI) as ws:
        ws.send_text(json.dumps({"t": "merhaba", "surum": "test", "calisan": []}))
        ws.send_text(json.dumps({"t": "durum", "veri": {"agir_is": "", "hafif_is": "", "disk_bos_gb": 120.5}}))
        ws.send_text(json.dumps({"t": "is_iste", "agir": True}))
        cevap = json.loads(ws.receive_text())
        while cevap.get("t") != "is":
            cevap = json.loads(ws.receive_text())
        assert cevap["is"]["tur"] == "onizleme" and cevap["is"]["veri"]["oge"] == "kl1"
        a = c.get("/api/komixi/ajan").json()
        assert a["ajan"]["acik"] is True and a["sira"]["calisiyor"] == 1
        ws.send_text(json.dumps({"t": "is_bitti", "id": cevap["is"]["id"], "jeton": cevap["is"]["jeton"], "sonuc": {"poster": "a" * 64 + ".jpg"}}))
        ws.send_text(json.dumps({"t": "is_iste", "agir": True}))
        bos = json.loads(ws.receive_text())
        while bos.get("t") != "is":
            bos = json.loads(ws.receive_text())
        assert bos["is"] is None
    assert c.get("/api/komixi/is/" + cevap["is"]["id"]).json()["durum"] == "tamam"
    assert c.get("/api/komixi/ajan").json()["ajan"]["acik"] is False      # bağlantı kapandı = kapalı



def test_ws_bekleme_bildirimi_klip_sayfasinda_ve_is_listesinde_gorunur(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": csrf_al(c), "islem": "onizleme"}, follow_redirects=False)
    assert r.status_code == 303
    with c.websocket_connect("/ajan/ws", headers=YETKI) as ws:
        ws.send_text(json.dumps({"t": "merhaba", "surum": "test", "calisan": []}))
        ws.send_text(json.dumps({"t": "is_iste", "agir": True}))
        cevap = json.loads(ws.receive_text())
        while cevap.get("t") != "is":
            cevap = json.loads(ws.receive_text())
        kimlik = cevap["is"]["id"]
        ws.send_text(json.dumps({"t": "durum", "veri": {"agir_is": "onizleme", "hafif_is": "", "calisan": [],
                                 "bekleme": [{"id": kimlik, "beri": 1765848720, "neden": "Günlük klip üretimi"}]}}))
        o = c.get("/api/komixi/is/" + kimlik).json()
        for _ in range(50):
            if o.get("bekleme"):
                break
            time.sleep(0.05)
            o = c.get("/api/komixi/is/" + kimlik).json()
        assert o["durum_ad"] == "Günlük klip üretimini bekliyor"
        sayfa = c.get("/komixi/klip/kl1").text
        assert "Günlük klip üretimi sürüyor; bu iş o bitince kendiliğinden başlayacak." in sayfa
        assert "günlük klip üretimini bekliyor" in sayfa
        assert "Günlük klip üretimi sürüyor" in c.get("/komixi/kutuphane").text

# ---------------------------------------------------------------- iş sırası (birim)
def test_kira_dolunca_is_siraya_doner_hata_sayilmaz(tmp_path, monkeypatch):
    an = [1000.0]
    monkeypatch.setattr(komixi_c, "_simdi", lambda: an[0])
    m = komixi_c.Merkez(tmp_path, "")
    i = m.is_ekle("yeniden_isle", {"oge": "kl1"})
    for deneme in range(1, 4):
        alinan = m.is_al(True)
        assert alinan["id"] == i["id"] and alinan["deneme"] == deneme
        an[0] += komixi_c.KIRA_SN[True] + 1                         # bilgisayar kapandı / uyudu
        m.kira_tara()
    assert m.is_bul(i["id"])["durum"] == "bekliyor"
    assert m.is_bul(i["id"]).get('hata_sayisi', 0) == 0
    assert m.is_al(True) is not None


def test_gunluk_uretimi_bekleyen_is_panelde_turkce_ve_saatle_gorunur(tmp_path):
    from datetime import datetime, timezone
    m = komixi_c.Merkez(tmp_path, "")
    i = m.is_ekle("yeniden_isle", {"oge": "kl1"})
    m.is_al(True)
    beri = int(datetime(2026, 12, 16, 1, 32, tzinfo=timezone.utc).timestamp())      # 04:32 Türkiye saati
    m.bekleme_guncelle([{"id": i["id"], "beri": beri, "neden": "Günlük klip üretimi"}, "bozuk", {"id": 5}])
    o = komixi_c._is_ozeti(m.is_bul(i["id"]))
    assert o["durum_ad"] == "Günlük klip üretimini bekliyor"
    assert "Günlük klip üretimi sürüyor" in o["bekleme"] and "04:32" in o["bekleme"]
    m.bekleme_guncelle([])                                                            # bekleme bitti: iş çalışıyor
    o = komixi_c._is_ozeti(m.is_bul(i["id"]))
    assert o["durum_ad"] == komixi_c.IS_DURUM["calisiyor"][0] and o["bekleme"] == ""

def test_ajan_yeniden_baslarsa_yarim_is_kira_beklemeden_doner(tmp_path):
    m = komixi_c.Merkez(tmp_path, "")
    i = m.is_ekle("temiz_uret", {"oge": "kl1"})
    m.is_al(True)
    m.yeniden_baglandi([])
    assert m.is_bul(i["id"])["durum"] == "bekliyor"
    j = m.is_ekle("onizleme", {"oge": "kl2"})
    al = m.is_al(True)
    m.is_al(True)
    m.yeniden_baglandi([f"{i['id']}.{al['jeton']}"])                                   # elinde olan iş kalır
    assert m.is_bul(i["id"])["durum"] == "calisiyor"


def test_durum_mesaji_suren_isin_kirasini_uzatir_uyanan_bilgisayar_isini_geri_alir(tmp_path, monkeypatch):
    an = [1000.0]
    monkeypatch.setattr(komixi_c, "_simdi", lambda: an[0])
    m = komixi_c.Merkez(tmp_path, "")
    i = m.is_ekle("temiz_uret", {"oge": "kl1"})
    al = m.is_al(True)
    ij = f"{i['id']}.{al['jeton']}"
    for _ in range(5):                                              # 5 x 15 dk: bilgisayar açık, iş sürüyor
        an[0] += komixi_c.KIRA_SN[True] - 60
        m.kira_uzat([ij])
        m.kira_tara()
    assert m.is_bul(i["id"])["durum"] == "calisiyor"
    an[0] += komixi_c.KIRA_SN[True] + 1                             # bilgisayar uyudu: kira doldu, iş sıraya döndü
    m.kira_tara()
    assert m.is_bul(i["id"])["durum"] == "bekliyor"
    m.yeniden_baglandi([ij])                                        # uyanınca iş hâlâ onda: ikinci kez başlamaz
    assert m.is_bul(i["id"])["durum"] == "calisiyor"
    assert m.is_al(True) is None
    assert m.is_bitti(i["id"], {"durum": "uretildi"}, jeton=al["jeton"])
    j = m.is_ekle("onizleme", {"oge": "kl2"})                       # hiç başlamamış iş başkasına yazılmaz
    m.yeniden_baglandi([f"{j['id']}.{al['jeton']}"])
    assert m.is_bul(j["id"])["durum"] == "bekliyor"


def test_baglanti_kopmadan_uyuyan_bilgisayarin_isi_durum_mesajiyla_geri_doner_iki_kez_calismaz(tmp_path, monkeypatch):
    an = [1000.0]
    monkeypatch.setattr(komixi_c, "_simdi", lambda: an[0])
    m = komixi_c.Merkez(tmp_path, "")
    i = m.is_ekle("temiz_uret", {"oge": "kl1"})
    al = m.is_al(True)
    ij = f"{i['id']}.{al['jeton']}"
    an[0] += 4 * 3600                                               # bekleme kipi: saat 4 saat ileri sıçradı
    assert m.is_al(False) is None                                   # hafif yuva sorarken kira taranır
    assert m.is_bul(i["id"])["durum"] == "bekliyor"
    m.kira_uzat([ij])                                               # bağlantı kopmadı: uyanınca ilk durum mesajı
    assert m.is_bul(i["id"])["durum"] == "calisiyor"
    assert m.is_al(True) is None                                    # aynı iş ikinci kez verilmez
    assert m.is_bitti(i["id"], {"durum": "uretildi"}, jeton=al["jeton"])
    assert m.is_bul(i["id"])["durum"] == "tamam"


def test_son_denemede_uykuya_dusen_is_hata_sayilmaz_uyaninca_geri_doner(tmp_path, monkeypatch):
    an = [1000.0]
    monkeypatch.setattr(komixi_c, "_simdi", lambda: an[0])
    m = komixi_c.Merkez(tmp_path, "")
    i = m.is_ekle("temiz_uret", {"oge": "kl1"})
    for _ in range(komixi_c.AZAMI_DENEME):
        al = m.is_al(True)
        an[0] += komixi_c.KIRA_SN[True] + 1
        m.kira_tara()
    assert m.is_bul(i["id"])["durum"] == "bekliyor"                 # uyku gerçek hata değildir
    m.yeniden_baglandi([f"{i['id']}.{al['jeton']}"])                # ama iş hâlâ bilgisayarda sürüyor
    assert m.is_bul(i["id"])["durum"] == "calisiyor"
    assert m.is_bul(i["id"])["hata"] == ""
    assert m.is_bitti(i["id"], {"durum": "uretildi"}, jeton=al["jeton"])
    # gerçek (kalıcı) hata uyanma bildirimiyle geri alınmaz
    j = m.is_ekle("onizleme", {"oge": "kl2"})
    alj = m.is_al(m.is_bul(j["id"])["agir"])
    assert m.is_hata(j["id"], "bozuk dosya", True, jeton=alj["jeton"])
    m.kira_uzat([f"{j['id']}.{alj['jeton']}"])
    m.yeniden_baglandi([f"{j['id']}.{alj['jeton']}"])
    assert m.is_bul(j["id"])["durum"] == "hata"


def test_ayni_is_iki_kez_sira_almaz_onbellek_medya_ister(tmp_path):
    m = komixi_c.Merkez(tmp_path, "")
    a = m.is_ekle("stil_kare", {"stil": {"kimlik": "A"}}, anahtar="stil_kare:x", onbellek=True)
    b = m.is_ekle("stil_kare", {"stil": {"kimlik": "A"}}, anahtar="stil_kare:x", onbellek=True)
    assert a["id"] == b["id"]
    al = m.is_al(False)
    png = b"\x89PNG deneme"
    ad = hashlib.sha256(png).hexdigest() + ".png"
    assert m.medya_kaydet(ad, png)[0] == 201
    m.is_bitti(a["id"], {"png": ad}, jeton=al["jeton"])
    assert m.is_bul(a["id"])["durum"] == "tamam"
    d = m.is_ekle("stil_kare", {"stil": {"kimlik": "A"}}, anahtar="stil_kare:x", onbellek=True)
    assert d["id"] == a["id"]                                       # medya duruyor: önbellekten
    (m.medya / ad).unlink()
    e = m.is_ekle("stil_kare", {"stil": {"kimlik": "A"}}, anahtar="stil_kare:x", onbellek=True)
    assert e["id"] != a["id"]                                       # medya gitmiş: yeniden üret


def test_stil_sonucu_medya_adi_tasimali(tmp_path):
    """(c) Bitti raporu PNG adı taşımıyorsa ya da PNG sunucuda yoksa iş 'tamam' sayılmaz; boş sonuç önbelleğe girmez."""
    m = komixi_c.Merkez(tmp_path, "")
    for sonuc in ({}, {"png": "yok.png"}, {"png": "a" * 64 + ".png"}):
        i = m.is_ekle("stil_kare", {"stil": {"kimlik": "A"}, "n": repr(sonuc)})
        al = m.is_al(False)
        m.is_bitti(i["id"], sonuc, jeton=al["jeton"])
        assert m.is_bul(i["id"])["durum"] == "hata", sonuc
    i = m.is_ekle("esitle", {})                                     # medyası olmayan iş türü etkilenmez
    al = m.is_al(False)
    m.is_bitti(i["id"], {"sayi": 3}, jeton=al["jeton"])
    assert m.is_bul(i["id"])["durum"] == "tamam"


def test_hatali_onizleme_her_acilista_yeniden_kurulmaz(tmp_path, monkeypatch):
    """(a) Sayfa açılışı önbellekli iş ister; bir saat içinde hata vermiş iş yeniden sıraya girmez, sonra girer."""
    m = komixi_c.Merkez(tmp_path, "")
    a = m.is_ekle("stil_kare", {"stil": {"kimlik": "A"}}, anahtar="stil_kare:h", onbellek=True)
    al = m.is_al(False)
    m.is_hata(a["id"], "yazı tipi yok", kalici=True, jeton=al["jeton"])
    for _ in range(5):
        assert m.is_ekle("stil_kare", {"stil": {"kimlik": "A"}}, anahtar="stil_kare:h", onbellek=True)["id"] == a["id"]
    assert len(m.isler()) == 1
    gercek = komixi_c._simdi
    monkeypatch.setattr(komixi_c, "_simdi", lambda: gercek() + komixi_c.HATA_BEKLE_SN + 5)
    assert m.is_ekle("stil_kare", {"stil": {"kimlik": "A"}}, anahtar="stil_kare:h", onbellek=True)["id"] != a["id"]


def test_eski_onizleme_silinmez_cope_tasinir(tmp_path):
    """(b) temizle() kalıcı silmez: kullanılmayan eski kopyayı cop/<gün>/ altına taşır, kullanılanı bırakır."""
    import os
    m = komixi_c.Merkez(tmp_path, "")
    eski, kullanilan = b"eski", b"kullanilan"
    ae, ak = (hashlib.sha256(x).hexdigest() + ".jpg" for x in (eski, kullanilan))
    m.medya_kaydet(ae, eski)
    m.medya_kaydet(ak, kullanilan)
    for ad in (ae, ak):
        os.utime(m.medya / ad, (1, 1))
    m.kutuphane_yaz({"ogeler": [{"kimlik": "kl1", "medya": {"poster": ak}}], "sayim": {}})
    assert m.temizle() == 1
    assert not (m.medya / ae).exists() and (m.medya / ak).exists()
    tasinan = list((tmp_path / "cop").rglob(ae))
    assert len(tasinan) == 1 and tasinan[0].read_bytes() == eski
    assert m.kullanim()["cop"] == len(eski)


def test_hafif_ve_agir_ayri_sira_paylasim_hazirlama_one_gecer(tmp_path):
    m = komixi_c.Merkez(tmp_path, "")
    m.is_ekle("temiz_uret", {"oge": "kl1"})
    p = m.is_ekle("paylas_hazirla", {"oge": "kl2", "komut": "c" * 32})
    m.is_ekle("yazi_onizle", {"oge": "kl3"})
    assert m.is_al(True)["id"] == p["id"]
    assert m.is_al(False)["tur"] == "yazi_onizle"
    with pytest.raises(ValueError):
        m.is_ekle("rm_rf", {})


# ---------------------------------------------------------------- medya
def test_medya_ozet_kota_disk_tabani(kortam, monkeypatch):
    c, _, _ = kortam
    veri = b"jpeg-govde"
    ad = hashlib.sha256(veri).hexdigest() + ".jpg"
    assert c.put("/ajan/medya/" + "0" * 64 + ".jpg", content=veri, headers=YETKI).status_code == 400   # yarım/bozuk
    assert c.put("/ajan/medya/../../x.jpg", content=veri, headers=YETKI).status_code in (400, 404)
    assert c.put("/ajan/medya/" + ad, content=veri, headers=YETKI).status_code == 201
    assert c.put("/ajan/medya/" + ad, content=veri, headers=YETKI).status_code == 200                  # tekrar: zaten var
    assert c.get("/ajan/medya-var?adlar=" + ad + ",yok", headers=YETKI).json()["var"] == [ad]
    v2 = b"ikinci"
    monkeypatch.setattr(komixi_c, "KOTA", len(veri) + 2)
    assert c.put("/ajan/medya/" + hashlib.sha256(v2).hexdigest() + ".jpg", content=v2, headers=YETKI).status_code == 507
    monkeypatch.setattr(komixi_c, "KOTA", 10 ** 12)
    monkeypatch.setattr(komixi_c, "DISK_TABAN", 10 ** 15)
    assert c.put("/ajan/medya/" + hashlib.sha256(v2).hexdigest() + ".jpg", content=v2, headers=YETKI).status_code == 507


def test_medya_giris_ister_degismez_onbellek_ve_aralik(kortam):
    c, _, _ = kortam
    veri = bytes(range(256)) * 8
    ad = hashlib.sha256(veri).hexdigest() + ".mp4"
    c.put("/ajan/medya/" + ad, content=veri, headers=YETKI)
    r = c.get("/komixi/medya/" + ad, follow_redirects=False)
    assert r.status_code in (303, 401)
    giris(c)
    r = c.get("/komixi/medya/" + ad)
    assert r.status_code == 200 and r.content == veri
    assert "immutable" in r.headers["cache-control"] and r.headers["content-type"].startswith("video/mp4")
    r = c.get("/komixi/medya/" + ad, headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100
    assert c.get("/komixi/medya/" + "f" * 64 + ".mp4").status_code == 404


# ---------------------------------------------------------------- kütüphane ve ekranlar
def test_kutuphane_esitleme_ve_sayim_api(kortam):
    c, _, _ = kortam
    assert c.post("/ajan/kutuphane", content=json.dumps({"ogeler": [{"kimlik": "../x"}], "sayim": {}}),
                  headers=YETKI).status_code == 400
    assert c.post("/ajan/kutuphane", content="yok", headers=YETKI).status_code == 400
    esitle(c, oge("kl1"), oge("kl2", "yayinda", youtube_url="https://youtube.com/shorts/x"), oge("kl3", "elendi", neden="Jüri: zayıf"))
    assert c.get("/api/komixi/kutuphane").status_code == 401
    giris(c)
    a = c.get("/api/komixi/kutuphane").json()
    assert a["sayi"] == 3 and a["sayim"] == {"bekliyor": 1, "yayinda": 1, "elendi": 1} and a["pc_sayim"] == a["sayim"]


def test_ekranlar_aciliyor_ve_suzgec(kortam):
    c, _, _ = kortam
    assert c.get("/komixi/kutuphane", follow_redirects=False).status_code == 303
    giris(c)
    r = c.get("/komixi/kutuphane")
    assert r.status_code == 200 and "Bilgisayar" in r.text                       # kütüphane yokken boş durum
    esitle(c, oge("kl1"), oge("kl2", "elendi", neden="Jüri: konu belirsiz", temiz=False,
                             temiz_neden="Kaynak yayın silinmiş."), oge("kl3", "yayinda"))
    assert c.get("/komixi?bolum=klipler", follow_redirects=False).headers["location"] == "/komixi/kutuphane"
    r = c.get("/komixi/kutuphane")
    assert r.status_code == 200 and "Başlık kl1" in r.text and "Başlık kl2" in r.text and "{{" not in r.text
    assert "Jüri: konu belirsiz" in r.text and "Yalnız yazılı sürüm var" in r.text
    r = c.get("/komixi/kutuphane?durum=elendi")
    assert "Başlık kl2" in r.text and "Başlık kl1" not in r.text
    r = c.get("/komixi/kutuphane?ara=kl3")
    assert "Başlık kl3" in r.text and "Başlık kl1" not in r.text
    for adres in ("/komixi/klip/kl1", "/komixi/klip/kl2", "/komixi/klip/kl3", "/komixi/stiller", "/komixi"):
        r = c.get(adres)
        assert r.status_code == 200, adres
        assert "{{" not in r.text and "style=" not in r.text, adres                # CSP: satır içi stil yok
    assert "Kurtar" in c.get("/komixi/klip/kl2").text
    assert "değiştirilemez" in c.get("/komixi/klip/kl3").text                      # yayındaki klip kilitli
    assert c.get("/komixi/klip/yok-boyle").status_code == 404
    assert c.get("/komixi/klip/..%2Fetc").status_code == 404


# ---------------------------------------------------------------- klip işlemleri
def test_klip_islemleri_csrf_ve_dogrulama(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1"), oge("kl2", temiz=False, temiz_uretilebilir=True))
    assert c.post("/komixi/klip/kl1/islem", data={"islem": "kaldir"}).status_code == 403
    j = csrf_al(c)
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "metin", "baslik": "", "aciklama": "",
                                              "metin_rev": rev_al(c, "kl1", "metin_rev")})
    assert r.status_code == 400 and "Başlık 1–100" in r.text
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "yazi_onizle", "metin": "Türkçe ŞĞÜİÖÇ", "stil": "Z",
                                              "yazi_renk": "kırmızı"})
    assert r.status_code == 400
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "yeniden_isle", "metin": "İyi oyun", "stil": "A",
                                              "yazi_rev": rev_al(c, "kl1", "yazi_rev")}, follow_redirects=False)
    assert r.status_code == 303
    isler = c.get("/api/komixi/ajan").json()["isler"]
    assert isler[0]["tur"] == "yeniden_isle"
    r = c.post("/komixi/klip/kl2/islem", data={"csrf": j, "islem": "yazi_onizle", "metin": "x"}, follow_redirects=False)
    assert "yaz%C4%B1s%C4%B1z" in r.headers["location"].lower() or "uyari" in r.headers["location"]
    c.post("/komixi/klip/kl2/islem", data={"csrf": j, "islem": "temiz_uret"})
    c.post("/komixi/klip/kl2/islem", data={"csrf": j, "islem": "temiz_uret"})
    assert sum(1 for i in c.get("/api/komixi/ajan").json()["isler"] if i["tur"] == "temiz_uret") == 1   # tek iş
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "kaldir"}, follow_redirects=False)
    assert r.status_code == 303
    bekleyen = [i for i in c.get("/api/komixi/ajan").json()["isler"] if i["tur"] == "kaldir"]
    assert bekleyen and c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "iptal", "is": bekleyen[0]["id"]},
                               follow_redirects=False).status_code == 303
    assert c.get("/api/komixi/is/" + bekleyen[0]["id"]).json()["durum"] == "iptal"


def test_metin_ve_isaret_isleri_duzenleme_imzasini_tasir(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1", duz_imza="d-kl1"))
    j = csrf_al(c)
    c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "metin", "baslik": "Yeni 🎮 ĞÜŞİÖÇ", "aciklama": "x",
                                           "metin_rev": rev_al(c, "kl1", "metin_rev")})
    c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "yeniden_isle", "metin": "İyi oyun", "stil": "A",
                                           "yazi_rev": rev_al(c, "kl1", "yazi_rev")})
    c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "kaldir"})
    app = c.app
    while not hasattr(app, "state"):                                       # güvenlik ara katmanının içindeki uygulama
        app = app.app
    isler = {i["tur"]: i for i in komixi_c.merkez(app)._isler}
    assert isler["metin_kaydet"]["veri"]["duz_imza"] == "d-kl1" and isler["metin_kaydet"]["veri"]["imza"] == imza_("kl1")
    assert isler["metin_kaydet"]["veri"]["baslik"] == "Yeni 🎮 ĞÜŞİÖÇ"
    assert isler["kaldir"]["veri"]["duz_imza"] == "d-kl1"
    assert "duz_imza" not in isler["yeniden_isle"]["veri"]                 # videoyu değiştiren iş tam imzayla denetlenir


def test_yayindaki_klip_degistirilemez_ve_paylasilamaz(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1", "yayinda"), oge("kl2", boyut=[1920, 1080], dikey=False), oge("kl3", sure_sn=200.0))
    j = csrf_al(c)
    c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "metin", "baslik": "Yeni"})
    assert not [i for i in c.get("/api/komixi/ajan").json()["isler"] if i["tur"] == "metin_kaydet"]
    for k in ("kl1", "kl2", "kl3"):
        r = c.post(f"/komixi/klip/{k}/paylas", data={"csrf": j, "kip": "paylas"}, follow_redirects=False)
        assert r.status_code == 303, k                                    # onay sayfası yok, geri yönlendirme


def test_paylas_onayi_tek_komut_ve_hazirlama_isi(kortam):
    c, origin, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    j = csrf_al(c)
    r = c.post("/komixi/klip/kl1/paylas", data={"csrf": j, "kip": "paylas"})
    assert r.status_code == 200 and "herkese açık" in r.text
    once = bas(origin)
    r2 = c.post("/onay", data={"csrf": j, "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    assert r2.status_code == 303
    assert bas(origin) != once
    komutlar = json.loads(git(origin, "show", f"main:{dogrula.KOMUT}"))
    liste = komutlar.get("komutlar") if isinstance(komutlar, dict) else komutlar
    pk = [k for k in liste if k.get("tur") == "komixi_paylas" and k.get("oge") == "kl1"]
    assert len(pk) == 1 and pk[0]["kip"] == "paylas" and pk[0]["ad"] == "youtube"
    # onaylanan sürüm donar: önizlemede gösterilen video imzası + başlık/açıklama/etiket özeti
    beklenen = komixi_c.metin_ozeti({"baslik": "Başlık kl1", "aciklama": "Açıklama", "etiketler": ["#Eray"]})
    assert (pk[0]["imza"], pk[0]["metin_ozeti"]) == (imza_("kl1"), beklenen)
    hazirla = [i for i in c.get("/api/komixi/ajan").json()["isler"] if i["tur"] == "paylas_hazirla"]
    assert len(hazirla) == 1
    app = c.app
    while not hasattr(app, "state"):
        app = app.app
    veri = next(i for i in komixi_c.merkez(app)._isler if i["tur"] == "paylas_hazirla")["veri"]
    assert (veri["imza"], veri["metin_ozeti"], veri["komut"]) == (imza_("kl1"), beklenen, pk[0]["id"])
    # aynı onay jetonu ikinci kez: ikinci komut yok
    c.post("/onay", data={"csrf": j, "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    # aynı klip için yeni paylaşım: bekleyen komut varken onay sayfası açılmaz
    r3 = c.post("/komixi/klip/kl1/paylas", data={"csrf": j, "kip": "simdi"}, follow_redirects=False)
    assert r3.status_code == 303
    komutlar = json.loads(git(origin, "show", f"main:{dogrula.KOMUT}"))
    liste = komutlar.get("komutlar") if isinstance(komutlar, dict) else komutlar
    assert len([k for k in liste if k.get("tur") == "komixi_paylas"]) == 1
    assert "Paylaşım komutu bekliyor" in c.get("/komixi/klip/kl1").text


def test_onizlemeden_sonra_degisen_klip_paylasilmaz(kortam):
    c, origin, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    j = csrf_al(c)
    r = c.post("/komixi/klip/kl1/paylas", data={"csrf": j, "kip": "paylas"})
    assert r.status_code == 200 and "Başlık kl1" in r.text and "#Eray" in r.text   # gönderilecek yazı önizlemede
    esitle(c, oge("kl1", baslik="Başka başlık"))                         # bu arada başlık değişti
    once = bas(origin)
    r2 = c.post("/onay", data={"csrf": j, "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    assert r2.status_code == 303 and "uyari=" in r2.headers["location"]
    assert bas(origin) == once
    assert not [i for i in c.get("/api/komixi/ajan").json()["isler"] if i["tur"] == "paylas_hazirla"]
    r = c.post("/komixi/klip/kl1/paylas", data={"csrf": j, "kip": "paylas"})
    esitle(c, oge("kl1", baslik="Başka başlık", imza="f" * 16))         # video yeniden basıldı
    r2 = c.post("/onay", data={"csrf": j, "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    assert "uyari=" in r2.headers["location"] and bas(origin) == once


def test_zamanla_sinirlari(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    j = csrf_al(c)
    for zaman in ("", "2020-01-01T10:00", "2099-01-01T10:00"):
        r = c.post("/komixi/klip/kl1/paylas", data={"csrf": j, "kip": "zamanla", "zaman": zaman}, follow_redirects=False)
        assert r.status_code == 303, zaman


# ---------------------------------------------------------------- stiller
def test_stil_duzenleme_onay_surum_artar_ve_hatali_renk_reddedilir(kortam):
    c, origin, _ = kortam
    giris(c)
    r = c.get("/komixi/stiller?duzenle=A")
    assert r.status_code == 200 and 'data-canli-onizleme="A"' in r.text and "SIL Open Font License" in r.text
    j = jeton(r.text)
    eski = json.loads(git(origin, "show", f"main:{dogrula.STIL}"))
    a = next(s for s in eski["stiller"] if s["kimlik"] == "A")["aciklama"]
    form = {"csrf": j, "kimlik": "A", "islem": "duzenle", "ad": "Sarı etiket 2", "yazi_tipi": a["yazi_tipi"],
            "kutu": "dolu", "kutu_golge": "1", "yazi_renk": "#112233", "kutu_renk": a["kutu_renk"],
            "vurgu_renk": "", "cerceve_renk": "", "kutu_opaklik": "255", "kontur": "2", "golge": "0"}
    bozuk = dict(form, yazi_renk="sarı", kontur="99")
    r = c.post("/komixi/stiller/islem", data=bozuk)
    assert r.status_code == 400 and "#RRGGBB" in r.text
    r = c.post("/komixi/stiller/islem", data=form)
    assert r.status_code == 200
    r2 = c.post("/onay", data={"csrf": j, "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    assert r2.status_code == 303
    yeni = json.loads(git(origin, "show", f"main:{dogrula.STIL}"))
    assert yeni["surum"] == eski["surum"] + 1
    ya = next(s for s in yeni["stiller"] if s["kimlik"] == "A")
    assert ya["ad"] == "Sarı etiket 2" and ya["aciklama"]["yazi_renk"] == "#112233" and ya["aciklama"]["kontur"] == 2


def test_stil_kopyala_ve_canli_kare_api(kortam):
    c, origin, _ = kortam
    giris(c)
    j = csrf_al(c, "/komixi/stiller")
    r = c.post("/komixi/stiller/islem", data={"csrf": j, "kimlik": "B", "islem": "kopyala"})
    assert r.status_code == 200
    c.post("/onay", data={"csrf": j, "jeton": jeton(r.text, "jeton")})
    yeni = json.loads(git(origin, "show", f"main:{dogrula.STIL}"))
    assert any(s["kimlik"] == "B2" and s["ad"].endswith("(kopya)") for s in yeni["stiller"])
    assert c.post("/api/komixi/kare", json={"kimlik": "A"}).status_code == 403          # CSRF başlığı yok
    b = next(s for s in yeni["stiller"] if s["kimlik"] == "A")["aciklama"]
    veri = {"kimlik": "A", "ad": "Deneme", "yazi_tipi": b["yazi_tipi"], "kutu": "dolu", "yazi_renk": "#FFFFFF",
            "kutu_renk": "#000000", "vurgu_renk": "", "cerceve_renk": "", "kutu_opaklik": "200", "kontur": "3", "golge": "2"}
    r = c.post("/api/komixi/kare", json=veri, headers={"x-csrf-token": j})
    assert r.status_code == 200 and r.json()["is"]["tur"] == "stil_kare" and r.json()["pc_acik"] is False
    r2 = c.post("/api/komixi/kare", json=veri, headers={"x-csrf-token": j})
    assert r2.json()["is"]["id"] == r.json()["is"]["id"]                                  # aynı stil: tek iş
    assert c.post("/api/komixi/kare", json=dict(veri, kontur="x"), headers={"x-csrf-token": j}).status_code == 400


def test_sablonlarda_satir_ici_stil_ve_betik_yok():
    for p in (ROOT / "panel" / "templates").glob("komixi*.html"):
        metin = p.read_text(encoding="utf-8")
        assert not re.search(r"\sstyle=|<script(?![^>]*\ssrc=)|\son(click|load|error|submit|input|change|focus|blur|mouse[a-z]*)=", metin), p.name


def test_stiller_sayfasi_her_acilista_yeni_is_kurmaz(kortam, tmp_path):
    """(a) Stil sayfası her açılışta yeni önizleme işi kurmaz: stil başına tek bekleyen iş."""
    c, _, klon = kortam
    giris(c)
    for _ in range(4):
        assert c.get("/komixi/stiller").status_code == 200
    stil_sayisi = len(json.loads((pathlib.Path(klon) / dogrula.STIL).read_text(encoding="utf-8"))["stiller"])
    isler = json.loads((tmp_path / "veri" / "komixi" / "isler.json").read_text(encoding="utf-8"))["isler"]
    assert stil_sayisi >= 1 and len([i for i in isler if i["tur"] == "stil_kare"]) == stil_sayisi


def test_ajan_stil_belgesini_alir(kortam):
    c, _, klon = kortam
    r = c.get("/ajan/stiller", headers=YETKI)
    assert r.status_code == 200
    b = r.json()
    assert isinstance(b["stiller"], list) and b["stiller"], b
    assert all("kimlik" in s for s in b["stiller"])


# ---------------------------------------------------------------- kira jetonu (DA #7)
def test_eski_deneme_yeni_denemeyi_bitiremez_jeton_sart(tmp_path, monkeypatch):
    an = [1000.0]
    monkeypatch.setattr(komixi_c, "_simdi", lambda: an[0])
    m = komixi_c.Merkez(tmp_path, "")
    i = m.is_ekle("yeniden_isle", {"oge": "kl1"})
    eski = m.is_al(True)
    an[0] += komixi_c.KIRA_SN[True] + 1                             # ilk deneme uyudu, kira doldu
    m.kira_tara()
    yeni = m.is_al(True)
    assert yeni["id"] == eski["id"] and yeni["jeton"] != eski["jeton"]
    assert not m.is_bitti(i["id"], {"durum": "uretildi"}, jeton=eski["jeton"])
    assert not m.is_hata(i["id"], "eski hata", False, jeton=eski["jeton"])
    assert not m.is_bitti(i["id"], {"durum": "uretildi"}, jeton="")
    assert m.is_bul(i["id"])["durum"] == "calisiyor"
    kira = m.is_bul(i["id"])["kira"]
    an[0] += 60
    m.kira_uzat([f"{i['id']}.{eski['jeton']}"])                    # eski deneme kirayı uzatamaz
    assert m.is_bul(i["id"])["kira"] == kira
    m.kira_uzat([f"{i['id']}.{yeni['jeton']}"])
    assert m.is_bul(i["id"])["kira"] > kira
    assert m.is_bitti(i["id"], {"durum": "uretildi"}, jeton=yeni["jeton"])
    assert m.is_bul(i["id"])["durum"] == "tamam"


def test_yeniden_baglanan_eski_deneme_isi_geri_alamaz(tmp_path, monkeypatch):
    an = [1000.0]
    monkeypatch.setattr(komixi_c, "_simdi", lambda: an[0])
    m = komixi_c.Merkez(tmp_path, "")
    i = m.is_ekle("temiz_uret", {"oge": "kl1"})
    eski = m.is_al(True)
    an[0] += komixi_c.KIRA_SN[True] + 1
    m.kira_tara()
    m.yeniden_baglandi([i["id"]])                                   # jetonsuz bildirim: iş geri yazılmaz
    assert m.is_bul(i["id"])["durum"] == "bekliyor"
    m.yeniden_baglandi([f"{i['id']}.{'0' * 16}"])                  # yanlış jeton
    assert m.is_bul(i["id"])["durum"] == "bekliyor"
    m.yeniden_baglandi([f"{i['id']}.{eski['jeton']}"])             # aynı deneme uyandı: iş ona döner
    assert m.is_bul(i["id"])["durum"] == "calisiyor"


# ---------------------------------------------------------------- paylaşım sonucu ve iptal (DA #4, #5)
def _pay_ortam(tmp_path, komutlar, sonuclar):
    import types
    (tmp_path / "sosyal").mkdir(exist_ok=True)
    (tmp_path / dogrula.KOMUT).write_text(json.dumps({"surum": 1, "komutlar": komutlar}), encoding="utf-8")
    (tmp_path / dogrula.SONUC).write_text(json.dumps({"surum": 1, "sonuclar": sonuclar}), encoding="utf-8")
    return types.SimpleNamespace(kok=tmp_path, komixi=None)


def _pkomut(kid, oge_="kl1", tur="komixi_paylas", **ek):
    from datetime import datetime, timedelta, timezone
    an = datetime.now(timezone.utc)
    k = {"id": kid, "tur": tur, "oge": oge_, "dil": "tr", "ad": "youtube", "olusturma": dogrula.iso(an - timedelta(minutes=5)),
         "son": dogrula.iso(an + timedelta(days=2)), "kim": "cio"}
    if tur == "komixi_paylas":
        k.update(kip="paylas", imza="0" * 16, metin_ozeti="0" * 64)
    k.update(ek)
    return k


def test_paylasim_sonucu_nedeni_ve_sonraki_adimi_gosterir(tmp_path):
    neden = "Başlık/açıklama onaylanan sürümden farklı; paylaşılmadı."
    for durum, sonraki in (("atlandi", "hedef hesabı kontrol"), ("gonderilmedi", "yeniden Paylaş"), ("hata", "hesapları kontrol"), ("suresi_doldu", "bilgisayar açıkken"),
                           ("tamam", "YouTube"), ("iptal", "yeniden Paylaş")):
        p = _pay_ortam(tmp_path, [_pkomut("a" * 32)], {"a" * 32: {"durum": durum, "ayrinti": neden, "zaman": "z"}})
        pay = komixi_c.paylasim_durumu(p, "kl1")
        assert pay["bitti"] is True, durum
        assert pay["mesaj"] == neden, durum          # iş akışı 'ayrinti' yazar; boş görünmemeli
        assert sonraki in pay["sonraki"], (durum, pay["sonraki"])
        assert pay["baslik"], durum


def test_iptal_istenen_paylasim_ve_gec_kalan_iptal(tmp_path):
    A, B = "a" * 32, "b" * 32
    p = _pay_ortam(tmp_path, [_pkomut(A), _pkomut(B, tur="komixi_iptal", hedef=A)], {})
    pay = komixi_c.paylasim_durumu(p, "kl1")
    assert pay["durum"] == "iptal_istendi" and pay["bitti"] is False and "İptal istendi" in pay["baslik"]
    p = _pay_ortam(tmp_path, [_pkomut(A), _pkomut(B, tur="komixi_iptal", hedef=A)],
                   {A: {"durum": "tamam", "ayrinti": "Paylaşıldı: x", "zaman": "z"},
                    B: {"durum": "atlandi", "ayrinti": "İptal geç kaldı: klip zaten paylaşılmıştı.", "zaman": "z"}})
    pay = komixi_c.paylasim_durumu(p, "kl1")
    assert "geç kaldı" in pay["baslik"] and pay["bitti"] is True


def test_klip_sayfasi_sonuc_nedenini_gosterir(kortam, monkeypatch):
    from panel import yazma
    c, origin, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    j = csrf_al(c)
    r = c.post("/komixi/klip/kl1/paylas", data={"csrf": j, "kip": "paylas"})
    c.post("/onay", data={"csrf": j, "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    kid = next(k["id"] for k in json.loads(git(origin, "show", f"main:{dogrula.KOMUT}"))["komutlar"])
    monkeypatch.setattr(yazma, "komut_sonuclari", lambda p: {kid: {"durum": "atlandi", "zaman": "z",
                                                                   "ayrinti": "Klip onaydan sonra değişti; paylaşılmadı."}})
    t = c.get("/komixi/klip/kl1").text
    assert "Klip onaydan sonra değişti; paylaşılmadı." in t and "hedef hesabı kontrol" in t


def test_paylasim_iptal_komutu_ve_hazirlik_isi_iptal(kortam):
    c, origin, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    j = csrf_al(c)
    r = c.post("/komixi/klip/kl1/paylas", data={"csrf": j, "kip": "paylas"})
    c.post("/onay", data={"csrf": j, "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    sayfa = c.get("/komixi/klip/kl1").text
    assert "Paylaşımı iptal et" in sayfa and 'action="/komixi/klip/kl1/paylasim_iptal"' in sayfa
    hedef = next(k["id"] for k in json.loads(git(origin, "show", f"main:{dogrula.KOMUT}"))["komutlar"])
    r2 = c.post("/komixi/klip/kl1/paylasim_iptal", data={"csrf": j}, follow_redirects=False)
    assert r2.status_code == 303
    liste = json.loads(git(origin, "show", f"main:{dogrula.KOMUT}"))["komutlar"]
    ip = [k for k in liste if k.get("tur") == "komixi_iptal"]
    assert len(ip) == 1 and ip[0]["hedef"] == hedef and ip[0]["oge"] == "kl1"
    hazirla = [i for i in c.get("/api/komixi/ajan").json()["isler"] if i["tur"] == "paylas_hazirla"]
    assert [i["durum"] for i in hazirla] == ["iptal"], "bekleyen hazırlık işi de iptal edilir"
    sayfa = c.get("/komixi/klip/kl1").text
    assert "İptal istendi" in sayfa and "Paylaşımı iptal et" not in sayfa
    # ikinci iptal: yeni komut yazılmaz
    c.post("/komixi/klip/kl1/paylasim_iptal", data={"csrf": j}, follow_redirects=False)
    liste = json.loads(git(origin, "show", f"main:{dogrula.KOMUT}"))["komutlar"]
    assert len([k for k in liste if k.get("tur") == "komixi_iptal"]) == 1


def test_paylasim_iptal_girissiz_401_csrfsiz_403(kortam):
    c, origin, _ = kortam
    assert c.post("/komixi/klip/kl1/paylasim_iptal", data={}, follow_redirects=False).status_code == 401
    giris(c)
    esitle(c, oge("kl1"))
    assert c.post("/komixi/klip/kl1/paylasim_iptal", data={"csrf": "yanlis"}, follow_redirects=False).status_code == 403


# ---------------------------------------------------------------- komut + hazırlık işi uzlaştırması (DA #10)
def test_hazirlik_isi_olmayan_komut_uzlastirilir_reddedilen_komutun_isi_iptal(tmp_path):
    import types
    m = komixi_c.Merkez(tmp_path / "km", "")
    m.oge = lambda k: oge(k) if k in ("kl1", "kl2") else None
    A, B, C, D = "a" * 32, "b" * 32, "c" * 32, "d" * 32
    p = _pay_ortam(tmp_path, [_pkomut(A), _pkomut(B, oge_="kl2"), _pkomut(C, oge_="kl2", tur="komixi_iptal", hedef=B),
                              _pkomut(D, oge_="kl1")], {D: {"durum": "tamam", "zaman": "z"}})
    red = {"e" * 32: {"durum": "red"}}
    p.komixi, p.yazici = m, types.SimpleNamespace(sonuc=lambda k: red.get(k))
    # A: panel komutu yazıp çöktü, hazırlık işi yok -> açılır. B: iptal edilmiş, D: sonuçlanmış -> açılmaz.
    s = komixi_c.hazirliklari_uzlastir(p)
    isler = [i for i in m.isler(adet=100) if i["tur"] == "paylas_hazirla"]
    assert [i["veri"]["komut"] for i in isler] == [A] and s["eklenen"] == 1
    v = isler[0]["veri"]
    assert (v["oge"], v["imza"], v["metin_ozeti"], v["goreli"]) == ("kl1", "0" * 16, "0" * 64, "klipler/kl1.mp4")
    assert komixi_c.hazirliklari_uzlastir(p)["eklenen"] == 0, "ikinci tur kopya açmaz"
    # yazıcının reddettiği komutun (kuyrukta yok) bekleyen hazırlık işi iptal edilir; sonucu bilinmeyen dokunulmaz
    i1 = m.is_ekle("paylas_hazirla", {"oge": "kl2", "komut": "e" * 32}, "cio", anahtar="paylas_hazirla:" + "e" * 32)
    i2 = m.is_ekle("paylas_hazirla", {"oge": "kl2", "komut": "f" * 32}, "cio", anahtar="paylas_hazirla:" + "f" * 32)
    assert komixi_c.hazirliklari_uzlastir(p)["iptal"] == 1
    assert (m.is_bul(i1["id"])["durum"], m.is_bul(i2["id"])["durum"]) == ("iptal", "bekliyor")


def test_onay_sonrasi_is_acilmadan_cokse_bile_is_uzlasir(kortam, monkeypatch):
    c, origin, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    j = csrf_al(c)
    r = c.post("/komixi/klip/kl1/paylas", data={"csrf": j, "kip": "paylas"})
    monkeypatch.setattr(komixi_c, "paylasim_onaylandi", lambda *a, **k: None)   # komut yazıldı, iş açılmadan "çöktü"
    c.post("/onay", data={"csrf": j, "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    app = c.app
    while not hasattr(app, "state"):
        app = app.app
    p = app.state.panel
    assert not [i for i in p.komixi.isler(adet=100) if i["tur"] == "paylas_hazirla"]
    komixi_c.hazirliklari_uzlastir(p)
    kid = json.loads(git(origin, "show", f"main:{dogrula.KOMUT}"))["komutlar"][0]["id"]
    assert [i["veri"]["komut"] for i in p.komixi.isler(adet=100) if i["tur"] == "paylas_hazirla"] == [kid]


def test_panel_arka_plani_uzlastirmayi_cagirir(monkeypatch):
    from panel import app as A
    import inspect
    kaynak = inspect.getsource(A.Panel.baslat)
    assert kaynak.count("self.hazirlik_uzlastir()") == 2, "açılış (gh_dongu ilk tur) ve her depo turu"
    cagri = []
    monkeypatch.setattr(komixi_c, "hazirliklari_uzlastir", lambda p: cagri.append(p) or 1 / 0)
    sahte = type("P", (), {})()
    A.Panel.hazirlik_uzlastir(sahte)   # hata paneli düşürmez
    assert cagri == [sahte]


# ---------------------------------------------------------------- bayat form kaydı (DA #8)
def _metin_isleri(c):
    return [i for i in c.get("/api/komixi/ajan").json()["isler"] if i["tur"] == "metin_kaydet"]


def test_bayat_metin_formu_eskiyi_yazmaz_karsilastirma_ve_yazilan_korunur(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    j = csrf_al(c)
    eski_rev = rev_al(c, "kl1", "metin_rev")                    # telefon sayfayı açtı
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "metin", "baslik": "Bilgisayardan başlık",
                                              "aciklama": "A", "metin_rev": eski_rev}, follow_redirects=False)
    assert r.status_code == 303 and len(_metin_isleri(c)) == 1    # bilgisayardan kaydedildi (iş sırada)
    sayfa = c.get("/komixi/klip/kl1").text
    assert 'value="Bilgisayardan başlık"' in sayfa, "sırada bekleyen metin formda görünür"
    # telefon eski sayfadan kaydediyor: reddedilir, iki metin yan yana, yazdığı formda durur
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "metin", "baslik": "Telefondan başlık",
                                              "aciklama": "B", "etiketler": "#x", "metin_rev": eski_rev})
    assert r.status_code == 409
    assert "sen sayfayı açtıktan sonra değişti" in r.text
    assert "Bilgisayardan başlık" in r.text and 'value="Telefondan başlık"' in r.text
    assert len(_metin_isleri(c)) == 1, "bayat form iş açmaz"
    # kullanıcı karşılaştırmayı görüp yine de kaydederse (sayfadaki yeni sürümle) kabul edilir
    yeni_rev = re.search(r'name="metin_rev" value="([0-9a-f]+)"', r.text).group(1)
    assert yeni_rev != eski_rev
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "metin", "baslik": "Telefondan başlık",
                                              "aciklama": "B", "metin_rev": yeni_rev}, follow_redirects=False)
    assert r.status_code == 303 and len(_metin_isleri(c)) == 2


def test_surumsuz_metin_formu_reddedilir(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": csrf_al(c), "islem": "metin", "baslik": "X"})
    assert r.status_code == 409 and not _metin_isleri(c)


def test_kutuphane_metni_degisince_eski_form_bayat(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    j, eski_rev = csrf_al(c), rev_al(c, "kl1", "metin_rev")
    esitle(c, oge("kl1", baslik="Bilgisayarda değişen başlık"))    # bilgisayar kütüphaneyi yeni metinle gönderdi
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "metin", "baslik": "Eski sayfadan",
                                              "metin_rev": eski_rev})
    assert r.status_code == 409 and "Bilgisayarda değişen başlık" in r.text


def test_bayat_yazi_formu_yeni_surum_basmaz(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    j, eski_rev = csrf_al(c), rev_al(c, "kl1", "yazi_rev")
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "yeniden_isle", "metin": "Birinci", "stil": "A",
                                              "yazi_rev": eski_rev}, follow_redirects=False)
    assert r.status_code == 303
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "yeniden_isle", "metin": "İkinci", "stil": "A",
                                              "yazi_rev": eski_rev})
    assert r.status_code == 409 and 'value="İkinci"' in r.text
    assert sum(1 for i in c.get("/api/komixi/ajan").json()["isler"] if i["tur"] == "yeniden_isle") == 1
    # önizleme bayat formda da serbest (klibi değiştirmez)
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "yazi_onizle", "metin": "İkinci", "stil": "A",
                                              "yazi_rev": eski_rev}, follow_redirects=False)
    assert r.status_code == 303


# ---------------------------------------------------------------- konuşma altyazısı ve kısaltma (DA #6)
ALTYAZILI = {"altyazi": [{"i": 0, "metin": "endört dedi", "bas": 0.2, "bit": 1.4},
                         {"i": 1, "metin": "tamam", "bas": 2.0, "bit": 3.0}]}


def _yeniden_isler(c):
    app = c.app
    while not hasattr(app, "state"):
        app = app.app
    return [i for i in komixi_c.merkez(app)._isler if i["tur"] in ("yeniden_isle", "yazi_onizle")]


def test_altyazi_duzeltmesi_formdan_ise_gider(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1", **ALTYAZILI))
    sayfa = c.get("/komixi/klip/kl1").text
    assert "Konuşma altyazısı" in sayfa and 'name="a_metin_0" value="endört dedi"' in sayfa
    # Telefonda satır başlığı iki satıra inince sıra numarası "3" / "." diye bölünmesin (tek kutuda, kırılmaz).
    assert '<b class="satir-no">1.</b><span class="satir-metin">' in sayfa
    css = (pathlib.Path(komixi_c.__file__).parent / "static" / "app.css").read_text(encoding="utf-8")
    assert re.search(r"summary \.satir-no\{[^}]*flex:none[^}]*white-space:nowrap", css)
    assert 'name="a_gizli_1"' in sayfa and "Klibi kısalt" in sayfa
    j, rev = csrf_al(c), rev_al(c, "kl1", "yazi_rev")
    # değişiklik yoksa iş açılmaz
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "altyazi_kaydet", "yazi_rev": rev,
                                              "a_metin_0": "endört dedi", "a_metin_1": "tamam"})
    assert r.status_code == 400 and "Altyazıda değişiklik yok" in r.text and not _yeniden_isler(c)
    # boş satır: gizle seçilmeli
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "altyazi_kaydet", "yazi_rev": rev,
                                              "a_metin_0": "  ", "a_metin_1": "tamam"})
    assert r.status_code == 400 and "Gizle" in r.text and 'name="a_metin_1" value="tamam"' in r.text
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "altyazi_kaydet", "yazi_rev": rev,
                                              "a_metin_0": "on dört dedi", "a_kayma_0": "0.3",
                                              "a_metin_1": "tamam", "a_gizli_1": "1", "altyazi_pay": "800"},
               follow_redirects=False)
    assert r.status_code == 303
    (i,) = _yeniden_isler(c)
    assert i["tur"] == "yeniden_isle"
    assert i["veri"]["istek"] == {"altyazi": [{"i": 0, "metin": "on dört dedi", "kayma": 0.3},
                                              {"i": 1, "gizli": True}], "altyazi_pay": 800}


def test_altyazi_satiri_onizlemesi_o_ani_gosterir(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1", **ALTYAZILI))
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": csrf_al(c), "islem": "altyazi_onizle-1",
                                              "a_metin_0": "endört dedi", "a_metin_1": "tamam abi", "a_kayma_1": "-0.5"},
               follow_redirects=False)
    assert r.status_code == 303
    (i,) = _yeniden_isler(c)
    assert i["tur"] == "yazi_onizle" and i["veri"]["istek"] == {"altyazi": [{"i": 1, "metin": "tamam abi", "kayma": -0.5}]}
    assert 1.5 <= i["veri"]["saniye"] <= 2.5, "satırın göründüğü an (kayma dahil)"
    assert c.post("/komixi/klip/kl1/islem", data={"csrf": csrf_al(c), "islem": "altyazi_onizle-7"},
                  follow_redirects=False).status_code in (303, 400)
    assert len(_yeniden_isler(c)) == 1, "olmayan satır iş açmaz"


def test_altyazi_ve_kesim_dogrulamasi(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1", **ALTYAZILI))
    j, rev = csrf_al(c), rev_al(c, "kl1", "yazi_rev")
    for veri, hata in (({"a_metin_0": "x", "a_kayma_0": "2"}, "kayması"),
                       ({"a_metin_0": "x" * 81}, "en çok"),
                       ({"a_metin_0": "x", "altyazi_pay": "50"}, "Altyazı yüksekliği")):
        r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "altyazi_kaydet", "yazi_rev": rev, **veri})
        assert r.status_code == 400 and hata in r.text, (veri, r.text[-400:])
    for veri, hata in (({"kes_bas": "-1", "kes_son": "0"}, "Baştan"), ({"kes_bas": "30", "kes_son": "11"}, "en az 2"),
                       ({"kes_bas": "0", "kes_son": "0"}, "değişiklik yok")):
        r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "kesim_kaydet", "yazi_rev": rev, **veri})
        assert r.status_code == 400 and hata in r.text, (veri, r.text[-400:])
    assert not _yeniden_isler(c)
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "kesim_kaydet", "yazi_rev": rev,
                                              "kes_bas": "1.5", "kes_son": "2"}, follow_redirects=False)
    assert r.status_code == 303
    assert _yeniden_isler(c)[0]["veri"]["istek"] == {"kes_bas": 1.5, "kes_son": 2.0}


def test_altyazisiz_klipte_altyazi_formu_yok(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    sayfa = c.get("/komixi/klip/kl1").text
    assert "a_metin_0" not in sayfa and "Klibi kısalt" in sayfa
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": csrf_al(c), "islem": "altyazi_kaydet",
                                              "yazi_rev": rev_al(c, "kl1", "yazi_rev"), "a_metin_0": "x"})
    assert r.status_code == 400 and "konuşma altyazısı yok" in r.text


def test_altyazi_ve_kesim_bayat_form_ve_kilit(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1", **ALTYAZILI), oge("kl3", durum="yayinda", **ALTYAZILI))
    j, eski = csrf_al(c), rev_al(c, "kl1", "yazi_rev")
    assert c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "kesim_kaydet", "yazi_rev": eski,
                                                  "kes_bas": "1", "kes_son": "0"}, follow_redirects=False).status_code == 303
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "altyazi_kaydet", "yazi_rev": eski,
                                              "a_metin_0": "on dört dedi", "a_metin_1": "tamam"})
    assert r.status_code == 409 and 'value="on dört dedi"' in r.text
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": j, "islem": "kesim_kaydet", "kes_bas": "2", "kes_son": "0"})
    assert r.status_code == 409, "sürümsüz form"
    assert len(_yeniden_isler(c)) == 1
    for islem in ("altyazi_kaydet", "kesim_kaydet"):
        r = c.post("/komixi/klip/kl3/islem", data={"csrf": j, "islem": islem, "a_metin_0": "x", "kes_bas": "1"},
                   follow_redirects=False)
        assert r.status_code == 303 and "de%C4%9Fi%C5%9Ftirilemez" in r.headers["location"]
    assert len(_yeniden_isler(c)) == 1
    for islem in ("altyazi_kaydet", "kesim_kaydet", "altyazi_onizle-0"):
        assert c.post("/komixi/klip/kl1/islem", data={"islem": islem}).status_code == 403


# ---------------------------------------------------------------- sürüm listesi (DA #11)
def test_surum_listesi_kapak_yazi_ve_zaman_gosterir(kortam):
    c, _, _ = kortam
    giris(c)
    kapak = "e" * 64 + ".jpg"
    esitle(c, oge("kl1", surumler=[
        {"sha12": "aaaaaaaaaaaa", "boyut": 1000, "zaman": 1765800000, "metin": "Birinci yazı", "stil": "A",
         "kaynak": "panel", "kes_bas": 1.5, "kes_son": 0, "altyazi_duzeltme": 2, "poster": kapak},
        {"sha12": "bbbbbbbbbbbb", "boyut": 900, "zaman": 1765700000, "metin": None, "kaynak": ""}]))
    sayfa = c.get("/komixi/klip/kl1").text
    assert f'src="/komixi/medya/{kapak}"' in sayfa
    assert "Birinci yazı" in sayfa and "baştan 1.5 sn kesik" in sayfa and "2 altyazı düzeltmesi" in sayfa
    assert "Yazısı kayıtlı değil" in sayfa
    assert 'data-onay="Klip bu sürüme dönsün mü? Yazısı: “Birinci yazı”.' in sayfa


def test_temizlik_surum_kapaklarini_korur(tmp_path):
    m = komixi_c.Merkez(tmp_path, "")
    kapak = "f" * 64 + ".jpg"
    (m.medya / kapak).write_bytes(b"j")
    import os
    os.utime(m.medya / kapak, (1, 1))
    m.kutuphane_yaz(kutuphane(oge("kl1", surumler=[{"sha12": "aaaaaaaaaaaa", "poster": kapak}])))
    assert m.temizle() == 0 and (m.medya / kapak).exists()


def _adim_disi(html):
    """Değeri adımına (min + k*step) oturmayan sayı kutuları: tarayıcı bu formu göndermez (sessizce takılır)."""
    from decimal import Decimal
    kotu = []
    for t in re.findall(r"<input[^>]*type=\"number\"[^>]*>", html):
        a = dict(re.findall(r'(\w[\w-]*)="([^"]*)"', t))
        if not a.get("value") or a.get("step", "1") == "any":
            continue
        adim, taban = Decimal(a.get("step", "1")), Decimal(a.get("min", "0"))
        if (Decimal(a["value"]) - taban) % adim != 0:
            kotu.append((a.get("name"), a["value"], a.get("step")))
    return kotu


def test_sayi_kutulari_kayitli_degerle_formu_kilitlemez(kortam):
    """Gerçek klipte altyazı yüksekliği 955 gibi adım dışı değerdi: 'Altyazıyı kaydet ve bas' tarayıcıda hiç gitmiyordu."""
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1", sure_ozgun=42.0, yazi={"metin": "Vay be", "stil": "B", "bas_sn": 0.35, "bit_sn": 2.27,
                                                "boyut_carpan": 1.23, "dikey_kayma": 15, "alt_pay_ozgun": 955,
                                                "kes_bas": 1.25, "kes_son": 0.33,
                                                "altyazi": [{"i": 0, "metin": "on dört dedi", "kayma": 0.25}]},
                  **ALTYAZILI))
    assert _adim_disi(c.get("/komixi/klip/kl1").text) == []
    for p in (ROOT / "panel" / "templates").glob("komixi*.html"):
        for t in re.findall(r"<input[^>]*type=\"number\"[^>]*>", p.read_text(encoding="utf-8")):
            assert re.search(r'step="(1|any)"', t), (p.name, t[:90])   # kayıtlı değer her zaman adıma oturmayabilir


# ---------------------------------------------------------------- açıklama bayt sınırı (heyet-2 bulgusu)
def _metin_isleri(c):
    app = c.app
    while not hasattr(app, "state"):
        app = app.app
    return [i for i in komixi_c.merkez(app)._isler if i["tur"] == "metin_kaydet"]


def test_kiril_aciklama_bayt_siniri_panelde_reddedilir(kortam):
    """3000 Kiril harfi 6000 bayttır: karakter sınırını geçer ama bilgisayardaki klip_duzenle bayt sınırına takılır."""
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    aciklama = "Д" * 3000
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": csrf_al(c), "islem": "metin", "baslik": "Başlık",
                                              "aciklama": aciklama, "metin_rev": rev_al(c, "kl1", "metin_rev")})
    assert r.status_code == 400 and "bayt" in r.text and "çok uzun" in r.text
    assert not _metin_isleri(c)
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import klip_duzenle as kd
    with pytest.raises(kd.Hata, match="bayt"):                              # bilgisayar da aynı metni reddeder
        kd.metin_dogrula({"baslik": "Başlık", "aciklama": aciklama, "platformlar": {"instagram": False, "youtube": True}},
                         "klip")


def test_sinira_yakin_ascii_aciklama_kabul_edilir(kortam):
    c, _, _ = kortam
    giris(c)
    esitle(c, oge("kl1"))
    r = c.post("/komixi/klip/kl1/islem", data={"csrf": csrf_al(c), "islem": "metin", "baslik": "Başlık",
                                              "aciklama": "a" * 4500, "etiketler": "#Eray",
                                              "metin_rev": rev_al(c, "kl1", "metin_rev")}, follow_redirects=False)
    assert r.status_code == 303
    assert len(_metin_isleri(c)) == 1


def test_youtube_aciklama_kurali_tek_yerde():
    from panel import paylasim_kurallari as pkr
    tools = str(ROOT / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import klip_duzenle as kd
    assert kd.SINIRLAR["yt_aciklama_bayt"] == pkr.YT_ACIKLAMA_BAYT
    assert kd.SINIRLAR["yt_aciklama_karakter"] == pkr.YT_ACIKLAMA_KARAKTER
    assert pkr.yt_aciklama_hatasi("Д" * 2500) is None                      # 5000 bayt: sınırda
    assert "bayt" in pkr.yt_aciklama_hatasi("Д" * 2501)
    assert pkr.yt_aciklama_hatasi("a" * 4900) is None
    assert "karakter" in pkr.yt_aciklama_hatasi("a" * 4901)
