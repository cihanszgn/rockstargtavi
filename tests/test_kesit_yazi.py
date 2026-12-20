"""Faz D taslak sayfası: taslağa özel yazı görünümü (yazı tipi, boyut, renk, vurgu rengi, altyazı konumu).
Boş seçim = stilin ayarı: eski taslak ve otomatik çıktı aynı kalır. Kurallar tek yerde (panel/stil_kurallari.py),
Türkçe harf denetimi panel/font_kurallari.py'de."""
import copy
import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from panel import font_kurallari, stil_kurallari  # noqa: E402

BELGE = json.loads((ROOT / "otomasyon" / "stiller.json").read_text(encoding="utf-8"))
TIPLER = ("anton", "archivo-genis", "archivo-yari")


# ---------------------------------------------------------------- ortak kural: yazi_coz
def test_bos_secim_stilin_ayari_demek():
    assert stil_kurallari.yazi_coz({}, TIPLER) == ({}, [])
    bos = {"kanca": {"yazi_tipi": "", "boyut": "", "renk": "", "zemin_renk": ""},
           "altyazi": {"yazi_tipi": "", "boyut": "", "renk": "", "vurgu_renk": "", "konum": ""}}
    assert stil_kurallari.yazi_coz(bos, TIPLER) == ({}, [])


def test_gecerli_secim_duzgunlenir():
    ham = {"kanca": {"yazi_tipi": "archivo-genis", "boyut": "64", "renk": "#ff0000", "zemin_renk": ""},
           "altyazi": {"yazi_tipi": "", "boyut": 72, "renk": "", "vurgu_renk": "#00ff00", "konum": "asagi"}}
    yazi, h = stil_kurallari.yazi_coz(ham, TIPLER)
    assert h == []
    assert yazi == {"kanca": {"yazi_tipi": "archivo-genis", "boyut": 64, "renk": "#FF0000"},
                    "altyazi": {"boyut": 72, "vurgu_renk": "#00FF00", "konum": "asagi"}}


@pytest.mark.parametrize("ham, parca", [
    ({"kanca": {"yazi_tipi": "silinmis"}}, "artık listede yok"),
    ({"altyazi": {"yazi_tipi": "arial-kalin"}}, "artık listede yok"),
    ({"kanca": {"renk": "kırmızı"}}, "Kanca yazı rengi"),
    ({"altyazi": {"vurgu_renk": "#12345"}}, "Altyazı vurgu rengi"),
    ({"altyazi": {"boyut": "200"}}, "32–96"),
    ({"kanca": {"boyut": "20"}}, "40–84"),
    ({"kanca": {"boyut": "kocaman"}}, "40–84"),
    ({"altyazi": {"konum": "tavan"}}, "Altyazı konumu"),
    ({"altyazi": {"egri": 3}}, "alanları geçersiz"),
    ({"baska": {}}, "alanları geçersiz"),
    ("bozuk", "alanları geçersiz"),
])
def test_gecersiz_secim_turkce_hata(ham, parca):
    yazi, h = stil_kurallari.yazi_coz(ham, TIPLER)
    assert yazi == {} and h and any(parca in x for x in h), h


def test_uygula_bos_secimde_stili_degistirmez_ve_kopya_doner():
    stil = copy.deepcopy(BELGE["stiller"][1])
    once = copy.deepcopy(stil)
    sonra = stil_kurallari.yazi_uygula(stil, {})
    assert sonra == once and stil == once and sonra is not stil


def test_uygula_secimi_kart_ve_altyazi_bolumune_yazar():
    stil = copy.deepcopy(BELGE["stiller"][1])
    s = stil_kurallari.yazi_uygula(stil, {
        "kanca": {"yazi_tipi": "archivo-genis", "boyut": 56, "renk": "#FF0000", "zemin_renk": "#112233"},
        "altyazi": {"yazi_tipi": "archivo-yari", "boyut": 72, "renk": "#00FF00", "vurgu_renk": "#0000FF",
                    "konum": "en-asagi"}})
    ac, ay = s["aciklama"], s["altyazi"]
    assert (ac["yazi_tipi"], ac["boyut_en_cok"], ac["yazi_renk"], ac["kutu_renk"]) == \
        ("archivo-genis", 56, "#FF0000", "#112233")
    assert (ay["yazi_tipi"], ay["boyut"], ay["renk"], ay["vurgu_renk"]) == ("archivo-yari", 72, "#00FF00", "#0000FF")
    assert ay["alt_pay"] == stil_kurallari.YAZI_KONUM["en-asagi"] < 955
    assert stil["aciklama"]["yazi_tipi"] == "anton"          # kaynak stil değişmez


def test_uygula_yalniz_altyazi_boyutu_secilince_konum_stilin_ayari():
    s = stil_kurallari.yazi_uygula(BELGE["stiller"][1], {"altyazi": {"boyut": 64}})
    assert s["altyazi"]["alt_pay"] == 955 and s["altyazi"]["boyut"] == 64
    assert s["aciklama"] == BELGE["stiller"][1]["aciklama"]


# ---------------------------------------------------------------- sunulan yazı tipleri (Türkçe harf denetimi)
def _eksik_font(kok: pathlib.Path) -> str:
    from fontTools import subset
    from fontTools.ttLib import TTFont
    f = TTFont(str(ROOT / "otomasyon" / "fontlar" / "Anton-Regular.ttf"))
    s = subset.Subsetter()
    s.populate(text="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz ")
    s.subset(f)
    yol = kok / "otomasyon" / "fontlar" / "Eksik.ttf"
    yol.parent.mkdir(parents=True, exist_ok=True)
    f.save(str(yol))
    return "otomasyon/fontlar/Eksik.ttf"


def test_sunulan_yazi_tipleri_turkce_harfi_olanlar(tmp_path):
    belge = copy.deepcopy(BELGE)
    belge["yazi_tipleri"].append({"kimlik": "eksik", "ad": "Eksik", "dosya": _eksik_font(tmp_path), "lisans": "OFL"})
    belge["yazi_tipleri"].append({"kimlik": "kayip", "ad": "Kayıp", "dosya": "otomasyon/fontlar/Yok.ttf",
                                  "lisans": "OFL"})
    sunulan, dislanan = font_kurallari.sunulan_yazi_tipleri(belge, (tmp_path, ROOT))
    assert [t["kimlik"] for t in sunulan] == ["anton", "archivo-genis", "archivo-yari"]
    assert all(pathlib.Path(t["yol"]).is_file() and t["ad"] for t in sunulan)
    neden = dict(dislanan)
    assert set(neden) == {"arial-kalin", "eksik", "kayip"}
    assert "ğ" in neden["eksik"] or "Türkçe" in neden["eksik"]
    assert "sistem" in neden["arial-kalin"].lower()
    assert "dosya" in neden["kayip"].lower()


# ---------------------------------------------------------------- PC tarafı: kart, altyazı ve iş paketi
import kesit_uret as ku  # noqa: E402
import klip_stil  # noqa: E402

UZUN = "Bunu kimse beklemiyordu ama oldu işte, herkes şaşırdı kaldı"


def test_kart_boyutu_secilen_en_coku_asmaz_ve_secimsiz_ayni():
    s = klip_stil.stil_bul("B")
    once = ku.kanca_karti("Bak şuna!", s, ust_bant=None)
    assert once["boyut"] > 48
    k = ku.kanca_karti("Bak şuna!", stil_kurallari.yazi_uygula(s, {"kanca": {"boyut": 48}}), ust_bant=None)
    assert k["boyut"] <= 48
    ayni = ku.kanca_karti("Bak şuna!", stil_kurallari.yazi_uygula(s, {}), ust_bant=None)
    assert ayni["boyut"] == once["boyut"] and ayni["resim"].tobytes() == once["resim"].tobytes()


def test_buyuk_altyazi_secilince_kart_altyazinin_ustunde_kalir():
    s = stil_kurallari.yazi_uygula(klip_stil.stil_bul("B"), {"kanca": {"boyut": 84}, "altyazi": {"boyut": 96}})
    k = ku.kanca_karti(UZUN, s, ust_bant=None)
    assert k["y"] + k["resim"].size[1] - k["golge_pay"] <= 1920 - 955 - round(2.6 * 96)


def test_altyazi_konumu_ass_alt_payina_gider(tmp_path, monkeypatch):
    s = stil_kurallari.yazi_uygula(klip_stil.stil_bul("B"), {"altyazi": {"konum": "en-asagi"}})
    gorulen = {}

    def casus(olaylar, alt_pay=955, altyazi=None):
        gorulen["alt_pay"] = alt_pay
        raise RuntimeError("dur")
    monkeypatch.setattr(ku.klip_kurgu, "ass_yaz", casus)
    with pytest.raises(RuntimeError):
        ku.cikti_uret(tmp_path / "yok.mp4", tmp_path / "c.mp4", bilgi={"sure": 10, "genislik": 1920,
                      "yukseklik": 1080}, bas=0, bit=5, yerlesim="kirp", efekt="sade", vurgular=[],
                      olaylar=[{"kelimeler": []}], kanca="", stil=s, calisma=tmp_path / "c", ff="ffmpeg")
    assert gorulen["alt_pay"] == 560


def _sahte_cikti(monkeypatch):
    alinan = {}

    def cikti_uret(ham, cikti, **kw):
        alinan.update(kw)
        pathlib.Path(cikti).write_bytes(b"mp4")
        return {"genislik": 1080, "yukseklik": 1920, "sure": 5.0}
    monkeypatch.setattr(ku, "cikti_uret", cikti_uret)
    monkeypatch.setattr(ku, "poster_uret", lambda ff, c, p, s: pathlib.Path(p).write_bytes(b"jpg"))
    monkeypatch.setattr(ku, "ffprobe_bilgi", lambda yol: {"sure": 10.0, "genislik": 1920, "yukseklik": 1080,
                                                          "fps": 30.0, "ses": False, "bicim": "mp4"})
    return alinan


class Istemci:
    def __init__(self, kaynak):
        self.kaynak, self.medya = kaynak, {}

    def ham_indir(self, taslak, hedef, boyut):
        pathlib.Path(hedef).write_bytes(self.kaynak)

    def medya_koy(self, yol, uzanti):
        import hashlib
        b = pathlib.Path(yol).read_bytes()
        self.medya[hashlib.sha256(b).hexdigest() + "." + uzanti] = b
        return hashlib.sha256(b).hexdigest() + "." + uzanti


def _is(yazi=None):
    import hashlib
    ham = b"ham-video"
    ayar = {"secim": {"bas": 0.0, "bit": 5.0, "otomatik": False}, "stil": "B", "efekt": "sade",
            "yerlesim": "kirp", "hedef": {"kanal": "komixi", "platformlar": ["youtube"]}, "vurgular": [1.0],
            "metin": {"baslik": "b", "aciklama": "", "etiketler": [], "kanca": "Bak şuna!"}, "altyazi": []}
    if yazi is not None:
        ayar["yazi"] = yazi
    return ham, {"taslak": "b" * 32, "mod": "yeniden", "surum_no": 2,
                 "ham": {"sha256": hashlib.sha256(ham).hexdigest(), "boyut": len(ham), "uzanti": "mp4",
                         "sure": 10.0, "genislik": 1920, "yukseklik": 1080, "ses": False}, "ayar": ayar}


def test_is_yazi_secimini_stile_uygular_ve_pakette_bildirir(tmp_path, monkeypatch):
    alinan = _sahte_cikti(monkeypatch)
    yazi = {"kanca": {"yazi_tipi": "archivo-genis", "renk": "#FF0000"}, "altyazi": {"boyut": 72}}
    ham, veri = _is(yazi)
    ist = Istemci(ham)
    sonuc = ku.isle(veri, ist, tmp_path / "is", dokum=lambda s, h: {"segmentler": []})
    stil = alinan["stil"]
    assert stil["aciklama"]["yazi_tipi"] == "archivo-genis" and stil["aciklama"]["yazi_renk"] == "#FF0000"
    assert stil["altyazi"]["boyut"] == 72 and stil["altyazi"]["alt_pay"] == 955
    assert json.loads(ist.medya[sonuc["paket"]])["yazi"] == yazi


def test_is_secimsizse_eskisi_gibi_ve_paket_bos_secim_bildirir(tmp_path, monkeypatch):
    alinan = _sahte_cikti(monkeypatch)
    ham, veri = _is()
    ist = Istemci(ham)
    sonuc = ku.isle(veri, ist, tmp_path / "is", dokum=lambda s, h: {"segmentler": []})
    assert alinan["stil"] == "B"                                  # eski yol: stil kimliği aynen gider
    assert json.loads(ist.medya[sonuc["paket"]])["yazi"] == {}


@pytest.mark.parametrize("yazi, parca", [
    ({"kanca": {"yazi_tipi": "silinmis"}}, "artık listede yok"),
    ({"altyazi": {"renk": "mavi"}}, "Altyazı rengi"),
])
def test_is_gecersiz_secimde_turkce_hata_ve_video_uretmez(tmp_path, monkeypatch, yazi, parca):
    alinan = _sahte_cikti(monkeypatch)
    ham, veri = _is(yazi)
    with pytest.raises(ku.UretimHatasi, match=parca):
        ku.isle(veri, Istemci(ham), tmp_path / "is", dokum=lambda s, h: {"segmentler": []})
    assert not alinan


# ---------------------------------------------------------------- "Daha yukarı": kanca kartına çarpmadan
@pytest.mark.parametrize("kimlik", ["A", "B", "C"])
@pytest.mark.parametrize("bant", [None, 656, 760, 900])
@pytest.mark.parametrize("alt_boy", [56, 96])
def test_yukari_altyazi_kanca_kartina_carpmaz(kimlik, bant, alt_boy):
    yazi, h = stil_kurallari.yazi_coz({"kanca": {"boyut": 84}, "altyazi": {"boyut": alt_boy, "konum": "yukari"}}, TIPLER)
    assert h == []
    s = stil_kurallari.yazi_uygula(klip_stil.stil_bul(kimlik), yazi)
    pay = s["altyazi"]["alt_pay"]
    assert pay > stil_kurallari.YAZI_ALT_PAY                       # gerçekten yukarıda
    altyazi_ust = 1920 - pay - round(2.6 * alt_boy)                 # en çok 2 satırlık bloğun üstü
    for kanca in ("Bak şuna!", UZUN):
        k = ku.kanca_karti(kanca, s, ust_bant=bant)
        ust, alt = k["kutu"][1], k["kutu"][3]
        assert ust >= ku.KART["ust_sinir"] and alt <= altyazi_ust, (kanca, k["kutu"], altyazi_ust)


def test_yukari_secilmeyince_cikti_ayni():
    s = klip_stil.stil_bul("B")
    once = ku.kanca_karti(UZUN, s, ust_bant=None)
    ayni = ku.kanca_karti(UZUN, stil_kurallari.yazi_uygula(s, {}), ust_bant=None)
    assert ayni["resim"].tobytes() == once["resim"].tobytes() and ayni["kutu"] == once["kutu"]
