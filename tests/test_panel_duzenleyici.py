"""Manual text overlays survive automatic refreshes; only validated data reaches the writer."""
import copy
import json
from pathlib import Path

import pytest
import html
import re

from panel import dogrula
from panel.yazici_istemci import yeni_istek
from test_panel_yazma import ortam, giris, git, jeton, bas, onizle_onayla

ROOT = Path(__file__).resolve().parents[1]


def test_haber_elle_yazilan_metin_otomatik_veriden_ustun():
    from panel.icerik_kurallari import haberleri_uygula
    eski = {"id": "ornek", "diller": {"tr": {"baslik": "Otomatik", "metin": "Yeni"}}}
    belge = {"haber": {"ornek": {"tr": {"baslik": "Elle", "ozet": "Özet", "metin": "Korunur"}}}}
    sonuc = haberleri_uygula([eski], belge)
    assert sonuc[0]["diller"]["tr"]["baslik"] == "Elle"
    assert eski["diller"]["tr"]["baslik"] == "Otomatik"


def test_haber_kisa_metin_yazici_tarafindan_reddedilir():
    from panel.icerik_kurallari import METIN
    istek = yeni_istek("yama", METIN, "Haber yazısını düzenle", "Test", yamalar=[
        {"yol": ["haber", "ornek"], "yeni": {"tr": {"baslik": "Başlık", "ozet": "Özet", "metin": "Çok kısa"}}}])
    dogrula.istek_dogrula(istek)
    with pytest.raises(dogrula.Hata, match="80"):
        dogrula.uygula(METIN, None, istek)


def test_model_yasak_ve_serbest_komut_reddedilir():
    from panel.icerik_kurallari import MODEL
    for kimlik in ("gpt-6.2-sol", "gpt-6.2-astra", "haiku", "cmd /c zarar"):
        istek = yeni_istek("yama", MODEL, "Model sırasını düzenle", "Test", yamalar=[
            {"yol": ["haber", "yazar"], "yeni": [kimlik]}])
        with pytest.raises(dogrula.Hata):
            dogrula.uygula(MODEL, None, istek)


def test_model_bos_ayar_canli_varsayilani_degistirmez():
    from panel.icerik_kurallari import modelleri_uygula
    eski = {"yazar": [{"ad": "mevcut", "komut": ["dokunma"]}]}
    assert modelleri_uygula(eski, "haber", {}) == eski
    assert eski == {"yazar": [{"ad": "mevcut", "komut": ["dokunma"]}]}


def test_senaryo_kaynak_degismisse_elle_yazi_sessizce_kaybolmaz():
    from panel.icerik_kurallari import senaryoyu_uygula
    with pytest.raises(ValueError, match="değişti"):
        senaryoyu_uygula({"sahneler": []}, {"kaynak": "0" * 64, "yazilar": {"0/anlatim": "Elle"}})


def form_oku(s):
    s = s[s.index('<form method="post" action="/duzenleyiciler/'):]
    s = s[:s.index("</form>")]
    sonuc = {}
    for a in re.findall(r"<input([^>]*)>", s):
        if 'type="checkbox"' in a and " checked" not in a:
            continue
        ad = re.search(r'name="([^"]+)"', a)
        v = re.search(r'value="([^"]*)"', a)
        if ad:
            sonuc[html.unescape(ad[1])] = html.unescape(v[1]) if v else ""
    for ad, v in re.findall(r'<textarea[^>]*name="([^"]+)"[^>]*>(.*?)</textarea>', s, re.S):
        sonuc[html.unescape(ad)] = html.unescape(v)
    for ad, govde in re.findall(r'<select[^>]*name="([^"]+)"[^>]*>(.*?)</select>', s, re.S):
        m = re.search(r'<option value="([^"]*)" selected', govde)
        sonuc[ad] = html.unescape(m[1]) if m else ""
    return sonuc


@pytest.mark.parametrize("tur", ["yayincilar", "modeller-haber", "modeller-klip", "haber", "senaryo"])
def test_editor_gercek_yazici_kaydet_ve_geri_al_test_kopyasi(ortam, tur):
    from panel import icerik_kurallari as K
    from test_video_uret import haber, senaryo
    c, origin, klon = ortam
    h, s = haber(), senaryo()
    h["diller"]["tr"]["metin"] += "\n\n" + "Bu güncelleme oyuncular için yeni bilgiler ve önemli ayrıntılar sunuyor. " * 8
    for d in K.DILLER:
        if d != "tr":
            h["diller"][d] = copy.deepcopy(h["diller"]["tr"])
    for yol, b in ((K.YAYINCI, json.loads((ROOT / K.YAYINCI).read_text(encoding="utf-8"))),
                   ("data/icerik.json", [h]), (f"video/senaryo/{h['id']}-tr.json", s)):
        p = klon / yol
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
        git(klon, "add", "--", yol)
    git(klon, "commit", "-qm", "Test içeriği")
    git(klon, "push", "-q", "origin", "main")
    giris(c)
    adres = f"/duzenleyiciler/{tur}"
    assert c.get(adres).status_code == 200
    form = form_oku(c.get(adres).text)
    if tur == "yayincilar":
        form["ad"] += " Test"
        dosya = K.YAYINCI
    elif tur.startswith("modeller-"):
        form["model-0"] = "claude-opus-5-5"
        form["model-1"] = "gpt-6.1-sol"
        dosya = K.MODEL
    elif tur == "haber":
        form["baslik"] = "Ornek Oyun yamasının ayrıntıları"
        dosya = K.METIN
    else:
        form["5/veri/cagri"] = "Ayrıntıları sitemizde oku"
        dosya = K.METIN
    once = json.loads((klon / dosya).read_text(encoding="utf-8")) if (klon / dosya).exists() else dogrula.BOS_BELGE[dosya]
    onizle_onayla(c, adres, form, origin)
    sonra = json.loads(git(origin, "show", f"main:{dosya}"))
    assert sonra != once
    gecmis = c.get("/api/history").json()["kayitlar"][0]
    assert gecmis["durum"] == "tamam"
    r = c.post(f"/gecmis/{gecmis['id']}/geri-al", data={"csrf": form["csrf"], "geri": adres}, follow_redirects=False)
    assert r.status_code == 303
    assert json.loads(git(origin, "show", f"main:{dosya}")) == once


def test_yeni_editor_girissiz_yazma_401(ortam):
    c, origin, _ = ortam
    once = bas(origin)
    for tur in ("yayincilar", "modeller-haber", "modeller-klip", "haber", "senaryo"):
        assert c.post(f"/duzenleyiciler/{tur}", data={}).status_code == 401
    assert bas(origin) == once


def test_dili_kalmayan_elle_yazi_haber_duzenleyicisini_dusurmez_kaldirilabilir(ortam):
    """Haberde artık olmayan dilin elle yazısı: sayfa açılır, Türkçe uyarı görünür, yazı kaldırılabilir;
    olmayan dile yeni yazı ise yine kaydedilmez."""
    from panel import icerik_kurallari as K
    from test_video_uret import haber
    c, origin, klon = ortam
    h = haber()
    h["diller"]["tr"]["metin"] += "\n\n" + "Bu güncelleme oyuncular için yeni bilgiler ve önemli ayrıntılar sunuyor. " * 8
    h["diller"]["en"] = copy.deepcopy(h["diller"]["tr"])
    bayat = copy.deepcopy(h["diller"]["tr"])
    belge = {"haber": {h["id"]: {"de": bayat}}, "senaryo": {}}
    for yol, b in (("data/icerik.json", [h]), (K.METIN, belge)):
        p = klon / yol
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
        git(klon, "add", "--", yol)
    git(klon, "commit", "-qm", "Bayat elle yazı")
    git(klon, "push", "-q", "origin", "main")
    giris(c)
    r = c.get("/duzenleyiciler/haber")
    assert r.status_code == 200, r.text
    assert "artık bu dilde yayımlanmıyor" in r.text and "de" in r.text
    assert 'name="kaldir_dil" value="de"' in r.text
    # olmayan dile yazı kaydedilmez (önizlemeye bile geçmez)
    once = bas(origin)
    form = form_oku(c.get("/duzenleyiciler/haber?dil=de").text)
    assert form["dil"] == "de"
    r = c.post("/duzenleyiciler/haber", data=form)
    assert r.status_code == 400 and "bu dil yok" in r.text
    assert bas(origin) == once
    # var olan dilde düzenleme bayat yazı yüzünden engellenmez
    form = form_oku(c.get("/duzenleyiciler/haber").text)
    form["baslik"] = "Ornek Oyun yamasının ayrıntıları"
    onizle_onayla(c, "/duzenleyiciler/haber", form, origin)
    sonra = json.loads(git(origin, "show", f"main:{K.METIN}"))
    assert sonra["haber"][h["id"]]["tr"]["baslik"] == "Ornek Oyun yamasının ayrıntıları"
    assert sonra["haber"][h["id"]]["de"] == bayat
    # bayat yazıyı kaldır
    form = form_oku(c.get("/duzenleyiciler/haber").text)
    form["kaldir_dil"] = "de"
    onizle_onayla(c, "/duzenleyiciler/haber", form, origin)
    sonra = json.loads(git(origin, "show", f"main:{K.METIN}"))
    assert "de" not in sonra["haber"][h["id"]] and "tr" in sonra["haber"][h["id"]]
    assert "artık bu dilde yayımlanmıyor" not in c.get("/duzenleyiciler/haber").text


def test_yazici_olmayan_dile_yeni_ya_da_degisen_yaziyi_reddeder_bayati_engel_saymaz(tmp_path):
    from panel import icerik_kurallari as K
    (tmp_path / "data").mkdir()
    (tmp_path / "data/icerik.json").write_text(json.dumps([{"id": "ornek", "diller": {"tr": {}}}]), encoding="utf-8")
    eski = {"haber": {"ornek": {"de": {"baslik": "Alt"}}}, "senaryo": {}}
    K.baglam_dogrula(tmp_path, K.METIN, copy.deepcopy(eski), eski)                    # bayat, değişmedi: geçer
    K.baglam_dogrula(tmp_path, K.METIN, {"haber": {}, "senaryo": {}}, eski)           # kaldırma: geçer
    for yeni in ({"haber": {"ornek": {"de": {"baslik": "Neu"}}}, "senaryo": {}},
                 {"haber": {"ornek": {"de": {"baslik": "Alt"}, "fr": {"baslik": "X"}}}, "senaryo": {}},
                 {"haber": {"yok": {"tr": {"baslik": "X"}}}, "senaryo": {}}):
        with pytest.raises(ValueError, match="artık yok"):
            K.baglam_dogrula(tmp_path, K.METIN, yeni, eski)
