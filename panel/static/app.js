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
})();
