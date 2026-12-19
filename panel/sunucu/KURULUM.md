# İçerik paneli — sunucu kurulumu

Yer: `cio-sunucu`, `~/servisler/icerik-paneli/`. Yalnız tailnet içinden açılır
(`https://<tailnet adı>:8448`); internete açık port yoktur.

## İlk kurulum

1. PC'de depo kökünden paketle ve gönder:
   PowerShell'de seçilen sürüm ref'ini önce salt okunur denetle, sonra çıkan sabit commit'i paketle:
   `$Surum = py -3.12 panel/sunucu/release_kontrol.py --ref HEAD; if ($LASTEXITCODE -ne 0) { throw 'Release kontrolu basarisiz' }; $PaketYollari = py -3.12 panel/sunucu/release_kontrol.py --archive-paths; if ($LASTEXITCODE -ne 0) { throw 'Paket listesi basarisiz' }; git archive --format=tar.gz --output=panel.tgz $Surum -- $PaketYollari; if ($LASTEXITCODE -ne 0) { throw 'Paketleme basarisiz' }`
   `HEAD` yerine dağıtılacak yerel commit veya etiketi seçin. Denetim çalışma dosyalarını ve index'i kullanmaz; seçilen commit'te eksik, boş veya normal dosya olmayan zorunlu kaynak/test varsa paketlemeyi durdurur. Çalışma kopyası testinin geçmesi bu denetimin yerine geçmez.
   Yalnız Git tarafından izlenen dosyalar paketlenir. Yeni kaynakları ve testleri aynı sürüm commit'ine birlikte ekleyin; yalnız `git add -N` dağıtım için yeterli değildir.
   Zorunlu yeni kaynaklar: `panel/tekrar.py`, `panel/templates/tekrar_taslak.html`, `panel/templates/_tekrar_gorsel.html`, `panel/static/tekrar.js`, `panel/sunucu/IG_GORSEL.md`, `tools/klip_agac.py`, `panel/sunucu/release_kontrol.py`. Paketleme, tekrar, yayın güvenliği, gizlilik ve tekrar arayüzü regresyon testleri de aynı sürüm commit'inde bulunmalı. Testler sürüm doğrulaması içindir; çalışma paketi bunları içermez. `tests/test_panel_ig_gorsel.py` ve `tests/test_panel_sparse_settings.py` de bu listeye dahildir.
   Commit tamamlanmadan temiz klondan dağıtım yapmayın.
   Yeni modül, şablon, statik dosya veya regresyon testi eklerken `release_kontrol.py` içindeki sabit `RUNTIME` / `REGRESSION` sözleşmesini de genişletin. Yeni sunucu paket kökü gerekiyorsa aynı dosyadaki `ARCHIVE_PATHS` listesini genişletin; paketleme bu listeyi doğrudan okur. PC/iş akışı bağımlılığı `tools/klip_agac.py`, `tools/gorsel_cek.py` ve `tools/oyun_gorsel_cek.py` sürümde denetlenir, sunucu arşivine girmez. `test_kesit_bekleme`, `guvenli_devir`, `oncelik_baglanti`, `poll_terminal` ve `ses` regresyonları sürüm doğrulamasına dahildir.
   → `scp panel.tgz oracle:~/servisler/icerik-paneli/`
2. Sunucuda klasöre açıp derleme dosyalarını köke al:
   `cd ~/servisler/icerik-paneli && tar xzf panel.tgz && cp panel/sunucu/{Dockerfile,docker-compose.yml,.dockerignore} .`
3. Parola ve `.env` (bir kez; `.env` varsa dokunmaz):
   `python3 panel/sunucu/sifre_uret.py ~/servisler/icerik-paneli`
   İlk parola `ilk-sifre.txt` dosyasının 2. satırındadır (izin 600). Okumak:
   `ssh oracle "sed -n 2p ~/servisler/icerik-paneli/ilk-sifre.txt"`
4. Aşağıdaki Yazıcı bölümündeki `hazirla`, `.env` içine `PANEL_KUYRUK_GID` ekleme ve `baslat` adımlarını tamamlayın. Grup oluşturulup GID yazılmadan Compose başlatmayın.
5. Tarihsel Instagram kartları kullanılacaksa aşağıdaki isteğe bağlı kart arşivi hazırlığını tamamlayın. Başlat: `docker compose up -d --build`; arşiv seçildiyse o bölümdeki iki dosyalı Compose komutunu kullanın.
6. Tailnet'e aç: `sudo tailscale serve --bg --https=8448 8798`

## İsteğe bağlı tarihsel kart arşivi

Panelin normal deposu depth 1 ve seyrektir; geçmişte yayımlanan kartı sakladığı varsayılmaz.
Eski kartı yeniden kullanmak için dağıtımdan önce, yalnız bu işe ayrılmış mutlak bir yerel
klasörde tam geçmişli Git deposu veya bare mirror hazır olmalıdır. Geçmişteki `kart/`
dosyaları ve ilgili yayın commit'leri gerçekten mevcut olmalı; shallow veya eksik nesneli
partial clone yeterli değildir. Bu hazırlık ve güncel tutma dağıtım önkoşuludur; panel
arşivi oluşturmaz, geçmiş indirmez. Arşiv yoksa veya ilgili görsel bulunamazsa yeni JPEG gerekir.

1. Kimlik bilgisi içermeyen, kendi nesneleri tam bir arşiv seçin. Bağlı worktree, dış
   alternates/nesne dizini veya ağ erişimi gerektiren arşiv kullanmayın. `.ssh`, anahtar,
   belirteç, kimlik bilgili remote URL, kullanıcı ev dizini veya üst klasör bağlamayın.
   Arşiv kökü ve tüm Git metaverisi (`.git` veya bare depo içeriği) `PANEL_UID`
   sahibinde olmalı ve konteynerdeki `PANEL_UID:PANEL_GID` kullanıcısı tarafından
   okunabilmelidir; üst dizinlerde geçiş izni de gerekir. Panel kullanıcısının yalnız
   bu arşivi okuyabilmesini sağlayın. Git güven denetimini atlayan `safe.directory`
   ayarı, root kullanıcı veya başka güven atlatması kullanmayın; sahipliği düzeltin.
2. Sunucudaki özel `.env` dosyasına `PANEL_KART_ARSIVI_KAYNAK=/mutlak/ayri/kart-arsivi.git`
   ekleyin; bu örnek yolu gerçek, önceden hazırlanmış arşivle değiştirin. Sunucu kabuğunda
   `export GIT_NO_LAZY_FETCH=1 GIT_TERMINAL_PROMPT=0` ayarlayın. Önce salt okunur
   `git -c protocol.allow=never -C /mutlak/ayri/kart-arsivi.git rev-parse --is-shallow-repository`
   sonucunun `false` olduğunu ve `git -c protocol.allow=never -C /mutlak/ayri/kart-arsivi.git fsck --full`
   komutunun başarıyla bittiğini doğrulayın. Ayrıca ilgili yayın commit'indeki
   `kart/<id>-<dil>-ig.jpg` dosyasını yerel `git cat-file` ile doğrulayın.
3. İlk kurulumda ve sonraki her yeniden oluşturmada açıkça iki dosyayı kullanın:
   `docker compose -f docker-compose.yml -f panel/sunucu/docker-compose.kart-arsivi.yml config --quiet`
   ardından `docker compose -f docker-compose.yml -f panel/sunucu/docker-compose.kart-arsivi.yml up -d --build`.
   Ek dosya yalnız seçilen arşivi `/kart-arsivi` altına salt okunur bağlar ve
   `PANEL_KART_ARSIVI=/kart-arsivi` verir; eksik kaynak klasörünü oluşturmaz.
   Override kendiliğinden etkinleşmez. Arşivsiz kurulumda normal Compose komutu kullanılır.
4. Görsel paylaşımını açmadan önce gerçek Compose kullanıcısıyla salt okunur kontrol yapın:
   `docker compose -f docker-compose.yml -f panel/sunucu/docker-compose.kart-arsivi.yml run --rm --no-deps -e GIT_NO_LAZY_FETCH=1 -e GIT_TERMINAL_PROMPT=0 --entrypoint git icerik-paneli -c protocol.allow=never -C /kart-arsivi rev-parse --verify HEAD`.
   `--user` eklemeyin: bu kontrol ana Compose dosyasındaki `PANEL_UID:PANEL_GID`
   kullanıcısını ve salt okunur arşiv bağını kullanır. Aynı kullanıcıyla ilgili yayın
   commit'i ve kart nesnesini `git cat-file -e` ile de doğrulayın. Sahiplik, okuma veya
   geçmiş denetimi geçmeden tarihsel kart kullanımını açmayın.

## Görsel yayını öncesi ARM64 ve çözücü denetimi

Panel ve sosyal yayın iş akışı Python 3.12 ve Pillow 13.0.0 kullanır; Pillow 13.0.0
Python 3.11 veya yenisini gerektirir. Aynı Pillow sürümü farklı sistemlerde aynı JPEG
kitaplığını garanti etmez. Görsel yayınını etkinleştirmeden önce hedef ARM64 imajını
`DOCKER_DEFAULT_PLATFORM=linux/arm64 docker compose build icerik-paneli` ile derleyin;
kart arşivi kullanılacaksa yukarıdaki iki `-f` seçeneğini bu komuta da ekleyin.
Hedef imajda gerçek Compose kullanıcısıyla sürümleri ölçün:
`docker compose run --rm --no-deps --entrypoint python icerik-paneli -c "import platform,PIL; from PIL import features; assert platform.machine() in ('aarch64','arm64'); assert PIL.__version__ == '13.0.0'; print('Pillow',PIL.__version__,'JPEG',features.version_codec('jpg'),'libjpeg-turbo',features.version_feature('libjpeg_turbo'))"`.
Çıktıyı sosyal iş akışındaki `JPEG çözücü sürümlerini kaydet` adımının çıktısıyla
karşılaştırıp kaydedin; fark varsa aynı sentetik JPEG örnekleriyle kabul/ret ve
yeniden kodlama davranışını doğrulayın. ARM64 derleme ve hedefteki çözücü doğrulaması
geçmeden görsel yayını açmayın. PC'deki test sonucu bu dağıtım önkoşulunun yerine geçmez.

## Yazıcı (Faz B: panelden değişiklik kaydetme)

Panelin kendisi depoya yazamaz. Tek yazma yetkisi sunucudaki ayrı `panelyazici` kullanıcısındadır
(systemd `panel-yazici.service`, kod `/opt/panel-yazici`, kendi seyrek depo kopyası ve kendi deploy
anahtarı). Panel, doğrulanmış değişiklik isteğini `/var/lib/panel-yazici/kuyruk/istek/` klasörüne
bırakır; yazıcı yalnız `panel/dogrula.py` izin listesindeki dosyalara commit + push yapar.

1. Paketi gönderip açtıktan sonra: `sudo bash panel/sunucu/yazici_kur.sh hazirla panel`
   (kullanıcı, `panelkuyruk` grubu, kuyruk, anahtar, github.com parmak izi denetimi). Çıktıdaki
   açık anahtarı GitHub'a **yazma izinli deploy key** olarak ekle (başka anahtara dokunma).
2. `.env` dosyasına `PANEL_KUYRUK_GID=<çıktıdaki gid>` satırını ekle.
3. `sudo bash panel/sunucu/yazici_kur.sh baslat panel`, sonra `docker compose up -d --build`.
4. Yazıcı durmuşsa panel "Yazma kapalı" gösterir ve hiçbir şey yazmaz.
   Durum: `systemctl status panel-yazici`, `sudo cat /var/lib/panel-yazici/kuyruk/durum.json`.
   Kapatmak: `sudo systemctl disable --now panel-yazici` (deploy key'i GitHub'dan silmek yetkiyi tamamen alır).

## Güncelleme

Seyrek ayarların geri alınması için ayar yamaları artık `olusan_ustler` ve
`bos_ustleri_sil` üst yol bilgilerini taşıyabilir. Panel ve ayrı yazıcı aynı
`panel/dogrula.py` sürümüne birlikte yükseltilmelidir; eski yazıcı yeni bilgileri
taşıyan istekleri reddeder. Güncelleme boyunca panelden ayar kaydetmeyin:
önce aynı paketten yazıcıyı güncelleyin, ardından panel konteynerini yeniden
oluşturun ve iki bileşen hazır olduktan sonra kaydetmeye devam edin. Geri dönüşte
iki bileşeni birlikte geri alın; yeni bilgileri taşıyan bekleyen istekleri eski
yazıcıyla işlemeyin.

Adım 1 ve 2'yi tekrarla, yazıcı kodu için `sudo bash panel/sunucu/yazici_kur.sh baslat panel`, sonra `docker compose up -d --build`. `veri/` (oturumlar,
kapak önbelleği, depo kopyası, değiştirilen parola) korunur.

Kart arşivi seçilmiş kurulumda güncellemeden önce arşivin gerekli geçmişi ve kart
nesnelerini içerdiğini yeniden doğrulayın; `.env` içindeki kaynak yolunu koruyun ve
yukarıdaki iki dosyalı Compose komutuyla yeniden oluşturun. Yalnız ana Compose dosyasıyla
yeniden oluşturmak isteğe bağlı arşiv bağını kaldırır. Panel veya yazıcı için anahtar
bağlamayın; mevcut yazıcı yetkileri genişlemez.

## Notlar

- Panel depoyu kendi anonim HTTPS kopyasından okur (~2 dk'da bir eşitler); konteynerde yazma anahtarı,
  hesap belirteci ve `/var/www/medya` bağlantısı yoktur (yazma anahtarı yalnız `panelyazici` kullanıcısında).
- Parola panelden (Menü → Parolayı değiştir) değişince `veri/sifre` öncelik alır;
  `ilk-sifre.txt` artık geçersizdir.
- Hatalı giriş kilidi bellektedir; konteyner yeniden başlayınca sıfırlanır.
- Kaldırmak: `docker compose down` ve `sudo tailscale serve --https=8448 off`.

## Panelden herkese açık video yayını

İlk kurulumda panel yayını kapalı kalır. Bu bölüm yalnız yetkili kurulum içindir.
Hesap kimlikleri veya bağlantı bilgileri tahmin edilmez. Özel anahtarları depoya,
komut satırına, ekran görüntüsüne veya iş günlüğüne yazmayın.

1. Yetkili hesaplardan doğrulanan iki farklı YouTube kanal kimliğini sosyal/ayarlar.json
   içindeki klip.youtube_kanal_kimligi ve hesaplar.tr.youtube_kanal_kimligi alanlarına,
   Instagram hesabının sayısal kimliğini hesaplar.tr.instagram_kullanici_kimligi
   alanına girin. Panel, yazıcı ve çalıştırıcı aynı ayarları görmeli. Hesap seçimi
   için genel dil eşlemesine geri dönülmez. Mevcut YT_KLIP, YT_TR ve IG_TR erişimleri
   ilgili kanalı ve Instagram hesabını okuyabilmeli. Yetki eksikse yayın bekler.
2. Panelin özel .env dosyasında ve GitHub Actions gizlilerinde aynı PANEL_YAYIN_OKUMA
   değerini kullanın. Yalnız bu iş için üretilmiş, en az 32 karakterlik rastgele,
   boşluksuz ASCII değer gerekir. PC ajanının anahtarını paylaşmayın. Bu izin yalnız
   hazır olma denetimi ve süresi dolmamış, iptal edilmemiş komutların metnini okumak
   içindir. Paneli güncellerken mevcut .env dosyasını koruyun.
3. Tailnet üzerinde çalıştırıcıya ayrı tag:panel-yayin etiketi verin. Bu etiketten
   yalnız panel makinesinin TCP 8448 portuna izin verin. Daha geniş varsayılan
   izinleri ve diğer grup izinlerini de dışlayın. Sunucu erişimi Tailscale Serve
   üzerinden kalır. Funnel, açık internet portu, SSH ve alt ağ yönlendirmesi gerekmez.
   GitHub Actions gizlisi PANEL_YAYIN_TS_AUTHKEY için yalnız bu etikete bağlı, geçici
   düğüm açan, süreli, tekrarlı çalışmaya uygun bir anahtar kullanın. Çalıştırıcı
   tailscale/github-action@v3 ile bağlanır. Başka işlerin anahtarını kullanmayın.
4. GitHub Actions değişkeni PANEL_YAYIN_ADRESI, panelin özel HTTPS adresi olmalı
   (https://makine.tailnet.ts.net:8448). Yol, sorgu, yönlendirme veya vekil sunucu
   kullanmayın. Çalıştırıcı sertifikayı ve bağlandığı eşin tailnet adresini denetler.
5. PANEL_YAYIN_ETKIN kapalıyken main dalında Sosyal paylasim iş akışında yalnız
   panel_yayin_kontrol seçeneğini çalıştırın. Bu ayrı, salt okunur iş panelden
   kimlik doğrulamalı hazır yanıtını alır, üç hedefin özetini ve oturumların gerçek
   sahiplerini karşılaştırır. İçerik göndermez, kuyruk veya defter yazmaz. Başarılı
   denetim ve yayın izninden sonra PANEL_YAYIN_ETKIN değişkenine 1 verilebilir.
   Devre dışı bırakmak için değişkeni kaldırın. Yayın turunda aynı denetimler
   yinelenir. Bağlantı ya da doğrulama başarısızsa komut süresi dolana kadar bekler.

Instagram açıklamasına etiketleri metnin içinde yazın. Açıklama en çok 2200 karakterdir.
YouTube başlığı, açıklaması ve etiketleri onaylandığı gibi iletilir. Instagram kapak
dosyasının ve videonun SHA-256 özeti uzaktan denetlenir. Kayıtta yalnız doğrulanmış
kapak dosyası adı tutulur. Eski kayıtlarda doğrulanmış kapak yoksa yeni seçim gerekir.
Meta, dosyaları daha sonra kendisi indirir. O anda aldığı baytlar bağımsız olarak
doğrulanamaz. Sonucu belirsiz yayını tekrar denemeden önce hesabı kontrol edin.

## Panel sosyal paylaşım kapısı

Varsayılan kapalıdır: Compose ve panel-yazici.service `PANEL_YAYIN_ETKIN=0` kullanır.
Açmak için panelin `.env` dosyasında `PANEL_YAYIN_ETKIN=1` ayarlayıp konteyneri yeniden oluşturun;
yazıcı servisine systemd override ile `Environment=PANEL_YAYIN_ETKIN=1` ekleyip `daemon-reload` ve servis restart uygulayın.
Yayının da çalışması için GitHub Actions `PANEL_YAYIN_ETKIN` değişkeni `1` olmalı; mevcut özel bağlantı ve hesap hazırlık denetimleri yine zorunludur.
Kapalıyken panel paylaşım isteğini kuyruğa almadan reddeder; normal zamanlanmış haberler, iptal ve yayın bilgisi düzenleme/geri alma etkilenmez.
