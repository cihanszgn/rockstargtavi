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
