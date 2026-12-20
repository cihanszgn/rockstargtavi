"""E1: yayındaki ctrl-agame YouTube videosunun başlık / açıklama / etiketlerini düzenler ve geri alır.

Panel komutu (`yayin_guncelle`, `yayin_geri_al`) yayın akışında (GitHub Actions) bu modülle işlenir. Güvenlik sırası:
1. Komut gönderi defterindeki tamamlanmış ctrl-agame YouTube kaydına bağlıdır; Komixi kaydı sır okunmadan reddedilir.
2. Ayarlı kanal kimliği (sosyal/marka-kimlik.json) boşsa sır okunmaz, ağa çıkılmaz.
3. Bağlı hesabın kanalı ve videonun sahibi ayarlı kanal olmalı.
4. Düzenlenen alanların canlı hâli sahibin gördüğüyle aynı olmalı (eşzamanlı düzenleme / geri almada "bu arada değişti").
5. YouTube `videos.update` snippet'i bütünüyle değiştirir: canlı snippet okunur, yalnız düzenlenen alan değiştirilir,
   dokunulmayan yazılabilir alanlar aynen geri gönderilir; yazdıktan sonra okunup karşılaştırılır.
6. Yazma tek denemedir: zaman aşımında yeniden yazılmaz, video okunup gerçek durum bildirilir.

Bu modül silme, yerine koyma, yeniden paylaşma veya görünürlük değiştirme yapmaz. Gönderi defterine yazmaz."""
from __future__ import annotations

import pathlib
import json
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import sys
import urllib.parse
from datetime import date, datetime, timedelta, timezone

_KOK = pathlib.Path(__file__).resolve().parents[1]
for _y in (_KOK, _KOK / "tools"):
    if str(_y) not in sys.path:
        sys.path.insert(0, str(_y))

import sosyal_yayinla as sy  # noqa: E402
from anahtar_kontrol import KIMLIK_YOLU, kimlikleri_oku  # noqa: E402
from panel import paylasim_kurallari as pk  # noqa: E402

YT_API = "https://www.googleapis.com/youtube/v3"
ALAN = {"baslik": "title", "aciklama": "description", "etiketler": "tags"}
ALAN_AD = {"baslik": "başlık", "aciklama": "açıklama", "etiketler": "etiketler"}
YAZILABILIR = ("title", "description", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage")
BIRIM = {"oku": 1, "kanal": 1, "yaz": 50}  # YouTube Data API kota birimi (videos.list / channels.list / videos.update)
KOMIXI = ("Yalnız ctrl-agame YouTube videoları düzenlenebilir; Komixi videoları bu aşamada düzenlenmez. "
          "Hiçbir şey değiştirilmedi.")


def _ileti(metin: str, **yayin) -> dict:
    return {"ileti": metin, "yayin": yayin} if yayin else {"ileti": metin}


def _alan_listesi(alanlar) -> str:
    return ", ".join(ALAN_AD.get(a, a) for a in alanlar)


def _ikinci_pazar(yil: int, ay: int, kacinci: int) -> date:
    ilk = date(yil, ay, 1)
    return ilk + timedelta(days=(6 - ilk.weekday()) % 7 + 7 * (kacinci - 1))


def kota_sifirlanma_saati(an: datetime) -> str:
    """YouTube günlük kotası Pasifik saatiyle gece yarısı sıfırlanır. Türkiye UTC+3 (yaz saati yok):
    ABD yaz saatinde 10:00, kışın 11:00. (Sunucuda saat dilimi verisi olmayabilir; ABD kuralı elle hesaplanır.)"""
    an = an.astimezone(timezone.utc)
    bas = datetime.combine(_ikinci_pazar(an.year, 3, 2), datetime.min.time(), timezone.utc) + timedelta(hours=10)
    bit = datetime.combine(_ikinci_pazar(an.year, 11, 1), datetime.min.time(), timezone.utc) + timedelta(hours=9)
    return "10:00" if bas <= an < bit else "11:00"


KOTA_UST = 3000
ISLEM_BEDELI = BIRIM["kanal"] + 2 * BIRIM["oku"] + BIRIM["yaz"]


def _kota_gunu(an):
    try:
        return an.astimezone(ZoneInfo("America/Los_Angeles")).date()
    except ZoneInfoNotFoundError:  # Windows'ta tzdata kurulu olmayabilir.
        fark = 7 if kota_sifirlanma_saati(an) == "10:00" else 8
        return (an.astimezone(timezone.utc) - timedelta(hours=fark)).date()


def _kota_ayir(sosyal, simdi) -> str:
    """Sonuç dosyası iş akışında saklanır. Başarısız veya belirsiz işlemin payı iade edilmez.
    Döner: "ayrildi" | "kilit" (kilit alınamadı) | "bozuk" (kota kaydında geçersiz değer) | "dolu"."""
    import panel_komut as pc
    yol = sosyal / pc.SONUC_AD
    gun = _kota_gunu(simdi)
    with pc.Kilit(sosyal / ".yayin-kota.kilit") as kilit:
        if not kilit.alindi:
            return "kilit"
        try:
            belge = json.loads(yol.read_text(encoding="utf-8"))
        except FileNotFoundError:
            belge = {"surum": 1, "sonuclar": {}}
        kayitlar = belge.setdefault("yayin_kota", {})
        bugun = kayitlar.setdefault(gun.isoformat(), {})
        # Geçiş günü sırasız eski sonuçların harcamasını bir kez hesaba kat.
        for sid, sonuc in belge.get("sonuclar", {}).items():
            if sonuc.get("sira") or not sonuc.get("yayin"):
                continue
            zaman = pc.zaman(sonuc.get("zaman"))
            if zaman and _kota_gunu(zaman) == gun:
                bugun.setdefault("eski-" + sid, ISLEM_BEDELI)
        if any(type(v) is not int or v <= 0 for v in bugun.values()):
            return "bozuk"
        if sum(bugun.values()) + ISLEM_BEDELI > KOTA_UST:
            return "dolu"
        bugun[uuid.uuid4().hex] = ISLEM_BEDELI
        belge["yayin_kota"] = {g: v for g, v in kayitlar.items() if g >= (gun - timedelta(days=1)).isoformat()}
        pc._yaz(yol, belge)
        return "ayrildi"


def _hata_iletisi(h: Exception, simdi: datetime, yazildi_mi: str = "hiçbir şey yazılmadı") -> str:
    m = str(h).lower()
    if "quotaexceeded" in m or "dailylimitexceeded" in m or "ratelimitexceeded" in m:
        return (f"YouTube'un günlük işlem sınırı doldu; {yazildi_mi}. Sınır Türkiye saatiyle "
                f"{kota_sifirlanma_saati(simdi)}'da sıfırlanır; o saatten sonra yeniden deneyin.")
    if getattr(h, "kota", False):
        return (f"YouTube izni reddetti (anahtar geçersiz ya da yetki eksik); {yazildi_mi}. "
                "Anahtar kontrolünü çalıştırıp sonucu yöneticinize iletin.")
    if getattr(h, "kesin", False):
        return f"YouTube isteği reddetti; {yazildi_mi}. Metni kontrol edip yeniden deneyin."
    return f"YouTube'a ulaşılamadı; {yazildi_mi}. Birkaç dakika sonra yeniden deneyin."


def _on_kontrol(k: dict, kayit: dict, kimlik_yolu) -> tuple[str, dict] | tuple[None, str]:
    """Ağa ve sırra dokunmadan önceki denetim. Hata varsa (durum, ayrıntı), yoksa (None, ayarlı kanal)."""
    if k.get("dil") != "tr" or k.get("ad") != "youtube":
        return "atlandi", _ileti(KOMIXI)
    anahtar = f"{k.get('oge')}|tr|youtube|{k.get('bicim')}"
    rec = kayit.get(anahtar) if isinstance(kayit, dict) else None
    if isinstance(rec, dict) and sy.kayit_hesabi(anahtar, rec) != "tr":
        return "atlandi", _ileti(KOMIXI)
    if not (isinstance(rec, dict) and rec.get("durum") == "tamam" and rec.get("platform") == "youtube"
            and rec.get("kimlik") == k.get("kimlik")):
        return "atlandi", _ileti("Bu video paylaşım kayıtlarında ctrl-agame'den yayınlanmış olarak görünmüyor; "
                                 "hiçbir şey değiştirilmedi. Listeyi yenileyip yeniden seçin.")
    kanal = kimlikleri_oku(pathlib.Path(kimlik_yolu)).get("tr") or ""
    if not kanal:
        return "hata", _ileti("ctrl-agame kanal kimliği ayarlanmamış (sosyal/marka-kimlik.json → "
                              "hesaplar.tr.youtube_kanal_kimligi); hiçbir şey yazılmadı. Önce anahtar kontrolünü "
                              "çalıştırıp çıkan kanal kimliğini bu dosyaya yazdırın.")
    return None, kanal


def _alan(sn: dict, a: str):
    v = sn.get(ALAN[a])
    return [str(x) for x in (v or [])] if a == "etiketler" else str(v or "")


def _kanon(alanlar: dict) -> dict:
    return pk.yt_alan_kanon(alanlar)


class _YT:
    def __init__(self, ag, tok: str):
        self.ag, self.bas, self.birim = ag, {"Authorization": f"Bearer {tok}"}, 0

    def kanal(self) -> list[str]:
        self.birim += BIRIM["kanal"]
        _, c = self.ag.istek("GET", f"{YT_API}/channels?" + urllib.parse.urlencode({"part": "id", "mine": "true"}),
                             basliklar=self.bas)
        return [str(i.get("id")) for i in (c.get("items") if isinstance(c, dict) else None) or [] if isinstance(i, dict)]

    def oku(self, kimlik: str) -> dict | None:
        self.birim += BIRIM["oku"]
        _, c = self.ag.istek("GET", f"{YT_API}/videos?" + urllib.parse.urlencode({"part": "status,snippet", "id": kimlik}),
                             basliklar=self.bas)
        for i in (c.get("items") if isinstance(c, dict) else None) or []:
            if isinstance(i, dict) and i.get("id") == kimlik and isinstance(i.get("snippet"), dict):
                if (i.get("status") or {}).get("privacyStatus") != "public":
                    return None
                return i["snippet"]
        return None

    def yaz(self, kimlik: str, snippet: dict) -> None:
        self.birim += BIRIM["yaz"]
        self.ag.istek("PUT", f"{YT_API}/videos?part=snippet", json_govde={"id": kimlik, "snippet": snippet},
                      basliklar=self.bas)


def _baglan(ag, sir_al, kanal: str) -> tuple[_YT | None, str | None]:
    sir = sir_al()
    if not sir:
        return None, "ctrl-agame YouTube anahtarı bulunamadı; hiçbir şey yazılmadı. Anahtarlar GitHub'a girilmeli."
    yt = _YT(ag, sy.yt_erisim(ag, sir))
    if kanal not in yt.kanal():
        return None, ("Bağlı YouTube hesabı ctrl-agame kanalı değil; hiçbir şey yazılmadı. "
                      "Anahtar kontrolünü çalıştırıp sonucu yöneticinize iletin.")
    return yt, None


def _uygula(yt: _YT, kimlik: str, kanal: str, yeni: dict, onceki_ozet: str, simdi: datetime,
            islem: str) -> tuple[str, dict]:
    """Ortak çekirdek: oku → çakışma denetimi → en az birleştirme → tek yazma → geri okuma."""
    geri = islem == "geri_al"
    sn = yt.oku(kimlik)
    if sn is None:
        return "hata", _ileti("Video herkese açık değil, görünürlüğü doğrulanamadı ya da bulunamadı; hiçbir şey yazılmadı.")
    if sn.get("channelId") != kanal:
        return "hata", _ileti("Bu video ctrl-agame kanalında değil; hiçbir şey yazılmadı.")
    canli = {a: _alan(sn, a) for a in yeni}
    temel = {"islem": islem, "kimlik": kimlik, "alanlar": list(yeni)}
    if pk.yt_alan_ozeti(canli) != onceki_ozet:
        metin = ("Video düzenlemeden sonra başka bir yerden (ör. YouTube Studio) değişti; geri alma yapılmadı, "
                 "güncel metin korunuyor." if geri else
                 "Video siz düzenlerken başka bir yerden (ör. YouTube Studio) değişti; hiçbir şey yazılmadı. "
                 "Sayfayı yenileyip güncel metinle yeniden düzenleyin.")
        return "atlandi", _ileti(metin, **temel, birim=yt.birim)
    if _kanon(canli) == _kanon(yeni):
        return "tamam", _ileti("Video zaten bu hâldeydi; bir şey yazılmadı.", **temel, yazildi=False, birim=yt.birim)
    if not sn.get("categoryId") or not sn.get("title"):
        return "hata", _ileti("YouTube videonun kategori/başlık bilgisini vermedi; güvenli yazılamadığı için "
                              "hiçbir şey yazılmadı.")
    govde = {a: sn[a] for a in YAZILABILIR if a in sn}
    for a, v in yeni.items():
        if a == "etiketler" and not v:
            govde.pop("tags", None)
        else:
            govde[ALAN[a]] = v
    try:
        yt.yaz(kimlik, govde)
    except sy.PaylasimHatasi as h:
        if h.kesin:
            return "hata", _ileti(_hata_iletisi(h, simdi), **temel, birim=yt.birim)
        # Sonuç bilinmiyor: yeniden YAZILMAZ; video okunup gerçek durum söylenir.
        try:
            sn2 = yt.oku(kimlik)
        except sy.PaylasimHatasi:
            sn2 = None
        if sn2 is None:
            temel.pop("kimlik")
            return "elle_bak", _ileti("YouTube cevap vermedi ve video okunamadı; değişikliğin yazılıp yazılmadığı "
                                      "bilinmiyor. Tekrar göndermeyin; videoyu YouTube Studio'dan kontrol edin.",
                                      **temel, birim=yt.birim)
        simdiki = {a: _alan(sn2, a) for a in yeni}
        if _kanon(simdiki) == _kanon(canli):
            return "hata", _ileti("YouTube cevap vermedi; değişiklik yazılmadı. Birkaç dakika sonra yeniden deneyin.",
                                  **temel, birim=yt.birim)
        if _kanon(simdiki) != _kanon(yeni):
            return "elle_bak", _ileti("YouTube cevap vermedi ve video beklenmedik bir hâlde; tekrar göndermeyin, "
                                      "videoyu YouTube Studio'dan kontrol edin.", **temel,
                                      birim=yt.birim)
    else:
        try:
            sn2 = yt.oku(kimlik)
        except sy.PaylasimHatasi:
            sn2 = None
        if sn2 is None:
            temel.pop("kimlik")
            return "elle_bak", _ileti("Değişiklik YouTube'a gönderildi ama doğrulama okuması yapılamadı; "
                                      "videoyu YouTube Studio'dan kontrol edin.", **temel, yazildi=True, birim=yt.birim)
    farkli = [a for a in yeni if _kanon({a: _alan(sn2, a)}) != _kanon({a: yeni[a]})]
    elle = {ALAN[a] for a in yeni}
    kayip = [a for a in YAZILABILIR if a not in elle and sn.get(a) != sn2.get(a)]
    if farkli or kayip:
        parca = []
        if farkli:
            parca.append(f"YouTube şu alanı farklı kaydetti: {_alan_listesi(farkli)}")
        if kayip:
            parca.append(f"dokunulmayan alan değişti: {', '.join(kayip)}")
        return "elle_bak", _ileti("Değişiklik yazıldı ama sonuç beklenenden farklı (" + "; ".join(parca) + "). "
                                  "Videoyu YouTube Studio'dan kontrol edin.", **temel, yazildi=True, onceki=canli,
                                  sonraki={a: _alan(sn2, a) for a in yeni}, birim=yt.birim)
    metin = (f"Geri alındı: {_alan_listesi(yeni)} eski hâline döndü." if geri else
             f"YouTube videosu güncellendi: {_alan_listesi(yeni)}. Değişiklik birkaç dakika içinde herkese görünür; "
             "yanlışsa 'Geri al' ile eski hâline döndürebilirsiniz.")
    return "tamam", _ileti(metin, **temel, yazildi=True, onceki=canli, sonraki=yeni, birim=yt.birim)


def _calistir(k, kayit, kimlik_yolu, sir_al, ag, dry_run, simdi, hazirla) -> tuple[str, dict]:
    simdi = simdi or datetime.now(timezone.utc)
    durum, kanal = _on_kontrol(k, kayit, kimlik_yolu or KIMLIK_YOLU)
    if durum:
        return durum, kanal
    hata, yeni, onceki_ozet, islem = hazirla()
    if hata:
        return hata
    if dry_run:
        return "atlandi", _ileti("Deneme turu: YouTube'a dokunulmadı.")
    try:
        ayrildi = _kota_ayir(pathlib.Path(kimlik_yolu or KIMLIK_YOLU).parent, simdi)
    except (OSError, ValueError, TypeError, AttributeError):
        return "hata", _ileti("Düzenleme kotası kaydedilemedi. YouTube'a istek gönderilmedi.")
    if ayrildi == "kilit":
        return "atlandi", _ileti("Düzenleme kotası kaydı şu an başka bir işlem tarafından kullanılıyor (kilit "
                                 "alınamadı). YouTube'a istek gönderilmedi; birkaç dakika sonra yeniden deneyin.")
    if ayrildi == "bozuk":
        return "hata", _ileti("Düzenleme kotası kaydı bozuk (bugünkü kayıtta geçersiz değer var). Çift harcama "
                              "riskine karşı YouTube'a istek gönderilmedi; sosyal/panel-komut-sonuc.json "
                              "dosyasındaki yayin_kota bölümüne bakılmalı.")
    if ayrildi != "ayrildi":
        return "atlandi", _ileti("Günlük 3.000 birimlik düzenleme kotasından pay ayrılamadı. "
                                 f"Türkiye saatiyle {kota_sifirlanma_saati(simdi)} sonrasında yeniden deneyin.")
    try:
        yt, sorun = _baglan(ag, sir_al, kanal)
        if sorun:
            return "hata", _ileti(sorun)
        return _uygula(yt, k["kimlik"], kanal, yeni, onceki_ozet, simdi, islem)
    except sy.PaylasimHatasi as h:  # yazmadan önceki okuma/anahtar hatası: hiçbir şey yazılmadı
        return "hata", _ileti(_hata_iletisi(h, simdi))


def yayin_guncelle(k: dict, *, kayit: dict, kimlik_yolu=None, sir_al, ag, dry_run: bool = False,
                   simdi: datetime | None = None) -> tuple[str, dict]:
    def hazirla():
        alanlar = k.get("alanlar")
        if not isinstance(alanlar, dict) or not alanlar:
            return ("hata", _ileti("Düzenlenecek alan yok; hiçbir şey yazılmadı.")), None, None, None
        hatalar = pk.yt_metin_hatalari(alanlar)
        if hatalar:
            return ("hata", _ileti(" ".join(hatalar) + " Hiçbir şey yazılmadı.")), None, None, None
        if pk.yt_alan_ozeti(alanlar) != k.get("metin_ozeti"):
            return ("hata", _ileti("Komuttaki metin onaylanan metinle aynı değil; hiçbir şey yazılmadı. "
                                   "Paneli yenileyip yeniden düzenleyin.")), None, None, None
        return None, dict(alanlar), str(k.get("onceki_ozet") or ""), "guncelle"
    return _calistir(k, kayit, kimlik_yolu, sir_al, ag, dry_run, simdi, hazirla)


def yayin_geri_al(k: dict, *, kayit: dict, kimlik_yolu=None, sir_al, ag, sonuclar: dict, dry_run: bool = False,
                  simdi: datetime | None = None) -> tuple[str, dict]:
    def hazirla():
        neden = pk.yayin_geri_engeli(sonuclar, k.get("hedef"), k.get("kimlik"), k.get("oge"), k.get("id"))
        if neden:
            return ("atlandi", _ileti(neden)), None, None, None
        y = sonuclar[k["hedef"]]["yayin"]
        return None, dict(y["onceki"]), pk.yt_alan_ozeti(y["sonraki"]), "geri_al"
    return _calistir(k, kayit, kimlik_yolu, sir_al, ag, dry_run, simdi, hazirla)


TURLER = ("yayin_guncelle", "yayin_geri_al")


def komut_yurut(k: dict, *, kok, ag, dry_run: bool, simdi: datetime, sir_al) -> tuple[str, dict]:
    """sosyal_yayinla.main içindeki panel komut dağıtımı. Gönderi defteri yalnız okunur; yalnız ctrl-agame sırrı istenir."""
    import panel_komut
    sosyal = pathlib.Path(kok) / "sosyal"
    try:
        kayit = json.loads((sosyal / "gonderilenler.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kayit = {}
    ortak = {"kayit": kayit, "kimlik_yolu": sosyal / "marka-kimlik.json", "sir_al": sir_al, "ag": ag,
             "dry_run": dry_run, "simdi": simdi}
    if k.get("tur") == "yayin_geri_al":
        return yayin_geri_al(k, sonuclar=panel_komut.sonuclari_oku(sosyal), **ortak)
    return yayin_guncelle(k, **ortak)
