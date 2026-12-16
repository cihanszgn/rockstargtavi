import pytest
from tools import site_derle, panel_icerik


def test_site_compiler_applies_manual_news_before_build(monkeypatch):
    class Applied(Exception):
        pass
    def uygula(kok, veri):
        assert veri == [{'id': 'ornek'}]
        raise Applied
    monkeypatch.setattr(panel_icerik, 'haberler', uygula)
    monkeypatch.setattr(site_derle, '_json', lambda *a: pytest.fail('Manual text overlay was bypassed'))
    with pytest.raises(Applied):
        site_derle.derle([{'id': 'ornek'}])


def _bayat_kaplama(tmp_path):
    import json
    (tmp_path / 'otomasyon').mkdir()
    belge = {'haber': {'ornek': {'tr': {'baslik': 'Elle'}, 'de': {'baslik': 'Weg'}}}}
    (tmp_path / 'otomasyon/panel-metinler.json').write_text(json.dumps(belge), encoding='utf-8')
    return [{'id': 'ornek', 'diller': {'tr': {'baslik': 'Otomatik'}, 'en': {'baslik': 'Auto'}}}], belge


def test_build_path_skips_overlay_for_missing_language_with_warning(tmp_path, capsys):
    veri, _ = _bayat_kaplama(tmp_path)
    sonuc = panel_icerik.haberler(tmp_path, veri)
    assert sonuc[0]['diller']['tr']['baslik'] == 'Elle'
    assert 'de' not in sonuc[0]['diller']
    assert sonuc[0]['diller']['en']['baslik'] == 'Auto'
    hata = capsys.readouterr().err
    assert 'UYARI' in hata and 'ornek' in hata and 'de' in hata


def test_strict_overlay_still_rejects_missing_language(tmp_path):
    from panel.icerik_kurallari import haberleri_uygula
    veri, belge = _bayat_kaplama(tmp_path)
    with pytest.raises(ValueError):
        haberleri_uygula(veri, belge)
