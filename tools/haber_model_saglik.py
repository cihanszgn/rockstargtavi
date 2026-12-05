"""Model sonuç karnesi: kalıcı sağlık, devre kesici ve ölçüme göre sıralama."""
import json
import random
import re
from datetime import datetime, timedelta, timezone


def aile(spec):
    if spec.get('aile'):
        return spec['aile']
    name = spec['ad'].lower()
    for family in ('nemotron', 'inkling', 'kimi', 'deepseek', 'minimax', 'glm', 'step', 'big-pickle'):
        if family in name:
            return family
    return name


def sonuc_turu(exc):
    text = str(exc).lower()
    if 'hallucination-reject' in text:
        return 'hallucination-reject'
    if 'token' in text and any(s in text for s in ('kesil', 'length', 'limit', 'cut')):
        return 'token-cut'
    if '429' in text or any(s in text for s in ('quota', 'usage limit', 'usage_limit', 'rate limit', 'rate_limit', 'free-limit')):
        return '429'
    if isinstance(exc, TimeoutError) or any(s in text for s in ('timed out', 'timeout', 'zaman aşımı', 'süre sınırı')):
        return 'timeout'
    if re.search(r'\b5\d\d\b', text):
        return '5xx'
    if isinstance(exc, (ValueError, TypeError, KeyError)) or 'json' in text:
        return 'invalid JSON'
    return 'service-error'


class ModelSaglik:
    def __init__(self, path):
        self.path = path
        try:
            value = json.loads(path.read_text(encoding='utf-8'))
            self.veri = value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            self.veri = {}

    def bekliyor(self, name, now=None):
        now = now or datetime.now(timezone.utc)
        try:
            return datetime.fromisoformat(self.veri[name]['bekle_bitis']) > now
        except (KeyError, TypeError, ValueError):
            return False

    def kaydet(self, spec, outcome, seconds, stage, now=None):
        now = now or datetime.now(timezone.utc)
        item = self.veri.setdefault(spec['ad'], {})
        history = item.setdefault('sonuclar', [])
        history.append({'sonuc': outcome, 'saniye': round(seconds, 2), 'asama': stage, 'zaman': now.isoformat()})
        item['sonuclar'] = history[-20:]
        item['aile'] = aile(spec)
        item['ust_uste_hata'] = 0 if outcome == 'ok' else item.get('ust_uste_hata', 0) + 1
        if outcome == 'ok':
            item.pop('bekle_bitis', None)
        elif item['ust_uste_hata'] >= 3 or (spec.get('tur') == 'opencode' and outcome == '429'):
            item['bekle_bitis'] = (now + timedelta(hours=6)).isoformat()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.veri, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(self.path)

    def sirala(self, models, stage):
        models = list(models)
        random.SystemRandom().shuffle(models)
        def key(spec):
            # Eski başarı kalıcı ayrıcalık sağlamaz; son yedi gün ve en çok 20 çağrı.
            cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
            recent = [x for x in self.veri.get(spec['ad'], {}).get('sonuclar', [])
                      if x.get('zaman', '') >= cutoff]
            history = [x for x in recent if x.get('asama') == stage]
            if not history:
                # Başka roldeki/probdaki hız, henüz denenmemiş bu rol için yalnız
                # eşitliği bozar; yazarlık başarısı gibi değerlendirilmez.
                successes = [x['saniye'] for x in recent if x.get('sonuc') == 'ok']
                return (-0.5, sum(successes) / len(successes) if successes else 60)
            rate = sum(x['sonuc'] == 'ok' for x in history) / len(history)
            latency = sum(x['saniye'] for x in history) / len(history)
            return (-rate, latency)
        return sorted(models, key=key)
