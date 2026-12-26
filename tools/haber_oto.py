#!/usr/bin/env python3
"""Saatlik haber akışı: 10 kaynaktan aday toplar, yayın paketini doğrular, tekrarları eler.

Metni araştırıp yazan zamanlanmış ajandır; RSS metni otomatik haber diye kopyalanmaz.
Kullanım ve yayın sözleşmesi: otomasyon/SAATLIK-HABER.md.
"""
from __future__ import annotations

import argparse
import concurrent.futures
from contextlib import closing
import html
import http.client
import ipaddress
import json
import pathlib
import re
import socket
import sqlite3
import subprocess
import sys
import unicodedata
import threading
import time
import urllib.parse
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / 'otomasyon/kaynaklar.json').read_text(encoding='utf-8'))
from diller import DILLER, SENARYO_DILLERI, KAYIT
TRT = timezone(timedelta(hours=3))
UA = 'Mozilla/5.0 (compatible; CTRLAGAME-News/1.0; +https://ctrl-agame.com/hakkinda.html)'
SENARYO = ROOT / 'video/senaryo'
AYARLAR = ROOT / 'sosyal/ayarlar.json'
HABER_TURLERI = ('haber', 'guncelleme', 'cikis', 'ucretsiz', 'indirim')


def simdi():
    return datetime.now(timezone.utc)


def norm(value):
    value = str(value).lower().replace('ı', 'i')
    return re.sub(r'[^a-z0-9]+', ' ', unicodedata.normalize('NFD', value).encode('ascii', 'ignore').decode()).strip()


def oyun_eslesir(baslik, anahtar):
    return f' {anahtar} ' in f' {norm(baslik)} '


def kanonik(url):
    p = urllib.parse.urlsplit(url)
    query = urllib.parse.urlencode(sorted((k, v) for k, v in urllib.parse.parse_qsl(p.query)
                                         if not k.lower().startswith('utm_') and k.lower() not in ('fbclid', 'gclid', 'ref')))
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip('/'), query, ''))


def https(url):
    try:
        p = urllib.parse.urlsplit(url)
        return p.scheme == 'https' and bool(p.hostname) and not p.username and not p.password and p.port in (None, 443)
    except (TypeError, ValueError):
        return False


def resmi(url):
    if not https(url):
        return False
    p = urllib.parse.urlsplit(url)
    if p.path.rstrip('/') in ('', '/news', '/en-US/news', '/feed', '/en-us', '/us/whatsnew'):
        return False
    # Steam'in haricî basın akışı, kullanıcı incelemeleri ve forum yazıları resmî duyuru sayılmaz.
    if '/externalpost/' in p.path or '/discussions/' in p.path or '/appreviews/' in p.path or '/news/group/' in p.path:
        return False
    if p.hostname == 'steamcommunity.com' and not re.match(r'^/(?:games|ogg)/[^/]+/announcements/detail/', p.path):
        return False
    return any(p.hostname == host or p.hostname.endswith('.' + host) for host in CONFIG['resmi_alanlar'])


def tarih(value):
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except ValueError:
            return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def aday_tarihi(item):
    published = tarih(item.get('tarih'))
    if published:
        return published
    match = re.match(r'^(\d{2})/(\d{2})/(\d{2})\b', item.get('baslik', ''))
    if match:
        try:
            month, day, year = map(int, match.groups())
            return datetime(2000 + year, month, day, tzinfo=timezone.utc)
        except ValueError:
            pass
    match = re.search(r'/(20\d{2})/(\d{2})/(\d{2})/', item.get('url', ''))
    if match:
        try:
            return datetime(*map(int, match.groups()), tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def tarih_suz(items, now):
    kept = []
    for item in items:
        dt = aday_tarihi(item)
        if dt and not now - timedelta(hours=CONFIG['sinirlar']['son_saat']) <= dt <= now + timedelta(minutes=5):
            continue
        kept.append(dict(item, tarih=dt.isoformat() if dt else None))
    return kept


def getir(url, timeout=25):
    if not https(url):
        raise ValueError('yalnız HTTPS kaynak okunur')
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/xml,text/html,application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            if not https(response.geturl()):
                raise ValueError('HTTPS dışı yönlendirme')
            if timeout == 10 and urllib.parse.urlsplit(response.geturl()).hostname != urllib.parse.urlsplit(url).hostname:
                raise ValueError('sayfa yedeği başka alan adına yönlendirildi')
            raw = response.read(2_500_001)
            if len(raw) > 2_500_000:
                raise ValueError('kaynak 2.5 MB sınırını aşıyor')
            return raw
    except http.client.HTTPException as error:
        # Yarıda kesilen yanıt OSError değildir; çağıranlar kaynağı gerekçesiyle atlayabilsin.
        raise OSError(f'bağlantı yarıda kesildi: {error!r}') from error


class MetinOku(HTMLParser):
    """Etiket/script yerine metin; sayfa yedeğinde yalnız article/main gövdesi."""
    def __init__(self, ana_metin=False):
        super().__init__(convert_charrefs=True)
        self.ana_metin = ana_metin
        self.stack, self.parts = [], []
        self.containers = []
        self.blocked = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        tag = tag.rsplit(':', 1)[-1]
        attrs = dict(attrs)
        marker = attrs.get('class', '') + ' ' + attrs.get('id', '')
        if re.search(r'(?:^|[\s_-])(?:menu|navigation|related|recommendations|trending|comments?|post-card)(?:[\s_-]|$)', marker):
            self.blocked.append(len(self.stack) + 1)
        rank = (3 if re.search(r'\b(entry-content|art-body|article-body|post-content|single__content|bodycontent|announcement_body)\b', marker)
                else 2 if tag == 'article' else 1 if tag == 'main' else 0)
        if self.ana_metin and rank and not self.blocked:
            self.containers.append({'depth': len(self.stack) + 1, 'rank': rank, 'parts': [], 'closed': False})
        # Steam sayfası sunucuda gövdeyi yapılandırılmış duyuru verisinde taşır.
        if self.ana_metin and attrs.get('data-partnereventstore'):
            try:
                events = json.loads(attrs['data-partnereventstore'])
                gid = (attrs.get('data-partnereventadjacents') or '')
                adjacent = json.loads(gid) if gid else []
                wanted = adjacent[0]['announcementGID'] if adjacent else None
                for event in events if isinstance(events, list) else []:
                    if not isinstance(event, dict):
                        continue
                    body = event.get('announcement_body', {})
                    if (isinstance(body, dict) and wanted and str(body.get('gid')) == str(wanted)
                            and isinstance(body.get('body'), str)):
                        self.containers.append({'depth': 0, 'rank': 4, 'parts': [body.get('body', '')], 'closed': True})
                        break
            except (ValueError, TypeError, KeyError, IndexError):
                pass
        # Yalnız haber gövdesindeki bağlantılar: menü, kenar ve alt bilgi bağlantıları sayılmaz.
        if (tag == 'a' and attrs.get('href') and not self.blocked
                and not any(t in self.stack for t in ('nav', 'footer', 'header', 'aside'))
                and (not self.ana_metin or any(not c['closed'] for c in self.containers))):
            self.links.append(attrs['href'])
        if tag not in ('br', 'hr', 'img', 'meta', 'link', 'input', 'source', 'wbr', 'embed', 'area', 'base', 'col', 'param', 'track'):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        tag = tag.rsplit(':', 1)[-1]
        if tag in self.stack:
            self.stack = self.stack[:len(self.stack) - 1 - self.stack[::-1].index(tag)]
            self.blocked = [d for d in self.blocked if d <= len(self.stack)]
            for c in self.containers:
                if c['depth'] > len(self.stack):
                    c['closed'] = True

    def handle_data(self, data):
        if self.blocked or any(t in self.stack for t in ('script', 'style', 'noscript', 'svg', 'nav', 'footer', 'header', 'aside', 'form')):
            return
        if not self.ana_metin or any(t in self.stack for t in ('article', 'main')):
            self.parts.append(data)
        for c in self.containers:
            if not c['closed']:
                c['parts'].append(data)


def duz_metin(value, ana_metin=False):
    parser = MetinOku(ana_metin)
    parser.feed(str(value))
    parts = parser.parts
    if ana_metin:
        # Özel gövde boşsa daha geniş main içindeki öneri/menü kartlarına dönme.
        rank = max((c['rank'] for c in parser.containers), default=0)
        parts = next((c['parts'] for c in parser.containers if c['rank'] == rank), [])
    # Steam JSON bazen HTML yerine BBCode taşır.
    text = re.sub(r'\[/?(?:/?\w+)(?:=[^\]]*)?\]', ' ', ' '.join(parts))
    return re.sub(r'\s+', ' ', text).strip()[:6000]


def resmi_baglantilar(value, base, ana_metin=True):
    """Haber gövdesinden dışarı giden izinli resmî sayfa bağlantıları (modelsiz, sıralı, en çok 3)."""
    parser = MetinOku(ana_metin)
    try:
        parser.feed(str(value))
        links = [urllib.parse.urljoin(base, link.strip()) for link in parser.links]
    except ValueError:
        return []
    return list(dict.fromkeys(u for u in links if resmi(u)))[:3]


def izinli_kaynak(url):
    """Araştırmada indirilebilecek adres: yalnız https ve resmî alan."""
    try:
        return https(url) and resmi(url)
    except ValueError:
        return False


def _genel_adres(url):
    # Bağlanılan adres ayrıca sabitlenmez: adlar resmî alan listesindendir, DNS rebinding o DNS'i ele geçirmeyi ister.
    adresler = socket.getaddrinfo(urllib.parse.urlsplit(url).hostname, 443, proto=socket.IPPROTO_TCP)
    if not adresler or not all(ipaddress.ip_address(a[4][0].split('%')[0]).is_global for a in adresler):
        raise ValueError('özel veya yerel ağ adresi okunmaz')


class IzinliYonlendirme(urllib.request.HTTPRedirectHandler):
    """Her yönlendirme izlenmeden ÖNCE aynı izin kurallarından geçer."""
    def __init__(self, izinli):
        self.izinli = izinli

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.izinli(newurl):
            raise ValueError('izinli olmayan adrese yönlendirme')
        _genel_adres(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def getir_guvenli(url, izinli=izinli_kaynak, timeout=10, toplam=15):
    """(son adres, gövde). Adres indirmeden önce, her yönlendirmede ve sonuçta yeniden denetlenir.

    `toplam` mutlak süredir: soket zaman aşımı damla damla gelen başlık veya gövdeyi kesmez."""
    if not izinli(url):
        raise ValueError('izinli olmayan adres')
    bitis = time.monotonic() + toplam
    sonuc = []

    def indir():
        try:
            _genel_adres(url)
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'text/html'})
            with urllib.request.build_opener(IzinliYonlendirme(izinli)).open(req, timeout=min(timeout, toplam)) as response:
                son = response.geturl()
                if not izinli(son):
                    raise ValueError('izinli olmayan adrese yönlendirme')
                raw = bytearray()
                while len(raw) <= 2_500_000 and time.monotonic() < bitis:
                    parca = response.read1(65536)
                    if not parca:
                        sonuc.append((son, bytes(raw)))
                        return
                    raw += parca
                if len(raw) > 2_500_000:
                    raise ValueError('kaynak 2.5 MB sınırını aşıyor')
        except http.client.HTTPException as error:
            sonuc.append(OSError(f'bağlantı yarıda kesildi: {error!r}'))
        except (OSError, ValueError) as error:
            sonuc.append(error)

    is_parcacigi = threading.Thread(target=indir, daemon=True)
    is_parcacigi.start()
    is_parcacigi.join(toplam)
    if not sonuc:
        raise TimeoutError(f'indirme {toplam:.0f} sn mutlak süreyi aştı')
    if isinstance(sonuc[0], Exception):
        raise sonuc[0]
    return sonuc[0]


def kaynak_metni(value, alan, url, now):
    text = duz_metin(value)
    return {'kaynak_metni': text, 'kaynak_metni_alani': alan if text else '',
            'kaynak_metni_url': url, 'kaynak_metni_zamani': now.isoformat() if text else None,
            'kaynak_metni_durumu': 'ok' if len(text) >= 400 else 'kisa' if text else 'yok'}


def kaynak_tamamla(candidate, now=None):
    """Yalnız yazıma gelen adaya kısa sayfa yedeği; bütçeyi çağıran hat tutar."""
    if len(candidate.get('kaynak_metni', '')) >= 400:
        return
    now = now or simdi()
    try:
        sayfa = getir(candidate['url'], timeout=10).decode('utf-8', 'replace')
        baglantilar = resmi_baglantilar(sayfa, candidate['url'])
        if baglantilar:
            candidate['resmi_baglantilar'] = baglantilar
        text = duz_metin(sayfa, ana_metin=True)
        if not text:
            candidate['kaynak_metni_durumu'] = 'govde_yok'
            candidate['kaynak_metni_hatasi'] = 'ana içerik gövdesi bulunamadı'
            return
        candidate.update(kaynak_metni(text, 'sayfa:ana_metin', candidate['url'], now))
    except (OSError, ValueError) as exc:
        candidate.setdefault('kaynak_metni', '')
        candidate['kaynak_metni_durumu'] = 'indirilemedi'
        candidate['kaynak_metni_hatasi'] = str(exc)[:250]


def kaynak_okunmus(auto, incoming, now):
    """Teyit yolundaki bütün URL'ler için bu tur taşınmış güncel metin kanıtı."""
    claim = auto.get('tek_kaynak')
    required = (auto.get('capraz_kaynaklar', []) if auto.get('teyit_turu') == 'birincil'
                else [claim.get('url', '') if isinstance(claim, dict) else ''] if auto.get('teyit_turu') == 'tek_kaynak'
                else [auto.get('resmi_url', '')])
    valid = set()
    for item in auto.get('kaynak_metinleri', []):
        if not isinstance(item, dict):
            continue
        fetched = tarih(item.get('kaynak_metni_zamani'))
        url = item.get('url', '')
        origin = item.get('kaynak_metni_url', '')
        # Bir akış başka bir alan adına ait haber için resmî kanıt üretemez.
        source = next((s for s in CONFIG['kaynaklar'] if origin in (s.get('rss'), s.get('api'))), None)
        allowed_origin = kanonik(origin) == kanonik(url) or (source and
            (urllib.parse.urlsplit(source['url']).hostname.removeprefix('www.') ==
             (urllib.parse.urlsplit(url).hostname or '').removeprefix('www.') or
             source.get('bicim') == 'steam' and urllib.parse.urlsplit(url).hostname == 'steamcommunity.com' and resmi(url)))
        if (https(url) and https(origin) and allowed_origin and kanonik(url) in incoming and item.get('kaynak_metni')
                and item.get('kaynak_metni_alani') and fetched and timedelta(0) <= now - fetched <= timedelta(hours=2)):
            valid.add(kanonik(url))
    return bool(required) and all(kanonik(url) in valid for url in required)


def steam_adresi(gid):
    # ISteamNews gid duyuru kimliği değildir; resmî yönlendirici gerçek adresi verir.
    url = f'https://steamstore-a.akamaihd.net/news/externalpost/steam_community_announcements/{gid}'
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=15) as response:
        final = response.geturl()
        if not resmi(final) or urllib.parse.urlsplit(final).hostname != 'steamcommunity.com':
            raise ValueError('Steam yönlendirmesi resmî duyuru detayına ulaşmadı')
        return final


def rss_oku(raw, source, now):
    if b'<!ENTITY' in raw or b'<!DOCTYPE' in raw:
        raise ValueError('DTD/entity içeren akış kabul edilmez')
    root = ET.fromstring(raw)
    if root.tag.split('}')[-1] not in ('rss', 'feed', 'RDF'):
        raise ValueError('RSS/Atom/RDF yerine başka içerik döndü')
    out = []
    for item in root.iter():
        if item.tag.split('}')[-1] not in ('item', 'entry'):
            continue
        fields = {x.tag.split('}')[-1]: x for x in item}
        def val(key):
            return fields[key].text or '' if key in fields else ''
        title = html.unescape(val('title')).strip()
        links = [x for x in item if x.tag.split('}')[-1] == 'link']
        url = next((x.get('href') or x.text or '' for x in links if x.get('rel', 'alternate') == 'alternate'), '').strip()
        published = tarih(val('pubDate') or val('published') or val('date') or val('updated'))
        if not title or not https(url):
            continue
        bodies, baglantilar = [], []
        for field in ('encoded', 'content', 'description', 'summary'):
            if field in fields:
                element = fields[field]
                raw_body = (element.text or '') + ''.join(ET.tostring(child, encoding='unicode') for child in element)
                bodies.append((duz_metin(raw_body), 'content:encoded' if field == 'encoded' else field))
                baglantilar += resmi_baglantilar(raw_body, url, ana_metin=False)
        body, field = next((x for x in bodies if x[1] == 'content:encoded' and x[0]),
                           max(bodies, key=lambda x: len(x[0]), default=('', '')))
        out.append({'kaynak': source['id'], 'ad': source['ad'], 'baslik': title,
                    'url': url, 'tarih': published.isoformat() if published else None,
                    'resmi_aday': resmi(url), **kaynak_metni(body, field, source.get('rss', ''), now)})
        baglantilar = list(dict.fromkeys(u for u in baglantilar if kanonik(u) != kanonik(url)))[:3]
        if baglantilar and not resmi(url):
            out[-1]['resmi_baglantilar'] = baglantilar
    return out


class LinkOku(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.current, self.text = [], None, []

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            self.current, self.text = dict(attrs).get('href'), []

    def handle_data(self, data):
        if self.current:
            self.text.append(data)

    def handle_endtag(self, tag):
        if tag == 'a' and self.current:
            self.links.append((self.current, ' '.join(self.text)))
            self.current = None


def _kaynak_tara(source, now):
    try:
        if source.get('rss'):
            items = rss_oku(getir(source['rss']), source, now)
            return {'id': source['id'], 'durum': 'ok', 'adet': len(items), 'web_gerekli': not bool(items)}, items
        if source.get('api'):
            data = json.loads(getir(source['api']))
            items = []
            if source.get('bicim') == 'steam':
                for item in data['appnews']['newsitems']:
                    if item.get('feedname') != 'steam_community_announcements':
                        continue
                    gid = str(item['gid'])
                    if not gid.isdigit():
                        continue
                    items.append({'kaynak': source['id'], 'ad': source['ad'], 'baslik': item['title'],
                                  'url': f'https://steamstore-a.akamaihd.net/news/externalpost/steam_community_announcements/{gid}', 'steam_gid': gid,
                                  'tarih': datetime.fromtimestamp(item['date'], timezone.utc).isoformat(), 'resmi_aday': True,
                                  **kaynak_metni(item.get('contents', ''), 'contents', source['api'], now)})
                return {'id': source['id'], 'durum': 'ok', 'web_gerekli': False}, items
            for item in data['data']['Catalog']['searchStore']['elements']:
                promotions = item.get('promotions') or {}
                if not (promotions.get('promotionalOffers') or promotions.get('upcomingPromotionalOffers')):
                    continue
                slug = next((x.get('pageSlug') for x in item.get('catalogNs', {}).get('mappings', []) if x.get('pageSlug')), None) or item.get('productSlug') or item.get('urlSlug')
                offers = [o for group in ('promotionalOffers', 'upcomingPromotionalOffers')
                          for bundle in promotions.get(group, []) for o in bundle.get('promotionalOffers', [])]
                for offer in offers:
                    start, end = tarih(offer.get('startDate')), tarih(offer.get('endDate'))
                    if not start or not end or end <= now or offer.get('discountSetting', {}).get('discountPercentage') != 0:
                        continue
                    if not slug:
                        continue
                    store = 'https://store.epicgames.com/en-US/p/' + slug.removesuffix('/home')
                    desc = duz_metin(item.get('description') or '')[:400]
                    resmi_veri = {'api_url': source['api'], 'alinma_zamani': now.isoformat(),
                                  'oyun': item['title'], 'baslangic': start.isoformat(),
                                  'bitis': end.isoformat(), 'magaza_url': store, 'ulke': 'TR',
                                  'ucretsiz': True, 'indirim_yuzdesi': 100}
                    if desc:
                        resmi_veri['aciklama'] = desc
                    items.append({'kaynak': source['id'], 'ad': source['ad'], 'baslik': item['title'],
                                  'url': store, 'tarih': start.isoformat() if start <= now else None, 'resmi_aday': True,
                                  'resmi_veri': resmi_veri})
            return {'id': source['id'], 'durum': 'ok', 'web_gerekli': False,
                    'not': 'Epic API kampanya olguları resmî teyittir; mağaza 403 olsa da geçerlidir.'}, items
        parser = LinkOku()
        parser.feed(getir(source['url']).decode('utf-8', errors='replace'))
        out, seen = [], set()
        for link, title in parser.links:
            url = urllib.parse.urljoin(source['url'], link)
            if source['yol'] not in urllib.parse.urlsplit(url).path or len(title.strip()) < 20:
                continue
            if kanonik(url) in seen or kanonik(url) == kanonik(source['url']):
                continue
            seen.add(kanonik(url))
            out.append({'kaynak': source['id'], 'ad': source['ad'], 'baslik': title.strip()[:220],
                        'url': url, 'tarih': None, 'resmi_aday': resmi(url)})
        return {'id': source['id'], 'durum': 'ok' if out else 'kismi', 'adet': min(len(out), 10),
                'web_gerekli': True, 'not': 'Gerçek haber metni kaynak sayfasında okunmalı.'}, out
    except (OSError, ValueError, ET.ParseError, KeyError) as error:
        return {'id': source['id'], 'durum': 'hata', 'adet': 0, 'web_gerekli': True,
                'hata': str(error)[:250]}, []


def kaynak_tara(source, now):
    status, items = _kaynak_tara(source, now)
    fresh = tarih_suz(items, now)
    # İlk kaynak sınırı da takipli oyun önceliğini korumalı; sonradan sıralama
    # sınırda kaybolan somut yamayı geri getiremez.
    games_path = ROOT / 'data/oyunlar.json'
    games = json.loads(games_path.read_text(encoding='utf-8')) if games_path.exists() else []
    aliases = [norm(s) for game in games for s in [game['ad'], *game.get('eslesme', [])] if len(s) > 2]
    fresh.sort(key=lambda x: (bool(x['tarih']), resmi(x.get('resmi_url') or x.get('url', '')),
               any(oyun_eslesir(x['baslik'], key) for key in aliases), x['tarih'] or ''), reverse=True)
    kept = fresh[:source.get('aday_siniri', CONFIG['sinirlar'].get('kaynak_basina', 6))]
    limited = len(kept)
    if source.get('bicim') == 'steam':
        resolved, errors = [], []
        for item in kept:
            try:
                item['url'] = steam_adresi(item['steam_gid'])
                resolved.append(item)
            except (OSError, ValueError) as exc:
                errors.append(str(exc)[:200])
        kept = resolved
        if errors:
            status.update(durum='kismi', web_gerekli=True, teyit_hatalari=errors)
    status.update(adet=len(kept), bulunan=len(items), tarih_elendi=len(items) - len(fresh),
                  sinir_elendi=len(fresh) - limited, tarihsiz=sum(not x['tarih'] for x in kept))
    for item in kept:
        if 'kaynak_metni' not in item:
            item.update(kaynak_metni('', '', source.get('api') or source.get('url', ''), now))
    status.update(metin_var=sum(bool(x['kaynak_metni']) for x in kept),
                  metin_yok=sum(not x['kaynak_metni'] for x in kept),
                  metin_yeterli=sum(len(x['kaynak_metni']) >= 400 for x in kept))
    return status, kept


def tara(now=None):
    now = now or simdi()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        # Panelden kapatılan kaynak ("kapali": true) taranmaz; kaydı dosyada kalır, yeniden açılabilir.
        results = list(pool.map(lambda s: kaynak_tara(s, now), [s for s in CONFIG['kaynaklar'] if not s.get('kapali')]))
    return {'zaman': now.isoformat(), 'kaynaklar': [s for s, _ in results],
            'adaylar': [item for _, items in results for item in items]}


def _db(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=3, isolation_level=None)
    db.execute('CREATE TABLE IF NOT EXISTS lease (id INTEGER PRIMARY KEY CHECK(id=1), token TEXT, expiry REAL)')
    return db


def kilit_al(path, now=None):
    now = now or simdi()
    db = _db(path)
    try:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT token, expiry FROM lease WHERE id=1').fetchone()
        if row and row[1] > now.timestamp():
            db.rollback()
            return None
        token = uuid.uuid4().hex
        db.execute('INSERT OR REPLACE INTO lease VALUES (1, ?, ?)', (token, (now + timedelta(minutes=45)).timestamp()))
        db.commit()
        return token
    finally:
        db.close()


def kilit_kontrol(path, token, now=None):
    now = now or simdi()
    with closing(_db(path)) as db:
        row = db.execute('SELECT token, expiry FROM lease WHERE id=1').fetchone()
        if not row or row[0] != token or row[1] <= now.timestamp():
            raise ValueError('yayın kilidi yok, süresi dolmuş ya da başka oturuma ait')


def kilit_birak(path, token):
    with closing(_db(path)) as db:
        return db.execute('DELETE FROM lease WHERE id=1 AND token=?', (token,)).rowcount == 1


def senaryo_denetle(haber, klasor=None):
    """Haberle birlikte yazılmış video senaryosu varsa, yayından önce haber metniyle tutarlı mı diye sınar.

    Senaryo yalnız varsa denetlenir; hype eşiğe ulaşan haberde hazirla onun varlığını ayrıca zorunlu kılar. Sayı ve tarihler yalnız haber metninden gelebilir.
    """
    errors = []
    for lang in DILLER:
        path = (klasor or SENARYO) / f"{haber['id']}-{lang}.json"
        if path.exists():
            # Video araçları yalnız senaryo varken yüklenir: haber akışı onlara bağımlı kalmaz.
            import video_uret
            errors += [f'{path.name}: {e}' for e in senaryo_dosyasi_denetle(path, haber, lang)]
    return errors


def senaryo_dosyasi_denetle(path, haber, lang):
    import video_uret
    from senaryo_dil import dogrulama_dili
    with dogrulama_dili(video_uret, lang):
        return video_uret.senaryo_dosyasi_denetle(path, haber, lang)


def senaryo_onar(senaryo, haber, lang):
    """Modelsiz onarım (video_uret.senaryo_onar): (senaryo, Türkçe notlar). Denetimden önce, yazardan sonra çalışır."""
    import video_uret
    from senaryo_dil import dogrulama_dili
    with dogrulama_dili(video_uret, lang):
        return video_uret.senaryo_onar(senaryo, haber, lang)


def hype_esigi():
    """Video eşiği sosyal/ayarlar.json → video.hype_esigi (yoksa 7). Reels eşiği (hype_esigi_reel) daha düşükse
    en düşük eşik döner: hype 4-5 haberi de Reels adayı olduğu için senaryosu yazılmalı. Video araçlarını içe aktarmaz."""
    if not AYARLAR.exists():
        return 7
    video = (json.loads(AYARLAR.read_text(encoding='utf-8')).get('video') or {})
    esikler = [video.get('hype_esigi', 7)]
    esikler += [video[a] for a in ('hype_esigi_reel', 'hype_esigi_short') if type(video.get(a)) is int]
    return min(int(e) for e in esikler)


def kesif_kaynagi(url):
    if not https(url):
        return None
    host = urllib.parse.urlsplit(url).hostname
    for source in CONFIG['kaynaklar']:
        domain = urllib.parse.urlsplit(source['url']).hostname.removeprefix('www.')
        if source['rol'] == 'kesif' and (host == domain or host.endswith('.' + domain)):
            return source
    return None


def ortak_api(url):
    return kanonik(url) in {kanonik(s['api']) for s in CONFIG['kaynaklar'] if s.get('api')}


def epic_kanit_denetle(auto, incoming, now):
    url = auto.get('resmi_url', '')
    epic = next(s for s in CONFIG['kaynaklar'] if s['id'] == 'epic')
    if kanonik(url) != kanonik(epic['api']):
        return
    data = auto.get('resmi_veri')
    if not isinstance(data, dict):
        raise ValueError('Epic API teyidi için taranan kampanya olguları gerekli')
    fetched, start, end = (tarih(data.get(k)) for k in ('alinma_zamani', 'baslangic', 'bitis'))
    store = data.get('magaza_url', '')
    if (data.get('api_url') != epic['api'] or not isinstance(data.get('oyun'), str) or not data['oyun'].strip()
            or data.get('ulke') != 'TR' or not fetched or not timedelta(0) <= now - fetched <= timedelta(hours=2)
            or not start or not end or start >= end or end <= now or not https(store)
            or urllib.parse.urlsplit(store).hostname != 'store.epicgames.com'
            or not urllib.parse.urlsplit(store).path.startswith('/en-US/p/') or kanonik(store) not in incoming):
        raise ValueError('Epic kampanya kanıtı tarih/mağaza/bölge ile tutarlı ve güncel olmalı')


# Tek güvenilir yayına dayanan, resmî teyidi olmayan haber (sahibin editoryal kararı, 2026-12-06).
# Güvenilir yayın = kaynaklar.json'daki "kesif" rolündeki yerleşik oyun/haber yayınları (kesif_kaynagi).
# Haber her dilde başlıkta görünür "İddia/Rumor/..." etiketini taşır, metin kaynağı adıyla anar ve
# olguyu kesin değil atıflı yazar. Foruma, isimsiz hesaba veya rastgele sosyal paylaşıma dayanan iddia kabul edilmez.
DOGRULANMAMIS_ETIKET = {
    'tr': r'iddia|soylenti|dogrulanmamis(?: iddia)?',
    'en': r'claim|rumou?r|unconfirmed|alleged',
    'es': r'afirmacion|rumor|sin confirmar|no confirmado|presunto',
    'fr': r'rumeur|affirmation|non confirmee?|information non confirmee',
    'de': r'geruecht|gerucht|unbestatigt|unbestaetigt|behauptung',
    'nl': r'gerucht|onbevestigd|bewering',
    'zh': r'传闻|传言|未经证实|未证实|据称',
}
DOGRULANMAMIS_ATIF = {
    'tr': r'iddia|soylen|gore\b|aktar|bildir',
    'en': r'according to|claims?\b|claimed|reportedly|alleg|rumou?r|unconfirmed|reports? that',
    'es': r'segun|afirma|supuest|rumor|sin confirmar|presunt',
    'fr': r'selon|affirme|aurait|rumeur|non confirm|d.apres',
    'de': r'laut\b|zufolge|behaupt|gerucht|geruecht|unbestat|unbestaet|angeblich',
    'nl': r'volgens|beweert|gerucht|onbevestigd|naar verluidt',
    'zh': r'据|称|传闻|传言|未经证实|声称',
}
ANONIM_KAYNAK = (r'\b(4chan|8kun|reddit|forums?|foros?|discord|telegram|tiktok|anonymous (?:user|poster|account|leaker|forum)|'
                 r'unnamed (?:user|poster|account)|random (?:user|account)|isimsiz|anonim)\b')


def anonim_kaynak(*metinler):
    """Forum, isimsiz hesap veya sosyal paylaşım kaynaklı iddia: tek kaynak yolundan geçemez."""
    return bool(re.search(ANONIM_KAYNAK, norm(' '.join(str(m) for m in metinler))))


def dogrulanmamis_etiketi(baslik, dil):
    """Başlığın başında görünür etiket: 'İddia: ...', '[Rumor] ...', '传闻：...'."""
    # norm() noktalama ve Çinceyi siler; etiket ayırıcısı için yalnız harf katlanır.
    folded = unicodedata.normalize('NFKD', str(baslik).replace('İ', 'i').replace('ı', 'i')).casefold()
    head = ''.join(c for c in folded if not unicodedata.combining(c)).strip()
    return bool(re.match(rf'^[\[(【（]?\s*(?:{DOGRULANMAMIS_ETIKET[dil]})\s*(?:[\])】）]|[:：|—–-])', head))


def ad_geciyor(ad, metin):
    """Yayın adı metinde ayrı kelime olarak geçiyor mu.

    norm() ASCII dışını iz bırakmadan siler: "Watch报道，卡普空于12月" → "watch12" olur ve ad bulunamazdı. Çince harf,
    tam genişlik noktalama ve tırnaklar önce boşluğa çevrilir. Kesme işareti de ek ayırır (IGN’e, d’après)."""
    body = re.sub("[´`'\u2010-\u206f\u3000-\u9fff\uf900-\ufaff\uff00-\uffef]", ' ', metin)
    return f' {norm(ad)} ' in f' {norm(body)} '


def tek_kaynak_denetle(auto, incoming, texts):
    claim = auto.get('tek_kaynak')
    if auto.get('dogrulanmamis') is not True:
        raise ValueError('tek_kaynak yolunda otomasyon.dogrulanmamis=true gerekli (doğrulanmamış iddia etiketi)')
    if (not isinstance(claim, dict) or set(claim) - {'ad', 'url', 'iddia', 'aktaran'}
            or any(not isinstance(claim.get(k), str) or len(claim[k].strip()) < 3 for k in ('ad', 'url', 'iddia'))):
        raise ValueError('otomasyon.tek_kaynak: ad, url ve iddia (tek cümle) zorunlu; aktaran isteğe bağlı')
    source = kesif_kaynagi(claim['url'])
    if not source or kanonik(claim['url']) not in incoming:
        raise ValueError('tek kaynak izinli güvenilir yayınlardan biri olmalı ve kaynaklar içinde bulunmalı')
    if norm(source['ad']) not in norm(claim['ad']) and norm(claim['ad']) not in norm(source['ad']):
        raise ValueError('otomasyon.tek_kaynak.ad kaynak URL’sinin yayını ile uyuşmuyor')
    if anonim_kaynak(claim['iddia'], claim.get('aktaran', ''), *(x.get('baslik', '') for x in texts.values())):
        raise ValueError('forum, isimsiz hesap veya sosyal paylaşım kaynaklı iddia kabul edilmez')
    for lang in DILLER:
        text = texts.get(lang) or {}
        if not dogrulanmamis_etiketi(text.get('baslik', ''), lang):
            raise ValueError(f'{lang}: başlık görünür doğrulanmamış iddia etiketiyle başlamalı (ör. "İddia: ...", "Rumor: ...")')
        # Kesme işareti ek ayırır (Türkçe "IGN’e göre", Fransızca "d’après"); norm onu silip kelimeyi yapıştırmasın.
        body = re.sub("[’‘´`']", ' ', text.get('metin', ''))
        if not ad_geciyor(source['ad'], body):
            raise ValueError(f'{lang}: metin kaynak yayının adını ({source["ad"]}) açıkça anmalı')
        if not re.search(DOGRULANMAMIS_ATIF[lang], norm(body) if lang != 'zh' else body):
            raise ValueError(f'{lang}: metin iddiayı kaynağa atfetmeli ("iddia ediliyor", "according to X"); olgu gibi yazılamaz')


def teyit_denetle(auto, incoming, texts):
    kind = auto.get('teyit_turu', 'resmi')
    official = auto.get('resmi_url', '')
    if kind != 'tek_kaynak' and auto.get('dogrulanmamis'):
        raise ValueError('otomasyon.dogrulanmamis yalnız teyit_turu="tek_kaynak" ile kullanılır')
    if kind == 'resmi':
        if not resmi(official) or kanonik(official) not in incoming:
            raise ValueError('kaynaklar içinde izinli resmî kaynak gerekli')
        return
    if kind == 'tek_kaynak':
        return tek_kaynak_denetle(auto, incoming, texts)
    if kind != 'birincil':
        raise ValueError('otomasyon.teyit_turu: resmi, birincil veya tek_kaynak olmalı')
    primary = auto.get('birincil_kaynak')
    reports = auto.get('capraz_kaynaklar')
    if (not isinstance(primary, dict) or primary.get('tur') not in ('aciklama', 'roportaj', 'resmi_sosyal', 'resmi_youtube')
            or any(not isinstance(primary.get(k), str) or len(primary[k].strip()) < 3 for k in ('kisi', 'gorev', 'kurum', 'olgu'))):
        raise ValueError('adı ve görevi verilen yetkiliye ait birincil açıklama gerekli; sızıntı/söylenti kabul edilmez')
    claim = primary['olgu'] + ' ' + ' '.join(x.get('baslik', '') for x in texts.values())
    if re.search(r'\b(leak(?:ed|s)?|rumou?rs?|reportedly|anonymous|unnamed|sizinti|soylenti|isimsiz)\b', norm(claim)):
        raise ValueError('sızıntı, söylenti veya isimsiz kaynak birincil teyit sayılmaz')
    if not isinstance(reports, list) or len(reports) < 2:
        raise ValueError('birincil teyit için en az iki bağımsız keşif yayını gerekli')
    groups, names = set(), []
    for url in reports:
        source = kesif_kaynagi(url)
        if not source or kanonik(url) not in incoming:
            raise ValueError('çapraz kaynaklar izinli keşif yayınları ve kaynaklar içinde olmalı')
        groups.add(source.get('yayin_grubu', source['id']))
        names.append(source['ad'])
    if len(groups) < 2:
        raise ValueError('aynı yayın grubundaki iki sayfa bağımsız teyit sayılmaz')
    if any(not any(norm(name) in norm(text.get('metin', '')) for name in names) for text in texts.values()):
        raise ValueError('birincil teyitte her dilin metninde kaynak yayının adı açıkça anılmalı')


def uzunluk_denetle(lang, content):
    if not KAYIT[lang]['kelime']:
        n = len(re.findall(r'[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002fa1f]', content['metin']))
        if len(content['baslik']) > 50 or not 160 <= n <= 600:
            raise ValueError(f'{lang}: başlık en fazla 50 karakter, haber 160–600 Çince karakter olmalı; mevcut: {len(content["baslik"])} başlık karakteri, {n} Çince karakter')
    else:
        n = sum(any(c.isalnum() for c in kelime) for kelime in content['metin'].split())
        if len(content['baslik']) > 100 or not 80 <= n <= 300:
            raise ValueError(f'{lang}: başlık en fazla 100 karakter, haber 80–300 kelime olmalı; mevcut: {len(content["baslik"])} başlık karakteri, {n} kelime')


def gunluk_kalan(existing, now=None):
    """Bugün (Türkiye günü) daha kaç haber yayımlanabilir."""
    today = (now or simdi()).astimezone(TRT).date().isoformat()
    used = sum(1 for x in existing if x.get('otomasyon') and
               str(x['otomasyon'].get('eklenme') or x.get('tarih', ''))[:10] == today)
    return max(0, CONFIG['sinirlar']['gunluk'] - used)


def hazirla(existing, batch, now=None, senaryo_klasoru=None):
    now = now or simdi()
    if not isinstance(batch, list) or len(batch) > CONFIG['sinirlar']['tur_basina']:
        raise ValueError('paket liste olmalı ve en fazla 3 haber içermeli')
    kalan = gunluk_kalan(existing, now)
    urls = {kanonik(s['url']) for x in existing for s in x.get('kaynaklar', []) if not ortak_api(s['url'])}
    ids = {x['id'] for x in existing}
    titles = {norm(x.get('diller', {}).get('tr', {}).get('baslik', '')) for x in existing}
    topics = {x.get('otomasyon', {}).get('konu') for x in existing}
    try:
        added = yeni_haberler(batch, now, kalan, urls, ids, titles, topics, senaryo_klasoru)
    except (TypeError, AttributeError, LookupError) as exc:
        # Alan yanlış türde (ör. konu liste, kaynaklar metin listesi): model çıktısının kusurudur, süreç arızası değil.
        raise ValueError(f'haber alanlarının türü şemaya uymuyor: {type(exc).__name__}: {exc}') from exc
    return added + existing, added


def yeni_haberler(batch, now, kalan, urls, ids, titles, topics, senaryo_klasoru=None):
    today = now.astimezone(TRT).date()
    added = []
    for x in batch:
        if not isinstance(x, dict):
            raise ValueError('her haber bir nesne olmalı')
        auto = x.get('otomasyon') or {}
        tr = x.get('diller', {}).get('tr', {})
        sources = x.get('kaynaklar') or []
        incoming = {kanonik(s.get('url', '')) for s in sources}
        if (x.get('id') in ids or norm(tr.get('baslik', '')) in titles or
                (auto.get('konu') and auto['konu'] in topics) or {u for u in incoming if not ortak_api(u)} & urls):
            continue
        if len(added) >= kalan:
            break
        for field in ('id', 'oyun', 'tarih', 'tur'):
            if not isinstance(x.get(field), str) or not x[field].strip():
                raise ValueError(f'{field}: zorunlu metin')
        if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', x['id']):
            raise ValueError('geçersiz haber id')
        if x['tur'] not in HABER_TURLERI:
            raise ValueError(
                f"geçersiz haber türü ({x['tur']!r}); söylenti haber akışına giremez; "
                f"izinli türler: {', '.join(HABER_TURLERI)}"
            )
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', x['tarih']):
            raise ValueError('haber tarihi YYYY-AA-GG olmalı')
        dt = datetime.fromisoformat(x['tarih']).date()
        if not 0 <= (today - dt).days <= 2:
            raise ValueError('haber tarihi gelecek ya da 48 saatlik pencerenin dışında')
        if not sources or any(not https(s.get('url')) or not s.get('ad') for s in sources):
            raise ValueError('adlandırılmış HTTPS kaynaklar gerekli')
        if 'platform' in x and not (isinstance(x['platform'], list) and all(isinstance(p, str) and p.strip() for p in x['platform'])):
            raise ValueError('platform metin listesi olmalı')
        if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', str(auto.get('konu', ''))):
            raise ValueError('otomasyon.konu: olayın tekrarını önleyecek değişmez kimlik gerekli')
        checked = tarih(auto.get('teyit_zamani'))
        if (not (checked and timedelta(0) <= now - checked <= timedelta(hours=2)) and not kaynak_okunmus(auto, incoming, now)
                or len(str(auto.get('oyuncuya_fayda', ''))) < 30):
            raise ValueError('son 2 saatte okunmuş kaynak ve oyuncuya somut fayda açıklaması gerekli')
        teyit_denetle(auto, incoming, x.get('diller', {}))
        epic_kanit_denetle(auto, incoming, now)
        hype = auto.get('hype')
        if type(hype) is not int or not 1 <= hype <= 10:
            raise ValueError('otomasyon.hype: 1–10 arası tam sayı gerekli')
        if hype >= hype_esigi():
            # Senaryo yoksa yalnız tek düzeltme sonrası düşürme gerekçesiyle kabul edilir (tr dahil): haber videosuz yayımlanır.
            dropped = auto.get('senaryo_atlanan', {})
            dropped = dropped if isinstance(dropped, dict) else {}
            for lang in SENARYO_DILLERI:
                if not ((senaryo_klasoru or SENARYO) / f"{x['id']}-{lang}.json").exists():
                    reason = dropped.get(lang)
                    if not isinstance(reason, str) or not reason.strip():
                        if lang == 'tr':
                            raise ValueError('otomasyon.hype eşiğe ulaştı: video senaryosu (video/senaryo/<id>-tr.json) veya tek düzeltme sonrası düşürme gerekçesi gerekli')
                        raise ValueError(f'{lang}: video senaryosu veya tek düzeltme sonrası düşürme gerekçesi gerekli')
        ortak_etiketler = None
        for lang in DILLER:
            content = x.get('diller', {}).get(lang) or {}
            if not all(isinstance(content.get(k), str) and content[k].strip() for k in ('baslik', 'ozet', 'metin')):
                raise ValueError(f'{lang}: başlık, özet veya metin eksik')
            uzunluk_denetle(lang, content)
            if not 2 <= len(re.split(r'\n\s*\n', content['metin'].strip())) <= 4:
                raise ValueError(f'{lang}: haber boş satırla ayrılmış 2–4 paragraf olmalı')
            tags = content.get('etiketler')
            if not isinstance(tags, list) or not 3 <= len(tags) <= 6 or any(
                    not isinstance(tag, str) or not re.fullmatch(r'#[A-Za-z0-9]+', tag) for tag in tags):
                raise ValueError(f'{lang}: # ile başlayan 3–6 harf/rakam etiketi gerekli')
            kume = {tag.casefold() for tag in tags}
            if len(kume) != len(tags):
                raise ValueError(f'{lang}: etiketler tekrarlanamaz')
            if ortak_etiketler is not None and kume != ortak_etiketler:
                raise ValueError(f'{lang}: etiket kümesi yedi dilde aynı olmalı')
            ortak_etiketler = kume
        errors = senaryo_denetle(x, senaryo_klasoru)
        if errors:
            raise ValueError('video senaryosu: ' + '; '.join(errors[:10]))
        new = json.loads(json.dumps(x, ensure_ascii=False))
        new['otomasyon']['eklenme'] = now.astimezone(TRT).isoformat()
        added.append(new)
        ids.add(x['id']); titles.add(norm(tr['baslik'])); topics.add(auto['konu']); urls.update(u for u in incoming if not ortak_api(u))
    return added


class Sayfa(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.ids, self.links = set(), []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get('id'): self.ids.add(a['id'])
        if tag in ('a', 'img', 'script', 'link'):
            url = a.get('href') or a.get('src')
            if url: self.links.append(url)


def baglantilari_kontrol(root=ROOT):
    # panel/ ayrı bir sunucu uygulaması: şablonlarındaki /komixi, {{ ... }} gibi adresler site dosyası değildir.
    pages = {p.resolve(): Sayfa(p.read_text(encoding='utf-8')) for p in root.rglob('*.html')
             if '.git' not in p.parts and p.relative_to(root).parts[0] != 'panel'}
    errors, n = [], 0
    for path, page in pages.items():
        for link in page.links:
            url = urllib.parse.urlsplit(link)
            if (url.netloc and url.hostname not in ('ctrl-agame.com', 'www.ctrl-agame.com')) or url.scheme not in ('', 'http', 'https'):
                continue
            raw = urllib.parse.unquote(url.path)
            target = root / raw.lstrip('/') if raw.startswith('/') else path.parent / raw
            if not raw: target = path
            target = target.resolve()
            if target.is_dir(): target /= 'index.html'
            n += 1
            if not target.exists() or (url.fragment and target in pages and urllib.parse.unquote(url.fragment) not in pages[target].ids):
                errors.append(f'{path.relative_to(root)} -> {link}')
    if errors:
        raise ValueError('kırık iç bağlantı: ' + '; '.join(errors[:15]))
    return {'sayfa': len(pages), 'baglanti': n, 'bozuk': 0}


def state_dir():
    gitdir = subprocess.run(['git', 'rev-parse', '--git-dir'], cwd=ROOT, check=True, capture_output=True, text=True, timeout=30).stdout.strip()
    result = (ROOT / gitdir).resolve() / 'haber-oto'
    result.mkdir(parents=True, exist_ok=True)
    return result


def json_yaz(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')


def yayin_verisi(merged, added):
    """Ham kaynak gövdesi iç denetim kanıtında kalır; siteye kopyalanmaz."""
    ids = {x['id'] for x in added}
    public = []
    for item in merged:
        if item['id'] in ids:
            item = json.loads(json.dumps(item, ensure_ascii=False))
            item['otomasyon'].pop('kaynak_metinleri', None)
        public.append(item)
    return public


def main():
    # JSON çıktısını UTF-8 okuyan üst süreç Windows cp1254 baytlarında düşmesin.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('eylem', choices=['tara', 'kilit-al', 'kilit-kontrol', 'kilit-birak', 'hazirla', 'kontrol'])
    parser.add_argument('--batch', type=pathlib.Path)
    parser.add_argument('--token')
    parser.add_argument('--uygula', action='store_true')
    args = parser.parse_args()
    state = state_dir()
    lock = state / 'kilit.sqlite'
    if args.eylem == 'kilit-al':
        token = kilit_al(lock)
        result = {'durum': 'alindi' if token else 'mesgul', 'token': token}
    elif args.eylem == 'kilit-birak':
        result = {'birakildi': kilit_birak(lock, args.token or '')}
    elif args.eylem == 'kilit-kontrol':
        kilit_kontrol(lock, args.token or '')
        result = {'gecerli': True}
    elif args.eylem == 'tara':
        result = tara()
        path = state / 'adaylar.json'
        json_yaz(path, result)
        result = {'dosya': str(path), 'kaynaklar': result['kaynaklar'], 'aday': len(result['adaylar'])}
    elif args.eylem == 'kontrol':
        result = baglantilari_kontrol()
    else:
        if not args.batch:
            parser.error('--batch gerekli')
        original = (ROOT / 'data/icerik.json').read_bytes()
        existing = json.loads(original)
        merged, added = hazirla(existing, json.loads(args.batch.read_text(encoding='utf-8')))
        json_yaz(state / 'onizleme.json', merged)
        if args.uygula and added:
            kilit_kontrol(lock, args.token or '')
            branch = subprocess.run(['git', 'branch', '--show-current'], cwd=ROOT, check=True, capture_output=True, text=True, timeout=30).stdout.strip()
            dirty = subprocess.run(['git', 'status', '--porcelain'], cwd=ROOT, check=True, capture_output=True, text=True, timeout=30).stdout.strip()
            if branch != 'main' or dirty:
                raise ValueError('uygulama yalnız temiz main dalında yapılır; açık değişiklikleri koru')
            if (ROOT / 'data/icerik.json').read_bytes() != original:
                raise ValueError('içerik eşzamanlı değişti; yeniden hazırla')
            # Geri alma dosyası yalnız bu çalıştırmanın kendi haber değişikliğini kapsar.
            (state / 'icerik-once.json').write_bytes(original)
            json_yaz(ROOT / 'data/icerik.json', yayin_verisi(merged, added))
        result = {'eklenen': [x['id'] for x in added], 'adet': len(added), 'uygulandi': bool(args.uygula and added),
                  'onizleme': str(state / 'onizleme.json')}
    print(json.dumps(result, ensure_ascii=False))


def hata_satiri(error):
    """Komutun stderr'deki tek satırlık hata kaydı. 'altyapi': disk, veritabanı ya da depo dosyası arızası;
    haberin kendisi reddedilmedi (hat bunu yazarın ya da adayın suçu saymaz)."""
    altyapi = isinstance(error, (OSError, sqlite3.Error, json.JSONDecodeError))
    return json.dumps({'hata': str(error), **({'altyapi': True} if altyapi else {})}, ensure_ascii=False)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as error:
        print(hata_satiri(error), file=sys.stderr)
        sys.exit(1)
