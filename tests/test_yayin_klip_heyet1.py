"""Heyet-1 regressions for tools/yayin_klip.py (F1, F4-youtube, F6, F7, F10, F11, F16).

Offline: ffmpeg, ffprobe, the Neon review and the audio alignment are faked; no model call, no network.
"""
from __future__ import annotations

import json
import pathlib
import sys
from unittest import mock

import pytest

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))
sys.path.insert(0, str(KOK / "tests"))

import buyuk_model as bm  # noqa: E402
import klip_juri as kj  # noqa: E402
import klip_oyun as ko  # noqa: E402
import yayin_klip as yk  # noqa: E402
import test_v4_e as v4e  # noqa: E402
from test_komixi_buyuk_model import _ornek_neon_ham, _ornek_paket  # noqa: E402

AYAR = {"duzen": "serit", "klip_oyun_dogrula": False, "klip_ses_yargisi": False, "juri_min_puan": 4}
VOD = {"platform": "kick", "kaynak": "sahte.m3u8", "sure_sn": 1800, "kanal": "deneme", "yayinci": "Deneme",
       "oyun": "Counter-Strike 2"}
BAS_REF = {"dosya": "bas.wav", "hedef_bas_sn": 100, "bas_sn": 0}


def _hiza(*ofsetler):
    return [{"ofset_sn": o, "korelasyon": 0.99} for o in ofsetler]


def _kes_kos(tmp_path, klip, ham, hizalar=(), kurgu_sonuc=None):
    """Runs the real klip_kes in big-model mode with every external effect faked.

    Returns (bilgi, kesimler, uygula_mock, hiza_mock); kesimler = [(ss, t, output name)] per ffmpeg render.
    """
    kesimler = []

    def ffmpeg(komut, cwd=None, **_):
        if cwd is not None:
            kesimler.append((float(komut[komut.index("-ss") + 1]), float(komut[komut.index("-t") + 1]), komut[-1]))
            pathlib.Path(cwd, komut[-1]).write_bytes(f"ffmpeg-{komut[-1]}-{len(kesimler)}-".encode() * 200)
        return mock.Mock(returncode=0, stderr="")

    def dogrula(_ff, yol):
        sure = kesimler[-1][1]
        if kurgu_sonuc and pathlib.Path(yol).name != "cikti.mp4":
            sure -= kurgu_sonuc["cikarilan_sn"]
        return {"sure_sn": sure, "genislik": 1080, "yukseklik": 1920, "ses": True}

    # v4 step 9: the raw cut is reviewed through the line's single entry (klip_buyuk_hat.ham_incele); the fake model
    # answer, the temp data dirs and the big-mode switch come from the v4 render fixture.
    ortam = v4e.Render("test_ham_kesim_hattan_incelenir_son_dosya_kenarla_yerlesir")
    ortam.setUp()
    try:
        ortam.yanit["inceleme"] = dict(ham)
        uygula = mock.Mock(return_value=kurgu_sonuc)
        with mock.patch.object(yk.subprocess, "run", side_effect=ffmpeg), \
             mock.patch.object(yk, "klip_dogrula", side_effect=dogrula), \
             mock.patch.object(yk.klip_konusma, "dalga_hizasi", side_effect=list(hizalar)) as hiza, \
             mock.patch.object(yk.klip_kurgu, "uygula", uygula):
            bilgi = yk.klip_kes(dict(VOD), klip, tmp_path / "klip.mp4", "ff", "font", dict(AYAR))
    finally:
        ortam.doCleanups()
    return bilgi, kesimler, uygula, hiza


def _oy_hala_kanitli(klip):
    """What klip_juri.buyuk_model_denetle re-checks on the stored package (same clock for vote + sentences)."""
    return kj._neon_oy_dogrula(klip["neon_inceleme"]["juri_oyu"], klip, 4)


# --------------------------------------------------------------------------------------------- F1

def test_f1_ses_hizasi_sonrasi_neon_oyu_dokumle_ayni_saate_tasinir(tmp_path):
    """F1: audio alignment shifts the cut by -4 s; the Neon vote must move with the transcript."""
    klip = {**_ornek_paket(), "konusma_ses_referansi": dict(BAS_REF)}
    bilgi, kesimler, _u, _h = _kes_kos(tmp_path, klip, _ornek_neon_ham(), _hiza(4.0, 0.0))

    assert (klip["klip_baslangic_sn"], klip["klip_bitis_sn"]) == (96.0, 126.0)
    assert klip["dokum_cumleleri"][0]["bas"] == pytest.approx(96.5)
    oy = klip["neon_inceleme"]["juri_oyu"]
    assert (oy["kurulum_sn"], oy["espri_sn"]) == (96.5, 108.0)
    assert (oy["kurulum_goreli_sn"], oy["espri_goreli_sn"]) == (0.5, 12.0)
    assert klip["neon_inceleme"]["aralik"] == [96.0, 126.0]
    son = klip["neon_inceleme"]["son_dosya_dogrulama"]
    assert son["kanitli"] is True, son
    assert _oy_hala_kanitli(klip)["kanitli"] is True
    assert bilgi["ses_hizasi"]["kaydirma_sn"] == -4.0
    assert kesimler[-1][:2] == (96.0, 30.0)


def _kirpmali_klip():
    klip = _ornek_paket()
    klip.update(klip_bitis_sn=135.0, sure_sn=35.0, dokum_cumleleri=[
        {"bas": 106.0, "bit": 108.5, "metin": "Bak şimdi profesyonel atış geliyor."},
        {"bas": 118.0, "bit": 121.0, "metin": "Abi kendi bombama öldüm ya."},
    ])
    return klip


def test_f1_kirpma_ve_ses_hizasi_birlikte_kanit_saatini_bozmaz(tmp_path):
    """F1: Neon trim (+4 s) and audio alignment (-2 s) together: transcript, vote and cut share one clock."""
    klip = {**_kirpmali_klip(), "konusma_ses_referansi": dict(BAS_REF)}
    ham = _ornek_neon_ham(kurulum_sn=6.0, espri_sn=18.0, onerilen_bas_kaydir_sn=4.0)
    bilgi, kesimler, _u, hiza = _kes_kos(tmp_path, klip, ham, _hiza(2.0, 0.0))

    assert (klip["klip_baslangic_sn"], klip["klip_bitis_sn"], klip["sure_sn"]) == (102.0, 133.0, 31.0)
    assert kesimler[-1][:2] == (102.0, 31.0)
    ilk = klip["dokum_cumleleri"][0]
    assert ilk["bas"] == pytest.approx(104.0) and ilk["bit"] - ilk["bas"] == pytest.approx(2.5)   # not rescaled
    oy = klip["neon_inceleme"]["juri_oyu"]
    assert (oy["kurulum_sn"], oy["kurulum_goreli_sn"]) == (104.0, 2.0)
    assert (oy["espri_sn"], oy["espri_goreli_sn"]) == (116.0, 14.0)
    assert klip["neon_inceleme"]["aralik"] == [102.0, 133.0]
    assert klip["neon_inceleme"]["kirpma_uygulama"]["uygulandi"] is True
    son = klip["neon_inceleme"]["son_dosya_dogrulama"]
    assert son["kanitli"] is True, son
    assert son["eslenen"]["kurulum_dosya_sn"] == 2.0
    assert _oy_hala_kanitli(klip)["kanitli"] is True
    # the alignment reference always targets the untrimmed plan start
    assert [c.args[2] for c in hiza.call_args_list] == [100, 100]
    assert bilgi["ses_hizasi"]["kaydirma_sn"] == -2.0
    assert klip["konusma_plan_araligi"] == [100.0, 135.0]


def test_f1_son_referans_olceginde_oy_dokumle_birlikte_olceklenir(tmp_path):
    """F1: an end-reference correction rescales the transcript (30 -> 28.5 s); the vote follows the same map."""
    klip = {**_ornek_paket(), "konusma_ses_referansi": dict(BAS_REF),
            "konusma_son_ses_referansi": {"dosya": "son.wav", "hedef_bitis_sn": 130, "bas_sn": 0}}
    _kes_kos(tmp_path, klip, _ornek_neon_ham(), _hiza(0.0, 1.5, 0.0, 0.0))

    assert (klip["klip_baslangic_sn"], klip["klip_bitis_sn"]) == (100.0, 128.5)
    assert klip["dokum_cumleleri"][1]["bas"] == pytest.approx(111.4)
    oy = klip["neon_inceleme"]["juri_oyu"]
    assert (oy["kurulum_sn"], oy["espri_sn"]) == (100.475, 111.4)
    assert (oy["kurulum_goreli_sn"], oy["espri_goreli_sn"]) == (0.475, 11.4)
    assert oy["gorsel_olaylar"][0]["sn"] == 10.925
    assert klip["neon_inceleme"]["son_dosya_dogrulama"]["kanitli"] is True


def test_f1_referanssiz_klipte_kirpma_eskisi_gibi_kesim_oncesi_uygulanir(tmp_path):
    """Guard: without an alignment reference the trim is applied before the single final render."""
    klip = _kirpmali_klip()
    ham = _ornek_neon_ham(kurulum_sn=6.0, espri_sn=18.0, onerilen_bas_kaydir_sn=4.0)
    bilgi, kesimler, _u, hiza = _kes_kos(tmp_path, klip, ham)

    assert [k[:2] for k in kesimler] == [(100.0, 35.0), (104.0, 31.0)]     # ham review cut, final cut
    assert (klip["klip_baslangic_sn"], klip["klip_bitis_sn"]) == (104.0, 135.0)
    assert klip["dokum_cumleleri"][0]["bas"] == 106.0
    assert klip["neon_inceleme"]["juri_oyu"]["kurulum_goreli_sn"] == 2.0
    assert klip["neon_inceleme"]["son_dosya_dogrulama"]["kanitli"] is True
    assert hiza.call_count == 0 and "ses_hizasi" not in bilgi


# --------------------------------------------------------------------------------------------- F7

def _gorsel_klip():
    klip = _ornek_paket()
    klip.update(dokum_metni="", dokum_cumleleri=[])
    return klip


def test_f7_gorsel_kanitli_klipte_sessizlik_kurgusu_kapatilir(tmp_path):
    """F7: a visual (no-speech) gag must reach klip_kurgu.uygula with klip_kurgu=False (never silence-cut)."""
    klip = _gorsel_klip()
    ham = _ornek_neon_ham(gorsel_komedi=True, alinti="", kurulum_alintisi="")
    _b, _k, uygula, _h = _kes_kos(tmp_path, klip, ham)

    assert uygula.call_count == 1
    assert uygula.call_args.args[6].get("klip_kurgu") is False
    assert klip["neon_inceleme"]["kurgu_atlandi"] == "gorsel_kanit"
    assert klip["neon_inceleme"]["son_dosya_dogrulama"]["kanit_turu"] == "gorsel"


def test_f7_konusma_kanitli_klipte_kurgu_acik_kalir(tmp_path):
    klip = _ornek_paket()
    _b, _k, uygula, _h = _kes_kos(tmp_path, klip, _ornek_neon_ham())

    assert uygula.call_count == 1
    assert uygula.call_args.args[6].get("klip_kurgu") is not False
    assert "kurgu_atlandi" not in klip["neon_inceleme"]


# --------------------------------------------------------------------------------------------- F10

GORSEL_OLAY = {"sn": 11.5, "olay": "Bomba sekip geri geliyor"}
KES_10_20 = {"korunan_araliklar": [[0.0, 10.0], [20.0, 30.0]]}


def _gorsel_oylu(olaylar, cumleler=()):
    return {"klip_baslangic_sn": 100.0, "klip_bitis_sn": 130.0, "dokum_cumleleri": list(cumleler),
            "neon_inceleme": {"juri_oyu": {"puan": 7.0, "gorsel_komedi": True, "gorsel_olaylar": list(olaylar)}}}


@pytest.mark.parametrize("gecersiz", [
    {"sn": 25.0, "olay": ""},
    {"sn": 25.0, "olay": "   "},
    {"sn": 25.0},
])
def test_f10_son_dosya_gorsel_dali_bos_olayi_kanit_saymaz(gecersiz):
    """F10: the only valid event is cut by the kurgu map; an event without a description is not evidence."""
    klip = _gorsel_oylu([GORSEL_OLAY, gecersiz])
    r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 20.0, KES_10_20)
    assert r["kanitli"] is False and r["neden"] == "gorsel_olay_dosyada_yok", r
    assert r["eslenen"]["gorsel_olaylar_sn"] == []


def test_f10_son_dosya_gorsel_dali_konusmaya_yakin_olayi_kanit_saymaz():
    """F10: the surviving event sits inside speech (+-2 s) -> it is not valid visual evidence."""
    cumle = {"bas": 124.0, "bit": 126.0, "metin": "Bu arada yarın yayın yok arkadaşlar."}
    klip = _gorsel_oylu([GORSEL_OLAY, {"sn": 25.0, "olay": "Yayıncı gülüyor"}], [cumle])
    assert yk._gorsel_kanitli_mi(klip, 100.0, 30.0, {"juri_min_puan": 4}) is True      # 11.5 s event is valid
    r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 20.0, KES_10_20)
    assert r["kanitli"] is False and r["neden"] == "gorsel_olay_dosyada_yok", r


def test_f10_gecerli_olay_dosyada_kaliyorsa_kanit_surer():
    klip = _gorsel_oylu([GORSEL_OLAY, {"sn": 25.0, "olay": ""}])
    r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 25.0,
                              {"korunan_araliklar": [[0.0, 15.0], [20.0, 30.0]]})
    assert r["kanitli"] is True and r["eslenen"]["gorsel_olaylar_sn"] == [11.5], r


# --------------------------------------------------------------------------------------------- F11

def _sifirda_kurulumlu_klip():
    klip = _ornek_paket()
    klip["dokum_cumleleri"][0] = {"bas": 100.0, "bit": 102.5, "metin": "Bak şimdi profesyonel atış geliyor."}
    klip["neon_inceleme"] = {"juri_oyu": {
        "model": "gemini/gemini-4-neon", "puan": 7.0, "alinti": "Abi kendi bombama öldüm ya.", "espri_sn": 112.0,
        "espri_goreli_sn": 12.0, "kurulum_alintisi": "Bak şimdi profesyonel atış geliyor.", "kurulum_sn": 100.0,
        "kurulum_goreli_sn": 0.0, "gorsel_komedi": False, "gorsel_olaylar": []}}
    return klip


@pytest.mark.parametrize("bas", [100.0004, 100.0, 99.9996])
def test_f11_dort_ondalikli_baslangic_sahte_kurgu_kesimi_uretmez(bas):
    """F11: start aligned to 4 decimals vs a vote rounded to 3 -> setup at 0 s must not read as "cut by kurgu"."""
    r = yk._son_dosya_dogrula(_sifirda_kurulumlu_klip(), bas, 30.0, {"juri_min_puan": 4}, 29.0,
                              {"korunan_araliklar": [[0.0, 5.0], [6.0, 30.0]]})
    assert r["kanitli"] is True, r
    assert r["eslenen"]["kurulum_dosya_sn"] == 0.0 and r["eslenen"]["espri_dosya_sn"] == 11.0


def test_f11_gercekten_kesilen_kurulum_hala_yakalanir():
    """Guard: the tolerance must not hide a setup that the kurgu really removed."""
    klip = _ornek_paket()      # setup at +0.5 s
    klip["neon_inceleme"] = {"juri_oyu": {**_sifirda_kurulumlu_klip()["neon_inceleme"]["juri_oyu"],
                                          "kurulum_sn": 100.5, "kurulum_goreli_sn": 0.5}}
    r = yk._son_dosya_dogrula(klip, 100.0004, 30.0, {"juri_min_puan": 4}, 29.0,
                              {"korunan_araliklar": [[1.0, 30.0]]})
    assert r["kanitli"] is False and r["neden"] == "kurulum_kurguda_kesildi", r


# --------------------------------------------------------------------------------------------- F16

def _soz_oyu(kurulum_sn):
    return {"kanitli": True, "onay": True, "neden": "kanitli", "kanit_turu": "soz", "puan": 7.0,
            "kurulum_sn": kurulum_sn, "espri_sn": 112.0}


@pytest.mark.parametrize("kurulum_sn,kurgu,beklenen_sn,kanitli", [
    (104.0, None, 4.0, False),                                         # setup lands at 4 s of the final file
    (103.0, None, 3.0, True),                                          # exactly 3 s is still inside the rule
    (104.0, {"korunan_araliklar": [[1.5, 30.0]]}, 2.5, True),          # kurgu moves it to 2.5 s
    (106.0, {"korunan_araliklar": [[0.0, 2.0], [4.0, 30.0]]}, 4.0, False),
])
def test_f16_son_dosyada_kurulum_ilk_3_saniyede_olmali(kurulum_sn, kurgu, beklenen_sn, kanitli):
    """F16: final-file rule "setup within the first 3 s" (measured on the rendered file, after the kurgu map).

    klip_juri.oy_dogrula already enforces the same 3 s rule on the source range, so the validator is replaced
    at its seam to reach this defence-in-depth branch.
    """
    klip = _ornek_paket()
    klip["neon_inceleme"] = {"juri_oyu": {"puan": 7.0}}
    with mock.patch.object(kj, "_neon_oy_dogrula", return_value=_soz_oyu(kurulum_sn)):
        r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 30.0, kurgu)
    assert r["eslenen"]["kurulum_dosya_sn"] == beklenen_sn
    assert r["kanitli"] is kanitli, r
    assert r["neden"] == ("kanitli" if kanitli else "kurulum_ilk_3_sn_disinda")


# --------------------------------------------------------------------------------------------- F6

INCELEME = {"juri_oyu": {"puan": 7.0, "kurulum_sn": 104.5, "espri_sn": 116.0}, "aralik": [104.0, 150.0],
            "son_dosya_dogrulama": {"kanitli": True, "neden": "kanitli", "aralik": [104.0, 150.0]},
            "kirpma_uygulama": {"uygulandi": True}}
KICK_VOD = {"yayinci": "Eraycan", "kisa_ad": "Eray", "platform": "kick", "oyun": "Potato Please", "sure_sn": 5000,
            "anahtar": "kick:abcdefgh", "vod_id": "abcdefgh", "kanal": "eray", "kanal_url": "https://kick.com/eray",
            "vod_url": "https://kick.com/video/abcdefgh", "baslik": "yayin", "tarih": "2026-11-12", "t0_epoch": 0}


def _paketten(tmp_path, eski_ek, kes):
    yol = tmp_path / "p" / "klip-01.json"
    yol.parent.mkdir()
    yol.with_suffix(".mp4").write_bytes(b"x")
    yol.write_text(json.dumps({
        "yayinci": "Eraycan", "vod_url": KICK_VOD["vod_url"], "klip_baslangic_sn": 100.0, "klip_bitis_sn": 150.0,
        "oyun": "Potato Please", "baslik": "Eraycan gülüyor", "kisa_aciklama": None, **eski_ek}), encoding="utf-8")
    with mock.patch.object(yk, "vod_hazirla", lambda a, b, **_: (dict(KICK_VOD), {})), \
         mock.patch.object(yk, "klip_kes", kes), \
         mock.patch.object(yk, "ffmpeg_bul", lambda: "ff"), mock.patch.object(yk, "font_bul", lambda: "f"):
        yk.paketten_uret(yol, {"ayar": {}}, tmp_path, tmp_path / "yedek")
    return json.loads(yol.read_text(encoding="utf-8"))


def _video(klip):
    return {"genislik": 1080, "yukseklik": 1920, "sure_sn": klip["klip_bitis_sn"] - klip["klip_baslangic_sn"],
            "ses": True, "aciklama_yazisi": None}


def test_f6_paketten_uret_yeni_neon_incelemesini_ve_kirpilmis_araligi_pakete_yazar(tmp_path):
    """F6: re-cut in big-model mode -> fresh neon_inceleme / son_dosya_dogrulama / degraded flag are persisted."""
    def kes(vod, klip, hedef, ff, font, ayar):
        klip["neon_inceleme"] = json.loads(json.dumps(INCELEME))
        klip["degraded_no_audio"] = True
        klip["klip_baslangic_sn"], klip["klip_bitis_sn"] = 104.0, 150.0          # Neon trim applied in klip_kes
        return _video(klip)

    d = _paketten(tmp_path, {"neon_inceleme": {"juri_oyu": {"puan": 2.0}, "son_dosya_dogrulama": {"kanitli": False}}}, kes)
    assert d["neon_inceleme"] == INCELEME
    assert d["neon_inceleme"]["son_dosya_dogrulama"]["kanitli"] is True
    assert d["degraded_no_audio"] is True
    assert (d["klip_baslangic_sn"], d["klip_bitis_sn"]) == (104.0, 150.0)
    assert d["vod_zaman_damgali_url"].endswith("?t=104")


def test_f6_paketten_uret_eskimis_degraded_bayragini_tasimaz(tmp_path):
    """F6: a stale degraded_no_audio=True must not survive a re-cut that Neon reviewed with audio."""
    def kes(vod, klip, hedef, ff, font, ayar):
        klip["neon_inceleme"] = json.loads(json.dumps(INCELEME))
        klip["degraded_no_audio"] = False
        return _video(klip)

    d = _paketten(tmp_path, {"degraded_no_audio": True, "neon_inceleme": {"degraded_no_audio": True}}, kes)
    assert "degraded_no_audio" not in d
    assert d["neon_inceleme"] == INCELEME
    assert (d["klip_baslangic_sn"], d["klip_bitis_sn"]) == (100.0, 150.0)


def test_f6_paketten_uret_kucuk_model_modunda_paketi_degistirmez(tmp_path):
    """Guard (komixi_etkin=false): klip_kes sets no big-model field -> the package keeps what it had."""
    d = _paketten(tmp_path, {"ozel_alan": 7}, lambda vod, klip, hedef, ff, font, ayar: _video(klip))
    assert "neon_inceleme" not in d and "degraded_no_audio" not in d
    assert d["ozel_alan"] == 7 and (d["klip_baslangic_sn"], d["klip_bitis_sn"]) == (100.0, 150.0)


def _kes_komutu_ortami(tmp_path, klip_ek):
    vayar = {**yk.AYAR_VARSAYILAN, "konusma": True}
    plan = {"no": 1, "zirve_sn": 110, "zirve_zaman": "00:01:50", "puan": 80, "konusma_puani": 7,
            "klip_baslangic_sn": 100.0, "klip_bitis_sn": 130.0, "konusma_baslik": "Eray bombaya uçtu",
            "dokum_metni": "plan", "dokum_cumleleri": [{"bas": 100.5, "bit": 103.0, "metin": "plan saati"}]}
    cikti = tmp_path / "cikti" / f"{yk.dosya_adi(KICK_VOD['yayinci'])}-20261112-abcdefgh"
    cikti.mkdir(parents=True)
    mp4 = cikti / "klip-01.mp4"
    mp4.write_bytes(b"x")
    uretilen = {**plan, **klip_ek}
    video = {"genislik": 1080, "yukseklik": 1920, "sure_sn": 30.0, "ses": True}
    mp4.with_suffix(".json").write_text(json.dumps(yk.paket_json(KICK_VOD, uretilen, mp4, video, vayar),
                                                   ensure_ascii=False), encoding="utf-8")
    sonuc = {"ayar": vayar, "klipler": [dict(plan)], "konusma": {"durum": "açık"}}
    kes = mock.Mock(side_effect=AssertionError("klip yeniden kesilmemeli"))
    with mock.patch.object(yk, "analiz_komutu", return_value=(dict(KICK_VOD), sonuc)), \
         mock.patch.object(yk, "ffmpeg_bul", return_value="ff"), mock.patch.object(yk, "font_bul", return_value="f"), \
         mock.patch.object(yk, "klip_dogrula", return_value=dict(video)), \
         mock.patch.object(yk, "klip_kes", kes):
        yollar = yk.kes_komutu(KICK_VOD["anahtar"], tmp_path, {"ayar": vayar, "yayincilar": []})
    assert yollar == [mp4] and kes.call_count == 0
    return json.loads(mp4.with_suffix(".json").read_text(encoding="utf-8"))


def test_f6_kes_komutu_paketi_yeniden_yazarken_neon_alanlarini_korur(tmp_path):
    """F6 round trip: write (big mode) -> kes_komutu rewrites the up-to-date package -> read back."""
    hizali = [{"bas": 100.4, "bit": 102.9, "metin": "hizalı saat"}]
    d = _kes_komutu_ortami(tmp_path, {
        "neon_inceleme": json.loads(json.dumps(INCELEME)), "degraded_no_audio": True,
        "dokum_cumleleri": hizali, "dokum_kelimeleri": [{"bas": 100.4, "bit": 100.9, "metin": "hizalı"}]})
    assert d["neon_inceleme"] == INCELEME
    assert d["neon_inceleme"]["son_dosya_dogrulama"] == INCELEME["son_dosya_dogrulama"]
    assert d["degraded_no_audio"] is True
    # the vote lives on the produced file's clock; the transcript stored next to it must stay on that clock too
    assert d["dokum_cumleleri"] == hizali
    assert d["dokum_kelimeleri"] == [{"bas": 100.4, "bit": 100.9, "metin": "hizalı"}]
    assert d["baslik"].startswith("Eray bombaya uçtu")


def test_f6_kes_komutu_kucuk_model_paketinde_eski_davranis(tmp_path):
    """Guard (komixi_etkin=false): a package without neon_inceleme is rewritten exactly as before."""
    d = _kes_komutu_ortami(tmp_path, {"dokum_cumleleri": [{"bas": 100.4, "bit": 102.9, "metin": "eski"}]})
    assert "neon_inceleme" not in d and "degraded_no_audio" not in d
    assert d["dokum_cumleleri"] == [{"bas": 100.5, "bit": 103.0, "metin": "plan saati"}]


@pytest.mark.parametrize("bozuk_kurgu", [
    {"korunan_araliklar": [["bad", 10]]},
    {"korunan_araliklar": [[0, 30, 40]]},
    {"korunan_araliklar": []},
    {"korunan_araliklar": [[10, 5]]},
    {"korunan_araliklar": "bozuk"},
    "bozuk",
])
def test_p2_1_son_dosya_dogrula_bozuk_kurgu_araliklarinda_kapali_reddeder(bozuk_kurgu):
    """P2-1: malformed korunan_araliklar must fail closed with a clear reason instead of crashing."""
    klip = _sifirda_kurulumlu_klip()
    r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 30.0, bozuk_kurgu)
    assert r["kanitli"] is False and r["onay"] is False, r
    assert r["neden"] == "kurgu_araliklari_bozuk", r

    # Same fail-closed behavior when malformed kurgu comes from klip['video']['kurgu'].
    klip_v = {**klip, "video": {"kurgu": bozuk_kurgu}}
    r_v = yk._son_dosya_dogrula(klip_v, 100.0, 30.0, {"juri_min_puan": 4}, 30.0)
    assert r_v["kanitli"] is False and r_v["onay"] is False, r_v
    assert r_v["neden"] == "kurgu_araliklari_bozuk", r_v


@pytest.mark.parametrize("bos_kurgu", [None, {}, {"korunan_araliklar": None}])
def test_p2_1_son_dosya_dogrula_kurgusuz_klip_normal_dogrulanir(bos_kurgu):
    """Guard: absent/None kurgu means no silence edit, not malformed kurgu."""
    klip = _sifirda_kurulumlu_klip()
    r = yk._son_dosya_dogrula(klip, 100.0, 30.0, {"juri_min_puan": 4}, 30.0, bos_kurgu)
    assert r["kanitli"] is True and r["onay"] is True and r["kurgu_uygulandi"] is False, r
