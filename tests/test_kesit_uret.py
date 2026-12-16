"""Faz D bilgisayar tarafı: kesit_uret (döküm → bölüm seçimi → büyük model metni → 9:16 çıktı)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import buyuk_model as bm  # noqa: E402
import kesit_uret as ku  # noqa: E402

FF = shutil.which("ffmpeg")
ffmpeg_gerek = pytest.mark.skipif(FF is None, reason="ffmpeg yok")


def kelime(bas, metin, sure=0.3):
    return {"bas": bas, "bit": bas + sure, "metin": metin, "olasilik": 0.9}


# ---------------------------------------------------------------- bölüm seçimi
def test_kisa_video_oldugu_gibi_kalir():
    assert ku.pencere_sec(42.0, []) == (0.0, 42.0)
    assert ku.pencere_sec(59.0, [kelime(1, "selam.")]) == (0.0, 59.0)


def test_uzun_videoda_konusmanin_yogun_oldugu_tam_cumleler_secilir():
    kelimeler = [kelime(5 + i * 0.5, "a") for i in range(4)] + [kelime(7, "bitti.")]
    # 100-140 sn arası yoğun konuşma, cümle sonlarıyla
    for c in range(8):
        bas = 100 + c * 5
        kelimeler += [kelime(bas + i * 0.4, "söz") for i in range(9)] + [kelime(bas + 3.8, "son.")]
    bas, bit = ku.pencere_sec(300.0, kelimeler)
    assert 15 <= bit - bas <= 59
    assert 99 <= bas <= 101 and bit >= 139


def test_konusma_yoksa_ilk_59_saniye():
    assert ku.pencere_sec(300.0, []) == (0.0, 59.0)


def test_pencere_59u_asamaz_ve_cumle_cok_uzunsa_bile_sinirlanir():
    kelimeler = [kelime(10 + i * 0.5, "a") for i in range(200)] + [kelime(111, "son.")]
    bas, bit = ku.pencere_sec(400.0, kelimeler)
    assert 15 <= bit - bas <= 59


# ---------------------------------------------------------------- yerleşim
def test_dikey_kaynak_yeniden_kirpilmaz():
    for g, y in ((1080, 1920), (720, 1280), (1080, 1350), (1080, 2400)):
        for yer in ("kirp", "bulanik"):
            f = ku.yerlesim_filtresi(g, y, yer)
            assert "crop" not in f.replace("boxblur", "")
    assert "boxblur" not in ku.yerlesim_filtresi(1080, 1920, "kirp")


def test_yatay_kaynak_kirp_ya_da_bulanik():
    assert "crop=1080:1920" in ku.yerlesim_filtresi(1920, 1080, "kirp")
    b = ku.yerlesim_filtresi(1920, 1080, "bulanik")
    assert "boxblur" in b and "overlay" in b


# ---------------------------------------------------------------- vurgular
def test_vurgular_ses_patlamalarindan_bulunur_ve_seyrek():
    hz = 16000
    s = np.random.default_rng(1).normal(0, 0.01, hz * 10).astype(np.float32)
    for t in (2.0, 2.3, 6.0):
        s[int(t * hz):int(t * hz) + 1600] += 0.8
    v = ku.vurgular_bul(s, hz)
    assert any(abs(x - 2.0) < 0.06 for x in v) and any(abs(x - 6.0) < 0.06 for x in v)
    assert not any(abs(x - 2.3) < 0.06 for x in v)      # 0,8 sn içinde ikinci vurgu yok
    assert ku.vurgular_bul(np.zeros(hz * 5, np.float32), hz) == []


# ---------------------------------------------------------------- büyük model metni
class SahteCagir:
    def __init__(self, cevap=None, hata=None):
        self.cevap, self.hata, self.cagri = cevap, hata, []

    def __call__(self, rol, prompt, **kw):
        self.cagri.append((rol, prompt, kw))
        if self.hata:
            raise self.hata
        return {"veri": self.cevap, "model": "gemini-4-neon", "saglayici": "gemini", "onbellek": False}


def test_ai_paketi_iki_saglayicili_zincirle_ve_dokumle_cagrilir(tmp_path):
    k = tmp_path / "k1.jpg"
    k.write_bytes(b"x")
    c = SahteCagir({"baslik": "Polis kovalamacası " * 10, "aciklama": "Açıklama",
                    "etiketler": ["gta6", "#Oyun", "kötü etiket!"], "kanca": "Sonunu izle 🔥"})
    p = ku.ai_paketi("ctrl-agame", "Polis bizi kovalıyor, hızlı kaç.", [k], 30.0, cagir=c)
    rol, prompt, kw = c.cagri[0]
    assert kw["tercih"] == "neon" and kw["yedek_izin"] is True and kw["gorseller"] == [k]
    assert "medya" not in kw or not kw["medya"]       # video/ses verilirse yalnız Neon'a düşer
    assert "Polis bizi kovalıyor" in prompt and "Turkish" in prompt
    assert "only" in prompt.lower() and kw["sema"]["required"]
    assert p["ai"]["durum"] == "tamam" and p["ai"]["saglayici"] == "gemini"
    m = p["metin"]
    assert len(m["baslik"]) <= 100 and m["kanca"] == "Sonunu izle"
    assert m["etiketler"] == ["#gta6", "#Oyun"]


def test_ai_paketi_tum_modeller_doluysa_bekler_nedeni_turkce():
    e = bm.BuyukModelEngelli("Büyük model kullanılamıyor", en_erken_sifirlama="2026-12-16 14:39",
                             saglayicilar={"gemini/gemini-4-neon": {"durum": "kota_soguma"},
                                           "codex/gpt-6.3-astra": {"durum": "kota_hatasi"}})
    p = ku.ai_paketi("komixi", "metin", [], 20.0, cagir=SahteCagir(hata=e))
    assert p["metin"] is None and p["ai"]["durum"] == "bekliyor"
    assert p["ai"]["sifirlama"] == "2026-12-16 14:39" and "elle" in p["ai"]["neden"]


def test_ai_paketi_beklenmeyen_hatada_hata_doner():
    p = ku.ai_paketi("komixi", "metin", [], 20.0, cagir=SahteCagir(hata=bm.BuyukModelHatasi("bozuk json")))
    assert p["metin"] is None and p["ai"]["durum"] == "hata" and p["ai"]["neden"]


def test_konusma_yoksa_prompt_bunu_soyler():
    c = SahteCagir({"baslik": "b", "aciklama": "a", "etiketler": [], "kanca": ""})
    ku.ai_paketi("ctrl-agame", "", [], 20.0, cagir=c)
    assert "no speech" in c.cagri[0][1].lower()


# ---------------------------------------------------------------- altyazı
def test_altyazi_satirlari_ham_zamanda_ve_elle_degisen_satir_esit_bolunur():
    kel = [kelime(10.0, "merhaba"), kelime(10.4, "dünya."), kelime(12.0, "ikinci"), kelime(12.4, "satır.")]
    satir = ku.altyazi_satirlari(kel)
    assert [s["metin"] for s in satir] == ["merhaba dünya.", "ikinci satır."]
    assert satir[0]["bas"] == pytest.approx(10.0)
    olay = ku.altyazi_olaylari_kur([{"bas": 10.0, "bit": 10.7, "metin": "merhaba dünya."},
                                    {"bas": 12.0, "bit": 12.7, "metin": "yepyeni bir satır"}], kel, 9.0, 20.0)
    assert olay[0]["kelimeler"][0]["bas"] == pytest.approx(1.0)       # özgün kelime zamanı korunur
    yeni = olay[1]["kelimeler"]
    assert [w["metin"] for w in yeni] == ["yepyeni", "bir", "satır"]
    assert yeni[0]["bas"] == pytest.approx(3.0) and yeni[-1]["bit"] == pytest.approx(3.7)
    assert ku.altyazi_olaylari_kur([{"bas": 30, "bit": 31, "metin": "dışarıda"}], [], 9.0, 20.0) == []


# ---------------------------------------------------------------- gerçek ffmpeg ile çıktı
def _uret(komut):
    subprocess.run([FF, "-y", "-v", "error", *komut], check=True, timeout=180)


def _kaynak_vfr(yol, g=640, y=360, ses=True):
    """12 sn yatay, değişken kare hızlı kaynak (ilk 6 sn ~20 fps düzensiz, sonra 30 fps);
    7,0. saniyede beyaz flaş ve aynı anda bip."""
    vf = ("drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='between(t,7.0,7.1)',"
          "select='if(lt(t,6),not(mod(n,3))+eq(mod(n,7),1),not(mod(n,2)))',setpts=PTS")
    komut = ["-f", "lavfi", "-i", f"color=c=0x203040:s={g}x{y}:r=60:d=12"]
    if ses:
        komut += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=12", "-f", "lavfi",
                  "-i", "sine=f=1000:r=48000:d=0.1", "-filter_complex",
                  "[2:a]adelay=7000:all=1[b];[1:a][b]amix=inputs=2:duration=first:normalize=0[a]",
                  "-map", "0:v", "-map", "[a]", "-c:a", "aac", "-b:a", "128k"]
    _uret([*komut, "-vf", vf, "-fps_mode", "vfr", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(yol)])


def _kareler(mp4, g=108, y=192):
    r = subprocess.run([FF, "-v", "error", "-i", str(mp4), "-vf", f"scale={g}:{y}", "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True, check=True, timeout=120)
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, y, g, 3)


def _ses(mp4, hz=16000):
    r = subprocess.run([FF, "-v", "error", "-i", str(mp4), "-ac", "1", "-ar", str(hz), "-f", "f32le", "-"],
                       capture_output=True, check=True, timeout=120)
    return np.frombuffer(r.stdout, np.float32)


def _bilgi(mp4):
    return ku.ffprobe_bilgi(Path(mp4))


@ffmpeg_gerek
def test_kirpilmis_vfr_kesitte_vurgu_ve_ses_esit_zamanda(tmp_path):
    kaynak = tmp_path / "kaynak.mp4"
    _kaynak_vfr(kaynak)
    cikti = tmp_path / "cikti.mp4"
    ku.cikti_uret(kaynak, cikti, bilgi=_bilgi(kaynak), bas=4.0, bit=10.0, yerlesim="kirp", efekt="isaret",
                  vurgular=[7.0], olaylar=[], kanca="", stil=None, calisma=tmp_path / "w")
    b = _bilgi(cikti)
    assert (b["genislik"], b["yukseklik"]) == (1080, 1920) and abs(b["fps"] - 30) < 0.01
    assert abs(b["sure"] - 6.0) < 0.1 and b["ses"]
    kr = _kareler(cikti)
    parlak = [i for i, k in enumerate(kr) if k[80:110, 40:70].mean() > 200]      # flaş kareleri (orta bölge)
    cerceve = [i for i, k in enumerate(kr) if k[:2, :, 1].mean() > 150 and k[:2, :, 0].mean() < 160]
    assert parlak and abs(parlak[0] - 90) <= 2, parlak[:5]            # 7,0 - 4,0 = 3,0 sn → 90. kare
    assert cerceve and abs(cerceve[0] - 90) <= 2, cerceve[:5]
    s = _ses(cikti)
    bip = int(np.argmax(np.abs(s) > 0.06)) / 16000
    assert abs(bip - 3.0) <= 2 / 30, bip                              # ses görüntüyle eşit zamanda


@ffmpeg_gerek
def test_sessiz_kaynak_da_cikti_verir_ve_dikey_kaynak_kirpilmaz(tmp_path):
    kaynak = tmp_path / "dikey.mp4"
    _uret(["-f", "lavfi", "-i", "color=c=blue:s=360x640:r=30:d=4",
           "-vf", "drawbox=x=0:y=0:w=24:h=ih:color=red:t=fill", "-c:v", "libx264", "-pix_fmt", "yuv420p",
           str(kaynak)])
    cikti = tmp_path / "c.mp4"
    olay = ku.altyazi_olaylari_kur([{"bas": 0.5, "bit": 2.0, "metin": "deneme yazısı"}], [], 0.0, 4.0)
    ku.cikti_uret(kaynak, cikti, bilgi=_bilgi(kaynak), bas=0.0, bit=4.0, yerlesim="kirp", efekt="sade",
                  vurgular=[], olaylar=olay, kanca="Kanca yazısı", stil=None, calisma=tmp_path / "w")
    b = _bilgi(cikti)
    assert (b["genislik"], b["yukseklik"]) == (1080, 1920) and b["ses"]
    kareler = _kareler(cikti)
    # Kart sırasında içeri alınan kırmızı sol şeridin tamamı görünür kalır.
    satir = kareler[10, 96]
    kirmizi = np.flatnonzero((satir[:, 0] > 180) & (satir[:, 2] < 90))
    assert len(kirmizi) >= 5 and 5 <= kirmizi[0] <= 12
    # Kanca ve geçiş bitince sol kenar yeniden ekranın başında.
    k = kareler[-1]
    assert k[96, 3, 0] > 180 and k[96, 3, 2] < 90


# ---------------------------------------------------------------- uçtan uca (sahte sunucu, sahte döküm)
class SahteIstemci:
    def __init__(self, kaynak):
        self.kaynak, self.medya = kaynak, {}

    def ham_indir(self, taslak, hedef, boyut):
        shutil.copyfile(self.kaynak, hedef)

    def medya_koy(self, yol, uzanti):
        import hashlib
        b = Path(yol).read_bytes()
        ad = hashlib.sha256(b).hexdigest() + "." + uzanti
        self.medya[ad] = b
        return ad


def _veri(kaynak, mod="ilk", **ayar):
    b = ku.ffprobe_bilgi(kaynak)
    import hashlib
    return {"taslak": "a" * 32, "mod": mod, "surum_no": 1,
            "ham": {"sha256": hashlib.sha256(kaynak.read_bytes()).hexdigest(), "boyut": kaynak.stat().st_size,
                    "uzanti": "mp4", **{k: b[k] for k in ("sure", "genislik", "yukseklik", "ses")}},
            "ayar": {"secim": {"bas": 0.0, "bit": b["sure"], "otomatik": True}, "stil": "", "efekt": "nabiz",
                     "yerlesim": "kirp", "hedef": {"kanal": "ctrl-agame", "platformlar": ["youtube"]},
                     "vurgular": [], **ayar}}


@ffmpeg_gerek
def test_isle_konusmasiz_kaynakta_taslak_paketi_ve_1080x1920_surum(tmp_path):
    kaynak = tmp_path / "k.mp4"
    _kaynak_vfr(kaynak)
    ist = SahteIstemci(kaynak)
    c = SahteCagir({"baslik": "Gece sürüşü", "aciklama": "Şehirde gece.", "etiketler": ["#gta"], "kanca": "İzle"})
    sonuc = ku.isle(_veri(kaynak), ist, tmp_path / "is", cagir=c, dokum=lambda ses, hedef: {"segmentler": []})
    paket = json.loads(ist.medya[sonuc["paket"]])
    assert paket["taslak"] == "a" * 32 and paket["ai"]["durum"] == "tamam"
    assert paket["metin"]["baslik"] == "Gece sürüşü" and paket["altyazi"] == []
    s = paket["surum"]
    assert s["mp4"] in ist.medya and (s["genislik"], s["yukseklik"]) == (1080, 1920)
    assert s["poster"] in ist.medya
    assert c.cagri and c.cagri[0][2]["gorseller"]          # kareler modele gitti
    assert all(isinstance(v, float) for v in paket["vurgular"])
    assert any(abs(v - 7.0) < 0.1 for v in paket["vurgular"])   # bip anı vurgu


@ffmpeg_gerek
def test_isle_sessiz_kaynakta_dokum_cagrilmaz_ve_metin_modu_surum_uretmez(tmp_path):
    kaynak = tmp_path / "k.mp4"
    _kaynak_vfr(kaynak, ses=False)
    ist = SahteIstemci(kaynak)

    def dokum(ses, hedef):
        raise AssertionError("ses yokken döküm çağrılmamalı")
    c = SahteCagir({"baslik": "b", "aciklama": "a", "etiketler": [], "kanca": ""})
    s1 = ku.isle(_veri(kaynak), ist, tmp_path / "is", cagir=c, dokum=dokum)
    assert json.loads(ist.medya[s1["paket"]])["surum"]["mp4"]
    s2 = ku.isle(_veri(kaynak, mod="metin"), ist, tmp_path / "is", cagir=c, dokum=dokum)
    p2 = json.loads(ist.medya[s2["paket"]])
    assert p2["surum"] is None and p2["mod"] == "metin" and p2["metin"]["baslik"] == "b"


@ffmpeg_gerek
def test_isle_ai_doluysa_yine_surum_cikar(tmp_path):
    kaynak = tmp_path / "k.mp4"
    _kaynak_vfr(kaynak)
    ist = SahteIstemci(kaynak)
    e = bm.BuyukModelEngelli("dolu", en_erken_sifirlama="2026-12-16 14:39")
    s = ku.isle(_veri(kaynak), ist, tmp_path / "is", cagir=SahteCagir(hata=e),
                dokum=lambda ses, hedef: {"segmentler": []})
    p = json.loads(ist.medya[s["paket"]])
    assert p["ai"]["durum"] == "bekliyor" and p["metin"] is None and p["surum"]["mp4"] in ist.medya
