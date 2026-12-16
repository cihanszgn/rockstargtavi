"""Kalıntı kilit dosyası (heyet-2 bulgusu): bırakılırken silinemeyen ya da çöken sürecin bıraktığı kilit.

Koruma (işletim sistemi) kilidini tutan süreç, koruma düzeniyle yazılmış (`koruma` alanlı) bir kilit dosyasını
bayat sayar: o dosyanın sahibi korumayı tutmadığına göre çalışmıyordur. Koruma düzenini bilmeyen eski süreçlerin
dosyası (alan yok) eski kurala uyar: PID yaşıyorsa dokunulmaz."""
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import klip_kilit as kl


def _silinemez(monkeypatch, hedef):
    gercek = pathlib.Path.unlink

    def unlink(self, *a, **k):
        if pathlib.Path(self) == hedef:
            raise PermissionError(13, 'silme reddedildi (test)')
        return gercek(self, *a, **k)
    monkeypatch.setattr(pathlib.Path, 'unlink', unlink)
    monkeypatch.setattr(kl.time, 'sleep', lambda s: None)


def test_silinemeyen_kilit_ayni_sureci_kilitlemez(tmp_path, monkeypatch):
    _silinemez(monkeypatch, tmp_path / kl.KILIT_ADI)
    kl.Kilit(tmp_path, 'isci-A').al().birak()
    assert (tmp_path / kl.KILIT_ADI).exists()      # kalıntı yaşayan PID ile duruyor
    with kl.Kilit(tmp_path, 'isci-A sonraki iş') as k:
        assert k.elde
        assert json.loads(k.yol.read_text(encoding='utf-8'))['sahip'] == 'isci-A sonraki iş'


def test_silinemeyen_kilit_baska_sureci_kilitlemez(tmp_path, monkeypatch):
    _silinemez(monkeypatch, tmp_path / kl.KILIT_ADI)
    kl.Kilit(tmp_path, 'isci-A').al().birak()
    monkeypatch.undo()
    kod = ('import sys,pathlib,klip_kilit as k\n'
           'k.Kilit(pathlib.Path(sys.argv[1]),"B").al(); print("OK")')
    r = subprocess.run([sys.executable, '-c', kod, str(tmp_path)], capture_output=True, text=True, timeout=60,
                       env={**os.environ, 'PYTHONPATH': str(pathlib.Path(kl.__file__).parent)})
    assert r.stdout.strip() == 'OK', r.stderr[-500:]


def test_gercek_okuyucu_silmeyi_engellese_de_sonraki_is_alir(tmp_path):
    """Heyet senaryosu: bırakma anında dosyayı ~1,5 sn açık tutan başka süreç (virüs tarayıcı, okuyucu)."""
    k = kl.Kilit(tmp_path, 'isci-A').al()
    tut = subprocess.Popen([sys.executable, '-c',
                            f"import time;f=open(r'{k.yol}','rb');print('acik',flush=True);time.sleep(1.5)"],
                           stdout=subprocess.PIPE, text=True)
    try:
        assert tut.stdout.readline().strip() == 'acik'
        k.birak()
        with kl.Kilit(tmp_path, 'isci-A sonraki iş') as k2:
            assert k2.elde
    finally:
        tut.wait(timeout=30)


def test_pid_yeniden_kullanimi_koruma_dosyasini_kilitli_tutmaz(tmp_path):
    """Çöken sürecin dosyasındaki PID artık başka canlı sürece ait (burada: bu süreç)."""
    yol = tmp_path / kl.PAKET_KILIT_ADI
    yol.write_text(json.dumps({'pid': os.getpid(), 'sahip': 'çöken iş', 'paket_kilidi': 1,
                               'koruma': kl.KORUMA}), encoding='utf-8')
    with kl.PaketKilidi(tmp_path, 'yeni iş') as k:
        assert json.loads(yol.read_text(encoding='utf-8'))['sahip'] == 'yeni iş'
        assert k.elde


def test_kalinti_silinemese_de_yerine_yazilarak_alinir(tmp_path, monkeypatch):
    yol = tmp_path / kl.KILIT_ADI
    yol.write_text(json.dumps({'pid': os.getpid(), 'sahip': 'kalıntı', 'paket_kilidi': 1,
                               'koruma': kl.KORUMA}), encoding='utf-8')
    _silinemez(monkeypatch, yol)
    with kl.Kilit(tmp_path, 'yeni') as k:
        v = json.loads(yol.read_text(encoding='utf-8'))
        assert (v['sahip'], v['pid'], v['koruma']) == ('yeni', os.getpid(), kl.KORUMA)
        assert k.elde


@pytest.fixture
def canli_eski_surec():
    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
    try:
        yield p.pid
    finally:
        p.kill()
        p.wait(timeout=10)


@pytest.mark.parametrize('alanlar', [
    {},                                  # 04:00 günlük tur: koruma da paket alanı da yok
    {'paket_kilidi': 1},                 # 06:03–09:56 arası kod (ör. 08:08 panel işçisi): paket alanı var, koruma yok
])
def test_korumasiz_eski_surec_kilidi_yasadikca_calinmaz(tmp_path, canli_eski_surec, alanlar):
    yol = tmp_path / kl.KILIT_ADI
    icerik = {'pid': canli_eski_surec, 'sahip': 'eski günlük iş', **alanlar}
    yol.write_text(json.dumps(icerik), encoding='utf-8')
    old = time.time() - 86400
    os.utime(yol, (old, old))
    for _ in range(3):
        with pytest.raises(kl.KilitDolu) as e:
            kl.Kilit(tmp_path, 'yeni panel').al()
        assert e.value.sahip == 'eski günlük iş'
    assert json.loads(yol.read_text(encoding='utf-8')) == icerik
    assert not kl.Kilit(tmp_path, 'x')._koruma.f      # koruma bırakıldı


def test_korumasiz_eski_surec_olunce_kilit_alinir(tmp_path):
    yol = tmp_path / kl.KILIT_ADI
    yol.write_text(json.dumps({'pid': 2147483647, 'sahip': 'ölü eski iş'}), encoding='utf-8')
    with kl.Kilit(tmp_path, 'yeni') as k:
        assert k.elde


def test_ayni_surecte_ikinci_sahip_dolu_gorur(tmp_path):
    with kl.Kilit(tmp_path, 'birinci') as k:
        with pytest.raises(kl.KilitDolu) as e:
            kl.Kilit(tmp_path, 'ikinci').al()
        assert e.value.sahip == 'birinci'
        with pytest.raises(kl.KilitDolu):
            k.al()                                   # aynı nesne iki kez alınamaz
        assert json.loads(k.yol.read_text(encoding='utf-8'))['sahip'] == 'birinci'
    with kl.Kilit(tmp_path, 'üçüncü') as k3:
        assert k3.elde


def test_yeni_kilit_koruma_alanini_yazar(tmp_path):
    with kl.Kilit(tmp_path, 'x') as k:
        v = json.loads(k.yol.read_text(encoding='utf-8'))
        assert v['koruma'] == kl.KORUMA and v['paket_kilidi'] == kl.PROTOKOL
