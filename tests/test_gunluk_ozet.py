"""Unit tests for tools/gunluk_ozet.py (DA 1 daily Telegram summary)."""
from __future__ import annotations

import datetime
import json
import pathlib
import sys
from unittest import mock

KOK = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK / "tools"))

import buyuk_model as bm  # noqa: E402
import gunluk_ozet as go  # noqa: E402


def _temel_ayar():
    return {
        "en_eski_gun": 5,
        "gunluk_en_fazla": {"instagram": 4, "instagram_reel": 3, "youtube": 4},
        "hesaplar": {"tr": {"instagram": True, "instagram_reel": True, "youtube": True}},
        "klip": {"youtube": True, "instagram": False},
        "buyuk_model": {"neon_gunluk_tavan": 90, "astra_gunluk_tavan": 60},
    }


def test_gunluk_ozet_dort_kanali_sayar_ve_alarm_verir(tmp_path):
    simdi = datetime.datetime(2026, 12, 15, 19, 30, tzinfo=go.IST_TZ)
    gonderilenler = {
        "eray-klip-01|klip|youtube|short": {
            "platform": "youtube", "sosyal_tur": "klip", "durum": "tamam",
            "gizli": True, "zaman": "2026-12-15T10:00:00+00:00",
        },
        "gta6-haber|tr|instagram|gorsel": {
            "platform": "instagram", "sosyal_tur": "haber", "durum": "tamam",
            "zaman": "2026-12-15T09:00:00+00:00",
        },
        # CTRL IG Reels = 0, CTRL YT Video/Shorts = 0 -> ALARM at 19:30!
    }
    klipler = {
        "ogeler": {
            "k2": {"tur": "klip", "kuyruk": {"zaman": "2026-12-15T08:00:00Z", "puan": 70}},
        }
    }
    videolar = {
        "videolar": {
            "haber-1": {"tr": {"uretildi": "2026-12-15T11:00:00+03:00", "instagram": "", "youtube": ""}},
        }
    }
    icerik = {"haberler": [{"id": "haber-2", "tarih": "2026-12-15"}]}

    ozet = go.ozet_hesapla(
        simdi=simdi,
        alarm_saat=18,
        veri_dizin=tmp_path,
        gonderilenler=gonderilenler,
        klipler=klipler,
        videolar=videolar,
        icerik=icerik,
        ayarlar=_temel_ayar(),
    )
    kanallar = {k["ad"]: k for k in ozet["kanallar"]}
    assert kanallar["Komixi YT Shorts"]["paylasilan"] == 1
    assert kanallar["Komixi YT Shorts"]["bekleyen"] == 1
    assert kanallar["CTRL IG Kartlar"]["paylasilan"] == 1
    assert kanallar["CTRL IG Kartlar"]["bekleyen"] == 1
    assert kanallar["CTRL IG Reels"]["paylasilan"] == 0
    assert kanallar["CTRL IG Reels"]["bekleyen"] == 1
    assert kanallar["CTRL YT Video/Shorts"]["paylasilan"] == 0
    assert ozet["alarm_var"] is True
    assert set(ozet["alarmlar"]) == {"CTRL IG Reels", "CTRL YT Video/Shorts"}

    metin = go.ozet_metni(ozet)
    assert "ALARM" in metin
    assert "Komixi YT Shorts" in metin
    assert "Büyük model bütçe: Gemini 0/90" in metin


def test_engelli_ve_degraded_no_audio_ozette_gorunur(tmp_path):
    simdi = datetime.datetime(2026, 12, 15, 14, 0, tzinfo=go.IST_TZ)
    bm.engelli_kaydet("komixi_klip_incele", "Neon+Astra kota dolu",
                      en_erken_sifirlama="2026-12-16 09:00", veri_dizin=tmp_path, simdi=simdi.timestamp())
    ozet = go.ozet_hesapla(
        simdi=simdi,
        alarm_saat=18,
        veri_dizin=tmp_path,
        gonderilenler={},
        klipler={"ogeler": {}},
        videolar={"videolar": {}},
        icerik={"haberler": []},
        ayarlar=_temel_ayar(),
    )
    assert ozet["alarm_var"] is False  # 14:00 < 18:00
    metin = go.ozet_metni(ozet)
    assert "2026-12-16 09:00" in metin
    assert "engelli" in metin.lower()


def test_kuru_mod_telegram_gondermez(capsys):
    with mock.patch("klip_yayin.telegram_gonder") as mock_tg:
        rc = go.main(["--kuru"])
    assert rc == 0
    mock_tg.assert_not_called()
    out = capsys.readouterr().out
    assert "Komixi YT Shorts" in out
    assert "CTRL IG Kartlar" in out


def test_da5_ve_da8_katman_tavanlari_ve_engelli_bekliyor_vod_gorunur(tmp_path, monkeypatch):
    """DA items 5 & 8: gunluk_ozet prints per-tier usage/ceiling (e.g. komixi 4/58) and engelli_bekliyor VODs."""
    monkeypatch.setenv("KOTA_DURUMU_YOLU", str(tmp_path / "bos.json"))
    simdi = datetime.datetime(2026, 12, 15, 16, 0, tzinfo=go.IST_TZ)
    for i in range(4):
        bm._butce_kontrol_ve_ayir("neon", "komixi", veri_dizin=tmp_path, ayar=_temel_ayar()["buyuk_model"],
                                  simdi=simdi.timestamp(), tuket=True)
    yayin_durum = {
        "vod": {
            "kick:vod999": {
                "durum": "engelli_bekliyor",
                "yayinci": "Eray",
                "en_erken_sifirlama": "2026-12-16 09:00",
                "engelli_nedeni": "Neon kota dolu",
            }
        }
    }
    ozet = go.ozet_hesapla(
        simdi=simdi,
        alarm_saat=18,
        veri_dizin=tmp_path,
        gonderilenler={},
        klipler={"ogeler": {}},
        videolar={"videolar": {}},
        icerik={"haberler": []},
        ayarlar=_temel_ayar(),
        yayin_durum=yayin_durum,
    )
    assert ozet["butce"]["oncelikler"]["komixi"]["neon"] == 4
    assert ozet["butce"]["oncelikler"]["komixi"]["neon_tavan"] == 58
    assert len(ozet["engelli_vodlar"]) == 1
    metin = go.ozet_metni(ozet)
    # DA-b R2 C3: Turkish tier labels + effective remaining (other tiers' unused floors deducted).
    assert ozet["butce"]["oncelikler"]["voice"]["neon_kalan"] == 55
    assert ozet["butce"]["oncelikler"]["komixi"]["neon_kalan"] == 54
    assert "Gemini katmanları: ses 0 kullanıldı, 55 kaldı · haber 0 kullanıldı, " in metin
    assert "komixi 4 kullanıldı, 54 kaldı" in metin
    assert "geri dolgu 0 kullanıldı, " in metin
    assert "voice" not in metin and "backfill" not in metin
    assert "Engelli bekleyen VOD (1): Eray (sıfırlanma: 2026-12-16 09:00)" in metin


def test_claude_durumu_ozette_yalniz_yedek_acikken_gorunur(tmp_path, monkeypatch):
    import bm_claude as bc
    ayar = _temel_ayar()
    ayar["buyuk_model"].update(komixi_etkin=True, claude_yedek=True, claude_gunluk_tavan=40)
    simdi = datetime.datetime(2026, 12, 27, 21, 0, tzinfo=go.IST_TZ)
    monkeypatch.setattr(bm, "buyuk_model_ayari", lambda a=None: dict((a or ayar)["buyuk_model"]))
    monkeypatch.setattr(bm, "saglayici_soguma_bitisi", lambda s, m, **kw: (simdi.timestamp() + 7200, "limit"))
    bm._gunluk_yaz(tmp_path, {"zaman_utc": bm._utc_iso(simdi.timestamp() - 60), "rol": "komixi_klip_incele",
                              "saglayici": "claude", "ok": True})
    monkeypatch.setattr(bc, "bugun", lambda vd, simdi=None: 12)

    ayar["klip"] = {**ayar.get("klip", {}), "juri_min_puan": 6.5}

    def satir():
        ozet = go.ozet_hesapla(simdi=simdi, alarm_saat=18, veri_dizin=tmp_path, gonderilenler={}, klipler={"ogeler": {}},
                               videolar={}, icerik={}, ayarlar=ayar, yayin_dizin=tmp_path)
        return next((s for s in go.ozet_metni(ozet).splitlines() if "Geçme puanı" in s), None)

    ilk = "Komixi'yi şu an Claude değerlendiriyor (bugün 12/40 istek; Gemini'nin bekleme sonu: 27.12 23:00). Geçme puanı 6.5"
    assert satir() == ilk
    ayar["buyuk_model"]["claude_min_puan"] = 5.5
    assert satir() == ilk + ", Claude için 5.5 (her hakem kendi sınırını geçmeli)"
    ayar["buyuk_model"]["claude_min_puan"] = None
    bc.ucretli_kapat(tmp_path, "test", simdi.timestamp())
    assert satir() == ("Komixi değerlendirmesi bekliyor, Astra da Claude da kullanılamıyor (bugün 12/40 istek; Gemini'nin bekleme sonu: "
                       "27.12 23:00). Geçme puanı 6.5. Claude ücretli ek kullanım yüzünden kapalı; açmak: py tools/bm_claude.py ucretli-ac")
    bm._gunluk_yaz(tmp_path, {"zaman_utc": bm._utc_iso(simdi.timestamp() - 30), "rol": "komixi_klip_incele",
                              "saglayici": "gemini", "ok": True})
    bc.ucretli_ac(tmp_path, simdi.timestamp())
    assert satir() == ("Komixi'yi şu an değerlendiren yok: Gemini'nin hakkı dolu, yerine geçen hakemden henüz cevap yok (bugün 12/40 istek; "
                       "Gemini'nin bekleme sonu: 27.12 23:00). Geçme puanı 6.5")
    bm._gunluk_yaz(tmp_path, {"zaman_utc": bm._utc_iso(simdi.timestamp() - 20), "rol": "komixi_klip_incele",
                              "saglayici": "codex", "ok": True})
    astra = "Komixi'yi şu an Astra değerlendiriyor, ikinci hakem Claude (bugün 12/40 istek; Gemini'nin bekleme sonu: 27.12 23:00)"
    assert satir() == astra + ". Geçme puanı 6.5"
    bc.ucretli_kapat(tmp_path, "test", simdi.timestamp())       # paid use closes Claude, not Astra
    assert satir().startswith(astra) and "Claude ücretli ek kullanım yüzünden kapalı" in satir()
    bc.ucretli_ac(tmp_path, simdi.timestamp())
    bm._gunluk_yaz(tmp_path, {"zaman_utc": bm._utc_iso(simdi.timestamp() - 10), "rol": "komixi_klip_incele",
                              "saglayici": "gemini", "ok": True})
    bc.ucretli_kapat(tmp_path, "test", simdi.timestamp())
    monkeypatch.setattr(bm, "saglayici_soguma_bitisi", lambda s, m, **kw: (None, None))
    assert satir().startswith("Komixi'yi Gemini değerlendiriyor (Claude bugün 12/40 istek). Geçme puanı 6.5. Claude ücretli")
    (tmp_path / bc.UCRETLI_AD).write_text("{}", encoding="utf-8")
    assert "Claude ücretli kullanım kaydı okunamadığı için kapalı; açmak: " in satir()
    bc.ucretli_ac(tmp_path, simdi.timestamp())
    (tmp_path / "cagri-gunluk.jsonl").unlink()
    assert satir() == "Komixi'de son 24 saatte cevap veren hakem yok (Claude bugün 12/40 istek). Geçme puanı 6.5"
    ayar["buyuk_model"]["claude_yedek"] = False
    assert satir() is None


def _video_bekleyen_ozeti(tmp_path, haberler, videolar=None, *, senaryosuz=(), **video):
    """`haberler`: (id, eklenme, hype[, tarih]). Senaryo dosyaları tmp_path'te; ağ denenirse test düşer."""
    dizin = tmp_path / "video" / "senaryo"
    dizin.mkdir(parents=True, exist_ok=True)
    icerik = []
    for kimlik, eklenme, hype, *tarih in haberler:
        if kimlik not in senaryosuz:
            (dizin / f"{kimlik}-tr.json").write_text("{}", encoding="utf-8")
        icerik.append({"id": kimlik, "tarih": tarih[0] if tarih else eklenme[:10], "tur": "haber",
                       "otomasyon": {"hype": hype} | ({"eklenme": eklenme} if eklenme else {})})
    ayar = {**_temel_ayar(), "video": {"hype_esigi": 6, "gemini": {
        "diller": ["tr"], "konusmaci": "tr-TR-Iapetus:gemini-3.8-flash-tts", "baslangic": "2026-03-25T13:30:00+03:00", **video}}}
    with mock.patch("socket.socket.connect", side_effect=AssertionError("ağ yok")):
        ozet = go.ozet_hesapla(
            kok=tmp_path, simdi=datetime.datetime(2026, 3, 27, 21, 0, tzinfo=go.IST_TZ), veri_dizin=tmp_path, gonderilenler={},
            klipler={"ogeler": {}}, videolar={"videolar": videolar or {}}, icerik={"haberler": icerik}, ayarlar=ayar, yayin_durum={})
    return ozet, go.ozet_metni(ozet)


def test_videosu_bekleyen_haber_ozette_gorunur(tmp_path):
    """DA 2 (2026-12-25): sesi gelmeyen videolar sessizce birikmesin; yalnız başlangıçtan sonraki haberler sayılır."""
    ozet, metin = _video_bekleyen_ozeti(tmp_path, [
        ("eski", "2026-03-25T13:29:00+03:00", 9), ("en-eski-yeni", "2026-03-25T14:30:00+03:00", 9),
        ("yeni", "2026-03-27T10:00:00+00:00", 6), ("videolu", "2026-03-26T10:00:00+03:00", 9),
        ("bekletilen", "2026-03-26T10:00:00+03:00", 9), ("ilgisi-dusuk", "2026-03-26T10:00:00+03:00", 5),
        ("senaryosuz", "2026-03-26T10:00:00+03:00", 9)],
        {"videolu": {"tr": {"uretildi": "2026-03-26T12:00:00+03:00"}},
         "bekletilen": {"tr": {"uretildi": "2026-03-26T12:00:00+03:00", "beklet": "ses hatalı"}}}, senaryosuz=("senaryosuz",))
    assert ozet["videosu_bekleyen"] == {"adet": 3, "en_eski_saat": 54}
    assert "\nVideosu bekleyen haber: 3, en eskisi 54 saat\n" in metin


def test_elle_girilen_haberin_bekleme_suresi_gununun_sonundan_sayilir(tmp_path):
    _, metin = _video_bekleyen_ozeti(tmp_path, [("elle", None, 9, "2026-03-26")])
    assert "Videosu bekleyen haber: 1, en eskisi 21 saat" in metin
    _, metin = _video_bekleyen_ozeti(tmp_path, [("elle", None, 9, "2026-03-27")])
    assert "Videosu bekleyen haber: 1, en eskisi 0 saat" in metin


def test_bekleyen_video_yoksa_ya_da_veri_eksikse_ozet_satirsiz_cikar(tmp_path):
    for ad, haberler, video in (("hepsi eski", [("eski", "2026-03-25T10:00:00+03:00", 9)], {}), ("haber yok", [], {}),
                                ("başlangıç yok", [("yeni", "2026-03-26T10:00:00+03:00", 9)], {"baslangic": None}),
                                ("başlangıç bozuk", [("yeni", "2026-03-26T10:00:00+03:00", 9)], {"baslangic": "dün"})):
        ozet, metin = _video_bekleyen_ozeti(tmp_path, haberler, **video)
        assert "videosu_bekleyen" not in ozet and "Videosu bekleyen" not in metin, ad
    for bozuk in ({}, {"video": None}, {"video": {"gemini": None}}, {"video": {"gemini": []}}):
        ozet = go.ozet_hesapla(kok=tmp_path / "yok", simdi=datetime.datetime(2026, 3, 27, 21, 0, tzinfo=go.IST_TZ),
                               veri_dizin=tmp_path, ayarlar={**_temel_ayar(), **bozuk}, yayin_durum={})
        assert "Videosu bekleyen" not in go.ozet_metni(ozet)


def test_bozuk_haber_kaydi_ozeti_dusurmez_ve_gorunur(tmp_path):
    ayar = {**_temel_ayar(), "video": {"gemini": {"baslangic": "2026-03-25T13:30:00+03:00"}}}
    ozet = go.ozet_hesapla(kok=tmp_path, simdi=datetime.datetime(2026, 3, 27, 21, 0, tzinfo=go.IST_TZ), veri_dizin=tmp_path,
                           videolar={"videolar": {}}, icerik={"haberler": ["bozuk"]}, ayarlar=ayar, yayin_durum={})
    assert "Videosu bekleyen haber: okunamadı (AttributeError" in go.ozet_metni(ozet)


def test_gemini_beklemiyorsa_ozet_none_yazmaz():
    for kim in ("astra", "claude", "yok", "belirsiz", "neon"):
        s = go._claude_satiri({"kim": kim, "bugun": 3, "tavan": 40, "neon_bitis": None, "sinir": "7", "ucretli_kapali": None})
        assert "None" not in s and "bekleme sonu" not in s and "bugün 3/40 istek)" in s


def test_bekleyen_klipler_duz_adla_ve_alarmdaki_saatle_yazilir(tmp_path, monkeypatch):
    """Sınıf adı kodda kalır; saat, Telegram alarmının söylediği saattir (klibin kendi deneme saati değil)."""
    import klip_gozetim as kg
    ayar = _temel_ayar()
    ayar["buyuk_model"].update(komixi_etkin=True, claude_yedek=True)
    simdi = datetime.datetime(2026, 12, 27, 21, 0, tzinfo=go.IST_TZ)
    an = simdi.timestamp()
    monkeypatch.setattr(bm, "buyuk_model_ayari", lambda a=None: dict((a or ayar)["buyuk_model"]))
    monkeypatch.setattr(bm, "saglayici_soguma_bitisi", lambda s, m, **kw: (an + 7200, "limit") if s != "codex" else (None, None))
    bm._gunluk_yaz(tmp_path, {"zaman_utc": bm._utc_iso(an - 60), "rol": "komixi_klip_incele", "saglayici": "claude", "ok": True})
    satir = {"ilk_epoch": an, "son_epoch": an, "medya_sha256": "a" * 64}
    (tmp_path / "bekleyenler.json").write_text(json.dumps({"surum": 2, "kayitlar": {
        "k1": {**satir, "sinif": "BEKLIYOR_KOTA", "neden": "kota bekleniyor 04:00 (juri_astra, saglayici_engelli)"},
        "k2": {**satir, "sinif": "BEKLIYOR_TEKRAR", "neden": "tekrar denenecek 22:00 (inceleme, bozuk_yanit)"},
        "k3": {**satir, "sinif": "DEGERLENDIR", "neden": None}}}), encoding="utf-8")

    def satirlar():
        ozet = go.ozet_hesapla(simdi=simdi, alarm_saat=18, veri_dizin=tmp_path, gonderilenler={}, klipler={"ogeler": {}},
                               videolar={}, icerik={}, ayarlar=ayar, yayin_dizin=tmp_path)
        s = go.ozet_metni(ozet).splitlines()
        return s[s.index("Büyük hat bekleyenler:") + 1:]

    with monkeypatch.context() as m:
        m.setattr(kg, "bekleme", lambda *a: ([], an + 3600, True))
        s = satirlar()
    assert s[0] == f"  {kg.SINIF_ADI['BEKLIYOR_KOTA']}: 1 (kota sıfırlanması: 27.12 22:00 → kota açılınca kendiliğinden)"
    assert s[1] == f"  {kg.SINIF_ADI['BEKLIYOR_TEKRAR']}: 1 (tekrar denenecek 22:00 → kendiliğinden yeniden denenir)"
    assert s[2] == f"  {kg.SINIF_ADI['DEGERLENDIR']}: 1 (sıradaki turda değerlendirilir)"
    bm._astra_ariza_yaz(tmp_path, "giris", an - 60)
    cumleler, bitis, _ = kg.bekleme(bm, tmp_path, an)
    assert bitis is None and len(cumleler) == 2
    s = satirlar()
    assert s[0] == f"  {kg.SINIF_ADI['BEKLIYOR_KOTA']}: 1 (kota açılınca kendiliğinden)"
    assert s[3:5] == ["  " + c for c in cumleler] and "27.12 23:00" in s[3] and "yeniden giriş" in s[4]
    assert not any(ad in "\n".join(s) for ad in (*kg.SINIF_ADI, "None", "04:00", "saglayici_engelli"))
