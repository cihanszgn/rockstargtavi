"""neon-astra v4 §3.9: büyük mod Komixi klip hattı — tek hat, tek tutamaç.

Her giriş noktası mevcut kodun tek bir erken dalından çağrılır; anahtar kapalıyken bu modül hiç yüklenmez.
Aşama sonuçları (F8) `veri_dizin/asamalar/<klip>.json` deposunda durur: paket JSON'una yazılmaz, çünkü onay özeti
paket baytlarını kapsar ve sonradan yazılan sonuç onayı geçersiz kılardı.
"""
from __future__ import annotations

import contextlib
import copy
import dataclasses
import hashlib
import inspect
import json
import os
import pathlib
import re
import statistics
import time
import types
from typing import NamedTuple

import bm_anlik as ba
import bm_defter
import bm_depo
import bm_engel
import bm_sonuc as bs
import buyuk_model as bm
import klip_juri as kj
import klip_kanit as kk
import klip_kanit_oku as ko
import klip_manifest as km

KURAL = {"tur": "buyuk", "surum": ko.KURAL_SURUM}
KURAL_AD = f"buyuk-{ko.KURAL_SURUM}"
ISTEM_SURUMU = 2
ASTRA_EK = ("\nBağımsız ikinci büyük model olarak değerlendir. Ekli 6 karelik görsel şeridi (varsa) ve zamanlı dökümü "
            "birlikte incele; yalnızca gerçek söz, görsel kanıt ve zamanlara göre puanla.\n<kesit>")


@dataclasses.dataclass(frozen=True)
class Ortam:
    """Hattın dış dünyası: depolar, saat ve (testte) sahte model çalıştırıcısı."""

    veri_dizin: pathlib.Path
    anlik_kok: pathlib.Path
    manifest_yol: pathlib.Path
    calisma: pathlib.Path
    ayar: dict | None
    b_ayar: dict | None
    simdi: float
    calistirici: object = None
    b_ayar_oku: object = None
    saat: object = None             # heyet-1 A/E-01: geçişlerin canlı saati; None = `simdi` (donuk, test)
    scratch_budget: object = None


def _canli_saat(ort: Ortam):
    """A/E-01: talep, gönderim, bitiş ve bütçe aynı turda her geçişte saati yeniden okur."""
    return ort.saat if callable(ort.saat) else (lambda: ort.simdi)


@dataclasses.dataclass
class _Kos:
    """Bir klibin tek değerlendirmesi: tutamaç A, kural girdileri ve aşama deposunun okunan hali."""

    o: dict
    A: object
    ort: Ortam
    esikler: dict
    jp: dict
    depo: dict
    kuru: bool
    ham: str | None = None          # inceleme ham R'den kabul edildiyse R'nin özeti (M9)
    ham_medya: bool = False         # the reviewed file is the uncut raw cut R (no silence edit applied to it)
    kayit: dict | None = None       # the clip's manifest record: a refusal written there keeps its Claude mark

    @property
    def saat_paketi(self) -> dict:
        """The paket as seen on the reviewed file's own clock. One view feeds the probe duration (`sure`), the
        prompt transcript and the vote's timestamp mapping: an uncut file has no edit map even when the paket
        already carries one (a re-render of an edited clip), so that map is dropped rather than applied twice."""
        paket = self.o.get("paket")
        if not (self.ham_medya and isinstance(paket, dict) and isinstance(paket.get("video"), dict)):
            return paket
        return {**paket, "video": {a: d for a, d in paket["video"].items() if a != "kurgu"}}

    @property
    def sure(self) -> float:
        ham = float(self.jp["klip_bitis_sn"]) - float(self.jp["klip_baslangic_sn"])
        if self.ham_medya:
            return ham
        paket = self.saat_paketi
        video = paket.get("video") if isinstance(paket, dict) else None
        kurgu = video.get("kurgu") if isinstance(video, dict) else None
        if isinstance(kurgu, dict):
            araliklar = kurgu.get("korunan_araliklar")
            if isinstance(araliklar, list) and araliklar:
                parcalar = [(float(p[0]), float(p[1])) for p in araliklar
                            if isinstance(p, (list, tuple)) and len(p) == 2 and _sayi(p[0]) and _sayi(p[1])
                            and float(p[1]) > float(p[0])]
                if len(parcalar) == len(araliklar):
                    toplam = sum(b - a for a, b in parcalar)
                    if _sayi(toplam) and 0 < toplam <= ham + 0.5:
                        return toplam
            cik = kurgu.get("cikarilan_sn")
            if _sayi(cik) and 0 <= float(cik) < ham:
                return ham - float(cik)
        return ham

    @property
    def dizin(self) -> pathlib.Path:
        return pathlib.Path(self.ort.calisma) / self.A.sha256[:16]

    def girdi(self, asama, ozetler, *, ham_medya: bool | None = None) -> dict:
        ham = self.ham_medya if ham_medya is None else ham_medya
        return kk.asama_girdisi(asama, kural=dict(KURAL), istem_surumu=ISTEM_SURUMU, girdi_ozetleri=ozetler,
                                metin_ozeti=ko._ozet(_saat_jp(self.jp, ham)), esikler=self.esikler)

    def cagir(self, rol, istem, gonderim, **kw) -> dict:
        if self.o.get("_oncelik"):
            kw["oncelik"] = self.o["_oncelik"]                  # geçiş yeniden incelemesi `backfill` payından (satır 10)
        an = _canli_saat(self.ort)()
        try:
            return bm.cagir(rol, istem, yedek_izin=False, tek_gonderim=True, gonderim=gonderim, ayar=self.ort.ayar,
                            veri_dizin=self.ort.veri_dizin, simdi=an, calistirici=self.ort.calistirici,
                            astra_ariza=bool(self.depo.get("astra_ariza")), astra_bekle=_astra_bekle(self.depo, self.A.sha256, an),
                            astra_bekle_yaz=self._astra_ariza_yaz, **kw)
        except bm.BuyukModelHatasi as e:
            if getattr(e, "astra_ariza", False):
                self._astra_ariza_yaz()                         # ilk arıza: kısa bekleyip Astra'ya bir kez daha sorulur
            raise

    def _astra_ariza_yaz(self, bekle_epoch=None) -> None:
        """Klip Astra'nın bir arızasıyla karşılaştı. `bekle_epoch`: yerine başkasına geçildi; bu klip için Astra'ya o saate
        kadar hangi koltukta olursa olsun yeniden sorulmaz."""
        self.depo["astra_ariza"] = {"medya_sha256": self.A.sha256, "bekle_epoch": bekle_epoch}
        with contextlib.suppress(OSError, bm_depo.KilitAlinamadi, bm_depo.DepoBozuk):
            _depo_yaz(self.ort, self.o["id"], "astra_ariza", self.depo["astra_ariza"])


# ---------------------------------------------------------------------------------------------------- aşama deposu (F8)
def _depo_yol(ort: Ortam, clip: str) -> pathlib.Path:
    ad = clip if re.fullmatch(r"[\w.-]{1,120}", clip) else ko._ozet(clip)[:32]
    return pathlib.Path(ort.veri_dizin) / "asamalar" / f"{ad}.json"


def _depo_oku(ort: Ortam, clip: str) -> dict:
    try:
        kayitlar = bm_depo.oku_sikica(_depo_yol(ort, clip))[0].get("kayitlar")
    except (bm_depo.DepoYok, bm_depo.DepoBozuk):
        return {}                                   # okunamayan depo = sonuç yok: yeniden değerlendirilir
    return {ad: deger for ad, deger in kayitlar.items()
            if ad in ("baglanti", "tek_oy", "astra_ariza") or _tamamlanmis(ort, deger)} if isinstance(kayitlar, dict) else {}


def _tamamlanmis(ort, deger):
    if not isinstance(deger, dict) or not isinstance(deger.get("talep"), dict):
        return False
    t = deger["talep"]
    return bs.tamamlandi(t.get("anahtar"), t.get("id"), hashlib.sha256(bm_depo.kodla(deger)).hexdigest(),
                         veri_dizin=ort.veri_dizin)


def _depo_yaz(ort: Ortam, clip: str, asama: str, deger: dict) -> None:
    def fn(m):
        veri = m if isinstance(m, dict) and isinstance(m.get("kayitlar"), dict) else {"surum": 1, "kayitlar": {}}
        veri["kayitlar"][asama] = deger
        return veri, None
    bm_depo.kilitli_guncelle(_depo_yol(ort, clip), fn)


def _depo_geri(ort: Ortam, clip: str, asama: str, deger: dict) -> None:
    """A/E-06: bitirilemeyen talebin az önce yazılan sonucunu geri alır (yalnız hâlâ aynı değerse)."""
    def fn(m):
        if isinstance(m, dict) and isinstance(m.get("kayitlar"), dict) and m["kayitlar"].get(asama) == deger:
            del m["kayitlar"][asama]
            return m, None
        return None, None
    bm_depo.kilitli_guncelle(_depo_yol(ort, clip), fn)


def _kanit(kayit: dict) -> kk.Kanit:
    return kk.Kanit(None, kayit["sha256"], kayit["tur"], kayit["ebeveyn_sha256"], kayit["donusum"],
                    kayit["donusum_surumu"])


# ---------------------------------------------------------------------------------------------------- aşama sarmalayıcı
def _surum_uyumlu(cagir) -> bool:
    try:
        return {"astra_ariza", "astra_bekle", "astra_bekle_yaz"} <= set(inspect.signature(cagir).parameters)
    except (TypeError, ValueError):
        return False


SURUM_UYUMLU = _surum_uyumlu(bm.cagir)      # tur sürerken kod değişirse yeni hat eski `buyuk_model`i yüklü bulabilir


def _astra_bekle(depo: dict, sha: str, an: float) -> float | None:
    """Bu dosya için Astra'ya yeniden sorulacak an; beklenmiyorsa None. Yeniden üretilen klip beklemeyi devralmaz."""
    k = depo.get("astra_ariza")
    ep = k.get("bekle_epoch") if isinstance(k, dict) and k.get("medya_sha256") == sha else None
    return float(ep) if _sayi(ep) and 0 < ep - an <= bm.ASTRA_KLIP_BEKLE_SN else None


def _astra_ilk(depo: dict) -> bool:
    """İlk koltuğu Astra doldurmuş (Neon yoktu): ikinci koltuk Claude'undur (Cio, 2026-12-27)."""
    ilk = depo.get("inceleme")
    oy = (ilk.get("sonuc") or {}).get("juri_oyu") if isinstance(ilk, dict) else None
    return isinstance(oy, dict) and kj.buyuk_aile(oy.get("model")) == "gpt"


def _kota_gec(ort: Ortam, ad: str, depo: dict, sha: str, oncelik=None) -> bool:
    """Kota yüzünden bekleyen aşamayı şu an başka bir hakem alabilir mi; alabiliyorsa dolu olanın dönüşü beklenmez. Neon ya
    da Claude ilk oyundan sonra ikinci koltuğu Claude devralmaz; o koltuk Astra ya da Neon dönene kadar bekler."""
    kw = {"ayar": ort.ayar, "veri_dizin": ort.veri_dizin, "simdi": _canli_saat(ort)()}
    if ad == "inceleme":
        return (bm.claude_devralabilir("komixi_klip_incele", **kw)
                or (_astra_bekle(depo, sha, kw["simdi"]) is None
                    and bm.astra_devralabilir("komixi_klip_incele", oncelik=oncelik or "komixi", **kw)))
    return ad == "juri_astra" and _astra_ilk(depo) and bm.claude_devralabilir("komixi_juri_ikinci_claude", **kw)


def _asama(k: _Kos, ad: str, uret, saglayicilar=()) -> bs.Sonuc:
    """I2 + F4 + F8: saklı kayıt yalnız `kk.gecerli` ile yeniden kullanılır; yoksa talep → iş → kayıt → bitir."""
    eski = k.depo.get(ad)
    if _tamamlanmis(k.ort, eski) and isinstance(eski.get("kayit"), dict):
        ozetler = (eski["kayit"].get("girdi") or {}).get("girdi_ozetleri")
        if isinstance(ozetler, list) and kk.gecerli(eski["kayit"], ad, k.A, k.girdi(ad, ozetler)):
            if ad == "juri_astra" and isinstance(eski.get("sonuc"), dict):
                # Pre-migration Astra and bridge votes used edited visual time. Keep the completed
                # cache entry immutable (the request binds its bytes), sign the normalized view.
                oy = _ikinci_koltuk_saatle(eski["sonuc"], k.saat_paketi)
                if oy != eski["sonuc"]:
                    kayit = {**eski["kayit"], "sonuc_ozeti": ko._ozet(oy)}
                    return bs.Sonuc.tamam({**eski, "kayit": kayit, "sonuc": oy})
            return bs.Sonuc.tamam(eski)
    if k.kuru:
        return bs.Sonuc.gecici("sirada")
    if not SURUM_UYUMLU:
        return bs.Sonuc.gecici("surum_karisik")     # deneme alınmadan: klip sıradaki turu bekler
    vd, an = k.ort.veri_dizin, _canli_saat(k.ort)
    kimlik = bs.Kimlik(k.o["id"], k.A.sha256, ad, KURAL_AD)
    izin = bs.deneme_al(kimlik, veri_dizin=vd, simdi=an, saglayicilar=saglayicilar,
                         kota_gec=_kota_gec(k.ort, ad, k.depo, k.A.sha256, k.o.get("_oncelik")))
    if not izin.var:
        return bs.Sonuc.gecici(izin.neden, bekle_epoch=izin.sonraki_epoch)

    def calis():
        if getattr(k.ort,"scratch_budget",None) is not None:k.ort.scratch_budget.check()
        s = uret(k, bs.Gonderim(kimlik, izin.talep_id, veri_dizin=vd, simdi=an))
        if getattr(k.ort,"scratch_budget",None) is not None:k.ort.scratch_budget.check()
        if s.durum is not bs.Durum.TAMAM:
            return s
        sonuc, kanit, ozetler = s.deger
        return bs.Sonuc.tamam({"kayit": kk.asama_kaydi(ad, k.A, k.girdi(ad, ozetler), sonuc, kanit, simdi=an),
                               "sonuc": sonuc, "tur": _tur(k.ort, k.o["id"])})

    s = bs.calistir(ad, calis, simdi=an)
    yazildi = False
    if s.durum is bs.Durum.TAMAM and not bs.talep_canli(kimlik, izin.talep_id, veri_dizin=vd, simdi=an):
        s = bs.Sonuc.gecici("talep_dogrulanamadi")
    if s.durum is bs.Durum.TAMAM:
        s.deger["talep"] = {"anahtar": kimlik.anahtar, "id": izin.talep_id}
        try:      # A/E-06: sonuç talep kapanmadan yazılır; yazılamazsa sayılı geçici hata olarak kapanır (F4)
            _depo_yaz(k.ort, k.o["id"], ad, s.deger)
            yazildi = True
        except (OSError, bm_depo.KilitAlinamadi, bm_depo.DepoBozuk) as e:
            s = bs.Sonuc.gecici(f"depo_yazilamadi:{type(e).__name__}")
    ozet = hashlib.sha256(bm_depo.kodla(s.deger)).hexdigest() if yazildi else None
    if not bs.deneme_bitir(kimlik, izin.talep_id, s, veri_dizin=vd, simdi=an, sonuc_ozeti=ozet) or (
            s.durum is bs.Durum.TAMAM and not yazildi):
        # A/E-01: süresi dolmuş, el değiştirmiş ya da depo kapalı talep sonuç bağlamaz; çıktısı saklanmaz
        if yazildi:
            with contextlib.suppress(OSError, bm_depo.KilitAlinamadi):
                _depo_geri(k.ort, k.o["id"], ad, s.deger)
        return s if s.durum is not bs.Durum.TAMAM else bs.Sonuc.gecici("talep_bitirilemedi")
    if s.durum is bs.Durum.TAMAM:
        k.depo[ad] = s.deger
    return s


def _tasi(s: bs.Sonuc, fn) -> bs.Sonuc:
    return bs.Sonuc.tamam(fn(s.deger)) if s.durum is bs.Durum.TAMAM else s


# ---------------------------------------------------------------------------------------------------- aşamalar
def _prob(k: _Kos, g) -> bs.Sonuc:
    return _tasi(kk.akis_yokla(k.A, beklenen_sure_sn=k.sure), lambda d: (d, None, [k.A.sha256]))


def _gorunurluk(k: _Kos, g) -> bs.Sonuc:
    s = kk.kareler(k.A, k.dizin / "kare", sure_sn=k.sure, paket=k.o["paket"])
    return _tasi(s, lambda ks: ({**ks.sonuc, "medya_sha256": k.A.sha256, "mp4_sha256": k.A.sha256}, None,
                                [k.A.sha256]))


def _vekil(k: _Kos) -> kk.Kanit:
    s = kk.vekil(k.A, k.dizin, k.depo["prob"]["sonuc"])
    if s.durum is not bs.Durum.TAMAM:
        raise bm.BuyukModelYerelHata(f"vekil: {s.neden}")
    kk.dikis_dogrula(s.deger.yol, s.deger, k.A)
    return s.deger


def _inceleme(k: _Kos, g) -> bs.Sonuc:
    import klip_oyun
    paket, vod, v = k.saat_paketi, k.o.get("vod") or {}, _vekil(k)
    istem = klip_oyun._neon_klip_istemi(vod, paket, k.sure, klip_oyun._goreli_dokum_satirlari(paket))
    r = k.cagir("komixi_klip_incele", istem, g, medya=[v], sema=klip_oyun.NEON_KLIP_SEMA, tercih="neon")
    inc = klip_oyun._inceleme_paketi_kur(r["veri"], vod, paket, k.o.get("ayar"), model_adi=r["model"], sure_sn=k.sure,
                                         cagri_sure_sn=float(r.get("sure_sn") or 0.0), onbellek=False,
                                         ses_dinlenmedi=r.get("saglayici") in bm.SES_DUYMAYANLAR)
    inc["juri_oyu"].update(_claude_muhru(k, r["model"]))
    return bs.Sonuc.tamam((inc, v, [k.A.sha256, v.sha256]))


def _claude_muhru(k: _Kos, model) -> dict:
    return kj.claude_muhru(model, k.ort.b_ayar, k.esikler["juri_min_puan"]) if kj.claude_modeli(model) else {}


def _ret_tabani(kayit, koltuk: dict) -> float:
    """The Claude mark under which this very vote was already refused (`red_yaz`); 0 when it was not. A new review gives
    a new vote, so the old refusal does not bind it."""
    red, kalite = ((kayit or {}).get(a) for a in ("otomatik_red", "kalite"))
    if not (isinstance(red, dict) and isinstance(kalite, dict) and _sayi(red.get("claude_min_puan"))
            and red.get("medya_sha256") == kalite.get("medya_sha256")):
        return 0
    eski = (kalite.get("juri") or {}).get("koltuklar") or {}
    return red["claude_min_puan"] if ko._ozet(koltuk) in [ko._ozet(x) for x in eski.values()] else 0


def _oy(k: _Kos, koltuk: dict) -> dict:
    return kj.koltuk_dogrula(koltuk, k.jp, k.esikler["juri_min_puan"], k.ort.b_ayar, _ret_tabani(k.kayit, koltuk))


def _neon_koltugu(inc: dict) -> tuple[dict, kk.Kanit]:
    v = _kanit(inc["kayit"]["kanit"])
    return {**inc["sonuc"]["juri_oyu"], "tamam": True, "teslim": v.kayit()}, v


def _ikinci_koltuk_saatle(veri: dict, paket: dict) -> dict:
    """Map second-seat edited-clip visual timestamps to source-relative time once (idempotent).

    Second seats (`_astra`, `_kopru`) copy `espri_sn`/`kurulum_sn` directly from the source-clock `<kesit>`
    transcript, so speech timestamps are already on the source clock and stay untouched. Their visual events
    (`gorsel_olaylar[].sn`) come from watching the edited clip and must be inverted via `kaynak_zamani`.
    """
    sonuc = dict(veri) if isinstance(veri, dict) else {}
    if sonuc.get("gorsel_saat") == "kaynak":
        return sonuc
    from klip_oyun import _kurgu_araliklari
    araliklar = _kurgu_araliklari(paket)
    if not araliklar:
        return sonuc
    olaylar = sonuc.get("gorsel_olaylar")
    if isinstance(olaylar, list) and olaylar:
        import klip_kurgu
        kurgu_sure = sum(b - a for a, b in araliklar)
        eslenen = []
        for o in olaylar[:10]:
            sn = o.get("sn") if isinstance(o, dict) else None
            if isinstance(o, dict) and _sayi(sn):
                x = float(sn)
                if x < 0.0:
                    kaynak = x
                elif x > kurgu_sure:
                    kaynak = araliklar[-1][1] + (x - kurgu_sure)
                else:
                    kaynak = klip_kurgu.kaynak_zamani(x, araliklar)
                eslenen.append({**o, "sn": round(kaynak, 4)})
            else:
                eslenen.append(o)
        sonuc["gorsel_olaylar"] = eslenen
        sonuc["gorsel_saat"] = "kaynak"
    return sonuc


def _kopru(k: _Kos, g) -> bs.Sonuc:
    """İkinci koltuk doldurulamadı: taze bağlamlı ikinci Neon geçişi klibin vekilini izler (sahip kararı 4)."""
    v = _vekil(k)
    tohum = hashlib.sha256(f"kopru-v2|{ko._ozet(k.jp)}".encode()).hexdigest()[:12]
    gorsel = _oy(k, _neon_koltugu(k.depo["inceleme"])[0]).get("kanit_turu") == "gorsel"
    r = k.cagir("komixi_juri_ikinci_neon", kj._kopru_ikinci_neon_istemi(k.jp, tohum, gorsel_mod=gorsel, izle=True), g,
                medya=[v], sema=kj.ASTRA_IKINCI_GORUS_SEMA, tercih="neon")
    koltuk = {**_ikinci_oy(k, r), "kopru": True, "tohum": tohum, "teslim": v.kayit()}
    return bs.Sonuc.tamam((koltuk, v, [k.A.sha256, v.sha256]))


def _ikinci_oy(k: _Kos, r: dict) -> dict:
    """Only the answer's own fields: who sat here, the pass mark and the bridge mark never come from the model."""
    izinli = {*kj.ASTRA_IKINCI_GORUS_SEMA["properties"], "gorsel_saat"}
    veri = {a: d for a, d in _ikinci_koltuk_saatle(r["veri"], k.saat_paketi).items() if a in izinli}
    return {**veri, "model": r["model"], "tamam": True}


def _bos_koltuk_nedeni(astra, neon) -> dict | None:
    """Per provider, why nobody could take the second seat and when it is expected back. None unless both were refused
    for quota or our own daily share (`kj.TEK_OY_NEDENLERI`): a timeout, a broken answer, a server or a local error never
    counts."""
    neden = {}
    for ad, hata in (("astra", astra), ("neon", neon)):
        if not isinstance(hata, bm.BuyukModelEngelli) or isinstance(hata, (bm.BuyukModelKilitMesgul, bm.BuyukModelKurulmamis)):
            return None
        neden[ad] = {s: _bos_satir(d) if isinstance(d, dict) else None for s, d in hata.saglayicilar.items()}
    return neden if kj.bos_koltuk_nedeni(neden) else None


def _bos_satir(d: dict) -> dict:
    if d.get("odeme_bitti") is True:                    # out until the owner pays: its time is only our next look
        return {"durum": d.get("durum"), "sayilmadi": kj.ODEME_BITTI}
    # The strings are rounded up to the minute; without that minute a guessed wait (2 h, or 6 h after HTTP 402) could pass
    # for a return more than 6 hours away.
    donus = bm._tarih_epoch(d.get("sifirlama"))
    return {"durum": d.get("durum"), "donus_epoch": donus - 60 if donus else None}


def _bos_koltuk_yaz(k: _Kos, astra, neon) -> None:
    """Evidence for `_tek_oy`, bound to this file and this first vote. Written whatever the setting says, so that a clip
    already waiting goes on when the owner switches it on. A failed write only means that the clip waits."""
    neden = _bos_koltuk_nedeni(astra, neon)
    if neden is None:
        return
    kayit = {"medya_sha256": k.A.sha256, "ilk_oy": ko._ozet(_neon_koltugu(k.depo["inceleme"])[0]), "neden": neden}
    with contextlib.suppress(OSError, bm_depo.KilitAlinamadi, bm_depo.DepoBozuk):
        _depo_yaz(k.ort, k.o["id"], "tek_oy", kayit)
        k.depo["tek_oy"] = kayit


def _tek_oy(k: _Kos, neon: dict) -> dict | None:
    """The empty second seat for this file and this first vote, or None. Whether it may stand is `kj.tek_oy_gecerli`."""
    kanit = k.depo.get("tek_oy")
    if not (isinstance(kanit, dict) and kanit.get("medya_sha256") == k.A.sha256 and kanit.get("ilk_oy") == ko._ozet(neon)):
        return None
    return {"bos": True, "neden": kanit.get("neden")}


def _astra(k: _Kos, g) -> bs.Sonuc:
    """İkinci koltuk: Neon ya da Claude ilk oyundan sonra Astra, Astra ilk oyundan sonra Opus. İkisinde de aynı istem ve
    aynı kanıt; hakem cevap veremezse Neon köprüsü."""
    if k.depo.pop("tek_oy", None) is not None:         # the evidence always describes the latest attempt
        _depo_yaz(k.ort, k.o["id"], "tek_oy", None)
    s = kk.kolaj(k.A, k.sure, k.dizin / "kolaj.jpg")
    if s.durum is not bs.Durum.TAMAM:
        return s
    kolaj = s.deger
    kk.dikis_dogrula(kolaj.yol, kolaj, k.A)
    kesit = {"bas": k.jp["klip_baslangic_sn"], "bit": k.jp["klip_bitis_sn"], "cumleler": k.jp["dokum_cumleleri"]}
    istem = kj.TARIF + ASTRA_EK + json.dumps(kesit, ensure_ascii=False) + "</kesit>"
    astra_ilk = _astra_ilk(k.depo)
    rol, tercih = ("komixi_juri_ikinci_claude", "claude") if astra_ilk else ("komixi_juri_ikinci", "astra")
    try:
        r = k.cagir(rol, istem, g, gorseller=[kolaj], sema=kj.ASTRA_IKINCI_GORUS_SEMA, tercih=tercih)
    except bm.BuyukModelYerelHata:
        raise
    except bm.BuyukModelHatasi as hakem:
        # F5: hakem bekliyor ya da çağrısı düştü → aynı denemede köprü; köprünün tamamlanan sonucu kesindir,
        # önceki başarısız çağrı onu beklemeye çevirmez. Köprü de düşerse hata sınıflanır, oy yazılmaz (F3).
        try:
            return _kopru(k, g)
        except bm.BuyukModelEngelli as neon:
            if not isinstance(hakem, bm.BuyukModelEngelli):  # hakem dolu değil, hata verdi: kısa bekleyip yine ona sorulur
                raise hakem from neon
            # ikisi de yok: hangisi önce dönerse klip onunla sürer
            vakitler = [x for x in (hakem.en_erken_sifirlama, neon.en_erken_sifirlama) if x and bm._tarih_epoch(x)]
            neon.en_erken_sifirlama = min(vakitler, key=bm._tarih_epoch, default=None)
            if not astra_ilk:                                # tek oy yalnız Claude'undur; Astra'nın tek oyu geçmez
                _bos_koltuk_yaz(k, hakem, neon)
            raise
    koltuk = {**_ikinci_oy(k, r), **_claude_muhru(k, r["model"]), "teslim": kolaj.kayit()}
    return bs.Sonuc.tamam((koltuk, kolaj, [k.A.sha256, kolaj.sha256]))


# ---------------------------------------------------------------------------------------------------- hat
def _sayi(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) != float("inf")


def _saat_jp(jp: dict, ham_medya: bool) -> dict:
    """Signed text input on the reviewed file's clock (P2-5). An uncut file R has no edit map, so a stage that
    watched R is keyed WITHOUT `video.kurgu`: the map the render writes afterwards is not an input R's review
    saw. Stages on the edited file F keep the map (the jury re-checks the vote on F's clock)."""
    return {a: d for a, d in jp.items() if a != "video"} if ham_medya else jp


def _juri_paketi(o: dict) -> dict | None:
    """Jürinin okuduğu paket alanları; biçimi bozuksa None (I4: bekleme, deneme değil)."""
    p = o.get("paket")
    if not isinstance(p, dict):
        return None
    bas, bit, cumleler = p.get("klip_baslangic_sn"), p.get("klip_bitis_sn"), p.get("dokum_cumleleri")
    if not (_sayi(bas) and _sayi(bit) and bit > bas and isinstance(cumleler, list)):
        return None
    for c in cumleler:
        if not (isinstance(c, dict) and _sayi(c.get("bas")) and _sayi(c.get("bit")) and isinstance(c.get("metin"), str)):
            return None
    jp = {"klip_baslangic_sn": bas, "klip_bitis_sn": bit, "dokum_cumleleri": cumleler}
    # ASR stores words separately from the sentences. Bind them to both seat inputs and the signed record.
    if p.get("dokum_kelimeleri"):
        jp["dokum_kelimeleri"] = p["dokum_kelimeleri"]
    # Keep the viewer clock in the signed jury input, including publication revalidation.
    from klip_oyun import _kurgu_araliklari
    araliklar = _kurgu_araliklari(p)
    if araliklar:
        jp["video"] = {"kurgu": {"korunan_araliklar": [list(a) for a in araliklar]}}
    return jp


def _al(o, ort: Ortam, kuru: bool) -> bs.Sonuc:
    """Aşama 0: tek giriş (M1), deneme sarmalayıcısının içinde; girdi kimliği `medya_yok` (F4)."""
    def al():
        return _snapshot(o["mp4"],ort)
    if kuru:
        return al()
    kimlik = bs.Kimlik(o["id"], bs.MEDYA_YOK, "al", KURAL_AD)
    izin = bs.deneme_al(kimlik, veri_dizin=ort.veri_dizin, simdi=_canli_saat(ort), saglayicilar=())
    if not izin.var:
        return bs.Sonuc.gecici(izin.neden, bekle_epoch=izin.sonraki_epoch)
    s = bs.calistir("al", al, simdi=_canli_saat(ort))
    if not bs.deneme_bitir(kimlik, izin.talep_id, s, veri_dizin=ort.veri_dizin, simdi=_canli_saat(ort)) and s.durum is bs.Durum.TAMAM:
        return bs.Sonuc.gecici("talep_bitirilemedi")                 # A/E-01: süresi dolan talep sonuç bağlamaz
    return s


def _kalite(k: _Kos, asamalar: list, gor, juri, neden: str, puan) -> dict:
    kenar = {"baglanti": {"ham_sha256": k.ham, "mp4_sha256": k.A.sha256, "kanitli": True}} if k.ham else {}
    return {**kenar, "medya_sha256": k.A.sha256, "kural": dict(KURAL), "asamalar": asamalar, "esikler": k.esikler,
            "karar_imza": ko.karar_imza(asamalar, k.esikler, {"kalite": dict(KURAL), "juri": dict(KURAL)}),
            "zaman": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(k.ort.simdi)), "gorunurluk": gor, "juri": juri,
            "onay": bool(juri and juri["onay"]), "neden": neden, "puan": puan}


def _ret(k: _Kos, asamalar: list, neden: str, gor=None, juri=None, puan=0) -> bs.Sonuc:
    """F6: kalıcı ret yalnız özet + kanıtlayan (son tamamlanan) aşamanın anahtarı + karar imzasıyla kurulur."""
    kalite = _kalite(k, asamalar, gor, juri, neden, puan)
    return bs.Sonuc.kalici(neden, {"medya_sha256": k.A.sha256, "asama": asamalar[-1]["asama"],
                                   "anahtar": asamalar[-1]["anahtar"], "karar_imza": kalite["karar_imza"],
                                   "kalite": kalite})


def hat(o, esik, ort: Ortam, *, kuru=False) -> bs.Sonuc:
    """Klibi A tutamacında baştan sona değerlendirir: TAMAM(mühürlü olumlu karar) | KALICI(ret) | GECICI.

    `kuru=True` hiçbir iş yapmaz, talep almaz: yalnız saklı aşama kayıtlarından (I2) varılabilen sonucu söyler.
    """
    jp = _juri_paketi(o)
    if jp is None:
        return bs.Sonuc.gecici("paket_bozuk")
    s = _al(o, ort, kuru)
    return s if s.durum is not bs.Durum.TAMAM else _hat_a(o, s.deger, jp, esik, ort, kuru)


def _esikler(esik) -> dict:
    return {"juri_min_puan": float(esik), "yuz_orani": ko.MIN_YUZ_ORANI, "medyan_yuz_alani": ko.MIN_YUZ_ALANI}


def _ham_inceleme(k: _Kos) -> dict | None:
    """M9: ham R'de yapılmış saklı inceleme, bu tutamaç R'nin kanıtlı son dosyasıysa (kenar R → F) ve kaydın
    anahtarı bugünkü girdilerle yeniden hesaplanınca tutuyorsa (I2) geçerlidir; yoksa None."""
    eski, b = k.depo.get("inceleme"), k.depo.get("baglanti")
    kayit = eski.get("kayit") if isinstance(eski, dict) else None
    if not (isinstance(kayit, dict) and isinstance(b, dict)):
        return None
    r, ozetler = kayit.get("medya_sha256"), (kayit.get("girdi") or {}).get("girdi_ozetleri")
    if not (b.get("ham_sha256") == r != k.A.sha256 and b.get("mp4_sha256") == k.A.sha256 and b.get("kanitli") is True
            and isinstance(ozetler, list)):
        return None
    # The record is R's own review: recompute its key on R's raw clock (see `_saat_jp`). Transcript edits still
    # invalidate it (I2); the edit map alone does not, and the jury validates the absolute-time vote on F's clock.
    girdi = k.girdi("inceleme", ozetler, ham_medya=True)
    return eski if kk.gecerli(kayit, "inceleme", types.SimpleNamespace(sha256=r), girdi) else None


def _hat_a(o, a, jp, esik, ort: Ortam, kuru: bool, kayit=None) -> bs.Sonuc:
    esikler = _esikler(esik)
    k = _Kos(o, a, ort, esikler, jp, _depo_oku(ort, o["id"]), kuru, kayit=kayit)
    asamalar = []

    def kos(ad, uret, saglayicilar=()):
        s = _asama(k, ad, uret, saglayicilar)
        if s.durum is bs.Durum.TAMAM:
            asamalar.append(s.deger["kayit"])
        return s

    s = kos("prob", _prob)
    if s.durum is not bs.Durum.TAMAM:
        return s
    if s.deger["sonuc"].get("ses") is not True:
        return _ret(k, asamalar, "sessiz")
    s = kos("gorunurluk", _gorunurluk)
    if s.durum is not bs.Durum.TAMAM:
        return s
    gor = s.deger["sonuc"]
    if gor.get("onay") is not True:
        return _ret(k, asamalar, str(gor.get("neden") or "gorunurluk"), gor)
    inc, kok = _ham_inceleme(k), a
    if inc is not None:
        k.ham = inc["kayit"]["medya_sha256"]
        kok = types.SimpleNamespace(sha256=k.ham)
        asamalar.append(inc["kayit"])
    else:
        s = kos("inceleme", _inceleme, ("neon", "astra"))
        if s.durum is not bs.Durum.TAMAM:
            return s
        inc = s.deger
    neon, v = _neon_koltugu(inc)
    asamalar.append(kk.asama_kaydi("juri_neon", kok, k.girdi("juri_neon", [kok.sha256, v.sha256]), neon, v,
                                   simdi=ort.simdi))
    juri = {"kural": dict(KURAL), "medya_sha256": a.sha256, "paket": jp, "onay": False, "puan": 0,
            "neden": "", "koltuklar": {"neon": neon}}
    n_oy = _oy(k, neon)
    if not (n_oy["kanitli"] and n_oy["onay"]):          # ikinci görüş yalnız onaylayan ilk koltuk için istenir
        juri["neden"] = "komedi_puani_dusuk" if n_oy["kanitli"] else (n_oy.get("neden") or "juri_yetersiz")
        return _ret(k, asamalar, juri["neden"], gor, juri)
    s = kos("juri_astra", _astra, ("astra", "neon"))
    if s.durum is not bs.Durum.TAMAM:
        bos = _tek_oy(k, neon) if s.durum is bs.Durum.GECICI else None
        if bos is None:
            return s
        asamalar.append(kk.asama_kaydi("juri_astra", a, k.girdi("juri_astra", [a.sha256]), bos, None, simdi=ort.simdi,
                                       bos_koltuk=True))
        juri.update(koltuklar={"neon": neon, "astra": bos}, puan=neon["puan"], onay=True, neden="tek_oy_claude")
        kalite = _kalite(k, asamalar, gor, juri, juri["neden"], juri["puan"])
        # judged at the moment of approval: a valid approval stands, anything else is judged now
        if _onay_gecerli(k.kayit or {}, kalite, ort) or kj.tek_oy_gecerli(neon, bos, ort.b_ayar, _canli_saat(ort)()):
            return bs.Sonuc.tamam(kalite)
        return s
    astra = s.deger["sonuc"]
    kopru = astra.get("kopru") is True
    a_oy = _oy(k, astra)
    puan = statistics.median((float(neon["puan"]), float(astra["puan"]))) if a_oy["kanitli"] else 0
    juri.update(koltuklar={"neon": neon, "astra": astra}, puan=puan)
    if a_oy["kanitli"] and a_oy["onay"]:                # each seat at its own mark; `puan` (median) is only recorded
        juri.update(onay=True, neden="kanitli_juri_kopru" if kopru else "kanitli_juri")
        return bs.Sonuc.tamam(_kalite(k, asamalar, gor, juri, juri["neden"], puan))
    juri["neden"] = ("kopru_ikinci_gecis_onaylamadi" if kopru else
                     "komedi_puani_dusuk" if a_oy["kanitli"] else "juri_yetersiz")
    return _ret(k, asamalar, juri["neden"], gor, juri, puan)


# ---------------------------------------------------------------------------------------------------- uygunluk (§3.9)
GUN_SN = 86400
LISTE_GUN = 30
KOTA_NEDENLERI = ("saglayici_engelli", "butce_doldu", "kilit_mesgul")
NEDEN = {"SAHIP_GERI_CEKTI": "sen geri çektin", "YAYINDA": "yayında", "SURESI_DOLDU": "süresi doldu, elle bakılmalı",
         "PAKET_BOZUK": "klip bilgisi bozuk, yeniden üretilmeli", "MEDYA_YOK": "video dosyası yok/okunamıyor",
         "BEKLIYOR_DEPO": "depo dolu/erişilemiyor", "SESSIZ": "videoda ses yok", "DEGERLENDIR": "sırada",
         "ONAY_GEREK": "onayın gerekiyor", "HAZIR": "hazır"}


class Uygunluk(NamedTuple):
    sinif: str
    neden: str
    kalite: dict | None = None
    bitis_epoch: float | None = None


def _u(sinif, neden=None, kalite=None) -> Uygunluk:
    return Uygunluk(sinif, NEDEN[sinif] if neden is None else neden, kalite)


def _esik(ort: Ortam) -> float:
    """Büyük modun genel eşiği: işlenmiş ayardaki `klip.juri_min_puan` (Claude koltuğununki: `kj.koltuk_esigi`)."""
    return kj.esik_oku((ort.b_ayar or {}).get("klip"))


def _kuyruk_gun(ort: Ortam) -> float:
    g = ((ort.b_ayar or {}).get("klip") or {}).get("otomatik_kuyruk_gun", 3)
    return float(g) if _sayi(g) and g >= 0 else 3.0


def _manifest_yaz(ort: Ortam, oge_id, fn, manifest=None):
    """Kilitli tek-kayıt yazımı (X1). Çağıranın elindeki kopya, yalnız araya başkası girmediyse güncel tutulur;
    girdiyse `rev` bayat kalır ve çağıranın tam yazımı `ManifestDegisti` ile reddedilir."""
    if manifest is None:
        return km.guncelle(oge_id, fn, yol=ort.manifest_yol)
    sonuc, okunan, yazdi, kayit = km.guncelle(oge_id, fn, yol=ort.manifest_yol, ayrinti=True)
    if kayit is not None:
        manifest.setdefault("ogeler", {})[oge_id] = kayit
    if yazdi and manifest.get("rev", 0) == okunan:   # B03: yalnız kendi yazımı, tam kendi rev'inden ilerletir
        manifest["rev"] = okunan + 1
    return sonuc


def _muhurle(e: dict) -> None:
    onay = e["onay"]
    onay["metin_ozeti"] = ko._metin_ozeti(e.get("metin"))
    onay["muhur"] = ko.onay_muhru(e)


class KanitOkunamadi(Exception):
    """Son gün kanıtının bir kaynağı okunamıyor; okunabilen kanıt `son` (yoksa None). Yeni pencere açılmaz."""

    def __init__(self, kaynak: str, son: float | None):
        super().__init__(kaynak)
        self.kaynak, self.son = kaynak, son


def _tanik_yol(ort: Ortam) -> pathlib.Path:
    return pathlib.Path(ort.veri_dizin) / "son-gunler.json"


def _kayip_son_gun(o, ort: Ortam) -> float | None:
    """B05/R3C08: kaybolan son günün kanıtı. Bekleme listesi, bağımsız tanık (`son-gunler.json`) ve deneme deposunun
    büyük mod geçmişi (ilk deneme + pencere); en erkeni döner. Hiç kanıt yoksa None (gerçek ilk değerlendirme). Bir
    kaynak okunamıyorsa `KanitOkunamadi` (okunabilen kanıtla): bozuk kanıt "kanıt yok" sayılmaz."""
    pencere = _kuyruk_gun(ort) * GUN_SN
    r = bekleyenler(ort).get(o["id"])
    r = r if isinstance(r, dict) else {}
    aday = [r["bitis_epoch"]] if _sayi(r.get("bitis_epoch")) else []
    if _sayi(r.get("ilk_epoch")):
        aday.append(r["ilk_epoch"] + pencere)
    okunamayan = []
    try:
        tanik = bm_depo.oku_sikica(_tanik_yol(ort))[0]
        if o["id"] in tanik and not _sayi(tanik[o["id"]]):
            okunamayan.append("son-gunler.json")
        tanik = tanik.get(o["id"])
        if _sayi(tanik):
            aday.append(tanik)
    except bm_depo.DepoYok:
        pass
    except (bm_depo.DepoBozuk, OSError):
        okunamayan.append("son-gunler.json")
    try:
        d = bs.oku(ort.veri_dizin)
        aday += [k["ilk_epoch"] + pencere for a, k in d["kayitlar"].items()
                 if a.startswith(o["id"] + "|") and _sayi(k.get("ilk_epoch"))]
        aday += [g["epoch"] + pencere for g in d["gecmis"] if g.get("clip") == o["id"] and _sayi(g.get("epoch"))]
    except (bs.DepoKapali, bm_depo.DepoBozuk, bm_depo.DepoYok, bm_depo.KilitAlinamadi, OSError) as h:
        okunamayan.append(f"denemeler.json ({h})")
    son = min(aday, default=None)
    if okunamayan:
        raise KanitOkunamadi(", ".join(okunamayan), son)
    return son


def _tanik_yaz(ort: Ortam, clip: str, son: float) -> bool:
    """Bağımsız tanığa yazım; bozuk tanığa dokunmaz (kanıt korunur, başka kliplerin son günü silinmez)."""
    def fn(m):
        if isinstance(m, bm_depo.DepoBozuk) or (m and clip in m and not _sayi(m[clip])):
            return None, False
        return {**(m if isinstance(m, dict) else {}), clip: son}, True
    try:
        return bool(bm_depo.kilitli_guncelle(_tanik_yol(ort), fn))
    except (bm_depo.DepoBozuk, bm_depo.KilitAlinamadi, OSError):
        return False


def _kanitli_son(o, ort: Ortam, yeni: bool) -> float | None:
    """Kanıttan son gün. Okunamayan kaynak varken okunabilen kanıt süreyi zaten bitirmişse o döner; yoksa
    `KanitOkunamadi` geçer (tutulur, yazılmaz). Kanıtsız kayıt: yeni değerlendirmede None, değerlendirilmişte 0."""
    try:
        son = _kayip_son_gun(o, ort)
    except KanitOkunamadi as h:
        if h.son is not None and ort.simdi > h.son:
            return h.son
        raise
    return son if son is not None or yeni else 0.0


def _son_gun(o, kayit, ort: Ortam, manifest) -> float:
    """E3: `buyuk.oto_son_epoch` ilk büyük mod değerlendirmesinde bir kez yazılır; burada asla yenilenmez. Kaybolan
    son gün yalnız kanıttan geri yazılır; kanıt okunamıyorsa `KanitOkunamadi` (çağıran tutar)."""
    b = (kayit or {}).get("buyuk")
    son = b.get("oto_son_epoch") if isinstance(b, dict) else None
    if _sayi(son):
        return son
    if "buyuk" in (kayit or {}):
        return _kanitli_son(o, ort, False)
    _kanitli_son(o, ort, True)                       # okunamayan kanıt kilit almadan önce durdurur

    def fn(e):
        e = e if isinstance(e, dict) else {"tur": "klip", "paket": o.get("goreli"), "otomatik": True}
        b = e.get("buyuk") if isinstance(e.get("buyuk"), dict) else {}
        if _sayi(b.get("oto_son_epoch")):
            return None, b["oto_son_epoch"]
        if "buyuk" in e:
            return None, _kanitli_son(o, ort, False)
        kanit = _kanitli_son(o, ort, True)
        yeni = kanit if kanit is not None else ort.simdi + _kuyruk_gun(ort) * GUN_SN
        _tanik_yaz(ort, o["id"], yeni)               # yok olabilen izleme bloğundan bağımsız ufuk
        e["buyuk"] = {**b, "oto_son_epoch": yeni}
        return e, yeni
    return _manifest_yaz(ort, o["id"], fn, manifest)


def sureyi_ac(clip_id, *, ort: Ortam, manifest=None):
    """Sahip komutu `sureyi-ac`: yeni son günün tek yazıcısı; geçerli mührü yeni son günle yeniden mühürler (B2).
    Bozuk tanık bu komutu durdurmaz ve üzerine yazılmaz: manifestteki son gün yazılır, tanık olduğu gibi kalır."""
    yeni = ort.simdi + _kuyruk_gun(ort) * GUN_SN

    def fn(e):
        if not isinstance(e, dict):
            return None, None
        onay = e.get("onay")
        muhurlu = isinstance(onay, dict) and ko._nesil(onay.get("nesil")) and onay.get("muhur") == ko.onay_muhru(e)
        e["buyuk"] = {**(e.get("buyuk") if isinstance(e.get("buyuk"), dict) else {}), "oto_son_epoch": yeni}
        _tanik_yaz(ort, clip_id, yeni)
        if muhurlu:                                  # bozuk mühür burada onarılmaz: o klip yeniden onay ister
            _muhurle(e)
        return e, yeni
    return _manifest_yaz(ort, clip_id, fn, manifest)


def _saat(epoch) -> str:
    return time.strftime("%H:%M", time.localtime(epoch))


def _denemeler(ort: Ortam, clip: str) -> tuple[list, dict]:
    """Klibin tıkanan kayıtları ve bekleyen deneme kayıtları; deneme deposu kapalıysa ikisi de boş."""
    try:
        tik = [t for t in bs.tikananlar(veri_dizin=ort.veri_dizin, simdi=ort.simdi) if t["clip"] == clip]
        kayitlar = bs.oku(ort.veri_dizin)["kayitlar"]
    except (bs.DepoKapali, bm_depo.DepoBozuk, bm_depo.DepoYok, bm_depo.KilitAlinamadi, OSError):
        return [], {}
    return tik, {a: k for a, k in kayitlar.items() if a.startswith(clip + "|")}


def _tikandi(t: dict) -> Uygunluk:
    if t["neden"] == "gonderim_tavani":
        return _u("TIKANDI", "gönderim tavanı doldu: " + ", ".join(t["saglayicilar"]))
    return _u("TIKANDI", f"{bs.DENEME_TAVANI} denemede olmadı: {t['asama']}, {t['son_neden']}")


def _onay_gecerli(kayit: dict, kalite: dict, ort: Ortam) -> bool:
    """Satır 12: yükleme kaydı dışında `yayin_gecerli`. Okuyucuya, kaydın kendi özetiyle kurulmuş bir yükleme
    kaydı eklenmiş kopya sorulur; onay bu kararın (imza) onayı değilse hazır sayılmaz."""
    onay, eski = kayit.get("onay"), kayit.get("kalite")
    if not (isinstance(onay, dict) and isinstance(eski, dict) and eski.get("karar_imza") == kalite["karar_imza"]):
        return False
    d, kopya = kalite["medya_sha256"], copy.deepcopy(kayit)
    adlar = {r: km.uzak_ad("x", r, d) for r in ko.DOSYA_ROLLERI}
    kopya["yayinda"] = {"zaman": "-", "yuklenen_ozet": onay.get("ozet"), "sure": 0, **adlar, "medya_sha256": d,
                        "video_sha256": d, "onay_nesil": onay.get("nesil"), "boyut": 1,
                        "dosyalar": {a: d for a in adlar.values()}}
    return ko.yayin_gecerli(kopya, ort.b_ayar, ort.simdi).gecerli


def _alt(o, kayit: dict, ort: Ortam) -> tuple[Uygunluk, str | None]:
    """Satır 4-12 ve tutamacın özeti."""
    jp = _juri_paketi(o)
    if jp is None:
        return _u("PAKET_BOZUK"), None
    tik, denemeler = _denemeler(ort, o["id"])
    s = _snapshot(o["mp4"],ort)
    if s.durum is not bs.Durum.TAMAM:
        if s.neden in ("anlik_depo_dolu", "anlik_depo_yok"):
            return _u("BEKLIYOR_DEPO"), None
        t = [x for x in tik if x["medya"] == bs.MEDYA_YOK]      # dosyasız denemeler tavanda: artık sahibin işi
        return (_tikandi(t[0]) if t else _u("MEDYA_YOK")), None
    a = s.deger
    s = _hat_a(o, a, jp, _esik(ort), ort, True, kayit)
    if s.durum is bs.Durum.KALICI:
        return (_u("SESSIZ") if s.neden == "sessiz" else _u("REDDEDILDI", s.neden, s.kanit["kalite"])), a.sha256
    if s.durum is bs.Durum.TAMAM:
        return _u("HAZIR" if _onay_gecerli(kayit, s.deger, ort) else "ONAY_GEREK", None, s.deger), a.sha256
    t = [x for x in tik if x["medya"] == a.sha256]
    if t:
        return _tikandi(t[0]), a.sha256
    bek = []
    for an, k in denemeler.items():
        _, medya, asama = an.split("|")[:3]
        if medya == a.sha256 and k["sonraki_epoch"] > ort.simdi:
            bitis = bs.bekleme_bitisi(k, kota_gec=_kota_gec(ort, asama, _depo_oku(ort, o["id"]), a.sha256, o.get("_oncelik")))
            if bitis > ort.simdi:
                bek.append((bitis, asama, k["son_neden"]))
    if bek:
        epoch, asama, neden = max(bek)
        kota = neden in KOTA_NEDENLERI
        return _u("BEKLIYOR_KOTA" if kota else "BEKLIYOR_TEKRAR",
                  f"{'kota bekleniyor' if kota else 'tekrar denenecek'} {_saat(epoch)} ({asama}, {neden})"), a.sha256
    return _u("DEGERLENDIR"), a.sha256


def _sinifla(o, kayit, ort: Ortam, manifest=None, elle=False) -> tuple[Uygunluk, str | None]:
    """`elle`: sahibin elle onayı için sınıflama; geri çekme (satır 1) ve son gün (satır 3) onu durdurmaz."""
    kayit = kayit if isinstance(kayit, dict) else {}
    onay, y = kayit.get("onay"), kayit.get("yayinda")
    if kayit.get("otomatik_red") is True and not elle:
        return _u("SAHIP_GERI_CEKTI"), None
    if (isinstance(y, dict) and y.get("mp4_1080") and isinstance(onay, dict) and ko._nesil(onay.get("nesil"))
            and y.get("onay_nesil") == onay["nesil"]
            # a single vote whose setting was switched off goes back to waiting for the second judge, unless it is on YouTube
            and (kayit.get("youtube") or ko.onay_dustu(kayit, ort.b_ayar, ort.simdi) != "tek_oy")):
        return _u("YAYINDA"), None
    try:
        son, tut = _son_gun(o, kayit, ort, manifest), None
    except KanitOkunamadi as h:                      # F3-05/R3C08: okunamayan kanıt süresi dolmuş gibi tutulur
        son, tut = None, f"son gün kanıtı okunamıyor ({h.kaynak}); dosyayı onar ya da `sureyi-ac {o['id']}`"
    if (tut or ort.simdi > son) and not elle:
        # E3: süresi dolan klibi yalnız sahibin geçerli elle onayı taşır; dosya onarımı ya da otomatik onay taşımaz
        elle = isinstance(onay, dict) and onay.get("otomatik") is not True
        u, medya = _alt(o, kayit, ort) if elle else (None, None)
        if u is None or u.sinif != "HAZIR":
            return _u("SURESI_DOLDU", tut)._replace(bitis_epoch=son), medya
    else:
        u, medya = _alt(o, kayit, ort)
    return u._replace(bitis_epoch=son), medya


def _liste_yol(ort: Ortam) -> pathlib.Path:
    return pathlib.Path(ort.veri_dizin) / "bekleyenler.json"


def bekleyenler(ort: Ortam) -> dict:
    """Bekleme listesi (§4.5): yerel ve bilgi amaçlıdır; yoksa ya da okunamıyorsa boş."""
    try:
        veri = bm_depo.oku_sikica(_liste_yol(ort))[0]
    except (bm_depo.DepoYok, bm_depo.DepoBozuk):
        return {}
    k = veri.get("kayitlar")
    return k if veri.get("surum") == 2 and isinstance(k, dict) else {}


def _liste_yaz(ort: Ortam, clip: str, u: Uygunluk, medya) -> None:
    an = _canli_saat(ort)()
    sinir = an - LISTE_GUN * GUN_SN

    def fn(m):
        tamam = isinstance(m, dict) and m.get("surum") == 2 and isinstance(m.get("kayitlar"), dict)
        k = {c: r for c, r in (m["kayitlar"] if tamam else {}).items()
             if isinstance(r, dict) and _sayi(r.get("son_epoch")) and r["son_epoch"] >= sinir}
        ilk = k.pop(clip, {}).get("ilk_epoch", an)
        if u.sinif not in ("HAZIR", "YAYINDA"):
            k[clip] = {"sinif": u.sinif, "neden": u.neden, "medya_sha256": medya, "ilk_epoch": ilk,
                       "son_epoch": an, "bitis_epoch": u.bitis_epoch}
        return {"surum": 2, "kayitlar": k}, None
    try:
        bm_depo.kilitli_guncelle(_liste_yol(ort), fn)
    except (bm_depo.DepoBozuk, bm_depo.KilitAlinamadi, OSError):
        pass                                        # liste bilgi amaçlıdır; yaptırım işlenmiş son gündedir (E3)


def uygunluk(o, kayit, simdi=None, *, manifest=None, ort: Ortam | None = None) -> Uygunluk:
    """Klibin sınıfı: ilk eşleşen satır. Her değerlendirme bekleme listesindeki tek satırı günceller (E2)."""
    ort = ort or ortam(simdi=simdi)
    u, medya = _sinifla(o, kayit, ort, manifest)
    _liste_yaz(ort, o["id"], u, medya)
    return u


def _snapshot(source,ort):
    from komixi_render_scratch import current_budget
    budget=current_budget()
    if budget is not None:
        if getattr(ort,"scratch_budget",None) is not budget:raise RuntimeError('bounded model snapshot scope required')
        return ba.al(source,kok=ort.anlik_kok,simdi=ort.simdi,budget=budget)
    if getattr(ort,"scratch_budget",None) is not None:raise RuntimeError("bounded model snapshot scope ended")
    return ba.al(source,kok=ort.anlik_kok,simdi=ort.simdi)

def ortam(simdi=None, **ek) -> Ortam:
    """Üretim ortamı: işlenmiş ayar, kalıcı veri dizini, gerçek manifest ve saat."""
    import klip_sosyal as ks
    vd = pathlib.Path(ek.pop("veri_dizin", None) or bm.veri_dizini())
    taban = {"veri_dizin": vd, "anlik_kok": None, "manifest_yol": pathlib.Path(os.environ.get("KLIP_MANIFEST") or ks.MANIFEST_YOLU), "calisma": vd / "is",
             "ayar": None, "b_ayar": ks.buyuk_ayar(), "simdi": ks.buyuk_simdi() if simdi is None else simdi,
             "saat": ks.buyuk_simdi if simdi is None else None}     # A/E-01: üretimde canlı, verilen saatle donuk
    from komixi_render_scratch import current_budget
    budget=current_budget()
    if budget is not None:
        ek={**ek,"anlik_kok":budget.root/"bm-snapshots","calisma":budget.root/"bm-work","scratch_budget":budget}
    return Ortam(**{**taban, **ek})


# ---------------------------------------------------------------------------------------------------- yazıcılar (§3.9)
OLAY_TAVANI = 50


def _olay_yol(ort: Ortam) -> pathlib.Path:
    return pathlib.Path(ort.veri_dizin) / "hat-olaylari.json"


def olaylar(ort: Ortam) -> list:
    """Günlük özetin okuduğu hat olayları (son 50): `mod_uyusmazligi` reddi gibi."""
    try:
        k = bm_depo.oku_sikica(_olay_yol(ort))[0].get("olaylar")
    except (bm_depo.DepoYok, bm_depo.DepoBozuk):
        return []
    return k if isinstance(k, list) else []


def _olay(ort: Ortam, olay: str, islem: str, clip: str) -> None:
    def fn(m):
        eski = m.get("olaylar") if isinstance(m, dict) and isinstance(m.get("olaylar"), list) else []
        return {"surum": 1, "olaylar": [*eski, {"olay": olay, "islem": islem, "clip": clip,
                                               "epoch": ort.simdi}][-OLAY_TAVANI:]}, None
    try:
        bm_depo.kilitli_guncelle(_olay_yol(ort), fn)
    except (bm_depo.DepoBozuk, bm_depo.KilitAlinamadi, OSError):
        pass                                        # olay kaydı bilgi amaçlıdır; ret zaten döndü


def mod_tutarli(ort: Ortam) -> bool:
    """Etkin mod (ortam değişkeni dahil) işlenmiş ayara eşit ve açık olmalı; değilse onay/yükleme yazılmaz."""
    return ort.b_ayar is not None and ko.buyuk_mod(ort.b_ayar) and bm.komixi_etkin_mi(ort.b_ayar)


def _yazici(ort: Ortam, islem: str, o) -> bs.Sonuc | None:
    if mod_tutarli(ort):
        return None
    _olay(ort, "mod_uyusmazligi", islem, o["id"])
    return bs.Sonuc.gecici("mod_uyusmazligi")


def kalite(o, ayar=None, esik=None, tekrar=False, *, ort: Ortam | None = None) -> dict:
    """`klip_yayin.kalite_denetle` erken dalı: hattın sonucu sözlük olarak. Çağıranın `esik`i kullanılmaz:
    büyük modda tek eşik işlenmiş ayardadır. GECICI sonuç `gecici: True` taşır ve ret olarak yazılamaz (F6)."""
    ort = ort or ortam()
    s = hat(o, _esik(ort), ort)
    if s.durum is bs.Durum.TAMAM:
        k = s.deger
    elif s.durum is bs.Durum.KALICI:
        k = s.kanit["kalite"]
    else:
        k = {"onay": False, "neden": s.neden, "gecici": True, "puan": 0, "kural": dict(KURAL),
             "gorunurluk": None, "juri": None}
    o["_kalite"] = k
    return k


def _nesil_son(e: dict) -> int:
    onay, b = e.get("onay"), e.get("buyuk")
    return max([n for n in ((onay or {}).get("nesil") if isinstance(onay, dict) else None,
                            (b or {}).get("onay_nesil") if isinstance(b, dict) else None) if ko._nesil(n)], default=0)


KORUNAN = ("instagram", "youtube", "buyuk", "baglanti")


def onay_kaydi(o, yeni, ozet, *, elle, ort: Ortam | None = None, manifest=None) -> bs.Sonuc:
    """Onay yazımı (X2): yalnız `ONAY_GEREK` sınıfındaki klibe, hattın kendi olumlu kararı ve o anki canlı dosyayla;
    her yazım yeni `nesil` ve `muhur` üretir. Sahibin elle onayı geri çekilmiş ya da süresi dolmuş klibi de taşır;
    otomatik onay taşımaz. `yeni`: çağıranın kurduğu kayıt alanları (metin, kaynak, platformlar...)."""
    ort = ort or ortam()
    ret = _yazici(ort, "onay_kaydi", o)
    if ret is not None:
        return ret
    disk = km.oku(ort.manifest_yol)["ogeler"].get(o["id"])
    # read before the class: a single vote that is still allowed then was allowed at the moment sealed here
    zaman = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(_canli_saat(ort)()))
    u, medya = _sinifla(o, disk, ort, manifest, elle=bool(elle))
    if u.sinif != "ONAY_GEREK":
        return bs.Sonuc.gecici(f"sinif:{u.sinif}")
    if elle and ko.tek_oylu({"kalite": u.kalite}):      # the validator accepts it only on the automatic private path
        return bs.Sonuc.gecici("tek_oy_yalniz_otomatik_gizli")
    s = _snapshot(o["mp4"],ort)
    canli = lambda: ba.canli_esit(s.deger, o["mp4"]).deger is True  # noqa: E731  B04: Sonuc[False] onay değildir
    if s.durum is not bs.Durum.TAMAM or s.deger.sha256 != medya or not canli():
        return bs.Sonuc.gecici("medya_degisti")
    karar = lambda e: [(e or {}).get(a) for a in ("onay", "otomatik_red", "youtube")] + [_nesil_son(e or {})]  # noqa: E731

    def fn(e):
        b = (e or {}).get("buyuk")
        bitis, geri = (b.get("oto_son_epoch") if isinstance(b, dict) else None), False
        if isinstance(b, dict) and not _sayi(bitis) and _sayi(u.bitis_epoch):
            try:                                     # F3-08: kaybolan alan, sınıflamanın kanıtıyla aynıysa geri yazılır
                bitis, geri = _kanitli_son(o, ort, False), True
            except KanitOkunamadi:
                return None, None
        if karar(e) != karar(disk) or bitis != u.bitis_epoch or not canli():
            return None, None
        e = e if isinstance(e, dict) else {}
        nesil = _nesil_son(e) + 1
        k = {a: v for a, v in e.items() if a in KORUNAN}
        k.update(copy.deepcopy(yeni))
        k["buyuk"] = {**(e.get("buyuk") if isinstance(e.get("buyuk"), dict) else {}), "onay_nesil": nesil}
        if geri:
            k["buyuk"]["oto_son_epoch"] = bitis
        eski = [{"alan": a, "url": k.pop(a), "nesil": k["buyuk"].get("baglanti_nesil")} for a in ("youtube", "instagram") if k.get(a)]
        if eski:   # B07/O2: önceki neslin bağlantısı yeni onaya geçmez, yalnız geçmişte kalır
            k["buyuk"]["eski_baglanti"] = list(k["buyuk"].get("eski_baglanti") or []) + eski
        k["hesap"] = ko.HESAP
        k["kalite"] = {**{a: v for a, v in u.kalite.items() if a != "baglanti"}, "onay_ozeti": ozet}
        if u.kalite.get("baglanti"):
            k["baglanti"] = dict(u.kalite["baglanti"])          # kenar R → F: okuyucunun inceleme bağı (§3.2/4)
        k["onay"] = {"zaman": zaman, "ozet": ozet, "video_sha256": medya, "medya_sha256": medya,
                     "nesil": nesil, "gizli": True}       # büyük modda her gönderim gizlidir (§3.2)
        if not elle:
            k["onay"]["otomatik"] = k["otomatik"] = True
        else:
            k.pop("otomatik", None)
        k.pop("otomatik_red", None)
        _muhurle(k)
        return k, nesil
    nesil = _manifest_yaz(ort, o["id"], fn, manifest)
    if nesil is None:
        return bs.Sonuc.gecici("karar_degisti")
    uygunluk(o, km.oku(ort.manifest_yol)["ogeler"].get(o["id"]), manifest=manifest, ort=ort)   # liste satırı bayat kalmaz (E2)
    return bs.Sonuc.tamam(nesil)


def yukle(o, ff, uzak, *, sure, ort: Ortam | None = None, manifest=None) -> bs.Sonuc:
    """Yükleme: mod → `uygunluk` (yeniden alım + saklı karar + mühür: M6) → hazırla → uzağa yayınla → taze kayda
    karşı tamamla. Tamamlamadan sonra adım yoktur."""
    ort = ort or ortam()
    ret = _yazici(ort, "yukle", o)
    if ret is not None:
        return ret
    disk = km.oku(ort.manifest_yol)["ogeler"].get(o["id"])
    u, medya = _sinifla(o, disk, ort, manifest)
    if u.sinif != "HAZIR":
        return bs.Sonuc.gecici(f"sinif:{u.sinif}")
    s = _snapshot(o["mp4"],ort)
    if s.durum is not bs.Durum.TAMAM or s.deger.sha256 != medya:
        return bs.Sonuc.gecici("medya_degisti")
    once = km.oku(ort.manifest_yol) if manifest is not None else None
    s = km.yayinla(o["id"], s.deger, o["mp4"], ff, uzak, yol=ort.manifest_yol,
                   kok=pathlib.Path(ort.calisma) / "yuklenecek", sure=sure, ayar_oku=ort.b_ayar_oku, simdi=ort.simdi)
    if manifest is not None:                      # yayın birden çok yazım yapar: yalnız bu kayıt değiştiyse kopya güncel sayılır
        disk = km.oku(ort.manifest_yol)
        baska = lambda m: {a: v for a, v in m["ogeler"].items() if a != o["id"]}  # noqa: E731
        if o["id"] in disk["ogeler"]:
            manifest.setdefault("ogeler", {})[o["id"]] = disk["ogeler"][o["id"]]
        if manifest.get("rev", 0) == once.get("rev", 0) and baska(once) == baska(disk):
            manifest["rev"] = disk.get("rev", 0)
    return s


def red_yaz(o, kalite, *, otomatik=False, ort: Ortam | None = None, manifest=None) -> bool:
    """F6: kalıcı ret yalnız kanıtla yazılır. Verilen sözlüğe güvenilmez: saklı aşama kayıtlarından varılan sonuç
    aynı imzalı kalıcı ret olmalıdır. Sahibin geri çekmesi (`otomatik_red: true`) ezilmez."""
    ort = ort or ortam()
    if not (isinstance(kalite, dict) and kalite.get("onay") is False and not kalite.get("gecici")
            and ko._hex(kalite.get("medya_sha256")) and ko._hex(kalite.get("karar_imza")) and kalite.get("asamalar")):
        return False
    s = hat(o, _esik(ort), ort, kuru=True)
    if s.durum is not bs.Durum.KALICI or any(s.kanit[a] != kalite[a] for a in ("medya_sha256", "karar_imza")):
        return False
    import klip_sosyal as ks
    kanit = s.kanit
    sinir = max([kj.koltuk_esigi(oy, _esik(ort), ort.b_ayar) for oy in _koltuklar(kanit["kalite"]) if "min_puan" in oy],
                default=None)

    def fn(e):
        e = e if isinstance(e, dict) else {"tur": "klip", "paket": o.get("goreli")}
        if e.get("otomatik_red") is True:
            return None, False
        e.update(kalite=kanit["kalite"], otomatik_red={
            "zaman": ks.simdi_iso(), "neden": s.neden, "medya_sha256": kanit["medya_sha256"],
            "asama": kanit["asama"], "anahtar": kanit["anahtar"], **({} if sinir is None else {"claude_min_puan": sinir})})
        if otomatik:
            e["otomatik"] = True
        e.pop("onay", None)
        return e, True
    return _manifest_yaz(ort, o["id"], fn, manifest)


def _koltuklar(kalite) -> list:
    juri = kalite.get("juri") if isinstance(kalite, dict) else None
    koltuklar = juri.get("koltuklar") if isinstance(juri, dict) else None
    return [oy for oy in koltuklar.values() if isinstance(oy, dict)] if isinstance(koltuklar, dict) else []


def _yukselen_sinir_reddi(o, kayit, u: Uygunluk, ort: Ortam, manifest) -> None:
    """A raised `claude_min_puan` refuses a clip that passed under the old one. The refusal is written down here, so
    lowering the setting again does not bring the clip back. A clip already on YouTube is left alone."""
    kayit = kayit if isinstance(kayit, dict) else {}
    kalite = u.kalite if u.sinif == "REDDEDILDI" else kayit.get("kalite") if u.sinif == "YAYINDA" and not kayit.get("youtube") else None
    genel = _esik(ort)
    if any(_sayi(oy.get("min_puan")) and _sayi(oy.get("puan"))
           and max(oy["min_puan"], _ret_tabani(kayit, oy)) <= oy["puan"] < kj.koltuk_esigi(oy, genel, ort.b_ayar)
           for oy in _koltuklar(kalite)):
        s = hat(o, genel, ort, kuru=True)
        if s.durum is bs.Durum.KALICI:
            red_yaz(o, s.kanit["kalite"], ort=ort, manifest=manifest)


def _tur(ort: Ortam, clip: str) -> int:
    return max([g["tur"] for g in bs.oku(ort.veri_dizin)["gecmis"] if g["clip"] == clip], default=0)


def yeni_tur(clip_id, neden, *, ort: Ortam | None = None):
    """Sahip komutları `serbest-birak` / `yeniden-degerlendir`: önce klibin aşama sonuçları yeni turun kimliği
    altında arşivlenir (yinelenebilir), sonra deneme deposu yeni tura geçer (B5). Canlı talep varken None."""
    ort = ort or ortam()
    veri = bs.oku(ort.veri_dizin)
    if any(k["talep"] is not None and k["talep"]["bitis_epoch"] > ort.simdi
           for a, k in veri["kayitlar"].items() if a.startswith(clip_id + "|")):
        return None
    tur = str(_tur(ort, clip_id) + 1)

    def fn(m):
        m = m if isinstance(m, dict) and isinstance(m.get("kayitlar"), dict) else {"surum": 1, "kayitlar": {}}
        arsiv = m.get("arsiv") if isinstance(m.get("arsiv"), dict) else {}
        arsiv[tur] = {**(arsiv.get(tur) or {}), **m["kayitlar"]}
        return {**m, "kayitlar": {}, "arsiv": arsiv}, None
    bm_depo.kilitli_guncelle(_depo_yol(ort, clip_id), fn)
    return bs.yeni_tur(clip_id, neden, veri_dizin=ort.veri_dizin, simdi=ort.simdi)


def kurtarma_yok(o) -> str:
    """`elle_kurtar` erken dalı: büyük modda kurtarma yoktur (T-Y4)."""
    return (f"{o['id']}: büyük modda kurtarma yok. Reddedilen klip elle yayına alınmaz. Var olan iki komut: "
            f"`yeniden-degerlendir {o['id']}` (klibi yeni turda baştan değerlendirir), "
            f"`onayla {o['id']}` (olumlu kararı olan klibi onaylar).")


# ---------------------------------------------------------------------------------------------------- seçici kapısı (E1)
ESKI_KARAR = ("kalite", "otomatik_red", "onay", "yayinda")


def kimlik(yol) -> str:
    """Klip kimliği paket ya da medya yolundan (uzantıdan bağımsız)."""
    import klip_sosyal as ks
    return ks.klip_id(pathlib.Path(yol))


def aday(o, kayit, *, yeniden=False, manifest=None, ort: Ortam | None = None) -> bool:
    """E1 kapısı: seçici ve onarım/yedek döngüleri önce sınıfı sorar. Yalnız sıradaki klip modele gider; seçici
    onay bekleyen klibi de alır (karar saklıdır, model çağrılmaz). `yeniden`: var olan klibi yeniden inceleyen döngü.
    Eski kararı olan ya da yeniden incelenen klip `backfill` payına işaretlenir (satır 10)."""
    ort = ort or ortam()
    u = uygunluk(o, kayit, manifest=manifest, ort=ort)
    _yukselen_sinir_reddi(o, kayit, u, ort, manifest)
    o["_sinif"] = u.sinif
    o.pop("_oncelik", None)
    if u.sinif == "DEGERLENDIR":
        if yeniden or (isinstance(kayit, dict) and any(kayit.get(a) for a in ESKI_KARAR)):
            o["_oncelik"] = "backfill"
        return True
    return u.sinif == "ONAY_GEREK" and not yeniden


def yeniden_hak(o, sayac: dict, *, ort: Ortam | None = None) -> bool:
    """Tur başına yeniden inceleme tavanı (`klip.goc_yeniden_inceleme_azami`, varsayılan 3); yeni klip sayılmaz."""
    if o.get("_oncelik") != "backfill":
        return True
    ort = ort or ortam()
    n = ((ort.b_ayar or {}).get("klip") or {}).get("goc_yeniden_inceleme_azami", 3)
    n = int(n) if _sayi(n) and n >= 0 else 3
    if sayac.get("yeniden", 0) >= n:
        return False
    sayac["yeniden"] = sayac.get("yeniden", 0) + 1
    return True


# ---------------------------------------------------------------------------------------------------- render ve jüri girişi
def ham_incele(ham_mp4, vod, klip, clip_id, *, son_dosya: bool, ayar=None, oncelik=None,
               ort: Ortam | None = None) -> bs.Sonuc:
    """`yayin_klip` render erken dalı: yazısız ham kesim R tek girişten alınır, Neon R'nin vekilini izler.
    TAMAM(inceleme paketi); sonuç R'ye bağlı aşama kaydıyla saklanır ve son dosyada yalnız R → F kenarıyla geçer.

    `son_dosya` (required, no default): what the CALLER hands over. False = the uncut raw cut R (render branch);
    True = the published file the paket describes, silence edit included (backfill branches). It selects the one
    clock for probe duration, transcript and vote mapping; the probe then fails closed if the bytes disagree."""
    if type(son_dosya) is not bool:
        raise TypeError("son_dosya must be True or False")
    ort = ort or ortam()
    jp = _juri_paketi({"paket": klip})
    if jp is None:
        return bs.Sonuc.gecici("paket_bozuk")
    s = _snapshot(ham_mp4,ort)
    if s.durum is not bs.Durum.TAMAM:
        return s
    o = {"id": clip_id, "paket": klip, "vod": vod, "ayar": ayar, "_oncelik": oncelik}
    k = _Kos(o, s.deger, ort, _esikler(_esik(ort)), jp, _depo_oku(ort, clip_id), False, ham_medya=not son_dosya)
    for ad, uret, saglayicilar in (("prob", _prob, ()), ("inceleme", _inceleme, ("neon", "astra"))):
        s = _asama(k, ad, uret, saglayicilar)
        if s.durum is not bs.Durum.TAMAM:
            return s
    return bs.Sonuc.tamam(s.deger["sonuc"])


def son_dosya_bagla(gecici, hedef, clip_id, kontrol, *, ort: Ortam | None = None) -> bs.Sonuc:
    """M8: render çıktısı önce anlık görüntüye alınır (F); `kontrol(F.yol)` son dosya kanıtını o baytlarda ölçer;
    kenar R → F, F'nin özetiyle bir kez yazılır; `hedef`e yalnız F'nin baytları çıkar."""
    ort = ort or ortam()
    s = _snapshot(gecici,ort)
    if s.durum is not bs.Durum.TAMAM:
        return s
    f = s.deger
    try:
        with ba.kullan(f) as yol:
            olcum = kontrol(yol)
        inc = _depo_oku(ort, clip_id).get("inceleme")
        r = inc["kayit"].get("medya_sha256") if isinstance(inc, dict) and isinstance(inc.get("kayit"), dict) else None
        kenar = None
        if ko._hex(r):
            kenar = {"ham_sha256": r, "mp4_sha256": f.sha256, "kanitli": (olcum or {}).get("kanitli") is True,
                     "neden": (olcum or {}).get("neden")}
            _depo_yaz(ort, clip_id, "baglanti", kenar)
        if getattr(ort,"scratch_budget",None) is not None:ba.cikar(f,hedef,exclusive=True,budget=ort.scratch_budget)
        else:ba.cikar(f,hedef)
    except (ba.AnlikBozuldu, OSError, bm_depo.KilitAlinamadi) as e:
        return bs.Sonuc.gecici(f"son_dosya:{type(e).__name__}")
    return bs.Sonuc.tamam({"baglanti": kenar, "kontrol": olcum, "anlik": f})


def juri(paket, medya, clip_id, ayar=None, *, ort: Ortam | None = None) -> dict:
    """`klip_juri.buyuk_model_denetle` erken dalı: yol yalnız burada, tek girişten (M1) alınır ve hat koşulur."""
    if not (isinstance(clip_id, str) and clip_id):
        return {"onay": False, "neden": "klip_kimligi_yok", "gecici": True, "kural": dict(KURAL)}
    k = kalite({"id": clip_id, "paket": paket, "mp4": medya}, ayar, ort=ort)
    return k.get("juri") or {"onay": False, "neden": k["neden"], "gecici": k.get("gecici") is True, "kural": dict(KURAL)}


# ---------------------------------------------------------------------------------------------------- depo temizliği (§3.6)
def _ozetler(x, kume: set) -> set:
    if isinstance(x, str):
        if len(x) == 64 and not set(x) - set("0123456789abcdef"):
            kume.add(x)
    elif isinstance(x, (dict, list)):
        for y in (x.values() if isinstance(x, dict) else x):
            _ozetler(y, kume)
    return kume


def _referanslar(ort: Ortam, manifest, *, deneme_kilitli=False) -> tuple[set | None, str | None]:
    """Silinmeyecek özetler: bağlantıyla yayınlanmamış ve geri çekilmemiş her kaydın andığı her özet, her bekleme
    satırı ve bu kliplerin deneme kayıtları. Okuma hatası ya da kayıtsız manifest = kanıt yok (`None`, neden)."""
    try:
        disk = km.oku(ort.manifest_yol)        # v4 B02: her zaman taze (kilit altında) okunur
    except bm_depo.DepoBozuk:
        return None, "manifest_okunamadi"
    if manifest is not None and manifest.get("rev", 0) != disk.get("rev", 0):
        return None, "manifest_degisti"
    ogeler = disk.get("ogeler")
    if not isinstance(ogeler, dict) or not ogeler:
        return None, "manifest_bos"
    def yayinlandi(e):
        nesil = (e.get("onay") or {}).get("nesil", 1)
        return bool(e.get("youtube")) and (e.get("buyuk") or {}).get("baglanti_nesil", 1) == nesil
    haric = {c for c, e in ogeler.items() if isinstance(e, dict) and (yayinlandi(e) or e.get("otomatik_red") is True)}
    ref = _ozetler([e for c, e in ogeler.items() if c not in haric], set())
    try:
        _ozetler(bm_depo.oku_sikica(_liste_yol(ort))[0], ref)
    except bm_depo.DepoYok:
        pass
    except bm_depo.DepoBozuk:
        return None, "bekleyen_listesi_okunamadi"
    try:
        ref |= {a.split("|")[1] for a, k in bs.oku(ort.veri_dizin, _kilitli=deneme_kilitli)["kayitlar"].items()
                if a.split("|")[0] not in haric or k.get("talep") is not None}
    except (bs.DepoKapali, bm_depo.DepoBozuk, bm_depo.KilitAlinamadi, OSError):
        return None, "deneme_deposu_kapali"
    return ref, None


def _temizlik_yol(ort: Ortam) -> pathlib.Path:
    return pathlib.Path(ort.veri_dizin) / "anlik-temizlik.json"


def temizlik(ort: Ortam, manifest=None) -> dict:
    """Her hat turunun başında: anlık deponun süresi dolmuş ve referanssız dosyaları silinir. Referans kümesi
    kanıtlanamıyorsa hiçbir şey silinmez; son rapor günlük özet için saklanır ("temizlik atlandı: <neden>")."""
    try:
        with km._kilit(ort.manifest_yol):      # v4 B02: referans toplama silmenin sonuna kadar yazıcılara kapalı
            with bm_depo.kilit(bm_depo.kilit_yolu(_liste_yol(ort)), bs.KILIT_BEKLE_SN):
                with bm_depo.kilit(bm_depo.kilit_yolu(bs._yol(ort.veri_dizin)), bs.KILIT_BEKLE_SN):
                    ref, neden = _referanslar(ort, manifest, deneme_kilitli=True)
                    r = ba.temizle(ref, simdi=ort.simdi, kok=ort.anlik_kok)
    except bm_depo.KilitAlinamadi:
        ref, neden = None, "manifest_kilidi"
        r = ba.temizle(None, simdi=ort.simdi, kok=ort.anlik_kok)
    if ref is None:
        r["neden"] = neden
    kisa = {"epoch": ort.simdi, "atlandi": r["atlandi"], "neden": r["neden"], "silinen": len(r["silinen"]),
            "silinen_bayt": r["silinen_bayt"], "hata": r["hata"], "referans": len(ref or ())}
    try:
        bm_depo.kilitli_guncelle(_temizlik_yol(ort), lambda m: (kisa, None))
    except (bm_depo.DepoBozuk, bm_depo.KilitAlinamadi, OSError):
        pass                                        # rapor bilgi amaçlıdır
    return r


def son_temizlik(ort: Ortam) -> dict | None:
    try:
        return bm_depo.oku_sikica(_temizlik_yol(ort))[0]
    except (bm_depo.DepoYok, bm_depo.DepoBozuk):
        return None


# ---------------------------------------------------------------------------------------------------- günlük özet (§3.11)
SONRAKI = {"DEGERLENDIR": "sıradaki turda değerlendirilir", "ONAY_GEREK": "`onayla <id>`",
           "BEKLIYOR_DEPO": "depoda yer aç", "BEKLIYOR_KOTA": "kota açılınca kendiliğinden",
           "BEKLIYOR_TEKRAR": "kendiliğinden yeniden denenir", "MEDYA_YOK": "dosyayı onar",
           "TIKANDI": "`yeniden-degerlendir <id>`", "REDDEDILDI": "`yeniden-degerlendir <id>`",
           "SURESI_DOLDU": "`sureyi-ac <id>`", "SESSIZ": "klibi sesli yeniden üret",
           "PAKET_BOZUK": "klibi yeniden üret", "SAHIP_GERI_CEKTI": "`onayla <id>`"}
BEKLEYEN_SINIF = ("BEKLIYOR_DEPO", "BEKLIYOR_KOTA", "BEKLIYOR_TEKRAR", "DEGERLENDIR", "ONAY_GEREK", "MEDYA_YOK")


def ozet(ort: Ortam, ogeler) -> dict:
    """Günlük özetin büyük mod verisi: sınıf başına bekleme (neden + sonraki adım), tıkananlar, sahipsiz videolar,
    depo / temizlik / defter durumu, okunamayan engel olayları ve mod uyuşmazlığı retleri. Hiçbir şey yazmaz."""
    ogeler = ogeler if isinstance(ogeler, dict) else {}
    kayit = {c: e for c, e in ogeler.items() if isinstance(e, dict)}
    satir = sorted(((r.get("ilk_epoch") or 0, c, r) for c, r in bekleyenler(ort).items()
                    if isinstance(r, dict) and r.get("sinif") in SONRAKI and not kayit.get(c, {}).get("youtube")),
                   key=lambda x: x[:2])
    bek: dict = {}
    for _, c, r in satir:                               # sınıfın nedeni en eski satırınkidir
        b = bek.setdefault(r["sinif"], {"adet": 0, "neden": r.get("neden"), "sonraki": SONRAKI[r["sinif"]]})
        b["adet"] += 1
    tutan = [c for _, c, r in satir if r.get("medya_sha256")]
    d = ba.durum(ort.anlik_kok)
    b = kayit.items()
    return {"bekleyen": dict(sorted(bek.items())),
            "bekleyen_klipler": sorted(c for _, c, r in satir if r["sinif"] in BEKLEYEN_SINIF),
            "tikanan": sorted(c for _, c, r in satir if r["sinif"] == "TIKANDI"),
            "sahipsiz_video": [{"clip": c, "url": v.get("url")} for c, e in sorted(b)
                               for v in ((e.get("buyuk") or {}).get("sahipsiz_video") or []) if isinstance(v, dict)],
            "depo": {"duraklatildi": d["duraklatildi"], "neden": d["neden"], "boyut": d["boyut"], "sinir": d["sinir"],
                     "referans": len(tutan), "en_eski": tutan[0] if tutan else None},
            "temizlik": son_temizlik(ort), "defter": bm_defter.durum(ort.veri_dizin, ort.simdi),
            "engel_okunamayan": bm_engel.okunamayanlar(veri_dizin=ort.veri_dizin),
            "mod_uyusmazligi": sum(1 for o in olaylar(ort) if isinstance(o, dict) and o.get("olay") == "mod_uyusmazligi")}
