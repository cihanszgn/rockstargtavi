# İçerik paneli — sunucu kurulumu

Yer: `cio-sunucu`, `~/servisler/icerik-paneli/`. Yalnız tailnet içinden açılır
(`https://<tailnet adı>:8448`); internete açık port yoktur.

## İlk kurulum

1. PC'de depo kökünden paketle ve gönder:
   `tar --force-local -czf panel.tgz panel panel/sunucu/Dockerfile panel/sunucu/docker-compose.yml panel/sunucu/.dockerignore`
   → `scp panel.tgz oracle:~/servisler/icerik-paneli/`
2. Sunucuda klasöre açıp derleme dosyalarını köke al:
   `cd ~/servisler/icerik-paneli && tar xzf panel.tgz && cp panel/sunucu/{Dockerfile,docker-compose.yml,.dockerignore} .`
3. Parola ve `.env` (bir kez; `.env` varsa dokunmaz):
   `python3 panel/sunucu/sifre_uret.py ~/servisler/icerik-paneli`
   İlk parola `ilk-sifre.txt` dosyasının 2. satırındadır (izin 600). Okumak:
   `ssh oracle "sed -n 2p ~/servisler/icerik-paneli/ilk-sifre.txt"`
4. Başlat: `docker compose up -d --build`
5. Tailnet'e aç: `sudo tailscale serve --bg --https=8448 8798`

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

Adım 1 ve 2'yi tekrarla, yazıcı kodu için `sudo bash panel/sunucu/yazici_kur.sh baslat panel`, sonra `docker compose up -d --build`. `veri/` (oturumlar,
kapak önbelleği, depo kopyası, değiştirilen parola) korunur.

## Notlar

- Panel depoyu kendi anonim HTTPS kopyasından okur (~2 dk'da bir eşitler); konteynerde yazma anahtarı,
  hesap belirteci ve `/var/www/medya` bağlantısı yoktur (yazma anahtarı yalnız `panelyazici` kullanıcısında).
- Parola panelden (Menü → Parolayı değiştir) değişince `veri/sifre` öncelik alır;
  `ilk-sifre.txt` artık geçersizdir.
- Hatalı giriş kilidi bellektedir; konteyner yeniden başlayınca sıfırlanır.
- Kaldırmak: `docker compose down` ve `sudo tailscale serve --https=8448 off`.
