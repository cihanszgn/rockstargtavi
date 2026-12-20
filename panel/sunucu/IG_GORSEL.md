# Instagram görseli ve sıralı albüm

Özellik varsayılan olarak kapalıdır. Yalnız CTRL+A GAME Türkçe Instagram hesabına, açık bir Paylaş onayıyla çalışır. Tek görsel veya sırasıyla 2–10 JPEG kabul edilir. Instagram açıklaması boşluklar ve etiketlerle birlikte aynen gönderilir. Başlık boş, ayrı etiket listesi boştur. Kapak ve MP4 kullanılmaz.

## Açmadan önce

1. Panel, yazıcı, bilgisayar ajanı ve yayın iş akışını aynı sözleşmeyi destekleyen sürüme birlikte yükseltin. Eski çalışanları ve eski kuyruk tüketicilerini durdurun. Panelde ve bilgisayar ajanında Pillow ile JPEG desteğini doğrulayın. Yayın adımında iş akışının mevcut Pillow kurulumu kullanılır.
2. Özel panel bağlantısını, hesap eşlemelerini, mevcut bilgisayar ajanı yetkisini ve mevcut medya aktarım hedefini doğrulayın. Görsel desteği için ek sır gerekmez. Özel bağlantı için mevcut `PANEL_YAYIN_TS_AUTHKEY`, `PANEL_YAYIN_OKUMA` ve `PANEL_YAYIN_ADRESI` ayarları gerekir. Bilgisayardaki yükleme hedefiyle yayın işçisinin kullandığı HTTPS medya dizini aynı dosyalara ulaşmalıdır. Dizin listeleme kapalı olmalı ve özet adlı dosyalar değiştirilmemelidir.
3. Aşağıdaki bilgisayar aktarım denetimi için izin varsa denetimi yapın. Sonucu diğer bağlantı denetiminden ayrı kaydedin. Güncel bilgisayar ajanı ile panelde `PANEL_IG_GORSEL_V1=1` ayarlayın. GitHub Actions depo değişkeni `PANEL_IG_GORSEL_V1` değerini de `1` yapın. Geçişte yeni komut almayın. Yayın bağlantısını denetleme işini çalıştırın. Bu denetim hesapları ve kimlik doğrulamalı `/ajan/kesit/yayin/hazir` yanıtındaki `surum=1`, hedef özeti ve `ig_gorsel_v1=true` bilgisini karşılaştırır. Bilgisayardaki sürümü, aktarım dizinini veya gerçek Instagram yayınını sınamaz.
4. Denetim başarısızsa yayın kapalı kalmalıdır. Gerçek teslimat, ayrıca `PANEL_YAYIN_ETKIN=1` depo değişkenini ve başarılı özel ağ bağlantısını gerektirir. Görsel desteğini kapatmak için üç yerde de değişkeni kaldırın. Bekleyen işleri panelden iptal edip sonuçlarını doğrulayın. Anahtarı kapatmak komutları silmez ve başlamış bir işlemi geri almaz.

## Aktarım ve doğrulama

Bilgisayar ajanı yalnız etkin komuta ait `/ajan/kesit/yayin-gorsel/{komut}/{sha256}.jpg` adresini mevcut ajan yetkisiyle okur. Önce tüm dosyaları denetler. Sonra her aktarımın hemen öncesinde dosyayı tekrar yetkili yoldan alır. Aktarım bittiğinde tur çağrısından önce yetkiyi yeniden denetler. Özel taslak dizini genel erişime açılmaz. Paylaşım onayından sonra `kesit-<sha256>.jpg` dosyaları genel medya dizinine kopyalanır. İptal, genel dizindeki dosyaları kaldırmaz. Bağlantıyı bilen kişiler, Instagram gönderisi oluşmasa bile bunları indirebilir. İptal anında devam eden kopyalama tamamlanabilir. İzin geri çekilmişse sonraki dosyaya geçilmez. Aynı dosya başka bir gönderide kullanılabileceğinden otomatik silme yapılmaz.

Aktarım geçici olarak kesilirse ajan yeniden denemeden önce komutun ve her dosyanın iznini yeniden doğrular. Aktarım bitmiş ama iş akışı başlatılamamışsa ajan yalnız bu durumu günlüğe yazar. Medya hazırdır, komutu bir sonraki zamanlanmış tur denetler. Bu durumda sırf tur çağrısı başarısız oldu diye dosyalar tekrar yüklenmez.

Her JPEG en fazla 8 MiB, 320–1440 piksel genişliğinde, 0,8–1,91 en-boy oranında, RGB veya gri tonlu ve döndürme gerektirmeyen biçimde olmalıdır. JPEG son işareti (EOI) dosyanın en sonunda olmalıdır. Dosyalar yeniden kodlanmaz. `gorseller` sıralı SHA-256 listesidir. `video_sha256` ve `ham_sha256` uyumluluk için aynı değeri taşır. Bu değer, ASCII olarak kodlanan `ig-jpeg-v1:` önekiyle virgülle birleştirilmiş sıralı özetlerin SHA-256 özetidir.

İşçi genel adresteki baytları önce tüm paket için, ardından her kapsayıcıdan ve son yayın çağrısından hemen önce doğrular. Meta'nın daha sonra indirdiği baytlar bağımsız olarak ölçülemez. Albümde önce her çocuk, ardından aynı sıradaki çocuk kimlikleriyle tek üst kapsayıcı oluşturulur. Yalnız son kapsayıcı yayımlanır.

Her değişiklik öncesinde komut, hesap, nesil, sıra, süre ve iptal denetlenir. Önceki sürüme bağlı defter yazımı doğrulanmadan sonraki çağrı yapılmaz. Defterde açıklama, erişim bilgisi, medya adresi veya kapsayıcı kimliği tutulmaz. `elle_bak` ya da yarım kalmış bir kayıt varsa önce Instagram hesabını ve komut geçmişini karşılaştırın. Otomatik devam veya bütün komutu tekrar çalıştırma yoktur. Doğrulanmış bir gönderinin tekrar paylaşılması yeni bir onay ve önceki nesle bağlı tek kullanımlık izin gerektirir.

Rezervasyondan önce iptal bilgisi okunamazsa komut bekler. Rezervasyondan sonra, son yayın çağrısı yapılmadan iptal doğrulanırsa sonuç `iptal`, iptal bilgisi okunamazsa `gonderilmedi` olur. Bu iki durumda da işçi deftere `durdu` yazar. Bu kayıt doğrulanırsa yeni onay verilebilir. Kapsayıcı oluşturmak tek başına gönderiyi yayımlamaz. Son yayın isteğinin sonucu veya defter kaydı belirsizse otomatik deneme yapılmaz.

## İsteğe bağlı bilgisayar aktarım denetimi

**Bu denetim gerçek bir dosyayı herkese açık dizine yükler.** Önce hedefi ve izni doğrulayın. Güncel ajanı çalıştıran bilgisayarda, aynı aktarım ayarlarıyla ve proje kökünde, yalnız kalıcı bir deneme dosyasının genel erişime açılmasına açıkça izin verildiyse çalıştırın.

```powershell
py tools/panel_ajan.py gorsel-denetle --genel-deneme-onayi
```

Onay seçeneği verilmezse yükleme yapılmaz. Komut, özellik açılmadan çalışabilir. Ajan rastgele piksellerden 320×320 gri bir JPEG üretir. Mevcut SCP hedefine (`KLIP_YUKLEME_HEDEFI` veya varsayılan hedef) özet adıyla yükler. Ardından varsayılan HTTPS medya dizininden yönlendirme kabul etmeden indirir ve JPEG biçimini ve SHA-256 özetini doğrular. Her çalıştırmada yeni bir dosya genel dizinde kalabilir. Özel taslak, panel işi veya Instagram hesabı kullanılmaz. Paylaşım turu başlatılmaz.

Çıkış kodu 0, yalnız bu bilgisayardan aktarılan deneme dosyasının aynı baytlarla HTTPS üzerinden okunabildiğini gösterir. Farklı bir medya adresi desteklenmez. Hata durumunda (çıkış kodu 1) özelliği açmayın. İzin yoksa komutu çalıştırmayın ve bu aktarım yolunu doğrulanmamış sayın. Bu denetim çalışan arka plan ajanının sürümünü, panel yetkisini veya Instagram teslimini kanıtlamaz.
