"""Ses olayı katmanı: kahkaha / heyecan / ses yüksekliği zaman çizelgesi.

Konuşma katmanının zaten indirdiği 16 kHz mono WAV önbelleğini (dokum/<vod>/ses/) okur;
yeni indirme yapmaz. Kahkaha sınıflandırıcısı yerel ve ücretsizdir:
sherpa-onnx (Apache-2.0) + CED-mini AudioSet etiketleyici (ağırlıklar Apache-2.0,
https://huggingface.co/mispeech/ced-mini ; ONNX: k2-fsa/sherpa-onnx releases
`audio-tagging-models`, sha256 bec8bfa0...a02c). CPU'da 2 sn pencere ~7 ms.
Model ya da paket yoksa yalnız enerji (ses yüksekliği z) sinyaliyle çalışır; hata
konuşma katmanını durdurmaz.
"""
import json
import math
import pathlib
import time
import wave

SURUM = 1
ROOT = pathlib.Path(__file__).resolve().parents[1]
MODEL_DIZINI = pathlib.Path('C:/Cihan.Ai/.scratch/yayin-klip/modeller/sherpa-onnx-ced-mini-audio-tagging-2024-04-19')
GULME = ('Laughter', 'Giggle', 'Belly laugh', 'Chuckle, chortle', 'Snicker', 'Baby laughter')
HEYECAN = ('Screaming', 'Shout', 'Yell', 'Cheering', 'Children shouting')

AYAR = {
    'ses_olay': True,              # katman açık mı
    'ses_model_dizini': str(MODEL_DIZINI),
    'ses_agirlik': 0.1,            # birleşik puanda ses payı. 2026-12-11 ölçüm (34 Aralık klibi): kahkaha/yükseklik jüri
                                   # onayını AYIRMADI (onaylı medyan ses_puani 0.15, jüri reddi 0.28) -> ses sıralamayı
                                   # sürmez; eşitlik bozucu + yeni aday kaynağıdır (içeriği yine dil modeli/jüri yargılar)
    'ses_aday_sayisi': 8,          # VOD başına sesten eklenen en çok aday
    'ses_aday_esik': 0.35,         # aday sayılmak için en düşük ses puanı (0–1)
    'ses_aday_ayrim_sn': 90,       # iki ses adayı arası en az süre
    'ses_kuyruk_azami_sn': 6.0,    # kahkaha sönümü için sona eklenebilecek en çok süre
    'ses_taban_sn': 300,           # ses yüksekliği tabanı (yürüyen medyan) penceresi
    'ses_is_parcacigi': 4,
    'kurulum_capa': True,          # sınırı yargının ilk cümlesine çapala
    'kurulum_pay_sn': 2.5,         # klip başı, yargının ilk cümlesinden en çok bu kadar önce olabilir
    'kurulum_bas_agirlik': 4.0,    # sınır seçiminde başı kaydırma cezası (sona göre kat)
}


def _imza(value):
    import hashlib
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:20]


def wav_parcalari(folder, vod, imza, *, preferred_tail=(), selected_paths=None):
    """Konuşma katmanının parça JSON'larından (aralik) WAV yolunu ve WAV'ın VOD saniyesini çıkarır.
    Yeni parçalarda açık ses yolu/saat sürümü önceliklidir; eski WAV adları yalnız
    eski kayıtlar için `imza([t0_epoch, sol, sag(, 'pdt2')])` ile bulunur."""
    folder = pathlib.Path(folder)
    selected = {}
    # Only explicitly selected corrected ENDLIST records supersede old same-core artifacts.
    # Unrelated earlier history and ordinary callers retain byte-for-byte old behavior.
    preferred={}
    if preferred_tail:
        from komixi_audio_cache import CacheBlocked
        for item in preferred_tail:
            try:
                path=pathlib.Path(item)
                if path.parent.parent.resolve()!=folder.resolve() or path.is_symlink() or not path.is_file():raise ValueError()
                value=json.loads(path.read_text(encoding='utf8'));a,b=value['aralik'];window=value['endlist_window']
                if not isinstance(window,list) or len(window)!=2 or not window[0]<=a<b<=window[1] or path.stem.split('-end-')[-1]!=imza(window) or '-end-' not in path.stem or a in preferred:raise ValueError()
                preferred[a]=path.resolve()
            except (OSError,ValueError,TypeError,KeyError):raise CacheBlocked('corrected ENDLIST audio checkpoint unavailable') from None
    paths=sorted(folder.glob('*/*.json')) if selected_paths is None else [pathlib.Path(x) for x in selected_paths]
    if selected_paths is not None:
        from komixi_audio_cache import CacheBlocked
        if not paths or len(set(paths))!=len(paths) or any(p.parent.parent.resolve()!=folder.resolve() or p.is_symlink() or not p.is_file() for p in paths):
            raise CacheBlocked('invalid selected audio checkpoints')
    for path in paths:
        if path.parent.name in ('yargi', 'ses', 'ses_olay') or path.name.endswith('.worker.json'):
            continue
        try:
            value = json.loads(path.read_text(encoding='utf-8'))
            a, b = value['aralik']
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if a in preferred and path.resolve()!=preferred[a]:continue
        left, right = max(0, a - 15), min(vod['sure_sn'], b + 15)
        drive_ref=value.get('ses_drive_ref')
        if drive_ref:
            from komixi_audio_cache import CacheBlocked
            if not isinstance(drive_ref,dict) or drive_ref.get('kind')!='drive-audio-v1':raise CacheBlocked('invalid Drive audio reference')
            wav=None;left=value['ses_bas_sn'];version=value.get('ses_surum',2)
        elif value.get('ses_yolu'):
            from komixi_audio_cache import require_managed
            wav = require_managed(value['ses_yolu'])
            left = value['ses_bas_sn']
            version = value.get('ses_surum', 2)
        else:
            key = [vod['t0_epoch'], left, right] + (['pdt2'] if path.parent.name.endswith('-pdt2') else [])
            wav = folder / 'ses' / (imza(key) + '.wav')
            version = 1
        if (a, b) not in selected or version > selected[(a, b)][0]:
            selected[(a, b)] = (version, {'wav': wav, 'sol': left, 'cekirdek': (a, b), **({'drive_audio':drive_ref} if drive_ref else {})})
    # Different old chunk sizes may overlap new chunks. Never mix clock versions;
    # missing current audio must not fall back to the known-bad legacy clock.
    newest = max((v for v, _ in selected.values()), default=0)
    return sorted([p for v, p in selected.values() if v == newest and (p.get('drive_audio') or p['wav'].exists())],
                  key=lambda x: x['cekirdek'][0])


def _etiketleyici(model_dizini, threads):
    import sherpa_onnx
    d = pathlib.Path(model_dizini)
    model = d / 'model.int8.onnx'
    if not model.exists():
        model = d / 'model.onnx'
    if not model.exists():
        raise FileNotFoundError(f'CED modeli yok: {d}')
    cfg = sherpa_onnx.AudioTaggingConfig(
        model=sherpa_onnx.AudioTaggingModelConfig(ced=str(model), num_threads=int(threads), provider='cpu'),
        labels=str(d / 'class_labels_indices.csv'), top_k=527)
    return sherpa_onnx.AudioTagging(cfg), model.name


def _oku(wav):
    import numpy as np
    with wave.open(str(wav)) as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f'beklenmeyen WAV biçimi: {wav}')
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def saniye_db(x, sr=16000):
    """Her tam saniyenin RMS seviyesi (dBFS)."""
    import numpy as np
    n = len(x) // sr
    if not n:
        return np.zeros(0, dtype=np.float32)
    kare = x[:n * sr].reshape(n, sr)
    rms = np.sqrt(np.mean(kare * kare, axis=1) + 1e-12)
    return (20 * np.log10(rms + 1e-9)).astype(np.float32)


def zaman_cizelgesi(folder, vod, imza, ayar=None, etiketleyici=None, *, drive_resolver=None, preferred_tail=(), selected_paths=None):
    """VOD saniyesine hizalı ses_db / gulme / heyecan dizileri; None = ses yok.
    Sonuç folder/ses_olay/<imza>.json olarak önbelleğe alınır."""
    import numpy as np
    cfg = {**AYAR, **(ayar or {})}
    parts = wav_parcalari(folder, vod, imza, preferred_tail=preferred_tail, **({'selected_paths':selected_paths} if selected_paths is not None else {}))
    if selected_paths is not None and (len(parts)!=len(selected_paths) or any(not p.get('drive_audio') for p in parts)):
        from komixi_audio_cache import CacheBlocked
        raise CacheBlocked('selected audio receipts unavailable')
    n = int(math.ceil(vod['sure_sn']))
    if not parts:
        return None
    key = _imza([SURUM, pathlib.Path(cfg['ses_model_dizini']).name,
                 [[p['drive_audio']['chunk']['sha256'] if p.get('drive_audio') else str(p['wav'].name), p['cekirdek']] for p in parts], n])
    cache = pathlib.Path(folder) / 'ses_olay' / f'{key}.json'
    if cache.exists():
        try:
            return json.loads(cache.read_text(encoding='utf-8'))
        except ValueError:
            pass
    started = time.monotonic()
    db = np.full(n, np.nan, dtype=np.float32)
    gul = np.full(n, np.nan, dtype=np.float32)
    hey = np.full(n, np.nan, dtype=np.float32)
    model_adi, hata = None, None
    tagger = etiketleyici
    if tagger is None:
        try:
            tagger, model_adi = _etiketleyici(cfg['ses_model_dizini'], cfg['ses_is_parcacigi'])
        except (ImportError, OSError, RuntimeError) as e:
            hata = f'{type(e).__name__}: {e}'[:300]
    for p in parts:
        a,b=p['cekirdek'];off=p['sol'];lo_s=int(math.ceil(a));hi_s=min(n,int(b))
        if hi_s<=lo_s and p.get('drive_audio'):continue
        scope=None
        if p.get('drive_audio'):
            from komixi_audio_cache import CacheBlocked
            if drive_resolver is None:raise CacheBlocked('Drive speech resolver unavailable')
            scope={'kind':'speech-event-progress-v1','timeline':key,'start':lo_s,'end':hi_s,'offset':off,
                   'model':model_adi,'tagger':type(tagger).__name__ if tagger is not None else None,'model_error':hata}
            saved=drive_resolver.progress_get(p['drive_audio'],scope)
            if saved is not None:
                if not isinstance(saved,dict) or set(saved)!={'db','gul','hey'} or any(not isinstance(saved[k],list) or len(saved[k])!=hi_s-lo_s for k in saved):
                    raise CacheBlocked('invalid speech progress')
                for arr,k in ((db,'db'),(gul,'gul'),(hey,'hey')):
                    arr[lo_s:hi_s]=[np.nan if v is None else v for v in saved[k]]
                continue
            with drive_resolver.open(p['drive_audio']) as wav:x=_oku(wav)
        else:x = _oku(p['wav'])
        per = saniye_db(x)
        for s in range(lo_s,hi_s):
            i = s - int(off)
            if 0 <= i < len(per):
                db[s] = per[i]
            if tagger is None:
                continue
            # Saniye s'yi ortalayan 2 sn pencere
            lo = int((s - off - 0.5) * 16000)
            hi = lo + 32000
            if lo < 0 or hi > len(x):
                continue
            st = tagger.create_stream()
            st.accept_waveform(16000, x[lo:hi])
            probs = {e.name: e.prob for e in tagger.compute(st)}
            gul[s] = min(1.0, sum(probs.get(k, 0.0) for k in GULME))
            hey[s] = max(probs.get(k, 0.0) for k in HEYECAN)
        if scope is not None:
            result={k:[None if not np.isfinite(v) else float(v) for v in arr[lo_s:hi_s]] for arr,k in ((db,'db'),(gul,'gul'),(hey,'hey'))}
            drive_resolver.progress_put(p['drive_audio'],scope,result)
    def liste(arr):
        return [None if not np.isfinite(v) else round(float(v), 3) for v in arr]
    value = {'surum': SURUM, 'model': model_adi, 'hata': hata, 'adim_sn': 1,
             'sure_sn': round(time.monotonic() - started, 3),
             'ses_db': liste(db), 'gulme': liste(gul), 'heyecan': liste(hey)}
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, separators=(',', ':')), encoding='utf-8')
    tmp.replace(cache)
    return value


def _dizi(values):
    import numpy as np
    return np.array([np.nan if v is None else v for v in values], dtype=np.float32)


def yukseklik_z(ses_db, pencere=300):
    """Yürüyen medyan/MAD tabanına göre ses yüksekliği z-puanı (sessiz kısımlar tabanı bozmaz)."""
    import numpy as np
    x = _dizi(ses_db) if not hasattr(ses_db, 'dtype') else ses_db
    n = len(x)
    z = np.full(n, np.nan, dtype=np.float32)
    adim = max(1, pencere // 10)
    half = pencere // 2
    for c in range(0, n, adim):
        w = x[max(0, c - half):c + half]
        w = w[np.isfinite(w) & (w > -60)]
        if len(w) < 30:
            continue
        med = float(np.median(w))
        mad = float(np.median(np.abs(w - med))) * 1.4826 + 0.5
        seg = slice(c, min(n, c + adim))
        z[seg] = (x[seg] - med) / mad
    return z


def ses_puani(cizelge, ayar=None):
    """Saniye başına 0–1 birleşik ses puanı: kahkaha ağırlıklı, yükseklik ve heyecan destek.
    Kahkaha modeli yoksa (gulme hep None) yalnız yükseklik + heyecan kullanılır."""
    import numpy as np
    cfg = {**AYAR, **(ayar or {})}
    g = _dizi(cizelge['gulme'])
    h = _dizi(cizelge['heyecan'])
    z = yukseklik_z(_dizi(cizelge['ses_db']), cfg['ses_taban_sn'])
    zn = np.clip(np.nan_to_num(z, nan=0.0) / 4.0, 0, 1)
    if np.isfinite(g).any():
        gn = np.clip(np.nan_to_num(g, nan=0.0) / 0.5, 0, 1)   # 0.5 kahkaha olasılığı = tam puan
        hn = np.clip(np.nan_to_num(h, nan=0.0) / 0.5, 0, 1)
        p = 0.6 * gn + 0.25 * zn + 0.15 * hn
    else:
        p = zn
    # 3 sn yürüyen azami: tek karelik sıçramayı değil kısa olayı say
    k = np.copy(p)
    k[1:] = np.maximum(k[1:], p[:-1])
    k[:-1] = np.maximum(k[:-1], p[1:])
    return k.astype(np.float32), z


def bilesenler(cizelge, puan, z, bas, bit, kuyruk=6.0):
    """Bir aralığın [bas, bit+kuyruk] ses bileşenleri; kahkaha genelde espriden SONRA gelir."""
    import numpy as np
    n = len(puan)
    a, b = max(0, int(bas)), min(n, int(math.ceil(bit + kuyruk)))
    if b <= a:
        return None
    g = _dizi(cizelge['gulme'][a:b])
    h = _dizi(cizelge['heyecan'][a:b])
    seg = puan[a:b]
    zz = z[a:b]
    if not np.isfinite(_dizi(cizelge['ses_db'][a:b])).any():
        return None
    i = int(np.argmax(seg))
    return {'ses_puani': round(float(seg[i]), 3), 'ses_zirve_sn': a + i,
            'gulme_azami': round(float(np.nanmax(g)), 3) if np.isfinite(g).any() else None,
            'heyecan_azami': round(float(np.nanmax(h)), 3) if np.isfinite(h).any() else None,
            'yukseklik_z_azami': round(float(np.nanmax(zz)), 2) if np.isfinite(zz).any() else None}


def tepeler(puan, adet, esik, ayrim):
    """Eşiği aşan, birbirinden en az `ayrim` sn uzak en yüksek `adet` saniye."""
    import numpy as np
    order = np.argsort(-puan)
    out = []
    for i in order:
        if puan[i] < esik or len(out) >= adet:
            break
        if all(abs(int(i) - j) >= ayrim for j in out):
            out.append(int(i))
    return sorted(out)


def kahkaha_sonu(cizelge, bit, azami=6.0, esik=0.15):
    """Esprinin bitişinden sonra kahkaha/heyecanın sürdüğü son saniye (+0.5); yoksa None."""
    g = cizelge['gulme']
    h = cizelge['heyecan']
    son = None
    for s in range(int(bit), min(len(g), int(bit + azami) + 1)):
        v = max(g[s] or 0.0, h[s] or 0.0)
        if v >= esik:
            son = s + 1.0
        elif son is not None and s - son >= 1:
            break
    return None if son is None else round(min(bit + azami, son + 0.5), 3)


def sonu_uzat(sentences, a, b, hedef, maximum=59):
    """Kahkaha sesi cümle değildir: sonu `hedef`e kadar uzatır ama yeni bir cümlenin içine girmez."""
    if hedef is None or hedef <= b:
        return b
    sonraki = min((s['bas'] for s in sentences if s['bas'] >= b - .05), default=None)
    sinir = min(hedef, a + maximum)
    if sonraki is not None:
        sinir = min(sinir, sonraki - .1)
    return round(max(b, sinir), 3)
