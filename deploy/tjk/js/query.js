/* query.js: structured query form (replaces the LLM chat of SatGPT-Volcano).
   Author: Oliver Fletcher-Burgess
   Filters the per-asset exposure attributes in the browser, lists the matches,
   highlights them on the map and offers a CSV download. */
(function () {
  "use strict";
  var t = function (k, v) { return window.I18N.t(k, v); };
  var num = function (v, d) { return window.I18N.num(v, d); };
  var MAX_ROWS = 500;

  var Query = {
    last: null,        // { params, rows }

    init: function () {
      var self = this;
      document.getElementById("queryForm").addEventListener("submit", function (e) { e.preventDefault(); self.run(); });
      document.getElementById("resetQuery").onclick = function () { self.reset(); };
      document.getElementById("csvBtn").onclick = function () { self.downloadCsv(); };
      document.getElementById("q-hazard").onchange = function () { self.syncForm(); };
      // the avalanche map has its paths in the runout column
      if (!window.App.raster("avalanche")) { this.COLS = this.COLS.filter(function (c) { return c[0] !== "col.avalanche"; }); }
      this.syncForm();
    },

    syncForm: function () {
      var hz = document.getElementById("q-hazard").value;
      document.getElementById("q-class").disabled = hz !== "any" && hz !== "susceptibility";
    },

    params: function () {
      return {
        region: document.getElementById("q-region").value,
        asset: document.getElementById("q-asset").value,
        hazard: document.getElementById("q-hazard").value,
        minClass: +document.getElementById("q-class").value
      };
    },

    /* Pure filter: used by the UI and by the automated tests. */
    filter: function (features, p) {
      var kind = p.region ? p.region.split(":")[0] : "", name = p.region ? p.region.slice(kind.length + 1) : "";
      return features.filter(function (f) {
        var a = f.properties;
        if (p.asset === "motor") { if (a.asset_type !== "road" || window.Names.isPath(a)) { return false; } }
        else if (p.asset !== "all" && a.asset_type !== p.asset) { return false; }
        if (kind === "adm1" && a.adm1 !== name) { return false; }
        if (kind === "adm2" && a.adm2 !== name) { return false; }
        if (p.hazard === "susceptibility") { return a.max_class >= p.minClass; }
        if (p.hazard === "debris_flow") { return a.in_runout_debris_flow === true; }
        if (p.hazard === "mudflow") { return a.in_runout_mudflow === true; }
        if (p.hazard === "avalanche") { return a.avalanche_code === 2; }
        if (p.hazard === "avalanche_any") { return a.avalanche_code >= 1; }
        return a.max_class >= p.minClass || a.runout_code >= 2;                // "any": the same rule as "exposed"
      }).sort(function (x, y) {
        var a = x.properties, b = y.properties;
        return (b.max_class - a.max_class) || (b.runout_code - a.runout_code) || String(a.name).localeCompare(String(b.name));
      });
    },

    run: function () {
      var p = this.params();
      var rows = this.filter(window.App.allAssets(), p);
      this.last = { params: p, rows: rows };
      this.sort = null;
      window.App.setHighlight(rows.map(function (f) { return f.properties.asset_id; }));
      this.render();
      window.UI.show("table", true);
      if (rows.length) { window.App.fitGeo(rows); }
      if (window.LLM) { window.LLM.refresh(); }
    },

    reset: function () {
      document.getElementById("queryForm").reset();
      document.getElementById("q-region").value = "";
      this.syncForm();
      this.last = null;
      window.App.setHighlight([]);
      this.render();
      document.getElementById("aiOut").innerHTML = "";
      if (window.LLM) { window.LLM.refresh(); }
    },

    stats: function () {
      var rows = this.last ? this.last.rows : [], s = { count: rows.length, by_type: {}, road_km: 0, road_km_exposed: 0 };
      rows.forEach(function (f) {
        var a = f.properties;
        s.by_type[a.asset_type] = (s.by_type[a.asset_type] || 0) + 1;
        if (a.asset_type === "road") { s.road_km += a.length_km || 0; s.road_km_exposed += a.length_km_exposed || 0; }
      });
      s.road_km = Math.round(s.road_km * 100) / 100;
      s.road_km_exposed = Math.round(s.road_km_exposed * 100) / 100;
      return s;
    },

    COLS: [
      ["col.name", function (a) { return window.Names.asset(a); }],
      ["col.type", function (a) { return window.App.assetLabel(a.asset_type); }],
      ["col.district", function (a) { return window.Names.unit(a.adm2); }],
      ["popup.near", function (a) { return window.Names.nearText(a); }],
      ["col.class", function (a) { return +a.max_class; }, "num"],
      ["col.runout", function (a) { return window.App.zoneText("runout", a.runout_code); }],
      ["col.avalanche", function (a) { return window.App.zoneText("avalanche", a.avalanche_code); }],
      ["col.km", function (a) { return a.length_km === undefined || a.length_km === null ? null : +a.length_km; }, "num"]],

    /* Sorts the result itself, so that the CSV has the order of the table. */
    sortBy: function (i) {
      var dir = this.sort && this.sort.i === i ? -this.sort.dir : 1, get = this.COLS[i][1];
      this.sort = { i: i, dir: dir };
      this.last.rows = this.last.rows.map(function (f) { return { f: f, v: get(f.properties) }; }).sort(function (x, y) {
        var a = x.v, b = y.v, ea = a === null || a === "", eb = b === null || b === "";
        if (ea || eb) { return ea - eb; }                                // empty cells stay at the end in both directions
        return dir * (typeof a === "number" ? a - b : String(a).localeCompare(String(b), undefined, { numeric: true }));
      }).map(function (x) { return x.f; });
      this.render();
      document.querySelectorAll("#resBody th button")[i].focus();
    },

    render: function () {
      var body = document.getElementById("resBody"), cnt = document.getElementById("resCount"), csv = document.getElementById("csvBtn"), self = this;
      var esc = window.App.esc;
      csv.disabled = !this.last || !this.last.rows.length;
      if (!this.last) { body.innerHTML = '<div class="empty">' + esc(t("results.noquery")) + "</div>"; cnt.textContent = ""; return; }
      var rows = this.last.rows, s = this.stats();
      if (!rows.length) { body.innerHTML = '<div class="empty">' + esc(t("results.none")) + "</div>"; cnt.textContent = t("results.count", { n: 0 }); return; }
      cnt.textContent = t("results.summary", { n: num(s.count), km: num(s.road_km, 1), kmx: num(s.road_km_exposed, 1) }) +
        (rows.length > MAX_ROWS ? " " + t("results.truncated", { n: num(MAX_ROWS) }) : "");
      var h = '<table class="att"><thead><tr>' + this.COLS.map(function (c, i) {
        var on = self.sort && self.sort.i === i;
        return '<th class="' + (c[2] || "") + '"' + (on ? ' aria-sort="' + (self.sort.dir > 0 ? "ascending" : "descending") + '"' : "") + '><button type="button">' + esc(t(c[0])) + "</button></th>";
      }).join("") + "</tr></thead><tbody>";
      rows.slice(0, MAX_ROWS).forEach(function (f, i) {
        var a = f.properties;
        h += '<tr class="row" tabindex="0" data-i="' + i + '">' + self.COLS.map(function (c) {
          var v = c[1](a), x = v === null ? "" : (typeof v === "number" ? num(v, 2) : esc(v));
          if (c[0] === "col.class") { x = '<span class="chip c' + v + '">' + v + "</span>"; }
          if (c[0] === "col.runout") { x = window.App.zoneChip("runout", a.runout_code); }
          if (c[0] === "col.avalanche") { x = window.App.zoneChip("avalanche", a.avalanche_code); }
          return '<td class="' + (c[2] || "") + '">' + x + "</td>";
        }).join("") + "</tr>";
      });
      body.innerHTML = h + "</tbody></table>";
      body.querySelectorAll("th button").forEach(function (b, i) { b.onclick = function () { self.sortBy(i); }; });
      body.querySelectorAll("tr.row").forEach(function (tr) {
        tr.onclick = function () {
          var f = rows[+tr.getAttribute("data-i")];
          body.querySelectorAll("tr.sel").forEach(function (x) { x.classList.remove("sel"); });
          tr.classList.add("sel");
          if (window.UI.phone()) { window.UI.show("table", false); }     // the sheet would cover the asset
          window.App.fitGeo([f]);
          window.App.showPopup(window.Names.anchor(f), f.properties);
        };
        tr.onkeydown = function (e) { if (e.key === "Enter") { e.preventDefault(); tr.onclick(); } };   // without preventDefault the same key press closes the popup
      });
    },

    csv: function () {
      var cols = ["asset_id", "label", "asset_type", "subtype", "name", "adm1", "adm2", "near_place", "near_km", "max_class", "runout_code",
                  "in_runout_debris_flow", "in_runout_mudflow", "avalanche_code", "exposed", "length_km",
                  "length_km_exposed", "length_km_runout", "length_km_avalanche", "capacity_mw", "source", "lon", "lat"];
      return window.Files.toCsv(cols, (this.last ? this.last.rows : []).map(function (f) {
        var a = Object.assign({}, f.properties), c = window.Names.anchor(f), n = window.Names.near[a.asset_id];
        a.label = window.Names.asset(a); a.lon = c[0]; a.lat = c[1];
        if (n) { a.near_place = window.Names.place(n.p); a.near_km = Math.round(n.km * 10) / 10; }
        return a;
      }), window.I18N.commaDecimal());
    },

    downloadCsv: function () {
      window.Files.save("tjk-query-" + new Date().toISOString().slice(0, 10) + ".csv", this.csv(), "text/csv;charset=utf-8");
    }
  };
  window.Query = Query;
})();
