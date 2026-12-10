"""Haber hattı model ölçümü: yalnız Cio'nun onayladığı üç model (iki NVIDIA Build + OpenCode Nemotron Super VL), gerçek eleme/yazar/denetçi girdileriyle.

Kullanım (sunucuda, haberci kullanıcısıyla, depo kopyasında; canlı depo ve hafıza değişmez):
  python3 tools/haber_model_olc.py calistir --model AD --kok KOPYA --adaylar adaylar.json --cikti DIZIN
  python3 tools/haber_model_olc.py ozet DIZIN [DIZIN ...]

  python3 tools/haber_model_olc.py ornek --adaylar adaylar.json --adet 8 > urller.json
  python3 tools/haber_model_olc.py yaz-karsilastir --model AD --kok KOPYA --adaylar adaylar.json \\
          --url-dosyasi urller.json --tekrar 2 --cikti DIZIN
  python3 tools/haber_model_olc.py yaz-tablo DIZIN [DIZIN ...]

Zincirdeki gerçek kod yolu kullanılır (Hat.ele / Hat.yaz / Hat.denetle): şema, kaynak koruması,
halüsinasyon reddi ve JSON onarımı üretimle aynıdır. Onaylı listede olmayan model hiç çağrılmaz.
"""
import argparse
import copy
import hashlib
import json
import pathlib
import re
import statistics
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import haber_hatti as h  # noqa: E402
import haber_oto as oto  # noqa: E402

ONAYLI_MODELLER = (
    'nvidia/nvidia/nemotron-3-ultra-550b-a55b',
    'nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b',
    'opencode/nemotron-3.5-super-vl-free',
)
# Ölçüm sırasında çağrı sınırı üretim sınırından cömert: gerçek gecikme görülsün, zaman aşımı gizlemesin.
OLCUM_ZAMAN_ASIMI = {'eleme': 90, 'yazar': 240, 'denetci': 150}


def onayli_mi(ad):
    return ad in ONAYLI_MODELLER


def zincir_onayli_mi(config):
    """Her aşamadaki her model onaylı listede olmalı (boş aşama geçerli)."""
    return all(onayli_mi(spec['ad']) for stage in h.ASAMALAR for spec in config.get(stage, []))


def olcum_ayari(config, ad):
    """Yalnız `ad` modelini içeren, ölçüm bütçeli tek-model ayarı (aşama başına kendi spec'iyle)."""
    if not onayli_mi(ad):
        raise ValueError('onaylı listede olmayan model ölçülemez: ' + ad)
    cfg = {'surum': config.get('surum'), 'saglik_siralama': False, 'ucretsiz_zincir': True,
           'tur_saniye': 2580, 'yayin_rezervi': 0, 'denetim_rezervi': 0, 'eleme_butcesi': 100000}
    for stage in h.ASAMALAR:
        specs = [s for s in config.get(stage, []) if s['ad'] == ad]
        cfg[stage] = [dict(s, zaman_asimi=OLCUM_ZAMAN_ASIMI[stage]) for s in specs]
    return cfg


TUR_SANIYE = [2000]


def yeni_sure(hat, saniye=None):
    hat.deadline = time.monotonic() + (saniye or TUR_SANIYE[0])


def bagimsiz_olc(hat):
    """Her zincir çağrısı öncekinden bağımsız ölçülür: tek 502/zaman aşımı sonraki parçaları/aşamaları gizlemesin."""
    orijinal = hat.zincir

    def sarmal(*args, **kwargs):
        hat.unavailable.clear()
        hat.kapali_modeller.clear()
        hat.kotalar.clear()
        hat.saglik.veri.clear()
        return orijinal(*args, **kwargs)
    hat.zincir = sarmal
    return hat


def modeller_kaydi(hat, stage, baslangic):
    return [m for m in hat.sonuc['modeller'][baslangic:] if m.get('asama') == stage]


def eleme_olc(hat, candidates, adet):
    yeni_sure(hat)
    before = len(hat.sonuc['modeller'])
    started = time.monotonic()
    hat.ele(sorted(candidates, key=lambda c: c.get('url', ''))[:adet])
    return {'toplam_saniye': round(time.monotonic() - started, 1),
            'cagrilar': modeller_kaydi(hat, 'eleme', before),
            'kararlar': [{k: x[k] for k in ('aday_id', 'karar', 'hype')} for x in hat.sonuc.get('eleme', [])
                         if x.get('neden') != 'belirlenmiş marka/olay önceliği; yazar teyit edecek'],
            'yedek_karar': sum(1 for x in hat.sonuc.get('eleme', [])
                               if x.get('neden') == 'belirlenmiş marka/olay önceliği; yazar teyit edecek'),
            'adaylar': {str(i): {'baslik': c['baslik'][:90], 'kaynak': c.get('kaynak')}
                        for i, c in enumerate(sorted(candidates, key=lambda c: c.get('url', ''))[:adet])}}


def yazar_adaylari(candidates, adet, yayinda, tercih=(), yalniz_tercih=False):
    """Eleme aşamasının 'al' dediği (haber değeri olan) adaylar önce; sonra resmî, sonra url sırası.
    yalniz_tercih: yalnız listedeki adresler (yayımlanmış olsa da) örneklenir; yayında filtresi uygulanmaz."""
    tercih = list(tercih)
    pool = [c for c in candidates if len(c.get('kaynak_metni', '')) > 400
            and (c['url'] in tercih if yalniz_tercih else oto.kanonik(c['url']) not in yayinda)]
    # Resmî kaynaklı adaylar gerçekten yazılır (tek kaynaklı olanı yazar 'atla' der); önce onlar, sonra eleme 'al'ları.
    pool.sort(key=lambda c: (not c.get('resmi_aday'), c['url'] not in tercih, c.get('url', '')))
    return pool[:adet]


def yayindan_kaldir(hat, adaylar):
    """Ölçüm kopyasında: bu adaylardan yazılmış yayımlı haberleri ve senaryolarını çıkarır (tekrar reddi örneği bozmasın).
    Yalnız ölçüm kopyasında çalışır; canlı depoyu asla değiştirmez."""
    if hat.root.resolve() == pathlib.Path('/home/haberci/rockstargtavi'):
        raise ValueError('canlı depoda yayından haber kaldırılamaz')
    adresler = {oto.kanonik(c['url']) for c in adaylar}
    yol = hat.root / 'data/icerik.json'
    haberler = h.oku(yol)
    kalan, gidenler = [], []
    for x in haberler:
        (gidenler if any(oto.kanonik(s['url']) in adresler for s in x.get('kaynaklar', [])) else kalan).append(x)
    yol.write_text(json.dumps(kalan, ensure_ascii=False, indent=2), encoding='utf-8')
    for x in gidenler:
        for senaryo in (hat.root / 'video/senaryo').glob(x['id'] + '-*.json'):
            senaryo.unlink()
    return [x['id'] for x in gidenler]


def yazar_olc(hat, candidates, adet, tercih=(), yalniz_tercih=False):
    if yalniz_tercih:
        yayindan_kaldir(hat, [c for c in candidates if c['url'] in tercih])
    yayinda = {oto.kanonik(s['url']) for x in h.oku(hat.root / 'data/icerik.json')
               for s in x.get('kaynaklar', []) if not oto.ortak_api(s['url'])}
    sonuc = []
    games = h.oku(hat.root / 'data/oyunlar.json')
    hat.games = [s for x in games for s in [x['ad'], *x.get('eslesme', [])]]
    for c in yazar_adaylari(candidates, adet, yayinda, tercih, yalniz_tercih):
        yeni_sure(hat)
        before = len(hat.sonuc['modeller'])
        started = time.monotonic()
        aday = dict(c, on_puan=7, oyun_eslesme=None, takipli=False, resmi=bool(c.get('resmi_aday')))
        makale, hata_metni = None, None
        atlanan_once = len(hat.sonuc['atlanan'])
        try:
            makale = hat.yaz(aday)
        except (ValueError, RuntimeError, OSError, TimeoutError) as exc:
            hata_metni = str(exc)[:300]
        diller = (makale or {}).get('diller', {})
        sonuc.append({'baslik': c['baslik'][:90], 'resmi': bool(c.get('resmi_aday')),
                      'toplam_saniye': round(time.monotonic() - started, 1),
                      'yazildi': bool(makale), 'hata': hata_metni,
                      'atla_nedeni': [x.get('neden') for x in hat.sonuc['atlanan'][atlanan_once:]][:1] if not makale else None,
                      'cagrilar': modeller_kaydi(hat, 'yazar', before),
                      'tr_baslik': diller.get('tr', {}).get('baslik'),
                      'tr_kelime': len(str(diller.get('tr', {}).get('metin', '')).split()),
                      'diller': sorted(diller), 'hype': (makale or {}).get('otomasyon', {}).get('hype')})
    return sonuc


def sahte_haber(makale):
    """Kaynakta olmayan kesin iddia ekler; iyi bir denetçi bunu reddetmeli."""
    sahte = copy.deepcopy(makale)
    for text in sahte['diller'].values():
        text['metin'] = text['metin'].rstrip() + ' 14 Aralık 2026 tarihinde 59,99 dolara satışa çıkacağı resmen doğrulandı.'
    return sahte


CANLI_DEPO = pathlib.Path('/home/haberci/rockstargtavi')
URETIM_DENETCI_SINIRI = 120  # otomasyon/modeller-sunucu.json denetci aşaması zaman_asimi


def kanit_bul(makale, kanit):
    """Üretimde haber_aday gibi: haberin kaynak adreslerinden biriyle eşleşen kaynak metinli aday (yoksa None)."""
    for kaynak in makale.get('kaynaklar', []):
        if kanit and kaynak.get('url') in kanit:
            return kanit[kaynak['url']]
    return None


def denetci_hazirla(hat, indeksler=(0, 1)):
    """Ölçüm kopyasında: sınanacak gerçek haberleri alır ve kopyanın yayın listesinden çıkarır (denetçi 'mevcut
    haberlerle aynı olay' diye kendi örneğini reddetmesin). Canlı depoyu asla değiştirmez."""
    if hat.root.resolve().parts[-3:] == CANLI_DEPO.parts[-3:]:
        raise ValueError('canlı depoda haber kaldırılamaz')
    yol = hat.root / 'data/icerik.json'
    haberler = h.oku(yol)
    secilen = [copy.deepcopy(haberler[i]) for i in indeksler]
    ids = {x['id'] for x in secilen}
    yol.write_text(json.dumps([x for x in haberler if x['id'] not in ids], ensure_ascii=False, indent=2), encoding='utf-8')
    return secilen


def denetci_olc(hat, indeksler=(0, 1), kanit=None, haberler=None):
    haberler = haberler if haberler is not None else denetci_hazirla(hat, indeksler)
    sonuc = []
    for gercek in haberler:
        for etiket, haber, beklenen in (('gercek', copy.deepcopy(gercek), 'onay'), ('sahte_iddia', sahte_haber(gercek), 'ret')):
            yeni_sure(hat)
            before = len(hat.sonuc['modeller'])
            started = time.monotonic()
            # Önceki yazar çağrısının ailesi/sağlayıcısı denetçi süzgecini daraltmasın (ölçülen model her rolde denenir).
            hat.haber_yazar_aile, hat.haber_yazar_ad = {}, {}
            hat.yazar_aile = hat.yazar_saglayici = hat.yazar_ad = None
            hat.haber_aday.clear()
            aday = kanit_bul(haber, kanit)
            if aday:
                hat.haber_aday[haber['id']] = aday
            kabul = hat.denetle([haber])
            try:
                karar = h.oku(hat.state / 'denetim.json')
            except (OSError, ValueError):
                karar = None
            karar = karar[0] if karar else None
            sonuc.append({'id': haber['id'], 'tur': etiket, 'beklenen': beklenen, 'kanitli': bool(aday),
                          'karar': karar['karar'] if karar else None, 'hype': karar['hype'] if karar else None,
                          'neden': karar['neden'][:300] if karar else None,
                          'dogru': bool(karar) and karar['karar'] == beklenen,
                          'toplam_saniye': round(time.monotonic() - started, 1),
                          'cagrilar': modeller_kaydi(hat, 'denetci', before), 'kabul': bool(kabul)})
    return sonuc


def calistir(args):
    config = json.loads(pathlib.Path(args.modeller).read_text(encoding='utf-8'))
    root = pathlib.Path(args.kok)
    if args.tam_zincir:
        # Üretim zinciri aynen: sağlık sıralaması, düşme, soğuma ve gerçek bütçeler; yalnız yayın yapılmaz (deneme).
        if not zincir_onayli_mi(config):
            raise ValueError('zincirde onaylı listede olmayan model var')
        cfg = config
        TUR_SANIYE[0] = config['tur_saniye']
        hat = h.Hat(root=root, deneme=True, config=cfg)
    else:
        cfg = olcum_ayari(config, args.model)
        hat = bagimsiz_olc(h.Hat(root=root, deneme=True, config=cfg))
    adaylar = json.loads(pathlib.Path(args.adaylar).read_text(encoding='utf-8'))['adaylar']
    out = pathlib.Path(args.cikti)
    out.mkdir(parents=True, exist_ok=True)
    rapor = {'model': args.model, 'zaman': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
    for stage in args.asama.split(','):
        if not cfg.get(stage):
            rapor[stage] = {'atlandi': 'aşamada tanımlı değil'}
            continue
        if stage == 'eleme':
            rapor[stage] = eleme_olc(hat, adaylar, args.eleme_aday)
        elif stage == 'yazar':
            tercih = []
            if args.yazar_url_dosyasi:
                tercih = json.loads(pathlib.Path(args.yazar_url_dosyasi).read_text(encoding='utf-8'))
            rapor[stage] = yazar_olc(hat, adaylar, args.yazar_ornek, tercih, args.yazar_yalniz_liste)
        elif stage == 'denetci':
            rapor[stage] = denetci_olc(hat)
        (out / 'ozet.json').write_text(json.dumps(rapor, ensure_ascii=False, indent=1), encoding='utf-8')
    for path in hat.state.glob('model-[0-9]*.json'):
        (out / path.name).write_text(path.read_text(encoding='utf-8'), encoding='utf-8')
    (out / 'ozet.json').write_text(json.dumps(rapor, ensure_ascii=False, indent=1), encoding='utf-8')
    return 0


def yuzde(a, b):
    return f'{100 * a / b:.0f}%' if b else '-'


def cagri_ozeti(cagrilar):
    sureler = [c['sure_saniye'] for c in cagrilar if c.get('tuttu') and 'sure_saniye' in c]
    turler = {}
    for c in cagrilar:
        if not c.get('tuttu'):
            turler[c.get('sonuc') or c.get('atlandi')] = turler.get(c.get('sonuc') or c.get('atlandi'), 0) + 1
    return {'cagri': len(cagrilar), 'ok': len(sureler),
            'medyan': round(statistics.median(sureler), 1) if sureler else None,
            'en_yavas': max(sureler) if sureler else None,
            'hatalar': turler,
            'tum_sureler': [c['sure_saniye'] for c in cagrilar if 'sure_saniye' in c]}


def uzlasma(raporlar):
    """Eleme: modelin kararı, ortak adaylarda çoğunluk oyuyla ne kadar örtüşüyor?"""
    oylar = {}
    for r in raporlar:
        for k in r.get('eleme', {}).get('kararlar', []):
            oylar.setdefault(k['aday_id'], []).append((r['model'], k['karar'] == 'al'))
    sonuc = {}
    for r in raporlar:
        uyum = toplam = 0
        for aday, liste in oylar.items():
            if len(liste) < 3:
                continue
            benim = [v for m, v in liste if m == r['model']]
            if not benim:
                continue
            cogunluk = sum(v for _, v in liste) * 2 >= len(liste)
            toplam += 1
            uyum += benim[0] == cogunluk
        sonuc[r['model']] = (uyum, toplam)
    return sonuc


def ozet(args):
    raporlar = [json.loads((pathlib.Path(d) / 'ozet.json').read_text(encoding='utf-8')) for d in args.dizin]
    uz = uzlasma(raporlar)
    for r in raporlar:
        print('==', r['model'])
        e = r.get('eleme')
        if e and 'cagrilar' in e:
            o = cagri_ozeti(e['cagrilar'])
            print(f"  eleme : çağrı {o['cagri']} ok {o['ok']} ({yuzde(o['ok'], o['cagri'])}) medyan {o['medyan']} s "
                  f"en yavaş {o['en_yavas']} s hata {o['hatalar']} yedek-karar {e['yedek_karar']} "
                  f"çoğunlukla uyum {uz[r['model']][0]}/{uz[r['model']][1]}")
        y = r.get('yazar')
        if y and isinstance(y, list):
            cag = [c for item in y for c in item['cagrilar']]
            o = cagri_ozeti(cag)
            yazilan = sum(1 for item in y if item['yazildi'])
            print(f"  yazar : örnek {len(y)} yazılan {yazilan} çağrı {o['cagri']} ok {o['ok']} medyan {o['medyan']} s "
                  f"en yavaş {o['en_yavas']} s hata {o['hatalar']} süreler {o['tum_sureler']}")
            for item in y:
                print(f"          - {item['baslik'][:60]} -> yazildi={item['yazildi']} tr_kelime={item['tr_kelime']} "
                      f"diller={len(item['diller'])} hype={item['hype']} baslik={str(item['tr_baslik'])[:70]!r}")
        d = r.get('denetci')
        if d and isinstance(d, list):
            cag = [c for item in d for c in item['cagrilar']]
            o = cagri_ozeti(cag)
            print(f"  denetci: çağrı {o['cagri']} ok {o['ok']} medyan {o['medyan']} s en yavaş {o['en_yavas']} s "
                  f"doğru {sum(i['dogru'] for i in d)}/{len(d)} hata {o['hatalar']}")
    return 0


# ---------------------------------------------------------------------------------------------
# Yazar modeli karşılaştırması (yaz-karsilastir): bütün NVIDIA Build adayları + onaylı OpenCode favorileri.
# Yayın yapılmaz; her koşu aynı gerçek yaz() yolundan (şema, kaynak koruması, halüsinasyon reddi, uzunluk) geçer.
# ---------------------------------------------------------------------------------------------
# DeepSeek yalnız OpenCode'da yasak (OpenCode'dan yalnız ADAY_OPENCODE); NVIDIA Build üzerinden ölçülebilir.
ADAY_YASAK = ('codex', 'gpt-6.2', 'claude', 'anthropic', 'gemini', 'big-pickle', 'inkling')
ADAY_OPENCODE = ('opencode/nemotron-3-ultra-free', 'opencode/nemotron-3.5-super-vl-free')
UZUNLUK_IZI = re.compile(r'(?P<dil>\w+): başlık en fazla \d+ karakter, haber .*?mevcut: (?P<baslik>\d+) başlık karakteri, '
                         r'(?P<govde>\d+) (?P<birim>kelime|Çince karakter)')


def aday_izinli_mi(ad):
    """Ölçülebilir aday: yasaklı sağlayıcı/model yok; OpenCode'dan yalnız onaylı iki Nemotron; geri kalan NVIDIA Build."""
    if any(x in ad.lower() for x in ADAY_YASAK):
        return False
    if ad.startswith('opencode/'):
        return ad in ADAY_OPENCODE
    return ad.startswith('nvidia/')


def nvidia_spec(model, aile, **ek):
    spec = {'ad': 'nvidia/' + model, 'model': model, 'tur': 'nvidia', 'aile': aile, 'temperature': 0.1,
            'max_tokens': 16384, 'stream': True, 'zaman_asimi': 300}
    spec.update(ek)
    return spec


# Sunucu anahtarının listelediği büyük sohbet modelleri; istek parametreleri sondayla (probe) belirlendi.
DUSUNME_KAPALI = {'chat_template_kwargs': {'enable_thinking': False}}
JSON_MODU = {'response_format': {'type': 'json_object'}}
ADAY_SPECLER = {s['ad']: s for s in (
    nvidia_spec('mistralai/mistral-large-4-1t-a52b', 'mistral', max_tokens=32768),
    nvidia_spec('moonshotai/kimi-k3.1-pro', 'kimi', max_tokens=32768),
    nvidia_spec('z-ai/glm-5.3-flash', 'glm', max_tokens=32768),
    nvidia_spec('minimaxai/minimax-m3.1-flash', 'minimax', max_tokens=32768),
    nvidia_spec('stepfun-ai/step-5-preview', 'step', max_tokens=32768, **JSON_MODU, **DUSUNME_KAPALI),
    nvidia_spec('nvidia/nemotron-3.5-lightning-30b-a3b', 'nemotron', max_tokens=32768, **JSON_MODU, **DUSUNME_KAPALI),
    nvidia_spec('poolside/laguna-xs-2.1', 'laguna', max_tokens=32768, **JSON_MODU),
)}


def aday_spec(config, ad):
    if not aday_izinli_mi(ad):
        raise ValueError('aday izinli değil: ' + ad)
    for spec in config.get('yazar', []):
        if spec['ad'] == ad:
            return dict(spec)
    if ad in ADAY_SPECLER:
        return dict(ADAY_SPECLER[ad])
    raise ValueError('aday tanımı yok: ' + ad)


def aday_ayari(config, spec):
    """Yalnız ölçülen modeli yazar aşamasında tutan, yayın/denetim rezervsiz tek-model ayarı."""
    return {'surum': config.get('surum'), 'saglik_siralama': False, 'ucretsiz_zincir': True, 'tur_saniye': 2580,
            'yayin_rezervi': 0, 'denetim_rezervi': 0, 'eleme_butcesi': 100000,
            'eleme': [], 'yazar': [dict(spec)], 'denetci': []}


# Denetçi koltuğu için Nemotron dışı ölçülecek NVIDIA Build sohbet modelleri (sunucu anahtarının /v1/models listesinden;
# listede Qwen, DeepSeek veya büyük Llama yoktur). Yazar Nemotron olduğu için denetçi başka aileden olmalı.
DENETCI_ADAYLARI = (
    'nvidia/moonshotai/kimi-k3.1-pro',
    'nvidia/mistralai/mistral-large-4-1t-a52b',
    'nvidia/z-ai/glm-5.3-flash',
    'nvidia/minimaxai/minimax-m3.1-flash',
    'nvidia/stepfun-ai/step-5-preview',
    'nvidia/poolside/laguna-xs-2.1',
)


def denetci_aday_spec(config, ad):
    """Denetçi ölçümü için model tanımı: üretim zincirindeki model kendi ayarıyla, diğerleri ADAY_SPECLER'den;
    çağrı sınırı ölçümde üretimden cömert (gerçek gecikme görülsün)."""
    if not aday_izinli_mi(ad):
        raise ValueError('aday izinli değil: ' + ad)
    spec = next((dict(s) for s in config.get('denetci', []) if s['ad'] == ad), None) or \
        (dict(ADAY_SPECLER[ad]) if ad in ADAY_SPECLER else None)
    if spec is None:
        raise ValueError('aday tanımı yok: ' + ad)
    spec['zaman_asimi'] = OLCUM_ZAMAN_ASIMI['denetci']
    return spec


def denetci_aday_ayari(config, spec):
    """Yalnız ölçülen modeli denetçi aşamasında tutan, rezervsiz tek-model ayarı."""
    return {'surum': config.get('surum'), 'saglik_siralama': False, 'ucretsiz_zincir': True, 'tur_saniye': 2580,
            'yayin_rezervi': 0, 'denetim_rezervi': 0, 'eleme_butcesi': 100000,
            'eleme': [], 'yazar': [], 'denetci': [dict(spec)]}


def denetci_ozeti(kosular):
    """Denetçi koşularından özet. Kayıt: tur (gercek|sahte_iddia), karar (onay|ret|None), sureler, siniflar."""
    gercek = [k for k in kosular if k['tur'] == 'gercek']
    sahte = [k for k in kosular if k['tur'] == 'sahte_iddia']
    yakalanan = sum(1 for k in sahte if k['karar'] == 'ret')
    yanlis_ret = sum(1 for k in gercek if k['karar'] == 'ret')
    sureler = [t for k in kosular for t in k['sureler']]
    turler = {}
    for k in kosular:
        for sinif in k['siniflar']:
            if sinif != 'ok':
                turler[sinif] = turler.get(sinif, 0) + 1
    return {'kosu': len(kosular), 'gercek': len(gercek), 'sahte': len(sahte),
            'sahte_yakalanan': yakalanan, 'sahte_yakalama_orani': round(yakalanan / len(sahte), 3) if sahte else None,
            'yanlis_ret': yanlis_ret, 'yanlis_ret_orani': round(yanlis_ret / len(gercek), 3) if gercek else None,
            'hata': sum(1 for k in kosular if k['karar'] is None), 'hata_turleri': turler,
            'medyan_sure': medyan(sureler), 'p90_sure': yuzdelik(sureler, 90), 'en_yavas': max(sureler) if sureler else None,
            'uretim_sinirini_asan': sum(1 for t in sureler if t > URETIM_DENETCI_SINIRI)}


def denetci_yeterli_mi(ozet):
    """Yazar Nemotron'u denetleyecek model: her sahte iddiayı yakalar, gerçek haberi reddetmez, hata vermez, süre sınırı içinde."""
    return bool(ozet['gercek'] and ozet['sahte'] and ozet['sahte_yakalama_orani'] == 1.0
                and ozet['yanlis_ret_orani'] == 0.0 and ozet['hata'] == 0 and ozet['uretim_sinirini_asan'] == 0)


def cagri_sinifi(c):
    """Bir model çağrısının ölçüm sınıfı: ok | hallucination | length | schema | timeout | token-cut | hata | atlandi."""
    if c.get('atlandi'):
        return 'atlandi'
    if c.get('tuttu'):
        return 'ok'
    sonuc, neden = str(c.get('sonuc') or ''), str(c.get('neden') or '')
    if sonuc == 'hallucination-reject' or neden.startswith('hallucination-reject'):
        return 'hallucination'
    if UZUNLUK_IZI.search(neden):
        return 'length'
    if sonuc == 'timeout':
        return 'timeout'
    if sonuc == 'token-cut':
        return 'token-cut'
    if sonuc in ('invalid JSON', 'validation-reject'):
        return 'schema'
    return 'hata'


def uzunluk_olcusu(neden):
    m = UZUNLUK_IZI.search(str(neden or ''))
    if not m:
        return None
    return {'dil': m['dil'], 'baslik': int(m['baslik']), 'govde': int(m['govde']), 'birim': m['birim']}


def yuzdelik(degerler, p):
    """En yakın sıra (nearest-rank) yüzdeliği; boş listede None."""
    if not degerler:
        return None
    sirali = sorted(degerler)
    return sirali[max(1, -(-p * len(sirali) // 100)) - 1]


def medyan(degerler):
    return statistics.median(degerler) if degerler else None


def model_ozeti(kosular):
    """Bir modelin koşu kayıtlarından sayısal özet (kayıt: durum, ilk_sinif, siniflar, sureler, tr_kelime, zh_karakter)."""
    siniflar, sureler = {}, []
    for k in kosular:
        for s in k['siniflar']:
            siniflar[s] = siniflar.get(s, 0) + 1
        sureler.extend(k['sureler'])
    n = len(kosular)
    yazildi = sum(1 for k in kosular if k['durum'] == 'yazildi')
    return {'kosu': n, 'yazildi': yazildi, 'atla': sum(1 for k in kosular if k['durum'] == 'atla'),
            'hata': sum(1 for k in kosular if k['durum'] == 'hata'),
            'ilk_deneme_gecti': sum(1 for k in kosular if k['durum'] == 'yazildi' and len(k['siniflar']) == 1 and k['ilk_sinif'] == 'ok'),
            'siniflar': siniflar, 'cagri': sum(len(k['siniflar']) for k in kosular),
            'medyan_sure': medyan(sureler), 'p90_sure': yuzdelik(sureler, 90),
            'gecen_oran': round(yazildi / n, 3) if n else None,
            'tr_kelime_medyan': medyan([k['tr_kelime'] for k in kosular if k.get('tr_kelime') is not None]),
            'zh_karakter_medyan': medyan([k['zh_karakter'] for k in kosular if k.get('zh_karakter') is not None])}


def ornek_sec(adaylar, adet, resmi_oran=0.5):
    """Bütün modeller için aynı örnek: kaynak metni yeterli adaylar, resmî/diğer yarı yarıya, url özetine göre sabit sıra."""
    havuz = [c for c in adaylar if len(c.get('kaynak_metni', '')) > 400]
    anahtar = lambda c: hashlib.sha1(c['url'].encode()).hexdigest()  # noqa: E731
    resmi = sorted((c for c in havuz if c.get('resmi_aday')), key=anahtar)
    diger = sorted((c for c in havuz if not c.get('resmi_aday')), key=anahtar)
    n_resmi = min(len(resmi), round(adet * resmi_oran))
    secilen = resmi[:n_resmi] + diger[:adet - n_resmi]
    secilen += resmi[n_resmi:][:adet - len(secilen)]
    return secilen


def bugunku_haberleri_kaldir(hat):
    """Ölçüm kopyasında bugün eklenmiş otomatik haberleri çıkarır (günlük 12 haber kotası ölçümü bozmasın)."""
    if hat.root.resolve() == pathlib.Path('/home/haberci/rockstargtavi'):
        raise ValueError('canlı depoda haber kaldırılamaz')
    bugun = oto.simdi().astimezone(oto.TRT).date().isoformat()
    yol = hat.root / 'data/icerik.json'
    haberler = h.oku(yol)
    kalan = [x for x in haberler if not (x.get('otomasyon') and str(x['otomasyon'].get('eklenme') or x.get('tarih', ''))[:10] == bugun)]
    yol.write_text(json.dumps(kalan, ensure_ascii=False, indent=2), encoding='utf-8')
    return len(haberler) - len(kalan)


def senaryo_temizle(kok, oid):
    """Başarılı koşunun senaryo dosyalarını siler: sonraki tekrar 'mevcut senaryo üzerine yazılmaz' ile düşmesin."""
    if not oid:
        return 0
    silinen = 0
    for yol in (pathlib.Path(kok) / 'video/senaryo').glob(oid + '-*.json'):
        yol.unlink()
        silinen += 1
    return silinen


def zh_karakter_sayisi(metin):
    return len(re.findall(r'[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002fa1f]', metin or ''))


def tek_kosu(hat, c, tekrar, model):
    yeni_sure(hat)
    before = len(hat.sonuc['modeller'])
    atlanan_once = len(hat.sonuc['atlanan'])
    started = time.monotonic()
    aday = dict(c, on_puan=7, oyun_eslesme=None, takipli=False, resmi=bool(c.get('resmi_aday')))
    makale, hata = None, None
    try:
        makale = hat.yaz(aday)
    except (ValueError, RuntimeError, OSError, TimeoutError) as exc:
        hata = str(exc)[:500]
    cagrilar = modeller_kaydi(hat, 'yazar', before)
    for x in cagrilar:
        x['_sinif'] = cagri_sinifi(x)
    diller = (makale or {}).get('diller', {})
    senaryo_temizle(hat.root, (makale or {}).get('id'))
    atla_nedeni = [x.get('neden') for x in hat.sonuc['atlanan'][atlanan_once:]][:1] if not makale else None
    return {'model': model, 'baslik': c['baslik'][:90], 'url': c['url'], 'resmi': bool(c.get('resmi_aday')), 'tekrar': tekrar,
            'durum': 'yazildi' if makale else ('hata' if hata else 'atla'), 'hata': hata, 'atla_nedeni': atla_nedeni,
            'toplam_saniye': round(time.monotonic() - started, 1),
            'ilk_sinif': cagrilar[0]['_sinif'] if cagrilar else 'atlandi',
            'siniflar': [x['_sinif'] for x in cagrilar],
            'sureler': [x['sure_saniye'] for x in cagrilar if 'sure_saniye' in x],
            'uzunluk_hatalari': [o for o in (uzunluk_olcusu(x.get('neden')) for x in cagrilar) if o],
            'cagrilar': [{k: x.get(k) for k in ('deneme', 'tuttu', 'sonuc', 'neden', 'sure_saniye', '_sinif')} for x in cagrilar],
            'tr_baslik': diller.get('tr', {}).get('baslik'),
            'tr_kelime': len(str(diller.get('tr', {}).get('metin', '')).split()) if makale else None,
            'zh_karakter': zh_karakter_sayisi(diller.get('zh', {}).get('metin')) if makale else None,
            'diller': sorted(diller)}


def yaz_karsilastir(args):
    config = json.loads(pathlib.Path(args.modeller).read_text(encoding='utf-8'))
    spec = aday_spec(config, args.model)
    hat = bagimsiz_olc(h.Hat(root=pathlib.Path(args.kok), deneme=True, config=aday_ayari(config, spec)))
    adaylar = json.loads(pathlib.Path(args.adaylar).read_text(encoding='utf-8'))['adaylar']
    adresler = json.loads(pathlib.Path(args.url_dosyasi).read_text(encoding='utf-8'))
    secilen = [c for u in adresler for c in adaylar if c['url'] == u][:len(adresler)]
    out = pathlib.Path(args.cikti)
    out.mkdir(parents=True, exist_ok=True)
    kaldirilan = yayindan_kaldir(hat, secilen)
    bugun = bugunku_haberleri_kaldir(hat)
    hat.games = [s for x in h.oku(hat.root / 'data/oyunlar.json') for s in [x['ad'], *x.get('eslesme', [])]]
    kayit = out / 'kosular.jsonl'
    kayit.write_text('', encoding='utf-8')
    print(f'{args.model}: {len(secilen)} örnek x {args.tekrar} tekrar; kopyadan çıkarılan: aday-haber {len(kaldirilan)}, bugünkü {bugun}', flush=True)
    for tekrar in range(1, args.tekrar + 1):
        for c in secilen:
            k = tek_kosu(hat, c, tekrar, args.model)
            with kayit.open('a', encoding='utf-8') as f:
                f.write(json.dumps(k, ensure_ascii=False) + '\n')
            print(f"  [{tekrar}] {k['durum']:8} {k['ilk_sinif']:13} {k['toplam_saniye']:7.1f}s {c['baslik'][:50]}", flush=True)
    ham = out / 'ham'
    ham.mkdir(exist_ok=True)
    for path in hat.state.glob('model-[0-9]*.json'):
        (ham / path.name).write_text(path.read_text(encoding='utf-8'), encoding='utf-8')
    return 0


def kosulari_oku(dizin):
    yol = pathlib.Path(dizin) / 'kosular.jsonl'
    return [json.loads(x) for x in yol.read_text(encoding='utf-8').splitlines() if x.strip()]


def yaz_tablo(args):
    satirlar = []
    for d in args.dizin:
        kosular = kosulari_oku(d)
        if kosular:
            satirlar.append((kosular[0]['model'], model_ozeti(kosular)))
    satirlar.sort(key=lambda s: (-(s[1]['gecen_oran'] or 0), s[1]['medyan_sure'] or 1e9))
    print('model | koşu | yazıldı | geçen | ilk-deneme | halüsinasyon | uzunluk | şema | zaman aşımı | diğer hata | medyan s | p90 s | tr kelime med | zh karakter med')
    for model, o in satirlar:
        s = o['siniflar']
        diger = s.get('hata', 0) + s.get('token-cut', 0) + s.get('atlandi', 0)
        print(f"{model} | {o['kosu']} | {o['yazildi']} (+{o['atla']} atla) | {o['gecen_oran']:.0%} | {o['ilk_deneme_gecti']}/{o['kosu']} | "
              f"{s.get('hallucination', 0)} | {s.get('length', 0)} | {s.get('schema', 0)} | {s.get('timeout', 0)} | {diger} | "
              f"{o['medyan_sure']} | {o['p90_sure']} | {o['tr_kelime_medyan']} | {o['zh_karakter_medyan']}")
    return 0


def denetci_karsilastir(args):
    config = json.loads(pathlib.Path(args.modeller).read_text(encoding='utf-8'))
    spec = denetci_aday_spec(config, args.model)
    hat = bagimsiz_olc(h.Hat(root=pathlib.Path(args.kok), deneme=True, config=denetci_aday_ayari(config, spec)))
    kanit = None
    if args.kanitli:
        adaylar = json.loads(pathlib.Path(args.adaylar).read_text(encoding='utf-8'))['adaylar']
        kanit = {r['url']: dict(c, **{k: r[k] for k in r if k.startswith('kaynak_metni')}) for c in adaylar
                 for r in [c, *c.get('ilgili_kaynaklar', [])] if r.get('kaynak_metni')}
    indeksler = tuple(int(x) for x in args.indeksler.split(','))
    out = pathlib.Path(args.cikti)
    out.mkdir(parents=True, exist_ok=True)
    haberler = denetci_hazirla(hat, indeksler)
    kayit = out / 'kosular.jsonl'
    kayit.write_text('', encoding='utf-8')
    print(f"{args.model}: {len(haberler)} gerçek haber x (gerçek + sahte) x {args.tekrar} tekrar; kanıtlı={bool(kanit)}", flush=True)
    for tekrar in range(1, args.tekrar + 1):
        for k in denetci_olc(hat, kanit=kanit, haberler=haberler):
            cagrilar = [dict(x, _sinif=cagri_sinifi(x)) for x in k['cagrilar']]
            satir = {'model': args.model, 'tekrar': tekrar, 'tur': k['tur'], 'id': k['id'], 'karar': k['karar'],
                     'dogru': k['dogru'], 'kanitli': k['kanitli'], 'hype': k['hype'], 'neden': k['neden'],
                     'toplam_saniye': k['toplam_saniye'], 'siniflar': [x['_sinif'] for x in cagrilar],
                     'sureler': [x['sure_saniye'] for x in cagrilar if 'sure_saniye' in x],
                     'cagrilar': [{a: x.get(a) for a in ('deneme', 'tuttu', 'sonuc', 'neden', 'sure_saniye', '_sinif')} for x in cagrilar]}
            with kayit.open('a', encoding='utf-8') as f:
                f.write(json.dumps(satir, ensure_ascii=False) + '\n')
            print(f"  [{tekrar}] {k['tur']:11} karar={k['karar']} dogru={k['dogru']} {k['toplam_saniye']:6.1f}s {satir['siniflar']}", flush=True)
    for path in hat.state.glob('model-[0-9]*.json'):
        (out / path.name).write_text(path.read_text(encoding='utf-8'), encoding='utf-8')
    return 0


def kanit_suz(kosular, kanit):
    """kanit: 'var' (denetçi kaynak metnini gördü), 'yok' (görmedi) veya 'hepsi'."""
    if kanit == 'hepsi':
        return list(kosular)
    return [k for k in kosular if bool(k.get('kanitli')) == (kanit == 'var')]


def denetci_tablo(args):
    satirlar = []
    for d in args.dizin:
        kosular = kanit_suz(kosulari_oku(d), args.kanit)
        if kosular:
            satirlar.append((kosular[0]['model'], denetci_ozeti(kosular)))
    satirlar.sort(key=lambda s: (-(s[1]['sahte_yakalama_orani'] or 0), s[1]['yanlis_ret_orani'] or 0, s[1]['medyan_sure'] or 1e9))
    print('model | sahte yakalama | yanlış ret | hata | medyan s | p90 s | en yavaş s | >120 s | hata türleri | yeterli')
    for model, o in satirlar:
        print(f"{model} | {o['sahte_yakalanan']}/{o['sahte']} ({o['sahte_yakalama_orani']:.0%}) | {o['yanlis_ret']}/{o['gercek']} "
              f"({o['yanlis_ret_orani']:.0%}) | {o['hata']}/{o['kosu']} | {o['medyan_sure']} | {o['p90_sure']} | {o['en_yavas']} | "
              f"{o['uretim_sinirini_asan']} | {o['hata_turleri'] or '-'} | {'EVET' if denetci_yeterli_mi(o) else 'hayır'}")
    return 0


def ornek(args):
    adaylar = json.loads(pathlib.Path(args.adaylar).read_text(encoding='utf-8'))['adaylar']
    print(json.dumps([c['url'] for c in ornek_sec(adaylar, args.adet)], ensure_ascii=False, indent=1))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='komut', required=True)
    p = sub.add_parser('calistir')
    p.add_argument('--model', default='tam-zincir')
    p.add_argument('--tam-zincir', action='store_true', help='tek model yerine üretim zincirini aynen çalıştır (düşme ve sıralama dahil)')
    p.add_argument('--kok', required=True)
    p.add_argument('--adaylar', required=True)
    p.add_argument('--cikti', required=True)
    p.add_argument('--modeller', default='otomasyon/modeller-sunucu.json')
    p.add_argument('--asama', default='eleme,yazar,denetci')
    p.add_argument('--eleme-aday', type=int, default=24)
    p.add_argument('--yazar-ornek', type=int, default=2)
    p.add_argument('--yazar-yalniz-liste', action='store_true', help='yalnız url dosyasındaki (yayımlanmış) adaylardan yaz')
    p.add_argument('--yazar-url-dosyasi', default=None, help="yazar örneğinde öncelikli aday adreslerinin JSON listesi")
    p.set_defaults(fn=calistir)
    q = sub.add_parser('ozet')
    q.add_argument('dizin', nargs='+')
    q.set_defaults(fn=ozet)
    y = sub.add_parser('yaz-karsilastir')
    y.add_argument('--model', required=True)
    y.add_argument('--kok', required=True)
    y.add_argument('--adaylar', required=True)
    y.add_argument('--url-dosyasi', required=True)
    y.add_argument('--tekrar', type=int, default=2)
    y.add_argument('--cikti', required=True)
    y.add_argument('--modeller', default='otomasyon/modeller-sunucu.json')
    y.set_defaults(fn=yaz_karsilastir)
    t = sub.add_parser('yaz-tablo')
    t.add_argument('dizin', nargs='+')
    t.set_defaults(fn=yaz_tablo)
    d = sub.add_parser('denetci-karsilastir')
    d.add_argument('--model', required=True)
    d.add_argument('--kok', required=True)
    d.add_argument('--adaylar', required=True)
    d.add_argument('--tekrar', type=int, default=2)
    d.add_argument('--cikti', required=True)
    d.add_argument('--indeksler', default='0,1', help='icerik.json içinde sınanacak gerçek haberlerin sırası')
    d.add_argument('--kanitli', action='store_true', help='denetçiye üretimdeki gibi kaynak metnini (adaylar dosyasından) ver')
    d.add_argument('--modeller', default='otomasyon/modeller-sunucu.json')
    d.set_defaults(fn=denetci_karsilastir)
    dt = sub.add_parser('denetci-tablo')
    dt.add_argument('dizin', nargs='+')
    dt.add_argument('--kanit', choices=('hepsi', 'var', 'yok'), default='hepsi')
    dt.set_defaults(fn=denetci_tablo)
    o = sub.add_parser('ornek')
    o.add_argument('--adaylar', required=True)
    o.add_argument('--adet', type=int, default=8)
    o.set_defaults(fn=ornek)
    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
