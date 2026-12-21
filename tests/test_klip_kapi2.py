"""Offline regressions for source/edited clip clock boundaries."""
import pathlib
import sys
import types

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import klip_juri as juri
import klip_buyuk_hat as hat
import klip_kurgu as kurgu
import klip_oyun as oyun


def package(setup=107):
    return {'klip_baslangic_sn': 100, 'klip_bitis_sn': 140,
            'video': {'kurgu': {'korunan_araliklar': [[0, 1], [6, 40]]}},
            'dokum_cumleleri': [
                {'bas': setup, 'bit': setup + 1, 'metin': 'Setup sentence here'},
                {'bas': 120, 'bit': 122, 'metin': 'Punchline sentence here'}]}


def vote(setup=107):
    return {'puan': 8, 'kurulum_sn': setup, 'kurulum_alintisi': 'Setup sentence here',
            'espri_sn': 120, 'alinti': 'Punchline sentence here'}


@pytest.mark.parametrize('setup, expected', [(107, True), (108, True), (108.01, False)])
def test_klip_setup_gate_uses_edited_timeline(setup, expected):
    p = package(setup)
    # The same reduced package is used by the pipeline and publication revalidation.
    jp = hat._juri_paketi({'paket': p})
    assert juri._neon_oy_dogrula(vote(setup), jp, 4)['onay'] is expected


def test_klip_setup_without_edit_map_still_uses_source_elapsed():
    p = package()
    del p['video']
    assert juri._neon_oy_dogrula(vote(), p, 4)['onay'] is False


def test_klip_splice_boundary_selects_next_segment_quote():
    # Use an actual removed gap before the segment starting at source 116.4.
    intervals = [[0, 16.4], [116.4, 140]]
    assert kurgu.kaynak_zamani(16.4, intervals) == pytest.approx(116.4)
    assert kurgu.kaynak_zamani(16.4 - .001, intervals) == pytest.approx(16.399)
    assert kurgu.kaynak_zamani(40, intervals) == pytest.approx(140)
    assert kurgu.zaman_cevir_yakin(116.4, intervals) == pytest.approx(16.4)


def test_klip_neon_boundary_quote_is_found_in_source_dump():
    from test_komixi_buyuk_model import _ornek_neon_ham
    p = package(116.4)
    p['video']['kurgu']['korunan_araliklar'] = [[0, 16.4], [116.4, 140]]
    p['klip_bitis_sn'] = 240
    p['dokum_cumleleri'] = [
        {'bas': 100.5, 'bit': 102, 'metin': 'Setup sentence here'},
        {'bas': 216.4, 'bit': 218, 'metin': 'Punchline sentence here'}]
    ham = _ornek_neon_ham(kurulum_sn=.5, espri_sn=16.4,
                          kurulum_alintisi='Setup sentence here', alinti='Punchline sentence here')
    inc = oyun._inceleme_paketi_kur(ham, {'oyun': 'CS2'}, p, {}, model_adi='gemini-4-neon', sure_sn=40, cagri_sure_sn=0, onbellek=False)
    assert inc['juri_oyu']['espri_sn'] == pytest.approx(216.4)
    assert juri._neon_oy_dogrula(inc['juri_oyu'], p, 4)['onay'] is True


def test_klip_raw_review_probes_raw_span_with_edit_metadata(tmp_path, monkeypatch):
    import bm_sonuc as bs
    ort = types.SimpleNamespace(anlik_kok=tmp_path, simdi=0)
    monkeypatch.setattr(hat.ba, 'al', lambda *a, **kw: bs.Sonuc.tamam(object()))
    monkeypatch.setattr(hat, '_depo_oku', lambda *a: {})
    monkeypatch.setattr(hat, '_esik', lambda *a: 4)
    durations = []

    def stage(k, ad, *args):
        durations.append(k.sure)
        return bs.Sonuc.tamam({'sonuc': {}})

    monkeypatch.setattr(hat, '_asama', stage)
    hat.ham_incele(tmp_path / 'raw.mp4', {}, package(), 'clip', son_dosya=False, ort=ort)
    assert durations == [40, 40]


def test_klip_edited_review_keeps_edited_probe_duration():
    p = package()
    k = hat._Kos({'paket': p}, None, None, {}, hat._juri_paketi({'paket': p}), {}, False)
    assert k.sure == 35



# ------------------------------------------------- P1-2: one clock per reviewed file, chosen by the caller

def _stage_durations(tmp_path, monkeypatch):
    import bm_sonuc as bs
    monkeypatch.setattr(hat.ba, 'al', lambda *a, **kw: bs.Sonuc.tamam(object()))
    monkeypatch.setattr(hat, '_depo_oku', lambda *a: {})
    monkeypatch.setattr(hat, '_esik', lambda *a: 4)
    durations = []

    def stage(k, ad, *args):
        durations.append(k.sure)
        return bs.Sonuc.tamam({'sonuc': {}})

    monkeypatch.setattr(hat, '_asama', stage)
    return types.SimpleNamespace(anlik_kok=tmp_path, simdi=0), durations


def test_klip_edited_file_review_probes_edited_span(tmp_path, monkeypatch):
    """Live 2026-12-21 skip (wtcn-20261214-01a275dc-klip-02): the published edited MP4 was probed against the raw
    span (sure_paketle_uyusmuyor). A review of the final file must expect the edited duration."""
    ort, durations = _stage_durations(tmp_path, monkeypatch)
    hat.ham_incele(tmp_path / 'final.mp4', {}, package(), 'clip', son_dosya=True, ort=ort)
    assert durations == [35, 35]


def test_klip_review_entry_requires_an_explicit_media_kind(tmp_path, monkeypatch):
    ort, _ = _stage_durations(tmp_path, monkeypatch)
    with pytest.raises(TypeError):
        hat.ham_incele(tmp_path / 'x.mp4', {}, package(), 'clip', ort=ort)


def _raw_review(son_dosya, monkeypatch):
    from test_komixi_buyuk_model import _ornek_neon_ham
    p = package(107)
    k = hat._Kos({'paket': p, 'vod': {'oyun': 'CS2'}, 'ayar': {}}, types.SimpleNamespace(sha256='a' * 64), None, {},
                 hat._juri_paketi({'paket': p}), {}, False, ham_medya=not son_dosya)
    monkeypatch.setattr(hat, '_vekil', lambda k: types.SimpleNamespace(sha256='b' * 64))
    seen = {}
    rel = 7.0 if not son_dosya else 2.0          # source 107 is 7 s into the raw cut, 2 s into the edited cut

    def cagir(rol, istem, g, **kw):
        seen['istem'] = istem
        return {'veri': _ornek_neon_ham(kurulum_sn=rel, espri_sn=rel + 13, kurulum_alintisi='Setup sentence here',
                                        alinti='Punchline sentence here'), 'model': 'gemini-4-neon', 'sure_sn': 1}
    k.cagir = cagir
    inc = hat._inceleme(k, None).deger[0]
    return k, inc, seen['istem']


@pytest.mark.parametrize('son_dosya, transcript_bas, sure', [(False, 7.0, 40), (True, 2.0, 35)])
def test_klip_review_transcript_duration_and_vote_share_the_file_clock(monkeypatch, son_dosya, transcript_bas, sure):
    """Raw cut + edit metadata: the transcript was mapped to the edited clock and the raw-clock vote was mapped
    back again (setup 107 -> 112, alinti_dokumde_yok). Every quantity must use the reviewed file's clock."""
    import json
    k, inc, istem = _raw_review(son_dosya, monkeypatch)
    bilgi = json.loads(istem.split('<klip_verisi>\n', 1)[1].split('\n</klip_verisi>', 1)[0])
    assert bilgi['klip_sure_sn'] == sure == k.sure
    assert bilgi['goreli_dokum'][0]['bas'] == transcript_bas
    assert inc['juri_oyu']['kurulum_sn'] == 107
    assert juri._neon_oy_dogrula(inc['juri_oyu'], k.jp, 4)['onay'] is True


def test_klip_every_review_caller_names_its_media_kind():
    """Raw render cut -> son_dosya=False; the two backfill paths read the published edited MP4 -> True."""
    import ast
    tools = pathlib.Path(__file__).resolve().parents[1] / 'tools'
    expected = {('yayin_klip.py', 'klip_kes'): False, ('klip_yayin.py', '_buyuk_yedek'): True,
                ('yayin_klip.py', '_buyuk_aciklama_doldur'): True}
    found = {}
    for ad in ('yayin_klip.py', 'klip_yayin.py'):
        agac = ast.parse((tools / ad).read_text(encoding='utf-8'))
        for fn in ast.walk(agac):
            if not isinstance(fn, ast.FunctionDef):
                continue
            for c in ast.walk(fn):
                if isinstance(c, ast.Call) and getattr(c.func, 'attr', None) == 'ham_incele':
                    kw = {x.arg: x.value for x in c.keywords}
                    assert isinstance(kw.get('son_dosya'), ast.Constant), (ad, fn.name)
                    found[(ad, fn.name)] = kw['son_dosya'].value
    assert found == expected


# --- P2-7: the 3 s setup gate compares a float difference (often run through the edit map), so it carries an explicit
# 0.01 s tolerance: exactly 3.0 and float noise pass, a real 3.1 s setup still fails.
def _kurulum_oyu(bas, kurulum_sn, araliklar=None):
    import klip_juri as kj
    cumleler = [{'bas': kurulum_sn - .4, 'bit': kurulum_sn + 1, 'metin': 'şimdi şu kapıyı açıyorum bak'},
                {'bas': bas + 20, 'bit': bas + 22, 'metin': 'sonuç kongo çıktı'}]
    oy = {'puan': 8, 'alinti': 'sonuç kongo çıktı', 'espri_sn': bas + 21, 'kurulum_alintisi': 'şimdi şu kapıyı açıyorum bak',
          'kurulum_sn': kurulum_sn, 'gerekce': 'x'}
    return kj.oy_dogrula(oy, cumleler, bas, bas + 40, araliklar=araliklar)


@pytest.mark.parametrize('bas,kurulum_sn,araliklar,onay', [
    (100.0, 103.0, None, True),                                   # exactly 3.0 s
    (100.0, 103.0049, None, True),                                # inside the 0.01 s tolerance
    (15275.49, 15278.95, [[0, .2], [.66, 60]], True),             # edit map: 3.000000000000946 from float drift
    (8907.74, 8911.85, [[0, .2], [1.31, 60]], True),              # edit map: 3.000000000000582
    (100.0, 103.1, None, False),                                  # a real 3.1 s setup
    (100.0, 103.02, None, False),                                 # beyond the tolerance
])
def test_klip_setup_gate_tolerates_float_noise_only(bas, kurulum_sn, araliklar, onay):
    sonuc = _kurulum_oyu(bas, kurulum_sn, araliklar)
    assert sonuc['onay'] is onay, sonuc['neden']
    if not onay:
        assert sonuc['neden'] == 'kurulum_ilk_uc_saniyede_degil'
