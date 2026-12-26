# Sosyal hesap kurulumu: Cio'nun yapacakları

Sistem kurulu. Haber hattı teyitli oyun haberlerini siteye ekliyor; GitHub iki saatte bir 17. dakikada
paylaşım kuyruğunu işler (`17 */2 * * *`, UTC). GitHub zamanlı işleri gecikebilir; bu bir dakika garantisi değildir.
Her gönderi sitedeki ilgili sayfaya bağlanır. Haber sayfası, ziyaretçinin tarayıcı diline
(TR, EN, FR veya ES) kendiliğinden geçiyor.

Senin yapacağın tek şey hesapları açıp anahtarları kurulum yardımcısına yapıştırmak.
Yardımcı anahtarları dener, doğruysa GitHub'a gizli olarak kaydeder.

> **Askıda:** X ve Reddit bölümleri ileride açmak için duruyor; Instagram ve YouTube açık (`sosyal/ayarlar.json`).

**Durum:** Site yedi dilde (TR, EN, ES, FR, DE, NL, ZH) yayınlanır. **Tek hesap, çok dil (Cio'nun kararı,
17 Kasım 2026):** tek Instagram hesabı (`IG_TR_*`, @ctrlagame) ve tek YouTube kanalı (`YT_TR_*`) bütün dillerin
Reels ve Shorts videolarını paylaşır; dil başına ayrı hesap gerekmez. Düzen `sosyal/ayarlar.json` içindedir:

- `hesap_esleme.instagram` / `hesap_esleme.youtube`: hangi dilin hangi hesaptan çıkacağı (şimdi en, es, fr, de, nl, zh
  hepsi `tr` hesabına). Bir dile ileride kendi hesabı açılıp `IG_EN_*` / `YT_EN_*` anahtarları girilirse o dil
  kendiliğinden kendi hesabına döner; eşlemeyi silmek gerekmez.
- `ortak_hesap_bicimleri` (`["reel","short"]`): yabancı dil yalnız Reels ve Shorts olarak çıkar. Instagram görsel
  gönderisi Türkçe kalır; yabancı dile de görsel istenirse `"gorsel"` bu listeye eklenir.
- Günlük sınırlar HESAP başınadır, diller toplanır: Instagram görsel 4, Reels 6, Shorts 8
  (`gunluk_en_fazla`); her çalışmada hesap başına en çok 1 gönderi (`calisma_basina_en_fazla`).
- Türkçe payı: `ana_dil_en_az` Türkçeye günde en az 3 Reels ve 3 Shorts ayırır; `ana_dil_payi_serbest_saat`
  (UTC 19) geçince Türkçe adayı yoksa kalan haklar yabancı dillere açılır. Yabancı dillerde sıra
  `hesap_dil_sirasi` ile döner (en, es, fr, de, nl, zh; en uzun süredir paylaşılmayan dil önce); aynı haberin dil
  sürümleri art arda gitmez (`ayni_konu_ara_saat`). GTA VI önceliği dil ve platform başına eskisi gibi çalışır.
- Kayıt anahtarı `konu|dil|platform|bicim` dil ayrımını korur; ortak hesaptan çıkan kayda `hesap: tr` yazılır.
- Dil alanları: YouTube `snippet.defaultLanguage` ve `defaultAudioLanguage` video diline eşit, başlık, açıklama ve
  etiket o dildedir (kaynak: developers.google.com/youtube/v3/docs/videos, 17 Kasım 2026). Instagram altyazısı ve
  etiketleri de o dildedir; tek dilli gönderide başka dil karışmaz.

Not (2026-11-17): Instagram tek gönderiyi bölgeye göre farklı dilde gösteremez; bu yüzden yabancı dil ayrı Reels
olarak, kendi dilinde yayınlanır. Aşağıdaki "Global Instagram hesabı" bölümü şu an kullanılmayan `instagram_icerik`
ayarını anlatır.

**E-posta ipucu:** her hesap ayrı e-posta ister. Gmail'de `adın+gtatr@gmail.com` gibi `+`
eklenmiş adresler aynı kutuya gelir; çoğu site bunu kabul eder.

Menü adları değişmiş olabilir. Bir adım ekrandakiyle uyuşmazsa ekran görüntüsünü Claude'a
at, birlikte bakarız.

---

## 1. X (Twitter): ASKIDA

1. x.com'da hesabı aç (ad önerisi: "GTA VI Rehber" / "Game News Hub").
   - Profilde Ayarlar → Hesabın → **Otomatik hesap (Automated)** etiketini aç. X kuralı
     böyle istiyor.
   - Profil bağlantısına site adresini yaz.
2. **developer.x.com**'a aynı hesapla gir ve geliştirici hesabını oluştur. Bir **Project**
   ve içinde bir **App** aç.
3. App ayarlarında **User authentication settings** → **App permissions: Read and write**.
   - Bu adımı anahtarları üretmeden ÖNCE yap. Sonra yaparsan anahtarları yeniden üretmen
     gerekir.
   - Callback/Website alanına site adresini yazabilirsin.
4. **Keys and tokens** sekmesinden 4 değeri al: API Key, API Key Secret, Access Token,
   Access Token Secret.
5. **Ücret:** X API artık kullandıkça ödemeli (kaynak: docs.x.com/x-api/getting-started/pricing,
   2026-11-14 kontrolü).
   - Bağlantılı gönderinin tanesi yaklaşık 0,20 $. Günde 2 gönderi, hesap başına ayda
     ~12 $ eder.
   - Developer Console'da kredi yükle ve **aylık harcama sınırı** koy (ör. 15 $).
   - Daha ucuz seçenek: Claude'a "X bağlantıyı profile koysun" de.
     - Gönderinin tanesi ~0,015 $ olur.
     - Gönderide bağlantı yerine "ayrıntılar profildeki bağlantıda" yazar.

## 2. Reddit: ASKIDA

1. reddit.com'da hesap aç. **İki adımlı doğrulamayı (2FA) açma**, açarsan otomatik giriş
   çalışmaz.
2. Hesabı birkaç gün normal kullan (yorum, oy). Yeni hesapların bağlantıları sık sık
   spam'e düşer.
3. **API izni:** Reddit 2025 sonundan beri yeni API kullanımını önce onaylıyor (ikinci el
   kaynaklar; resmî sayfa kontrol sırasında açılmadı).
   - reddit.com/prefs/apps sayfasına gir. Onay formuna yönlendirirse kullanım amacını
     yaz: "Kendi profilime günde 1-2 oyun haberi bağlantısı paylaşan kişisel betik".
   - Cevap yaklaşık 1 hafta sürebilir.
4. İzin gelince aynı sayfada **create app**.
   - Tür: **script**.
   - redirect uri: `http://localhost:8080`.
   - Uygulama adının altındaki kısa yazı **client id**, "secret" satırı **client secret**.
5. Gönderiler hesabın **kendi profiline** gider, başka topluluklara değil (reklam kuralı
   sorunu olmasın diye).

## 3. Instagram hesabı kurulumu

1. Instagram hesabını aç.
2. Ayarlar → Hesap türü → **Profesyonel hesaba geç**. Üretici (Creator) ya da İşletme
   (Business) seç.
3. Profil bağlantısına haber sayfasını yaz:
   - TR: `https://ctrl-agame.com/oyun-haberleri.html`
   - EN: `https://ctrl-agame.com/en/game-news.html`
   - FR: `https://ctrl-agame.com/fr/actus-jeux.html`
   - ES: `https://ctrl-agame.com/es/noticias-juegos.html`
4. **developers.facebook.com** → My Apps → **Create app**. Tür: Business veya "Other",
   sonra Business.
5. Uygulamaya **Instagram** ürününü ekle → **API setup with Instagram business login** →
   hesabını ekle → hesabın yanındaki **Generate token**.
   - Çıkan uzun yazı erişim anahtarıdır, 60 gün geçerli.
   - Yardımcı onu bu bilgisayarda şifreli saklar ve her pazartesi kendiliğinden uzatır.
   - Bilgisayar 60 gün hiç açılmazsa anahtarı yeniden üretip yardımcıya girmen gerekir.

### Global Instagram hesabı

Mevcut hesap aynı hesaptır; yeni Instagram hesabı veya yeni GitHub Secret açılmaz.
`sosyal/ayarlar.json` içindeki `hesaplar.tr.instagram_icerik` içerik dilini belirler:

```json
"instagram_icerik": {"ana": "en"}
```

Görsel gönderide İngilizce `kart/<id>-en-ig.jpg`, Reels'te haberin hazır/onaylı İngilizce videosu kullanılır.
İngilizce video yoksa Türkçe videoya düşülmez; görsel gönderi seçilebilir. Reels için mevcut hype eşiği korunur.
Açıklama yalnız İngilizcedir (Cio, 2026-11-17: görsel İngilizceyken Türkçe bölüm istenmedi). `"ikinci": "tr"` eklenirse
İngilizce bölümün altına ayırıcıyla Türkçe başlık ve kısa özet gelir. Kaynak adındaki Türkçe niteleme başka dilde atılır
(`sosyal_derle.kaynak_adi`: "Steam resmî duyurusu" → "Steam").
Sonda İngilizce bağlantı çağrısı, İngilizce haber sayfasına mevcut UTM'li adres ve iki dilin tekrarsız etiketleri vardır.
En çok 15 etiket kullanılır; açıklama 2200 karakteri aşarsa önce ikinci dilin, sonra ana dilin metni tam cümlelerden
kısaltılır. Başlıklar ve bağlantı çağrısı korunur. İkinci dil özeti en çok 500 karakterlik tam cümlelerle sınırlıdır.

Hesap dili `tr` kalır: sırlar `IG_TR_USER_ID` / `IG_TR_TOKEN`, kayıt anahtarı `konu|tr|instagram|bicim`, günlük
kotalar ve çalışma başına sınır değişmez. İçerik dili kayıtta ayrıca `icerik_dili` olarak tutulur. Geçmiş Türkçe
kayıtlar silinmez veya İngilizceye taşınmaz; aynı haber global hesapta başka dilde/biçimde yeniden paylaşılmaz.
Reel önceliği korunur; aynı haber ayrı İngilizce ve Türkçe gönderiler olarak paylaşılmaz.
Bekleme adımı ve paylaşım öncesi sayfa kontrolü ana içerik dilini kullanır. YouTube için Türkçe sayfa beklenir.

Başka bir hesap için aynı içerik ayarı kullanılabilir; tanım yoksa içerik dili hesabın dili olur ve eski davranış sürer.
Profil biyografi önerisi `sosyal/profil/global-instagram-biyografi.txt` dosyasındadır (150 karakterin altında).
Biyografiyi yönetici elle uygular; API üzerinden profil değişikliği yapılmaz. Profil bağlantısı İngilizce haber
listesi olabilir: `https://ctrl-agame.com/en/game-news.html`.

Kaynak: Cio'nun 17 Kasım 2026 tarihli global Instagram kararı ve depodaki paylaşım/test kodu.

## 4. Anahtarları gir (her hesap için bir kez)

1. Dosya Gezgini'nde `C:\Cihan.Ai\03-Web\rockstargtavi\sosyal\kurulum.bat` dosyasına çift
   tıkla.
2. **1) Hesap ekle** → dil → platform → istenen değerleri yapıştır. Gizli alanlarda yazı
   görünmez, bu normal.
3. "TAMAM" yazısını gör. Hata çıkarsa ekran görüntüsünü Claude'a at (şifreler görünmez).
4. **2) Hangi hesaplar kurulu?** ile kontrol et.
5. **3) Deneme çalıştırması** gönderi atmadan neyin paylaşılacağını gösterir. Sonucu
   github.com/cihanszgn/rockstargtavi/actions sayfasında görürsün.

## 5. Haber videoları: YouTube Shorts ve Instagram Reels

Videolar kendiliğinden üretilir (`video.yml`) ve sitede haberin üstünde oynar. Yedi dil için üretilir; günlük
kota dil başınadır (her dil için en çok 4 video). Aynı videoyu Instagram Reels'e ve YouTube Shorts'a yollamak için
aşağıdakiler gerekir. Hesabın anahtarı yoksa o hesap atlanır (paylaşım çıktısında "anahtar yok, atlandı" yazar),
site videoları yine çalışır.

Hype puanı `sosyal/ayarlar.json` içindeki `video.hype_esigi` değerine (6) ulaşan haber, geçerli senaryosu ve
onaylı videosu varsa Reels ve Shorts adayıdır. Aynı oyunun farklı haberleri arasında hesap ve platform başına
72 saat, GTA VI için 20 saat beklenir. Üretim sırası aynı aralığı dil başına uygular. Instagram'da her çalışmada
en çok bir gönderi seçilir ve aynı haber Instagram'da ikinci kez paylaşılmaz (`instagram_tek_gonderi`). Uygun Reel
önceliklidir; video alamayan haber (eşik altı ya da oyun aralığına takılan) görsel gönderi alır.

**Instagram Reels için ekstra bir şey yok:** 3. bölümdeki Instagram hesabı yeter. Sonra Claude'a
"Reels'i aç" de (`sosyal/ayarlar.json` içinde o dilin `instagram_reel` değeri `true` olur).

### 5.1 YouTube kanalı ve Google Cloud projesi (bir kez)

Menü adları zamanla değişir. Ekrandakiyle uyuşmayan adım olursa **ekran görüntüsü at,
birlikte bakalım**.

1. youtube.com'da kanalı aç (tek kanal bütün dilleri yayınlar; `hesap_esleme.youtube` bkz. Durum).
   Kanalın bağlı olduğu Google hesabını not et.
2. **console.cloud.google.com** adresine aynı hesapla gir. Üstteki proje seçiciden **Yeni proje**
   aç (ad: "ctrl-agame video").
3. Sol menüden **APIs & Services → Library** (Kitaplık) → **YouTube Data API v3** → **Enable**
   (Etkinleştir).
4. **APIs & Services → OAuth consent screen** (İzin ekranı):
   - Kullanıcı türü **External** (Harici).
   - Uygulama adı ve e-posta alanlarını doldur, kaydet.
   - **ÇOK ÖNEMLİ: Publishing status (Yayın durumu) "In production" olmalı.** "Testing"
     (Test) modunda kalırsa Google yenileme anahtarını **7 günde** öldürür ve paylaşım bir hafta
     sonra sessizce durur. "Publish app" (Uygulamayı yayınla) düğmesine bas. Doğrulama
     isteyen bir uyarı çıkabilir. Yalnız kendi hesabın kullanacağı için doğrulamayı
     beklemeden devam edebilirsin; giriş sırasında "Google bu uygulamayı doğrulamadı"
     uyarısı çıkar, **Advanced → Go to (unsafe)** de.
5. **APIs & Services → Credentials → Create credentials → OAuth client ID**:
   - Application type: **Desktop app**.
   - Çıkan **Client ID** ve **Client secret** değerlerini bir yere kopyala (birazdan
     yapıştıracaksın).
6. Not: yeni kanalın kısa video yükleme kotası günlük sınırlıdır; sistem her dil kanalına günde en çok 4
   Short yükler (`gunluk_en_fazla.youtube`).

### 5.2 Anahtarı yardımcıya ver

1. `C:\Cihan.Ai\03-Web\rockstargtavi\sosyal\kurulum.bat` dosyasına çift tıkla.
2. Menüden **YouTube kanalı bağla (Shorts)** → dil → Client ID ve Client secret'ı yapıştır
   (ekranda görünmez, bu normal).
3. Tarayıcı açılır: kanalın Google hesabıyla gir, **İzin ver**'e bas. Sekmeyi kapat.
4. Yardımcı kanal adını gösterirse doğru demektir. Üç değeri (`YT_<DİL>_CLIENT_ID`,
   `YT_<DİL>_CLIENT_SECRET`, `YT_<DİL>_REFRESH_TOKEN`) GitHub'a gizli yazar.
5. YouTube görünürlüğü `sosyal/ayarlar.json → youtube.gizlilik` ile seçilir (mevcut değer `public`).
   İlk video onayı `data/videolar.json` içindeki mevcut onay düzeniyle ayrıca korunur.
6. Bir dile ayrı Google/YouTube hesabı açmak istersen 2. ve 3. adımı o dil için tekrarla (`YT_<DIL>_*`); o dil kendi kanalına döner.

### 5.3 Azure Speech anahtarı (video sesi için)

1. portal.azure.com'da hesapla gir (ücretsiz katman yeter: ayda 500 bin karaktere kadar).
2. **Create a resource → Speech** (Konuşma hizmeti) → bölge seç (ör. West Europe) → fiyat
   katmanı **Free F0** → oluştur.
3. Kaynağa gir → **Keys and Endpoint**: **KEY 1** ve **Location/Region** (örn. `westeurope`)
   değerlerini al.
4. `kurulum.bat` → **Azure Speech anahtarı ekle** → anahtarı ve bölgeyi yapıştır.
   Yardımcı dener, doğruysa `AZURE_SPEECH_KEY` ve `AZURE_SPEECH_REGION` olarak GitHub'a yazar.
5. Anahtar yoksa videolar üretilmez, site eskisi gibi çalışır.
6. Video sesi dil başına **3 sesli liste**dir (`sosyal/ayarlar.json` → `video.konusmaci`, dil → ses listesi; her listede
   sırayla erkek, **kadın**, erkek). Hangi sesin okuyacağı haber kimliğinden türeyen sabit sayıyla seçilir: aynı haber
   her çalışmada aynı sesi alır, farklı haberler üç sese dağılır. TR listesi `tr-TR-Aydin:MAI-Voice-2.1` (mevcut ses),
   `tr-TR-EmelNeural` (kadın), `tr-TR-AhmetNeural`. Hazır diller: tr, en, es, fr, de, nl, zh. Değiştirmek için o dilin
   satırını düzelt; listede dili tutmayan ses ya da boş liste varsayılan sese düşer. Yerel önizlemede (`--ses edge`)
   Edge'de olmayan MAI sesi atlanır. Azure'da bölgenin ses adını tanımadığı durum (örn. kaldırılmış ad) üretimi durdurur;
   ayarda adı değiştirmek yeter.

### 5.4 Gemini anahtarı (Türkçe video sesi için)

`GEMINI_API_KEY`, **faturalandırması kapalı** (yalnız ücretsiz katman) bir Google AI Studio projesinden alınmalıdır. Kod
projenin faturalandırmasını göremez: açık bir projenin anahtarı girilirse ses istekleri uyarı vermeden ücretli olur.

## 6. Yeni dil hesabı nasıl eklenir

Varsayılan dil hesabında kod veya iş akışı değişikliği gerekmez; yalnız hesabı açıp anahtarı girersin.
Farklı içerik dili veya iki dilli Instagram açıklaması istersen o hesabın `instagram_icerik` ayarını tanımla.

1. O dilin Instagram hesabını (3. bölüm) ve YouTube kanalını (5.1) aç. EN, ES, FR için `sosyal/ayarlar.json`
   içinde `instagram`, `instagram_reel` ve `youtube` zaten `true`; X ve Reddit askıda olduğu için `false`.
2. `kurulum.bat` → **Hesap ekle** → dili ve platformu seç, değerleri yapıştır. Yardımcı anahtarları GitHub'a şu
   adlarla yazar (`<DİL>` = TR, EN, ES veya FR):
   - Instagram: `IG_<DİL>_USER_ID`, `IG_<DİL>_TOKEN`
   - YouTube: `YT_<DİL>_CLIENT_ID`, `YT_<DİL>_CLIENT_SECRET`, `YT_<DİL>_REFRESH_TOKEN`
   - `.github/workflows/sosyal.yml` bu adların dört dil için de olanlarını zaten okur.
3. Sonraki paylaşım çalışmasında o dilin hesabı kendiliğinden devreye girer. **Deneme çalıştırması** (`--dry-run`)
   anahtarı olmayan hesapları "anahtar yok, atlandı" diye listeler; anahtar eklenince o satır kaybolur.
4. Kartlar ve videolar zaten üretildiği için eski görsellerin yeniden üretilmesi gerekmez. Paylaşım penceresi
   (son 3 gün) içindeki haberler yeni hesaba da gider.

## Nasıl çalışıyor (bilgi için)

- Haberler: `data/icerik.json`. Saatlik haber hattı kaynakları teyit edip ekler.
  `tools/sosyal_derle.py` sayfaları, paylaşım görsellerini, RSS'i ve site haritasını üretir.
- Paylaşım: `.github/workflows/sosyal.yml` → `tools/sosyal_yayinla.py`.
  - Son 3 günün paylaşılmamış haberleri önceliklidir; boşluklar aşağıdaki kuyruktan doldurulur.
  - Her hesap/platform için her çalışmada en çok 1 gönderi; günlük görsel Instagram 12, Reels 6, Shorts 8
    (`sosyal/ayarlar.json`; sınır HESAP ve biçim başınadır, ortak hesapta diller toplanır, sosyal yayın günleri UTC'dir).
  - Instagram'da hazır/onaylı Reel önceliklidir, aksi halde görsel seçilir. Reels ve Shorts hype eşiğini korur.
  - Gönderilenler `sosyal/gonderilenler.json`'a yazılır, aynı haber iki kez gitmez.
- Anahtarı girilmemiş hesap atlanır ("anahtar yok, atlandı"). Bir hesap hata verirse GitHub sana "failed" e-postası
  atar; o e-postayı Claude'a göster.
- Videolar: `.github/workflows/video.yml` yeni haberler için (sesi gelmeyenleri her gün 11:23'te yeniden) `tools/video_uret.py` ile video üretir ve
  `data/videolar.json`'a yazar. Paylaşım yalnız video hazır olunca (`sosyal.yml`) Reels/Shorts olarak gider.
  - Her paylaşımdan önce kayda "niyet" yazılır. Yanıtı kaybolan bir paylaşım kendiliğinden yeniden
    DENENMEZ; platformdan sorgulanır, bulunamazsa `sosyal/gonderilenler.json`'da `elle_bak` olur.
    Platformda gönderiye bak: varsa kaydı `tamam` yap, yoksa o kaydı sil, sistem yeniden dener.

## Yedi dil ve YouTube yerelleştirmesi

Dil kaydı `data/diller.json`: tr, en, es, fr, de, nl, zh. Yeni de/nl/zh hesaplarında Instagram, Reels ve YouTube açık; X ve Reddit kapalıdır. Anahtarı olmayan hesap atlanır. Mevcut kanal ve hesap düzeni korunur.

Her yeni dil için GitHub Secrets adları: `IG_DE_USER_ID`, `IG_DE_TOKEN`, `YT_DE_CLIENT_ID`, `YT_DE_CLIENT_SECRET`, `YT_DE_REFRESH_TOKEN`; aynı adlarda DE yerine NL ve ZH kullanılır. `.github/workflows/sosyal.yml` yalnız sır referanslarını taşır; değerler depoya yazılmaz.

Shorts yükleme gövdesi `snippet.defaultLanguage` ile asıl başlık/açıklama dilini, `localizations` ile haberde bulunan diğer dillerin başlık ve açıklamalarını içerir. Basitleştirilmiş Çince kodu `zh-Hans`tır. Her açıklama o dildeki haber bağlantısını kullanır. Bu metadata yerelleştirmesidir; ses parçasını değiştirmez, ülke veya IP sorgulamaz.

Ağsız inceleme: `py tools/sosyal_yayinla.py --dry-run --anahtarsiz-goster`. YouTube için uygun manifest videosu varsa gönderilecek JSON gövdesi, yerelleştirmeler dahil yazdırılır; gerçek yükleme yapılmaz. Birim testi gövdeyi video veya anahtar olmadan da sınar.

Kaynak: 16 Kasım 2026 tarihinde okunan resmî YouTube belgeleri: https://developers.google.com/youtube/v3/docs/videos (`localizations.(key).title`, `localizations.(key).description`, `snippet.defaultLanguage`) ve https://developers.google.com/youtube/v3/docs/videos/insert (`part=snippet,status,localizations`).

Çince kartlar `tools/yazi/NotoSansSC-Regular.otf` ve `NotoSansSC-Bold.otf` kullanır; SIL OFL 1.1 lisansı yanlarındadır. Kaynak: https://github.com/notofonts/noto-cjk/tree/main/Sans/SubsetOTF/SC . Bu fontlar web sayfalarına indirilmez; sayfalar sistem CJK fontlarını kullanır.

## Keşif etiketleri ve sessiz saatler (2026-11-19)

- Etiketleri `tools/sosyal_etiket.py` üretir: oyun adı (ör. `#CounterStrike2`, kısa ad `#CS2`), yazarın konuya özel etiketi, platform (`#PS5`, `#Xbox`...), konu (`#OyunHaberleri`, `#BedavaOyun`, `#OyunFırsatları`) ve en sonda tek genel etiket. `#CTRLA_GAME`, `#Reels`, `#Shorts` üretilmez; şablondaki genel etiketler yazar etiketi sayılmaz.
- Instagram gönderi/Reel başına en çok 5 hashtag kabul eder (Aralık 2025'ten beri); fazlası kırpılır, öncelik oyun adındadır. YouTube açıklamasında 3 hashtag + `#Shorts` gider (ilk 3'ü başlığın üstünde görünür); `snippet.tags` oyun adı, takma adlar, platform ve genel ifadelerle doldurulur; başlık sığarsa sonuna oyun etiketi eklenir.
- Özel yazım gereken oyun (Roma rakamlı ad vb.) `tools/sosyal_etiket.py` içindeki `OZEL` tablosuna eklenir: `"gta vi": ["#GTA6", "#GTAVI"]` (anahtar küçük harfli oyun adı, rakamlı biçim önce). Kısa ad ve takma adlar `data/oyunlar.json`dan gelir.
- Sessiz saat: `ayarlar.json` → `video_sessiz_saat_utc {"bas": 21, "son": 4}` (UTC; Türkiye 00:00-07:00). Bu aralıkta haber hesaplarında Reels/Shorts yayınlanmaz, sıradaki çalışmaya kalır; görsel gönderi ve klip hesabı etkilenmez. Ayarı silmek kısıtı kaldırır.

## Saatlik içerik kuyruğu ve ağsız deneme

`turler` nesnesindeki `haber`, `takvim`, `firsat`, `ucretsiz`, `rehber`, `arsiv` anahtarları
`true/false` ile açılıp kapanır. Sıra: taze haber → kesin tarihli çıkışa 30/14/7/3/1/0 gün
kalmış oyun → en yüksek indirimli uygun fırsat → şu anda ücretsiz oyun → rehber → arşiv.
Haber dışında aynı tür aynı hesapta art arda seçilmez; başka uygun tür yoksa o saat boş kalır.
Takvimde her tarih/kilometre taşı, fırsatta her `dealID`, ücretsiz oyunda her kampanya bir kez;
rehber aynı platform/dilde kayan 14 günde bir kez seçilir. Anahtar biçimi `konu|dil|platform|bicim` korunur.
Arşiv, o platform/dilde hiçbir biçimde paylaşılmamış kalıcı yama/çıkış haberleriyle sınırlıdır;
söylenti, sezon, etkinlik, kampanya içerenler elenir ve metin eski yayın tarihini belirtir.

Fırsat ve tarihsiz ücretsiz fiyat verisi `indirimler.json` / `ucretsiz.json` içinden, en çok 24 saatlik
önbellekten alınır; varsa bitiş tarihi de denetlenir. CheapShark'ın anlık verisi bitiş tarihi sağlamaz;
metin mağazada fiyat kontrolü ister. Epic kampanyasının başlangıç/bitişi ayrıca uygulanır.
Takvim/rehber/oyun kartları `oyun_gorselleri.json` kaydındaki resmî görseli ve küçük kaynak atfını kullanır;
kayıt yoksa veya indirme başarısızsa kapak üretilir. Kartlar 1080×1350 JPEG'dir. Yedi dilde şablon metni,
tam sayfa adresi ve 3–6 etiket kullanılır; sosyal metin üretimi model çağırmaz.

```powershell
py tools/sosyal_yayinla.py --kuru --saat-benzet 24
py tools/sosyal_yayinla.py --kuru --saat-benzet 24 --baslangic 2026-11-16T19:00:00Z
```

Benzetim gerçek kayıt ve veriyi okuyup yalnız bellekte ilerler: sır okumaz, ağ çağırmaz, kayıt yazmaz.
Yalnız TR Instagram/YouTube hesapları varmış gibi davranır; hazır/onaylı olmayan videoyu var saymaz.
Her saatin dil/platform/biçim/tür/id seçimini ve tür sayılarını yazar; Instagram'da boş saat varsa çıkış kodu 1'dir.
Gerçek akış kartları üretir, kaydeder, mevcut Pages yayınının ilgili commit'le bitmesini bekler, sonra paylaşır;
anahtarsız hesapları tek özet satırında atlar. Sonlu kuyruk ve günlük kota saatlik paylaşımı kısıtlayabilir.

Eksik eski haber senaryolarını mevcut yerel Ollama yardımcısıyla küçük partilerde tamamlamak için:

```powershell
py tools/video_geri_doldur.py --kuru --dil tr --en-fazla 1
py tools/video_geri_doldur.py --dil tr --en-fazla 1 --model gemma3-4b
py tools/video_uret.py bekleyenler --dil tr --arsiv --gunluk
```

Gerçek geri doldurma yalnız eksik senaryoyu yazar; mevcut dosyayı ve haber verisini değiştirmez.
`modeller.json` içindeki yerel yardımcı/model çağrısını ve `video_uret.senaryo_hazirla` doğrulamasını kullanır;
bir düzeltme hakkından sonra geçersiz çıktı yazılmaz. Video render/yükleme/paylaşımı çalıştırmaz.
Sonraki video iş akışı kalıcı arşiv senaryolarını da işler; video üretim kotası dil başına 4'tür ve mevcut onay korunur.

## Klip ve derleme paylaşımı (2026-11-18)

Klipler CTRL+A GAME hesaplarından DEĞİL, **ayrı klip kanalından (Komixsi, yalnız YouTube Shorts)** gider; bunun için bir kez kanal bağlanır (aşağıda). Cio'nun onayladığı ve medya sunucusuna yüklenen klipler paylaşılır; akış ve komutlar: `otomasyon/KLIP-HATTI.md` → "Paylaşım". Ayarlar `sosyal/ayarlar.json` → `klip` (günlük sınır, `youtube`, `instagram`, `youtube_kategori`). **Klip sırları (`YT_KLIP_*`) yoksa klipler hiçbir hesaba gitmez** (CTRL+A GAME kanalına ya da Instagram'a düşmez). Instagram klip varsayılan kapalı: açmak için `klip.instagram: true` ve ayrı `IG_KLIP_USER_ID` + `IG_KLIP_TOKEN` sırları gerekir.

### Klip kanalı bağlama (bir kez, Cio)

1. `gh auth status` ile GitHub CLI girişini doğrula (sırlar GitHub'a böyle yazılır; giriş yoksa araç durur).
2. `sosyal\kurulum.bat` çalıştır (çift tıkla). Menüden "YouTube kanalı bağla (Shorts; klip kanalı için KLİP seç)" seçeneğini seç, sonra hesap olarak **KLİP** seç. (Kısayol: `py tools\sosyal_kurulum.py --klip-kanali-bagla`.)
3. Bu bilgisayarda CTRL+A GAME için kayıtlı Google Cloud istemcisi varsa araç "aynısı kullanılsın mı" diye sorar: Enter (evet). Yoksa Client ID ve Client secret'ı yapıştır (ekranda görünmez; 5.1'deki Google Cloud projesi).
4. Tarayıcı açılınca izni **Komixsi kanalının Google hesabıyla** ver (CTRL+A GAME hesabıyla değil). Araç kanal adını gösterir ("Doğru: kanal ...").
5. Araç `YT_KLIP_CLIENT_ID`, `YT_KLIP_CLIENT_SECRET`, `YT_KLIP_REFRESH_TOKEN` sırlarını GitHub'a yazar ve ayarlar.json'da `klip.youtube` değerini açar. İzin yanlışlıkla CTRL+A GAME hesabıyla verilirse araç "OLMADI" der, hiçbir şey kaydetmez; menüyü yeniden aç.
6. Kontrol: menüde "Hangi hesaplar kurulu?" → "KLİP kanalı: youtube ✓". Ardından `py tools/klip_yayin.py yukle --kuru` ve `py tools/sosyal_yayinla.py --dry-run --anahtarsiz-goster` (klipler yalnız `klip` hesabına gider).
7. Gizlilik haber videolarıyla ortak `ayarlar.json` → `youtube.gizlilik` değerinden gelir (şu an `public`: ilk klip doğrudan herkese açık yayınlanır). İlk klibi Studio'da önce görmek istersen bunu Claude'dan `private` yaptırıp sonra geri al. Kuru deneme: `py tools/klip_yayin.py yukle --kuru`, sonra `py tools/sosyal_yayinla.py --dry-run --anahtarsiz-goster`.
