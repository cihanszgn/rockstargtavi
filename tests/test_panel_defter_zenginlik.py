"""Kanal listesinden sonra paylaşılan (yalnız defterde olan) gönderiler: başlık ve görsel kendi kaydımızdan,
genel bakışın son paylaşım / son 7 gün / liste rozeti bunlarla tutarlı."""
import pathlib
import sys
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from panel import app as A  # noqa: E402
from panel import data_loader as dl  # noqa: E402
from panel import thumbs  # noqa: E402
from test_panel_veri import ornek_depo, yaz  # noqa: E402

SIMDI = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def depo(tmp_path):
    kok = ornek_depo(tmp_path, an="2026-12-15T10:00:00Z")
    defter = {
        "a": {"platform": "instagram", "kimlik": "ig1", "id": "gta-6-fragman", "dil": "tr", "zaman": "2026-12-15T09:00:00Z"},
        "c": {"platform": "instagram", "kimlik": "ig-yeni", "id": "yeni-haber", "bicim": "gorsel", "dil": "tr",
              "icerik_dili": "tr", "durum": "tamam", "url": "https://www.instagram.com/p/YENI/",
              "zaman": "2026-12-15T11:00:00Z"},
        "f": {"platform": "instagram", "kimlik": "ig-bilinmez", "id": "listeden-dusmus-haber", "bicim": "gorsel",
              "dil": "tr", "durum": "tamam", "zaman": "2026-12-15T11:30:00Z"},
        "g": {"platform": "instagram", "kimlik": "ig-silinmis", "id": "yeni-haber", "bicim": "gorsel", "dil": "tr",
              "zaman": "2026-12-01T09:00:00Z"},
        "e": {"platform": "youtube", "kimlik": "YTCCCCCCCC3", "hesap": "klip", "gizli": True,
              "zaman": "2026-12-15T11:40:00Z"},
        "h": {"platform": "youtube", "kimlik": "YTAAAAAAAA7", "hesap": "klip", "zaman": "2026-12-15T11:50:00Z"},
    }
    yaz(kok / "sosyal" / "gonderilenler.json", defter)
    yaz(kok / "data" / "icerik.json", [
        {"id": "yeni-haber", "diller": {"tr": {"baslik": "Yeni haberin başlığı", "ozet": "Kısa özet."},
                                         "en": {"baslik": "English title"}}},
    ])
    kl = kok / "data" / "klipler.json"
    import json
    k = json.loads(kl.read_text(encoding="utf-8"))
    k["ogeler"]["eraycan-20261215-eeeeeeee-klip-07"] = {
        "youtube": "https://www.youtube.com/shorts/YTAAAAAAAA7", "metin": {"baslik": "Klip başlığı"},
        "yayinda": {"kapak": "k7.jpg"}}
    yaz(kl, k)
    return kok


def test_defter_yalniz_instagram_basligi_ve_gorseli_kendi_kaydimizdan(tmp_path):
    v = dl.yukle(depo(tmp_path))
    ig = {g.kimlik: g for g in v.hesap("ctrl_agame_instagram")}
    g = ig["ig-yeni"]
    assert g.kaynak == "defter" and g.durum.startswith("Yeni")
    assert g.baslik == "Yeni haberin başlığı"
    assert g.metin == "Kısa özet."
    assert g.kapak == "https://ctrl-agame.com/kart/yeni-haber-tr-ig.jpg"
    assert thumbs.izinli(g.kapak)
    assert g.kapak in v.kapak_adresleri()
    # en yeni gönderi listenin başında: ilk bakılan öğe başlıksız olmamalı
    bilinmez = ig["ig-bilinmez"]
    assert bilinmez.baslik == "" and "başlığı bilinmiyor" in bilinmez.durum.lower()


def test_defter_yalniz_klip_metin_ve_kapak_tasimaz(tmp_path):
    v = dl.yukle(depo(tmp_path))
    yt = {g.kimlik: g for g in v.hesap("komixi_youtube")}
    g = yt["YTAAAAAAAA7"]
    assert g.kaynak == "defter" and "doğrulanana kadar" in g.durum
    assert not g.baslik and not g.metin and not g.kapak and not g.url


def test_sablon_bilinmeyen_basligi_acikca_soyler(tmp_path):
    v = dl.yukle(depo(tmp_path))
    ig = {g.kimlik: g for g in v.hesap("ctrl_agame_instagram")}
    makro = A.sablon.get_template("_ortak.html").module.gonderi
    html_yeni = str(makro(ig["ig-yeni"], lambda d: "az önce"))
    assert "Yeni haberin başlığı" in html_yeni and "Başlıksız" not in html_yeni
    assert "/kapak/" in html_yeni and "kapak-yok.svg" not in html_yeni
    html_bilinmez = str(makro(ig["ig-bilinmez"], lambda d: "az önce"))
    assert "Başlıksız" not in html_bilinmez and "Başlık bilinmiyor" in html_bilinmez


def test_ozet_son_paylasim_ve_7_gun_defterdeki_yenileri_sayar(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "_olcum_taze", lambda an: an == datetime(2026, 12, 15, 10, tzinfo=timezone.utc))
    v = dl.yukle(depo(tmp_path))
    o = {h["anahtar"]: h for h in dl.ozet(v, SIMDI)["hesaplar"]}
    ig = o["ctrl_agame_instagram"]
    assert ig["son"] == datetime(2026, 12, 15, 11, 30, tzinfo=timezone.utc)
    assert ig["son_7_gun"] == 3          # ig1 (liste) + ig-yeni + ig-bilinmez (defter, liste sonrası)
    assert ig["liste_sonrasi"] == 2
    assert ig["defter_yalniz"] == 1      # yalnız gerçekten bulunamayan (ig-silinmis)
    kx = o["komixi_youtube"]
    # Yalnız doğrulanmış açık kanal videosu sayılır.
    assert kx["son"] == datetime(2026, 12, 14, 20, tzinfo=timezone.utc)
    assert kx["son_7_gun"] == 1 and kx["liste_sonrasi"] == 0
    assert kx["defter_yalniz"] == 2
    s = dl.yayin_seridi(v, SIMDI, 14)
    satir = {x["anahtar"]: x for x in s["satirlar"]}
    assert satir["ctrl_agame_instagram"]["sayilar"][-1] == 3


def test_genel_sayfa_liste_sonrasi_paylasimlari_soyler(tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    from test_panel_guvenlik import _OZET, giris_yap
    kok = depo(tmp_path / "depo")
    veri = tmp_path / "veri"
    veri.mkdir()
    for k, deger in (("PANEL_REPO_KOK", str(kok)), ("PANEL_VERI", str(veri)), ("PANEL_SIFRE_HASH", _OZET),
                     ("PANEL_ARKA_PLAN", "0"), ("PANEL_GUVENLI_CEREZ", "1")):
        monkeypatch.setenv(k, deger)
    with TestClient(A.uygulama(), base_url="https://testserver") as c:
        giris_yap(c)
        html = c.get("/").text
        ctrl = c.get("/ctrl-agame").text
        j = c.get("/api/overview").json()   # JSON'a çevrilebilmeli (tarih alanları dahil)
    ig = {h["anahtar"]: h for h in j["hesaplar"]}["ctrl_agame_instagram"]
    assert ig["liste_sonrasi"] == 2 and ig["son"].startswith("2026-12-15T11:30")
    assert "listeden sonra paylaşıldı" in html
    assert "kanalda bulunamadı" in html          # ig-silinmis için eski uyarı kalır
    assert "Yeni haberin başlığı" in ctrl and "Başlık bilinmiyor" in ctrl
