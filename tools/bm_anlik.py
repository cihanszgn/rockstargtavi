"""neon-astra v4 §3.6 / §4.1 — içerik adresli anlık görüntü deposu (M1, M2, M3, M5).

Medya baytları büyük-mod hattına yalnız `al` ile girer; dönen `Anlik` değişmez ve içerik adreslidir. Aşamalar baytlara
`kullan` içinden ulaşır: açılışta ve kapanışta girdinin özeti yeniden hesaplanır; tutmayan girdi karantinaya alınır ve
`AnlikBozuldu` yükselir (aşama sınırında GECICI `medya_degisti`).

Ad tablosu (kök = `buyuk_model.anlik_dizini`, varsayılan `D:\\komixi-anlik`):
  girdi      <kök>\\<ilk iki hane>\\<64 hex>.mp4      salt okunur
  kullanım   <kök>\\<ilk iki hane>\\<64 hex>.iz       boş; mtime = son kullanım
  geçici     <kök>\\gecici\\<64 hex>.<pid>.<8 hex>
  karantina  <kök>\\karantina\\<64 hex>.<epoch>.<8 hex>.mp4
  kilit      <kök>\\anlik.lock
Bütün dosya açılışları `_ac` üzerinden yapılır (yarış düzeneği bu noktayı sarar).
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import pathlib
import secrets
import stat
import time
from dataclasses import dataclass

import bm_depo
import bm_sonuc as bs

VARSAYILAN_KOK = r"D:\komixi-anlik"
KILIT_AD = "anlik.lock"
KILIT_BEKLE_SN = 30.0
PARCA = 1 << 20

_ac = open


class AnlikBozuldu(Exception):
    """Depo girdisinin baytları adındaki özeti tutmuyor (girdi karantinaya alındı)."""


class AnlikYok(Exception):
    """Depo girdisi yerinde değil."""


class AnlikDepoDolu(Exception):
    pass


class AnlikDepoYok(Exception):
    pass


class _Yaziliyor(Exception):
    pass


@dataclass(frozen=True)
class Anlik:
    sha256: str
    yol: pathlib.Path
    boyut: int


def _uzun(yol) -> str:
    """Windows'ta 260 karakter sınırına takılmamak için uzatılmış yol öneki."""
    s = os.path.abspath(str(yol))
    if os.name == "nt" and not s.startswith("\\\\"):
        return "\\\\?\\" + s
    return s


def depo_koku(kok=None) -> pathlib.Path:
    if kok is not None:
        return pathlib.Path(kok)
    import buyuk_model
    return pathlib.Path(str(buyuk_model.buyuk_model_ayari().get("anlik_dizini") or VARSAYILAN_KOK))


def _girdi_yolu(kok, sha) -> pathlib.Path:
    return pathlib.Path(kok) / sha[:2] / f"{sha}.mp4"


def _oku_ozet(yol) -> tuple[str, int]:
    h, n = hashlib.sha256(), 0
    with _ac(_uzun(yol), "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise OSError("düzenli dosya değil")
        for p in iter(lambda: f.read(PARCA), b""):
            h.update(p)
            n += len(p)
    return h.hexdigest(), n


def _an(simdi) -> float:
    return time.time() if simdi is None else float(simdi() if callable(simdi) else simdi)


def _iz_tazele(girdi, an) -> None:
    iz = _uzun(pathlib.Path(girdi).with_suffix(".iz"))
    with _ac(iz, "ab"):
        pass
    os.utime(iz, (an, an))


def _karantina(kok, girdi, sha, an) -> None:
    hedef = pathlib.Path(kok) / "karantina"
    hedef.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(_uzun(girdi), stat.S_IWRITE | stat.S_IREAD)
    os.replace(_uzun(girdi), _uzun(hedef / f"{sha}.{int(an)}.{secrets.token_hex(4)}.mp4"))
    with contextlib.suppress(OSError):
        os.unlink(_uzun(pathlib.Path(girdi).with_suffix(".iz")))


def _girdi_saglam(kok, girdi, sha, an) -> bool:
    """Kilit altında: girdi yerinde ve özeti tutuyorsa True; tutmuyorsa karantinaya alır ve False döner."""
    if not os.path.lexists(_uzun(girdi)):
        return False
    try:
        if _oku_ozet(girdi)[0] == sha:
            return True
    except OSError:
        pass
    _karantina(kok, girdi, sha, an)
    return False


def _kopyala(kaynak, gecici, sha, n) -> None:
    """Kaynaktan en çok `n` bayt kopyalar; fazlası ya da farklı özet `_Yaziliyor` (kaynak hâlâ yazılıyor)."""
    h, kalan = hashlib.sha256(), n
    with _ac(_uzun(kaynak), "rb") as f, _ac(_uzun(gecici), "r+b") as g:
        while kalan:
            p = f.read(min(PARCA, kalan))
            if not p:
                break
            h.update(p)
            g.write(p)
            kalan -= len(p)
        if kalan or f.read(1) or h.hexdigest() != sha:
            raise _Yaziliyor()
        g.flush()
        os.fsync(g.fileno())


def al(kaynak, *, kok=None, simdi=None) -> bs.Sonuc:
    """Tek giriş (M1): canlı dosyanın baytlarını depoya alır, `Sonuc[Anlik]` döner. Tutamaç yoksa GECICI (M5)."""
    kok = depo_koku(kok)
    an = _an(simdi)
    try:
        sha, n = _oku_ozet(kaynak)
    except OSError:
        return bs.Sonuc.gecici(bs.MEDYA_YOK)
    if n == 0:
        return bs.Sonuc.gecici(bs.MEDYA_YOK)
    girdi = _girdi_yolu(kok, sha)
    tutamac = Anlik(sha, girdi, n)
    gecici = kok / "gecici" / f"{sha}.{os.getpid()}.{secrets.token_hex(4)}"
    kilit = kok / KILIT_AD
    try:
        with bm_depo.kilit(kilit, KILIT_BEKLE_SN):
            if _girdi_saglam(kok, girdi, sha, an):
                _iz_tazele(girdi, an)
                return bs.Sonuc.tamam(tutamac)
            gecici.parent.mkdir(parents=True, exist_ok=True)
            with _ac(_uzun(gecici), "wb") as g:
                g.truncate(n)
        try:
            _kopyala(kaynak, gecici, sha, n)
            with bm_depo.kilit(kilit, KILIT_BEKLE_SN):
                if not _girdi_saglam(kok, girdi, sha, an):
                    girdi.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(_uzun(gecici), _uzun(girdi))
                    os.chmod(_uzun(girdi), stat.S_IREAD)
                _iz_tazele(girdi, an)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(_uzun(gecici))
    except _Yaziliyor:
        return bs.Sonuc.gecici("medya_yaziliyor")
    except FileNotFoundError:
        return bs.Sonuc.gecici(bs.MEDYA_YOK)
    except bm_depo.KilitAlinamadi:
        return bs.Sonuc.gecici("anlik_kilit_mesgul")
    except Exception as e:  # noqa: BLE001 — giriş sınırı: hiçbir hata tutamaç üretmez
        return bs.siniflandir(e, simdi=simdi)
    return bs.Sonuc.tamam(tutamac)


def _dogrula(anlik: Anlik, kok) -> None:
    try:
        sha, _ = _oku_ozet(anlik.yol)
    except FileNotFoundError:
        raise AnlikYok(anlik.sha256) from None
    if sha != anlik.sha256:
        with bm_depo.kilit(pathlib.Path(kok) / KILIT_AD, KILIT_BEKLE_SN):
            if os.path.lexists(_uzun(anlik.yol)):
                _karantina(kok, anlik.yol, anlik.sha256, time.time())
        raise AnlikBozuldu(anlik.sha256)


@contextlib.contextmanager
def kullan(anlik: Anlik):
    """Sandviç doğrulama (M3): gövde yalnız açılış doğrulaması geçerse çalışır; kapanış doğrulaması sonucu bağlar."""
    kok = pathlib.Path(anlik.yol).parent.parent
    with bm_depo.kilit(kok / KILIT_AD, KILIT_BEKLE_SN):
        if os.path.lexists(_uzun(anlik.yol)):
            _iz_tazele(anlik.yol, time.time())
    _dogrula(anlik, kok)
    yield anlik.yol
    _dogrula(anlik, kok)


def canli_esit(anlik: Anlik, yol) -> bs.Sonuc:
    """Canlı dosyanın bugünkü baytları tutamaçla aynı mı (`Sonuc[bool]`); okunamıyorsa GECICI."""
    try:
        sha, n = _oku_ozet(yol)
    except OSError:
        return bs.Sonuc.gecici(bs.MEDYA_YOK)
    if n == 0:
        return bs.Sonuc.gecici(bs.MEDYA_YOK)
    return bs.Sonuc.tamam(sha == anlik.sha256)


def cikar(anlik: Anlik, hedef) -> None:
    """Girdinin yazılabilir bir kopyasını `hedef`e çıkarır; hedefin özeti tutmazsa hedef silinir ve `AnlikBozuldu`."""
    hedef = pathlib.Path(hedef)
    try:
        with kullan(anlik) as yol:
            with _ac(_uzun(yol), "rb") as f, _ac(_uzun(hedef), "wb") as g:
                for p in iter(lambda: f.read(PARCA), b""):
                    g.write(p)
        if _oku_ozet(hedef)[0] != anlik.sha256:
            raise AnlikBozuldu(anlik.sha256)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(_uzun(hedef))
        raise
