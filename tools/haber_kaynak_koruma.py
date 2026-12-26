"""Modelin eklediği somut olguları alınmış kaynak metnine bağlar."""
from datetime import date, datetime, timedelta, timezone
import json
import re
import unicodedata
import urllib.parse


def norm(text):
    text = unicodedata.normalize('NFKD', str(text)).casefold()
    text = ''.join(c for c in text if not unicodedata.combining(c)).replace('ı', 'i')
    text = re.sub(r'\bgta\s*vi\b', 'gta 6', text)
    return re.sub(r'\s+', ' ', text)


YIL_BASTA_TARIH = re.compile(r'(?<!\d[/.])(?<!\d)(\d{4})([/.-])(\d{1,2})\2(\d{1,2})(?!\d|[/.]\d)')
TRT = timezone(timedelta(hours=3))
APAC_ESDEGER = re.compile(
    r'\b(?:'
    r'Asia[-\s]+Pacific'
    r'|Asya[-\s]+Pas[iİı]f[iİı]k'
    r'|Asia[-\s]+Pac[iíİ]fico'
    r'|Asie[-\s]+Pacifique'
    r'|Asien[-\s]+Pazifik'
    r'|Azi[eë][-\s]+(?:Pacif(?:ic|isch\w*)|Stille\s+Oceaan)'
    r')\b',
    re.I,
)
TURKIYE_ADLARI = frozenset({'turkey', 'turkiye', 'turquia', 'turquie', 'turkei', 'turkije'})
TURKIYE_ULKE_RE = re.compile(r'\b(?:turkey|turkiye|turquia|turquie|turkei|turkije)\b|土耳其')
UTC_ARTI_3_RE = re.compile(r'\b(?:utc|gmt)\s*\+\s*0?3(?::?00)?(?!\d)')
# "UTC+0", "GMT+00:00" ve "(+00:00)" düz UTC etiketidir.
UTC_SIFIR_RE = re.compile(r'\b(?:utc|gmt)\s*[+\-−±]\s*0{1,2}(?::?00)?(?!\d)|(?<=\()\+00:?00(?=\))')
TURKIYE_SAATI_RE = re.compile(
    r'\b(?:'
    r'trt|tsi'
    r'|turkiye(?:\s+yerel)?\s+saat\w*'
    r'|(?:turkey|turkiye|turkish)(?:\s+(?:local|standard))?\s+time'
    r'|hora(?:rio)?(?:\s+local)?\s+(?:de\s+turquia|turca)'
    r'|heure(?:\s+locale)?\s+(?:de\s+(?:la\s+)?turquie|en\s+turquie|turque)'
    r'|turkische[rn]?\s+(?:orts)?zeit'
    r'|(?:orts)?zeit\s+in\s+der\s+turkei'
    r'|turkei[-\s]+(?:orts)?zeit'
    r'|turkse(?:\s+lokale)?\s+tijd'
    r'|(?:lokale\s+)?tijd\s+in\s+turkije'
    r'|turkije[-\s]+tijd'
    r')\b'
    r'|土耳其(?:当地|标准)?时间'
)


# norm() sonrası metinde saat: "19:00", "19.00", "19h00", "7 pm", "19 Uhr/uur/h", "19点", "saat 19'da".
SAAT_RE = re.compile(
    r'(?<![\d.,:+])(?P<s1>[01]?\d|2[0-3])(?:[:.]|h)(?P<d1>[0-5]\d)(?::00)?'
    # "22.12." gün.ay yazımıdır, saat değil.
    r'(?!(?<=\.0[1-9])\.|(?<=\.1[0-2])\.)(?!\d|[.,:]\d)(?:\s*(?P<o1>[ap])\.?m\b\.?)?'
    r'|(?<![\d.,:])(?P<s2>1[0-2]|0?[1-9])\s*(?P<o2>[ap])\.?m(?![a-z0-9])\.?'
    r'|(?<![\d.,:])(?P<s3>[01]?\d|2[0-3])\s*(?:uhr|uur|h|点|時|时)(?![a-z0-9])'
    r'|\bsaat\s+(?P<s4>[01]?\d|2[0-3])(?!\d|[:.]\d)(?!\s*(?:dakika|dk\b))'
)
# Saatin hemen ardındaki etiket ("16:00 UTC"). Parantezle açılıp ardından saat gelen etiket sonraki saate
# aittir: "19:00（UTC时间16:00）".
UTC_SONRA_RE = re.compile(
    r'(?:[\'’]\w+)?\s*(?:(?:uhr|uur|h)\b\s*)?(?:(?:in|en|op)\s+)?'
    r'(?:(?:utc|gmt|协调世界时|世界协调时间)(?!\s*\+)'
    r'|[(\[]\s*(?:utc|gmt|协调世界时|世界协调时间)(?!\s*\+)(?!(?: ?时间| saatiyle| time)?[\s:]*\d))'
)
UTC_ONCE_RE = re.compile(r'(?<!\d )(?<!\d)(?:utc|gmt|协调世界时|世界协调时间)(?: ?时间| saatiyle| time)?[\s:(]*$')


def _gecerli_tarih(year, month, day):
    y, m, d = int(year), int(month), int(day)
    if not 1900 <= y <= 2100:
        return None
    try:
        date(y, m, d)
    except ValueError:
        return None
    return (y, m, d)


def _tarih_ayir(match):
    parsed = _gecerli_tarih(match.group(1), match.group(3), match.group(4))
    return f'{parsed[0]:04d}-{parsed[1]:02d}-{parsed[2]:02d}' if parsed else match.group(0)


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


SAYILAN_ADLAR = 'copies|units|sales|sold'


def sayilar(text):
    # Dil çevirisi binlik/ondalık ayıracı değiştirebilir; değer korunur.
    original = text
    # "19.4M" (İngilizce kısaltma) büyük M ile milyondur; küçük "m" metre/dakika olabileceği için yalnız hemen ardından
    # satış sözcüğü gelirse ("6m copies") milyondur (2026-12-25 yanlış reddi). "players/users/views" bilerek yok:
    # "After 30m players get a reward" dakikadır.
    text = re.sub(r'(?<![\d.,])(\d+(?:[.,]\d{1,2})?)\s?(?:M\b|m(?=\s+(?:' + SAYILAN_ADLAR + r')\b))', r'\1 million', str(text))
    text = re.sub(r'\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b', r'\3-\2-\1', norm(text))
    text = YIL_BASTA_TARIH.sub(_tarih_ayir, text)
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
    ('march', 'mart', 'marzo', 'mars', 'marz', 'maart', 'марта'),
    ('april', 'nisan', 'abril', 'avril', 'aprile', 'апрел'),
    ('may', 'mayis', 'mayo', 'mai', 'mei', 'maggio', 'мая'),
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


# Kısaltılmış ay adları ("Jan 1, 2027", "1 Dez 2026"): yalnız gün ve dört haneli yılla birlikte tarih sayılır.
AY_KISALTMALARI = [
    'jan|janv|ene|gen|oca', 'feb|fev|fevr|sub', 'mar|mrz|mrt', 'apr|abr|avr|nis', 'mag', 'jun|giu|haz',
    'jul|juil|lug|tem', 'aug|ago|agu', 'sep|sept|set|eyl', 'oct|okt|ott|eki', 'nov|kas', 'dec|dez|dic|ara',
]
UTC_OFSET_RE = re.compile(r'\b(?:utc|gmt)\s*([+\-−])\s*(\d{1,2}(?::?\d{2})?)')


INGILIZCE_AYLAR = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october',
                   'november', 'december')


def tarihler(text):
    text = norm(text)
    text = re.sub(r'\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b', lambda m: f'{m[3]}-{int(m[2]):02}-{int(m[1]):02}', text)
    found = set()
    for y, _, m, d in YIL_BASTA_TARIH.findall(text):
        parsed = _gecerli_tarih(y, m, d)
        if parsed:
            found.add(parsed)
    for y, m, d in re.findall(r'(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日', text):
        parsed = _gecerli_tarih(y, m, d)
        if parsed:
            found.add(parsed)
    for month, aliases in enumerate(AYLAR, 1):
        word = '(?:' + '|'.join(re.escape(w) for w in aliases) + r')\w*'
        for day, year in re.findall(word + r'\s+(\d{1,2})(?:st|nd|rd|th)?[,]?\s+(\d{4})\b', text):
            found.add((int(year), month, int(day)))
        # "24th of December 2025" sıra ekiyle de aynı tarihtir (2026-12-25 yanlış reddi). Ay adı tam yazılmış olmalı:
        # aşağıdaki ek payı ("Marsh", "Mayor") yeni biçime açılmaz.
        for day, year in re.findall(r'\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?' + INGILIZCE_AYLAR[month - 1] + r',?\s+(\d{4})\b', text):
            found.add((int(year), month, int(day)))
        for day, year in re.findall(r'\b(\d{1,2})(?:\.|er)?\s+(?:de\s+)?' + word + r'\s+(?:de\s+)?(\d{4})\b', text):
            found.add((int(year), month, int(day)))
    for month, kisa in enumerate(AY_KISALTMALARI, 1):
        word = r'\b(?:' + kisa + r')\b\.?'
        for day, year in re.findall(word + r'\s+(\d{1,2})(?:st|nd|rd|th)?[,]?\s+(\d{4})\b', text):
            found.add((int(year), month, int(day)))
        for day, year in re.findall(r'\b(\d{1,2})\.?[\s-]+(?:de\s+)?' + word + r'[\s-]*(?:de\s+)?(\d{4})\b', text):
            found.add((int(year), month, int(day)))
    return found


def _epic_resmi_veri(candidate):
    """Yalnız Epic Games Store resmi_veri kaydını döndürür; başka kaynakta None."""
    veri = candidate.get('resmi_veri') if isinstance(candidate, dict) else None
    if not isinstance(veri, dict):
        return None
    kaynak = str(candidate.get('kaynak') or '').casefold()
    if kaynak and kaynak != 'epic':
        return None
    if kaynak == 'epic':
        return veri
    for raw in (veri.get('api_url'), veri.get('magaza_url'), candidate.get('url')):
        host = (urllib.parse.urlsplit(str(raw or '')).hostname or '').casefold()
        if host == 'epicgames.com' or host.endswith('.epicgames.com'):
            return veri
    return None


def _epic_trt_anlari(veri):
    """Epic resmi_veri baslangic/bitis zamanlarının Türkiye yerel saatini (UTC+3) döndürür.

    UTC+3'te güne devreden an döndürülmez: gün ile saatin eşleşmesi ayrı denetlenemediği için o saat yazılamaz."""
    anlar = []
    for key in ('baslangic', 'bitis'):
        raw = veri.get(key)
        if not isinstance(raw, str) or not raw.strip():
            continue
        try:
            dt = datetime.fromisoformat(raw.strip())
        except ValueError:
            continue
        if dt.tzinfo is not None and dt.astimezone(TRT).date() == dt.astimezone(timezone.utc).date():
            anlar.append(dt.astimezone(TRT))
    return anlar


def _saat_degeri(m):
    saat = int(m['s1'] or m['s2'] or m['s3'] or m['s4'])
    ogle = (m['o1'] or m['o2'] or '').casefold()
    if ogle:
        saat = saat % 12 + (12 if ogle == 'p' else 0)
    return saat, int(m['d1'] or 0)


# "19.00" ve "19 h / 19点 / 19 uur" miktar, puan veya süre de olabilir: yalnız bitişik "saat" ya da açık
# Türkiye saati etiketiyle saat sayılır. "19:00", "7 pm" ve "saat 19" kendiliğinden saattir.
TR_ETIKETI_ONCE_RE = re.compile(r'(?:\bsaat(?:iyle)?|(?:' + TURKIYE_SAATI_RE.pattern + r'))[\s:(]*$', re.I)
TR_ETIKETI_SONRA_RE = re.compile(
    r"(?:\s*(?:uhr|uur|h)\b)?(?:['’]\w+)?\s*[,(\[]?\s*(?:(?:" + TURKIYE_SAATI_RE.pattern
    + r')|(?:utc|gmt)\s*\+\s*0?3(?!\d))', re.I)
SAYI_CARPANI_RE = re.compile(
    r'\s*(?:' + '|'.join(CARPANLAR) + '|[' + ''.join(CJK_CARPANLAR) + r'])(?![^\W\d_])|%|/\s*\d', re.I)


def _saat_baglami(m):
    """Sayı denetiminden çıkarılacak eşleşme gerçekten saat mi ("19.00 million", "19 héros" değil)."""
    sonra = m.string[m.end():]
    if SAYI_CARPANI_RE.match(sonra):
        return False
    if m['s3'] is None and '.' not in m.group(0)[:3]:
        return True
    return bool(TR_ETIKETI_ONCE_RE.search(m.string[:m.start()]) or TR_ETIKETI_SONRA_RE.match(sonra))


def _yerel_saatleri_cikar(text, epic_veri):
    """Sayı denetiminden yalnız Türkiye yerel saati yazımını çıkarır; rakamı başka yerde kanıt olmaz."""
    yerel = {(dt.hour, dt.minute) for dt in _epic_trt_anlari(epic_veri)}
    # norm() ile aynı harfler (aksansız), büyük/küçük korunur: "19.4M" çarpanı sayı denetiminde kaybolmaz.
    text = ''.join(c for c in unicodedata.normalize('NFKD', text) if not unicodedata.combining(c)).replace('ı', 'i')
    text = re.sub(r'\b(?:UTC|GMT)\s*\+\s*0?3(?::?00)?(?!\d)', 'UTC+3', text, flags=re.I)
    text = re.sub(SAAT_RE.pattern,
                  lambda m: ' ' if _saat_degeri(m) in yerel and _saat_baglami(m) else m.group(0),
                  text, flags=re.I)
    return re.sub(r'\bUTC\+3(?!\d)', 'UTC', text)


def _tarihsiz(folded):
    """norm() metninden gün-ay yazımlarını çıkarır; ayın 16'sı saat 16 sanılmasın."""
    ay = '|'.join([re.escape(w) + r'\w*' for aliases in AYLAR for w in aliases]
                  + [r'(?:' + kisa + r')\b' for kisa in AY_KISALTMALARI])
    folded = re.sub(r'\b\d{1,2}(?:st|nd|rd|th|er|\.)?\s*(?:de\s+)?(?:' + ay + r')', ' ', folded)
    folded = re.sub(r'\b(?:' + ay + r')\.?\s*\d{1,2}(?:st|nd|rd|th)?\b(?![:.h\'’]\w)', ' ', folded)
    return re.sub(r'\d{4}-\d\d-\d\d|\b\d{1,2}\.\d{1,2}\.(?:\d{4})?|\d{1,2}\s*[日号]', ' ', folded)


ZAMAN_DAMGASI_RE = re.compile(r'\d{4}-\d\d-\d\d(?:[t ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:z|[+-]\d\d:?\d\d)?)?')


def _kalan_saat_re(saat, source):
    sayi = rf'(?<![\d.,:+\-])0?{saat}(?!\d|[.,]\d)'
    if not re.search(rf'(?<![\w.,:+\-]){saat}(?![\w:]|[.,]\d)', ZAMAN_DAMGASI_RE.sub(' ', norm(source))):
        return sayi
    once = r'(?:\b(?:saat|saatiyle|um|om|at|until|till|by|tot|bis|ab|vanaf|hasta|las|tsi|trt)|时间)\s*'
    sonra = r'(?:\s*(?:[\'’:]|(?:heures?|horas?|o\W?clock|uhr|uur|h|u)\b|(?:sular|civar)\w*|点|时|時))'
    return rf'{once}{sayi}|{sayi}{sonra}'


def _yanlis_saatler(text, epic_veri, turkiye_saati, source=''):
    """Türkiye anılan Epic metninde her saat ya UTC etiketli kaynak saati ya da açıkça Türkiye saati olmalı.

    Kaynağın UTC rakamı ("16:00") sayı olarak kanıtlıdır; "16:00 Turkey time" yine de yanlıştır."""
    trt = _epic_trt_anlari(epic_veri)
    yerel = {(dt.hour, dt.minute) for dt in trt} if turkiye_saati else set()
    anlar = []
    for key in ('baslangic', 'bitis'):
        try:
            dt = datetime.fromisoformat(str(epic_veri.get(key) or '').strip())
        except ValueError:
            continue
        if dt.tzinfo is not None:
            anlar.append(dt.astimezone(timezone.utc))
    utc = {(u.hour, u.minute) for u in anlar}
    folded = UTC_SIFIR_RE.sub('utc', norm(text))
    # Türkiye yalnız UTC+3'tür; başka ofset yazımı yanlış saat dilimidir.
    yanlis = [m.group(0) for m in UTC_OFSET_RE.finditer(folded)
              if m[1] != '+' or m[2].replace(':', '') not in ('3', '03', '300', '0300')]
    for m in SAAT_RE.finditer(folded):
        utc_etiketli = UTC_SONRA_RE.match(folded, m.end()) or UTC_ONCE_RE.search(folded[:m.start()])
        if _saat_degeri(m) not in (utc if utc_etiketli else yerel):
            yanlis.append(m.group(0).strip())
    # Saat kalıbına uymayan yazım ("16'ya", "16 heures") kaynağın UTC saatini Türkiye saati gibi taşımasın.
    kalan = _tarihsiz(SAAT_RE.sub(' ', folded))
    for saat in sorted({u.hour for u in anlar}):
        if re.search(_kalan_saat_re(saat, source), kalan):
            yanlis.append(str(saat))
    return yanlis


def _turkiye_saati_aniyor(text):
    """Metin açıkça Türkiye saatini (TSİ/TRT/Turkey time vb. veya Türkiye + UTC+3) anıyor mu."""
    folded = norm(text)
    return bool(TURKIYE_SAATI_RE.search(folded) or (TURKIYE_ULKE_RE.search(folded) and UTC_ARTI_3_RE.search(folded)))


# Etiket Çince harfe veya rakama bitişik olabilir ("为UTC", "14:00UTC"); bu yüzden sözcük sınırı kullanılmaz.
_DILIM_OFSET = r'(?P<{0}saat>\d{{1,2}})(?:[:.]?(?P<{0}dakika>00|30|45)(?!\d))?(?!\d)'
DILIM_ETIKETI_RE = re.compile(
    r'(?P<ac>[(\[]\s*)?(?:协调世界时|世界协调时间|格林[尼威]治标准时间|(?<![a-z])(?:utc|gmt)(?![a-z]))'
    # "+" her yazımda ofsettir; "-" yalnız rakama bitişikse veya ayraç içindeyse. "UTC - 11:00" bir aralıktır.
    r'(?:\s*[+±]\s*' + _DILIM_OFSET.format('arti_') +
    r'|\s*-' + _DILIM_OFSET.format('eksi_') +
    r'(?![:.]\d\d(?![:.\d月])|h\d\d|/\d{1,2}(?![\d:.]))'
    r'|(?(ac)\s*-\s*|(?!))' + _DILIM_OFSET.format('ayrac_') + r'(?=\s*[)\]]))?'
    r'|(?:[(\[]|(?<=:\d\d))\s*\+00:?00(?!\d)')
# "06:00 UTC-11:00 UTC", "1 Dec 06:00 UTC-10 Dec 06:00 UTC": çizgiden sonrası [tarih] saat + yalın etiketse aralığın bitişidir.
ARALIK_SONU_RE = re.compile(
    r'(?:(?:\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?(?![\d:])|\d{1,2}月\d{1,2}日|\d{1,2}\.?\s*(?:jan|feb|fev|mar|maa|apr|avr|abr|ma[iy]|mei|ju[nli]|'
    r'aug|ago|aou|sep|oct|okt|nov|dec|dez|dic|ene|oca|sub|nis|haz|tem|agu|eyl|eki|kas|ara)[a-z]*\.?),?\s*(?:\d{4},?\s+)?)?'
    r'\d{1,2}(?:[:.h]\d{0,2}){0,2}\s*(?:[ap]\.?m\.?\s*)?(?:utc|gmt)(?![a-z])'
    # Ardından kendi ofseti veya saati gelen etiket yeni bir saatin etiketidir ("UTC-5 UTC: 19:00").
    r'(?!\s*(?:时间|[+±]\s*\d|:?\s*\d{1,2}[:.]\d\d(?!\s*-)))(?!\s?-\d)')


def saat_dilimleri(text):
    """Metindeki UTC/GMT etiketlerinin dakika cinsinden ofsetleri; yalın UTC 0'dır."""
    # Satır sonu ayrı duran etiketleri ayırır; tam genişlikteki "（UTC＋８）" yazımını norm() düzler.
    # Kısa çizgiler "-" olur; uzun çizgi cümle ayracı olduğu için boşluklu yazılır ("UTC—2 hours" ofset değildir).
    metin = norm(re.sub('[\u2014\u2015\ufe58]', ' - ', str(text or '').replace('\n', ' | ')))
    metin = re.sub('[\u2010-\u2013\u2212]', '-', metin)
    dilimler = set()
    for m in DILIM_ETIKETI_RE.finditer(metin):
        if m['eksi_saat'] and ARALIK_SONU_RE.match(metin, m.start('eksi_saat')):
            dilimler.add(0)
            continue
        yon = next((y for y in ('arti_', 'eksi_', 'ayrac_') if m[y + 'saat']), None)
        ofset = int(m[yon + 'saat']) * 60 + int(m[yon + 'dakika'] or 0) if yon else 0
        dilimler.add(0 if ofset > 14 * 60 else ofset if yon == 'arti_' else -ofset)
    return dilimler


def saat_dilimi_hatasi(output, source):
    """Kaynak saati ofsetle veriyorsa ("14:00 (UTC+8)") haber aynı ofseti yazar; yalın "UTC" saatleri kaydırır.

    Rakamlar tuttuğu için sayı denetimi bunu göremez. Kaynak ayrıca yalın UTC saati verse de hangi saatin hangi
    etikete ait olduğu güvenle eşleştirilemez; o durumda da yalnız ofsetli yazım kabul edilir (2026-12-22 incelemesi).
    Kayıttaki yayın zaman damgası ("…Z") bir etiket değildir."""
    yaz = lambda d: 'UTC' if not d else f'UTC{"-" if d < 0 else "+"}{abs(d) // 60}' + (f':{abs(d) % 60:02d}' if d % 60 else '')
    kaynak = saat_dilimleri(source) - {0}
    fazla = saat_dilimleri(output) - kaynak
    if not kaynak or not fazla:
        return None
    return (f'kaynaktaki saat dilimi eksik veya yanlış yazılmış: {", ".join(map(yaz, sorted(fazla)))} '
            f'(saatleri kaynaktaki {", ".join(map(yaz, sorted(kaynak)))} etiketiyle yaz)')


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
    epic_veri = _epic_resmi_veri(candidate)
    if not izinli and not epic_veri:
        errors = _fazlalar('\n'.join(texts.values()) + '\n' + ortak, en, source)
    else:
        izinli = izinli or {}
        parcalar = [(text, en if lang == 'en' else {}, '\n'.join([source, *izinli.get(lang, [])]))
                    for lang, text in texts.items()] + [(ortak, {}, source)]
        errors = list(dict.fromkeys(e for parca in parcalar for e in _fazlalar(*parca, epic_veri=epic_veri)))
    if errors:
        raise ValueError('hallucination-reject: ' + '; '.join(errors[:15]))


def _fazlalar(output, en, source, epic_veri=None):
    canonical = norm(source)
    errors = []
    epic_tr = bool(epic_veri and str(epic_veri.get('ulke') or '').strip().upper() == 'TR')
    epic_tr_saat = epic_tr and _turkiye_saati_aniyor(output)
    if epic_tr and (epic_tr_saat or TURKIYE_ULKE_RE.search(norm(output)) or UTC_OFSET_RE.search(norm(output))):
        yanlis = _yanlis_saatler(output, epic_veri, epic_tr_saat, source)
        if yanlis:
            errors.append('Türkiye saatiyle eşleşmeyen saat: ' + ', '.join(dict.fromkeys(yanlis)))
    dilim = saat_dilimi_hatasi(output, source)
    if dilim:
        errors.append(dilim)
    source_numbers = sayilar(source)
    sayi_metni = _yerel_saatleri_cikar(output, epic_veri) if epic_tr_saat else output
    extra_numbers = {n for n in sayilar(sayi_metni) - source_numbers if not sadik_yuvarlama(n, source_numbers)}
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
    for m, month in enumerate(AYLAR, 1):
        # Sayıyla yazılmış kaynak tarihi de ay adının kanıtıdır.
        if any(ay_var(output, w) for w in month):
            if not any(ay_var(source, w) for w in month) and not any(d[1] == m for d in source_dates):
                errors.append('kaynakta olmayan ay: ' + month[0])
    # İngilizce özel adlar, bütün dillerde kısaltmalar ve marka yazımları korunur.
    # Manşet (Title Case olmayan başlık hariç) ve cümle başları özel ad kanıtı sayılmaz; ortada geçen büyük harf denetlenir.
    en_parts = [str(en.get('ozet') or ''), str(en.get('metin') or '')]
    en_baslik = str(en.get('baslik') or '')
    if en_baslik and not baslik_title_case(en_baslik):
        en_parts.insert(0, en_baslik)
    en_text = '\n'.join(en_parts)
    ad_metni = output
    if re.search(r'\bapac\b', canonical):
        en_text = APAC_ESDEGER.sub('apac', en_text)
        ad_metni = APAC_ESDEGER.sub('apac', ad_metni)
    if epic_tr_saat:
        en_text = re.sub(r'\bTurkish(?=(?:\s+(?:local|standard))?\s+time\b)', 'turkish', en_text)
    names = buyuk_harfli_kelimeler(en_text)
    names.update(re.findall(r'\b(?:[A-Z]{2,}[0-9]*|[A-Z][a-z]+[A-Z][A-Za-z0-9]*)\b', ad_metni))
    for name in sorted(names):
        n = norm(re.sub(r"[’']s$", '', name, flags=re.I))
        # Kaynaktaki çoğul/iyelik biçimi ("NPCs", "Xbox's") aynı adın kanıtıdır.
        if n in GENEL or len(n) < 2 or re.search(r'\b' + re.escape(n) + r"(?:s|es|[’']s)?\b", canonical):
            continue
        # Epic resmi_veri ulke=TR kaydı: ülke adı (yedi dilde) ve Türkiye saati anılıyorsa TRT/TSİ kısaltması.
        if epic_tr and n in TURKIYE_ADLARI:
            continue
        if epic_tr_saat and (n in ('trt', 'tsi') or (n == 'gmt' and re.search(r'\bgmt\s*\+\s*0?3(?!\d)', norm(output)))):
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
        # Ay kısaltması ("Dec", "Jan") kaynakta tam adıyla ("December") veya sayısal tarihle geçiyorsa aynı aydır.
        if len(n) >= 3 and any(w.startswith(n) and len(w) > len(n)
                               for m, month in enumerate(AYLAR, 1) for w in month
                               if any(ay_var(source, x) for x in month) or any(d[1] == m for d in source_dates)):
            continue
        errors.append('kaynakta olmayan özel ad: ' + name)
    return errors
