"""Haber hattı model ölçümü: yalnız Cio'nun onayladığı beş model, gerçek eleme/yazar/denetçi girdileriyle.

Kullanım (sunucuda, haberci kullanıcısıyla, depo kopyasında; canlı depo ve hafıza değişmez):
  python3 tools/haber_model_olc.py calistir --model AD --kok KOPYA --adaylar adaylar.json --cikti DIZIN
  python3 tools/haber_model_olc.py ozet DIZIN [DIZIN ...]

Zincirdeki gerçek kod yolu kullanılır (Hat.ele / Hat.yaz / Hat.denetle): şema, kaynak koruması,
halüsinasyon reddi ve JSON onarımı üretimle aynıdır. Onaylı listede olmayan model hiç çağrılmaz.
"""
import argparse
import copy
import json
import pathlib
import statistics
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import haber_hatti as h  # noqa: E402
import haber_oto as oto  # noqa: E402

ONAYLI_MODELLER = (
    'nvidia/nvidia/nemotron-3-ultra-550b-a55b',
    'nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b',
    'nvidia/stepfun-ai/step-5-preview',
    'opencode/deepseek-v4.1-flash-free',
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


def denetci_olc(hat):
    articles = h.oku(hat.root / 'data/icerik.json')
    sonuc = []
    for oid_index in (0, 1):
        makale = copy.deepcopy(articles[oid_index])
        for etiket, haber, beklenen in (('gercek', makale, 'onay'), ('sahte_iddia', sahte_haber(makale), 'ret')):
            yeni_sure(hat)
            before = len(hat.sonuc['modeller'])
            started = time.monotonic()
            # Önceki yazar çağrısının ailesi/sağlayıcısı denetçi süzgecini daraltmasın (ölçülen model her rolde denenir).
            hat.haber_yazar_aile, hat.haber_yazar_ad = {}, {}
            hat.yazar_aile = hat.yazar_saglayici = hat.yazar_ad = None
            kabul = hat.denetle([haber])
            try:
                karar = h.oku(hat.state / 'denetim.json')
            except (OSError, ValueError):
                karar = None
            karar = karar[0] if karar else None
            sonuc.append({'id': haber['id'], 'tur': etiket, 'beklenen': beklenen,
                          'karar': karar['karar'] if karar else None, 'hype': karar['hype'] if karar else None,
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
    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
