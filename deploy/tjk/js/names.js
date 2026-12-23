/* names.js: names of assets, settlements and districts in the interface language, and the nearest settlement.
   Author: Oliver Fletcher-Burgess
   Most OSM roads and many facilities have no name. "School near Barushon" can be found in the field; "Unnamed" cannot. */
(function () {
  "use strict";
  var t = function (k, v) { return window.I18N.t(k, v); };
  var GENERIC = /^(unnamed( .*)?|bridge)$/i;                             // placeholders written by the data pipeline or by mappers
  var PATHS = { path: 1, footway: 1, steps: 1, cycleway: 1, bridleway: 1, pedestrian: 1 };
  var MAX_KM = 15;                                                       // beyond this "near" would mislead

  function dist(a, b) {                                                  // km, adequate for under 100 km
    var k = Math.PI / 180, x = (b[0] - a[0]) * k * Math.cos((a[1] + b[1]) / 2 * k), y = (b[1] - a[1]) * k;
    return 6371 * Math.sqrt(x * x + y * y);
  }
  function anchor(f) {
    var g = f.geometry, c = g.coordinates;
    if (g.type === "Point") { return c; }
    if (g.type === "MultiLineString") { c = c[0]; }
    return c[Math.floor(c.length / 2)];
  }

  var Names = {
    places: [], assets: {}, near: {}, dist: dist, anchor: anchor,

    init: function (placesGeojson, assetNames, features) {
      var self = this;
      this.places = placesGeojson ? placesGeojson.features : [];
      this.assets = assetNames || {};
      this.near = {};
      var home = this.places.filter(function (p) { return !p.properties.abroad; });
      features.forEach(function (f) {
        var c = anchor(f), best = null, km = MAX_KM;
        home.forEach(function (p) { var d = dist(c, p.geometry.coordinates); if (d < km) { km = d; best = p; } });
        if (best) { self.near[f.properties.asset_id] = { p: best.properties, km: km }; }
      });
    },

    isPath: function (p) { return p.asset_type === "road" && PATHS[p.subtype] === 1; },

    place: function (p, lang) { return p[lang || window.I18N.lang] || p.name; },

    unit: function (name) { var k = "adm." + name; return name ? (window.I18N.has(k) ? t(k) : name) : ""; },

    sub: function (s) { var k = "sub." + s; return s ? (window.I18N.has(k) ? t(k) : s) : ""; },

    /* own name if there is one, otherwise "School near Barushon" */
    asset: function (p) {
      var n = (this.assets[p.asset_id] || {})[window.I18N.lang] || p.name;
      if (n && !GENERIC.test(n)) { return n; }
      var what = p.asset_type === "bridge" ? t("assettype.bridge") : (this.sub(p.subtype) || t("assettype." + p.asset_type));
      var near = this.near[p.asset_id];
      return near ? t("near", { what: what, place: this.place(near.p) }) : what;
    },

    nearText: function (p) {
      var n = this.near[p.asset_id];
      return n ? t("near.km", { place: this.place(n.p), km: window.I18N.num(n.km, 1) }) : t("na");
    },

    /* Search in every language, ignoring case and the letters that a Russian or English keyboard lacks. */
    fold: function (s) {
      var m = { "ғ": "г", "ӣ": "и", "қ": "к", "ӯ": "у", "ҳ": "х", "ҷ": "ч", "ё": "е", "й": "и" };
      return String(s || "").toLowerCase().replace(/дж/g, "ч").replace(/[ғӣқӯҳҷёй]/g, function (c) { return m[c]; }).replace(/[\s\-'’]/g, "");
    },
    find: function (text) {
      var self = this, q = this.fold(text), hit = null, rank = 9;
      if (!q) { return null; }
      this.places.forEach(function (p) {
        ["name", "tg", "ru", "en"].forEach(function (k) {
          var s = self.fold(p.properties[k]);
          if (!s) { return; }
          var r = s === q ? 0 : (s.indexOf(q) === 0 ? 1 : (s.indexOf(q) > 0 ? 2 : 9));
          if (r < rank) { rank = r; hit = p; }
        });
      });
      return hit;
    }
  };
  window.Names = Names;
  if (typeof module !== "undefined") { module.exports = Names; }
})();
