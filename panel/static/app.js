// İçerik paneli: tema düğmesi ve süzgeçlerin kendiliğinden uygulanması. JS olmadan da her şey çalışır.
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
})();
