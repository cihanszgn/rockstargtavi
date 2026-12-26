"""Panel metinleri: otomatik üretimden ayrı, ortak ve doğrulanan elle düzeltmeler."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import re
import sys
import threading
from pathlib import Path

METIN = "otomasyon/panel-metinler.json"
MODEL = "otomasyon/panel-modeller.json"
YAYINCI = "otomasyon/klip-yayincilar.json"
DILLER = ("tr", "en", "fr", "es", "de", "nl", "zh")
KIMLIK = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_MODUL_KILIDI = threading.RLock()
# Yalnız mevcut CLI uyarlayıcılarının desteklediği büyük modeller. API açılmaz.
MODELLER = {
    "claude-opus-5-5": {"ad": "claude-opus-5-5", "tur": "claude", "komut": ["claude", "-p", "--model", "claude-opus-5-5", "--output-format", "json", "--permission-mode", "dontAsk", "--no-session-persistence"], "zaman_asimi": 300},
    "gpt-6.1-sol": {"ad": "gpt-6.1-sol", "tur": "codex", "komut": ["codex", "-a", "never", "exec", "--model", "gpt-6.1-sol", "-c", 'model_reasoning_effort="high"'], "zaman_asimi": 300},
    "gpt-6.3-astra": {"ad": "gpt-6.3-astra", "tur": "codex", "komut": ["codex", "-a", "never", "exec", "--model", "gpt-6.3-astra", "-c", 'model_reasoning_effort="high"'], "zaman_asimi": 300},
}


def oku(kok, dosya, bos=None):
    yol = Path(kok) / dosya
    return json.loads(yol.read_text(encoding="utf-8")) if yol.exists() else copy.deepcopy(bos if bos is not None else {})


def ozet(belge):
    return hashlib.sha256(json.dumps(belge, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def haberleri_uygula(haberler, belge, atla=None):
    """atla verilmezse dili kalmayan elle yazı hata verir (kayıt yolu).
    Derleme yolu atla(kimlik, dil) verir: o tek yazı atlanır, hat durmaz."""
    sonuc = copy.deepcopy(haberler)
    for h in sonuc:
        for dil, metin in belge.get("haber", {}).get(h["id"], {}).items():
            if dil not in h.get("diller", {}):
                if atla is None:
                    raise ValueError("Elle yazılan haberin dili artık yok; yazıyı denetleyin.")
                atla(h["id"], dil)
                continue
            h["diller"][dil].update(metin)
    return sonuc


def metin_hatalari(dil, m):
    if not isinstance(m, dict) or set(m) != {"baslik", "ozet", "metin"}:
        return ["Başlık, özet ve haber metni gerekli."]
    if any(not isinstance(v, str) or not v.strip() or len(v) > 20000 or "\x00" in v for v in m.values()):
        return ["Yazı boş veya çok uzun."]
    n = len(re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff\U00020000-\U0002fa1f]", m["metin"])) if dil == "zh" else sum(any(c.isalnum() for c in k) for k in m["metin"].split())
    alt, ust, baslik = (160, 600, 50) if dil == "zh" else (80, 300, 100)
    h = []
    if not alt <= n <= ust or len(m["baslik"]) > baslik:
        h.append(f"{dil}: başlık en çok {baslik} karakter; haber {alt}–{ust} {'Çince karakter' if dil == 'zh' else 'kelime'} olmalı.")
    if not 2 <= len([p for p in re.split(r"\n\s*\n", m["metin"].strip()) if p.strip()]) <= 4:
        h.append("Haber 2–4 paragraf olmalı; araya boş satır koyun.")
    return h


def yazilar(senaryo):
    """Yalnız görünür yazılar; şablon, adres, süre ve kimlikler değiştirilemez."""
    sonuc = {}
    def gez(v, yol):
        if isinstance(v, str):
            if not re.search(r"https?://", v):
                sonuc[yol] = v
        elif isinstance(v, dict):
            for k, x in v.items():
                if k not in {"simge", "resim", "url", "kaynak", "tur", "renk", "yon"}:
                    gez(x, yol + "/" + k)
        elif isinstance(v, list):
            for i, x in enumerate(v):
                gez(x, yol + "/" + str(i))
    for i, s in enumerate(senaryo.get("sahneler", [])):
        for k in ("anlatim", "veri", "alt_kart"):
            if k in s:
                gez(s[k], f"{i}/{k}")
    return sonuc


# Video yazısı düzenleyicisinde görünen etiketler; form alanı adı (kayıt anahtarı) senaryo yolu olarak kalır.
_TEK_ETIKET = {
    "anlatim": "Anlatım",
    "alt_kart/baslik": "Alt kart başlığı", "alt_kart/alt": "Alt kart alt yazısı",
    "veri/baslik": "Başlık", "veri/ust_etiket": "Üst etiket", "veri/cagri": "Çağrı yazısı",
    "veri/alt": "Alt yazı", "veri/not": "Not", "veri/ad": "Kaynak adı", "veri/alinti": "Alıntı",
    "veri/etiket": "Etiket", "veri/tarih": "Tarih", "veri/durum": "Durum", "veri/bitis": "Bitiş",
}
_LISTE_ETIKET = {"vurgu": "Vurgu", "tuslar": "Başlık tuşu", "platformlar": "Platform", "magazalar": "Mağaza"}
_TETIK = "anlatımda göründüğü kelime"
_OGE_ETIKET = {
    "maddeler": ("Madde", {"metin": " metni", "tetik": " · " + _TETIK}),
    "sayilar": ("Sayı", {"deger": " değeri", "etiket": " etiketi", "tetik": " · " + _TETIK}),
    "satirlar": ("Satır", {"ad": " adı", "eski": " eski değeri", "yeni": " yeni değeri", "tetik": " · " + _TETIK}),
}


def yazi_etiketi(yol):
    """'1/veri/maddeler/0/metin' -> 'Sahne 2 · Madde 1 metni'; tanınmayan alan için None."""
    sahne, _, geri = str(yol).partition("/")
    if not sahne.isdigit():
        return None
    p = geri.split("/")
    ad = _TEK_ETIKET.get(geri)
    if ad is None and len(p) == 3 and p[0] == "veri" and p[1] in _LISTE_ETIKET and p[2].isdigit():
        ad = f"{_LISTE_ETIKET[p[1]]} {int(p[2]) + 1}"
    if ad is None and len(p) == 4 and p[0] == "veri" and p[1] in _OGE_ETIKET and p[2].isdigit():
        tekil, alanlar = _OGE_ETIKET[p[1]]
        if p[3] in alanlar:
            ad = f"{tekil} {int(p[2]) + 1}{alanlar[p[3]]}"
    return f"Sahne {int(sahne) + 1} · {ad}" if ad else None


def senaryoyu_uygula(senaryo, elle):
    if not elle:
        return senaryo
    if elle["kaynak"] != ozet(senaryo):
        raise ValueError("Senaryo otomatik çalışmada değişti; elle yazılan metni yeniden denetleyin.")
    izin = yazilar(senaryo)
    yeni = copy.deepcopy(senaryo)
    for yol, deger in elle["yazilar"].items():
        if yol not in izin:
            raise ValueError("Bu senaryo alanı değiştirilemez.")
        p = yeni["sahneler"]
        parcalar = yol.split("/")
        for k in parcalar[:-1]:
            p = p[int(k)] if isinstance(p, list) else p[k]
        k = parcalar[-1]
        p[int(k) if isinstance(p, list) else k] = deger
    return yeni


def metinler_dogrula(b):
    if not isinstance(b, dict) or set(b) != {"haber", "senaryo"} or not all(isinstance(x, dict) for x in b.values()):
        return ["Yazı dosyası geçersiz."]
    h = []
    for kimlik, diller in b["haber"].items():
        if not KIMLIK.fullmatch(kimlik) or not isinstance(diller, dict) or set(diller) - set(DILLER):
            return ["Haber veya dil geçersiz."]
        for dil, m in diller.items():
            h += metin_hatalari(dil, m)
    for kimlik, s in b["senaryo"].items():
        if not KIMLIK.fullmatch(kimlik) or not isinstance(s, dict) or set(s) != {"kaynak", "yazilar"} or not re.fullmatch(r"[0-9a-f]{64}", str(s.get("kaynak"))) or not isinstance(s.get("yazilar"), dict):
            return ["Senaryo kaydı geçersiz."]
        if any(not isinstance(k, str) or not isinstance(v, str) or not v.strip() or len(v) > 2000 or "\x00" in v for k, v in s["yazilar"].items()):
            h.append("Senaryo yazısı boş veya çok uzun.")
    return h


def modeller_dogrula(b):
    if not isinstance(b, dict) or set(b) != {"haber", "klip"}:
        return ["Model ayarı geçersiz."]
    for alan, roller in b.items():
        if not isinstance(roller, dict) or set(roller) - ({"eleme", "yazar", "denetci"} if alan == "haber" else {"klipler", "denetci", "metin"}):
            return ["Model görevi geçersiz."]
        for zincir in roller.values():
            if not isinstance(zincir, list) or not 1 <= len(zincir) <= 3 or any(not isinstance(m, str) or m not in MODELLER for m in zincir) or len(set(zincir)) != len(zincir):
                return ["Yalnız izinli büyük modeller seçilebilir; aynı model tekrarlanamaz."]
    return []


def modelleri_uygula(ayar, alan, belge):
    yeni = copy.deepcopy(ayar)
    for rol, zincir in belge.get(alan, {}).items():
        hedef = yeni if alan == "haber" else yeni.setdefault("roller", {})
        hedef[rol] = [copy.deepcopy(MODELLER[m]) for m in zincir]
    return yeni


def yayincilar_dogrula(b):
    if not isinstance(b, dict) or not isinstance(b.get("yayincilar"), list) or not 1 <= len(b["yayincilar"]) <= 100:
        return ["Yayıncı listesi 1–100 kişi olmalı."]
    gorulen = set()
    for y in b["yayincilar"]:
        if not isinstance(y, dict) or any(not isinstance(y.get(k), str) or not 1 <= len(y[k]) <= 80 for k in ("ad", "kisa_ad", "kanal")) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", y["kanal"]) or type(y.get("etkin")) is not bool or y.get("platform") != "kick":
            return ["Yayıncı adı, Kick kanalı veya açık/kapalı seçimi geçersiz."]
        if y["kanal"].lower() in gorulen:
            return ["Aynı kanal iki kez eklenemez."]
        gorulen.add(y["kanal"].lower())
        kanallar = y.get("youtube_kanallari", [])
        if not isinstance(kanallar, list) or len(kanallar) > 20:
            return ["YouTube kanal listesi geçersiz."]
        for kanal in kanallar:
            if not isinstance(kanal, dict) or not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", str(kanal.get("kanal_id", ""))) or type(kanal.get("etkin")) is not bool:
                return ["YouTube kanal kimliği geçersiz."]
            if set(kanal) - {"kanal_id", "tanitici", "etkin"} or not isinstance(kanal.get("tanitici", ""), str) or len(kanal.get("tanitici", "")) > 100:
                return ["YouTube kullanıcı adı geçersiz."]
    return []


def baglam_dogrula(kok, dosya, yeni, eski):
    """Yazıcı güncel kaynakları kullanır; tarayıcıdan gelen kaynak kopyasına güvenmez."""
    if dosya == YAYINCI:
        if {k: v for k, v in yeni.items() if k != "yayincilar"} != {k: v for k, v in eski.items() if k != "yayincilar"}:
            raise ValueError("Yayıncı dışındaki ayarlar bu formdan değişmez.")
        izin = {"ad", "kisa_ad", "kanal", "platform", "etkin", "youtube_kanallari"}
        once = {y["kanal"]: y for y in eski["yayincilar"]}
        for y in yeni["yayincilar"]:
            diger = {k: v for k, v in y.items() if k not in izin}
            if diger and not any(diger == {k: v for k, v in z.items() if k not in izin} for z in once.values()):
                raise ValueError("Kamera ve hat ayarları bu formdan değişmez.")
    if dosya != METIN:
        return
    # Dili kalmamış eski elle yazı (bayat) kaydı engellemez; yalnız yeni ya da değişen yazı denetlenir.
    haberler = haberleri_uygula(oku(kok, "data/icerik.json", []), yeni, atla=lambda kimlik, dil: None)
    haberler = {h["id"]: h for h in haberler}
    for kimlik, diller in yeni["haber"].items():
        onceki = eski.get("haber", {}).get(kimlik, {})
        for d, metin in diller.items():
            if metin == onceki.get(d):
                continue
            if kimlik not in haberler or d not in haberler[kimlik].get("diller", {}):
                raise ValueError("Haber veya dili artık yok; sayfayı yenileyin.")
    # Değişmeyen eski kayıt otomatik yenilenmiş olabilir; yeni kayıt her zaman gerçek motorla sınanır.
    for anahtar, elle in yeni["senaryo"].items():
        if elle == eski.get("senaryo", {}).get(anahtar):
            continue
        kimlik, dil = anahtar.rsplit("-", 1)
        if kimlik not in haberler or dil not in DILLER:
            raise ValueError("Senaryonun haberi veya dili yok.")
        kaynak = oku(kok, f"video/senaryo/{anahtar}.json")
        senaryo = senaryoyu_uygula(kaynak, elle)
        # Kod yalnız kurulumdan gelir; içerik deposundan Python çalıştırılmaz.
        araclar = Path(__file__).resolve().parents[1] / "tools"
        with _MODUL_KILIDI:
            for ad in ("video_hf", "video_gemini", "video_uret"):
                if ad not in sys.modules:
                    spec = importlib.util.spec_from_file_location(ad, araclar / (ad + ".py"))
                    modul = importlib.util.module_from_spec(spec)
                    sys.modules[ad] = modul
                    try:
                        spec.loader.exec_module(modul)
                    except BaseException:
                        sys.modules.pop(ad, None)
                        raise
            sys.modules["video_uret"].senaryo_hazirla(senaryo, haberler[kimlik], dil)
