/* report.js: area report of exposed assets, with optional user-entered values and occupancy.
   Author: Oliver Fletcher-Burgess

   Exposure level at each asset (fixed rule, shown in every report):
     4 Very high  inside a main debris-flow zone (main avalanche path on the avalanche map), or class 5
     3 High       class 4
     2 Moderate   class 3, or inside another debris-flow zone or avalanche path only
     1 Low        class 1 or 2 and outside all zones
   Levels 3 and 4 together are the assets that the maps call exposed.
   The level describes the hazard at the asset location. It is not a probability.

   Optional valuation (blank by default; nothing is assumed):
     potential damage  = value x damage share for the asset's level
     potential victims = people x casualty share for the asset's level
   Roads use value and people per km. Per-asset values from an imported CSV replace the type values.
   The pure functions (level, inArea, summarise, rank, valuate) are used by the UI and by tests/report.test.js. */
(function () {
  "use strict";
  var TYPES = ["hospital", "clinic", "school", "bridge", "energy", "road"];
  var LEVELS = [4, 3, 2, 1];
  var STORE = "tjk-report-assumptions-v1";
  var TOP_N = 25;

  function blankAssumptions() {
    var a = { types: {}, levels: {}, overrides: {} };
    TYPES.forEach(function (k) { a.types[k] = { value: null, people: null }; });
    LEVELS.forEach(function (l) { a.levels[l] = { damage: null, casualty: null }; });
    return a;
  }

  function numOrNull(v, commaDecimal) { return window.Files.parseNumber(v, commaDecimal); }
  function shown(v) { return v === null ? "" : (window.I18N.commaDecimal() ? String(v).replace(".", ",") : String(v)); }

  var Report = {
    TYPES: TYPES, LEVELS: LEVELS,
    area: { kind: "all", value: "", bbox: null },
    assumptions: blankAssumptions(),
    drawStart: null,

    /* ------------------------------------------------------------ pure functions */
    level: function (p) {
      var c = +p.max_class || 0;
      if (p.in_runout_debris_flow === true || c >= 5) { return 4; }
      if (c === 4) { return 3; }
      if (c === 3 || p.in_runout_mudflow === true) { return 2; }
      return 1;
    },

    inArea: function (f, area) {
      var a = f.properties;
      if (!area || area.kind === "all") { return true; }
      if (area.kind === "adm1") { return a.adm1 === area.value; }
      if (area.kind === "adm2") { return a.adm2 === area.value; }
      if (area.kind === "bbox" && area.bbox) {
        var b = area.bbox, g = f.geometry;
        var pts = g.type === "Point" ? [g.coordinates] : (g.type === "LineString" ? g.coordinates :
          (g.type === "MultiLineString" ? [].concat.apply([], g.coordinates) : []));
        return pts.some(function (c) { return c[0] >= b[0] && c[0] <= b[2] && c[1] >= b[1] && c[1] <= b[3]; });
      }
      return false;
    },

    /* counts (facilities) and km (roads) per type and level */
    summarise: function (features) {
      var self = this, s = { types: {}, total: 0 };
      TYPES.forEach(function (k) { s.types[k] = { n: 0, km: 0, byLevel: { 1: 0, 2: 0, 3: 0, 4: 0 }, kmByLevel: { 1: 0, 2: 0, 3: 0, 4: 0 } }; });
      features.forEach(function (f) {
        var p = f.properties, t = s.types[p.asset_type];
        if (!t) { return; }
        var l = self.level(p);
        t.n += 1; t.byLevel[l] += 1; s.total += 1;
        if (p.asset_type === "road") { var km = +p.length_km || 0; t.km += km; t.kmByLevel[l] += km; }
      });
      return s;
    },

    unitValue: function (p, A) {
      var o = A.overrides[p.asset_id], t = A.types[p.asset_type] || {};
      var perKm = p.asset_type === "road", km = +p.length_km || 0;
      var value = o && o.value !== null && o.value !== undefined ? o.value : (t.value === null || t.value === undefined ? null : (perKm ? t.value * km : t.value));
      var people = o && o.people !== null && o.people !== undefined ? o.people : (t.people === null || t.people === undefined ? null : (perKm ? t.people * km : t.people));
      return { value: value, people: people };
    },

    /* potential damage and victims per asset; null where an input is missing */
    valuate: function (f, A) {
      var p = f.properties, l = this.level(p), u = this.unitValue(p, A), r = A.levels[l] || {};
      var dmg = (u.value !== null && r.damage !== null && r.damage !== undefined) ? u.value * r.damage / 100 : null;
      var cas = (u.people !== null && r.casualty !== null && r.casualty !== undefined) ? u.people * r.casualty / 100 : null;
      return { level: l, value: u.value, people: u.people, damage: dmg, casualties: cas };
    },

    rank: function (features, A) {
      var self = this;
      return features.map(function (f) { return { f: f, v: self.valuate(f, A) }; }).sort(function (x, y) {
        var a = x.f.properties, b = y.f.properties;
        return (y.v.level - x.v.level) || ((+b.max_class || 0) - (+a.max_class || 0)) || ((+b.runout_code || 0) - (+a.runout_code || 0)) ||
          ((y.v.damage || 0) - (x.v.damage || 0)) || ((y.v.casualties || 0) - (x.v.casualties || 0)) ||
          ((+b.length_km || 0) - (+a.length_km || 0)) || String(a.name || "").localeCompare(String(b.name || ""));
      });
    },

    totals: function (ranked) {
      var t = { damage: 0, casualties: 0, damageN: 0, casualtiesN: 0, byLevel: {} };
      LEVELS.forEach(function (l) { t.byLevel[l] = { damage: 0, casualties: 0, damageN: 0, casualtiesN: 0 }; });
      ranked.forEach(function (r) {
        if (r.v.damage !== null) { t.damage += r.v.damage; t.damageN += 1; t.byLevel[r.v.level].damage += r.v.damage; t.byLevel[r.v.level].damageN += 1; }
        if (r.v.casualties !== null) { t.casualties += r.v.casualties; t.casualtiesN += 1; t.byLevel[r.v.level].casualties += r.v.casualties; t.byLevel[r.v.level].casualtiesN += 1; }
      });
      return t;
    },

    parseOverrides: function (text) {
      var out = {}, csv = window.Files.parseCsv(text), comma = csv.sep === ";";
      if (!csv.rows.length) { return out; }
      var head = csv.rows[0].map(function (h) { return h.trim().toLowerCase(); });
      var iId = head.indexOf("asset_id"), iV = head.indexOf("value_usd"), iP = head.indexOf("people");
      if (iId < 0) { throw new Error("asset_id"); }
      csv.rows.slice(1).forEach(function (c) {
        var id = (c[iId] || "").trim();
        if (!id) { return; }
        var o = { value: iV >= 0 ? numOrNull(c[iV], comma) : null, people: iP >= 0 ? numOrNull(c[iP], comma) : null };
        if (o.value !== null || o.people !== null) { out[id] = o; }       // an unfilled line is not a value
      });
      return out;
    },

    /* ------------------------------------------------------------ state */
    load: function () {
      try {
        var s = JSON.parse(localStorage.getItem(STORE) || "null");
        if (s && s.types && s.levels) { this.assumptions = Object.assign(blankAssumptions(), s); }
      } catch (e) { /* storage blocked: keep in memory only */ }
    },
    save: function () {
      try { localStorage.setItem(STORE, JSON.stringify(this.assumptions)); } catch (e) {}
    },

    /* ------------------------------------------------------------ UI */
    init: function () {
      var self = this;
      this.load();
      document.getElementById("r-area").onchange = function () { self.setAreaFromSelect(); };
      document.getElementById("r-draw").onclick = function () { self.startDraw(); };
      document.getElementById("r-run").onclick = function () { self.open(); };
      document.getElementById("r-assump").onclick = function () {
        var box = document.getElementById("r-assumptions");
        box.hidden = !box.hidden;
        this.setAttribute("aria-expanded", String(!box.hidden));
        if (!box.hidden) { self.renderAssumptions(); }
      };
      window.I18N.onChange(function () { self.fillAreas(); if (document.body.classList.contains("show-report")) { self.open(); } if (!document.getElementById("r-assumptions").hidden) { self.renderAssumptions(); } });
      document.getElementById("rv-close").onclick = function () { self.close(); };
      document.getElementById("rv-print").onclick = function () { window.print(); };
      document.getElementById("rv-html").onclick = function () { self.download("html"); };
      document.getElementById("rv-csv").onclick = function () { self.download("csv"); };
      document.addEventListener("keydown", function (e) { if (e.key === "Escape" && document.body.classList.contains("show-report")) { self.close(); } });
      this.fillAreas();
    },

    fillAreas: function () {
      var sel = document.getElementById("r-area"), src = document.getElementById("q-region"), cur = sel.value;
      sel.innerHTML = src.innerHTML + '<option value="bbox:">' + window.App.esc(window.I18N.t("report.area_drawn")) + "</option>";
      sel.options[0].textContent = window.I18N.t("query.allarea");
      sel.value = cur || "";
      if (sel.selectedIndex < 0) { sel.value = ""; }
      this.setAreaFromSelect();
    },

    setAreaFromSelect: function () {
      var v = document.getElementById("r-area").value;
      if (!v) { this.area = { kind: "all", value: "", bbox: this.area.bbox }; }
      else { var k = v.split(":")[0]; this.area = { kind: k, value: v.slice(k.length + 1), bbox: this.area.bbox }; }
      document.getElementById("r-drawnote").textContent = this.area.kind === "bbox" ?
        (this.area.bbox ? window.I18N.t("report.drawn_ok", { b: this.area.bbox.map(function (x) { return x.toFixed(3); }).join(", ") }) : window.I18N.t("report.draw_first")) : "";
    },

    startDraw: function () {
      var self = this, map = window.App.map;
      if (!map) { return; }
      window.App.drawing = true;
      this.drawStart = null;
      if (window.App.popup) { window.App.popup.remove(); window.App.popup = null; }
      var phone = window.UI.phone();                                     // the panel covers the map on a phone: hide it while drawing
      if (phone) { window.UI.show("tools", false); }
      window.App.hint(window.I18N.t("report.draw_hint"));
      if (this.drawHandler) { map.off("click", this.drawHandler); }      // second press restarts the drawing
      map.getCanvas().style.cursor = "crosshair";
      var handler = function (e) {
        if (!self.drawStart) { self.drawStart = [e.lngLat.lng, e.lngLat.lat]; window.App.hint(window.I18N.t("report.draw_hint2")); return; }
        var a = self.drawStart, b = [e.lngLat.lng, e.lngLat.lat];
        self.area.bbox = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
        map.off("click", handler);
        self.drawHandler = null;
        window.App.hint("");
        if (phone) { window.UI.show("tools", true); }
        map.getCanvas().style.cursor = "";
        setTimeout(function () { window.App.drawing = false; }, 0);
        self.showBox();
        document.getElementById("r-area").value = "bbox:";
        self.setAreaFromSelect();
      };
      this.drawHandler = handler;
      map.on("click", handler);
    },

    showBox: function () {
      var map = window.App.map, b = this.area.bbox;
      if (!map || !b) { return; }
      var gj = { type: "FeatureCollection", features: [{ type: "Feature", properties: {}, geometry: { type: "Polygon",
        coordinates: [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]], [b[0], b[1]]]] } }] };
      if (map.getSource("report-box")) { map.getSource("report-box").setData(gj); return; }
      map.addSource("report-box", { type: "geojson", data: gj });
      map.addLayer({ id: "report-box", type: "line", source: "report-box", paint: { "line-color": "#00c5ff", "line-width": 2.5, "line-dasharray": [2, 1] } });
    },

    renderAssumptions: function () {
      var self = this, t = function (k, v) { return window.I18N.t(k, v); }, esc = window.App.esc, A = this.assumptions;
      var h = '<div class="note">' + esc(t("report.assump_intro")) + "</div>";
      h += '<div class="tablewrap"><table class="rp-in"><thead><tr><th>' + esc(t("col.type")) + "</th><th>" + esc(t("report.value_usd")) + "</th><th>" + esc(t("report.people")) + "</th></tr></thead><tbody>";
      TYPES.forEach(function (k) {
        var unit = k === "road" ? " " + t("report.per_km") : "";
        h += "<tr><td>" + esc(window.App.assetLabel(k)) + esc(unit) + '</td><td><input type="text" inputmode="decimal" aria-label="' + esc(t("report.value_usd") + " " + window.App.assetLabel(k)) +
          '" data-t="' + k + '" data-f="value" value="' + shown(A.types[k].value) + '"></td><td><input type="text" inputmode="decimal" aria-label="' +
          esc(t("report.people") + " " + window.App.assetLabel(k)) + '" data-t="' + k + '" data-f="people" value="' + shown(A.types[k].people) + '"></td></tr>';
      });
      h += "</tbody></table></div>";
      h += '<div class="tablewrap" style="margin-top:8px"><table class="rp-in"><thead><tr><th>' + esc(t("report.level")) + "</th><th>" + esc(t("report.damage_pct")) + "</th><th>" + esc(t("report.casualty_pct")) + "</th></tr></thead><tbody>";
      LEVELS.forEach(function (l) {
        h += "<tr><td>" + esc(t("level." + l)) + '</td><td><input type="text" inputmode="decimal" aria-label="' + esc(t("report.damage_pct") + " " + t("level." + l)) + '" data-l="' + l + '" data-f="damage" value="' +
          shown(A.levels[l].damage) + '"></td><td><input type="text" inputmode="decimal" aria-label="' + esc(t("report.casualty_pct") + " " + t("level." + l)) + '" data-l="' + l + '" data-f="casualty" value="' +
          shown(A.levels[l].casualty) + '"></td></tr>';
      });
      h += "</tbody></table></div>";
      var nOv = Object.keys(A.overrides).length;
      h += '<label class="f" for="r-ovfile" style="margin-top:8px">' + esc(t("report.overrides")) + "</label>" +
        '<input type="file" id="r-ovfile" accept=".csv,text/csv"><div class="note" id="r-ovnote">' + esc(t("report.overrides_n", { n: nOv })) + "</div>" +
        '<div class="btnrow"><button class="btn ghost" type="button" id="r-clear">' + esc(t("report.clear")) + "</button></div>";
      var box = document.getElementById("r-assumptions");
      box.innerHTML = h;
      box.querySelectorAll("input[data-f]").forEach(function (inp) {
        inp.onchange = function () {
          var v = numOrNull(inp.value, window.I18N.commaDecimal()), f = inp.getAttribute("data-f");
          if (inp.value.trim() !== "" && v === null) { inp.classList.add("bad"); return; }
          inp.classList.remove("bad");
          if (f === "damage" || f === "casualty") {
            if (v !== null && v > 100) { inp.classList.add("bad"); return; }
            A.levels[inp.getAttribute("data-l")][f] = v;
          } else { A.types[inp.getAttribute("data-t")][f] = v; }
          self.save();
        };
      });
      document.getElementById("r-ovfile").onchange = function () {
        var file = this.files && this.files[0];
        if (!file) { return; }
        file.text().then(function (txt) {
          try { A.overrides = self.parseOverrides(txt); self.save(); document.getElementById("r-ovnote").textContent = t("report.overrides_n", { n: Object.keys(A.overrides).length }); }
          catch (e) { document.getElementById("r-ovnote").textContent = t("report.overrides_err", { e: e.message === "asset_id" ? t("err.column") : e.message }); }
        });
      };
      document.getElementById("r-clear").onclick = function () { self.assumptions = blankAssumptions(); self.save(); self.renderAssumptions(); };
    },

    anyEntered: function () {
      var A = this.assumptions;
      return Object.keys(A.overrides).length > 0 || TYPES.some(function (k) { return A.types[k].value !== null || A.types[k].people !== null; });
    },

    features: function () {
      var self = this;
      var skip = document.getElementById("r-nopaths").checked;
      return window.App.allAssets().filter(function (f) { return self.inArea(f, self.area) && !(skip && window.Names.isPath(f.properties)); });
    },

    areaLabel: function () {
      var t = function (k, v) { return window.I18N.t(k, v); };
      if (this.area.kind === "all") { return t("query.allarea"); }
      if (this.area.kind === "bbox") { return t("report.area_box", { b: (this.area.bbox || []).map(function (x) { return x.toFixed(3); }).join(", ") }); }
      return window.Names.unit(this.area.value);
    },

    build: function () {
      var t = function (k, v) { return window.I18N.t(k, v); }, num = function (v, d) { return window.I18N.num(v, d); }, esc = window.App.esc;
      var self = this, feats = this.features(), s = this.summarise(feats), A = this.assumptions;
      var ranked = this.rank(feats, A), tot = this.totals(ranked), m = window.App.manifest || {};
      var hasVal = tot.damageN > 0, hasPax = tot.casualtiesN > 0;
      var h = '<div class="rp"><h2>' + esc(t("report.title")) + "</h2><p class=\"note\">" + esc(t("report.title_note")) + "</p>";
      h += '<div class="rp-meta">' + esc(t("report.area")) + ": <b>" + esc(this.areaLabel()) + "</b> · " + esc(t("report.date")) + ": " +
        esc(new Date().toISOString().slice(0, 10)) + " · " + esc(t("report.data", { v: (m.meta && m.meta.susceptibility && m.meta.susceptibility.params_version) || m.generated })) + "</div>";
      h += '<div class="disc">' + esc(m.synthetic ? t("banner.synthetic") : t("report.caveat")) + "</div>";
      h += "<h3>" + esc(t("report.levels_h")) + "</h3><p class=\"note\">" + esc(t("report.levels_rule")) + "</p>";
      if (!feats.length) { return h + '<div class="empty">' + esc(t("report.none")) + "</div></div>"; }
      // exposure matrix
      h += '<div class="rp-x"><table class="rp-t"><thead><tr><th>' + esc(t("col.type")) + '</th><th class="num">' + esc(t("report.total")) + "</th>";
      LEVELS.forEach(function (l) { h += '<th class="num"><span class="lv l' + l + '">' + esc(t("level." + l)) + "</span></th>"; });
      h += "</tr></thead><tbody>";
      TYPES.forEach(function (k) {
        var x = s.types[k];
        if (!x.n) { return; }
        var road = k === "road";
        h += "<tr><td>" + esc(window.App.assetLabel(k)) + (road ? " (" + esc(t("report.km")) + ")" : "") + '</td><td class="num">' + (road ? num(x.km, 1) : num(x.n)) + "</td>";
        LEVELS.forEach(function (l) { h += '<td class="num">' + (road ? num(x.kmByLevel[l], 1) : num(x.byLevel[l])) + "</td>"; });
        h += "</tr>";
      });
      h += "</tbody></table></div>";
      h += '<p class="note">' + esc(t("report.road_note") + (document.getElementById("r-nopaths").checked ? " " + t("report.nopaths_note") : "")) + "</p>";
      var ava = feats.filter(function (f) { return f.properties.avalanche_code === 2; });
      if (window.App.raster("avalanche")) {                              // a separate hazard: not part of the levels above
        var av = this.summarise(ava);
        h += "<h3>" + esc(t("report.ava_h")) + '</h3><div class="rp-x"><table class="rp-t"><tbody>' + TYPES.filter(function (k) { return s.types[k].n; }).map(function (k) {
          return "<tr><td>" + esc(window.App.assetLabel(k)) + (k === "road" ? " (" + esc(t("report.km")) + ")" : "") + '</td><td class="num">' +
            (k === "road" ? num(ava.reduce(function (x, f) { return x + (+f.properties.length_km_avalanche || 0); }, 0), 1) : num(av.types[k].n)) + "</td></tr>";
        }).join("") + '</tbody></table></div><p class="note">' + esc(t("report.ava_note")) + "</p>";
      }
      // valuation summary
      h += "<h3>" + esc(t("report.val_h")) + "</h3>";
      if (!hasVal && !hasPax) {
        h += '<p class="note">' + esc(t(this.anyEntered() ? "report.val_noarea" : "report.val_none")) + "</p>";
      } else {
        h += '<div class="rp-x"><table class="rp-t"><thead><tr><th>' + esc(t("report.level")) + '</th><th class="num">' + esc(t("report.damage_usd")) + '</th><th class="num">' + esc(t("report.casualties")) + "</th></tr></thead><tbody>";
        LEVELS.forEach(function (l) {
          h += '<tr><td><span class="lv l' + l + '">' + esc(t("level." + l)) + '</span></td><td class="num">' + (tot.byLevel[l].damageN ? num(tot.byLevel[l].damage) : window.I18N.t("na")) + '</td><td class="num">' + (tot.byLevel[l].casualtiesN ? num(tot.byLevel[l].casualties, 1) : window.I18N.t("na")) + "</td></tr>";
        });
        h += '<tr><td><b>' + esc(t("report.total")) + '</b></td><td class="num"><b>' + (hasVal ? num(tot.damage) : window.I18N.t("na")) + '</b></td><td class="num"><b>' + (hasPax ? num(tot.casualties, 1) : window.I18N.t("na")) + "</b></td></tr></tbody></table></div>";
        h += '<p class="note">' + esc(t("report.val_note", { a: num(tot.damageN), b: num(tot.casualtiesN), n: num(ranked.length) })) + "</p>";
      }
      // ranked list
      h += "<h3>" + esc(t("report.top_h", { n: Math.min(TOP_N, ranked.length) })) + "</h3>";
      h += '<div class="rp-x"><table class="rp-t"><thead><tr><th>#</th><th>' + esc(t("col.name")) + "</th><th>" + esc(t("col.type")) + "</th><th>" + esc(t("col.district")) + "</th><th>" + esc(t("report.level")) +
        '</th><th class="num">' + esc(t("col.class")) + "</th><th>" + esc(t("col.runout")) + '</th><th class="num">' + esc(t("col.km")) + "</th>" +
        (hasVal ? '<th class="num">' + esc(t("report.damage_usd")) + "</th>" : "") + (hasPax ? '<th class="num">' + esc(t("report.casualties")) + "</th>" : "") + "</tr></thead><tbody>";
      ranked.slice(0, TOP_N).forEach(function (r, i) {
        var a = r.f.properties;
        var ro = window.App.zoneText("runout", a.runout_code);
        h += "<tr><td>" + (i + 1) + "</td><td>" + esc(window.Names.asset(a)) + "</td><td>" + esc(window.App.assetLabel(a.asset_type)) + "</td><td>" + esc(window.Names.unit(a.adm2)) +
          '</td><td><span class="lv l' + r.v.level + '">' + esc(t("level." + r.v.level)) + '</span></td><td class="num">' + esc(a.max_class) + "</td><td>" + esc(ro) +
          '</td><td class="num">' + (a.asset_type === "road" ? num(a.length_km, 2) : "") + "</td>" +
          (hasVal ? '<td class="num">' + (r.v.damage === null ? esc(t("na")) : num(r.v.damage)) + "</td>" : "") + (hasPax ? '<td class="num">' + (r.v.casualties === null ? esc(t("na")) : num(r.v.casualties, 2)) + "</td>" : "") + "</tr>";
      });
      h += "</tbody></table></div>";
      h += '<p class="note">' + esc(t("report.sources")) + "</p></div>";
      this.lastRanked = ranked;
      return h;
    },

    open: function () {
      if (this.area.kind === "bbox" && !this.area.bbox) { document.getElementById("r-drawnote").textContent = window.I18N.t("report.draw_first"); return; }
      document.getElementById("rv-body").innerHTML = this.build();
      document.body.classList.add("show-report");
      document.getElementById("reportView").focus();
    },
    close: function () { document.body.classList.remove("show-report"); document.getElementById("r-run").focus(); },

    csv: function () {
      var cols = ["rank", "asset_id", "label", "asset_type", "subtype", "name", "adm1", "adm2", "near_place", "near_km", "exposure_level", "max_class",
                  "in_runout_debris_flow", "in_runout_mudflow", "avalanche_code", "length_km", "value_usd", "people", "damage_usd", "casualties", "lon", "lat"];
      return window.Files.toCsv(cols, this.rank(this.features(), this.assumptions).map(function (r, i) {
        var a = Object.assign({}, r.f.properties), c = window.Names.anchor(r.f), n = window.Names.near[a.asset_id];
        if (n) { a.near_place = window.Names.place(n.p); a.near_km = Math.round(n.km * 10) / 10; }
        return Object.assign(a, { rank: i + 1, label: window.Names.asset(a), exposure_level: r.v.level, value_usd: r.v.value, people: r.v.people,
          damage_usd: r.v.damage, casualties: r.v.casualties, lon: c[0], lat: c[1] });
      }), window.I18N.commaDecimal());
    },

    download: function (kind) {
      var name = "tjk-exposure-report-" + new Date().toISOString().slice(0, 10);
      if (kind === "csv") { window.Files.save(name + ".csv", this.csv(), "text/csv;charset=utf-8"); return; }
      var css = "body{font-family:Arial,sans-serif;font-size:12px;color:#111;margin:24px}h2{font-size:18px}h3{font-size:14px;margin-top:18px}" +
        "table{border-collapse:collapse;width:100%;margin:6px 0}th,td{border:1px solid #bbb;padding:4px 6px;text-align:left}td.num,th.num{text-align:right}" +
        ".note{color:#333}.disc{border:1px solid #999;padding:6px 8px;margin:8px 0}.lv{font-weight:bold}";
      window.Files.save(name + ".html", '<!DOCTYPE html><html lang="' + window.I18N.lang + '"><head><meta charset="utf-8"><meta name="author" content="Oliver Fletcher-Burgess"><title>' +
        window.App.esc(window.I18N.t("report.title")) + "</title><style>" + css + "</style></head><body>" + document.getElementById("rv-body").innerHTML + "</body></html>", "text/html;charset=utf-8");
    }
  };
  window.Report = Report;
  if (typeof module !== "undefined") { module.exports = Report; }
})();
