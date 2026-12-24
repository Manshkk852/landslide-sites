/* records.js: the user's own dated events, and how well the map ranks them.
   Author: Oliver Fletcher-Burgess

   Records are kept in this browser (localStorage) and are never sent. The comparison reads the class images of the map.
   For each kind of event it takes the highest class within the position accuracy around every record, does the same for
   3,000 random points, and reports both side by side:
     share of records and of random points in each class
     AUC  chance that a record has a higher class than a random point (ties count half); 0.5 = no skill, 1 = perfect
     95 % interval from 1,000 resamples of the records
   Random points lie within 300 m of a road by default, because events are mostly reported where they hit a road or a
   settlement; comparing such records with the whole mountain area would make any map look good.
   The pure functions (parse, kind, stats, codeAt) are used by the page and by tests/records.test.js. */
(function () {
  "use strict";
  var STORE = "tjk-records-v1", MIN_N = 10, RANDOM_N = 3000, ROAD_M = 300;
  var KINDS = ["landslide", "debris_flow", "avalanche"];
  // column names and event words in the three languages; compared after lower-casing
  var COL = { lon: /^(lon|lng|long|longitude|x|долгота|тӯл|тул|дарозӣ)/, lat: /^(lat|latitude|y|широта|арз)/, date: /^(date|дата|сана|рӯз)/, type: /^(type|kind|hazard|тип|вид|навъ|намуд)/, note: /^(note|comment|name|примеч|коммент|эзоҳ|шарҳ)/ };
  var WORD = [["avalanche", /avalan|лавин|тарма/], ["debris_flow", /debris|mud ?flow|mudflow|flood|сел/], ["landslide", /landslide|slide|rock|ополз|обвал|ярч|кӯч/]];
  var LAYER = { landslide: { landslide: "susceptibility", debris_flow: "runout", avalanche: "avalanche" }, avalanche: { avalanche: "runout" } };

  function random(seed) {                                                // small repeatable generator, so that the same records give the same figures
    return function () { seed = (seed + 0x6D2B79F5) | 0; var t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  function merc(lat) { return Math.log(Math.tan(Math.PI / 4 + lat * Math.PI / 360)); }

  var Records = {
    rows: [], grids: {}, result: null, MIN_N: MIN_N,

    /* ------------------------------------------------------------ pure functions */
    kind: function (text) {
      var s = String(text || "").toLowerCase();
      return (WORD.filter(function (w) { return w[1].test(s); })[0] || [null])[0];
    },

    /* CSV text to records; "bad" counts lines without usable coordinates */
    parse: function (text, defaultKind) {
      var csv = window.Files.parseCsv(text), self = this, out = { rows: [], bad: 0 };
      if (!csv.rows.length) { throw new Error("columns"); }
      var head = csv.rows[0].map(function (h) { return h.trim().toLowerCase(); }), at = {};
      Object.keys(COL).forEach(function (k) { at[k] = head.findIndex(function (h) { return COL[k].test(h); }); });
      if (at.lon < 0 || at.lat < 0) { throw new Error("columns"); }
      var num = function (v) { var s = String(v || "").trim().replace(",", "."); return /^-?\d+(\.\d+)?$/.test(s) ? +s : null; };
      csv.rows.slice(1).forEach(function (r) {
        var lon = num(r[at.lon]), lat = num(r[at.lat]), get = function (k) { return at[k] < 0 ? "" : String(r[at[k]] || "").trim().slice(0, 200); };
        if (lon === null || lat === null || Math.abs(lon) > 180 || Math.abs(lat) > 85) { out.bad += 1; return; }
        out.rows.push({ lon: lon, lat: lat, date: get("date"), type: self.kind(get("type")) || defaultKind, note: get("note") });
      });
      return out;
    },

    /* highest class within r metres; null outside the mapped area. grid: { w, h, west, east, north, south, codes, mask } */
    codeAt: function (g, lon, lat, r) {
      var x = (lon - g.west) / (g.east - g.west) * g.w, y = (merc(g.north) - merc(lat)) / (merc(g.north) - merc(g.south)) * g.h;
      var i0 = Math.floor(x), j0 = Math.floor(y);
      if (i0 < 0 || j0 < 0 || i0 >= g.w || j0 >= g.h || (g.mask && !g.mask[j0 * g.w + i0])) { return null; }
      var m = 111320 * Math.cos(lat * Math.PI / 180) * (g.east - g.west) / g.w, k = Math.ceil(r / m), best = 0;   // metres per pixel
      for (var j = Math.max(0, j0 - k); j <= Math.min(g.h - 1, j0 + k); j++) {
        for (var i = Math.max(0, i0 - k); i <= Math.min(g.w - 1, i0 + k); i++) {
          var c = g.codes[j * g.w + i], dx = (i + 0.5 - x) * m, dy = (j + 0.5 - y) * m;
          if (c > best && (dx * dx + dy * dy <= r * r || (i === i0 && j === j0))) { best = c; }
        }
      }
      return best;
    },

    /* a, b: class codes of records and random points; top: highest code */
    stats: function (a, b, top, seed) {
      var n = a.length, ca = [], cb = [], c, i;
      for (c = 0; c <= top; c++) { ca.push(0); cb.push(0); }
      a.forEach(function (v) { ca[v] += 1; });
      b.forEach(function (v) { cb[v] += 1; });
      var beat = [], below = 0;                                          // for each class: share of random points it beats
      for (c = 0; c <= top; c++) { beat.push((below + cb[c] / 2) / b.length); below += cb[c]; }
      var mean = function (list) { return list.reduce(function (s, v) { return s + beat[v]; }, 0) / list.length; };
      var out = { n: n, records: ca, random: cb, randomN: b.length, auc: null, ci: null };
      if (n >= MIN_N) {
        var rnd = random(seed || 1), boot = [];
        for (i = 0; i < 1000; i++) {
          var s = 0;
          for (var k = 0; k < n; k++) { s += beat[a[Math.floor(rnd() * n)]]; }
          boot.push(s / n);
        }
        boot.sort(function (p, q) { return p - q; });
        out.auc = mean(a); out.ci = [boot[25], boot[974]];
      }
      return out;
    },

    /* ------------------------------------------------------------ class images */
    layerOf: function (kind) { return (LAYER[window.APP_CONFIG.site] || {})[kind]; },

    colours: function (id) {
      var m = window.App.manifest;
      if (id === "susceptibility") { return m.class_colors.map(function (c, i) { return [c, i + 1]; }); }
      if (id === "avalanche") { return [[m.avalanche_colors.minor, 1], [m.avalanche_colors.main, 2]]; }
      return [[m.runout_colors.mudflow, 1], [m.runout_colors.debris_flow, 2]];
    },

    grid: function (id) {
      var self = this, L = window.App.raster(id);
      if (this.grids[id]) { return Promise.resolve(this.grids[id]); }
      return new Promise(function (resolve, reject) {
        var img = new Image();
        img.onload = function () {
          var w = img.naturalWidth, h = img.naturalHeight, cv = document.createElement("canvas"), k = L.image.coordinates;
          cv.width = w; cv.height = h;
          var ctx = cv.getContext("2d", { willReadFrequently: true });
          ctx.drawImage(img, 0, 0);
          var d = ctx.getImageData(0, 0, w, h).data, codes = new Uint8Array(w * h), mask = new Uint8Array(w * h), map = {}, p;
          self.colours(id).forEach(function (c) { map[parseInt(c[0].slice(1), 16)] = c[1]; });
          for (p = 0; p < codes.length; p++) { if (d[4 * p + 3]) { codes[p] = map[(d[4 * p] << 16) | (d[4 * p + 1] << 8) | d[4 * p + 2]] || 0; } }
          var g = { w: w, h: h, west: k[0][0], east: k[1][0], north: k[0][1], south: k[2][1], codes: codes, mask: mask };
          // mapped area = the districts of the map; nothing outside it is compared
          ctx.clearRect(0, 0, w, h);
          ctx.beginPath();
          var a = window.App.data.adm2;
          (a ? a.features : []).forEach(function (f) {
            (f.geometry.type === "Polygon" ? [f.geometry.coordinates] : f.geometry.coordinates).forEach(function (poly) {
              poly.forEach(function (ring) {
                ring.forEach(function (c, i) {
                  ctx[i ? "lineTo" : "moveTo"]((c[0] - g.west) / (g.east - g.west) * w, (merc(g.north) - merc(c[1])) / (merc(g.north) - merc(g.south)) * h);
                });
                ctx.closePath();
              });
            });
          });
          ctx.fill("evenodd");
          d = ctx.getImageData(0, 0, w, h).data;
          for (p = 0; p < mask.length; p++) { mask[p] = a ? d[4 * p + 3] > 127 : 1; }
          self.grids = {}; self.grids[id] = g;                           // one image at a time: each takes about 25 MB
          resolve(g);
        };
        img.onerror = function () { reject(new Error(L.image.url)); };
        img.src = window.App.dataUrl(L.image.url);
      });
    },

    randomPoints: function (g, against, n) {
      var rnd = random(7), out = [], guard = 0;
      if (against === "roads") {
        var seg = [], sum = 0;
        window.App.data.roads.features.forEach(function (f) {
          if (window.Names.isPath(f.properties)) { return; }
          (f.geometry.type === "LineString" ? [f.geometry.coordinates] : f.geometry.coordinates).forEach(function (l) {
            for (var i = 1; i < l.length; i++) { sum += window.Names.dist(l[i - 1], l[i]); seg.push([sum, l[i - 1], l[i]]); }
          });
        });
        while (out.length < n && guard++ < n * 20 && seg.length) {
          var u = rnd() * sum, lo = 0, hi = seg.length - 1;
          while (lo < hi) { var mid = (lo + hi) >> 1; if (seg[mid][0] < u) { lo = mid + 1; } else { hi = mid; } }
          var t = rnd(), p = seg[lo][1], q = seg[lo][2], an = rnd() * 2 * Math.PI, r = Math.sqrt(rnd()) * ROAD_M, la = p[1] + t * (q[1] - p[1]);
          var pt = [p[0] + t * (q[0] - p[0]) + r * Math.cos(an) / (111320 * Math.cos(la * Math.PI / 180)), la + r * Math.sin(an) / 111320];
          if (this.codeAt(g, pt[0], pt[1], 0) !== null) { out.push(pt); }
        }
        return out;
      }
      while (out.length < n && guard++ < n * 50) {
        var lon = g.west + rnd() * (g.east - g.west), lat = g.south + rnd() * (g.north - g.south);
        if (this.codeAt(g, lon, lat, 0) !== null) { out.push([lon, lat]); }
      }
      return out;
    },

    run: function () {
      var self = this, against = document.getElementById("rec-against").value, acc = +document.getElementById("rec-acc").value, res = [];
      var job = Promise.resolve();
      KINDS.forEach(function (kind) {
        var id = self.layerOf(kind), mine = self.rows.filter(function (r) { return r.type === kind; });
        if (!mine.length) { return; }
        if (!id) { res.push({ kind: kind, none: true, n: mine.length }); return; }
        job = job.then(function () { return self.grid(id); }).then(function (g) {
          var codes = [];
          mine.forEach(function (r) { r.code = self.codeAt(g, r.lon, r.lat, acc); if (r.code !== null) { codes.push(id === "susceptibility" ? Math.max(1, r.code) : r.code); } });
          var top = id === "susceptibility" ? 5 : 2;
          var rnd = self.randomPoints(g, against, RANDOM_N).map(function (p) { var c = self.codeAt(g, p[0], p[1], acc); return id === "susceptibility" ? Math.max(1, c) : c; });
          res.push({ kind: kind, id: id, out: mine.length - codes.length, s: codes.length ? self.stats(codes, rnd, top) : null });
        });
      });
      return job.then(function () { self.result = { list: res, against: against, acc: acc }; self.render(); }, function (e) { console.warn(e.message); self.note("error.data"); });
    },

    /* ------------------------------------------------------------ page */
    save: function () { try { localStorage.setItem(STORE, JSON.stringify(this.rows.map(function (r) { return { lon: r.lon, lat: r.lat, date: r.date, type: r.type, note: r.note }; }))); } catch (e) {} },
    note: function (key, vars) { this.msg = key ? [key, vars] : null; document.getElementById("rec-note").textContent = key ? window.I18N.t(key, vars) : ""; },
    changed: function () { this.result = null; this.save(); this.render(); this.draw(); },

    init: function () {
      var self = this, $ = function (id) { return document.getElementById(id); };
      try { this.rows = (JSON.parse(localStorage.getItem(STORE) || "[]") || []).filter(function (r) { return typeof r.lon === "number" && typeof r.lat === "number" && KINDS.indexOf(r.type) >= 0; }); } catch (e) { this.rows = []; }
      $("rec-file").onchange = function () {
        var file = this.files && this.files[0], input = this;
        if (!file) { return; }
        file.text().then(function (txt) {
          try {
            var p = self.parse(txt, $("rec-type").value);
            self.rows = self.rows.concat(p.rows);
            self.changed();
            self.note("rec.loaded", { n: p.rows.length, bad: p.bad });
          } catch (e) { self.note("rec.err"); }
          input.value = "";
        });
      };
      $("rec-template").onclick = function () { window.Files.save("tjk-records-template.csv", window.Files.toCsv(["lon", "lat", "date", "type", "note"], [], window.I18N.commaDecimal()), "text/csv;charset=utf-8"); };
      $("rec-mark").onclick = function () { self.mark(); };
      $("rec-run").onclick = function () {
        if (!self.rows.length) { self.note("rec.none"); return; }
        self.note("rec.busy");
        self.run().then(function () { if (self.msg && self.msg[0] === "rec.busy") { self.note(null); } });
      };
      $("rec-save").onclick = function () {
        window.Files.save("tjk-records-" + new Date().toISOString().slice(0, 10) + ".csv", window.Files.toCsv(["lon", "lat", "date", "type", "note", "map_class"],
          self.rows.map(function (r) { return { lon: r.lon, lat: r.lat, date: r.date, type: r.type, note: r.note, map_class: r.code }; }), window.I18N.commaDecimal()), "text/csv;charset=utf-8");
      };
      $("rec-clear").onclick = function () { if (window.confirm(window.I18N.t("rec.clear_ask", { n: self.rows.length }))) { self.rows = []; self.note(null); self.changed(); } };
      this.render();
    },

    mark: function () {
      var self = this, map = window.App.map, phone = window.UI.phone();
      if (!map || window.App.drawing) { return; }
      window.App.drawing = true;                                         // the map click belongs to this tool until it is used
      if (phone) { window.UI.show("tools", false); }
      window.App.hint(window.I18N.t("rec.mark_hint"));
      map.getCanvas().style.cursor = "crosshair";
      map.once("click", function (e) {
        self.rows.push({ lon: +e.lngLat.lng.toFixed(5), lat: +e.lngLat.lat.toFixed(5), date: document.getElementById("rec-date").value, type: document.getElementById("rec-type").value, note: "" });
        window.App.hint("");
        map.getCanvas().style.cursor = "";
        setTimeout(function () { window.App.drawing = false; }, 0);
        if (phone) { window.UI.show("tools", true); }
        self.note(null);
        self.changed();
      });
    },

    draw: function () {
      var map = window.App.map;
      if (!map || !map.getStyle || !map.getSource) { return; }
      var gj = { type: "FeatureCollection", features: this.rows.map(function (r) { return { type: "Feature", properties: { type: r.type }, geometry: { type: "Point", coordinates: [r.lon, r.lat] } }; }) };
      try {
        if (map.getSource("own-records")) { map.getSource("own-records").setData(gj); return; }
        map.addSource("own-records", { type: "geojson", data: gj });
        map.addLayer({ id: "own-records", type: "circle", source: "own-records", paint: { "circle-radius": 6, "circle-color": "#ffe600", "circle-stroke-color": "#000", "circle-stroke-width": 2 } });
      } catch (e) { /* style not loaded yet: addLayers calls draw again */ }
    },

    render: function () {
      var t = function (k, v) { return window.I18N.t(k, v); }, num = function (v, d) { return window.I18N.num(v, d); }, esc = window.App.esc, self = this;
      var $ = function (id) { return document.getElementById(id); }, out = $("rec-out"), h = "";
      if (this.msg) { $("rec-note").textContent = t(this.msg[0], this.msg[1]); }
      $("rec-save").disabled = $("rec-clear").disabled = !this.rows.length;
      if (this.result) {
        this.result.list.forEach(function (r) {
          h += '<div class="subh">' + esc(t("rec." + r.kind)) + "</div>";
          if (r.none) { h += '<p class="note">' + esc(t("rec.nolayer")) + "</p>"; return; }
          if (!r.s) { h += '<p class="note">' + esc(t("rec.outside", { n: r.out })) + "</p>"; return; }
          var s = r.s, sus = r.id === "susceptibility", codes = sus ? [5, 4, 3, 2, 1] : [2, 1, 0];
          var hit = sus ? s.records[4] + s.records[5] : s.records[2], land = sus ? s.random[4] + s.random[5] : s.random[2];
          var flow = r.id === "avalanche" ? "avalanche" : "runout";
          h += "<p>" + esc(t(sus ? "rec.sum_class" : "rec.sum_zone", { x: num(hit), n: num(s.n), p: num(100 * hit / s.n), q: num(100 * land / s.randomN) })) + "</p>";
          h += '<div class="tablewrap"><table><thead><tr><th>' + esc(t("rec.col_class")) + '</th><th class="num">' + esc(t("rec.col_n")) + '</th><th class="num">' + esc(t("rec.col_rec")) + '</th><th class="num">' + esc(t("rec.col_rnd")) + "</th></tr></thead><tbody>";
          codes.forEach(function (c) {
            var name = sus ? '<span class="chip c' + c + '">' + c + "</span>" : (window.App.zoneChip(flow, c) || esc(t("rec.zone0")));
            h += "<tr><td>" + name + '</td><td class="num">' + num(s.records[c]) + '</td><td class="num">' + num(100 * s.records[c] / s.n) + ' %</td><td class="num">' + num(100 * s.random[c] / s.randomN) + " %</td></tr>";
          });
          h += "</tbody></table></div><p class=\"note\">" + esc(s.auc === null ? t("rec.few", { n: MIN_N }) : t("rec.auc", { a: window.I18N.fixed(s.auc, 2), lo: window.I18N.fixed(s.ci[0], 2), hi: window.I18N.fixed(s.ci[1], 2) })) +
            (r.out ? " " + esc(t("rec.outside", { n: r.out })) : "") + "</p>";
        });
        h += '<p class="note">' + esc(t("rec.how")) + "</p>";
      }
      out.innerHTML = h;
      $("rec-list").innerHTML = !this.rows.length ? "" : '<div class="subh">' + esc(t("rec.list", { n: num(this.rows.length) })) + "</div>" +
        this.rows.slice(-100).map(function (r, i) {
          var k = Math.max(0, self.rows.length - 100) + i;
          return '<div class="recrow"><button type="button" class="lk go" data-k="' + k + '">' + esc(t("rec." + r.type) + (r.date ? ", " + r.date : "")) + "</button><span>" + num(r.lat, 4) + ", " + num(r.lon, 4) +
            '</span><button type="button" class="px del" data-k="' + k + '" aria-label="' + esc(t("rec.delete")) + '">×</button></div>';
        }).reverse().join("");
      $("rec-list").querySelectorAll(".del").forEach(function (b) { b.onclick = function () { self.rows.splice(+b.getAttribute("data-k"), 1); self.changed(); }; });
      $("rec-list").querySelectorAll(".go").forEach(function (b) {
        b.onclick = function () { var r = self.rows[+b.getAttribute("data-k")]; if (window.UI.phone()) { window.UI.show("tools", false); } window.App.fitGeo([{ geometry: { type: "Point", coordinates: [r.lon, r.lat] } }]); };
      });
    }
  };
  window.Records = Records;
  if (typeof module !== "undefined") { module.exports = Records; }
})();
