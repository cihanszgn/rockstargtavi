"""Panel ajanını gözden geçirilmiş bir commit'e sabitler: kod sabit klasörden, veri ana çalışma kopyasından.

Neden: zamanlanmış görev `Komixi Panel Ajani` ana çalışma kopyasındaki `tools/panel_ajan.py`'yi çalıştırıyordu;
ana kopyada başka işlerin yayınlanmamış kodu durur ve her yeniden başlatma onu yükler. Bu araç ajanın KODUNU bir
commit'e çiver; VERİ (klipler, manifest, stiller, yayıncılar, kuyruk, sırlar, git) tek gerçek kopya olarak ana
kopyada kalır ve günlük `klip_otomatik.py` ile aynı kilit dosyalarını paylaşır.

Sabit klasör `<hedef>/<sha12>/`:
  tools/ panel/ `git archive <sha> tools panel` (salt kod; elle değişirse `dogrula` reddeder)
  <diğer>/      ana kopyanın her üst klasörüne NTFS bağlantı noktası (junction): data, sosyal, otomasyon, ...
  baslat.py     ortamı kurar (GIT_DIR, GIT_WORK_TREE, KLIP_MANIFEST ana kopyaya) ve sabit panel_ajan'ı çalıştırır
  pin.json      sha, veri kökü, tools dosyalarının SHA-256 özetleri

Komutlar (görev adı, yollar varsayılan):
  py panel_ajan_sabit.py kur   <sha>    klasörü kurar ve doğrular, görevi değiştirmez
  py panel_ajan_sabit.py gec   <sha>    kur + ajan boşta ise görevi bu klasöre çevirir ve ajanı yeniden başlatır
  py panel_ajan_sabit.py geri           görevi bir önceki yedeğine döndürür ve ajanı yeniden başlatır
  py panel_ajan_sabit.py durum          görev komutu, çalışan ajan, sabit sürüm
Bağlantı noktası git'e verilmez (git junction yolunu depo dışı sayar); git yolları ana kopyadan gelir.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import time

BASLATICI = "baslat.py"
BILGI = "pin.json"
GOREV = "Komixi Panel Ajani"
VARSAYILAN_DEPO = pathlib.Path(r"C:\Cihan.Ai\03-Web\rockstargtavi")
VARSAYILAN_HEDEF = pathlib.Path(r"C:\Cihan.Ai\03-Web\rockstargtavi-panel-ajan")
YEDEK = pathlib.Path(r"C:\Cihan.Ai\_yedek\panel-ajan-gorev")
KOD = ("tools", "panel")              # ajanın içe aktardığı kod: commit'ten sabitlenir (panel/ kural modülleri)
BAGLANMAZ = {*KOD, ".git"}             # .git asla bağlanmaz (git ana dizini sabit kodu ezebilir)
PY = r"C:\Users\cihan\AppData\Local\Programs\Python\Launcher\py.exe"
GIZLI = os.environ.get("SystemRoot", r"C:\Windows") + r"\System32\conhost.exe"
OLUSTURMA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Hata(Exception):
    pass


def _temiz_ortam() -> dict:
    return {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}


def _git(depo: pathlib.Path, *arg: str, ikili: bool = False):
    r = subprocess.run(["git", *arg], cwd=str(depo), capture_output=True, env=_temiz_ortam(),
                       creationflags=OLUSTURMA)
    if r.returncode != 0:
        raise Hata(f"git {' '.join(arg[:2])}: {r.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return r.stdout if ikili else r.stdout.decode("utf-8", "replace").strip()


def depo_bul() -> pathlib.Path:
    """Bu dosya bir git çalışma ağacındaysa ana kopya (ortak .git'in sahibi); değilse varsayılan."""
    try:
        ortak = _git(pathlib.Path(__file__).resolve().parent, "rev-parse", "--path-format=absolute",
                     "--git-common-dir")
        return pathlib.Path(ortak).parent
    except (Hata, OSError):
        return VARSAYILAN_DEPO


def tam_sha(depo: pathlib.Path, sha: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}", sha or ""):
        raise Hata(f"commit SHA bekleniyor: {sha!r}")
    try:
        return _git(depo, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
    except Hata:
        raise Hata(f"commit bulunamadı: {sha}") from None


def ajan_ortami(depo: pathlib.Path, sha: str) -> dict:
    depo = pathlib.Path(depo).resolve()
    return {"GIT_DIR": str(depo / ".git"), "GIT_WORK_TREE": str(depo),
            "KLIP_MANIFEST": str(depo / "data" / "klipler.json"), "KOMIXI_AJAN_SABIT_SHA": sha}


BASLATICI_METNI = '''\
"""Sabit panel ajanı başlatıcısı (tools/panel_ajan_sabit.py yazdı; elle değiştirme)."""
import os, pathlib, sys

PIN = pathlib.Path(__file__).resolve().parent
SHA = {sha!r}
os.environ.update({ortam!r})
os.chdir(PIN)
sys.path[:0] = [str(PIN / "tools"), str(PIN)]
import panel_ajan  # noqa: E402

panel_ajan.SURUM = f"{{panel_ajan.SURUM}}+{{SHA[:12]}}"
sys.exit(panel_ajan.main())
'''

# Sabit kodu yükler, ana kopyadan modül gelmediğini denetler; ajanı başlatmaz.
DUMAN = '''\
import json, os, pathlib, sys
KOD = {kod!r}
pin = pathlib.Path(sys.argv[1]).resolve(); depo = pathlib.Path(sys.argv[2]).resolve()
os.chdir(pin); sys.path[:0] = [str(pin / "tools"), str(pin)]
import panel_ajan
kotu = []
for ad, m in list(sys.modules.items()):
    f = getattr(m, "__file__", None)
    if not f:
        continue
    y = pathlib.Path(f).resolve()
    if y.is_relative_to(depo) or (y.is_relative_to(pin) and not any(y.is_relative_to(pin / k) for k in KOD)):
        kotu.append(f"{ad}={y}")
print(json.dumps({"surum": getattr(panel_ajan, "SURUM", None), "kotu": kotu}))
'''


def _ozetler(pin: pathlib.Path) -> dict:
    o = {}
    for k in KOD:
        for y in sorted((pin / k).rglob("*")):
            if y.is_file() and "__pycache__" not in y.parts:
                o[y.relative_to(pin).as_posix()] = hashlib.sha256(y.read_bytes()).hexdigest()
    return o


def _baglanti(hedef: pathlib.Path, kaynak: pathlib.Path) -> None:
    try:
        import _winapi
        _winapi.CreateJunction(str(kaynak), str(hedef))
    except (ImportError, AttributeError):
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(hedef), str(kaynak)], capture_output=True,
                           creationflags=OLUSTURMA)
        if r.returncode != 0:
            raise Hata(f"bağlantı kurulamadı: {hedef.name}") from None


def _baglanti_mi(y: pathlib.Path) -> bool:
    return os.path.isjunction(y) or y.is_symlink()


def _yari_sil(y: pathlib.Path) -> None:
    """Yarım kalan KENDİ yapım klasörünü kaldırır. Bağlantı noktaları önce yalnız bağlantı olarak sökülür,
    böylece silme asla ana kopyadaki veriye geçmez."""
    if not y.exists():
        return
    for c in y.iterdir():
        if _baglanti_mi(c):
            os.rmdir(c)
    if any(_baglanti_mi(c) for c in y.rglob("*")):
        raise Hata(f"yarım klasörde beklenmeyen bağlantı: {y}")
    shutil.rmtree(y)


def kur(sha: str, depo: pathlib.Path | None = None, hedef_kok: pathlib.Path | None = None) -> pathlib.Path:
    depo = pathlib.Path(depo or depo_bul()).resolve()
    hedef_kok = pathlib.Path(hedef_kok or VARSAYILAN_HEDEF)
    tam = tam_sha(depo, sha)
    pin = hedef_kok / tam[:12]
    if pin.exists():
        dogrula(pin, depo=depo)
        return pin
    hedef_kok.mkdir(parents=True, exist_ok=True)
    yapim = hedef_kok / f".{tam[:12]}.yapim-{os.getpid()}"
    _yari_sil(yapim)
    try:
        yapim.mkdir()
        kod = [k for k in KOD if _git(depo, "ls-tree", "--name-only", tam, k)]
        arsiv = _git(depo, "archive", "--format=tar", tam, *kod, ikili=True)
        with tarfile.open(fileobj=io.BytesIO(arsiv)) as t:
            t.extractall(yapim, filter="data")
        if not (yapim / "tools" / "panel_ajan.py").is_file():
            raise Hata(f"{tam[:12]} içinde tools/panel_ajan.py yok")
        for c in sorted(depo.iterdir()):
            if c.is_dir() and c.name not in BAGLANMAZ and not _baglanti_mi(c):
                _baglanti(yapim / c.name, c)
        (yapim / BASLATICI).write_text(BASLATICI_METNI.format(sha=tam, ortam=ajan_ortami(depo, tam)),
                                       encoding="utf-8")
        bilgi = {"sha": tam, "veri": str(depo), "kuruldu": _dt.datetime.now().isoformat(timespec="seconds"),
                 "ozet": _ozetler(yapim)}
        (yapim / BILGI).write_text(json.dumps(bilgi, ensure_ascii=False, indent=1), encoding="utf-8")
        r = subprocess.run([sys.executable, "-c", DUMAN.replace("{kod!r}", repr(KOD)), str(yapim), str(depo)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=180, env=_temiz_ortam(),
                           creationflags=OLUSTURMA)
        if r.returncode != 0:
            raise Hata(f"sabit kod yüklenemedi: {r.stderr.strip()[-400:]}")
        sonuc = json.loads(r.stdout.strip().splitlines()[-1])
        if sonuc["kotu"]:
            raise Hata("ana kopyadan modül yüklendi: " + "; ".join(sonuc["kotu"][:5]))
        for k in KOD:
            _pycache_temizle(yapim / k)
        os.rename(yapim, pin)
    except BaseException:
        _yari_sil(yapim)
        raise
    return pin


def _pycache_temizle(tools: pathlib.Path) -> None:
    for y in list(tools.rglob("__pycache__")):
        shutil.rmtree(y, ignore_errors=True)


def dogrula(pin: pathlib.Path, depo: pathlib.Path | None = None) -> dict:
    pin = pathlib.Path(pin)
    try:
        bilgi = json.loads((pin / BILGI).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Hata(f"{pin}: {BILGI} okunamadı") from None
    if depo is not None and pathlib.Path(bilgi["veri"]).resolve() != pathlib.Path(depo).resolve():
        raise Hata(f"{pin}: başka bir ana kopyaya bağlı ({bilgi['veri']})")
    simdi = _ozetler(pin)
    if simdi != bilgi["ozet"]:
        farkli = sorted(set(simdi.items()) ^ set(bilgi["ozet"].items()))
        raise Hata(f"{pin.name}: sabit kod değişmiş: " + ", ".join(sorted({a for a, _ in farkli}))[:300])
    veri = pathlib.Path(bilgi["veri"]).resolve()
    for c in pin.iterdir():
        if _baglanti_mi(c) and c.resolve() != (veri / c.name).resolve():
            raise Hata(f"{pin.name}: {c.name} yanlış yere bağlı")
    for c in veri.iterdir():
        if c.is_dir() and c.name not in BAGLANMAZ and not _baglanti_mi(c) and not (pin / c.name).exists():
            raise Hata(f"{pin.name}: ana kopyada yeni klasör var ({c.name}); sabit klasörü yeniden kurun")
    if (pin / ".git").exists():
        raise Hata(f"{pin.name}: .git olmamalı")
    return bilgi


# ---------- süreçler ve görev ----------

def _ps(komut: str, zaman_asimi: float = 120) -> str:
    import base64
    kod = base64.b64encode(komut.encode("utf-16-le")).decode("ascii")      # tırnaklar komut satırında bozulmasın
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", kod],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=zaman_asimi,
                       creationflags=OLUSTURMA)
    if r.returncode != 0:
        raise Hata(f"powershell: {r.stderr.strip()[-400:]}")
    return r.stdout


AJAN_KALIP = re.compile(r"tools[\\/]panel_ajan\.py|rockstargtavi-panel-ajan[\\/][0-9a-f]{12}[\\/]baslat\.py", re.I)


def _surecler() -> list[dict]:
    cikti = _ps("[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Process | "
                "Select-Object ProcessId,ParentProcessId,Name,CommandLine | ConvertTo-Json -Compress")
    v = json.loads(cikti or "[]")
    return v if isinstance(v, list) else [v]


def ajan_surecleri() -> list[dict]:
    """Çalışan ajan python süreçleri ve alt süreçlerinin adları (conhost hariç)."""
    tum = _surecler()
    sonuc = []
    for p in tum:
        if (p.get("Name") or "").lower() in ("python.exe", "pythonw.exe") and AJAN_KALIP.search(
                p.get("CommandLine") or "") and "anahtar-uret" not in (p.get("CommandLine") or ""):
            cocuk = [c["Name"] for c in tum if c.get("ParentProcessId") == p["ProcessId"]
                     and (c.get("Name") or "").lower() != "conhost.exe"]
            sonuc.append({"pid": p["ProcessId"], "ust": p.get("ParentProcessId"), "komut": p.get("CommandLine"),
                          "cocuk": cocuk})
    return sonuc


def panel_dizini() -> pathlib.Path:
    return pathlib.Path(os.environ.get("KOMIXI_PANEL_DIZIN") or pathlib.Path.home() / ".icerik-paneli")


def mesgul_nedeni() -> str | None:
    for p in ajan_surecleri():
        if p["cocuk"]:
            return "ajan alt süreç çalıştırıyor: " + ", ".join(p["cocuk"])
    try:
        giden = json.loads((panel_dizini() / "giden.json").read_text(encoding="utf-8") or "[]")
    except (OSError, ValueError):
        giden = []
    if giden:
        return f"gönderilmeyi bekleyen {len(giden)} sonuç var (giden.json)"
    return None


def gorev_xml() -> str:
    return _ps(f"[Console]::OutputEncoding=[Text.Encoding]::UTF8; Export-ScheduledTask -TaskName '{GOREV}'")


def _xml_yedekle(etiket: str) -> pathlib.Path:
    YEDEK.mkdir(parents=True, exist_ok=True)
    y = YEDEK / f"{time.strftime('%Y%m%d-%H%M%S')}-{etiket}.xml"
    y.write_text(gorev_xml(), encoding="utf-16")
    return y


def _gunluk_boyu() -> int:
    try:
        return (panel_dizini() / "ajan.log").stat().st_size
    except OSError:
        return 0


def _gunluk_sonu(n: int = 4000, baslangic: int | None = None) -> str:
    try:
        with open(panel_dizini() / "ajan.log", "rb") as f:
            f.seek(0, 2)
            f.seek(min(baslangic, f.tell()) if baslangic is not None else max(0, f.tell() - n))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _yeniden_baslat(beklenen: str, bekle_sn: float = 120) -> dict:
    eski = ajan_surecleri()
    _ps(f"Stop-ScheduledTask -TaskName '{GOREV}' -ErrorAction SilentlyContinue")
    for p in eski:
        _ps(f"Stop-Process -Id {int(p['pid'])} -Force -ErrorAction SilentlyContinue")
    for _ in range(30):
        if not ajan_surecleri():
            break
        time.sleep(1)
    else:
        raise Hata("eski ajan durmadı")
    once = _gunluk_boyu()
    _ps(f"Start-ScheduledTask -TaskName '{GOREV}'")
    son = time.time() + bekle_sn
    while time.time() < son:
        time.sleep(3)
        yeni = [p for p in ajan_surecleri() if beklenen.lower() in (p["komut"] or "").lower()]
        gunluk = _gunluk_sonu(baslangic=once)
        m = re.search(r"ajan başladı \(sürüm ([^,]+), pid (\d+)\)", gunluk)
        if yeni and m:
            return {"pid": [p["pid"] for p in yeni], "surum": m.group(1), "komut": yeni[0]["komut"]}
    raise Hata(f"ajan {bekle_sn:.0f} sn içinde beklenen komutla başlamadı; `geri` ile dönün")


def gec(sha: str, depo: pathlib.Path | None = None, hedef_kok: pathlib.Path | None = None,
        zorla_mesgul: bool = False) -> dict:
    depo = pathlib.Path(depo or depo_bul()).resolve()
    hedef_kok = pathlib.Path(hedef_kok or VARSAYILAN_HEDEF)
    pin = kur(sha, depo=depo, hedef_kok=hedef_kok).resolve()
    neden = mesgul_nedeni()
    if neden and not zorla_mesgul:
        raise Hata(f"ajan meşgul, geçilmedi: {neden}")
    kendim = pathlib.Path(__file__).resolve()
    if kendim.parent != hedef_kok.resolve():               # yönetim aracı da kalıcı yerde dursun
        shutil.copy2(kendim, hedef_kok / kendim.name)
    yedek = _xml_yedekle("once-" + pin.name)
    baslatici = pin / BASLATICI
    _ps(
        f"$g = Get-ScheduledTask -TaskName '{GOREV}'; "
        f"$a = New-ScheduledTaskAction -Execute '{GIZLI}' "
        f"-Argument '--headless \"{PY}\" -3.12 \"{baslatici}\"' -WorkingDirectory '{pin}'; "
        f"Set-ScheduledTask -TaskName '{GOREV}' -Action $a | Out-Null")
    yeni = _yeniden_baslat(str(baslatici))
    return {"pin": str(pin), "yedek": str(yedek), **yeni}


def geri(xml: pathlib.Path | None = None) -> dict:
    if xml is None:
        adaylar = sorted(YEDEK.glob("*-once-*.xml"))
        if not adaylar:
            raise Hata(f"{YEDEK} içinde yedek yok")
        xml = adaylar[-1]
    xml = pathlib.Path(xml)
    _xml_yedekle("geri-oncesi")
    _ps(f"Register-ScheduledTask -TaskName '{GOREV}' -Xml (Get-Content -LiteralPath '{xml}' -Raw) -Force | Out-Null")
    m = re.search(r"<Arguments>(.*?)</Arguments>", xml.read_text(encoding="utf-16"), re.S)
    beklenen = re.findall(r"&quot;([^&]*\.py)&quot;|\"([^\"]*\.py)\"", m.group(1) if m else "")
    hedef = next((a or b for a, b in beklenen), "panel_ajan") if beklenen else "panel_ajan"
    return {"xml": str(xml), **_yeniden_baslat(hedef)}


def durum() -> dict:
    xml = gorev_xml()
    arg = re.search(r"<Arguments>(.*?)</Arguments>", xml, re.S)
    m = re.findall(r"ajan başladı \(sürüm ([^,]+), pid (\d+)\)", _gunluk_sonu(200000))
    return {"gorev_argumani": arg.group(1).replace("&quot;", '"') if arg else None,
            "surecler": [{k: p[k] for k in ("pid", "komut", "cocuk")} for p in ajan_surecleri()],
            "son_baslama": {"surum": m[-1][0], "pid": int(m[-1][1])} if m else None,
            "mesgul": mesgul_nedeni()}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--depo", type=pathlib.Path, help="ana çalışma kopyası (veri kökü)")
    p.add_argument("--hedef", type=pathlib.Path, help=f"sabit klasörlerin kökü (varsayılan {VARSAYILAN_HEDEF})")
    alt = p.add_subparsers(dest="komut", required=True)
    for ad in ("kur", "gec"):
        a = alt.add_parser(ad)
        a.add_argument("sha")
    alt.add_parser("geri").add_argument("xml", nargs="?", type=pathlib.Path)
    alt.add_parser("durum")
    alt.add_parser("dogrula").add_argument("sha")
    args = p.parse_args(argv)
    try:
        if args.komut == "kur":
            sonuc = {"pin": str(kur(args.sha, depo=args.depo, hedef_kok=args.hedef))}
        elif args.komut == "gec":
            sonuc = gec(args.sha, depo=args.depo, hedef_kok=args.hedef)
        elif args.komut == "geri":
            sonuc = geri(args.xml)
        elif args.komut == "dogrula":
            depo = pathlib.Path(args.depo or depo_bul())
            pin = pathlib.Path(args.hedef or VARSAYILAN_HEDEF) / tam_sha(depo, args.sha)[:12]
            sonuc = {k: v for k, v in dogrula(pin, depo=depo).items() if k != "ozet"}
        else:
            sonuc = durum()
    except Hata as e:
        print(f"HATA: {e}", file=sys.stderr)
        return 2
    print(json.dumps(sonuc, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
