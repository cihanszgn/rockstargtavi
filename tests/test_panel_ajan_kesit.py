"""Faz D bilgisayar ajanı işleri (tools/panel_ajan.py): `kesit_isle` (yüklenen kesitten taslak sürümü) ve
`kesit_hazirla` (Cio'nun Paylaş onayından sonra onaylanan sürümü genel medya dizinine koyma + paylaşım turu).
Gerçek sunucu, gerçek scp ve gerçek hesap yok."""
import hashlib
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

import panel_ajan as pa  # noqa: E402

VIDEO, POSTER = b"\x00\x00\x00\x18ftypmp42 kesit video", b"\xff\xd8\xff poster"
VSHA, PSHA = hashlib.sha256(VIDEO).hexdigest(), hashlib.sha256(POSTER).hexdigest()
TASLAK = "a" * 32


class SahteKesitIstemci:
    def __init__(self, dosyalar=None):
        self.dosyalar = dict(dosyalar if dosyalar is not None else {VSHA + ".mp4": VIDEO, PSHA + ".jpg": POSTER})
        self.istenen, self.konan = [], []

    def kesit_medya_al(self, ad, hedef):
        self.istenen.append(ad)
        if ad not in self.dosyalar:
            raise pa.Kalici("yok")
        pathlib.Path(hedef).write_bytes(self.dosyalar[ad])

    def kesit_ham_indir(self, taslak, hedef, boyut):
        self.istenen.append(("ham", taslak, boyut))
        pathlib.Path(hedef).write_bytes(b"ham")

    def kesit_medya_koy(self, yol, uzanti):
        ad = hashlib.sha256(pathlib.Path(yol).read_bytes()).hexdigest() + "." + uzanti
        self.konan.append(ad)
        return ad


@pytest.fixture()
def ortam(tmp_path, monkeypatch):
    monkeypatch.setenv("KOMIXI_PANEL_DIZIN", str(tmp_path / "panel"))
    monkeypatch.delenv("KLIP_YUKLEME_HEDEFI", raising=False)
    calisma = tmp_path / "calisma"
    calisma.mkdir()
    monkeypatch.setattr(pa.yk, "calisma_dizini", lambda: calisma)       # klip kilidi gerçek hatta değil, geçici dizinde
    d = {"scp": [], "uzak": {}, "tur": 0, "calisma": calisma}
    monkeypatch.setattr(pa.ky, "scp_yukle", lambda yerel, hedef, ad: d["scp"].append(
        (ad, hashlib.sha256(pathlib.Path(yerel).read_bytes()).hexdigest(), hedef)))
    monkeypatch.setattr(pa.ky, "uzak_boyut", lambda hedef, ad: d["uzak"].get(ad))
    monkeypatch.setattr(pa.ky, "paylasim_turu_baslat", lambda: d.__setitem__("tur", d["tur"] + 1))
    return d


def veri(**ek):
    v = {"oge": "kesit:" + TASLAK, "taslak": TASLAK, "komut": "k1", "mp4": VSHA + ".mp4", "video_sha256": VSHA,
         "poster": PSHA + ".jpg"}
    v.update(ek)
    return v


def ajan(istemci):
    return pa.Ajan(istemci, arka_plan=False)


def test_kesit_isleri_izinli_ve_agir():
    assert {"kesit_isle", "kesit_hazirla"} <= pa.AGIR and {"kesit_isle", "kesit_hazirla"} <= pa.IZINLI
    assert pa.IS_AD["kesit_isle"] and pa.IS_AD["kesit_hazirla"]


def test_hazirla_posteri_once_videoyu_sonra_kesit_adlariyla_yukler_ve_turu_baslatir(ortam):
    i = SahteKesitIstemci()
    assert ajan(i).is_kesit_hazirla(veri()) == {"durum": "hazir"}
    assert [a for a, _, _ in ortam["scp"]] == ["kesit-" + PSHA + ".jpg", "kesit-" + VSHA + ".mp4"]
    assert [s for _, s, _ in ortam["scp"]] == [PSHA, VSHA]
    assert all(h == pa.ky.YUKLEME_HEDEFI_VARSAYILAN for _, _, h in ortam["scp"])
    assert ortam["tur"] == 1


def test_hazirla_ozeti_tutmayan_videoyu_yuklemez(ortam):
    i = SahteKesitIstemci({VSHA + ".mp4": b"baska video", PSHA + ".jpg": POSTER})
    with pytest.raises(pa.Kalici, match="özet"):
        ajan(i).is_kesit_hazirla(veri())
    assert ortam["scp"] == [] and ortam["tur"] == 0


@pytest.mark.parametrize("bozuk", [{"mp4": "../x.mp4"}, {"video_sha256": "z" * 64}, {"mp4": PSHA + ".mp4"},
                                   {"poster": "../../etc/passwd"}, {"taslak": "../" + TASLAK}])
def test_hazirla_gecersiz_veriyi_reddeder(ortam, bozuk):
    with pytest.raises(pa.Kalici):
        ajan(SahteKesitIstemci()).is_kesit_hazirla(veri(**bozuk))
    assert ortam["scp"] == []


def test_hazirla_zaten_yuklu_dosyayi_yeniden_gondermez(ortam):
    ortam["uzak"].update({"kesit-" + VSHA + ".mp4": len(VIDEO), "kesit-" + PSHA + ".jpg": len(POSTER)})
    assert ajan(SahteKesitIstemci()).is_kesit_hazirla(veri()) == {"durum": "hazir"}
    assert ortam["scp"] == [] and ortam["tur"] == 1


def test_hazirla_postersiz_de_calisir(ortam):
    assert ajan(SahteKesitIstemci()).is_kesit_hazirla(veri(poster=None))["durum"] == "hazir"
    assert [a for a, _, _ in ortam["scp"]] == ["kesit-" + VSHA + ".mp4"]


def test_hazirla_tur_baslatilamasa_da_hazir_doner(ortam, monkeypatch):
    def patla():
        raise pa.ky.Hata("gh yok")
    monkeypatch.setattr(pa.ky, "paylasim_turu_baslat", patla)
    assert ajan(SahteKesitIstemci()).is_kesit_hazirla(veri())["durum"] == "hazir"


def test_hazirla_scp_hatasi_gecici(ortam, monkeypatch):
    def scp(yerel, hedef, ad):
        raise pa.ky.Hata("scp hatası")
    monkeypatch.setattr(pa.ky, "scp_yukle", scp)
    with pytest.raises(pa.Gecici):
        ajan(SahteKesitIstemci()).is_kesit_hazirla(veri())
    assert ortam["tur"] == 0


def test_kesit_isle_kesit_uret_isle_e_kesit_uclariyla_baglanir(ortam, monkeypatch):
    gorulen = {}

    def isle(v, istemci, is_dizin, **kw):
        gorulen.update(v=v, dizin=pathlib.Path(is_dizin))
        h = pathlib.Path(is_dizin) / "h.bin"
        h.parent.mkdir(parents=True, exist_ok=True)
        istemci.ham_indir(v["taslak"], h, 3)
        p = pathlib.Path(is_dizin) / "p.json"
        p.write_bytes(b"{}")
        return {"taslak": v["taslak"], "paket": istemci.medya_koy(p, "json")}

    import kesit_uret
    monkeypatch.setattr(kesit_uret, "isle", isle)
    i = SahteKesitIstemci()
    s = ajan(i).is_kesit_isle({"taslak": TASLAK, "mod": "ilk", "ham": {"sha256": "b" * 64}})
    assert s == {"taslak": TASLAK, "paket": hashlib.sha256(b"{}").hexdigest() + ".json"}
    assert ("ham", TASLAK, 3) in i.istenen and i.konan == [s["paket"]]
    assert gorulen["dizin"].is_relative_to(pathlib.Path(ortam and pa.kk.panel_dizini()))


def test_kesit_isle_gecersiz_taslak_kalici(ortam):
    with pytest.raises(pa.Kalici):
        ajan(SahteKesitIstemci()).is_kesit_isle({"taslak": "../x", "mod": "ilk", "ham": {}})


def test_kesit_uretim_hatasi_kalici_olarak_siniflanir():
    import kesit_uret
    mesaj, kalici = pa.siniflandir(kesit_uret.UretimHatasi("Görüntü akışı yok."))
    assert kalici and "Görüntü akışı yok" in mesaj


def test_istemci_kesit_uclarini_kullanir(monkeypatch, tmp_path):
    ist = pa.Istemci("https://panel.ornek", "anahtar")
    cagri = []

    def istek(yontem, yol, govde=None, tur="application/json", zaman=60):
        cagri.append((yontem, yol, tur))
        return 201, b"{}"
    monkeypatch.setattr(ist, "_istek", istek)
    f = tmp_path / "v.mp4"
    f.write_bytes(VIDEO)
    assert ist.kesit_medya_koy(f, "mp4") == VSHA + ".mp4"
    assert cagri == [("PUT", "/ajan/kesit/medya/" + VSHA + ".mp4", "video/mp4")]


def test_kesit_isle_gunluk_klip_turu_gpu_kullanirken_bekler(ortam, monkeypatch):
    """Konuşma dökümü ekran kartını kullanır: günlük klip turu (genel kilit) sürerken başlamaz, iş sıraya döner."""
    import kesit_uret
    cagrildi = []
    monkeypatch.setattr(kesit_uret, "isle", lambda *a, **k: cagrildi.append(1) or {})
    monkeypatch.setattr(pa, "KILIT_BEKLE_SN", {True: 0, False: 0})
    with pa.kl.Kilit(ortam["calisma"], "günlük klip turu"):
        with pytest.raises(pa.Gecici):
            ajan(SahteKesitIstemci()).is_kesit_isle({"taslak": TASLAK, "mod": "ilk", "ham": {"sha256": "b" * 64}})
    assert cagrildi == []
    ajan(SahteKesitIstemci()).is_kesit_isle({"taslak": TASLAK, "mod": "ilk", "ham": {"sha256": "b" * 64}})
    assert cagrildi == [1]
