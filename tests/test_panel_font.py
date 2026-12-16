import base64
import io
import copy
import json
import subprocess
import types
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_font_gercek_ayristirma_turkce_lisans_ve_yol():
    from panel.font_kurallari import font_dogrula, EN_COK_FONT
    ham = (ROOT / "tools/yazi/Archivo-Regular.ttf").read_bytes()
    t = {"kimlik": "ek-deneme", "ad": "Deneme", "uzanti": ".ttf", "veri": base64.b64encode(ham).decode(),
         "lisans": "SIL Open Font License 1.1", "acik_depo": True}
    assert font_dogrula(t) == []
    for ek in ({"veri": base64.b64encode(b"bozuk").decode()}, {"uzanti": "../ttf"}, {"lisans": ""},
               {"acik_depo": False}, {"veri": base64.b64encode(b"x" * (EN_COK_FONT + 1)).decode()}):
        assert font_dogrula({**t, **ek})
    from fontTools.ttLib import TTFont
    f = TTFont(io.BytesIO(ham))
    for cmap in f["cmap"].tables:
        cmap.cmap.pop(ord("ğ"), None)
    cikti = io.BytesIO()
    f.save(cikti)
    assert font_dogrula({**t, "veri": base64.b64encode(cikti.getvalue()).decode()})


def test_font_woff2_gercek_ayristirilir():
    from panel.font_kurallari import font_dogrula
    from fontTools.ttLib import TTFont
    f = TTFont(ROOT / "tools/yazi/Archivo-Regular.ttf")
    f.flavor = "woff2"
    cikti = io.BytesIO()
    f.save(cikti)
    assert font_dogrula({"kimlik": "ek-woff", "ad": "Woff", "uzanti": ".woff2", "veri": base64.b64encode(cikti.getvalue()).decode(), "lisans": "OFL", "acik_depo": True}) == []


def test_instagram_varsayilan_eski_renderer_ile_piksel_piksel_ayni(tmp_path, monkeypatch):
    import sosyal_derle as sd
    from PIL import Image, ImageChops
    # Sabit önceki sürüm: varsayılan görünümün bağımsız referansı.
    kod = subprocess.run(['git', 'show', 'e07306793e:tools/sosyal_derle.py'], cwd=ROOT, capture_output=True, check=True).stdout.decode('utf-8')
    eski = types.ModuleType('onceki_sosyal_derle')
    eski.__file__ = str(ROOT / 'tools/sosyal_derle.py')
    exec(compile(kod, eski.__file__, 'exec'), eski.__dict__)
    haber = copy.deepcopy(json.loads((ROOT / 'data/icerik.json').read_text(encoding='utf-8'))[0])
    haber['tarih'] = date.today().isoformat()
    monkeypatch.setattr(sd, 'resmi_gorsel', lambda *a: None)
    eski.resmi_gorsel = lambda *a: None
    monkeypatch.setattr(sd, 'DILLER', ['tr', 'en'])
    eski.DILLER = ['tr', 'en']
    once, sonra, degisik = [tmp_path / a for a in ('once', 'sonra', 'degisik')]
    eski.kartlar([haber], cikti=once)
    sd.kartlar([haber], cikti=sonra)
    for p in once.glob('*.png'):
        with Image.open(p) as a, Image.open(sonra / p.name) as b:
            assert ImageChops.difference(a.convert('RGB'), b.convert('RGB')).getbbox() is None, p.name
    import klip_stil
    belge = klip_stil.yukle()
    belge['instagram'] = {'genis': 'anton'}
    monkeypatch.setattr(klip_stil, 'yukle', lambda **kw: belge)
    sd.kartlar([haber], cikti=degisik)
    p = Path(sd.kart_ad(haber['id'], 'tr', 'ig')).name
    with Image.open(sonra / p) as a, Image.open(degisik / p) as b:
        assert ImageChops.difference(a.convert('RGB'), b.convert('RGB')).getbbox() is not None


from test_panel_yazma import ortam, giris, git, onizle_onayla
from test_panel_duzenleyici import form_oku


@pytest.mark.parametrize('tur', ['font', 'tipografi'])
def test_font_ve_tipografi_gercek_kayit_geri_al_test_kopyasi(ortam, tur):
    c, origin, klon = ortam
    giris(c)
    adres = '/duzenleyiciler/' + tur
    once = json.loads((klon / 'otomasyon/stiller.json').read_text(encoding='utf-8'))
    sayfa = c.get(adres)
    assert sayfa.status_code == 200
    form = form_oku(sayfa.text)
    if tur == 'font':
        assert 'herkese açık' in sayfa.text
        form.update(ad='Test Archivo', lisans='SIL Open Font License 1.1', acik_depo='1')
        ham = (ROOT / 'tools/yazi/Archivo-Regular.ttf').read_bytes()
        r = c.post(adres, data=form, files={'font_dosya': ('Archivo.ttf', ham, 'font/ttf')})
        assert r.status_code == 200, r.text
        import re
        jeton = re.search(r'name="jeton" value="([^"]+)"', r.text)[1]
        r = c.post('/onay', data={'csrf': form['csrf'], 'jeton': jeton}, follow_redirects=False)
        assert r.status_code == 303, r.text
    else:
        form['genis'] = 'anton'
        onizle_onayla(c, adres, form, origin)
    assert json.loads(git(origin, 'show', 'main:otomasyon/stiller.json')) != once
    g = c.get('/api/history').json()['kayitlar'][0]
    assert g['durum'] == 'tamam', g
    assert c.post(f"/gecmis/{g['id']}/geri-al", data={'csrf': form['csrf'], 'geri': adres}, follow_redirects=False).status_code == 303
    assert json.loads(git(origin, 'show', 'main:otomasyon/stiller.json')) == once
