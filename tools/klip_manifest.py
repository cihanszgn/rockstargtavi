"""neon-astra v4 adım 8 — `klipler.json` yazıcısı ve uzak yayın (TASARIM-v4 §3.8, §4.6; X1–X3, M9 yükleme satırları).

Büyük modda manifestin TEK yazma yolu burasıdır: her yazım dosya kilidi altında, taze ve katı bir okumanın üstüne yapılır
ve üst düzey `rev` sayacını bir artırır. Bozuk dosya hata verir; asla boş manifest sayılmaz, asla ezilmez.

  oku / guncelle / tam_yaz / baglanti_yaz / sahipsiz_yaz   manifest (X1)
  geri_bagla                                               zorlamasız itme; reddedilirse çek, yeniden uygula (en çok 3)
  hazirla -> uzaga_yayinla -> yayinda_yaz  (= yayinla)     yükleme dosyaları yalnız anlık görüntüden türer (M9), uzak ad
                                                           içerik özetiyle sabittir (X3), `yayinda` son anda taze kayda
                                                           karşı yeniden doğrulanarak yazılır (X2)

Uzak sunucu (`uzak`) ve git deposu (`depo`) dışarıdan verilir; bu modül ağa, ssh'a ya da git'e kendisi gitmez.
"""
from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import os
import pathlib
import re
import secrets
import shlex
import shutil
import subprocess
from typing import NamedTuple

import bm_depo
import bm_sonuc as bs
import klip_kanit_oku as ko

BEKLE_SN = 10.0
ITME_DENEME = 3
UZANTI = {"mp4_1080": "mp4", "mp4_720": "mp4", "mp4_540": "mp4", "kapak": "jpg"}
DONUSUM_SURUMU = 1
_AD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


class ManifestDegisti(Exception):
    """Tam-dosya yazıcısının elindeki kopya bayat: diskteki `rev` ilerlemiş. Hiçbir şey yazılmadı."""


class Hazirlik(NamedTuple):
    dizin: pathlib.Path
    dosyalar: dict            # rol -> (uzak ad, sha256)
    kenarlar: tuple = ()      # M9: türetilmiş her dosyanın anlık görüntüye bağı


# ------------------------------------------------------------------------------------------------ manifest (X1)
def _coz(ham: bytes) -> dict:
    try:
        return ko.manifest_coz(ham)     # tek çözücü saf okuyucudadır; yazıcı tarafı depo hatasına çevirir
    except ko.ManifestBozuk as h:
        raise bm_depo.DepoBozuk(str(h)) from None


def oku(yol) -> dict:
    """Katı okuma: dosya yoksa boş manifest (rev 0); okunamıyor, bozuk ya da şeması yanlışsa `DepoBozuk`."""
    try:
        ham = pathlib.Path(yol).read_bytes()
    except FileNotFoundError:
        import klip_sosyal
        return klip_sosyal.bos_manifest()
    except OSError as h:
        raise bm_depo.DepoBozuk(f"klipler.json okunamadı: {h}") from None
    return _coz(ham)


def _yaz(yol: pathlib.Path, manifest: dict) -> None:
    """Bugünkü dosya biçimiyle (klip_sosyal.e_json) atomik yazım. Yalnız kilit altında çağrılır."""
    veri = (json.dumps(manifest, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")
    yol.parent.mkdir(parents=True, exist_ok=True)
    gecici = yol.with_name(f"{yol.name}.{os.getpid()}-{secrets.token_hex(4)}.tmp")
    try:
        with open(gecici, "wb") as f:
            f.write(veri)
            f.flush()
            os.fsync(f.fileno())
        bm_depo.degistir(gecici, yol)   # B08: eşzamanlı okuyucuya karşı sınırlı tekrar
    except BaseException:
        try:
            os.unlink(gecici)
        except OSError:
            pass
        raise


def _kilit(yol, bekle_sn=None):
    return bm_depo.kilit(bm_depo.kilit_yolu(yol), BEKLE_SN if bekle_sn is None else bekle_sn)


def guncelle(oge_id, fn, *, yol, bekle_sn=None, ayrinti=False):
    """Kilit altında taze kaydı `fn(kopya | None) -> (yeni | None, sonuç)` ile değiştirir; `yeni` None ise yazılmaz.
    `ayrinti`: (sonuç, okunan rev, yazıldı mı, kayıt) döner; hepsi kilit içinden (B03)."""
    yol = pathlib.Path(yol)
    with _kilit(yol, bekle_sn):
        m = oku(yol)
        okunan = m.get("rev", 0)
        yeni, sonuc = fn(copy.deepcopy(m["ogeler"].get(oge_id)))
        if yeni is not None:
            m["ogeler"][oge_id] = yeni
            m["rev"] = okunan + 1
            _yaz(yol, m)
    return (sonuc, okunan, yeni is not None, copy.deepcopy(m["ogeler"].get(oge_id))) if ayrinti else sonuc


def tam_yaz(manifest: dict, yol) -> None:
    """Tam-dosya yazımı: yalnız çağıranın okuduğu `rev` hâlâ diskteki `rev` ise. Değilse `ManifestDegisti`."""
    yol = pathlib.Path(yol)
    with _kilit(yol):
        disk = oku(yol)
        if disk.get("rev", 0) != manifest.get("rev", 0):
            raise ManifestDegisti(f"klipler.json rev {disk.get('rev', 0)}; elde {manifest.get('rev', 0)}")
        yeni = {**manifest, "rev": disk.get("rev", 0) + 1}
        _coz(json.dumps(yeni, ensure_ascii=False).encode("utf-8"))   # şeması bozuk manifest yazdırmaz
        _yaz(yol, yeni)
        manifest["rev"] = yeni["rev"]


def _guvenli(oge_id, fn, yol) -> bool:
    try:
        return guncelle(oge_id, fn, yol=yol) is True
    except (bm_depo.DepoBozuk, bm_depo.DepoYok, bm_depo.KilitAlinamadi, OSError):
        return False


def baglanti_yaz(yol, oge_id, alan, url, niyet=None) -> bool:
    """Tek kaydın youtube/instagram bağlantısı. Kayıt yok, dosya bozuk ya da kilit alınamadıysa False; hiçbir şey yazılmaz.
    `niyet` verilirse (B07) kaydın o anki gönderim kimliği aynı kilit içinde ona eşit olmalı; bağlantı nesliyle etiketlenir."""
    return _bagla(yol, oge_id, alan, url, niyet) is True


def _bagla(yol, oge_id, alan, url, niyet, *, yalniz_bos=False):
    """`yalniz_bos`: niyetsiz (nesil etiketi olmayan) bağlantı başka bir bağlantının üstüne yazılmaz, "dolu" döner."""
    if alan not in ("youtube", "instagram") or not str(url).startswith("https://") or not pathlib.Path(yol).exists():
        return False

    def fn(oge):
        if not isinstance(oge, dict):
            return None, False
        if niyet is not None and ko.niyet_kimligi(oge) != niyet:
            return None, "nesil_degisti"
        if niyet is not None and (oge.get("otomatik_red") is True
                or (oge.get("platformlar") or {}).get(alan) is False
                or (oge.get("onay") or {}).get("muhur") != ko.onay_muhru(oge)):
            return None, "nesil_degisti"
        if oge.get(alan) == url:
            return None, True
        if niyet is None and yalniz_bos and oge.get(alan):
            return None, "dolu"
        if niyet is not None:
            b = oge["buyuk"] if isinstance(oge.get("buyuk"), dict) else {}
            eski = [{"alan": alan, "url": oge[alan], "nesil": b.get("baglanti_nesil")}] if oge.get(alan) else []
            oge["buyuk"] = {**b, "baglanti_nesil": niyet["onay_nesil"],
                            **({"eski_baglanti": list(b.get("eski_baglanti") or []) + eski} if eski else {})}
        oge[alan] = url
        return oge, True
    try:
        return guncelle(oge_id, fn, yol=yol)
    except (bm_depo.DepoBozuk, bm_depo.DepoYok, bm_depo.KilitAlinamadi, OSError):
        return False


def sahipsiz_yaz(yol, oge_id, kayit) -> bool:
    """Hiçbir onaya bağlanamayan yüklenmiş videoyu kaydın `buyuk.sahipsiz_video` listesine ekler (adres başına bir kez)."""
    if not pathlib.Path(yol).exists():
        return False

    def fn(oge):
        if not isinstance(oge, dict):
            return None, False
        b = oge["buyuk"] if isinstance(oge.get("buyuk"), dict) else {}
        liste = list(b["sahipsiz_video"]) if isinstance(b.get("sahipsiz_video"), list) else []
        if any(isinstance(s, dict) and s.get("url") == kayit.get("url") for s in liste):
            return None, True
        oge["buyuk"] = {**b, "sahipsiz_video": liste + [dict(kayit)]}
        return oge, True
    return _guvenli(oge_id, fn, yol)


def geri_bagla(yol, oge_id, alan, url, depo, *, niyet, deneme=ITME_DENEME) -> bs.Sonuc:
    """Bağlantıyı yazar ve zorlamasız iter; itme reddedilirse çeker, taze dosyaya yeniden uygular. En çok `deneme` kez.
    `niyet` her tazelemeden sonra kilit içinde yeniden karşılaştırılır (B07)."""
    for _ in range(deneme):
        r = _bagla(yol, oge_id, alan, url, niyet)
        if r is not True:
            return bs.Sonuc.gecici(r if r == "nesil_degisti" else "baglanti_yazilamadi")
        if depo.it():
            return bs.Sonuc.tamam(True)
        depo.cek()
    return bs.Sonuc.gecici("itme_reddedildi")


# ------------------------------------------------------------------------------------------ hazırlık (M9, X3)
def _ozet(yol) -> str:
    h = hashlib.sha256()
    with open(yol, "rb") as f:
        for p in iter(lambda: f.read(1 << 20), b""):
            h.update(p)
    return h.hexdigest()


def uzak_ad(oge_id, rol, sha) -> str:
    return f"{oge_id}-{rol}-{sha[:32]}.{UZANTI[rol]}"


def _temizle(dizin) -> None:
    shutil.rmtree(dizin, ignore_errors=True)


def hazirla(oge_id, anlik, ff, *, kok) -> Hazirlik:
    """Dört yükleme dosyasını yalnız anlık görüntüden üretir. 1080 = anlık baytları; diğerleri `ff(rol, kaynak, hedef)`.

    Her dosya yazıldıktan SONRA özetlenir; dönüştürücü 1080 kaynağını bozduysa `bm_anlik.AnlikBozuldu`.
    """
    import bm_anlik

    if not _AD.match(str(oge_id)):
        raise ValueError(f"geçersiz kayıt kimliği: {oge_id!r}")
    kok = pathlib.Path(kok)
    kok.mkdir(parents=True, exist_ok=True)
    dizin = kok / f"{oge_id}-{anlik.sha256[:12]}-{os.getpid()}-{secrets.token_hex(4)}"
    dizin.mkdir()
    try:
        kaynak = dizin / "kaynak.mp4"
        bm_anlik.cikar(anlik, kaynak)
        dosyalar, kenarlar = {}, []
        for rol in ko.DOSYA_ROLLERI[1:]:
            hedef = dizin / f"{rol}.tmp.{UZANTI[rol]}"  # ffmpeg picks the container from the suffix
            ff(rol, kaynak, hedef)
            sha = _ozet(hedef)
            dosyalar[rol] = (uzak_ad(oge_id, rol, sha), sha)
            os.replace(hedef, dizin / dosyalar[rol][0])
            kenarlar.append({"tur": rol, "sha256": sha, "ebeveyn_sha256": anlik.sha256, "donusum": "yukleme_" + rol,
                             "donusum_surumu": DONUSUM_SURUMU})
        if _ozet(kaynak) != anlik.sha256:
            raise bm_anlik.AnlikBozuldu(anlik.sha256)
        dosyalar["mp4_1080"] = (uzak_ad(oge_id, "mp4_1080", anlik.sha256), anlik.sha256)
        os.replace(kaynak, dizin / dosyalar["mp4_1080"][0])
    except BaseException:
        _temizle(dizin)
        raise
    return Hazirlik(dizin, {r: dosyalar[r] for r in ko.DOSYA_ROLLERI}, tuple(kenarlar))


def uzaga_yayinla(hazirlik: Hazirlik, uzak) -> bs.Sonuc:
    """Her dosyayı içerik özetli son adına yayınlar. Dolu ad asla ezilmez: özeti eşitse yeniden kullanılır.

    `uzak`: ozet(ad) -> sha256 | None, gonder(yerel, gecici_ad), bagla(gecici_ad, ad) -> bool (ad varsa False), sil(ad).
    """
    sonuc = {}
    for rol in ko.DOSYA_ROLLERI:
        ad, sha = hazirlik.dosyalar[rol]
        yerel = hazirlik.dizin / ad
        try:
            if _ozet(yerel) != sha:
                return bs.Sonuc.gecici("yerel_degisti")
            var = uzak.ozet(ad)
            if var is not None:
                if var != sha:
                    return bs.Sonuc.gecici("uzak_ad_dolu")
                sonuc[ad] = sha
                continue
            gecici = f"{ad}.yukleniyor-{secrets.token_hex(4)}"
            try:
                uzak.gonder(yerel, gecici)
                if uzak.ozet(gecici) != sha:
                    return bs.Sonuc.gecici("uzak_ozet")
                if not uzak.bagla(gecici, ad) and uzak.ozet(ad) != sha:
                    return bs.Sonuc.gecici("uzak_ad_dolu")
            finally:
                uzak.sil(gecici)
        except OSError:
            return bs.Sonuc.gecici("aktarim")
        sonuc[ad] = sha
    return bs.Sonuc.tamam(sonuc)


# ----------------------------------------------------------------------------------------------- tamamlama (X2)
def yayinda_yaz(oge_id, anlik, canli, hazirlik: Hazirlik, bas, *, yol, sure, ayar_oku=None, simdi=None, zaman=None) -> bs.Sonuc:
    """`yayinda` kaydını TAZE kayda yazar; yalnız başlangıçtaki onay hâlâ aynı onaysa. Aksi halde hiçbir şey yazılmaz."""
    import bm_anlik
    import klip_sosyal

    ayar_oku = ayar_oku or klip_sosyal.buyuk_ayar
    simdi = klip_sosyal.buyuk_simdi() if simdi is None else simdi
    zaman = zaman or klip_sosyal.simdi_iso()
    bas_onay = bas.get("onay") if isinstance(bas, dict) and isinstance(bas.get("onay"), dict) else {}

    def fn(oge):
        o = oge
        onay = o.get("onay") if isinstance(o, dict) else None
        if not isinstance(o, dict) or o.get("otomatik_red") or not isinstance(onay, dict):
            return None, "geri_cekildi"
        if onay.get("nesil") != bas_onay.get("nesil") or onay.get("muhur") != ko.onay_muhru(o):
            return None, "onay_degisti"
        esit = bm_anlik.canli_esit(anlik, canli)
        if esit.durum is not bs.Durum.TAMAM or esit.deger is not True:
            return None, "canli_degisti"
        ayar = ayar_oku()
        if ayar is None or not ko.buyuk_mod(ayar):
            return None, "anahtar"
        adlar = {r: hazirlik.dosyalar[r][0] for r in ko.DOSYA_ROLLERI}
        o["yayinda"] = {"zaman": zaman, "yuklenen_ozet": onay.get("ozet"), "sure": sure, "video_sha256": anlik.sha256, **adlar,
                        "medya_sha256": anlik.sha256, "onay_nesil": onay.get("nesil"), "hesap": ko.HESAP,
                        "boyut": anlik.boyut, "dosyalar": {a: s for a, s in hazirlik.dosyalar.values()}}
        karar = ko.yayin_gecerli(o, ayar, simdi)
        return (o, "") if karar.gecerli else (None, karar.neden)

    try:
        neden = guncelle(oge_id, fn, yol=yol)
    except bm_depo.KilitAlinamadi:
        neden = "kilit"
    return bs.Sonuc.tamam(None) if neden == "" else bs.Sonuc.gecici(neden)


def yayinla(oge_id, anlik, canli, ff, uzak, *, yol, kok, sure, ayar_oku=None, simdi=None, zaman=None) -> bs.Sonuc:
    """Hazırla -> uzağa yayınla -> taze kayda karşı doğrulayıp `yayinda` yaz. Reddedilirse uzakta kalan adlar listelenir."""
    bas = oku(yol)["ogeler"].get(oge_id)
    h = hazirla(oge_id, anlik, ff, kok=kok)
    try:
        s = uzaga_yayinla(h, uzak)
        if s.durum is not bs.Durum.TAMAM:
            return s
        y = yayinda_yaz(oge_id, anlik, canli, h, bas, yol=yol, sure=sure, ayar_oku=ayar_oku, simdi=simdi, zaman=zaman)
        if y.durum is not bs.Durum.TAMAM:
            return dataclasses.replace(y, deger={"sahipsiz_dosyalar": sorted(s.deger)})
        return y
    finally:
        _temizle(h.dizin)


class SshUzak:
    """Medya sunucusu yetenekleri (§3.6): içerik özeti, geçici ada gönderim, ezmeyen bağlama, geçiciyi silme.
    `hedef`: `sunucu:/dizin/`. Adlar yalnız hattın ürettiği biçimde kabul edilir; `ln` asla `-f` almaz."""
    _AD = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")

    def __init__(self, hedef, calistir=None):
        self.hedef = hedef
        self.sunucu, _, self.dizin = hedef.partition(":")
        self.calistir = calistir or subprocess.run

    def _yol(self, ad):
        if not self._AD.fullmatch(ad) or ".." in ad:
            raise ValueError(f"geçersiz uzak ad: {ad!r}")
        return shlex.quote(self.dizin + ad)

    def _ssh(self, komut):
        return self.calistir(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15", self.sunucu, komut],
                             capture_output=True, text=True, timeout=300)

    def ozet(self, ad):
        k = self._ssh(f"sha256sum -- {self._yol(ad)}")
        return (k.stdout or "").split()[0] if k.returncode == 0 and (k.stdout or "").split() else None

    def gonder(self, yerel, ad):
        self._yol(ad)
        k = self.calistir(["scp", "-q", "-B", "--", str(yerel), self.hedef + ad], capture_output=True, text=True, timeout=3600)
        if k.returncode != 0:
            raise OSError(f"scp başarısız: {(k.stderr or '').strip()[:200]}")

    def bagla(self, gecici, ad):
        return self._ssh(f"ln -- {self._yol(gecici)} {self._yol(ad)}").returncode == 0

    def sil(self, ad):
        self._ssh(f"rm -f -- {self._yol(ad)}")
