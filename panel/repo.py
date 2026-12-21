"""Herkese açık deponun anonim HTTPS, sığ ve seyrek (sparse) kopyası.

Panel yalnız okur: anahtar yok, yazma yok. Her ~2 dakikada `git fetch --depth 1` + `reset --hard FETCH_HEAD`.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

SEYREK = [
    "/data/*.json",
    "/data/rehber/",
    "/sosyal/*.json",
    "/sosyal/*.md",
    "/otomasyon/*.json",
    "/otomasyon/fontlar/*.ttf",      # kesit taslağında yazı tipi seçimi ve önizlemesi (Türkçe harf denetimi)
    "/tools/yazi/Archivo-*.ttf",
    "/tools/*.py",
    "/panel/__init__.py",
    "/panel/icerik_kurallari.py",
    "/panel/paylasim_kurallari.py",
    "/video/senaryo/*.json",
]
VARSAYILAN_URL = "https://github.com/cihanszgn/rockstargtavi.git"
GIT_SURE = 180


def _ortam() -> dict:
    """Git için temiz ortam: parola sorma, kullanıcı ayarı/kimlik bilgisi okuma."""
    e = {
        k: v for k, v in os.environ.items()
        if k in ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "SYSTEMROOT", "TEMP", "TMP",
                 "GIT_CONFIG_COUNT", "GIT_ALLOW_PROTOCOL")
        or k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
    }
    e.update({"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "GIT_ASKPASS": "/bin/false",
              "GCM_INTERACTIVE": "never"})
    return e


def hata_temizle(metin: str) -> str:
    """Hata metninden adres/kimlik bilgisi gibi şeyleri at, kısalt."""
    s = re.sub(r"https?://[^\s'\"]+", "<adres>", metin or "")
    s = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "<ip>", s)
    s = " ".join(s.split())
    return s[:300]


@dataclass
class RepoDurum:
    sha: str = ""
    commit_zaman: datetime | None = None
    son_deneme: datetime | None = None
    son_basari: datetime | None = None
    hata: str = ""
    ardisik_hata: int = 0
    gecmis: list = field(default_factory=list)   # [(zaman, "tamam"/"hata", not)] son 20


class Depo:
    def __init__(self, yol: Path, url: str = VARSAYILAN_URL, dal: str = "main"):
        self.yol, self.url, self.dal = yol, url, dal
        self.durum = RepoDurum()
        self._kilit = threading.Lock()

    def _git(self, *arg: str, cwd: Path | None = None) -> str:
        r = subprocess.run(["git", "-c", "credential.helper=", "-c", "core.askPass=", *arg],
                           cwd=str(cwd or self.yol), env=_ortam(), capture_output=True, text=True, timeout=GIT_SURE)
        if r.returncode != 0:
            raise RuntimeError(f"git {arg[0]} çıkış {r.returncode}: {r.stderr.strip()[-400:]}")
        return r.stdout

    def _kur(self):
        self.yol.parent.mkdir(parents=True, exist_ok=True)
        gecici = self.yol.with_name(self.yol.name + ".kurulum")
        if gecici.exists():
            shutil.rmtree(gecici, ignore_errors=True)
        self._git("clone", "--depth", "1", "--filter=blob:none", "--no-checkout", "--branch", self.dal, self.url,
                  str(gecici), cwd=self.yol.parent)
        self._git("sparse-checkout", "set", "--no-cone", *SEYREK, cwd=gecici)
        self._git("checkout", self.dal, cwd=gecici)
        os.replace(gecici, self.yol)

    def guncelle(self) -> bool:
        """Bir eşitleme turu. Başarılıysa True; sha değiştiyse durum.sha yenilenir."""
        with self._kilit:
            simdi = datetime.now(timezone.utc)
            self.durum.son_deneme = simdi
            try:
                if not (self.yol / ".git").exists():
                    self._kur()
                else:
                    self._git("fetch", "--depth", "1", "--no-tags", "origin", self.dal)
                    self._git("reset", "--hard", "-q", "FETCH_HEAD")
                    # SEYREK sonradan genişlerse eski kopya yeni yolları hiç almaz; listeyi her turda eşitle.
                    if self._git("sparse-checkout", "list").split() != SEYREK:
                        self._git("sparse-checkout", "set", "--no-cone", *SEYREK)
                bilgi = self._git("log", "-1", "--format=%H %cI").split()
                self.durum.sha = bilgi[0]
                self.durum.commit_zaman = datetime.fromisoformat(bilgi[1])
                self.durum.son_basari = simdi
                self.durum.hata = ""
                self.durum.ardisik_hata = 0
                self._gecmis(simdi, "tamam", self.durum.sha[:10])
                return True
            except Exception as e:  # ağ, git, zaman aşımı
                self.durum.hata = hata_temizle(str(e))
                self.durum.ardisik_hata += 1
                self._gecmis(simdi, "hata", self.durum.hata)
                return False

    def _gecmis(self, z: datetime, d: str, n: str):
        self.durum.gecmis.append((z, d, n))
        del self.durum.gecmis[:-20]


def dongu(depo: Depo, aralik: int, sonra, dur: threading.Event):
    """Arka plan eşitleme döngüsü. `sonra(degisti: bool)` her başarılı turdan sonra çağrılır."""
    onceki = None
    while not dur.is_set():
        basla = time.monotonic()
        ok = depo.guncelle()
        if ok:
            try:
                sonra(depo.durum.sha != onceki)
            except Exception:
                pass
            onceki = depo.durum.sha
        bekle = aralik if ok else min(aralik * 2 ** min(depo.durum.ardisik_hata, 3), 900)
        dur.wait(max(5, bekle - (time.monotonic() - basla)))
