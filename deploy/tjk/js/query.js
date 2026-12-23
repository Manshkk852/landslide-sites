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
      this.syncForm();
    },

    syncForm: function () {
      var hz = document.getElementById("q-hazard").value;
      document.getElementById("q-class").disabled = (hz === "debris_flow" || hz === "mudflow");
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
        return a.max_class >= p.minClass || a.in_runout_mudflow === true;      // "any"
      }).sort(function (x, y) {
        var a = x.properties, b = y.properties;
        return (b.max_class - a.max_class) || (b.runout_code - a.runout_code) || String(a.name).localeCompare(String(b.name));
      });
    },

    run: function () {
      var p = this.params();
      var rows = this.filter(window.App.allAssets(), p);
      this.last = { params: p, rows: rows };
      window.App.setHighlight(rows.map(function (f) { return f.properties.asset_id; }));
      this.render();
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

    render: function () {
      var body = document.getElementById("resBody"), cnt = document.getElementById("resCount"), csv = document.getElementById("csvBtn");
      var esc = window.App.esc;
      if (!this.last) {
        body.innerHTML = '<div class="empty">' + esc(t("results.empty")) + "</div>";
        cnt.textContent = "";
        csv.disabled = true;
        return;
      }
      var rows = this.last.rows, s = this.stats();
      cnt.textContent = t("results.count", { n: num(rows.length) });
      csv.disabled = rows.length === 0;
      if (!rows.length) { body.innerHTML = '<div class="empty">' + esc(t("results.none")) + "</div>"; return; }
      var h = '<div class="tablewrap"><table><thead><tr><th>' + esc(t("col.name")) + "</th><th>" + esc(t("col.type")) + "</th><th>" +
        esc(t("col.district")) + '</th><th class="num">' + esc(t("col.class")) + "</th><th>" + esc(t("col.runout")) + '</th><th class="num">' + esc(t("col.km")) + "</th></tr></thead><tbody>";
      rows.slice(0, MAX_ROWS).forEach(function (f, i) {
        var a = f.properties;
        var ro = a.in_runout_debris_flow ? '<span class="chip df">' + esc(t("runout.df")) + "</span>" :
                 (a.in_runout_mudflow ? '<span class="chip mf">' + esc(t("runout.mf")) + "</span>" : "");
        h += '<tr class="row" tabindex="0" data-i="' + i + '"><td>' + esc(window.Names.asset(a)) + "</td><td>" + esc(window.App.assetLabel(a.asset_type)) +
          "</td><td>" + esc(window.Names.unit(a.adm2)) + '</td><td class="num"><span class="chip c' + a.max_class + '">' + a.max_class + "</span></td><td>" + ro +
          '</td><td class="num">' + (a.length_km !== undefined && a.length_km !== null ? num(a.length_km, 2) : "") + "</td></tr>";
      });
      h += "</tbody></table></div>";
      var note = t("results.summary", { n: num(s.count), km: num(s.road_km, 1), kmx: num(s.road_km_exposed, 1) });
      if (rows.length > MAX_ROWS) { note += " " + t("results.truncated", { n: num(MAX_ROWS) }); }
      h += '<div class="note">' + esc(note) + "</div>";
      body.innerHTML = h;
      body.querySelectorAll("tr.row").forEach(function (tr) {
        tr.onclick = function () {
          var f = rows[+tr.getAttribute("data-i")];
          window.App.fitGeo([f]);
          document.body.classList.remove("show-dock");
          window.App.showPopup(window.Names.anchor(f), f.properties);
        };
        tr.onkeydown = function (e) { if (e.key === "Enter") { e.preventDefault(); tr.onclick(); } };   // without preventDefault the same key press closes the popup
      });
    },

    csv: function () {
      var cols = ["asset_id", "label", "asset_type", "subtype", "name", "adm1", "adm2", "near_place", "near_km", "max_class", "runout_code",
                  "in_runout_debris_flow", "in_runout_mudflow", "exposed", "length_km",
                  "length_km_exposed", "length_km_runout", "capacity_mw", "source", "lon", "lat"];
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
