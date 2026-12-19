"""Sunucu imajı Faz D'nin çalışma zamanı ihtiyacını taşır: kesit yüklemesi birleşince `panel.kesit.ffprobe_oku`
sunucu konteynerinde `ffprobe` çalıştırır. İmajda yoksa her yükleme "Sunucuda video okuyucu (ffprobe) bulunamadı"
diye 500 verir (2026-12-16 yayın öncesi ölçüm: canlı konteynerde `command -v ffprobe` boş)."""
from __future__ import annotations

import pathlib
import re

KOK = pathlib.Path(__file__).resolve().parents[1]
DOCKERFILE = KOK / "panel" / "sunucu" / "Dockerfile"


def _apt_paketleri() -> list[str]:
    metin = DOCKERFILE.read_text(encoding="utf-8").replace("\\\n", " ")
    paketler: list[str] = []
    for satir in metin.splitlines():
        for parca in re.findall(r"apt-get install([^&]*)", satir):
            paketler += [p for p in parca.split() if not p.startswith("-")]
    return paketler


def test_kesit_ffprobe_kullanir():
    kaynak = (KOK / "panel" / "kesit.py").read_text(encoding="utf-8")
    assert '"ffprobe"' in kaynak, "kesit artık ffprobe kullanmıyorsa bu test ve imaj paketi gözden geçirilmeli"


def test_sunucu_imaji_ffprobe_tasir():
    paketler = _apt_paketleri()
    assert "ffmpeg" in paketler, f"panel imajında ffprobe yok (apt paketleri: {paketler})"


def test_sunucu_imaji_gereksiz_paket_cekmez():
    metin = DOCKERFILE.read_text(encoding="utf-8")
    assert "--no-install-recommends" in metin
    assert "rm -rf /var/lib/apt/lists/*" in metin


def test_kesit_secenek_kutulari_tam_genislik_girdi_bicimini_almaz():
    """`.form input` metin kutusu biçimi (genişlik %100, 46 px) radyo/onay kutusuna geçerse telefonda düğmeler
    dev görünür, yazı alta düşer. Seçenek kutuları bunu tek bir kuralla ezmeli (yayındaki düzeltme ile yazı tipi
    dalının düzeltmesi birleşti: iki ayrı kural seti kalmamalı)."""
    css = (KOK / "panel" / "static" / "app.css").read_text(encoding="utf-8")
    girdi = r"\.form label:not\(\.anahtar,\.kutu\)>input:is\(\[type=radio\],\[type=checkbox\]\)\{([^}]*)\}"
    kural = re.findall(girdi, css)
    assert len(kural) == 1, "seçenek kutuları için tek kural olmalı"
    govde = kural[0]
    assert "width:20px" in govde and "min-height:0" in govde and "padding:0" in govde
    # Yan yana dizilim yalnız radyo/onay etiketine: aynı alandaki sayı kutulu "Başlangıç (sn)" etiketi yan yana
    # sıkışıp yazısı kırılmasın, ipucu çerçeveye taşmasın.
    assert not re.search(r"\.form \.secenek label\{", css), "düz etiket kuralı sayı kutulu etiketi de yan yana dizer"
    assert not re.search(r"\.form \.secenek input:is", css), "eski ikinci kural seti geri geldi"
    etiket = re.findall(r"\.form label:not\(\.anahtar,\.kutu\):has\(>input:is\(\[type=radio\],\[type=checkbox\]\)\)\{([^}]*)\}", css)
    assert len(etiket) == 1 and "display:flex" in etiket[0] and "min-height:44px" in etiket[0]
