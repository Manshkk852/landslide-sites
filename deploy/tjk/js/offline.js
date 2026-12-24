/* offline.js: registers sw.js and saves both maps for use without internet (button on help.html).
   Author: Oliver Fletcher-Burgess
   FILES is checked against the folder by tests/static.test.js, so a new file cannot be forgotten. */
(function () {
  "use strict";
  var DATA = ["manifest.json", "summary.json", "facilities.geojson", "roads.geojson", "adm1.geojson", "adm2.geojson",
              "places.geojson", "names.json", "relief.jpg", "susceptibility.png", "runout.png", "deposits.png"];
  var FILES = ["", "help.html", "methodology.html", "config.js", "css/style.css", "css/maplibre-gl.css",
    "js/vendor/maplibre-gl-5.24.1.js", "js/i18n.js", "js/shell.js", "js/files.js", "js/names.js", "js/offline.js", "js/app.js", "js/query.js", "js/llm.js", "js/report.js", "js/records.js",
    "js/sources.js", "js/figures.js", "i18n/en.json", "i18n/ru.json", "i18n/tg.json",
    "avalanche/", "avalanche/methodology.html", "avalanche/config.js", "avalanche/road.js",
    "avalanche/i18n/en.json", "avalanche/i18n/ru.json", "avalanche/i18n/tg.json",
    "avalanche/data/road_check.json", "avalanche/data/paths.geojson", "data/inventory.geojson", "data/avalanche.png", "data/published.png"]
    .concat(DATA.map(function (f) { return "data/" + f; }), DATA.map(function (f) { return "avalanche/data/" + f; }));

  var Offline = {
    FILES: FILES,
    MB: 8.5,                                                               // size of FILES, checked by the test

    supported: function () { return "serviceWorker" in navigator && "caches" in window; },

    register: function () {
      if (!this.supported()) { return Promise.reject(new Error("unsupported")); }
      var p = navigator.serviceWorker.register((window.APP_CONFIG || {}).serviceWorker || "sw.js");
      p.catch(function (e) { console.warn("offline mode unavailable:", e.message); });
      return p;
    },

    save: function (onProgress) {
      return this.register().then(function () { return navigator.serviceWorker.ready; }).then(function (reg) {
        return new Promise(function (resolve, reject) {
          var ch = new MessageChannel();
          ch.port1.onmessage = function (e) {
            if (e.data.ok) { resolve(); } else if (e.data.error) { reject(new Error(e.data.error)); } else { onProgress(e.data.done, e.data.total); }
          };
          reg.active.postMessage({ type: "save", files: FILES }, [ch.port2]);
        });
      });
    }
  };
  window.Offline = Offline;
  if (typeof module !== "undefined") { module.exports = Offline; }
})();
