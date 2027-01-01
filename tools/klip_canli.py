"""Canlı klip turu (zamanlanmış görev `Komixi Canli Klip`: yarım saatte bir). O an Kick'te CANLI olan her etkin yayıncı için
`yayin_klip.py canli` çalıştırır; canlı turun kaçırdığını biten yayından 3 saatlik tur (`klip_otomatik.py`) alır.

Canlı yayın yoksa kilit almadan çıkar. Canlı önce gelir (Cio, 2026-12-27): 3 saatlik tur sürüyorsa ondan sıra istenir, tur
bir sonraki güvenli noktasında (döküm parçası, klip kesimi arası) durur, canlı yayıncı bitince kaldığı yerden sürer
(klip_kilit.CanliIstegi / DevirNoktasi). Panel kesiti ikisinden de öncedir. En çok BEKLEME_SN beklenir; olmazsa bu tur atlanır
ve sohbet sonraki turda kaldığı yerden sürer. Kilit ya da izin yayıncı başına alınır ve en çok AZAMI_SN tutulur. Klip çıktıysa
(büyük modda) tur sonunda 3 saatlik turla aynı gizli yükleme adımı çalışır; o sırada 3 saatlik tur sürüyorsa yüklemeyi o yapar.
Herkese açık paylaşım yapmaz.
`--kuru`: yalnız o an canlı olan yayıncılar loga yazılır; kilit, model, kesim, yükleme ve bildirim yok.
Log: aynı klasörde ayrı dosya, gunluk\\canli-YYYY-MM-DD.log (iki süreç aynı dosyaya yazmasın)."""
from __future__ import annotations

import argparse
import contextlib
import json
import pathlib
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import klip_gozetim  # noqa: E402
import klip_kilit as kk  # noqa: E402
import klip_otomatik as ko  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import klip_yayin  # noqa: E402
import uyanik_tut  # noqa: E402
import yayin_klip as yk  # noqa: E402

SIRA_ADI = "klip-canli-sira.json"
BEKLEME_SN = 30 * 60         # süren iş bu sürede yol vermezse (tek uzun kesim, panel kesiti) tur atlanır
YOKLAMA_SN = 2.0             # verilen izin klip_kilit.DEVIR_BASLA_SN (10 sn) içinde kullanılmalı
AZAMI_SN = 20 * 60           # bir yayıncının kilidi tutabileceği en uzun süre
EN_COK_KLIP = "2"            # yayıncı başına, tur başına
SOHBET_BUTCESI_SN = "480"    # ölçüm (2026-12): 1 dk indirme ≈ 7,5 dk sohbet; yarım saatlik aralığı iki kat hızla kapatır


def komut(ad: str) -> list[str]:
    return [sys.executable, str(ko.KOK / "tools" / "yayin_klip.py"), "--ayar", str(ko.AYAR), "--dizin", str(ko.CALISMA),
            "canli", "--kanal", ad, "--konusma", "--en-cok", EN_COK_KLIP, "--sohbet-butcesi-sn", SOHBET_BUTCESI_SN]


def yayinci_turu(ad: str, log: ko.Gunluk) -> tuple[int, bool]:
    """(yeni klip sayısı, hata var mı). Rapor JSON'u döküm içerir; günlüğe yalnız özeti yazılır."""
    with tempfile.TemporaryFile() as f:
        hata = ko.yayinci_calistir(ad, log, komut(ad), AZAMI_SN, f) < 0
        f.seek(0)
        ham = f.read().decode("utf-8", "replace")
    try:
        rapor = [s for s in json.loads(ham) if isinstance(s, dict)]
    except (ValueError, TypeError):
        return 0, hata
    yeni = 0
    for s in rapor:
        n = sum(1 for k in s.get("klipler") or [] if k.get("dosya"))
        yeni += n
        satir = f"{ad}: {s.get('durum')}"
        if s.get("en_erken_sifirlama"):
            satir += f" (en erken {s['en_erken_sifirlama']})"
        satir += f", {n} yeni klip"
        if s.get("video_sn"):
            satir += f", yayın {s['video_sn'] // 60} dk, sohbet {s.get('sohbet_hazir_sn', 0) // 60} dk"
        if s.get("hata"):
            satir += f", {str(s['hata'])[:200]}"
        hata = hata or s.get("durum") == "hata"
        log.yaz(satir)
    return yeni, hata


@contextlib.contextmanager
def sirayi_al(log: ko.Gunluk):
    """Genel kilit boşsa alınır; süren 3 saatlik tur varsa güvenli noktasında durması istenir. Süre dolarsa KilitDolu."""
    kilit = kk.Kilit(ko.CALISMA, "canlı klip turu", devreder=True, canliya_yol=False)
    istek = kk.CanliIstegi(ko.CALISMA, "canlı klip turu")
    bitis, bildirildi = time.monotonic() + BEKLEME_SN, False
    try:
        while True:
            try:
                kilit.al()
                break
            except kk.KilitDolu as e:
                if istek.iste() and istek.izin():
                    log.yaz(f"Süren iş ({e.sahip}) canlı tur için durdu")
                    break
                if time.monotonic() >= bitis:
                    raise
                if not bildirildi:
                    log.yaz(f"Başka iş çalışıyor ({e.sahip}); canlı tur için sıra istendi")
                    bildirildi = True
            time.sleep(YOKLAMA_SN)
        yield
    finally:
        try:
            istek.birak()
        finally:
            kilit.birak()


def _nobet(log: ko.Gunluk) -> None:
    """Değerlendiren (Neon/Claude) değiştiyse Telegram'a bir satır; 3 saatlik turu beklemeden."""
    if ks._buyuk_mod(ks.buyuk_ayar() or {}):
        klip_gozetim.nobet_bildir(calisma=ko.CALISMA, cikti=log.yaz)


def _gozetim(log: ko.Gunluk, yukleme_hatasi: int = 0) -> None:
    """3 saatlik turla aynı sessiz durma alarmı (günde bir; kaydı ortak)."""
    if not ks._buyuk_mod(ks.buyuk_ayar() or {}):
        return
    uygun, kayit = 0, None
    try:
        kayit = klip_yayin.gonderilenler_oku()
        uygun = len(klip_yayin.otomatik_bekleyenler(klip_gozetim._manifest_oku(), kayit))
    except Exception:  # noqa: BLE001 - tur_sonu okunamayan kaydı kendisi bildirir
        pass
    klip_gozetim.tur_sonu(calisma=ko.CALISMA, cikti=log.yaz, satirlar=log.satirlar, bekliyor=uygun, uygun=uygun,
                          kayit=kayit, simdi=time.time(), hata_sayisi=yukleme_hatasi)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="O an canlı olan Kick yayıncılarından klip çıkarır.")
    ap.add_argument("--kuru", action="store_true", help="yalnız canlı yayıncıları loga yazar; üretim, yükleme, bildirim yok")
    kuru = ap.parse_args([] if argv is None else argv).kuru
    log = ko.Gunluk(ko.GUNLUK / f"canli-{time.strftime('%Y-%m-%d')}.log")
    hatali, toplam, yukleme_hatasi = False, 0, 0
    try:
        local_route="hosted"
        if not kuru:
            _nobet(log)
            import komixi_local_origin as local_origin
            try:local_route=local_origin.automatic_route(ks.buyuk_ayar() or {},ko.CALISMA,(klip_yayin.ayar_oku().get("ayar") or {}))
            except (local_origin.LocalHold,OSError,ValueError,RuntimeError):
                log.yaz("Komixi local private storage/sender held before live scan");return 0
            if local_route=="recover":
                ko.gizli_yukle(log,{})
                return 0
        try:
            yayincilar = {y["ad"]: y for y in yk.ayar_yukle(ko.AYAR)["yayincilar"] if y["etkin"] and y["platform"] == "kick"}
        except (OSError, ValueError, KeyError, yk.KlipHatasi) as e:
            log.yaz(f"HATA: yayıncı listesi okunamadı: {e}")
            return 1
        canli = []
        for ad in ko.sirala_doner(list(yayincilar), ko.CALISMA / SIRA_ADI):
            try:
                if yk.canli_vod(yayincilar[ad]):
                    canli.append(ad)
            except (OSError, ValueError, yk.KlipHatasi) as e:
                log.yaz(f"HATA: {ad}: {e}")
                hatali = True
        if kuru:
            log.yaz(f"Kuru deneme: canlı olan: {', '.join(canli) or 'yok'}; üretim, yükleme ve bildirim yapılmadı")
            return int(hatali)
        if not canli:
            log.yaz("Canlı tur: canlı yayın yok")
            return int(hatali)
        log.yaz(f"Canlı tur: {', '.join(canli)}")
        if ks._buyuk_mod(ks.buyuk_ayar() or {}):
            log.yaz(f"Değerlendirme: {ko.kalite_ozeti()}")
        with uyanik_tut.uyanik("Komixi canlı klip turu", gunluk=log.yaz):
            for ad in canli:
                kk.oncelige_yol_ver(ko.CALISMA)      # panelde bekleyen kesit önce
                yeni = 0
                try:
                    with sirayi_al(log):
                        yeni, hata = yayinci_turu(ad, log)
                except kk.KilitDolu as e:
                    log.yaz(f"Canlı tur atlandı: başka iş çalışıyor ({e.sahip}); sonraki turda sürer")
                    break
                except (OSError, ValueError) as e:
                    log.yaz(f"HATA: {ad}: {type(e).__name__}: {e}")
                    hata = True
                hatali = hatali or hata
                ko.sira_yaz(ad, ko.CALISMA / SIRA_ADI)
                if yeni:
                    toplam += yeni
                    ko.panel_hazir_adimi(log)
                if local_route=="scan":
                    try:pending=local_origin.pending_render(ks.buyuk_ayar() or {})
                    except (local_origin.LocalHold,OSError,ValueError,RuntimeError):break
                    if pending is not None:break
                _nobet(log)
            if toplam and ks._buyuk_mod(ks.buyuk_ayar() or {}):
                yukleme_hatasi = int(ko.gizli_yukle(log, {}))
                _nobet(log)
        return int(hatali or bool(yukleme_hatasi))
    finally:
        if not kuru:
            _gozetim(log, yukleme_hatasi)
        log.kapat()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
