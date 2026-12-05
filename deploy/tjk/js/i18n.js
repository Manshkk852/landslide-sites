/* i18n.js: EN/RU strings loaded from i18n/en.json and i18n/ru.json.
   Author: Oliver Fletcher-Burgess

   en.json  { "key": "text" }
   ru.json  { "key": { "text": "...", "reviewed": false } }
   Every Russian entry carries a "reviewed" flag. Set it to true after a Russian-speaking
   colleague has checked the string. While any entry is unreviewed, the page shows a notice
   in Russian mode. A key missing from ru.json falls back to English. */
(function () {
  "use strict";
  var listeners = [];
  var I18N = {
    lang: "en",
    dict: { en: {}, ru: {} },
    unreviewed: 0,

    init: function (defaultLang) {
      var self = this;
      var wanted = null;
      try { wanted = new URLSearchParams(location.search).get("lang") || localStorage.getItem("lang"); } catch (e) {}
      if (wanted !== "en" && wanted !== "ru") { wanted = defaultLang === "ru" ? "ru" : "en"; }
      return Promise.all([
        fetch("i18n/en.json").then(function (r) { return r.json(); }),
        fetch("i18n/ru.json").then(function (r) { return r.json(); })
      ]).then(function (res) {
        self.dict.en = res[0];
        var ru = {};
        Object.keys(res[1]).forEach(function (k) {
          if (k.charAt(0) === "_") { return; }
          var v = res[1][k];
          ru[k] = typeof v === "string" ? v : v.text;
          if (typeof v !== "string" && v.reviewed !== true) { self.unreviewed += 1; }
        });
        self.dict.ru = ru;
        self.setLang(wanted);
      });
    },

    t: function (key, vars) {
      var s = this.dict[this.lang][key];
      if (s === undefined) { s = this.dict.en[key]; }
      if (s === undefined) { return key; }
      if (vars) {
        Object.keys(vars).forEach(function (k) { s = s.split("{" + k + "}").join(String(vars[k])); });
      }
      return s;
    },

    num: function (v, digits) {
      if (v === null || v === undefined || isNaN(v)) { return "n/a"; }
      return new Intl.NumberFormat(this.lang === "ru" ? "ru-RU" : "en-GB",
        { maximumFractionDigits: digits === undefined ? 0 : digits, minimumFractionDigits: 0 }).format(v);
    },

    apply: function (root) {
      var self = this;
      (root || document).querySelectorAll("[data-i18n]").forEach(function (el) {
        el.textContent = self.t(el.getAttribute("data-i18n"));
      });
      (root || document).querySelectorAll("[data-i18n-title]").forEach(function (el) {
        el.setAttribute("title", self.t(el.getAttribute("data-i18n-title")));
      });
    },

    setLang: function (lang) {
      this.lang = lang === "ru" ? "ru" : "en";
      try { localStorage.setItem("lang", this.lang); } catch (e) {}
      document.documentElement.lang = this.lang;
      this.apply(document);
      var en = document.getElementById("lang-en"), ru = document.getElementById("lang-ru");
      if (en && ru) {
        en.classList.toggle("on", this.lang === "en");
        ru.classList.toggle("on", this.lang === "ru");
      }
      var self = this;
      listeners.forEach(function (cb) { cb(self.lang); });
    },

    onChange: function (cb) { listeners.push(cb); }
  };
  window.I18N = I18N;
})();
