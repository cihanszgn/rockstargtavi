"""İçerik düzenleyicileri; bütün kaydetmeler ortak önizleme/yazıcı yolundan geçer."""
import copy
import base64
import hashlib
from pathlib import PurePosixPath

from starlette.responses import RedirectResponse
from starlette.routing import Route

from . import app as A, yazma as Y, icerik_kurallari as K, dogrula, font_kurallari

ADLAR = {"yayincilar": "Yayıncılar", "modeller-haber": "Haber modelleri", "modeller-klip": "Klip modelleri",
         "haber": "Haber yazıları", "senaryo": "Video yazıları", "tipografi": "Instagram yazı tipleri", "font": "Yazı tipi ekle"}


def alan(ad, etiket, deger="", tur="text", secenekler=None):
    return {"ad": ad, "etiket": etiket, "deger": deger, "tur": tur, "secenekler": secenekler or []}


def hazirla(p, tur, q):
    dosya = dogrula.STIL if tur in ('tipografi', 'font') else K.YAYINCI if tur == "yayincilar" else K.MODEL if tur.startswith("modeller-") else K.METIN
    b = Y._belge(p, dosya)
    if b is None:
        raise ValueError("Dosya okunamadı; sayfayı yenileyin.")
    a, secimler, ek = [], [], {}
    if tur == 'font':
        a = [alan('ad', 'Yazı tipi adı'), alan('lisans', 'Lisans notu ve kaynağı', tur='textarea')]
    elif tur == 'tipografi':
        secenekler = [('', 'Mevcut görünüm'), *[(t['kimlik'], t.get('ad', t['kimlik'])) for t in b['yazi_tipleri']]]
        for k, ad in (('genis', 'Başlık'), ('duz', 'Özet'), ('yari', 'Etiket ve alt bilgi')):
            a.append(alan(k, ad, b.get('instagram', {}).get(k, ''), 'select', secenekler))
    elif tur == "yayincilar":
        kanal = str(q.get("oge", ""))
        y = next((x for x in b["yayincilar"] if x["kanal"] == kanal), None)
        secimler = [(x["kanal"], x["ad"]) for x in b["yayincilar"]] + [("yeni", "Yeni yayıncı")]
        if y is None and kanal != "yeni":
            y = b["yayincilar"][0]
        ek["oge"] = y["kanal"] if y else "yeni"
        for k, etiket in (("ad", "Adı"), ("kisa_ad", "Kısa adı"), ("kanal", "Kick kanal adı")):
            a.append(alan(k, etiket, (y or {}).get(k, "")))
        a.append(alan("etkin", "Klipleri taransın", (y or {}).get("etkin", True), "bool"))
        kanallar = (y or {}).get("youtube_kanallari", [])
        for i, yt in enumerate([*kanallar, {}]):
            a.extend([alan(f"yt-{i}", f"YouTube kanal kimliği {i + 1}", yt.get("kanal_id", "")),
                      alan(f"yt-ad-{i}", "YouTube kullanıcı adı", yt.get("tanitici", "")),
                      alan(f"yt-acik-{i}", "Bu YouTube kanalı taransın", yt.get("etkin", False), "bool")])
        ek.update(yayinci=y, yt_sayi=len(kanallar) + 1)
    elif tur.startswith("modeller-"):
        alan_adi = "haber" if tur.endswith("haber") else "klip"
        roller = ("eleme", "yazar", "denetci") if alan_adi == "haber" else ("klipler",)
        rol = str(q.get("rol", roller[0]))
        if rol not in roller:
            raise ValueError("Görev bulunamadı.")
        ek.update(rol=rol, alan=alan_adi)
        secimler = [(r, {"eleme": "Kaynak eleme", "yazar": "Haber yazma", "denetci": "Denetleme", "klipler": "Klip seçme"}[r]) for r in roller]
        zincir = b[alan_adi].get(rol, [])
        for i in range(3):
            a.append(alan(f"model-{i}", f"{i + 1}. model", zincir[i] if i < len(zincir) else "", "select",
                          [("", "Mevcut ayarı koru" if i == 0 else "Yok"), *[(m, m) for m in K.MODELLER]]))
    else:
        haberler = K.oku(p.kok, "data/icerik.json", [])
        bayat = []          # haberde artık olmayan dilin elle yazısı: sayfa düşmez, uyarı + kaldırma düğmesi
        haberler = K.haberleri_uygula(haberler, b, atla=lambda kimlik, d: bayat.append((kimlik, d)))
        if tur == "haber":
            secimler = [(h["id"], h.get("diller", {}).get("tr", {}).get("baslik", h["id"])) for h in reversed(haberler)]
        else:
            secimler = [(s.stem, s.stem) for s in sorted((p.kok / "video/senaryo").glob("*.json"), reverse=True)]
        oge = str(q.get("oge", secimler[0][0] if secimler else ""))
        if oge not in dict(secimler):
            raise ValueError("Düzenlenecek içerik bulunamadı.")
        dil = str(q.get("dil", "tr"))
        if dil not in K.DILLER:
            raise ValueError("Dil bulunamadı.")
        ek.update(oge=oge, dil=dil)
        if tur == "haber":
            h = next(h for h in haberler if h["id"] == oge)
            ek["bayat"] = sorted(d for k, d in bayat if k == oge)
            ek["bayat_diger"] = len({k for k, _ in bayat if k != oge})
            ek["dil_var"] = dil in h.get("diller", {})
            for k, etiket in (("baslik", "Başlık"), ("ozet", "Kısa özet"), ("metin", "Haber metni")):
                a.append(alan(k, etiket, h.get("diller", {}).get(dil, {}).get(k, ""), "textarea"))
        else:
            kaynak = K.oku(p.kok, f"video/senaryo/{oge}.json")
            once = b["senaryo"].get(oge)
            # Kaynak değiştiyse eski elle yazıyı görünür tut; yeni kaynakla onay yeniden gerekir.
            yazilar = K.yazilar(kaynak)
            for yol, deger in yazilar.items():
                etiket = K.yazi_etiketi(yol) or f"Sahne {int(yol.split('/')[0]) + 1} · Diğer yazı"   # yeni anahtar testte yakalanır
                a.append(alan(yol, etiket, (once or {}).get("yazilar", {}).get(yol, deger), "textarea"))
            ek["kaynak"] = kaynak
            ek["kaynak_ozeti"] = K.ozet(kaynak)
            ek["kaynak_degisti"] = bool(once and once["kaynak"] != ek["kaynak_ozeti"])
    return dosya, b, a, secimler, ek


async def duzenle(request):
    tur = request.path_params.get("tur", "")
    if not tur:
        return A.sayfa(request, "duzenleyici.html", {"baslik": "Düzenleyiciler", "baglar": ADLAR, "aktif": "duzenleyiciler", **Y._ortak_baglam(request)})
    if tur not in ADLAR:
        return A.sayfa(request, "hata.html", {"baslik": "Sayfa yok", "mesaj": "Düzenleyici bulunamadı."}, 404)
    form = None
    if request.method == "POST":
        form = await A.csrf_dogrula(request)
        if form is None:
            return A.ret_403(request)
    q = form if form is not None else request.query_params
    p = request.app.state.panel
    try:
        dosya, b, alanlar, secimler, ek = hazirla(p, tur, q)
        if form is None:
            return A.sayfa(request, "duzenleyici.html", {"baslik": ADLAR[tur], "tur": tur, "alanlar": alanlar,
                "secimler": secimler, "ek": ek, "taban": K.ozet(b), "aktif": "duzenleyiciler", **Y._ortak_baglam(request, dosya)})
        if form.get("taban") != K.ozet(b):
            raise ValueError("İçerik siz düzenlerken değişti; sayfayı yenileyip yeniden deneyin.")
        yeni = copy.deepcopy(b)
        if tur == 'font':
            f = form.get('font_dosya')
            ad = str(getattr(f, 'filename', '') or '')
            if not ad or '/' in ad or '\\' in ad or ':' in ad or ad in ('.', '..'):
                raise ValueError('Yazı tipi dosya adı geçersiz.')
            ham = await f.read(font_kurallari.EN_COK_FONT + 1)
            if len(ham) > font_kurallari.EN_COK_FONT:
                raise ValueError('Yazı tipi en çok 512 KB olabilir.')
            t = {'kimlik': 'ek-' + hashlib.sha256(ham).hexdigest()[:16], 'ad': str(form.get('ad', '')).strip(),
                 'lisans': str(form.get('lisans', '')).strip(), 'acik_depo': form.get('acik_depo') == '1',
                 'uzanti': PurePosixPath(ad).suffix.lower(), 'veri': base64.b64encode(ham).decode()}
            hatalar = font_kurallari.font_dogrula(t)
            if hatalar:
                raise ValueError(hatalar[0])
            if any(x['kimlik'] == t['kimlik'] for x in b['yazi_tipleri']):
                raise ValueError('Bu yazı tipi zaten eklenmiş.')
            yeni['yazi_tipleri'].append(t)
            yol = ['yazi_tipleri']
        elif tur == 'tipografi':
            yeni['instagram'] = {k: str(form[k]) for k in ('genis', 'duz', 'yari') if form.get(k)}
            yol = ['instagram']
        elif tur == "yayincilar":
            y = copy.deepcopy(ek["yayinci"] or {"platform": "kick"})
            y.update({k: str(form.get(k, "")).strip() for k in ("ad", "kisa_ad", "kanal")})
            y["etkin"] = form.get("etkin") == "1"
            y["youtube_kanallari"] = [{"kanal_id": str(form.get(f"yt-{i}", "")).strip(),
                "tanitici": str(form.get(f"yt-ad-{i}", "")).strip(), "etkin": form.get(f"yt-acik-{i}") == "1"}
                for i in range(ek["yt_sayi"]) if str(form.get(f"yt-{i}", "")).strip()]
            if ek["yayinci"]:
                yeni["yayincilar"][b["yayincilar"].index(ek["yayinci"])] = y
            else:
                yeni["yayincilar"].append(y)
            yol = ["yayincilar"]
        elif tur.startswith("modeller-"):
            zincir = [str(form.get(f"model-{i}", "")) for i in range(3) if form.get(f"model-{i}")]
            if zincir:
                yeni[ek["alan"]][ek["rol"]] = zincir
            else:
                yeni[ek["alan"]].pop(ek["rol"], None)
            yol = [ek["alan"], ek["rol"]]
        elif tur == "haber" and form.get("kaldir_dil"):
            d = str(form.get("kaldir_dil"))
            if d not in ek["bayat"]:
                raise ValueError("Kaldırılacak eski yazı bulunamadı; sayfayı yenileyin.")
            yeni["haber"][ek["oge"]].pop(d)
            if not yeni["haber"][ek["oge"]]:
                yeni["haber"].pop(ek["oge"])
            yol = ["haber", ek["oge"]]
        elif tur == "haber":
            if not ek["dil_var"]:
                raise ValueError("Bu haberde bu dil yok; bu dile yazılan metin kaydedilmez.")
            yeni["haber"].setdefault(ek["oge"], {})[ek["dil"]] = {k: str(form.get(k, "")).strip() for k in ("baslik", "ozet", "metin")}
            yol = ["haber", ek["oge"]]
        else:
            if form.get("kaynak_ozeti") != ek["kaynak_ozeti"]:
                raise ValueError("Senaryo siz düzenlerken değişti; sayfayı yenileyin.")
            yeni["senaryo"][ek["oge"]] = {"kaynak": K.ozet(ek["kaynak"]), "yazilar": {a["ad"]: str(form.get(a["ad"], "")).strip() for a in alanlar}}
            yol = ["senaryo", ek["oge"]]
        eski_deger, yeni_deger = b, yeni
        for k in yol[:-1]:
            eski_deger, yeni_deger = eski_deger[k], yeni_deger[k]
        yama = {"yol": yol}
        if yol[-1] in eski_deger:
            yama["eski"] = eski_deger[yol[-1]]
        if yol[-1] in yeni_deger:
            yama["yeni"] = yeni_deger[yol[-1]]
        yamalar = [yama]
        if tur in ('font', 'tipografi'):
            yamalar.append({'yol': ['surum'], 'eski': b['surum'], 'yeni': b['surum'] + 1})
        return Y._onizleme_sayfasi(request, baslik="Yazıyı denetle" if tur in ("haber", "senaryo") else "Değişikliği denetle",
            aciklama="Kaydetmeden önce değişikliği denetleyin. Sonra geçmişten geri alabilirsiniz.", satirlar=[], dosya=dosya,
            yamalar=yamalar, komut=None, eylem="duzenleyici", ozet=ADLAR[tur], mesaj=f"Panel: {ADLAR[tur]} düzenlendi",
            geri=f"/duzenleyiciler/{tur}", dugme="Kaydet")
    except (ValueError, KeyError, OSError) as e:
        return A.sayfa(request, "hata.html", {"baslik": "Kaydedilmedi", "mesaj": str(e)}, 400)


def rotalar(girisli):
    return [Route("/duzenleyiciler", girisli()(duzenle)),
            Route("/duzenleyiciler/{tur}", girisli()(duzenle), methods=["GET", "POST"])]
