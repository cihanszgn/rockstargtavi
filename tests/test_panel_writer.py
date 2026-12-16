"""İçerik paneli yazıcısı: izin listesi, çakışma, gönderme yarışı, aynı istek, geri alma, komut tekilliği.

Gerçek git ile çalışır: geçici çıplak bir "origin", yazıcının kendi klonu ve araya giren ikinci bir klon.
Ağ yok; depo dışına hiçbir şey yazılmaz.
"""
import json
import pathlib
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from panel import dogrula, yazici  # noqa: E402
from panel.yazici_istemci import Istemci, yeni_istek  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git yok")


def git(depo, *arg, girdi=None):
    r = subprocess.run(["git", "-C", str(depo), *arg], input=girdi, capture_output=True, text=True,
                       encoding="utf-8", check=True)
    return r.stdout.strip()


def ayarla(depo):
    for k, v in (("core.autocrlf", "false"), ("user.name", "deneme"), ("user.email", "deneme@example.invalid"),
                 ("commit.gpgsign", "false")):
        git(depo, "config", k, v)


@pytest.fixture()
def ortam(tmp_path, monkeypatch):
    """(yazıcı, origin, kuyruk, ikinci klon) — origin'de gerçek ayar ve kaynak dosyalarının kopyası."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(origin)], check=True)
    tohum = tmp_path / "tohum"
    subprocess.run(["git", "init", "--quiet", "-b", "main", str(tohum)], check=True)
    ayarla(tohum)
    for d in (dogrula.AYAR, dogrula.KAYNAK):
        hedef = tohum / d
        hedef.parent.mkdir(parents=True, exist_ok=True)
        hedef.write_bytes((ROOT / d).read_bytes().replace(b"\r\n", b"\n"))   # depodaki gibi LF
    (tohum / "README.md").write_text("deneme\n", encoding="utf-8")
    git(tohum, "add", "-A")
    git(tohum, "commit", "--quiet", "-m", "tohum")
    git(tohum, "remote", "add", "origin", str(origin))
    git(tohum, "push", "--quiet", "origin", "main")
    klon = tmp_path / "yazici-depo"
    subprocess.run(["git", "clone", "--quiet", "-c", "core.autocrlf=false", str(origin), str(klon)], check=True)
    ayarla(klon)
    kuyruk = tmp_path / "kuyruk"
    (kuyruk / "istek").mkdir(parents=True)
    (kuyruk / "sonuc").mkdir()
    monkeypatch.setattr(yazici.time, "sleep", lambda s: None)
    y = yazici.Yazici(klon, kuyruk)
    return y, origin, kuyruk, tohum


def bas(origin):
    return git(origin, "rev-parse", "main")


def ayar_degeri(depo, *yol):
    d = json.loads((depo / dogrula.AYAR).read_text(encoding="utf-8"))
    for p in yol:
        d = d[p]
    return d


def yama_istegi(eski, yeni, yol=("en_eski_gun",), dosya=dogrula.AYAR, **kw):
    return yeni_istek("yama", dosya, "deneme değişikliği", "cio", yamalar=[{"yol": list(yol), "eski": eski, "yeni": yeni}],
                      **kw)


def test_izinli_yama_tek_dosyali_commit_ve_gonderim(ortam):
    y, origin, _, tohum = ortam
    once = bas(origin)
    eski = ayar_degeri(tohum, "en_eski_gun")
    yeni = 5 if eski != 5 else 6
    s = y.isle(yama_istegi(eski, yeni))
    assert s["durum"] == "tamam", s
    assert bas(origin) == s["commit"] != once
    assert git(origin, "diff", "--name-only", once, s["commit"]).splitlines() == [dogrula.AYAR]
    ist = git(origin, "diff", "--numstat", once, s["commit"]).split()
    assert ist[:2] == ["1", "1"]                      # biçim korunur: yalnız o satır değişir
    mesaj = git(origin, "log", "-1", "--format=%B", "main")
    assert "Panel-Istek:" in mesaj and "Panel-Kim: cio" in mesaj
    assert git(origin, "log", "-1", "--format=%an", "main") == yazici.YAZAR[0]


@pytest.mark.parametrize("dosya", [".github/workflows/x.yml", "panel/app.py", "../disari.json",
                                   "sosyal/panel-komut-sonuc.json", "data/icerik.json"])
def test_izin_listesi_disi_dosya_reddedilir_commit_yok(ortam, dosya):
    y, origin, kuyruk, _ = ortam
    once = bas(origin)
    i = yama_istegi(1, 2, yol=("x",), dosya=dosya)
    (kuyruk / "istek" / f"{i['id']}.json").write_text(json.dumps(i), encoding="utf-8")
    assert y.tur() == 1
    s = json.loads((kuyruk / "sonuc" / f"{i['id']}.json").read_text(encoding="utf-8"))
    assert s["durum"] == "red" and "izni yok" in s["mesaj"]
    assert bas(origin) == once
    assert git(y.depo, "status", "--porcelain") == ""


@pytest.mark.parametrize("yol", [("buyuk_model",), ("klip", "instagram"), ("klip", "otomatik_gizli"),
                                 ("youtube", "gizlilik"), ("hesaplar", "tr", "tiktok")])
def test_izinli_dosyada_izinsiz_alan_reddedilir(ortam, yol):
    y, origin, _, _ = ortam
    once = bas(origin)
    s = y.isle(yama_istegi(None, True, yol=yol))
    assert s["durum"] == "red" and "değiştirilemez" in s["mesaj"]
    assert bas(origin) == once


def test_kilitli_alan_dosyada_bozulmus_olsa_bile_yazilmaz(ortam):
    """Komixi Instagram/gizli yükleme kilidi: dosyada kilit bozulmuşsa her yazma reddedilir (dosya düzeltilmeli)."""
    y, origin, _, tohum = ortam
    d = json.loads((tohum / dogrula.AYAR).read_text(encoding="utf-8"))
    d["klip"]["instagram"] = True
    (tohum / dogrula.AYAR).write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    git(tohum, "commit", "--quiet", "-am", "kilit bozuldu")
    git(tohum, "push", "--quiet", "origin", "main")
    once = bas(origin)
    eski = d["en_eski_gun"]
    s = y.isle(yama_istegi(eski, eski + 1 if eski < 30 else eski - 1))
    assert s["durum"] == "red" and "kilitli" in s["mesaj"]
    assert bas(origin) == once


def test_gecersiz_deger_reddedilir(ortam):
    y, origin, _, tohum = ortam
    once = bas(origin)
    s = y.isle(yama_istegi(ayar_degeri(tohum, "en_eski_gun"), -5))
    assert s["durum"] == "red" and "Kaydedilmedi" in s["mesaj"]
    assert bas(origin) == once


def test_cakisma_eski_deger_tutmazsa_commit_yok(ortam):
    y, origin, _, tohum = ortam
    once = bas(origin)
    eski = ayar_degeri(tohum, "en_eski_gun")
    s = y.isle(yama_istegi(eski + 100, 3))
    assert s["durum"] == "cakisma"
    assert bas(origin) == once


def test_gonderme_yarisinda_baska_commit_gelirse_yeniden_dener(ortam, monkeypatch):
    y, origin, _, tohum = ortam
    asil = y._commit_gonder
    sayac = {"n": 0}

    def araya_gir(dosya, metin, istek):
        sayac["n"] += 1
        if sayac["n"] == 1:              # yazıcı eşitledikten sonra başka biri (ör. bot) gönderir
            (tohum / "README.md").write_text("bot\n", encoding="utf-8")
            git(tohum, "commit", "--quiet", "-am", "bot commit")
            git(tohum, "push", "--quiet", "origin", "main")
        return asil(dosya, metin, istek)

    monkeypatch.setattr(y, "_commit_gonder", araya_gir)
    eski = ayar_degeri(tohum, "en_eski_gun")
    s = y.isle(yama_istegi(eski, 4 if eski != 4 else 7))
    assert s["durum"] == "tamam", s
    assert sayac["n"] == 2
    gunluk = git(origin, "log", "--format=%s", "-3", "main").splitlines()
    assert gunluk[0].startswith("panel:") and gunluk[1] == "bot commit"   # zorlamasız, botun commit'i korunur


def test_gonderim_hep_basarisizsa_hata_ve_yerel_kopya_temiz(ortam, monkeypatch):
    y, origin, _, tohum = ortam
    once = bas(origin)
    y.uzak = "olmayan-uzak"
    eski = ayar_degeri(tohum, "en_eski_gun")
    s = y.isle(yama_istegi(eski, 4 if eski != 4 else 7))
    assert s["durum"] == "hata" and y.son_hata
    assert bas(origin) == once


def test_ayni_istek_iki_kez_birakilirsa_tek_commit(ortam):
    y, origin, kuyruk, tohum = ortam
    once = bas(origin)
    eski = ayar_degeri(tohum, "en_eski_gun")
    i = yama_istegi(eski, 4 if eski != 4 else 7)
    for _ in range(2):
        (kuyruk / "istek" / f"{i['id']}.json").write_text(json.dumps(i), encoding="utf-8")
        y.tur()
    assert len(git(origin, "rev-list", f"{once}..main").splitlines()) == 1
    assert not list((kuyruk / "istek").glob("*.json"))


def test_ayni_komut_iki_kez_eklenirse_tek_etki(ortam):
    y, origin, _, _ = ortam
    an = datetime.now(timezone.utc)
    k = {"id": "a" * 32, "tur": "simdi_paylas", "oge": "oyun-yama-1", "dil": "tr", "ad": "x",
         "olusturma": dogrula.iso(an), "son": dogrula.iso(an + timedelta(hours=6)), "kim": "cio"}
    s1 = y.isle(yeni_istek("komut_ekle", dogrula.KOMUT, "şimdi paylaş", "cio", komut=k))
    assert s1["durum"] == "tamam", s1
    s2 = y.isle(yeni_istek("komut_ekle", dogrula.KOMUT, "şimdi paylaş", "cio", komut=k))
    assert s2["durum"] == "degisiklik_yok"
    belge = json.loads(git(origin, "show", f"main:{dogrula.KOMUT}"))
    assert [x["id"] for x in belge["komutlar"]] == ["a" * 32]


def test_komut_kuyrugu_yama_ile_degismez(ortam):
    y, origin, _, _ = ortam
    once = bas(origin)
    s = y.isle(yeni_istek("yama", dogrula.KOMUT, "sil", "cio", yamalar=[{"yol": ["komutlar"], "yeni": []}]))
    assert s["durum"] == "red"
    assert bas(origin) == once


def test_geri_al_ters_yama_ve_mesaj(ortam):
    y, origin, _, tohum = ortam
    ilk = (tohum / dogrula.AYAR).read_bytes()
    eski = ayar_degeri(tohum, "en_eski_gun")
    yeni = 4 if eski != 4 else 7
    a = yama_istegi(eski, yeni)
    s1 = y.isle(a)
    assert s1["durum"] == "tamam"
    g = yeni_istek("yama", dogrula.AYAR, "geri al", "cio", yamalar=dogrula.ters_yamalar(a["yamalar"]), geri_al=s1["commit"])
    s2 = y.isle(g)
    assert s2["durum"] == "tamam", s2
    assert f"This reverts commit {s1['commit']}." in git(origin, "log", "-1", "--format=%B", "main")
    assert git(origin, "show", f"main:{dogrula.AYAR}") == ilk.decode("utf-8").rstrip("\n")


def test_suresi_dolmus_istek_reddedilir(ortam):
    y, origin, _, tohum = ortam
    once = bas(origin)
    eski = ayar_degeri(tohum, "en_eski_gun")
    s = y.isle(yama_istegi(eski, 4 if eski != 4 else 7, sure=timedelta(seconds=-1)))
    assert s["durum"] == "red" and "süresi" in s["mesaj"]
    assert bas(origin) == once


def test_bozuk_ve_kimligi_tutmayan_istek_dosyalari(ortam):
    y, origin, kuyruk, _ = ortam
    once = bas(origin)
    (kuyruk / "istek" / ("b" * 32 + ".json")).write_text("{bozuk", encoding="utf-8")
    (kuyruk / "istek" / ("c" * 32 + ".json")).write_text(json.dumps({"id": "d" * 32}), encoding="utf-8")
    (kuyruk / "istek" / "kotu-ad.json").write_text("{}", encoding="utf-8")
    y.tur()
    assert json.loads((kuyruk / "sonuc" / ("b" * 32 + ".json")).read_text(encoding="utf-8"))["durum"] == "red"
    assert json.loads((kuyruk / "sonuc" / ("c" * 32 + ".json")).read_text(encoding="utf-8"))["durum"] == "red"
    assert not (kuyruk / "sonuc" / "kotu-ad.json").exists()
    assert not list((kuyruk / "istek").glob("*.json"))
    assert bas(origin) == once


def test_saatlik_sinir(ortam, monkeypatch):
    y, origin, _, tohum = ortam
    monkeypatch.setattr(yazici, "SAATLIK_SINIR", 1)
    eski = ayar_degeri(tohum, "en_eski_gun")
    assert y.isle(yama_istegi(eski, 4 if eski != 4 else 7))["durum"] == "tamam"
    once = bas(origin)
    s = y.isle(yama_istegi(4 if eski != 4 else 7, eski))
    assert s["durum"] == "red" and "sınır" in s["mesaj"]
    assert bas(origin) == once


def test_istemci_durumu_ve_uctan_uca_tur(ortam):
    y, origin, kuyruk, tohum = ortam
    ist = Istemci(kuyruk)
    acik, neden = ist.durum()
    assert not acik and "yazıcı" in neden.lower()
    y.durum_yaz()
    assert ist.durum() == (True, "")
    eski = ayar_degeri(tohum, "en_eski_gun")
    i = yama_istegi(eski, 4 if eski != 4 else 7)
    ist.birak(i)
    y.tur()
    s = ist.sonuc(i["id"])
    assert s and s["durum"] == "tamam" and s["commit"] == bas(origin)
    assert Istemci(None).durum()[0] is False


def test_seyrek_kopyada_eksik_dosya_yeni_dosya_sanilmaz(ortam):
    """Sunucu kopyası seyrek (sparse); izinli dosya kopyanın dışında kalırsa üzerine sıfırdan yazılmamalı."""
    y, origin, _, tohum = ortam
    git(y.depo, "sparse-checkout", "set", "--no-cone", "README.md")
    assert not (y.depo / dogrula.AYAR).exists()
    once = bas(origin)
    eski = ayar_degeri(tohum, "en_eski_gun")
    s = y.isle(yama_istegi(eski, eski + 1))
    assert s["durum"] != "tamam" and "seyrek" in s["mesaj"], s
    assert bas(origin) == once


# ---------------------------------------------------------------- DA #2: çökmede istek kaybolmaz, ikinci kez uygulanmaz
def test_gonderimden_sonra_cokerse_istek_kaybolmaz_ve_yeniden_uygulanmaz(ortam, monkeypatch):
    y, origin, kuyruk, tohum = ortam
    once = bas(origin)
    eski = ayar_degeri(tohum, "en_eski_gun")
    i = yama_istegi(eski, 4 if eski != 4 else 7)
    (kuyruk / "istek" / f"{i['id']}.json").write_text(json.dumps(i), encoding="utf-8")
    asil = y._commit_gonder

    def gonder_sonra_coz(dosya, metin, istek):
        asil(dosya, metin, istek)
        raise KeyboardInterrupt("süreç öldü")            # gönderildi, sonuç yazılmadan çöktü

    monkeypatch.setattr(y, "_commit_gonder", gonder_sonra_coz)
    with pytest.raises(KeyboardInterrupt):
        y.tur()
    assert not (kuyruk / "sonuc" / f"{i['id']}.json").exists()
    assert (kuyruk / "isleniyor" / f"{i['id']}.json").exists()           # istek kaybolmadı
    yeni = yazici.Yazici(y.depo, kuyruk)                                   # servis yeniden başladı
    assert yeni.tur() == 1
    s = json.loads((kuyruk / "sonuc" / f"{i['id']}.json").read_text(encoding="utf-8"))
    assert s["durum"] == "tamam" and s["commit"] == bas(origin), s
    assert len(git(origin, "rev-list", f"{once}..main").splitlines()) == 1  # ikinci kez uygulanmadı
    assert not list((kuyruk / "isleniyor").glob("*.json"))


def test_islemeden_once_cokerse_istek_yeniden_islenir(ortam, monkeypatch):
    y, origin, kuyruk, tohum = ortam
    once = bas(origin)
    eski = ayar_degeri(tohum, "en_eski_gun")
    i = yama_istegi(eski, 4 if eski != 4 else 7)
    (kuyruk / "istek" / f"{i['id']}.json").write_text(json.dumps(i), encoding="utf-8")

    def coz(istek, **kw):
        raise KeyboardInterrupt("süreç öldü")

    monkeypatch.setattr(y, "isle", coz)
    with pytest.raises(KeyboardInterrupt):
        y.tur()
    yeni = yazici.Yazici(y.depo, kuyruk)
    assert yeni.tur() == 1
    s = json.loads((kuyruk / "sonuc" / f"{i['id']}.json").read_text(encoding="utf-8"))
    assert s["durum"] == "tamam", s
    assert len(git(origin, "rev-list", f"{once}..main").splitlines()) == 1


def test_beklenmeyen_hata_sonuc_yazar_dongu_kilitlenmez(ortam, monkeypatch):
    y, _, kuyruk, tohum = ortam
    eski = ayar_degeri(tohum, "en_eski_gun")
    i = yama_istegi(eski, 4 if eski != 4 else 7)
    (kuyruk / "istek" / f"{i['id']}.json").write_text(json.dumps(i), encoding="utf-8")
    monkeypatch.setattr(y, "isle", lambda istek, **kw: 1 / 0)
    assert y.tur() == 1
    s = json.loads((kuyruk / "sonuc" / f"{i['id']}.json").read_text(encoding="utf-8"))
    assert s["durum"] == "hata" and not list((kuyruk / "isleniyor").glob("*.json"))
