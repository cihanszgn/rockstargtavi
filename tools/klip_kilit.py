"""Klip çıkarma kilidi: panelden başlatılan iş ile zamanlanmış günlük betik AYNI ANDA çalışmasın.

Kilit, çalışma dizininde `klip-cikar.kilit` dosyasıdır (JSON: pid, sahip, zaman). Dosya `O_EXCL` ile yaratılır.
Sahip süreç ölmüşse (PID yok) ya da dosya çok eskiyse (BAYAT_SN) kilit bayat sayılır ve alınır.
Windows'ta `os.kill(pid, 0)` süreci ÖLDÜRÜR; canlılık ctypes ile (OpenProcess + GetExitCodeProcess) ölçülür."""
# Deployment: stop all legacy launchers, update every launcher, then restart together.
# Legacy guard-only contenders cannot safely coexist with protocol-v2 orphan recovery.
from __future__ import annotations

import json
import os
import pathlib
import re
import threading
import subprocess
import contextlib
import shutil
import sys
if __package__:
    from . import klip_agac
else:
    import klip_agac
import time
import uuid
from typing import NamedTuple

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
# Günlük tur kilidine yazılır: bu sahip, döküm parçaları arasında bekleyen kesit işine yol verir (OncelikIstegi /
# DevirNoktasi). Alan yoksa (eski kodla başlamış tur ya da panel işi) kesit eskisi gibi kilidin boşalmasını bekler.
DEVIR = 2
ONCELIK_ADI = "klip-cikar.oncelik-v2"   # bekleyen kesit işinin isteği (panel ajanı yazar, beklerken tazeler)
DEVIR_ADI = "klip-cikar.devir-v2"       # günlük turun güvenli noktada verdiği izin (kesit bitene kadar durur)
ONCELIK_TAZE_SN = 60      # bu kadar tazelenmeyen istek bayat (ajan askıda/çökmüş)
DEVIR_BASLA_SN = 10       # izin bu sürede kullanılmazsa geri alınır
DEVIR_AZAMI_SN = 7200     # askıda kalan kesit günlük turu en çok bu kadar durdurur
DEVIR_SAHIBI_ENV = "KLIP_DEVIR_SAHIBI"   # günlük betik alt sürecine: kilidin tek kullanımlık nesli


class Kanal(NamedTuple):
    """Süren turdan sıra isteyen işin dosyaları. Kurallar aynı; hepsi aynı kısa kilitle (DEVIR_ADI) korunur."""
    istek: str
    devir: str
    butce: str
    agac: str


# Önce panel kesiti, sonra canlı tur (Cio, 2026-12-27: canlı önce; biten yayın turu canlı turu bekletmez).
KESIT_KANALI = Kanal(ONCELIK_ADI, DEVIR_ADI, "klip-cikar.butce-v2", "klip-kesit.agac")
CANLI_KANALI = Kanal("klip-cikar.oncelik-canli", "klip-cikar.devir-canli", "klip-cikar.butce-canli", "klip-canli.agac")
# Canlı dosyaları bilmeyen sabitlenmiş eski panel ajanı yalnız bu adı tanır: izinle çalışan canlı tur kendini buraya da
# yazar, yoksa izni veren tur ölünce ajan onun yanında kesit başlatır.
ESKI_DEVIR = "klip-cikar.devir"
CANLI_DEVIR = 1           # kilide yazılır: bu sahip canlı tura da yol verir (canlı turun kendisi yazmaz)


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

    def __init__(self, dizin: pathlib.Path, sahip: str, bayat_sn: float = BAYAT_SN, ad: str = KILIT_ADI,
                 devreder: bool = False, tur=None, canliya_yol: bool = True):
        self.dizin = pathlib.Path(dizin)
        self.yol = self.dizin / ad
        self.sahip = sahip
        self.bayat_sn = bayat_sn
        self.devreder = devreder
        self.canliya_yol = canliya_yol
        self.tur = tur or uuid.uuid4().hex
        self.elde = False
        self.nesil = None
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
            if self.yol.name == KILIT_ADI:
                try:
                    with kisa_kilit(self.dizin / DEVIR_ADI, 0):
                        sira = _gunluk_sirasi(self.dizin)
                        if sira and not (self.devreder and self.tur == sira['tur']
                                         and sira['pid'] == os.getpid()):
                            raise KilitDolu('günlük klip üretiminin sırası')
                        _bos_olmali(self.dizin)
                        _hesap_onar(self.dizin)
                        self.nesil = uuid.uuid4().hex
                        return self._al_korumali()
                except KilitDolu:       # KayitOkunamadi dahil: nedeni söyler
                    raise
                except (ValueError, OSError) as e:
                    raise KilitDolu("klip sahipliği doğrulanamadı") from e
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
        v = {"pid": os.getpid(), "sahip": self.sahip, "zaman": time.strftime("%Y-%m-%d %H:%M:%S"),
             "paket_kilidi": PROTOKOL, "koruma": KORUMA}
        if self.yol.name == KILIT_ADI:
            v.update(dogum=dogum(os.getpid()), nesil=self.nesil)
        if self.devreder:
            # Eski ajan "devir >= 1" kabul eder. O alanı asla ilan etme.
            v.update(kesit_protokol=DEVIR, tur=self.tur)
            if self.canliya_yol:
                v["canli_protokol"] = CANLI_DEVIR
        return v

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


def dogum(pid):
    """PID yeniden kullanılsa da değişen başlangıç kimliği. Erişim hatası ölüm kanıtı değildir."""
    if type(pid) is not int or not 0 < pid <= 0xffffffff:
        return None
    if os.name == "nt":
        import ctypes as c
        k = c.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = c.c_void_p
        h = c.c_void_p(k.OpenProcess(0x1000, False, pid))
        if not h:
            if c.get_last_error() == 87:
                return None
            raise c.WinError(c.get_last_error())
        try:
            zaman = [c.c_uint64() for _ in range(4)]
            if not k.GetProcessTimes(h, *(c.byref(x) for x in zaman)):
                raise c.WinError(c.get_last_error())
            return None if zaman[1].value else str(zaman[0].value)
        finally:
            k.CloseHandle(h)
    try:
        stat = pathlib.Path(f"/proc/{pid}/stat").read_bytes().rsplit(b") ", 1)[1].split()
        boot = pathlib.Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return None if stat[0] == b"Z" else boot + ":" + stat[19].decode()
    except FileNotFoundError:
        return None


def _ayni(pid, baslangic):
    return bool(baslangic) and dogum(pid) == baslangic


def devir_destekli(bilgi: dict | None) -> bool:
    if not isinstance(bilgi, dict) or "devir" in bilgi:
        return False
    v = bilgi.get("kesit_protokol")
    try:
        return (type(v) is int and v == DEVIR and bool(bilgi.get("nesil"))
                and _ayni(bilgi.get("pid"), bilgi.get("dogum")))
    except OSError:
        return False


def canliya_destekli(bilgi: dict | None) -> bool:
    return devir_destekli(bilgi) and bilgi.get("canli_protokol") == CANLI_DEVIR


def canli_yetkisi(dizin: pathlib.Path) -> str | None:
    """Bu süreç, durup yol veren bir turun izniyle çalışan canlı tur (ya da onun işçisi) mi? -> iznin kimliği"""
    try:
        v = _oku_saglam(pathlib.Path(dizin) / CANLI_KANALI.devir)
        pid = v.get("calisan")
        if v and not v.get("bitti") and _ayni(pid, v.get("calisan_dogum")) and (
                pid == os.getpid() or (pid == os.getppid() and os.environ.get(DEVIR_SAHIBI_ENV) == v["kimlik"])):
            return v["kimlik"]
    except (OSError, ValueError, KeyError):
        pass
    return None


def devir_yetkisi(dizin: pathlib.Path) -> bool:
    if canli_yetkisi(dizin):          # turun yerine çalışan canlı tur da kendi güvenli noktasında kesite yol verir
        return True
    bilgi = sahip_bilgisi(dizin)
    return devir_destekli(bilgi) and (
        bilgi["pid"] == os.getpid() or
        (os.environ.get(DEVIR_SAHIBI_ENV) == bilgi["nesil"] and bilgi["pid"] == os.getppid()))


def _yaz_atomik(yol: pathlib.Path, v: dict) -> None:
    gecici = yol.with_name(f"{yol.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with gecici.open("w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())           # yoksa elektrik kesintisi yerine boş ya da NUL dolu dosya bırakır
    for _ in range(50):
        try:
            os.replace(gecici, yol)
            return
        except PermissionError:        # Windows: o an okuyan var
            time.sleep(0.01)
    gecici.unlink(missing_ok=True)
    raise KilitDolu("öncelik dosyası yazılamadı")


def _sil(yol: pathlib.Path) -> None:
    for _ in range(50):
        try:
            yol.unlink(missing_ok=True)
            return
        except PermissionError:
            time.sleep(0.01)


def _oku_saglam(yol: pathlib.Path) -> dict:
    """Yalnız doğrulanmış yokluk boş döner. Bozuk ve erişilemeyen durum izin değildir."""
    try:
        v = json.loads(yol.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(v, dict) or not v:
        raise ValueError("geçersiz kilit durumu")
    return v


ISCI = "klip-isci.agac"
SIRA = "klip-cikar.sira-v2"
KESIT = KESIT_KANALI.agac
CANLI = CANLI_KANALI.agac
KAYIT_OKUNAMIYOR = "kilit kaydı okunamıyor"      # klip_gozetim.tur_sonu bu metni günlük alarma çevirir
AJANIN_YAZMADIGI = (*CANLI_KANALI, SIRA)         # yalnız turlar yazar; sürekli çalışan panel ajanı bunları tutmaz
_AJAN = re.compile(r"rockstargtavi-panel-ajan[\\/].*baslat\.py|[\\/]panel_ajan\.py", re.I)
_BETIK = re.compile(r"(?:^|[\\/\s\"])(?!python)([^\\/\s\"]+)\.(?:pyw?|exe)(?=[\s\"]|$)", re.I)      # çalıştırılan betik


class KayitOkunamadi(KilitDolu, ValueError):
    """Kayıt bozuk ve onu yazmış olabilecek bir süreç hâlâ çalışıyor (ya da çalışmadığı doğrulanamadı)."""


def _surecler():
    """Çalışan Python süreçleri: (pid, üst pid, komut satırı ya da None, başlangıç zamanı)."""
    import psutil       # yoksa ya da liste alınamazsa hata çağırana gider: kurtarma yapılmaz
    liste = []
    for p in psutil.process_iter():
        try:
            if not p.name().lower().startswith("python"):
                continue
            try:
                komut = " ".join(p.cmdline())
            except psutil.AccessDenied:
                komut = None
            liste.append((p.pid, p.ppid(), komut or None, p.create_time()))
        except psutil.NoSuchProcess:
            continue
    return liste


def _yazan_yasayabilir(yol, surecler) -> bool:
    """Kaydı yazmış olabilecek bir süreç çalışıyor mu? Kayıttan sonra başlayan yazmış olamaz; ne olduğu
    anlaşılamayan yazmış sayılır. Gözcü ve çoklu işlem çocukları üst süreçlerinin hükmünü alır."""
    an = yol.stat().st_mtime + 2
    eski = {pid: (ust, komut, bas) for pid, ust, komut, bas in surecler if bas <= an}

    def yazabilir(pid, derinlik=0):
        ust, komut, bas = eski[pid]
        if komut is None:
            return True
        if _AJAN.search(komut):
            return yol.name not in AJANIN_YAZMADIGI
        betik = _BETIK.search(re.split(r"\s-[cm]\s", komut)[0])
        if betik and not (betik[1].lower() == "klip_agac" and " --watch " in komut):
            return pathlib.Path(__file__).with_name(betik[1] + ".py").exists()
        return derinlik > 8 or ust not in eski or eski[ust][2] > bas or yazabilir(ust, derinlik + 1)

    return any(yazabilir(pid) for pid in eski)


def _oku_onar(yol: pathlib.Path) -> dict:
    """Kısa kilit altında okur. Okunamayan kaydı (elektrik kesintisi) yalnız onu yazmış olabilecek hiçbir süreç
    çalışmıyorsa kenara alır ve boş sayar. Yoklama yapılamazsa dokunmaz."""
    try:
        return _oku_saglam(yol)
    except ValueError as e:
        try:
            if not _yazan_yasayabilir(yol, _surecler()):
                kenar = yol.with_name(f"{yol.name}.bozuk-{time.time_ns()}")
                os.replace(yol, kenar)
                print(f"klip kilidi: okunamayan kayıt kenara alındı: {kenar.name}", file=sys.stderr)
                return {}
        except Exception:       # noqa: BLE001 - doğrulanamadı: kayıt yerinde kalır
            pass
        raise KayitOkunamadi(f"{KAYIT_OKUNAMIYOR}: {yol.name}") from e


def _agac_dolu(dizin, ad):
    yol = dizin / ad
    v = _oku_onar(yol)
    if not v:
        return False
    if v.get('bekliyor') and v.get('pid') and v.get('dogum') and v.get('nesil'):
        if not v.get('bitti') and _ayni(v['pid'], v['dogum']):
            return True
        yol.unlink(missing_ok=True)
        return False
    if not all(v.get(k) for k in ("pid", "dogum", "agac", "nesil")):
        raise ValueError("eksik süreç ağacı")
    if klip_agac.active(v, _ayni(v["pid"], v["dogum"])):
        return True
    yol.unlink(missing_ok=True)
    return False


def agac_kaydet(dizin, ad, nesil):
    onceki = _oku_saglam(dizin / ad)
    rezerve = (onceki.get('bekliyor') and onceki.get('nesil') == nesil
               and not onceki.get('bitti') and _ayni(onceki.get('pid'), onceki.get('dogum')))
    if not rezerve and _agac_dolu(dizin, ad):
        raise KilitDolu("önceki klip işi kapanıyor")
    _yaz_atomik(dizin / ad, dict(agac=klip_agac.attach(), pid=os.getpid(),
                                dogum=dogum(os.getpid()), nesil=nesil))


def agac_durdur(dizin, pid, nesil=None, ad=ISCI):
    with kisa_kilit(dizin / DEVIR_ADI, 1):
        v = _oku_saglam(dizin / ad)
        if (v.get("pid") != pid or (nesil and v.get("nesil") != nesil)
                or not _ayni(pid, v.get("dogum"))):
            return False
        klip_agac.active(v, True, terminate=True)
        return True


def alt_surec(bilgi):
    return (bilgi.get("pid") == os.getppid() and _ayni(bilgi["pid"], bilgi.get("dogum"))
            and bool(bilgi.get("nesil")) and os.environ.get(DEVIR_SAHIBI_ENV) == bilgi["nesil"])


def isci_baslat(dizin, komut, *, env, **kwargs):
    info = sahip_bilgisi(dizin) or {}
    nesil, agac = info.get("nesil"), ISCI
    if info.get("pid") != os.getpid() or not nesil:
        nesil, agac = canli_yetkisi(dizin), CANLI
        if not nesil:
            raise KilitDolu("genel kilit alınmadı")
    if not shutil.which(komut[0]):
        raise FileNotFoundError(komut[0])
    p = subprocess.Popen([sys.executable, "-B", str(pathlib.Path(klip_agac.__file__).resolve()),
                          str(dizin.resolve()), *komut],
                         env={**env, DEVIR_SAHIBI_ENV: nesil,
                              'KLIP_AGAC_BASLATAN_PID': str(os.getpid()),
                              'KLIP_AGAC_BASLATAN_DOGUM': dogum(os.getpid())}, **kwargs)
    p.klip_sahibi, p.klip_agaci = (dizin, nesil), agac
    return p


def isci_durdur(p):
    d, nesil = p.klip_sahibi
    try:
        if p.poll() is None and not agac_durdur(d, p.pid, nesil, ad=p.klip_agaci):
            p.kill()  # kayıt öncesi: işçi henüz iş başlatamaz
    except (KilitDolu, OSError, ValueError):
        if p.poll() is None:
            p.kill()  # bağımsız gözcü iş ağacını kapatır, kayıt bu sırada kalır
    p.wait(timeout=4)
    son = time.monotonic() + 3
    while True:
        with kisa_kilit(d / DEVIR_ADI, 1):
            if not _agac_dolu(d, p.klip_agaci):
                return
        if time.monotonic() >= son:
            raise KilitDolu("işçi süreçleri kapanıyor")
        time.sleep(.05)


def _bos_olmali(dizin):
    # Kabul ve geri alma ile aynı kısa kilit altında. Eski kuşağın izni de atlanmaz.
    if any(_agac_dolu(dizin, ad) for ad in (KESIT, CANLI, ISCI)):
        raise KilitDolu("başka bir klip işi")
    for ad in (DEVIR_ADI, CANLI_KANALI.devir, ESKI_DEVIR):
        yol = dizin / ad
        v = _oku_onar(yol)
        if not v:
            continue
        if v.get("bitti"):
            yol.unlink(missing_ok=True)
            continue
        alan = "calisan" if "calisan" in v else "veren"
        pid = v.get(alan)
        if type(pid) is not int or pid <= 0 or not v.get("kimlik"):
            raise ValueError("eksik devir")
        baslangic = v.get(alan + "_dogum")
        if _ayni(pid, baslangic) if baslangic else dogum(pid) is not None:
            raise KilitDolu("başka bir klip işi")
        yol.unlink(missing_ok=True)


BUTCE = KESIT_KANALI.butce


def _hesap_onar(dizin):
    """Bozuk bütçe ya da istek kilidi almaya engel değildir; ama turun her devir noktasını düşürür."""
    for kanal in (KESIT_KANALI, CANLI_KANALI):
        for ad in (kanal.butce, kanal.istek):
            with contextlib.suppress(KayitOkunamadi, OSError):
                _oku_onar(dizin / ad)


def _gunluk_sirasi(d):
    v = _oku_onar(pathlib.Path(d) / SIRA)
    if not v:
        return None
    if not all(v.get(k) for k in ('pid', 'dogum', 'tur')):
        raise ValueError('günlük sıra kimliği okunamadı')
    if _ayni(v['pid'], v['dogum']):
        return v
    (pathlib.Path(d) / SIRA).unlink(missing_ok=True)
    return None


class GunlukSirasi:
    """Yayıncılar arasındaki boşluk yeni kesitlere sınırsız doğrudan geçiş vermez."""
    def __init__(self, dizin, tur):
        self.dizin, self.tur = pathlib.Path(dizin), tur

    def __enter__(self):
        with kisa_kilit(self.dizin / DEVIR_ADI, 5):
            if _gunluk_sirasi(self.dizin):
                raise KilitDolu('günlük klip üretiminin sırası')
            _yaz_atomik(self.dizin / SIRA, dict(pid=os.getpid(), dogum=dogum(os.getpid()), tur=self.tur))
        return self

    def __exit__(self, *args):
        with kisa_kilit(self.dizin / DEVIR_ADI, 5):
            v = _oku_saglam(self.dizin / SIRA)
            if v.get('pid') == os.getpid() and v.get('tur') == self.tur:
                (self.dizin / SIRA).unlink(missing_ok=True)


class DevirErtelendi(SystemExit):
    """Normal model/indirme hata yakalayıcıları GPU işini yeniden başlatmasın."""


def _tur_siniri(kanal):
    """Bir turdan alınabilecek toplam süre. Canlı tur önce gelir: toplamı sınırsız (her seferi ve arası sınırlı)."""
    return DEVIR_AZAMI_SN if kanal is KESIT_KANALI else float("inf")


def _butce(d, info, kanal=KESIT_KANALI):
    v = _oku_saglam(d / kanal.butce)
    if v.get("tur") != info["tur"]:
        return dict(tur=info["tur"], toplam=0., borc=0, kredi=0., nesil=info["nesil"])
    if v["nesil"] != info["nesil"]:
        v.update(nesil=info["nesil"], kredi=0.)
    return v


def _gecen(d, izin):
    """İznin süresi. Canlı turun içinde kesite verilen süre kesitin hesabındadır, iki kez sayılmaz."""
    sure = time.monotonic() - izin["basladi"]
    if "kesit_kredi" in izin:
        sure -= _kanal_kredisi(d, izin["nesil"], KESIT_KANALI) - izin["kesit_kredi"]
    return max(0., sure)


def _kanal_kredisi(d, nesil, kanal):
    b = _oku_saglam(d / kanal.butce)
    if b.get("nesil") != nesil:
        return 0.
    izin = _oku_saglam(d / kanal.devir)
    ek, sinir = 0., _tur_siniri(kanal)
    if (izin.get("nesil") == nesil and "calisan" in izin
            and _ayni(izin["calisan"], izin.get("calisan_dogum"))
            and _ayni(izin["veren"], izin.get("veren_dogum"))):
        ek = _gecen(d, izin)
    return min(sinir, b["kredi"] + min(ek, sinir - b["toplam"]))


def devir_kredisi(d, nesil):
    """Sadece bu işçinin doğrulanmış devir süresi. Süre hesabında duvar saati kullanılmaz."""
    with kisa_kilit(d / DEVIR_ADI, .2):
        canli = _oku_saglam(d / CANLI_KANALI.devir)
        if canli and canli.get("kimlik") == nesil:      # izinle çalışan canlı turun işçisi: içindeki kesitin süresi
            return _kanal_kredisi(d, canli["nesil"], KESIT_KANALI)
        return sum(_kanal_kredisi(d, nesil, kanal) for kanal in (KESIT_KANALI, CANLI_KANALI))


def son_devir_kredisi(d, nesil, onceki, deneme=4):
    """Süre dolarken paylaşım ihlalini kısa ve sınırlı yeniden okumayla uzlaştır."""
    for i in range(deneme):
        try:
            return max(onceki, devir_kredisi(d, nesil))
        except (KilitDolu, OSError, ValueError, KeyError, TypeError):
            if i + 1 < deneme:
                time.sleep(.05)
    return onceki


def _hesapla(d, izin, kanal):
    if "basladi" not in izin:
        return
    b = _oku_saglam(d / kanal.butce)
    if b.get("nesil") == izin.get("nesil") and b.get("son") != izin["kimlik"]:
        sure = min(_tur_siniri(kanal) - b["toplam"], _gecen(d, izin))
        b.update(kredi=b["kredi"] + sure, toplam=b["toplam"] + sure, son=izin["kimlik"])
        _yaz_atomik(d / kanal.butce, b)


def gecerli_istek(dizin, kanal=KESIT_KANALI):
    yol = pathlib.Path(dizin) / kanal.istek
    try:
        v = _oku_saglam(yol)
        if (v.get("protokol") == DEVIR and type(v["protokol"]) is int and v.get("kimlik")
                and 0 <= time.time() - yol.stat().st_mtime <= ONCELIK_TAZE_SN
                and _ayni(v.get("pid"), v.get("dogum"))):
            return v
    except (OSError, ValueError):
        pass
    return None


class OncelikIstegi:
    kanal = KESIT_KANALI
    destekli = staticmethod(devir_destekli)

    def __init__(self, dizin, sahip):
        self.dizin = pathlib.Path(dizin)
        self.sahip = sahip
        self.kimlik = uuid.uuid4().hex
        self.kilit = self.dizin / DEVIR_ADI
        self.yol = self.dizin / self.kanal.devir
        self.istek = self.dizin / self.kanal.istek

    def iste(self):
        with kisa_kilit(self.kilit, 5):
            v = gecerli_istek(self.dizin, self.kanal)
            if v and v["kimlik"] != self.kimlik:
                return False
            info = sahip_bilgisi(self.dizin)
            if info and not self.destekli(info):
                return False
            if info and _butce(self.dizin, info, self.kanal)["toplam"] >= _tur_siniri(self.kanal):
                return False
            _yaz_atomik(self.istek, dict(pid=os.getpid(), dogum=dogum(os.getpid()), protokol=DEVIR,
                                        nesil=(info or {}).get("nesil"), kimlik=self.kimlik,
                                        sahip=self.sahip, zaman=time.time()))
            return True

    def izin(self):
        with kisa_kilit(self.kilit, 5):
            v = _oku_saglam(self.yol)
            if v.get("kimlik") != self.kimlik or "calisan" in v:
                return False
            if not _ayni(v.get("veren"), v.get("veren_dogum")):
                self.yol.unlink(missing_ok=True)
                return False
            info = sahip_bilgisi(self.dizin)
            req = gecerli_istek(self.dizin, self.kanal)
            if (not self.destekli(info) or not req or req["kimlik"] != self.kimlik
                    or req["pid"] != os.getpid() or v.get("protokol") != DEVIR
                    or type(v["protokol"]) is not int or v.get("nesil") != info["nesil"]
                    or req.get("nesil") != info["nesil"] or time.monotonic() >= v["son"]):
                return False
            self._agac_beklet()
            b = _butce(self.dizin, info, self.kanal)
            b["borc"] = v["parca"]
            _yaz_atomik(self.dizin / self.kanal.butce, b)
            ben, ek = dict(calisan=os.getpid(), calisan_dogum=dogum(os.getpid())), {}
            if self.kanal is CANLI_KANALI:
                ek["kesit_kredi"] = _kanal_kredisi(self.dizin, info["nesil"], KESIT_KANALI)
                _yaz_atomik(self.dizin / ESKI_DEVIR, dict(ben, kimlik=self.kimlik))
            _yaz_atomik(self.yol, dict(v, **ben, basladi=time.monotonic(), **ek))
            return True

    def dogrudan(self):
        with kisa_kilit(self.kilit, 5):
            self._agac_beklet()

    def _agac_beklet(self):
        if _agac_dolu(self.dizin, self.kanal.agac):
            raise KilitDolu('önceki kesit kapanıyor')
        _yaz_atomik(self.dizin / self.kanal.agac, dict(pid=os.getpid(), dogum=dogum(os.getpid()),
                                            nesil=self.kimlik, bekliyor=True))

    def birak(self):
        for deneme in range(4):
            try:
                with kisa_kilit(self.kilit, 1):
                    # Önce kalıcı bitiş: istek silinemese de canlı ajan çalışan kesit sayılmaz.
                    agac = _oku_saglam(self.dizin / self.kanal.agac)
                    if agac.get("nesil") == self.kimlik:
                        _yaz_atomik(self.dizin / self.kanal.agac, dict(agac, bitti=True))
                    v = _oku_saglam(self.yol)
                    if v.get("kimlik") == self.kimlik:
                        _hesapla(self.dizin, v, self.kanal)
                        _yaz_atomik(self.yol, dict(v, bitti=True))
                    if agac.get("nesil") == self.kimlik:
                        _agac_dolu(self.dizin, self.kanal.agac)
                    if v.get("kimlik") == self.kimlik:
                        self.yol.unlink(missing_ok=True)
                    if _oku(self.dizin / ESKI_DEVIR).get("kimlik") == self.kimlik:
                        (self.dizin / ESKI_DEVIR).unlink(missing_ok=True)
                    if _oku_saglam(self.istek).get("kimlik") == self.kimlik:
                        _yaz_atomik(self.istek, {"kimlik": self.kimlik, "bitti": True})
                        self.istek.unlink(missing_ok=True)
                return
            except (KilitDolu, OSError):
                if deneme == 3:
                    raise
                time.sleep(.05)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.birak()


class CanliIstegi(OncelikIstegi):
    """Canlı turun isteği: ayrı dosya, panel kesitinin tek kişilik sırasını doldurmaz."""
    kanal = CANLI_KANALI
    destekli = staticmethod(canliya_destekli)


class DevirNoktasi:
    """Bir kabulden sonra en az bir gerçek iş birimi. Bütçe yayıncılar arasında turla taşınır.
    Önce bekleyen kesite, sonra bekleyen canlı tura yol verilir; canlı tur da kendi noktalarında kesite yol verir."""
    def __init__(self, dizin, en_az_parca=1, basla_sn=DEVIR_BASLA_SN, azami_sn=DEVIR_AZAMI_SN,
                 aralik=1., gunluk=None, yetkili=None):
        self.dizin = pathlib.Path(dizin)
        self.kilit = self.dizin / DEVIR_ADI
        self.en_az_parca = max(1, en_az_parca)
        self.basla_sn, self.azami_sn, self.aralik = basla_sn, azami_sn, aralik
        self.gunluk = gunluk
        self.yetkili = yetkili or (lambda: devir_yetkisi(self.dizin))

    def _yaz(self, mesaj):
        if self.gunluk:
            try:
                self.gunluk(mesaj)
            except Exception:
                pass

    def _bekle(self, kimlik, kanal):
        t0, yol = time.monotonic(), self.dizin / kanal.devir
        while True:
            # a slow disk under the short lock must not end a round that may still wait
            with kisa_kilit(self.kilit, max(5, t0 + self.azami_sn - time.monotonic())):
                v = _oku_saglam(yol)
                simdi = time.monotonic()
                if v and v.get("kimlik") != kimlik:
                    raise DevirErtelendi("devir kimliği değişti")
                dolu = _agac_dolu(self.dizin, kanal.agac)
                if v and "calisan" in v:
                    pid = v["calisan"]
                    if type(pid) is not int or pid <= 0:
                        raise DevirErtelendi("kesit sahibi belirsiz")
                    canli = (_ayni(pid, v["calisan_dogum"]) if v.get("calisan_dogum")
                             else dogum(pid) is not None)
                    if (not canli or v.get("bitti")) and not dolu:
                        _hesapla(self.dizin, v, kanal)
                        yol.unlink(missing_ok=True)
                        v = {}
                elif v:
                    req = gecerli_istek(self.dizin, kanal)
                    if (not req or req["kimlik"] != kimlik or simdi >= v.get("son", 0)
                            or not _ayni(v.get("veren"), v.get("veren_dogum"))):
                        yol.unlink(missing_ok=True)
                        v = {}
                if not v and not dolu:
                    return simdi - t0
                if simdi - t0 >= self.azami_sn:
                    is_adi = "kesit" if kanal is KESIT_KANALI else "canlı tur"
                    self._yaz(f"{is_adi} sürüyor; günlük iş ertelendi")
                    raise DevirErtelendi(f"{is_adi} sürüyor")
            time.sleep(self.aralik)

    def nokta(self, tamamlandi=False):
        try:
            return self._nokta(tamamlandi)
        except (KilitDolu, OSError, ValueError, TypeError, KeyError) as e:
            raise DevirErtelendi("devir güvenliği doğrulanamadı") from e

    def _nokta(self, tamamlandi):
        kredi = self._kanal_noktasi(KESIT_KANALI, tamamlandi)
        if canliya_destekli(sahip_bilgisi(self.dizin)) and self.yetkili() and not canli_yetkisi(self.dizin):
            if canli := self._kanal_noktasi(CANLI_KANALI, tamamlandi):
                kredi += canli + self._kanal_noktasi(KESIT_KANALI, False)   # canlı turun son adımında gelmiş kesit
        return kredi

    def _kanal_noktasi(self, kanal, tamamlandi):
        d, yol = self.dizin, self.dizin / kanal.devir
        if not self.yetkili() and not yol.exists():
            if os.environ.get(DEVIR_SAHIBI_ENV):
                raise DevirErtelendi("başlatan süreç kayboldu; iş ertelendi")
            return 0.
        with kisa_kilit(self.kilit, 5):
            v = _oku_saglam(yol)
            if v:
                kimlik = v["kimlik"]
            elif _agac_dolu(d, kanal.agac):
                raise DevirErtelendi("kesit süreçleri kapanıyor")
            else:
                info = sahip_bilgisi(d)
                if not self.yetkili() or not devir_destekli(info):
                    return 0.
                b = _butce(d, info, kanal)
                if tamamlandi and b["borc"]:
                    b["borc"] -= 1
                    _yaz_atomik(d / kanal.butce, b)
                req = gecerli_istek(d, kanal)
                if (b["borc"] or b["toplam"] >= _tur_siniri(kanal)
                        or not req or req.get("nesil") != info["nesil"]):
                    return 0.
                kimlik = req["kimlik"]
                _yaz_atomik(d / kanal.butce, b)
                _yaz_atomik(yol, dict(veren=os.getpid(), veren_dogum=dogum(os.getpid()),
                                           nesil=info["nesil"], kimlik=kimlik, protokol=DEVIR,
                                           parca=self.en_az_parca, son=time.monotonic()+self.basla_sn))
        self._yaz(f"bekleyen {'kesit' if kanal is KESIT_KANALI else 'canlı tur'} için güvenli noktada duruldu")
        kredi = self._bekle(kimlik, kanal)
        if not self.yetkili():
            raise DevirErtelendi("launcher authority lost after handoff")
        return kredi


_noktalar: dict[str, DevirNoktasi] = {}
_noktalar_k = threading.Lock()


def devir_noktasi(dizin: pathlib.Path, gunluk=None) -> DevirNoktasi:
    """Süreç başına çalışma dizini başına tek nokta: döküm ve kesim aynı aç-bırakmama sayacını paylaşır."""
    anahtar = os.path.normcase(str(pathlib.Path(dizin).resolve()))
    with _noktalar_k:
        n = _noktalar.get(anahtar)
        if n is None:
            d = pathlib.Path(dizin)
            n = _noktalar[anahtar] = DevirNoktasi(d, gunluk=gunluk, yetkili=lambda: devir_yetkisi(d))
        return n


def oncelige_yol_ver(dizin: pathlib.Path, azami_sn: float = 60, aralik: float = 1.0) -> float:
    """Günlük tur bir yayıncıyı bitirip genel kilidi bıraktıktan sonra, yeniden almadan önce: taze kesit isteği varsa
    panel kilidi alana (ya da istek kalkana) dek en çok `azami_sn` bekler. Beklenen saniyeyi döndürür."""
    try:
        with kisa_kilit(pathlib.Path(dizin) / DEVIR_ADI, 5):
            sira = _gunluk_sirasi(dizin)
    except (KilitDolu, OSError, ValueError):
        return 0                # nedenini kilidi almaya çalışan söyler
    if sira or gecerli_istek(dizin) is None:
        return 0
    t0 = time.monotonic()
    while (sahip_bilgisi(dizin) is None and gecerli_istek(dizin) is not None
           and time.monotonic() - t0 < azami_sn):
        time.sleep(aralik)
    return time.monotonic() - t0
