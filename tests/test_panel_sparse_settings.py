"""Offline sparse settings and inverse-patch regressions."""
import copy
from datetime import timedelta

import pytest

from panel import dogrula, yazma


@pytest.mark.parametrize("old", [{}, {"hesaplar": {}}, {"hesaplar": {"en": {}}}])
def test_unchecked_absent_checkbox_preserves_absence(old):
    assert yazma.ayar_formu_coz({"var:hesaplar.en.youtube": "1"}, old) == (old, [])


@pytest.mark.parametrize("old", [{}, {"hesaplar": {}}, {"hesaplar": {"en": {}}}])
def test_inverse_restores_sparse_ancestors(old):
    original = copy.deepcopy(old)
    new = copy.deepcopy(old)
    dogrula._ata(new, ["hesaplar", "en", "youtube"], True)
    patches = dogrula.fark_yamalari(old, new)
    applied = dogrula.yama_uygula(old, patches)
    assert applied == new
    assert dogrula.yama_uygula(applied, dogrula.ters_yamalar(patches)) == old
    assert old == original


@pytest.mark.parametrize("old", [{}, {"hesaplar": {}}])
def test_inverse_preserves_concurrent_siblings(old):
    new = {"hesaplar": {"en": {"youtube": True}}}
    patches = dogrula.fark_yamalari(old, new)
    applied = dogrula.yama_uygula(old, patches)
    applied["hesaplar"]["en"]["instagram"] = True
    applied["hesaplar"]["tr"] = {}
    assert dogrula.yama_uygula(applied, dogrula.ters_yamalar(patches)) == {
        "hesaplar": {"en": {"instagram": True}, "tr": {}}}


def test_existing_checkbox_can_be_unchecked():
    old = {"hesaplar": {"en": {"youtube": True}}}
    assert yazma.ayar_formu_coz({"var:hesaplar.en.youtube": "1"}, old) == (
        {"hesaplar": {"en": {"youtube": False}}}, [])


def test_delete_absent_leaf_does_not_create_ancestors():
    assert dogrula.yama_uygula({}, [{"yol": ["hesaplar", "en", "youtube"]}]) == {}


def request(patches):
    return {"surum": dogrula.SURUM, "id": "a" * 32, "dosya": dogrula.AYAR,
            "son": (dogrula.simdi() + timedelta(minutes=5)).isoformat(),
            "mesaj": "offline test", "kim": "test", "tur": "yama", "yamalar": patches}


def test_generated_forward_and_inverse_pass_request_validation():
    patches = dogrula.fark_yamalari({}, {"hesaplar": {"en": {"youtube": True}}})
    dogrula.istek_dogrula(request(patches))
    dogrula.istek_dogrula(request(dogrula.ters_yamalar(patches)))


@pytest.mark.parametrize("ancestors", [None, [[]], [["klip"]], [["hesaplar"], ["hesaplar"]],
                                       [["hesaplar", "en"], ["hesaplar"]]])
def test_reject_invalid_ancestor_metadata(ancestors):
    with pytest.raises(dogrula.Hata):
        dogrula.istek_dogrula(request([{"yol": ["hesaplar", "en", "youtube"],
                                         "yeni": True, "bos_ustleri_sil": ancestors}]))


def test_multiple_new_leaves_restore_exactly():
    old = {"hesaplar": {}}
    new = {"hesaplar": {"en": {"youtube": True, "instagram": True}}}
    patches = dogrula.fark_yamalari(old, new)
    inverse = dogrula.ters_yamalar(patches)
    assert dogrula.yama_uygula(new, inverse) == old
    assert dogrula.yama_uygula(old, dogrula.ters_yamalar(inverse)) == new


SWITCH_DEFAULTS = [
    *((('hesaplar', d, p), False) for d in dogrula.DILLER for p in dogrula.PLATFORMLAR),
    *((('turler', t), True) for t in dogrula.TURLER),
    (("klip", "youtube"), True),
]


@pytest.mark.parametrize("path,default", SWITCH_DEFAULTS)
@pytest.mark.parametrize("explicit", [None, False, True])
def test_switch_display_and_unchanged_save(path, default, explicit):
    old = {}
    if explicit is not None:
        dogrula._ata(old, list(path), explicit)
    effective = default if explicit is None else explicit
    name = '.'.join(path)
    if path[0] == 'hesaplar':
        fields = [f for d in yazma.hesap_matrisi(old)['diller'] for f in d['degerler']]
    else:
        fields = [f for b in yazma.ayar_alanlari(old) for f in b['alanlar']]
    field = next(f for f in fields if f['ad'] == name)
    assert field['deger'] is effective
    form = {'var:' + name: '1'}
    if effective:
        form[name] = '1'
    assert yazma.ayar_formu_coz(form, old) == (old, [])


@pytest.mark.parametrize("path,default", SWITCH_DEFAULTS)
def test_switch_change_and_undo_restores_absence(path, default):
    old = {path[0]: {}}
    name = '.'.join(path)
    form = {'var:' + name: '1'}
    if not default:
        form[name] = '1'
    new, errors = yazma.ayar_formu_coz(form, old)
    assert not errors
    assert dogrula.deger_al(new, path) is (not default)
    patches = dogrula.fark_yamalari(old, new)
    assert patches
    assert dogrula.yama_uygula(new, dogrula.ters_yamalar(patches)) == old


def test_all_editable_switches_have_tested_consumer_defaults():
    assert {p for p, _ in SWITCH_DEFAULTS} == {
        p for p, kind, _, _ in dogrula.AYAR_ALANLARI if kind == 'bool'}
