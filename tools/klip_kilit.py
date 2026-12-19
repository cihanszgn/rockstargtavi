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
                 devreder: bool = False, tur=None):
        self.dizin = pathlib.Path(dizin)
        self.yol = self.dizin / ad
        self.sahip = sahip
        self.bayat_sn = bayat_sn
        self.devreder = devreder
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
                        self.nesil = uuid.uuid4().hex
                        return self._al_korumali()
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


def devir_yetkisi(dizin: pathlib.Path) -> bool:
    bilgi = sahip_bilgisi(dizin)
    return devir_destekli(bilgi) and (
        bilgi["pid"] == os.getpid() or
        (os.environ.get(DEVIR_SAHIBI_ENV) == bilgi["nesil"] and bilgi["pid"] == os.getppid()))


def _yaz_atomik(yol: pathlib.Path, v: dict) -> None:
    gecici = yol.with_name(f"{yol.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    gecici.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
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
KESIT = "klip-kesit.agac"


def _agac_dolu(dizin, ad):
    yol = dizin / ad
    v = _oku_saglam(yol)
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
    info = sahip_bilgisi(dizin)
    if not info or info.get("pid") != os.getpid() or not info.get("nesil"):
        raise KilitDolu("genel kilit alınmadı")
    if not shutil.which(komut[0]):
        raise FileNotFoundError(komut[0])
    p = subprocess.Popen([sys.executable, "-B", str(pathlib.Path(klip_agac.__file__).resolve()),
                          str(dizin.resolve()), *komut],
                         env={**env, DEVIR_SAHIBI_ENV: info["nesil"],
                              'KLIP_AGAC_BASLATAN_PID': str(os.getpid()),
                              'KLIP_AGAC_BASLATAN_DOGUM': dogum(os.getpid())}, **kwargs)
    p.klip_sahibi = (dizin, info["nesil"])
    return p


def isci_durdur(p):
    d, nesil = p.klip_sahibi
    try:
        if p.poll() is None and not agac_durdur(d, p.pid, nesil):
            p.kill()  # kayıt öncesi: işçi henüz iş başlatamaz
    except (KilitDolu, OSError, ValueError):
        if p.poll() is None:
            p.kill()  # bağımsız gözcü iş ağacını kapatır, kayıt bu sırada kalır
    p.wait(timeout=4)
    son = time.monotonic() + 3
    while True:
        with kisa_kilit(d / DEVIR_ADI, 1):
            if not _agac_dolu(d, ISCI):
                return
        if time.monotonic() >= son:
            raise KilitDolu("işçi süreçleri kapanıyor")
        time.sleep(.05)


def _bos_olmali(dizin):
    # Kabul ve geri alma ile aynı kısa kilit altında. Eski kuşağın izni de atlanmaz.
    if _agac_dolu(dizin, KESIT) or _agac_dolu(dizin, ISCI):
        raise KilitDolu("başka bir klip işi")
    for ad in (DEVIR_ADI, "klip-cikar.devir"):
        yol = dizin / ad
        v = _oku_saglam(yol)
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


BUTCE = "klip-cikar.butce-v2"
SIRA = "klip-cikar.sira-v2"


def _gunluk_sirasi(d):
    v = _oku_saglam(pathlib.Path(d) / SIRA)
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


def _butce(d, info):
    v = _oku_saglam(d / BUTCE)
    if v.get("tur") != info["tur"]:
        return dict(tur=info["tur"], toplam=0., borc=0, kredi=0., nesil=info["nesil"])
    if v["nesil"] != info["nesil"]:
        v.update(nesil=info["nesil"], kredi=0.)
    return v


def devir_kredisi(d, nesil):
    """Sadece bu işçinin doğrulanmış devir süresi. Süre hesabında duvar saati kullanılmaz."""
    with kisa_kilit(d / DEVIR_ADI, .2):
        b = _oku_saglam(d / BUTCE)
        if b.get("nesil") != nesil:
            return 0.
        izin = _oku_saglam(d / DEVIR_ADI)
        ek = 0.
        if (izin.get("nesil") == nesil and "calisan" in izin
                and _ayni(izin["calisan"], izin.get("calisan_dogum"))
                and _ayni(izin["veren"], izin.get("veren_dogum"))):
            ek = max(0., time.monotonic() - izin["basladi"])
        return min(DEVIR_AZAMI_SN, b["kredi"] + min(ek, DEVIR_AZAMI_SN - b["toplam"]))


def son_devir_kredisi(d, nesil, onceki, deneme=4):
    """Süre dolarken paylaşım ihlalini kısa ve sınırlı yeniden okumayla uzlaştır."""
    for i in range(deneme):
        try:
            return max(onceki, devir_kredisi(d, nesil))
        except (KilitDolu, OSError, ValueError, KeyError, TypeError):
            if i + 1 < deneme:
                time.sleep(.05)
    return onceki


def _hesapla(d, izin):
    if "basladi" not in izin:
        return
    b = _oku_saglam(d / BUTCE)
    if b.get("nesil") == izin.get("nesil") and b.get("son") != izin["kimlik"]:
        sure = min(DEVIR_AZAMI_SN - b["toplam"], max(0., time.monotonic() - izin["basladi"]))
        b.update(kredi=b["kredi"] + sure, toplam=b["toplam"] + sure, son=izin["kimlik"])
        _yaz_atomik(d / BUTCE, b)


def gecerli_istek(dizin):
    yol = pathlib.Path(dizin) / ONCELIK_ADI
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
    def __init__(self, dizin, sahip):
        self.dizin = pathlib.Path(dizin)
        self.sahip = sahip
        self.kimlik = uuid.uuid4().hex
        self.yol = self.dizin / DEVIR_ADI
        self.istek = self.dizin / ONCELIK_ADI

    def iste(self):
        with kisa_kilit(self.yol, 5):
            v = gecerli_istek(self.dizin)
            if v and v["kimlik"] != self.kimlik:
                return False
            info = sahip_bilgisi(self.dizin)
            if info and not devir_destekli(info):
                return False
            if info and _butce(self.dizin, info)["toplam"] >= DEVIR_AZAMI_SN:
                return False
            _yaz_atomik(self.istek, dict(pid=os.getpid(), dogum=dogum(os.getpid()), protokol=DEVIR,
                                        nesil=(info or {}).get("nesil"), kimlik=self.kimlik,
                                        sahip=self.sahip, zaman=time.time()))
            return True

    def izin(self):
        with kisa_kilit(self.yol, 5):
            v = _oku_saglam(self.yol)
            if v.get("kimlik") != self.kimlik or "calisan" in v:
                return False
            if not _ayni(v.get("veren"), v.get("veren_dogum")):
                self.yol.unlink(missing_ok=True)
                return False
            info = sahip_bilgisi(self.dizin)
            req = gecerli_istek(self.dizin)
            if (not devir_destekli(info) or not req or req["kimlik"] != self.kimlik
                    or req["pid"] != os.getpid() or v.get("protokol") != DEVIR
                    or type(v["protokol"]) is not int or v.get("nesil") != info["nesil"]
                    or req.get("nesil") != info["nesil"] or time.monotonic() >= v["son"]):
                return False
            self._agac_beklet()
            b = _butce(self.dizin, info)
            b["borc"] = v["parca"]
            _yaz_atomik(self.dizin / BUTCE, b)
            _yaz_atomik(self.yol, dict(v, calisan=os.getpid(), calisan_dogum=dogum(os.getpid()),
                                        basladi=time.monotonic()))
            return True

    def dogrudan(self):
        with kisa_kilit(self.yol, 5):
            self._agac_beklet()

    def _agac_beklet(self):
        if _agac_dolu(self.dizin, KESIT):
            raise KilitDolu('önceki kesit kapanıyor')
        _yaz_atomik(self.dizin / KESIT, dict(pid=os.getpid(), dogum=dogum(os.getpid()),
                                            nesil=self.kimlik, bekliyor=True))

    def birak(self):
        for deneme in range(4):
            try:
                with kisa_kilit(self.yol, 1):
                    # Önce kalıcı bitiş: istek silinemese de canlı ajan çalışan kesit sayılmaz.
                    agac = _oku_saglam(self.dizin / KESIT)
                    if agac.get("nesil") == self.kimlik:
                        _yaz_atomik(self.dizin / KESIT, dict(agac, bitti=True))
                    v = _oku_saglam(self.yol)
                    if v.get("kimlik") == self.kimlik:
                        _hesapla(self.dizin, v)
                        _yaz_atomik(self.yol, dict(v, bitti=True))
                    if agac.get("nesil") == self.kimlik:
                        _agac_dolu(self.dizin, KESIT)
                    if v.get("kimlik") == self.kimlik:
                        self.yol.unlink(missing_ok=True)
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


class DevirNoktasi:
    """Bir kabulden sonra en az bir gerçek iş birimi. Bütçe yayıncılar arasında turla taşınır."""
    def __init__(self, dizin, en_az_parca=1, basla_sn=DEVIR_BASLA_SN, azami_sn=DEVIR_AZAMI_SN,
                 aralik=1., gunluk=None, yetkili=None):
        self.dizin = pathlib.Path(dizin)
        self.yol = self.dizin / DEVIR_ADI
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

    def _bekle(self, kimlik):
        t0 = time.monotonic()
        while True:
            with kisa_kilit(self.yol, 5):
                v = _oku_saglam(self.yol)
                simdi = time.monotonic()
                if v and v.get("kimlik") != kimlik:
                    raise DevirErtelendi("devir kimliği değişti")
                dolu = _agac_dolu(self.dizin, KESIT)
                if v and "calisan" in v:
                    pid = v["calisan"]
                    if type(pid) is not int or pid <= 0:
                        raise DevirErtelendi("kesit sahibi belirsiz")
                    canli = (_ayni(pid, v["calisan_dogum"]) if v.get("calisan_dogum")
                             else dogum(pid) is not None)
                    if (not canli or v.get("bitti")) and not dolu:
                        _hesapla(self.dizin, v)
                        self.yol.unlink(missing_ok=True)
                        v = {}
                elif v:
                    req = gecerli_istek(self.dizin)
                    if (not req or req["kimlik"] != kimlik or simdi >= v.get("son", 0)
                            or not _ayni(v.get("veren"), v.get("veren_dogum"))):
                        self.yol.unlink(missing_ok=True)
                        v = {}
                if not v and not dolu:
                    return simdi - t0
                if simdi - t0 >= self.azami_sn:
                    self._yaz("kesit sürüyor; günlük iş ertelendi")
                    raise DevirErtelendi("kesit sürüyor")
            time.sleep(self.aralik)

    def nokta(self, tamamlandi=False):
        try:
            return self._nokta(tamamlandi)
        except (KilitDolu, OSError, ValueError, TypeError, KeyError) as e:
            raise DevirErtelendi("devir güvenliği doğrulanamadı") from e

    def _nokta(self, tamamlandi):
        d = self.dizin
        if not self.yetkili() and not self.yol.exists():
            if os.environ.get(DEVIR_SAHIBI_ENV):
                raise DevirErtelendi("başlatan süreç kayboldu; iş ertelendi")
            return 0.
        with kisa_kilit(self.yol, 5):
            v = _oku_saglam(self.yol)
            if v:
                kimlik = v["kimlik"]
            elif _agac_dolu(d, KESIT):
                raise DevirErtelendi("kesit süreçleri kapanıyor")
            else:
                info = sahip_bilgisi(d)
                if not self.yetkili() or not devir_destekli(info):
                    return 0.
                b = _butce(d, info)
                if tamamlandi and b["borc"]:
                    b["borc"] -= 1
                    _yaz_atomik(d / BUTCE, b)
                req = gecerli_istek(d)
                if (b["borc"] or b["toplam"] >= DEVIR_AZAMI_SN
                        or not req or req.get("nesil") != info["nesil"]):
                    return 0.
                kimlik = req["kimlik"]
                _yaz_atomik(d / BUTCE, b)
                _yaz_atomik(self.yol, dict(veren=os.getpid(), veren_dogum=dogum(os.getpid()),
                                           nesil=info["nesil"], kimlik=kimlik, protokol=DEVIR,
                                           parca=self.en_az_parca, son=time.monotonic()+self.basla_sn))
        self._yaz("bekleyen kesit için güvenli noktada duruldu")
        kredi = self._bekle(kimlik)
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
    if _gunluk_sirasi(dizin) or gecerli_istek(dizin) is None:
        return 0
    t0 = time.monotonic()
    while (sahip_bilgisi(dizin) is None and gecerli_istek(dizin) is not None
           and time.monotonic() - t0 < azami_sn):
        time.sleep(aralik)
    return time.monotonic() - t0
