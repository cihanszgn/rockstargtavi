"""Klip ve yan kaydın geri alınabilir dosya işlemi. Ağ ve model çağrısı yapmaz."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import uuid

import klip_kilit


def _sha(yol):
    h = hashlib.sha256()
    with Path(yol).open('rb') as f:
        for parca in iter(lambda: f.read(1024 * 1024), b''):
            h.update(parca)
    return h.hexdigest()


def _sync(yol):
    with Path(yol).open('r+b') as f:
        os.fsync(f.fileno())


def _dizin_sync(yol):
    if os.name != 'nt':
        fd = os.open(str(yol), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _gunluk(mp4):
    return mp4.with_name(mp4.stem + '.onceki') / 'degisim.json'


@contextlib.contextmanager
def kilit(mp4):
    with klip_kilit.kisa_kilit(Path(mp4).with_name(Path(mp4).name + '.cift')):
        yield


def _kurtar(mp4, yan, *, kendi=False):
    gunluk = _gunluk(mp4)
    if not gunluk.exists():
        return
    bilgi = json.loads(gunluk.read_text(encoding='utf-8'))
    if not kendi and klip_kilit.pid_canli(bilgi.get('pid', 0)):
        raise klip_kilit.KilitDolu('Klip değişimi sürüyor; biraz sonra yeniden dene.')
    # Günlükteki ad kullanıcıdan gelmez; yine de kökün dışına çıkılmaz.
    kimlik = bilgi.get('islem', '')
    if not isinstance(kimlik, str) or len(kimlik) != 32 or any(c not in '0123456789abcdef' for c in kimlik):
        raise ValueError('Klip kurtarma kaydı bozuk; dosyalar değiştirilmedi.')
    d = gunluk.parent / kimlik
    for hedef, ad in ((mp4, 'eski.mp4'), (yan, 'eski.json')):
        sha = bilgi[ad]
        kaynak = d / ad
        if kaynak.exists():
            if _sha(kaynak) != sha:
                raise ValueError('Klip yedeği bozuk; işlem durduruldu.')
            os.replace(kaynak, hedef)
            _dizin_sync(hedef.parent)
        elif not hedef.is_file() or _sha(hedef) != sha:
            raise ValueError('Klip yedeği bulunamadı; işlem durduruldu.')
    os.replace(gunluk, d / 'geri-alindi.json')
    _dizin_sync(gunluk.parent)


def oku(mp4, yan):
    mp4, yan = Path(mp4), Path(yan)
    with kilit(mp4):
        _kurtar(mp4, yan)
        return yan.read_text(encoding='utf-8')


def degistir(mp4, yeni, yan, belge):
    """İki dosya da hazır olmadan günlüğe dokunmaz. Kesinti varsa eski çift geri gelir.

    İşlem artıkları/yedekleri silinmez. Geri alma os.replace kullanır; boş disk alanı istemez.
    """
    mp4, yeni, yan = Path(mp4), Path(yeni), Path(yan)
    with kilit(mp4):
        _kurtar(mp4, yan)
        if not mp4.is_file() or not yan.is_file():
            raise ValueError('Klip ve yazı kaydı birlikte bulunamadı; işlem yapılmadı.')
        onceki = json.loads(yan.read_text(encoding='utf-8'))
        if onceki.get('yazili_sha256') != _sha(mp4):
            raise ValueError('Klip ile yazı kaydı uyuşmuyor; işlem yapılmadı.')
        if belge.get('yazili_sha256') != _sha(yeni):
            raise ValueError('Yeni klip ile yazı kaydı uyuşmuyor; işlem yapılmadı.')
        gunluk = _gunluk(mp4)
        gunluk.parent.mkdir(exist_ok=True)
        kimlik = uuid.uuid4().hex
        d = gunluk.parent / kimlik
        d.mkdir()
        shutil.copy2(mp4, d / 'eski.mp4')
        shutil.copy2(yan, d / 'eski.json')
        shutil.copyfile(yeni, d / 'yeni.mp4')
        (d / 'yeni.json').write_text(json.dumps(belge, ensure_ascii=False, indent=1), encoding='utf-8')
        bilgi = {'pid': os.getpid(), 'islem': kimlik, 'eski.mp4': _sha(d / 'eski.mp4'), 'eski.json': _sha(d / 'eski.json')}
        for ad in ('eski.mp4', 'eski.json', 'yeni.mp4', 'yeni.json'):
            _sync(d / ad)
        taslak = d / 'gunluk.json'
        taslak.write_text(json.dumps(bilgi), encoding='utf-8')
        _sync(taslak)
        _dizin_sync(d)
        os.replace(taslak, gunluk)
        _dizin_sync(gunluk.parent)
        try:
            os.replace(d / 'yeni.mp4', mp4)
            _dizin_sync(mp4.parent)
            os.replace(d / 'yeni.json', yan)
            _dizin_sync(yan.parent)
            os.replace(gunluk, d / 'tamam.json')
            _dizin_sync(gunluk.parent)
        except BaseException:
            _kurtar(mp4, yan, kendi=True)
            raise
