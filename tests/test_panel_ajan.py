"""Faz C bilgisayar ajanı (tools/panel_ajan.py): izin listesi, yol güvenliği, imza koruması, hata sınıfları, eşitleme
(yalnız eksik medya yüklenir), gönderilemeyen sonucun saklanması, paylaşıma hazırlama (otomatik/gizli onay
kullanılmaz, yayındaki klip yeniden hazırlanmaz) ve gerçek WebSocket ile bağlan -> iş al -> bitir -> yeniden bağlan.
Gerçek hesap, gerçek sunucu ve gerçek klip yok; sunucu tarafı panel/komixi_c.py yerel uvicorn ile çalışır."""
import hashlib
import json
import pathlib
import socket
import sys
import threading
import time
import types

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

import panel_ajan as pa  # noqa: E402

ANAHTAR = "deneme-ajan-anahtari-" + "y" * 30


@pytest.fixture()
def dizin(tmp_path, monkeypatch):
    calisma = tmp_path / "calisma"
    (calisma / "eray-2026").mkdir(parents=True)
    panel = tmp_path / "panel"
    monkeypatch.setenv("KOMIXI_PANEL_DIZIN", str(panel))
    monkeypatch.setattr(pa.yk, "calisma_dizini", lambda: calisma)
    return calisma


def klip(calisma, ad="klip-01"):
    j = calisma / "eray-2026" / f"{ad}.json"
    j.write_text("{}", encoding="utf-8")
    j.with_suffix(".mp4").write_bytes(b"video")
    return j


class SahteIstemci:
    def __init__(self, var=()):
        self.var = set(var)
        self.yuklenen = []
        self.kutuphane = []

    def medya_var(self, adlar):
        return {a for a in adlar if a in self.var}, {"medya": 10, "kota": 2_000_000_000}

    def medya_koy(self, yol, uzanti):
        ad = f"{hashlib.sha256(pathlib.Path(yol).read_bytes()).hexdigest()}.{uzanti}"
        self.yuklenen.append(ad)
        self.var.add(ad)
        return ad

    def medya_koy_bayt(self, govde, uzanti):
        ad = f"{hashlib.sha256(govde).hexdigest()}.{uzanti}"
        self.yuklenen.append(ad)
        return ad

    def kutuphane_gonder(self, belge):
        self.kutuphane.append(json.loads(json.dumps(belge)))

    def stiller(self):
        return {}


# ------------------------------------------------------------------------------------------- izin ve güvenlik
def test_bilinmeyen_is_turu_kalici_hata_doner_ve_calismaz(dizin):
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    msj = a.calistir({"id": "is-1", "tur": "kabuk_komutu", "veri": {"komut": "del *"}}, agir=False)
    assert msj["t"] == "is_hata" and msj["kalici"] is True and "tanımlı değil" in msj["mesaj"]
    assert a.giden == [msj] and not a.calisan
    assert "arsivle" not in pa.IZINLI  # silme/arşiv bilgisayarda yok: panel yalnız önerir


@pytest.mark.parametrize("goreli", ["../disari.json", "eray-2026\\klip-01.json", "/etc/klip.json", "C:/x/klip.json",
                                    "eray-2026/klip-01.mp4", "eray-2026//klip-01.json", "eray-2026/./klip-01.json",
                                    "eray-2026/yok.json", None])
def test_klip_yolu_yalniz_calisma_dizininde_var_olan_paket(dizin, goreli):
    klip(dizin)
    with pytest.raises(pa.Kalici):
        pa.klip_json({"oge": "eray-2026-klip-01", "goreli": goreli})


def test_klip_kimligi_ve_gecerli_yol(dizin):
    j = klip(dizin)
    assert pa.klip_json({"oge": "eray-2026-klip-01", "goreli": "eray-2026/klip-01.json"}) == j.resolve()
    with pytest.raises(pa.Kalici):
        pa.klip_json({"oge": "../x", "goreli": "eray-2026/klip-01.json"})


def test_imza_uyusmazsa_is_yapilmaz(dizin):
    j = klip(dizin)
    dogru = pa.kk.imza({"json": j, "mp4": j.with_suffix(".mp4")})
    pa.imza_denetle({"imza": dogru}, j)
    pa.imza_denetle({}, j)  # imza yoksa (eski iş) denetim atlanır
    with pytest.raises(pa.Kalici, match="değişti"):
        pa.imza_denetle({"imza": "0" * 16}, j)


def test_metin_isi_yeniden_basmaya_takilmaz_ama_baska_metin_degisikligine_takilir(dizin):
    """Başlık kaydı ile yeniden basma art arda sıraya girince yeniden basma videoyu değiştirir; metin kaydı bu yüzden
    düşmemeli. Başlık/açıklama dosyası bu arada değiştiyse ise düşmeli (üstüne yazılmaz)."""
    j = klip(dizin)
    veri = {"imza": pa.kk.imza({"json": j, "mp4": j.with_suffix(".mp4")}), "duz_imza": pa.kk.duz_imza(j)}
    j.with_suffix(".mp4").write_bytes(b"yeniden basilmis video")          # yeniden basma bitti
    with pytest.raises(pa.Kalici):
        pa.imza_denetle(veri, j)                                          # tam imza değişti
    pa.duz_imza_denetle(veri, j)                                          # metin işi yine de geçer
    pa.kd.duzenleme_yolu(j).write_text('{"metin": {"baslik": "başka"}}', encoding="utf-8")
    with pytest.raises(pa.Kalici, match="Başlık/açıklama"):
        pa.duz_imza_denetle(veri, j)
    with pytest.raises(pa.Kalici):
        pa.duz_imza_denetle({"imza": "0" * 16}, j)                         # eski iş: tam imzaya döner


def test_hata_siniflari():
    assert pa.siniflandir(pa.Kalici("x")) == ("x", True)
    assert pa.siniflandir(pa.kyn.YenidenHatasi("font yok"))[1] is True
    assert pa.siniflandir(pa.kd.Hata("başlık boş"))[1] is True
    assert pa.siniflandir(pa.Gecici("ağ"))[1] is False
    assert pa.siniflandir(OSError("disk"))[1] is False
    assert pa.siniflandir(pa.kl.KilitDolu("klip hattı"))[1] is False
    mesaj, kalici = pa.siniflandir(ValueError("iç ayrıntı"))
    assert kalici is True and mesaj == "Beklenmeyen hata: ValueError"


def test_kilit_doluysa_bekler_sonra_gecici_hata(dizin):
    with pa.kl.Kilit(dizin, "klip hattı"):
        with pytest.raises(pa.Gecici):
            with pa.klip_kilidi("deneme", 0):
                pass
    with pa.klip_kilidi("deneme", 0):
        assert (dizin / pa.kl.KILIT_ADI).exists()


# ------------------------------------------------------------------------------------------- eşitleme
def test_esitleme_yalniz_eksik_kapagi_uretip_yukler(dizin, monkeypatch):
    for ad in ("klip-01", "klip-02", "klip-03"):
        klip(dizin, ad)
    eski = "a" * 64 + ".jpg"
    kayip = "b" * 64 + ".jpg"
    pa._json_yaz(pa.kok() / "medya_onbellek.json", {"i1": {"poster": eski}, "i3": {"poster": kayip},
                                                     "silinmis": {"poster": "c" * 64 + ".jpg"}})
    belge = {"ogeler": [{"kimlik": f"k-0{n}", "imza": f"i{n}", "goreli": f"eray-2026/klip-0{n}.json",
                         "uretim": f"2026-12-1{n}T00:00:00Z", "sure_sn": 30} for n in (1, 2, 3)], "sayim": {}}
    monkeypatch.setattr(pa.kk, "kur", lambda d: json.loads(json.dumps(belge)))
    uretilen = []

    def sahte_poster(mp4, hedef, sure=0):
        uretilen.append(mp4.name)
        hedef.write_bytes(b"jpg-" + mp4.name.encode())

    monkeypatch.setattr(pa, "poster_uret", sahte_poster)
    ist = SahteIstemci(var={eski})
    r = pa.Ajan(ist, arka_plan=False).esitle()
    assert r == {"ogeler": 3, "kapak": 2}
    assert sorted(uretilen) == ["klip-02.mp4", "klip-03.mp4"]  # sunucuda olan kapak yeniden üretilmez
    gonderilen = {o["kimlik"]: o for o in ist.kutuphane[0]["ogeler"]}
    assert gonderilen["k-01"]["medya"] == {"poster": eski}
    assert gonderilen["k-03"]["medya"]["poster"] != kayip and gonderilen["k-03"]["medya"]["poster"] in ist.var
    onb = json.loads((pa.kok() / "medya_onbellek.json").read_text(encoding="utf-8"))
    assert "silinmis" not in onb  # artık olmayan klibin kaydı tutulmaz
    assert json.loads(pa.kk.kutuphane_yolu().read_text(encoding="utf-8"))["ogeler"][0]["kimlik"] == "k-01"


def test_onceki_surumlerin_kapagi_bir_kez_uretilir(dizin, monkeypatch):
    """DA #11: sürüm listesinde her eski sürümün küçük resmi; sha12 ile önbellekte, klip yeniden basılınca da kalır."""
    j = klip(dizin)
    kl = j.with_name("klip-01.onceki")
    kl.mkdir()
    for sha in ("aaaaaaaaaaaa", "bbbbbbbbbbbb"):
        (kl / f"{sha}.mp4").write_bytes(sha.encode())
    surumler = [{"sha12": "aaaaaaaaaaaa", "metin": "Birinci"}, {"sha12": "bbbbbbbbbbbb", "metin": None}]

    def belge(imza):
        return {"ogeler": [{"kimlik": "k-01", "imza": imza, "goreli": "eray-2026/klip-01.json", "uretim": "x",
                            "sure_sn": 30, "surumler": json.loads(json.dumps(surumler))}], "sayim": {}}
    uretilen = []

    def sahte_poster(mp4, hedef, sure=0):
        uretilen.append(mp4.name)
        hedef.write_bytes(b"jpg-" + mp4.read_bytes())

    monkeypatch.setattr(pa, "poster_uret", sahte_poster)
    ist = SahteIstemci()
    monkeypatch.setattr(pa.kk, "kur", lambda d: belge("i1"))
    pa.Ajan(ist, arka_plan=False).esitle()
    assert sorted(uretilen) == ["aaaaaaaaaaaa.mp4", "bbbbbbbbbbbb.mp4", "klip-01.mp4"]
    gonderilen = ist.kutuphane[-1]["ogeler"][0]["surumler"]
    assert all(s["poster"] in ist.var for s in gonderilen)
    assert gonderilen[0]["metin"] == "Birinci"
    uretilen.clear()
    monkeypatch.setattr(pa.kk, "kur", lambda d: belge("i2"))    # klip yeniden basıldı: imza değişti
    pa.Ajan(ist, arka_plan=False).esitle()
    assert uretilen == ["klip-01.mp4"], "eski sürüm kapakları yeniden üretilmez"
    assert [s.get("poster") for s in ist.kutuphane[-1]["ogeler"][0]["surumler"]] == [s["poster"] for s in gonderilen]


def test_sunucuda_olmayan_medya_adi_kutuphaneye_yazilmaz(dizin, monkeypatch):
    klip(dizin)
    pa._json_yaz(pa.kok() / "medya_onbellek.json", {"i1": {"poster": "a" * 64 + ".jpg", "onizleme": "d" * 64 + ".mp4"}})
    belge = {"ogeler": [{"kimlik": "k-01", "imza": "i1", "goreli": "eray-2026/klip-01.json", "uretim": "x"}], "sayim": {}}
    monkeypatch.setattr(pa.kk, "kur", lambda d: json.loads(json.dumps(belge)))

    def dolu(*a, **k):
        raise pa.Kalici("Sunucuda medya yeri doldu (kota ya da disk tabanı); panelde 'Temizle' ile yer aç.")

    monkeypatch.setattr(pa, "poster_uret", lambda mp4, hedef, sure=0: hedef.write_bytes(b"j"))
    ist = SahteIstemci(var={"a" * 64 + ".jpg"})
    ist.medya_koy = dolu
    pa.Ajan(ist, arka_plan=False).esitle()
    assert ist.kutuphane[0]["ogeler"][0]["medya"] == {"poster": "a" * 64 + ".jpg"}


# ------------------------------------------------------------------------------------------- sonuç saklama
def test_baglanti_yokken_sonuc_saklanir_ve_merhabada_bildirilir(dizin):
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    a.is_kurtar = lambda veri: {"tamam": True}
    msj = a.calistir({"id": "is-7", "tur": "kurtar", "veri": {}, "jeton": "c1"}, agir=False)
    assert msj == {"t": "is_bitti", "id": "is-7", "jeton": "c1", "sonuc": {"tamam": True}}
    yeni = pa.Ajan(SahteIstemci(), arka_plan=False)  # süreç yeniden başladı: giden.json'dan okunur
    assert yeni.giden == [msj]
    assert "is-7.c1" in yeni.merhaba()["calisan"] and "is-7.c1" in yeni.durum_mesaji()["veri"]["calisan"]
    assert yeni.calistir({"id": "is-7", "tur": "kurtar", "veri": {}}, agir=False) == {}  # aynı iş iki kez yapılmaz


def test_suren_is_durum_mesajinda_bildirilir(dizin):
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    gordu = {}

    def yavas(veri):
        gordu.update(a.durum_mesaji()["veri"])
        return {}

    a.is_onizleme = yavas
    a.calistir({"id": "is-9", "tur": "onizleme", "veri": {}, "jeton": "j9"}, agir=True)
    assert gordu["calisan"] == ["is-9.j9"] and gordu["agir_is"] == "Telefon önizlemesi"


# ------------------------------------------------------------------------------------------- paylaşıma hazırlama
@pytest.fixture()
def paylas(dizin, monkeypatch):
    j = klip(dizin)
    metin = {"baslik": "Eray şaşırdı", "aciklama": "Kaynak: kick", "etiketler": ["#Eray"]}
    oge = {"id": "eray-2026-klip-01", "json": j, "mp4": j.with_suffix(".mp4"), "tur": "klip", "metin": metin}
    durum = {"manifest": {"ogeler": {"eray-2026-klip-01": {"onay": {"otomatik": True, "ozet": "x"}}}},
             "cagri": [], "gecerli": True, "yayinda": False}
    monkeypatch.setattr(pa.ky, "ayar_oku", lambda: {})
    monkeypatch.setattr(pa.ky, "tara", lambda d, ayar=None: [oge])
    monkeypatch.setattr(pa.ky, "manifest_yolu", lambda a=None: dizin / "klipler.json")
    monkeypatch.setattr(pa.ks, "yukle", lambda yol: durum["manifest"])
    monkeypatch.setattr(pa.ks, "kaydet", lambda m, yol: durum["cagri"].append("kaydet"))
    monkeypatch.setattr(pa.ks, "onay_gecerli", lambda k: bool(k.get("onay")) and durum["gecerli"])
    monkeypatch.setattr(pa.ks, "yayinda_gecerli", lambda k: durum["yayinda"])

    def onayla(o, ogeler, manifest, kucuk, ayar, otomatik=False, elle_kurtar=False):
        durum["cagri"].append(("onayla", otomatik, elle_kurtar))
        manifest["ogeler"][o["id"]]["onay"] = {"ozet": "yeni", "zaman": "z", "metin_ozeti": pa.ks.metin_ozeti(o["metin"]),
                                                    'video_sha256': pa.kk.video_sha256(o['mp4'], taze=True)}

    def yukle(args):
        durum["cagri"].append(("yukle", tuple(args.idler)))
        durum["yayinda"] = True
        return 0

    monkeypatch.setattr(pa.ky, "onayla_bir", onayla)
    monkeypatch.setattr(pa.ky, "komut_yukle", yukle)
    monkeypatch.setattr(pa.ky, "manifesti_gonder", lambda yol, mesaj: durum["cagri"].append("push") or True)
    monkeypatch.setattr(pa.ky, "paylasim_turu_baslat", lambda: durum["cagri"].append("tur"))
    durum["veri"] = {"oge": "eray-2026-klip-01", "goreli": "eray-2026/klip-01.json", "komut": "c1",
                     "imza": pa.kk.imza({"json": j, "mp4": j.with_suffix(".mp4")}), "metin_ozeti": pa.ks.metin_ozeti(metin),
                     'video_sha256': pa.kk.video_sha256(j.with_suffix('.mp4'), taze=True)}
    durum["oge"] = oge
    return durum


def test_hazirlik_onayi_komuta_baglar(paylas):
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    assert a.is_paylas_hazirla(paylas["veri"]) == {"durum": "hazir"}
    assert paylas["manifest"]["ogeler"]["eray-2026-klip-01"]["onay"]["panel_komut"] == "c1"
    assert paylas["cagri"].index("push") > max(i for i, c in enumerate(paylas["cagri"]) if c == "kaydet")


def test_surum_bilgisi_olmayan_ya_da_metni_degisen_is_paylasilmaz(paylas):
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    for eksik in ("imza", "metin_ozeti"):
        with pytest.raises(pa.Kalici, match="sürüm"):
            a.is_paylas_hazirla({k: v for k, v in paylas["veri"].items() if k != eksik})
    with pytest.raises(pa.Kalici, match="Başlık/açıklama"):
        a.is_paylas_hazirla({**paylas["veri"], "metin_ozeti": "0" * 64})
    assert paylas["cagri"] == []


def test_eski_elle_onay_baska_metin_ya_da_videoyla_ise_yeniden_onaylanir(paylas):
    o = paylas["oge"]
    gercek = pa.ky.ozet_onay(o)
    for eski in ({"ozet": gercek, "zaman": "z", "metin_ozeti": "1" * 64},              # eski başlıkla onaylı
                 {"ozet": "baska-video", "zaman": "z", "metin_ozeti": paylas["veri"]["metin_ozeti"]}):
        paylas["cagri"].clear()
        paylas["yayinda"] = False
        paylas["manifest"]["ogeler"]["eray-2026-klip-01"]["onay"] = dict(eski)
        a = pa.Ajan(SahteIstemci(), arka_plan=False)
        assert a.is_paylas_hazirla(paylas["veri"]) == {"durum": "hazir"}
        assert ("onayla", False, False) in paylas["cagri"], eski
        assert paylas["manifest"]["ogeler"]["eray-2026-klip-01"]["onay"]["panel_komut"] == "c1"


def test_paylasim_otomatik_gizli_onayi_kullanmaz_elle_onaylar(paylas):
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    assert a.is_paylas_hazirla(paylas["veri"]) == {"durum": "hazir"}
    assert ("onayla", False, False) in paylas["cagri"]  # Cio'nun Paylaş'ı = elle onay (herkese açık)
    assert paylas["manifest"]["ogeler"]["eray-2026-klip-01"]["onay"].get("otomatik") is None
    assert paylas["cagri"][-4:] == [("yukle", ("eray-2026-klip-01",)), "kaydet", "push", "tur"]  # bağ yazılır, sonra push


def test_yayindaki_klip_yeniden_hazirlanmaz(paylas):
    paylas["manifest"]["ogeler"]["eray-2026-klip-01"]["youtube"] = "https://youtube.com/shorts/abc"
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    assert a.is_paylas_hazirla(paylas["veri"]) == {"durum": "zaten_yayinda"}
    assert paylas["cagri"] == []


def test_manual_paylas_during_automatic_run_dispatches_only_manual_workflow(paylas, monkeypatch):
    """Real selector re-reads manual approval after overlapping package work; no network."""
    import argparse
    from concurrent.futures import ThreadPoolExecutor
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    paylas["oge"].update(yayinci="Eray", oyun="Fixture")
    monkeypatch.setattr(pa, "KILIT_BEKLE_SN", {True: 0, False: 0})
    monkeypatch.setattr(pa.ky, "_buyuk_manifest", lambda *a: None)
    monkeypatch.setattr(pa.ky, "gonderilenler_oku", lambda: {})
    monkeypatch.setattr(pa.ky, "eksik_kaynak_denetimi_tamamla", lambda *a: ([], []))
    monkeypatch.setattr(pa.ky, "otomatik_sec", lambda *a: ([paylas["oge"]], []))
    monkeypatch.setattr(pa.ky, "gizli_bildir", lambda *a, **kw: 0)
    monkeypatch.setattr(pa.ky, "paylasim_turu_satirlari", lambda *a: [])
    monkeypatch.setattr(pa.ky, "paylasim_turu_baslat", lambda: paylas["cagri"].append("tur") or 77)
    uploader = pa.ky.komut_yukle
    overlaps = []
    def upload(args):
        result = uploader(args)
        with ThreadPoolExecutor(max_workers=1) as pool:
            overlaps.append(pool.submit(a.is_paylas_hazirla, paylas["veri"]).result(timeout=5))
        return result
    monkeypatch.setattr(pa.ky, "komut_yukle", upload)
    def wait(*args):
        return "success"
    monkeypatch.setattr(pa.ky, "paylasim_turu_bekle", wait)
    args = argparse.Namespace(kuru=False, en_cok=None, manifest=None, hedef=None, calisma_bekle=1)
    assert pa.ky._otomatik_tur(args, {}, True) == 0
    assert overlaps == [{"durum": "hazir"}]
    assert paylas["cagri"].count("tur") == 1
    assert paylas["manifest"]["ogeler"][paylas["veri"]["oge"]]["onay"]["panel_komut"] == "c1"


def test_onaydan_sonra_degisen_klip_paylasilmaz(paylas):
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    with pytest.raises(pa.Kalici, match="değişti"):
        a.is_paylas_hazirla({**paylas["veri"], "imza": "f" * 16})
    assert paylas["cagri"] == []


def test_yukleme_bitmezse_gecici_onay_duserse_kalici(paylas, monkeypatch):
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    monkeypatch.setattr(pa.ky, "komut_yukle", lambda args: 1)
    with pytest.raises(pa.Gecici):
        a.is_paylas_hazirla(paylas["veri"])
    paylas["gecerli"] = False
    paylas["manifest"]["ogeler"]["eray-2026-klip-01"]["onay"] = {"ozet": "eski"}
    monkeypatch.setattr(pa.ky, "onayla_bir", lambda *a, **k: None)
    with pytest.raises(pa.Kalici, match="onay düştü"):
        a.is_paylas_hazirla(paylas["veri"])


def test_kaldirilan_klip_paylasilmaz_ve_kaldir_dosya_silmez(paylas, dizin, monkeypatch):
    monkeypatch.setattr(pa.Ajan, "esitle", lambda self: {})
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    r = a.is_kaldir({k: paylas["veri"][k] for k in ("oge", "goreli", "imza")})
    assert r == {"degisti": True}
    j = dizin / "eray-2026" / "klip-01.json"
    assert j.exists() and j.with_suffix(".mp4").exists()
    assert pa.kd.oku(j).get("panel_kaldir") is True
    with pytest.raises(pa.Kalici, match="kaldırılmış"):
        a.is_paylas_hazirla({**paylas["veri"], "imza": pa.kk.imza({"json": j, "mp4": j.with_suffix(".mp4")})})
    a.is_geri_getir({"oge": "eray-2026-klip-01", "goreli": "eray-2026/klip-01.json"})
    assert "panel_kaldir" not in pa.kd.oku(j)


# ------------------------------------------------------------------------------------------- gerçek WebSocket
def _bos_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def sunucu(tmp_path):
    uvicorn = pytest.importorskip("uvicorn")
    pytest.importorskip("websockets")
    from starlette.applications import Starlette

    from panel import komixi_c
    rotalar = [r for r in komixi_c.rotalar(lambda *a, **k: (lambda f: f)) if r.path.startswith("/ajan")]
    app = Starlette(routes=rotalar)
    merkez = komixi_c.Merkez(tmp_path / "sunucu", hashlib.sha256(ANAHTAR.encode()).hexdigest())
    app.state.panel = types.SimpleNamespace(komixi=merkez)
    port = _bos_port()
    s = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", lifespan="off"))
    t = threading.Thread(target=s.run, daemon=True)
    t.start()
    son = time.monotonic() + 10
    while not s.started and time.monotonic() < son:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", merkez
    s.should_exit = True
    t.join(timeout=10)


def _bekle(kosul, zaman=15.0):
    son = time.monotonic() + zaman
    while time.monotonic() < son:
        if kosul():
            return True
        time.sleep(0.05)
    return False


def _durum(merkez, kimlik):
    return next(i for i in merkez._isler if i["id"] == kimlik)["durum"]


def test_gercek_baglanti_is_alir_bitirir_ve_yeniden_baglanir(dizin, sunucu):
    adres, merkez = sunucu
    i1 = merkez.is_ekle("kurtar", {"oge": "k-001", "goreli": "a/b.json"}, "test")
    a = pa.Ajan(pa.Istemci(adres, ANAHTAR), arka_plan=False)
    a.is_kurtar = lambda veri: {"tamam": True, "oge": veri["oge"]}
    a.baslat()
    try:
        assert _bekle(lambda: _durum(merkez, i1["id"]) == "tamam"), _durum(merkez, i1["id"])
        assert merkez.ajan_acik()
        assert next(i for i in merkez._isler if i["id"] == i1["id"])["sonuc"] == {"tamam": True, "oge": "k-001"}
    finally:
        a.durdur()
    assert _bekle(lambda: merkez.ws is None)
    # Ajan öldü ve yeniden başladı (zamanlanmış görev): yeni süreç bağlanır, bekleyen işi alır.
    i2 = merkez.is_ekle("kaldir", {"oge": "k-002", "goreli": "a/c.json"}, "test")
    b = pa.Ajan(pa.Istemci(adres, ANAHTAR), arka_plan=False)
    b.is_kaldir = lambda veri: {"degisti": True}
    b.baslat()
    try:
        assert _bekle(lambda: _durum(merkez, i2["id"]) == "tamam")
        assert merkez.ajan_acik()
    finally:
        b.durdur()


def test_gercek_baglanti_yanlis_anahtar_reddedilir(dizin, sunucu):
    adres, merkez = sunucu
    a = pa.Ajan(pa.Istemci(adres, "yanlis-" + "z" * 40), arka_plan=False)
    a.baslat()
    try:
        assert not a.bagli.wait(3)
        assert merkez.ws is None
        assert _bekle(lambda: "reddetti" in (pa.kok() / "ajan.log").read_text(encoding="utf-8")
                      if (pa.kok() / "ajan.log").exists() else False, 5)
    finally:
        a.durdur(zaman=2)


def test_kopukken_biten_isin_sonucu_baglaninca_teslim_edilir(dizin, sunucu):
    adres, merkez = sunucu
    i = merkez.is_ekle("kurtar", {"oge": "k-003", "goreli": "a/d.json"}, "test")
    alinan = merkez.is_al(False)  # önceki süreç işi aldı, sonra bilgisayar uyudu ve kira doldu
    assert alinan["id"] == i["id"]
    next(x for x in merkez._isler if x["id"] == i["id"])["kira"] = 0
    merkez.kira_tara()
    assert _durum(merkez, i["id"]) == "bekliyor"
    a = pa.Ajan(pa.Istemci(adres, ANAHTAR), arka_plan=False)
    a.sonuc_birak({"t": "is_bitti", "id": i["id"], "jeton": alinan["jeton"], "sonuc": {"tamam": True}})  # sonuç giden.json'da bekliyordu
    a.is_kurtar = lambda veri: pytest.fail("aynı iş ikinci kez çalıştırıldı")
    a.baslat()
    try:
        assert _bekle(lambda: _durum(merkez, i["id"]) == "tamam")
        assert a.giden == []
    finally:
        a.durdur()


def test_sonuc_ve_durum_kira_jetonunu_tasir(dizin):
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    gordu = {}

    def kurtar(veri):
        gordu["calisan"] = a.durum_mesaji()["veri"]["calisan"]
        return {"tamam": True}

    a.is_kurtar = kurtar
    msj = a.calistir({"id": "is-8", "tur": "kurtar", "veri": {}, "jeton": "ab" * 8}, agir=False)
    assert gordu["calisan"] == ["is-8." + "ab" * 8]
    assert msj == {"t": "is_bitti", "id": "is-8", "jeton": "ab" * 8, "sonuc": {"tamam": True}}
    yeni = pa.Ajan(SahteIstemci(), arka_plan=False)
    assert yeni.merhaba()["calisan"] == ["is-8." + "ab" * 8]


def test_kirasi_uykuda_dolan_is_ajan_haber_vermeden_ayni_baglantiya_yeniden_verilmez(dizin, tmp_path, monkeypatch):
    from panel import komixi_c
    an = [1000.0]
    monkeypatch.setattr(komixi_c, "_simdi", lambda: an[0])
    m = komixi_c.Merkez(tmp_path / "merkez", "")
    m.ws = object()  # the same live connection (old pinned worker too: it reports 'id.jeton' every status)
    i = m.is_ekle("kurtar", {})
    ilk = m.is_al(False)
    an[0] += komixi_c.KIRA_SN[False] + 1                   # standby: the lease ran out
    assert m.is_al(False) is None                          # woken PC asks for work before its next status message
    m.kira_uzat([f"{i['id']}.{ilk['jeton']}"])            # status: the same attempt is still running
    assert m.is_bul(i["id"])["durum"] == "calisiyor"
    assert m.is_bitti(i["id"], {"tamam": True}, ilk["jeton"])
    assert m.is_bul(i["id"])["sonuc"] == {"tamam": True}


def test_kirasi_dolan_is_durumda_bildirilmezse_yeniden_verilir_eski_deneme_bitiremez(dizin, tmp_path, monkeypatch):
    from panel import komixi_c
    an = [1000.0]
    monkeypatch.setattr(komixi_c, "_simdi", lambda: an[0])
    m = komixi_c.Merkez(tmp_path / "merkez", "")
    m.ws = object()
    i = m.is_ekle("kurtar", {})
    ilk = m.is_al(False)
    an[0] += komixi_c.KIRA_SN[False] + 1
    m.kira_tara()
    m.kira_uzat([])                                        # status without the job: the attempt is gone
    yeni = m.is_al(False)
    assert yeni["id"] == i["id"] and yeni["jeton"] != ilk["jeton"]
    assert not m.is_bitti(i["id"], {"eski": True}, ilk["jeton"])   # a dead attempt cannot finish the newer lease
    assert m.is_bitti(i["id"], {"yeni": True}, yeni["jeton"])


def test_ajan_koptuysa_kirasi_dolan_is_beklemeden_yeniden_verilir(dizin, tmp_path, monkeypatch):
    from panel import komixi_c
    an = [1000.0]
    monkeypatch.setattr(komixi_c, "_simdi", lambda: an[0])
    m = komixi_c.Merkez(tmp_path / "merkez", "")
    m.ws = object()
    i = m.is_ekle("kurtar", {})
    m.is_al(False)
    an[0] += komixi_c.KIRA_SN[False] + 1
    m.kira_tara()
    m.ws = None                                            # agent gone; a new process says hello without the job
    m.yeniden_baglandi([])
    m.ws = object()
    assert m.is_al(False)["id"] == i["id"]


def test_sonuc_gonderilirken_dusen_durum_mesaji_baglantiyi_kilitlemez(dizin, sunucu, monkeypatch):
    adres, merkez = sunucu
    monkeypatch.setattr(pa, "DURUM_ARALIK_SN", 0.02)
    i = merkez.is_ekle("kurtar", {"oge": "k-004", "goreli": "a/e.json"}, "test")
    a = pa.Ajan(pa.Istemci(adres, ANAHTAR), arka_plan=False)
    t = threading.Thread(target=a.baglanti_dongusu, daemon=True)   # connection only, no work slots
    t.start()
    a._esler.append(t)
    try:
        assert a.bagli.wait(10)
        time.sleep(0.3)
        alinan = merkez.is_al(False)                       # this agent leased the job and finished it
        gercek = pa.Ajan.gonder

        def yavas_ag(self, msj):                           # slow network: status ticks fall while the result is sent
            time.sleep(0.3)
            return gercek(self, msj)

        monkeypatch.setattr(pa.Ajan, "gonder", yavas_ag)
        a.sonuc_birak({"t": "is_bitti", "id": i["id"], "jeton": alinan["jeton"], "sonuc": {"tamam": True}})
        t0 = time.monotonic()
        assert a.gideni_bosalt() == 1
        assert time.monotonic() - t0 < 5
        assert _bekle(lambda: _durum(merkez, i["id"]) == "tamam", 5)
    finally:
        a.durdur()


def test_eski_panelin_yeni_kirasi_suren_isi_ve_bekleyen_sonucu_kaybetmez(dizin):
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    ilk = {"id": "i1", "tur": "kurtar", "veri": {}, "jeton": "eski"}
    yeni = dict(ilk, jeton="yeni")
    def kurtar(veri):
        assert a.calistir(yeni, False) == {}
        return {"tamam": True}
    a.is_kurtar = kurtar
    assert a.calistir(ilk, False)["jeton"] == "yeni"
    a.calistir(dict(yeni, jeton="son"), False)
    assert a.giden[0]["jeton"] == "son"


def test_bekleme_kipinden_saat_sicramasiyla_donen_bilgisayar_isi_kaybetmez_iki_kez_calistirmaz(dizin, sunucu, monkeypatch):
    from panel import komixi_c
    adres, merkez = sunucu
    monkeypatch.setattr(pa, "DURUM_ARALIK_SN", 0.2)
    i = merkez.is_ekle("kurtar", {"oge": "k-003", "goreli": "a/d.json"}, "test")
    a = pa.Ajan(pa.Istemci(adres, ANAHTAR), arka_plan=False)
    surer, cagri = threading.Event(), []

    def kurtar(veri):
        cagri.append(1)
        assert surer.wait(20)
        return {"tamam": True}

    a.is_kurtar = kurtar
    a.baslat()
    try:
        assert _bekle(lambda: cagri and _durum(merkez, i["id"]) == "calisiyor")
        gercek = komixi_c._simdi
        monkeypatch.setattr(komixi_c, "_simdi", lambda: gercek() + 4 * 3600)   # 4 saat uyku: kira doldu
        merkez.kira_tara()
        assert _durum(merkez, i["id"]) in ("bekliyor", "calisiyor")
        assert _bekle(lambda: _durum(merkez, i["id"]) == "calisiyor", 5)      # uyanınca durum mesajı geri yazar
        time.sleep(0.6)
        assert len(cagri) == 1                                                # ikinci kez başlamadı
        surer.set()
        assert _bekle(lambda: _durum(merkez, i["id"]) == "tamam")
        assert len(cagri) == 1
    finally:
        surer.set()
        a.durdur()


def test_is_surerken_uyku_engellenir_bitince_ve_hatada_birakilir(dizin, monkeypatch):
    olay = []

    class Api:
        def olustur(self, neden):
            olay.append(("al", neden))
            return 9

        def ayarla(self, h):
            pass

        def temizle(self, h):
            olay.append(("birak", h))

        def kapat(self, h):
            pass

    monkeypatch.setattr(pa.uyanik_tut, "varsayilan_api", lambda: Api())
    a = pa.Ajan(SahteIstemci(), arka_plan=False)
    sirada = []
    a.is_kurtar = lambda veri: sirada.append(list(olay)) or {"tamam": True}
    assert a.calistir({"id": "is-1", "tur": "kurtar", "veri": {}, "jeton": "j1"}, agir=False)["t"] == "is_bitti"
    assert sirada == [[("al", "Komixi panel işi")]] and olay[-1] == ("birak", 9)

    def patla(veri):
        raise RuntimeError("bozuldu")

    olay.clear()
    a.is_kurtar = patla
    assert a.calistir({"id": "is-2", "tur": "kurtar", "veri": {}, "jeton": "j2"}, agir=False)["t"] == "is_hata"
    assert olay == [("al", "Komixi panel işi"), ("birak", 9)]
