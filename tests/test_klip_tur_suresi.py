"""Klip turunun süresi: yayıncı başına en yeni tek yayın, süre dolunca yeni yayın yok, durdurulan görev geride süreç bırakmaz.

27.12.2026 ilk canlı tur: 2,3 saatlik yayın ilk model sorusuna 43 dakikada geldi, 6 saatlik ikinci yayın 2 saat istiyordu.
Yedi yayıncı x 2 yayın 8 saatlik görev sınırına sığmıyor; durdurulan görev de turu öldürmüyordu."""
import io
import json
import os
import pathlib
import subprocess
import sys
import time
import types

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(KOK / "tools"), str(KOK / "tests")]

import klip_agac  # noqa: E402
import klip_otomatik as ko  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import yayin_klip as yk  # noqa: E402
from test_klip_otomatik_tail import tail  # noqa: E402,F401

SAAT = 3600


@pytest.fixture
def tur(tail, monkeypatch):  # noqa: F811
    """`tur(sure_saat, ...)`: her yayıncının yayını bu kadar sürer. -> [(yayıncı, en_cok, yayına kalan en çok saniye)]"""
    calistir, log, _ = tail
    simdi = [1000.0]
    monkeypatch.setattr(ko, "SAAT", lambda: simdi[0], raising=False)
    monkeypatch.setattr(ko, "yayincilar", lambda: list("ABCDEFG"))

    def kos(sure, ayar=None, buyuk=True):
        giden = []
        bm = {"komixi_etkin": buyuk, **({} if ayar is None else {"tur_suresi": ayar})}
        monkeypatch.setattr(ks, "buyuk_ayar", lambda: {"buyuk_model": bm})

        def uret(ad, gunluk, en_cok=None, son_an=float("inf")):
            giden.append((ad, en_cok, min(ko.YAYINCI_ZAMAN_ASIMI, son_an - simdi[0])))
            simdi[0] += sure * SAAT
            return 0
        monkeypatch.setattr(ko, "yayinci_calistir", uret)
        assert calistir(lambda: 0) == 0
        return giden
    kos.log = log
    return kos


@pytest.mark.parametrize("buyuk,en_cok", [(True, "1"), (False, "2")])
def test_buyuk_modda_yayinci_basina_tek_yayin(tail, monkeypatch, buyuk, en_cok):  # noqa: F811
    calistir, _, _ = tail
    monkeypatch.setattr(ks, "buyuk_ayar", lambda: {"buyuk_model": {"komixi_etkin": buyuk}})
    monkeypatch.setattr(ko, "yayincilar", lambda: ["A"])
    komutlar = []

    def baslat(dizin, komut, **kw):
        komutlar.append(komut)
        raise OSError("deneme")
    monkeypatch.setattr(ko.kk, "isci_baslat", baslat)
    calistir(lambda: 0)
    assert [k[k.index("--en-cok") + 1] for k in komutlar] == [en_cok]


def test_sure_dolunca_yeni_yayina_baslanmaz_tur_kendisi_biter(tur, tail):  # noqa: F811
    giden = tur(2)
    assert [ad for ad, _, _ in giden] == ["A", "B", "C"]                    # 0., 2., 4. saat; 6. saatte yeni yayın yok
    satir = next(s for s in tur.log().splitlines() if "süresi" in s)
    assert "5 saat" in satir and satir.endswith("D, E, F, G")
    assert tail[2][-2:] == ["upload", "awake-"] and "HATA" not in tur.log() and "Uyarı" not in tur.log()


def test_son_yayin_da_gorev_sinirindan_once_kesilir(tur):
    """Beşinci saate doğru başlayan yayın 3 saat alırsa tur 8 saatlik görev sınırına dayanırdı."""
    assert [round(s / SAAT, 1) for _, _, s in tur(2.4)] == [3.0, 3.0, 2.2]


@pytest.mark.parametrize("ayar,yayin", [(None, 5), (1, 1), (2.5, 3), (6, 6), (24, 6),
                                        ("3", 5), (0, 5), (-1, 5), (True, 5), (float("nan"), 5), ([], 5)])
def test_sure_ayari(tur, ayar, yayin):
    assert len(tur(1, ayar)) == yayin


def test_sure_ayari_panelde_aciklamali():
    from panel import settings_tr
    assert "buyuk_model.tur_suresi" in settings_tr.ACIKLAMA and "buyuk_model.tur_suresi" in settings_tr.BASLIK


def test_son_an_canli_devir_suresiyle_de_asilmaz(tmp_path, monkeypatch):
    """Araya giren canlı turun süresi yayının hakkına eklenir; turun son anını ise ileri atamaz."""
    monkeypatch.setattr(ko, "CALISMA", tmp_path)
    monkeypatch.setattr(ko.kk, "devir_kredisi", lambda *a: 3 * SAAT)
    monkeypatch.setattr(ko.kk, "son_devir_kredisi", lambda d, nesil, varsayilan: varsayilan)
    log = ko.Gunluk(tmp_path / "g.log")
    kilit = ko.kk.Kilit(tmp_path, "günlük otomatik", devreder=True, tur="t")
    kilit.al()
    try:
        t = time.monotonic()
        assert ko.yayinci_calistir("A", log, [sys.executable, "-c", "import time; time.sleep(60)"], son_an=t + 2) < 0
        assert time.monotonic() - t < 30
    finally:
        kilit.birak()
        log.kapat()


# ------------------------------------------------------------------------------------------------ hangi yayın önce
GUN = 86400
SIMDI = 1_798_000_000


@pytest.fixture
def liste(tmp_path, monkeypatch):
    """A ve B yayıncısının Kick listesi; `durum.json` geçici klasörde."""
    vodlar = {"a": [], "b": []}
    monkeypatch.setattr(yk, "kick_vodlar", lambda kanal, ad, http: vodlar[kanal])
    monkeypatch.setattr(yk, "oyun_suzgeci", lambda v, ayar: (True, None))
    monkeypatch.setattr(yk.klip_konusma, "biten_yayin_kapali", lambda *a: False)
    monkeypatch.setattr(yk.klip_youtube, "tara", lambda *a: {"yeni": [], "atlanan_islenmis": [], "suzgece_uymayan": [],
                                                             "hata": [], "youtube_atlanan": 0, "youtube_kanallar": []})
    ayar = {"ayar": {}, "yayincilar": [{"ad": k.upper(), "kanal": k, "platform": "kick", "etkin": True,
                                        "ayar": {"son_gun": 30}} for k in "ab"]}

    def ekle(kanal, gun):
        anahtar = f"kick:{kanal}{gun}"
        vodlar[kanal].append({"canli": False, "baslangic_epoch": SIMDI - gun * GUN, "anahtar": anahtar, "tarih": "x",
                              "sure_sn": 60, "oyun": "", "baslik": anahtar, "vod_url": None})
        return anahtar
    ekle.sira = lambda: [v["anahtar"] for v in yk.tara(ayar, tmp_path, simdi=SIMDI)["yeni"]]
    ekle.ayar, ekle.dizin = ayar, tmp_path
    return ekle


def test_her_yayincinin_en_yeni_yayini_baskasinin_eskisinden_once(liste):
    a1, a2, a3 = (liste("a", g) for g in (1, 2, 3))
    b4, b9 = liste("b", 4), liste("b", 9)
    assert liste.sira() == [a1, b4, a2, b9, a3]
    yk.durum_isaretle(liste.dizin, a1, durum="islendi")        # A'nın en yenisi bitti: sırada B'nin en yenisi var
    assert liste.sira() == [b4, a2, b9, a3]


def test_hata_veren_yayin_yayincinin_tek_yerini_tutmaz(liste, monkeypatch):
    """Tur başına tek yayın: hep hata veren en yeni yayın ötekileri kapatmasın; sona kalır ama yine denenir."""
    a1, a2 = liste("a", 1), liste("a", 2)
    monkeypatch.setattr(yk.klip_kilit, "alt_surec", lambda bilgi: True)
    monkeypatch.setattr(yk, "ayar_yukle", lambda *a: liste.ayar)
    monkeypatch.setattr(yk.time, "time", lambda: SIMDI)
    denenen = []

    def kes(hedef, *a):
        denenen.append(hedef)
        if hedef == a1:
            raise yk.KlipHatasi("yayın dosyası açılamadı")
        yk.durum_isaretle(liste.dizin, hedef, durum="islendi")
        return []
    monkeypatch.setattr(yk, "kes_komutu", kes)
    kodlar = [yk.main(["--dizin", str(liste.dizin), "otomatik", "--yayinci", "A", "--en-cok", "1"]) for _ in range(3)]
    assert (denenen, kodlar) == ([a1, a2, a1], [1, 0, 1])
    a3 = liste("a", 3)
    assert liste.sira() == [a3, a1]
    monkeypatch.setattr(sys.modules[__name__], "SIMDI", SIMDI + 13 * SAAT)      # yarım gün sonra yeniden en yeni önce
    assert liste.sira() == [a1, a3]


def _tek_yayinlik_tur(liste, monkeypatch, simdi=SIMDI):
    monkeypatch.setattr(yk.klip_kilit, "alt_surec", lambda bilgi: True)
    monkeypatch.setattr(yk, "ayar_yukle", lambda *a: liste.ayar)
    monkeypatch.setattr(yk.time, "time", lambda: simdi)
    return lambda: yk.main(["--dizin", str(liste.dizin), "otomatik", "--yayinci", "A", "--en-cok", "1"])


@pytest.mark.parametrize("son", ["butun kesimler reddedildi", "yayın sesi inmedi"])
def test_klip_cikmayan_yayin_yayincinin_yerini_tutmaz(liste, monkeypatch, son):
    """Her kesimi reddedilen yayın hata saymadan bitiyordu: 6 turda 6 kez o başladı, iki eski yayın hiç."""
    a1, a2, a3 = (liste("a", g) for g in (1, 2, 3))
    tur, denenen = _tek_yayinlik_tur(liste, monkeypatch), []

    def analiz(hedef, *a):
        denenen.append(hedef)
        sonuc = {"ayar": {**yk.AYAR_VARSAYILAN, "konusma": True}, "konusma": {"durum": "açık"}, "klipler": []}
        if hedef == a1 and son == "yayın sesi inmedi":
            sonuc["konusma"] = {"durum": "kapalı", "neden": "yayın sesinin çoğu inmedi"}
        elif hedef == a1:
            sonuc["klipler"] = [{"no": 1, "zirve_sn": 3000, "zirve_zaman": "50:00", "puan": 80,
                                 "klip_baslangic_sn": 2980, "klip_bitis_sn": 3022}]
        return {"platform": "kick", "vod_id": hedef[5:], "anahtar": hedef, "yayinci": "A", "tarih": "2026-12-26",
                "t0_epoch": 0, "sure_sn": 9000}, sonuc
    monkeypatch.setattr(yk, "analiz_komutu", analiz)
    monkeypatch.setattr(yk, "ffmpeg_bul", lambda: "ff")
    monkeypatch.setattr(yk, "font_bul", lambda: "font")

    def reddet(*a, **k):
        raise yk.KlipHatasi("ses eşleşmedi")
    monkeypatch.setattr(yk, "klip_kes", reddet)
    for _ in range(4):
        tur()
    assert denenen == [a1, a2, a3, a1]


@pytest.mark.parametrize("neden,sira", [("yayının 3 saati doldu", [1, 0]), ("turun sonu geldi", [0, 1])])
def test_uc_saatte_durdurulan_yayin_sona_gecer(liste, monkeypatch, neden, sira):
    """Öldürülen süreç hatasını yazamaz; aynı yayın her turun üç saatini alıyordu. Turun sonu ise yayının suçu değil."""
    yayin = liste("a", 1), liste("a", 2)
    tur = _tek_yayinlik_tur(liste, monkeypatch)

    class Olduruldu(BaseException):
        pass

    def kes(*a):
        raise Olduruldu
    monkeypatch.setattr(yk, "kes_komutu", kes)

    def baslat(*a, **k):
        with pytest.raises(Olduruldu):
            tur()
        return types.SimpleNamespace(stdout=io.StringIO(""), stderr=None, poll=lambda: None, returncode=1,
                                     klip_sahibi=("x", "y"), wait=lambda timeout: time.sleep(timeout))
    monkeypatch.setattr(ko, "CALISMA", liste.dizin)
    monkeypatch.setattr(ko.kk, "isci_baslat", baslat)
    monkeypatch.setattr(ko.kk, "isci_durdur", lambda p: None)
    monkeypatch.setattr(ko.kk, "devir_kredisi", lambda *a: 0.)
    monkeypatch.setattr(ko.kk, "son_devir_kredisi", lambda d, nesil, varsayilan: varsayilan)
    son = {"azami_sn": .5} if neden.startswith("yayının") else {"son_an": time.monotonic() + .5}
    log = ko.Gunluk(liste.dizin / "g.log")
    try:
        assert ko.yayinci_calistir("A", log, **son) < 0
    finally:
        log.kapat()
    assert liste.sira() == [yayin[i] for i in sira]


def test_sohbet_kaldigi_yerden_surer_ve_gunluk_toplami_soyler(tmp_path):
    """Canlı günlükte ikinci tur "200/2025" yazdı, 3979 penceredeki iş baştan başlıyor sanıldı: sayaç yalnız kalanı sayıyordu."""
    T0, part, istek, satir = 1_700_000_000, tmp_path / "s.part.jsonl", [], []

    def http(url):
        istek.append(url)
        if len(istek) == 301:
            raise yk.KlipHatasi("bağlantı koptu")
        return {"data": {"messages": []}}
    sure = 799 * yk.KICK_PENCERE_SN
    with pytest.raises(yk.KlipHatasi):
        yk.kick_sohbet_indir(http, 7, T0, sure, part, is_parcacigi=1)
    ilk = len(istek)
    assert ilk <= 400                                                        # hatadan sonra kalan yayın boşuna istenmez
    yk.kick_sohbet_indir(http, 7, T0, sure, part, is_parcacigi=1, ilerleme=lambda *a: satir.append(a))
    assert len(istek) - ilk == 500 and len(set(istek)) == 800                # biten 300 pencere yeniden istenmedi
    assert satir == [(500, 800), (700, 800)]


# ------------------------------------------------------------------------------------------------ durdurulan görev
YASAR = "import time,pathlib,sys\nfor _ in range(400):\n pathlib.Path(sys.argv[1]).write_text(str(time.time())); time.sleep(.1)\n"


@pytest.mark.skipif(os.name != "nt", reason="Görev Zamanlayıcı Windows'ta")
@pytest.mark.parametrize("olen", ["conhost", "powershell"])
def test_gorev_durdurulunca_tur_ve_isi_kapanir(tmp_path, olen):
    """Gerçek zincir (conhost --headless > klip_otomatik.ps1 > python > işçi); üretim yerine nabız yazan bir işçi koşar.
    `Stop-ScheduledTask` ve 8 saat sınırı yalnız ilk süreci öldürür."""
    depo, calisma, nabiz = tmp_path / "depo" / "tools", tmp_path / "is", tmp_path / "nabiz"
    depo.mkdir(parents=True)
    (depo / "klip_otomatik.ps1").write_bytes((KOK / "tools" / "klip_otomatik.ps1").read_bytes())
    (depo / "klip_otomatik.py").write_text(f"""
import os, pathlib, sys
sys.path.insert(0, {str(KOK / "tools")!r})
import klip_otomatik as ko, klip_sosyal as ks, klip_gozetim, klip_yayin
ko.GUNLUK = ko.CALISMA = pathlib.Path({str(calisma)!r})
ko.yayincilar = lambda: ["A", "B"]
ks.buyuk_ayar = lambda: {{}}
# Tur sonuna gelirse de dışarı hiçbir şey gitmez, gerçek kütüphane yazılmaz.
ko.panel_hazir_adimi = ko.gizli_yukle = lambda *a, **kw: None
klip_gozetim.tur_sonu = klip_gozetim.nobet_bildir = lambda *a, **kw: None
klip_yayin.telegram_gonder = lambda metin: False
asil = ko.yayinci_calistir
ko.yayinci_calistir = lambda ad, log, **kw: asil(ad, log, komut=[sys.executable, "-c", {YASAR!r}, {str(nabiz)!r}])
pathlib.Path({str(tmp_path / "pid")!r}).write_text(f"{{os.getpid()}} {{os.getppid()}}")
sys.exit(ko.main([]))
""", encoding="utf-8")
    p = subprocess.Popen(["conhost.exe", "--headless", "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                          str(depo / "klip_otomatik.ps1")], stdin=subprocess.PIPE,      # girdi kapalıysa conhost hemen biter
                         stdout=subprocess.DEVNULL)
    try:
        assert _bekle(nabiz.exists, 60), "tur başlamadı"
        pid = int((tmp_path / "pid").read_text().split()[0])
        assert ko.kk.dogum(pid)
        if olen == "conhost":
            p.kill()
        else:
            subprocess.run(["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process -Filter "
                            f"'ParentProcessId={p.pid}' | % {{ Stop-Process -Id $_.ProcessId -Force }}"], check=True)
        assert _bekle(lambda: ko.kk.dogum(pid) is None, 30), "tur görev durdurulduktan sonra da yaşıyor"
        son = nabiz.read_text()
        time.sleep(.5)
        assert nabiz.read_text() == son                                       # işçisi de kapandı
        with ko.kk.GunlukSirasi(calisma, "sonraki"):                          # sonraki tur beklemeden başlar
            kilit = ko.kk.Kilit(calisma, "sonraki", devreder=True, tur="sonraki")
            kilit.al()
            kilit.birak()
        gunluk = next(calisma.glob("klip-*.log")).read_text(encoding="utf-8")
        assert "durduruldu" in gunluk.splitlines()[-1] and "B: " not in gunluk
    finally:
        p.kill()
        if (tmp_path / "pid").exists():
            subprocess.run(["taskkill", "/T", "/F", "/PID", (tmp_path / "pid").read_text().split()[0]], capture_output=True)


@pytest.mark.skipif(os.name != "nt", reason="Görev Zamanlayıcı Windows'ta")
@pytest.mark.parametrize("baslatan,donus,cikis", [("11,12", 1, [1]), ("11", 0, [1]), ("11", -1, []), ("", 0, []), ("x", 0, [])])
def test_bekci_yalniz_olen_baslaticida_turu_kapatir(tmp_path, monkeypatch, baslatan, donus, cikis):
    """Bekleme çağrısının kendisi başarısız olursa (-1) sağlıklı tur kapatılmaz."""
    import ctypes
    import types
    cekirdek = types.SimpleNamespace(OpenProcess=lambda *a: 5, WaitForMultipleObjects=lambda *a: donus)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **kw: cekirdek)
    monkeypatch.setenv(ko.BASLATAN_ENV, baslatan)
    kodlar = []
    monkeypatch.setattr(ko.os, "_exit", kodlar.append)
    monkeypatch.setattr(ko.threading, "Thread", lambda target, daemon: types.SimpleNamespace(start=target))
    log = ko.Gunluk(tmp_path / "g.log")
    ko.gorev_bekcisi(log)
    log.kapat()
    assert (kodlar, ko.BASLATAN_ENV in os.environ) == (cikis, False)


def _bekle(kosul, sn):
    bitis = time.monotonic() + sn
    while time.monotonic() < bitis:
        if kosul():
            return True
        time.sleep(.1)
    return False
