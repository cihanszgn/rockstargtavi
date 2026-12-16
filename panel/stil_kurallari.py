"""Klip yazı stili kuralları (otomasyon/stiller.json): TEK doğrulayıcı.

Hem PC tarafı (tools/klip_stil.py, render kodu) hem içerik paneli (panel/dogrula.py, yazıcıdan önce) bunu
kullanır; böylece panelin kabul ettiği her stil dosyası render kodunda da geçerlidir. Yalnız standart kütüphane.
"""
from __future__ import annotations

import re
from .font_kurallari import EN_COK_TOPLAM, font_dogrula

RENK = re.compile(r'^#[0-9A-Fa-f]{6}$')
KIMLIK = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$')
KANALLAR = ('komixi',)
AZAMI_STIL = 40


def dogrula(belge) -> list[str]:
    """Yapı ve değer denetimi. Boş liste = geçerli. Panelin dogrula.py'si aynı kuralları uygular."""
    h: list[str] = []
    if not isinstance(belge, dict):
        return ['belge nesne değil']
    if not isinstance(belge.get('surum'), int) or belge['surum'] < 1:
        h.append('surum pozitif tam sayı olmalı')
    tipler = belge.get('yazi_tipleri')
    if not isinstance(tipler, list) or not tipler:
        return h + ['yazi_tipleri boş']
    tip_ad = set()
    toplam = 0
    for t in tipler:
        if not isinstance(t, dict) or not KIMLIK.match(str(t.get('kimlik', ''))):
            h.append('yazı tipi kimliği geçersiz')
            continue
        if not str(t.get('lisans') or '').strip():
            h.append(f"{t['kimlik']}: lisans yazılmamış")
        if 'veri' in t:
            h += font_dogrula(t)
            toplam += len(str(t['veri'])) * 3 // 4
        if not (t.get('dosya') or t.get('sistem') or t.get('veri')):
            h.append(f"{t['kimlik']}: dosya ya da sistem adı yok")
        dosya = str(t.get('dosya') or '')
        if dosya and ('..' in dosya or dosya.startswith(('/', '\\')) or ':' in dosya):
            h.append(f"{t['kimlik']}: dosya yolu depo içinde olmalı")
        if t['kimlik'] in tip_ad:
            h.append('Yazı tipi kimliği tekrarlanamaz.')
        tip_ad.add(t['kimlik'])
    if toplam > EN_COK_TOPLAM:
        h.append('Eklenen yazı tipleri toplam en çok 1 MB olabilir.')
    ig = belge.get('instagram', {})
    if not isinstance(ig, dict) or set(ig) - {'genis', 'yari', 'duz', 'dar'} or any(v not in tip_ad for v in ig.values()):
        h.append('Instagram yazı tipi listede yok.')
    stiller = belge.get('stiller')
    if not isinstance(stiller, list) or not stiller or len(stiller) > AZAMI_STIL:
        return h + [f'stiller 1–{AZAMI_STIL} öğe olmalı']
    kimlikler = set()
    for s in stiller:
        if not isinstance(s, dict) or not KIMLIK.match(str(s.get('kimlik', ''))):
            h.append('stil kimliği geçersiz')
            continue
        k = s['kimlik']
        if k in kimlikler:
            h.append(f'{k}: kimlik iki kez')
        kimlikler.add(k)
        if not str(s.get('ad') or '').strip() or len(str(s.get('ad'))) > 40:
            h.append(f'{k}: ad 1–40 karakter olmalı')
        a, alt, ay = s.get('aciklama'), s.get('alt'), s.get('altyazi')
        if not all(isinstance(x, dict) for x in (a, alt, ay)):
            h.append(f'{k}: aciklama/alt/altyazi bölümü eksik')
            continue
        for bolum, d in (('aciklama', a), ('alt', alt), ('altyazi', ay)):
            if d.get('yazi_tipi') not in tip_ad:
                h.append(f'{k}.{bolum}: yazı tipi listede yok')
        if a.get('kutu') not in ('dolu', 'yok'):
            h.append(f'{k}: kutu dolu|yok olmalı')
        for alan in ('kutu_renk', 'yazi_renk'):
            if not RENK.match(str(a.get(alan, ''))):
                h.append(f'{k}.aciklama.{alan} #RRGGBB olmalı')
        for alan in ('cerceve_renk', 'vurgu_renk'):
            if a.get(alan) not in ('', None) and not RENK.match(str(a.get(alan))):
                h.append(f'{k}.aciklama.{alan} boş ya da #RRGGBB olmalı')
        if not _sayi(a.get('kutu_opaklik'), 0, 255):
            h.append(f'{k}.aciklama.kutu_opaklik 0–255 olmalı')
        if not _sayi(a.get('kontur'), 0, 16) or not _sayi(a.get('golge'), 0, 16):
            h.append(f'{k}.aciklama kontur/golge 0–16 olmalı')
        if not isinstance(a.get('kutu_golge'), bool):
            h.append(f'{k}.aciklama.kutu_golge true/false olmalı')
        for alan in ('yazi_renk', 'oyun_renk', 'soluk_renk'):
            if not RENK.match(str(alt.get(alan, ''))):
                h.append(f'{k}.alt.{alan} #RRGGBB olmalı')
        if not _sayi(alt.get('kontur'), 0, 12):
            h.append(f'{k}.alt.kontur 0–12 olmalı')
        for alan in ('renk', 'vurgu_renk'):
            if not RENK.match(str(ay.get(alan, ''))):
                h.append(f'{k}.altyazi.{alan} #RRGGBB olmalı')
        if not _sayi(ay.get('boyut'), 32, 96) or not _sayi(ay.get('kontur'), 0, 10):
            h.append(f'{k}.altyazi boyut 32–96, kontur 0–10 olmalı')
    v = belge.get('varsayilan')
    if not isinstance(v, dict) or any(v.get(kn) not in kimlikler for kn in KANALLAR):
        h.append('varsayilan her kanal için var olan bir stil olmalı')
    return h


def _sayi(x, en_az, en_cok) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and en_az <= x <= en_cok
