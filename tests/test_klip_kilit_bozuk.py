"""Unreadable lock records (B5): a power cut left them empty or full of NULs and every clip round stopped for ever.

Recovered (moved aside, never deleted) only when no process that could have written the record still runs."""
import json
import os
import pathlib
import sys
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import klip_gozetim as kg
import klip_kilit as kl

CANLI = (kl.CANLI, kl.CANLI_KANALI.devir)
KESIT = (kl.KESIT, kl.DEVIR_ADI, kl.ESKI_DEVIR)
HAM = {'bos': b'', 'nul': b'\0' * 80, 'yarim': b'{"pid": 12', 'utf8_degil': b'\xff\xfe'}
AJAN = r'python.exe c:\x\rockstargtavi-panel-ajan\2eb6\baslat.py'
CANLI_TUR = r'python.exe tools\klip_canli.py'


@pytest.fixture
def surec(monkeypatch):
    """`surec(*rows)`: the Python processes that run; a row is (command line or None, started before the record?)."""
    def ayarla(*satirlar, ata=None):
        an = time.time()
        monkeypatch.setattr(kl, '_surecler', lambda: [
            (100 + i, (ata or {}).get(i, 1), komut, an + (-500 if once else 500)) for i, (komut, once) in enumerate(satirlar)])
    ayarla()
    return ayarla


@pytest.fixture
def d(tmp_path, surec):
    return tmp_path


def baslar(d):
    try:
        with kl.Kilit(d, 'günlük otomatik', devreder=True):
            return True
    except kl.KilitDolu as e:
        assert 'okunamıyor' in e.sahip
        return False


@pytest.mark.parametrize('ham', HAM.values(), ids=HAM)
@pytest.mark.parametrize('ad', (*CANLI, *KESIT, kl.ISCI, kl.SIRA))
def test_sahipsiz_bozuk_kayit_kenara_alinir_tur_baslar(d, ad, ham):
    (d / ad).write_bytes(ham)
    assert baslar(d)
    assert not (d / ad).exists()
    assert [y.read_bytes() for y in d.glob(ad + '.bozuk-*')] == [ham]        # moved, not deleted


@pytest.mark.parametrize('satirlar,ata', [
    ([(CANLI_TUR, True)], {}),                                               # a live round that may have written it
    ([(None, True)], {}),                                                    # a Python whose command line cannot be read
    ([('python.exe -c import x', True)], {}),                                # nobody can say what this one does
    ([('python.exe klip_agac.py --watch 1 2', True)], {}),                   # watcher whose worker is already gone
    ([(CANLI_TUR, True), ('python.exe -c from multiprocessing', True)], {1: 100}),
])
@pytest.mark.parametrize('ad', (*CANLI, *KESIT, kl.SIRA))
def test_yazan_surec_yasayabilirse_kayit_dokunulmadan_kalir(d, surec, ad, satirlar, ata):
    surec(*satirlar, ata=ata)
    (d / ad).write_bytes(b'\0' * 8)
    assert not baslar(d)
    assert (d / ad).read_bytes() == b'\0' * 8


@pytest.mark.parametrize('hata', [ImportError('psutil yok'), OSError('reddedildi'), RuntimeError('x')])
def test_yoklama_yapilamazsa_kurtarma_yok(d, monkeypatch, hata):
    def bozuk():
        raise hata
    monkeypatch.setattr(kl, '_surecler', bozuk)
    (d / kl.CANLI).write_bytes(b'')
    assert not baslar(d) and (d / kl.CANLI).exists()


def test_kenara_alinamazsa_tur_baslamaz(d, monkeypatch):
    (d / kl.CANLI).write_bytes(b'')
    gercek = os.replace
    monkeypatch.setattr(kl.os, 'replace', lambda a, b: (_ for _ in ()).throw(PermissionError(13, 'x'))
                        if '.bozuk-' in str(b) else gercek(a, b))
    assert not baslar(d) and (d / kl.CANLI).exists()


def test_surekli_calisan_panel_ajani_canli_kaydini_tutmaz_kesit_kaydini_tutar(d, surec):
    satirlar = [(AJAN, True), ('python.exe klip_agac.py --watch 1 2', True), ('python.exe -c from multiprocessing', True),
                (r'pythonw.exe c:\cihan.ai\04-araclar\sayac.py', True),
                (r'c:\a b\python.exe c:\uv\scripts\browser-use.exe --cli-mcp', True)]
    surec(*satirlar, ata={1: 100, 2: 100})
    for ad in CANLI:
        (d / ad).write_bytes(b'')
        assert baslar(d)
    for ad in KESIT:
        (d / ad).write_bytes(b'')
        assert not baslar(d)
        (d / ad).unlink()


@pytest.mark.parametrize('ad', (*CANLI, *KESIT))
def test_kayittan_sonra_baslayan_surec_onu_yazmis_olamaz(d, surec, ad):
    """After a power cut the agent and other rounds are running again, but none of them wrote this file."""
    surec((AJAN, False), (CANLI_TUR, False), (None, False))
    (d / ad).write_bytes(b'\0' * 80)
    assert baslar(d)


@pytest.mark.parametrize('ad', [kl.KESIT, kl.CANLI, kl.ISCI])
def test_yasayan_is_agaci_varken_genel_kilit_alinmaz(d, ad):
    """The cut's, the live round's and the finished-stream round's own processes: each alone keeps the lock closed."""
    kayit = {'pid': os.getpid(), 'dogum': kl.dogum(os.getpid()), 'nesil': 'x', 'bekliyor': True}
    (d / ad).write_text(json.dumps(kayit))
    with pytest.raises(kl.KilitDolu, match='başka bir klip işi'):
        kl.Kilit(d, 'günlük otomatik', devreder=True).al()
    (d / ad).write_text(json.dumps({**kayit, 'dogum': '0'}))        # its process is gone
    assert baslar(d)


def test_okunan_ama_eksik_kayit_kurtarilmaz(d):
    (d / kl.CANLI).write_text(json.dumps({'pid': os.getpid(), 'nesil': 'x'}))
    with pytest.raises(kl.KilitDolu):
        kl.Kilit(d, 'x').al()
    assert (d / kl.CANLI).exists()


def test_gunluk_sirasi_da_kurtarilir_ya_da_dolu_sayilir(d, surec):
    (d / kl.SIRA).write_bytes(b'\0' * 8)
    with kl.GunlukSirasi(d, 'tur'):
        pass
    surec((CANLI_TUR, True))
    (d / kl.SIRA).write_bytes(b'\0' * 8)
    with pytest.raises(kl.KilitDolu, match='okunamıyor'):
        kl.GunlukSirasi(d, 'tur').__enter__()


@pytest.mark.parametrize('kanal', [kl.KESIT_KANALI, kl.CANLI_KANALI], ids=['kesit', 'canli'])
def test_bozuk_butce_ve_istek_turun_her_noktasini_dusurmez(d, kanal):
    for ad in (kanal.butce, kanal.istek):
        (d / ad).write_bytes(b'\0' * 80)
    with kl.Kilit(d, 'günlük otomatik', devreder=True, tur='t'):
        assert kl.DevirNoktasi(d, yetkili=lambda: True).nokta() == 0
    istek = (kl.OncelikIstegi if kanal is kl.KESIT_KANALI else kl.CanliIstegi)(d, 'x')
    istek.birak()


def test_bozuk_butce_kurtarilamasa_da_tur_eskisi_gibi_baslar(d, surec):
    surec((AJAN, True), (CANLI_TUR, True))
    (d / kl.CANLI_KANALI.butce).write_bytes(b'')
    assert baslar(d) and (d / kl.CANLI_KANALI.butce).exists()


def test_kayit_diske_yazilmadan_yerine_konmaz(tmp_path, monkeypatch):
    olay, fsync, replace = [], os.fsync, os.replace
    monkeypatch.setattr(kl.os, 'fsync', lambda fd: (olay.append(('fsync', os.fstat(fd).st_size)), fsync(fd))[1])
    monkeypatch.setattr(kl.os, 'replace', lambda a, b: (olay.append(('replace', pathlib.Path(a).stat().st_size)), replace(a, b))[1])
    kl._yaz_atomik(tmp_path / kl.CANLI, {'pid': 1})
    boy = (tmp_path / kl.CANLI).stat().st_size
    assert olay == [('fsync', boy), ('replace', boy)] and json.loads((tmp_path / kl.CANLI).read_text()) == {'pid': 1}


def test_gercek_surec_listesi_bu_sureci_gosterir():
    pytest.importorskip('psutil')
    satir = next(s for s in kl._surecler() if s[0] == os.getpid())
    assert 'pytest' in satir[2] and 0 < satir[3] <= time.time()


@pytest.mark.parametrize('satir', [
    'Canlı tur atlandı: başka iş çalışıyor ({}); sonraki turda sürer',
    'Başka iş çalışıyor ({}); 60 dk beklendi, kalan yayıncılar bu turda atlandı',
])
def test_kurtarilamayan_kayit_mevcut_alarmi_calar(d, surec, tmp_path, monkeypatch, satir):
    import buyuk_model as bm
    import klip_yayin as ky
    mesajlar = []
    monkeypatch.setattr(ky, 'telegram_gonder', lambda m: mesajlar.append(m) or True)
    monkeypatch.setattr(kg, '_manifest_oku', dict)
    monkeypatch.setattr(bm, 'veri_dizini', lambda: tmp_path / 'bos')
    surec((CANLI_TUR, True))
    (d / kl.CANLI).write_bytes(b'')
    with pytest.raises(kl.KilitDolu) as e:
        kl.Kilit(d, 'x').al()
    kg.tur_sonu(calisma=tmp_path, cikti=lambda s: None, satirlar=[satir.format(e.value.sahip)] * 3, bekliyor=0,
                simdi=time.time(), kayit={})
    assert len(mesajlar) == 1 and 'okunamayan kilit kaydı (yeni tur başlayamıyor): 1' in mesajlar[0]
