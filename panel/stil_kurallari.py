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


# ---------------------------------------------------------------- taslağa özel yazı görünümü (Faz D kesit taslağı)
# Boş alan = stilin ayarı. Hem panel (form) hem PC (iş verisi) aynı kuralla çözer; böylece panelin kabul ettiği her
# seçim render kodunda da geçerlidir. Kanca kartının boyutu "en çok"tur: uzun kanca sığmazsa kart kendisi küçültür.
YAZI_KONUM = {'yukari': 1150, 'asagi': 760, 'en-asagi': 560}   # altyazının alttan payı (px, 1080x1920); stilin ayarı 955
# 'yukari': kanca kartı tools/kesit_uret.kanca_karti'da altyazı bloğunun üstünde kalacak biçimde küçülür (çarpmaz).
YAZI_ALT_PAY = 955
_YAZI_ALANLAR = {
    'kanca': {'yazi_tipi': 'Kanca yazı tipi', 'boyut': 'Kanca yazı boyutu', 'renk': 'Kanca yazı rengi',
              'zemin_renk': 'Kanca zemin rengi'},
    'altyazi': {'yazi_tipi': 'Altyazı yazı tipi', 'boyut': 'Altyazı boyutu', 'renk': 'Altyazı rengi',
                'vurgu_renk': 'Altyazı vurgu rengi', 'konum': 'Altyazı konumu'},
}
_YAZI_BOYUT = {'kanca': (40, 84), 'altyazi': (32, 96)}


def yazi_coz(ham, tipler) -> tuple[dict, list[str]]:
    """Taslağın yazı görünümü seçimi -> (düzgün seçim, Türkçe hatalar). tipler: sunulabilen yazı tipi kimlikleri.
    Hata varsa seçim {} döner (yarım seçim uygulanmaz)."""
    if not isinstance(ham, dict) or set(ham) - set(_YAZI_ALANLAR) \
            or any(not isinstance(g, dict) or set(g) - set(_YAZI_ALANLAR[ad]) for ad, g in ham.items()):
        return {}, ['Yazı görünümü alanları geçersiz.']
    yazi: dict = {}
    h: list[str] = []
    for grup, alanlar in _YAZI_ALANLAR.items():
        g = ham.get(grup) or {}
        cikti = {}
        for alan, ad in alanlar.items():
            v = g.get(alan)
            v = v.strip() if isinstance(v, str) else v
            if v in (None, ''):
                continue
            if alan == 'yazi_tipi':
                if v not in tipler:
                    h.append(f"{ad}: seçilen yazı tipi artık listede yok ({str(v)[:30]}); başka yazı tipi ya da "
                             "'Stilin ayarı'nı seç.")
                    continue
            elif alan == 'boyut':
                en_az, en_cok = _YAZI_BOYUT[grup]
                try:
                    v = int(v) if not isinstance(v, bool) and float(v) == int(float(v)) else None
                except (TypeError, ValueError):
                    v = None
                if v is None or not en_az <= v <= en_cok:
                    h.append(f'{ad} {en_az}–{en_cok} arasında olmalı.')
                    continue
            elif alan == 'konum':
                if v not in YAZI_KONUM:
                    h.append(f'{ad} geçersiz.')
                    continue
            else:
                if not isinstance(v, str) or not RENK.match(v):
                    h.append(f'{ad} geçersiz: #RRGGBB biçiminde olmalı.')
                    continue
                v = v.upper()
            cikti[alan] = v
        if cikti:
            yazi[grup] = cikti
    return ({}, h) if h else (yazi, [])


def yazi_uygula(stil: dict, yazi: dict) -> dict:
    """Stilin derin kopyasına taslağın seçimini yazar (yazi önceden yazi_coz'dan geçmiş olmalı).
    Kart: aciklama.yazi_tipi/boyut_en_cok/yazi_renk/kutu_renk. Altyazı: altyazi.* ve alt_pay (konum)."""
    import copy
    s = copy.deepcopy(stil)
    k, a = (yazi or {}).get('kanca') or {}, (yazi or {}).get('altyazi') or {}
    ac, ay = s['aciklama'], s['altyazi']
    for alan, hedef in (('yazi_tipi', 'yazi_tipi'), ('boyut', 'boyut_en_cok'), ('renk', 'yazi_renk'),
                        ('zemin_renk', 'kutu_renk')):
        if alan in k:
            ac[hedef] = k[alan]
    if a:
        for alan in ('yazi_tipi', 'boyut', 'renk', 'vurgu_renk'):
            if alan in a:
                ay[alan] = a[alan]
        ay['alt_pay'] = YAZI_KONUM.get(a.get('konum'), YAZI_ALT_PAY)
    return s


# ---------------------------------------------------------------- okunurluk (yalnız uyarı; kayıt engellenmez)
# Tek kural: panel sunucuda (kayıttan sonra) ve kesit.js canlı önizlemede aynı sayılarla hesaplar.
OKUNUR_EN_AZ = 3.0          # WCAG büyük/kalın yazı eşiği (kanca ve altyazı büyük ve kalın)
VURGU_FARK_EN_AZ = 30.0     # CIE76 renk farkı; altında vurgulanan kelime yazıdan ayırt edilmez
KONTUR_RENK = '#101010'     # zeminsiz kartın ve altyazının kontur rengi (kesit_uret, klip_stil ASS)
OKUNUR_ADLAR = {'#000000': 'siyah', '#FFFFFF': 'beyaz', '#FFD400': 'sarı', '#00E5FF': 'camgöbeği',
                '#7CFF4F': 'yeşil', '#FF4FD8': 'pembe'}   # öneriler panelin renk listesinden (kesit.YAZI_RENKLER)
_VURGU_ADAY = ('#FFD400', '#00E5FF', '#7CFF4F', '#FF4FD8', '#FFFFFF')
OKUNUR_METIN = {'kanca_kart': 'Kanca yazısı kartın zemininde zor okunur.',
                'kanca_kontur': 'Kanca yazısı koyu çerçevesinin üstünde zor okunur.',
                'altyazi': 'Altyazı koyu çerçevesinin üstünde zor okunur.',
                'vurgu_yakin': 'Vurgulanan kelime yazıyla neredeyse aynı renkte; fark edilmez.',
                'vurgu_koyu': 'Vurgulanan kelime koyu çerçevesinin üstünde zor okunur.',
                'kanca_kisi': 'Yazıyı', 'altyazi_kisi': 'Altyazıyı', 'vurgu_kisi': 'Vurguyu'}


def _rgb(hex_: str) -> tuple[float, float, float]:
    h = str(hex_ or '#000000').lstrip('#')
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _bagil(rgb) -> float:
    d = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * d[0] + 0.7152 * d[1] + 0.0722 * d[2]


def kontrast(a: str, b: str) -> float:
    """WCAG 2 kontrast oranı (1..21)."""
    x, y = sorted((_bagil(_rgb(a)), _bagil(_rgb(b))), reverse=True)
    return (x + 0.05) / (y + 0.05)


def renk_farki(a: str, b: str) -> float:
    """CIE76 ΔE (D65): iki rengin göze ne kadar farklı geldiği."""
    def lab(h):
        d = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in _rgb(h)]
        x = (0.4124 * d[0] + 0.3576 * d[1] + 0.1805 * d[2]) / 0.95047
        y = 0.2126 * d[0] + 0.7152 * d[1] + 0.0722 * d[2]
        z = (0.0193 * d[0] + 0.1192 * d[1] + 0.9505 * d[2]) / 1.08883
        f = [t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116 for t in (x, y, z)]
        return 116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])
    p, q = lab(a), lab(b)
    return sum((i - j) ** 2 for i, j in zip(p, q)) ** 0.5


def _karisim(on: str, alfa: float, arka: str) -> str:
    o, r = _rgb(on), _rgb(arka)
    return '#' + ''.join(f'{round((alfa * i + (1 - alfa) * j) * 255):02X}' for i, j in zip(o, r))


def _zeminler(ac: dict) -> list[str]:
    """Kanca yazısının arkasındaki gerçek zemin: kart (yarı saydamsa altındaki video en açık ve en koyu
    olduğunda) ya da zeminsiz stilde koyu kontur."""
    if ac.get('kutu') != 'dolu':
        return [KONTUR_RENK]
    alfa = max(0, min(255, int(ac.get('kutu_opaklik', 200)))) / 255
    k = ac.get('kutu_renk') or '#000000'
    return [k] if alfa >= 1 else [_karisim(k, alfa, '#000000'), _karisim(k, alfa, '#FFFFFF')]


def _okunur_mu(renk: str, zeminler: list[str]) -> bool:
    return min(kontrast(renk, z) for z in zeminler) >= OKUNUR_EN_AZ


def _oneri(ad: str, deger: str, kisi: str) -> dict:
    return {'ad': ad, 'deger': deger, 'etiket': f'{kisi} {OKUNUR_ADLAR.get(deger, deger)} yap'}


def okunurluk(stil: dict, yazi: dict) -> list[dict]:
    """Stilin ayarı + taslağın seçimi (yazi_uygula ile, üreticinin kullanacağı renkler) okunur mu?
    Dönen: [{'alan': 'kanca'|'altyazi'|'vurgu', 'metin': str, 'oneri': {'ad', 'deger', 'etiket'}}]."""
    s = yazi_uygula({'aciklama': dict(stil.get('aciklama') or {}), 'altyazi': dict(stil.get('altyazi') or {})},
                    yazi or {})
    ac, ay = s['aciklama'], s['altyazi']
    u = []
    zem = _zeminler(ac)
    if not _okunur_mu(ac.get('yazi_renk') or '#FFFFFF', zem):
        en_iyi = max(('#000000', '#FFFFFF'), key=lambda r: min(kontrast(r, z) for z in zem))
        u.append({'alan': 'kanca', 'metin': OKUNUR_METIN['kanca_kart' if ac.get('kutu') == 'dolu' else 'kanca_kontur'],
                  'oneri': _oneri('yazi_kanca_renk', en_iyi, OKUNUR_METIN['kanca_kisi'])})
    renk = ay.get('renk') or '#FFFFFF'
    if not _okunur_mu(renk, [KONTUR_RENK]):
        u.append({'alan': 'altyazi', 'metin': OKUNUR_METIN['altyazi'],
                  'oneri': _oneri('yazi_altyazi_renk', '#FFFFFF', OKUNUR_METIN['altyazi_kisi'])})
        renk = '#FFFFFF'          # vurgu önerisi düzeltilmiş yazıya göre seçilsin
    vurgu = ay.get('vurgu_renk') or '#FFDF00'
    if renk_farki(vurgu, ay.get('renk') or '#FFFFFF') < VURGU_FARK_EN_AZ or not _okunur_mu(vurgu, [KONTUR_RENK]):
        aday = next((r for r in _VURGU_ADAY if renk_farki(r, renk) >= VURGU_FARK_EN_AZ
                     and _okunur_mu(r, [KONTUR_RENK])), '#FFD400')
        yakin = renk_farki(vurgu, ay.get('renk') or '#FFFFFF') < VURGU_FARK_EN_AZ
        u.append({'alan': 'vurgu', 'metin': OKUNUR_METIN['vurgu_yakin' if yakin else 'vurgu_koyu'],
                  'oneri': _oneri('yazi_altyazi_vurgu_renk', aday, OKUNUR_METIN['vurgu_kisi'])})
    return u


def okunurluk_kurali() -> dict:
    """kesit.js'nin aynı hesabı yapması için sayılar (tek kaynak burası)."""
    return {'en_az': OKUNUR_EN_AZ, 'vurgu_fark': VURGU_FARK_EN_AZ, 'kontur': KONTUR_RENK, 'adlar': OKUNUR_ADLAR,
            'vurgu_aday': list(_VURGU_ADAY), 'metin': OKUNUR_METIN}
