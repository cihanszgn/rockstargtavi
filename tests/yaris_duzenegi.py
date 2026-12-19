"""neon-astra v4 §8.3 — yarış / yer değiştirme düzeneği (adım 4 iskeleti; sonraki adımlar kendi sınır satırlarını ekler).

Sahte tüketiciler kendilerine verilen baytların SHA-256'sını okudukları anda kaydeder. Düzenek dosya açılışlarını
(`bm_anlik._ac`) sarar: belirlenen yolun N'inci açılışından hemen önce bir eylem çalışır; böylece üretim koduna
sınama kancası eklenmeden "aşama sınırı"nda canlı dosya ya da depo girdisi değiştirilir.

Kapsam dışı (N2, plan §1.1): doğrulama ile tüketicinin okuması arasında girdiyi değiştirip kapanış doğrulamasından
önce geri koyan, yönetici yetkili yerel saldırgan. Depo girdisi eylemleri bu yüzden yalnız KALICI değişiklik ve
silmedir; "değiştir ve geri koy" satırı bilerek yoktur.
"""
import contextlib
import hashlib
import os
import pathlib
import stat

A = b"A-klibi " * 4096
B = b"B-klibi " * 4096          # A ile aynı uzunlukta, farklı içerik
B_UZUN = B + b"ek"


def ozet(veri: bytes) -> str:
    return hashlib.sha256(veri).hexdigest()


def dosya_ozeti(yol) -> str:
    h = hashlib.sha256()
    with open(yol, "rb") as f:
        for p in iter(lambda: f.read(1 << 20), b""):
            h.update(p)
    return h.hexdigest()


class Gozlem:
    """Sahte tüketici: eline geçen baytların özetini okuduğu anda kaydeder."""

    def __init__(self):
        self.ozetler = []

    def oku(self, yol) -> str:
        d = dosya_ozeti(yol)
        self.ozetler.append(d)
        return d

    def bayt(self, veri: bytes) -> str:
        self.ozetler.append(ozet(veri))
        return self.ozetler[-1]


# ------------------------------------------------------------------------------------------ canlı yol eylemleri
def _yaz(yol, veri):
    with open(yol, "wb") as f:
        f.write(veri)


def _a_b(yol):
    _yaz(yol, B_UZUN)


def _a_b_a(yol):
    _yaz(yol, B)
    _yaz(yol, A)


def _sil(yol):
    os.unlink(yol)


def _kes(yol):
    with open(yol, "r+b") as f:
        f.truncate(len(A) // 2)


def _sifir(yol):
    _yaz(yol, b"")


def _ayni_boy_ayni_mtime(yol):
    st = os.stat(yol)
    _yaz(yol, B)
    os.utime(yol, ns=(st.st_atime_ns, st.st_mtime_ns))


def _yeniden_adla(yol):
    yeni = pathlib.Path(str(yol) + ".yeni")
    _yaz(yeni, B)
    os.replace(yeni, yol)


def _yerinde_yaz(yol):
    with open(yol, "r+b") as f:
        f.seek(len(A) // 2)
        f.write(b"X" * 1024)


CANLI_EYLEMLER = {
    "A->B": _a_b, "A->B->A": _a_b_a, "sil": _sil, "kes": _kes, "sifir_bayt": _sifir,
    "ayni_boy_ayni_mtime": _ayni_boy_ayni_mtime, "yeniden_adla": _yeniden_adla, "yerinde_yaz": _yerinde_yaz,
}


# ---------------------------------------------------------------------------------------- depo girdisi eylemleri
def _girdi_kalici_degis(yol):
    os.chmod(yol, stat.S_IWRITE | stat.S_IREAD)
    with open(yol, "r+b") as f:
        f.seek(3)
        f.write(b"BOZUK")


def _girdi_sil(yol):
    os.chmod(yol, stat.S_IWRITE | stat.S_IREAD)
    os.unlink(yol)


DEPO_EYLEMLERI = {"kalici_degisiklik": _girdi_kalici_degis, "sil": _girdi_sil}


# ------------------------------------------------------------------------------------------------ açılış sarmalı
@contextlib.contextmanager
def acilista(modul, hedef, kacinci, eylem):
    """`modul._ac` çağrılarında `hedef` yolunun `kacinci` açılışından hemen önce `eylem(hedef)` çalışır (bir kez)."""
    asil = modul._ac
    hedef_ad = os.path.normcase(os.path.abspath(str(hedef)))
    durum = {"n": 0, "oldu": False}

    def sarmal(yol, *a, **k):
        ad = os.path.normcase(os.path.abspath(str(yol).replace("\\\\?\\", "")))
        if ad == hedef_ad:
            durum["n"] += 1
            if durum["n"] == kacinci and not durum["oldu"]:
                durum["oldu"] = True
                eylem(hedef)
        return asil(yol, *a, **k)

    modul._ac = sarmal
    try:
        yield durum
    finally:
        modul._ac = asil


# ------------------------------------------------------------------------------------------------- değişmezler
def depo_tutarli(kok) -> list[str]:
    """Depodaki her girdi adının taşıdığı özetle aynı baytları tutar; tutmayanların listesi döner."""
    bozuk = []
    for p in pathlib.Path(kok).rglob("*.mp4"):
        if p.parent.name == "karantina":
            continue
        if dosya_ozeti(p) != p.name[:64]:
            bozuk.append(p.name)
    return bozuk


def gozlem_bagli(gozlem: Gozlem, medya_sha256, kenarlar=()) -> list[str]:
    """(1) Gözlenen her özet ya hükmün `medya_sha256`'sıdır ya da ebeveyni o tutamaç olan kayıtlı bir kenarın çıktısı."""
    izinli = {medya_sha256} | {k["sha256"] for k in kenarlar if k.get("ebeveyn_sha256") == medya_sha256}
    return [d for d in gozlem.ozetler if d not in izinli]
