"""neon-astra v4 §3.1: sıkı JSON deposu (yalnız stdlib).

- `oku_sikica`: yinelenen anahtarı, nesne olmayan kökü, NaN/Infinity'yi ve bozuk UTF-8'i reddeder.
- `yaz_atomik`: geçici dosya + fsync + os.replace; dönen baytlar diskteki baytlardır.
- `kilitli_guncelle`: `<yol>.lock` üzerindeki çekirdek kilidi altında oku → fn → yaz. Kilitsiz yazma yoktur.

Eski kodla (buyuk_model) hiçbir kilit paylaşılmaz; kilit dosyası hiç silinmez (kilit, açık tutamaçtaki çekirdek
kilididir; tutan süreç ölünce işletim sistemi bırakır).
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import pathlib
import random
import threading
import time

YAZMA_TEKRAR_SN = 2.0


class DepoBozuk(Exception):
    """Dosya var ama sıkı kurallarla okunamıyor."""


class DepoYok(Exception):
    """Dosya yok."""


class KilitAlinamadi(Exception):
    """Süre içinde çekirdek kilidi alınamadı; hiçbir şey okunmadı/yazılmadı."""


def _cift_anahtarsiz(ciftler):
    d = {}
    for k, v in ciftler:
        if k in d:
            raise ValueError(f"yinelenen anahtar: {k}")
        d[k] = v
    return d


def _sabit_yok(ad):
    raise ValueError(f"izinsiz sabit: {ad}")


def coz_sikica(ham: bytes) -> dict:
    """Ham baytları sıkı kurallarla çözer; kural dışı her şey DepoBozuk."""
    try:
        veri = json.loads(ham.decode("utf-8"), object_pairs_hook=_cift_anahtarsiz, parse_constant=_sabit_yok)
    except (ValueError, RecursionError) as e:
        raise DepoBozuk(str(e)[:200]) from None
    if not isinstance(veri, dict):
        raise DepoBozuk("kök nesne değil")
    return veri


def oku_sikica(yol) -> tuple[dict, bytes]:
    yol = pathlib.Path(yol)
    try:
        ham = yol.read_bytes()
    except FileNotFoundError:
        raise DepoYok(str(yol)) from None
    except OSError as e:
        raise DepoBozuk(f"okunamadı: {type(e).__name__}") from None
    return coz_sikica(ham), ham


def _sonlu_mu(o) -> bool:
    if isinstance(o, float):
        return math.isfinite(o)
    if isinstance(o, dict):
        return all(isinstance(k, str) and _sonlu_mu(v) for k, v in o.items())
    if isinstance(o, (list, tuple)):
        return all(_sonlu_mu(v) for v in o)
    return True


def kodla(veri) -> bytes:
    """Sözlüğün diske gidecek baytları."""
    if not isinstance(veri, dict):
        raise TypeError("depo kökü sözlük olmalı")
    if not _sonlu_mu(veri):
        raise ValueError("sonlu olmayan sayı ya da metin olmayan anahtar")
    return json.dumps(veri, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


def degistir(tmp, yol, son=None) -> None:
    """os.replace; Windows'ta okuyan başka süreç varken PermissionError'da YAZMA_TEKRAR_SN'ye dek tekrar eder, sonra hatayı geçirir."""
    son = time.monotonic() + YAZMA_TEKRAR_SN if son is None else son
    while True:
        try:
            return os.replace(tmp, yol)
        except PermissionError:
            if time.monotonic() >= son:
                raise
            time.sleep(0.002 + random.random() * 0.008)


def yaz_atomik(yol, veri) -> bytes:
    """Sözlüğü atomik yazar; diske giden baytları döndürür. Hata halinde hedef dosya değişmez, geçici dosya kalmaz."""
    ham = kodla(veri)
    yol = pathlib.Path(yol)
    yol.parent.mkdir(parents=True, exist_ok=True)
    tmp = yol.with_name(f"{yol.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    son = time.monotonic() + YAZMA_TEKRAR_SN
    try:
        with open(tmp, "wb") as f:
            f.write(ham)
            f.flush()
            os.fsync(f.fileno())
        degistir(tmp, yol, son)
        return ham
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise


def _cekirdek_al(fd: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _cekirdek_birak(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


def kilit_yolu(yol) -> pathlib.Path:
    yol = pathlib.Path(yol)
    return yol.with_name(yol.name + ".lock")


@contextlib.contextmanager
def kilit(kilit_dosyasi, bekle_sn: float):
    """Kalıcı kilit dosyasında dışlayıcı çekirdek kilidi; süre dolarsa KilitAlinamadi."""
    kilit_dosyasi = pathlib.Path(kilit_dosyasi)
    kilit_dosyasi.parent.mkdir(parents=True, exist_ok=True)
    son = time.monotonic() + max(0.0, float(bekle_sn))
    fd = None
    while True:
        aday = None
        try:
            aday = os.open(str(kilit_dosyasi), os.O_RDWR | os.O_CREAT, 0o644)
            if _cekirdek_al(aday):
                try:
                    ayni = os.path.samestat(os.fstat(aday), os.stat(str(kilit_dosyasi)))
                except OSError:
                    ayni = False
                if ayni:
                    fd, aday = aday, None
                    break
        except OSError:
            pass
        finally:
            if aday is not None:
                with contextlib.suppress(OSError):
                    os.close(aday)
        kalan = son - time.monotonic()
        if kalan <= 0:
            raise KilitAlinamadi(str(kilit_dosyasi))
        time.sleep(min(kalan, 0.002 + random.random() * 0.010))
    try:
        yield
    finally:
        _cekirdek_birak(fd)
        with contextlib.suppress(OSError):
            os.close(fd)


def kilitli_guncelle(yol, fn, *, bekle_sn: float = 10.0):
    """Kilit altında: fn(mevcut sözlük | None (dosya yok) | DepoBozuk nesnesi) -> (yeni | None, sonuç).

    `yeni` None ise dosyaya dokunulmaz. Kilit alınamazsa fn çağrılmaz ve KilitAlinamadi yükselir.
    """
    yol = pathlib.Path(yol)
    with kilit(kilit_yolu(yol), bekle_sn):
        try:
            mevcut = oku_sikica(yol)[0]
        except DepoYok:
            mevcut = None
        except DepoBozuk as e:
            mevcut = e
        yeni, sonuc = fn(mevcut)
        if yeni is not None:
            yaz_atomik(yol, yeni)
        return sonuc
