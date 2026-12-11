"""Sunucu hattının kilit kurtarma ve tekilleştirilmiş uyarı yardımcıları."""
import argparse
import json
import os
import pathlib
import re
import time
from datetime import datetime, timezone


def git_calisiyor(repo, proc=pathlib.Path('/proc')):
    repo = repo.resolve()
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            name = (entry / 'comm').read_text().strip()
            if name != 'git' and not name.startswith('git-'):
                continue
            cwd = (entry / 'cwd').resolve(strict=True)
            args = (entry / 'cmdline').read_bytes().replace(b'\0', b' ').decode(errors='replace')
            if cwd == repo or repo in cwd.parents or str(repo) in args:
                return True
        except FileNotFoundError:
            continue  # Süreç sorgu sırasında bitmiş olabilir.
        except (PermissionError, OSError):
            return True  # Git sürecinin deposu ölçülemiyorsa kilidi taşıma.
    return False


def kilit_kurtar(repo, backup, busy=None, now=None):
    lock = repo / '.git/index.lock'
    try:
        stat = lock.stat()
    except FileNotFoundError:
        return None
    now = time.time() if now is None else now
    if now - stat.st_mtime <= 600 or (git_calisiyor(repo) if busy is None else busy(repo)):
        return None
    # Ölçümden sonra başka süreç kilidi yenilediyse dokunma.
    if lock.stat() != stat:
        return None
    backup.mkdir(parents=True, exist_ok=True)
    name = 'index.lock-' + datetime.fromtimestamp(now, timezone.utc).strftime('%Y%m%d-%H%M%S') + '-' + str(time.time_ns())
    target = backup / name
    lock.rename(target)
    return target


def oku(path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def uyari(state, since=0):
    result_path = state / 'sonuc.json'
    if not result_path.exists() or result_path.stat().st_mtime < since:
        return None
    result = oku(result_path, {})
    if result.get('deneme'):
        return None
    rows = []
    try:
        for line in (state / 'hat.log').read_text(encoding='utf-8').splitlines():
            try:
                row = json.loads(line)
                if not row.get('deneme'):
                    rows.append(row)
            except ValueError:
                continue
    except OSError:
        pass
    streak = []
    for row in reversed(rows):
        if row.get('eklenen'):
            break
        streak.append(row)
    exhausted = 'yazar' in result.get('model_zincir_hatalari', [])
    # Tek bir tükenmiş tur uyarı sebebi değildir (2026-12-11 05:10: ertesi tur yayın yaptı, yayın rezervi vardı).
    # Tükenme de olsa olmasa da uyarı için en az 2 ardışık yayınsız tur gerekir.
    if len(streak) < 2:
        return None
    # Aynı boş yayın serisi boyunca yalnız bir uyarı; başarılı yayından sonra yeni seri.
    key = str(streak[-1].get('zaman'))
    if oku(state / 'uyari-durum.json', {}).get('son_seri') == key:
        return None
    stages = set(result.get('model_zincir_hatalari') or [])
    reasons = []
    for entry in result.get('modeller', []):
        if not isinstance(entry, dict) or entry.get('tuttu'):
            continue
        if stages and entry.get('asama') and entry['asama'] not in stages:
            continue
        reason = entry.get('neden') or entry.get('atlandi') or entry.get('sonuc') or '?'
        reasons.append(f"{entry.get('model')}: {entry.get('sonuc', '')} {neden_temizle(reason)}")
    title = 'Yazar zinciri tükendi' if exhausted else 'İki ardışık tur haber yayımlamadı'
    lines = [f'{title}.', f'Üst üste {len(streak)} tur haber yayımlanmadı.', *list(dict.fromkeys(reasons))[:UYARI_SATIR]]
    return key, '\n'.join(lines)[:UYARI_SINIR]


UYARI_SINIR = 1500
UYARI_SATIR = 8


def neden_temizle(reason, sinir=160):
    """Model hata nedenini bildirime uygun tek satıra indirir: sır/adres gizlenir, ham JSON parçası atılır."""
    text = re.sub(r'https?://\S+|(?i:bearer)\s+\S+|nvapi-[\w-]+', '[gizlendi]', str(reason))
    text = re.sub(r'\{\s*"[^"\n]*"\s*:.*', '[ham-çıktı]', text, flags=re.S)  # opencode olay akışı parçası
    return re.sub(r'\s+', ' ', text).strip()[:sinir]


def calisma_kaniti(state, since=0):
    """Bu çalıştırmanın turu gerçekten iş gördü mü: yayın commit'i ya da yazar/denetçi modelinden geçerli sonuç.

    Sarmalayıcı kırmızı alarmı yalnız bu kanıtla kapatır ("yeniden çalışıyor"). Yazar hiç çalışmadan biten
    hatasız tur (aday yok, hepsi hafızada, kilit meşgulken başka turun sonucu) alarm durumunu değiştirmez;
    yoksa her arızalı saatin arkasından sahte yeşil gelir (2026-12-06 kırmızı/yeşil salınımı)."""
    path = state / 'sonuc.json'
    if not path.exists() or path.stat().st_mtime < since:
        return False
    result = oku(path, {})
    if not isinstance(result, dict) or result.get('deneme') or result.get('hata'):
        return False
    return bool(result.get('commit')) or any(
        isinstance(x, dict) and x.get('tuttu') and x.get('asama') in ('yazar', 'denetci')
        for x in result.get('modeller', []))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--repo', type=pathlib.Path, default=pathlib.Path.cwd())
    parser.add_argument('--yedek', type=pathlib.Path, default=pathlib.Path('/home/haberci/_yedek'))
    parser.add_argument('--kilit-kurtar', action='store_true')
    parser.add_argument('--uyari', action='store_true')
    parser.add_argument('--baslangic', type=float, default=0)
    parser.add_argument('--uyari-kaydet')
    parser.add_argument('--kanit', action='store_true', help='turun iş gördüğü kanıtlandıysa 1, değilse 0 yazar')
    args = parser.parse_args()
    state = args.repo / '.git/haber-oto'
    if args.kilit_kurtar:
        target = kilit_kurtar(args.repo, args.yedek)
        if target:
            print('Eski git kilidi yedeğe taşındı: ' + str(target))
    if args.uyari:
        value = uyari(state, args.baslangic)
        if value:
            print(value[0] + '\t' + value[1].replace('\n', ' | '))
    if args.kanit:
        print(1 if calisma_kaniti(state, args.baslangic) else 0)
    if args.uyari_kaydet:
        (state / 'uyari-durum.json').write_text(json.dumps({'son_seri': args.uyari_kaydet}), encoding='utf-8')


if __name__ == '__main__':
    main()
