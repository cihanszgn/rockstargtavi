/* Video yükleme (Faz D): 5 MB parçalar, her parçanın SHA-256'sı, kopunca yeniden dener,
   sayfa yenilenince aynı dosya seçilirse sunucu alınan parçaları söyler ve kaldığı yerden sürer. */
(function () {
  "use strict";
  var form = document.getElementById("kesit-yukle");
  var izle = document.querySelector("[data-kesit-izle]");

  if (izle) {               // taslak hazırlanırken durum yoklaması
    var kimlik = izle.getAttribute("data-kesit-izle");
    var yokla = function () {
      fetch("/api/kesit/" + kimlik, { credentials: "same-origin", headers: { accept: "application/json" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (v) {
          if (v && v.durum !== "isleniyor") { location.reload(); return; }
          setTimeout(yokla, 8000);
        })
        .catch(function () { setTimeout(yokla, 15000); });
    };
    setTimeout(yokla, 8000);
  }
  if (!form || !window.crypto || !crypto.subtle) {
    if (form) form.querySelector("[data-mesaj]").textContent = "Bu tarayıcı güvenli yüklemeyi desteklemiyor; güncel Chrome ya da Safari kullan.";
    return;
  }
  var csrf = form.getAttribute("data-csrf");
  var cubuk = form.querySelector("[data-ilerleme]");
  var mesaj = form.querySelector("[data-mesaj]");
  var kutu = form.querySelector("[data-durum]");
  var dugme = form.querySelector("button[type=submit]");
  var platformlar = form.querySelector("[data-platformlar]");
  var PARCA = 5 * 1024 * 1024;

  function yaz(m) { kutu.hidden = false; mesaj.textContent = m; }
  function hex(b) { return Array.prototype.map.call(new Uint8Array(b), function (x) { return ("0" + x.toString(16)).slice(-2); }).join(""); }
  function bekle(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function mb(b) { return (b / 1048576).toFixed(1).replace(".", ","); }

  form.addEventListener("change", function () {
    var k = form.querySelector("input[name=kanal]:checked");
    platformlar.hidden = !k || k.value !== "ctrl-agame";
  });

  function istek(yontem, adres, govde, basliklar) {
    var h = { "x-csrf-token": csrf, accept: "application/json" };
    for (var k in basliklar || {}) h[k] = basliklar[k];
    if (govde && !(govde instanceof Blob) && !(govde instanceof ArrayBuffer)) { h["content-type"] = "application/json"; govde = JSON.stringify(govde); }
    return fetch(adres, { method: yontem, credentials: "same-origin", headers: h, body: govde })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (v) {
          if (!r.ok) { var e = new Error(v.mesaj || ("Sunucu " + r.status + " döndü.")); e.durum = r.status; throw e; }
          return v;
        });
      });
  }
  async function tekrarla(is, ad) {      // ağ kopması: artan bekleme ile yeniden dener
    for (var d = 0; ; d++) {
      try { return await is(); }
      catch (e) {
        if (e.durum && e.durum < 500 && e.durum !== 408 && e.durum !== 429) throw e;
        if (d >= 30) throw new Error("Bağlantı kurulamadı. Aynı dosyayı yeniden seçince kaldığı yerden sürer.");
        yaz(ad + ": bağlantı koptu, yeniden deneniyor (" + (d + 1) + ")…");
        await bekle(Math.min(30000, 1500 * (d + 1)));
      }
    }
  }

  form.addEventListener("submit", async function (o) {
    o.preventDefault();
    var dosya = form.dosya.files[0];
    if (!dosya) { yaz("Önce bir video seç."); return; }
    var azami = parseInt(form.getAttribute("data-azami"), 10) * 1048576;
    if (dosya.size > azami) { yaz("Dosya çok büyük (" + mb(dosya.size) + " MB). En çok " + form.getAttribute("data-azami") + " MB."); return; }
    var kanal = form.querySelector("input[name=kanal]:checked").value;
    var secilen = Array.prototype.filter.call(form.querySelectorAll("input[name=platform]"), function (x) { return x.checked; }).map(function (x) { return x.value; });
    if (kanal === "ctrl-agame" && !secilen.length) { yaz("En az bir platform seç."); return; }
    dugme.disabled = true;
    try {
      var adet = Math.ceil(dosya.size / PARCA), ozetler = [], parcaOzet = [];
      for (var i = 0; i < adet; i++) {     // parmak izi: parça parça, dosya belleğe alınmaz
        var b = await dosya.slice(i * PARCA, Math.min(dosya.size, (i + 1) * PARCA)).arrayBuffer();
        var oz = await crypto.subtle.digest("SHA-256", b);
        ozetler.push(new Uint8Array(oz)); parcaOzet.push(hex(oz));
        cubuk.value = Math.round(100 * (i + 1) / adet * 0.15);
        yaz("Dosya denetleniyor… %" + Math.round(100 * (i + 1) / adet));
      }
      var hepsi = new Uint8Array(32 * adet);
      ozetler.forEach(function (x, j) { hepsi.set(x, 32 * j); });
      var parmak = hex(await crypto.subtle.digest("SHA-256", hepsi));
      var y = await tekrarla(function () {
        return istek("POST", "/api/kesit/yukleme", { ad: dosya.name, boyut: dosya.size, parmak_izi: parmak, kanal: kanal, platformlar: secilen });
      }, "Başlatma");
      if (y.taslak) { yaz("Bu video zaten yüklenmiş; taslağa gidiliyor…"); location.href = y.adres || ("/kesit/" + y.taslak); return; }
      var alinan = {}; (y.alinan || []).forEach(function (n) { alinan[n] = true; });
      var bitti = Object.keys(alinan).length;
      if (bitti) yaz("Kaldığı yerden sürüyor: " + bitti + "/" + adet + " parça zaten sunucuda.");
      for (var n = 0; n < adet; n++) {
        if (alinan[n]) continue;
        var parca = dosya.slice(n * PARCA, Math.min(dosya.size, (n + 1) * PARCA));
        await tekrarla(function () {
          return istek("PUT", "/api/kesit/yukleme/" + y.id + "/" + n, parca, { "x-parca-sha256": parcaOzet[n], "content-type": "application/octet-stream" });
        }, "Parça " + (n + 1));
        bitti++;
        cubuk.value = 15 + Math.round(80 * bitti / adet);
        yaz("Yükleniyor: " + mb(Math.min(dosya.size, bitti * PARCA)) + " / " + mb(dosya.size) + " MB (%" + Math.round(100 * bitti / adet) + ")");
      }
      yaz("Sunucu dosyayı birleştirip denetliyor…");
      var s = await tekrarla(function () { return istek("POST", "/api/kesit/yukleme/" + y.id + "/bitir", {}); }, "Bitirme");
      cubuk.value = 100;
      yaz("Yüklendi. Taslağa gidiliyor…");
      location.href = s.adres || ("/kesit/" + s.taslak);
    } catch (e) {
      yaz(e.message || "Yükleme durdu. Aynı dosyayı yeniden seçince kaldığı yerden sürer.");
    } finally {
      dugme.disabled = false;
    }
  });
})();
