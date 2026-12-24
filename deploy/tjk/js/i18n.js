/* i18n.js: interface strings in English, Russian and Tajik.
   Author: Oliver Fletcher-Burgess

   en.json          { "key": "text" }
   ru.json, tg.json { "key": { "text": "...", "reviewed": false } }
   "reviewed" becomes true after a native speaker has checked the string (review.html exports the file).
   While any string is unreviewed the page shows a notice in that language. A missing key falls back to English.
   APP_CONFIG.i18n lists the folders to read; a later folder overrides an earlier one, so the avalanche site
   stores only the strings that differ from the landslide site. */
(function () {
  "use strict";
  var LANGS = ["en", "ru", "tg"];
  // Browsers often lack Tajik number data and would silently use the system format. Tajik writes numbers
  // as Russian does (space for thousands, decimal comma), so the Russian format is used for both.
  var LOCALES = { en: "en-GB", ru: "ru-RU", tg: "ru-RU" };
  var listeners = [];

  function getJson(url) {
    return fetch(url).then(function (r) {
      if (!r.ok) { throw new Error(url + " HTTP " + r.status); }
      return r.json();
    });
  }

  var I18N = {
    LANGS: LANGS,
    lang: "en",
    dict: { en: {} },
    unreviewed: { en: 0, ru: 0, tg: 0 },
    wanted: "en",

    /* Merge the string files of one language, first folder first. Pure; used by the tests too. */
    merge: function (files) {
      var out = { text: {}, unreviewed: 0 }, open = {};
      files.forEach(function (f) {
        Object.keys(f).forEach(function (k) {
          if (k.charAt(0) === "_") { return; }
          var v = f[k];
          out.text[k] = typeof v === "string" ? v : v.text;
          open[k] = typeof v !== "string" && v.reviewed !== true;
        });
      });
      out.unreviewed = Object.keys(open).filter(function (k) { return open[k]; }).length;
      return out;
    },

    load: function (lang) {
      var self = this, dirs = (window.APP_CONFIG || {}).i18n || ["i18n/"];
      if (this.dict[lang] && Object.keys(this.dict[lang]).length) { return Promise.resolve(); }
      return Promise.all(dirs.map(function (d) { return getJson(d + lang + ".json"); })).then(function (files) {
        var m = self.merge(files);
        self.dict[lang] = m.text;
        self.unreviewed[lang] = m.unreviewed;
      });
    },

    pick: function (defaultLang) {
      var c = [];
      try { c.push(new URLSearchParams(location.search).get("lang")); } catch (e) {}
      try { c.push(localStorage.getItem("lang")); } catch (e) {}
      (navigator.languages || [navigator.language || ""]).forEach(function (l) { c.push(String(l).slice(0, 2).toLowerCase()); });
      c.push(defaultLang);
      return c.filter(function (l) { return LANGS.indexOf(l) >= 0; })[0] || "en";
    },

    init: function (defaultLang) {
      var self = this, first = this.pick(defaultLang);
      document.querySelectorAll("[data-lang]").forEach(function (b) {
        b.addEventListener("click", function () { self.setLang(b.getAttribute("data-lang")); });
      });
      return this.load("en").then(function () { return self.setLang(first); });
    },

    t: function (key, vars) {
      var s = (this.dict[this.lang] || {})[key];
      if (s === undefined) { s = this.dict.en[key]; }
      if (s === undefined) { return key; }
      if (vars) {
        Object.keys(vars).forEach(function (k) { s = s.split("{" + k + "}").join(String(vars[k])); });
      }
      return s;
    },
    has: function (key) { return this.dict.en[key] !== undefined; },

    commaDecimal: function () { return this.lang !== "en"; },

    num: function (v, digits) {
      if (v === null || v === undefined || isNaN(v)) { return this.t("na"); }
      return new Intl.NumberFormat(LOCALES[this.lang],
        { maximumFractionDigits: digits === undefined ? 0 : digits, minimumFractionDigits: 0 }).format(v);
    },

    /* always the same number of decimals, for scores: 0.80 */
    fixed: function (v, digits) { var s = v.toFixed(digits); return this.commaDecimal() ? s.replace(".", ",") : s; },

    apply: function (root) {
      var self = this;
      root = root || document;
      root.querySelectorAll("[data-i18n]").forEach(function (el) { el.textContent = self.t(el.getAttribute("data-i18n")); });
      root.querySelectorAll("[data-i18n-label]").forEach(function (el) { el.setAttribute("aria-label", self.t(el.getAttribute("data-i18n-label"))); });
    },

    setLang: function (lang) {
      var self = this;
      if (LANGS.indexOf(lang) < 0) { lang = "en"; }
      this.wanted = lang;
      return this.load(lang).catch(function (e) { console.warn("language file not loaded:", e.message); lang = "en"; }).then(function () {
        if (self.wanted !== lang && lang !== "en") { return; }           // a later click won
        self.lang = lang;
        try { localStorage.setItem("lang", lang); } catch (e) {}
        try {                                                            // a copied address then opens in the same language
          var u = new URL(location.href);
          u.searchParams.set("lang", lang);
          history.replaceState(history.state, "", u);
        } catch (e) {}
        document.documentElement.lang = lang;
        self.apply(document);
        document.querySelectorAll("[data-lang]").forEach(function (b) {
          var on = b.getAttribute("data-lang") === lang;
          b.classList.toggle("on", on);
          b.setAttribute("aria-pressed", on ? "true" : "false");
        });
        listeners.forEach(function (cb) { cb(lang); });
      });
    },

    onChange: function (cb) { listeners.push(cb); }
  };
  window.I18N = I18N;
  if (typeof module !== "undefined") { module.exports = I18N; }
})();
