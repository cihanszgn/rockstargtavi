"""neon-astra v4 §3.4 — günlük çağrı defteri + tanık (L1–L9).

Depo: `<veri dizini>/defter.json` (defter, L) ve `<veri dizini>/defter-iz.json` (tanık, Z), kilit `defter.lock`.
Tanık defterin neslini ve SHA-256 özetini tutar: eski, değiştirilmiş ya da başka yerden gelen defter kullanılmaz.
Hiçbir şey doğrulanmadan kullanılmaz (L1); doğrulanamayan her durum KAPALIDIR, hak verilmez (L3).
Yazma sırası: önce defter, sonra tanık (L4); hak yalnız ikisi de yazıldıktan sonra verilir.

`buyuk_model`'in dört defter işlevi geçişten sonra (`bm_goc kur`) tek erken deyimle buraya döner:
`kontrol_ve_ayir`, `iade_et`, `oku_sikica`, `ozet` — imzalar, ret metinleri ve hata türleri başlangıç dalıyla aynıdır.
"""
from __future__ import annotations

import collections
import contextlib
import copy
import datetime
import hashlib
import math
import os
import pathlib
import socket
import threading
import time
import uuid

import bm_depo

DEFTER_AD, IZ_AD, KILIT_AD, ISARET_AD = "defter.json", "defter-iz.json", "defter.lock", "butce.json"
KATMANLAR, MODELLER = ("voice", "news", "komixi", "backfill"), ("neon", "astra")
IST = datetime.timezone(datetime.timedelta(hours=3))
SAAT_ILERI_SN = 300          # tanığın saati bundan fazla ilerideyse sistem saati geri alınmıştır: kapalı
KILIT_BEKLE_SN = 10.0
_L_ALANLAR = {"surum", "makine", "depo_kimlik", "tarih", "guncelleme_epoch", "nesil", "onceki_ozet", "kapali_gun",
              "toplam", "oncelikler", "acik"}
_Z_ALANLAR = {"surum", "makine", "depo_kimlik", "tarih", "guncelleme_epoch", "nesil", "ozet"}

bm = None                    # `buyuk_model` modülü; `buyuk_model._bm_defter()` kendi örneğini bağlar
_KILIT = threading.RLock()
_ACIK: dict[tuple[str, str, str], "Rezervasyon"] = {}   # eski çağrı yolu: (dizin, model, katman) -> son rezervasyon

Rezervasyon = collections.namedtuple("Rezervasyon", "kimlik gun model oncelik veri_dizin")
Defter = collections.namedtuple("Defter", "veri iz_ileri devir")


class DefterBozuk(Exception):
    """Defter kullanılamaz; `neden`: kurulmamis, iz_bozuk, yabanci_defter, saat_geri, gecis_bozuk,
    defter_uyusmuyor, kapali_gun."""

    def __init__(self, neden: str, ayrinti: str = ""):
        super().__init__(f"{neden}: {ayrinti}" if ayrinti else neden)
        self.neden = neden


def _bm():
    global bm
    if bm is None:
        import buyuk_model

        bm = buyuk_model
    return bm


# --- dikişler ve küçük yardımcılar
def saat() -> float:
    return time.time()


def makine_adi() -> str:
    return socket.gethostname() or "bilinmeyen"


def depo_kimligi(veri_dizin, makine: str | None = None) -> str:
    """Bu makinedeki bu veri dizininin kimliği (32 onaltılık): kopyalanan defter başka yerde yabancıdır."""
    yol = os.path.normcase(str(pathlib.Path(veri_dizin).resolve()))
    return hashlib.sha256(f"{makine or makine_adi()}|{yol}".encode("utf-8")).hexdigest()[:32]


def ozet_al(ham: bytes) -> str:
    return hashlib.sha256(ham).hexdigest()


def ist_gun(epoch: float) -> str:
    try:
        return datetime.datetime.fromtimestamp(float(epoch), tz=IST).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return ""                            # gösterilemeyen zaman hiçbir günle eşleşmez


def kayit_sifirla() -> None:
    with _KILIT:
        _ACIK.clear()


def _gercek_gun(s) -> bool:
    if not isinstance(s, str) or len(s) != 10:
        return False
    try:
        return datetime.date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def _sayac(x) -> bool:
    return type(x) is int and x >= 0


def _epoch(x) -> bool:
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def _onaltilik(s, n: int) -> bool:
    return isinstance(s, str) and len(s) == n and all(c in "0123456789abcdef" for c in s)


def _coz(ham):
    try:
        return bm_depo.coz_sikica(ham)       # yinelenen anahtar ve sonlu olmayan sayı reddedilir
    except (bm_depo.DepoBozuk, ValueError, TypeError):
        return None


# --- doğrulama (saf)
def sema_denetle(v, makine: str, depo_kimlik: str) -> None:
    """L2: defterin kendi içinde tutarlı ve bu makine/dizine ait olduğunu denetler."""

    def ret(ayrinti):
        raise DefterBozuk("defter_uyusmuyor", ayrinti)

    if not isinstance(v, dict) or set(v) != _L_ALANLAR:
        ret("alanlar")
    if type(v["surum"]) is not int or v["surum"] != 3:
        ret("surum")
    if v["makine"] != makine or v["depo_kimlik"] != depo_kimlik:
        ret("sahip")
    if not _gercek_gun(v["tarih"]) or not _epoch(v["guncelleme_epoch"]) or ist_gun(v["guncelleme_epoch"]) != v["tarih"]:
        ret("tarih")
    if type(v["nesil"]) is not int or v["nesil"] < 1 or not _onaltilik(v["onceki_ozet"], 64):
        ret("nesil")
    if v["kapali_gun"] is not None and v["kapali_gun"] != v["tarih"]:
        ret("kapali_gun")
    toplam, onc, acik = v["toplam"], v["oncelikler"], v["acik"]
    if not isinstance(toplam, dict) or set(toplam) != set(MODELLER) or not all(_sayac(toplam[m]) for m in MODELLER):
        ret("toplam")
    if not isinstance(onc, dict) or set(onc) != set(KATMANLAR):
        ret("oncelikler")
    for k in KATMANLAR:
        if not isinstance(onc[k], dict) or set(onc[k]) != set(MODELLER) or not all(_sayac(onc[k][m]) for m in MODELLER):
            ret(f"oncelikler.{k}")
    for m in MODELLER:
        if toplam[m] != sum(onc[k][m] for k in KATMANLAR):
            ret(f"toplam.{m}")
    if not isinstance(acik, dict):
        ret("acik")
    sayim = collections.Counter()
    for a in acik.values():
        if (not isinstance(a, dict) or set(a) != {"oncelik", "model", "epoch"} or a["oncelik"] not in KATMANLAR
                or a["model"] not in MODELLER or not _epoch(a["epoch"])):
            ret("acik kaydı")
        sayim[(a["oncelik"], a["model"])] += 1
    if any(n > onc[k][m] for (k, m), n in sayim.items()):
        ret("acik sayaçtan fazla")


def _iz_coz(ham_Z) -> dict:
    z = _coz(ham_Z)
    if (not isinstance(z, dict) or set(z) != _Z_ALANLAR or type(z["surum"]) is not int or z["surum"] != 1
            or not isinstance(z["makine"], str) or not isinstance(z["depo_kimlik"], str)
            or not _gercek_gun(z["tarih"]) or not _epoch(z["guncelleme_epoch"])
            or ist_gun(z["guncelleme_epoch"]) != z["tarih"]
            or type(z["nesil"]) is not int or z["nesil"] < 1 or not _onaltilik(z["ozet"], 64)):
        raise DefterBozuk("iz_bozuk")
    return z


def isaret_coz(ham, makine: str, depo_kimlik: str):
    """`butce.json` bu deponun geçiş işaretiyse sözlüğünü, değilse None döndürür (L10)."""
    i = _coz(ham) if ham is not None else None
    if (isinstance(i, dict) and i.get("surum") == "tasindi" and i.get("tarih", 0) is None
            and i.get("toplam", 0) is None and i.get("makine") == makine and i.get("depo_kimlik") == depo_kimlik
            and (i.get("aktarim") != "kapali" or _sonlu_an(i.get("tasindi_epoch")))):
        return i
    return None


def _sonlu_an(e) -> bool:
    return type(e) in (int, float) and math.isfinite(e) and e >= 0


def _isaret_kapali(isaret: dict, bugun: str) -> None:
    """`kapali` işaret kendi gününü tek başına kapatır: yeniden çitleme defter yazılamadan ölse de gün açılmaz."""
    if isaret.get("aktarim") == "kapali" and ist_gun(isaret["tasindi_epoch"]) >= bugun:
        raise DefterBozuk("kapali_gun")


def bos_defter(gun: str, simdi: float, makine: str, depo_kimlik: str, nesil: int, onceki_ozet: str,
               kapali_gun: str | None = None) -> dict:
    return {"surum": 3, "makine": makine, "depo_kimlik": depo_kimlik, "tarih": gun, "guncelleme_epoch": simdi,
            "nesil": nesil, "onceki_ozet": onceki_ozet, "kapali_gun": kapali_gun,
            "toplam": {m: 0 for m in MODELLER}, "oncelikler": {k: {m: 0 for m in MODELLER} for k in KATMANLAR},
            "acik": {}}


def dogrula(ham_L, ham_Z, bugun: str, makine: str, depo_kimlik: str, *, simdi: float, ham_isaret=None) -> Defter:
    """Durum tablosu (§3.4). Saf: dosya okumaz/yazmaz. Kullanılabilir defteri döndürür ya da `DefterBozuk` atar.

    `iz_ileri`: defter tanıktan bir nesil ileride (süreç L4'ün ortasında öldü) — çağıran önce tanığı ilerletir.
    `devir`: tanık geçerli ve dünden — dönen taze defter henüz yazılmamıştır (nesil = tanık + 1).
    """
    if ham_Z is None:
        raise DefterBozuk("kurulmamis")
    z = _iz_coz(ham_Z)
    if z["makine"] != makine or z["depo_kimlik"] != depo_kimlik:
        raise DefterBozuk("yabanci_defter")
    if z["guncelleme_epoch"] > simdi + SAAT_ILERI_SN:
        raise DefterBozuk("saat_geri")
    isaret = isaret_coz(ham_isaret, makine, depo_kimlik)
    if isaret is None:
        raise DefterBozuk("gecis_bozuk")
    if z["tarih"] > bugun:
        raise DefterBozuk("saat_geri")
    v = _coz(ham_L) if ham_L is not None else None
    yirtik = (isinstance(v, dict) and type(v.get("nesil")) is int and v["nesil"] == z["nesil"] + 1
              and v.get("onceki_ozet") == z["ozet"])
    if z["tarih"] < bugun:
        # Gün devri tanıktan kararlaştırılır; ama diskte bugünün (ya da ileri tarihli) bir defteri duruyorsa
        # tanık geriye alınmış olabilir: yalnız yarım kalmış devir (bir nesil ileri) kabul edilir.
        if isinstance(v, dict) and isinstance(v.get("tarih"), str) and v["tarih"] >= bugun:
            if not yirtik or v["tarih"] != bugun:
                raise DefterBozuk("defter_uyusmuyor", "tanık dünden, defter bugünden")
            sema_denetle(v, makine, depo_kimlik)
            iz_ileri, devir = True, False
        else:
            _isaret_kapali(isaret, bugun)
            return Defter(bos_defter(bugun, simdi, makine, depo_kimlik, z["nesil"] + 1, z["ozet"]), False, True)
    else:
        if not isinstance(v, dict):
            raise DefterBozuk("defter_uyusmuyor", "defter yok ya da okunamıyor")
        if type(v.get("nesil")) is int and v["nesil"] == z["nesil"] and ozet_al(ham_L) == z["ozet"]:
            iz_ileri = False
        elif yirtik:
            iz_ileri = True
        else:
            raise DefterBozuk("defter_uyusmuyor", "nesil/özet")
        sema_denetle(v, makine, depo_kimlik)
        if v["tarih"] != bugun:
            raise DefterBozuk("defter_uyusmuyor", "tarih")
        devir = False
    if v["kapali_gun"] == bugun:
        raise DefterBozuk("kapali_gun")
    _isaret_kapali(isaret, bugun)
    return Defter(v, iz_ileri, devir)


# --- kilitli okuma/yazma
@contextlib.contextmanager
def _kilitli(vd: pathlib.Path):
    with _KILIT, bm_depo.kilit(vd / KILIT_AD, KILIT_BEKLE_SN):
        yield


def _ham(yol: pathlib.Path):
    try:
        return yol.read_bytes()
    except FileNotFoundError:
        return None


def _iz_yaz(vd: pathlib.Path, v: dict, ham_L: bytes) -> None:
    bm_depo.yaz_atomik(vd / IZ_AD, {"surum": 1, "makine": v["makine"], "depo_kimlik": v["depo_kimlik"],
                                    "tarih": v["tarih"], "guncelleme_epoch": v["guncelleme_epoch"],
                                    "nesil": v["nesil"], "ozet": ozet_al(ham_L)})


def _yukle(vd: pathlib.Path, simdi, *, yaz: bool = True):
    """Kilit içinde: günü ŞİMDİ hesaplar (L6), çifti doğrular, yarım kalmış yazmayı tamamlar."""
    simdi = saat() if simdi is None else float(simdi)
    makine = makine_adi()
    ham_L = _ham(vd / DEFTER_AD)
    d = dogrula(ham_L, _ham(vd / IZ_AD), ist_gun(simdi), makine, depo_kimligi(vd, makine), simdi=simdi,
                ham_isaret=_ham(vd / ISARET_AD))
    if d.iz_ileri and yaz:
        _iz_yaz(vd, d.veri, ham_L)
    return d, ham_L, simdi


def _sonraki(d: Defter, ham_L, simdi: float) -> dict:
    """Yazılacak bir sonraki nesil (devirde taze defterin kendisi)."""
    if d.devir:
        return d.veri
    v = copy.deepcopy(d.veri)
    v["nesil"] += 1
    v["onceki_ozet"] = ozet_al(ham_L)
    v["guncelleme_epoch"] = simdi
    return v


def _yaz(vd: pathlib.Path, v: dict) -> None:
    sema_denetle(v, makine_adi(), depo_kimligi(vd))      # yazar kendi çıktısını da denetler
    _iz_yaz(vd, v, bm_depo.yaz_atomik(vd / DEFTER_AD, v))  # L4: önce defter, sonra tanık


def durum(veri_dizin, simdi=None) -> str:
    """"acik" ya da kapalılık nedeni; hiçbir şey yazmaz."""
    vd = pathlib.Path(veri_dizin)
    try:
        with _kilitli(vd):
            _yukle(vd, simdi, yaz=False)
        return "acik"
    except DefterBozuk as e:
        return e.neden
    except (bm_depo.KilitAlinamadi, OSError):
        return "kilit_mesgul"


def kalanlar(veri: dict, ayar=None) -> dict:
    """Her katman/model için kalan hak (başlangıç dalının `_katman_kalan` kuralı)."""
    b = _bm()
    tavan, paylar, tabanlar = b._tavan_pay_ve_tabanlar(ayar)
    tavan_map, taban_map = b._oncelik_limitleri(tavan, paylar, tabanlar)
    return {k: {m: b._katman_kalan(veri, int(tavan.get(m, 0)), tavan_map, taban_map, m, k) for m in MODELLER}
            for k in KATMANLAR}


# --- ayırma / iade / onay
def _etkin(oncelik: str, tavan_map: dict) -> str:
    return oncelik if (oncelik in tavan_map and oncelik in KATMANLAR) else "komixi"


def _ayir_kilitli(vd, model_kisa, oncelik, ayar, simdi, tuket):
    b = _bm()
    tavan, paylar, tabanlar = b._tavan_pay_ve_tabanlar(ayar)
    tavan_map, taban_map = b._oncelik_limitleri(tavan, paylar, tabanlar)
    maks = tavan.get(model_kisa, 0)
    etkin = _etkin(oncelik, tavan_map)
    kendi_tavan, kendi_taban = tavan_map[etkin][model_kisa], taban_map[etkin][model_kisa]
    d, ham_L, simdi = _yukle(vd, simdi, yaz=tuket)
    veri = d.veri
    mevcut_toplam = veri["toplam"][model_kisa]
    kendi_kullanim = veri["oncelikler"][etkin][model_kisa]
    diger_rezerv = sum(max(0, taban_map[k][model_kisa] - (veri["oncelikler"].get(k) or {}).get(model_kisa, 0))
                       for k in taban_map if k != etkin)
    toplam_izin = max(0, maks - diger_rezerv)
    if kendi_kullanim >= kendi_tavan:
        return None, (f"günlük katman sınırı ({oncelik} {model_kisa} {kendi_kullanim}/{kendi_tavan}, "
                      f"toplam {mevcut_toplam}/{maks})")
    if mevcut_toplam >= toplam_izin:
        return None, (f"günlük bütçe sınırı ({model_kisa} toplam {mevcut_toplam}/{toplam_izin}, "
                      f"diğer katman rezervi {diger_rezerv}, tavan {maks}, öncelik={oncelik})")
    if kendi_taban == 0 and mevcut_toplam >= kendi_tavan:
        return None, (f"günlük bütçe sınırı ({model_kisa} {mevcut_toplam}/{kendi_tavan}, "
                      f"toplam tavan {maks}, öncelik={oncelik})")
    rez = Rezervasyon(uuid.uuid4().hex, veri["tarih"], model_kisa, etkin, vd)
    if tuket:
        v = _sonraki(d, ham_L, simdi)
        v["toplam"][model_kisa] += 1
        v["oncelikler"][etkin][model_kisa] += 1
        v["acik"][rez.kimlik] = {"oncelik": etkin, "model": model_kisa, "epoch": simdi}
        _yaz(vd, v)
    return rez, ""


def _kapali_hatasi(e: DefterBozuk, simdi):
    b = _bm()
    h = b.BuyukModelButceDoldu(f"bütçe defteri kapalı ({e.neden})",
                               en_erken_sifirlama=b._ist_yarin_gece_yarisi_str(simdi))
    h.defter_kapali = True                   # nobody was asked and no share was used up: `cagir` records it as such
    return h


def _mesgul_hatasi(e: Exception, simdi):
    b = _bm()
    return b.BuyukModelKilitMesgul(f"bütçe defteri kilidi/yazması başarısız ({DEFTER_AD}): {type(e).__name__}",
                                   en_erken_sifirlama=b._ist_sonra_str(b.KILIT_MESGUL_SIFIRLAMA_SN, simdi))


def kontrol_ve_ayir(model_kisa, oncelik, *, veri_dizin, ayar=None, simdi=None, tuket=False):
    """`buyuk_model._butce_kontrol_ve_ayir` ile aynı sözleşme: (True, "") ya da (False, neden); kapalıysa hata."""
    vd = pathlib.Path(veri_dizin)
    try:
        with _kilitli(vd):
            rez, neden = _ayir_kilitli(vd, model_kisa, oncelik, ayar, simdi, tuket)
            if tuket:
                anahtar = (str(vd), model_kisa, _etkin(oncelik, _bm()._oncelik_limitleri(
                    *_bm()._tavan_pay_ve_tabanlar(ayar))[0]))
                if rez is None:
                    _ACIK.pop(anahtar, None)
                else:
                    _ACIK[anahtar] = rez
            return (rez is not None), neden
    except DefterBozuk as e:
        raise _kapali_hatasi(e, simdi) from e
    except (bm_depo.KilitAlinamadi, TimeoutError, OSError) as e:
        raise _mesgul_hatasi(e, simdi) from e


def ayir(model_kisa, oncelik, *, simdi=None, veri_dizin=None, ayar=None) -> Rezervasyon:
    """Bir hak ayırır ve rezervasyonu döndürür; sınır dolu ya da defter kapalıysa `BuyukModelButceDoldu`."""
    b = _bm()
    vd = pathlib.Path(veri_dizin) if veri_dizin is not None else b.veri_dizini(ayar)
    try:
        with _kilitli(vd):
            rez, neden = _ayir_kilitli(vd, model_kisa, oncelik, ayar, simdi, True)
    except DefterBozuk as e:
        raise _kapali_hatasi(e, simdi) from e
    except (bm_depo.KilitAlinamadi, TimeoutError, OSError) as e:
        raise _mesgul_hatasi(e, simdi) from e
    if rez is None:
        raise b.BuyukModelButceDoldu(neden, en_erken_sifirlama=b._ist_yarin_gece_yarisi_str(simdi))
    return rez


def _tuket(rez: Rezervasyon, simdi, geri_ver: bool) -> bool:
    """Rezervasyon kimliğini bir kez tüketir (L8); yalnız kendi gününün defterinde (L6)."""
    vd = pathlib.Path(rez.veri_dizin)
    try:
        with _kilitli(vd):
            d, ham_L, simdi = _yukle(vd, simdi)
            kimlik = rez.kimlik
            if d.devir or d.veri["tarih"] != rez.gun or kimlik not in d.veri["acik"]:
                return False
            v = _sonraki(d, ham_L, simdi)
            kayit = v["acik"].pop(kimlik)
            if geri_ver:
                v["toplam"][kayit["model"]] -= 1
                v["oncelikler"][kayit["oncelik"]][kayit["model"]] -= 1
            _yaz(vd, v)
            return True
    except (DefterBozuk, bm_depo.KilitAlinamadi, TimeoutError, OSError):
        return False


def iade(rez: Rezervasyon, *, simdi=None) -> bool:
    """Gönderilmemiş hakkı geri verir. Tekrarı, onaylanmışı ve başka günün rezervasyonunu geri vermez."""
    return _tuket(rez, simdi, True)


def kapat(rez: Rezervasyon, *, simdi=None) -> bool:
    """Gönderim yapıldı: harcama kesinleşir, kimlik kapanır (artık iade edilemez)."""
    return _tuket(rez, simdi, False)


def iade_et(model_kisa, oncelik, *, veri_dizin, ayar=None, simdi=None) -> bool:
    """`buyuk_model._butce_iade_et` sözleşmesi: bu sürecin o katmandaki son rezervasyonunu geri verir.

    True yalnız iade deftere işlendiyse döner (gönderim sayacı ancak kanıtlı iadeyle düşer, F7)."""
    try:
        b = _bm()
        etkin = _etkin(oncelik, b._oncelik_limitleri(*b._tavan_pay_ve_tabanlar(ayar))[0])
        with _KILIT:
            rez = _ACIK.pop((str(pathlib.Path(veri_dizin)), model_kisa, etkin), None)
        return rez is not None and iade(rez, simdi=simdi) is True
    except Exception:  # noqa: BLE001 — iade hiçbir zaman çağrıyı düşürmez (başlangıç dalı sözleşmesi)
        return False


def oku_sikica(vd, gun, tavan, *, simdi=None) -> dict:
    """`buyuk_model._butce_oku_sikica` sözleşmesi: v1 biçiminde görünüm; kapalıysa `BuyukModelButceDoldu`."""
    vd = pathlib.Path(vd)
    try:
        with _kilitli(vd):
            d, _, _ = _yukle(vd, simdi, yaz=False)
    except DefterBozuk as e:
        raise _kapali_hatasi(e, simdi) from e
    except (bm_depo.KilitAlinamadi, TimeoutError, OSError) as e:
        raise _mesgul_hatasi(e, simdi) from e
    v = d.veri
    makineler = {v["makine"]: dict(v["toplam"])} if any(v["toplam"].values()) else {}
    return {"surum": 1, "tarih": v["tarih"], "tavan": dict(tavan), "toplam": dict(v["toplam"]),
            "oncelikler": {k: dict(v["oncelikler"][k]) for k in KATMANLAR}, "makineler": makineler}


def ozet(*, veri_dizin=None, ayar=None, simdi=None) -> dict:
    """`buyuk_model.butce_ozeti` sözleşmesi (aynı alanlar)."""
    b = _bm()
    vd = pathlib.Path(veri_dizin) if veri_dizin is not None else b.veri_dizini(ayar)
    tavan, paylar, tabanlar = b._tavan_pay_ve_tabanlar(ayar)
    tavan_map, taban_map = b._oncelik_limitleri(tavan, paylar, tabanlar)
    bozuk, hata = False, None
    try:
        veri = oku_sikica(vd, None, tavan, simdi=simdi)
    except b.BuyukModelButceDoldu as e:
        bozuk, hata = True, str(e)
        veri = b._bos_butce(b._ist_gun(simdi), tavan)
        veri["toplam"] = dict(tavan)
    kalan = {k: {m: 0 if bozuk else b._katman_kalan(veri, int(tavan.get(m, 0)), tavan_map, taban_map, m, k)
                 for m in MODELLER} for k in tavan_map}
    return {**veri, "bozuk": bozuk, "oncelik_kalan": kalan, **({"hata": hata} if hata else {}),
            "oncelik_paylari": paylar, "oncelik_tabanlari": tabanlar, "oncelik_tavanlari": tavan_map,
            "oncelik_tabanlari_adet": taban_map}
