"""Küçük resim önbelleği: yalnız izinli sunuculardan, yalnız veride geçen adresler, boyut sınırlı.

Tarayıcı dış sunucuya hiç gitmez (CSP img-src 'self'); panel resmi bir kez indirir, yerelde saklar.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

IZINLI_TAM = {"i.ytimg.com", "i9.ytimg.com", "medya.ctrl-agame.com", "ctrl-agame.com"}  # site: paylaşılan Instagram kartları
IZINLI_SON = (".cdninstagram.com", ".fbcdn.net")
EN_BUYUK = 3 * 1024 * 1024
TOPLAM_SINIR = 150 * 1024 * 1024
SURE = 10
OLUMSUZ_SN = 3600
ANAHTAR = re.compile(r"^[0-9a-f]{32}$")


def anahtar(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:32]


def izinli(url: str) -> bool:
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    if u.scheme != "https" or u.username or u.password or (u.port not in (None, 443)):
        return False
    h = (u.hostname or "").lower().rstrip(".")
    return h in IZINLI_TAM or any(h.endswith(s) for s in IZINLI_SON)


def tur_bul(b: bytes) -> str | None:
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    return None


class _Yonlendirme(urllib.request.HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not izinli(newurl):
            raise urllib.error.HTTPError(newurl, code, "izinsiz yönlendirme", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_acici = urllib.request.build_opener(_Yonlendirme())
_acici.addheaders = [("User-Agent", "icerik-paneli/1.0"), ("Accept", "image/webp,image/jpeg,image/png")]


def indir(url: str) -> tuple[bytes, str]:
    if not izinli(url):
        raise ValueError("izinsiz adres")
    with _acici.open(url, timeout=SURE) as r:
        if not izinli(r.geturl()):
            raise ValueError("izinsiz yönlendirme")
        uzunluk = r.headers.get("Content-Length")
        if uzunluk and uzunluk.isdigit() and int(uzunluk) > EN_BUYUK:
            raise ValueError("çok büyük")
        veri = r.read(EN_BUYUK + 1)
    if len(veri) > EN_BUYUK:
        raise ValueError("çok büyük")
    tur = tur_bul(veri)
    if not tur:
        raise ValueError("resim değil")
    return veri, tur


class Onbellek:
    def __init__(self, klasor: Path, indirici=indir):
        self.klasor = klasor
        self.indirici = indirici
        self.adresler: dict[str, str] = {}     # anahtar -> url (yalnız veride geçenler)
        self._olumsuz: dict[str, float] = {}
        self._kilit = threading.Lock()
        self._anahtar_kilit: dict[str, threading.Lock] = {}
        klasor.mkdir(parents=True, exist_ok=True)

    def tanit(self, adresler: list[str]):
        yeni = {anahtar(u): u for u in adresler if u and izinli(u)}
        with self._kilit:
            # eski adresler de kalsın (kapak dosyası diskte olabilir); yenisi üstüne yazar
            self.adresler.update(yeni)

    def _yol(self, k: str) -> Path:
        return self.klasor / k[:2] / f"{k}.img"

    def oku(self, k: str) -> tuple[bytes, str] | None:
        """Önbellekte varsa (bayt, tür); yoksa izinliyse indirir. Bulunamazsa None."""
        if not ANAHTAR.match(k or ""):
            return None
        yol = self._yol(k)
        if yol.exists():
            veri = yol.read_bytes()
            tur = tur_bul(veri)
            if tur:
                try:
                    os.utime(yol)
                except OSError:
                    pass
                return veri, tur
        with self._kilit:
            url = self.adresler.get(k)
            if not url or self._olumsuz.get(k, 0) > time.time():
                return None
            kl = self._anahtar_kilit.setdefault(k, threading.Lock())
        with kl:
            if yol.exists():
                veri = yol.read_bytes()
                tur = tur_bul(veri)
                return (veri, tur) if tur else None
            try:
                veri, tur = self.indirici(url)
            except Exception:
                with self._kilit:
                    self._olumsuz[k] = time.time() + OLUMSUZ_SN
                return None
            yol.parent.mkdir(parents=True, exist_ok=True)
            gecici = yol.with_suffix(".gecici")
            gecici.write_bytes(veri)
            os.replace(gecici, yol)
            return veri, tur

    def on_yukle(self, es_zamanli: int = 4) -> int:
        """Henüz diskte olmayan kapakları indir (Instagram adreslerinin süresi dolar)."""
        with self._kilit:
            eksik = [k for k in self.adresler if not self._yol(k).exists() and self._olumsuz.get(k, 0) <= time.time()]
        with ThreadPoolExecutor(es_zamanli) as h:
            sonuc = list(h.map(self.oku, eksik))
        self.budama()
        return sum(1 for s in sonuc if s)

    def budama(self):
        dosyalar = []
        toplam = 0
        for p in self.klasor.glob("*/*.img"):
            try:
                st = p.stat()
            except OSError:
                continue
            dosyalar.append((st.st_mtime, st.st_size, p))
            toplam += st.st_size
        if toplam <= TOPLAM_SINIR:
            return
        for _, boyut, p in sorted(dosyalar):
            try:
                p.unlink()
            except OSError:
                continue
            toplam -= boyut
            if toplam <= TOPLAM_SINIR * 0.9:
                break

    def istatistik(self) -> dict:
        say, boyut = 0, 0
        for p in self.klasor.glob("*/*.img"):
            try:
                boyut += p.stat().st_size
                say += 1
            except OSError:
                pass
        return {"dosya": say, "boyut": boyut, "bilinen": len(self.adresler), "olumsuz": len(self._olumsuz)}
