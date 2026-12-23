/* road.js: road check card for the avalanche test site (data/road_check.json from avalanche_model.py).
   Author: Oliver Fletcher-Burgess */
(function () {
  "use strict";
  var RoadCheck = {
    data: null, failed: false,

    start: function () {
      var self = this;
      fetch((window.APP_CONFIG.dataBaseUrl || "./data/") + "road_check.json")
        .then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.json(); })
        .then(function (d) { self.data = d; }, function () { self.failed = true; })
        .then(function () { self.whenReady(); });
    },

    whenReady: function () {
      var self = this;
      if (!window.__APP_READY__) { setTimeout(function () { self.whenReady(); }, 200); return; }
      window.I18N.onChange(function () { self.render(); });
      this.render();
      this.addPaths(0);
    },

    addPaths: function (tries) {
      var self = this, map = window.App.map;
      if (!map || !map.getLayer("facilities")) { if (tries < 100) { setTimeout(function () { self.addPaths(tries + 1); }, 300); } return; }
      fetch((window.APP_CONFIG.dataBaseUrl || "./data/") + "paths.geojson").then(function (r) { return r.ok ? r.json() : null; }).then(function (g) {
        if (!g || map.getSource("probe-paths")) { return; }
        map.addSource("probe-paths", { type: "geojson", data: g });
        map.addLayer({ id: "probe-paths", type: "circle", source: "probe-paths",
          paint: { "circle-radius": 4, "circle-color": "#00b8d9", "circle-stroke-color": "#003a45", "circle-stroke-width": 1.2 } });
      }).catch(function () {});
    },

    render: function () {
      var t = function (k, v) { return window.I18N.t(k, v); }, esc = window.App.esc, num = function (v, d) { return window.I18N.num(v, d); };
      var box = document.getElementById("roadBody"), d = this.data;
      if (!d) { box.innerHTML = '<div class="empty">' + esc(t(this.failed ? "road.missing" : "road.loading")) + "</div>"; return; }
      var pct = function (v) { return v === null || v === undefined ? t("na") : num(100 * v, 0) + " %"; };
      var h = '<p class="note">' + esc(t("road.intro")) + "</p>";
      h += '<div class="tablewrap"><table><thead><tr><th>' + esc(t("road.km")) + "</th><th>" + esc(t("road.ref")) + '</th><th class="num">' +
        esc(t("road.share_large")) + '</th><th class="num">' + esc(t("road.share_any")) + "</th>" +
        (d.d8_probe ? '<th class="num">' + esc(t("road.d8")) + "</th>" : "") + "</tr></thead><tbody>";
      d.sections.forEach(function (s, i) {
        h += "<tr><td>" + esc(s.km) + "</td><td>" + esc(s.reference_paths_per_km) + '</td><td class="num">' + pct(s.share_large) +
          '</td><td class="num">' + pct(s.share_any) + "</td>" +
          (d.d8_probe && d.d8_probe.sections[i] ? '<td class="num">' + num(d.d8_probe.sections[i].modelled_per_km, 1) + "</td>" : (d.d8_probe ? "<td></td>" : "")) + "</tr>";
      });
      h += "</tbody></table></div>";
      h += '<div class="kv" style="margin-top:8px"><span>' + esc(t("road.rho_large")) + "</span><span>" + esc(d.spearman_share_large === null ? t("na") : num(d.spearman_share_large, 2)) +
        "</span><span>" + esc(t("road.rho_any")) + "</span><span>" + esc(d.spearman_share_any === null ? t("na") : num(d.spearman_share_any, 2)) + "</span>" +
        (d.d8_probe ? "<span>" + esc(t("road.rho_d8")) + "</span><span>" + esc(num(d.d8_probe.spearman, 2)) + "</span>" : "") + "</div>";
      if (d.d8_probe) { h += '<p class="note">' + esc(t("road.paths_note")) + "</p>"; }
      h += '<p class="note">' + esc(t("road.caveat", { off: num(d.km_offset, 2) })) + "</p>";
      box.innerHTML = h;
    }
  };
  window.RoadCheck = RoadCheck;
})();
