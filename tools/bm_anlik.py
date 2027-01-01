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
import errno
import hashlib
import os
import pathlib
import re
import secrets
import shutil
import stat
import time
from dataclasses import dataclass

import bm_depo
import bm_sonuc as bs

VARSAYILAN_KOK = r"D:\komixi-anlik"
KILIT_AD = "anlik.lock"
KILIT_BEKLE_SN = 30.0
PARCA = 1 << 20
GB = 1 << 30
DEPO_AGACI = pathlib.Path(__file__).resolve().parents[1]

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
    os.makedirs(_uzun(hedef), exist_ok=True)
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


def al(kaynak, *, kok=None, simdi=None, budget=None) -> bs.Sonuc:
    """Tek giriş (M1): canlı dosyanın baytlarını depoya alır, `Sonuc[Anlik]` döner. Tutamaç yoksa GECICI (M5)."""
    kok = depo_koku(kok)
    if budget is not None and budget.root.resolve() not in pathlib.Path(kok).resolve().parents:
        return bs.Sonuc.gecici("bounded snapshot path")
    an = _an(simdi)
    if not _kok_uygun(kok):
        return bs.siniflandir(AnlikDepoYok(str(kok)), simdi=simdi)
    try:
        sha, n = _oku_ozet(kaynak)
    except OSError:
        return bs.Sonuc.gecici(bs.MEDYA_YOK)
    if n == 0:
        return bs.Sonuc.gecici(bs.MEDYA_YOK)
    girdi = _girdi_yolu(kok, sha)
    tutamac = Anlik(sha, girdi, n)
    gecici = kok / "gecici" / f"{sha}.{os.getpid()}.{secrets.token_hex(4)}"
    kilit = pathlib.Path(_uzun(kok / KILIT_AD))
    try:
        with bm_depo.kilit(kilit, KILIT_BEKLE_SN):
            if _girdi_saglam(kok, girdi, sha, an):
                _iz_tazele(girdi, an)
                return bs.Sonuc.tamam(tutamac)
            if budget is not None:budget.reserve_copy(n)
            _yer_ayir(kok, n)
            os.makedirs(_uzun(gecici.parent), exist_ok=True)
            with _ac(_uzun(gecici), "wb") as g:
                g.truncate(n)
        try:
            _kopyala(kaynak, gecici, sha, n)
            with bm_depo.kilit(kilit, KILIT_BEKLE_SN):
                if not _girdi_saglam(kok, girdi, sha, an):
                    os.makedirs(_uzun(girdi.parent), exist_ok=True)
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
        with bm_depo.kilit(pathlib.Path(_uzun(pathlib.Path(kok) / KILIT_AD)), KILIT_BEKLE_SN):
            if os.path.lexists(_uzun(anlik.yol)):
                _karantina(kok, anlik.yol, anlik.sha256, time.time())
        raise AnlikBozuldu(anlik.sha256)


@contextlib.contextmanager
def kullan(anlik: Anlik):
    """Sandviç doğrulama (M3): gövde yalnız açılış doğrulaması geçerse çalışır; kapanış doğrulaması sonucu bağlar."""
    kok = pathlib.Path(anlik.yol).parent.parent
    with bm_depo.kilit(pathlib.Path(_uzun(kok / KILIT_AD)), KILIT_BEKLE_SN):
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


def cikar(anlik: Anlik, hedef, *, exclusive=False, budget=None) -> None:
    """Girdinin yazılabilir bir kopyasını `hedef`e çıkarır; hedefin özeti tutmazsa hedef silinir ve `AnlikBozuldu`."""
    hedef = pathlib.Path(hedef)
    if exclusive:
        # A uniquely owned sibling makes promotion atomic and non-overwriting on Windows.
        # No error path ever unlinks the requested final target.
        if os.name!='nt' or budget is None or budget.root.resolve() not in pathlib.Path(anlik.yol).resolve().parents:raise AnlikBozuldu('exclusive Windows snapshot export required')
        if os.path.lexists(_uzun(hedef)):raise FileExistsError(str(hedef))
        budget.reserve_copy(anlik.boyut)
        tmp=hedef.with_name(hedef.name+'.'+secrets.token_hex(8)+'.pending')
        created=None
        try:
            with kullan(anlik) as yol:
                with _ac(_uzun(yol),"rb") as f,_ac(_uzun(tmp),"xb") as g:
                    created=os.fstat(g.fileno())
                    count=0
                    for part in iter(lambda:f.read(PARCA),b""):
                        if count+len(part)>anlik.boyut:raise AnlikBozuldu(anlik.sha256)
                        g.write(part);count+=len(part)
                    if count!=anlik.boyut:raise AnlikBozuldu(anlik.sha256)
                    g.flush();os.fsync(g.fileno())
            if _oku_ozet(tmp)[0]!=anlik.sha256:raise AnlikBozuldu(anlik.sha256)
            os.rename(_uzun(tmp),_uzun(hedef)) # Windows fails if destination appeared
            if _oku_ozet(hedef)[0]!=anlik.sha256:raise AnlikBozuldu(anlik.sha256)
            return
        finally:
            if created is not None:
                try:
                    now=tmp.lstat()
                    if (now.st_dev,now.st_ino)==(created.st_dev,created.st_ino):tmp.unlink()
                except FileNotFoundError:pass
        return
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


# ------------------------------------------------------------------------------- kapasite ve temizlik (A1–A6)
def _sinirlar() -> tuple[int, int, float]:
    """(azami depo boyu, boş alan tabanı, saklama süresi sn) — ayar yoksa 20 GB / 10 GB / 14 gün (D4)."""
    import buyuk_model
    a = buyuk_model.buyuk_model_ayari()
    return (int(float(a.get("anlik_azami_gb", 20)) * GB), int(float(a.get("anlik_bos_alan_taban_gb", 10)) * GB),
            float(a.get("anlik_saklama_gun", 14)) * 86400.0)


def _bos_alan(kok) -> int:
    yol = pathlib.Path(os.path.abspath(str(kok)))
    while not yol.exists() and yol != yol.parent:
        yol = yol.parent
    return shutil.disk_usage(yol).free


def _birim_var(kok) -> bool:
    return pathlib.Path(pathlib.Path(os.path.abspath(str(kok))).anchor).exists()


def _yonlu(yol) -> bool:
    """heyet-1 A/E-04: yol ya da atalarından biri bağlantı/kavşak (reparse) ise depo dışına yönlenebilir.
    Var olmayan parça yönlendiremez (sonradan gerçek dizin olarak açılır); okunamayan parça yönlü sayılır."""
    k = pathlib.Path(os.path.abspath(str(yol)))
    for p in (k, *k.parents):
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            continue
        except OSError:
            return True
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return True
    return False


def _kok_uygun(kok) -> bool:
    """Kök ayarlı birimde durur (yedek birim yok, A1), depo ağacının içinde ya da üstünde değildir ve kendisi ya da
    atası bağlantı/kavşak değildir (A/E-04)."""
    if not _birim_var(kok):
        return False
    k, d = pathlib.Path(os.path.abspath(str(kok))), DEPO_AGACI
    return k != d and d not in k.parents and k not in d.parents and not _yonlu(k)


def _tur(dizin: str, ad: str):
    """§4.1 ad tablosu: (tür, özet) ya da (None, None). Yazıcılar adları aynı kalıplarla üretir (A5)."""
    if re.fullmatch(r"[0-9a-f]{2}", dizin):
        m = re.fullmatch(r"([0-9a-f]{64})\.(mp4|iz)", ad)
        if m and ad.startswith(dizin):
            return ("girdi" if m.group(2) == "mp4" else "iz"), m.group(1)
    elif dizin == "gecici":
        m = re.fullmatch(r"([0-9a-f]{64})\.\d+\.[0-9a-f]{8}", ad)
        if m:
            return "gecici", m.group(1)
    elif dizin == "karantina":
        m = re.fullmatch(r"([0-9a-f]{64})\.\d+\.[0-9a-f]{8}\.mp4", ad)
        if m:
            return "karantina", m.group(1)
    return None, None


def _tara(kok):
    """Kökteki düzenli dosyalar: ([(tür, özet, göreli ad, boyut)], toplam bayt, atlanan bağlantılar)."""
    dosyalar, toplam, baglar = [], 0, []
    kuyruk = [(_uzun(kok), "")]
    while kuyruk:
        dizin, goreli = kuyruk.pop()
        try:
            girdiler = sorted(os.scandir(dizin), key=lambda e: e.name)
        except FileNotFoundError:
            continue
        for e in girdiler:
            ad = f"{goreli}/{e.name}" if goreli else e.name
            if e.is_symlink() or e.is_junction():
                baglar.append(ad)
            elif e.is_dir(follow_symlinks=False):
                kuyruk.append((e.path, ad))
            elif e.is_file(follow_symlinks=False) and ad != KILIT_AD:
                boyut = e.stat(follow_symlinks=False).st_size
                toplam += boyut
                dosyalar.append((*_tur(goreli, e.name), ad, boyut))
    return sorted(dosyalar, key=lambda d: d[2]), toplam, sorted(baglar)


def _yer_ayir(kok, n) -> None:
    """A2: yer kullanılmadan önce ayrılır — taranan dizin boyu + yeni boy sınırı, kalan boş alan tabanı aşamaz."""
    azami, taban, _ = _sinirlar()
    if _tara(kok)[1] + n > azami or _bos_alan(kok) - n < taban:
        raise AnlikDepoDolu()


def temizle(referanslar, *, simdi, kok=None) -> dict:
    """A4: yalnız saklama süresini aşmış VE özeti referanssız depo dosyaları silinir; `None` = kanıt yok, silme yok."""
    kok = depo_koku(kok)
    rapor = {"atlandi": False, "neden": None, "silinen": [], "silinen_bayt": 0, "hata": [], "atlanan_bag": [],
             "yabanci": [], "boyut": 0}

    def atla(neden):
        rapor.update(atlandi=True, neden=neden)
        return rapor

    if referanslar is None:
        return atla("referans_kanitsiz")
    if not _kok_uygun(kok) or not os.path.isdir(_uzun(kok)):
        return atla("anlik_depo_yok")
    an = _an(simdi)
    esik = an - _sinirlar()[2]
    try:
        with bm_depo.kilit(pathlib.Path(_uzun(kok / KILIT_AD)), KILIT_BEKLE_SN):
            if not _kok_uygun(kok):                                  # A/E-04: kilit altında yeniden
                return atla("anlik_depo_yok")
            dosyalar, toplam, rapor["atlanan_bag"] = _tara(kok)
            girdiler = {o for t, o, _, _ in dosyalar if t == "girdi"}
            for tur, ozet, ad, boyut in dosyalar:
                yol = kok / ad
                if tur is None:
                    rapor["yabanci"].append(ad)
                    continue
                if ozet in referanslar or (tur == "iz" and ozet in girdiler):
                    continue
                saat = yol.with_suffix(".iz") if tur == "girdi" else yol
                try:
                    if tur == "girdi" and not os.path.lexists(_uzun(saat)):
                        _iz_tazele(yol, an)
                    if os.stat(_uzun(saat)).st_mtime >= esik:       # silmeden hemen önce yeniden okunur
                        continue
                    if _yonlu(yol.parent):                           # A/E-04: silme sınırında yeniden
                        raise OSError(errno.ELOOP, "yonlu_dizin", ad)
                    if tur == "girdi":
                        os.chmod(_uzun(yol), stat.S_IWRITE | stat.S_IREAD)
                    try:
                        os.unlink(_uzun(yol))
                    except OSError:
                        if tur == "girdi":
                            os.chmod(_uzun(yol), stat.S_IREAD)
                        raise
                    if tur == "girdi":
                        with contextlib.suppress(OSError):
                            os.unlink(_uzun(saat))
                except OSError as e:
                    rapor["hata"].append(f"{ad}: {type(e).__name__}")   # raporlanır, döngüyle yeniden denenmez
                    continue
                if tur != "iz":
                    rapor["silinen"].append(ad)
                rapor["silinen_bayt"] += boyut
            rapor["boyut"] = toplam - rapor["silinen_bayt"]
    except bm_depo.KilitAlinamadi:
        return atla("anlik_kilit_mesgul")
    return rapor


def durum(kok=None, *, referanslar=None) -> dict:
    """A3: görünür duraklama — özet satırının sayıları. `sabitli_boyut` = referanslı girdilerin baytı."""
    kok = depo_koku(kok)
    azami, taban, _ = _sinirlar()
    d = {"boyut": 0, "sinir": azami, "bos_alan": 0, "duraklatildi": False, "neden": None, "sabitli_boyut": 0}
    try:
        if not _kok_uygun(kok):
            raise AnlikDepoYok()
        dosyalar, d["boyut"], _ = _tara(kok)
        d["bos_alan"] = _bos_alan(kok)
    except (OSError, AnlikDepoYok):
        d.update(duraklatildi=True, neden="anlik_depo_yok")
        return d
    d["sabitli_boyut"] = sum(b for t, o, _, b in dosyalar if t == "girdi" and o in (referanslar or ()))
    if d["boyut"] >= azami:
        d.update(duraklatildi=True, neden="anlik_depo_dolu")
    elif d["bos_alan"] < taban:
        d.update(duraklatildi=True, neden="bos_alan_az")
    return d
