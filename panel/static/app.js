// İçerik paneli: tema düğmesi, süzgeçlerin kendiliğinden uygulanması, geri alınamaz işlemlerde onay. JS olmadan da her şey çalışır.
(function () {
  "use strict";
  var kok = document.documentElement;
  var dugme = document.querySelector("[data-tema-degistir]");
  if (dugme) {
    dugme.hidden = false;
    var yaz = function () {
      var acik = kok.getAttribute("data-tema") === "acik";
      dugme.setAttribute("aria-pressed", acik ? "true" : "false");
      dugme.setAttribute("aria-label", acik ? "Koyu görünüme geç" : "Açık görünüme geç");
    };
    yaz();
    dugme.addEventListener("click", function () {
      var yeni = kok.getAttribute("data-tema") === "acik" ? "koyu" : "acik";
      kok.setAttribute("data-tema", yeni);
      document.cookie = "tema=" + yeni + "; path=/; max-age=31536000; samesite=strict" + (location.protocol === "https:" ? "; secure" : "");
      yaz();
    });
  }
  document.addEventListener("change", function (e) {
    var hedef = e.target;
    if (hedef && hedef.tagName === "SELECT") {
      var form = hedef.closest("form[data-otomatik-gonder]");
      if (form) form.requestSubmit ? form.requestSubmit() : form.submit();
    }
  });
  // data-onay taşıyan form gönderilmeden önce sorulur; JS yoksa sunucudaki önizleme/geri al yine korur.
  document.addEventListener("submit", function (e) {
    var form = e.target;
    var soru = form && form.getAttribute && form.getAttribute("data-onay");
    if (!soru) return;
    if (form.getAttribute("data-gonderiliyor") || !window.confirm(soru)) {
      e.preventDefault();
      return;
    }
    form.setAttribute("data-gonderiliyor", "1");
  });
  // Yazma formu bir kez gönderilsin: çift tıklama iki commit üretmesin.
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (e.defaultPrevented || !form || (form.method || "").toLowerCase() !== "post") return;
    var btn = form.querySelector("button[type=submit]");
    if (btn) setTimeout(function () { btn.disabled = true; btn.setAttribute("aria-busy", "true"); }, 0);
  });
  // Kaydedilmemiş yazı: düzenlenebilir her POST formunda alan ilk değerinden farklıysa form "kirli" sayılır.
  // Kirli sayfa kendiliğinden yenilenmez; sayfadan ayrılırken tarayıcı sorar. Gönderilen form artık kirli değildir.
  var alanDegisti = function (el) {
    if (el.type === "checkbox" || el.type === "radio") return el.checked !== el.defaultChecked;
    if (el.tagName === "SELECT") {
      return Array.prototype.some.call(el.options, function (o) { return o.selected !== o.defaultSelected; }) &&
        !(el.selectedIndex === 0 && !Array.prototype.some.call(el.options, function (o) { return o.defaultSelected; }));
    }
    return el.value !== el.defaultValue;
  };
  var izlenen = function (form) {
    return form && form.tagName === "FORM" && (form.method || "").toLowerCase() === "post" && !form.hasAttribute("data-otomatik-gonder");
  };
  var kirliHesapla = function (form) {
    var kirli = Array.prototype.some.call(form.elements, function (el) {
      return el.name && el.name !== "csrf" && el.type !== "hidden" && el.type !== "submit" && el.type !== "button" && alanDegisti(el);
    });
    if (kirli || form.hasAttribute("data-kurtarildi")) form.setAttribute("data-kirli", "1"); else form.removeAttribute("data-kirli");
  };
  var izle = function (e) { var form = e.target && e.target.form; if (izlenen(form)) kirliHesapla(form); };
  document.addEventListener("input", izle);
  document.addEventListener("change", izle);
  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented || !e.target || !e.target.removeAttribute) return;
    var alanlar = e.target.querySelector("[data-degisen-alanlar]");
    if (alanlar) {
      var adlar = new Set(alanlar.defaultValue.split(",").filter(Boolean));
      Array.prototype.forEach.call(e.target.elements, function (el) {
        if (el.name && el.type !== "hidden" && el.type !== "submit" && alanDegisti(el)) adlar.add(el.name);
      });
      alanlar.name = "degisen";
      alanlar.value = Array.from(adlar).join(",");
    }
    e.target.removeAttribute("data-kirli");
  });
  var kaydedilmemis = function () { return !!document.querySelector("form[data-kirli], form [data-degisti]"); };
  window.addEventListener("beforeunload", function (e) {
    if (document.querySelector("form[data-kirli]")) { e.preventDefault(); e.returnValue = ""; }
  });
  // Komixi: bilgisayarda bekleyen/çalışan işi yokla; bitince sayfayı yenile (iş sonucu sunucuda yazılı).
  var kirliUyari = function () {
    if (document.querySelector("[data-kirli-uyari]")) return;
    var kutu = document.createElement("div");
    kutu.className = "bilgi-kutu uyari-kutu";
    kutu.setAttribute("role", "status");
    kutu.setAttribute("data-kirli-uyari", "1");
    var p = document.createElement("p");
    p.textContent = "Bilgisayardaki iş bitti, ama kaydetmediğin yazı var; silinmesin diye sayfa yenilenmedi. Önce kaydet ya da vazgeç, sonra yenile.";
    var btn = document.createElement("button");
    btn.type = "button"; btn.className = "dugme ikincil"; btn.textContent = "Sayfayı yenile";
    btn.addEventListener("click", function () {
      if (!document.querySelector("form[data-kirli]") || window.confirm("Kaydetmediğin yazı silinecek. Yine de yenilensin mi?")) {
        document.querySelectorAll("form[data-kirli]").forEach(function (f) { f.removeAttribute("data-kirli"); });
        location.reload();
      }
    });
    var ic = document.createElement("div");
    ic.appendChild(p); ic.appendChild(btn);
    kutu.appendChild(ic);
    var yer = document.getElementById("icerik") || document.body;
    yer.insertBefore(kutu, yer.firstChild);
  };
  window.panelIsBitti = function () {
    if (kaydedilmemis()) kirliUyari();
    else location.reload();
  };
  var bekleyen = document.querySelectorAll("[data-is], [data-taslak-satir]");
  if (bekleyen.length && window.fetch) {
    var hataSayisi = 0;
    var durumEski = document.createElement("p");
    durumEski.hidden = true; durumEski.setAttribute("role", "status");
    durumEski.setAttribute("data-durum-eski", "1");
    durumEski.textContent = "Durum güncellenemiyor. Son görülen bilgi eski olabilir; bağlantı yeniden deneniyor.";
    document.getElementById("icerik").prepend(durumEski);
    var yokla = function () {
      fetch(location.href, { credentials: "same-origin", cache: "no-store" })
        .then(function (r) { if (!r.ok || r.redirected) throw new Error("durum"); return r.text(); })
        .then(function (html) {
          var yeni = new DOMParser().parseFromString(html, "text/html");
          if (!yeni.querySelector("[data-pc-durum]")) throw new Error("oturum");
          hataSayisi = 0; durumEski.hidden = true;
          var bitti = false;
          document.querySelectorAll("[data-pc-durum], [data-is], [data-taslak-satir]").forEach(function (el) {
            if (el.querySelector("form[data-kirli]")) return;
            var sec = el.hasAttribute("data-pc-durum") ? "[data-pc-durum]" :
              el.hasAttribute("data-is-bildirim") ? '[data-is-bildirim="' + el.dataset.is + '"]' :
              el.hasAttribute("data-is") ? '[data-is-satir="' + el.dataset.is + '"]' : '[data-taslak-satir="' + el.dataset.taslakSatir + '"]';
            var es = yeni.querySelector(sec);
            // Biten satır artık izleme işareti taşımaz: aynı taslak/işin bağlantısıyla bul.
            if (!es && el.hasAttribute("data-taslak-satir")) {
              var bag = yeni.querySelector('a[href="/kesit/' + el.dataset.taslakSatir + '"]');
              if (bag) es = bag.closest("li");
            }
            if (el.hasAttribute("data-is") && (!es || !es.hasAttribute("data-is"))) bitti = true;
            if (es) el.replaceWith(es);
            else if (el.hasAttribute("data-is-bildirim")) el.remove();
          });
          if (bitti) {
            var onizleme = document.querySelector("[data-is-onizleme]");
            var guncel = yeni.querySelector("[data-is-onizleme]");
            if (onizleme && guncel && !onizleme.querySelector("form[data-kirli]")) onizleme.replaceWith(guncel);
            window.panelIsBitti();
          }
          setTimeout(yokla, 8000);
        }).catch(function () {
          hataSayisi += 1; durumEski.hidden = hataSayisi < 2;
          setTimeout(yokla, 15000);
        });
    };
    setTimeout(yokla, 3000);
  }
  // Stil düzenleme: değer değişince (bekleyerek) bilgisayardan tek önizleme karesi iste.
  var canli = document.querySelector("form[data-canli-onizleme]");
  if (canli && window.fetch) {
    var kimlik = canli.getAttribute("data-canli-onizleme");
    var durumYazi = canli.querySelector("[data-canli-durum]");
    var kareYeri = document.querySelector("[data-kare='" + kimlik + "']");
    var csrf = (canli.querySelector("input[name=csrf]") || {}).value || "";
    var zamanlayici = null, istekNo = 0;
    var yazDurum = function (m) { if (durumYazi) durumYazi.textContent = m; };
    var kareGoster = function (png) {
      if (!kareYeri) return;
      var img = document.createElement("img");
      img.className = "stil-kare"; img.width = 270; img.height = 480;
      img.alt = "Kaydedilmemiş stil önizlemesi"; img.src = "/komixi/medya/" + png;
      img.setAttribute("data-kare", kimlik);
      kareYeri.replaceWith(img); kareYeri = img;
    };
    var bekle = function (isKimlik, no, deneme) {
      if (no !== istekNo) return;
      fetch("/api/komixi/is/" + encodeURIComponent(isKimlik), { credentials: "same-origin", cache: "no-store" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (s) {
          if (no !== istekNo || !s) return;
          if (s.durum === "tamam" && s.sonuc && s.sonuc.png) { kareGoster(s.sonuc.png); yazDurum("Önizleme güncel. Beğendiysen Kaydet'e bas."); }
          else if (s.durum === "hata") yazDurum("Kare üretilemedi: " + (s.hata || "bilinmeyen hata"));
          else if (deneme < 60) setTimeout(function () { bekle(isKimlik, no, deneme + 1); }, 2000);
          else yazDurum("Bilgisayar yanıt vermedi; kare sırada bekliyor.");
        }).catch(function () { yazDurum("Bağlantı kesildi; sayfayı yenileyip yeniden dene."); });
    };
    var iste = function () {
      if (!canli.checkValidity()) { yazDurum("Önce kırmızı alanları düzelt."); return; }
      var veri = { kimlik: kimlik };
      new FormData(canli).forEach(function (v, k) { if (k !== "csrf" && k !== "islem") veri[k] = String(v); });
      var no = ++istekNo;
      yazDurum("Önizleme isteniyor…");
      fetch("/api/komixi/kare", { method: "POST", credentials: "same-origin", headers: { "content-type": "application/json", "x-csrf-token": csrf }, body: JSON.stringify(veri) })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (c) {
          if (no !== istekNo) return;
          if (!c.ok || c.j.durum !== "tamam") { yazDurum(c.j.mesaj || "Önizleme istenemedi."); return; }
          var s = c.j.is;
          if (s.durum === "tamam" && s.sonuc && s.sonuc.png) { kareGoster(s.sonuc.png); yazDurum("Önizleme güncel. Beğendiysen Kaydet'e bas."); return; }
          yazDurum(c.j.pc_acik ? "Bilgisayar kareyi çiziyor…" : "Bilgisayar kapalı: kare, bilgisayar açılınca çizilir.");
          if (c.j.pc_acik) bekle(s.id, no, 0);
        }).catch(function () { yazDurum("Bağlantı kesildi; sayfayı yenileyip yeniden dene."); });
    };
    var degisti = function (e) {
      if (e.target && e.target.name) e.target.setAttribute("data-degisti", "1");
      clearTimeout(zamanlayici); zamanlayici = setTimeout(iste, 700);
    };
    canli.addEventListener("input", degisti);
    canli.addEventListener("change", degisti);
  }

  // JS kapalıyken tek satırlık özgün alan gönderilmeye devam eder.
  document.querySelectorAll("input[data-altyazi]").forEach(function (girdi) {
    var alan = document.createElement("textarea");
    alan.name = girdi.name;
    alan.defaultValue = girdi.value;
    alan.maxLength = girdi.maxLength;
    alan.disabled = girdi.disabled;
    alan.autocomplete = "off";
    alan.rows = 1;
    girdi.replaceWith(alan);
    function boyutlandir() {
      if (!alan.clientWidth) return;
      alan.style.height = "auto";
      alan.style.height = (alan.scrollHeight + alan.offsetHeight - alan.clientHeight) + "px";
    }
    alan.addEventListener("beforeinput", function (e) {
      if (e.inputType === "insertLineBreak" || e.inputType === "insertParagraph") e.preventDefault();
    });
    alan.addEventListener("input", function () {
      if (/[\r\n]/.test(alan.value)) alan.value = alan.value.replace(/[\r\n]+/g, " ");
      boyutlandir();
    });
    alan.closest("details").addEventListener("toggle", boyutlandir);
    window.addEventListener("resize", boyutlandir);
    boyutlandir();
  });

  // Sunucu Türkiye saatini gönderir. Takvim hesabında cihazın saat dilimini kullanma.
  var zaman = document.querySelector(".zamanla-formu #zaman");
  if (zaman) {
    var ozet = zaman.form.querySelector(".zaman-ozet");
    var tarih = new Date(zaman.min.slice(0, 10) + "T00:00:00Z");
    var bicim = new Intl.DateTimeFormat("tr-TR", {
      timeZone: "UTC", day: "numeric", month: "long", year: "numeric", weekday: "long"
    });
    function secim(ad, adet, ekle) {
      var liste = document.createElement("select");
      liste.required = true;
      liste.setAttribute("aria-label", ad);
      liste.add(new Option(ad, ""));
      for (var i = 0; i < adet; i++) {
        var sayi = String(i).padStart(2, "0");
        liste.add(ekle ? ekle() : new Option(sayi, sayi));
      }
      zaman.before(liste);
      liste.addEventListener("change", goster);
      return liste;
    }
    var gun = secim("Gün", 7, function () {
      var secenek = new Option(bicim.format(tarih), tarih.toISOString().slice(0, 10));
      tarih.setUTCDate(tarih.getUTCDate() + 1);
      return secenek;
    });
    var saat = secim("Saat", 24);
    var dakika = secim("Dakika", 60);
    zaman.type = "hidden";
    zaman.removeAttribute("id");
    gun.id = "zaman";
    function goster() {
      var hazir = gun.value && saat.value && dakika.value;
      var vakit = saat.value + ":" + dakika.value;
      zaman.value = hazir ? gun.value + "T" + vakit : "";
      if (ozet) ozet.textContent = hazir ? gun.selectedOptions[0].text + ", Türkiye saatiyle " + vakit + " sonrası." : "";
    }
    goster();
  }

  document.querySelectorAll("img.kapak").forEach(function (resim) {
    function yedek() {
      if (resim.getAttribute("src") !== "/static/kapak-yok.svg") resim.src = "/static/kapak-yok.svg";
    }
    resim.addEventListener("error", yedek, {once: true});
    if (resim.complete && !resim.naturalWidth) yedek();
  });
})();
