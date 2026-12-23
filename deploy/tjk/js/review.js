/* review.js: translation check for native speakers (review.html).
   Author: Oliver Fletcher-Burgess
   Edits stay in this browser until the reviewer downloads the file. The download has the same form as
   i18n/tg.json or i18n/ru.json and replaces that file in the repository. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var esc = function (s) { return String(s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); };
  var t = function (k, v) { return window.I18N.t(k, v); };

  var Review = {
    data: {}, ref: {}, other: {}, token: 0,

    tokens: function (s) { return (String(s).match(/\{\w+\}/g) || []).sort(); },
    /* placeholders such as {n} are filled in by the program and must survive the edit */
    sameTokens: function (a, b) { return this.tokens(a).join() === this.tokens(b).join(); },

    storeKey: function () { return "tjk-review:" + $("rev-site").value + $("rev-lang").value; },

    load: function () {
      var self = this, dir = $("rev-site").value, lang = $("rev-lang").value, mine = ++this.token;
      var get = function (l) { return fetch(dir + l + ".json").then(function (r) { if (!r.ok) { throw new Error("HTTP " + r.status); } return r.json(); }); };
      return Promise.all([get("en"), get(lang), get("ru")]).then(function (r) {
        if (mine !== self.token) { return; }
        self.ref = r[0]; self.data = r[1]; self.other = lang === "ru" ? {} : r[2];
        var saved = {};
        try { saved = JSON.parse(localStorage.getItem(self.storeKey()) || "{}"); } catch (e) {}
        Object.keys(saved).forEach(function (k) { if (self.data[k] && self.sameTokens(self.ref[k], saved[k].text)) { self.data[k] = saved[k]; } });
        self.render();
      });
    },

    save: function (k) {
      try {
        var saved = JSON.parse(localStorage.getItem(this.storeKey()) || "{}");
        saved[k] = this.data[k];
        localStorage.setItem(this.storeKey(), JSON.stringify(saved));
      } catch (e) {}
      this.progress();
    },

    keys: function () { return Object.keys(this.ref); },

    progress: function () {
      var self = this, ks = this.keys();
      $("rev-progress").textContent = t("rev.progress", { a: ks.filter(function (k) { return self.data[k].reviewed; }).length, b: ks.length });
    },

    render: function () {
      var self = this, open = $("rev-open").checked, lang = $("rev-lang").value;
      $("rev-body").innerHTML = this.keys().filter(function (k) { return !open || !self.data[k].reviewed; }).map(function (k) {
        var d = self.data[k], tok = self.tokens(self.ref[k]);
        return '<tr data-k="' + esc(k) + '"><td><div class="rev-en" lang="en">' + esc(self.ref[k]) + "</div>" +
          (self.other[k] ? '<div class="rev-ru" lang="ru">' + esc(self.other[k].text) + "</div>" : "") +
          '<div class="rev-key">' + esc(k) + "</div></td><td><textarea lang=\"" + lang + '" aria-label="' + esc(self.ref[k]) + '">' + esc(d.text) + "</textarea>" +
          (tok.length ? '<div class="note">' + esc(t("rev.token", { t: tok.join(" ") })) + "</div>" : "") +
          '<label class="chk"><input type="checkbox"' + (d.reviewed ? " checked" : "") + "> <span>" + esc(t("rev.ok")) + "</span></label></td></tr>";
      }).join("");
      this.progress();
    },

    init: function () {
      var self = this, want = new URLSearchParams(location.search).get("check");
      if (want === "ru" || want === "tg") { $("rev-lang").value = want; }
      $("rev-lang").onchange = $("rev-site").onchange = function () { self.load(); };
      $("rev-open").onchange = function () { self.render(); };
      $("rev-body").addEventListener("change", function (e) {
        var tr = e.target.closest("tr"), k = tr.getAttribute("data-k"), ta = tr.querySelector("textarea"), box = tr.querySelector("input");
        var good = ta.value.trim() !== "" && self.sameTokens(self.ref[k], ta.value);
        ta.classList.toggle("bad", !good);
        if (!good) { box.checked = false; return; }
        self.data[k] = { text: ta.value.trim().replace(/\s+/g, " "), reviewed: box.checked };
        self.save(k);
      });
      $("rev-dl").onclick = function () {
        var name = ($("rev-site").value.indexOf("avalanche") === 0 ? "avalanche-" : "landslide-") + $("rev-lang").value + ".json";
        window.Files.save(name, JSON.stringify(self.data, null, 1), "application/json");
      };
      window.I18N.onChange(function () { self.render(); });
      return this.load();
    }
  };
  window.Review = Review;
  if (typeof module !== "undefined") { module.exports = Review; }
  else { window.I18N.init(window.APP_CONFIG.defaultLang).then(function () { return Review.init(); }).then(function () { window.__READY__ = true; }); }
})();
