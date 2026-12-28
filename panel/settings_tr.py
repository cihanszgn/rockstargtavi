"""sosyal/ayarlar.json anahtarlarının sade Türkçe açıklamaları ve gruplanması (salt okunur gösterim)."""
from __future__ import annotations

from typing import Any

PLATFORM_AD = {"x": "X (Twitter)", "reddit": "Reddit", "instagram": "Instagram görsel", "instagram_reel": "Instagram Reels",
               "youtube": "YouTube Shorts"}
DIL_AD = {"tr": "Türkçe", "en": "İngilizce", "fr": "Fransızca", "es": "İspanyolca", "de": "Almanca", "nl": "Felemenkçe",
          "zh": "Çince"}

# (grup, açıklama). Anahtar yolu nokta ile; "*" tek bir seviyeyi (dil, platform) karşılar.
ACIKLAMA: dict[str, tuple[str, str]] = {
    "en_eski_gun": ("Genel sınırlar", "Bundan daha eski haberler sosyal medyada paylaşılmaz (gün)."),
    "calisma_basina_en_fazla": ("Genel sınırlar", "Otomasyon her çalıştığında hesap başına en çok bu kadar gönderi atar."),
    "gunluk_en_fazla.*": ("Genel sınırlar", "Bu platformda bir hesaba günde en çok kaç gönderi gider."),
    "haber_disi_gunluk_en_fazla.*": ("Genel sınırlar", "Haber dışı içerik (rehber, arşiv, takvim, fırsat) günde en çok bu kadar paylaşılır; haberlerin hakkını yemez."),
    "ana_dil_en_az.*": ("Genel sınırlar", "Ortak hesapta Türkçe içerik günde en az bu kadar hak alır; kalan haklar diğer dillere döner."),
    "ana_dil_payi_serbest_saat": ("Genel sınırlar", "Bu saatten sonra (UTC) Türkçe aday yoksa ayrılmış hak diğer dillere açılır."),

    "instagram_tek_gonderi": ("Instagram", "Açıksa aynı haber Instagram'da ikinci kez paylaşılmaz."),
    "instagram_haber_yalniz_reel": ("Instagram", "Açıksa haberler Instagram'da Reels olarak çıkar. Videosu 24 saatte hazır olmayan ya da video almayan haber görsel gönderi alır; video başlangıç anından önceki haberler hiç çıkmaz."),
    "instagram_en_az_ara_saat": ("Instagram", "İki Instagram gönderisi arasında en az bu kadar saat beklenir."),
    "instagram_api_surumu": ("Instagram", "Meta (Instagram) arayüzünün kullanılan sürümü. Teknik ayar, değiştirmeye gerek yok."),

    "ayni_konu_ara_saat": ("Zamanlama", "Aynı haberin başka dildeki sürümü, son gönderiden en az bu kadar saat sonra çıkar."),
    "ayni_oyun_ara_saat": ("Zamanlama", "Aynı oyunun farklı haberleri için Reels/Shorts arasında beklenen saat."),
    "ayni_oyun_ara_saat_ana_konu": ("Zamanlama", "Ana konu oyunu (GTA VI) için aynı oyun bekleme süresi (saat)."),
    "video_sessiz_saat_utc.bas": ("Zamanlama", "Gece sessiz saatinin başlangıcı: bu saatten itibaren Reels/Shorts atılmaz."),
    "video_sessiz_saat_utc.son": ("Zamanlama", "Gece sessiz saatinin bitişi: bu saatten sonra video paylaşımı yeniden başlar."),
    "video_en_az_ara_saat": ("Zamanlama", "Aynı hesaba iki video (Reels/Shorts) arasında en az bu kadar saat beklenir."),
    "tercih_saat.*": ("Zamanlama", "Bu biçim yalnız bu Türkiye saatleri arasında paylaşılır (başlangıç ve bitiş dahil). Çok önemli haberler pencere dışına çıkabilir."),

    "hesaplar": ("Hesaplar ve diller", "Hangi dilde hangi platforma paylaşım açık. Kapalı olan yere hiçbir şey gitmez."),
    "hesap_esleme.*": ("Hesaplar ve diller", "Kendi hesabı olmayan dilin içeriği hangi hesaptan çıkar. Boşsa Türkçe hesap kullanılır."),
    "ortak_hesap_bicimleri": ("Hesaplar ve diller", "Ortak (Türkçe) hesaptan başka dillerde yalnız bu biçimler çıkar."),
    "hesap_dil_sirasi": ("Hesaplar ve diller", "Ortak hesapta yabancı dillerin sıra ile hak alma düzeni."),
    "reddit_topluluk": ("Hesaplar ve diller", "Reddit paylaşımı için topluluk listesi (şu an Reddit kapalı)."),
    "x_baglanti": ("Hesaplar ve diller", "X gönderisinde haber bağlantısının nereye konacağı (şu an X kapalı)."),

    "youtube.gizlilik": ("YouTube", "Haber Shorts videoları YouTube'a bu görünürlükle yüklenir (public = herkese açık)."),

    "video.ses": ("Video üretimi", "Haber videolarının seslendirme hizmeti."),
    "video.konusmaci.*": ("Video üretimi", "Bu dildeki videolarda sırayla kullanılan konuşmacı sesleri."),
    "video.yukleme_hedefi": ("Video üretimi", "Üretilen videoların yüklendiği medya sunucusu klasörü."),
    "video.gunluk_en_fazla": ("Video üretimi", "Günde en çok kaç haber videosu üretilir."),
    "video.gemini.diller": ("Video üretimi", "Google Gemini sesiyle okunan diller. Türkçe çıkarılırsa başka ses devreye girmez, video bekler."),
    "video.gemini.konusmaci": ("Video üretimi", "Gemini'de kullanılan ses ve model."),
    "video.gemini.baslangic": ("Video üretimi", "Bu andan önce eklenen haberlere hiçbir sesle video yapılmaz; videosuz kalan bu haberler Instagram'a da çıkmaz."),
    "video.klon.etkin": ("Video üretimi", "Açılırsa haber videolarını Gemini yerine klon ses (Vlk) okur."),
    "video.klon.diller": ("Video üretimi", "Klon ses açıkken onun okuduğu diller."),
    "video.klon.surum": ("Video üretimi", "Kullanılan klon ses modelinin sürümü."),
    "video.klon.kuyruk": ("Video üretimi", "Klon ses işlerinin bırakıldığı sunucu klasörü."),
    "video.klon.bekleme_sn": ("Video üretimi", "Klon ses sonucu için en çok bu kadar saniye beklenir; gelmezse video sonraki çalışmaya kalır."),
    "video.klon.en_az_eslesme": ("Video üretimi", "Klon sesin metinle en az bu oranda eşleşmesi gerekir (1 = tam)."),
    "video.hype_esigi": ("Video üretimi", "Yedek ilgi eşiği: bu puanın altındaki haberlere video üretilmez."),
    "video.hype_esigi_reel": ("Video üretimi", "Reels videosu için gereken en düşük ilgi puanı."),
    "video.hype_esigi_short": ("Video üretimi", "YouTube Shorts için gereken en düşük ilgi puanı."),

    "turler.*": ("İçerik türleri", "Bu içerik türü sosyal medyada paylaşılır mı."),

    "klip.gunluk_en_fazla.*": ("Komixi klipleri", "Komixi hesabında bu platforma günde en çok kaç klip çıkar."),
    "klip.derleme_gunluk_en_fazla": ("Komixi klipleri", "Günde en çok kaç derleme (yatay uzun video) çıkar."),
    "klip.sessiz_saat_utc.bas": ("Komixi klipleri", "Klip sessiz saatinin başlangıcı: bu saatten itibaren klip paylaşılmaz."),
    "klip.sessiz_saat_utc.son": ("Komixi klipleri", "Klip sessiz saatinin bitişi: klipler bu saatten sonra çıkar."),
    "klip.en_az_ara_saat": ("Komixi klipleri", "İki klip yüklemesi arasında en az bu kadar saat beklenir."),
    "klip.youtube": ("Komixi klipleri", "Klipler YouTube Shorts'a gider mi."),
    "klip.instagram": ("Komixi klipleri", "Klipler Instagram'a gider mi (ayrı hesap anahtarı ister)."),
    "klip.youtube_kategori": ("Komixi klipleri", "YouTube kategori numarası: 20 = Oyun, 24 = Eğlence."),
    "klip.otomatik_gizli": ("Komixi klipleri", "Açıksa yeni klipler onay beklemeden YouTube'a gizli yüklenir. Kapalıysa senin onayını bekler. Komixi'de büyük model açıkken bu anahtarın etkisi yok: hakemlerin geçirdiği klip her durumda gizli yüklenir."),
    "klip.otomatik_taze_saat": ("Komixi klipleri", "Otomatik akışta bundan eski klipler alınmaz (saat)."),
    "klip.otomatik_min_konusma_puani": ("Komixi klipleri", "Otomatik seçimde gereken en düşük konuşma puanı."),
    "klip.otomatik_kufurlu_izin": ("Komixi klipleri", "Küfür içeren klipler otomatik akışa girebilir mi."),
    "klip.otomatik_min_sohbet_puani": ("Komixi klipleri", "Sohbet (chat) tepkisi için en düşük puan. 0 = bu kontrol kapalı."),
    "klip.otomatik_yayinci_basina": ("Komixi klipleri", "Bir yayıncıdan günde en çok kaç klip otomatik seçilir."),
    "klip.gizli_gunluk_en_fazla": ("Komixi klipleri", "Günde en çok kaç gizli klip yüklenir."),
    "klip.gizli_calisma_basina_en_fazla": ("Komixi klipleri", "Her çalışmada en çok kaç gizli klip yüklenir."),
    "klip.komixi_gunluk_toplam": ("Komixi klipleri", "Komixi kanalına günde açık + gizli toplam en çok kaç Shorts gider."),
    "klip.juri_min_puan": ("Komixi klipleri", "Komik an jürisinde bir klibin geçme puanı. Her hakem kendi sınırını geçmeli. İkinci hakem yokken ne olacağını \"Claude'un tek oyu yetsin mi\" ayarı belirler."),
    "klip.otomatik_kuyruk_gun": ("Komixi klipleri", "Günlük sınıra takılan klip sırada en çok bu kadar gün bekler."),

    "buyuk_model.komixi_etkin": ("Yapay zekâ kullanımı", "Komixi işlerinde büyük yapay zekâ modeli kullanılır mı."),
    "buyuk_model.neon_gunluk_tavan": ("Yapay zekâ kullanımı", "Gemini modeline günde en çok kaç istek gider."),
    "buyuk_model.astra_gunluk_tavan": ("Yapay zekâ kullanımı", "Astra modeline günde en çok kaç istek gider. Yayın tarama Komixi payının en çok yarısını kullanır, kalanı klip puanlamasına kalır."),
    "buyuk_model.claude_yedek": ("Yapay zekâ kullanımı", "Gemini'nin hakkı bitince Komixi işini Astra ile Claude sürdürsün mü. Klibe önce Astra, sonra ikinci hakem olarak Claude oy verir; Astra da yoksa ilk oyu Claude verir. İkinci hakem yoksa klip bekler. Yayın taramada da önce Astra, sonra Claude denenir. Gemini geri gelince yine o kullanılır."),
    "buyuk_model.claude_gunluk_tavan": ("Yapay zekâ kullanımı", "Komixi için Claude'a günde en çok kaç istek gider. Yayın tarama bunun en çok yarısını kullanır. Bu istekler Gemini'nin sayacından düşmez."),
    "buyuk_model.claude_min_puan": ("Yapay zekâ kullanımı", "Komixi'de Claude'un verdiği oy en az kaç puanla geçer. \"Yok\" yazıyorsa genel jüri eşiği geçerlidir. En az 5, en çok genel eşik kadar olur; diğer hakemlerin eşiği değişmez. Yükseltilirse henüz yüklenmemiş klipler de elenebilir, düşürülürse elenmiş klip geri gelmez."),
    "buyuk_model.claude_tek_oy": ("Yapay zekâ kullanımı", "Astra'nın da Gemini'nin de hakkı doluyken klip yalnız Claude'un oyuyla gizli yüklensin mi. Kapalıyken klip ikinci hakemi bekler. Yalnız Claude'un geçme puanı ayarlıysa çalışır; ikinci hakem cevap verdiyse onun oyu yine gerekir. Hakemlerden biri 6 saat içinde dönecekse ya da ne zaman döneceği belli değilse klip yine bekler. Kredisi bitmiş Gemini API beklenmez. Klip YouTube'da gizli kalır, açmak sana aittir."),
    "buyuk_model.biten_yayin": ("Yapay zekâ kullanımı", "Bitmiş Kick yayınlarından da klip çıkarılsın mı (canlıda kaçan anlar için)."),
    "buyuk_model.tur_suresi": ("Yapay zekâ kullanımı", "Komixi klip turu bu kadar saatten sonra yeni yayına başlamaz; kalan yayıncılar sonraki tura kalır. En çok 6."),
    "buyuk_model.oncelik_paylari.*": ("Yapay zekâ kullanımı", "Bu işin günlük yapay zekâ hakkından alabileceği en büyük pay (1 = hepsi)."),
    "buyuk_model.oncelik_tabanlari.*": ("Yapay zekâ kullanımı", "Bu işe her gün ayrılan en küçük pay (0 = ayrılmaz)."),
}

# Ayar satırının kısa Türkçe adı (ham anahtar yerine). "*" seviyesinin adı ALT_AD'dan eklenir.
BASLIK: dict[str, str] = {
    "en_eski_gun": "En eski haber yaşı", "calisma_basina_en_fazla": "Bir çalışmada en çok gönderi",
    "gunluk_en_fazla.*": "Günlük en çok gönderi", "haber_disi_gunluk_en_fazla.*": "Haber dışı günlük en çok",
    "ana_dil_en_az.*": "Türkçeye ayrılan en az hak", "ana_dil_payi_serbest_saat": "Türkçe hakkının serbest kaldığı saat",
    "instagram_tek_gonderi": "Instagram'da tek gönderi", "instagram_haber_yalniz_reel": "Haberler yalnız Reels",
    "instagram_en_az_ara_saat": "Instagram gönderi arası", "instagram_api_surumu": "Instagram arayüz sürümü",
    "ayni_konu_ara_saat": "Aynı haber, başka dil arası", "ayni_oyun_ara_saat": "Aynı oyun video arası",
    "ayni_oyun_ara_saat_ana_konu": "Ana oyun (GTA VI) video arası", "video_sessiz_saat_utc.bas": "Video sessiz saati başlar",
    "video_sessiz_saat_utc.son": "Video sessiz saati biter", "video_en_az_ara_saat": "İki video arası",
    "tercih_saat.*": "Paylaşım saatleri", "hesap_esleme.*": "Ortak hesap eşlemesi",
    "ortak_hesap_bicimleri": "Ortak hesaptaki biçimler", "hesap_dil_sirasi": "Ortak hesapta dil sırası",
    "reddit_topluluk": "Reddit toplulukları", "x_baglanti": "X bağlantı yeri", "youtube.gizlilik": "Shorts görünürlüğü",
    "video.ses": "Seslendirme hizmeti", "video.konusmaci.*": "Konuşmacı sesleri", "video.yukleme_hedefi": "Video yükleme klasörü",
    "video.gunluk_en_fazla": "Günlük en çok haber videosu", "video.gemini.diller": "Gemini ses dilleri",
    "video.gemini.konusmaci": "Gemini sesi", "video.gemini.baslangic": "Video başlangıç anı",
    "video.klon.etkin": "Klon sesi kullan (Vlk)", "video.klon.diller": "Klon ses dilleri",
    "video.klon.surum": "Klon ses sürümü", "video.klon.kuyruk": "Klon ses iş klasörü",
    "video.klon.bekleme_sn": "Klon ses bekleme süresi", "video.klon.en_az_eslesme": "Klon ses en az eşleşme",
    "video.hype_esigi": "Video ilgi eşiği (yedek)", "video.hype_esigi_reel": "Reels ilgi eşiği",
    "video.hype_esigi_short": "Shorts ilgi eşiği", "turler.*": "İçerik türü",
    "klip.gunluk_en_fazla.*": "Günlük en çok klip", "klip.derleme_gunluk_en_fazla": "Günlük en çok derleme",
    "klip.sessiz_saat_utc.bas": "Klip sessiz saati başlar", "klip.sessiz_saat_utc.son": "Klip sessiz saati biter",
    "klip.en_az_ara_saat": "İki klip arası", "klip.youtube": "Klipler YouTube'a", "klip.instagram": "Klipler Instagram'a",
    "klip.youtube_kategori": "YouTube kategorisi", "klip.otomatik_gizli": "Otomatik gizli yükleme",
    "klip.otomatik_taze_saat": "Klip tazelik sınırı", "klip.otomatik_min_konusma_puani": "En düşük konuşma puanı",
    "klip.otomatik_kufurlu_izin": "Küfürlü klip izni", "klip.otomatik_min_sohbet_puani": "En düşük sohbet puanı",
    "klip.otomatik_yayinci_basina": "Yayıncı başına günlük klip", "klip.gizli_gunluk_en_fazla": "Günlük en çok gizli klip",
    "klip.gizli_calisma_basina_en_fazla": "Bir çalışmada en çok gizli klip", "klip.komixi_gunluk_toplam": "Komixi günlük toplam Shorts",
    "klip.juri_min_puan": "Komik an jürisi eşiği", "klip.otomatik_kuyruk_gun": "Klip sırada bekleme süresi",
    "buyuk_model.komixi_etkin": "Komixi'de büyük model", "buyuk_model.neon_gunluk_tavan": "Gemini günlük istek tavanı",
    "buyuk_model.claude_yedek": "Gemini bitince Astra ve Claude", "buyuk_model.claude_gunluk_tavan": "Claude günlük istek tavanı",
    "buyuk_model.claude_min_puan": "Claude'un geçme puanı", "buyuk_model.claude_tek_oy": "Claude'un tek oyu yetsin mi",
    "buyuk_model.biten_yayin": "Biten yayından klip", "buyuk_model.tur_suresi": "Klip turunun süresi (saat)",
    "buyuk_model.astra_gunluk_tavan": "Astra günlük istek tavanı", "buyuk_model.oncelik_paylari.*": "En büyük pay",
    "buyuk_model.oncelik_tabanlari.*": "Ayrılan en küçük pay",
}

GRUP_SIRASI = ["Genel sınırlar", "Instagram", "Zamanlama", "Hesaplar ve diller", "YouTube", "Video üretimi",
               "İçerik türleri", "Komixi klipleri", "Yapay zekâ kullanımı", "Diğer"]
BILINMEYEN = "Bu ayar için henüz açıklama yazılmadı."
NOT_AD = {"_aciklama": "Genel açıklama", "_klip_notu": "Klipler", "_instagram_notu": "Instagram",
          "_hesap_esleme_notu": "Ortak hesap eşlemesi", "_video_sessiz_saat_notu": "Video sessiz saati",
          "_tercih_saat_notu": "Paylaşım saatleri", "_ayni_oyun_notu": "Aynı oyun bekleme süresi",
          "_video_hype_notu": "Video ilgi eşiği"}

ALT_AD = {**PLATFORM_AD, **DIL_AD, "voice": "seslendirme", "news": "haber", "komixi": "Komixi", "backfill": "eski içerik",
          "haber": "haber", "takvim": "takvim", "firsat": "fırsat", "ucretsiz": "ücretsiz oyun", "rehber": "rehber",
          "arsiv": "arşiv", "klip": "klip", "derleme": "derleme"}


def _eslesen(yol: str) -> tuple[str, str] | None:
    if yol in ACIKLAMA:
        return ACIKLAMA[yol]
    parcalar = yol.split(".")
    for i in range(len(parcalar) - 1, -1, -1):
        aday = ".".join(parcalar[:i] + ["*"] + parcalar[i + 1:])
        if aday in ACIKLAMA:
            return ACIKLAMA[aday]
    return None


def _utc_tr(saat: Any) -> str:
    if isinstance(saat, int) and not isinstance(saat, bool) and 0 <= saat <= 24:
        return f"{saat:02d}:00 UTC (Türkiye {(saat + 3) % 24:02d}:00)"
    return deger_metni(saat)


def deger_metni(d: Any) -> str:
    if isinstance(d, bool):
        return "Açık" if d else "Kapalı"
    if d is None:
        return "Yok"
    if isinstance(d, float):
        return f"{d:g}".replace(".", ",")
    if isinstance(d, int):
        return str(d)
    if isinstance(d, list):
        return ", ".join(deger_metni(x) for x in d) if d else "Boş"
    if isinstance(d, dict):
        return "Boş" if not d else ", ".join(f"{ALT_AD.get(k, k)}: {deger_metni(v)}" for k, v in d.items())
    return str(d)


def _etiket(yol: str) -> str:
    """Kısa Türkçe ad; bilinmeyen ayarda ham anahtar (tanınsın diye)."""
    if yol in BASLIK:
        return BASLIK[yol]
    parcalar = yol.split(".")
    for i in range(len(parcalar) - 1, -1, -1):
        aday = ".".join(parcalar[:i] + ["*"] + parcalar[i + 1:])
        if aday in BASLIK:
            return f"{BASLIK[aday]} · {ALT_AD.get(parcalar[i], parcalar[i])}"
    return yol


def satirlar(ayar: dict) -> tuple[list[dict], list[dict], dict]:
    """(gruplar, notlar, hesap_matrisi) üretir.

    gruplar: [{ad, satirlar:[{yol, etiket, deger, aciklama}]}]; notlar: [{yol, metin}] (`_` ile başlayan açıklamalar).
    """
    gruplu: dict[str, list[dict]] = {g: [] for g in GRUP_SIRASI}
    notlar: list[dict] = []
    matris: dict = {}

    def ekle(yol: str, deger: Any):
        bulunan = _eslesen(yol)
        grup, aciklama = bulunan if bulunan else ("Diğer", BILINMEYEN)
        metin = _utc_tr(deger) if yol.endswith(("_utc.bas", "_utc.son", "_serbest_saat")) else deger_metni(deger)
        if yol.startswith("tercih_saat.") and isinstance(deger, list) and len(deger) == 2:
            metin = f"Türkiye {deger[0]:02d}:00 – {deger[1]:02d}:00"
        gruplu[grup].append({"yol": yol, "etiket": _etiket(yol), "deger": metin, "aciklama": aciklama,
                             "bilinmiyor": bulunan is None})

    def gez(on: str, d: Any):
        if isinstance(d, dict) and d and on and not _yaprak_mi(on):
            for k, v in d.items():
                gez(f"{on}.{k}", v)
        else:
            ekle(on, d)

    for k, v in ayar.items():
        if k.startswith("_"):
            if isinstance(v, str):
                notlar.append({"yol": k, "metin": v, "baslik": NOT_AD.get(k, k.strip("_").replace("_", " ").capitalize())})
            continue
        if k == "hesaplar" and isinstance(v, dict):
            platformlar: list[str] = []
            for dil_ayar in v.values():
                for p in (dil_ayar or {}):
                    if p not in platformlar:
                        platformlar.append(p)
            matris = {
                "platformlar": [{"anahtar": p, "ad": PLATFORM_AD.get(p, p)} for p in platformlar],
                "diller": [{"anahtar": dil, "ad": DIL_AD.get(dil, dil),
                            "degerler": [bool((v.get(dil) or {}).get(p)) for p in platformlar]} for dil in v],
                "aciklama": ACIKLAMA["hesaplar"][1],
            }
            continue
        if isinstance(v, dict) and v:
            gez(k, v)
        else:
            ekle(k, v)
    gruplar = [{"ad": g, "satirlar": s} for g, s in gruplu.items() if s]
    return gruplar, notlar, matris


def _yaprak_mi(yol: str) -> bool:
    """Değeri sözlük olsa da tek satırda gösterilecek yollar (örn. hesap_esleme.instagram = {})."""
    return yol.startswith("hesap_esleme.") or yol == "reddit_topluluk"
