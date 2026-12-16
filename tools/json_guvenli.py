"""Ortak JSON dosyaları: atomik değişime izin veren okuma ve eski okuyucuyla uyum."""
import os
from pathlib import Path
import time
import tempfile
import contextlib
import threading
import sys

sys.modules.setdefault('json_guvenli', sys.modules[__name__])
sys.modules.setdefault('tools.json_guvenli', sys.modules[__name__])
_koruma = threading.RLock()
_kilitler = {}
_yerel = threading.local()


@contextlib.contextmanager
def kilit(yol):
    from tools.klip_kilit import kisa_kilit
    anahtar = os.path.normcase(str(Path(yol).resolve()))
    with _koruma:
        k = _kilitler.setdefault(anahtar, threading.RLock())
    with k:
        elde = getattr(_yerel, 'elde', set())
        if anahtar in elde:
            yield
        else:
            with kisa_kilit(Path(yol)):
                _yerel.elde = elde | {anahtar}
                try:
                    yield
                finally:
                    _yerel.elde = elde


def _yeniden(komut, bekle=5.0):
    son = time.monotonic() + bekle
    while True:
        try:
            return komut()
        except PermissionError:
            # Eski günlük süreç delete-sharing olmadan kısa süre okuyor olabilir.
            # Süre dolunca asıl hata üst katmana çıkar; boş veriyle devam edilmez.
            if time.monotonic() >= son:
                raise
            time.sleep(.02)


def _ac(yol):
    return open(yol, 'rb')


def oku(yol, encoding='utf-8'):
    Path(yol).stat()  # Olmayan isteğe bağlı dosya için kök dizinde kilit oluşturma.
    def al():
        with _ac(yol) as f:
            return f.read().decode(encoding)
    with kilit(yol):
        return _yeniden(al)


def degistir(gecici, yol):
    return _yeniden(lambda: os.replace(gecici, yol))


def yaz(yol, metin):
    yol = Path(yol)
    yol.parent.mkdir(parents=True, exist_ok=True)
    with kilit(yol):
        fd, gecici = tempfile.mkstemp(prefix=yol.name + '.', suffix='.tmp', dir=yol.parent)
        with os.fdopen(fd, 'wb') as f:
            f.write(metin.encode('utf-8'))
            f.flush()
            os.fsync(f.fileno())
        degistir(gecici, yol)
