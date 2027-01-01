"""Deterministic, word-protected silence edits and Turkish ASS captions.

All input timestamps use source seconds. The retained interval map is the single
clock used for both audio/video cuts and captions; alignment must run BEFORE this.
"""
from __future__ import annotations

import math
import json
import functools
import pathlib
import re
import subprocess

SURUM = 1


def dokum_saat_esle(clip, old_start, old_duration, new_start, new_duration):
    """Put transcript and word timestamps on the physically aligned source clock."""
    if old_duration <= 0:
        return
    scale = new_duration/old_duration
    def move(row):
        result = {**row, 'bas': new_start+(row['bas']-old_start)*scale,
                         'bit': new_start+(row['bit']-old_start)*scale}
        if row.get('kelimeler'):
            result['kelimeler'] = [move(w) for w in row['kelimeler']]
        return result
    for key in ('dokum_cumleleri', 'dokum_kelimeleri'):
        if clip.get(key):
            clip[key] = [move(row) for row in clip[key]]


def onbellekten_kelimeler(dizin, vod, bas, bit):
    """Recover original word timing for packages created before this version."""
    path = pathlib.Path(dizin)/'analiz'/f"{vod['platform']}-{vod['vod_id']}.json"
    try:
        analysis = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    found = {}
    for m in analysis.get('konusma', {}).get('dokum_olcumleri', []):
        try:
            chunk = json.loads(pathlib.Path(m['parca_yolu']).read_text(encoding='utf-8'))
            interval = chunk.get('aralik')
            if interval and (interval[1] < bas or interval[0] > bit):
                continue
            for w in chunk['kelimeler']:
                if bas <= w['bas'] and w['bit'] <= bit:
                    found[(w['bas'], w['bit'], w['metin'])] = w
        except (KeyError, OSError, ValueError, TypeError):
            continue
    return sorted(found.values(), key=lambda w: (w['bas'], w['bit']))


def paket_dokumunu_hazirla(package, dizin, vod):
    """Migrate legacy ASR-clock packages once, including recovered word timing."""
    start, end = package['klip_baslangic_sn'], package['klip_bitis_sn']
    legacy_plan = package.get('konusma_plan_araligi') if not package.get('dokum_saat_surumu') else None
    old_start, old_end = legacy_plan or (start, end)
    if not package.get('dokum_kelimeleri') and dizin is not None:
        package['dokum_kelimeleri'] = onbellekten_kelimeler(dizin, vod, old_start, old_end)
    if legacy_plan:
        dokum_saat_esle(package, old_start, old_end-old_start, start, end-start)
    package['dokum_saat_surumu'] = 1


def kelimeler_oku(clip):
    words = clip.get('dokum_kelimeleri') or [w for s in clip.get('dokum_cumleleri') or []
                                             for w in s.get('kelimeler') or []]
    good = []
    for w in words:
        try:
            a, b = float(w['bas']), float(w['bit'])
            text = str(w['metin']).strip()
            if math.isfinite(a) and math.isfinite(b) and b > a and text:
                good.append({'bas': a, 'bit': b, 'metin': text})
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(good, key=lambda w: (w['bas'], w['bit']))


def kesim_araliklari(bas, bit, silences, words, minimum=18, esik=.8):
    duration = bit-bas
    if not words or duration <= minimum:
        return [(0, duration)]
    cuts = []
    budget = duration-minimum
    for start, end in sorted(silences):
        # Keep the setup/ending and 150 ms of room tone on both sides.
        if start <= .35 or end >= duration-.35:
            continue
        candidates = [(max(.35, start), min(duration-.35, end))]
        for word in words:
            wa, wb = word['bas']-bas-.12, word['bit']-bas+.12
            next_candidates = []
            for a, b in candidates:
                if wb <= a or wa >= b:
                    next_candidates.append((a, b))
                else:
                    if wa > a:
                        next_candidates.append((a, wa))
                    if wb < b:
                        next_candidates.append((wb, b))
            candidates = next_candidates
        for a, b in candidates:
            if b-a <= esik or budget <= 0:
                continue
            a, b = a+.15, b-.15
            b = min(b, a+budget)
            if b-a > .1:
                cuts.append((a, b))
                budget -= b-a
    # Merge overlapping detector intervals so duration is never counted twice.
    merged = []
    for a, b in sorted(cuts):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    keep, cursor = [], 0.0
    for a, b in merged:
        if a > cursor:
            keep.append((cursor, a))
        cursor = max(cursor, b)
    if cursor < duration:
        keep.append((cursor, duration))
    return keep


def zaman_cevir(t, intervals, tol=1e-7):
    elapsed = 0.0
    for a, b in intervals:
        if a-tol <= t <= b+tol:
            return elapsed + min(b-a, max(0, t-a))
        elapsed += b-a
    return None


def zaman_cevir_yakin(t, intervals):
    """Source-relative time -> edited-video time, snapping cut-gap points to the splice boundary."""
    if not intervals:
        return t
    elapsed = 0.0
    for a, b in intervals:
        if t < a:
            return elapsed
        if t <= b:
            return elapsed + (t - a)
        elapsed += b - a
    return elapsed


def kaynak_zamani(t, intervals):
    """Inverse of `zaman_cevir`: edited-video time -> source-relative time."""
    if not intervals:
        return t
    if t <= 0.0:
        return intervals[0][0]
    elapsed = 0.0
    for a, b in intervals:
        span = b - a
        # Internal boundaries belong to the next retained segment (right-continuous).
        if t < elapsed + span and not math.isclose(t, elapsed + span, rel_tol=0, abs_tol=1e-7):
            return a + min(span, max(0.0, t - elapsed))
        elapsed += span
    return intervals[-1][1]


def _temiz(text):
    # ASR is untrusted text, never an ASS override or control sequence.
    return re.sub(r'\s+', ' ', re.sub(r'\{[^}]*\}', '', str(text)).replace('\\', '')).strip()


@functools.lru_cache(maxsize=1)
def _font():
    from PIL import ImageFont
    for name in (r'C:\Windows\Fonts\arialbd.ttf', 'Arial Bold.ttf', 'DejaVuSans-Bold.ttf'):
        try:
            return ImageFont.truetype(name, 56)
        except OSError:
            pass
    return ImageFont.load_default(size=56)


def _sigar(text):
    return len(text) <= 30 and _font().getlength(text) <= 870


def altyazi_olaylari(words, bas, intervals):
    events, group, lines = [], [], ['']

    def flush():
        nonlocal group, lines
        if group:
            events.append({'bas': group[0]['bas'], 'bit': group[-1]['bit'],
                           'satirlar': lines[:], 'kelimeler': group[:]})
        group, lines = [], ['']

    for word in words:
        start, end = zaman_cevir(word['bas']-bas, intervals), zaman_cevir(word['bit']-bas, intervals)
        text = _temiz(word['metin'])
        if start is None or end is None or end <= start or not text:
            continue
        # Very long ASR tokens cannot fit safely; omit rather than draw off canvas.
        if not _sigar(text):
            continue
        if group and (start-group[-1]['bit'] > .6 or end-group[0]['bas'] > 2.8):
            flush()
        candidate = (lines[-1]+' '+text).strip()
        if not _sigar(candidate):
            if len(lines) == 2:
                flush()
                candidate = text
            else:
                lines.append('')
                candidate = text
        lines[-1] = candidate
        group.append({'bas': start, 'bit': end, 'metin': text, 'satir': len(lines)-1})
        if re.search(r'[.!?…][”\'"»)]*$', text):
            flush()
    flush()
    return events


def _saat(value):
    ticks = max(0, round(value*100))
    return f'{ticks//360000}:{ticks//6000%60:02d}:{ticks//100%60:02d}.{ticks%100:02d}'


def ass_yaz(events, alt_pay=955, altyazi=None):
    """Kelime kelime renklenen ASS altyazı. altyazi: stiller.json stilinin 'altyazi' bölümü (yazı tipi, boyut,
    renk, vurgu rengi, kontur); None = eski sabit görünüm (Arial 56, beyaz + sarı etkin kelime), bayt bayt aynı."""
    if altyazi:
        import klip_stil
        satir, _ = klip_stil.ass_stil_satiri(altyazi, alt_pay)
        etkin = '{\\c&H' + klip_stil.ass_renk(altyazi['vurgu_renk'])[4:] + '&}'
        diger = '{\\c&H' + klip_stil.ass_renk(altyazi['renk'])[4:] + '&}'
    else:
        satir, etkin, diger = None, r'{\c&H00DFFF&}', r'{\c&HFFFFFF&}'
    header = '''[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,56,&H0000DFFF,&H00FFFFFF,&H00101010,&H80000000,-1,0,0,0,100,100,0,0,1,4,1,2,100,100,{ALT_PAY},1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
'''
    rows = []
    for event in events:
        for active in event['kelimeler']:
            fragments, line = [], 0
            for w in event['kelimeler']:
                if w['satir'] != line:
                    fragments.append(r'\N')
                    line = w['satir']
                elif fragments:
                    fragments.append(' ')
                color = etkin if w is active else diger
                fragments.append(color+w['metin'])
            rows.append(f"Dialogue: 0,{_saat(active['bas'])},{_saat(active['bit'])},Default,,0,0,0,,{''.join(fragments)}")
    header = header.replace('{ALT_PAY}', str(int(alt_pay)))
    if satir:
        header = re.sub(r'^Style: Default,.*$', lambda _: satir, header, count=1, flags=re.M)
    return header+'\n'.join(rows)+'\n'


def ass_filtresi(ass_adi, altyazi, hedef_klasor):
    """ffmpeg ass süzgeci; depodaki yazı tipiyse hedef klasöre _yazi/ altına kopyalanır (libass fontsdir)."""
    if altyazi:
        import shutil
        import klip_stil
        _, font = klip_stil.ass_stil_satiri(altyazi, 955)
        if font:
            d = pathlib.Path(hedef_klasor) / '_yazi'
            d.mkdir(exist_ok=True)
            shutil.copyfile(font, d / pathlib.Path(font).name)
            return f'ass={ass_adi}:fontsdir=_yazi'
    return f'ass={ass_adi}'


def kes_uygula(ff, source, target, keep, timeout=1200, *, budget=None):
    """Altyazısız aynı kurgu: korunan aralıkları birleştirir (temiz kesim, panelden yeniden işleme kaynağı)."""
    parts, inputs = [], []
    for i, (a, b) in enumerate(keep):
        parts.extend([f'[0:v]trim=start={a:.6f}:end={b:.6f},setpts=PTS-STARTPTS[v{i}]',
                      f'[0:a]atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS[a{i}]'])
        inputs.append(f'[v{i}][a{i}]')
    parts.append(''.join(inputs)+f'concat=n={len(keep)}:v=1:a=1[v][a]')
    run=(lambda args,**kw:budget.run_ffmpeg(args,outputs=[str(target)],**kw)) if budget is not None else subprocess.run
    r = run([ff, '-hide_banner', '-nostdin', '-loglevel', 'error', '-y', '-i', str(source),
                        '-filter_complex', ';'.join(parts), '-map', '[v]', '-map', '[a]',
                        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
                        '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', str(target)],
                       capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
    if r.returncode or not pathlib.Path(target).exists():
        raise RuntimeError('temiz kurgu render başarısız: '+r.stderr[-800:])


def uygula(ff, source, target, clip, bas, sure, ayar=None, *, budget=None):
    """Return edit evidence; fail closed if ffmpeg fails. No words means no edits."""
    cfg = ayar or {}
    words = kelimeler_oku(clip)
    if not words or cfg.get('klip_kurgu') is False:
        return None
    r = subprocess.run([ff, '-hide_banner', '-nostdin', '-i', str(source), '-vn',
                        '-af', 'silencedetect=noise=-38dB:d=0.8', '-f', 'null', '-'],
                       capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
    if r.returncode:
        raise RuntimeError('kurgu için sessizlik okunamadı: '+r.stderr[-500:])
    silence, start = [], None
    for match in re.finditer(r'silence_(start|end):\s*([\d.]+)', r.stderr):
        if match[1] == 'start':
            start = float(match[2])
        elif start is not None:
            silence.append((start, float(match[2])))
            start = None
    if start is not None:
        silence.append((start, sure))
    keep = kesim_araliklari(bas, bas+sure, silence, words,
                            minimum=max(18, cfg.get('klip_min_sn', 18)))
    events = altyazi_olaylari(words, bas, keep)
    if not events and len(keep) == 1:
        return None
    ass = pathlib.Path(target).with_suffix('.ass')
    alt_pay = max(200, min(1600, int(cfg.get('_altyazi_alt_pay', 955))))
    altyazi = cfg.get('_altyazi_stil')
    ass.write_text(ass_yaz(events, alt_pay, altyazi), encoding='utf-8-sig')
    parts, inputs = [], []
    for i, (a, b) in enumerate(keep):
        parts.extend([f'[0:v]trim=start={a:.6f}:end={b:.6f},setpts=PTS-STARTPTS[v{i}]',
                      f'[0:a]atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS[a{i}]'])
        inputs.append(f'[v{i}][a{i}]')
    parts.append(''.join(inputs)+f'concat=n={len(keep)}:v=1:a=1[v][a]')
    # cwd avoids escaping Windows drive letters in libass filter paths.
    parts.append(f'[v]{ass_filtresi(ass.name, altyazi, pathlib.Path(target).parent)}[out]')
    run=(lambda args,**kw:budget.run_ffmpeg(args,outputs=[str(target)],**kw)) if budget is not None else subprocess.run
    r = run([ff, '-hide_banner', '-nostdin', '-loglevel', 'error', '-y', '-i', str(source),
                        '-filter_complex', ';'.join(parts), '-map', '[out]', '-map', '[a]',
                        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
                        '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', str(target)],
                       cwd=pathlib.Path(target).parent, capture_output=True, text=True,
                       encoding='utf-8', errors='replace', timeout=1200)
    if r.returncode or not pathlib.Path(target).exists():
        raise RuntimeError('kurgu render başarısız: '+r.stderr[-800:])
    return {'surum': SURUM, 'kaynak_araligi': [bas, bas+sure],
            'korunan_araliklar': [[round(a, 4), round(b, 4)] for a, b in keep],
            'cikarilan_sn': round(sure-sum(b-a for a, b in keep), 4),
            'altyazi_olay': len(events), 'altyazi_kelime': sum(len(e['kelimeler']) for e in events),
            'altyazi_boyut': int((altyazi or {}).get('boyut', 56)), 'altyazi_azami_satir': 2, 'altyazi_alt_pay': alt_pay,
            '_olaylar': events}
