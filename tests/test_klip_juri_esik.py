"""Jüri eşiği ayardan, çok aileli medyan puan, kota soğuması ve eski jüri retlerinin yeniden değerlendirilmesi."""
import datetime
import json
import pathlib
import sys
from unittest import mock

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / 'tools'))
sys.path.insert(0, str(KOK / 'tests'))
import klip_juri as kj  # noqa: E402
import klip_sosyal as ks  # noqa: E402
import klip_yayin as ky  # noqa: E402
import sosyal_yayinla as sy  # noqa: E402
from test_klip_yayin import KlipYayinTemel  # noqa: E402


def paket():
    return {'klip_baslangic_sn': 100, 'klip_bitis_sn': 130, 'dokum_metni': 'Türkiye doğsun diye dua ettim Sonuç Kongo çıktı',
            'dokum_cumleleri': [{'bas': 100, 'bit': 102, 'metin': 'Türkiye doğsun diye dua ettim'},
                               {'bas': 110, 'bit': 112, 'metin': 'Sonuç Kongo çıktı'}]}


def oy(model, puan):
    return {'model': model, 'puan': puan, 'alinti': 'Sonuç Kongo çıktı', 'espri_sn': 110,
            'kurulum_alintisi': 'Türkiye doğsun diye dua ettim', 'kurulum_sn': 100}


PANEL = [{'ad': 'nvidia/nvidia/nemotron-3-ultra-550b-a55b', 'tur': 'nvidia'},
         {'ad': 'nvidia/moonshotai/kimi-k3.1-pro', 'tur': 'nvidia'},
         {'ad': 'opencode/deepseek-v4.1-flash-free', 'tur': 'opencode'},
         {'ad': 'claude/claude-haiku-5-5', 'tur': 'claude'}]


def sahte_cagir(puanlar, bozuk=()):
    """puanlar: model adı -> puan; bozuk: hata atan modeller. Çağrılan modeller listeye yazılır."""
    cagrilan = []

    def cagir(spec, prompt):
        cagrilan.append(spec['ad'])
        if spec['ad'] in bozuk:
            raise TimeoutError('zaman aşımı')
        return json.dumps(oy(spec['ad'], puanlar[spec['ad']]))
    return cagir, cagrilan


# --- eşik ayardan okunur ---

def test_esik_sosyal_ayardan_okunur_varsayilan_dort():
    assert sy.klip_ayari({})['juri_min_puan'] == 4
    assert sy.klip_ayari({'klip': {'juri_min_puan': 6}})['juri_min_puan'] == 6
    for bozuk in ('7', None, -1, 11, float('nan')):
        assert sy.klip_ayari({'klip': {'juri_min_puan': bozuk}})['juri_min_puan'] == 4
    assert kj.esik_oku({'juri_min_puan': 5.5}) == 5.5
    assert kj.esik_oku({'juri_min_puan': 'x'}) == kj.VARSAYILAN_ESIK == 4


def test_canli_ayar_dosyasi_gevsek_juri_ve_alti_gizli():
    k = sy.klip_ayari(json.loads((KOK / 'sosyal' / 'ayarlar.json').read_text(encoding='utf-8')))
    assert (k['juri_min_puan'], k['otomatik_min_konusma_puani']) == (4, 4)
    assert (k['gizli_gunluk_en_fazla'], k['otomatik_yayinci_basina']) == (6, 6)
    assert k['otomatik_min_sohbet_puani'] == 0          # sohbet kapısı 4+ bandını kesmez


@pytest.mark.parametrize('esik,onay', [(4, True), (5, True), (5.5, False), (7, False)])
def test_esik_sonuc_uretimine_gecer(esik, onay):
    j = kj.sonuc_uret([oy('nvidia/nemotron', 4), oy('opencode/deepseek-v4.1-flash-free', 6)], paket(), esik)
    assert (j['puan'], j['onay'], j['esik']) == (5, onay, esik)


# --- çok aileli medyan, bozuk hakem ---

def test_bozuk_hakem_sayilmaz_medyan_gecerli_oylardan():
    cagir, cagrilan = sahte_cagir({'nvidia/nvidia/nemotron-3-ultra-550b-a55b': 4, 'opencode/deepseek-v4.1-flash-free': 5,
                                   'claude/claude-haiku-5-5': 9}, bozuk={'nvidia/moonshotai/kimi-k3.1-pro'})
    with mock.patch.object(kj, 'saglik_yaz'), mock.patch.object(kj, 'saglik_oku', return_value={}):
        j = kj.denetle(paket(), {'juri_min_puan': 4}, cagir=cagir, specs=PANEL)
    assert sorted(cagrilan) == sorted(s['ad'] for s in PANEL)
    assert (j['onay'], j['puan'], j['gecerli_oy']) == (True, 5, 3)
    assert j['aileler'] == ['claude', 'deepseek', 'nemotron']
    hatali = [o for o in j['oylar'] if o.get('neden') == 'cagri_hatasi']
    assert [o['model'] for o in hatali] == ['nvidia/moonshotai/kimi-k3.1-pro']
    assert all('puan' in o for o in j['oylar'] if o['aile'] != 'kimi')   # model başına oy saklanır


def test_tek_hakem_yanitlarsa_onay_yok_gecici():
    puanlar = {s['ad']: 9 for s in PANEL}
    cagir, _ = sahte_cagir(puanlar, bozuk={s['ad'] for s in PANEL[1:]})
    with mock.patch.object(kj, 'saglik_yaz'), mock.patch.object(kj, 'saglik_oku', return_value={}):
        j = kj.denetle(paket(), {'juri_min_puan': 4}, cagir=cagir, specs=PANEL)
    assert (j['onay'], j['neden'], j.get('gecici')) == (False, 'juri_yetersiz', True)


def test_medyan_esigin_altinda_kalici_red():
    cagir, _ = sahte_cagir({'nvidia/nvidia/nemotron-3-ultra-550b-a55b': 2, 'nvidia/moonshotai/kimi-k3.1-pro': 3,
                            'opencode/deepseek-v4.1-flash-free': 3, 'claude/claude-haiku-5-5': 8})
    with mock.patch.object(kj, 'saglik_yaz'), mock.patch.object(kj, 'saglik_oku', return_value={}):
        j = kj.denetle(paket(), {'juri_min_puan': 4}, cagir=cagir, specs=PANEL)
    assert (j['onay'], j['neden'], j['puan'], j.get('gecici')) == (False, 'komedi_puani_dusuk', 3, None)


def test_yasak_ve_bilinmeyen_model_hic_cagrilmaz():
    cagir, cagrilan = sahte_cagir({'nvidia/nvidia/nemotron-3-ultra-550b-a55b': 6, 'opencode/deepseek-v4.1-flash-free': 6})
    specs = PANEL[:1] + PANEL[2:3] + [{'ad': 'codex/gpt-6.2-sol', 'tur': 'codex'}, {'ad': 'codex/gpt-6.2-astra', 'tur': 'codex'},
                                      {'ad': 'nvidia/meta/llama-5', 'tur': 'nvidia'}]
    with mock.patch.object(kj, 'saglik_yaz'), mock.patch.object(kj, 'saglik_oku', return_value={}):
        j = kj.denetle(paket(), {}, cagir=cagir, specs=specs)
    assert j['onay'] and sorted(cagrilan) == ['nvidia/nvidia/nemotron-3-ultra-550b-a55b', 'opencode/deepseek-v4.1-flash-free']


def test_kota_mesajindaki_yenilenme_ani_okunur():
    simdi = datetime.datetime(2026, 12, 7, 12, 0).timestamp()
    an = kj.kota_bitisi("You've hit your usage limit. try again at Dec 10th, 2026 11:30 AM.", simdi)
    assert an == datetime.datetime(2026, 12, 10, 11, 30).timestamp()
    assert kj.kota_bitisi('try again at Dec 10th, 2026 1:05 PM', simdi) == datetime.datetime(2026, 12, 10, 13, 5).timestamp()
    assert kj.kota_bitisi('try again at Jan 30th, 2027 11:30 AM', simdi) is None      # 8 günden uzak: güvenme
    assert kj.kota_bitisi('try again later', simdi) is None


def test_saniyede_429_gecen_gecerli_oy_kota_sayilmaz():
    yanit = json.dumps({**oy('x', 6), 'not': 'espri 14290.5 sn civarı'})
    sonuc = kj.tek_oy({'ad': 'nvidia/nemotron'}, 'p', paket(), lambda s, p: yanit)
    assert sonuc['puan'] == 6
    with pytest.raises(RuntimeError, match='kota'):
        kj.tek_oy({'ad': 'codex/gpt-6.1-terra'}, 'p', paket(), lambda s, p: 'ERROR: usage limit, try again at Dec 10th')


# --- eski jüri retleri yeni kuralla yeniden değerlendirilir ---

def eski_juri(puanlar, surum=1, esik=7):
    p = paket()
    return {'surum': surum, 'esik': esik, 'onay': False, 'neden': 'komedi_puani_dusuk', 'imza': kj.imza(p, surum),
            'oylar': [oy(m, v) for m, v in puanlar]}


def test_saklanan_oylar_yeni_esikle_cagrisiz_gecer():
    p = {**paket(), 'juri': eski_juri([('nvidia/nemotron', 5), ('opencode/deepseek-v4.1-flash-free', 6)])}
    cagir = mock.Mock(side_effect=AssertionError('model çağrılmamalı'))
    with mock.patch.object(kj, 'saglik_oku', return_value={}):
        j = kj.denetle(p, {'juri_min_puan': 4}, cagir=cagir, specs=PANEL)
    assert (j['onay'], j['puan'], j['surum'], j['esik'], j['tasinan_oy']) == (True, 5.5, kj.SURUM, 4, 2)
    cagir.assert_not_called()


def test_saklanan_oylar_yetmezse_yalniz_eksik_aileler_sorulur():
    p = {**paket(), 'juri': eski_juri([('nvidia/nemotron', 2), ('opencode/deepseek-v4.1-flash-free', 3)])}
    cagir, cagrilan = sahte_cagir({'nvidia/moonshotai/kimi-k3.1-pro': 8, 'claude/claude-haiku-5-5': 8})
    with mock.patch.object(kj, 'saglik_yaz'), mock.patch.object(kj, 'saglik_oku', return_value={}):
        j = kj.denetle(p, {'juri_min_puan': 4}, cagir=cagir, specs=PANEL)
    assert sorted(cagrilan) == ['claude/claude-haiku-5-5', 'nvidia/moonshotai/kimi-k3.1-pro']
    assert (j['gecerli_oy'], j['puan'], j['onay']) == (4, 5.5, True)


def test_baska_kesitin_oyu_tasinmaz():
    eski = eski_juri([('nvidia/nemotron', 9), ('opencode/deepseek-v4.1-flash-free', 9)])
    p = {**paket(), 'klip_bitis_sn': 131, 'juri': eski}
    assert kj.tasinabilir_oylar(p) == []


@pytest.mark.parametrize('kayit,beklenen', [
    ({'otomatik': True, 'otomatik_red': {'neden': 'komedi_puani_dusuk'}, 'kalite': {'juri': {'surum': 1, 'esik': 7}}}, True),
    ({'otomatik': True, 'otomatik_red': {'neden': 'juri_yetersiz'}, 'kalite': {'juri': {'surum': 1}}}, True),
    ({'otomatik': True, 'otomatik_red': {'neden': 'komedi_puani_dusuk'}, 'kalite': {'juri': {'surum': 2, 'esik': 4}}}, False),
    ({'otomatik': True, 'otomatik_red': {'neden': 'yayinci_gorunmuyor'}, 'kalite': {'juri': {'surum': 1}}}, False),
    ({'otomatik': True, 'otomatik_red': {'neden': 'kamera_yok'}, 'kalite': {'juri': {'surum': 1}}}, False),
    ({'otomatik_red': {'neden': 'komedi_puani_dusuk'}, 'kalite': {'juri': {'surum': 1}}}, False),     # Cio'nun eli
    ({'otomatik': True, 'onay': {'otomatik': True}, 'otomatik_red': {'neden': 'juri_yetersiz'}}, False),
    (None, False)])
def test_juri_kurali_degisti(kayit, beklenen):
    assert ky.juri_kurali_degisti(kayit, 2, 4) is beklenen


class EskiRetYenidenAday(KlipYayinTemel):
    def hazirla(self):
        self.paket_yaz(klasor='tolunay-oren-20261206-01a24d5c', ad='klip-02', vod='https://kick.com/t/videos/v1',
                       yayin_tarihi='2026-11-21', sohbet_puani=80, konusma_puani=6, baslik='Konu başlığı uzun cümle')
        return ky.tara(self.dizin, ky.ayar_oku())[0]

    def sec(self, m):
        return ky.otomatik_sec(ky.tara(self.dizin, ky.ayar_oku()), m, {'klip': {'otomatik_gizli': True}}, {},
                               '2026-11-22', ky.ayar_oku())

    def reddet(self, o, neden, juri):
        m = ks.bos_manifest()
        ky.kalite_reddi(o, m, {'onay': False, 'neden': neden, 'juri': juri}, otomatik=True)
        return m

    def test_eski_eşikli_juri_reddi_yeniden_secilir(self):
        o = self.hazirla()
        m = self.reddet(o, 'komedi_puani_dusuk', {'surum': 1, 'esik': 7, 'onay': False})
        secilen, notlar = self.sec(m)
        self.assertEqual([x['id'] for x in secilen], [o['id']])
        self.assertNotIn('otomatik_red', m['ogeler'][o['id']])
        self.assertTrue(any('jüri kuralı değişti: 1' in n for n in notlar), notlar)

    def test_ayni_kuralla_reddedilen_kalici_kalir(self):
        o = self.hazirla()
        m = self.reddet(o, 'komedi_puani_dusuk', {'surum': kj.SURUM, 'esik': 4, 'onay': False})
        self.assertEqual(self.sec(m)[0], [])

    def test_gorunurluk_reddi_kural_degisse_de_kalici(self):
        o = self.hazirla()
        m = self.reddet(o, 'yayinci_gorunmuyor', {'surum': 1, 'esik': 7})
        self.assertEqual(self.sec(m)[0], [])
