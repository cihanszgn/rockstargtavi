// Önizleme yalnızca kaydedilmiş metni ve uygulanmış medya seçimini kullanır.
(function () {
  "use strict";
  const bekle = document.getElementById("gorsel-bekle");
  if (bekle) {
    const resimler = [...document.querySelectorAll(".tekrar-son img")];
    const dugme = bekle.closest("form").querySelector("button[type=submit]");
    Promise.all(resimler.map(resim => resim.decode())).then(function () {
      if (!resimler.length) return;
      dugme.disabled = false;
      bekle.textContent = "";
    }).catch(function () {
      bekle.textContent = "Tüm görseller yüklenemedi. Taslağa dönüp yeniden önizle.";
    });
    return;
  }
  const metin = document.getElementById("taslak-kaydet");
  const video = document.getElementById("video-sec");
  const uyari = document.getElementById("taslak-uyari");
  const onizle = document.querySelectorAll("[data-tekrar-onizle] button:not(:disabled)");
  const dosyalar = document.getElementById("dosyalar");

  if (metin.querySelector('input[type="hidden"][name="platformlar"]')) {
    const formlar = [metin, ...document.querySelectorAll("[data-gorsel-form]")];
    const liste = document.getElementById("gorsel-sira");
    const durum = document.getElementById("dosya-durum");

    function sirala() {
      const secim = Array.from(dosyalar.files);
      const adet = Number(dosyalar.dataset.adet);
      const hata = secim.length !== adet ? adet + " JPEG dosyası seç." :
        secim.some(f => f.size > 8 * 1024 * 1024 || !/\.jpe?g$/i.test(f.name)) ?
          "Her dosya en fazla 8 MB ve JPEG biçiminde olmalı." : "";
      dosyalar.setCustomValidity(hata);
      durum.textContent = secim.length ? hata || "Görseller bu sırayla yüklenecek." : "";
      liste.replaceChildren();
      secim.slice(0, adet).forEach(function (dosya, i) {
        const satir = document.createElement("li");
        const ad = document.createElement("span");
        ad.textContent = (i + 1) + ". " + dosya.name;
        satir.append(ad);
        if (!hata && adet > 1) [-1, 1].forEach(function (adim) {
          const dugme = document.createElement("button");
          const hedef = i + adim;
          dugme.type = "button";
          dugme.className = "dugme-ikon";
          dugme.textContent = adim < 0 ? "↑" : "↓";
          dugme.setAttribute("aria-label", dosya.name + (adim < 0 ? " yukarı" : " aşağı"));
          dugme.disabled = hedef < 0 || hedef >= adet;
          dugme.addEventListener("click", function () {
            [secim[i], secim[hedef]] = [secim[hedef], secim[i]];
            const aktar = new DataTransfer();
            secim.forEach(f => aktar.items.add(f));
            dosyalar.files = aktar.files;
            sirala();
            liste.children[hedef].querySelector("button:enabled").focus();
            durum.textContent = dosya.name + " " + (hedef + 1) + ". sıraya taşındı.";
          });
          satir.append(dugme);
        });
        liste.append(satir);
      });
    }

    function koru() {
      const etkin = formlar.find(f => f.hasAttribute("data-kirli"));
      formlar.forEach(function (form) {
        const kilit = Boolean(etkin && form !== etkin);
        form.querySelectorAll("input:not([type=hidden]), textarea, select, button:not([type=button])")
          .forEach(alan => { alan.disabled = kilit; });
        if (dosyalar && form === dosyalar.form) {
          form.querySelector("button[type=submit]").disabled = kilit || !dosyalar.validity.valid;
        }
      });
      onizle.forEach(btn => { btn.disabled = Boolean(etkin); });
      uyari.textContent = !etkin ? "" : etkin === metin ? "Önce açıklamayı kaydet." :
        "Devam etmek için görsel değişikliğini uygula veya vazgeç.";
    }
    if (dosyalar) {
      dosyalar.addEventListener("change", sirala);
      sirala();
    }
    formlar.forEach(form => form.addEventListener("reset", function () {
      setTimeout(function () {
        form.removeAttribute("data-kirli");
        if (dosyalar && form === dosyalar.form) sirala();
        koru();
      }, 0);
    }));
    document.addEventListener("input", koru);
    document.addEventListener("change", koru);
    window.addEventListener("pageshow", koru);
    return;
  }

  function guncelle() {
    const degisti = metin.hasAttribute("data-kirli");
    const secildi = Boolean(video && video.elements.kesit.value);
    const hedef = metin.querySelector('input[name="platformlar"]:checked');
    metin.elements.baslik.required = Boolean(metin.querySelector('input[value="youtube"]:checked'));
    // İki ayrı POST'tan biri diğerindeki kaydedilmemiş alanları silmesin.
    metin.querySelectorAll("input:not([type=hidden]), textarea").forEach(function (alan) {
      alan.disabled = secildi;
    });
    metin.querySelector("button").disabled = secildi || !hedef;
    if (video) {
      video.querySelector("button").disabled = degisti;
      video.elements.kesit.disabled = degisti;
    }
    onizle.forEach(function (btn) { btn.disabled = Boolean(degisti || secildi); });
    uyari.textContent = !hedef ? "En az bir platform seç." :
      degisti ? "Devam etmek için önce taslağı kaydet." :
      secildi ? "Önce seçtiğin videoyu uygula veya seçimi kaldır." : "";
  }

  // app.js aynı olaylarda değişen formları data-kirli ile işaretler.
  document.addEventListener("input", guncelle);
  document.addEventListener("change", guncelle);
  window.addEventListener("pageshow", guncelle);
})();
