"""Yalnızca sentetik verilerle, ağ ve gerçek oturum olmadan tekrar paylaşım."""
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from panel.app import sablon

STATIK = Path(__file__).resolve().parents[1] / "panel" / "static"
KOK = "https://panel.invalid"
HESAP = "ctrl_agame_youtube"
TASLAK = "/tekrar/" + "a" * 32
ACIKLAMA = "Yeni  açıklama 🎮 <oyun>\n\n#yeni  #haber"


def render(sablon_adi, **baglam):
    return sablon.get_template(sablon_adi).render(
        istek={"state": {"csrf": "deneme"}, "cookies": {}},
        aktif="yayinda", yazma_acik=True, **baglam)


def tam_sayfa(page, dosya):
    page.evaluate("document.fonts.ready")
    page.evaluate("window.scrollTo({top: 0, left: 0, behavior: 'instant'})")
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    assert page.evaluate("window.scrollY") == 0
    page.screenshot(path=dosya, full_page=True)
    for kutu in page.locator("details.ek-alanlar:not([open])").all():
        ust, alt = kutu.evaluate("""d => {
            const dis = d.getBoundingClientRect(), ic = d.querySelector('summary').getBoundingClientRect();
            return [ic.top - dis.top, dis.bottom - ic.bottom];
        }""")
        assert abs(ust - alt) <= 1, (dosya.name, ust, alt)


def liste():
    return render("yayinda.html", hesap=HESAP, hesaplar=[(HESAP, "YouTube")],
                  kanal_ayarli=True, toplam=2, sayfa_sayisi=1, satirlar=[
                      dict(kimlik="AbCdEfGhIjK", baslik="İlk video", gorunurluk="public",
                           duzenlenebilir=True, tekrar_acik=True),
                      dict(kimlik="ZyXwVuTsRqP", baslik="Gizli video", gorunurluk="private",
                           duzenlenebilir=False, tekrar_acik=False)])


def test_listede_yalniz_uygun_gonderide_ayri_taslak():
    html = liste()
    assert html.count('action="/yayinda/tekrar"') == 1
    assert 'name="kimlik" value="AbCdEfGhIjK"' in html
    assert '/yayinda/duzenle?kimlik=AbCdEfGhIjK' in html
    assert "· gizli" not in html
    assert "Gizli gönderiler için işlem yapılamaz." in html


def taslak(medya=False, baslik="İlk video", hedefler=("youtube",), islemler=(), kanal="ctrl-agame", kaynak_kapali=False):
    t = dict(id="a"*32, kaynak=dict(hesap=HESAP, kimlik="AbCdEfGhIjK", baslik="İlk video"),
             metin=dict(baslik=baslik, aciklama=ACIKLAMA, etiketler=["#oyun", "#güncel"]),
             hedef=dict(kanal=kanal, platformlar=hedefler),
             medya=dict(sha256="b"*64, sure=24, genislik=360, yukseklik=640) if medya else None)
    return render("tekrar_taslak.html", t=t, rev="2" if medya else "1", medya_degisti=medya,
                  medya_url=TASLAK + "/medya?v=2" if medya else "", kaynak_yok=not medya,
                  platformlar=["youtube", "instagram"] if kanal == "ctrl-agame" else ["youtube"],
                  hazir_kesitler=[dict(id="c"*32, baslik="Yeni kesit " + "ş"*85)], islemler=islemler,
                  kaynak_kapali=kaynak_kapali)


def test_kaynak_kapaninca_yalniz_iptal_makbuzu_gosterilir():
    i = dict(platform="instagram",ad="Instagram",durum="bekliyor",mesaj="Sırada.",komut="e"*32,kisa="eeeeeeee",
             iptal_edilebilir=True,iptal_adresi=TASLAK+"/iptal")
    html = taslak(kaynak_kapali=True,islemler=[i])
    assert TASLAK+"/iptal" in html and "görünürlüğü doğrulanamadı" in html
    for hidden in ("İlk video",ACIKLAMA,TASLAK+"/kaydet",TASLAK+"/degistir",TASLAK+"/paylas","/static/tekrar.js"):
        assert hidden not in html


def test_medya_yoksa_yenisi_istenir_ama_yayinlanamaz():
    html = taslak()
    assert 'href="/kesit"' in html and 'name="kesit"' in html
    assert TASLAK + '/degistir' in html and TASLAK + '/kaydet' in html
    assert TASLAK + '/paylas' not in html and TASLAK + '/onay' not in html


def test_yalniz_secili_ve_beklemeyen_hedef_onizlenir():
    html = taslak(True, hedefler=["youtube", "instagram"],
                  islemler=[dict(platform="youtube", ad="YouTube", durum="belirsiz", mesaj="Hesabı kontrol et.")])
    assert 'src="' + TASLAK + '/medya?v=2"' in html
    assert 'name="platform" value="instagram"' in html
    assert 'name="platform" value="youtube"' not in html
    assert "Hesabı kontrol et." in html and TASLAK + "/onay" not in html
    komixi = taslak(True, kanal="komixi")
    assert 'name="platform" value="youtube"' in komixi
    assert 'value="instagram"' not in komixi and 'name="gizlilik"' not in komixi


def onizleme(satirlar=None, **ek):
    return render("onizleme.html", baslik="Yeniden paylaşımı onayla", geri=TASLAK, ek={},
                  satirlar=satirlar or [dict(ad="Başlık", eski="", yeni="Yeni başlık")],
                  dugme="Herkese açık paylaş", jeton="deneme", **ek)


def test_son_onay_yalniz_taslagin_kendi_adresine():
    assert 'action="/onay"' in onizleme()
    html = onizleme(onay_adresi=TASLAK + "/onay", medya_url=TASLAK + "/medya?v=2")
    assert 'action="' + TASLAK + '/onay"' in html and 'action="/onay"' not in html
    assert 'src="' + TASLAK + '/medya?v=2"' in html


@pytest.fixture(scope="module")
def ornek_video(tmp_path_factory):
    import shutil
    import subprocess

    if not shutil.which("ffmpeg"):
        pytest.skip("Tarayıcı sınaması için ffmpeg gerekli")
    video = tmp_path_factory.mktemp("ornek") / "yeni.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=teal:s=180x320:d=1",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video)],
                   check=True, timeout=20)
    return video.read_bytes()


@pytest.mark.parametrize("en", [375, 768, 1440])
def test_tarayici_tekrar_akisi(en, ornek_video, tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    hatalar, gonderiler = [], []
    bekleyen = dict(platform="instagram", ad="Instagram", durum="bekliyor", mesaj="Sırada.",
                    metin=dict(baslik="", aciklama=ACIKLAMA, etiketler=[]), sha256="f"*64,
                    komut="e"*32, kisa="eeeeeeee", hesap="1234567890", iptal_edilebilir=True,
                    iptal_adresi=TASLAK + "/iptal")
    iptal = dict(bekleyen, durum="iptal_istendi", mesaj="İptal istendi. Sonuç bekleniyor.",
                 bekleme_nedeni="İptal istendi. Sonuç bekleniyor.",
                 iptal_edilebilir=False, iptal_yeniden=True)
    red = dict(bekleyen, iptal_yeniden=True)
    kesinti = dict(iptal, iptal_edilebilir=True)
    sayfalar = {
        TASLAK: taslak(True, "", ["instagram"], [dict(
            bekleyen, mesaj="Paylaşım sırada bekliyor.",
            bekleme_nedeni="19.12.2026 23:55’te sıraya alındı.",
            son_zaman="20.12.2026 00:10 (Türkiye saati)")]),
        TASLAK + "/iptal": taslak(True, "", ["instagram"], [red]),
        "/yayinda": liste(),
        "/yayinda/tekrar": taslak(),
        TASLAK + "/degistir": taslak(True),
        TASLAK + "/kaydet": taslak(True, "Yeni başlık", ["youtube", "instagram"]),
        TASLAK + "/paylas": onizleme(onay_adresi=TASLAK + "/onay", medya_url=TASLAK + "/medya?v=2",
                                     medya_degisti=True, satirlar=[
                                         dict(ad="Instagram açıklaması", yeni=ACIKLAMA),
                                         dict(ad="Hedef", yeni="Instagram · Örnek hesap · Herkese açık"),
                                         dict(ad="Video", yeni="180 × 320")]),
    }

    def yanit(route):
        req = route.request
        yol = urlsplit(req.url).path
        if not req.url.startswith(KOK + "/"):
            hatalar.append("Dış istek")
            return route.abort()
        if req.method == "POST":
            gonderiler.append((yol, parse_qs(req.post_data, keep_blank_values=True)))
        if yol in sayfalar:
            return route.fulfill(content_type="text/html; charset=utf-8", body=sayfalar[yol])
        if yol in {"/static/" + ad for ad in ("app.css", "app.js", "tekrar.js", "simge.svg", "archivo.woff2")}:
            return route.fulfill(path=STATIK / Path(yol).name)
        if req.url == KOK + TASLAK + "/medya?v=2":
            return route.fulfill(content_type="video/mp4", body=ornek_video)
        hatalar.append(yol)
        route.abort()

    with pw.sync_playwright() as p:
        # Headless Windows'ta paralel sınamalarda donanım yüzeyi kesilebiliyor.
        browser = p.chromium.launch(args=["--disable-gpu"])
        try:
            page = browser.new_page(viewport={"width": en, "height": 850}, locale="tr-TR",
                                    service_workers="block")
            page.route("**/*", yanit)
            page.on("pageerror", lambda e: hatalar.append(str(e)))
            page.on("requestfailed", lambda r: hatalar.append(r.failure))
            page.on("console", lambda m: hatalar.append(m.text) if m.type in ("warning", "error") else None)
            page.set_default_timeout(15000)

            def kontrol(ad):
                tam_sayfa(page, tmp_path / (ad + ".png"))
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), ad
                assert page.get_by_role("heading", level=1).count() == 1
                assert not hatalar, hatalar

            def bas(ad, yol):
                with page.expect_navigation(url=KOK + yol):
                    page.get_by_role("button", name=ad).click()

            page.goto(KOK + "/yayinda")
            kontrol("liste")
            assert page.locator("#l-baslik").inner_text() == "Gönderiler · 2"
            bas("Tekrar paylaş", "/yayinda/tekrar")
            kontrol("eksik")
            assert gonderiler[-1][1]["hesap"] == [HESAP]
            assert page.get_by_role("link", name="Yeni video yükle").get_attribute("href") == "/kesit"
            page.get_by_role("button", name="Bu videoyu kullan").click()
            assert len(gonderiler) == 1
            page.get_by_label("Hazır video").select_option("c" * 32)
            assert page.get_by_role("button", name="Taslağı kaydet").is_disabled()
            assert page.get_by_label("Başlık", exact=True).is_disabled()
            bas("Bu videoyu kullan", TASLAK + "/degistir")
            page.wait_for_function("document.querySelector('video').videoHeight === 320")
            kontrol("video")
            assert page.get_by_text("Kaynak video yerine", exact=False).is_visible()
            assert gonderiler[-1][1]["kesit"] == ["c" * 32]
            page.get_by_label("Başlık", exact=True).fill("Yeni başlık")
            yt = page.get_by_role("button", name="YouTube için önizle")
            assert yt.is_disabled()
            assert page.get_by_label("Hazır video").is_disabled()
            page.get_by_role("checkbox", name="Instagram").press("Space")
            youtube = page.get_by_role("checkbox", name="YouTube")
            youtube.uncheck()
            assert page.get_by_label("Başlık", exact=True).is_hidden()
            assert page.get_by_label("Etiketler", exact=True).is_hidden()
            assert not page.get_by_label("Başlık", exact=True).evaluate("el => el.required")
            assert page.get_by_text("Instagram’da yalnızca açıklama", exact=False).is_visible()
            youtube.check()
            assert page.get_by_label("Başlık", exact=True).evaluate("el => el.required")
            assert page.get_by_label("Etiketler", exact=True).input_value() == "#oyun\n#güncel"
            assert page.get_by_label("Açıklama").input_value() == ACIKLAMA
            bas("Taslağı kaydet", TASLAK + "/kaydet")
            assert gonderiler[-1][1]["platformlar"] == ["youtube", "instagram"]
            assert gonderiler[-1][1]["baslik"] == ["Yeni başlık"]
            assert gonderiler[-1][1]["etiketler"] == ["#oyun\r\n#güncel"]
            assert gonderiler[-1][1]["aciklama"] == [ACIKLAMA.replace("\n", "\r\n")]
            assert yt.is_enabled()
            bas("Instagram için önizle", TASLAK + "/paylas")
            page.wait_for_function("document.querySelector('video').videoHeight === 320")
            kontrol("onay")
            assert page.locator(".fark-tablo .yeni").all_inner_texts() == [
                ACIKLAMA, "Instagram · Örnek hesap · Herkese açık", "180 × 320"]
            assert page.get_by_text("Yeni başlık").count() == page.get_by_text("#güncel").count() == 0
            assert page.get_by_text("Kaynak video yerine", exact=False).is_visible()
            assert gonderiler[-1][1]["platform"] == ["instagram"]
            assert len(gonderiler) == 4
            assert page.get_by_role("button", name="Herkese açık paylaş").is_enabled()
            assert page.get_by_role("link", name="Vazgeç").get_attribute("href") == TASLAK
            page.get_by_role("link", name="Vazgeç").click()
            kontrol("bekleyen")
            assert page.get_by_text("19.12.2026 23:55’te sıraya alındı.").is_visible()
            assert page.get_by_text("Son geçerlilik · 20.12.2026 00:10 (Türkiye saati)").is_visible()
            assert page.get_by_label("Başlık", exact=True).is_hidden()
            assert page.get_by_role("button", name="Instagram için önizle").count() == 0
            dugme = page.get_by_role("button", name="Instagram paylaşımını iptal et")
            assert dugme.count() == 1
            assert page.get_by_text("Onaylanan içerik").count() == 1
            assert page.get_by_text("eeeeeeee", exact=False).is_hidden()
            assert page.locator("details.ek-alanlar summary").evaluate(
                "s => getComputedStyle(s, '::before').content !== 'none'")
            page.get_by_text("Onaylanan içerik").click()
            assert page.locator("details .tekrar-metin").inner_text() == ACIKLAMA
            kontrol("icerik")
            assert page.get_by_text("eeeeeeee", exact=False).is_visible()
            assert page.get_by_text("İşlem no · eeeeeeee").is_visible()
            assert "1234567890" not in page.locator("body").inner_text()
            assert "f"*12 not in page.locator("body").inner_text()
            page.once("dialog", lambda d: d.accept())
            with page.expect_navigation(url=KOK + TASLAK + "/iptal"):
                dugme.evaluate("b => {b.click(); b.click()}")
            assert gonderiler[4:] == [(TASLAK + "/iptal", {"csrf": ["deneme"], "komut": ["e"*32]})]
            yeniden = page.get_by_role("button", name="İptal isteğini yeniden ilet")
            for ad, neden, sonraki in [
                ("red", "İptal isteği iletilemedi.", kesinti),
                ("kesinti", "İptal isteğinin ulaştığı doğrulanamadı.", iptal),
            ]:
                assert page.get_by_text(neden, exact=False).is_visible()
                assert page.get_by_text("İptal istendi.", exact=False).count() == 0
                assert page.locator("[data-tekrar-onizle], .onay-formu").count() == 0
                assert page.get_by_text("Onay verdiğinde gönderi", exact=False).count() == 0
                assert dugme.count() == 0 and yeniden.count() == 1
                yardim = yeniden.get_attribute("aria-describedby")
                assert "aynı işlem numarasıyla" in page.locator("#" + yardim).inner_text()
                kontrol(ad)
                page.locator("#hedef-baslik").locator("..").screenshot(path=tmp_path / (ad + "-durum.png"))
                sayfalar[TASLAK + "/iptal"] = taslak(True, "", ["instagram"], [sonraki])
                once = len(gonderiler)
                sorular = []
                def yanitla(d):
                    sorular.append(d.message)
                    d.accept()
                page.once("dialog", yanitla)
                with page.expect_navigation(url=KOK + TASLAK + "/iptal"):
                    yeniden.evaluate("b => {b.click(); b.click()}")
                assert sorular == ["Instagram paylaşımı (eeeeeeee) için aynı iptal isteği yeniden iletilsin mi?"]
                assert gonderiler[once:] == [gonderiler[4]]
            kontrol("iptal")
            assert dugme.count() == yeniden.count() == 0
            assert page.get_by_role("button", name="Instagram için önizle").count() == 0
            assert page.get_by_text("İptal istendi.", exact=False).is_visible()
            sayfalar[TASLAK + "/kaydet"] = taslak(True, "", ["instagram"], [iptal])
            bas("Taslağı kaydet", TASLAK + "/kaydet")
            assert gonderiler[-1][1]["platformlar"] == ["instagram"]
            assert gonderiler[-1][1]["baslik"] == [""]
            assert gonderiler[-1][1]["etiketler"] == ["#oyun\r\n#güncel"]
            assert page.get_by_role("button", name="Instagram için önizle").count() == 0
        finally:
            browser.close()


def gorsel_sayfasi(adet=2, *, bos=False, duzenli=False, tarihsel=False, acik=True, onay=False):
    gorseller = []
    for i in range(0 if bos else adet):
        degisti = duzenli and i == 0
        url = TASLAK + "/gorsel/" + str(i)
        gorseller.append(dict(sira=i, ad=f"Görsel {i+1}", genislik=640, yukseklik=640,
                              orijinal_url=url, duzenlendi=degisti, duzenlenmis_url=url+"-yazi" if degisti else "",
                              medya_url=url+"-yazi" if degisti else url,
                              ayar=dict(metin="Çığ", font="test", boyut=44, konum="ust", renk="#FFFFFF") if degisti else {}))
    ortak = dict(gorseller=gorseller, gorsel_ozellik_acik=acik, gorsel_adet=adet,
                 gorsel_tarihsel=tarihsel, medya_degisti=not bos and not tarihsel,
                 gorsel_aciklama="Arşiv kopyası, aslı doğrulanamadı." if tarihsel else "",
                 hesap_adi="Örnek hesap · Instagram")
    if onay:
        return onizleme(onay_adresi=TASLAK + "/onay", satirlar=[
            dict(ad="Instagram açıklaması", yeni=ACIKLAMA),
            dict(ad="Hedef", yeni="Instagram · Örnek hesap · Herkese açık")], **ortak)
    t = dict(id="a"*32, medya_turu="gorsel", kaynak=dict(hesap="ctrl_agame_instagram"),
             metin=dict(aciklama=ACIKLAMA), hedef=dict(kanal="ctrl-agame", platformlar=["instagram"]),
             hata="Kaynak albümün bir görseli eksik." if bos else "")
    return render("tekrar_taslak.html", t=t, rev="abc", kaynak_yok=bos, platformlar=["instagram"],
                  gorsel_yukleme_adresi=TASLAK + "/gorsel/yukle",
                  gorsel_duzenleme_adresi=TASLAK + "/gorsel/duzenle",
                  yazi_tipleri=[dict(kimlik="test", ad="Deneme")], islemler=[], **ortak)


def test_gorsel_eksik_kapali_ve_arsiv():
    bos = gorsel_sayfasi(bos=True)
    assert "Kaynak albümün bir görseli eksik." in bos and 'name="dosyalar"' in bos
    assert TASLAK + "/paylas" not in bos and "Yeni video yükle" not in bos and 'value="youtube"' not in bos
    tek = gorsel_sayfasi(1, tarihsel=True)
    assert "Arşiv kopyası, aslı doğrulanamadı." in tek and "/paylas" in tek
    assert TASLAK + "/onay" not in gorsel_sayfasi(bos=True, onay=True)
    for onay in (True, False):
        kapali = gorsel_sayfasi(acik=False, onay=onay)
        assert TASLAK + "/onay" not in kapali and TASLAK + "/paylas" not in kapali
        assert "Görsel paylaşımı kapalı" in kapali


@pytest.mark.parametrize("en", [375, 1440])
def test_album_tarayici(en, tmp_path):
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageFont
    pw = pytest.importorskip("playwright.sync_api")
    resimler, post, hatalar = {}, [], []
    for ad, renk in [("0", "teal"), ("1", "coral"), ("0-yazi", "teal")]:
        veri = BytesIO()
        resim = Image.new("RGB", (640, 640), renk)
        if ad == "0-yazi":
            font = ImageFont.truetype(STATIK.parents[1] / "tools/yazi/Archivo-Regular.ttf", 44)
            ImageDraw.Draw(resim).text((320, 40), "Çığ", fill="white", anchor="mt", font=font)
        resim.save(veri, "JPEG")
        resimler[TASLAK + "/gorsel/" + ad] = veri.getvalue()
    sayfalar = {TASLAK: gorsel_sayfasi(bos=True),
                TASLAK+"/gorsel/yukle": gorsel_sayfasi(),
                TASLAK+"/gorsel/duzenle": gorsel_sayfasi(duzenli=True),
                TASLAK+"/paylas": gorsel_sayfasi(duzenli=True, onay=True)}

    def yanit(route):
        req = route.request
        yol = urlsplit(req.url).path
        if req.url.startswith(KOK + "/"):
            if req.method == "POST":
                post.append((yol, req.post_data_buffer))
            if yol in sayfalar:
                return route.fulfill(content_type="text/html; charset=utf-8", body=sayfalar[yol])
            if yol in resimler:
                return route.fulfill(content_type="image/jpeg", body=resimler[yol])
            if yol in {"/static/"+a for a in ("app.css", "app.js", "tekrar.js", "simge.svg", "archivo.woff2")}:
                return route.fulfill(path=STATIK / Path(yol).name)
        hatalar.append(req.url)
        route.abort()

    with pw.sync_playwright() as p:
        tarayici = p.chromium.launch(args=["--disable-gpu"])
        try:
            page = tarayici.new_page(viewport={"width": en, "height": 850}, locale="tr-TR", service_workers="block")
            page.route("**/*", yanit)
            page.on("pageerror", lambda e: hatalar.append(str(e)))
            page.on("requestfailed", lambda r: hatalar.append(r.failure))
            page.on("console", lambda m: hatalar.append(m.text) if m.type in ("warning", "error") else None)
            page.set_default_timeout(7000)

            def kontrol(ad):
                tam_sayfa(page, tmp_path / (ad + ".png"))
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), ad
                assert page.evaluate("Array.from(document.images).every(i => i.naturalWidth === 640)")
                assert not hatalar, hatalar

            def bas(ad, yol):
                with page.expect_navigation(url=KOK + TASLAK + yol):
                    page.get_by_role("button", name=ad).click()

            page.goto(KOK + TASLAK)
            kontrol("eksik")
            secim = page.locator("#dosyalar")
            aciklama = page.get_by_label("Açıklama", exact=True)
            dosyalar = [dict(name=ad+".jpg", mimeType="image/jpeg", buffer=resimler[TASLAK+"/gorsel/"+str(1-i)])
                        for i, ad in enumerate(["son", "ilk"])]
            secim.set_input_files(dosyalar[:1])
            assert page.get_by_role("button", name="Seçimi taslağa yükle", exact=True).is_disabled()
            secim.set_input_files(dosyalar)
            assert aciklama.is_disabled()
            page.get_by_role("button", name="ilk.jpg yukarı").click()
            assert secim.evaluate("el => Array.from(el.files, f => f.name)") == ["ilk.jpg", "son.jpg"]
            kontrol("sira")
            bas("Seçimi taslağa yükle", "/gorsel/yukle")
            assert post[0][1].index(b"ilk.jpg") < post[0][1].index(b"son.jpg")
            assert b'name="csrf"' in post[0][1] and b'name="rev"' in post[0][1]
            onizle = page.get_by_role("button", name="Instagram için önizle")
            aciklama.fill("Kaydedilmedi")
            assert onizle.is_disabled() and secim.is_disabled()
            aciklama.fill(ACIKLAMA)
            assert onizle.is_enabled()
            page.get_by_text("1. görselin yazısını düzenle").click()
            form = page.locator("form[data-gorsel-form]").first
            form.get_by_label("Görsel üzerindeki yazı").fill("Çığ")
            assert aciklama.is_disabled() and onizle.is_disabled() and secim.is_disabled()
            form.get_by_label("Konum").select_option("ust")
            form.get_by_label("Boyut").fill("44")
            kontrol("yazi")
            with page.expect_navigation(url=KOK + TASLAK + "/gorsel/duzenle"):
                form.get_by_role("button", name="Taslağa uygula").click()
            alan = parse_qs(post[-1][1].decode())
            assert alan == {k:[v] for k,v in dict(csrf="deneme", rev="abc", sira="0", metin="Çığ",
                                                   font="test", boyut="44", renk="#FFFFFF", konum="ust").items()}
            assert page.locator("figure img").count() == 3
            assert form.get_by_label("Görsel üzerindeki yazı").input_value() == "Çığ"
            kontrol("karsilastir")
            bas("Instagram için önizle", "/paylas")
            page.wait_for_function("!document.querySelector('.onay-formu button').disabled")
            kontrol("onay")
            assert len(post) == 3 and parse_qs(post[-1][1].decode())["platform"] == ["instagram"]
            assert page.locator("figure img").evaluate_all("els=>els.map(e=>e.getAttribute('src'))") == [
                TASLAK+"/gorsel/0-yazi", TASLAK+"/gorsel/1"]
            assert page.locator(".fark-tablo .yeni").first.inner_text() == ACIKLAMA
            assert page.locator("form.onay-formu").get_attribute("action") == TASLAK+"/onay"
            assert page.get_by_role("button", name="Herkese açık paylaş").is_enabled()
            resimler[TASLAK+"/gorsel/1"] = b"bozuk"
            page.goto(KOK + TASLAK + "/paylas")
            assert page.get_by_role("button", name="Herkese açık paylaş").is_disabled()
            page.get_by_text("Tüm görseller yüklenemedi.", exact=False).wait_for()
            assert len(post) == 3 and not hatalar
        finally:
            tarayici.close()
