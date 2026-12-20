/* Video yükleme (Faz D): 5 MB parçalar, her parçanın SHA-256'sı, kopunca yeniden dener,
   sayfa yenilenince aynı dosya seçilirse sunucu alınan parçaları söyler ve kaldığı yerden sürer. */
(function () {
  "use strict";
  var form = document.getElementById("kesit-yukle");
  var izle = document.querySelector("[data-kesit-izle]");

  if (izle) {               // taslak hazırlanırken durum yoklaması
    var kimlik = izle.getAttribute("data-kesit-izle");
    var hatalar = 0, eski = document.createElement("p");
    eski.hidden = true; eski.setAttribute("data-durum-eski", "1"); eski.setAttribute("role", "status");
    eski.textContent = "Durum güncellenemiyor. Son görülen bilgi eski olabilir; bağlantı yeniden deneniyor.";
    izle.appendChild(eski);
    function rozetYaz(el, metin) {
      if (!el) return;
      var yazi = el.querySelector("[data-rozet-yazi]");
      if (!yazi) {
        yazi = document.createElement("span"); yazi.setAttribute("data-rozet-yazi", "1");
        Array.from(el.childNodes).forEach(function (n) { if (n.nodeType === 3) n.remove(); });
        el.appendChild(yazi);
      }
      yazi.textContent = metin;
    }
    var yokla = function () {
      fetch("/api/kesit/" + kimlik, { credentials: "same-origin", cache: "no-store", headers: { accept: "application/json" } })
        .then(function (r) { if (!r.ok || r.redirected) throw new Error("durum"); return r.json(); })
        .then(function (v) {
          if (!v || !v.durum || !v.sira) throw new Error("durum");
          hatalar = 0; eski.hidden = true;
          if (v && v.islem) {
            // Bekleme sırasında formdaki düzenlemeleri koru.
            var not = izle.querySelector("b");
            if (not.textContent !== v.islem.not) not.textContent = v.islem.not;
            rozetYaz(document.querySelector(".bas .rozet"), v.islem.ad);
            if (v.islem.sinif) document.querySelector(".bas .rozet").className = "rozet " + v.islem.sinif;
            var pc = document.querySelector("[data-pc-acik]");
            if (pc) {
              pc.querySelector(".pc-not").textContent = v.pc_notu;
              if (pc.dataset.pcAcik !== (v.pc_acik ? "1" : "0")) {
                pc.dataset.pcAcik = v.pc_acik ? "1" : "0";
                var rozet = pc.querySelector(".rozet");
                rozet.className = "rozet " + (v.pc_acik ? "iyi" : "notr");
                rozetYaz(rozet, v.pc_acik ? "Bilgisayar açık" : "Bağlantı bekleniyor");
              }
            }
            document.querySelector("[data-sirada]").textContent = v.sira.bekliyor;
            document.querySelector("[data-calisiyor]").textContent = v.sira.calisiyor;
          }
          if (v.durum !== "isleniyor") {
            window.panelIsBitti();
            return;
          }
          setTimeout(yokla, 8000);
        })
        .catch(function () { hatalar += 1; eski.hidden = hatalar < 2; setTimeout(yokla, 15000); });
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

/* Taslak sayfası: yazı görünümü seçimi ve "yaklaşık görünüm" önizlemesi. Yazı tipleri sunucunun sunduğu dosyalardan
   FontFace ile yüklenir (CSP: yalnız kendi kaynağı; satır içi stil yerine element.style). Gerçek video bilgisayarda
   hazırlanır; bu önizleme yalnız seçimin yönünü gösterir. */
(function () {
  "use strict";
  var kutu = document.querySelector("[data-yazi-gorunum]");
  if (!kutu) return;
  var v;
  try { v = JSON.parse(kutu.getAttribute("data-yazi-gorunum")); } catch (e) { return; }
  var form = kutu.closest("form");
  var ekran = kutu.querySelector("[data-yazi-izle]");
  var kanca = kutu.querySelector("[data-izle-kanca]");
  var altyazi = kutu.querySelector("[data-izle-altyazi]");
  var SISTEM = "Arial, Helvetica, sans-serif";

  function aile(kimlik) { return v.tipler[kimlik] ? "\"kesit-" + kimlik + "\", " + SISTEM : SISTEM; }
  Object.keys(v.tipler).forEach(function (k) {
    if (!window.FontFace || !document.fonts) return;
    var f = new FontFace("kesit-" + k, "url(" + v.tipler[k] + ")");
    document.fonts.add(f);
    f.load().then(function () {
      kutu.querySelectorAll("[data-yazi-ornek=\"" + k + "\"]").forEach(function (s) { s.style.fontFamily = aile(k); });
      ciz();
    }).catch(function () {});
  });

  function deger(ad) {
    var el = form.querySelector("[name=" + ad + "]:checked") || form.querySelector("select[name=" + ad + "]");
    var x = el ? el.value : "";
    if (x === "ozel") { var o = form.querySelector("[name=" + ad + "_ozel]"); x = o ? o.value : ""; }
    return x;
  }
  function stil() {           // formdaki "Yazı stili" seçimi; yoksa kayıtlı stil
    var s = form.querySelector("select[name=stil]");
    var kim = s ? (s.value || v.varsayilan_kimlik) : "";     // "": üreticinin varsayılan stili
    return (kim && v.stiller && v.stiller[kim]) || v.stil;
  }
  function sec(grup, alan) { return deger("yazi_" + grup + "_" + alan) || stil()[grup][alan]; }
  // Okunurluk: stil_kurallari.okunurluk ile aynı kural ve sayılar (v.okunur sunucudan gelir).
  var K = v.okunur || null;
  function rgb(h) { h = String(h || "#000000").replace("#", ""); return [0, 2, 4].map(function (i) { return parseInt(h.substr(i, 2), 16) / 255; }); }
  function dogrusal(c) { return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); }
  function bagil(h) { var d = rgb(h).map(dogrusal); return 0.2126 * d[0] + 0.7152 * d[1] + 0.0722 * d[2]; }
  function kontrast(a, b) { var x = bagil(a), y = bagil(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); }
  function lab(h) {
    var d = rgb(h).map(dogrusal);
    var xyz = [(0.4124 * d[0] + 0.3576 * d[1] + 0.1805 * d[2]) / 0.95047, 0.2126 * d[0] + 0.7152 * d[1] + 0.0722 * d[2],
               (0.0193 * d[0] + 0.1192 * d[1] + 0.9505 * d[2]) / 1.08883];
    var f = xyz.map(function (t) { return t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116; });
    return [116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])];
  }
  function fark(a, b) { var p = lab(a), q = lab(b); return Math.sqrt(Math.pow(p[0] - q[0], 2) + Math.pow(p[1] - q[1], 2) + Math.pow(p[2] - q[2], 2)); }
  function karisim(on, alfa, arka) {
    var o = rgb(on), r = rgb(arka);
    return "#" + o.map(function (c, i) { return ("0" + Math.round((alfa * c + (1 - alfa) * r[i]) * 255).toString(16)).slice(-2); }).join("").toUpperCase();
  }
  function okunur(renk, zeminler) { return Math.min.apply(null, zeminler.map(function (z) { return kontrast(renk, z); })) >= K.en_az; }
  function oneri(ad, deger, kisi) { return {ad: ad, deger: deger, etiket: kisi + " " + (K.adlar[deger] || deger) + " yap"}; }
  function uyarilar(st) {
    var u = [], zem, kr = sec("kanca", "renk"), ar = sec("altyazi", "renk"), vr = sec("altyazi", "vurgu_renk");
    if (!st.kanca.kutu) zem = [K.kontur];
    else {
      var a = Math.max(0, Math.min(255, st.kanca.opaklik)) / 255, z = sec("kanca", "zemin_renk");
      zem = a >= 1 ? [z] : [karisim(z, a, "#000000"), karisim(z, a, "#FFFFFF")];
    }
    if (!okunur(kr, zem)) {
      var enIyi = ["#000000", "#FFFFFF"].sort(function (p, q) {
        return Math.min.apply(null, zem.map(function (z) { return kontrast(q, z); })) - Math.min.apply(null, zem.map(function (z) { return kontrast(p, z); }));
      })[0];
      u.push({alan: "kanca", metin: K.metin[st.kanca.kutu ? "kanca_kart" : "kanca_kontur"], oneri: oneri("yazi_kanca_renk", enIyi, K.metin.kanca_kisi)});
    }
    var renk = ar;
    if (!okunur(ar, [K.kontur])) {
      u.push({alan: "altyazi", metin: K.metin.altyazi, oneri: oneri("yazi_altyazi_renk", "#FFFFFF", K.metin.altyazi_kisi)});
      renk = "#FFFFFF";
    }
    var yakin = fark(vr, ar) < K.vurgu_fark;
    if (yakin || !okunur(vr, [K.kontur])) {
      var aday = K.vurgu_aday.filter(function (r) { return fark(r, renk) >= K.vurgu_fark && okunur(r, [K.kontur]); })[0] || "#FFD400";
      u.push({alan: "vurgu", metin: K.metin[yakin ? "vurgu_yakin" : "vurgu_koyu"], oneri: oneri("yazi_altyazi_vurgu_renk", aday, K.metin.vurgu_kisi)});
    }
    return u;
  }
  var uyariKutu = kutu.querySelector("[data-okunurluk]");
  function uyariYaz(st) {
    if (!K || !uyariKutu) return;
    var liste = uyarilar(st), imza = JSON.stringify(liste);
    if (uyariKutu.getAttribute("data-imza") === imza) return;      // ekran okuyucu her tuşta yeniden okumasın
    uyariKutu.setAttribute("data-imza", imza);
    uyariKutu.textContent = "";
    liste.forEach(function (x) {
      var p = document.createElement("p"), s = document.createElement("span"), d = document.createElement("button");
      p.className = "okunurluk-satir";
      p.setAttribute("data-alan", x.alan);
      var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS("http://www.w3.org/2000/svg", "use");
      svg.setAttribute("class", "s"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("focusable", "false");
      use.setAttribute("href", "/static/simge.svg#uyari");
      svg.appendChild(use);
      s.textContent = x.metin;
      d.type = "button"; d.className = "dugme ikincil"; d.textContent = x.oneri.etiket;
      d.setAttribute("data-oneri-ad", x.oneri.ad); d.setAttribute("data-oneri-deger", x.oneri.deger);
      p.appendChild(svg); p.appendChild(s); p.appendChild(d);
      uyariKutu.appendChild(p);
    });
  }
  // Tek dokunuşla önerilen okunur rengi seç (listede varsa o seçenek, yoksa "Başka renk").
  kutu.addEventListener("click", function (o) {
    var d = o.target.closest("[data-oneri-ad]");
    if (!d) return;
    var sel = form.querySelector("select[name=" + d.getAttribute("data-oneri-ad") + "]"), deg = d.getAttribute("data-oneri-deger");
    if (!sel) return;
    var op = Array.prototype.filter.call(sel.options, function (x) { return x.value.toUpperCase() === deg.toUpperCase(); })[0];
    if (op) sel.value = op.value;
    else {
      sel.value = "ozel";
      var oz = form.querySelector("[name=" + sel.name + "_ozel]");
      if (oz) oz.value = deg.toLowerCase();
    }
    sel.dispatchEvent(new Event("change", {bubbles: true}));
    sel.focus();
  });
  function rgba(hex, a) {
    var n = parseInt(String(hex || "#000000").slice(1), 16);
    return "rgba(" + (n >> 16 & 255) + "," + (n >> 8 & 255) + "," + (n & 255) + "," + a + ")";
  }

  function ciz() {
    uyariYaz(stil());
    var o = ekran.clientWidth / 1080;
    if (!o) return;
    var st = stil(), yok = kutu.querySelector("[data-zemin-yok]");
    if (yok) yok.hidden = st.kanca.kutu;
    kanca.style.fontFamily = aile(sec("kanca", "yazi_tipi"));
    kanca.style.fontSize = Math.round(parseInt(sec("kanca", "boyut"), 10) * o) + "px";
    kanca.style.color = sec("kanca", "renk");
    kanca.style.background = st.kanca.kutu ? rgba(sec("kanca", "zemin_renk"), (st.kanca.opaklik == null ? 224 : st.kanca.opaklik) / 255) : "transparent";
    kanca.style.webkitTextStroke = st.kanca.kutu ? "" : Math.max(1, Math.round(6 * o)) + "px #000";
    var boy = parseInt(sec("altyazi", "boyut"), 10);
    var konum = deger("yazi_altyazi_konum");
    var pay = v.konum[konum] || st.altyazi.alt_pay;
    altyazi.style.fontFamily = aile(sec("altyazi", "yazi_tipi"));
    altyazi.style.fontSize = Math.round(boy * o) + "px";
    altyazi.style.color = sec("altyazi", "renk");
    altyazi.style.webkitTextStroke = Math.max(1, Math.round(4 * o)) + "px #000";
    altyazi.style.bottom = (100 * pay / 1920) + "%";
    var son = altyazi.querySelector("b");
    if (son) son.style.color = sec("altyazi", "vurgu_renk");
  }

  // Altyazının son kelimesi vurgu rengini gösterir (videoda o an söylenen kelime vurgulanır).
  var sozler = altyazi.textContent.trim().split(/\s+/);
  var b = document.createElement("b");
  b.textContent = sozler.pop();
  altyazi.textContent = sozler.length ? sozler.join(" ") + " " : "";
  altyazi.appendChild(b);
  var kancaKutu = form.querySelector("[name=kanca]");
  if (kancaKutu) kancaKutu.addEventListener("input", function () { kanca.textContent = kancaKutu.value.trim() || "Kanca yazısı burada"; });

  kutu.addEventListener("change", function (o) {
    var s = o.target.closest("[data-renk-sec]");
    if (s) {
      var ozel = form.querySelector("[name=" + s.name + "_ozel]");
      if (ozel) ozel.closest("label").hidden = s.value !== "ozel";
    }
    ciz();
  });
  kutu.addEventListener("input", ciz);
  var stilSec = form.querySelector("select[name=stil]");
  if (stilSec) stilSec.addEventListener("change", ciz);
  kutu.addEventListener("toggle", ciz);
  // Arkadaki gerçek kare açılamazsa gri geçiş kalır.
  var kare = kutu.querySelector("[data-izle-kare]");
  if (kare) kare.addEventListener("error", function () { kare.remove(); });
  window.addEventListener("resize", ciz);
  ciz();
})();
