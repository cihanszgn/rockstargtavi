"""Klip çıkarma kilidi: panelden başlatılan iş ile zamanlanmış günlük betik AYNI ANDA çalışmasın.

Kilit, çalışma dizininde `klip-cikar.kilit` dosyasıdır (JSON: pid, sahip, zaman). Dosya `O_EXCL` ile yaratılır.
Sahip süreç ölmüşse (PID yok) ya da dosya çok eskiyse (BAYAT_SN) kilit bayat sayılır ve alınır.
Windows'ta `os.kill(pid, 0)` süreci ÖLDÜRÜR; canlılık ctypes ile (OpenProcess + GetExitCodeProcess) ölçülür."""
from __future__ import annotations

import json
import os
import pathlib
import time

KILIT_ADI = "klip-cikar.kilit"
PAKET_KILIT_ADI = ".paket.kilit"   # paket klasöründe (cikti/<paket>/): o klasöre yazan tek iş
BAYAT_SN = 8 * 3600     # PID okunamazsa en çok bu kadar eski kilit geçerli sayılır
# Genel kilit dosyasına yazılır: sahip ve onun başlattığı her yazar paket kilidine uyar. Alan yoksa (bu düzenden önce
# başlamış süreç) panel işi eskisi gibi genel kilidin boşalmasını bekler (DA ek madde, 2026-12-16).
PROTOKOL = 1
# Koruma (işletim sistemi) kilidiyle yazılan dosyaya konur. Korumayı tutan süreç bu alanlı bir dosyayı bayat sayar:
# sahibi korumayı tutmuyorsa çalışmıyordur (silinemeyen bırakma kalıntısı, PID yeniden kullanımı). `paket_kilidi`
# tek başına yetmez: 06:03–09:56 (16 Aralık) arası kod onu korumasız yazdı ve hâlâ çalışan süreç olabilir.
KORUMA = 1


class KilitDolu(Exception):
    """Kilit başka bir süreçte; `sahip` kimde olduğunu söyler."""

    def __init__(self, sahip: str):
        super().__init__(sahip)
        self.sahip = sahip


def pid_canli(pid: int) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            kod = ctypes.c_ulong()
            if not k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(kod)):
                return True
            return kod.value == 259                    # STILL_ACTIVE
        finally:
            k.CloseHandle(ctypes.c_void_p(h))
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _oku(yol: pathlib.Path) -> dict:
    try:
        v = json.loads(yol.read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def _bayat_mi(yol: pathlib.Path, bayat_sn: float) -> bool:
    try:
        yas = time.time() - yol.stat().st_mtime
    except OSError:
        return True
    v = _oku(yol)
    pid = v.get("pid")
    if isinstance(pid, int):
        return not pid_canli(pid)
    return yas > bayat_sn


def _koruma_kalintisi(yol: pathlib.Path) -> bool:
    """Koruma düzeniyle yazılmış dosya mı? Yalnız korumayı tutan çağırır; o an başka sahip olamaz."""
    v = _oku(yol).get("koruma")
    return isinstance(v, int) and not isinstance(v, bool) and v >= KORUMA


class IsletimKilidi:
    """Silinmeyen dosya üzerindeki işletim sistemi kilidi; süreç ölünce kendiliğinden bırakılır.

    Dosya adını silmek yeni bir inode üzerinde ikinci sahip yaratır. Bu yüzden bu dosya asla silinmez.
    """

    def __init__(self, yol: pathlib.Path):
        self.yol = pathlib.Path(yol)
        self.f = None

    def al(self):
        self.yol.parent.mkdir(parents=True, exist_ok=True)
        f = self.yol.open('a+b')
        try:
            if os.name == 'nt':
                import msvcrt
                if f.seek(0, 2) == 0:
                    f.write(b'0')
                    f.flush()
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            raise KilitDolu('başka bir klip çıkarma işi') from None
        self.f = f
        return self

    def birak(self):
        f, self.f = self.f, None
        if f is not None:
            try:
                if os.name == 'nt':
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            finally:
                f.close()

    def __enter__(self):
        return self.al()

    def __exit__(self, *args):
        self.birak()


class Kilit:
    """`with Kilit(dizin, "panel") as k:` ya da `k.al()` / `k.birak()`. Dolu ise KilitDolu."""

    def __init__(self, dizin: pathlib.Path, sahip: str, bayat_sn: float = BAYAT_SN, ad: str = KILIT_ADI):
        self.dizin = pathlib.Path(dizin)
        self.yol = self.dizin / ad
        self.sahip = sahip
        self.bayat_sn = bayat_sn
        self.elde = False
        self._koruma = IsletimKilidi(self.yol.with_name(self.yol.name + ".guard"))

    def al(self) -> "Kilit":
        if self.elde:
            raise KilitDolu(self.sahip)
        try:
            self._koruma.al()
        except KilitDolu:
            # Koruma dolu: kilit sahibi çalışıyor. Kullanıcıya genel metin değil, kilit dosyasındaki sahip söylenir.
            raise KilitDolu(self.sahip_tahmini()) from None
        try:
            return self._al_korumali()
        except BaseException:
            self._koruma.birak()
            raise

    def _al_korumali(self) -> "Kilit":
        self.dizin.mkdir(parents=True, exist_ok=True)
        for _ in range(3):
            try:
                fd = os.open(str(self.yol), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except PermissionError:
                # Windows: kilit dosyası o an siliniyor (silme beklemede) ya da okunuyor; kısa süreli doluluk.
                raise KilitDolu(self.sahip_tahmini()) from None
            except FileExistsError:
                if _koruma_kalintisi(self.yol):
                    # Korumayı biz tutuyoruz: bu dosyanın sahibi çalışmıyor. Silinemiyorsa (okuyan var) yerine yazılır.
                    try:
                        self.yol.unlink()
                        continue
                    except FileNotFoundError:
                        continue
                    except OSError:
                        if self._yerine_yaz():
                            return self
                        raise KilitDolu(self.sahip_tahmini()) from None
                if _bayat_mi(self.yol, self.bayat_sn):
                    try:
                        self.yol.unlink()
                    except OSError:
                        pass
                    continue
                raise KilitDolu(str(_oku(self.yol).get("sahip") or "başka bir klip çıkarma işi")) from None
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._icerik(), f)
            self.elde = True
            return self
        raise KilitDolu("başka bir klip çıkarma işi")

    def _icerik(self) -> dict:
        return {"pid": os.getpid(), "sahip": self.sahip, "zaman": time.strftime("%Y-%m-%d %H:%M:%S"),
                "paket_kilidi": PROTOKOL, "koruma": KORUMA}

    def _yerine_yaz(self) -> bool:
        try:
            with open(self.yol, "r+", encoding="utf-8") as f:
                f.truncate(0)
                json.dump(self._icerik(), f)
        except OSError:
            return False
        self.elde = True
        return True

    def tazele(self) -> None:
        if self.elde:
            try:
                os.utime(self.yol, None)
            except OSError:
                pass

    def sahip_tahmini(self) -> str:
        return str(_oku(self.yol).get("sahip") or "başka bir klip çıkarma işi")

    def birak(self) -> None:
        try:
            self._birak_korumali()
        finally:
            self._koruma.birak()

    def _birak_korumali(self) -> None:
        if self.elde:
            self.elde = False
            # Windows'ta o an dosyayı okuyan başka iş silmeyi kısa süre reddeder; birkaç kez denenir. Yine kalırsa
            # `koruma` alanı sayesinde korumayı sonra alan (bu süreç dahil) onu bayat sayar.
            for _ in range(100):
                try:
                    v = json.loads(self.yol.read_text(encoding="utf-8"))
                    if isinstance(v, dict) and v.get("pid") == os.getpid():
                        self.yol.unlink()
                    return
                except FileNotFoundError:
                    return
                except ValueError:
                    return          # içerik bozuk/başkasının: dokunulmaz (bayat kuralı çözer)
                except OSError:
                    time.sleep(0.01)

    def __enter__(self):
        return self.al()

    def __exit__(self, *a):
        self.birak()


class PaketKilidi(Kilit):
    """Tek paket klasörü (cikti/<paket>/) için: panel işi ve günlük üretim aynı klibe aynı anda yazmaz."""

    def __init__(self, paket_dizini: pathlib.Path, sahip: str, bayat_sn: float = BAYAT_SN):
        super().__init__(paket_dizini, sahip, bayat_sn, PAKET_KILIT_ADI)


def sahip_bilgisi(dizin: pathlib.Path, ad: str = KILIT_ADI) -> dict | None:
    """Kilit geçerli biçimde tutuluyorsa içeriği (pid, sahip, zaman, paket_kilidi); boş ya da bayatsa None."""
    yol = pathlib.Path(dizin) / ad
    if not yol.exists() or _bayat_mi(yol, BAYAT_SN):
        return None
    return _oku(yol) or {"sahip": "başka bir klip çıkarma işi"}


def paralel_izinli(bilgi: dict | None) -> bool:
    """Genel kilidin sahibi paket kilidine uyuyor mu? (Kilit boşsa da True: genel kilit zaten alınabilir.)"""
    if bilgi is None:
        return True
    v = bilgi.get("paket_kilidi")
    return isinstance(v, int) and not isinstance(v, bool) and v >= PROTOKOL


class kisa_kilit:
    """Ortak küçük dosyanın oku-değiştir-yaz adımı için kısa kilit: `with kisa_kilit(yol):` (en çok `bekle_sn` bekler)."""

    def __init__(self, hedef: pathlib.Path, bekle_sn: float = 60.0):
        hedef = pathlib.Path(hedef)
        self.k = Kilit(hedef.parent, f"kısa: {hedef.name}", bayat_sn=600, ad=hedef.name + ".kilit")
        self.bekle_sn = bekle_sn

    def __enter__(self):
        son = time.monotonic() + self.bekle_sn
        while True:
            try:
                return self.k.al()
            except KilitDolu:
                if time.monotonic() >= son:
                    raise
                time.sleep(0.02)

    def __exit__(self, *a):
        self.k.birak()
