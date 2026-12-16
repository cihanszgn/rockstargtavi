"""Uzun iş sürerken Windows'un boşta uykuya geçmesini engeller; iş bitince (hata olsa da) bırakır.

Süreç kapsamlı bir güç isteğidir (PowerCreateRequest + PowerRequestSystemRequired): güç planına dokunmaz, ekranı
açık tutmaz, iş yokken bilgisayarı uyanık tutmaz. `powercfg /requests` çıktısında verilen nedenle görünür.
Windows dışında ya da istek açılamazsa hiçbir şey yapmaz; iş yine çalışır.

Kullanım:
    with uyanik("Komixi günlük klip üretimi"):
        ...
"""
from __future__ import annotations

import contextlib
import sys

_SISTEM_GEREKLI = 1            # PowerRequestSystemRequired
_BASIT_METIN = 0x1             # POWER_REQUEST_CONTEXT_SIMPLE_STRING


class _WindowsApi:
    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class _Neden(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("Flags", wintypes.DWORD), ("SimpleReasonString", wintypes.LPWSTR)]

        self._ct, self._Neden = ctypes, _Neden
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        self._olustur = k.PowerCreateRequest
        self._olustur.argtypes, self._olustur.restype = [ctypes.POINTER(_Neden)], wintypes.HANDLE
        self._ayarla, self._temizle = k.PowerSetRequest, k.PowerClearRequest
        for f in (self._ayarla, self._temizle):
            f.argtypes, f.restype = [wintypes.HANDLE, ctypes.c_int], wintypes.BOOL
        self._kapat = k.CloseHandle
        self._kapat.argtypes, self._kapat.restype = [wintypes.HANDLE], wintypes.BOOL

    def olustur(self, neden: str):
        n = self._Neden(0, _BASIT_METIN, neden[:200])
        h = self._olustur(self._ct.byref(n))
        if not h or h == self._ct.c_void_p(-1).value:
            raise OSError(self._ct.get_last_error(), "PowerCreateRequest")
        return h

    def ayarla(self, h) -> None:
        if not self._ayarla(h, _SISTEM_GEREKLI):
            raise OSError(self._ct.get_last_error(), "PowerSetRequest")

    def temizle(self, h) -> None:
        self._temizle(h, _SISTEM_GEREKLI)

    def kapat(self, h) -> None:
        self._kapat(h)


def varsayilan_api():
    if sys.platform != "win32":
        return None
    try:
        return _WindowsApi()
    except (OSError, AttributeError):
        return None


@contextlib.contextmanager
def uyanik(neden: str, api=None, gunluk=None):
    """İş süresince bilgisayarı uyanık tut. Hata hiçbir zaman işi durdurmaz; yalnız günlüğe yazılır."""
    api = api if api is not None else varsayilan_api()
    h = None
    if api is not None:
        try:
            h = api.olustur(neden)
            api.ayarla(h)
        except OSError as e:
            if gunluk:
                gunluk(f"uyku engeli açılamadı: {e}")
            if h is not None:
                with contextlib.suppress(OSError):
                    api.kapat(h)
            h = None
    try:
        yield
    finally:
        if h is not None:
            with contextlib.suppress(OSError):
                api.temizle(h)
            with contextlib.suppress(OSError):
                api.kapat(h)
