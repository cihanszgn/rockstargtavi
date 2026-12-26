"""Google Gemini TTS ile Türkçe haber sesi (video.gemini): istek, hata ayrımı ve kalite kapısı.

Yalnız standart kütüphane; ffmpeg, konuşma tanıma ve dosya işleri tools/video_uret.py GeminiSes sınıfındadır.
Tarif (model, stil, düz yazım) Cio'nun 2026-12-25'te dinleyip onayladığı örneğin aynısıdır. Anahtar yalnız
GEMINI_API_KEY ortam değişkeninden gelir ve yalnız istek başlığında gider: adreste, kayıtta ve hata metninde bulunmaz.
"""
from __future__ import annotations

import array
import base64
import binascii
import difflib
import hashlib
import http.client
import io
import json
import math
import re
import sys
import urllib.error
import urllib.request
import wave

ADRES = "https://generativelanguage.googleapis.com/v1beta/interactions"
ISTEK_SURESI = 180
KONUSMACI = re.compile(r"^[a-z]{2}-[A-Z]{2}-[A-Za-z]+:gemini-[a-z0-9.-]+$")  # "tr-TR-Iapetus:gemini-3.8-flash-tts"
HEDEF_LUFS, TEPE_TAVANI = -18.0, -1.0
STIL = ("Native Turkish gaming news presenter with a natural Istanbul accent. Lively, warm and trustworthy, like talking "
        "to fellow gamers, with varied intonation and a brisk but clear pace. Crisp, clean s and ş sounds. Say game, "
        "console and company names the way Turkish gamers say them in English, not letter by letter. Say the final "
        "phrase, Control A Game, in natural English, confidently, as a sign-off.")


class GeminiHatasi(Exception):
    """tur: "kota" (kredi ya da günlük sınır: bu çalışmada yeniden istenmez), "dakika" (dakikalık sınır; `bekle` sn),
    "gecici" (ağ, sunucu, bozuk yanıt), "kalici" (anahtar ya da istek yanlış: elle düzeltilmeli)."""

    def __init__(self, tur: str, mesaj: str, bekle: float | None = None):
        super().__init__(mesaj)
        self.tur, self.bekle = tur, bekle


# ---------------------------------------------------------------- metin ve istek

def ses_metni(metin: str) -> str:
    """Yalnız sese giden yazım (altyazı senaryodaki yazımla kalır). Adlar ve rakamlar düz bırakılır: Gemini "Xbox"u
    doğru okuyor, Vlk'nın fonetik sözlüğü burada kullanılmaz. Kapanış senaryoda yazıldığı gibi okunur
    ("Control A Game'de"): sonunda soru olan metinlerde de, son sözü kapanış olan metinlerde de aynıdır."""
    metin = " ".join(metin.replace("’", "'").split())
    metin = re.sub(r"CTRL\s*\+\s*A\s+GAME", "Control A Game", metin, flags=re.IGNORECASE)
    metin = re.sub(r"\bX\s*\|\s*S\b", "X ve S", metin)
    metin = re.sub(r"\bXBOX\b", "Xbox", metin)  # onaylanan örnekteki yazım
    return " ".join(re.sub(r"[<>|]", " ", metin).split())  # <...> Google'da ses etiketidir


def govde(soz: str, konusmaci: str) -> dict:
    """konusmaci: "tr-TR-<ses>:<model>" (sosyal/ayarlar.json video.gemini.konusmaci)."""
    ses, model = konusmaci.split("-", 2)[2].split(":", 1)
    return {"model": model,
            "input": [{"type": "user_input", "content": [{"type": "text", "text": soz, "annotations": [
                {"type": "speech_metadata", "style": STIL}]}]}],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": ses}]}}


def kimlik(istek: dict) -> str:
    """Aynı metin, ses, model ve stil aynı kimliği alır: hazır ses için ikinci istek harcanmaz."""
    return hashlib.sha256(json.dumps(istek, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]


class _Yonlendirme(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):  # anahtar başlığı başka adrese taşınmasın
        return None


def _ac(istek: urllib.request.Request, sure: int) -> bytes:
    with urllib.request.build_opener(_Yonlendirme).open(istek, timeout=sure) as r:
        return r.read()


def _maskele(metin: str, anahtar: str) -> str:
    metin = metin.replace(anahtar, "***") if anahtar else metin
    return re.sub(r"AIza[\w-]{10,}", "***", metin)


def _http_hatasi(kod: int, ham: str, baslik) -> GeminiHatasi:
    try:
        hata = json.loads(ham).get("error") or {}
        mesaj, hata_kodu = str(hata.get("message") or ham), str(hata.get("code") or "")
    except (ValueError, AttributeError):
        mesaj, hata_kodu = ham, ""
    mesaj = f"HTTP {kod}: {' '.join(mesaj.split())[:300]}"
    if kod == 402:
        return GeminiHatasi("kota", mesaj)
    if kod == 429:
        if hata_kodu == "quota_exceeded" or re.search(r"per[\s_-]*day|daily|\bRPD\b", ham, re.IGNORECASE):
            return GeminiHatasi("kota", f"günlük sınır doldu, {mesaj}")
        sure = (re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", str((baslik or {}).get("Retry-After") or ""))
                or re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', ham)
                or re.search(r"retry in (\d+(?:\.\d+)?)\s*s", ham, re.IGNORECASE))
        return GeminiHatasi("dakika", mesaj, float(sure[1]) if sure else None)
    return GeminiHatasi("gecici" if kod >= 500 or kod == 408 else "kalici", mesaj)


def iste(istek: dict, anahtar: str) -> bytes:
    """Tek istek → WAV baytları. Yeniden deneme burada yapılmaz (kota sayımı çağıranda)."""
    r = urllib.request.Request(ADRES, data=json.dumps(istek, ensure_ascii=False).encode("utf-8"), method="POST",
                               headers={"Content-Type": "application/json; charset=utf-8", "x-goog-api-key": anahtar})
    try:
        ham = _ac(r, ISTEK_SURESI)
    except urllib.error.HTTPError as e:
        try:
            govde_ = e.read().decode("utf-8", "replace")
        except (OSError, http.client.HTTPException):  # hata yanıtının gövdesi yarım kaldı: durum kodu yeter
            govde_ = ""
        hata = _http_hatasi(e.code, _maskele(govde_, anahtar), e.headers)
    except (OSError, http.client.HTTPException) as e:  # bağlantı, süre, yarım ya da bozuk yanıt
        hata = GeminiHatasi("gecici", _maskele(f"bağlantı: {type(e).__name__}: {e}", anahtar)[:300])
    except ValueError:  # http.client başlığa konamayan anahtarı hata metnine yazar; o metin aktarılmaz
        hata = GeminiHatasi("kalici", "istek kurulamadı: GEMINI_API_KEY geçersiz karakter içeriyor")
    else:
        return _yanit_sesi(ham)
    raise hata


def _yanit_sesi(ham: bytes) -> bytes:
    try:
        y = json.loads(ham)
        durum = y.get("status")
        parcalar = [c["data"] for s in y.get("steps") or [] for c in s.get("content") or [] if c.get("type") == "audio"]
        ses = base64.b64decode(parcalar[0], validate=True) if len(parcalar) == 1 else b""
    except (ValueError, KeyError, AttributeError, TypeError, binascii.Error):
        raise GeminiHatasi("gecici", "yanıt okunamadı") from None
    if durum != "completed" or not ses:
        raise GeminiHatasi("gecici", f"yanıtta tek parça ses yok (durum: {str(durum)[:40]}, parça: {len(parcalar)})")
    return ses


# ---------------------------------------------------------------- kalite kapısı
# Sınırlar 2026-12-25'te altı Gemini kaydıyla ölçüldü: sağlam kayıtta Whisper dökümü metinden en çok 2 harf eksik/fazla,
# benzerlik 0.96-0.99, son 5 ms -45 dB'nin altında, süre tahminin 0.79-0.96 katı. Kayıttan bir söz çıkarılınca eksik o
# sözün harf sayısı kadar büyür. Beş harfe kadar fark tanımanın kendi yanılgısından ayırt edilemez, kusur sayılmaz.
ARA_HARF, UC_HARF, FARKLI_HARF = 5, 3, 20
EN_AZ_BENZERLIK = 0.88
SURE_ORANI = (0.6, 1.5)
SESSIZ_DB, EN_UZUN_SESSIZ, KESIK_DB, KISIK_DB = -45, 1.5, -35, -30


def _db(ornekler) -> float:
    kare = sum(x * x for x in ornekler) / max(1, len(ornekler))
    return 10 * math.log10(max(kare, 1e-3) / 32768 ** 2)


def ses_kusuru(ham: bytes, tahmini_sure: float) -> str:
    """Ham WAV'ın kusuru ("" = sağlam): okunur ve tam mı, süresi akla yatkın mı, kırpılma, boşluk, kesik son var mı."""
    try:
        with wave.open(io.BytesIO(ham)) as w:
            kanal, genislik, hiz, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            veri = w.readframes(n)
    except (wave.Error, EOFError, ValueError) as e:
        return f"ses dosyası okunamadı: {e}"
    if kanal != 1 or genislik != 2 or hiz < 16000:
        return f"ses biçimi beklenmeyen: {kanal} kanal, {genislik * 8} bit, {hiz} Hz"
    if len(veri) != n * 2 or not n:
        return f"ses dosyası eksik: {len(veri) // 2}/{n} örnek"
    a = array.array("h")
    a.frombytes(veri)
    if sys.byteorder == "big":
        a.byteswap()
    sure = n / hiz
    if not SURE_ORANI[0] <= sure / tahmini_sure <= SURE_ORANI[1]:
        return f"süre akla yatkın değil: {sure:.1f} sn (tahmin {tahmini_sure:.1f})"
    if max(map(abs, a)) < 32768 * 10 ** (KISIK_DB / 20):
        return "ses çok kısık"
    ust_uste = 0
    for x in a:
        ust_uste = ust_uste + 1 if abs(x) >= 32766 else 0
        if ust_uste >= 3:
            return "kırpılma var (tepe tavana vuruyor)"
    if _db(a[-int(hiz * 0.005):]) > KESIK_DB:
        return "ses konuşma sürerken kesik bitiyor"
    pencere, bos = int(hiz * 0.02), 0.0
    for i in range(0, n, pencere):
        bos = bos + 0.02 if _db(a[i:i + pencere]) < SESSIZ_DB else 0.0
        if bos > EN_UZUN_SESSIZ:
            return f"{EN_UZUN_SESSIZ} sn'den uzun sessizlik var ({i / hiz:.1f}. sn)"
    return ""


_ROMA = {r: str(i) for i, r in enumerate("II III IV V VI VII VIII IX X XI XII XIII XIV XV XVI".split(), 2)}


def kapi_yazimi(metin: str, dil: str | None = "tr") -> str:
    """Tanımanın işaretle de sözle de yazabildiği okunuşlar iki tarafta tek yazıma iner ("%20" / "yüzde 20")."""
    metin = re.sub(r"\bPS(?=\d|VR|\b)", "PlayStation ", metin, flags=re.IGNORECASE)  # PS5, PS VR2; PSN ve PST kalır
    if dil != "en":  # İngilizce binlik (1,299 / 40,000 / 1,299.99) noktalı yazıma iner; "1,5" ve "4,99" ondalık kalır
        metin = re.sub(r"(?<![\d.,])([1-9]\d{0,2}(?:,\d{3})+)(?:\.(\d{1,2}))?(?![.,]?\d)",
                       lambda m: m[1].replace(",", ".") + (f",{m[2]}" if m[2] else ""), metin)
    metin = re.sub(r"%\s*(?=\d)", "yüzde ", metin)
    olcek = r"(?:\s*(?:bin|milyon|milyar)\w*)?"  # "$48 milyon" / "48 milyon dolar": para birimi sayının bütününden sonra
    for isaret, ad in ((r"\$", "dolar"), ("€", "avro"), ("₺", "lira"), ("£", "sterlin")):
        metin = re.sub(rf"{isaret}\s*(\d+(?:[.,]\d+)*{olcek})|(\d{olcek})\s*{isaret}", lambda m: f"{m[1] or m[2]} {ad} ", metin)
    metin = re.sub(r"(?<=\d)\s*TL\b", " lira", metin)
    metin = re.sub(r"\b(\d{1,2})[:.]00\b(?![.:]\d)", r"\1", metin)      # 16:00, 16.00 / "on altı"
    metin = re.sub(rf"((?:{_KOK}))\s+sıfır\s+sıfır(?!\s*(?:\d|{_KOK}))", r"\1", metin)  # "on dokuz sıfır sıfırda"
    metin = re.sub(r"(?<=\d[.,:])0(?=\d\b)", "0 ", metin)              # 1,05 ile 1,5 ayrı okunur
    if dil == "tr":
        # Ondalık ayırıcı tek işarete iner: "20,5", "20.5", "20 virgül beş", "yirmi nokta beş" aynıdır, "25" değildir.
        metin = re.sub(r"(?<=\d)\s?[.,](?=\d)(?!\d{3}(?!\d))", "·", metin)
        metin = re.sub(rf"(\d|{_KOK})\s+(?:virgül|nokta)\s+(?=\d|{_KOK})", r"\1·", metin)
    # Oyun adındaki Roma rakamı. Tek harfli V ve X addır da (Xbox Series X, RESPECT V): V yalnız GTA'da sayıdır.
    metin = re.sub(r"\b(?:[IVX]{2,4}|(?<=GTA )V)\b", lambda m: _ROMA.get(m[0], m[0]), metin)
    return metin.replace("&", " ve ")


# ---- sayı ve anlam karşılaştırması
_SAYI = "sıfır bir iki üç dört beş altı yedi sekiz dokuz on yirmi otuz kırk elli altmış yetmiş seksen doksan yüz bin milyon milyar".split()
_KOK = "|".join(sorted(_SAYI, key=len, reverse=True)).replace("dört", "dör[td]")
_EK = (r"(?:[ıiuü]?nc[ıiuü])?(?:[yns]?[aeıiuü](?:n[ıiuü]?|n?[dt][ae]n?)?|[dt][ae](?:n|ki)?|[nd]?[ıiuü]n|l[ıiuü]|ş?[ae]r|l[ae]r[ıi]?)?")
_SAYI_SOZU = re.compile(rf"((?:{_KOK})+){_EK}")
_CIPLAK = re.compile(rf"(?:{_KOK})+")
# Ekli hâli başka söz olabilenler (ona, onun; yüzünden; bine; altında) yalnız bu biçimleriyle sayıdır.
_BELIRSIZ = re.compile(r"on(?!uncu)\w+|yüz(?!de$|üncü)\w+|bin(?!inci)\w+|altın(?!cı)\w*|biri?(?!nci)\w+")
_INGILIZCE = dict(zip("two three four five six seven eight nine".split(), _SAYI[2:]))
_ANLAM = [(ad, re.compile(kalip)) for ad, kalip in (
    ("değil", r"değil\w*"), ("yok", r"yok(?:tur?|sa|ken)?"), ("var", r"var(?:dır?|sa|ken)?"), ("hayır", "hayır"),
    ("asla", "asla"), ("hiç", r"hiç\w*"), ("ücretsiz", r"ücrets?iz\w*"), ("ücretli", r"ücretli\w*"),
    ("bedava", r"bedava\w*"), ("çevrimdışı", r"çevrimdışı\w*"), ("çevrimiçi", r"çevrimiçi\w*"),
    ("önce", r"önce\w*"), ("sonra", r"sonra\w*"), ("bugün", r"bugün\w*"), ("yarın", r"yarın\w*"), ("dün", "dün"),
    ("lira", r"lira\w*"), ("dolar", r"dolar\w*"), ("avro", r"(?:avro|(?:[ey]u|yü)ro)(?!gamer|truck)\w*"), ("sterlin", r"sterlin\w*"),
    ("reklamsız", r"reklams[ıi]z\w*"), ("reklamlı", r"reklaml[ıi]\w*"),
    # Karşıtıyla karışan yüklemler. "artık", "art", "düşman", "düşün-", "açıkla-", "geç-" bunlardan değildir.
    ("aç", r"açıl\w*|açık(?!la)\w*"), ("kapa", r"kapa(?:n|t|lı)\w*"),
    ("art", r"art(?:t[ıi]|[ıi]yor|[ıi]r|[ıi]ş|acak|mı|ma|an|ar)\w*"), ("azal", r"azal\w*"), ("yüksel", r"yüksel\w*"),
    ("düş", r"düş(?!ük|ün|man)\w+"), ("düşük", r"düşük\w*"), ("yüksek", r"yüksek\w*"), ("yalanla", r"yalanl[aı]\w*"), ("doğrula", r"doğrul(?:a|uy)\w*"),
    ("onayla", r"onayl[aı]\w*"), ("reddet", r"redde[td]\w*"), ("erken", r"erken\w*"), ("geç", "geç"),
    ("Series X", "modelx"), ("Series S", "models"), ("Xbox One", "modelone"),
    ("pahalı", r"pahal[ıi]\w*"), ("ucuz", r"ucuz\w*"), ("ekle", r"ekle\w*"), ("kaldır", r"kald[ıi]r\w*"),
    ("en az", "enaz"), ("en çok", "ençok"), ("en iyi", r"eniyi\w*"), ("en kötü", r"enkötü\w*"),
    ("ertele", r"ertele\w*"), ("öne al", r"öne(?:al|çek)\w*"), ("iptal", r"iptal\w*"),
    # "başlık", "başlıca", "bitki", "bit" bunlardan değildir.
    ("başla", r"başl(?:a|ıyo)\w*"), ("bit", r"bit(?:t|ir|iy|iş|ec|en|me|mi)\w*|sonaer\w*"),
    ("PC", r"pc\w{0,4}|(?:pisi|p[ei]c[ei])\w{0,3}"), ("Xbox", r"(?:e?xbox|[ei]ksbo(?:x|ks))\w*"), ("PlayStation", r"playst\w*|pleyst\w*"),
    ("Switch", r"(?:s[wv]i(?:t?ch|ç)|su[iı]ç)\w*"),
    ("gün", r"gün(?!c|eş|ey|ah)\w*"), ("hafta", r"hafta\w*"), ("ay", r"ay(?:a|ı|ın|dan?|dır|l[ıa]\w*)?"),
    ("yıl", r"yıl(?!dız|an|ma)\w*"), ("saat", r"saat\w*"), ("dakika", r"dak(?:ika|ka)\w*|dk"), ("saniye", r"saniye\w*|sn"),
    *((k[0].upper() + "B", rf"(?:{k}b[ay]|{k[0]}b)\w*") for k in ("kilo", "mega", "giga", "tera")),
    ("iddia", r"iddia\w*"), ("söylenti", r"söylenti\w*"),
    *((ad, ad + r"\w*") for ad in ("ocak", "şubat", "nisan", "mayıs", "haziran", "temmuz", "ağustos", "eylül", "ekim",
                                   "kasım", "aralık", "pazartesi", "salı", "çarşamba", "perşembe", "cumartesi")),
    ("ocak", r"ocağ\w*"), ("aralık", r"aralığ\w*"), ("mart", r"mart(?:ta|tan|ın|a|ı)?"), ("cuma", r"cuma(?!rtesi)\w*"),
    ("pazar", r"pazar(?:a|ı|dan)?"),
    # çekimli fiilin olumsuzu: çıkmadı, bulunmuyor, gelmeyecek, olmaz, yapılmamış, almadan, olmayan
    ("olumsuz", r"\w{2,}m(?:[ae]d[ıi](?!a)\w*|[ıiuü]yor\w*|[ae]y[ae][cn]\w*|[ae]z(?:l[ae]r|s[ae]|d[ıi]|k[ae]n)?|[ae]m[ıiae][şks]\w*|[ae]d[ae]n)"),
)]
# Xbox modelinin harfi sayı gibi bilgidir. Tanıma "Series X ve S"yi "X|S", "XS", "X vs", "Serisi X" diye de yazar.
_SERI = re.compile(r"\b(?:ser[ıi]\w*|xbox\s+s\w+)\s+(x\W*(?:ve?\W*)?s|s\W*(?:ve?\W*)?x|x|s)(?=(?:[dt]en?|[ie]n?)?(?![a-zçğıöşü]))")
# Birkaç sözden oluşan bilgiler tek söze iner; "Xbox On"/"Xbox 1" tanımanın "Xbox One" yazımıdır.
_KALIPLAR = [(re.compile(a), b) for a, b in (
    (r"çevrim\s+(dışı|içi)", r"çevrim\1"), (r"\ben\s*az\b", "enaz"), (r"\ben\s*(?:çok|fazla)\b", "ençok"),
    (r"\ben\s*(iyi|kötü)", r"en\1"), (r"\böne\s+(al|çek)", r"öne\1"), (r"\bsona\s+er(?=d|iy|ec|me|mi|en|iş)", "sonaer"),
    (r"\b(?:avro|(?:[ey]u|yü)ro)\s+(gamer|truck)", r"euro\1"), (r"\bx[\s-]+box", "xbox"), (r"\bplay\s+st", "playst"), (r"\bbir(gün|hafta|ay|yıl|saat)\b", r"bir \1"),
    (rf"\bxbox\s+(?:one\w{{0,3}}|[vw]an\w{{0,2}}|(?:on|bir)(?!\s+(?:{_KOK})))(?![a-zçğıöşü])", "xbox modelone"))]
# Yalnız sayının hemen ardında bilgi sayılanlar: "3 gün" / "günün oyunu", "70 euro" / "Euro Gamer".
_SAYI_ARDI = set("avro gün hafta ay yıl saat dakika saniye KB MB GB TB".split())
_AYLAR = set("ocak şubat mart nisan mayıs haziran temmuz ağustos eylül ekim kasım aralık".split())


def _basamak(soz: str) -> int:
    """Sayı sözünün büyüklük sırası; sayı değilse -1. "sıfır" hiçbir sayıya eklenmez."""
    i = _SAYI.index(soz) if soz in _SAYI else -1
    return i if i < 1 else 1 if i < 10 else 2 if i < 19 else i


def _bilgiler(metin: str, ingilizce: dict) -> list[str]:
    """Metnin sayıları (okunuşuyla) ve anlamı değiştiren sözleri, sırayla. Yalnız duran "bir" sayı mı belgisiz söz mü
    yazımdan anlaşılmaz; öteki sayıya ya da ay adına bitişik değilse atlanır."""
    metin = metin.replace("İ", "i").replace("I", "ı").lower().replace("â", "a").replace("î", "i")
    for kalip, yeni in _KALIPLAR:
        metin = kalip.sub(yeni, metin)
    metin = _SERI.sub(lambda m: "".join(f" model{h} " for h in m[1] if h in "xs"), metin)
    ham: list[tuple[str, bool]] = []  # (söz, bilgi mi)
    ondalik = False  # sıradaki sayı ondalık ayırıcıdan mı sonra
    for soz in re.findall(r"[a-zçğıöşü]+|·", metin):
        soz = ingilizce.get(soz, soz)
        if soz == "·":
            ondalik = True
            continue
        if soz == "buçuk":
            ondalik, soz = True, "beş"
        # Ayırıcı yalnız onsuz tek sayı okunacaksa bilgidir: "yirmi·beş" (20,5) ile 25; "yedi·beş" zaten tek sayı değildir.
        if ondalik and ham and (m := re.match(_KOK, soz)) and _basamak(ham[-1][0]) > _basamak(m[0]) > 0:
            ham.append(("·", True))
        ondalik = False
        if soz in ("virgül", "nokta"):
            continue
        elif (m := _SAYI_SOZU.fullmatch(soz)) and not (_BELIRSIZ.fullmatch(soz) and not _CIPLAK.fullmatch(soz)):
            ham += [(k.replace("dörd", "dört"), True) for k in re.findall(_KOK, m[1])]
        else:
            adlar = [ad for ad, kalip in _ANLAM if kalip.fullmatch(soz)]  # "açılmadı" hem "aç" hem "olumsuz"dur
            if _SAYI_ARDI.intersection(adlar) and not (ham and ham[-1][1] and ham[-1][0] in _SAYI):
                adlar = []
            ham += [(ad, True) for ad in adlar] or [(soz, False)]
    sayi = lambda i: 0 <= i < len(ham) and ham[i][1] and ham[i][0] in _SAYI  # noqa: E731
    # Sayının sonundaki sıfır ("on altı sıfır sıfır", "3.0") okunuşa göre düşer; bilgi değildir.
    ham = [x for i, x in enumerate(ham) if x[0] != "sıfır" or not sayi(i - 1) or next(
        (k in _SAYI for k, _ in ham[i + 1:] if k != "sıfır"), False)]
    return [s for i, (s, bilgi) in enumerate(ham) if bilgi and (
        s != "bir" or sayi(i - 1) or sayi(i + 1) or (i + 1 < len(ham) and ham[i + 1][0] in _AYLAR))]


def anlam_kusuru(beklenen: str, duyulan: str) -> str:
    """Sayı, tarih, para birimi ya da olumsuzluk/ücret sözü değişmiş, düşmüş veya eklenmiş mi ("" = hayır).
    Metinler kapi_yazimi'ndan geçmiş, rakamları okunuşa çevrilmiş gelir."""
    # Oyun adındaki İngilizce sayı ("Seven Days", "Take-Two") rakamla da, başka yazımla da duyulabilir: önce sayı
    # sayılarak, tutmazsa ad sayılarak karşılaştırılır.
    for sozluk in (_INGILIZCE, {}):
        a, b = _bilgiler(beklenen, sozluk), _bilgiler(duyulan, sozluk)
        if a == b:
            return ""
    for tur, i, j, k, m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tur != "equal":
            return f"bilgi farkı: {' '.join(a[max(0, i - 1):j + 1])!r} yerine {' '.join(b[max(0, k - 1):m + 1])!r}"
    return ""


def metin_kusuru(beklenen: str, duyulan: str, en_az: float = EN_AZ_BENZERLIK) -> str:
    """Harfe indirilmiş metin ile Whisper dökümü arasında eksik/fazla söz var mı ("" = yok). Yanlış yazılan ad iki
    tarafta benzer uzunluktadır, kusur sayılmaz; atlanan ya da eklenen söz tek tarafta harf bırakır."""
    if not duyulan:
        return "seste konuşma tanınmadı"
    es = difflib.SequenceMatcher(None, beklenen, duyulan, autojunk=False)
    x = y = 0
    for m in es.get_matching_blocks():
        son = m.a == len(beklenen) and m.b == len(duyulan)
        if m.size < 3 and not son:
            continue
        sol, sag = beklenen[x:m.a], duyulan[y:m.b]
        uc = "baş" if x == y == 0 else "son" if son else ""
        fark, sinir = len(sol) - len(sag), UC_HARF if uc else ARA_HARF
        if abs(fark) > sinir:
            return f"{uc + 'ta ' if uc == 'baş' else uc + 'da ' if uc else ''}" \
                   f"{'eksik' if fark > 0 else 'fazla'} söz: {(sol if fark > 0 else sag)[:60]!r}"
        if len(sol) > FARKLI_HARF:
            return f"farklı söz: {sol[:60]!r} yerine {sag[:60]!r}"
        x, y = m.a + m.size, m.b + m.size
    return "" if es.ratio() >= en_az else f"metinle benzerlik düşük: {es.ratio():.2f}"


# ---------------------------------------------------------------- teslim

def sure(ham: bytes) -> float:
    with wave.open(io.BytesIO(ham)) as w:
        return w.getnframes() / w.getframerate()


def teslim_suzgeci(lufs: float, tepe: float, sure_sn: float) -> str:
    """Onaylanan örneğin ffmpeg süzgeci: -18 LUFS (tepe tavanını aşmadan), sonda tıkırtısız sönme, başta ve sonda pay."""
    kazanc = min(HEDEF_LUFS - lufs, TEPE_TAVANI - tepe)
    return (f"volume={kazanc:.2f}dB,afade=t=out:st={sure_sn - 0.008:.4f}:d=0.008,"
            "adelay=150,apad=pad_dur=0.35")
