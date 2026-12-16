"""DA #3: gönderi defteri depoya yazılamazsa adım kırmızı olur, kayıt yedek dala konur, sonraki tur önce uzlaştırır
ve aynı öğeyi ikinci kez yüklemez."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import defter_gonder as dg  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git yok")
DEFTER = "sosyal/gonderilenler.json"
SONUC = "sosyal/panel-komut-sonuc.json"


def git(depo, *arg):
    return subprocess.run(["git", "-C", str(depo), *arg], capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout.strip()


def ayarla(d):
    for k, v in (("core.autocrlf", "false"), ("user.name", "d"), ("user.email", "d@example.invalid"),
                 ("commit.gpgsign", "false")):
        git(d, "config", k, v)


def yaz(d, yol, veri):
    p = Path(d) / yol
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(veri, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def oku(d, yol):
    return json.loads((Path(d) / yol).read_text(encoding="utf-8"))


@pytest.fixture()
def depo(tmp_path, monkeypatch):
    monkeypatch.setattr(dg.time, "sleep", lambda s: None)
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(origin)], check=True)
    tohum = tmp_path / "tohum"
    subprocess.run(["git", "init", "--quiet", "-b", "main", str(tohum)], check=True)
    ayarla(tohum)
    yaz(tohum, DEFTER, {"eski|tr|youtube|short": {"durum": "tamam", "id": "eski"}})
    yaz(tohum, SONUC, {"surum": 1, "_aciklama": "x", "sonuclar": {}})
    git(tohum, "add", "-A")
    git(tohum, "commit", "--quiet", "-m", "tohum")
    git(tohum, "remote", "add", "origin", str(origin))
    git(tohum, "push", "--quiet", "origin", "main")
    is_kopya = tmp_path / "is"
    subprocess.run(["git", "clone", "--quiet", str(origin), str(is_kopya)], check=True)
    ayarla(is_kopya)
    return origin, tohum, is_kopya


def ana_dali_kilitle(origin):
    kanca = Path(origin) / "hooks" / "pre-receive"
    kanca.write_text("#!/bin/sh\nwhile read eski yeni ad; do [ \"$ad\" = refs/heads/main ] && exit 1; done\nexit 0\n",
                     encoding="utf-8", newline="\n")
    kanca.chmod(0o755)


def yeni_kayit(is_kopya, anahtar="klip-1|tr|youtube|short", durum="tamam"):
    d = oku(is_kopya, DEFTER)
    d[anahtar] = {"durum": durum, "id": anahtar.split("|")[0]}
    yaz(is_kopya, DEFTER, d)
    git(is_kopya, "add", DEFTER)
    git(is_kopya, "commit", "--quiet", "-m", "sosyal: gönderi kaydı")


def test_normal_gonderim_basarili(depo):
    origin, _, is_kopya = depo
    yeni_kayit(is_kopya)
    assert dg.gonder(is_kopya, "1") == 0
    assert git(origin, "rev-parse", "main") == git(is_kopya, "rev-parse", "HEAD")


def test_araya_commit_girerse_yeniden_tabanlanir(depo):
    origin, tohum, is_kopya = depo
    yeni_kayit(is_kopya)
    (Path(tohum) / "README.md").write_text("bot\n", encoding="utf-8")
    git(tohum, "add", "-A")
    git(tohum, "commit", "--quiet", "-m", "bot")
    git(tohum, "push", "--quiet", "origin", "main")
    assert dg.gonder(is_kopya, "2") == 0
    assert "klip-1|tr|youtube|short" in json.loads(git(origin, "show", f"main:{DEFTER}"))


def test_gonderim_hep_basarisizsa_kirmizi_ve_yedek_dal(depo):
    origin, _, is_kopya = depo
    ana_dali_kilitle(origin)
    yeni_kayit(is_kopya)
    assert dg.gonder(is_kopya, "77") == 1                          # adım kırmızı (sessizce 0 değil)
    yedek = json.loads(git(origin, "show", f"{dg.YEDEK_ON}77:{DEFTER}"))
    assert yedek["klip-1|tr|youtube|short"]["durum"] == "tamam"   # kayıt kaybolmadı


def test_sonraki_tur_uzlastirir_ve_ayni_ogeyi_yeniden_yuklemez(depo, tmp_path):
    origin, _, is_kopya = depo
    ana_dali_kilitle(origin)
    yeni_kayit(is_kopya)
    yeni_kayit(is_kopya, "klip-2|tr|youtube|short", durum="niyet")
    assert dg.gonder(is_kopya, "78") == 1
    (Path(origin) / "hooks" / "pre-receive").unlink()               # geçici arıza geçti
    sonraki = tmp_path / "sonraki"
    subprocess.run(["git", "clone", "--quiet", str(origin), str(sonraki)], check=True)
    ayarla(sonraki)
    assert "klip-1|tr|youtube|short" not in oku(sonraki, DEFTER)  # yeni tur kaydı görmüyordu (eski hata)
    assert dg.uzlas(sonraki) == 0
    d = oku(sonraki, DEFTER)
    assert d["klip-1|tr|youtube|short"]["durum"] == "tamam" and d["klip-2|tr|youtube|short"]["durum"] == "niyet"
    import sosyal_yayinla as sy
    assert sy._sayilir(d["klip-1|tr|youtube|short"]) and sy._sayilir(d["klip-2|tr|youtube|short"])
    assert "klip-1|tr|youtube|short" in json.loads(git(origin, "show", f"main:{DEFTER}"))
    assert dg.uzlas(sonraki) == 0                                     # ikinci uzlaştırma etkisiz
    assert git(origin, "rev-list", "--count", "main") == git(sonraki, "rev-list", "--count", "HEAD")


def test_uzlastirma_guclu_durumu_korur(depo, tmp_path):
    origin, tohum, is_kopya = depo
    ana_dali_kilitle(origin)
    yeni_kayit(is_kopya, "klip-3|tr|youtube|short", durum="niyet")
    assert dg.gonder(is_kopya, "79") == 1
    (Path(origin) / "hooks" / "pre-receive").unlink()
    git(tohum, "pull", "--quiet", "origin", "main")
    d = oku(tohum, DEFTER)
    d["klip-3|tr|youtube|short"] = {"durum": "tamam", "id": "klip-3", "url": "u"}   # sonraki tur tamamlamıştı
    yaz(tohum, DEFTER, d)
    git(tohum, "commit", "--quiet", "-am", "tamamlandı")
    git(tohum, "push", "--quiet", "origin", "main")
    sonraki = tmp_path / "s2"
    subprocess.run(["git", "clone", "--quiet", str(origin), str(sonraki)], check=True)
    ayarla(sonraki)
    assert dg.uzlas(sonraki) == 0
    assert oku(sonraki, DEFTER)["klip-3|tr|youtube|short"]["durum"] == "tamam"


def test_yedek_dal_okunamazsa_tur_yayin_yapmadan_kirmizi(depo, monkeypatch):
    origin, _, is_kopya = depo
    ana_dali_kilitle(origin)
    yeni_kayit(is_kopya)
    assert dg.gonder(is_kopya, "80") == 1
    asil = dg._git

    def bozuk(depo_, *arg, **kw):
        if arg and arg[0] == "fetch":
            raise dg.GitHatasi("ağ yok")
        return asil(depo_, *arg, **kw)

    monkeypatch.setattr(dg, "_git", bozuk)
    assert dg.uzlas(is_kopya) == 1


def test_is_akisi_sessiz_donguyu_kullanmaz_ve_once_uzlastirir():
    import yaml
    wf = yaml.safe_load((ROOT / ".github/workflows/sosyal.yml").read_text(encoding="utf-8"))
    adimlar = wf["jobs"]["paylas"]["steps"]
    adlar = [a.get("name", "") for a in adimlar]
    uz = adlar.index("Bekleyen gönderi kaydını uzlaştır")
    assert uz < adlar.index("Kuyruk kartlarını üret ve yayına al")
    assert all("sosyal_yayinla.py" not in a.get("run", "") for a in adimlar[:uz])
    kayit = adimlar[adlar.index("Gönderi kaydını depoya yaz")]["run"]
    assert "defter_gonder.py gonder" in kayit and "&& break; sleep 5; done" not in kayit
