"""Tek görüntü zinciri. Dikey yerleşimden sonra, yazılardan önce uygulanır.

Hareketli efektler (nabız, tepki) zoompan ile içeriden kırpar: kesim alanı her
zaman kaynak karenin içinde kalır, siyah kenar oluşmaz; vurgu dışında yakınlık
tam 1'dir, kare değişmeden geçer.
"""
import json
from fractions import Fraction
from pathlib import Path

_KATALOG = Path(__file__).resolve().parents[1] / "otomasyon" / "kesit-efektleri.json"

ARALIK = 0.8      # iki vurgu arası en kısa süre (saniyede en çok 1.25 vurgu/flaş)
EN_COK = 48       # komut satırı sınırı için en çok vurgu
SON_PAY = 0.25    # bitişe bundan yakın vurgu okunmaz, atlanır
NABIZ_YAKIN = 0.08  # nabızda en çok yakınlaşma payı
TEPKI_YAKIN = 0.06  # tepkide en çok yakınlaşma payı
SALLA = 0.85        # tepki sarsıntısı, kırpma payının oranı


def efektler() -> list[dict]:
    return json.loads(_KATALOG.read_text(encoding="utf-8"))


def _anlar(sure, vurgular, son_pay=SON_PAY):
    """Geçerli, sıralı, birbirinden en az ARALIK uzak vurgu anları (0.01 sn)."""
    secilen = []
    for an in sorted(round(float(t), 2) for t in vurgular
                     if 0 <= float(t) <= sure):
        if an > sure - son_pay:
            break
        if not secilen or an - secilen[-1] >= ARALIK:
            secilen.append(an)
            if len(secilen) == EN_COK:
                break
    return secilen


def _say(x):
    return f"{x:.2f}".rstrip("0").rstrip(".")


def _zarf(anlar, sure_ici, yukselis=0.0, v="it"):
    """Her vurguda 0→1→0 eğrisi. yukselis>0 ise doğrusal çıkış, sonra karesel sönüm."""
    if not anlar:
        return "0"
    parcalar = []
    for a in anlar:
        b = _say(a + sure_ici)
        u = f"({v}-{_say(a)})" if a else v
        if yukselis:
            sonum = f"pow(({b}-{v})/{_say(sure_ici - yukselis)},2)"
            parcalar.append(
                f"between({v},{_say(a)},{b})*min({u}/{yukselis},{sonum})")
        else:
            parcalar.append(f"between({v},{_say(a)},{b})*pow(1-{u}/{_say(sure_ici)},2)")
    return "+".join(parcalar)


def _oran(fps):
    """Kare hızını kesir olarak yaz; 29.97/59.94 gibi NTSC hızları 1001 tabanlı olur."""
    oran = Fraction(str(fps)) if isinstance(fps, str) else Fraction(fps).limit_denominator(1001)
    ntsc = oran * Fraction(1001, 1000)
    if oran.denominator != 1 and abs(ntsc - round(ntsc)) < Fraction(1, 100):
        oran = Fraction(round(ntsc) * 1000, 1001)
    return f"{oran.numerator}/{oran.denominator}"


def _yakinlik(z, genislik, yukseklik, fps, salla=False):
    if salla:
        x = f"(iw-iw/zoom)/2*(1+{SALLA}*sin(57*it))"
        y = f"(ih-ih/zoom)/2*(1+{SALLA}*cos(43*it))"
    else:
        x = "(iw-iw/zoom)/2"
        y = "(ih-ih/zoom)/2"
    return (f"zoompan=z='{z}':x='{x}':y='{y}':d=1:"
            f"s={int(genislik)}x{int(yukseklik)}:fps={_oran(fps)}")


def filtre(efekt_id, sure, genislik, yukseklik, fps, vurgular) -> str:
    """Zamanı saniye cinsinden kullanır, kare sayısına ve süreye dokunmaz."""
    if efekt_id == "sade":
        return "null"
    if efekt_id == "gece":
        # Gölgeleri aç ve maviye çek, ışıkları ılık tut, rengi biraz doyur. eq kontrastı
        # yok: 0,5 çevresinde germe koyu sohbet ekranında gölgeyi ezip kareyi karartıyordu.
        return ("curves=r='0/0.01 0.25/0.24 0.75/0.81 1/1':"
                "g='0/0.02 0.25/0.27 0.75/0.77 1/0.98':"
                "b='0/0.06 0.25/0.33 0.75/0.73 1/0.94',"
                "eq=saturation=1.15,format=yuv420p")
    if efekt_id not in ("nabiz", "tepki", "isaret"):
        raise ValueError(f"Bilinmeyen kesit efekti: {efekt_id}")

    # Yuvarlanmış vurgudan sonra zarfın tamamı ve bir nötr kare sığmalı.
    donus = 0.6 if efekt_id == "nabiz" else 0.4
    pay = donus + float(1 / Fraction(_oran(fps)))
    anlar = _anlar(sure, vurgular, pay)
    if not anlar:
        return "null"

    if efekt_id == "nabiz":
        # Vurguda %8 hızlı yakınlaşma (60 ms) ve yumuşak geri dönüş, ışıkta kısa parlama.
        zarf = _zarf(anlar, donus, yukselis=0.06)
        isik = _zarf(anlar, donus, yukselis=0.06, v="t")
        return (_yakinlik(f"1+{NABIZ_YAKIN}*({zarf})", genislik, yukseklik, fps) + ","
                f"eq=brightness='0.06*({isik})':contrast='1+0.06*({isik})':eval=frame")

    if efekt_id == "tepki":
        # Vurguda %6 içeri alıp kırpma payı içinde sars, kısa beyaz vuruş ekle.
        zarf = _zarf(anlar, donus)
        flas = _zarf(anlar, 0.15, v="t")
        return (_yakinlik(f"1+{TEPKI_YAKIN}*({zarf})", genislik, yukseklik, fps, salla=True) + ","
                f"eq=brightness='0.12*({flas})':eval=frame")

    # isaret: ince çerçeve, önce kalın ve parlak, sonra incelip söner.
    kalin = max(4, round(genislik / 60))
    ince = max(2, round(genislik / 135))
    ilk = "+".join(f"between(t,{_say(a)},{_say(a + 0.14)})" for a in anlar)
    son = "+".join(f"between(t,{_say(a)},{_say(a + donus)})" for a in anlar)
    return (f"drawbox=x=0:y=0:w=iw:h=ih:color=0x50F5DE@0.55:t={ince}:enable='{son}',"
            f"drawbox=x=0:y=0:w=iw:h=ih:color=0x50F5DE@0.9:t={kalin}:enable='{ilk}'")


def ust_kenar(efekt_id, satir, yukseklik, sure, vurgular) -> int:
    """Kaynakta `satir` yüksekliğindeki yatay çizginin, ilk `sure` saniyede efekt yüzünden
    çıktıda en çok ne kadar yukarı çıkabileceği (yakınlaşma ve sarsıntı dahil, en kötü an).
    Sabit bir katmanın (kanca kartı) bu çizginin altına girmemesi için kullanılır."""
    if efekt_id not in ("nabiz", "tepki") or not _anlar(sure, vurgular):
        return int(satir)
    z = 1 + (NABIZ_YAKIN if efekt_id == "nabiz" else TEPKI_YAKIN)
    kay = (yukseklik - yukseklik / z) / 2 * (1 + (SALLA if efekt_id == "tepki" else 0))
    return int((satir - kay) * z)
