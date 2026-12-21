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
    hat.ham_incele(tmp_path / 'raw.mp4', {}, package(), 'clip', ort=ort)
    assert durations == [40, 40]


def test_klip_edited_review_keeps_edited_probe_duration():
    p = package()
    k = hat._Kos({'paket': p}, None, None, {}, hat._juri_paketi({'paket': p}), {}, False)
    assert k.sure == 35

