"""Gerçek FFmpeg, yalnız sentetik ham video ve yerel sahte medya deposu."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_kesit_uret import FF, SahteIstemci, _veri, ku  # noqa: E402

pytestmark = pytest.mark.skipif(not FF or not shutil.which("ffprobe"), reason="FFmpeg ve ffprobe gerekli")


def kaynak_yaz(yol, dalga):
    # 3. saniyeden önce yüksek ses: ölçüm tüm dosyayı kullanırsa kısık bölüm düzelmez.
    komut = [FF, "-v", "error", "-f", "lavfi", "-i", "color=c=0x284B63:s=180x320:r=30:d=8"]
    if dalga:
        komut += ["-f", "lavfi", "-i", f"aevalsrc='{dalga}':s=44100:d=8", "-c:a", "pcm_s16le"]
    subprocess.run([*komut, "-c:v", "libx264", str(yol)], check=True, timeout=60)


def olc(yol, filtre=""):
    r = subprocess.run([FF, "-nostats", "-i", str(yol), "-map", "0:a:0", "-af", filtre + "ebur128=peak=true",
                        "-f", "null", "-"], capture_output=True, check=True, timeout=60)
    log = r.stderr.decode("utf-8", "replace").split("Summary:")[-1]
    return tuple(float(re.search(k + r":\s*([\d.\-inf]+)", log)[1]) for k in ("I", "Peak"))


def test_yeniden_basimda_da_yalniz_ham_secimin_sesi_duzeltilir(tmp_path):
    ham = tmp_path / "ham.mkv"
    kaynak_yaz(ham, "if(between(t,3,5.9),0.03,0.8)*sin(2*PI*440*t)")
    istemci = SahteIstemci(ham)
    for no, mod in enumerate(("ilk", "yeniden"), 1):
        veri = _veri(ham, mod, secim={"bas": 3, "bit": 5.9, "otomatik": False}, efekt="sade",
                     metin={"kanca": "Son virajda ne oldu?"}, altyazi=[{"bas": 3, "bit": 5.9, "metin": "İç çizgiyi tuttu."}])
        veri["surum_no"] = no
        sonuc = ku.isle(veri, istemci, tmp_path, dokum=lambda *_: {}, cagir=lambda *_a, **_k: pytest.fail("AI"))
        paket = json.loads(istemci.medya[sonuc["paket"]])
        dosya = tmp_path / f"{mod}.mp4"
        dosya.write_bytes(istemci.medya[paket["surum"]["mp4"]])
        i, tp = olc(dosya)
        assert -15 <= i <= -13 and tp <= -1, (i, tp)
        ses = paket["ses_olcumu"]
        assert ses["girdi_lufs"] < -30 and ses["girdi_dbtp"] < -30
        assert ses["cikti_lufs"] == pytest.approx(i, abs=0.15)
        assert ses["cikti_dbtp"] == pytest.approx(tp, abs=0.15)
        print(mod, ses)


def test_ani_tepe_aac_sonrasi_da_sinirli_kalir(tmp_path):
    ham = tmp_path / "ham.mkv"
    kaynak_yaz(ham, "if(between(t,1,1.0004),0.97,0.04)*sin(2*PI*1500*t)")
    yol = tmp_path / "tepe.mp4"
    ku.cikti_uret(ham, yol, bilgi=ku.ffprobe_bilgi(ham), bas=0, bit=4, yerlesim="kirp", efekt="sade",
                  vurgular=[], olaylar=[], kanca="", stil=None, calisma=tmp_path / "gecici")
    i, tp = olc(yol)
    print("tepe", i, tp)
    assert -15 <= i <= -13 and tp <= -1, (i, tp)



def bas(tmp_path, dalga, sure=0.5):
    ham, yol = tmp_path / "ham.mkv", tmp_path / "son.mp4"
    kaynak_yaz(ham, dalga)
    b = ku.cikti_uret(ham, yol, bilgi=ku.ffprobe_bilgi(ham), bas=3, bit=3 + sure, yerlesim="kirp", efekt="sade",
                      vurgular=[], olaylar=[], kanca="", stil=None, calisma=tmp_path / "gecici")
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_streams", "-of", "json", str(yol)],
                       check=True, capture_output=True, timeout=30)
    ses = json.loads(r.stdout)["streams"][0]
    assert (ses["sample_rate"], ses["channels"]) == ("48000", 2)
    assert float(ses["duration"]) == pytest.approx(sure, abs=0.04)
    print(dalga, b["ses_olcumu"])
    return b["ses_olcumu"], olc(yol)


@pytest.mark.parametrize("genlik", [0.035, 0.9, 0.307])
def test_yarim_saniye_kisik_yuksek_ve_hedefte(tmp_path, genlik):
    ses, (i, tp) = bas(tmp_path, f"{genlik}*sin(2*PI*440*t)")
    assert -15 <= i <= -13 and tp <= -1
    if genlik == 0.307:
        assert ses["girdi_lufs"] == pytest.approx(i, abs=0.4)


@pytest.mark.parametrize("dalga", [None, "0", "0.0005*sin(2*PI*440*t)"])
def test_sessizlik_yukseltilmez(tmp_path, dalga):
    ses, (i, tp) = bas(tmp_path, dalga)
    assert i < -60 and tp < -60
    assert ses["girdi_lufs"] is None if dalga is None else ses["girdi_lufs"] < -60
    json.dumps(ses, allow_nan=False)


@pytest.mark.parametrize("sure", [0.5, 2.9, 4.0])
def test_ilk_olcum_bozulursa_kisa_kesit_yedek_olcumle_duzeltilir(tmp_path, monkeypatch, sure):
    calistir = subprocess.run

    def ilk_olcum_hatasi(komut, **kw):
        if any("ebur128=" in x and "atrim=" in x for x in komut):
            return subprocess.CompletedProcess(komut, 1, b"", b"bad measurement")
        return calistir(komut, **kw)

    monkeypatch.setattr(subprocess, "run", ilk_olcum_hatasi)
    if sure >= 3:
        with pytest.raises(ku.UretimHatasi, match="Ses ölçümü"):
            bas(tmp_path, "0.03*sin(2*PI*440*t)", sure)
    else:
        ses, (i, tp) = bas(tmp_path, "0.03*sin(2*PI*440*t)", sure)
        assert -15 <= i <= -13 and tp <= -1, (i, tp)
        assert ses["girdi_lufs"] < -30
        assert ses["cikti_lufs"] == pytest.approx(i, abs=0.15)
        assert ses["cikti_dbtp"] == pytest.approx(tp, abs=0.15)


@pytest.mark.parametrize("sure", [0.5, 2.9])
def test_iki_girdi_olcumu_da_bozulursa_dinamik_ses_aac_ile_duzeltilir(tmp_path, monkeypatch, sure):
    # Sentetik hece zarfı, değişen perde, motor uğultusu ve 2 ms'lik darbe. Gerçek kayıt değil.
    dalga = ("(0.12+0.88*pow(sin(PI*3*t),2))*(0.226*sin(2*PI*180*t+3*sin(2*PI*5*t))"
             "+0.086*sin(2*PI*540*t))+0.03*sin(2*PI*85*t)"
             "+if(between(mod(t,1),0.04,0.042),0.86*sin(2*PI*2300*t),0)")
    calistir = subprocess.run

    def girdi_hatasi(komut, **kw):
        if "-af" in komut and "atrim=" in komut[komut.index("-af") + 1] and "null" in komut:
            return subprocess.CompletedProcess(komut, 1, b"", b"measurement unavailable")
        return calistir(komut, **kw)

    with monkeypatch.context() as m:
        m.setattr(subprocess, "run", girdi_hatasi)
        ses, (i, tp) = bas(tmp_path, dalga, sure)
    ham_i, ham_tp = olc(tmp_path / "ham.mkv", f"atrim=start=3:end={3 + sure},asetpts=PTS-STARTPTS,"
                                             "aresample=48000,aformat=channel_layouts=stereo,")
    print("dinamik", sure, ham_i, ham_tp, i, tp)
    assert ham_i == pytest.approx(-19.5, abs=1.0) and ham_tp > -5
    assert ses["girdi_lufs"] is None
    assert -15 <= i <= -13 and tp <= -1, (i, tp)
    assert ses["cikti_lufs"] == pytest.approx(i, abs=0.15)
    assert ses["cikti_dbtp"] == pytest.approx(tp, abs=0.15)


@pytest.mark.parametrize("mod", ["ilk", "yeniden"])
@pytest.mark.parametrize("hata", ["tum", "cikti", "gecersiz", "yuksek", "tepe"])
def test_aac_dogrulanamazsa_cikti_sunulmaz_ve_yuklenmez(tmp_path, monkeypatch, hata, mod):
    ham = tmp_path / "ham.mkv"
    kaynak_yaz(ham, "0.98*sin(2*PI*1200*t)|0.98*sin(2*PI*1200*t)")
    istemci = SahteIstemci(ham)
    veri = _veri(ham, mod, secim={"bas": 3, "bit": 3.5, "otomatik": False}, efekt="sade",
                 metin={"kanca": ""})
    calistir = subprocess.run

    def olcum_hatasi(komut, **kw):
        if "-af" in komut and "null" in komut:
            filtre = komut[komut.index("-af") + 1]
            if hata == "tum" or "atrim=" not in filtre:
                if hata in ("yuksek", "tepe"):
                    ozet = b"Summary: I: -2.5 LUFS Peak: -2.8 dBFS " if hata == "yuksek" else b"Summary: I: -14.0 LUFS Peak: -0.2 dBFS "
                    return subprocess.CompletedProcess(komut, 0, b"", ozet)
                if hata == "gecersiz":
                    return subprocess.CompletedProcess(komut, 0, b"", b"Summary: I: nan LUFS Peak: nan dBFS ")
                return subprocess.CompletedProcess(komut, 1, b"", b"bad measurement")
        return calistir(komut, **kw)

    with monkeypatch.context() as m:
        m.setattr(subprocess, "run", olcum_hatasi)
        with pytest.raises(ku.UretimHatasi, match="Ses.*[Tt]ekrar"):
            ku.isle(veri, istemci, tmp_path, dokum=lambda *_: {}, cagir=lambda *_a, **_k: pytest.fail("AI"))
    assert not istemci.medya
    assert not list(tmp_path.glob("*/surum-*.mp4"))


def test_aac_tepe_asiminda_ham_ses_yenilenir_goruntu_kopyalanir(tmp_path, monkeypatch):
    calistir, komutlar = subprocess.run, []

    def ilk_tepe_asimi(komut, **kw):
        r = calistir(komut, **kw)
        if "ebur128=peak=true:framelog=verbose" in komut and not any("copy" in k for k in komutlar):
            r.stderr = re.sub(rb"Peak:\s*[-.0-9]+", b"Peak: -0.5", r.stderr)
        komutlar.append(komut)
        return r

    monkeypatch.setattr(subprocess, "run", ilk_tepe_asimi)
    _, (i, tp) = bas(tmp_path, "0.03*sin(2*PI*440*t)", 2.9)
    assert -15 <= i <= -13 and tp <= -1
    assert sum("-/filter_complex" in k for k in komutlar) == 1
    tekrar, = [k for k in komutlar if "copy" in k]
    assert tekrar[tekrar.index("-i") + 1] == str(tmp_path / "ham.mkv")
    assert "1:v:0" in tekrar and "0:a:0" in tekrar


def test_girdi_sessiz_gorunse_de_sesli_aac_hedef_disinda_sunulmaz(tmp_path, monkeypatch):
    calistir = subprocess.run

    def sessiz_girdi_olcumu(komut, **kw):
        if "-af" in komut and "null" in komut and "atrim=" in komut[komut.index("-af") + 1]:
            return subprocess.CompletedProcess(komut, 0, b"", b"Summary: I: -70.0 LUFS Peak: -inf dBFS ")
        return calistir(komut, **kw)

    monkeypatch.setattr(subprocess, "run", sessiz_girdi_olcumu)
    _, (i, tp) = bas(tmp_path, "0.98*sin(2*PI*1200*t)|0.98*sin(2*PI*1200*t)")
    assert -15 <= i <= -13 and tp <= -1, (i, tp)
