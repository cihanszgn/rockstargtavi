"""E0: salt okunur anahtar kontrolü (tools/anahtar_kontrol.py).

Gerçek ağ yok: istek katmanı sahte. Sınanan sözleşme: yalnız GET (+ OAuth yenileme POST'u), anahtar değeri
çıktıya asla düşmez, iki YouTube hesabı da kapsam + kanal kimliği eşleşmesiyle denetlenir, Komixi Instagram'a dokunulmaz.
"""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import anahtar_kontrol as ak  # noqa: E402

TOKEN_URL = "https://oauth2.googleapis.com/token"

SIRLAR = {
    "IG_TR_TOKEN": "EAAgizliTRanahtar123456",
    "IG_TR_USER_ID": "17841400000000000",
    "IG_KLIP_TOKEN": "EAAklipGIZLI999999",
    "IG_KLIP_USER_ID": "17841499999999999",
    "YT_TR_CLIENT_ID": "tr-istemci.apps.googleusercontent.com",
    "YT_TR_CLIENT_SECRET": "GOCSPX-trGizliSir",
    "YT_TR_REFRESH_TOKEN": "1//tr-yenileme-gizli",
    "YT_KLIP_CLIENT_ID": "klip-istemci.apps.googleusercontent.com",
    "YT_KLIP_CLIENT_SECRET": "GOCSPX-klipGizliSir",
    "YT_KLIP_REFRESH_TOKEN": "1//klip-yenileme-gizli",
}
ERISIM = {"1//tr-yenileme-gizli": "ya29.tr-erisim-gizli", "1//klip-yenileme-gizli": "ya29.klip-erisim-gizli"}
KANAL = {"ya29.tr-erisim-gizli": ("UCtrKanalKimligi0000000", "ctrl-agame"),
         "ya29.klip-erisim-gizli": ("UCklipKanalKimligi00000", "Komixi")}
KAPSAM = ("https://www.googleapis.com/auth/youtube.force-ssl https://www.googleapis.com/auth/youtube.readonly "
          "https://www.googleapis.com/auth/youtube.upload")


class SahteAg:
    """Graph/Google yanıtlarını taklit eder ve her çağrıyı kaydeder."""

    def __init__(self, ig_izin=None, hata_metni=None):
        self.cagrilar: list[tuple[str, str, dict | None, dict | None]] = []
        self.ig_izin = ig_izin if ig_izin is not None else [
            {"permission": "instagram_basic", "status": "granted"},
            {"permission": "instagram_content_publish", "status": "granted"},
            {"permission": "instagram_manage_contents", "status": "declined"},
        ]
        self.hata_metni = hata_metni

    def __call__(self, yontem, url, veri=None, basliklar=None):
        self.cagrilar.append((yontem, url, veri, basliklar))
        if url == TOKEN_URL:
            return {"access_token": ERISIM[veri["refresh_token"]], "scope": KAPSAM, "expires_in": 3599}
        if url.startswith("https://www.googleapis.com/youtube/v3/channels"):
            erisim = (basliklar or {}).get("Authorization", "").removeprefix("Bearer ")
            kid, ad = KANAL[erisim]
            return {"items": [{"id": kid, "snippet": {"title": ad}}]}
        if "/debug_token" in url:
            return {"_hata": self.hata_metni or "HTTP 400: (#100) yetki yok"}
        if "/me/permissions" in url:
            return {"data": self.ig_izin}
        return {"id": "1", "data": [{"id": "18000000000000000"}]}


def kimlik_dosyasi(tmp_path, tr="", klip=""):
    yol = tmp_path / "marka-kimlik.json"
    yol.write_text(json.dumps({"surum": 1, "hesaplar": {
        "tr": {"marka": "ctrl-agame", "youtube_kanal_kimligi": tr},
        "klip": {"marka": "komixi", "youtube_kanal_kimligi": klip}}}), encoding="utf-8")
    return yol


def calistir(tmp_path, ag, **kimlik):
    satirlar: list[str] = []
    kod = ak.calistir(dict(SIRLAR), ag, kimlik_dosyasi(tmp_path, **kimlik), satirlar.append)
    return kod, "\n".join(satirlar)


def test_yalniz_okur_ve_oauth_disinda_post_yapmaz(tmp_path):
    ag = SahteAg()
    calistir(tmp_path, ag)
    assert ag.cagrilar, "hiç çağrı yapılmadı"
    for yontem, url, _, _ in ag.cagrilar:
        assert yontem == "GET" or (yontem == "POST" and url == TOKEN_URL), (yontem, url)


def test_hicbir_anahtar_degeri_ciktiya_dusmez(tmp_path):
    ag = SahteAg(hata_metni="HTTP 400: invalid token EAAgizliTRanahtar123456 ya29.tr-erisim-gizli")
    _, cikti = calistir(tmp_path, ag)
    for gizli in [*SIRLAR.values(), *ERISIM.values()]:
        if gizli.isdigit():
            continue  # kullanıcı kimliği sır değil
        assert gizli not in cikti, f"sır çıktıda: {gizli[:6]}…"


def test_iki_youtube_hesabinin_kapsami_ve_kanali_yazilir(tmp_path):
    _, cikti = calistir(tmp_path, SahteAg())
    assert "YouTube ctrl-agame (tr)" in cikti and "YouTube Komixi (klip)" in cikti
    assert cikti.count("youtube.force-ssl") >= 2
    assert "UCtrKanalKimligi0000000" in cikti and "UCklipKanalKimligi00000" in cikti


def test_instagram_izin_adlari_ve_durumu_yazilir(tmp_path):
    _, cikti = calistir(tmp_path, SahteAg())
    assert "instagram_manage_contents: declined" in cikti
    assert "instagram_basic: granted" in cikti


def test_komixi_instagram_anahtarina_dokunulmaz(tmp_path):
    ag = SahteAg()
    calistir(tmp_path, ag)
    for _, url, veri, basliklar in ag.cagrilar:
        blob = json.dumps([url, veri, basliklar], ensure_ascii=False)
        assert SIRLAR["IG_KLIP_TOKEN"] not in blob
        assert SIRLAR["IG_KLIP_USER_ID"] not in blob


def test_kanal_kimligi_eslesirse_basarili(tmp_path):
    kod, cikti = calistir(tmp_path, SahteAg(), tr="UCtrKanalKimligi0000000", klip="UCklipKanalKimligi00000")
    assert kod == 0
    assert cikti.count("eşleşiyor") == 2


def test_kanal_kimligi_tutmazsa_hata_kodu_ve_acik_uyari(tmp_path):
    # Anahtarlar yer değiştirmiş gibi: Komixi anahtarı ctrl-agame'in beklenen kanalına bakıyor.
    kod, cikti = calistir(tmp_path, SahteAg(), tr="UCtrKanalKimligi0000000", klip="UCtrKanalKimligi0000000")
    assert kod == 1
    assert "EŞLEŞMİYOR" in cikti


def test_kimlik_ayarlanmamissa_ne_yapilacagi_yazilir(tmp_path):
    kod, cikti = calistir(tmp_path, SahteAg())
    assert kod == 0
    assert "ayarlanmamış" in cikti and "sosyal/marka-kimlik.json" in cikti


def test_salt_okunur_bekci_yazma_istegini_reddeder():
    ag = SahteAg()
    bekci = ak.salt_okunur(ag)
    for yontem, url in (("DELETE", "https://www.googleapis.com/youtube/v3/videos?id=AAAAAAAAAAA"),
                        ("PUT", "https://www.googleapis.com/youtube/v3/videos?part=snippet"),
                        ("POST", "https://graph.facebook.com/v27.0/1/media_publish")):
        with pytest.raises(ak.SaltOkunurIhlali):
            bekci(yontem, url)
    assert ag.cagrilar == [], "bekçi reddettiği isteği ağa göndermemeli"


def test_anahtar_yoksa_hesap_atlanir_ve_cokmez(tmp_path):
    satirlar: list[str] = []
    ortam = {k: v for k, v in SIRLAR.items() if not k.startswith("YT_KLIP_")}
    kod = ak.calistir(ortam, SahteAg(), kimlik_dosyasi(tmp_path), satirlar.append)
    assert kod == 0
    assert "anahtar yok" in "\n".join(satirlar)
