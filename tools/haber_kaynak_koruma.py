"""Modelin eklediği somut olguları alınmış kaynak metnine bağlar."""
import json
import re
import unicodedata


def norm(text):
    text = unicodedata.normalize('NFKD', str(text)).casefold()
    text = ''.join(c for c in text if not unicodedata.combining(c)).replace('ı', 'i')
    text = re.sub(r'\bgta\s*vi\b', 'gta 6', text)
    return re.sub(r'\s+', ' ', text)


CARPANLAR = {
    # Türkçe çekim ekleri ("15 binden", "19 milyondan", "14,4 milyonluk") aynı değerdir.
    r'bin(?:lik|den|de|e|i|in|le)?|thousand|mil|mille|tausend|тысяч\w*': 10 ** 3,
    r'milyon\w*|millions?|millones|millon|milioni?|millionen|miljoen\w*|mio|mln|миллион\w*': 10 ** 6,
    r'milyar\w*|billions?|bn|milliards?|miliardi?|milliarden|miljard\w*|mrd|mld|миллиард\w*': 10 ** 9,
}
# Çince/Japonca çarpanlar sayıya bitişik yazılır: "1.5 万" = 15,000, "1940万" = 19,400,000.
CJK_CARPANLAR = {'千': 10 ** 3, '万': 10 ** 4, '萬': 10 ** 4, '亿': 10 ** 8, '億': 10 ** 8}
CJK = '⺀-鿿豈-﫿＀-￯'


def carpan_ac(match):
    number, word = match.group(1).replace(',', '.'), match.group(2)
    factor = CJK_CARPANLAR.get(word) or next(v for k, v in CARPANLAR.items() if re.fullmatch(k, word))
    return str(round(float(number) * factor))


def sayilar(text):
    # Dil çevirisi binlik/ondalık ayıracı değiştirebilir; değer korunur.
    original = text
    # "19.4M" (İngilizce kısaltma) büyük M ile milyondur; küçük "m" metre/dakika olabileceği için sayılmaz.
    text = re.sub(r'(?<![\d.,])(\d+(?:[.,]\d{1,2})?)\s?M\b', r'\1 million', str(text))
    text = re.sub(r'\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b', r'\3-\2-\1', norm(text))
    text = re.sub(r'(\d{4}-\d{2}-\d{2})t(?=\d)', r'\1 ', text)
    # "PlayStation 5" kaynaktaki "PS5" ile aynı platformdur; sürüm rakamı ayrı sayı değildir
    # (platform iddiası PLATFORMLAR denetiminde ayrıca doğrulanır).
    text = re.sub(r'\b(?:playstation|ps)\s*([1-5])\b', r'ps\1', text)
    # İngilizce sıra sayıları ("1st", "2nd", "3rd", "10th") ve Fransızca "1er" sayı değeridir (2026-12-10 yanlış reddi).
    text = re.sub(r'(?<![\w.,])(\d+)(?:st|nd|rd|th)\b', r'\1', text)
    text = re.sub(r'(?<![\w.,])1er\b', '1', text)
    # "15 bin", "15 mil", "1,5 million" kaynaktaki "15,000"/"1.5 million" ile aynı değerdir.
    # Önceki virgül/nokta yalnız rakamdan sonra gelirse sayının ayıracıdır; "IGN，1900万" (norm tam genişlik
    # virgülü ","ye çevirir) ya da "IGN,19 million" noktalamadır, çarpan yine açılır.
    once = r'(?<!\d)(?<!\d[.,])'
    text = re.sub(once + r'(\d+(?:[.,]\d{1,2})?)\s*(' + '|'.join(CARPANLAR) + r')\.?(?!\w)', carpan_ac, text)
    text = re.sub(once + r'(\d+(?:[.,]\d{1,2})?)\s*([' + ''.join(CJK_CARPANLAR) + '])', carpan_ac, text)
    # Çince metinde sayı yazıya bitişiktir ("达19,436,387人"); CJK harfi sayının parçası değil, sınırıdır.
    text = re.sub('(?<=[' + CJK + r'])(?=\d)|(?<=\d)(?=[' + CJK + '])', ' ', text)
    # Fransızca/İsveççe binlik ayıracı boşluktur: "15 000" = 15,000.
    text = re.sub(r'(?<![\d.,])\d{1,3}(?: \d{3})+(?![.,]?\d)', lambda m: m.group(0).replace(' ', ''), text)
    found = set()
    for value in re.findall(r'(?<!\w)\d+(?:[.,]\d+)*(?!\w)', text):
        parts = re.split(r'[.,]', value)
        if len(parts) > 1 and len(parts[-1]) in (1, 2):
            integer = ''.join(parts[:-1]).lstrip('0') or '0'
            fraction = parts[-1].rstrip('0')
            found.add(integer + ('.' + fraction if fraction else ''))
        else:
            found.add(''.join(parts).lstrip('0') or '0')
    for month, aliases in enumerate(AYLAR, 1):
        if any(ay_var(original, w) for w in aliases):
            found.add(str(month))
    return found


PLATFORMLAR = {
    'ps5': r'\b(?:ps\s*5|playstation\s*5)\b',
    'ps4': r'\b(?:ps\s*4|playstation\s*4)\b',
    'xbox': r'\bxbox\b', 'switch': r'\b(?:nintendo\s+)?switch\b',
    'pc': r'\b(?:pc|windows)\b', 'android': r'\bandroid\b', 'ios': r'\bios\b',
    'steam': r'\bsteam\b', 'epic': r'\bepic(?: games)?(?: store)?\b',
}
PARALAR = {'usd': r'\$|\busd\b|\bdollars?\b|\bdolar\b',
           'eur': r'€|\beur\b|\beuros?\b', 'gbp': r'£|\bgbp\b|\bpounds?\b|\bsterlin\b',
           # "TRY" kodu yazılmaz: küçük harfe indirilen metinde İngilizce "try" fiiliyle karışır.
           'try': r'₺|\btl\b|\blira\b'}
AYLAR = [
    ('january', 'ocak', 'enero', 'janvier', 'januar', 'gennaio', 'январ'),
    ('february', 'subat', 'febrero', 'fevrier', 'februar', 'febbraio', 'феврал'),
    ('march', 'mart', 'marzo', 'mars', 'marz', 'марта'),
    ('april', 'nisan', 'abril', 'avril', 'aprile', 'апрел'),
    ('may', 'mayis', 'mayo', 'mai', 'maggio', 'мая'),
    ('june', 'haziran', 'junio', 'juin', 'juni', 'giugno', 'июн'),
    ('july', 'temmuz', 'julio', 'juillet', 'juli', 'luglio', 'июл'),
    ('august', 'agustos', 'agosto', 'aout', 'август'),
    ('september', 'eylul', 'septiembre', 'septembre', 'settembre', 'сентябр'),
    ('october', 'ekim', 'octubre', 'octobre', 'oktober', 'ottobre', 'октябр'),
    ('november', 'kasim', 'noviembre', 'novembre', 'ноябр'),
    ('december', 'aralik', 'diciembre', 'decembre', 'dezember', 'dicembre', 'декабр'),
]
# Bunlar özel ad değildir; İngilizce cümle/başlık büyük harfi varlık sayılmaz.
GENEL = set(('the a an this that these those it its they their we our you your he she his her '
    'in on at by for from to of and or but as with without after before during if while '
    'new latest next first second third last more most major big small free play days '
    'game games gaming players player fans users update patch release launch version '
    'news report reports according confirmed confirms announced announces said says '
    'available availability now today tomorrow yesterday access early online digital '
    'what why how when where which who no not both all some any only also will would '
    'could can may must has have had is are was were be been being about over under '
    'official company developer publisher studio studios team employees staff union '
    'bonus bonuses fears takedown ports port console consoles platform platforms '
    'season content event weekend subscription multiplayer single trailer').split())
# Oyun terimi kısaltmaları ve çevirileri özel ad değildir (NPC: fr/es PNJ, pt PNG, de NSC).
GENEL.update('npc npcs pnj png nsc dlc dlcs pvp pve jce jcj fps rpg mmo mmorpg hud qol'.split())
GENEL.update(word for month in AYLAR for word in month)
GENEL.update(('playstation',))  # Sürüm/platform eşleşmesi yukarıdaki ayrı kontroldedir.
# Cümle/başlık büyük harfi özel ad kanıtı değildir; yaygın bağlaç ve fiiller
# kaynakta sözcüğü sözcüğüne bulunmadan da doğal çeviride kullanılabilir.
GENEL.update(('review reviewing read reading use using revised revises revision '
              'changes changed changing however meanwhile instead because although '
              'unlike despite therefore following including keeping checking sharing '
              'creating making posting understanding '
              'ancak fakat ayrica boylece dolayisiyla cunku buna gore '
              'dennoch trotzdem nachdem allerdings deshalb obwohl zudem '
              'cependant pourtant puisque desormais ainsi '
              'aunque mientras ademas pese despues '
              'echter hoewel nadat daarom bovendien').split())


def ay_var(text, word):
    # İngilizce "may" yardımcı fiili Mayıs ayı değildir.
    if word == 'may':
        return bool(re.search(r'\bMay\b', str(text)))
    # Kısa takma adlar başka dillerde kelimenin başı olabilir: Fransızca "maison"/"maintenant"
    # ("mai" = Mayıs) ve İspanyolca "martes"/"mayor" ay değildir. Kısa adlarda yalnız tam kelime
    # ya da kesme işaretli ek ("Mart'ta") sayılır; uzun adlar (Mayıs, Haziran...) ekli biçimlerle eşleşir.
    if len(word) <= 4:
        return bool(re.search(r'\b' + re.escape(word) + r"(?:['’]\w*)?(?!\w)", norm(text)))
    return bool(re.search(r'\b' + re.escape(word) + r'\w*\b', norm(text)))


def fiyatlar(text):
    text = norm(text)
    found = set()
    number = r'(\d+(?:[.,]\d+)*)'
    for currency, pattern in PARALAR.items():
        for match in re.finditer('(?:' + pattern + r')\s*' + number, text):
            found.add((currency, next(iter(sayilar(match.group(1))))))
        for match in re.finditer(number + r'\s*(?:' + pattern + ')', text):
            found.add((currency, next(iter(sayilar(match.group(1))))))
    return found


def tarihler(text):
    text = norm(text)
    text = re.sub(r'\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b', lambda m: f'{m[3]}-{int(m[2]):02}-{int(m[1]):02}', text)
    found = {(int(y), int(m), int(d)) for y, m, d in re.findall(r'\b(\d{4})-(\d{2})-(\d{2})(?!\d)', text)}
    for month, aliases in enumerate(AYLAR, 1):
        word = '(?:' + '|'.join(re.escape(w) for w in aliases) + r')\w*'
        for day, year in re.findall(word + r'\s+(\d{1,2})(?:st|nd|rd|th)?[,]?\s+(\d{4})\b', text):
            found.add((int(year), month, int(day)))
        for day, year in re.findall(r'\b(\d{1,2})\s+(?:de\s+)?' + word + r'\s+(?:de\s+)?(\d{4})\b', text):
            found.add((int(year), month, int(day)))
    return found


def kaynak_metni(candidate):
    refs = [candidate, *candidate.get('ilgili_kaynaklar', [])]
    # Modelin kendi yazdığı URL/kanıt/metin doğrulamanın girdisi olamaz.
    # 'ad' akış ayarındaki yayıncı adıdır ("PlayStation Blog"); metinde anılması uydurma değildir.
    source = '\n'.join(str(ref.get(key) or '') for ref in refs
                       for key in ('baslik', 'ozet', 'kaynak_metni', 'tarih', 'ad'))
    if candidate.get('resmi_veri'):
        source += '\n' + json.dumps(candidate['resmi_veri'], ensure_ascii=False)
    return source


def platform_suz(article, candidate):
    """Kaynakta geçmeyen bilinen platformu listeden çıkarır; çıkarılanları döndürür.

    Platform listesi metinden ayrı bir iddiadır: kaynakta olmayan platformu yayınlamak
    yerine listeden silmek, metnin geri kalanını reddetmeden güvenli tutar. Metin
    içinde geçen platform adı denetle() tarafından yine reddedilir."""
    platforms = article.get('platform')
    if not isinstance(platforms, list):
        return []
    canonical = norm(kaynak_metni(candidate))
    kept, removed = [], []
    for item in platforms:
        text = norm(item)
        known = [p for p in PLATFORMLAR.values() if re.search(p, text)]
        if known and not any(re.search(p, canonical) for p in known):
            removed.append(item)
        else:
            kept.append(item)
    article['platform'] = kept
    return removed


def yilsiz_tarihler(output_dates, source, source_dates):
    """Kaynak "December 25" deyip yıl vermediyse kaynak yılı veya sonraki yıl eklenebilir."""
    text = norm(source)
    day_months = set()
    for month, aliases in enumerate(AYLAR, 1):
        # İngilizce "may" yardımcı fiili de olabilir; yalnız büyük harfli "May" ay sayılır (ay_var gibi).
        words = [w for w in aliases if w != 'may' or re.search(r'\bMay\b', str(source))]
        word = '(?:' + '|'.join(re.escape(w) for w in words) + r')\w*'
        for day in re.findall(word + r'\s+(\d{1,2})(?:st|nd|rd|th)?\b(?![,.]?\s*\d{4})', text):
            day_months.add((month, int(day)))
        for day in re.findall(r'\b(\d{1,2})\s+(?:de\s+)?' + word + r'\b(?!\s+(?:de\s+)?\d{4})', text):
            day_months.add((month, int(day)))
    years = {y for y, _, _ in source_dates}
    allowed = {y + k for y in years for k in (0, 1)}
    return {d for d in output_dates if (d[1], d[2]) in day_months and d[0] in allowed}


def baslik_title_case(text):
    """Başlığın 4+ harfli kelimelerinin en az %60'ı büyük harfle başlıyorsa manşet (Title Case) sayılır."""
    kelimeler = [k for k in re.findall(r'[^\W\d_]+', text) if len(k) >= 4]
    buyuk = sum(1 for k in kelimeler if k[0].isupper())
    return buyuk >= 0.6 * len(kelimeler)


def cumle_basi_mi(text, start):
    """Metin/satır başı veya cümle işaretinden sonraki büyük harf, özel ad kanıtı sayılmaz."""
    return re.search(r'(?:^|\n|[.!?:;—"“(])\s*$', text[:start]) is not None


def buyuk_harfli_kelimeler(text):
    """Cümle başı olmayan büyük harfli kelimeler (İngilizce özel ad adayları)."""
    return {m.group(0) for m in re.finditer(r"\b[A-Z][A-Za-z]*(?:[-’'][A-Za-z]+)*\b", text)
            if not cumle_basi_mi(text, m.start())}


def sadik_yuvarlama(value, source_numbers):
    """"19.4 million" kaynaktaki 19,436,387'nin sadık yuvarlamasıdır; yeni bir olgu değildir.

    Yalnız büyük sayılarda (>= 10,000), en az iki anlamlı basamakla ve kaynaktaki daha kesin bir
    sayının doğru yuvarlaması olarak kabul edilir: "20 million" (tek basamak) ya da "19.5 million"
    (yanlış yuvarlama) kaynakta olmayan sayıdır."""
    if not value.isdigit() or int(value) < 10_000:
        return False
    digits = value.rstrip('0')
    zeros = len(value) - len(digits)
    if len(digits) < 2 or not zeros:
        return False
    step = 10 ** zeros
    for other in source_numbers:
        if other.isdigit() and len(other.rstrip('0')) > len(digits) and \
                (int(other) + step // 2) // step * step == int(value):
            return True
    return False


def denetle(article, candidate, izinli=None):
    """izinli={dil: [metin]}: yalnız o dilin metni için ek kanıt (yayın yöneticisinin düzeltme metni)."""
    source = kaynak_metni(candidate)
    translations = article.get('diller', {})
    texts = {lang: '\n'.join(str(v.get(k) or '') for k in ('baslik', 'ozet', 'metin'))
             for lang, v in translations.items() if isinstance(v, dict)}
    ortak = str(article.get('oyun', '')) + '\n' + ' '.join(article.get('platform', []))
    en = translations.get('en', {})
    en = en if isinstance(en, dict) else {}
    if not izinli:
        errors = _fazlalar('\n'.join(texts.values()) + '\n' + ortak, en, source)
    else:
        parcalar = [(text, en if lang == 'en' else {}, '\n'.join([source, *izinli.get(lang, [])]))
                    for lang, text in texts.items()] + [(ortak, {}, source)]
        errors = list(dict.fromkeys(e for parca in parcalar for e in _fazlalar(*parca)))
    if errors:
        raise ValueError('hallucination-reject: ' + '; '.join(errors[:15]))


def _fazlalar(output, en, source):
    canonical = norm(source)
    errors = []
    source_numbers = sayilar(source)
    extra_numbers = {n for n in sayilar(output) - source_numbers if not sadik_yuvarlama(n, source_numbers)}
    if extra_numbers:
        errors.append('kaynakta olmayan sayı/tarih/fiyat: ' + ', '.join(sorted(extra_numbers)[:12]))
    extra_prices = fiyatlar(output) - fiyatlar(source)
    if extra_prices:
        errors.append('kaynakta olmayan fiyat/para eşleşmesi: ' + ', '.join(
            f'{currency.upper()} {value}' for currency, value in sorted(extra_prices)[:8]))
    source_dates = tarihler(source)
    extra_dates = tarihler(output) - source_dates
    bad_dates = extra_dates - yilsiz_tarihler(extra_dates, source, source_dates)
    if bad_dates:
        errors.append('kaynakta olmayan gün/ay/yıl eşleşmesi: ' + ', '.join(
            f'{y:04d}-{m:02d}-{d:02d}' for y, m, d in sorted(bad_dates)[:8]))
    for name, pattern in {**PLATFORMLAR, **PARALAR}.items():
        if re.search(pattern, norm(output)) and not re.search(pattern, canonical):
            errors.append('kaynakta olmayan platform/para: ' + name)
    for month in AYLAR:
        # Sayıyla yazılmış kaynak tarihi de ay adının kanıtıdır.
        m = AYLAR.index(month) + 1
        if any(ay_var(output, w) for w in month):
            if not any(ay_var(source, w) for w in month) and not any(d[1] == m for d in tarihler(source)):
                errors.append('kaynakta olmayan ay: ' + month[0])
    # İngilizce özel adlar, bütün dillerde kısaltmalar ve marka yazımları korunur.
    # Manşet (Title Case olmayan başlık hariç) ve cümle başları özel ad kanıtı sayılmaz; ortada geçen büyük harf denetlenir.
    en_parts = [str(en.get('ozet') or ''), str(en.get('metin') or '')]
    en_baslik = str(en.get('baslik') or '')
    if en_baslik and not baslik_title_case(en_baslik):
        en_parts.insert(0, en_baslik)
    names = buyuk_harfli_kelimeler('\n'.join(en_parts))
    names.update(re.findall(r'\b(?:[A-Z]{2,}[0-9]*|[A-Z][a-z]+[A-Z][A-Za-z0-9]*)\b', output))
    for name in sorted(names):
        n = norm(re.sub(r"[’']s$", '', name, flags=re.I))
        # Kaynaktaki çoğul/iyelik biçimi ("NPCs", "Xbox's") aynı adın kanıtıdır.
        if n in GENEL or len(n) < 2 or re.search(r'\b' + re.escape(n) + r"(?:s|es|[’']s)?\b", canonical):
            continue
        # Kaynaktaki "GTA 6" kısaltması, oyunun açık adı "Grand Theft Auto VI" için kanıttır.
        if n in ('grand', 'theft', 'auto', 'vi') and re.search(r'\bgta 6\b', canonical):
            continue
        # Kaynaktaki tekil biçim metinde çoğul yazılmışsa ("Chapter 1-3" → "Chapters") aynı adın kanıtıdır.
        tekil = n[:-1] if n.endswith('s') and len(n) > 3 else ''
        if tekil and re.search(r'\b' + re.escape(tekil) + r"(?:[’']s)?\b", canonical):
            continue
        # Boşluksuz yazılmış ad ("WhereWindsMeet" ← "Where Winds Meet") kaynaktaki adın kanıtıdır.
        if re.fullmatch(r'[A-Z][a-z]+[A-Z][A-Za-z0-9]*', name) and len(n) >= 6 and \
                n in re.sub(r"[\s:’'.-]+", '', canonical):
            continue
        # Tireli bileşik ("Emmy-winning" ← kaynakta "Emmy-award winning"): küçük harfli parça sıradan
        # sözcüktür; büyük harfli her parça kaynakta geçiyorsa yeni bir ad yoktur.
        if '-' in name:
            proper = [norm(p) for p in name.split('-') if p[:1].isupper()]
            if proper and all(p in GENEL or re.search(r'\b' + re.escape(p) + r"(?:s|es|[’']s)?\b", canonical)
                              for p in proper):
                continue
        # Platformun resmî adı ile kısa adı eşdeğerdir; para kodu ("USD") kaynaktaki simgeyle ("$5") aynı paradır.
        if any(re.fullmatch(pattern, n) and re.search(pattern, canonical)
               for pattern in (*PLATFORMLAR.values(), *PARALAR.values())):
            continue
        # Kaynaktaki UTC zaman damgası ("…T16:00:00.000Z", "+00:00") saat diliminin kanıtıdır.
        if n == 'utc' and re.search(r'\d:\d{2}(?:\.\d+)?(?:z\b|\+00:?00)', canonical):
            continue
        # Ay kısaltması ("Dec", "Jan") kaynakta tam adıyla ("December") geçiyorsa aynı aydır (2026-12-10 yanlış reddi).
        if len(n) >= 3 and any(w.startswith(n) and len(w) > len(n) for month in AYLAR for w in month
                               if any(ay_var(source, x) for x in month)):
            continue
        errors.append('kaynakta olmayan özel ad: ' + name)
    return errors
