"""Live goes first (round 2, item 4): a finished-stream round stops at its next hand-over point for a waiting live round and
then goes on where it was; the panel cut stays ahead of both. Temporary directories, fake workers, no model, no network."""
import json
import os
import pathlib
import subprocess
import sys
import threading
import time

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
TOOLS = KOK / "tools"
sys.path.insert(0, str(TOOLS))
import klip_canli as kc  # noqa: E402
import klip_kilit as kl  # noqa: E402
import klip_otomatik as ko  # noqa: E402
import panel_ajan as pa  # noqa: E402

# Both rounds start this file as their worker. Finished stream: persisted units, finished ones are skipped. Live: a JSON report.
ISCI = '''import json, os, pathlib, sys, time
import klip_kilit as kl
d = pathlib.Path(sys.argv[sys.argv.index("--dizin") + 1])
def yaz(s):
    with open(d / "defter", "a") as f:
        f.write(s + "\\n")
nokta = kl.devir_noktasi(d).nokta
canli = "canli" in sys.argv
for i in range(int(os.environ["CANLI_BIRIM" if canli else "BIRIM"])):
    ad = ("canli" if canli else "biten") + str(i)
    if ad in (d / "defter").read_text().split():
        yaz("TEKRAR")
    nokta()
    yaz(ad + ":basla")
    time.sleep(.3)
    yaz(ad)
    nokta(tamamlandi=True)
if canli:
    yaz("sahip=" + kl.sahip_bilgisi(d)["sahip"].replace(" ", "_"))
    print(json.dumps([{"yayinci": "A", "durum": "tamam", "klipler": []}]))
'''
GUNLUK_TUR = '''import pathlib, sys
sys.path.insert(0, sys.argv[1])
import klip_otomatik as ko, klip_sosyal as ks
kok = pathlib.Path(sys.argv[2])
ko.KOK, ko.AYAR, ko.GUNLUK, ko.CALISMA = kok, kok / "ayar.json", kok / "gunluk", kok / "calisma"
ko.panel_hazir_adimi = lambda *a, **k: {}
ks._buyuk_mod = lambda *a: False
sys.exit(ko.main([]))
'''


def bekle(kosul, sn=40):
    son = time.monotonic() + sn
    while time.monotonic() < son:
        if v := kosul():
            return v
        time.sleep(.02)
    raise AssertionError("süresinde gerçekleşmedi")


@pytest.fixture()
def hat(tmp_path, monkeypatch):
    d = tmp_path / "calisma"
    d.mkdir()
    (d / "defter").write_text("")
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "yayin_klip.py").write_text(ISCI, encoding="utf-8")
    (tmp_path / "tur.py").write_text(GUNLUK_TUR, encoding="utf-8")
    (tmp_path / "ayar.json").write_text(json.dumps({"yayincilar": [
        {"ad": "A", "kanal": "a", "platform": "kick", "etkin": True}]}), encoding="utf-8")
    monkeypatch.setenv("CANLI_BIRIM", "3")
    monkeypatch.setenv("KOMIXI_PANEL_DIZIN", str(tmp_path / "panel"))
    for ad, deger in (("KOK", tmp_path), ("AYAR", tmp_path / "ayar.json"), ("GUNLUK", tmp_path / "gunluk"), ("CALISMA", d),
                      ("panel_hazir_adimi", lambda *a, **k: {})):
        monkeypatch.setattr(ko, ad, deger)
    monkeypatch.setattr(kc.yk, "canli_vod", lambda y: {"anahtar": "kick:1"})
    monkeypatch.setattr(kc.ks, "_buyuk_mod", lambda *a: False)
    monkeypatch.setattr(pa.yk, "calisma_dizini", lambda: d)
    surecler = []

    def gunluk(birim):
        p = subprocess.Popen([sys.executable, "-B", str(tmp_path / "tur.py"), str(TOOLS), str(tmp_path)],
                             env={**os.environ, "BIRIM": str(birim)})
        surecler.append(p)
        return p

    yield d, gunluk
    for p in surecler:
        if p.poll() is None:
            p.kill()
        p.wait(timeout=10)


def defter(d):
    return (d / "defter").read_text().split()


def protokol_kalintisi(d):
    return [p.name for p in d.iterdir() if p.name.startswith(("klip-cikar.oncelik", "klip-cikar.devir", "klip-canli.agac", "klip-kesit.agac"))
            and not p.name.endswith((".guard", ".kilit"))]


def test_live_round_runs_inside_a_long_finished_stream_round_which_then_continues(hat):
    d, gunluk = hat
    p = gunluk(birim=12)
    bekle(lambda: "biten0" in defter(d))
    assert kc.main() == 0
    assert p.poll() is None                            # the finished-stream round is still in progress
    assert p.wait(timeout=60) == 0
    s = defter(d)
    assert [x for x in s if x.startswith("biten") and ":" not in x] == [f"biten{i}" for i in range(12)]   # nothing lost
    assert "TEKRAR" not in s and s.count("biten5:basla") == 1                                            # nothing repeated
    canli = [i for i, x in enumerate(s) if not x.startswith("biten")]
    assert canli == list(range(canli[0], canli[0] + 7)) and 0 < canli[0] < len(s) - 7                    # one unbroken block
    assert s[canli[-1]].startswith("sahip=g")          # "günlük otomatik": the finished-stream round kept its own lock
    assert "canlı tur atlandı" not in next(ko.GUNLUK.glob("canli-*.log")).read_text(encoding="utf-8").lower()
    assert protokol_kalintisi(d) == []


def test_panel_cut_is_served_before_the_live_round_that_runs_inside_a_finished_stream_round(hat, monkeypatch):
    d, gunluk = hat
    monkeypatch.setenv("CANLI_BIRIM", "12")
    p = gunluk(birim=4)
    bekle(lambda: "biten0" in defter(d))
    sonuc = []
    canli = threading.Thread(target=lambda: sonuc.append(kc.main()), daemon=True)
    canli.start()
    bekle(lambda: "canli0" in defter(d))
    with pa.klip_kilidi("video yükleme taslağı", 30, oncelik=True):
        with open(d / "defter", "a") as f:
            f.write("kesit:basla\n")
        time.sleep(.6)
        with open(d / "defter", "a") as f:
            f.write("kesit\n")
    canli.join(60)
    assert sonuc == [0] and p.wait(timeout=60) == 0
    s = defter(d)
    i = s.index("kesit:basla")
    assert s[i + 1] == "kesit"                                       # neither round worked while the cut ran
    assert i < s.index("canli11") < s.index("biten3")                # the live round did not have to end first
    assert [x for x in s if x.startswith("canli") and ":" not in x] == [f"canli{n}" for n in range(12)]
    assert [x for x in s if x.startswith("biten") and ":" not in x] == [f"biten{n}" for n in range(4)]
    assert protokol_kalintisi(d) == []


# ------------------------------------------------------------------------------------------------ protocol
def _izin_al(istek, olay, ad, sure=0.):
    def calis():
        bekle(lambda: istek.iste() and istek.izin(), 20)
        olay.append(ad)
        time.sleep(sure)
        olay.append(ad + ":bitti")
        istek.birak()
    t = threading.Thread(target=calis, daemon=True)
    t.start()
    return t


def test_waiting_panel_cut_goes_before_a_waiting_live_round(tmp_path):
    olay = []
    with kl.Kilit(tmp_path, "günlük otomatik", devreder=True):
        parcalar = [_izin_al(kl.CanliIstegi(tmp_path, "canlı"), olay, "canli", .1)]
        bekle(lambda: kl.gecerli_istek(tmp_path, kl.CANLI_KANALI))
        parcalar.append(_izin_al(kl.OncelikIstegi(tmp_path, "kesit"), olay, "kesit", .1))
        bekle(lambda: kl.gecerli_istek(tmp_path))
        assert kl.DevirNoktasi(tmp_path, aralik=.01).nokta() >= .2
        for t in parcalar:
            t.join(10)
    assert olay == ["kesit", "kesit:bitti", "canli", "canli:bitti"]


def test_panel_cut_that_arrives_in_the_live_rounds_last_step_goes_before_the_finished_stream(tmp_path):
    """The live round has no hand-over point left by then, so the finished-stream round looks once more before it goes on."""
    olay, kesit = [], []

    def canli_tur():
        istek = kl.CanliIstegi(tmp_path, "canlı")
        bekle(lambda: istek.iste() and istek.izin(), 20)
        olay.append("canli")
        kesit.append(_izin_al(kl.OncelikIstegi(tmp_path, "kesit"), olay, "kesit", .1))
        bekle(lambda: kl.gecerli_istek(tmp_path))                    # asked while the live round still works
        olay.append("canli:bitti")
        istek.birak()

    with kl.Kilit(tmp_path, "günlük otomatik", devreder=True):
        t = threading.Thread(target=canli_tur, daemon=True)
        t.start()
        bekle(lambda: kl.gecerli_istek(tmp_path, kl.CANLI_KANALI))
        kl.DevirNoktasi(tmp_path, aralik=.01).nokta()
        assert olay == ["canli", "canli:bitti", "kesit", "kesit:bitti"]   # the finished stream goes on only after both
        for x in (t, *kesit):
            x.join(10)
    assert protokol_kalintisi(tmp_path) == []


def test_live_time_is_credited_once_and_leaves_the_panel_budget_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(kl, "DEVIR_AZAMI_SN", .1)                  # panel cap; it must not cut the live credit
    olay = []
    with kl.Kilit(tmp_path, "günlük otomatik", devreder=True) as k:
        n = kl.DevirNoktasi(tmp_path, aralik=.01, azami_sn=30)
        t = _izin_al(kl.CanliIstegi(tmp_path, "canlı"), olay, "canli", .4)
        bekle(lambda: kl.gecerli_istek(tmp_path, kl.CANLI_KANALI))
        n.nokta()
        t.join(10)
        kredi = kl.devir_kredisi(tmp_path, k.nesil)
        assert .4 <= kredi < 5 and kl.devir_kredisi(tmp_path, "baska") == 0
        assert kl._butce(tmp_path, kl.sahip_bilgisi(tmp_path))["toplam"] == 0
        # A second live round waits for one persisted unit: finished streams always move on.
        istek = kl.CanliIstegi(tmp_path, "ikinci")
        assert istek.iste() and n.nokta() == 0
        n.basla_sn = .05
        assert n.nokta(tamamlandi=True) >= .04
        istek.birak()


def test_only_a_round_that_declares_it_is_asked_and_a_live_round_never_yields_to_another(tmp_path):
    with kl.Kilit(tmp_path, "canlı klip turu", devreder=True, canliya_yol=False):
        assert not kl.CanliIstegi(tmp_path, "ikinci canlı").iste()
        assert kl.OncelikIstegi(tmp_path, "kesit").iste()           # the panel cut still can
    with kl.Kilit(tmp_path, "içerik paneli ajanı"):
        assert not kl.CanliIstegi(tmp_path, "canlı").iste()


def test_live_grant_is_also_written_where_older_code_looks(tmp_path):
    """The panel agent runs pinned code that does not know the live files; it does respect `klip-cikar.devir`."""
    eski = tmp_path / "klip-cikar.devir"
    canli, kesit = kl.CanliIstegi(tmp_path, "canlı"), kl.OncelikIstegi(tmp_path, "kesit")
    with kl.Kilit(tmp_path, "günlük otomatik", devreder=True):
        n = kl.DevirNoktasi(tmp_path, aralik=.01, basla_sn=5)
        for istek in (kesit, canli):
            assert istek.iste()
            t = threading.Thread(target=n.nokta, daemon=True)
            t.start()
            bekle(istek.izin)
            v = kl._oku(eski)
            assert (v.get("calisan"), v.get("calisan_dogum"), v.get("kimlik")) == (
                (os.getpid(), kl.dogum(os.getpid()), canli.kimlik) if istek is canli else (None,) * 3)
            istek.birak()
            t.join(10)
            assert not t.is_alive() and not eski.exists()
    # A live round that was killed leaves a dead mark; it stops nobody.
    eski.write_text(json.dumps({"kimlik": "x", "calisan": os.getpid(), "calisan_dogum": "0"}))
    with kl.Kilit(tmp_path, "içerik paneli ajanı"):
        assert not eski.exists()


def test_nobody_starts_beside_a_live_round_whose_finished_stream_round_died(tmp_path):
    olay, devam = [], threading.Event()
    istek = kl.CanliIstegi(tmp_path, "canlı")
    with kl.Kilit(tmp_path, "günlük otomatik", devreder=True):
        n = kl.DevirNoktasi(tmp_path, aralik=.01, azami_sn=.3)
        t = threading.Thread(target=lambda: (bekle(lambda: istek.iste() and istek.izin()), olay.append("canli"), devam.wait(20)),
                             daemon=True)
        t.start()
        bekle(lambda: kl.gecerli_istek(tmp_path, kl.CANLI_KANALI))
        with pytest.raises(kl.DevirErtelendi):
            n.nokta()
    with pytest.raises(kl.KilitDolu):
        kl.Kilit(tmp_path, "yeni iş").al()
    devam.set()
    t.join(10)
    istek.birak()
    with kl.Kilit(tmp_path, "yeni iş"):
        pass
