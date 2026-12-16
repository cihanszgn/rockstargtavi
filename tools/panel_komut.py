"""İçerik panelinin yayın akışına bıraktığı iki dosyayı işler (ağsız; model çağırmaz).

* ``sosyal/kuyruk-ozel.json``: Cio'nun panelden yaptığı sıra düzeltmeleri. Öğe kimliğine göre:
  ``iptal`` (kuyruktan çıkar), ``ertele_kadar`` (o zamana dek bekler), ``oncelik`` (öne al / sona at),
  ``metin`` (dil başına başlık/özet düzeltmesi). ``sosyal_kuyruk.adaylar`` sonunda uygulanır.
* ``sosyal/panel-komut-kuyruk.json``: "Şimdi paylaş" ve Komixi "Paylaş/Zamanla" komutları (yalnız eklenir). Her komut bir kez işlenir;
  sonuç ``sosyal/panel-komut-sonuc.json`` defterine yazılır. Defterde kaydı olan komut bir daha işlenmez,
  süresi dolmuş komut paylaşılmaz (``suresi_doldu`` yazılır). İki tur aynı anda çalışırsa kilit dosyası
  yalnız birinin işlemesine izin verir (GitHub'da ayrıca ``sosyal-paylasim`` eşzamanlılık grubu var).
"""
from __future__ import annotations

import copy
import klip_kilit
import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

OZEL_AD = "kuyruk-ozel.json"
KOMUT_AD = "panel-komut-kuyruk.json"
SONUC_AD = "panel-komut-sonuc.json"
KILIT_AD = ".panel-komut.kilit"
KILIT_BAYAT = timedelta(minutes=45)
SONUC_SAKLAMA = timedelta(days=14)
HEX32 = re.compile(r"^[0-9a-f]{32}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
KESIT_KANALLARI = {"ctrl-agame": ("youtube", "instagram"), "komixi": ("youtube",)}
# Panelin hedef adı -> (platform, biçim); sosyal_yayinla.HEDEFLER ile aynı.
HEDEF = {"x": ("x", "gorsel"), "reddit": ("reddit", "gorsel"), "instagram": ("instagram", "gorsel"),
         "instagram_reel": ("instagram", "reel"), "youtube": ("youtube", "short")}
DILLER = ("tr", "en", "fr", "es", "de", "nl", "zh")


def zaman(s) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _oku(yol: Path, varsayilan):
    try:
        b = json.loads(yol.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return varsayilan
    return b if isinstance(b, type(varsayilan)) else varsayilan


def _yaz(yol: Path, veri) -> None:
    gecici = yol.with_name(yol.name + ".yaziliyor")
    gecici.write_text(json.dumps(veri, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    os.replace(gecici, yol)


# ------------------------------------------------------------------ sıra düzeltmeleri
def ozel_oku(sosyal: Path) -> dict:
    og = _oku(Path(sosyal) / OZEL_AD, {}).get("ogeler")
    return og if isinstance(og, dict) else {}


def _tam(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and -1000 <= v <= 1000 else None


def ozel_uygula(adaylar: list, ogeler: dict, simdi: datetime) -> list:
    """Panel düzeltmelerini aday listesine uygular. Girdi listesi ve öğeleri değişmez (gerekirse kopya alınır).
    Bozuk düzeltme sessizce yok sayılır: panel dosyası yayını hiçbir zaman durduramaz."""
    if not ogeler:
        return adaylar
    sonuc = []
    for x in adaylar:
        o = ogeler.get(x.get("id"))
        if not isinstance(o, dict):
            sonuc.append(x)
            continue
        if o.get("iptal") is True:
            continue
        ek = zaman(o.get("ertele_kadar"))
        if ek and ek > simdi:
            continue
        oncelik = _tam(o.get("oncelik"))
        metin = o.get("metin") if isinstance(o.get("metin"), dict) else {}
        if not oncelik and not metin:
            sonuc.append(x)
            continue
        x = copy.deepcopy(x)
        if oncelik:
            x["panel_oncelik"] = oncelik
        for dil, d in metin.items():
            t = (x.get("diller") or {}).get(dil)
            if not isinstance(t, dict) or not isinstance(d, dict):
                continue
            if isinstance(d.get("baslik"), str) and d["baslik"].strip():
                t["baslik"] = d["baslik"].strip()
            if isinstance(d.get("ozet"), str) and d["ozet"].strip():
                # Açıklamalar özet + metinden cümle ekler; düzeltilmiş özetin yanına eski metin karışmasın.
                t["ozet"] = t["metin"] = d["ozet"].strip()
            x["panel_metin"] = True
        sonuc.append(x)
    # Kararlı sıralama: öne alınan başa, sona atılan sona; diğerlerinin kendi sırası korunur.
    return sorted(sonuc, key=lambda a: -(a.get("panel_oncelik") or 0))


def panel_onceligi(x: dict) -> int:
    return _tam(x.get("panel_oncelik")) or 0


# ------------------------------------------------------------------ "Şimdi paylaş" komutları
KOMIXI_KIPLERI = ("paylas", "zamanla", "simdi")


def iptal_gecerli(k) -> bool:
    """Panelin "Paylaşımı iptal et" komutu (komixi_iptal): hedef = iptal edilen komixi_paylas komutunun kimliği."""
    return (isinstance(k, dict) and k.get("tur") == "komixi_iptal" and isinstance(k.get("id"), str)
            and bool(HEX32.match(k["id"])) and isinstance(k.get("hedef"), str) and bool(HEX32.match(k["hedef"]))
            and k["hedef"] != k["id"] and isinstance(k.get("oge"), str) and k.get("ad") == "youtube"
            and k.get("dil") == "tr" and "kip" not in k and zaman(k.get("son")) is not None)


def iptal_hedefleri(komutlar) -> set[str]:
    return {k["hedef"] for k in (komutlar if isinstance(komutlar, list) else []) if iptal_gecerli(k)}


def uzak_iptal_hedefleri(kok: Path, kos=subprocess.run) -> set[str] | None:
    """Yüklemeden hemen önce: depodaki (origin/main) güncel kuyrukta iptal edilen komutlar. Tur başında okunan kuyruk
    eskimiş olabilir; panel bu arada iptal ettiyse yükleme yapılmasın. Okunamazsa None (çağıran tahmin etmez)."""
    try:
        r = kos(["git", "fetch", "-q", "origin", "main"], cwd=str(kok), capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return None
        r = kos(["git", "show", "FETCH_HEAD:sosyal/" + KOMUT_AD], cwd=str(kok), capture_output=True, text=True,
                encoding="utf-8", timeout=30)
        if r.returncode != 0:
            return None
        return iptal_hedefleri(json.loads(r.stdout).get("komutlar"))
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None


def komut_gecerli(k) -> bool:
    if iptal_gecerli(k):
        return True
    if not (isinstance(k, dict) and isinstance(k.get("id"), str) and bool(HEX32.match(k["id"]))
            and k.get("tur") in ("simdi_paylas", "komixi_paylas", "kesit_paylas") and isinstance(k.get("oge"), str)
            and k.get("dil") in DILLER and k.get("ad") in HEDEF and zaman(k.get("son")) is not None):
        return False
    if k["tur"] == "komixi_paylas":
        # Komixi yalnız YouTube Shorts (Cio, 2026-12-15); zamanlanan komutun saati okunabilmeli.
        return (k["ad"] == "youtube" and k["dil"] == "tr" and k.get("kip") in KOMIXI_KIPLERI
                and (k["kip"] != "zamanla" or zaman(k.get("zaman")) is not None))
    if k["tur"] == "kesit_paylas":
        # Panelden yüklenen kesit: Komixi yalnız YouTube Shorts; ctrl-agame YouTube Shorts ve/veya Instagram Reels.
        pl = k.get("platformlar")
        izinli = KESIT_KANALLARI.get(k.get("kanal"))
        return (izinli is not None and isinstance(pl, list) and bool(pl) and len(set(pl)) == len(pl)
                and all(p in izinli for p in pl) and k["dil"] == "tr"
                and k["ad"] == ("youtube" if "youtube" in pl else "instagram_reel")
                and k.get("kip") in KOMIXI_KIPLERI and isinstance(k.get("metin"), dict)
                and bool(HEX64.match(str(k.get("video_sha256") or "")))
                and (k["kip"] != "zamanla" or zaman(k.get("zaman")) is not None))
    return True


def komut_vakti_geldi(k: dict, simdi: datetime) -> bool:
    """Zamanlanmış Komixi komutu saatinden önce işlenmez (deftere de yazılmaz; sonraki turda yeniden bakılır)."""
    return not (k.get("tur") in ("komixi_paylas", "kesit_paylas") and k.get("kip") == "zamanla"
                and zaman(k.get("zaman")) > simdi)


def sonuclari_oku(sosyal: Path) -> dict:
    b = _oku(Path(sosyal) / SONUC_AD, {})
    s = b.get("sonuclar")
    return s if isinstance(s, dict) else {}


def _sonuc_yaz(sosyal: Path, sonuclar: dict, simdi: datetime) -> None:
    esik = simdi - SONUC_SAKLAMA
    tut = {k: v for k, v in sonuclar.items() if (zaman(v.get("zaman")) or simdi) >= esik}
    _yaz(Path(sosyal) / SONUC_AD, {"surum": 1, "_aciklama": "Panel komutlarının sonucu (yayın akışı yazar, panel okur).",
                                    "sonuclar": dict(sorted(tut.items(), key=lambda kv: kv[1].get("zaman", "")))})


class Kilit:
    """Komut kuyruğu da kliplerle aynı, süreç ölünce bırakılan kilidi kullanır."""

    def __init__(self, yol: Path):
        self.yol = Path(yol)
        self.alindi = False
        self._kilit = klip_kilit.Kilit(self.yol.parent, 'panel komutları',
                                     KILIT_BAYAT.total_seconds(), self.yol.name)

    def __enter__(self):
        try:
            self._kilit.al()
            self.alindi = True
        except klip_kilit.KilitDolu:
            pass
        return self

    def __exit__(self, *_):
        self._kilit.birak()
        self.alindi = False


def komutlari_isle(sosyal: Path, simdi: datetime, yurut, *, dry_run: bool, cikti=print) -> list[dict]:
    """Bekleyen komutları sırayla işler. ``yurut(komut) -> (durum, ayrinti)``; durum ``tamam|atlandi|hata|bekle``.
    Her komut için sonuç defterine önce ``isleniyor`` yazılır (çökse bile ikinci kez denenmez), sonra sonucu.
    ``bekle`` (sessiz saat / günlük sınır yüzünden bu tur gitmedi) defterden silinir: süresi dolana dek sonraki
    turlarda yeniden denenir. Çift yüklemeyi asıl önleyen gönderi defteridir (``niyet`` çağrıdan önce yazılır).
    Deneme (dry_run) hiçbir dosyaya yazmaz. -> işlenen komutların sonuç kayıtları"""
    sosyal = Path(sosyal)
    komutlar = _oku(sosyal / KOMUT_AD, {}).get("komutlar")
    if not isinstance(komutlar, list) or not komutlar:
        return []
    islenen = []
    with Kilit(sosyal / KILIT_AD) as kilit:
        if not kilit.alindi:
            cikti("Panel komutları: başka bir tur işliyor, bu tur atlıyor.")
            return []
        sonuclar = sonuclari_oku(sosyal)
        iptaller = iptal_hedefleri(komutlar)
        for k in komutlar:
            if not komut_gecerli(k):
                cikti("Panel komutu bozuk, atlandı.")
                continue
            if k["id"] in sonuclar or k["tur"] == "komixi_iptal":
                continue  # daha önce işlendi (aynı komut ikinci kez etki etmez); iptal komutları en sonda
            kayit = {"oge": k["oge"], "dil": k["dil"], "ad": k["ad"], "kim": str(k.get("kim", ""))[:60]}
            if k["tur"] in ("komixi_paylas", "kesit_paylas") and k["id"] in iptaller:
                kayit.update(durum="iptal", zaman=simdi.isoformat(timespec="seconds"),
                             ayrinti="Panelden iptal edildi; klip paylaşılmadı.")
                cikti(f"Panel komutu {k['id'][:8]}: panelden iptal edildi, paylaşılmadı.")
                islenen.append({"id": k["id"], **kayit})
                if not dry_run:
                    sonuclar[k["id"]] = kayit
                    _sonuc_yaz(sosyal, sonuclar, simdi)
                continue
            if not komut_vakti_geldi(k, simdi):
                cikti(f"Panel komutu {k['id'][:8]}: zamanlanmış, saati gelmedi.")
                continue
            if zaman(k["son"]) < simdi:
                kayit.update(durum="suresi_doldu", zaman=simdi.isoformat(timespec="seconds"),
                             ayrinti="Komutun süresi dolmuş; paylaşılmadı.")
                cikti(f"Panel komutu {k['id'][:8]}: süresi dolmuş, paylaşılmadı.")
            else:
                if not dry_run:
                    sonuclar[k["id"]] = {**kayit, "durum": "isleniyor", "zaman": simdi.isoformat(timespec="seconds")}
                    _sonuc_yaz(sosyal, sonuclar, simdi)
                try:
                    durum, ayrinti = yurut(k)
                except Exception as h:  # noqa: BLE001 — komut hatası normal turu düşürmez; sonuç deftere yazılır
                    durum, ayrinti = "hata", f"{type(h).__name__}: {str(h)[:300]}"
                kayit.update(durum=durum, zaman=simdi.isoformat(timespec="seconds"), ayrinti=str(ayrinti)[:500])
                cikti(f"Panel komutu {k['id'][:8]} ({k['ad']}/{k['dil']} {k['oge']}): {durum} — {ayrinti}")
                if durum == "bekle":
                    if not dry_run:
                        sonuclar.pop(k["id"], None)
                        _sonuc_yaz(sosyal, sonuclar, simdi)
                    islenen.append({"id": k["id"], **kayit})
                    continue
            islenen.append({"id": k["id"], **kayit})
            if not dry_run:
                sonuclar[k["id"]] = kayit
                _sonuc_yaz(sosyal, sonuclar, simdi)
        for k in komutlar:
            if not iptal_gecerli(k) or k["id"] in sonuclar:
                continue
            hedef = (sonuclar.get(k["hedef"]) or {}).get("durum")
            if hedef == "tamam":
                durum, ayrinti = "atlandi", "İptal geç kaldı: klip zaten paylaşılmıştı."
            elif hedef in ("atlandi", "hata", "suresi_doldu", "isleniyor"):
                durum, ayrinti = "atlandi", "Paylaşım zaten paylaşılmadan sonuçlanmıştı; iptale gerek kalmadı."
            else:
                durum, ayrinti = "tamam", "Paylaşım iptal edildi; klip gönderilmedi."
            kayit = {"oge": k["oge"], "dil": k["dil"], "ad": k["ad"], "kim": str(k.get("kim", ""))[:60],
                     "hedef": k["hedef"], "durum": durum, "zaman": simdi.isoformat(timespec="seconds"), "ayrinti": ayrinti}
            cikti(f"Panel iptal komutu {k['id'][:8]}: {durum} — {ayrinti}")
            islenen.append({"id": k["id"], **kayit})
            if not dry_run:
                sonuclar[k["id"]] = kayit
                _sonuc_yaz(sosyal, sonuclar, simdi)
    return islenen


def paylas_ayari(ayar: dict, dil: str, ad: str) -> dict:
    """"Şimdi paylaş" için ayar kopyası: yalnız hedef dil/platform açık; saat pencereleri ve aralık kuralları
    gevşetilir, GÜNLÜK SINIRLAR KORUNUR (hesap güvenliği). Klip hesabı bu turda hiç çalışmaz."""
    a = copy.deepcopy(ayar)
    for d, h in (a.get("hesaplar") or {}).items():
        if isinstance(h, dict):
            for p in HEDEF:
                if p in h:
                    h[p] = bool(h[p]) and d == dil and p == ad
    for alan in ("instagram_en_az_ara_saat", "video_en_az_ara_saat", "ayni_konu_ara_saat",
                 "ayni_oyun_ara_saat", "ayni_oyun_ara_saat_ana_konu"):
        if alan in a:
            a[alan] = 0
    a.pop("video_sessiz_saat_utc", None)
    a["tercih_saat"] = {}
    a["haber_disi_gunluk_en_fazla"] = {}
    a["ana_dil_en_az"] = {}
    k = dict(a.get("klip") or {})
    k.update(youtube=False, instagram=False, otomatik_gizli=False)
    a["klip"] = k
    t = dict(a.get("turler") or {})
    t.update(klip=False, derleme=False)
    a["turler"] = t
    return a
