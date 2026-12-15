"""Klip yazı stilleri: otomasyon/stiller.json okuma, doğrulama ve yazılabilirlik denetimi (Faz C).

Okuyanlar: yayin_klip.py (açıklama + alt satır katmanı), klip_kurgu.py (altyazı ASS stili),
klip_yeniden.py (panelden düzenlenen klibi temiz kesimden yeniden işleme). Panelin Stiller ekranı
dosyayı yazıcı üzerinden değiştirir; PC ajanı panelden gelen daha yeni sürümü ONBELLEK'e yazar ve
burada daha yüksek 'surum' kazanır (depo henüz çekilmemiş olsa da yeni stil kullanılır).
"""
from __future__ import annotations

import copy
import json
import os
import pathlib
import re
import sys
import unicodedata

ROOT = pathlib.Path(__file__).resolve().parents[1]
STILLER = ROOT / 'otomasyon' / 'stiller.json'
ONBELLEK = pathlib.Path(os.environ.get('KLIP_STIL_ONBELLEK') or
                        (pathlib.Path.home() / '.icerik-paneli' / 'stiller.json'))
RENK = re.compile(r'^#[0-9A-Fa-f]{6}$')
KIMLIK = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$')
KANALLAR = ('komixi',)
SISTEM_FONT = {'Arial': ('arialbd.ttf', 'Arial Bold.ttf', 'DejaVuSans-Bold.ttf')}
AZAMI_STIL = 40


_ALT = {'yazi_tipi': 'anton', 'yazi_renk': '#FFFFFF', 'oyun_renk': '#FFD54A', 'soluk_renk': '#CCCCCC', 'kontur': 5}
_ALTYAZI = {'yazi_tipi': 'arial-kalin', 'boyut': 56, 'renk': '#FFFFFF', 'vurgu_renk': '#FFDF00', 'kontur': 4}
YEDEK = {   # stiller.json surum 1 ile aynı (test_klip_stil denetler); dosya bozulursa kullanılır
    'surum': 1,
    'yazi_tipleri': [
        {'kimlik': 'anton', 'ad': 'Anton', 'dosya': 'otomasyon/fontlar/Anton-Regular.ttf',
         'lisans': 'SIL Open Font License 1.1', 'lisans_dosyasi': 'otomasyon/fontlar/Anton-OFL.txt'},
        {'kimlik': 'arial-kalin', 'ad': 'Arial Bold', 'dosya': '', 'sistem': 'Arial',
         'lisans': 'Windows sistem yazı tipi: yalnız videoya işlenir, dağıtılmaz', 'lisans_dosyasi': ''}],
    'stiller': [
        {'kimlik': 'A', 'ad': 'Sarı etiket', 'aciklama': {
            'yazi_tipi': 'anton', 'kutu': 'dolu', 'kutu_renk': '#FFD54A', 'kutu_opaklik': 255, 'cerceve_renk': '',
            'kutu_golge': True, 'yazi_renk': '#0B0D17', 'vurgu_renk': '', 'kontur': 0, 'golge': 0},
         'alt': dict(_ALT), 'altyazi': dict(_ALTYAZI)},
        {'kimlik': 'B', 'ad': 'Koyu etiket', 'aciklama': {
            'yazi_tipi': 'anton', 'kutu': 'dolu', 'kutu_renk': '#0B0D17', 'kutu_opaklik': 214, 'cerceve_renk': '#FFD54A',
            'kutu_golge': True, 'yazi_renk': '#FFFFFF', 'vurgu_renk': '#FFD54A', 'kontur': 0, 'golge': 0},
         'alt': dict(_ALT), 'altyazi': dict(_ALTYAZI)},
        {'kimlik': 'C', 'ad': 'Zeminsiz kontur', 'aciklama': {
            'yazi_tipi': 'anton', 'kutu': 'yok', 'kutu_renk': '#000000', 'kutu_opaklik': 0, 'cerceve_renk': '',
            'kutu_golge': False, 'yazi_renk': '#FFFFFF', 'vurgu_renk': '#FFD54A', 'kontur': 9, 'golge': 8},
         'alt': dict(_ALT), 'altyazi': dict(_ALTYAZI)}],
    'varsayilan': {'komixi': 'B'},
}


class StilHatasi(ValueError):
    """Stil dosyası bozuk ya da istenen stil/yazı tipi yok (Türkçe, kullanıcıya gösterilebilir)."""


# ---------------------------------------------------------------- okuma
def _oku(yol: pathlib.Path) -> dict | None:
    try:
        d = json.loads(yol.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def yukle(yol: pathlib.Path | None = None, onbellek: pathlib.Path | None = None, yedekli: bool = True) -> dict:
    """Depodaki dosya ile ajanın önbelleğinden 'surum'u büyük ve geçerli olanı döndürür.
    İkisi de bozuksa (yedekli) yerleşik A/B/C (YEDEK) döner ve uyarı yazılır: klip hattı stil dosyası yüzünden durmaz."""
    adaylar = []
    for y in (yol or STILLER, onbellek if onbellek is not None else (None if yol else ONBELLEK)):
        if y is None:
            continue
        d = _oku(pathlib.Path(y))
        if d is not None and not dogrula(d):
            adaylar.append(d)
    if not adaylar:
        if yedekli and yol is None:
            print(f'UYARI: {STILLER} okunamadı ya da geçersiz; yerleşik A/B/C stilleri kullanılıyor', file=sys.stderr)
            return copy.deepcopy(YEDEK)
        raise StilHatasi(f'stil dosyası okunamadı ya da geçersiz: {yol or STILLER}')
    return max(adaylar, key=lambda d: int(d.get('surum') or 0))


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
    for t in tipler:
        if not isinstance(t, dict) or not KIMLIK.match(str(t.get('kimlik', ''))):
            h.append('yazı tipi kimliği geçersiz')
            continue
        if not str(t.get('lisans') or '').strip():
            h.append(f"{t['kimlik']}: lisans yazılmamış")
        if not (t.get('dosya') or t.get('sistem')):
            h.append(f"{t['kimlik']}: dosya ya da sistem adı yok")
        dosya = str(t.get('dosya') or '')
        if dosya and ('..' in dosya or dosya.startswith(('/', '\\')) or ':' in dosya):
            h.append(f"{t['kimlik']}: dosya yolu depo içinde olmalı")
        tip_ad.add(t['kimlik'])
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


# ---------------------------------------------------------------- erişim
def yazi_tipi_yolu(kimlik: str, belge: dict | None = None) -> str:
    """Yazı tipinin diskteki yolu (depodaki dosya ya da sistem yazı tipi). Yoksa StilHatasi."""
    belge = belge or yukle()
    for t in belge['yazi_tipleri']:
        if t['kimlik'] != kimlik:
            continue
        if t.get('dosya'):
            p = ROOT / t['dosya']
            if p.is_file():
                return str(p)
            raise StilHatasi(f"yazı tipi dosyası yok: {t['dosya']}")
        for ad in SISTEM_FONT.get(t.get('sistem', ''), ()):
            for kok in (pathlib.Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts',
                        pathlib.Path('/usr/share/fonts/truetype/dejavu')):
                if (kok / ad).is_file():
                    return str(kok / ad)
        raise StilHatasi(f"sistem yazı tipi bulunamadı: {t.get('sistem')}")
    raise StilHatasi(f'yazı tipi tanımlı değil: {kimlik}')


def yazi_tipi(kimlik: str, belge: dict | None = None) -> dict:
    belge = belge or yukle()
    for t in belge['yazi_tipleri']:
        if t['kimlik'] == kimlik:
            return t
    raise StilHatasi(f'yazı tipi tanımlı değil: {kimlik}')


def varsayilan(kanal: str = 'komixi', belge: dict | None = None) -> str:
    belge = belge or yukle()
    return belge['varsayilan'][kanal]


def stil_bul(kimlik: str | None, belge: dict | None = None, kanal: str = 'komixi') -> dict:
    """Stilin derin kopyası; kimlik boşsa kanalın varsayılanı. Bilinmeyen kimlik StilHatasi."""
    belge = belge or yukle()
    kimlik = str(kimlik or varsayilan(kanal, belge)).strip()
    for s in belge['stiller']:
        if s['kimlik'] == kimlik or (len(kimlik) == 1 and s['kimlik'] == kimlik.upper()):
            return copy.deepcopy(s)
    raise StilHatasi(f'stil tanımlı değil: {kimlik}')


def kimlikler(belge: dict | None = None) -> tuple[str, ...]:
    belge = belge or yukle()
    return tuple(s['kimlik'] for s in belge['stiller'])


def renk(hex_: str, alfa: int | None = None) -> tuple:
    r, g, b = int(hex_[1:3], 16), int(hex_[3:5], 16), int(hex_[5:7], 16)
    return (r, g, b) if alfa is None else (r, g, b, alfa)


def ass_renk(hex_: str) -> str:
    """#RRGGBB -> ASS &H00BBGGRR."""
    return f'&H00{hex_[5:7]}{hex_[3:5]}{hex_[1:3]}'.upper()


def ass_stil_satiri(altyazi: dict, alt_pay: int, belge: dict | None = None) -> tuple[str, str | None]:
    """ASS 'Style: Default' satırı ve (repo yazı tipiyse) fontsdir'e kopyalanacak dosya."""
    t = yazi_tipi(altyazi['yazi_tipi'], belge)
    ad = t.get('sistem') or _font_aile(yazi_tipi_yolu(t['kimlik'], belge))
    satir = (f"Style: Default,{ad},{int(altyazi['boyut'])},{ass_renk(altyazi['vurgu_renk'])},"
             f"{ass_renk(altyazi['renk'])},&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,"
             f"{int(altyazi['kontur'])},1,2,100,100,{int(alt_pay)},1")
    return satir, (None if t.get('sistem') else yazi_tipi_yolu(t['kimlik'], belge))


def _font_aile(yol: str) -> str:
    try:
        from fontTools.ttLib import TTFont
        f = TTFont(yol, lazy=True)
        for kayit in f['name'].names:
            if kayit.nameID == 1:
                return kayit.toUnicode()
    except Exception:   # noqa: BLE001 - fontTools yoksa dosya adından
        pass
    return pathlib.Path(yol).stem.split('-')[0]


# ---------------------------------------------------------------- yazılabilirlik
_CMAP: dict[str, set[int] | None] = {}


def _cmap(yol: str) -> set[int] | None:
    if yol not in _CMAP:
        try:
            from fontTools.ttLib import TTFont
            _CMAP[yol] = set(TTFont(yol, lazy=True).getBestCmap() or {})
        except Exception:   # noqa: BLE001 - fontTools yok: yalnız emoji denetimi yapılır
            _CMAP[yol] = None
    return _CMAP[yol]


def _emoji_mi(ch: str) -> bool:
    o = ord(ch)
    return (0x1F000 <= o <= 0x1FAFF or 0x2600 <= o <= 0x27BF or 0xFE00 <= o <= 0xFE0F or o == 0x200D
            or 0x1F1E6 <= o <= 0x1F1FF or unicodedata.category(ch) == 'So')


def eksik_karakterler(metin: str, yol: str) -> list[str]:
    """Yazı tipinde çizilemeyecek karakterler (sırasıyla, tekrarsız). Boşluk ve satır sonu sayılmaz."""
    cmap = _cmap(yol)
    eksik: list[str] = []
    for ch in metin or '':
        if ch in ' \n\t' or ch in eksik:
            continue
        if (cmap is not None and ord(ch) not in cmap) or (cmap is None and _emoji_mi(ch)):
            eksik.append(ch)
    return eksik


def metin_hatasi(metin: str, yol: str, alan: str = 'Yazı') -> str | None:
    """Çizilemeyen karakter varsa kullanıcıya gösterilecek Türkçe ileti, yoksa None."""
    if any(unicodedata.category(c) in ('Cc', 'Cf') and c not in '\n' for c in metin or ''):
        return f'{alan}: görünmeyen denetim karakteri var; metni yeniden yazın.'
    eksik = eksik_karakterler(metin, yol)
    if not eksik:
        return None
    emoji = [c for c in eksik if _emoji_mi(c)]
    goster = ' '.join(eksik[:6])
    if emoji:
        return (f'{alan}: emoji videoya yazılamıyor ({goster}). Seçili yazı tipinde emoji yok; '
                'emojiyi silin ya da başlık/açıklamaya yazın.')
    return f'{alan}: bu yazı tipinde şu karakterler yok: {goster}. Başka yazı tipi seçin ya da karakteri değiştirin.'


if __name__ == '__main__':   # py tools/klip_stil.py  -> dosyayı denetle
    try:
        b = yukle(STILLER, onbellek=pathlib.Path('/nonexistent'))
    except StilHatasi as e:
        print(e)
        sys.exit(1)
    print(f"stiller.json geçerli: surum {b['surum']}, {len(b['stiller'])} stil, varsayılan {b['varsayilan']}")
