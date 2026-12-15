"""Tek kullanıcılı giriş: scrypt parola özeti, sqlite oturumları, CSRF ve hatalı giriş sınırı.

Parola özeti biçimi: ``scrypt:N:r:p:<tuz b64url>:<özet b64url>`` ($ yok; compose .env değişken açmasın diye).
Etkin özet: veri klasöründeki ``sifre`` dosyası (parola değiştirilince yazılır) yoksa PANEL_SIFRE_HASH.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path

N_VARSAYILAN, R_VARSAYILAN, P_VARSAYILAN = 2 ** 15, 8, 1
BOSTA_SN = 7 * 24 * 3600        # 7 gün kullanılmayan oturum düşer
MUTLAK_SN = 30 * 24 * 3600      # her oturum en çok 30 gün
EN_AZ_PAROLA = 12


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _b64c(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def ozet_uret(parola: str, n: int = N_VARSAYILAN, r: int = R_VARSAYILAN, p: int = P_VARSAYILAN) -> str:
    tuz = secrets.token_bytes(16)
    oz = hashlib.scrypt(parola.encode(), salt=tuz, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)
    return f"scrypt:{n}:{r}:{p}:{_b64(tuz)}:{_b64(oz)}"


def ozet_dogrula(parola: str, kayit: str) -> bool:
    try:
        tur, n, r, p, tuz, oz = kayit.strip().split(":")
        if tur != "scrypt":
            return False
        n, r, p = int(n), int(r), int(p)
        if not (2 ** 10 <= n <= 2 ** 20 and 1 <= r <= 32 and 1 <= p <= 4):
            return False
        hesap = hashlib.scrypt(parola.encode(), salt=_b64c(tuz), n=n, r=r, p=p, maxmem=64 * 1024 * 1024,
                               dklen=len(_b64c(oz)))
        return hmac.compare_digest(hesap, _b64c(oz))
    except (ValueError, TypeError):
        return False


class Kilit:
    """Hatalı giriş sınırı: IP başına 15 dakikada 5, toplamda 15 dakikada 20 hatalı deneme."""

    def __init__(self, ip_sinir: int = 5, genel_sinir: int = 20, pencere: int = 900):
        self.ip_sinir, self.genel_sinir, self.pencere = ip_sinir, genel_sinir, pencere
        self._ip: dict[str, list[float]] = {}
        self._genel: list[float] = []
        self._kilit = threading.Lock()

    def _temizle(self, simdi: float):
        esik = simdi - self.pencere
        self._genel = [t for t in self._genel if t > esik]
        for ip in list(self._ip):
            self._ip[ip] = [t for t in self._ip[ip] if t > esik]
            if not self._ip[ip]:
                del self._ip[ip]

    def bekleme(self, ip: str, simdi: float | None = None) -> int:
        """0 ise denemeye izin var; değilse beklenecek saniye."""
        simdi = time.time() if simdi is None else simdi
        with self._kilit:
            self._temizle(simdi)
            liste = self._ip.get(ip, [])
            if len(liste) >= self.ip_sinir:
                return int(liste[0] + self.pencere - simdi) + 1
            if len(self._genel) >= self.genel_sinir:
                return int(self._genel[0] + self.pencere - simdi) + 1
            return 0

    def hata(self, ip: str, simdi: float | None = None):
        simdi = time.time() if simdi is None else simdi
        with self._kilit:
            self._ip.setdefault(ip, []).append(simdi)
            self._genel.append(simdi)

    def basari(self, ip: str):
        with self._kilit:
            self._ip.pop(ip, None)


class Oturumlar:
    def __init__(self, veri: Path, env_ozet: str = ""):
        self.veri = veri
        self.env_ozet = env_ozet.strip()
        self.db_yol = veri / "panel.db"
        self._kilit = threading.Lock()
        with self._baglan() as db:
            db.execute("CREATE TABLE IF NOT EXISTS oturum (ozet TEXT PRIMARY KEY, csrf TEXT NOT NULL,"
                       " olusma REAL NOT NULL, son REAL NOT NULL)")

    @contextlib.contextmanager
    def _baglan(self):
        db = sqlite3.connect(self.db_yol, timeout=5, isolation_level=None)
        try:
            yield db
        finally:
            db.close()

    # ---------------------------------------------------------------- parola
    @property
    def sifre_dosyasi(self) -> Path:
        return self.veri / "sifre"

    def etkin_ozet(self) -> str:
        try:
            s = self.sifre_dosyasi.read_text(encoding="utf-8").strip()
            if s:
                return s
        except OSError:
            pass
        return self.env_ozet

    def parola_dogru(self, parola: str) -> bool:
        kayit = self.etkin_ozet()
        if not kayit:
            # özet yoksa yine de aynı sürede yanıt ver (zamanlama ipucu verme)
            ozet_dogrula(parola, ozet_uret("x"))
            return False
        return ozet_dogrula(parola, kayit)

    def parola_degistir(self, yeni: str, koru: str | None = None):
        gecici = self.sifre_dosyasi.with_suffix(".yeni")
        fd = os.open(gecici, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(ozet_uret(yeni) + "\n")
        os.replace(gecici, self.sifre_dosyasi)
        with self._kilit, self._baglan() as db:
            if koru:
                db.execute("DELETE FROM oturum WHERE ozet != ?", (self._ozet(koru),))
            else:
                db.execute("DELETE FROM oturum")

    # ---------------------------------------------------------------- oturum
    @staticmethod
    def _ozet(belirtec: str) -> str:
        return hashlib.sha256(belirtec.encode()).hexdigest()

    def ac(self) -> tuple[str, str]:
        belirtec, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        simdi = time.time()
        with self._kilit, self._baglan() as db:
            db.execute("DELETE FROM oturum WHERE son < ? OR olusma < ?", (simdi - BOSTA_SN, simdi - MUTLAK_SN))
            db.execute("INSERT INTO oturum VALUES (?,?,?,?)", (self._ozet(belirtec), csrf, simdi, simdi))
        return belirtec, csrf

    def bul(self, belirtec: str | None) -> str | None:
        """Geçerli oturumun CSRF belirtecini döndürür; geçersizse None."""
        if not belirtec or len(belirtec) > 200:
            return None
        simdi = time.time()
        oz = self._ozet(belirtec)
        with self._kilit, self._baglan() as db:
            row = db.execute("SELECT csrf, olusma, son FROM oturum WHERE ozet = ?", (oz,)).fetchone()
            if not row:
                return None
            csrf, olusma, son = row
            if son < simdi - BOSTA_SN or olusma < simdi - MUTLAK_SN:
                db.execute("DELETE FROM oturum WHERE ozet = ?", (oz,))
                return None
            if simdi - son > 60:
                db.execute("UPDATE oturum SET son = ? WHERE ozet = ?", (simdi, oz))
        return csrf

    def kapat(self, belirtec: str | None):
        if belirtec:
            with self._kilit, self._baglan() as db:
                db.execute("DELETE FROM oturum WHERE ozet = ?", (self._ozet(belirtec),))

    def say(self) -> int:
        with self._baglan() as db:
            return db.execute("SELECT COUNT(*) FROM oturum").fetchone()[0]


def esit(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(str(a), str(b))
