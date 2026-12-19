"""neon-astra v4 §3.5 — engel olayları (B1–B3).

Depo: `<veri dizini>/engeller/<yazim_ns>-<pid>-<sıra+rastgele>.json`; olay başına değişmez tek dosya, geçici dosya +
atomik yeniden adlandırma (B2). Kilit yoktur: iki yazıcı birbirini bekletmez, ezmez. Kayıt tavsiye niteliğindedir;
harcamayı defter (`bm_defter`) zorlar. Geçişten önce bu modül yüklenmez; `buyuk_model` başlangıç dalının kodunu koşar.
"""
from __future__ import annotations

import collections
import contextlib
import datetime
import itertools
import json
import math
import os
import pathlib
import time
import uuid

import bm_depo

DIZIN, ESKI = "engeller", "_eski"
KANALLAR = ("komixi", "ctrl", "hepsi")
KAYNAKLAR = ("saglayici", "butce_gun_sonu", "varsayilan_gun_sonu")
AZAMI_SN = 8 * 86400
IST = datetime.timezone(datetime.timedelta(hours=3))
ALANLAR = ("kanal", "oncelik", "hat", "neden", "yazim_ns", "bitis_epoch", "bitis_kaynak", "saglayicilar", "butce_siniri")
Kayit = collections.namedtuple("Kayit", ("ad",) + ALANLAR)

bm = None                    # `buyuk_model` modülü; `buyuk_model._bm_engel()` kendi örneğini bağlar
_SIRA = itertools.count()


def _bm():
    global bm
    if bm is None:
        import buyuk_model

        bm = buyuk_model
    return bm


def _dizin(veri_dizin) -> pathlib.Path:
    return (pathlib.Path(veri_dizin) if veri_dizin is not None else _bm().veri_dizini()) / DIZIN


def _sonlu(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def gun_sonu(epoch: float) -> float:
    """`epoch`'un İstanbul gününün açık sonu (ertesi gün 00:00)."""
    dt = datetime.datetime.fromtimestamp(float(epoch), IST)
    return (dt + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def kanal_bul(oncelik, hat) -> str:
    if oncelik == "hepsi":
        return "hepsi"
    return "komixi" if oncelik == "komixi" or "komixi" in str(hat) else "ctrl"


def kaydet(*, oncelik, hat, neden, bitis_epoch, saglayicilar, butce_siniri, veri_dizin=None, simdi=None,
           yazim_ns=None, ad_eki=None) -> None:
    """Bir engel olayı yazar. Asla yükseltmez, asla kilit almaz; yazılamayan olay çağrı günlüğüne düşer."""
    try:
        simdi = time.time() if simdi is None else float(simdi)
        dizin = _dizin(veri_dizin)
        if _sonlu(bitis_epoch) and simdi < bitis_epoch <= simdi + AZAMI_SN:                    # B1
            bitis_epoch, kaynak = float(bitis_epoch), "butce_gun_sonu" if butce_siniri else "saglayici"
        else:                                                            # eksik/geçersiz bitiş: açık gün sonu
            bitis_epoch, kaynak = gun_sonu(simdi), "varsayilan_gun_sonu"
        ns = int(simdi * 1e9) if yazim_ns is None else int(yazim_ns)
        ad = f"{ns}-{ad_eki or f'{os.getpid()}-{next(_SIRA):06d}{uuid.uuid4().hex[:6]}'}.json"
        _eskileri_tasi(dizin, simdi)
        bm_depo.yaz_atomik(dizin / ad, {
            "surum": 2, "kanal": kanal_bul(oncelik, hat), "oncelik": oncelik, "hat": str(hat), "neden": str(neden),
            "yazim_ns": ns, "bitis_epoch": bitis_epoch, "bitis_kaynak": kaynak,
            "saglayicilar": saglayicilar or {}, "butce_siniri": bool(butce_siniri)})
    except Exception as e:  # noqa: BLE001 — tavsiye kaydı: çağıranın beklemesi olayın yazılmasına bağlı değildir
        with contextlib.suppress(Exception):
            _bm()._gunluk_yaz(_dizin(veri_dizin).parent, {"olay": "engel_yazilamadi", "hat": str(hat),
                                                           "hata": type(e).__name__})


def _oku(yol: pathlib.Path) -> Kayit | None:
    try:
        v = json.loads(yol.read_text(encoding="utf-8"))
        gecerli = (isinstance(v, dict) and set(v) == set(ALANLAR) | {"surum"} and v["surum"] == 2
                   and v["kanal"] in KANALLAR and v["bitis_kaynak"] in KAYNAKLAR and _sonlu(v["bitis_epoch"])
                   and isinstance(v["yazim_ns"], int) and not isinstance(v["yazim_ns"], bool)
                   and isinstance(v["saglayicilar"], dict) and isinstance(v["butce_siniri"], bool))
        return Kayit(yol.name, *(v[a] for a in ALANLAR)) if gecerli else None
    except (OSError, ValueError):
        return None


def _tara(veri_dizin) -> tuple[list[Kayit], list[str]]:
    """(okunan olaylar, okunamayan dosya adları). Geçici dosyalar (`*.tmp`) ve `_eski/` taranmaz."""
    dizin = _dizin(veri_dizin)
    try:
        adlar = sorted(g.name for g in os.scandir(dizin) if g.name.endswith(".json") and g.is_file())
    except OSError:
        return [], []
    kayitlar = [(ad, _oku(dizin / ad)) for ad in adlar]
    return [k for _, k in kayitlar if k is not None], [ad for ad, k in kayitlar if k is None]


def _eskileri_tasi(dizin: pathlib.Path, simdi: float) -> None:
    for k in _tara(dizin.parent)[0]:
        if k.bitis_epoch <= simdi:
            ay = datetime.datetime.fromtimestamp(k.bitis_epoch, IST).strftime("%Y-%m")
            with contextlib.suppress(OSError):                 # başka süreç taşımış olabilir; kaybeden bir şey yapmaz
                os.makedirs(dizin / ESKI / ay, exist_ok=True)
                os.rename(dizin / k.ad, dizin / ESKI / ay / k.ad)


def aktif(simdi, *, veri_dizin=None) -> list[Kayit]:
    """Süresi dolmamış olaylar, (yazim_ns, dosya adı) sırasıyla; son eleman "en son" olaydır (B3)."""
    return sorted((k for k in _tara(veri_dizin)[0] if simdi < k.bitis_epoch), key=lambda k: (k.yazim_ns, k.ad))


def okunamayanlar(*, veri_dizin=None) -> list[str]:
    return _tara(veri_dizin)[1]


def kanal_durumu(kanal, simdi, *, veri_dizin=None) -> dict:
    """B3: kanal, kanalı kendisi ya da `hepsi` olan etkin olayların en büyük bitişine kadar engellidir."""
    ilgili = [k for k in aktif(simdi, veri_dizin=veri_dizin) if k.kanal in (kanal, "hepsi")]
    return {"engelli": bool(ilgili), "bitis_epoch": max((k.bitis_epoch for k in ilgili), default=None),
            "son": ilgili[-1] if ilgili else None}


def son_kayit(simdi, *, veri_dizin=None) -> Kayit | None:
    etkin = aktif(simdi, veri_dizin=veri_dizin)
    return etkin[-1] if etkin else None


def taban_bicimi(kayit: Kayit | None, bitis_epoch: float | None = None) -> dict | None:
    """Olayı başlangıç dalının `engelli.json` sözlüğü biçiminde verir (D2: özet anahtarları değişmez)."""
    if kayit is None:
        return None
    b = _bm()
    return {"zaman_utc": b._utc_iso(kayit.yazim_ns / 1e9), "tarih_ist": b._ist_gun(kayit.yazim_ns / 1e9),
            "hat": kayit.hat, "neden": kayit.neden,
            "en_erken_sifirlama": b._ist_sonra_str(0, kayit.bitis_epoch if bitis_epoch is None else bitis_epoch),
            "butce_siniri": kayit.butce_siniri, "saglayicilar": kayit.saglayicilar}


def ozet_uclusu(simdi, *, veri_dizin=None) -> tuple[dict | None, dict | None, dict | None]:
    """`gunluk_ozet` için (son etkin olay, komixi kanalı, ctrl kanalı); kanal sözlükleri kanalın bitişini taşır."""
    kanal = [kanal_durumu(k, simdi, veri_dizin=veri_dizin) for k in ("komixi", "ctrl")]
    return (taban_bicimi(son_kayit(simdi, veri_dizin=veri_dizin)),
            *(taban_bicimi(d["son"], d["bitis_epoch"]) for d in kanal))


def eskiyi_aktar(veri_dizin, simdi) -> None:
    """Geçiş: hâlâ etkin `engelli.json` kaydını bir kez olay dosyası olarak alır; eski dosya yerinde kalır."""
    b = _bm()
    v = b._json_oku(pathlib.Path(veri_dizin) / "engelli.json", None)
    yazim = b._tarih_epoch(v.get("zaman_utc") or "") if isinstance(v, dict) else None
    if yazim is None:
        return
    bitis = b._tarih_epoch(str(v.get("en_erken_sifirlama") or ""))
    gecerli = bitis is not None and yazim < bitis <= yazim + AZAMI_SN
    ns = int(yazim * 1e9)
    if (bitis if gecerli else gun_sonu(yazim)) > simdi:    # ad belirlenimli: yinelenen geçiş aynı dosyayı yazar
        kaydet(oncelik=None, hat=v.get("hat"), neden=v.get("neden"), bitis_epoch=bitis if gecerli else None,
               saglayicilar=v.get("saglayicilar") if isinstance(v.get("saglayicilar"), dict) else {},
               butce_siniri=v.get("butce_siniri") is True, veri_dizin=veri_dizin, simdi=yazim, yazim_ns=ns,
               ad_eki="0-engelli")
