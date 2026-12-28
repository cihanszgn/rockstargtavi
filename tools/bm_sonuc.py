"""neon-astra v4 §3.3 / §4.4 — aşama sonucu, hata sınıflama, deneme talepleri ve gönderim tavanı (F2, F4, F7).

Depo: `<veri dizini>/denemeler.json`, kilit `denemeler.json.lock` (`bm_depo`).
  kayitlar    "<clip>|<sha256 | medya_yok>|<asama>|<kural>" -> bekleme kaydı (sayi, sonraki_epoch, canlı talep)
  gonderimler "<clip>|<sha256>|<kural>"                      -> sağlayıcı başına gönderim sayacı
Deneme, aşama koşmadan ÖNCE kilit altında sayılır (çöken koşu da sayılır). Gönderimsiz bekleme (kota, bütçe, kilit,
depo dolu) sayılmaz. Gönderim sayacını başarı, yeni döküm, yeni aşama anahtarı ya da yeniden başlatma silmez; yalnız
kanıtlı (gönderim öncesi) defter iadesiyle bir azalır. Bozuk ya da kilitlenemeyen depo deneme başlatmaz, ret üretmez.
"""
from __future__ import annotations

import contextlib
import dataclasses
import enum
import hashlib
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
IZ_AD = "denemeler-iz.json"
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
            neden = ("kurulmamis" if "BuyukModelKurulmamis" in adlar else
                     "kilit_mesgul" if "BuyukModelKilitMesgul" in adlar else
                     "butce_doldu" if "BuyukModelButceDoldu" in adlar else _BEKLEME_SINIFLARI[ad])
            return Sonuc.gecici(neden, bekle_epoch=_bekle_epoch(exc, adlar, _an(simdi)))
    if "BuyukModelYerelHata" in adlar:
        return Sonuc.gecici("yerel_hazirlik")
    if isinstance(exc, subprocess.TimeoutExpired):
        return Sonuc.gecici("zaman_asimi")
    if isinstance(exc, OSError):
        return Sonuc.gecici(f"os_hatasi:{type(exc).__name__}")
    if getattr(exc, "astra_ariza", False):  # Astra'nın kendi arızası klibin denemesi değildir (gönderim makbuzu geri verildi)
        return Sonuc.gecici(f"hata:{type(exc).__name__}", bekle_epoch=_an(simdi) + _bekleme_sn(1))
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
        if anahtar.count("|") != 3 or not isinstance(k, dict) or set(k) not in (
                _KAYIT_ALANLARI, _KAYIT_ALANLARI | {"tamamlama"}):
            return False
        makbuz = k.get("tamamlama")
        if makbuz is not None and not (isinstance(makbuz, dict) and set(makbuz) == {"id", "ozet"}
                                      and isinstance(makbuz["id"], str) and makbuz["id"]
                                      and isinstance(makbuz["ozet"], str) and len(makbuz["ozet"]) == 64):
            return False
        if not _sayi_mi(k["sayi"], tam=True) or k["sayi"] > DENEME_TAVANI or not isinstance(k["son_neden"], str):
            return False
        if not all(_sayi_mi(k[a]) for a in ("ilk_epoch", "son_epoch", "sonraki_epoch")):
            return False
        t = k["talep"]
        if t is not None and not (isinstance(t, dict) and set(t) == {"id", "bitis_epoch", "gonderim"}
                                  and isinstance(t["id"], str) and t["id"] and _sayi_mi(t["bitis_epoch"])
                                  and isinstance(t["gonderim"], dict) and set(t["gonderim"]) <= set(GONDERIM_TAVANI)
                                  and all(v in (0, 1) and not isinstance(v, bool) for v in t["gonderim"].values())):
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


def _islem(veri_dizin, fn, simdi=None, *, kilitli=False):
    """Kilit altında `fn(veri, an) -> (yaz_mi, sonuc)`; saat de kilit altında okunur.

    Depo bozuk/kilitlenemez/yazılamazsa ya da tanığıyla (`denemeler-iz.json`: son iki yazımın SHA-256'sı, depodan
    ÖNCE yazılır) uyuşmuyorsa `DepoKapali`: silinen ya da eski kopyadan geri yüklenen depo sayaçları sıfırlayamaz.
    """
    yol = _yol(veri_dizin)
    iz_yol = yol.with_name(IZ_AD)
    try:
        with (contextlib.nullcontext() if kilitli else bm_depo.kilit(bm_depo.kilit_yolu(yol), KILIT_BEKLE_SN)):
            try:
                iz = bm_depo.oku_sikica(iz_yol)[0]
            except bm_depo.DepoYok:
                iz = None
            except bm_depo.DepoBozuk:
                raise DepoKapali("depo_uyusmuyor") from None
            try:
                veri, ham = bm_depo.oku_sikica(yol)
            except bm_depo.DepoYok:
                veri, ham = {"surum": SURUM, "kayitlar": {}, "gonderimler": {}, "gecmis": []}, None
            except bm_depo.DepoBozuk:
                raise DepoKapali("depo_bozuk") from None
            ozet = "" if ham is None else hashlib.sha256(ham).hexdigest()
            if not _gecerli(veri):
                raise DepoKapali("depo_bozuk")
            if (iz is None and ham is not None) or (iz is not None and (
                    set(iz) != {"surum", "ozet", "onceki"} or ozet not in (iz["ozet"], iz["onceki"]))):
                raise DepoKapali("depo_uyusmuyor")
            yaz, sonuc = fn(veri, _an(simdi))
            if yaz:
                yeni = bm_depo.kodla(veri)
                bm_depo.yaz_atomik(iz_yol, {"surum": 1, "ozet": hashlib.sha256(yeni).hexdigest(), "onceki": ozet})
                bm_depo.yaz_atomik(yol, veri)
            return sonuc
    except bm_depo.KilitAlinamadi:
        raise DepoKapali("kilit_mesgul") from None
    except OSError:
        raise DepoKapali("depo_yazilamadi") from None


def ilk_tanik(veri_dizin, *, kuru=False) -> bool:
    """Geçiş (B6): önceden var olan, geçerli ve TANIKSIZ depoya ilk tanığı yazar; yazılacak bir şey varsa `True`.

    Tanığı olan depoya dokunmaz (çelişen tanık ezilmez), bozuk depoyu tanıklamaz: ikisi de kapalı kalır. Yalnız
    `bm_goc kur` çağırır; olağan yol tanıksız depoyu açmaz.
    """
    yol = _yol(veri_dizin)
    iz_yol = yol.with_name(IZ_AD)
    try:
        with contextlib.nullcontext() if kuru else bm_depo.kilit(bm_depo.kilit_yolu(yol), KILIT_BEKLE_SN):
            if iz_yol.exists():
                return False
            try:
                veri, ham = bm_depo.oku_sikica(yol)
            except (bm_depo.DepoYok, bm_depo.DepoBozuk):
                return False
            if not _gecerli(veri):
                return False
            if not kuru:
                bm_depo.yaz_atomik(iz_yol, {"surum": 1, "ozet": hashlib.sha256(ham).hexdigest(), "onceki": ""})
            return True
    except bm_depo.KilitAlinamadi:
        raise DepoKapali("kilit_mesgul") from None


def oku(veri_dizin, *, _kilitli=False) -> dict:
    """Deponun doğrulanmış kopyası (salt okuma); kapalıysa `DepoKapali`."""
    return _islem(veri_dizin, lambda veri, an: (False, veri), kilitli=_kilitli)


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


def bekleme_bitisi(kayit: dict, *, kota_gec=False) -> float:
    """Kaydın bekleme bitişi. `kota_gec`: çağıran, dolan sağlayıcının yerine geçecek birini buldu (Claude); o zaman
    kota beklemesi sağlayıcının dönüşünü değil, sayılmış denemenin kendi kısa beklemesini bekler."""
    son = kayit["sonraki_epoch"]
    if kota_gec and kayit["son_neden"] == "saglayici_engelli":
        return min(son, kayit["son_epoch"] + _bekleme_sn(kayit["sayi"]) if kayit["sayi"] else 0)
    return son


def deneme_al(kimlik: Kimlik, *, veri_dizin, simdi=None, sure_sn=240, saglayicilar=("neon", "astra"),
              kota_gec=False) -> Izin:
    """Aşama koşmadan önce deneme talebi alır. `saglayicilar`: aşamanın gönderebileceği sağlayıcılar;
    `kota_gec`: bkz. `bekleme_bitisi`."""
    def fn(veri, an):
        kayit = veri["kayitlar"].get(kimlik.anahtar)
        degisti = False
        if kayit is not None:
            if kayit["talep"] is not None and kayit["talep"]["bitis_epoch"] > an:
                return False, Izin(False, "baska_kosu", kayit["talep"]["bitis_epoch"], None)
            degisti = _suresi_doleni_kapat(kayit, an)
            if kayit["sayi"] >= DENEME_TAVANI:
                return degisti, Izin(False, "tikandi", None, None)
        sayac = veri["gonderimler"].get(kimlik.gonderim_anahtari)
        if saglayicilar and all(_tavanda(sayac, s) for s in saglayicilar):     # yerel aşama tavana takılmaz
            return degisti, Izin(False, "gonderim_tavani", None, None)
        if kayit is not None and an < (bitis := bekleme_bitisi(kayit, kota_gec=kota_gec)):
            return degisti, Izin(False, "bekleme", bitis, None)
        if kayit is None:
            kayit = veri["kayitlar"][kimlik.anahtar] = {
                "sayi": 0, "ilk_epoch": an, "son_epoch": an, "sonraki_epoch": 0, "son_neden": "", "talep": None}
        talep_id = uuid.uuid4().hex
        kayit["sayi"] += 1
        kayit["son_epoch"] = an
        kayit["talep"] = {"id": talep_id, "bitis_epoch": an + float(sure_sn) + TALEP_EK_SN, "gonderim": {}}
        return True, Izin(True, "", None, talep_id)

    try:
        return _islem(veri_dizin, fn, simdi)
    except DepoKapali as e:
        return Izin(False, e.neden, None, None)


def gonderim_al(kimlik: Kimlik, talep_id, saglayici, *, veri_dizin, simdi=None) -> bool:
    """Her gönderimden ÖNCE: talep canlı ve bizimse, sayaç tavanın altındaysa sayacı bir artırır.

    Bir talep bir sağlayıcıya en çok BİR kez gönderir (tek kullanımlık makbuz: `talep.gonderim[saglayici]`).
    """
    def fn(veri, an):
        kayit = veri["kayitlar"].get(kimlik.anahtar)
        t = kayit["talep"] if kayit else None
        if t is None or t["id"] != talep_id or t["bitis_epoch"] <= an or saglayici in t["gonderim"]:
            return False, False
        tur = max([g["tur"] for g in veri["gecmis"] if g["clip"] == kimlik.clip], default=0)
        sayac = veri["gonderimler"].setdefault(kimlik.gonderim_anahtari, {"neon": 0, "astra": 0, "tur": tur})
        if _tavanda(sayac, saglayici):
            return False, False
        sayac[saglayici] += 1
        t["gonderim"][saglayici] = 1
        return True, True

    try:
        return _islem(veri_dizin, fn, simdi)
    except DepoKapali:
        return False


def gonderim_geri(kimlik: Kimlik, talep_id, saglayici, *, iade, veri_dizin, simdi=None) -> bool:
    """Gönderilmediği kanıtlanan (defter iadesi başarılı: `iade is True`) gönderimi sayaçtan düşer.

    Yalnız BU talebin BU sağlayıcıya aldığı makbuz bir kez geri verilir; makbuz yeniden açılmaz.
    """
    if iade is not True:
        return False

    def fn(veri, an):
        kayit = veri["kayitlar"].get(kimlik.anahtar)
        t = kayit["talep"] if kayit else None
        sayac = veri["gonderimler"].get(kimlik.gonderim_anahtari)
        if t is None or t["id"] != talep_id or t["gonderim"].get(saglayici) != 1 \
                or not sayac or sayac.get(saglayici, 0) < 1:
            return False, False
        sayac[saglayici] -= 1
        t["gonderim"][saglayici] = 0
        return True, True

    try:
        return _islem(veri_dizin, fn, simdi)
    except DepoKapali:
        return False


def talep_canli(kimlik: Kimlik, talep_id, *, veri_dizin, simdi=None) -> bool:
    """Salt okuma: talep hâlâ bizim ve süresi dolmamış mı (A/E-06: sonuç ancak buysa kalıcı yazılır)."""
    def fn(veri, an):
        kayit = veri["kayitlar"].get(kimlik.anahtar)
        t = kayit["talep"] if kayit else None
        return False, t is not None and t["id"] == talep_id and t["bitis_epoch"] > an

    try:
        return _islem(veri_dizin, fn, simdi)
    except DepoKapali:
        return False


def tamamlandi(anahtar, talep_id, ozet, *, veri_dizin) -> bool:
    """Only the attempt store's committed receipt authorizes cache reuse."""
    try:
        kayit = oku(veri_dizin)["kayitlar"].get(anahtar, {})
        return kayit.get("tamamlama") == {"id": talep_id, "ozet": ozet}
    except DepoKapali:
        return False


def deneme_bitir(kimlik: Kimlik, talep_id, sonuc, *, veri_dizin, simdi=None, sonuc_ozeti=None) -> bool:
    """Talebi kapatır (aynı talep için ikinci çağrı hiçbir şey yapmaz).

    TAMAM yalnız bekleme kaydını siler. GECICI: gönderim alındıysa ya da bekleme değilse sayılır ve bekleme hatanın
    BİTTİĞİ andan başlar; gönderimsiz bekleme sayılmaz (talep bırakılır). Süresi dolmuş talep bitirilemez: sayılı
    bir deneme olarak kapanır (sonucu yazılmaz).
    """
    if not isinstance(sonuc, Sonuc):
        sonuc = Sonuc.gecici("sonuc_degil")

    def fn(veri, an):
        kayit = veri["kayitlar"].get(kimlik.anahtar)
        t = kayit["talep"] if kayit else None
        if t is None or t["id"] != talep_id:
            return False, False
        if _suresi_doleni_kapat(kayit, an):
            return True, False
        kayit["talep"] = None
        kayit["son_neden"] = sonuc.neden
        kayit["son_epoch"] = an
        if sonuc.durum is Durum.TAMAM:
            kayit["sayi"], kayit["sonraki_epoch"] = 0, 0
            if sonuc_ozeti is not None:
                kayit["tamamlama"] = {"id": talep_id, "ozet": sonuc_ozeti}
        elif sonuc.durum is Durum.KALICI:
            kayit["sonraki_epoch"] = 0
        elif sonuc.bekle_epoch is not None and not any(t["gonderim"].values()):
            kayit["sayi"] = max(0, kayit["sayi"] - 1)
            kayit["sonraki_epoch"] = sonuc.bekle_epoch
        else:
            kayit["sonraki_epoch"] = max(an + _bekleme_sn(kayit["sayi"]), sonuc.bekle_epoch or 0)
        return True, True

    try:
        return _islem(veri_dizin, fn, simdi)
    except DepoKapali:
        return False


def tikananlar(*, veri_dizin, simdi=None) -> list[dict]:
    """Deneme tavanına (aşama) ya da gönderim tavanına (klip/medya/kural) takılanlar; depo kapalıysa `DepoKapali`."""
    veri, an = _islem(veri_dizin, lambda veri, an: (False, (veri, an)), simdi)
    cikti = []
    for anahtar, k in sorted(veri["kayitlar"].items()):
        canli = k["talep"] is not None and k["talep"]["bitis_epoch"] > an
        if k["sayi"] >= DENEME_TAVANI and not canli:
            clip, medya, asama, kural = anahtar.split("|")
            cikti.append({"anahtar": anahtar, "clip": clip, "medya": medya, "asama": asama, "kural": kural,
                          "neden": "deneme_tavani", "son_neden": k["son_neden"], "son_epoch": k["son_epoch"]})
    for anahtar, g in sorted(veri["gonderimler"].items()):
        dolu = [s for s in GONDERIM_TAVANI if _tavanda(g, s)]
        if dolu:                                        # tek sağlayıcının tavanı da sahibe görünür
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
    on_ek = clip_id + "|"

    def fn(veri, an):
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

    return _islem(veri_dizin, fn, simdi)


class Gonderim:
    """`buyuk_model.cagir(gonderim=...)` kancası: bir deneme talebine bağlı gönderim sayacı."""

    def __init__(self, kimlik: Kimlik, talep_id, *, veri_dizin, simdi=None) -> None:
        self.kimlik, self.talep_id, self.veri_dizin, self.simdi = kimlik, talep_id, veri_dizin, simdi

    def al(self, saglayici) -> bool:
        return gonderim_al(self.kimlik, self.talep_id, saglayici, veri_dizin=self.veri_dizin, simdi=self.simdi)

    def geri(self, saglayici, *, iade=True) -> bool:
        return gonderim_geri(self.kimlik, self.talep_id, saglayici, iade=iade, veri_dizin=self.veri_dizin,
                             simdi=self.simdi)
