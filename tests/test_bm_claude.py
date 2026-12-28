"""Claude stand-in for a full Neon (owner decision 2026-12-27): order, receipts, caps, limits and the CLI transport.

No test starts the real `claude` CLI: `calistirici` fakes the provider, the transport tests run a local Python child.
"""
import json
import pathlib
import subprocess
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import buyuk_model as bm  # noqa: E402
from test_buyuk_model_antigravity import _OK_SEMA, _T0, v4  # noqa: E402,F401

ASTRALI = {'claude_yedek': True}
ACIK = {**ASTRALI, 'astra_gunluk_tavan': 0}               # Astra'nın hakkı yok: sıra Neon'dan doğrudan Claude'a gelir
OPUS, SONNET = 'claude-opus-5-6', 'claude-sonnet-5-6'
NEON_402 = 'HTTP 402: Your prepayment credits are depleted'


def _sogut(vd, saglayici, metin='HTTP 429 quota exhausted', simdi=_T0):
    bm._gercek_kota_kaydet_epoch(saglayici, bm.NEON_MODEL, metin, veri_dizin=vd, simdi=simdi, pano_yaz=False)


def _neon_dolu(vd, simdi=_T0):
    _sogut(vd, 'gemini', NEON_402, simdi)
    _sogut(vd, 'antigravity', simdi=simdi)


class _Kosucu:
    """Fake provider runner: `yanit[saglayici]` is an exception to raise or a reply text."""

    def __init__(self, **yanit):
        self.yanit, self.cagri = yanit, []

    def __call__(self, **kw):
        self.cagri.append((kw['saglayici'], kw['model']))
        y = self.yanit.get(kw['saglayici'], '{"ok":true}')
        if isinstance(y, BaseException):
            raise y
        return y, {'transport': kw['saglayici']}

    @property
    def sira(self):
        return [s for s, _ in self.cagri]


def _cagir(vd, kosucu, rol='komixi_klip_incele', *, simdi=_T0, ayar=ACIK, **kw):
    kw = {'sema': _OK_SEMA, 'onbellek': False, 'retry_bekle_sn': 0, 'yedek_izin': False, 'tek_gonderim': True, **kw}
    return bm.cagir(rol, 'x', veri_dizin=vd, simdi=simdi, calistirici=kosucu, ayar=ayar, **kw)


@pytest.fixture
def video(tmp_path):
    p = tmp_path / 'klip.mp4'
    p.write_bytes(b'video')
    return p


# ------------------------------------------------------------------------------------------------ sıra
def test_neon_dolu_video_cagrisi_claudea_gecer(v4, video):
    _neon_dolu(v4.vd)
    k = _Kosucu()
    r = _cagir(v4.vd, k, medya=[video], gonderim=v4.g)
    assert k.cagri == [('claude', OPUS)]
    assert (r['saglayici'], r['model'], r['yonlendirildi']) == ('claude', OPUS, True)
    assert v4.harcanan() == 0 and v4.sayac() == 1          # bir talep, bir makbuz; ortak deftere yazılmaz


def test_neon_donunce_yine_once_neon(v4, video):
    _neon_dolu(v4.vd)
    k = _Kosucu()
    assert _cagir(v4.vd, k, medya=[video])['saglayici'] == 'claude'
    sonra = _T0 + 8 * 3600                                  # 402 beklemesi (6 sa) bitti
    assert _cagir(v4.vd, k, medya=[video], simdi=sonra)['saglayici'] == 'gemini'
    assert k.sira == ['claude', 'gemini']


@pytest.mark.parametrize('rol', ['komixi_juri_ikinci_neon', 'komixi_juri_ikinci'])
def test_ikinci_koltukta_claude_yok(v4, video, rol):
    """Ölçüm 2026-12-27: Sonnet iyi klibi kötüden ayırmıyor; ikinci koltuk Astra'nın, sonra Neon'undur."""
    _neon_dolu(v4.vd)
    k = _Kosucu()
    with pytest.raises(bm.BuyukModelEngelli) as e:
        _cagir(v4.vd, k, rol, medya=[video])
    assert k.sira == [] and not [s for s in e.value.saglayicilar if s.startswith('claude')]
    assert not bm.claude_devralabilir(rol, ayar=ACIK, veri_dizin=v4.vd, simdi=_T0)
    assert bm.claude_devralabilir('komixi_klip_incele', ayar=ACIK, veri_dizin=v4.vd, simdi=_T0)


def test_astra_koltugu_claudea_dusmez_kopru_sirasi_bozulmaz(v4):
    k = _Kosucu(codex=bm.BuyukModelHatasi('HTTP 429 usage limit reached'))
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, k, 'komixi_juri_ikinci', tercih='astra', ayar=ASTRALI)
    assert k.sira == ['codex']


def test_metin_taramasinda_claude_en_sonda(v4):
    _neon_dolu(v4.vd)
    k = _Kosucu(codex=bm.BuyukModelHatasi('HTTP 429 usage limit reached'))
    r = _cagir(v4.vd, k, 'komixi_vod_tara', yedek_izin=True, tek_gonderim=False, ayar=ASTRALI)
    assert k.sira == ['codex', 'claude'] and r['model'] == SONNET


@pytest.mark.parametrize('ayar', [{}, {'claude_yedek': False}, {'claude_yedek': 1}, {'claude_yedek': 'true'}])
def test_bayrak_acik_degilse_claude_yok(v4, video, ayar):
    _neon_dolu(v4.vd)
    k = _Kosucu()
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, k, medya=[video], ayar=ayar)
    assert k.sira == []


@pytest.mark.parametrize('rol,oncelik', [('haber_denetim', 'news'), ('ses_uret', 'voice'), ('derleme_aciklama', 'news'),
                                         ('izle', 'komixi')])
def test_haber_ve_ses_degismez(v4, rol, oncelik):
    _neon_dolu(v4.vd)
    k = _Kosucu()
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, k, rol, oncelik=oncelik)
    assert k.sira == []


def test_claude_yaniti_neon_donunce_onbellekten_gelmez(v4):
    _neon_dolu(v4.vd)
    k = _Kosucu()
    kw = dict(rol='komixi_vod_tara', onbellek=True, tek_gonderim=False)
    assert _cagir(v4.vd, k, **kw)['saglayici'] == 'claude'
    tekrar = _cagir(v4.vd, k, **kw)                          # Neon hâlâ dolu: Claude yanıtı yinelenmez
    assert (tekrar['saglayici'], tekrar['onbellek'], k.sira) == ('claude', True, ['claude'])
    assert _cagir(v4.vd, k, simdi=_T0 + 8 * 3600, **kw)['saglayici'] == 'gemini'


# ------------------------------------------------------------------------------------------------ makbuz ve bütçe
def test_canli_402_ve_antigravity_kotasi_ayni_cagrida_claudea_gecer(v4, video):
    k = _Kosucu(gemini=bm.BuyukModelHatasi(NEON_402), antigravity=bm.BuyukModelHatasi('HTTP 429 quota exhausted'))
    r = _cagir(v4.vd, k, medya=[video], gonderim=v4.g)
    assert (k.sira, r['saglayici']) == (['gemini', 'antigravity', 'claude'], 'claude')
    assert v4.sayac() == 1                                  # bir talep, bir makbuz
    assert v4.harcanan() == 1                               # 402 iade edildi; yalnız antigravity harcandı
    assert [s for s, *_ in v4.g.geri_verilen] == ['astra']  # günlük hakkı dolu Astra'nın makbuzu geri verildi


def test_gonderim_oncesi_hata_makbuzu_claudea_tasir(v4, video):
    k = _Kosucu(gemini=bm._GonderimOncesiHata('CLI yok'))
    r = _cagir(v4.vd, k, medya=[video], gonderim=v4.g)
    assert (k.sira, r['saglayici']) == (['gemini', 'claude'], 'claude')
    assert (v4.sayac(), v4.harcanan()) == (1, 0)
    # Neon'un makbuzu bir kez alınır, geri verilip yeniden alınmaz; hakkı dolu Astra'nınki geri verilir
    assert [s for s, _ in v4.g.alinan] == ['neon', 'astra'] and [s for s, *_ in v4.g.geri_verilen] == ['astra']


def test_antigravity_alt_tavani_dolu_claude_devralir(v4, video):
    _sogut(v4.vd, 'gemini', NEON_402)
    k = _Kosucu()
    r = _cagir(v4.vd, k, medya=[video], gonderim=v4.g, ayar={**ACIK, 'antigravity_gunluk_tavan': 0})
    assert (k.sira, r['saglayici'], v4.sayac(), v4.harcanan()) == (['claude'], 'claude', 1, 0)


def test_hic_gonderilmeyen_cagri_makbuzu_geri_verir(v4, video):
    k = _Kosucu(gemini=bm._GonderimOncesiHata('yok'), claude=bm._GonderimOncesiHata('yok'))
    with pytest.raises(bm.BuyukModelYerelHata):
        _cagir(v4.vd, k, medya=[video], gonderim=v4.g)
    assert (v4.sayac(), v4.harcanan()) == (0, 0)


def test_claude_sogumadayken_tutulan_makbuz_geri_verilir(v4, video):
    for m in (OPUS, SONNET):
        bm._gercek_kota_kaydet_epoch('claude', m, 'limit', veri_dizin=v4.vd, simdi=_T0, pano_yaz=False)
    k = _Kosucu(gemini=bm._GonderimOncesiHata('yok'))
    with pytest.raises(bm.BuyukModelYerelHata):
        _cagir(v4.vd, k, medya=[video], gonderim=v4.g)
    assert (k.sira, v4.sayac(), v4.harcanan()) == (['gemini'], 0, 0)


def test_neon_defteri_doluyken_claude_kendi_sayacindan_gonderir(v4, video):
    import bm_claude as bc
    ayar = {**ACIK, 'neon_gunluk_tavan': 0}                 # nobody is paused: Neon has only used its own cap up
    assert bm.claude_devralabilir('komixi_klip_incele', ayar=ayar, veri_dizin=v4.vd, simdi=_T0)
    k = _Kosucu()
    r = _cagir(v4.vd, k, medya=[video], gonderim=v4.g, ayar=ayar)
    assert (k.sira, r['saglayici'], v4.sayac(), v4.harcanan(), bc.bugun(v4.vd, _T0)) == (['claude'], 'claude', 1, 0, 1)


@pytest.mark.parametrize('gecis', [True, False], ids=['yeni_defter', 'eski_defter'])
def test_claude_ve_neon_sayaclari_birbirini_azaltmaz(v4, video, tmp_path, gecis):
    """Claude calls once filled the Antigravity sub-cap and blocked the return to Neon until midnight; and Neon calls
    left Claude a third of its own cap."""
    vd = v4.vd if gecis else tmp_path / 'eski'
    vd.mkdir(exist_ok=True)
    ayar, k = {**ACIK, 'claude_gunluk_tavan': 30, 'antigravity_gunluk_tavan': 4}, _Kosucu()
    paylar = {'oncelik_paylari': {'komixi': 1.0}, 'oncelik_tabanlari': dict.fromkeys(('voice', 'news', 'komixi', 'backfill'), 0)}

    def neon():
        return bm.butce_ozeti(veri_dizin=vd, ayar={**ayar, **paylar}, simdi=_T0)['toplam']['neon']

    def cagir(n, simdi=_T0):
        for _ in range(n):
            _cagir(vd, k, medya=[video], ayar={**ayar, **paylar}, simdi=simdi)
    cagir(40)                                               # the API answers; the Neon ledger is half full
    assert (k.sira, neon()) == (['gemini'] * 40, 40)
    _neon_dolu(vd)
    k.cagri.clear()
    cagir(30)                                               # every unit of Claude's own cap is still there
    assert (k.sira, neon()) == (['claude'] * 30, 40)
    assert not bm.claude_devralabilir('komixi_klip_incele', ayar={**ayar, **paylar}, veri_dizin=vd, simdi=_T0)


def test_claude_cagrilari_antigravity_alt_tavanini_doldurmaz(v4, video):
    ayar, k = {**ACIK, 'antigravity_gunluk_tavan': 8}, _Kosucu()
    _neon_dolu(v4.vd)
    for _ in range(10):
        _cagir(v4.vd, k, medya=[video], ayar=ayar)
    (v4.vd / 'kota-soguma.json').unlink()                   # the subscription seat's pause ended, the API's did not
    _sogut(v4.vd, 'gemini', NEON_402)
    k.cagri.clear()
    assert _cagir(v4.vd, k, medya=[video], ayar=ayar)['saglayici'] == 'antigravity' and k.sira == ['antigravity']


@pytest.mark.parametrize('durum', ['api_429', 'antigravity_tavani', 'neon_tavani'])
def test_nobet_gercekten_yanitlayani_soyler(v4, video, tmp_path, monkeypatch, durum):
    """Supervision read cooldowns only and said "Neon" while Claude judged: an ordinary 429 on the API (the subscription
    seat is not tried then), the subscription seat's own cap, or Neon's cap."""
    import klip_gozetim as kg
    import klip_otomatik as ko
    ayar = {**ACIK, **{'antigravity_tavani': {'antigravity_gunluk_tavan': 2}, 'neon_tavani': {'neon_gunluk_tavan': 0}}.get(durum, {})}
    if durum != 'neon_tavani':
        _sogut(v4.vd, 'gemini', NEON_402 if durum == 'antigravity_tavani' else 'HTTP 429 quota exceeded, retry in 5h')
    monkeypatch.setattr(bm, 'veri_dizini', lambda *a: v4.vd)
    monkeypatch.setattr(bm, 'buyuk_model_ayari', lambda *a: dict(ayar))
    monkeypatch.setenv('BUYUK_MODEL_KOMIXI', '1')
    giden, satir = [], []
    monkeypatch.setattr(kg, '_telegram', lambda m: giden.append(m) or True)
    k = _Kosucu()
    while 'claude' not in k.sira:
        _cagir(v4.vd, k, medya=[video], ayar=ayar)
    assert set(k.sira[:-1]) == ({'antigravity'} if durum == 'antigravity_tavani' else set())
    kg.nobet_bildir(calisma=tmp_path, cikti=satir.append, simdi=_T0 + 1)
    kg.butce_gunlugu(satir.append, veri_dizin=v4.vd, simdi=_T0 + 1)
    assert len(giden) == 1 and 'Claude değerlendiriyor' in giden[0]
    bitis = bm.saglayici_soguma_bitisi('gemini', bm.NEON_MODEL, veri_dizin=v4.vd, simdi=_T0)[0] if durum == 'api_429' else None
    bitis = bitis or bm._tarih_epoch(bm._ist_yarin_gece_yarisi_str(_T0))         # its own cap, until midnight; a used-up credit has no end
    assert f'bekleme sonu: {kg._saat(bitis)}' in giden[0]
    assert any('yerine Claude bakıyor' in s for s in satir)
    with monkeypatch.context() as m:
        m.setattr(kg.time, 'time', lambda: _T0 + 1)                              # only the last day's answers name a judge
        assert ko.kalite_ozeti().startswith('Claude izler')
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, k, medya=[video], ayar={**ayar, 'claude_yedek': False}, simdi=_T0 + 2)
    kg.nobet_bildir(calisma=tmp_path, cikti=satir.append, simdi=_T0 + 3)
    assert len(giden) == 2 and 'klipler bekliyor' in giden[1]


def test_claude_gunluk_tavani_ayri_ve_ertesi_gun_acilir(v4, video):
    import bm_claude as bc
    _sogut(v4.vd, 'gemini', NEON_402 + ' try again in 72h')
    _sogut(v4.vd, 'antigravity', 'HTTP 429 quota exhausted, try again in 72h')
    ayar, k = {**ACIK, 'claude_gunluk_tavan': 2}, _Kosucu()
    for _ in range(2):
        _cagir(v4.vd, k, medya=[video], ayar=ayar)
    with pytest.raises(bm.BuyukModelEngelli) as e:
        _cagir(v4.vd, k, medya=[video], ayar=ayar)
    assert e.value.en_erken_sifirlama == '2026-12-20 00:00'
    assert (len(k.cagri), v4.harcanan(), bc.bugun(v4.vd, _T0)) == (2, 0, 2)
    _cagir(v4.vd, k, medya=[video], ayar=ayar, simdi=_T0 + 86400)
    assert len(k.cagri) == 3


@pytest.mark.parametrize('tavan', [-1, True, 'x', 2.5])
def test_gecersiz_claude_tavani_kapali_sayilir(v4, video, tavan):
    _neon_dolu(v4.vd)
    k = _Kosucu()
    with pytest.raises(bm.BuyukModelHatasi):
        _cagir(v4.vd, k, medya=[video], ayar={**ACIK, 'claude_gunluk_tavan': tavan})
    assert k.sira == []


def test_bozuk_claude_sayaci_o_gun_kapali_ertesi_gun_acilir(v4, video):
    import bm_claude as bc
    _sogut(v4.vd, 'gemini', NEON_402 + ' try again in 72h')
    _sogut(v4.vd, 'antigravity', 'HTTP 429 quota exhausted, try again in 72h')
    (v4.vd / bc.SAYAC_AD).write_text('{bozuk', encoding='utf-8')
    k = _Kosucu()
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, k, medya=[video])
    assert k.sira == []
    _cagir(v4.vd, k, medya=[video], simdi=_T0 + 86400)
    assert k.sira == ['claude']


# ------------------------------------------------------------------------------------------------ Claude sınırı
def test_claude_sinirinda_kapali_kalir_ve_yalniz_claude_sogur(v4, video):
    _neon_dolu(v4.vd)
    k = _Kosucu(claude=bm._KotaHatasi('Claude sınırı', cli_metni="You've hit your session limit", bitis=_T0 + 5400,
                                      modeller=(OPUS, SONNET)))
    with pytest.raises(bm.BuyukModelEngelli) as e:
        _cagir(v4.vd, k, medya=[video], gonderim=v4.g)
    assert not isinstance(e.value, bm.BuyukModelButceDoldu)
    assert e.value.en_erken_sifirlama == '2026-12-19 13:30'
    for m in (OPUS, SONNET):
        assert bm.saglayici_soguma_bitisi('claude', m, veri_dizin=v4.vd, simdi=_T0)[0] == _T0 + 5400
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, k, 'komixi_vod_tara', medya=[video])
    assert k.sira == ['claude']                             # soğurken ikinci istek çıkmaz
    k.yanit = {}
    assert _cagir(v4.vd, k, medya=[video], simdi=_T0 + 5401)['saglayici'] == 'claude'


def test_giris_gecersizse_hak_ve_makbuz_geri_doner(v4, video):
    _neon_dolu(v4.vd)
    import bm_claude as bc
    k = _Kosucu(claude=bm._GirisGecersiz('giriş yok', cli_metni='Please run /login', modeller=(OPUS, SONNET)))
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, k, medya=[video], gonderim=v4.g)
    assert (v4.sayac(), v4.harcanan(), bc.bugun(v4.vd, _T0)) == (0, 0, 0)
    bitis = bm.saglayici_soguma_bitisi('claude', OPUS, veri_dizin=v4.vd, simdi=_T0)[0]
    assert 0 < bitis - _T0 <= 3600


def test_claude_gecici_hatasi_asamaya_doner(v4, video):
    _neon_dolu(v4.vd)
    k = _Kosucu(claude=bm.BuyukModelCliHatasi('Claude 529', cli_metni='API Error: 529 overloaded'))
    with pytest.raises(bm.BuyukModelHatasi) as e:
        _cagir(v4.vd, k, medya=[video], gonderim=v4.g)
    assert not isinstance(e.value, bm.BuyukModelEngelli)
    assert (k.sira, v4.sayac(), v4.harcanan()) == (['claude'], 1, 0)


def _sinyalli(monkeypatch, vd, sinyal, yanit='{"ok":true}'):
    """The real call path with the transport replaced: Claude reports its account signal, then answers or fails."""
    import bm_claude as bc
    monkeypatch.setattr(bc, 'komut', lambda: ['claude'])
    _neon_dolu(vd)
    cagri = []

    def calistir(prompt, *, model, sinyal=None, **kw):
        cagri.append(model)
        sinyal(kayit)
        if isinstance(yanit, BaseException):
            raise yanit
        return yanit, {'transport': 'claude-cli'}
    kayit = sinyal
    monkeypatch.setattr(bc, 'calistir', calistir)
    return bc, cagri


UCRETLI = {'ucretli': True, 'uyari': {}}


def test_ucretli_ek_kullanim_claudei_sahip_acana_kadar_kapatir(v4, video, monkeypatch):
    bc, cagri = _sinyalli(monkeypatch, v4.vd, UCRETLI)
    assert _cagir(v4.vd, None, medya=[video])['saglayici'] == 'claude'      # the paid answer itself is kept
    assert bc.ucretli_kapali(v4.vd)
    for sonra in (_T0 + 60, _T0 + 8 * 86400, _T0 + 90 * 86400):             # no reset time reopens it
        _neon_dolu(v4.vd, sonra)
        assert not bm.claude_devralabilir('komixi_klip_incele', ayar=ACIK, veri_dizin=v4.vd, simdi=sonra)
        with pytest.raises(bm.BuyukModelEngelli) as e:
            _cagir(v4.vd, None, medya=[video], simdi=sonra)
        assert e.value.saglayicilar[f'claude/{OPUS}']['durum'] == 'ucretli_kapali'
    assert len(cagri) == 1
    bc.ucretli_ac(v4.vd)
    assert bc.ucretli_kapali(v4.vd) is None
    sonra = _T0 + 91 * 86400
    _neon_dolu(v4.vd, sonra)
    assert _cagir(v4.vd, None, medya=[video], simdi=sonra)['saglayici'] == 'claude'


def test_ucretli_yanit_sema_hatasinda_ikinci_ucretli_cagri_yapmaz(v4, video, monkeypatch):
    bc, cagri = _sinyalli(monkeypatch, v4.vd, UCRETLI, yanit='json degil')
    with pytest.raises(bm.BuyukModelHatasi):
        _cagir(v4.vd, None, medya=[video], tek_gonderim=False)
    assert len(cagri) == 1 and bc.ucretli_kapali(v4.vd)
    bc.ucretli_ac(v4.vd)                                                    # reopening leaves no pause of the closing behind
    for model in (OPUS, SONNET):
        assert bm.saglayici_musait('claude', model, veri_dizin=v4.vd, simdi=_T0 + 60)


def test_yeniden_acma_gercek_beklemeyi_silmez(v4, video, monkeypatch):
    bc, _ = _sinyalli(monkeypatch, v4.vd, UCRETLI, yanit='json degil')
    bm._gercek_kota_kaydet_epoch('claude', SONNET, 'limit', veri_dizin=v4.vd, simdi=_T0, pano_yaz=False, bitis=_T0 + 9000)
    with pytest.raises(bm.BuyukModelHatasi):
        _cagir(v4.vd, None, medya=[video], tek_gonderim=False)
    bc.ucretli_ac(v4.vd)
    assert bm.saglayici_soguma_bitisi('claude', SONNET, veri_dizin=v4.vd, simdi=_T0 + 60)[0] == _T0 + 9000


def test_ucretli_isaret_hatali_yanitta_da_kapatir(v4, video, monkeypatch):
    bc, _ = _sinyalli(monkeypatch, v4.vd, UCRETLI, yanit=bm.BuyukModelCliHatasi('patladı', cli_metni='patladı'))
    with pytest.raises(bm.BuyukModelHatasi):
        _cagir(v4.vd, None, medya=[video])
    assert bc.ucretli_kapali(v4.vd)


@pytest.mark.parametrize('engel', ['kilit_mesgul', 'disk'])
def test_ucretli_isareti_kilit_mesgulken_de_claudei_kapatir(v4, video, monkeypatch, engel):
    """Para önce: kaydın kilidini başka süreç tutsa da ücretli kullanımdan sonra ikinci çağrı gitmez."""
    import bm_depo
    bc, cagri = _sinyalli(monkeypatch, v4.vd, UCRETLI)
    yol, asil, denenen = v4.vd / bc.UCRETLI_AD, bm_depo.kilitli_guncelle, []

    def guncelle(hedef, fn, **kw):
        if hedef != yol:
            return asil(hedef, fn, **kw)
        denenen.append(1)
        if engel == 'disk':
            raise OSError('disk')
        return asil(hedef, fn, bekle_sn=0)                                  # the real lock, without the ten-second wait
    monkeypatch.setattr(bm_depo, 'kilitli_guncelle', guncelle)
    with bm_depo.kilit(bm_depo.kilit_yolu(yol), bekle_sn=0):
        assert _cagir(v4.vd, None, medya=[video])['saglayici'] == 'claude'
        assert denenen and bc.ucretli_kapali(v4.vd)['kapali'] is True
    _neon_dolu(v4.vd, _T0 + 60)
    with pytest.raises(bm.BuyukModelEngelli) as e:
        _cagir(v4.vd, None, medya=[video], simdi=_T0 + 60)
    assert e.value.saglayicilar[f'claude/{OPUS}']['durum'] == 'ucretli_kapali' and len(cagri) == 1


def test_ucretli_kaydi_okunamazsa_claude_kapali_sayilir(v4, video):
    import bm_claude as bc
    _neon_dolu(v4.vd)
    assert bc.ucretli_kapali(v4.vd) is None
    (v4.vd / bc.UCRETLI_AD).write_text('{bozuk', encoding='utf-8')
    assert bc.ucretli_kapali(v4.vd)
    k = _Kosucu()
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, k, medya=[video])
    assert k.cagri == []


@pytest.mark.parametrize('ham', ['{}', '', '[]', 'null', '{"kapali": true', '{"kapali": 0}', '{"kapali": null}',
                                 '{"kapali": "false"}', '{"surum": 1}'])
def test_ucretli_kaydinda_acikca_acik_yazmayan_her_sey_kapalidir(tmp_path, ham):
    import bm_claude as bc
    (tmp_path / bc.UCRETLI_AD).write_text(ham, encoding='utf-8')
    assert bc.ucretli_kapali(tmp_path)['neden'] == 'kayıt okunamadı'
    bc.ucretli_kapat(tmp_path, 'deneme', _T0)
    assert (bc.ucretli_kapali(tmp_path)['neden'], bc.ucretli_kapali(tmp_path)['zaman']) == ('deneme', bm._utc_iso(_T0))
    bc.ucretli_ac(tmp_path, _T0)
    assert bc.ucretli_kapali(tmp_path) is None


def test_limit_uyarisi_claudei_pencere_sonuna_kadar_bekletir(v4, video, monkeypatch):
    bitis = _T0 + 3 * 3600
    bc, cagri = _sinyalli(monkeypatch, v4.vd, {'ucretli': False, 'uyari': {OPUS: bitis, SONNET: bitis}})
    assert _cagir(v4.vd, None, medya=[video])['saglayici'] == 'claude'      # the answer itself is kept
    assert bc.ucretli_kapali(v4.vd) is None
    for model in (OPUS, SONNET):
        assert bm.saglayici_soguma_bitisi('claude', model, veri_dizin=v4.vd, simdi=_T0)[0] == bitis
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, None, medya=[video], simdi=_T0 + 60)
    _neon_dolu(v4.vd, bitis + 60)
    assert _cagir(v4.vd, None, medya=[video], simdi=bitis + 60)['saglayici'] == 'claude' and len(cagri) == 2


def test_uyari_sonrasi_bicim_tekrari_gonderilmez_ve_bekleme_kisalmaz(v4, video, monkeypatch):
    bitis = _T0 + 30 * 3600
    _, cagri = _sinyalli(monkeypatch, v4.vd, {'ucretli': False, 'uyari': {OPUS: bitis, SONNET: bitis}},
                         yanit='json degil')
    pano = v4.vd / 'kota.py'
    pano.write_text("import pathlib; pathlib.Path(__file__).with_name('pano-yazildi').touch()", encoding='utf-8')
    monkeypatch.setenv('KOTA_PY_YOLU', str(pano))
    with pytest.raises(bm.BuyukModelHatasi):
        _cagir(v4.vd, None, medya=[video], tek_gonderim=False)
    assert len(cagri) == 1 and not (v4.vd / 'pano-yazildi').exists()        # our own pause is not a real limit
    assert bm.saglayici_soguma_bitisi('claude', OPUS, veri_dizin=v4.vd, simdi=_T0)[0] == bitis


def test_ucretli_komutu_durumu_soyler_ve_yalniz_acik_istekle_acar(v4, capsys, monkeypatch):
    import bm_claude as bc
    monkeypatch.setenv('BUYUK_MODEL_VERI_DIZINI', str(v4.vd))
    bc.ucretli_kapat(v4.vd, 'deneme', _T0)
    assert bc.ana(['durum']) == 0 and 'kapalı' in capsys.readouterr().out
    assert bc.ucretli_kapali(v4.vd)
    assert bc.ana(['ucretli-ac']) == 0 and 'açıldı' in capsys.readouterr().out
    assert bc.ucretli_kapali(v4.vd) is None
    assert bc.ana(['durum']) == 0 and 'açık' in capsys.readouterr().out
    (v4.vd / bc.UCRETLI_AD).write_text('{}', encoding='utf-8')
    cikti = (bc.ana(['durum']), capsys.readouterr().out)[1]
    assert 'okunamadı' in cikti and 'görüldü' not in cikti


@pytest.mark.parametrize('metin,beklenen', [
    ("You've hit your session limit · resets 3pm (Europe/Istanbul)", _T0 + 3 * 3600),
    ("You've hit your limit · resets 12:30pm (Europe/Istanbul)", _T0 + 1800),
    ("You've hit your limit · resets 11am (Europe/Istanbul)", _T0 + 23 * 3600),
    ("You've hit your weekly limit · resets Dec 23, 10am (Europe/Istanbul)", _T0 + 4 * 86400 - 2 * 3600),
    ("You've hit your weekly limit · resets Dec 23 at 10:15am (Europe/Istanbul)", _T0 + 4 * 86400 - 2 * 3600 + 900),
    (f'Claude AI usage limit reached|{int(_T0) + 4000}', _T0 + 4000),
    ('usage limit, try again in 90m', _T0 + 5400),
    ("You've hit your limit", None),
    ("You've hit your limit · resets 45pm (Mars/Base)", None),
])
def test_sinir_metninden_bitis(metin, beklenen):
    import bm_claude as bc
    assert bc.sinir_bitisi(metin, _T0) == beklenen


# ------------------------------------------------------------------------------------------------ taşıma
_COCUK = r'''
import json, os, pathlib, sys
d = pathlib.Path(__file__).parent
(d / "argv.json").write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
(d / "env.json").write_text(json.dumps(dict(os.environ)), encoding="utf-8")
(d / "stdin.jsonl").write_bytes(sys.stdin.buffer.read())
(d / "cwd.txt").write_text(os.getcwd(), encoding="utf-8")
(d / "kosu.txt").open("a").write("x")
cevap = json.loads((d / "cevap.json").read_text(encoding="utf-8"))
for o in cevap.get("once", []):
    print(json.dumps(o), flush=True)
if cevap.get("uyu"):
    import time; time.sleep(cevap["uyu"])
for o in cevap["olaylar"]:
    print(o if isinstance(o, str) else json.dumps(o, ensure_ascii=False), flush=True)
sys.stderr.write(cevap.get("stderr", ""))
sys.exit(cevap.get("kod", 0))
'''


def _olaylar(metin='{"ok":true}', model=OPUS, **sonuc):
    return [{'type': 'system', 'subtype': 'init', 'model': model},
            {'type': 'assistant', 'message': {'model': model, 'content': [{'type': 'text', 'text': metin}]}},
            {'type': 'result', 'subtype': 'success', 'is_error': False, 'result': metin, 'num_turns': 1,
             'usage': {'input_tokens': 10, 'output_tokens': 5}, **sonuc}]


@pytest.fixture
def cli(tmp_path, monkeypatch):
    import bm_claude as bc
    d = tmp_path / 'sahte-cli'
    d.mkdir()
    (d / 'cocuk.py').write_text(_COCUK, encoding='utf-8')
    monkeypatch.setattr(bc, 'komut', lambda: [sys.executable, str(d / 'cocuk.py')])

    def ayarla(olaylar=None, **ek):
        (d / 'cevap.json').write_text(json.dumps({'olaylar': _olaylar() if olaylar is None else olaylar, **ek}),
                                      encoding='utf-8')
    ayarla()
    return type('Cli', (), {'d': d, 'ayarla': staticmethod(ayarla), 'bc': bc,
                            'oku': staticmethod(lambda ad: json.loads((d / ad).read_text(encoding='utf-8')))})


def _icerik(cli):
    satirlar = (cli.d / 'stdin.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(satirlar) == 1
    mesaj = json.loads(satirlar[0])
    assert (mesaj['type'], mesaj['message']['role']) == ('user', 'user')
    return mesaj['message']['content']


def test_tasima_abonelikle_yalitilmis_kosar(cli, monkeypatch):
    monkeypatch.delenv('CLAUDE_CODE_OAUTH_TOKEN', raising=False)
    for k in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL', 'CLAUDE_CODE_USE_BEDROCK',
              'GEMINI_API_KEY', 'CLAUDECODE'):
        monkeypatch.setenv(k, 'sahte-deger')
    metin, meta = cli.bc.calistir('istem', model=OPUS, medyalar=[], gorseller=[], timeout=30)
    assert metin == '{"ok":true}'
    assert (meta['transport'], meta['model_id'], meta['usage']['output_tokens']) == ('claude-cli', OPUS, 5)
    argv, env = cli.oku('argv.json'), cli.oku('env.json')
    assert argv[argv.index('--model') + 1] == OPUS
    assert argv[argv.index('--tools') + 1] == '' and argv[argv.index('--setting-sources') + 1] == ''
    for bayrak in ('-p', '--safe-mode', '--strict-mcp-config', '--no-session-persistence', '--disable-slash-commands',
                   '--no-chrome', '--verbose'):
        assert bayrak in argv
    assert '--bare' not in argv and not any('fallback' in a for a in argv)
    assert 'istem' not in ' '.join(argv)                    # istem komut satırında görünmez
    assert not [k for k in env if k.upper().startswith(('ANTHROPIC', 'CLAUDE', 'GEMINI'))]
    cwd = pathlib.Path((cli.d / 'cwd.txt').read_text(encoding='utf-8'))
    assert cwd != pathlib.Path.cwd() and not cwd.exists()   # geçici klasör, iş bitince kalkar
    assert [b['type'] for b in _icerik(cli)] == ['text']


def test_tasima_baska_modelin_yanitini_kabul_etmez(cli):
    cli.ayarla(_olaylar(model='claude-haiku-5-5'))
    with pytest.raises(bm.BuyukModelCliHatasi, match='model'):
        cli.bc.calistir('x', model=OPUS, medyalar=[], gorseller=[], timeout=30)


def test_tasima_tarihli_model_adini_kabul_eder(cli):
    cli.ayarla(_olaylar(model=OPUS + '-20261101'))
    assert cli.bc.calistir('x', model=OPUS, medyalar=[], gorseller=[], timeout=30)[0] == '{"ok":true}'


@pytest.mark.parametrize('sonuc,kod,sinif', [
    ({'is_error': True, 'result': "You've hit your session limit · resets 3pm (Europe/Istanbul)"}, 1, '_KotaHatasi'),
    ({'is_error': True, 'result': 'API Error', 'api_error_status': 429}, 1, 'BuyukModelCliHatasi'),
    ({'is_error': True, 'result': 'Not logged in · Please run /login'}, 1, '_GirisGecersiz'),
    ({'is_error': True, 'result': 'API Error: 529 overloaded', 'api_error_status': 529}, 1, 'BuyukModelCliHatasi'),
    ({'subtype': 'error_during_execution', 'is_error': True, 'result': None}, 1, 'BuyukModelCliHatasi'),
])
def test_tasima_hata_siniflari(cli, sonuc, kod, sinif):
    cli.ayarla(_olaylar(**sonuc), kod=kod)
    with pytest.raises(bm.BuyukModelCliHatasi) as e:
        cli.bc.calistir('x', model=OPUS, medyalar=[], gorseller=[], timeout=30)
    assert type(e.value).__name__ == sinif


def test_tasima_sinir_olayindan_bitis_saatini_alir(cli):
    olay = {'type': 'rate_limit_event', 'rate_limit_info': {'status': 'rejected', 'resetsAt': 4102444800}}
    cli.ayarla([olay, *_olaylar(is_error=True, result="You've hit your Opus limit")], kod=1)
    with pytest.raises(bm._KotaHatasi) as e:
        cli.bc.calistir('x', model=OPUS, medyalar=[], gorseller=[], timeout=30)
    assert (e.value.bitis, tuple(e.value.modeller)) == (4102444800, (OPUS,))


def test_tasima_modelin_yankiladigi_limit_sozu_kota_sayilmaz(cli):
    metin = '{"ok":true,"not":"429 usage limit, hit your limit"}'
    cli.ayarla(_olaylar(metin))
    assert cli.bc.calistir('x', model=OPUS, medyalar=[], gorseller=[], timeout=30)[0] == metin


# Field names and values as `claude` 2.1.353 really prints them (measured 2026-12-27); its built-in schema text names
# `allowed_warning` as "past a warning threshold" and the per-window block `unifiedWindows`.
_GERCEK_SINIR = {'status': 'allowed', 'resetsAt': 4102444800, 'rateLimitType': 'five_hour', 'overageStatus': 'rejected',
                 'overageDisabledReason': 'org_level_disabled', 'isUsingOverage': False,
                 'unifiedWindows': {'five_hour': {'utilization': 0.72, 'resetsAt': 4102444800, 'status': 'allowed'},
                                    'seven_day': {'utilization': 0.4, 'resetsAt': 4102999999, 'status': 'allowed'}}}


@pytest.mark.parametrize('degisen,beklenen', [
    ({}, None),
    ({'isUsingOverage': True}, {'ucretli': True, 'uyari': {}}),
    ({'status': 'allowed_warning'}, {'ucretli': False, 'uyari': dict.fromkeys((OPUS, SONNET), 4102444800)}),
    ({'status': 'allowed_warning', 'rateLimitType': 'seven_day_opus'}, {'ucretli': False, 'uyari': {OPUS: 4102444800}}),
    ({'unifiedWindows': {'five_hour': {'utilization': 0.5, 'resetsAt': 4102444800, 'status': 'allowed'},
                         'seven_day': {'utilization': 0.9, 'resetsAt': 4102999999, 'status': 'allowed_warning'}}},
     {'ucretli': False, 'uyari': dict.fromkeys((OPUS, SONNET), 4102999999)}),
    ({'unifiedWindows': {'five_hour': {'resetsAt': 4102444800, 'status': 'allowed_warning'},
                         'seven_day_opus': {'resetsAt': 4102999999, 'status': 'allowed_warning'}}},
     {'ucretli': False, 'uyari': {OPUS: 4102999999, SONNET: 4102444800}}),       # each model waits for its own window
])
def test_tasima_hesap_isaretini_yanittan_once_bildirir(cli, degisen, beklenen):
    olay = {'type': 'rate_limit_event', 'rate_limit_info': {**_GERCEK_SINIR, **degisen}}
    for sonuc in ({}, {'is_error': True, 'result': 'API Error: 500'}):
        gorulen = []
        cli.ayarla([olay, *_olaylar(**sonuc)], kod=1 if sonuc else 0)
        try:
            cli.bc.calistir('x', model=OPUS, medyalar=[], gorseller=[], timeout=30, sinyal=gorulen.append)
        except bm.BuyukModelHatasi:
            assert sonuc
        assert gorulen == ([beklenen] if beklenen else [])


def test_tasima_zaman_asimi_sinirli(cli):
    import subprocess
    import time
    cli.ayarla(uyu=30)
    t = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        cli.bc.calistir('x', model=OPUS, medyalar=[], gorseller=[], timeout=2)
    assert time.monotonic() - t < 15


@pytest.mark.parametrize('tek', [True, False], ids=['tek_gonderim', 'tekrarli'])
@pytest.mark.parametrize('sinir', ['ucretli', 'uyari'])
def test_zaman_asiminda_yarim_ciktidaki_hesap_isareti_kaybolmaz(v4, cli, video, monkeypatch, sinir, tek):
    """The run hangs after its account line: paid use still closes Claude, a warning still pauses it, no retry."""
    import time
    simdi = time.time()
    _neon_dolu(v4.vd, simdi)
    monkeypatch.setattr(cli.bc, 'icerik_hazirla', lambda *a: ([{'type': 'text', 'text': 'x'}], True))
    ek = {'isUsingOverage': True} if sinir == 'ucretli' else {'status': 'allowed_warning'}
    cli.ayarla(once=[{'type': 'rate_limit_event', 'rate_limit_info': {**_GERCEK_SINIR, 'resetsAt': int(simdi) + 9000, **ek}}], uyu=60)
    with pytest.raises(bm.BuyukModelHatasi):
        _cagir(v4.vd, None, medya=[video], timeout=2, tek_gonderim=tek, simdi=simdi)
    assert (cli.d / 'kosu.txt').read_text() == 'x'
    bekleme = bm.saglayici_soguma_bitisi('claude', OPUS, veri_dizin=v4.vd, simdi=simdi)[0]
    if sinir == 'ucretli':
        assert cli.bc.ucretli_kapali(v4.vd) and bekleme is None
    else:
        assert cli.bc.ucretli_kapali(v4.vd) is None and bekleme == int(simdi) + 9000


def test_tasima_yalniz_ses_girdisini_gondermeden_reddeder(cli, tmp_path):
    ses = tmp_path / 'ses.wav'
    ses.write_bytes(b'x')
    with pytest.raises(bm._GonderimOncesiHata, match='ses'):
        cli.bc.calistir('x', model=OPUS, medyalar=[ses], gorseller=[], timeout=30)
    assert not (cli.d / 'argv.json').exists()


def test_tasima_cli_yoksa_gonderim_oncesi_hata(monkeypatch, tmp_path):
    import bm_claude as bc
    monkeypatch.setenv('BUYUK_MODEL_CLAUDE_BIN', str(tmp_path / 'yok.exe'))
    with pytest.raises(bm._GonderimOncesiHata):
        bc.calistir('x', model=OPUS, medyalar=[], gorseller=[], timeout=30)


def test_tasima_yalniz_izinli_modeli_kosar(cli):
    with pytest.raises(bm._GonderimOncesiHata):
        cli.bc.calistir('x', model='claude-opus-5-5', medyalar=[], gorseller=[], timeout=30)


def _ffmpeg():
    import shutil
    try:
        yol = bm.ffmpeg_yolu()
    except bm.BuyukModelHatasi:
        return None
    return yol if pathlib.Path(yol).is_file() or shutil.which(yol) else None


@pytest.mark.parametrize('boyut,sure', [('270x480', 20), ('480x270', 75)])
def test_tasima_videoyu_saatli_karelere_cevirir_ve_ses_yok_der(cli, tmp_path, boyut, sure):
    """Üç dikey şeridin parlaklığı onlar, birler ve kesir: karolar, metinde yazan anın karesini göstermeli."""
    import base64
    import io
    import subprocess
    ff = _ffmpeg()
    if ff is None:
        pytest.skip('ffmpeg yok')
    np, Image = pytest.importorskip('numpy'), pytest.importorskip('PIL.Image')
    klip = tmp_path / 'saat.mp4'
    subprocess.run([ff, '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
                    f"color=c=black:s={boyut}:r=15:d={sure},"
                    "geq=lum='16+if(lt(X,W/3),20*floor((T+0.001)/10),if(lt(X,2*W/3),20*floor(mod(T+0.001,10)),"
                    "200*mod(T+0.001,1)))':cb=128:cr=128",
                    '-pix_fmt', 'yuv420p', str(klip)], check=True, timeout=120)
    gorulen = []
    cli.bc.calistir('SON-ISTEM', model=OPUS, medyalar=[klip], gorseller=[], timeout=60, dikis=gorulen.append)
    assert gorulen and all(g == [klip] for g in gorulen)
    icerik = _icerik(cli)
    metin = '\n'.join(b['text'] for b in icerik if b['type'] == 'text')
    assert 'NO AUDIO' in metin and 'SON-ISTEM' in metin
    gorsel = [b for b in icerik if b['type'] == 'image']
    assert 1 <= len(gorsel) <= 5
    planlar = cli.bc.kare_plani(sure, *map(int, boyut.split('x')))
    assert planlar.adet <= 49 and planlar.saniyeler[0] == 0 and planlar.saniyeler[-1] <= sure
    n = 0
    for s, blok in enumerate(gorsel):
        im = Image.open(io.BytesIO(base64.b64decode(blok['source']['data']))).convert('L')
        assert max(im.size) <= 1568
        a = np.asarray(im, dtype=float)
        for i, sn in enumerate(planlar.saniyeler[s * planlar.sutun * planlar.satir:][:planlar.sutun * planlar.satir]):
            y, x = divmod(i, planlar.sutun)
            karo = a[y * planlar.yukseklik:(y + 1) * planlar.yukseklik, x * planlar.genislik:(x + 1) * planlar.genislik]
            orta, w = karo[karo.shape[0] * 2 // 5:karo.shape[0] * 3 // 5] * 219 / 255, karo.shape[1]
            onlar, birler, kesir = (orta[:, w * a // 100:w * (a + 14) // 100].mean() for a in (10, 43, 76))
            okunan = round(onlar / 20) * 10 + round(birler / 20) + kesir / 200
            assert abs(okunan - sn) < 0.1, (sn, okunan)
            assert f'{sn:g}s' in metin
            n += 1
    assert n == planlar.adet


def _codex_kosucu(monkeypatch, metin='{"ok":true}'):
    """Replaces only the Codex process; ffmpeg runs for real. Keeps what Codex would have seen."""
    gorulen, asil = {}, bm.subprocess.run

    def run(cmd, **kw):
        if cmd[0] != 'sahte-codex':
            return asil(cmd, **kw)
        dosyalar = [pathlib.Path(cmd[i + 1]) for i, a in enumerate(cmd) if a == '-i']
        gorulen.update(istem=kw['input'], dosyalar=dosyalar, icerik=[d.read_bytes() for d in dosyalar],
                       cwd=pathlib.Path(kw['cwd']), kum=cmd[cmd.index('--sandbox') + 1])
        olay = {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': metin}}
        return bm.subprocess.CompletedProcess(cmd, 0, json.dumps(olay) + '\n', '')
    monkeypatch.setattr(bm, 'codex_komutu', lambda: ['sahte-codex'])
    monkeypatch.setattr(bm.subprocess, 'run', run)
    return gorulen


def test_codex_videoyu_claude_ile_ayni_saatli_karelerle_gorur_ve_ses_yok_denir(cli, tmp_path, monkeypatch):
    ff = _ffmpeg()
    if ff is None:
        pytest.skip('ffmpeg yok')
    import base64
    import subprocess
    klip, kare = tmp_path / 'k.mp4', tmp_path / 'kolaj.png'
    kare.write_bytes(b'\x89PNG\r\n\x1a\nkolaj')
    subprocess.run([ff, '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc=s=270x480:r=10:d=20',
                    '-pix_fmt', 'yuv420p', str(klip)], check=True, timeout=120)
    gorulen, dikisler = _codex_kosucu(monkeypatch), []
    metin, bilgi = bm._codex_cli_calistir('SON-ISTEM', medyalar=[klip], gorseller=[kare], sema=_OK_SEMA, timeout=60,
                                          dikis=lambda y: dikisler.append((list(y), bool(gorulen))))
    assert (metin, bilgi, gorulen['kum']) == ('{"ok":true}', {'ses_dinlenmedi': True}, 'read-only')
    assert dikisler == [([klip, kare], False)] * 2                       # before the frames are cut and before the spawn
    istem, dosyalar = gorulen['istem'], gorulen['dosyalar']
    assert 'NO AUDIO' in istem and 'SON-ISTEM' in istem and dosyalar[-1] == kare and len(dosyalar) == 3
    assert not any(d.is_relative_to(gorulen['cwd']) or d.exists() for d in dosyalar[:-1])  # not in its folder, cleaned up
    cli.bc.calistir('SON-ISTEM', model=OPUS, medyalar=[klip], gorseller=[], timeout=60)
    claude = _icerik(cli)
    assert [base64.b64decode(b['source']['data']) for b in claude if b['type'] == 'image'] == gorulen['icerik'][:-1]
    for n, b in enumerate((b for b in claude if b['type'] == 'text' and ', sheet ' in b['text']), 1):
        assert f"Attached image {n}: {b['text']}" in istem


def test_codex_videosuz_istemi_ve_gorselleri_degistirmez(monkeypatch, tmp_path):
    g = tmp_path / 'g.png'
    g.write_bytes(b'x')
    gorulen = _codex_kosucu(monkeypatch)
    assert bm._codex_cli_calistir('ISTEM', gorseller=[g])[1] == {}
    assert (gorulen['istem'], gorulen['dosyalar']) == ('ISTEM', [g])


def test_codex_kare_cikaramazsa_gonderilmemis_sayilir(monkeypatch, tmp_path):
    bozuk = tmp_path / 'bozuk.mp4'
    bozuk.write_bytes(b'video')
    gorulen = _codex_kosucu(monkeypatch)
    with pytest.raises(bm._GonderimOncesiHata):
        bm._codex_cli_calistir('ISTEM', medyalar=[bozuk])
    assert gorulen == {}


# ------------------------------------------------------------------------------------------------ nöbet: klibe kim bakıyor
def test_nobet_zincirde_gercekten_bakani_soyler_taramayla_degismez(v4, video, tmp_path, monkeypatch):
    import klip_gozetim as kg
    import klip_otomatik as ko
    _uzun_neon_dolu(v4.vd)
    ayar = {**ASTRALI, 'claude_gunluk_tavan': 4}
    monkeypatch.setattr(bm, 'veri_dizini', lambda *a: v4.vd)
    monkeypatch.setattr(bm, 'buyuk_model_ayari', lambda *a: dict(ayar))
    monkeypatch.setenv('BUYUK_MODEL_KOMIXI', '1')
    giden, k = [], _Kosucu()
    monkeypatch.setattr(kg, '_telegram', lambda m: giden.append(m) or True)

    def an(t, rol='komixi_klip_incele', **kw):
        giden.clear()
        try:
            _cagir(v4.vd, k, rol, simdi=_T0 + t, ayar=ayar, **kw)
        except bm.BuyukModelEngelli:
            pass
        kg.nobet_bildir(calisma=tmp_path, cikti=lambda s: None, simdi=_T0 + t + 1)
        return giden[0] if giden else ''

    def log(t):
        satir = []
        kg.butce_gunlugu(satir.append, veri_dizin=v4.vd, simdi=_T0 + t)
        with monkeypatch.context() as m:
            m.setattr(kg.time, 'time', lambda: _T0 + t)
            return satir[-1], ko.kalite_ozeti()

    ilk = an(10, medya=[video])
    assert 'klipleri Astra değerlendiriyor' in ilk and 'ikinci hakem Claude' in ilk and 'bekliyor' not in ilk
    satir, ozet = log(12)
    assert 'yerine Astra bakıyor, ikinci hakem Claude (bugün 0/4)' in satir and ozet.startswith('Astra izler')
    assert an(20, 'komixi_zirve_proxy', medya=[video]) == an(30, 'komixi_vod_tara', yedek_izin=True) == ''
    assert [s for s, _ in k.cagri] == ['codex', 'codex', 'codex']             # both scans answered, neither is news
    bm._gercek_kota_kaydet_epoch('codex', bm.ASTRA_MODEL, 'usage limit', veri_dizin=v4.vd, simdi=_T0 + 40, pano_yaz=False,
                                 bitis=_T0 + 7200)
    assert 'Astra da kullanılamıyor, klipleri Claude değerlendiriyor' in an(50, medya=[video])
    assert log(52)[1].startswith('Claude izler')
    donus = an(7300, medya=[video])
    assert 'klipleri Astra değerlendiriyor' in donus and 'bekliyor' not in donus
    for t in (7310, 7320, 7325):                                                 # Claude's own cap runs out
        _cagir(v4.vd, k, 'komixi_juri_ikinci_claude', tercih='claude', simdi=_T0 + t, ayar=ayar)
    gece = kg._saat(bm._tarih_epoch(bm._ist_yarin_gece_yarisi_str(_T0)))
    assert kg._ikinci_hakem(bm, v4.vd, _T0 + 7330, 'astra') == (
        f"Astra'nın geçirdiği klipler ikinci hakem Claude'u bekliyor: Claude şu an kullanılamıyor (dönüş: {gece}).")
    bm._gercek_kota_kaydet_epoch('codex', bm.ASTRA_MODEL, 'usage limit', veri_dizin=v4.vd, simdi=_T0 + 7340, pano_yaz=False,
                                 bitis=_T0 + 9000)
    assert 'klipler bekliyor' in an(7350, medya=[video])


def test_ucretli_kapaninca_astranin_oyu_olan_kliplerin_bekledigi_de_soylenir(v4, video, tmp_path, monkeypatch):
    import klip_gozetim as kg
    _uzun_neon_dolu(v4.vd)
    monkeypatch.setattr(bm, 'veri_dizini', lambda *a: v4.vd)
    monkeypatch.setattr(bm, 'buyuk_model_ayari', lambda *a: dict(ASTRALI))
    giden = []
    monkeypatch.setattr(kg, '_telegram', lambda m: giden.append(m) or True)
    _cagir(v4.vd, _Kosucu(), medya=[video], ayar=ASTRALI)
    kg.nobet_bildir(calisma=tmp_path, cikti=lambda s: None, simdi=_T0 + 1)
    import bm_claude as bc
    import bm_depo
    bm_depo.yaz_atomik(v4.vd / bc.UCRETLI_AD, {'kapali': True, 'zaman': 'x'})
    kg.nobet_bildir(calisma=tmp_path, cikti=lambda s: None, simdi=_T0 + 2)
    assert len(giden) == 2 and 'ücretli ek kullanıma geçti' in giden[1]
    assert "Astra'nın geçirdiği klipler ikinci hakem Claude'u bekliyor" in giden[1] and 'dönüş:' not in giden[1]
    assert kg.degerlendiren(bm, v4.vd, _T0 + 3)[0] == 'astra'


@pytest.mark.parametrize('astra_dolu', [False, True])
def test_ucretli_kapaninca_astra_musaitse_kimse_yok_denmez(v4, video, tmp_path, monkeypatch, astra_dolu):
    import bm_claude as bc
    import bm_depo
    import klip_gozetim as kg
    _uzun_neon_dolu(v4.vd)
    monkeypatch.setattr(bm, 'veri_dizini', lambda *a: v4.vd)
    monkeypatch.setattr(bm, 'buyuk_model_ayari', lambda *a: dict(ASTRALI))
    monkeypatch.setattr(bm, 'codex_komutu', lambda: ['sahte-codex'])                          # Codex kurulu olmayan makine
    giden = []
    monkeypatch.setattr(kg, '_telegram', lambda m: giden.append(m) or True)
    _cagir(v4.vd, _Kosucu(), medya=[video], ayar={**ASTRALI, 'astra_gunluk_tavan': 0})   # Claude judged the last clip
    kg.nobet_bildir(calisma=tmp_path, cikti=lambda s: None, simdi=_T0 + 1)
    bm_depo.yaz_atomik(v4.vd / bc.UCRETLI_AD, {'kapali': True, 'zaman': 'x'})
    if astra_dolu:
        bm._gercek_kota_kaydet_epoch('codex', bm.ASTRA_MODEL, 'usage limit', veri_dizin=v4.vd, simdi=_T0, pano_yaz=False,
                                     bitis=_T0 + 9000)
    kg.nobet_bildir(calisma=tmp_path, cikti=lambda s: None, simdi=_T0 + 2)
    assert len(giden) == 2 and ('klipler bekliyor' in giden[1]) is astra_dolu
    assert kg.degerlendiren(bm, v4.vd, _T0 + 3)[0] == ('yok' if astra_dolu else 'belirsiz')


def test_koltuk_metinleri_zinciri_soyler():
    import klip_otomatik as ko
    acik, kapali = ({'buyuk_model': {'claude_yedek': True, 'claude_tek_oy': d, 'claude_min_puan': 6}} for d in (True, False))
    assert '2. görüş Claude' in ko.koltuk_metni('astra', acik) and 'tek oy' not in ko.koltuk_metni('astra', acik)
    assert ko.koltuk_metni('claude', kapali).endswith('dönmezse klip bekler')
    assert ko.koltuk_metni('claude', acik).endswith("dönmezse klip Claude'un tek oyuyla gizli yüklenebilir")


# ------------------------------------------------------------------------------------------------ tarama payı, model, pano
def _uzun_neon_dolu(vd):
    _sogut(vd, 'gemini', NEON_402 + ' try again in 72h')
    _sogut(vd, 'antigravity', 'HTTP 429 quota exhausted, try again in 72h')


@pytest.mark.parametrize('rol,model', [('komixi_klip_incele', OPUS), ('komixi_vod_tara', SONNET),
                                       ('komixi_klipler', SONNET), ('komixi_dogrulama', SONNET)])
def test_ilk_koltuk_opus_tarama_ve_canli_yargi_sonnet(v4, rol, model):
    _neon_dolu(v4.vd)
    k = _Kosucu()
    _cagir(v4.vd, k, rol)
    assert k.cagri == [('claude', model)]


def test_taramalar_gunluk_hakkin_yarisini_gecemez(v4):
    import bm_claude as bc
    _uzun_neon_dolu(v4.vd)
    ayar, k = {**ACIK, 'claude_gunluk_tavan': 5}, _Kosucu()
    for _ in range(2):
        _cagir(v4.vd, k, 'komixi_vod_tara', ayar=ayar)
    with pytest.raises(bm.BuyukModelEngelli) as e:
        _cagir(v4.vd, k, 'komixi_klipler', ayar=ayar)
    assert e.value.en_erken_sifirlama == '2026-12-20 00:00' and 'tarama' in str(e.value)
    durum = lambda rol: bm.claude_devralabilir(rol, ayar=ayar, veri_dizin=v4.vd, simdi=_T0)  # noqa: E731
    assert (durum('komixi_vod_tara'), durum('komixi_klip_incele')) == (False, True)
    for _ in range(3):
        _cagir(v4.vd, k, ayar=ayar)
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, k, ayar=ayar)
    assert (len(k.cagri), bc.bugun(v4.vd, _T0)) == (5, 5)


def _astra(vd, oncelik='komixi'):
    return bm.butce_ozeti(veri_dizin=vd, simdi=_T0)['oncelikler'][oncelik]['astra']


def test_tarama_dolu_gunde_puanlamaya_astra_kalir_taramalar_claudela_surer(v4):
    """Cio 2026-12-27: Astra scores clips while Neon is out. Scans ask Astra before Claude, so without a share of their
    own they would use up the komixi tier (39 of 60) before noon and leave no judge for the clips."""
    _uzun_neon_dolu(v4.vd)
    k = _Kosucu()
    for _ in range(25):
        _cagir(v4.vd, k, 'komixi_dogrulama', yedek_izin=True, ayar=ASTRALI)
    assert k.cagri == [('codex', bm.ASTRA_MODEL)] * 19 + [('claude', SONNET)] * 6
    for _ in range(20):                                             # what is left for the seats: 39 - 19
        assert _cagir(v4.vd, k, ayar=ASTRALI)['saglayici'] == 'codex'
    assert _cagir(v4.vd, k, ayar=ASTRALI)['model'] == OPUS          # the 40th clip goes on to Claude
    assert _astra(v4.vd) == 39
    assert bm.butce_ozeti(veri_dizin=v4.vd, simdi=_T0)['oncelik_tavanlari']['komixi']['astra'] == 39    # the cap itself stays


def test_puanlama_astrayi_kullandiysa_tarama_ona_dokunmaz_diger_isler_etkilenmez(v4):
    """The scan share is measured against everything the tier used: after 19 seat votes no scan asks Astra. Other tiers,
    and Komixi itself with Claude switched off (nobody scores without Neon then), keep the whole share."""
    _uzun_neon_dolu(v4.vd)
    k = _Kosucu()
    for _ in range(19):
        _cagir(v4.vd, k, ayar=ASTRALI)
    assert _cagir(v4.vd, k, 'komixi_dogrulama', yedek_izin=True, ayar=ASTRALI)['saglayici'] == 'claude'
    assert _cagir(v4.vd, k, 'komixi_dogrulama', yedek_izin=True, ayar={'claude_yedek': False})['saglayici'] == 'codex'
    for _ in range(21):
        assert _cagir(v4.vd, k, 'haber_yargi', yedek_izin=True, oncelik='news', ayar=ASTRALI)['saglayici'] == 'codex'
    assert (_astra(v4.vd), _astra(v4.vd, 'news')) == (20, 21)


def test_gonderilmeyen_tarama_payini_geri_verir(v4):
    import bm_claude as bc
    for _ in range(3):
        assert bc.hak_al(v4.vd, 2, _T0, 'komixi_vod_tara')
        assert not bc.hak_al(v4.vd, 2, _T0, 'komixi_vod_tara')
        bc.hak_geri(v4.vd, _T0, 'komixi_vod_tara')
    assert bc.bugun(v4.vd, _T0) == 0


def test_gercek_claude_siniri_ortak_panoya_yazilir_kendi_tavanimiz_yazilmaz(v4, video, monkeypatch, tmp_path):
    """The real board writer (a copy, so its board file is beside it) takes the row unchanged and reads it back."""
    import datetime
    import shutil
    import subprocess
    kaynak = pathlib.Path(r'C:\Cihan.Ai\skills\orkestrasyon\kota.py')
    if not kaynak.exists():
        pytest.skip('ortak kota panosu bu makinede yok')
    kpy = tmp_path / 'kota.py'
    shutil.copy2(kaynak, kpy)
    monkeypatch.setattr(bm, 'kota_py_yolu', lambda: kpy)     # the fixture closes the board; this test opens the copy
    monkeypatch.setenv('KOTA_PY_YOLU', str(kpy))
    monkeypatch.setenv('KOTA_DURUMU_YOLU', str(tmp_path / 'kota_durumu.json'))
    simdi = datetime.datetime.now().timestamp()

    def dene(hata, **ek):
        _neon_dolu(v4.vd, simdi)
        with pytest.raises(bm.BuyukModelHatasi):
            _cagir(v4.vd, _Kosucu(claude=hata), medya=[video], simdi=simdi, **ek)
        yol = tmp_path / 'kota_durumu.json'
        return json.loads(yol.read_text(encoding='utf-8')) if yol.exists() else []

    assert dene(None, ayar={**ACIK, 'claude_gunluk_tavan': 0}) == []
    assert dene(bm._GirisGecersiz('login', cli_metni='Not logged in', modeller=(OPUS, SONNET))) == []
    (v4.vd / 'kota-soguma.json').unlink()
    satirlar = dene(bm._KotaHatasi('limit', cli_metni="You've hit your Opus limit", bitis=simdi + 7200, modeller=(OPUS,)))
    assert [(s['provider'], s['model'], s['by']) for s in satirlar] == [('claude', OPUS, 'buyuk-model-hat')]
    p = subprocess.run([sys.executable, str(kpy), 'kontrol', 'claude', OPUS], capture_output=True, text=True)
    assert p.returncode == 1 and p.stdout.startswith('DOLU claude')


def test_neon_yokken_taramada_da_klip_incelemede_de_once_astra_sonra_claude(v4, video):
    """Every Komixi step, with or without video: Neon, then Astra, then Claude."""
    _neon_dolu(v4.vd)
    k = _Kosucu()
    r = _cagir(v4.vd, k, 'komixi_vod_tara', yedek_izin=True, ayar=ASTRALI)
    assert (r['saglayici'], k.sira) == ('codex', ['codex'])
    assert _cagir(v4.vd, _Kosucu(), 'komixi_zirve_proxy', medya=[video], ayar=ASTRALI)['model'] == bm.ASTRA_MODEL
    k2 = _Kosucu()
    r = _cagir(v4.vd, k2, medya=[video], ayar=ASTRALI, gonderim=v4.g)
    assert (r['saglayici'], r['yonlendirildi'], k2.sira) == ('codex', True, ['codex'])
    assert [s for s, _ in v4.g.alinan] == ['astra']
    _sogut_codex = lambda: bm._gercek_kota_kaydet_epoch('codex', bm.ASTRA_MODEL, 'usage limit', veri_dizin=v4.vd,  # noqa: E731
                                                        simdi=_T0, pano_yaz=False)
    _sogut_codex()
    assert _cagir(v4.vd, k, 'komixi_vod_tara', yedek_izin=True, ayar=ASTRALI)['saglayici'] == 'claude'
    k2 = _Kosucu()
    assert _cagir(v4.vd, k2, medya=[video], ayar=ASTRALI)['model'] == OPUS and k2.sira == ['claude']


@pytest.mark.parametrize('hata,sira', [(bm.BuyukModelHatasi('HTTP 429 usage limit reached'), ['codex', 'claude']),
                                       (bm._GonderimOncesiHata('CLI yok'), ['codex', 'claude']),
                                       (bm.BuyukModelHatasi('HTTP 500'), ['codex'])])
def test_astra_kotadaysa_ayni_cagri_claudea_gecer_hata_verirse_gecmez(v4, video, hata, sira):
    """A sent call that failed may have been judged: like Neon's, it is a counted attempt and is asked again later."""
    _neon_dolu(v4.vd)
    k = _Kosucu(codex=hata)
    if sira[-1] == 'claude':
        assert _cagir(v4.vd, k, medya=[video], ayar=ASTRALI, gonderim=v4.g)['model'] == OPUS
    else:
        with pytest.raises(bm.BuyukModelHatasi) as e:
            _cagir(v4.vd, k, medya=[video], ayar=ASTRALI, gonderim=v4.g)
        assert not isinstance(e.value, bm.BuyukModelEngelli) and e.value.astra_ariza is True
    assert k.sira == sira


# ------------------------------------------------------------------------------------------------ Astra'nın kendi arızası
GIRIS_401 = bm.BuyukModelHatasi('codex exec failed: 401 Unauthorized: Please log in again')


def _astra_harcanan(vd):
    return bm.butce_ozeti(veri_dizin=vd, simdi=_T0)['toplam'].get('astra', 0)


@pytest.mark.parametrize('hata,onceki,tur,astra_birimi', [
    (GIRIS_401, False, 'giris', 0), (bm._CliYok('Codex CLI başlatılamadı'), False, 'kurulum', 0),
    (bm.BuyukModelHatasi('model_not_found'), False, 'model', 0), (bm.BuyukModelHatasi('HTTP 500'), True, 'hata', 1),
    (subprocess.TimeoutExpired(['codex', 'please log in again'], 240), True, 'hata', 1)])
def test_astra_arizasi_kota_reddi_gibi_gecilir_ama_kota_sayilmaz(v4, video, monkeypatch, hata, onceki, tur, astra_birimi):
    monkeypatch.setattr(bm, 'codex_komutu', lambda: ['sahte-codex'])                          # Codex kurulu olmayan makine
    _neon_dolu(v4.vd)
    k = _Kosucu(codex=hata)
    assert _cagir(v4.vd, k, medya=[video], ayar=ASTRALI, gonderim=v4.g, astra_ariza=onceki)['model'] == OPUS
    assert k.sira == ['codex', 'claude'] and ('astra', True, True) in v4.g.geri_verilen
    assert _astra_harcanan(v4.vd) == astra_birimi             # giden istek harcanmış kalır, kapıdan dönen iade edilir
    assert bm.astra_arizasi(v4.vd) == {'tur': tur, 'zaman_epoch': _T0, 'bitis_epoch': _T0 + bm.ASTRA_ARIZA_SN}
    assert bm.saglayici_musait('codex', bm.ASTRA_MODEL, veri_dizin=v4.vd, simdi=_T0)          # kota kaydı değil
    assert not (v4.vd / 'board.json').exists()
    assert not bm.astra_devralabilir('komixi_klip_incele', ayar=ASTRALI, veri_dizin=v4.vd, simdi=_T0 + 60)
    assert bm.astra_devralabilir('komixi_klip_incele', ayar=ASTRALI, veri_dizin=v4.vd, simdi=_T0 + bm.ASTRA_ARIZA_SN)


def test_arizali_astra_ikinci_koltukta_beklenir_yerel_hata_sayilmaz(v4):
    for hata in (GIRIS_401, bm._CliYok('Codex CLI bulunamadı')):
        (v4.vd / bm.ASTRA_ARIZA_AD).unlink(missing_ok=True)
        for k in (_Kosucu(codex=hata), _Kosucu()):            # ikincisinde sorulmaz: ara verildi
            with pytest.raises(bm.BuyukModelEngelli) as e:
                _cagir(v4.vd, k, 'komixi_juri_ikinci', tercih='astra', ayar=ASTRALI)
            assert [s['durum'] for s in e.value.saglayicilar.values()] == ['ariza']
            assert bm._tarih_epoch(e.value.en_erken_sifirlama) >= _T0 + bm.ASTRA_ARIZA_SN
        assert k.sira == []


def test_modelin_sozu_giris_arizasi_sayilmaz(v4, video):
    """Yalnız CLI'nın kendi hata metni okunur; modelin cevabında ya da istemde geçen söz okunmaz."""
    _neon_dolu(v4.vd)
    for hata in (bm.BuyukModelCliHatasi('çıkış 1: please log in again', cli_metni='stream disconnected'),
                 bm.BuyukModelCliHatasi('çıkış 1: unknown model', cli_metni='')):
        with pytest.raises(bm.BuyukModelHatasi) as e:
            _cagir(v4.vd, _Kosucu(codex=hata), medya=[video], ayar=ASTRALI)
        assert e.value.astra_ariza is True and bm.astra_arizasi(v4.vd) is None


def test_astra_arasi_yalniz_komixi_icindir_ve_cevapla_kalkar(v4):
    _neon_dolu(v4.vd)
    with pytest.raises(bm.BuyukModelEngelli):
        _cagir(v4.vd, _Kosucu(codex=GIRIS_401), 'komixi_juri_ikinci', tercih='astra', ayar=ASTRALI)
    k = _Kosucu()
    assert _cagir(v4.vd, k, 'haber_denetim', tercih='astra', ayar=ASTRALI, oncelik='news')['saglayici'] == 'codex'
    assert bm.astra_arizasi(v4.vd) is None                    # cevap verdi: arıza bitti


def test_arizali_astra_taramada_da_claudea_birakir(v4):
    _neon_dolu(v4.vd)
    kw = dict(rol='komixi_vod_tara', yedek_izin=True, ayar=ASTRALI, tek_gonderim=False)
    k = _Kosucu(codex=GIRIS_401)
    assert _cagir(v4.vd, k, **kw)['saglayici'] == 'claude' and k.sira == ['codex', 'claude']
    assert _cagir(v4.vd, k, **kw)['saglayici'] == 'claude' and k.sira == ['codex', 'claude', 'claude']


def test_claude_yedegi_kapaliyken_astra_arizasi_eskisi_gibi(v4):
    with pytest.raises(bm.BuyukModelHatasi) as e:
        _cagir(v4.vd, _Kosucu(codex=GIRIS_401), 'komixi_juri_ikinci', tercih='astra', ayar={'claude_yedek': False})
    assert not isinstance(e.value, bm.BuyukModelEngelli) and bm.astra_arizasi(v4.vd) is None


@pytest.mark.parametrize('kayit', ['{', '[]', '{"tur":"baska","zaman_epoch":1,"bitis_epoch":9e9}',
                                   '{"tur":"giris","zaman_epoch":1,"bitis_epoch":9e9}'])
def test_okunamayan_ya_da_uzak_ariza_kaydi_astrayi_kapatmaz(v4, video, kayit):
    _neon_dolu(v4.vd)
    (v4.vd / bm.ASTRA_ARIZA_AD).write_text(kayit, encoding='utf-8')
    assert _cagir(v4.vd, _Kosucu(), medya=[video], ayar=ASTRALI)['saglayici'] == 'codex'


def test_astranin_ilk_koltuk_cevabi_onbellekten_neonun_yerine_gecmez(v4, video):
    _neon_dolu(v4.vd)
    k = _Kosucu()
    kw = dict(medya=[video], ayar=ASTRALI, onbellek=True, tek_gonderim=False)
    assert _cagir(v4.vd, k, **kw)['onbellek'] is False
    tekrar = _cagir(v4.vd, k, **kw)
    assert (tekrar['saglayici'], tekrar['onbellek'], k.sira) == ('codex', True, ['codex'])
    assert _cagir(v4.vd, k, simdi=_T0 + 8 * 3600, **kw)['saglayici'] == 'gemini'          # Neon is back


def test_claude_yedegi_kapaliyken_klip_incelemesi_astraya_gitmez(v4, video):
    _neon_dolu(v4.vd)
    k = _Kosucu()
    with pytest.raises(bm.BuyukModelEngelli) as e:
        _cagir(v4.vd, k, medya=[video], ayar={'claude_yedek': False})
    assert k.sira == [] and not [s for s in e.value.saglayicilar if s.startswith(('codex', 'claude'))]


def test_astradan_sonraki_ikinci_koltuk_yalniz_opusundur(v4):
    """Its own role: no other judge stands in, the scan half does not count it, and the switch still closes it."""
    k, kw = _Kosucu(), dict(rol='komixi_juri_ikinci_claude', tercih='claude')
    r = _cagir(v4.vd, k, gonderim=v4.g, **kw)                              # Neon and Astra are free here
    assert (r['model'], k.cagri, [s for s, _ in v4.g.alinan]) == (OPUS, [('claude', OPUS)], ['neon'])
    ayar = {**ASTRALI, 'claude_gunluk_tavan': 3}
    _cagir(v4.vd, k, ayar=ayar, **kw)
    assert bm.claude_devralabilir('komixi_juri_ikinci_claude', ayar=ayar, veri_dizin=v4.vd, simdi=_T0)
    _cagir(v4.vd, k, ayar=ayar, **kw)
    for ayar, neden in ((ayar, 'butce_doldu'), ({'claude_yedek': False}, 'kapali')):
        with pytest.raises(bm.BuyukModelEngelli) as e:
            _cagir(v4.vd, k, ayar=ayar, **kw)
        assert e.value.saglayicilar[f'claude/{OPUS}']['durum'] == neden
        assert not bm.claude_devralabilir('komixi_juri_ikinci_claude', ayar=ayar, veri_dizin=v4.vd, simdi=_T0)
    assert k.cagri == [('claude', OPUS)] * 3
    for rol in ('komixi_juri_ikinci', 'komixi_juri_ikinci_neon'):
        with pytest.raises(bm.BuyukModelHatasi, match='oturmaz'):
            _cagir(v4.vd, k, rol, tercih='claude')


def test_ayar_ve_panel_metni_gercek_sirayi_soyler():
    kok = pathlib.Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(kok))
    from panel import settings_tr
    notu = json.loads((kok / 'sosyal/ayarlar.json').read_text(encoding='utf-8'))['_buyuk_model_notu']
    assert "klibin ilk oyunda Neon, sonra Astra (genel sınır), en son Claude (claude-opus-5-6)" in notu
    assert "ilk oy Astra'nınsa ikinci oy Claude'un" in notu and 'Claude oturmaz' not in notu
    assert "canlı yargıda Neon, sonra Astra, en son Claude" in notu and "Astra'nın Komixi payının en çok yarısını" in notu
    aciklama = next(d['buyuk_model.claude_yedek'][1] for d in vars(settings_tr).values()
                    if isinstance(d, dict) and isinstance(d.get('buyuk_model.claude_yedek'), tuple))
    assert 'önce Astra' in aciklama and 'Claude vermez' not in aciklama and 'yarısı' in next(
        d['buyuk_model.claude_gunluk_tavan'][1] for d in vars(settings_tr).values()
        if isinstance(d, dict) and isinstance(d.get('buyuk_model.claude_gunluk_tavan'), tuple))
