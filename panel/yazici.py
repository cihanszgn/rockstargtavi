"""Panel yazıcısı: sunucuda, konteynerin DIŞINDA, ayrı ve yetkisiz bir kullanıcıyla çalışır.

Depoya yazma anahtarı yalnız bu sürecin kullanıcısındadır. Konteyner git komutu göndermez; yalnız
`<kuyruk>/istek/<id>.json` dosyasına doğrulanabilir bir değişiklik isteği bırakır. Yazıcı:

  1. isteği `isleniyor/` klasörüne taşıyarak üstlenir (çökmede kaybolmaz; açılışta oradan sürdürülür), zarfı `dogrula.istek_dogrula` ile denetler (izinli dosya + izinli alan),
  2. kendi kopyasını origin/main'e eşitler, isteği uygular, sonucu şemadan geçirir,
  3. yalnız o tek dosyayı commit'ler (sahnedeki dosya listesi tam olarak o dosya olmalı),
  4. zorlamadan (force olmadan) gönderir; başkası araya girdiyse en çok 3 kez baştan dener,
  5. sonucu `<kuyruk>/sonuc/<id>.json` dosyasına, canlılık bilgisini `<kuyruk>/durum.json`a yazar; üstlenilen
     istek ancak sonuç yazıldıktan sonra kaldırılır. Yarıda kalan istek yeniden işlenirken uzakta aynı
     `Panel-Istek` izli commit varsa ikinci kez uygulanmaz (DA #2).

Çalıştırma: python3 -m panel.yazici --depo <klon> --kuyruk <klasör> [--tek]
Yalnız standart kitaplık.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import deque
from pathlib import Path

from . import dogrula

SURUM = "1"
EN_COK_DENEME = 3
SAATLIK_SINIR = 40                 # saatte en çok commit (konteyner ele geçse bile depo boğulmasın)
YAZAR = ("icerik-paneli", "icerik-paneli@noreply.ctrl-agame.com")
GIT_SURE = 90
GECMIS_DERINLIK = 200              # yarıda kalan isteğin commit'i uzakta aranırken bakılan derinlik


class GitHatasi(RuntimeError):
    pass


def _git_ortam() -> dict[str, str]:
    ortam = {
        k: v for k, v in os.environ.items()
        if k in ("PATH", "HOME", "LANG", "GIT_SSH_COMMAND", "SYSTEMROOT", "TEMP", "TMP",
                 "GIT_CONFIG_COUNT", "GIT_ALLOW_PROTOCOL")
        or k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
    }
    ortam.update({"GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": YAZAR[0], "GIT_AUTHOR_EMAIL": YAZAR[1],
                  "GIT_COMMITTER_NAME": YAZAR[0], "GIT_COMMITTER_EMAIL": YAZAR[1], "LC_ALL": "C"})
    return ortam


def _git(depo: Path, *arg: str, girdi: str | None = None) -> str:
    ortam = _git_ortam()
    r = subprocess.run(["git", "-C", str(depo), *arg], input=girdi, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=GIT_SURE, env=ortam)
    if r.returncode != 0:
        raise GitHatasi(f"git {arg[0]}: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout


def _atomik_yaz(yol: Path, veri: dict | str, kip: int = 0o640):
    yol.parent.mkdir(parents=True, exist_ok=True)
    metin = veri if isinstance(veri, str) else json.dumps(veri, ensure_ascii=False, indent=1) + "\n"
    fd, gecici = tempfile.mkstemp(dir=yol.parent, prefix=".yaz-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(metin)
        os.chmod(gecici, kip)
        os.replace(gecici, yol)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(gecici)
        raise


class Yazici:
    def __init__(self, depo: Path, kuyruk: Path, uzak: str = "origin", dal: str = "main", gonder: bool = True):
        self.depo, self.kuyruk, self.uzak, self.dal, self.gonder = depo, kuyruk, uzak, dal, gonder
        self.istek_dir = kuyruk / "istek"
        self.sonuc_dir = kuyruk / "sonuc"
        self.isleniyor_dir = kuyruk / "isleniyor"
        self.commitler: deque[float] = deque()
        self.son_commit = ""
        self.son_hata = ""

    # ---------------------------------------------------------------- git
    def esitle(self):
        # sığ (depth 1) yeterli: yeni commit yalnız uzaktaki son commit'in üstüne kurulur ve uzak o commit'i bilir
        _git(self.depo, "fetch", "--quiet", "--depth", "1", self.uzak, self.dal)
        _git(self.depo, "reset", "--quiet", "--hard", "FETCH_HEAD")

    def onceden_gonderilmis(self, kimlik: str) -> str | None:
        """Yarıda kalan istek: uzakta bu isteğin izini taşıyan commit varsa sha'sını döndürür."""
        _git(self.depo, "fetch", "--quiet", "--depth", str(GECMIS_DERINLIK), self.uzak, self.dal)
        bulunan = _git(self.depo, "log", "FETCH_HEAD", f"-{GECMIS_DERINLIK}", "--format=%H", "--fixed-strings",
                       f"--grep=Panel-Istek: {kimlik}").split()
        return bulunan[0] if bulunan else None

    def _dosya_metni(self, dosya: str) -> str | None:
        p = self.depo / dosya
        if p.is_symlink():
            raise dogrula.Hata("Depodaki dosya bir bağlantı; yazılmadı.")
        if not p.exists():
            # seyrek (sparse) kopyada dosya dışarıda kaldıysa "yeni dosya" sanıp üzerine yazma
            var = subprocess.run(["git", "-C", str(self.depo), "cat-file", "-e", f"HEAD:{dosya}"],
                                 capture_output=True, timeout=GIT_SURE).returncode == 0
            if var:
                raise dogrula.Hata("Dosya depoda var ama yazıcının kopyasında yok (seyrek kopya ayarı); yazılmadı.")
            return None
        return p.read_bytes().decode("utf-8")

    def _commit_gonder(self, dosya: str, metin: str, istek: dict) -> str:
        p = self.depo / dosya
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(metin)
        _git(self.depo, "add", "--", dosya)
        sahne = [s for s in _git(self.depo, "diff", "--cached", "--name-only").splitlines() if s.strip()]
        if sahne != [dosya]:
            _git(self.depo, "reset", "--quiet", "--hard", "HEAD")
            raise dogrula.Hata("Sahnede beklenmeyen dosya var; commit yapılmadı.")
        konu = "yayın onayı" if (istek.get("komut") or {}).get("tur") in dogrula.ELLE else istek["mesaj"]
        mesaj = f"panel: {konu}\n\n"
        if istek.get("geri_al"):
            mesaj += f"This reverts commit {istek['geri_al']}.\n\n"
        mesaj += f"Panel-Istek: {istek['id']}\nPanel-Kim: {istek['kim']}\n"
        _git(self.depo, "commit", "--quiet", "--no-verify", "-F", "-", girdi=mesaj)
        sha = _git(self.depo, "rev-parse", "HEAD").strip()
        if self.gonder:
            _git(self.depo, "push", "--quiet", self.uzak, f"HEAD:refs/heads/{self.dal}")
        return sha

    # ---------------------------------------------------------------- iş
    def isle(self, istek: dict, yarim: bool = False) -> dict:
        kimlik = istek.get("id") if isinstance(istek, dict) else None
        if yarim and isinstance(kimlik, str) and dogrula.HEX32.match(kimlik):
            for _ in range(EN_COK_DENEME):
                try:
                    sha = self.onceden_gonderilmis(kimlik)
                    break
                except (GitHatasi, subprocess.TimeoutExpired, OSError) as e:
                    self.son_hata = str(e)
                    time.sleep(1.5)
            else:
                # Uzak okunamadı: yeniden uygulamak çift kayıt riski taşır; istek üstlenilmiş halde bekler.
                raise GitHatasi("yarım isteğin durumu uzakta denetlenemedi")
            if sha:
                with contextlib.suppress(Exception):
                    self.esitle()
                return {"id": kimlik, "durum": "tamam", "commit": sha, "dosya": istek.get("dosya"),
                        "mesaj": "Kaydedildi (yarıda kalan istek; değişiklik zaten depodaydı)."}
        try:
            dogrula.istek_dogrula(istek)
        except dogrula.Hata as e:
            return {"id": kimlik, "durum": "red", "mesaj": str(e)}
        simdi = time.time()
        while self.commitler and self.commitler[0] < simdi - 3600:
            self.commitler.popleft()
        if len(self.commitler) >= SAATLIK_SINIR:
            return {"id": kimlik, "durum": "red", "mesaj": "Saatlik yazma sınırı doldu; biraz sonra deneyin."}
        dosya = next(d for d in dogrula.DOSYALAR if d == istek["dosya"])   # yol izin listesinden gelir
        son_hata = ""
        for _ in range(EN_COK_DENEME):
            try:
                self.esitle()
                eski = self._dosya_metni(dosya)
                if (istek.get("komut") or {}).get("tur") in dogrula.ELLE:
                    # Every retry reads one fresh snapshot. Never treat sparse paths as absent.
                    for yol in (dogrula.AYAR, dogrula.SONUC, dogrula.DEFTER):
                        self._dosya_metni(yol)
                yeni = dogrula.uygula(dosya, eski, istek, kok=self.depo)
                if eski is not None and yeni == eski:
                    return {"id": kimlik, "durum": "degisiklik_yok", "mesaj": "Dosya zaten bu durumda; commit gerekmedi.",
                            "commit": _git(self.depo, "rev-parse", "HEAD").strip()}
                sha = self._commit_gonder(dosya, yeni, istek)
                self.commitler.append(time.time())
                self.son_commit = sha
                return {"id": kimlik, "durum": "tamam", "commit": sha, "dosya": dosya, "mesaj": "Kaydedildi."}
            except dogrula.Cakisma as e:
                return {"id": kimlik, "durum": "cakisma", "mesaj": str(e)}
            except dogrula.Hata as e:
                return {"id": kimlik, "durum": "red", "mesaj": str(e)}
            except (GitHatasi, subprocess.TimeoutExpired, OSError, UnicodeDecodeError) as e:
                son_hata = str(e)
                time.sleep(1.5)
        self.son_hata = son_hata
        with contextlib.suppress(Exception):
            self.esitle()
        return {"id": kimlik, "durum": "hata", "mesaj": "Depoya gönderilemedi; birazdan yeniden deneyin.",
                "ayrinti": son_hata[-300:]}

    @staticmethod
    def _sirali(d: Path) -> list[Path]:
        def zaman(x: Path) -> float:
            try:
                return x.stat().st_mtime
            except OSError:
                return 0.0
        return sorted(d.glob("*.json"), key=zaman)

    def tur(self) -> int:
        """Bekleyen istekleri sırayla işler; işlenen sayısını döndürür. Önce bir önceki çalışmada yarıda kalan
        (üstlenilmiş ama sonucu yazılmamış) istekler sürdürülür."""
        self.istek_dir.mkdir(parents=True, exist_ok=True)
        self.sonuc_dir.mkdir(parents=True, exist_ok=True)
        self.isleniyor_dir.mkdir(parents=True, exist_ok=True)
        n = 0
        is_listesi = [(p, True) for p in self._sirali(self.isleniyor_dir)]
        for p in self._sirali(self.istek_dir):
            ust = self.isleniyor_dir / p.name
            if ust.exists():            # aynı ad zaten üstlenilmiş: kopya
                with contextlib.suppress(OSError):
                    p.unlink()
                continue
            try:
                os.replace(p, ust)      # atomik üstlenme: çökme isteği kaybettirmez
            except OSError:
                continue
            is_listesi.append((ust, False))
        for p, yarim in is_listesi:
            ad = p.stem
            try:
                if p.stat().st_size > dogrula.EN_COK_STIL_ISTEK_BAYT:
                    raise ValueError("çok büyük")
                istek = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                istek = None
            hedef = self.sonuc_dir / f"{ad}.json"
            if not dogrula.HEX32.match(ad) or hedef.exists():   # geçersiz ad ya da aynı istek ikinci kez
                with contextlib.suppress(OSError):
                    p.unlink()
                continue
            if not isinstance(istek, dict) or istek.get("id") != ad:
                sonuc = {"id": ad, "durum": "red", "mesaj": "İstek okunamadı."}
            else:
                try:
                    sonuc = self.isle(istek, yarim=yarim)
                except GitHatasi as e:
                    if yarim:           # uzak denetlenemedi: istek üstlenilmiş halde bir sonraki tura kalır
                        self.son_hata = str(e)[-300:]
                        continue
                    raise
                except Exception as e:  # noqa: BLE001 — beklenmeyen hata sonuç olarak yazılır, döngü kilitlenmez
                    sonuc = {"id": ad, "durum": "hata", "mesaj": "Yazıcıda beklenmeyen hata; yeniden deneyin.",
                             "ayrinti": f"{type(e).__name__}: {e}"[-300:]}
            sonuc["zaman"] = dogrula.iso(dogrula.simdi())
            _atomik_yaz(hedef, sonuc)
            with contextlib.suppress(OSError):
                p.unlink()              # üstlenilen istek ancak sonuç yazıldıktan sonra kalkar
            n += 1
        self.temizle()
        self.durum_yaz()
        return n

    def temizle(self):
        esik = time.time() - 2 * 86400
        for p in self.sonuc_dir.glob("*.json"):
            with contextlib.suppress(OSError):
                if p.stat().st_mtime < esik:
                    p.unlink()

    def durum_yaz(self):
        _atomik_yaz(self.kuyruk / "durum.json", {"surum": SURUM, "zaman": dogrula.iso(dogrula.simdi()),
                                                 "son_commit": self.son_commit, "son_hata": self.son_hata[-200:],
                                                 "saatlik": len(self.commitler), "saatlik_sinir": SAATLIK_SINIR})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="İçerik paneli yazıcısı")
    ap.add_argument("--depo", required=True, type=Path)
    ap.add_argument("--kuyruk", required=True, type=Path)
    ap.add_argument("--uzak", default="origin")
    ap.add_argument("--dal", default="main")
    ap.add_argument("--tek", action="store_true", help="bir tur işle ve çık")
    ap.add_argument("--aralik", type=float, default=2.0)
    a = ap.parse_args(argv)
    os.umask(0o027)
    y = Yazici(a.depo, a.kuyruk, a.uzak, a.dal)
    kilit = open(a.kuyruk / ".yazici.kilit", "a+")
    try:
        import fcntl
        fcntl.flock(kilit, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:
        pass
    except OSError:
        print("başka bir yazıcı çalışıyor", file=sys.stderr)
        return 2
    with contextlib.suppress(Exception):
        y.esitle()
    while True:
        try:
            y.tur()
        except Exception as e:          # tek bozuk tur servisi düşürmesin
            y.son_hata = f"{type(e).__name__}: {e}"[-300:]
            with contextlib.suppress(Exception):
                y.durum_yaz()
        if a.tek:
            return 0
        time.sleep(a.aralik)


if __name__ == "__main__":
    raise SystemExit(main())
