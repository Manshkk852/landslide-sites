/* app.js: data loading, map, layer control, legend, popups, district summary.
   Author: Oliver Fletcher-Burgess
   Plain script, no build step. Depends on MapLibre GL JS (global mapboxgl), config.js, i18n.js and names.js. */
(function () {
  "use strict";
  var CFG = window.APP_CONFIG || {};
  var t = function (k, v) { return window.I18N.t(k, v); };
  var num = function (v, d) { return window.I18N.num(v, d); };

  var ASSET_COLORS = { hospital: "#c51b7d", clinic: "#de77ae", school: "#1b7837", bridge: "#4d4d4d", energy: "#008b8b" };
  var BLANK_STYLE = { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#e8e6e0" } }] };
  var DETAIL_ZOOM = 11;                                                  // from here one 30 m cell is about one pixel or larger
  var LAYER_IDS = {
    susceptibility: ["r-susceptibility", "o-susceptibility"], runout: ["r-runout", "o-runout"], relief: ["relief"],
    published: ["r-published", "o-published"], avalanche: ["r-avalanche", "o-avalanche"], deposits: ["r-deposits", "o-deposits"],
    roads: ["hl-roads", "roads-case", "roads", "paths"], facilities: ["facilities", "bridges", "hl-points"],
    places: ["places"], adm2: ["adm1-line", "adm2-fill", "adm2-line", "adm2-sel"], inventory: ["inventory", "inventory-fill", "inventory-line"]
  };

  var RASTERS = ["published", "susceptibility", "runout", "avalanche", "deposits"];   // drawing order, lowest first
  var CLICKABLE = ["facilities", "bridges", "roads", "paths"];
  var IS_PATH = ["in", ["get", "subtype"], ["literal", ["path", "footway", "steps", "cycleway", "bridleway", "pedestrian"]]];

  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  var App = {
    cfg: CFG, manifest: null, summary: null, map: null, popup: null,
    data: { facilities: null, roads: null, adm2: null, adm1: null, inventory: null, places: null, names: null },
    state: {
      base: "outdoors", district: "",
      classes: { 1: false, 2: true, 3: true, 4: true, 5: true },
      visible: Object.assign({ susceptibility: true, runout: false, avalanche: false, deposits: false, published: false, relief: true, roads: true, facilities: true, adm2: true, places: true, inventory: false }, CFG.visible),
      opacity: { susceptibility: 70, published: 70, runout: 70, avalanche: 70, deposits: 100, roads: 100 },
      highlight: []
    },
    esc: esc,

    dataUrl: function (name) { return (CFG.dataBaseUrl || "./data/") + name; },

    start: function () {
      var self = this;
      window.I18N.init(CFG.defaultLang).then(function () { return self.loadData(); }).then(function () {
        window.Names.init(self.data.places, self.data.names, self.allAssets());
        self.buildUi();
        window.I18N.onChange(function () { self.refreshText(); });
        self.refreshText();
        if (window.Query) { window.Query.init(); }
        if (window.LLM) { window.LLM.init(); }
        if (window.Report) { window.Report.init(); }
        if (window.Records) { window.Records.init(); }
        self.initMap();
        window.UI.status();
        window.UI.firstVisit();
        if (window.Offline) { window.Offline.register(); }
        window.__APP_READY__ = true;
      }).catch(function (err) {
        console.error(err);
        self.mapMessage(t("error.data") + " (" + (err && err.message ? err.message : err) + ")");
        window.__APP_READY__ = "error";
      });
    },

    fetchJson: function (name) {
      return fetch(this.dataUrl(name)).then(function (r) {
        if (!r.ok) { throw new Error(name + " HTTP " + r.status); }
        return r.json();
      });
    },

    loadData: function () {
      var self = this;
      return this.fetchJson("manifest.json").then(function (m) {
        self.manifest = m;
        var v = m.vectors || {};
        var jobs = [self.fetchJson(m.summary).then(function (s) { self.summary = s; })];
        ["facilities", "roads", "adm2", "adm1", "inventory"].forEach(function (k) {
          if (v[k]) { jobs.push(self.fetchJson(v[k]).then(function (g) { self.data[k] = g; })); }
        });
        // names are an addition: the map must still work if these two files are absent
        [["places", "places.geojson"], ["names", "names.json"]].forEach(function (x) {
          jobs.push(self.fetchJson(x[1]).then(function (g) { self.data[x[0]] = g; }, function (e) { console.warn(e.message); }));
        });
        return Promise.all(jobs);
      });
    },

    /* ---------------------------------------------------------------- assets */
    allAssets: function () {
      var a = [];
      ["facilities", "roads"].forEach(function (k) {
        if (App.data[k]) { a = a.concat(App.data[k].features); }
      });
      return a;
    },
    assetLabel: function (type) { return t("assettype." + type); },

    /* ---------------------------------------------------------------- UI */
    layerDefs: function () {                                             // drawing order, topmost first
      var a = [{ id: "places", key: "layer.places" }, { id: "facilities", key: "layer.facilities", open: true }, { id: "roads", key: "layer.roads", open: true, slider: true },
        { id: "adm2", key: "layer.adm2" }];
      if (this.data.inventory) { a.push({ id: "inventory", key: "layer.inventory" }); }
      if (this.raster("deposits")) { a.push({ id: "deposits", key: "layer.deposits" }); }
      if (this.raster("avalanche")) { a.push({ id: "avalanche", key: "layer.avalanche", open: true, slider: true }); }
      a.push({ id: "runout", key: "layer.runout", open: true, slider: true }, { id: "susceptibility", key: "layer.susceptibility", open: true, slider: true });
      if (this.raster("published")) { a.push({ id: "published", key: "layer.published", slider: true }); }
      a.push({ id: "relief", key: "layer.relief" });
      return a;
    },
    raster: function (id) { return (this.manifest.layers || []).filter(function (x) { return x.id === id; })[0]; },

    buildUi: function () {
      var self = this;
      var box = document.getElementById("layerRows");
      box.innerHTML = "";
      this.layerDefs().forEach(function (d) {
        var el = document.createElement("div"), v = self.state.visible[d.id];
        el.className = "ly" + (d.open ? " open" : "");
        el.innerHTML = '<div class="ly-h"><button type="button" class="tw" aria-expanded="' + !!d.open + '" data-name="' + d.key + '"></button>' +
          '<input type="checkbox" id="L-' + d.id + '"' + (v ? " checked" : "") + '><label for="L-' + d.id + '" data-i18n="' + d.key + '"></label></div>' +
          '<div class="ly-b"><div id="S-' + d.id + '"></div>' + (d.slider ? '<div class="slider"><label for="o-' + d.id + '" data-i18n="layers.opacity"></label><input type="range" id="o-' + d.id +
            '" min="0" max="100" value="' + self.state.opacity[d.id] + '"><span id="o-' + d.id + '-v">' + self.state.opacity[d.id] + "%</span></div>" : "") + "</div>";
        box.appendChild(el);
        var tw = el.querySelector(".tw");
        tw.onclick = function () { tw.setAttribute("aria-expanded", String(el.classList.toggle("open"))); };
        el.querySelector("#L-" + d.id).onchange = function () { self.state.visible[d.id] = this.checked; self.applyState(); };
        if (d.slider) {
          el.querySelector("input[type=range]").oninput = function () {
            self.state.opacity[d.id] = +this.value;
            document.getElementById("o-" + d.id + "-v").textContent = this.value + "%";
            self.applyState();
          };
        }
      });
      document.getElementById("findForm").addEventListener("submit", function (e) { e.preventDefault(); self.findPlace(); });
      document.getElementById("d-select").onchange = function () { self.selectDistrict(this.value, true); };
    },

    findPlace: function () {
      var hit = window.Names.find(document.getElementById("find-in").value);
      document.getElementById("find-note").textContent = hit ? "" : t("find.none");
      if (!hit || !this.map) { return; }
      this.fitGeo([hit]);
    },

    /* Rebuild every piece of text that is not a static data-i18n element. */
    refreshText: function () {
      var self = this, s = this.summary;
      window.I18N.apply(document);
      var draft = window.I18N.unreviewed[window.I18N.lang] > 0;
      var b = document.getElementById("synthBanner");
      if (this.manifest.synthetic || draft) {
        b.style.display = "";
        b.innerHTML = esc(this.manifest.synthetic ? t("banner.synthetic") + " " : "") + (draft ? esc(t("banner.unreviewed")) +
          ' <a href="' + b.getAttribute("data-review") + "?check=" + window.I18N.lang + '">' + esc(t("banner.review_link")) + "</a>" : "");
              } else {
        b.style.display = "none";
      }
      if (this.popup) { this.popup.remove(); this.popup = null; }      // popup text is language-specific
      var list = document.getElementById("find-list");
      list.innerHTML = window.Names.places.map(function (p) { return window.Names.place(p.properties); })
        .filter(function (n, i, a) { return a.indexOf(n) === i; }).sort(function (a, c) { return a.localeCompare(c); })
        .map(function (n) { return '<option value="' + esc(n) + '"></option>'; }).join("");
      if (this.map && this.map.getLayer("places")) { this.map.setLayoutProperty("places", "text-field", this.placeLabel()); }
      // region and district selects: the value keeps the name used in the data, the label is translated
      var unit = function (u) { return window.Names.unit(u.name); };
      function units(kind) {
        return s[kind].slice().sort(function (a, c) { return unit(a).localeCompare(unit(c)); }).map(function (u) {
          return '<option value="' + kind + ":" + esc(u.name) + '">' + esc(unit(u)) + "</option>";
        }).join("");
      }
      function fill(sel, withAll) {
        var cur = sel.value, html = withAll ? '<option value="">' + esc(t("query.allarea")) + "</option>" : '<option value="">' + esc(t("district.choose")) + "</option>";
        html += '<optgroup label="' + esc(t("query.adm1")) + '">' + units("adm1") + "</optgroup>";
        html += '<optgroup label="' + esc(t("query.adm2")) + '">' + units("adm2") + "</optgroup>";
        sel.innerHTML = html;
        sel.value = cur;
      }
      fill(document.getElementById("q-region"), true);
      fill(document.getElementById("d-select"), false);
      if (!this.state.district && s.adm2.length) {
        var pilot = s.adm2.filter(function (u) { return u.name === self.manifest.pilot_adm2; })[0] || s.adm2[0];
        this.state.district = "adm2:" + pilot.name;
      }
      document.getElementById("d-select").value = this.state.district;
      this.renderLegend();
      this.renderDistrict();
      if (window.Query) { window.Query.render(); }
      if (window.LLM) { window.LLM.refresh(); }
      if (window.Records) { window.Records.render(); }
      if (window.UI) { window.UI.status(); }
    },

    fullExtent: function () {
      var b = this.manifest.bounds;
      if (this.map) { this.map.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 24, duration: 600 }); }
    },

    renderLegend: function () {
      var self = this, m = this.manifest, put = function (id, h) { var el = document.getElementById("S-" + id); if (el) { el.innerHTML = h; } };
      var li = function (sw, text) { return '<div class="li">' + sw + "<span>" + esc(text) + "</span></div>"; };
      var box = function (c) { return '<span class="sw" style="background:' + c + '"></span>'; };
      var dot = function (c, ring) { return '<span class="dot" style="background:' + c + (ring ? ";border-color:" + ring : "") + '"></span>'; };
      var line = function (c, extra) { return '<span class="ln" style="border-color:' + c + (extra || "") + '"></span>'; };
      var note = function (k) { return '<div class="note">' + esc(t(k)) + "</div>"; };
      put("places", li('<span class="ab">Aa</span>', t("layer.places")));
      put("facilities", Object.keys(ASSET_COLORS).map(function (k) { return li(dot(ASSET_COLORS[k]), t("assettype." + k)); }).join("") +
        li(dot("#fff", "#000"), t("legend.exposed")) + li(dot("transparent", "#00c5ff"), t("legend.highlight")) + note("legend.scale"));
      put("roads", [5, 4, 3, 2, 1].map(function (c) { return li(line(m.class_colors[c - 1]), t("class." + c)); }).join(""));
      put("adm2", li(line("#6e6e6e", ";border-top-width:2px"), t("layer.adm2")));
      put("inventory", li(dot("#000", "#fff"), t("layer.inventory")));
      put("runout", li(box(m.runout_colors.debris_flow), t("legend.debris_flow")) + li(box(m.runout_colors.mudflow), t("legend.mudflow")));
      if (m.avalanche_colors) { put("avalanche", li(box(m.avalanche_colors.main), t("legend.ava_main")) + li(box(m.avalanche_colors.minor), t("legend.ava_other"))); }
      if (m.deposit_colors) { put("deposits", li(box(m.deposit_colors.often), t("legend.dep_often")) + li(box(m.deposit_colors.some), t("legend.dep_some")) + note("legend.dep_note")); }
      put("published", [5, 4, 3, 2].map(function (c) { return li(box(m.class_colors[c - 1]), t("class." + c)); }).join("") + note("legend.published"));
      put("relief", li('<span class="sw" style="background:linear-gradient(135deg,#fff,#777)"></span>', "Copernicus GLO-30"));
      var filt = this.classFilterAvailable(), h = "";
      for (var c = 5; c >= 1; c--) {
        h += filt && c > 1 ? '<div class="li"><input type="checkbox" class="clsf" id="clsf-' + c + '" data-c="' + c + '"' + (this.state.classes[c] ? " checked" : "") + ">" + box(m.class_colors[c - 1]) +
          '<label for="clsf-' + c + '">' + esc(t("class." + c)) + "</label></div>" : li(box(m.class_colors[c - 1]), t("class." + c) + (c === 1 ? " " + t("legend.notdrawn") : ""));
      }
      put("susceptibility", h + (filt ? note("legend.classfilter") : "") + note("legend.average"));
      document.querySelectorAll("#layerRows input.clsf").forEach(function (el) {
        el.onchange = function () { self.state.classes[+el.getAttribute("data-c")] = el.checked; self.filterClasses(); };
      });
      document.querySelectorAll("#layerRows .tw").forEach(function (el) { el.setAttribute("aria-label", t("ui.symbols", { n: t(el.getAttribute("data-name")) })); });
    },

    /* Zoomed out, one screen pixel covers about 50 cells. Drawing the full image there shows an arbitrary cell and reads as
       noise, so a copy averaged over 4 x 4 cells is drawn instead. Halving twice gives an exact average in every browser. */
    shrink: function (img, w, h) {
      var src = img, cv = null;
      for (var i = 0; i < 2; i++) {
        w = Math.max(1, Math.round(w / 2)); h = Math.max(1, Math.round(h / 2));
        cv = document.createElement("canvas");
        cv.width = w; cv.height = h;
        cv.getContext("2d").drawImage(src, 0, 0, w, h);
        src = cv;
      }
      return cv.toDataURL("image/png");
    },

    addOverviews: function (before) {
      var self = this, map = this.map;
      if ((CFG.rasterMode || "image") !== "image") { return; }
      this.manifest.layers.forEach(function (L) {
        var img = new Image();
        img.onload = function () {
          if (map.getSource("o-" + L.id)) { return; }
          map.addSource("o-" + L.id, { type: "image", url: self.shrink(img, img.naturalWidth, img.naturalHeight), coordinates: L.image.coordinates });
          map.addLayer({ id: "o-" + L.id, type: "raster", source: "o-" + L.id, maxzoom: DETAIL_ZOOM, paint: { "raster-resampling": "linear", "raster-fade-duration": 0 } }, "r-" + L.id);
          map.setLayerZoomRange("r-" + L.id, DETAIL_ZOOM, 24);
          self.applyState();
        };
        img.onerror = function () { console.warn("overview not built:", L.id); };   // the full image stays visible at every zoom
        img.src = self.dataUrl(L.image.url);
      });
    },

    /* Per-class display filter for the susceptibility image: recolours a copy of the palette PNG in a canvas
       (classes switched off become transparent). Only for image overlays; tiled modes show all classes. */
    classFilterAvailable: function () {
      var L = (this.manifest.layers || []).filter(function (x) { return x.id === "susceptibility"; })[0];
      return !!(L && L.image && (CFG.rasterMode || "image") === "image" && typeof document.createElement("canvas").getContext === "function");
    },

    filterClasses: function () {
      var self = this, map = this.map;
      var L = (this.manifest.layers || []).filter(function (x) { return x.id === "susceptibility"; })[0];
      if (!map || !L) { return; }
      var ready = false;
      try { ready = !!map.getStyle() && !!map.getSource("r-susceptibility"); } catch (e) { ready = false; }
      if (!ready) { map.once("idle", function () { self.filterClasses(); }); return; }  // style still loading
      var apply = function () {
        var o = self._susOrig, out = new ImageData(new Uint8ClampedArray(o.data), o.width, o.height), d = out.data;
        var off = self.manifest.class_colors.map(function (hex, i) {
          return self.state.classes[i + 1] ? null : [parseInt(hex.substr(1, 2), 16), parseInt(hex.substr(3, 2), 16), parseInt(hex.substr(5, 2), 16)];
        }).filter(Boolean);
        if (off.length) {
          for (var p = 0; p < d.length; p += 4) {
            if (!d[p + 3]) { continue; }
            for (var k = 0; k < off.length; k++) {
              if (d[p] === off[k][0] && d[p + 1] === off[k][1] && d[p + 2] === off[k][2]) { d[p + 3] = 0; break; }
            }
          }
        }
        self._susCtx.putImageData(out, 0, 0);
        map.getSource("r-susceptibility").updateImage({ url: self._susCanvas.toDataURL("image/png"), coordinates: L.image.coordinates });
        if (map.getSource("o-susceptibility")) {
          map.getSource("o-susceptibility").updateImage({ url: self.shrink(self._susCanvas, out.width, out.height), coordinates: L.image.coordinates });
        }
      };
      if (this._susOrig) { apply(); return; }
      var img = new Image();
      img.onload = function () {
        var cv = document.createElement("canvas");
        cv.width = img.naturalWidth; cv.height = img.naturalHeight;
        var ctx = cv.getContext("2d", { willReadFrequently: true });
        ctx.drawImage(img, 0, 0);
        self._susCanvas = cv; self._susCtx = ctx;
        self._susOrig = ctx.getImageData(0, 0, cv.width, cv.height);
        apply();
      };
      img.onerror = function () { console.warn("class filter: image not loaded"); };
      img.src = this.dataUrl(L.image.url);
    },

    /* Short instruction over the map; an empty text hides it. */
    hint: function (text) {
      var el = document.getElementById("maphint");
      el.textContent = text;
      el.style.display = text ? "block" : "none";
    },

    /* ---------------------------------------------------------------- district summary */
    findUnit: function (value) {
      if (!value) { return null; }
      var kind = value.split(":")[0], name = value.slice(kind.length + 1);
      var list = this.summary[kind] || [];
      for (var i = 0; i < list.length; i++) { if (list[i].name === name) { return { kind: kind, unit: list[i] }; } }
      return null;
    },

    selectDistrict: function (value, fly) {
      this.state.district = value;
      document.getElementById("d-select").value = value;
      this.renderDistrict();
      this.applyState();
      var hit = this.findUnit(value);
      if (fly && hit && hit.kind === "adm2" && this.map && this.data.adm2) {
        var f = this.data.adm2.features.filter(function (x) { return x.properties.name === hit.unit.name; })[0];
        if (f) { this.fitGeo([f]); }
      }
    },

    renderDistrict: function () {
      var el = document.getElementById("districtBody"), hit = this.findUnit(this.state.district);
      if (!hit) { el.innerHTML = '<div class="empty" style="margin-top:8px">' + esc(t("district.none")) + "</div>"; return; }
      var u = hit.unit, h = "", P = u.population, F = u.facilities, B = u.buildings, km = " " + esc(t("unit.km")) + "</span>";
      if (hit.kind === "adm2" && u.coverage_share < 0.98) {
        h += '<div class="note"><b>' + esc(t("district.partial", { pct: num(u.coverage_share * 100) })) + "</b></div>";
      }
      h += '<div class="subh">' + esc(t("district.roads")) + "</div>";
      h += '<div class="tablewrap"><table><thead><tr><th>' + esc(t("district.roadclass")) + "</th>";
      for (var c = 1; c <= 5; c++) { h += '<th class="num"><span class="chip c' + c + '">' + c + "</span></th>"; }
      h += "</tr></thead><tbody>";
      ["primary", "secondary", "tertiary", "other"].forEach(function (g) {
        h += "<tr><td>" + esc(t("roadgroup." + g)) + "</td>";
        for (var c = 1; c <= 5; c++) { h += '<td class="num">' + num(u.road_km[g][String(c)], 1) + "</td>"; }
        h += "</tr>";
      });
      h += "</tbody></table></div>";
      h += '<div class="kv"><span>' + esc(t("district.road_total")) + "</span><span>" + num(u.road_km_total, 1) + km +
        "<span>" + esc(t("district.road_exposed")) + "</span><span>" + num(u.road_km_exposed, 1) + km +
        "<span>" + esc(t("district.road_df")) + "</span><span>" + num(u.road_km_runout.debris_flow, 1) + km +
        "<span>" + esc(t("district.road_mf")) + "</span><span>" + num(u.road_km_runout.mudflow, 1) + km +
        (u.avalanche ? "<span>" + esc(t("district.road_ava")) + "</span><span>" + num(u.avalanche.road_km, 1) + km : "") + "</div>";
      h += '<div class="subh">' + esc(t("district.facilities")) + "</div><div class=\"kv\">";
      ["hospital", "clinic", "school", "bridge", "energy"].forEach(function (k) {
        h += "<span>" + esc(t("assettype." + k)) + "</span><span>" + esc(t("district.x_of_y", { x: num(F[k].exposed), y: num(F[k].total) })) + "</span>";
      });
      h += "</div>";
      h += '<div class="subh">' + esc(t("district.population")) + '</div><div class="kv">' +
        "<span>" + esc(t("district.pop_total")) + "</span><span>" + num(P.total) + "</span>" +
        "<span>" + esc(t("district.pop_exposed")) + "</span><span>" + num(P.exposed) + "</span>" +
        "<span>" + esc(t("district.pop_df")) + "</span><span>" + num(P.runout_debris_flow) + "</span>" +
        "<span>" + esc(t("district.pop_mf")) + "</span><span>" + num(P.runout_mudflow) + "</span>" +
        (u.avalanche ? "<span>" + esc(t("district.pop_ava")) + "</span><span>" + num(u.avalanche.population) + "</span>" : "") +
        "<span>" + esc(t("district.bld")) + "</span><span>" + esc(B.total ? t("district.x_of_y", { x: num(B.exposed), y: num(B.total) }) : t("na")) + "</span></div>";
      h += '<div class="note">' + esc(t("district.exposed_def", { c: this.manifest.exposed_min_class })) + "</div>";
      el.innerHTML = h;
    },

    /* ---------------------------------------------------------------- map */
    mapMessage: function (text) {
      var el = document.getElementById("mapmsg");
      document.getElementById("mapmsgText").textContent = text;
      el.style.display = "grid";
    },

    styleFor: function (base) {
      if (CFG.styleOverride) { return CFG.styleOverride === "blank" ? BLANK_STYLE : CFG.styleOverride; }
      return (CFG.basemaps && CFG.basemaps[base]) || "mapbox://styles/mapbox/outdoors-v12";
    },

    initMap: function () {
      var self = this, m = this.manifest;
      if (typeof mapboxgl === "undefined") { this.mapMessage(t("map.nolib")); return; }
      this.pad = 40;
      var map;
      try {
        map = new mapboxgl.Map({
          container: "map", hash: "map", style: this.styleFor(this.state.base),
          bounds: [[m.bounds[0], m.bounds[1]], [m.bounds[2], m.bounds[3]]],
          fitBoundsOptions: { padding: 24 }, attributionControl: false
        });
      } catch (err) {
        this.mapMessage(t("map.failed") + " (" + err.message + ")");
        return;
      }
      this.map = map;
      map.addControl(new mapboxgl.AttributionControl({ compact: true, customAttribution: t("map.attribution") }));
      map.addControl(new mapboxgl.NavigationControl({ visualizePitch: true }), "bottom-right");
      map.addControl(new mapboxgl.ScaleControl({ unit: "metric" }), "bottom-right");
      map.on("style.load", function () { self.addLayers(); });
      // MapLibre opens the compact attribution on load; start it collapsed so it does not cover the map on phones.
      map.once("load", function () {
        var el = document.querySelector(".maplibregl-ctrl-attrib");
        if (el) { el.classList.remove("maplibregl-compact-show"); }
      });
      map.on("error", function (e) { console.warn("map error:", e && e.error ? e.error.message : e); });
      map.on("click", function (e) { self.onMapClick(e); });
      map.on("mousemove", function (e) { window.UI.status(e.lngLat); });
      map.on("move", function () { window.UI.status(); });
      CLICKABLE.forEach(function (id) {
        map.on("mouseenter", id, function () { map.getCanvas().style.cursor = "pointer"; });
        map.on("mouseleave", id, function () { map.getCanvas().style.cursor = ""; });
      });
    },

    placeLabel: function () { return ["coalesce", ["get", window.I18N.lang], ["get", "name"]]; },

    rasterSource: function (layer) {
      var mode = CFG.rasterMode || "image";
      if (mode === "pmtiles" && layer.pmtiles) {
        // Mapbox GL JS detects the .pmtiles extension and reads the archive with HTTP range requests.
        return { type: "raster", url: (CFG.pmtilesBaseUrl || CFG.dataBaseUrl || "./data/") + layer.pmtiles.url, tileSize: 256 };
      }
      if (mode === "xyz" && layer.pmtiles && CFG.xyzBaseUrl) {
        return { type: "raster", tiles: [CFG.xyzBaseUrl.replace(/\/$/, "") + "/" + layer.id + "/{z}/{x}/{y}.png"], tileSize: 256,
                 minzoom: layer.pmtiles.minzoom, maxzoom: layer.pmtiles.maxzoom, bounds: this.manifest.bounds };
      }
      return { type: "image", url: this.dataUrl(layer.image.url), coordinates: layer.image.coordinates };
    },

    addLayers: function () {
      var self = this, map = this.map, m = this.manifest, d = this.data;
      var first = (map.getStyle().layers || []).filter(function (l) { return l.type === "symbol"; })[0];
      var before = first ? first.id : undefined;
      var cls = ["match", ["get", "max_class"], 1, m.class_colors[0], 2, m.class_colors[1], 3, m.class_colors[2], 4, m.class_colors[3], 5, m.class_colors[4], "#888888"];
      function src(id, def) { if (!map.getSource(id)) { map.addSource(id, def); } }
      function lyr(def, b) { if (!map.getLayer(def.id)) { map.addLayer(def, b); } }

      if (m.relief) {
        src("relief", { type: "image", url: self.dataUrl(m.relief.url), coordinates: m.relief.coordinates });
        lyr({ id: "relief", type: "raster", source: "relief", paint: { "raster-fade-duration": 0, "raster-brightness-min": 0.3 } }, before);
      }
      m.layers.slice().sort(function (a, b) { return RASTERS.indexOf(a.id) - RASTERS.indexOf(b.id); }).forEach(function (L) {
        src("r-" + L.id, self.rasterSource(L));
        lyr({ id: "r-" + L.id, type: "raster", source: "r-" + L.id,
              paint: { "raster-resampling": "nearest", "raster-fade-duration": 0 } }, before);
      });
      this.addOverviews();
      if (d.adm1) {
        src("adm1", { type: "geojson", data: d.adm1 });
        lyr({ id: "adm1-line", type: "line", source: "adm1", paint: { "line-color": "#10141b", "line-width": 1.2, "line-dasharray": [3, 2] } }, before);
      }
      if (d.adm2) {
        src("adm2", { type: "geojson", data: d.adm2 });
        lyr({ id: "adm2-fill", type: "fill", source: "adm2", paint: { "fill-color": "#000", "fill-opacity": 0 } }, before);
        lyr({ id: "adm2-line", type: "line", source: "adm2", paint: { "line-color": "#6e6e6e", "line-width": 1.4 } }, before);
        lyr({ id: "adm2-sel", type: "line", source: "adm2", paint: { "line-color": "#151515", "line-width": 2.6 }, filter: ["==", ["get", "name"], ""] }, before);
      }
      if (d.roads) {
        src("roads", { type: "geojson", data: d.roads });
        var w = ["match", ["get", "road_group"], "primary", 4, "secondary", 3, "tertiary", 2.4, 1.8];
        lyr({ id: "hl-roads", type: "line", source: "roads", layout: { "line-cap": "round" },
              paint: { "line-color": "#00c5ff", "line-width": ["interpolate", ["linear"], ["zoom"], 8, ["+", w, 2.5], 12, ["+", w, 7]] }, filter: ["in", ["get", "asset_id"], ["literal", []]] });
        lyr({ id: "paths", type: "line", source: "roads", filter: IS_PATH, minzoom: 10.5, paint: { "line-color": cls, "line-width": 1.6, "line-dasharray": [2, 1] } });
        lyr({ id: "roads-case", type: "line", source: "roads", filter: ["!", IS_PATH], layout: { "line-cap": "round" }, paint: { "line-color": "#1b212b", "line-width": ["+", w, 2] } });
        lyr({ id: "roads", type: "line", source: "roads", filter: ["!", IS_PATH], layout: { "line-cap": "round" }, paint: { "line-color": cls, "line-width": w } });
      }
      if (d.inventory) {
        src("inventory", { type: "geojson", data: d.inventory });
        // points as circles; polygons and lines as outlines (a circle layer would put a dot on every vertex)
        lyr({ id: "inventory-fill", type: "fill", source: "inventory", filter: ["==", ["geometry-type"], "Polygon"],
              paint: { "fill-color": "#000", "fill-opacity": 0.12 } });
        lyr({ id: "inventory-line", type: "line", source: "inventory", filter: ["!=", ["geometry-type"], "Point"],
              paint: { "line-color": "#000", "line-width": 2, "line-dasharray": [3, 2] } });
        lyr({ id: "inventory", type: "circle", source: "inventory", filter: ["==", ["geometry-type"], "Point"],
              paint: { "circle-radius": 3.5, "circle-color": "#000", "circle-stroke-color": "#fff", "circle-stroke-width": 1 } });
      }
      if (d.facilities) {
        src("facilities", { type: "geojson", data: d.facilities });
        lyr({ id: "hl-points", type: "circle", source: "facilities",
              paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 5, 11, 9], "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#00c5ff",
                       "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 8, 2, 11, 4] },
              filter: ["in", ["get", "asset_id"], ["literal", []]] });
        var facility = {
                "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 3.5, 11, 6],
                "circle-color": ["match", ["get", "asset_type"], "hospital", ASSET_COLORS.hospital, "clinic", ASSET_COLORS.clinic,
                                 "school", ASSET_COLORS.school, "bridge", ASSET_COLORS.bridge, "energy", ASSET_COLORS.energy, "#888888"],
                "circle-stroke-color": ["case", ["==", ["get", "exposed"], true], "#000000", "#ffffff"],
                "circle-stroke-width": ["interpolate", ["linear"], ["zoom"], 8, ["case", ["==", ["get", "exposed"], true], 1.5, 0.8], 11, ["case", ["==", ["get", "exposed"], true], 3, 1.5]]
        };
        lyr({ id: "bridges", type: "circle", source: "facilities", minzoom: 10, filter: ["==", ["get", "asset_type"], "bridge"], paint: facility });
        lyr({ id: "facilities", type: "circle", source: "facilities", filter: ["!=", ["get", "asset_type"], "bridge"], paint: facility });
      }
      if (d.places) {
        src("places", { type: "geojson", data: d.places });
        // The style has no glyph server, so MapLibre draws the text with fonts of the device. This works offline.
        lyr({ id: "places", type: "symbol", source: "places",
              layout: { "text-field": this.placeLabel(), "text-font": ["Arial", "Noto Sans", "sans-serif"],
                        "text-size": ["match", ["get", "kind"], "city", 17, "town", 15, "village", 13, 12],
                        "symbol-sort-key": ["match", ["get", "kind"], "city", 0, "town", 1, "village", 2, 3],
                        "text-variable-anchor": ["top", "bottom", "left", "right"], "text-radial-offset": 0.6, "text-padding": 4 },
              paint: { "text-color": "#10141b", "text-halo-color": "#ffffff", "text-halo-width": 1.8 } });
      }
      if (window.Records) { window.Records.draw(); }
      this.applyState();
    },

    applyState: function () {
      var map = this.map, st = this.state;
      if (!map) { return; }
      try { if (!map.getStyle()) { return; } } catch (e) { return; }
      Object.keys(LAYER_IDS).forEach(function (group) {
        LAYER_IDS[group].forEach(function (id) {
          if (map.getLayer(id)) { map.setLayoutProperty(id, "visibility", st.visible[group] ? "visible" : "none"); }
        });
      });
      RASTERS.forEach(function (g) {
        LAYER_IDS[g].forEach(function (id) { if (map.getLayer(id)) { map.setPaintProperty(id, "raster-opacity", st.opacity[g] / 100); } });
      });
      ["roads", "roads-case", "paths"].forEach(function (id) {
        if (map.getLayer(id)) { map.setPaintProperty(id, "line-opacity", st.opacity.roads / 100); }
      });
      var ids = ["literal", st.highlight];
      if (map.getLayer("hl-roads")) { map.setFilter("hl-roads", ["in", ["get", "asset_id"], ids]); }
      if (map.getLayer("hl-points")) { map.setFilter("hl-points", ["in", ["get", "asset_id"], ids]); }
      var hit = this.findUnit(st.district);
      if (map.getLayer("adm2-sel")) {
        map.setFilter("adm2-sel", ["==", ["get", "name"], hit && hit.kind === "adm2" ? hit.unit.name : ""]);
      }
    },

    setHighlight: function (ids) { this.state.highlight = ids || []; this.applyState(); window.UI.status(); },

    fitGeo: function (features) {
      if (!this.map || !features.length) { return; }
      var b = new mapboxgl.LngLatBounds();
      function walk(c) { if (typeof c[0] === "number") { b.extend(c); } else { c.forEach(walk); } }
      features.forEach(function (f) { walk(f.geometry.coordinates); });
      if (!b.isEmpty()) { this.map.fitBounds(b, { padding: this.pad, maxZoom: 14, duration: 600 }); }
    },

    popupHtml: function (p) {
      var rows = "";
      function kv(k, v) { rows += "<span>" + esc(k) + "</span><span>" + v + "</span>"; }
      kv(t("popup.maxclass"), '<span class="chip c' + (+p.max_class) + '">' + esc(t("class." + (+p.max_class))) + "</span>");
      kv(t("col.runout"), this.zoneChip("runout", p.runout_code) || esc(t("no")));
      if (p.avalanche_code !== undefined) { kv(t("col.avalanche"), this.zoneChip("avalanche", p.avalanche_code) || esc(t("no"))); }
      if (p.length_km !== undefined && p.length_km !== null) {
        kv(t("popup.length"), num(+p.length_km, 2) + " " + esc(t("unit.km")));
        kv(t("popup.length_exposed"), num(+p.length_km_exposed, 2) + " " + esc(t("unit.km")));
      }
      if (p.status) { kv(t("popup.status"), esc(p.status)); }
      if (p.capacity_mw !== undefined && p.capacity_mw !== null && p.capacity_mw !== "") { kv(t("popup.capacity"), num(+p.capacity_mw, 1) + " " + esc(t("unit.mw"))); }
      kv(t("popup.near"), esc(window.Names.nearText(p)));
      kv(t("popup.district"), esc(window.Names.unit(p.adm2)));
      return '<div class="pop"><h4>' + esc(window.Names.asset(p)) + "</h4>" +
        '<div class="pm">' + esc(this.assetLabel(p.asset_type)) + (p.subtype && p.subtype !== p.asset_type ? " · " + esc(window.Names.sub(p.subtype)) : "") + "</div>" +
        '<div class="kv">' + rows + "</div>" +
        '<div class="src">' + esc(t("popup.source")) + ": " + esc(p.source || "") + "</div></div>";
    },

    /* "main" or "other" zone of a flow layer; text for tables and CSV, chip for the screen */
    zoneText: function (kind, code) { return +code === 2 ? t(kind + ".2") : (+code === 1 ? t(kind + ".1") : ""); },
    zoneChip: function (kind, code) {
      var s = this.zoneText(kind, code);
      return s && '<span class="chip ' + (kind === "avalanche" || CFG.site === "avalanche" ? "av" : "df") + (+code === 1 ? " lo" : "") + '">' + esc(s) + "</span>";
    },

    showPopup: function (lngLat, props) {
      if (!this.map) { return; }
      if (this.popup) { this.popup.remove(); }
      this.popup = new mapboxgl.Popup({ maxWidth: "320px" }).setLngLat(lngLat).setHTML(this.popupHtml(props)).addTo(this.map);
    },

    onMapClick: function (e) {
      if (this.drawing) { return; }  // report box drawing owns the clicks
      var map = this.map;
      var ids = CLICKABLE.filter(function (id) { return map.getLayer(id); });
      var box = [[e.point.x - 5, e.point.y - 5], [e.point.x + 5, e.point.y + 5]];
      var hits = ids.length ? map.queryRenderedFeatures(box, { layers: ids }) : [];
      if (hits.length) { this.showPopup(e.lngLat, hits[0].properties); return; }
      if (map.getLayer("adm2-fill")) {
        var d = map.queryRenderedFeatures(e.point, { layers: ["adm2-fill"] });
        if (d.length) { this.selectDistrict("adm2:" + d[0].properties.name, false); }
      }
    }
  };
  window.App = App;
})();
