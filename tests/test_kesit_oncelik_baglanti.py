"""Kesit önceliğinin hatta bağlanması (Faz E, 2026-12-16): panel ajanı istek yazar, günlük turun döküm ve kesim
döngüleri güvenli noktada yol verir, günlük betik kilidinde devri ilan eder ve yayıncılar arasında bekleyen kesite yol verir.
Gerçek kilit dosyası ve gerçek GPU işi yok: hepsi geçici dizin ve sahte çağrılarla."""
from __future__ import annotations

import contextlib
import json
import os
import pathlib
import sys
import threading
import time
import types
from unittest import mock

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))
import klip_kilit as kl  # noqa: E402
import klip_konusma as kkon  # noqa: E402
import klip_otomatik as ko  # noqa: E402
import panel_ajan as pa  # noqa: E402
import yayin_klip as yk  # noqa: E402
import klip_youtube as yt


def test_youtube_commits_final_chunk_before_handoff(tmp_path, monkeypatch):
    events = []
    def checkpoint(tamamlandi=False):
        if tamamlandi:
            assert list((tmp_path / 'dokum').glob('*/whisper/*.json'))
            events.append('committed')
        else:
            events.append('checkpoint')
    monkeypatch.setattr(kl, 'devir_noktasi', lambda *a, **kw: types.SimpleNamespace(nokta=checkpoint))
    def download(vod, a, b, path, ff, ses):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'media')
        events.append('download')
        return path, {}
    monkeypatch.setattr(yt, 'bolum_indir', download)
    def ffmpeg(cmd, **kw):
        pathlib.Path(cmd[-1]).write_bytes(b'audio')
        return types.SimpleNamespace(returncode=0)
    monkeypatch.setattr(yt.subprocess, 'run', ffmpeg)
    def transcribe(*a, **kw):
        assert callable(kw['nokta'])
        events.append('whisper')
        return {'segmentler': [], 'olcum': {}}
    monkeypatch.setattr(yt.k, 'dok_calistir', transcribe)
    yt.whisper_dokum({'anahtar': 'youtube:synthetic', 'sure_sn': 30}, [(0, 30)], tmp_path,
                      {'konusma_model': 'fake', 'konusma_cihaz': 'cpu', 'konusma_kucuk_model': 'fake'}, 'fake')
    assert events.index('download') < events.index('whisper') < events.index('committed')
    assert events[events.index('download') + 1] == 'checkpoint'


def test_cached_analysis_still_offers_a_safe_boundary(tmp_path, monkeypatch):
    cfg = {**kkon.AYAR}
    folder = tmp_path / 'dokum' / 'vod'
    folder.mkdir(parents=True)
    monkeypatch.setattr(kkon, 'tarama_ayar_kimligi', lambda p: 'config')
    calls = []
    monkeypatch.setattr(kl, 'devir_noktasi', lambda *a, **kw: types.SimpleNamespace(nokta=lambda **kw: calls.append(kw)))
    # Empty successful batch is cached and must still cooperate before returning.
    monkeypatch.setattr(kkon, '_toplu_istek', lambda *a: ('prompt', [], folder / 'cached.json'))
    (folder / 'cached.json').write_text('[[]]', encoding='utf-8')
    assert kkon.toplu_yargi([[]], lambda _: pytest.fail('cache missed'), folder, cfg) == [[]]
    assert calls


def _bekle(kosul, sn=10.0):
    son = time.monotonic() + sn
    while time.monotonic() < son:
        v = kosul()
        if v:
            return v
        time.sleep(0.005)
    raise AssertionError("koşul süresinde gerçekleşmedi")


@pytest.fixture()
def calisma(tmp_path, monkeypatch):
    d = tmp_path / "calisma"
    d.mkdir()
    monkeypatch.setenv("KOMIXI_PANEL_DIZIN", str(tmp_path / "panel"))
    monkeypatch.setattr(pa.yk, "calisma_dizini", lambda: d)
    return d


def _gunluk_kilidi_yaz(d, devir: bool, pid: int | None = None):
    """Başka bir süreç gibi duran günlük tur kilidi (pid canlı: varsayılan bu süreç)."""
    v = {"pid": pid or os.getpid(), "sahip": "günlük otomatik", "zaman": "2026-12-16 04:00:02",
         "paket_kilidi": kl.PROTOKOL}
    if devir:
        v.update(kesit_protokol=kl.DEVIR, dogum=kl.dogum(v["pid"]), nesil="owner-generation", tur="daily")
    (d / kl.KILIT_ADI).write_text(json.dumps(v), encoding="utf-8")


# ------------------------------------------------------------------------------------------------ panel ajanı
def _kesit_parcacigi(calisma, olaylar, hata=None, bekle_sn=30):
    sonuc = {}

    def calis():
        pa._is_baglami.kimlik = "is-kesit"
        try:
            with pa.klip_kilidi("video yükleme taslağı", bekle_sn, oncelik=True):
                olaylar.append("kesit")
                sonuc["istek_is_sirasinda"] = (calisma / kl.ONCELIK_ADI).exists()
                if hata:
                    raise hata
        except BaseException as e:  # noqa: BLE001 — test parçacığı: hatayı ana parçacığa taşır
            sonuc["hata"] = e
        finally:
            pa._is_baglami.kimlik = None

    t = threading.Thread(target=calis, daemon=True)
    t.start()
    return t, sonuc


def test_kesit_yeni_gunluk_turda_istek_yazar_guvenli_noktada_calisir(calisma):
    _gunluk_kilidi_yaz(calisma, devir=True)
    olaylar = []
    t, sonuc = _kesit_parcacigi(calisma, olaylar)
    _bekle(lambda: kl.gecerli_istek(calisma))
    goruldu = _bekle(pa.bekleme_listesi)
    assert goruldu[0]["neden"] == "Günlük klip üretimi" and goruldu[0].get("oncelik") is True
    bekledi = kl.DevirNoktasi(calisma, aralik=0.01).nokta()
    olaylar.append("gunluk")
    t.join(10)
    assert "hata" not in sonuc, sonuc
    assert olaylar == ["kesit", "gunluk"] and bekledi > 0
    assert sonuc["istek_is_sirasinda"] is True                 # iş sürerken istek durur: günlük tur yeniden vermez
    assert pa.bekleme_listesi() == []
    assert not (calisma / kl.ONCELIK_ADI).exists() and not (calisma / kl.DEVIR_ADI).exists()
    assert (calisma / kl.KILIT_ADI).exists()                   # günlük turun genel kilidine dokunulmadı


def test_kesit_hata_verirse_istek_ve_izin_kalkar_gunluk_tur_surer(calisma):
    _gunluk_kilidi_yaz(calisma, devir=True)
    t, sonuc = _kesit_parcacigi(calisma, [], hata=RuntimeError("render patladı"))
    _bekle(lambda: kl.gecerli_istek(calisma))
    kl.DevirNoktasi(calisma, aralik=0.01).nokta()
    t.join(10)
    assert isinstance(sonuc.get("hata"), RuntimeError)
    assert not (calisma / kl.ONCELIK_ADI).exists() and not (calisma / kl.DEVIR_ADI).exists()


def test_eski_gunluk_turda_kesit_eskisi_gibi_bekler_istek_yazmaz(calisma):
    _gunluk_kilidi_yaz(calisma, devir=False)
    goruldu = []
    gercek_uyku = time.sleep
    pa._is_baglami.kimlik = "is-eski"
    try:
        with mock.patch.object(pa.time, "sleep", lambda s: (goruldu.append(pa.bekleme_listesi()), gercek_uyku(0.01))):
            with pytest.raises(pa.Gecici):
                with pa.klip_kilidi("video yükleme taslağı", 0.1, oncelik=True):
                    pass
    finally:
        pa._is_baglami.kimlik = None
    assert not (calisma / kl.ONCELIK_ADI).exists()
    assert goruldu and goruldu[0][0]["neden"] == "Günlük klip üretimi" and goruldu[0][0]["oncelik"] is False


def test_oncelik_istenmeyen_is_istek_yazmaz(calisma):
    _gunluk_kilidi_yaz(calisma, devir=True)
    with mock.patch.object(pa.time, "sleep", lambda s: None), pytest.raises(pa.Gecici):
        with pa.klip_kilidi("klip düzenleme", 0.05):
            pass
    assert not (calisma / kl.ONCELIK_ADI).exists()


def test_kilit_bosken_kesit_genel_kilidi_alir_istek_kalmaz(calisma):
    with pa.klip_kilidi("video yükleme taslağı", 1, oncelik=True):
        assert kl.sahip_bilgisi(calisma)["pid"] == os.getpid()
        assert kl.gecerli_istek(calisma) is None
    assert not (calisma / kl.KILIT_ADI).exists() and not (calisma / kl.ONCELIK_ADI).exists()


def test_gunluk_tur_yayinci_arasinda_kilidi_birakinca_kesit_kilidi_alir(calisma):
    _gunluk_kilidi_yaz(calisma, devir=True)
    olaylar = []
    t, sonuc = _kesit_parcacigi(calisma, olaylar)
    _bekle(lambda: kl.gecerli_istek(calisma))
    (calisma / kl.KILIT_ADI).unlink()                          # yayıncı bitti, günlük tur kilidi bıraktı
    bekledi = kl.oncelige_yol_ver(calisma, azami_sn=10, aralik=0.01)
    t.join(10)
    assert "hata" not in sonuc, sonuc
    assert olaylar == ["kesit"] and bekledi < 10


def test_is_kesit_isle_oncelikli_kilit_ister():
    cagri = {}

    @contextlib.contextmanager
    def sahte(ne, bekle_sn, paket=None, oncelik=False):
        cagri.update(ne=ne, oncelik=oncelik, paket=paket)
        yield type("Sahip", (), {"kesit_kimlik": "test"})()

    a = pa.Ajan.__new__(pa.Ajan)
    a.istemci = object()
    with mock.patch.object(pa, "klip_kilidi", sahte), \
            mock.patch.object(pa.kk, "panel_dizini", return_value=pathlib.Path(os.environ.get("TEMP", "."))), \
            mock.patch.object(pa, "_kesit_calistir", return_value={"ok": 1}):
        assert a.is_kesit_isle({"taslak": "a" * 32}) == {"ok": 1}
    assert cagri == {"ne": "video yükleme taslağı", "oncelik": True, "paket": None}


# ------------------------------------------------------------------------------------------------ günlük tur: döküm
CFG = {**yk.AYAR_VARSAYILAN, "konusma": True, "konusma_cihaz": "cpu", "konusma_parca_sn": 30}
HLS = lambda _: "#EXT-X-STREAM-INF:BANDWIDTH=230000\na.m3u8"  # noqa: E731


def _indir(ff, url, a, b, hedef):
    return {"sure_sn": 0}


def test_dokum_her_yeni_parcadan_once_guvenli_noktaya_ugrar_biteni_yeniden_dokmez(tmp_path):
    vod = {"anahtar": "kick:test", "t0_epoch": 100, "sure_sn": 90, "kaynak": "https://a/master.m3u8"}
    olay = []

    def dok(ses, model, cihaz, hedef, **kw):
        olay.append("dok")
        return {"segmentler": [], "olcum": {}, "model": "small", "cihaz": "cpu"}

    def nokta(tamamlandi=False):
        olay.append("kayit" if tamamlandi else "nokta")
        return 0.0

    kkon.dokum_al(vod, [(0, 60)], tmp_path, CFG, "ff", HLS, calistir=dok, indir=_indir, nokta=nokta)
    assert olay == ["nokta", "nokta", "nokta", "dok", "kayit", "nokta", "nokta", "dok", "kayit"]
    olay.clear()
    kkon.dokum_al(vod, [(0, 90)], tmp_path, CFG, "ff", HLS, calistir=dok, indir=_indir, nokta=nokta)
    assert olay == ["nokta", "nokta", "nokta", "dok", "kayit"]                            # biten iki parça diskten gelir, yeniden dökülmez


def test_dokum_varsayilan_noktasi_calisma_dizininin_noktasidir(tmp_path):
    goruldu = []

    def fabrika(d, gunluk=None):
        goruldu.append(pathlib.Path(d))
        return types.SimpleNamespace(nokta=lambda **kw: 0.0)

    vod = {"anahtar": "kick:t2", "t0_epoch": 100, "sure_sn": 30, "kaynak": "https://a/master.m3u8"}
    with mock.patch.object(kl, "devir_noktasi", fabrika):
        kkon.dokum_al(vod, [(0, 30)], tmp_path, CFG, "ff", HLS,
                      calistir=lambda *a, **k: {"segmentler": [], "olcum": {}, "model": "s", "cihaz": "cpu"},
                      indir=_indir)
    assert goruldu == [tmp_path]


# ------------------------------------------------------------------------------------------------ günlük tur: kesim
def test_gunluk_kesim_her_yeni_klipten_once_guvenli_noktaya_ugrar(tmp_path):
    goruldu = []

    def fabrika(d, gunluk=None):
        return types.SimpleNamespace(nokta=lambda tamamlandi=False: goruldu.append(("kayit" if tamamlandi else "nokta", pathlib.Path(d))) or 0.0)

    def kes(vod, klip, hedef, ff, font, ayar=None):
        goruldu.append(("kes", klip["no"]))
        hedef.write_bytes(b"mp4")
        return {}

    klipler = [{"no": n, "klip_baslangic_sn": n * 100.0, "klip_bitis_sn": n * 100.0 + 40, "zirve_sn": n * 100.0 + 20}
               for n in (1, 2, 3)]
    cikti = tmp_path / "cikti"
    cikti.mkdir()
    (cikti / "klip-02.mp4").write_bytes(b"eski")                # güncel paket: yeniden kesilmez, nokta gerekmez
    bm = types.SimpleNamespace(BuyukModelEngelli=type("BuyukModelEngelli", (Exception,), {}))
    with mock.patch.object(kl, "devir_noktasi", fabrika), \
            mock.patch.object(yk.klip_youtube, "metin_tekrar", return_value=None), \
            mock.patch.object(yk, "panelde_duzenlenmis", return_value=False), \
            mock.patch.object(yk, "paket_guncel", side_effect=lambda paket, klip, vayar: klip["no"] == 2), \
            mock.patch.object(yk, "paket_json", side_effect=lambda vod, klip, mp4, bilgi, vayar: {"no": klip["no"]}), \
            mock.patch.object(yk, "klip_kes", side_effect=kes):
        engelli = yk._kes_dongusu({"anahtar": "kick:x"}, {"klipler": klipler}, {"konusma": False}, cikti, "ff", "font",
                                  [], [], tmp_path, False, bm)
    assert engelli is False
    assert goruldu == [("nokta", tmp_path), ("kes", 1), ("kayit", tmp_path), ("nokta", tmp_path), ("kes", 3), ("kayit", tmp_path)]


# ------------------------------------------------------------------------------------------------ devir yetkisi
def test_kilidi_tutmayan_surec_izin_vermez(tmp_path, monkeypatch):
    """Canlı izleyici ya da elle başlatılan yayin_klip genel kilidi tutmaz: kesite yol verirse günlük tur durmadan
    kesit de çalışır (ekran kartında iki iş). İzni yalnız kilit sahibi ya da onun başlattığı alt süreç yazar."""
    monkeypatch.delenv(kl.DEVIR_SAHIBI_ENV, raising=False)
    d = tmp_path / "yabanci"
    d.mkdir()
    _gunluk_kilidi_yaz(d, devir=True, pid=os.getppid())       # kilit başka bir canlı süreçte
    istek = kl.OncelikIstegi(d, "panel")
    assert istek.iste()
    assert kl.devir_noktasi(d).nokta() == 0
    assert not (d / kl.DEVIR_ADI).exists()


def test_yalniz_pid_ile_alt_surec_izin_vermez(tmp_path, monkeypatch):
    d = tmp_path / "alt"
    d.mkdir()
    _gunluk_kilidi_yaz(d, devir=True, pid=os.getppid())
    monkeypatch.setenv(kl.DEVIR_SAHIBI_ENV, str(os.getppid()))
    istek = kl.OncelikIstegi(d, "panel")
    assert istek.iste()
    n = kl.devir_noktasi(d)
    n.aralik, n.basla_sn = 0.01, 0.2
    with pytest.raises(kl.DevirErtelendi):
        n.nokta()
    assert not (d / kl.DEVIR_ADI).exists()


def test_eski_kilitte_alt_surec_izin_vermez(tmp_path, monkeypatch):
    d = tmp_path / "eski"
    d.mkdir()
    _gunluk_kilidi_yaz(d, devir=False)
    monkeypatch.setenv(kl.DEVIR_SAHIBI_ENV, str(os.getpid()))
    assert not kl.OncelikIstegi(d, "panel").iste()
    with pytest.raises(kl.DevirErtelendi):
        kl.devir_noktasi(d).nokta()
    assert not (d / kl.DEVIR_ADI).exists()


# ------------------------------------------------------------------------------------------------ günlük betik
@pytest.fixture()
def gunluk(tmp_path, monkeypatch):
    ayar = tmp_path / "ayar.json"
    ayar.write_text('{"yayincilar":[{"ad":"A","etkin":true},{"ad":"B","etkin":true}]}', encoding="utf-8")
    monkeypatch.setattr(ko, "AYAR", ayar)
    monkeypatch.setattr(ko, "GUNLUK", tmp_path / "gunluk")
    monkeypatch.setattr(ko, "CALISMA", tmp_path / "calisma")
    monkeypatch.setattr(ko, "panel_hazir_adimi", lambda *a, **k: {})
    return tmp_path / "calisma"


def test_gunluk_tur_kilidinde_devri_ilan_eder(gunluk, monkeypatch):
    goruldu = []
    monkeypatch.setattr(ko, "yayinci_calistir",
                        lambda ad, log: goruldu.append(kl.devir_destekli(kl.sahip_bilgisi(gunluk))) or 0)
    assert ko.main([]) == 0
    assert goruldu == [True, True]


def test_gunluk_tur_her_yayincidan_once_bekleyen_kesite_yol_verir(gunluk, monkeypatch):
    sira = []
    monkeypatch.setattr(ko, "yayinci_calistir", lambda ad, log: sira.append(("gunluk", ad)) or 0)
    monkeypatch.setattr(ko.kk, "oncelige_yol_ver", lambda dizin, **kw: sira.append(("yol", pathlib.Path(dizin))) or 0)
    assert ko.main([]) == 0
    assert sira == [("yol", gunluk), ("gunluk", "A"), ("yol", gunluk), ("gunluk", "B")]


def test_gunluk_alt_surece_devir_sahibini_bildirir(gunluk, monkeypatch):
    root = gunluk.parent
    (root / "tools").mkdir()
    (root / "tools" / "yayin_klip.py").write_text(
        "import pathlib, os\npathlib.Path(__file__).with_suffix('.txt').write_text(os.environ['KLIP_DEVIR_SAHIBI'])")
    monkeypatch.setattr(ko, "KOK", root)
    log = ko.Gunluk(root / "g.log")
    try:
        with kl.Kilit(gunluk, "daily", devreder=True) as k:
            assert ko.yayinci_calistir("A", log) == 0
            assert (root / "tools" / "yayin_klip.txt").read_text() == k.nesil
    finally:
        log.kapat()


def test_ajan_bekleme_nedenini_yeniler_beri_sabit(calisma, monkeypatch):
    _gunluk_kilidi_yaz(calisma, True)
    rows = []
    def update(_):
        rows.append(pa.bekleme_listesi()[0])
        if len(rows) == 1:
            (calisma / kl.KILIT_ADI).write_text(json.dumps(dict(pid=os.getpid(), sahip="panel")))
        else:
            (calisma / kl.KILIT_ADI).unlink()
    monkeypatch.setattr(pa.time, "sleep", update)
    with pa.klip_kilidi("cut", 3, oncelik=True):
        assert (calisma / kl.KESIT).exists()
    assert rows[0]["beri"] == rows[1]["beri"]
    assert [(r["neden"], r["oncelik"]) for r in rows] == [
        ("Günlük klip üretimi", True), ("Başka bir klip işi", False)]


def test_dokum_hatasi_sonrasi_yedekten_once_devir(tmp_path, monkeypatch):
    events = []
    def run(argv, **kwargs):
        events.append(argv[-2])
        if len(events) == 1:
            return types.SimpleNamespace(returncode=1, stderr=b"failed")
        pathlib.Path(argv[-1]).write_text("{}")
        return types.SimpleNamespace(returncode=0)
    monkeypatch.setattr(kkon, "ollama_bosalt", lambda: None)
    monkeypatch.setattr(kkon.subprocess, "run", run)
    kkon.dok_calistir("a", "large", "cuda", tmp_path / "fake.json", nokta=lambda: events.append("nokta"))
    assert events == ["cuda", "nokta", "cuda"]


def test_son_parca_istegi_disk_yazimindan_sonra_alinir(tmp_path):
    vod = {"anahtar": "kick:test", "t0_epoch": 100, "sure_sn": 30, "kaynak": "https://a/master.m3u8"}
    events = []
    def dok(*args, **kwargs):
        events.append("istek")
        return {"segmentler": [], "olcum": {}, "model": "small", "cihaz": "cpu"}
    def nokta(tamamlandi=False):
        if events:
            assert tamamlandi
            assert json.loads(next(tmp_path.rglob("00000.json")).read_text())["aralik"] == [0, 30]
            events.append("devir")
    kkon.dokum_al(vod, [(0, 30)], tmp_path, CFG, "ff", HLS, calistir=dok, indir=_indir, nokta=nokta)
    assert events == ["istek", "devir"]


@pytest.mark.parametrize("command", ["canli", "kes", "otomatik", "analiz"])
def test_dogrudan_komut_kesit_sirasinda_baslamaz(calisma, monkeypatch, command):
    monkeypatch.setattr(yk, "ayar_yukle", lambda _: {})
    def no_work(*args, **kwargs):
        pytest.fail("blocked command reached execution")
    for name in ("canli_komutu", "kes_komutu", "tara", "analiz_komutu"):
        monkeypatch.setattr(yk, name, no_work)
    with kl.Kilit(calisma, "owner cut"):
        assert yk.main(["--dizin", str(calisma), command] + (["x"] if command in ("kes", "analiz") else [])) == 1
