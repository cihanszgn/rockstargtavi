#!/usr/bin/env bash
# İçerik paneli yazıcısı kurulumu (cio-sunucu). Sırrı ekrana basmaz; yalnız açık anahtarı (gizli değil) yazar.
#   1) sudo bash yazici_kur.sh hazirla <panel klasörü>   kullanıcı, grup, kuyruk, kod, anahtar, known_hosts
#   2) açık anahtarı GitHub'a yazma izinli deploy key olarak ekle (haberci anahtarına dokunma)
#   3) sudo bash yazici_kur.sh baslat <panel klasörü>    seyrek kopya + systemd
# Tekrar çalıştırmak güvenlidir: var olanı silmez, anahtarı yeniden üretmez.
set -euo pipefail
ADIM=${1:?hazirla|baslat}
KAYNAK=${2:?panel klasörü}
EV=/var/lib/panel-yazici
KOD=/opt/panel-yazici
URL=git@github.com:cihanszgn/rockstargtavi.git
GITHUB_ED25519="SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU"   # api.github.com/meta, 2026-12-15

kod_kur() {
  install -d -o root -g root -m 755 "$KOD/panel"
  for f in __init__.py yazici.py dogrula.py jsonmetin.py stil_kurallari.py icerik_kurallari.py font_kurallari.py paylasim_kurallari.py; do
    install -o root -g root -m 644 "$KAYNAK/$f" "$KOD/panel/$f"
  done
  install -d -o root -g root -m 755 "$KOD/tools" "$KOD/video/src/olcu"
  for f in video_uret.py video_hf.py video_gemini.py; do
    install -o root -g root -m 644 "$KAYNAK/../tools/$f" "$KOD/tools/$f"
  done
  for f in duzen.json genislik.json; do
    install -o root -g root -m 644 "$KAYNAK/../video/src/olcu/$f" "$KOD/video/src/olcu/$f"
  done
}

if [ "$ADIM" = hazirla ]; then
  getent group panelkuyruk >/dev/null || groupadd --system panelkuyruk
  id panelyazici >/dev/null 2>&1 || useradd --system --user-group --home-dir "$EV" --create-home \
      --shell /usr/sbin/nologin panelyazici
  usermod -aG panelkuyruk panelyazici
  install -d -o panelyazici -g panelyazici -m 750 "$EV"
  install -d -o panelyazici -g panelyazici -m 700 "$EV/.ssh"
  install -d -o panelyazici -g panelkuyruk -m 2750 "$EV/kuyruk"
  install -d -o panelyazici -g panelkuyruk -m 2770 "$EV/kuyruk/istek"
  install -d -o panelyazici -g panelkuyruk -m 2750 "$EV/kuyruk/sonuc"
  install -d -o panelyazici -g panelyazici -m 0700 "$EV/kuyruk/isleniyor"   # üstlenilmiş istekler (DA #2)
  kod_kur
  if [ ! -f "$EV/.ssh/id_ed25519" ]; then
    sudo -u panelyazici ssh-keygen -q -t ed25519 -N '' -C 'cio-sunucu icerik-paneli yazici' -f "$EV/.ssh/id_ed25519"
  fi
  gecici=$(mktemp)
  ssh-keyscan -t ed25519 github.com 2>/dev/null > "$gecici"
  parmak=$(ssh-keygen -lf "$gecici" | awk '{print $2}')
  if [ "$parmak" != "$GITHUB_ED25519" ]; then echo "github.com anahtarı tutmadı: $parmak" >&2; rm -f "$gecici"; exit 1; fi
  install -o panelyazici -g panelyazici -m 644 "$gecici" "$EV/.ssh/known_hosts"; rm -f "$gecici"
  echo "panelkuyruk gid: $(getent group panelkuyruk | cut -d: -f3)"
  echo "açık anahtar (deploy key olarak eklenecek):"; cat "$EV/.ssh/id_ed25519.pub"
  exit 0
fi

if [ "$ADIM" = baslat ]; then
  kod_kur
  if [ ! -x "$KOD/venv/bin/python" ]; then python3 -m venv "$KOD/venv"; fi
  "$KOD/venv/bin/pip" install --disable-pip-version-check 'fonttools[woff]==4.67.0'
  mapfile -t DOSYALAR < <(cd "$KOD" && python3 -c "from panel import dogrula; print('\n'.join('/' + d for d in (*dogrula.DOSYALAR, dogrula.SONUC, dogrula.DEFTER)))")
  DOSYALAR+=(/data/icerik.json '/video/senaryo/*.json')
  systemctl stop panel-yazici.service 2>/dev/null || true   # seyrek kopya değişirken yazma olmasın
  if [ ! -d "$EV/depo/.git" ]; then
    sudo -u panelyazici git clone --quiet --depth 1 --filter=blob:none --no-checkout --branch main "$URL" "$EV/depo"
    sudo -u panelyazici git -C "$EV/depo" sparse-checkout set --no-cone "${DOSYALAR[@]}"
    sudo -u panelyazici git -C "$EV/depo" config core.autocrlf false
    sudo -u panelyazici git -C "$EV/depo" checkout --quiet main
  fi
  # İzin listesi büyüdükçe (Faz C: stiller.json) seyrek kopya her başlatmada listeye eşitlenir.
  sudo -u panelyazici git -C "$EV/depo" sparse-checkout set --no-cone "${DOSYALAR[@]}"
  install -o root -g root -m 644 "$KAYNAK/sunucu/panel-yazici.service" /etc/systemd/system/panel-yazici.service
  systemctl daemon-reload
  systemctl enable --now panel-yazici.service
  systemctl restart panel-yazici.service
  sleep 4
  systemctl is-active panel-yazici.service
  exit 0
fi
echo "bilinmeyen adım: $ADIM" >&2; exit 2
