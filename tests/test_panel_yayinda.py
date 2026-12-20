"""E1 panel ekranları: paylaşılanı düzenleme (yalnız ctrl-agame YouTube başlık / açıklama / etiket).
Liste → düzenleme formu → önizleme (fark) → ikinci onay → komut; sonuç ve geri alma. Ağ ve gerçek hesap yok:
yazıcı geçici çıplak bir depoya yazar (test_panel_yazma düzeni)."""
import json
import re
from datetime import datetime, timedelta, timezone

import pytest

import test_panel_yazma as tpy
from panel import dogrula, yazma
from panel import paylasim_kurallari as pk
from test_panel_yazma import giris, jeton, ortam, yaz  # noqa: F401  (ortam: pytest fikstürü)

V1, V2, V3 = "AbCdEfGhIjK", "ZyXwVuTsRqP", "QwErTyUiOpA"
SLUG1, SLUG3 = "elden-ring-xbox-disc", "gta-6-fragman-iki"
ONCE = datetime.now(timezone.utc) - timedelta(hours=2)
SONUC_ID = "c" * 32


def _iso(t):
    return t.isoformat(timespec="seconds").replace("+00:00", "Z")


def _yt(kimlik, baslik, **ek):
    return {"kimlik": kimlik, "kanal_kimligi": "UCctrl", "tur": "SHORT", "baslik": baslik, "aciklama": f"{baslik} açıklaması",
            "url": f"https://www.youtube.com/shorts/{kimlik}", "zaman": "2026-12-14T09:00:00Z", "gorunurluk": "public",
            "gorunurluk_olculdu": _iso(ONCE - timedelta(hours=1)), "sure_sn": 30, "izlenme": 10, **ek}


@pytest.fixture()
def yama(monkeypatch):
    asil = tpy.ornek_depo

    def ornek(kok):
        asil(kok, an=_iso(ONCE - timedelta(hours=1)))
        kl = json.loads((kok / "sosyal" / "kanal-liste.json").read_text(encoding="utf-8"))
        kl["hesaplar"]["ctrl_agame_youtube"] = {"kanal_kimligi": "UCctrl", "durum": "tamam", "guncelleme": kl["guncelleme"], "ogeler": [
            _yt(V1, "Elden Ring disk sürümü", etiketler=["oyun", "İnceleme"]),
            _yt(V2, "Panel dışı video", etiketler=[]),
            _yt(V3, "Eski başlık"),                      # etiketler alanı yok: liste henüz eski ölçümden
        ]}
        yaz(kok / "sosyal" / "kanal-liste.json", kl)
        d = json.loads((kok / "sosyal" / "gonderilenler.json").read_text(encoding="utf-8"))
        for slug, kimlik in ((SLUG1, V1), (SLUG3, V3)):
            d[f"{slug}|tr|youtube|short"] = {"platform": "youtube", "kimlik": kimlik, "id": slug, "dil": "tr",
                                             "bicim": "short", "durum": "tamam", "zaman": "2026-12-14T09:00:00Z"}
        yaz(kok / "sosyal" / "gonderilenler.json", d)
        yaz(kok / "sosyal" / "marka-kimlik.json", {"surum": 1, "hesaplar": {
            "tr": {"marka": "ctrl-agame", "youtube_kanal_kimligi": "UCctrl"},
            "klip": {"marka": "komixi", "youtube_kanal_kimligi": "UCkomixi"}}})
        # V3 için daha önce yapılmış ve başarılı olmuş bir düzenleme (geri alınabilir)
        k = {"id": SONUC_ID, "tur": "yayin_guncelle", "oge": SLUG3, "dil": "tr", "ad": "youtube", "bicim": "short",
             "kimlik": V3, "alanlar": {"baslik": "Yeni başlık"}, "onceki_ozet": pk.yt_alan_ozeti({"baslik": "Eski başlık"}),
             "metin_ozeti": pk.yt_alan_ozeti({"baslik": "Yeni başlık"}), "olusturma": _iso(ONCE),
             "son": _iso(ONCE + timedelta(hours=6)), "kim": "sahip"}
        yaz(kok / dogrula.KOMUT, {"surum": 1, "komutlar": [k]})
        yaz(kok / dogrula.SONUC, {"surum": 1, "sonuclar": {SONUC_ID: {
            "id": SONUC_ID, "oge": SLUG3, "dil": "tr", "ad": "youtube", "durum": "tamam",
            "zaman": _iso(ONCE + timedelta(minutes=5)), "ayrinti": "Başlık güncellendi.",
            "yayin": {"islem": "guncelle", "kimlik": V3, "alanlar": ["baslik"], "yazildi": True,
                      "onceki": {"baslik": "Eski başlık"}, "sonraki": {"baslik": "Yeni başlık"}, "birim": 53}}}})
        return kok

    monkeypatch.setattr(tpy, "ornek_depo", ornek)


@pytest.fixture()
def yo(yama, ortam):  # noqa: F811
    c, origin, klon = ortam
    giris(c)
    return c, origin, klon


def komutlar(origin):
    return json.loads(tpy.git(origin, "show", f"main:{dogrula.KOMUT}"))["komutlar"]


def onizle(c, kimlik, **alan):
    sayfa = c.get(f"/yayinda/duzenle?kimlik={kimlik}")
    assert sayfa.status_code == 200, sayfa.text[:300]
    form = {"csrf": jeton(sayfa.text), "kimlik": kimlik}
    form.update(alan)
    return c.post("/yayinda/onizle", data=form, follow_redirects=False), form


# ---------------------------------------------------------------- liste
def test_gezintide_bag_var_yakinda_degil(yo):
    c, _, _ = yo
    s = c.get("/").text
    assert 'href="/yayinda"' in s and "Yakında" not in s


def test_liste_duzenlenebilir_ve_salt_okunur_satirlari_ayirir(yo):
    c, _, _ = yo
    s = c.get("/yayinda").text
    assert "Elden Ring disk sürümü" in s and f"/yayinda/duzenle?kimlik={V1}" in s
    assert "Panel dışı video" in s and f"/yayinda/duzenle?kimlik={V2}" not in s
    assert "panelden paylaşılmadığı" in s                    # neden düzenlenemediği tek cümleyle


def test_son_duzenlemeler_videonun_guncel_adini_gosterir(yo):
    c, _, _ = yo
    s = c.get("/yayinda").text
    son = s[s.index("Son düzenlemeler"):]
    assert ">Yeni başlık</a>" in son and ">Eski başlık</a>" not in son   # alan adı ya da eski liste adı değil


def test_instagram_duzenlenemez_tek_cumle_neden(yo):
    c, _, _ = yo
    s = c.get("/yayinda?hesap=ctrl_agame_instagram").text
    assert "Instagram" in s and "Instagram uygulamasından" in s and "/yayinda/duzenle" not in s


def test_komixi_salt_okunur(yo):
    c, _, _ = yo
    s = c.get("/yayinda?hesap=komixi_youtube").text
    assert "Açık klip" in s and "/yayinda/duzenle" not in s
    assert "Komixi videolarını burada düzenleyemezsin" in s and "ayrı bir taslak" in s
    assert "sonraki aşamada" not in s
    r = c.get("/yayinda/duzenle?kimlik=YTAAAAAAAA1")
    assert r.status_code == 404 and "Komixi" in r.text


def test_bilinmeyen_hesap_ve_video(yo):
    c, _, _ = yo
    assert c.get("/yayinda?hesap=bilinmeyen_hesap").status_code == 200          # varsayılana düşer, çökmez
    assert c.get("/yayinda/duzenle?kimlik=yok").status_code == 404
    assert c.get(f"/yayinda/duzenle?kimlik={V2}").status_code == 404             # panelden paylaşılmamış


def test_giris_olmadan_kapali(ortam):  # noqa: F811
    c, _, _ = ortam
    r = c.get("/yayinda", follow_redirects=False)
    assert r.status_code in (302, 303) and "/giris" in r.headers["location"]


# ---------------------------------------------------------------- form
def test_form_guncel_metni_ve_sinirlari_gosterir(yo):
    c, _, _ = yo
    s = c.get(f"/yayinda/duzenle?kimlik={V1}").text
    assert "Elden Ring disk sürümü" in s and "Elden Ring disk sürümü açıklaması" in s
    assert "oyun\nİnceleme" in s and "100" in s and 'name="etiketler"' in s


def test_etiket_listesi_yoksa_etiket_kapali_ve_aciklamali(yo):
    c, _, _ = yo
    s = c.get(f"/yayinda/duzenle?kimlik={V3}").text
    assert 'name="etiketler"' not in s and "etiket" in s.lower()


# ---------------------------------------------------------------- önizleme → onay
def test_onizleme_farki_gosterir_yazmaz_onay_komutu_yazar(yo):
    c, origin, _ = yo
    once = tpy.bas(origin)
    yeni = "Elden Ring: şık disk sürümü ğüşiöç"
    r, form = onizle(c, V1, baslik=yeni, aciklama="Elden Ring disk sürümü açıklaması", etiketler="oyun\nİnceleme")
    assert r.status_code == 200, r.text[:500]
    assert tpy.bas(origin) == once                                               # önizleme yazmaz
    assert "Elden Ring disk sürümü" in r.text and yeni in r.text and "Güncelle" in r.text
    assert "53" in r.text and "geri al" in r.text.lower()
    assert "Açıklama" not in re.sub(r"<p>.*?</p>", "", r.text.split("Ne değişecek")[1])  # yalnız değişen alan satırı
    r2 = c.post("/onay", data={"csrf": form["csrf"], "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    assert r2.status_code == 303
    k = [k for k in komutlar(origin) if k["tur"] == "yayin_guncelle" and k["kimlik"] == V1]
    assert len(k) == 1
    k = k[0]
    assert k["oge"] == SLUG1 and k["bicim"] == "short" and k["dil"] == "tr" and k["ad"] == "youtube"
    assert k["alanlar"] == {"baslik": yeni}
    assert k["onceki_ozet"] == pk.yt_alan_ozeti({"baslik": "Elden Ring disk sürümü"})
    assert k["metin_ozeti"] == pk.yt_alan_ozeti({"baslik": yeni})
    assert dogrula.komut_hatasi(k, yeni=True) == []
    # aynı video için bekleyen komut varken ikinci düzenleme reddedilir
    r3, _ = onizle(c, V1, baslik="Bir başka başlık", aciklama="x", etiketler="oyun")
    assert r3.status_code in (303, 409)
    s = c.get(r3.headers["location"]).text if r3.status_code == 303 else r3.text
    assert "bekleyen" in s.lower()
    assert len([k for k in komutlar(origin) if k.get("kimlik") == V1]) == 1


def test_etiket_degisikligi_cozulmus_listeyle_gider(yo):
    c, origin, _ = yo
    r, form = onizle(c, V1, baslik="Elden Ring disk sürümü", aciklama="Elden Ring disk sürümü açıklaması",
                     etiketler="oyun\nSoulslike\nİnceleme")
    assert r.status_code == 200, r.text[:500]
    c.post("/onay", data={"csrf": form["csrf"], "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    k = [k for k in komutlar(origin) if k.get("kimlik") == V1][0]
    assert k["alanlar"] == {"etiketler": ["oyun", "Soulslike", "İnceleme"]}
    assert k["onceki_ozet"] == pk.yt_alan_ozeti({"etiketler": ["oyun", "İnceleme"]})


@pytest.mark.parametrize("alan, beklenen", [
    ({"baslik": "a" * 101}, "100"),
    ({"baslik": "  "}, "boş"),
    ({"baslik": "a <b>"}, "işaretleri kullanılamaz"),
    ({"aciklama": "ç" * 2600}, "bayt"),
    ({"etiketler": "\n".join(["etiket" + str(i) for i in range(80)])}, "500"),
])
def test_kural_disi_metin_onaya_gelmez(yo, alan, beklenen):
    c, origin, _ = yo
    once = tpy.bas(origin)
    form = {"baslik": "Elden Ring disk sürümü", "aciklama": "Elden Ring disk sürümü açıklaması", "etiketler": "oyun, İnceleme"}
    form.update(alan)
    r, _ = onizle(c, V1, **form)
    assert r.status_code == 400 and beklenen in r.text and 'name="jeton"' not in r.text
    assert tpy.bas(origin) == once


def test_degisiklik_yoksa_onizleme_yok(yo):
    c, _, _ = yo
    r, _ = onizle(c, V1, baslik="Elden Ring disk sürümü", aciklama="Elden Ring disk sürümü açıklaması",
                  etiketler="oyun\nİnceleme")
    assert r.status_code == 303 and "de%C4%9Fi%C5%9Fmedi" in r.headers["location"]


def test_komixi_ve_instagram_onizlemesi_reddedilir(yo):
    c, origin, _ = yo
    once = tpy.bas(origin)
    sayfa = c.get(f"/yayinda/duzenle?kimlik={V1}")
    for kimlik in ("YTAAAAAAAA1", "ig1"):
        r = c.post("/yayinda/onizle", data={"csrf": jeton(sayfa.text), "kimlik": kimlik, "baslik": "x", "aciklama": "y"},
                   follow_redirects=False)
        assert r.status_code == 404
    assert tpy.bas(origin) == once


# ---------------------------------------------------------------- sonuç ve geri alma
def test_sonuc_gosterilir_guncel_metin_sonuctan_gelir(yo):
    c, _, _ = yo
    s = c.get(f"/yayinda/duzenle?kimlik={V3}").text
    assert "Güncellendi" in s and "Başlık güncellendi." in s
    assert 'value="Yeni başlık"' in s                                           # liste eski; son başarılı düzenleme esas
    assert "Geri al" in s


def test_geri_al_onizleme_ve_komut(yo):
    c, origin, _ = yo
    sayfa = c.get(f"/yayinda/duzenle?kimlik={V3}")
    r = c.post("/yayinda/geri-al", data={"csrf": jeton(sayfa.text), "hedef": SONUC_ID}, follow_redirects=False)
    assert r.status_code == 200, r.text[:500]
    assert "Yeni başlık" in r.text and "Eski başlık" in r.text and "Geri al" in r.text
    r2 = c.post("/onay", data={"csrf": jeton(sayfa.text), "jeton": jeton(r.text, "jeton")}, follow_redirects=False)
    assert r2.status_code == 303
    k = [k for k in komutlar(origin) if k["tur"] == "yayin_geri_al"]
    assert len(k) == 1 and k[0]["hedef"] == SONUC_ID and k[0]["kimlik"] == V3 and k[0]["oge"] == SLUG3
    assert dogrula.komut_hatasi(k[0], yeni=True) == []


def test_gecersiz_geri_al_hedefi(yo):
    c, origin, _ = yo
    once = tpy.bas(origin)
    sayfa = c.get(f"/yayinda/duzenle?kimlik={V3}")
    for hedef in ("d" * 32, "kisa"):
        r = c.post("/yayinda/geri-al", data={"csrf": jeton(sayfa.text), "hedef": hedef}, follow_redirects=False)
        assert r.status_code in (303, 404)
    assert tpy.bas(origin) == once


def test_durum_adlari_duzenleme_icin_dogru():
    assert "elle_bak" in yazma.KOMUT_DURUM
    from panel import yayinda
    assert yayinda.durum_adi("yayin_guncelle", "tamam")[0] == "Güncellendi"
    assert yayinda.durum_adi("yayin_geri_al", "tamam")[0] == "Geri alındı"
    assert yayinda.durum_adi("yayin_guncelle", "elle_bak")[1] == "kotu"


def test_ayni_video_icin_ikinci_onay_ve_kopya_gecikmesi(tmp_path, yama):
    """İki sekmeden aynı anda onay ve yazıcının yazdığı komut panel kopyasına henüz gelmemişken ikinci düzenleme
    geçemez; başarısız yazmadan sonra ayrım kalkar."""
    from types import SimpleNamespace
    from panel import yayinda
    p = SimpleNamespace(kok=tpy.ornek_depo(tmp_path))
    k = {"id": "a" * 32, "tur": "yayin_guncelle", "kimlik": V1, "oge": SLUG1, "bicim": "short",
         "ad": "youtube", "dil": "tr", "alanlar": {"baslik": "Yeni"},
         "onceki_ozet": pk.yt_alan_ozeti({"baslik": "Elden Ring disk sürümü"}), "metin_ozeti": pk.yt_alan_ozeti({"baslik": "Yeni"})}
    kanit = yayinda._kanit("UCctrl", k)
    assert yayinda.onay_al(p, k, kanit) is None
    assert yayinda.onay_al(p, {**k, "id": "b" * 32}) == yayinda.BEKLEYEN          # ilk onay sürerken
    yayinda.onay_birak(p, k, {"durum": "tamam"})
    assert yayinda.bekleyen_var(p, V1)                                            # kopyada yok ama yazıldı
    assert yayinda.onay_al(p, {**k, "id": "b" * 32}) == yayinda.BEKLEYEN
    q = SimpleNamespace(kok=tmp_path)                                             # başka panel: ayrı bellek
    assert yayinda.onay_al(q, k, kanit) is None
    yayinda.onay_birak(q, k, {"durum": "hata"})
    assert not yayinda.bekleyen_var(q, V1)
