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

## Güncelleme

Adım 1 ve 2'yi tekrarla, sonra `docker compose up -d --build`. `veri/` (oturumlar,
kapak önbelleği, depo kopyası, değiştirilen parola) korunur.

## Notlar

- Panel depoyu kendi anonim HTTPS kopyasından okur (~2 dk'da bir eşitler); yazma anahtarı,
  hesap belirteci ve `/var/www/medya` bağlantısı yoktur.
- Parola panelden (Menü → Parolayı değiştir) değişince `veri/sifre` öncelik alır;
  `ilk-sifre.txt` artık geçersizdir.
- Hatalı giriş kilidi bellektedir; konteyner yeniden başlayınca sıfırlanır.
- Kaldırmak: `docker compose down` ve `sudo tailscale serve --https=8448 off`.
