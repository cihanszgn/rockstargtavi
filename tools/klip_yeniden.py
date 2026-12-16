#!/usr/bin/env python3
"""Temiz kesimden klip yazılarını yeniden basma ve eski kliplere temiz kesim üretme. Model çağırmaz, paylaşmaz.

Her işlenen klibin yanında `klip-NN.temiz.mp4` (yazısız, kurgulu, sesli) ve `klip-NN.temiz.json` (yazıları yeniden
basmak için gereken her şey) durur (yayin_klip.temiz_kaydet). Bu araç:

  isle        temiz kesimin üstüne açıklama + alt satırlar (PNG katman, PIL) ve altyazı (ASS) basar; ses kopyalanır
              (değişmez). Yeni dosya `klip-NN.mp4` olur; önceki `klip-NN.onceki/<sha12>.mp4` altında saklanır.
  onizle      aynı düzenin tek karesi (540x960 PNG): paylaşmadan önce panelde görmek için.
  stil-kare   bir stilin örnek karesi (stil yöneticisi canlı önizleme).
  geri-al     `klip-NN.onceki/` altındaki bir sürümü bayt bayt geri koyar (şimdiki de saklanır).
  temiz-uret  eski klip için temiz kesimi kaynaktan (Kick HLS / YouTube) yeniden keser: kayıtlı kaynak aralığı,
              kamera planı ve kurgu aralıkları kullanılır, model çağrılmaz. Kayıt eksikse ya da ses hizası tutmazsa
              yazmaz; klip panelde "yalnız yazılı sürüm var" kalır.

ffmpeg'e hiçbir kullanıcı metni süzgeç argümanı olarak girmez: yazılar PNG'ye çizilir, altyazı ASS dosyasındadır
(ASS kaçışı klip_kurgu._temiz/ass_yaz'da). drawtext kullanılmaz.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import klip_cift  # noqa: E402
import klip_kurgu  # noqa: E402
import klip_stil  # noqa: E402
import yayin_klip as yk  # noqa: E402

AZAMI_METIN = 45           # klip_duzenle.SINIRLAR['aciklama_yazisi'] ile aynı
CARPAN = (0.7, 1.3)
KAYMA = 400                # px, yukarı (-) / aşağı (+)
RENK_ALANLARI = ('kutu_renk', 'yazi_renk', 'vurgu_renk', 'cerceve_renk')
ONIZLEME = (540, 960)
YAN_SURUMLER = (1,)
ALTYAZI_KAYMA = 1.0        # sn, bir altyazı satırının ileri/geri kayması
ALTYAZI_AZAMI = 80         # karakter (iki satır sığma denetimi ayrıca yapılır)
ALT_PAY = (200, 1600)      # px, altyazının alttan yüksekliği (ASS MarginV); kayıttaki özgün değer çoğunlukla 955
EN_KISA_KLIP = 2.0         # sn, kesimden sonra kalan en kısa klip
YAZI_ALANLARI = ('metin', 'stil', 'ozel', 'boyut_carpan', 'dikey_kayma', 'bas_sn', 'bit_sn')
KLIP_ALANLARI = ('altyazi', 'altyazi_pay', 'kes_bas', 'kes_son')   # yalnız bunlar gelirse yazı ayarı korunur


class YenidenHatasi(Exception):
    """Kullanıcıya (panelde) aynen gösterilen Türkçe hata."""


# ---------------------------------------------------------------- yan kayıt
def yan_kayit_yolu(mp4: pathlib.Path) -> pathlib.Path:
    return yk.temiz_yolu(pathlib.Path(mp4)).with_suffix('.json')


def yan_kayit_oku(mp4: pathlib.Path, *, sha_denetle: bool = False) -> dict | None:
    """Temiz kesim ve yan kaydı tam ve tutarlıysa kayıt, değilse None (panelde 'yalnız yazılı sürüm var')."""
    mp4 = pathlib.Path(mp4)
    temiz, yan = yk.temiz_yolu(mp4), yan_kayit_yolu(mp4)
    try:
        kayit = json.loads(klip_cift.oku(mp4, yan))
    except (OSError, ValueError):
        return None
    if not isinstance(kayit, dict) or kayit.get('surum') not in YAN_SURUMLER or not temiz.is_file():
        return None
    if not isinstance(kayit.get('yerlesim_ayar'), dict) or not isinstance(kayit.get('metinler'), dict):
        return None
    if sha_denetle:
        # Klip sonradan yeniden üretildiyse (temiz çıktı olmadan) eski temiz kesim artık o klibe ait değildir.
        if yk.dosya_sha256(temiz) != kayit.get('temiz_sha256') or yk.dosya_sha256(mp4) != kayit.get('yazili_sha256'):
            return None
    return kayit


def _yan_kayit_yaz(mp4: pathlib.Path, kayit: dict) -> None:
    yan = yan_kayit_yolu(mp4)
    gecici = yan.with_name(yan.name + '.tmp')
    gecici.write_text(json.dumps(kayit, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(gecici, yan)


# ---------------------------------------------------------------- istek doğrulama
def _sayi(v, ad: str, alt: float, ust: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise YenidenHatasi(f'{ad} sayı olmalı.')
    try:
        x = float(str(v).replace(',', '.'))
    except ValueError:
        raise YenidenHatasi(f'{ad} sayı olmalı.') from None
    if not (alt <= x <= ust):
        raise YenidenHatasi(f'{ad} {alt:g} ile {ust:g} arasında olmalı.')
    return x


def _onceki_duzenleme(kayit: dict) -> dict:
    """Son panel basımının ayarları (yoksa ya da son iş 'sürüme dönüş'se boş): boş bırakılan alan bununla dolar."""
    d = kayit.get('duzenleme')
    return ({k: v for k, v in d.items() if k not in ('zaman', 'geri_alinan')}
            if isinstance(d, dict) and 'metin' in d else {})


def _olaylar(kayit: dict) -> list:
    return list(((kayit.get('altyazi') or {}).get('olaylar')) or [])


def altyazi_istegi_dogrula(liste, olaylar: list) -> list[dict]:
    """[{i, metin?, gizli?, kayma?}] -> sıralı, sade düzeltme listesi. Hata: YenidenHatasi (Türkçe)."""
    if not isinstance(liste, list):
        raise YenidenHatasi('Altyazı düzeltmesi liste olmalı.')
    if liste and not olaylar:
        raise YenidenHatasi('Bu klipte konuşma altyazısı yok; düzeltilecek satır bulunmuyor.')
    cikti, gorulen = [], set()
    for d in liste:
        if not isinstance(d, dict):
            raise YenidenHatasi('Altyazı düzeltmesi geçersiz.')
        fazla = set(d) - {'i', 'metin', 'gizli', 'kayma'}
        if fazla:
            raise YenidenHatasi(f"Bilinmeyen altyazı alanı: {', '.join(sorted(fazla))}.")
        i = d.get('i')
        if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(olaylar):
            raise YenidenHatasi(f'Altyazı satırı bulunamadı: {i}.')
        if i in gorulen:
            raise YenidenHatasi(f'{i + 1}. altyazı iki kez düzeltilmiş.')
        gorulen.add(i)
        n = {'i': i}
        if d.get('gizli') is True:
            n['gizli'] = True
        elif d.get('gizli') not in (None, False):
            raise YenidenHatasi(f'{i + 1}. altyazı: gizle seçimi geçersiz.')
        if 'metin' in d:
            if not isinstance(d['metin'], str):
                raise YenidenHatasi(f'{i + 1}. altyazı metin olmalı.')
            metin = klip_kurgu._temiz(d['metin'])
            if not metin and not n.get('gizli'):
                raise YenidenHatasi(f'{i + 1}. altyazı boş olamaz; göstermek istemiyorsan “Gizle”yi seç.')
            if len(metin) > ALTYAZI_AZAMI:
                raise YenidenHatasi(f'{i + 1}. altyazı en çok {ALTYAZI_AZAMI} karakter olabilir.')
            if metin:
                n['metin'] = metin
        if d.get('kayma') not in (None, 0, 0.0, ''):
            k = round(_sayi(d['kayma'], f'{i + 1}. altyazının kayması', -ALTYAZI_KAYMA, ALTYAZI_KAYMA), 2)
            if k:
                n['kayma'] = k
        if len(n) > 1:
            cikti.append(n)
    return sorted(cikti, key=lambda n: n['i'])


def istek_dogrula(istek: dict, kayit: dict) -> dict:
    """Panelden gelen düzenlemeyi denetler ve eksikleri doldurur. Hata: YenidenHatasi (Türkçe).

    Yazı alanları eksikse ilk kayıttaki değer kullanılır (stil: son basımın stili). Yalnız altyazı/kesim alanları
    gelirse son basımın yazı ayarları aynen korunur. Altyazı düzeltmesi, altyazı yüksekliği ve kesim verilmezse son
    basımdaki değer kalır; boş liste / 0 bunları sıfırlar."""
    if not isinstance(istek, dict):
        raise YenidenHatasi('İstek geçersiz.')
    fazla = set(istek) - set(YAZI_ALANLARI) - set(KLIP_ALANLARI)
    if fazla:
        raise YenidenHatasi(f"Bilinmeyen alan: {', '.join(sorted(fazla))}.")
    onceki = _onceki_duzenleme(kayit)
    if istek and set(istek) <= set(KLIP_ALANLARI):
        istek = {**{k: onceki[k] for k in YAZI_ALANLARI if k in onceki}, **istek}
    sure = float(kayit.get('sure_sn') or 0)
    eski = kayit.get('aciklama') or {}
    metin = istek.get('metin', eski.get('metin') or '')
    if not isinstance(metin, str):
        raise YenidenHatasi('Video üstü yazı metin olmalı.')
    metin = re.sub(r'\s+', ' ', metin).strip()
    if len(metin) > AZAMI_METIN:
        raise YenidenHatasi(f'Video üstü yazı en çok {AZAMI_METIN} karakter olabilir (şu an {len(metin)}).')
    belge = yk._stil_belgesi()
    stil = istek.get('stil') or onceki.get('stil') or eski.get('stil') or klip_stil.varsayilan('komixi', belge)
    if stil not in klip_stil.kimlikler(belge):
        raise YenidenHatasi(f"Stil bulunamadı: {stil}. Var olanlar: {', '.join(klip_stil.kimlikler(belge))}.")
    ozel = istek.get('ozel') or {}
    if not isinstance(ozel, dict):
        raise YenidenHatasi('Özel renk ayarı geçersiz.')
    temiz_ozel = {}
    for k, v in ozel.items():
        if k in RENK_ALANLARI:
            if v in ('', None):
                temiz_ozel[k] = ''
            elif not isinstance(v, str) or not klip_stil.RENK.fullmatch(v):
                raise YenidenHatasi(f'{k} #RRGGBB biçiminde renk olmalı.')
            else:
                temiz_ozel[k] = v.upper()
        elif k == 'kontur':
            temiz_ozel[k] = int(_sayi(v, 'Kenar çizgisi', 0, 14))
        elif k == 'golge':
            temiz_ozel[k] = int(_sayi(v, 'Gölge', 0, 12))
        else:
            raise YenidenHatasi(f'Bilinmeyen renk alanı: {k}.')
    if temiz_ozel.get('kutu_renk') == '':
        raise YenidenHatasi('Kutu rengi boş olamaz.')
    carpan = _sayi(istek.get('boyut_carpan', 1), 'Yazı boyutu', *CARPAN)
    kayma = int(_sayi(istek.get('dikey_kayma', 0), 'Dikey kaydırma', -KAYMA, KAYMA))
    bas = _sayi(istek.get('bas_sn', 0), 'Yazının başladığı saniye', 0, max(sure, 0))
    bit = _sayi(istek.get('bit_sn', sure), 'Yazının bittiği saniye', 0, max(sure, 0) + .05)
    if metin and bit - bas < 1:
        raise YenidenHatasi('Yazı en az 1 saniye görünmeli (bitiş, başlangıçtan en az 1 sn sonra).')
    kes_bas = _sayi(istek.get('kes_bas', onceki.get('kes_bas', 0)), 'Baştan kesilecek süre', 0, max(sure, 0))
    kes_son = _sayi(istek.get('kes_son', onceki.get('kes_son', 0)), 'Sondan kesilecek süre', 0, max(sure, 0))
    if sure - kes_bas - kes_son < EN_KISA_KLIP:
        raise YenidenHatasi(f'Kesimden sonra klip en az {EN_KISA_KLIP:g} saniye kalmalı.')
    if metin and min(bit, sure - kes_son) - max(bas, kes_bas) < 1:
        raise YenidenHatasi('Video üstü yazı, klibin kesimden sonra kalan kısmında en az 1 saniye görünmeli: '
                            'yazının zamanını ya da kesimi değiştir.')
    olaylar = _olaylar(kayit)
    altyazi = altyazi_istegi_dogrula(istek.get('altyazi', onceki.get('altyazi', [])), olaylar)
    pay = istek.get('altyazi_pay', onceki.get('altyazi_pay'))
    pay = None if pay in (None, '') else int(_sayi(pay, 'Altyazı yüksekliği', *ALT_PAY))
    altyazi_duzelt(olaylar, altyazi, sure)   # iki satıra sığmayan düzeltme burada (bilgisayara gitmeden) reddedilir
    return {'metin': metin, 'stil': stil, 'ozel': temiz_ozel, 'boyut_carpan': round(carpan, 3),
            'dikey_kayma': kayma, 'bas_sn': round(bas, 2), 'bit_sn': round(min(bit, sure), 2),
            'kes_bas': round(kes_bas, 2), 'kes_son': round(kes_son, 2), 'altyazi': altyazi, 'altyazi_pay': pay}


# ---------------------------------------------------------------- konuşma altyazısı düzeltmesi
def _satirla(kelimeler: list[dict], sira: int) -> list[str]:
    """Kelimeleri özgün kuralla (klip_kurgu._sigar) en çok iki satıra dizer, her kelimeye satırını yazar."""
    satirlar = ['']
    for w in kelimeler:
        if not klip_kurgu._sigar(w['metin']):
            raise YenidenHatasi(f"{sira + 1}. altyazı: “{w['metin'][:20]}” kelimesi tek satıra sığmıyor.")
        aday = (satirlar[-1] + ' ' + w['metin']).strip()
        if not klip_kurgu._sigar(aday):
            if len(satirlar) == 2:
                raise YenidenHatasi(f'{sira + 1}. altyazı iki satıra sığmıyor: kısalt.')
            satirlar.append('')
            aday = w['metin']
        satirlar[-1] = aday
        w['satir'] = len(satirlar) - 1
    return satirlar


def _yay(bas: float, bit: float, sozcukler: list[str]) -> list[dict]:
    """Kelime sayısı değişince satırın süresi yeni kelimelere uzunluklarıyla orantılı paylaştırılır (vurgu sırası)."""
    agirlik = [len(w) + 1 for w in sozcukler]
    toplam, t, cikti = sum(agirlik), bas, []
    for w, a in zip(sozcukler, agirlik):
        son = t + (bit - bas) * a / toplam
        cikti.append({'bas': round(t, 3), 'bit': round(son, 3), 'metin': w, 'satir': 0})
        t = son
    cikti[-1]['bit'] = bit
    return cikti


def altyazi_duzelt(olaylar: list, duzeltmeler: list, sure: float) -> list:
    """Özgün altyazı olaylarına düzeltmeleri uygular (özgün kayıt değişmez). Gizli satır düşer; kayma bütün satırı
    kaydırır ve klibin içinde kalacak kadar sınırlanır; aynı sayıda kelimede kelime zamanları korunur."""
    harita = {d['i']: d for d in duzeltmeler or []}
    cikti = []
    for i, e in enumerate(olaylar or []):
        d = harita.get(i)
        if not d:
            cikti.append(copy.deepcopy(e))
            continue
        if d.get('gizli'):
            continue
        kel = [dict(w) for w in e['kelimeler']]
        satirlar = list(e['satirlar'])
        if 'metin' in d and d['metin'].split() != [w['metin'] for w in kel]:
            yeni = d['metin'].split()
            if len(yeni) == len(kel):
                for w, t in zip(kel, yeni):
                    w['metin'] = t
            else:
                kel = _yay(float(e['bas']), float(e['bit']), yeni)
            satirlar = _satirla(kel, i)
        k = float(d.get('kayma') or 0)
        if k:
            k = max(-kel[0]['bas'], min(k, max(0.0, sure - kel[-1]['bit'])))
            for w in kel:
                w['bas'], w['bit'] = round(w['bas'] + k, 3), round(w['bit'] + k, 3)
        cikti.append({'bas': kel[0]['bas'], 'bit': kel[-1]['bit'], 'satirlar': satirlar, 'kelimeler': kel})
    return cikti


def cikis_olaylari(kayit: dict, norm: dict, *, kesim: bool = True) -> list:
    """Basılacak altyazı olayları: düzeltmeler + (kesim=True ise) kesime göre zaman kaydırma/kırpma."""
    sure = float(kayit.get('sure_sn') or 0)
    olaylar = altyazi_duzelt(_olaylar(kayit), norm.get('altyazi') or [], sure)
    kb, ks = float(norm.get('kes_bas') or 0), float(norm.get('kes_son') or 0)
    if not kesim or not (kb or ks):
        return olaylar
    kalan = sure - kb - ks
    cikti = []
    for e in olaylar:
        kel = []
        for w in e['kelimeler']:
            a, b = max(0.0, w['bas'] - kb), min(kalan, w['bit'] - kb)
            if b - a > 0.01:
                kel.append({**w, 'bas': round(a, 3), 'bit': round(b, 3)})
        if kel:
            cikti.append({**e, 'bas': kel[0]['bas'], 'bit': kel[-1]['bit'], 'kelimeler': kel})
    return cikti


def cikis_yazisi(norm: dict) -> dict:
    """Video üstü yazının zamanı kesilmiş klibin zaman çizgisinde."""
    kb = float(norm.get('kes_bas') or 0)
    return {**norm, 'bas_sn': max(0.0, norm['bas_sn'] - kb), 'bit_sn': max(0.0, norm['bit_sn'] - kb)}


# ---------------------------------------------------------------- düzen + katman
def stil_tanimi(norm: dict, belge: dict | None = None) -> dict:
    tanim = copy.deepcopy(klip_stil.stil_bul(norm['stil'], belge or yk._stil_belgesi()))
    tanim['aciklama'].update(norm.get('ozel') or {})
    if norm.get('ozel', {}).get('cerceve_renk'):
        tanim['aciklama']['kutu'] = tanim['aciklama'].get('kutu', 'dolu')
    return tanim


def duzen_hesapla(norm: dict, kayit: dict) -> tuple[dict, dict, dict]:
    """(açıklama düzeni, ölçekli DUZEN, etkin ayar). Metin boşsa düzen yalnız alt satırlar için hesaplanır."""
    tanim = stil_tanimi(norm)
    ayar = {**kayit['yerlesim_ayar'], 'klip_aciklama_stil': norm['stil'], '_stil_tanim': tanim}
    font = yk.aciklama_fontu(ayar)
    if norm['metin']:
        hata = klip_stil.metin_hatasi(norm['metin'], font, 'Video üstü yazı')
        if hata:
            raise YenidenHatasi(hata)
    duzen = copy.deepcopy(yk.DUZEN)
    c = duzen['aciklama']
    for k in ('boyut', 'tek_satir_en_az', 'en_az'):
        c[k] = max(20, int(round(c[k] * norm['boyut_carpan'])))
    a = yk.aciklama_duzeni(norm['metin'] or 'Komixi', font, ayar, duzen,
                           oyun_var=bool((kayit.get('aciklama') or {}).get('oyun_var', True)))
    if a is None:
        raise YenidenHatasi('Yazı bu boyutta iki satıra sığmıyor: kısalt ya da boyutu küçült.')
    dy = norm['dikey_kayma']
    if dy:
        en_ust = c['ust_sinir'] + c['golge_pay']
        en_alt = duzen['yukseklik'] - 150
        dy = max(en_ust - a['ust'], min(dy, en_alt - a['alt']))
        a['y'] = [y + dy for y in a['y']]
        a['taban'] = [y + dy for y in a['taban']]
        a['kutular'] = [(x0, y0 + dy, x1, y1 + dy) for x0, y0, x1, y1 in a['kutular']]
        a['ust'] += dy
        a['alt'] += dy
    return a, duzen, ayar


def katmanlari_yaz(a: dict, duzen: dict, kayit: dict, norm: dict, klasor: pathlib.Path) -> tuple[str, str | None]:
    metinler = dict(kayit['metinler'])
    yk.aciklama_katmani(a, metinler, duzen, bolumler=('alt',)).save(klasor / 'alt.png')
    if not norm['metin']:
        return 'alt.png', None
    yk.aciklama_katmani(a, metinler, duzen, bolumler=('aciklama',)).save(klasor / 'aciklama.png')
    return 'alt.png', 'aciklama.png'


def ass_yaz(kayit: dict, tanim: dict, klasor: pathlib.Path, norm: dict | None = None, *,
            kesim: bool = True) -> str | None:
    """Kayıttaki altyazı olaylarından (panel düzeltmeleri ve kesim uygulanmış) ASS; stilin altyazı ayarıyla.
    Gösterilecek olay yoksa None (altyazısız klip)."""
    alt = kayit.get('altyazi') or {}
    norm = norm or {}
    olaylar = cikis_olaylari(kayit, norm, kesim=kesim)
    if not olaylar:
        return None
    altyazi = tanim.get('altyazi')
    pay = norm.get('altyazi_pay') or alt.get('alt_pay') or 955
    (klasor / 'altyazi.ass').write_text(klip_kurgu.ass_yaz(olaylar, int(pay), altyazi), encoding='utf-8-sig')
    return klip_kurgu.ass_filtresi('altyazi.ass', altyazi, klasor)


def suzgec(alt_png: str, aciklama_png: str | None, ass: str | None, norm: dict, sure: float,
           olcek: tuple[int, int] | None = None) -> str:
    parca = ['[0:v][1:v]overlay=0:0[a1]']
    son = 'a1'
    if aciklama_png:
        tam = norm['bas_sn'] <= 0.01 and norm['bit_sn'] >= sure - 0.01
        en = '' if tam else f":enable='between(t,{norm['bas_sn']:.2f},{norm['bit_sn']:.2f})'"
        parca.append(f'[a1][2:v]overlay=0:0{en}[a2]')
        son = 'a2'
    if ass:
        parca.append(f'[{son}]{ass}[a3]')
        son = 'a3'
    son_adim = f'scale={olcek[0]}:{olcek[1]}:flags=lanczos,' if olcek else ''
    parca.append(f'[{son}]{son_adim}format=yuv420p[v]')
    return ';'.join(parca)


def _girdiler(temiz: pathlib.Path, alt_png: str, aciklama_png: str | None,
              kesim: tuple[float, float] | None = None) -> list[str]:
    """kesim=(baş, kalan süre): yazısız kesim girişte doğru karede kesilir (yeniden kodlamada -ss tam kare arar)."""
    kes = ['-ss', f'{kesim[0]:.3f}', '-t', f'{kesim[1]:.3f}'] if kesim else []
    return [*kes, '-i', str(temiz), '-i', alt_png, *(['-i', aciklama_png] if aciklama_png else [])]


def _calistir(komut: list[str], klasor: pathlib.Path, ne: str, zaman: int = 900) -> None:
    try:
        r = subprocess.run(komut, cwd=klasor, capture_output=True, text=True, encoding='utf-8', errors='replace',
                           timeout=zaman)
    except subprocess.TimeoutExpired:
        raise YenidenHatasi(f'{ne} zaman aşımına uğradı.') from None
    if r.returncode:
        raise YenidenHatasi(f'{ne} başarısız: {r.stderr.strip()[-400:]}')


def _ses_ozeti(ff: str, mp4: pathlib.Path) -> str:
    r = subprocess.run([ff, '-hide_banner', '-loglevel', 'error', '-i', str(mp4), '-map', '0:a:0', '-c', 'copy',
                        '-f', 'md5', '-'], capture_output=True, text=True, timeout=120)
    return r.stdout.strip() if r.returncode == 0 else ''


# ---------------------------------------------------------------- işlemler
def _hazirla(json_yol: pathlib.Path, istek: dict) -> tuple[pathlib.Path, dict, dict]:
    json_yol = pathlib.Path(json_yol)
    mp4 = json_yol.with_suffix('.mp4')
    kayit = yan_kayit_oku(mp4)
    if kayit is None:
        raise YenidenHatasi('Bu klibin yazısız (temiz) sürümü yok: yalnız yazılı sürüm var. Önce "Temiz kesim üret" çalışmalı.')
    return mp4, kayit, istek_dogrula(istek or {}, kayit)


def isle(json_yol: pathlib.Path, istek: dict, ff: str | None = None, *, kaydet: bool = True,
         cikti: pathlib.Path | None = None) -> dict:
    """Yazıları temiz kesimin üstüne yeniden basar. kaydet: klip-NN.mp4 yeni dosyayla değişir (önceki saklanır)."""
    ff = ff or yk.ffmpeg_bul()
    mp4, kayit, norm = _hazirla(json_yol, istek)
    temiz = yk.temiz_yolu(mp4)
    sure = float(kayit['sure_sn'])
    kesik = bool(norm['kes_bas'] or norm['kes_son'])
    kalan = round(sure - norm['kes_bas'] - norm['kes_son'], 3)
    a, duzen, ayar = duzen_hesapla(norm, kayit)
    with tempfile.TemporaryDirectory(prefix='klip-yeniden-') as tmp:
        k = pathlib.Path(tmp)
        alt_png, aciklama_png = katmanlari_yaz(a, duzen, kayit, norm, k)
        ass = ass_yaz(kayit, ayar['_stil_tanim'], k, norm)
        yeni = k / 'yeni.mp4'
        # Kesilmeyen klipte ses bayt bayt kopyalanır; kesilende aynı noktadan yeniden kodlanır (kopya kare sınırına
        # oturmaz), sonra süre denetlenir.
        ses = ['-c:a', 'aac', '-b:a', '192k'] if kesik else ['-c:a', 'copy']
        _calistir([ff, '-hide_banner', '-nostdin', '-loglevel', 'error', '-y',
                   *_girdiler(temiz, alt_png, aciklama_png, (norm['kes_bas'], kalan) if kesik else None),
                   '-filter_complex', suzgec(alt_png, aciklama_png, ass, cikis_yazisi(norm), kalan),
                   '-map', '[v]', '-map', '0:a:0', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
                   '-pix_fmt', 'yuv420p', *ses, '-movflags', '+faststart', yeni.name], k, 'Yeniden işleme')
        try:
            bilgi = yk.klip_dogrula(ff, yeni)
        except yk.KlipHatasi as e:
            raise YenidenHatasi(f'Yeni dosya denetimden geçmedi: {e}') from e
        if abs(bilgi['sure_sn'] - kalan) > .15:
            raise YenidenHatasi(f"Yeni dosya yarım: {bilgi['sure_sn']} sn / {kalan} sn.")
        ses_ayni = None if kesik else _ses_ozeti(ff, yeni) == _ses_ozeti(ff, temiz)
        if ses_ayni is False:
            raise YenidenHatasi('Ses değişti (olmamalı): dosya yazılmadı.')
        sha = yk.dosya_sha256(yeni)
        sonuc = {'sha256': sha, 'sure_sn': bilgi['sure_sn'], 'boyut': yeni.stat().st_size, 'ses_ayni': ses_ayni,
                 'duzenleme': norm}
        if cikti:
            shutil.copyfile(yeni, cikti)
            sonuc['yol'] = str(cikti)
        if kaydet:
            yeni_kayit = {**kayit, 'yazili_sha256': sha, 'duzenleme': {**norm, 'zaman': _simdi()}}
            sonuc['onceki'] = _surum_degistir(mp4, yeni, kayit, yeni_kayit)
            sonuc['yol'] = str(mp4)
    return sonuc


def _simdi() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def onceki_klasoru(mp4: pathlib.Path) -> pathlib.Path:
    return pathlib.Path(mp4).with_name(pathlib.Path(mp4).stem + '.onceki')


def surum_ozeti(kayit: dict | None) -> dict:
    """Şimdiki sürümün yazısı ve panel ayarları (sürüm listesinde gösterilir, dönüşte geri gelir)."""
    kayit = kayit or {}
    duz = _onceki_duzenleme(kayit)
    ac = kayit.get('aciklama') if isinstance(kayit.get('aciklama'), dict) else {}
    return {'metin': duz.get('metin', ac.get('metin')), 'stil': duz.get('stil', ac.get('stil')),
            'kaynak': 'panel' if duz else 'ozgun', 'duzenleme': duz or None, 'kaydedildi': _simdi()}


def _surum_kaydi_yolu(onceki: pathlib.Path) -> pathlib.Path:
    return onceki.with_suffix('.json')


def _surum_degistir(mp4: pathlib.Path, yeni: pathlib.Path, kayit: dict | None = None,
                    yeni_kayit: dict | None = None) -> str | None:
    """Şimdiki klibi onceki/<sha12>.mp4'e kopyalar (yoksa) ve yanına o sürümün yazısını/ayarlarını yazar
    (kayit verilirse, yoksa), yeniyi aynı klasörden atomik olarak yerine koyar."""
    onceki = None
    if mp4.exists():
        kl = onceki_klasoru(mp4)
        kl.mkdir(exist_ok=True)
        eski_sha = yk.dosya_sha256(mp4)
        onceki = kl / f'{eski_sha[:12]}.mp4'
        if not onceki.exists():
            shutil.copy2(mp4, onceki)
        meta = _surum_kaydi_yolu(onceki)
        if kayit is not None and not meta.exists() and kayit.get('yazili_sha256') in (None, eski_sha):
            gecici = meta.with_name(meta.name + '.tmp')
            gecici.write_text(json.dumps(surum_ozeti(kayit), ensure_ascii=False, indent=1), encoding='utf-8')
            os.replace(gecici, meta)
    if yeni_kayit is None:
        raise YenidenHatasi('Yeni yazı kaydı bulunamadı; klip değiştirilmedi.')
    try:
        klip_cift.degistir(mp4, yeni, yan_kayit_yolu(mp4), yeni_kayit)
    except ValueError as e:
        raise YenidenHatasi(str(e)) from e
    return str(onceki) if onceki else None


def surumler(json_yol: pathlib.Path) -> list[dict]:
    mp4 = pathlib.Path(json_yol).with_suffix('.mp4')
    kl = onceki_klasoru(mp4)
    if not kl.is_dir():
        return []
    liste = []
    for p in sorted(kl.glob('*.mp4'), key=lambda p: p.stat().st_mtime, reverse=True):
        meta = _surum_kaydi_oku(p)
        duz = meta.get('duzenleme') or {}
        liste.append({'sha12': p.stem, 'boyut': p.stat().st_size, 'zaman': int(p.stat().st_mtime),
                      'metin': meta.get('metin'), 'stil': meta.get('stil'), 'kaynak': meta.get('kaynak') or '',
                      'kaydedildi': meta.get('kaydedildi'), 'kes_bas': duz.get('kes_bas', 0),
                      'kes_son': duz.get('kes_son', 0), 'altyazi_duzeltme': len(duz.get('altyazi') or [])})
    return liste


def _surum_kaydi_oku(onceki: pathlib.Path) -> dict:
    try:
        meta = json.loads(_surum_kaydi_yolu(onceki).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return meta if isinstance(meta, dict) else {}


def geri_al(json_yol: pathlib.Path, sha12: str) -> dict:
    """onceki/<sha12>.mp4'ü klibin yerine koyar; şimdiki de onceki/'ye kopyalanır (hiçbir şey silinmez)."""
    if not re.fullmatch(r'[0-9a-f]{12}', sha12 or ''):
        raise YenidenHatasi('Sürüm kimliği geçersiz.')
    mp4 = pathlib.Path(json_yol).with_suffix('.mp4')
    kaynak = onceki_klasoru(mp4) / f'{sha12}.mp4'
    if not kaynak.is_file():
        raise YenidenHatasi('Bu sürüm bulunamadı.')
    kayit = yan_kayit_oku(mp4)
    if kayit is None:
        raise YenidenHatasi('Klibin yazı kaydı eksik; sürüm değişmedi.')
    sha = yk.dosya_sha256(kaynak)
    duz = _surum_kaydi_oku(kaynak).get('duzenleme')
    duz = dict(duz) if isinstance(duz, dict) and 'metin' in duz else {}
    yeni_kayit = {**kayit, 'yazili_sha256': sha,
                  'duzenleme': {**duz, 'geri_alinan': sha12, 'zaman': _simdi()}}
    onceki = _surum_degistir(mp4, kaynak, kayit, yeni_kayit)
    return {'sha256': sha, 'onceki': onceki, 'yol': str(mp4)}


def onizle(json_yol: pathlib.Path, istek: dict, saniye: float | None = None, ff: str | None = None) -> bytes:
    """Düzenlemenin tek karesi (540x960 PNG), dosya yazmadan."""
    ff = ff or yk.ffmpeg_bul()
    mp4, kayit, norm = _hazirla(json_yol, istek)
    sure = float(kayit['sure_sn'])
    t = norm['bas_sn'] + min(1.0, max(0.0, norm['bit_sn'] - norm['bas_sn']) / 2) if saniye is None else saniye
    t = max(norm['kes_bas'], min(float(t), sure - norm['kes_son'] - 0.1))   # özgün zaman çizgisi, kalan kısımda
    a, duzen, ayar = duzen_hesapla(norm, kayit)
    return _kare(ff, yk.temiz_yolu(mp4), t, a, duzen, kayit, norm, ayar)


def _kare(ff, kaynak, t, a, duzen, kayit, norm, ayar) -> bytes:
    with tempfile.TemporaryDirectory(prefix='klip-kare-') as tmp:
        k = pathlib.Path(tmp)
        alt_png, aciklama_png = katmanlari_yaz(a, duzen, kayit, norm, k)
        ass = ass_yaz(kayit, ayar['_stil_tanim'], k, norm, kesim=False) if kaynak else None
        if kaynak:
            girdi = ['-ss', f'{t:.3f}', '-i', str(kaynak)]
        else:   # örnek klip yok: koyu degrade zemin
            girdi = ['-f', 'lavfi', '-i', 'gradients=s=1080x1920:c0=0x1b2340:c1=0x0b0d17:d=1:speed=0']
        norm_t = {**norm, 'bas_sn': 0, 'bit_sn': 1e9}
        sz = suzgec(alt_png, aciklama_png, None, norm_t, 1e9, ONIZLEME) if not ass else \
            suzgec(alt_png, aciklama_png, ass.replace('altyazi.ass', 'kare.ass'), norm_t, 1e9, ONIZLEME)
        if ass:   # tek karede altyazı zamanı: ASS'i t kadar kaydır (yalnız bu kare için)
            _ass_kaydir(k / 'altyazi.ass', k / 'kare.ass', t)
        _calistir([ff, '-hide_banner', '-nostdin', '-loglevel', 'error', '-y', *girdi, '-i', alt_png,
                   *(['-i', aciklama_png] if aciklama_png else []), '-filter_complex', sz, '-map', '[v]',
                   '-frames:v', '1', 'kare.png'], k, 'Önizleme', zaman=120)
        return (k / 'kare.png').read_bytes()


def _ass_kaydir(kaynak: pathlib.Path, hedef: pathlib.Path, t: float) -> None:
    def kaydir(m):
        s = max(0.0, int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) - t)
        return f'{int(s // 3600)}:{int(s % 3600 // 60):02d}:{s % 60:05.2f}'
    metin = kaynak.read_text(encoding='utf-8-sig')
    metin = re.sub(r'(\d+):(\d{2}):(\d{2}\.\d{2})', kaydir, metin)
    hedef.write_text(metin, encoding='utf-8-sig')


def stil_kare(stil: dict, ornek_json: pathlib.Path | None = None, metin: str = 'Komixi örnek yazı: çığ ÖŞÜ',
              ff: str | None = None) -> bytes:
    """Stil yöneticisi önizlemesi: verilen (kaydedilmemiş olabilir) stil tanımıyla örnek kare."""
    ff = ff or yk.ffmpeg_bul()
    belge = copy.deepcopy(yk._stil_belgesi())
    stil = copy.deepcopy(stil)
    stil['kimlik'] = stil.get('kimlik') or '_onizleme'
    belge['stiller'] = [s for s in belge['stiller'] if s['kimlik'] != stil['kimlik']] + [stil]
    hatalar = klip_stil.dogrula(belge)
    if hatalar:
        raise YenidenHatasi(hatalar[0])
    kayit = None
    if ornek_json:
        kayit = yan_kayit_oku(pathlib.Path(ornek_json).with_suffix('.mp4'))
    kaynak = yk.temiz_yolu(pathlib.Path(ornek_json).with_suffix('.mp4')) if kayit else None
    if kayit is None:
        kayit = {'sure_sn': 30.0, 'yerlesim_ayar': {'duzen': 'kadraj'}, 'aciklama': {'oyun_var': True},
                 'metinler': {'ad': 'Yayıncı · Oyun', 'oyun': 'Oyun', 'kaynak': 'kick.com/yayinci', 'marka': 'Komixsi'},
                 'altyazi': None}
    norm = {'metin': metin, 'stil': stil['kimlik'], 'ozel': {}, 'boyut_carpan': 1.0, 'dikey_kayma': 0,
            'bas_sn': 0, 'bit_sn': float(kayit['sure_sn'])}
    hata = klip_stil.metin_hatasi(metin, klip_stil.yazi_tipi_yolu(stil['aciklama']['yazi_tipi'], belge), 'Örnek yazı')
    if hata:
        raise YenidenHatasi(hata)
    eski = yk._stil_belgesi
    yk._stil_belgesi = lambda: belge   # bu önizleme için geçici stil belgesi (diske yazılmaz)
    try:
        a, duzen, ayar = duzen_hesapla(norm, kayit)
        return _kare(ff, kaynak, min(2.0, float(kayit['sure_sn']) / 3), a, duzen, kayit, norm, ayar)
    finally:
        yk._stil_belgesi = eski


# ---------------------------------------------------------------- eski kliplere temiz kesim
def _yerlesim_ayar(paket: dict, vayar: dict) -> dict:
    d = paket.get('duzen') or {}
    mod = d.get('duzen') if isinstance(d, dict) else None
    plan = paket.get('kamera_plani') or {}
    ayar = {**vayar}
    if isinstance(d, dict) and d.get('kadraj_oran') is not None:
        ayar['kadraj_oran'] = d['kadraj_oran']
    if mod == 'kamera' and plan.get('duzen') == 'kamera':
        return {**ayar, 'duzen': 'kamera', '_kamera_plan': plan}
    ayar = {**ayar, 'duzen': 'kadraj' if mod in ('kamera', 'kadraj') else (mod or 'kadraj')}
    if 'merkez_x' in plan:
        ayar['_kamera_merkez_x'] = plan['merkez_x']
    return ayar


def temiz_uret_uygun(paket: dict) -> str | None:
    """Temiz kesim kaynaktan yeniden kesilebilir mi? Değilse Türkçe neden."""
    kurgu = (paket.get('video') or {}).get('kurgu') or {}
    if not paket.get('vod_url'):
        return 'kaynak yayın adresi kayıtlı değil'
    if not (isinstance(kurgu.get('kaynak_araligi'), list) and len(kurgu['kaynak_araligi']) == 2):
        return 'kesimin kaynak aralığı kayıtlı değil (eski klip)'
    if not isinstance(kurgu.get('korunan_araliklar'), list) or not kurgu['korunan_araliklar']:
        return 'kurgu aralıkları kayıtlı değil'
    return None


def _ses_dizisi(ff: str, mp4: pathlib.Path, sn: float = 15.0):
    import numpy as np
    r = subprocess.run([ff, '-hide_banner', '-loglevel', 'error', '-i', str(mp4), '-t', f'{sn}', '-vn', '-ac', '1',
                        '-ar', '8000', '-f', 's16le', '-'], capture_output=True, timeout=120)
    if r.returncode or not r.stdout:
        raise YenidenHatasi('ses okunamadı')
    return np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32)


def ses_hizasi(ff: str, a: pathlib.Path, b: pathlib.Path) -> tuple[float, float]:
    """(kayma sn, korelasyon) — iki klibin ilk 15 sn sesi; aynı kesimde kayma ~0, korelasyon ~1."""
    import numpy as np
    x, y = _ses_dizisi(ff, a), _ses_dizisi(ff, b)
    n = min(len(x), len(y))
    x, y = x[:n] - x[:n].mean(), y[:n] - y[:n].mean()
    if n < 8000 or not x.any() or not y.any():
        return 0.0, 0.0
    boy = 1 << (2 * n - 1).bit_length()
    kor = np.fft.irfft(np.fft.rfft(x, boy) * np.conj(np.fft.rfft(y, boy)), boy)
    pencere = 800   # ±0.1 sn ara
    aday = np.concatenate([kor[:pencere + 1], kor[-pencere:]])
    i = int(np.argmax(aday))
    kayma = i if i <= pencere else i - len(aday)
    return kayma / 8000, float(aday[i] / (np.linalg.norm(x) * np.linalg.norm(y)))


def temiz_uret(json_yol: pathlib.Path, ff: str | None = None, ayar: dict | None = None) -> dict:
    """Eski klip için temiz kesimi kaynaktan keser ve yanına yazar. Model çağırmaz. Hata: YenidenHatasi."""
    import klip_konusma
    import klip_youtube
    ff = ff or yk.ffmpeg_bul()
    json_yol = pathlib.Path(json_yol)
    mp4 = json_yol.with_suffix('.mp4')
    if yan_kayit_oku(mp4) is not None:
        return {'durum': 'zaten_var'}
    paket = json.loads(json_yol.read_text(encoding='utf-8'))
    neden = temiz_uret_uygun(paket)
    if neden:
        raise YenidenHatasi(f'Temiz kesim üretilemez: {neden}.')
    ayar = ayar or yk.ayar_yukle()
    try:
        vod, vayar = yk.vod_hazirla(paket['vod_url'], ayar)
    except yk.KlipHatasi as e:
        raise YenidenHatasi(f'Kaynak yayın açılamadı: {e}') from e
    kurgu = paket['video']['kurgu']
    a, b = (float(x) for x in kurgu['kaynak_araligi'])
    sure = b - a
    ayar_k = _yerlesim_ayar(paket, vayar)
    yazili = yk.klip_dogrula(ff, mp4)
    with tempfile.TemporaryDirectory(prefix='klip-temiz-') as tmp:
        k = pathlib.Path(tmp)
        try:
            if vod['platform'] == 'youtube':
                origin = max(0.0, a - 6)
                media, _ = klip_youtube.bolum_indir(vod, origin, min(vod['sure_sn'], b + 6), k / 'youtube.mkv', ff)
                kaynak, yerel = str(media), True
            else:
                kaynak = vod.get('hls') or vod['kaynak']
                bolumler = klip_konusma.hls_bolumleri(kaynak, yk.http_metin(kaynak))
                pre = max(0.0, a - 5)
                seek = klip_konusma.hls_pencere(bolumler, pre, min(vod['sure_sn'], b + 5), k / 'klip.m3u8')
                origin, kaynak, yerel = pre - seek, str(k / 'klip.m3u8'), True
        except (OSError, RuntimeError, ValueError) as e:
            raise YenidenHatasi(f'Kaynak kesit alınamadı: {e}') from e
        vod_o = {**vod, 'oyun': paket.get('oyun')}
        metinler = yk.klip_metinleri(vod_o, None, ayar_k)
        for ad, m in metinler.items():   # drawtext textfile= girdileri (yazılı çıktı atılır; temiz çıktı yazısızdır)
            (k / f't_{ad}.txt').write_text(m or ' ', encoding='utf-8')
        filtre = yk.filtre_yaz(yk.font_bul(), metinler, ayar=ayar_k, aciklama=None, temiz=True)
        r = subprocess.run(yk.ffmpeg_komutu(ff, kaynak, a - origin, sure, 'atla.mp4', filtre, yerel, None,
                                            temiz_cikti='temiz-ham.mp4'),
                           cwd=k, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=1200)
        if r.returncode or not (k / 'temiz-ham.mp4').exists():
            raise YenidenHatasi(f'Temiz kesim ffmpeg hatası: {r.stderr.strip()[-400:]}')
        temiz = k / 'temiz-ham.mp4'
        korunan = kurgu['korunan_araliklar']
        if not (len(korunan) == 1 and korunan[0][0] <= .01 and abs(korunan[0][1] - sure) <= .05):
            klip_kurgu.kes_uygula(ff, temiz, k / 'temiz-kurgu.mp4', korunan)
            temiz = k / 'temiz-kurgu.mp4'
        bilgi = yk.klip_dogrula(ff, temiz)
        if abs(bilgi['sure_sn'] - yazili['sure_sn']) > .15:
            raise YenidenHatasi(f"Temiz kesim süresi tutmadı ({bilgi['sure_sn']} / {yazili['sure_sn']} sn).")
        kayma, kor = ses_hizasi(ff, temiz, mp4)
        if abs(kayma) > .05 or kor < .8:
            raise YenidenHatasi(f'Temiz kesimin sesi yazılı klibe uymuyor (kayma {kayma:+.3f} sn, benzerlik {kor:.2f}).')
        olaylar = klip_kurgu.altyazi_olaylari(klip_kurgu.kelimeler_oku(paket), a, korunan) or None
        ay = paket.get('aciklama_yazisi') or {}
        metinler_son = yk.klip_metinleri(vod_o, {'satirlar': ay.get('satirlar') or []} if ay else None, ayar_k)
        kayit = yk.temiz_yan_kaydi(
            metinler=metinler_son, aciklama_metni=ay.get('metin'),
            stil=ay.get('stil') or (paket.get('duzen') or {}).get('aciklama_stil') or yk.aciklama_stili(ayar_k),
            ayar_k=ayar_k, oyun_var=bool(paket.get('oyun')), olaylar=olaylar,
            alt_pay=kurgu.get('altyazi_alt_pay'), sure_sn=bilgi['sure_sn'])
        kayit['kaynak'] = {'tur': 'temiz-uret', 'ses_kayma_sn': round(kayma, 3), 'ses_benzerlik': round(kor, 3)}
        yk.temiz_kaydet(temiz, mp4, kayit)
    return {'durum': 'uretildi', 'ses_kayma_sn': round(kayma, 3), 'ses_benzerlik': round(kor, 3),
            'sure_sn': bilgi['sure_sn']}


# ---------------------------------------------------------------- komut satırı
def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    alt = p.add_subparsers(dest='komut', required=True)
    i = alt.add_parser('isle'); i.add_argument('json'); i.add_argument('--istek', default='{}')
    i.add_argument('--cikti'); i.add_argument('--kaydetme', action='store_true')
    o = alt.add_parser('onizle'); o.add_argument('json'); o.add_argument('--istek', default='{}')
    o.add_argument('--saniye', type=float); o.add_argument('--cikti', required=True)
    g = alt.add_parser('geri-al'); g.add_argument('json'); g.add_argument('sha12')
    t = alt.add_parser('temiz-uret'); t.add_argument('json', nargs='+')
    a = p.parse_args(argv)
    try:
        if a.komut == 'isle':
            s = isle(pathlib.Path(a.json), json.loads(a.istek), kaydet=not a.kaydetme,
                     cikti=pathlib.Path(a.cikti) if a.cikti else None)
        elif a.komut == 'onizle':
            pathlib.Path(a.cikti).write_bytes(onizle(pathlib.Path(a.json), json.loads(a.istek), a.saniye))
            s = {'cikti': a.cikti}
        elif a.komut == 'geri-al':
            s = geri_al(pathlib.Path(a.json), a.sha12)
        else:
            s = {}
            for j in a.json:
                try:
                    s[j] = temiz_uret(pathlib.Path(j))
                except YenidenHatasi as e:
                    s[j] = {'durum': 'hata', 'neden': str(e)}
    except YenidenHatasi as e:
        print(f'HATA: {e}', file=sys.stderr)
        return 2
    print(json.dumps(s, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
