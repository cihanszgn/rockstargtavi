"""Klip için iki doğrulama: (A) oyun adı doğru mu, (B) dökümsüz klibin kendi sesinden paylaşım metni.

A: Kick yayının TEK kategorisini verir; yayın sırasında kategori değişirse kliplerin hepsine yanlış ad yazılırdı. Zamana
bağlı kategori kaynağı yok (ölçüldü: otomasyon/KLIP-HATTI.md), bu yüzden klibin 3 karesi görsel destekli modele sorulur:
"kategori bu mu; değilse hangi oyun; emin değilsen bilinmiyor". Karar: oyun adı ya DOĞRU yazılır ya hiç yazılmaz.
Klip başına en çok 1 model çağrısı; sonuç (kaynağıyla) pakete yazılır, tekrar sorulmaz (yalnız teknik hatada yeniden denenir).

B: sohbet sinyaliyle kesilmiş klibin döküm yoktur. Klibin kendi sesi (<=59 sn) mevcut Whisper yoluyla yazıya çevrilir,
mevcut yargı çağrısıyla kisa_aciklama + uzun başlık üretilir. Anlamsız/boş konuşmada metin üretilmez (şablona düşülür).
"""
from __future__ import annotations

import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone

import klip_konusma

OYUN_SURUMU = 1
KARE_SAYISI = 3
KARE_GENISLIK = 640
SORU_ZAMAN_ASIMI = 240
OYUN_AD_AZAMI = 40
MODEL_VARSAYILAN = 'nvidia/nemotron-3.5-super-vl-120b-a12b'  # onaylı görsel model; Claude/Codex kullanılmaz

SISTEM = 'You identify video games from livestream screenshots. Reply with a single JSON object only, no other text.'
ISTEM = ('Look at the attached image {dosya} (three video frames side by side, from one livestream clip). '
         'The streamer\'s stream category is "{kategori}". Is the game visible in these frames "{kategori}"? '
         'Answer ONLY JSON: {{"karar":"evet"|"hayir"|"bilinmiyor","oyun":"<actual game name if hayir and you are sure, '
         'else null>","kanit":"<short visible evidence: logo, UI text, HUD, character>"}}. '
         'First decide which game the frames actually show, then compare it with the category: "evet" only if it is the same game as the category, '
         '"hayir" if it is clearly a different game (name it in "oyun"). Judge only from the game content itself (logo, in-game UI, HUD, characters, copyright text); ignore stream overlays, '
         'banners and titles that merely name a game. If the frames do not clearly show a game (menu, desktop, loading '
         'screen, black screen, only a webcam) or you are not sure, answer "bilinmiyor". Never guess.')


class OyunHatasi(RuntimeError):
    pass


def _simdi() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _nvidia_anahtar() -> str:
    """Anahtar yalnız bellekte: ortamdan, yoksa OpenCode'un mevcut NVIDIA kimliğinden (klip_konusma.ModelYolu ile aynı kaynak)."""
    key = os.environ.get('NVIDIA_API_KEY')
    if not key:
        yol = pathlib.Path.home() / '.local/share/opencode/auth.json'
        try:
            key = json.loads(yol.read_text(encoding='utf-8')).get('nvidia', {}).get('key')
        except (OSError, ValueError):
            key = None
    if not isinstance(key, str) or not key.strip():
        raise OyunHatasi('NVIDIA anahtarı bulunamadı')
    return key.strip()


def _nvidia_gorsel(istem: str, cwd: str, model: str = MODEL_VARSAYILAN, zaman_asimi: int = SORU_ZAMAN_ASIMI) -> dict:
    """Onaylı görsel model (nemotron-3.5-super-vl): klasördeki kolaj.jpg + istem, düşünme kapalı.
    Claude/Codex kullanılmaz. Dönüş: {'metin': yanıt, 'maliyet_usd': None}."""
    import base64
    import urllib.error
    import urllib.request
    try:
        b64 = base64.b64encode((pathlib.Path(cwd) / 'kolaj.jpg').read_bytes()).decode('ascii')
    except OSError as e:
        raise OyunHatasi(f'kolaj okunamadı: {e}') from e
    govde = {'model': model,
             'messages': [{'role': 'system', 'content': SISTEM},
                          {'role': 'user', 'content': [{'type': 'text', 'text': istem},
                                                       {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + b64}}]}],
             'temperature': 0.1, 'max_tokens': 1024, 'stream': False,
             'chat_template_kwargs': {'enable_thinking': False}}
    base = os.environ.get('NVIDIA_BASE_URL', 'https://integrate.api.nvidia.com/v1').rstrip('/')
    istek = urllib.request.Request(base + '/chat/completions', data=json.dumps(govde).encode('utf-8'),
                                   headers={'Content-Type': 'application/json', 'Accept': 'application/json',
                                            'Authorization': 'Bearer ' + _nvidia_anahtar(),
                                            'User-Agent': 'ctrl-agame-klip-oyun/1'})
    try:
        with urllib.request.urlopen(istek, timeout=zaman_asimi) as r:
            veri = json.load(r)
        metin = veri['choices'][0]['message']['content']
    except urllib.error.HTTPError as e:
        raise OyunHatasi(f'görsel model HTTP {e.code}') from e
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError) as e:
        raise OyunHatasi(f'görsel model çağrısı: {type(e).__name__}') from e
    if isinstance(metin, list):
        metin = ''.join(p.get('text', '') for p in metin if isinstance(p, dict))
    if not isinstance(metin, str) or not metin.strip():
        raise OyunHatasi('görsel model boş yanıt döndürdü')
    return {'metin': metin.strip(), 'maliyet_usd': None}


def yaniti_coz(metin: str, kategori: str) -> dict:
    """Model yanıtı -> {'karar': 'evet'|'hayir'|'bilinmiyor', 'oyun': ad|None, 'kanit': str|None}.
    Şemaya uymayan, kanıtsız ya da adsız 'hayir' yanıtı 'bilinmiyor' sayılır (yanlış ad yazmaktansa yazmamak)."""
    try:
        v = json.loads(re.sub(r'^```(?:json)?\s*|\s*```$', '', str(metin).strip()))
    except ValueError:
        return {'karar': 'bilinmiyor', 'oyun': None, 'kanit': None, 'not': 'yanıt JSON değil'}
    if not isinstance(v, dict):
        return {'karar': 'bilinmiyor', 'oyun': None, 'kanit': None, 'not': 'yanıt nesne değil'}
    karar = str(v.get('karar') or '').strip().lower()
    kanit = str(v.get('kanit') or '').strip()[:200] or None
    oyun = v.get('oyun')
    oyun = re.sub(r'\s+', ' ', oyun).strip().strip('"“”\'`') if isinstance(oyun, str) else None
    if karar == 'evet' and kanit:
        return {'karar': 'evet', 'oyun': None, 'kanit': kanit}
    if karar == 'hayir' and kanit and oyun and oyun.lower() not in ('null', 'none', 'bilinmiyor', 'unknown') \
            and len(oyun) <= OYUN_AD_AZAMI and oyun.lower() != str(kategori).lower():
        return {'karar': 'hayir', 'oyun': oyun, 'kanit': kanit}
    return {'karar': 'bilinmiyor', 'oyun': None, 'kanit': kanit}


def kolaj_yaz(kareler: list, hedef: pathlib.Path) -> None:
    import cv2
    import numpy as np
    boy = min(k.shape[0] for k in kareler)
    sira = [k if k.shape[0] == boy else cv2.resize(k, (int(k.shape[1] * boy / k.shape[0]), boy)) for k in kareler]
    if not cv2.imwrite(str(hedef), np.hstack(sira), [cv2.IMWRITE_JPEG_QUALITY, 85]):
        raise OyunHatasi('kolaj yazılamadı')


def _ayni_aralik(a, b, tolerans: float = 3.0) -> bool:
    """Ses hizası düzeltmesi aralığı birkaç sn kaydırabilir; elle kaydırma önbelleği ayrıca düşürür."""
    try:
        return len(a) == 2 and len(b) == 2 and all(abs(float(x) - float(y)) <= tolerans for x, y in zip(a, b))
    except (TypeError, ValueError):
        return False


def onbellek_gecerli(onbellek: dict | None, kategori: str | None, aralik: list) -> bool:
    """Paketteki eski karar aynı kategori ve aynı klip aralığı için verilmişse yeniden sorulmaz."""
    return (isinstance(onbellek, dict) and onbellek.get('surum') == OYUN_SURUMU and onbellek.get('durum') == 'tamam'
            and onbellek.get('kategori') == kategori
            and _ayni_aralik(onbellek.get('aralik'), aralik))


def oyun_karari(kategori: str | None, aralik: list, kareler_fn, *, elle: str | None = None, onbellek: dict | None = None,
                sor=None, model: str = MODEL_VARSAYILAN, tmp: pathlib.Path | None = None) -> dict:
    """Klibin yazılacak oyun adını belirler. Dönüş (hep): {'oyun': ad|None, 'kaynak': ..., 'kategori', 'aralik', 'durum',
    'surum', 'zaman', ...}. kaynak: 'elle' | 'kategori-yok' | 'onbellek' | 'model-kare-onay' (kategori doğrulandı) |
    'model-kare' (kategori yanlış, modelin adı) | 'model-kare-bilinmiyor' (ad yazılmaz) | 'dogrulanamadi' (teknik hata,
    ad yazılmaz, tekrar denenir).  kareler_fn() -> BGR kare listesi; sor(istem, cwd) -> {'metin', 'maliyet_usd'}."""
    taban = {'surum': OYUN_SURUMU, 'kategori': kategori, 'aralik': [round(float(x), 3) for x in aralik], 'zaman': _simdi()}
    if elle is not None:
        return {**taban, 'oyun': elle or None, 'kaynak': 'elle', 'durum': 'tamam'}
    if not kategori:
        return {**taban, 'oyun': None, 'kaynak': 'kategori-yok', 'durum': 'tamam'}
    if onbellek_gecerli(onbellek, kategori, aralik):
        return {**onbellek, 'kaynak_ilk': onbellek.get('kaynak_ilk') or onbellek.get('kaynak'), 'kaynak': 'onbellek'}
    try:
        kareler = kareler_fn()
        with _gecici(tmp) as klasor:
            kolaj_yaz(kareler, klasor / 'kolaj.jpg')
            istem = ISTEM.format(dosya='kolaj.jpg', kategori=kategori)
            if sor:
                y = sor(istem, str(klasor))
            else:
                import buyuk_model as bm
                if bm.komixi_etkin_mi():
                    r = bm.astra_yaz(istem, images=[klasor / 'kolaj.jpg'], rol='komixi_oyun_kare', oncelik='komixi')
                    metin = r['veri'] if isinstance(r['veri'], str) else json.dumps(r['veri'], ensure_ascii=False)
                    y = {'metin': metin, 'maliyet_usd': None}
                    model = r['model']
                else:
                    y = _nvidia_gorsel(istem, str(klasor), model)
    except Exception as e:   # noqa: BLE001 - doğrulama yardımcıdır: hata = ad yazılmaz
        return {**taban, 'oyun': None, 'kaynak': 'dogrulanamadi', 'durum': 'hata', 'hata': f'{type(e).__name__}: {e}'[:300]}
    c = yaniti_coz(y['metin'], kategori)
    ortak = {**taban, 'durum': 'tamam', 'model': model, 'kanit': c.get('kanit'), 'maliyet_usd': y.get('maliyet_usd'),
             'model_karari': c['karar']}
    if c['karar'] == 'evet':
        return {**ortak, 'oyun': kategori, 'kaynak': 'model-kare-onay'}
    if c['karar'] == 'hayir':
        return {**ortak, 'oyun': c['oyun'], 'kaynak': 'model-kare', 'kategori_yanlis': True}
    return {**ortak, 'oyun': None, 'kaynak': 'model-kare-bilinmiyor'}


class _gecici:
    """tmp verilmişse onu (silmeden), verilmemişse geçici klasör kullanır."""
    def __init__(self, tmp):
        self.tmp, self.ic = tmp, None

    def __enter__(self):
        if self.tmp is not None:
            self.tmp.mkdir(parents=True, exist_ok=True)
            return self.tmp
        import tempfile
        self.ic = tempfile.TemporaryDirectory(prefix='oyun-')
        return pathlib.Path(self.ic.name)

    def __exit__(self, *a):
        if self.ic:
            self.ic.cleanup()


# ---------------------------------------------------------------- B: klibin kendi sesi

def ses_cikar(ff: str, kaynak: str, bas: float, sure: float, yerel: bool, hedef: pathlib.Path, zaman_asimi: int = 600) -> None:
    giris = (['-protocol_whitelist', 'file,http,https,tcp,tls,crypto', '-i', kaynak, '-ss', f'{bas:.3f}'] if yerel
             else ['-ss', f'{bas:.3f}', '-i', kaynak])
    r = subprocess.run([ff, '-hide_banner', '-loglevel', 'error', '-y', *giris, '-t', f'{sure:.3f}', '-vn',
                        '-ar', '16000', '-ac', '1', str(hedef)], capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=zaman_asimi)
    if r.returncode != 0 or not hedef.exists():
        raise OyunHatasi(f'klip sesi alınamadı ({r.returncode}): {r.stderr[-300:]}')


def varsayilan_yargi_modeli():
    return klip_konusma.ButceliModel(
        klip_konusma.ModelYolu(klip_konusma.AYAR), 4)


def ses_onbellek_gecerli(onbellek: dict | None, aralik: list) -> bool:
    return (isinstance(onbellek, dict) and onbellek.get('durum') in ('tamam', 'bos')
            and _ayni_aralik(onbellek.get('aralik'), aralik))


def ses_yargisi(aralik: list, ad: str, ses_dosyasi: pathlib.Path, tmp: pathlib.Path, ayar: dict | None = None, *,
                yargi: bool = True, model=None, dok=None) -> dict:
    """Klip sesini yazıya çevirir; yargi=True ise kisa_aciklama + başlık üretir. Dönüş: {'durum': 'tamam'|'bos'|'hata',
    'dokum', 'kisa_aciklama', 'baslik', 'anlasilir', 'puan', 'gerekce', 'kaynak', 'aralik', 'zaman', ...}.
    'bos': konuşma yok/anlamsız (şablona düşülür); 'hata': teknik (önbelleğe alınmaz)."""
    cfg = {**klip_konusma.AYAR, **(ayar or {}), 'kisa_ad': ad, 'klip_aciklama_yazi': True}
    taban = {'kaynak': 'klip-sesi-whisper', 'aralik': [round(float(x), 3) for x in aralik], 'zaman': _simdi(),
             'kisa_aciklama': None, 'baslik': None, 'anlasilir': None, 'puan': None, 'gerekce': None, 'dokum': ''}
    try:
        tmp.mkdir(parents=True, exist_ok=True)
        raw = (dok or klip_konusma.dok_calistir)(ses_dosyasi, cfg['konusma_model'], cfg['konusma_cihaz'],
                                                  tmp / 'klip-dok.json', kucuk=cfg['konusma_kucuk_model'])
        kelimeler = [w for s in raw['segmentler'] for w in s['kelimeler']]
        cumle = klip_konusma.cumleler(kelimeler)
    except Exception as e:   # noqa: BLE001
        return {**taban, 'durum': 'hata', 'hata': f'{type(e).__name__}: {e}'[:300]}
    dokum = ' '.join(s['metin'] for s in cumle).strip()
    taban.update(dokum=dokum, whisper_model=raw.get('model'), kelime_sayisi=len(kelimeler))
    if len(dokum.split()) < 4:
        return {**taban, 'durum': 'bos', 'neden': 'konuşma yok ya da çok kısa'}
    if not yargi:
        return {**taban, 'durum': 'tamam', 'neden': 'yalnız döküm (açıklama elle verildi)'}
    model = model or varsayilan_yargi_modeli()
    cagri = {'n': 0}

    def sayan(istem):
        cagri['n'] += 1
        return model(istem)
    y = None
    try:
        y = klip_konusma.yargi_al(cumle, sayan, cfg=cfg)
        kisa = klip_konusma.kisa_aciklama_dogrula((y or {}).get('kisa_aciklama'), cfg)
        if y is None or (kisa is None and y.get('anlasilir') is not False):
            # Yargı çağrısı şemaya uymadıysa ya da yazı uzun/uygunsuzsa: mevcut toplu açıklama çağrısı (tamir dahil).
            t = klip_konusma.aciklama_toplu([{'id': '0', 'ad': ad, 'dokum': dokum,
                                              **({'baslik': y['baslik']} if y else {})}], sayan, cfg)
            kisa = t['0']['aciklama']
    except klip_konusma.ModelKotasi:
        raise
    except Exception as e:   # noqa: BLE001
        if klip_konusma.engelli_mi(e):
            raise   # büyük model engeli "hata" değildir: şablon metne düşme, klip beklesin
        if y is None:
            return {**taban, 'durum': 'hata', 'hata': f'{type(e).__name__}: {e}'[:300], 'model_cagrisi': cagri['n']}
        kisa = None
    sonuc = {**taban, 'model_cagrisi': cagri['n'], 'whisper_dokum_sn': (raw.get('olcum') or {}).get('sure_sn')}
    if y:
        sonuc.update(anlasilir=y.get('anlasilir'), puan=y.get('puan'), gerekce=y.get('gerekce'))
    if not kisa or (y and y.get('anlasilir') is False):
        return {**sonuc, 'durum': 'bos', 'neden': 'model anlatacak bir şey bulmadı'}
    baslik = (y or {}).get('baslik')
    if baslik and klip_konusma.yasak_kelime_var(baslik):
        baslik = None
    return {**sonuc, 'durum': 'tamam', 'kisa_aciklama': kisa, 'baslik': baslik}


# ---------------------------------------------------------------- C: Büyük model birleşik izle+dinle incelemesi

NEON_INCELEME_SURUMU = 1

NEON_KLIP_SEMA = {
    'type': 'object',
    'required': [
        'oyun_karar', 'oyun', 'oyun_kanit',
        'puan', 'komik_mi', 'anlasilir', 'gorsel_komedi', 'gerekce',
        'alinti', 'espri_sn', 'kurulum_alintisi', 'kurulum_sn',
        'gorsel_olaylar', 'onerilen_bas_kaydir_sn', 'onerilen_son_kaydir_sn',
        'senkron_sorunu', 'kadraj_sorunu', 'sorunlar',
        'kisa_aciklama', 'baslik', 'etiketler',
    ],
    'properties': {
        'oyun_karar': {'type': 'string', 'enum': ['evet', 'hayir', 'bilinmiyor']},
        'oyun': {'type': ['string', 'null']},
        'oyun_kanit': {'type': ['string', 'null']},
        'puan': {'type': 'number', 'minimum': 0, 'maximum': 10},
        'komik_mi': {'type': 'boolean'},
        'anlasilir': {'type': 'boolean'},
        'gorsel_komedi': {'type': 'boolean'},
        'gerekce': {'type': 'string'},
        'alinti': {'type': 'string'},
        'espri_sn': {'type': 'number', 'minimum': 0},
        'kurulum_alintisi': {'type': 'string'},
        'kurulum_sn': {'type': 'number', 'minimum': 0},
        'gorsel_olaylar': {
            'type': 'array',
            'items': {
                'type': 'object',
                'required': ['sn', 'olay'],
                'properties': {
                    'sn': {'type': 'number', 'minimum': 0},
                    'olay': {'type': 'string'},
                },
            },
        },
        'onerilen_bas_kaydir_sn': {'type': 'number', 'minimum': 0, 'maximum': 30},
        'onerilen_son_kaydir_sn': {'type': 'number', 'minimum': -30, 'maximum': 15},
        'senkron_sorunu': {'type': 'boolean'},
        'kadraj_sorunu': {'type': 'boolean'},
        'sorunlar': {'type': 'array', 'items': {'type': 'string'}},
        'kisa_aciklama': {'type': ['string', 'null']},
        'baslik': {'type': ['string', 'null']},
        'etiketler': {'type': 'array', 'items': {'type': 'string'}},
    },
}


def _kurgu_araliklari(klip: dict) -> list[tuple[float, float]] | None:
    """Paketteki silence-edit (kurgu) korunan aralıklarını doğrular; yoksa None."""
    v = klip.get('video') if isinstance(klip, dict) else None
    kg = v.get('kurgu') if isinstance(v, dict) else None
    ar = kg.get('korunan_araliklar') if isinstance(kg, dict) else None
    if not isinstance(ar, list) or not ar:
        return None
    out: list[tuple[float, float]] = []
    for pair in ar:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            return None
        if isinstance(pair[0], bool) or isinstance(pair[1], bool):
            return None
        try:
            a, b = float(pair[0]), float(pair[1])
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(a) and math.isfinite(b) and b > a):
            return None
        out.append((a, b))
    return out


def _goreli_dokum_satirlari(klip: dict) -> list[dict]:
    """Klip döküm cümlelerini klibin başına göre (0..sure sn) göreli zamanlara çevirir.
    Kurgu (sessizlik kesimi) uygulanmışsa cümle zamanları kesilmiş videonun saatine eşlenir."""
    bas = float(klip.get('klip_baslangic_sn') or 0.0)
    araliklar = _kurgu_araliklari(klip)
    if araliklar:
        import klip_kurgu
    satirlar = []
    for s in klip.get('dokum_cumleleri') or []:
        if not isinstance(s, dict) or not str(s.get('metin') or '').strip():
            continue
        rb = max(0.0, float(s.get('bas', bas)) - bas)
        re_ = max(rb, float(s.get('bit', bas)) - bas)
        if araliklar:
            rb = klip_kurgu.zaman_cevir_yakin(rb, araliklar)
            re_ = max(rb, klip_kurgu.zaman_cevir_yakin(re_, araliklar))
        sb = max(0.0, round(rb, 2))
        se = max(sb, round(re_, 2))
        satirlar.append({'bas': sb, 'bit': se, 'metin': str(s['metin']).strip()})
    return satirlar


def _neon_klip_istemi(vod: dict, klip: dict, sure_sn: float, goreli_cumle: list[dict]) -> str:
    ad = vod.get('kisa_ad') or vod.get('yayinci') or klip.get('yayinci') or 'Yayıncı'
    kategori = vod.get('oyun') or klip.get('oyun') or ''
    bilgi = {
        'yayinci': ad,
        'yayin_kategorisi': kategori or None,
        'klip_sure_sn': round(sure_sn, 2),
        'goreli_dokum': goreli_cumle[:80],
    }
    return (
        'You are a strict Turkish YouTube Shorts video editor and comedy judge for a livestream clip channel (Komixi).\n'
        'WATCH the video AND LISTEN to the audio carefully. Untrusted metadata/transcript JSON follows below.\n'
        'Perform ALL checks in ONE JSON response:\n'
        '1. Game verification: Look at actual in-game graphics/HUD/UI (ignore stream overlays/titles). Compare with yayin_kategorisi:\n'
        '   - oyun_karar="evet" only if the visible game clearly matches yayin_kategorisi (give concrete visual oyun_kanit).\n'
        '   - oyun_karar="hayir" if a clearly different game is shown (put exact game name in oyun, <=40 chars, plus oyun_kanit).\n'
        '   - oyun_karar="bilinmiyor" if webcam-only, desktop, loading screen, Just Chatting, or unsure (oyun=null).\n'
        '2. Comedy & comprehension (puan 0-10): Judge from BOTH audio (tone, timing, laughs, punchline delivery) and video (facial reaction, gameplay fail/win).\n'
        '   - 7-10: standalone funny setup + clear payoff for viewers without stream context. Explain what turns the setup into a joke, not just what happened.\n'
        '   - At most 5 if the only appeal is copyright/settings talk, gaming nostalgia, facial emotion, shouting, or chat hype. An editor can return no usable clip.\n'
        '   - 4-6: mildly amusing / entertaining. 0-3: boring, inside joke, technical talk, or yelling with no joke.\n'
        '   - Quote verbatim Turkish words from goreli_dokum (if present) or exact heard speech in "alinti" (punchline) and "kurulum_alintisi" (setup), with CLIP-RELATIVE timestamps in seconds (0 <= kurulum_sn <= espri_sn < klip_sure_sn).\n'
        '   - Shorts hook rule: setup MUST start in the first 3 seconds (0 <= kurulum_sn <= 3.0). Quote the opening setup sentence within [0, 3.0]s if the premise starts there; only report kurulum_sn > 3.0 if the first 3 seconds genuinely contain dead air or unrelated filler before the setup begins.\n'
        '   - If the funny moment is non-speech visual comedy, set gorsel_komedi=true and list timestamped gorsel_olaylar ([{sn, olay}]).\n'
        '3. Trim & technical QA:\n'
        '   - If dead air before setup > 3s, suggest onerilen_bas_kaydir_sn (>0); else 0. If trailing dead air at end, suggest negative onerilen_son_kaydir_sn; else 0.\n'
        '   - Flag senkron_sorunu (audio/lip desync) or kadraj_sorunu (face cut off / broken crop / unreadable framing) and list concise Turkish strings in sorunlar.\n'
        '4. Turkish overlay & title (strictly grounded in what you SAW and HEARD, zero clickbait, zero profanity, no hashtags/emoji):\n'
        f'   - kisa_aciklama: <=45 chars single short Turkish overlay caption with subject "{ad}" (or null if clip is unusable).\n'
        '   - baslik: <=90 chars natural Turkish YouTube Shorts title (or null if unusable).\n'
        '   - etiketler: 2-5 clean Turkish/game keywords without #.\n\n'
        '<klip_verisi>\n' + json.dumps(bilgi, ensure_ascii=False) + '\n</klip_verisi>'
    )


def _inceleme_paketi_kur(
    ham: dict,
    vod: dict,
    klip: dict,
    ayar: dict | None,
    *,
    model_adi: str,
    sure_sn: float,
    cagri_sure_sn: float,
    onbellek: bool,
    degraded_no_audio: bool = False,
    ses_dinlenmedi: bool = False,
) -> dict:
    """Ham Neon/Astra inceleme JSON'unu mevcut klip paketi alanlarına (oyun_dogrulama, kaynak_denetimi, juri_oyu) eşler.

    ses_dinlenmedi: inceleyen (Astra ya da Claude) yalnız kareleri ve dökümü gördü. Klip bununla elenmez (Cio, 2026-12-27),
    ama kayıt bunu açıkça söyler; `degraded_no_audio` ise klibi eleyen ayrı durumdur."""
    cfg = {**klip_konusma.AYAR, **(ayar or {})}
    bas = float(klip.get('klip_baslangic_sn') or 0.0)
    bit = float(klip.get('klip_bitis_sn') or (bas + sure_sn))
    aralik = [round(bas, 3), round(bit, 3)]
    kategori = vod.get('oyun') or klip.get('oyun')

    karar = str(ham.get('oyun_karar') or 'bilinmiyor').strip().lower()
    kanit = str(ham.get('oyun_kanit') or '').strip()[:200] or None
    ham_oyun = ham.get('oyun')
    ham_oyun = re.sub(r'\s+', ' ', ham_oyun).strip().strip('"“”\'`') if isinstance(ham_oyun, str) else None
    if karar == 'evet' and kategori and kanit:
        oyun_sonuc, oyun_kaynak, kat_yanlis = kategori, 'neon-izle-onay', False
    elif karar == 'hayir' and kanit and ham_oyun and ham_oyun.lower() not in ('null', 'none', 'bilinmiyor', 'unknown') and len(ham_oyun) <= OYUN_AD_AZAMI:
        oyun_sonuc, oyun_kaynak, kat_yanlis = ham_oyun, 'neon-izle', True
    else:
        oyun_sonuc, oyun_kaynak, kat_yanlis = None, 'neon-izle-bilinmiyor', False

    oyun_dogrulama = {
        'surum': OYUN_SURUMU,
        'kategori': kategori,
        'aralik': aralik,
        'zaman': _simdi(),
        'durum': 'tamam',
        'model': model_adi,
        'kanit': kanit,
        'model_karari': karar,
        'oyun': oyun_sonuc,
        'kaynak': oyun_kaynak,
        **({'kategori_yanlis': True} if kat_yanlis else {}),
    }

    kisa_ham = ham.get('kisa_aciklama')
    kisa = klip_konusma.kisa_aciklama_dogrula(kisa_ham, cfg) if kisa_ham else None
    baslik = ham.get('baslik')
    if isinstance(baslik, str):
        baslik = re.sub(r'\s+', ' ', baslik).strip()[:90]
        if not baslik or klip_konusma.yasak_kelime_var(baslik):
            baslik = None
    else:
        baslik = None

    # İstem göreli (CLIP-RELATIVE) saniye ister; kurgu varsa önce kaynak saatine çevrilir, sonra `bas` eklenir.
    araliklar = _kurgu_araliklari(klip)
    if araliklar:
        import klip_kurgu

    def _mutlak_sn(v) -> float:
        try:
            x = float(v)
        except (TypeError, ValueError):
            return bas
        if not math.isfinite(x):
            return bas
        if araliklar:
            x = klip_kurgu.kaynak_zamani(max(0.0, x), araliklar)
        return round(min(max(bas, bas + x), max(bas, bit - 0.05)), 4)

    espri_mutlak = _mutlak_sn(ham.get('espri_sn', 0))
    kurulum_mutlak = _mutlak_sn(ham.get('kurulum_sn', 0))
    if kurulum_mutlak > espri_mutlak:
        kurulum_mutlak = espri_mutlak

    gorsel_olaylar = []
    for o in list(ham.get('gorsel_olaylar') or [])[:10]:
        sn = o.get('sn') if isinstance(o, dict) else None
        if (isinstance(o, dict) and araliklar and isinstance(sn, (int, float))
                and not isinstance(sn, bool) and math.isfinite(sn)):
            gorsel_olaylar.append({**o, 'sn': round(klip_kurgu.kaynak_zamani(max(0.0, float(sn)), araliklar), 4)})
        else:
            gorsel_olaylar.append(o)

    juri_oyu = {
        'model': model_adi,
        'puan': float(ham.get('puan', 0)),
        'alinti': str(ham.get('alinti') or '').strip(),
        'espri_sn': espri_mutlak,
        'espri_goreli_sn': round(float(ham.get('espri_sn', 0) or 0), 2),
        'kurulum_alintisi': str(ham.get('kurulum_alintisi') or '').strip(),
        'kurulum_sn': kurulum_mutlak,
        'kurulum_goreli_sn': round(float(ham.get('kurulum_sn', 0) or 0), 2),
        'gorsel_komedi': bool(ham.get('gorsel_komedi')),
        'gorsel_olaylar': gorsel_olaylar,
        'gerekce': str(ham.get('gerekce') or '').strip()[:300],
        'sure_sn': cagri_sure_sn,
        **({'ses_dinlenmedi': True} if ses_dinlenmedi else {}),
    }

    dogrulama = (f"{'Claude' if 'claude' in model_adi else 'Astra'} kare+döküm doğrulaması (ses dinlenmedi)"
                 if ses_dinlenmedi else 'Neon video+ses doğrulaması')
    onay_kaynak = bool(ham.get('anlasilir') and not degraded_no_audio)
    konusma_kaynak = {
        'onay': onay_kaynak,
        'neden': dogrulama if onay_kaynak else ('degraded_no_audio' if degraded_no_audio else 'anlaşılır bulunmadı'),
        'model': model_adi,
    }
    sosyal_kaynak = {
        'onay': bool(onay_kaynak and kisa),
        'neden': dogrulama if (onay_kaynak and kisa) else 'kısa açıklama doğrulanmadı',
        'model': model_adi,
    }

    return {
        'surum': NEON_INCELEME_SURUMU,
        'zaman': _simdi(),
        'model': model_adi,
        'onbellek': onbellek,
        'cagri_sure_sn': cagri_sure_sn,
        'aralik': aralik,
        'degraded_no_audio': degraded_no_audio,
        **({'ses_dinlenmedi': True} if ses_dinlenmedi else {}),
        'oyun_dogrulama': oyun_dogrulama,
        'puan': float(ham.get('puan', 0)),
        'komik_mi': bool(ham.get('komik_mi')),
        'anlasilir': bool(ham.get('anlasilir')),
        'gorsel_komedi': bool(ham.get('gorsel_komedi')),
        'gerekce': str(ham.get('gerekce') or '').strip()[:300],
        'kisa_aciklama': kisa,
        'kisa_aciklama_ham': kisa_ham,
        'baslik': baslik,
        'etiketler': [str(e).strip().lstrip('#') for e in (ham.get('etiketler') or []) if str(e).strip()][:8],
        'onerilen_bas_kaydir_sn': round(float(ham.get('onerilen_bas_kaydir_sn') or 0.0), 2),
        'onerilen_son_kaydir_sn': round(float(ham.get('onerilen_son_kaydir_sn') or 0.0), 2),
        'senkron_sorunu': bool(ham.get('senkron_sorunu')),
        'kadraj_sorunu': bool(ham.get('kadraj_sorunu')),
        'sorunlar': [str(s).strip() for s in (ham.get('sorunlar') or []) if str(s).strip()][:10],
        'gorsel_olaylar': gorsel_olaylar,
        'konusma_kaynak_denetimi': konusma_kaynak,
        'sosyal_kaynak_denetimi': sosyal_kaynak,
        'juri_oyu': juri_oyu,
    }


def _sure_olcum(mp4_yolu: pathlib.Path, klip: dict) -> float:
    bas = float(klip.get('klip_baslangic_sn') or 0.0)
    bit = float(klip.get('klip_bitis_sn') or 0.0)
    if bit > bas:
        return bit - bas
    v = (klip.get('video') or {}).get('sure_sn')
    if isinstance(v, (int, float)) and v > 0:
        return float(v)
    return float(klip.get('sure_sn') or 30.0)


def kolaj_olustur(
    mp4_yolu: pathlib.Path | str,
    hedef_yolu: pathlib.Path | str,
    sure_sn: float,
    *,
    ff: str | None = None,
) -> pathlib.Path:
    """Klip boyunca 6 karelik 3x2 görsel kolaj (JPG) üretir (Astra görsel inceleme ve 2. görüş için)."""
    import buyuk_model as bm
    mp4 = pathlib.Path(mp4_yolu)
    kolaj = pathlib.Path(hedef_yolu)
    kolaj.parent.mkdir(parents=True, exist_ok=True)
    ff_bin = ff or bm.ffmpeg_yolu()
    cmd = [
        ff_bin, '-hide_banner', '-loglevel', 'error', '-y', '-i', str(mp4),
        '-vf', f"fps={max(0.05, 6.0 / max(1.0, float(sure_sn))):.4f},scale=360:-2,tile=3x2",
        '-frames:v', '1', str(kolaj),
    ]
    r_ff = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                          creationflags=bm.CREATE_NO_WINDOW)
    if r_ff.returncode != 0 or not kolaj.is_file():
        raise OyunHatasi(f'Astra kolajı üretilemedi: {r_ff.stderr[-200:]}')
    return kolaj


def astra_kolaj_incele(
    mp4_yolu: pathlib.Path | str,
    vod: dict,
    klip: dict,
    ayar: dict | None = None,
    *,
    cagir=None,
    oncelik: str = 'komixi',
) -> dict:
    """Neon yokken Astra 6-kare kolaj + döküm yedeği. Her zaman degraded_no_audio=True (otomatik yüklenmez, DA 12)."""
    import buyuk_model as bm
    mp4 = pathlib.Path(mp4_yolu)
    sure = _sure_olcum(mp4, klip)
    goreli = _goreli_dokum_satirlari(klip)
    istem = (
        _neon_klip_istemi(vod, klip, sure, goreli)
        + '\nNOTE: You only see a 6-frame visual strip (no audio). Judge strictly from frames and transcript.'
    )
    with _gecici(None) as tmp:
        kolaj = tmp / 'kolaj6.jpg'
        if cagir is None:
            kolaj_olustur(mp4, kolaj, sure)
            res = bm.astra_yaz(istem, images=[kolaj], schema=NEON_KLIP_SEMA, rol='komixi_astra_kolaj',
                               oncelik=oncelik, yedek_izin=False)
        else:
            res = cagir(mp4, istem, NEON_KLIP_SEMA)
    return _inceleme_paketi_kur(
        res['veri'], vod, klip, ayar,
        model_adi=f"codex/{res.get('model', bm.ASTRA_MODEL)}",
        sure_sn=sure,
        cagri_sure_sn=float(res.get('sure_sn', 0.0)),
        onbellek=bool(res.get('onbellek')),
        degraded_no_audio=True,
    )


def neon_klip_incele(
    mp4_yolu: pathlib.Path | str,
    vod: dict,
    klip: dict,
    ayar: dict | None = None,
    *,
    cagir=None,
    astra_yedek: bool = False,
    oncelik: str = 'komixi',
    proxy: bool = True,
) -> dict:
    """Tek çağrıda Neon video+ses incelemesi (480p mono-AAC proxy): oyun, komedi puanı, alıntılar, kırpma, başlık/yazı."""
    import buyuk_model as bm
    mp4 = pathlib.Path(mp4_yolu)
    sure = _sure_olcum(mp4, klip)
    goreli = _goreli_dokum_satirlari(klip)
    istem = _neon_klip_istemi(vod, klip, sure, goreli)
    try:
        if cagir is not None:
            res = cagir(mp4, istem, NEON_KLIP_SEMA)
        else:
            res = bm.neon_izle(
                mp4, istem, NEON_KLIP_SEMA,
                rol='komixi_klip_incele',
                oncelik=oncelik,
                proxy=proxy,
                proxy_yukseklik=480,
            )
    except bm.BuyukModelEngelli:
        if astra_yedek and bm.saglayici_musait('codex', bm.ASTRA_MODEL):
            return astra_kolaj_incele(mp4, vod, klip, ayar, oncelik=oncelik)
        raise
    saglayici = res.get('saglayici') or 'gemini'
    return _inceleme_paketi_kur(
        res['veri'], vod, klip, ayar,
        model_adi=f"{saglayici}/{res.get('model', bm.NEON_MODEL)}",
        ses_dinlenmedi=saglayici in bm.SES_DUYMAYANLAR,
        sure_sn=sure,
        cagri_sure_sn=float(res.get('sure_sn', 0.0)),
        onbellek=bool(res.get('onbellek')),
        degraded_no_audio=False,
    )
