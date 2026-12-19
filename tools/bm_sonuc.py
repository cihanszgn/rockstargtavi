"""neon-astra v4 §3.3 / §4.4 — aşama sonucu, hata sınıflama, deneme talepleri ve gönderim tavanı (F2, F4, F7).

Depo: `<veri dizini>/denemeler.json`, kilit `denemeler.json.lock` (`bm_depo`).
  kayitlar    "<clip>|<sha256 | medya_yok>|<asama>|<kural>" -> bekleme kaydı (sayi, sonraki_epoch, canlı talep)
  gonderimler "<clip>|<sha256>|<kural>"                      -> sağlayıcı başına gönderim sayacı
Deneme, aşama koşmadan ÖNCE kilit altında sayılır (çöken koşu da sayılır). Gönderimsiz bekleme (kota, bütçe, kilit,
depo dolu) sayılmaz. Gönderim sayacını başarı, yeni döküm, yeni aşama anahtarı ya da yeniden başlatma silmez; yalnız
kanıtlı (gönderim öncesi) defter iadesiyle bir azalır. Bozuk ya da kilitlenemeyen depo deneme başlatmaz, ret üretmez.
"""
from __future__ import annotations

import dataclasses
import enum
import math
import pathlib
import subprocess
import time
import uuid
from typing import Any

import bm_depo

SURUM = 3
DENEME_TAVANI = 4
BEKLEMELER_SN = (900, 3600, 14400)          # 1., 2., 3. sayılı denemeden sonraki bekleme; 4.'den sonra TIKANDI
GONDERIM_TAVANI = {"neon": 8, "astra": 4}   # (klip, medya özeti, kural) başına
TALEP_EK_SN = 600
KILIT_BEKLE_SN = 10.0
KILIT_MESGUL_BEKLE_SN = 300
VARSAYILAN_BEKLE_SN = 3600
MEDYA_YOK = "medya_yok"
DEPO_AD = "denemeler.json"
_BEKLEME_SINIFLARI = {"BuyukModelEngelli": "saglayici_engelli", "AnlikDepoDolu": "anlik_depo_dolu",
                      "AnlikDepoYok": "anlik_depo_yok"}
_KAYIT_ALANLARI = {"sayi", "ilk_epoch", "son_epoch", "sonraki_epoch", "son_neden", "talep"}


def saat() -> float:
    return time.time()


def _an(simdi) -> float:
    return saat() if simdi is None else float(simdi() if callable(simdi) else simdi)


class Durum(enum.Enum):
    TAMAM = "tamam"
    GECICI = "gecici"
    KALICI = "kalici"


class DepoKapali(Exception):
    """Deneme deposu okunamıyor ya da kilitlenemiyor: hiçbir deneme başlamaz, hiçbir ret yazılmaz."""

    def __init__(self, neden: str) -> None:
        self.neden = neden
        super().__init__(neden)


def _dolu(kanit) -> bool:
    if kanit is None or isinstance(kanit, (bool, int, float)):
        return False
    if isinstance(kanit, str):
        return bool(kanit.strip())
    try:
        return len(kanit) > 0
    except TypeError:
        return True


@dataclasses.dataclass(frozen=True)
class Sonuc:
    """Bir aşamanın sonucu. `bekle_epoch` dolu GECICI = bekleme (gönderim yapılmadıysa sayılmaz)."""

    durum: Durum
    deger: Any = None
    kanit: Any = None
    neden: str = ""
    bekle_epoch: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.durum, Durum):
            raise ValueError("durum Durum olmalı")
        if self.durum is Durum.KALICI and not _dolu(self.kanit):
            raise ValueError("KALICI sonuç yalnız dolu kanıtla kurulur (F2)")

    @classmethod
    def tamam(cls, deger=None, kanit=None) -> "Sonuc":
        return cls(Durum.TAMAM, deger=deger, kanit=kanit)

    @classmethod
    def gecici(cls, neden, *, bekle_epoch=None) -> "Sonuc":
        return cls(Durum.GECICI, neden=str(neden), bekle_epoch=None if bekle_epoch is None else float(bekle_epoch))

    @classmethod
    def kalici(cls, neden, kanit) -> "Sonuc":
        return cls(Durum.KALICI, neden=str(neden), kanit=kanit)


@dataclasses.dataclass(frozen=True)
class Izin:
    var: bool
    neden: str = ""
    sonraki_epoch: float | None = None
    talep_id: str | None = None

    @property
    def tikandi(self) -> bool:
        return self.neden in ("tikandi", "gonderim_tavani")


@dataclasses.dataclass(frozen=True)
class Kimlik:
    """Deneme kimliği: (klip, girdi kimliği = medya SHA-256 ya da `medya_yok`, aşama, kural)."""

    clip: str
    medya: str
    asama: str
    kural: str

    def __post_init__(self) -> None:
        for ad in ("clip", "medya", "asama", "kural"):
            d = getattr(self, ad)
            if not isinstance(d, str) or not d.strip() or "|" in d:
                raise ValueError(f"deneme kimliği parçası geçersiz: {ad}")

    @property
    def anahtar(self) -> str:
        return "|".join((self.clip, self.medya, self.asama, self.kural))

    @property
    def gonderim_anahtari(self) -> str:
        return "|".join((self.clip, self.medya, self.kural))


# ---------------------------------------------------------------------------------------------------- sınıflama
def _bekle_epoch(exc, adlar, an: float) -> float:
    ham = getattr(exc, "bekle_epoch", None)
    ep = float(ham) if isinstance(ham, (int, float)) and not isinstance(ham, bool) and math.isfinite(ham) else None
    metin = getattr(exc, "en_erken_sifirlama", None)
    if ep is None and isinstance(metin, str) and metin:
        try:
            import buyuk_model
            ep = buyuk_model._tarih_epoch(metin)
        except Exception:  # noqa: BLE001 — okunamayan bitiş varsayılana düşer
            ep = None
    if ep is None:
        return an + (KILIT_MESGUL_BEKLE_SN if "BuyukModelKilitMesgul" in adlar else VARSAYILAN_BEKLE_SN)
    return ep if ep > an else an + KILIT_MESGUL_BEKLE_SN


def siniflandir(exc, *, simdi=None) -> Sonuc:
    """Yakalanan hatayı sonuca çevirir. Bilinmeyen her şey GECICI'dir; hiçbir hata KALICI sınıflanmaz (F2)."""
    adlar = [c.__name__ for c in type(exc).__mro__]
    if "AnlikBozuldu" in adlar:
        return Sonuc.gecici("medya_degisti")
    for ad in adlar:
        if ad in _BEKLEME_SINIFLARI:
            neden = ("kilit_mesgul" if "BuyukModelKilitMesgul" in adlar else
                     "butce_doldu" if "BuyukModelButceDoldu" in adlar else _BEKLEME_SINIFLARI[ad])
            return Sonuc.gecici(neden, bekle_epoch=_bekle_epoch(exc, adlar, _an(simdi)))
    if isinstance(exc, subprocess.TimeoutExpired):
        return Sonuc.gecici("zaman_asimi")
    if isinstance(exc, OSError):
        return Sonuc.gecici(f"os_hatasi:{type(exc).__name__}")
    return Sonuc.gecici(f"hata:{type(exc).__name__}")


def calistir(asama, fn, *, simdi=None) -> Sonuc:
    """Bir aşamanın tek istisna sınırı: aşama ya `Sonuc` döndürür ya da hatası sınıflanır."""
    try:
        s = fn()
    except Exception as e:  # noqa: BLE001 — sınır burasıdır
        return siniflandir(e, simdi=simdi)
    if not isinstance(s, Sonuc):
        return Sonuc.gecici(f"sonuc_degil:{asama}")
    return s


# ---------------------------------------------------------------------------------------------------- depo
def _yol(veri_dizin) -> pathlib.Path:
    return pathlib.Path(veri_dizin) / DEPO_AD


def _sayi_mi(d, *, tam=False) -> bool:
    if isinstance(d, bool) or not isinstance(d, (int,) if tam else (int, float)):
        return False
    return math.isfinite(d) and d >= 0


def _gecerli(veri) -> bool:
    if not isinstance(veri, dict) or set(veri) != {"surum", "kayitlar", "gonderimler", "gecmis"}:
        return False
    if veri["surum"] != SURUM or isinstance(veri["surum"], bool):
        return False
    if not isinstance(veri["kayitlar"], dict) or not isinstance(veri["gonderimler"], dict) \
            or not isinstance(veri["gecmis"], list):
        return False
    for anahtar, k in veri["kayitlar"].items():
        if anahtar.count("|") != 3 or not isinstance(k, dict) or set(k) != _KAYIT_ALANLARI:
            return False
        if not _sayi_mi(k["sayi"], tam=True) or k["sayi"] > DENEME_TAVANI or not isinstance(k["son_neden"], str):
            return False
        if not all(_sayi_mi(k[a]) for a in ("ilk_epoch", "son_epoch", "sonraki_epoch")):
            return False
        t = k["talep"]
        if t is not None and not (isinstance(t, dict) and set(t) == {"id", "bitis_epoch", "gonderim"}
                                  and isinstance(t["id"], str) and t["id"] and _sayi_mi(t["bitis_epoch"])
                                  and _sayi_mi(t["gonderim"], tam=True)):
            return False
    for anahtar, g in veri["gonderimler"].items():
        if anahtar.count("|") != 2 or not isinstance(g, dict) or set(g) != {"neon", "astra", "tur"}:
            return False
        if not all(_sayi_mi(g[a], tam=True) for a in ("neon", "astra", "tur")):
            return False
    for g in veri["gecmis"]:
        if not isinstance(g, dict) or set(g) != {"clip", "tur", "neden", "epoch"}:
            return False
    return True


def _islem(veri_dizin, fn):
    """Kilit altında `fn(veri) -> (yaz_mi, sonuc)`; depo bozuk/kilitlenemez/yazılamazsa `DepoKapali`."""
    def ic(mevcut):
        if mevcut is None:
            veri = {"surum": SURUM, "kayitlar": {}, "gonderimler": {}, "gecmis": []}
        elif isinstance(mevcut, bm_depo.DepoBozuk) or not _gecerli(mevcut):
            raise DepoKapali("depo_bozuk")
        else:
            veri = mevcut
        yaz, sonuc = fn(veri)
        return (veri if yaz else None), sonuc

    try:
        return bm_depo.kilitli_guncelle(_yol(veri_dizin), ic, bekle_sn=KILIT_BEKLE_SN)
    except bm_depo.KilitAlinamadi:
        raise DepoKapali("kilit_mesgul") from None
    except OSError:
        raise DepoKapali("depo_yazilamadi") from None


def oku(veri_dizin) -> dict:
    """Deponun doğrulanmış kopyası (salt okuma); kapalıysa `DepoKapali`."""
    return _islem(veri_dizin, lambda veri: (False, veri))


def _bekleme_sn(sayi: int) -> int:
    return BEKLEMELER_SN[max(1, min(int(sayi), len(BEKLEMELER_SN))) - 1]


def _suresi_doleni_kapat(kayit: dict, an: float) -> bool:
    """Süresi dolan talep sayılı bir denemedir: talep kalkar, bekleme bitişinden başlar, gönderim sayacı kalır."""
    t = kayit.get("talep")
    if t is None or t["bitis_epoch"] > an:
        return False
    kayit.update(talep=None, son_neden="talep_suresi_doldu", son_epoch=t["bitis_epoch"],
                 sonraki_epoch=t["bitis_epoch"] + _bekleme_sn(kayit["sayi"]))
    return True


def _tavanda(sayac: dict | None, saglayici: str) -> bool:
    return saglayici not in GONDERIM_TAVANI or (sayac or {}).get(saglayici, 0) >= GONDERIM_TAVANI[saglayici]


def deneme_al(kimlik: Kimlik, *, veri_dizin, simdi=None, sure_sn=240, saglayicilar=("neon", "astra")) -> Izin:
    """Aşama koşmadan önce deneme talebi alır. `saglayicilar`: aşamanın gönderebileceği sağlayıcılar."""
    an = _an(simdi)

    def fn(veri):
        kayit = veri["kayitlar"].get(kimlik.anahtar)
        degisti = False
        if kayit is not None:
            if kayit["talep"] is not None and kayit["talep"]["bitis_epoch"] > an:
                return False, Izin(False, "baska_kosu", kayit["talep"]["bitis_epoch"], None)
            degisti = _suresi_doleni_kapat(kayit, an)
            if kayit["sayi"] >= DENEME_TAVANI:
                return degisti, Izin(False, "tikandi", None, None)
        sayac = veri["gonderimler"].get(kimlik.gonderim_anahtari)
        if all(_tavanda(sayac, s) for s in saglayicilar):
            return degisti, Izin(False, "gonderim_tavani", None, None)
        if kayit is not None and an < kayit["sonraki_epoch"]:
            return degisti, Izin(False, "bekleme", kayit["sonraki_epoch"], None)
        if kayit is None:
            kayit = veri["kayitlar"][kimlik.anahtar] = {
                "sayi": 0, "ilk_epoch": an, "son_epoch": an, "sonraki_epoch": 0, "son_neden": "", "talep": None}
        talep_id = uuid.uuid4().hex
        kayit["sayi"] += 1
        kayit["son_epoch"] = an
        kayit["talep"] = {"id": talep_id, "bitis_epoch": an + float(sure_sn) + TALEP_EK_SN, "gonderim": 0}
        return True, Izin(True, "", None, talep_id)

    try:
        return _islem(veri_dizin, fn)
    except DepoKapali as e:
        return Izin(False, e.neden, None, None)


def gonderim_al(kimlik: Kimlik, talep_id, saglayici, *, veri_dizin, simdi=None) -> bool:
    """Her gönderimden ÖNCE: talep canlı ve bizimse, sayaç tavanın altındaysa sayacı bir artırır."""
    an = _an(simdi)

    def fn(veri):
        kayit = veri["kayitlar"].get(kimlik.anahtar)
        t = kayit["talep"] if kayit else None
        if t is None or t["id"] != talep_id or t["bitis_epoch"] <= an:
            return False, False
        sayac = veri["gonderimler"].setdefault(kimlik.gonderim_anahtari, {"neon": 0, "astra": 0, "tur": 0})
        if _tavanda(sayac, saglayici):
            return False, False
        sayac[saglayici] += 1
        t["gonderim"] += 1
        return True, True

    try:
        return _islem(veri_dizin, fn)
    except DepoKapali:
        return False


def gonderim_geri(kimlik: Kimlik, talep_id, saglayici, *, iade, veri_dizin, simdi=None) -> bool:
    """Gönderilmediği kanıtlanan (defter iadesi başarılı: `iade is True`) tek gönderimi sayaçtan düşer."""
    if iade is not True:
        return False

    def fn(veri):
        kayit = veri["kayitlar"].get(kimlik.anahtar)
        t = kayit["talep"] if kayit else None
        sayac = veri["gonderimler"].get(kimlik.gonderim_anahtari)
        if t is None or t["id"] != talep_id or t["gonderim"] < 1 or not sayac or sayac.get(saglayici, 0) < 1:
            return False, False
        sayac[saglayici] -= 1
        t["gonderim"] -= 1
        return True, True

    try:
        return _islem(veri_dizin, fn)
    except DepoKapali:
        return False


def deneme_bitir(kimlik: Kimlik, talep_id, sonuc, *, veri_dizin, simdi=None) -> bool:
    """Talebi kapatır (aynı talep için ikinci çağrı hiçbir şey yapmaz).

    TAMAM yalnız bekleme kaydını siler. GECICI: gönderim alındıysa ya da bekleme değilse sayılır ve bekleme başlar;
    gönderimsiz bekleme sayılmaz (talep bırakılır).
    """
    an = _an(simdi)
    if not isinstance(sonuc, Sonuc):
        sonuc = Sonuc.gecici("sonuc_degil")

    def fn(veri):
        kayit = veri["kayitlar"].get(kimlik.anahtar)
        t = kayit["talep"] if kayit else None
        if t is None or t["id"] != talep_id:
            return False, False
        kayit["talep"] = None
        kayit["son_neden"] = sonuc.neden
        basla = kayit["son_epoch"]                      # bekleme denemenin BAŞLANGICINDAN sayılır (saatlik tur kaçmaz)
        if sonuc.durum is Durum.TAMAM:
            kayit["sayi"], kayit["sonraki_epoch"] = 0, 0
        elif sonuc.durum is Durum.KALICI:
            kayit["sonraki_epoch"] = 0
        elif sonuc.bekle_epoch is not None and t["gonderim"] == 0:
            kayit["sayi"] = max(0, kayit["sayi"] - 1)
            kayit["sonraki_epoch"] = sonuc.bekle_epoch
        else:
            kayit["sonraki_epoch"] = max(basla + _bekleme_sn(kayit["sayi"]), sonuc.bekle_epoch or 0)
        return True, True

    try:
        return _islem(veri_dizin, fn)
    except DepoKapali:
        return False


def tikananlar(*, veri_dizin, simdi=None) -> list[dict]:
    """Deneme tavanına (aşama) ya da gönderim tavanına (klip/medya/kural) takılanlar; depo kapalıysa `DepoKapali`."""
    an = _an(simdi)
    veri = oku(veri_dizin)
    cikti = []
    for anahtar, k in sorted(veri["kayitlar"].items()):
        canli = k["talep"] is not None and k["talep"]["bitis_epoch"] > an
        if k["sayi"] >= DENEME_TAVANI and not canli:
            clip, medya, asama, kural = anahtar.split("|")
            cikti.append({"anahtar": anahtar, "clip": clip, "medya": medya, "asama": asama, "kural": kural,
                          "neden": "deneme_tavani", "son_neden": k["son_neden"], "son_epoch": k["son_epoch"]})
    for anahtar, g in sorted(veri["gonderimler"].items()):
        dolu = [s for s in GONDERIM_TAVANI if _tavanda(g, s)]
        if len(dolu) == len(GONDERIM_TAVANI):
            clip, medya, kural = anahtar.split("|")
            cikti.append({"anahtar": anahtar, "clip": clip, "medya": medya, "asama": None, "kural": kural,
                          "neden": "gonderim_tavani", "saglayicilar": dolu})
    return cikti


def yeni_tur(clip_id, neden, *, veri_dizin, simdi=None) -> int | None:
    """Sahibin açık yeni turu: klibin bekleme kayıtlarını ve gönderim sayaçlarını sıfırlar, `tur` artar, geçmişe yazar.

    Klibin canlı talebi varken hiçbir şey yapmaz ve None döner. Depo kapalıysa `DepoKapali`.
    """
    if not isinstance(clip_id, str) or not clip_id.strip() or "|" in clip_id:
        raise ValueError("clip kimliği geçersiz")
    if not isinstance(neden, str) or not neden.strip():
        raise ValueError("yeni tur nedeni boş olamaz")
    an = _an(simdi)
    on_ek = clip_id + "|"

    def fn(veri):
        benim = [a for a in veri["kayitlar"] if a.startswith(on_ek)]
        if any(veri["kayitlar"][a]["talep"] is not None and veri["kayitlar"][a]["talep"]["bitis_epoch"] > an
               for a in benim):
            return False, None
        for a in benim:
            del veri["kayitlar"][a]
        tur = 1 + max([g["tur"] for g in veri["gecmis"] if g["clip"] == clip_id], default=0)
        for a, g in veri["gonderimler"].items():
            if a.startswith(on_ek):
                tur = max(tur, g["tur"] + 1)
        for a, g in veri["gonderimler"].items():
            if a.startswith(on_ek):
                g.update(neon=0, astra=0, tur=tur)
        veri["gecmis"].append({"clip": clip_id, "tur": tur, "neden": neden.strip(), "epoch": an})
        return True, tur

    return _islem(veri_dizin, fn)


class Gonderim:
    """`buyuk_model.cagir(gonderim=...)` kancası: bir deneme talebine bağlı gönderim sayacı."""

    def __init__(self, kimlik: Kimlik, talep_id, *, veri_dizin, simdi=None) -> None:
        self.kimlik, self.talep_id, self.veri_dizin, self.simdi = kimlik, talep_id, veri_dizin, simdi

    def al(self, saglayici) -> bool:
        return gonderim_al(self.kimlik, self.talep_id, saglayici, veri_dizin=self.veri_dizin, simdi=self.simdi)

    def geri(self, saglayici, *, iade=True) -> bool:
        return gonderim_geri(self.kimlik, self.talep_id, saglayici, iade=iade, veri_dizin=self.veri_dizin,
                             simdi=self.simdi)
