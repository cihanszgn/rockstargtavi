"""Sabit sürüm panel ajanı: kod gözden geçirilmiş commit'ten, veri ana çalışma kopyasından (tools/panel_ajan_sabit.py)."""
import json
import os
import pathlib
import subprocess
import sys
import textwrap

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))

import panel_ajan_sabit as pas  # noqa: E402

pytestmark = pytest.mark.skipif(os.name != "nt", reason="bağlantı noktası (junction) yalnız Windows'ta")

AJAN_ESKI = textwrap.dedent('''
    import json, os, pathlib, sys
    SURUM = "eski"
    def main(argv=None):
        print(json.dumps({"surum": SURUM, "dosya": str(pathlib.Path(__file__).resolve()), "cwd": os.getcwd(),
                          "git_dir": os.environ.get("GIT_DIR"), "git_is": os.environ.get("GIT_WORK_TREE"),
                          "manifest": os.environ.get("KLIP_MANIFEST"), "arg": sys.argv[1:]}))
        return 0
    if __name__ == "__main__":
        raise SystemExit(main())
''')


def _git(depo, *arg, ortam=None):
    return subprocess.run(["git", *arg], cwd=str(depo), capture_output=True, text=True, check=True,
                          env=ortam).stdout.strip()


@pytest.fixture()
def depo(tmp_path):
    d = tmp_path / "depo"
    (d / "tools").mkdir(parents=True)
    (d / "data").mkdir()
    (d / "otomasyon").mkdir()
    (d / "panel").mkdir()
    _git(tmp_path, "init", "-q", "-b", "main", str(d))
    _git(d, "config", "user.email", "t@t")
    _git(d, "config", "user.name", "t")
    _git(d, "config", "core.autocrlf", "false")
    (d / "tools" / "panel_ajan.py").write_text(AJAN_ESKI, encoding="utf-8")
    (d / "data" / "klipler.json").write_text("{}\n", encoding="utf-8")
    (d / "otomasyon" / "stiller.json").write_text("{}\n", encoding="utf-8")
    (d / "panel" / "__init__.py").write_text("KURAL = 'yayin'\n", encoding="utf-8")
    _git(d, "add", "-A")
    _git(d, "commit", "-qm", "yayin")
    yayin = _git(d, "rev-parse", "HEAD")
    (d / "tools" / "panel_ajan.py").write_text(AJAN_ESKI.replace('"eski"', '"GELISTIRME"'), encoding="utf-8")
    (d / "panel" / "__init__.py").write_text("KURAL = 'gelistirme'\n", encoding="utf-8")
    _git(d, "commit", "-qam", "gelistirme")
    return d, yayin


def test_kod_committen_veri_ana_kopyadan(depo, tmp_path):
    d, yayin = depo
    pin = pas.kur(yayin, depo=d, hedef_kok=tmp_path / "sabit")
    assert pin.name == yayin[:12]
    assert "eski" in (pin / "tools" / "panel_ajan.py").read_text(encoding="utf-8")
    assert not (pin / ".git").exists()
    assert not os.path.isjunction(pin / "panel")                         # panel/ kural modülleri de koddur
    assert "yayin" in (pin / "panel" / "__init__.py").read_text(encoding="utf-8")
    for ad in ("data", "otomasyon"):
        assert (pin / ad).resolve() == (d / ad).resolve()
    (d / "data" / "yeni.json").write_text("1", encoding="utf-8")          # veri tek kopya: ana kopyaya yazılan görünür
    assert (pin / "data" / "yeni.json").read_text(encoding="utf-8") == "1"
    bilgi = json.loads((pin / "pin.json").read_text(encoding="utf-8"))
    assert bilgi["sha"] == yayin and pathlib.Path(bilgi["veri"]).resolve() == d.resolve()


def test_baslatici_sabit_kodu_ana_depo_ortamiyla_calistirir(depo, tmp_path):
    d, yayin = depo
    pin = pas.kur(yayin, depo=d, hedef_kok=tmp_path / "sabit")
    ortam = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run([sys.executable, str(pin / pas.BASLATICI), "x"], cwd=str(tmp_path), capture_output=True,
                       text=True, env={**ortam, "KOMIXI_PANEL_DIZIN": str(tmp_path / "panel")})
    assert r.returncode == 0, r.stderr
    c = json.loads(r.stdout.strip().splitlines()[-1])
    assert c["surum"] == f"eski+{yayin[:12]}"
    assert pathlib.Path(c["dosya"]).parent == (pin / "tools").resolve()
    assert pathlib.Path(c["cwd"]).resolve() == pin.resolve()
    assert pathlib.Path(c["git_dir"]).resolve() == (d / ".git").resolve()
    assert pathlib.Path(c["git_is"]).resolve() == d.resolve()
    assert pathlib.Path(c["manifest"]).resolve() == (d / "data" / "klipler.json").resolve()
    assert c["arg"] == ["x"]


def test_ajan_ortaminda_manifest_commit_ana_depoya_gider(depo, tmp_path):
    """Ajanın `git add -- <KLIP_MANIFEST>` adımı sabit klasörden (cwd) ana depoya işler; bağlantı yolu git'e verilmez."""
    d, yayin = depo
    pin = pas.kur(yayin, depo=d, hedef_kok=tmp_path / "sabit")
    ortam = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, **pas.ajan_ortami(d, yayin)}
    (pin / "data" / "klipler.json").write_text('{"a": 1}\n', encoding="utf-8")
    _git(pin, "add", "--", ortam["KLIP_MANIFEST"], ortam=ortam)
    _git(pin, "commit", "-qm", "manifest", "--", ortam["KLIP_MANIFEST"], ortam=ortam)
    assert _git(d, "log", "-1", "--format=%s") == "manifest"
    assert _git(d, "show", "HEAD:data/klipler.json") == '{"a": 1}'
    uzak = tmp_path / "uzak.git"                                          # pull --rebase --autostash + push de aynı yoldan
    _git(tmp_path, "init", "-q", "--bare", str(uzak))
    _git(d, "remote", "add", "origin", str(uzak))
    _git(d, "push", "-q", "-u", "origin", "main")
    (d / "otomasyon" / "stiller.json").write_text('{"b": 2}\n', encoding="utf-8")   # kirli dosya: autostash korur
    _git(pin, "pull", "-q", "--rebase", "--autostash", ortam=ortam)
    _git(pin, "push", "-q", ortam=ortam)
    assert _git(d, "ls-remote", "origin", "main").split()[0] == _git(d, "rev-parse", "HEAD")
    assert _git(d, "log", "-1", "--format=%s", "origin/main") == "manifest"
    assert (d / "otomasyon" / "stiller.json").read_text(encoding="utf-8") == '{"b": 2}\n'
    assert "eski" in (pin / "tools" / "panel_ajan.py").read_text(encoding="utf-8")  # sabit kod ezilmedi


def test_olmayan_commit_reddedilir_ve_yarim_klasor_kalmaz(depo, tmp_path):
    d, _ = depo
    with pytest.raises(pas.Hata):
        pas.kur("0" * 40, depo=d, hedef_kok=tmp_path / "sabit")
    assert not any((tmp_path / "sabit").glob("*")) if (tmp_path / "sabit").exists() else True


def test_kurulu_klasor_baska_sha_ile_ezilmez(depo, tmp_path):
    d, yayin = depo
    pin = pas.kur(yayin, depo=d, hedef_kok=tmp_path / "sabit")
    (pin / "tools" / "panel_ajan.py").write_text("bozuk", encoding="utf-8")
    with pytest.raises(pas.Hata):                                         # elle bozulan sabit kod sessizce kullanılmaz
        pas.dogrula(pin, depo=d)


KILIT_TUT = textwrap.dedent('''
    import pathlib, sys, time
    sys.path[:0] = [sys.argv[1], str(pathlib.Path(sys.argv[1]).parent)]
    import klip_kilit as kl, json_guvenli as jg
    yol = pathlib.Path(sys.argv[2])
    with kl.Kilit(yol.parent, "A"), jg.kilit(yol):
        print("tutuyor", flush=True)
        sys.stdin.readline()
''')
KILIT_DENE = textwrap.dedent('''
    import pathlib, sys, threading
    sys.path[:0] = [sys.argv[1], str(pathlib.Path(sys.argv[1]).parent)]
    import klip_kilit as kl, json_guvenli as jg
    yol = pathlib.Path(sys.argv[2])
    try:
        kl.Kilit(yol.parent, "B").al()
        print("klip-kilidi-alindi")
    except kl.KilitDolu:
        print("klip-kilidi-dolu")
    t = threading.Thread(target=lambda: (jg.kilit(yol).__enter__(), print("json-kilidi-alindi", flush=True)), daemon=True)
    t.start(); t.join(3)
    if t.is_alive():
        print("json-kilidi-dolu")
''')


def test_iki_surec_ayni_kilidi_ana_ve_sabit_yoldan_paylasir(depo, tmp_path):
    """Günlük tur ana yolu, ajan sabit klasördeki bağlantı yolunu kullanır; kilit iki yoldan da aynı dosyadır."""
    d, yayin = depo
    pin = pas.kur(yayin, depo=d, hedef_kok=tmp_path / "sabit")
    araclar = str(KOK / "tools")
    (tmp_path / "tut.py").write_text(KILIT_TUT, encoding="utf-8")
    (tmp_path / "dene.py").write_text(KILIT_DENE, encoding="utf-8")
    a = subprocess.Popen([sys.executable, str(tmp_path / "tut.py"), araclar, str(d / "data" / "klipler.json")],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert a.stdout.readline().strip() == "tutuyor"
        r = subprocess.run([sys.executable, str(tmp_path / "dene.py"), araclar, str(pin / "data" / "klipler.json")],
                           capture_output=True, text=True, timeout=60)
        assert r.stdout.split() == ["klip-kilidi-dolu", "json-kilidi-dolu"], r.stdout + r.stderr
    finally:
        a.communicate("\n", timeout=30)
    r = subprocess.run([sys.executable, str(tmp_path / "dene.py"), araclar, str(pin / "data" / "klipler.json")],
                       capture_output=True, text=True, timeout=60)
    assert r.stdout.split() == ["klip-kilidi-alindi", "json-kilidi-alindi"], r.stdout + r.stderr


ESKI_TUT = textwrap.dedent('''
    import json, os, pathlib, sys, time
    yol = pathlib.Path(sys.argv[1]) / "klip-cikar.kilit"     # eski biçim: .guard yok, yalnız O_EXCL dosya + pid
    fd = os.open(str(yol), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "sahip": "eski-otomatik", "zaman": time.strftime("%Y-%m-%d %H:%M:%S")}, f)
    print("tutuyor", flush=True)
    sys.stdin.readline()
    yol.unlink()
''')


def test_eski_bicim_kilit_sahibi_yasarken_sabit_ajan_bekler_calmaz(depo, tmp_path):
    """04:00'te başlayan günlük tur eski kilidi (.guard'sız) tutuyor: sabit ajan beklemeli, kilidi çalmamalı."""
    d, yayin = depo
    pin = pas.kur(yayin, depo=d, hedef_kok=tmp_path / "sabit")
    araclar = str(KOK / "tools")
    (tmp_path / "eski.py").write_text(ESKI_TUT, encoding="utf-8")
    (tmp_path / "dene.py").write_text(KILIT_DENE, encoding="utf-8")
    a = subprocess.Popen([sys.executable, str(tmp_path / "eski.py"), str(d / "data")],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert a.stdout.readline().strip() == "tutuyor"
        r = subprocess.run([sys.executable, str(tmp_path / "dene.py"), araclar, str(pin / "data" / "klipler.json")],
                           capture_output=True, text=True, timeout=60)
        assert r.stdout.split()[0] == "klip-kilidi-dolu", r.stdout + r.stderr
        sahip = json.loads((d / "data" / "klip-cikar.kilit").read_text(encoding="utf-8"))
        assert sahip["sahip"] == "eski-otomatik" and sahip["pid"] == a.pid   # dosya yerinde, sahibi değişmedi
    finally:
        a.communicate("\n", timeout=30)
    r = subprocess.run([sys.executable, str(tmp_path / "dene.py"), araclar, str(pin / "data" / "klipler.json")],
                       capture_output=True, text=True, timeout=60)
    assert r.stdout.split()[0] == "klip-kilidi-alindi", r.stdout + r.stderr


def test_mesgul_ajan_yeniden_baslatilmaz(monkeypatch):
    monkeypatch.setattr(pas, "ajan_surecleri", lambda: [{"pid": 7, "cocuk": ["ffmpeg.exe"]}])
    assert pas.mesgul_nedeni() == "ajan alt süreç çalıştırıyor: ffmpeg.exe"
    monkeypatch.setattr(pas, "ajan_surecleri", lambda: [{"pid": 7, "cocuk": []}])
    assert pas.mesgul_nedeni() is None
