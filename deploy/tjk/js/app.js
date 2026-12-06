/* app.js: data loading, map, layer control, legend, popups, district summary.
   Author: Oliver Fletcher-Burgess
   Plain script, no build step. Depends on mapbox-gl (global mapboxgl), config.js and i18n.js. */
(function () {
  "use strict";
  var CFG = window.APP_CONFIG || {};
  var t = function (k, v) { return window.I18N.t(k, v); };
  var num = function (v, d) { return window.I18N.num(v, d); };

  var ASSET_COLORS = { hospital: "#c51b7d", clinic: "#de77ae", school: "#1b7837", bridge: "#4d4d4d", energy: "#008b8b" };
  var BLANK_STYLE = { version: 8, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": "#e8e6e0" } }] };
  var LAYER_IDS = {
    susceptibility: ["r-susceptibility"], runout: ["r-runout"],
    roads: ["hl-roads", "roads-case", "roads"], facilities: ["facilities", "hl-points"],
    adm2: ["adm1-line", "adm2-fill", "adm2-line", "adm2-sel"], inventory: ["inventory", "inventory-fill", "inventory-line"]
  };

  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  var App = {
    cfg: CFG, manifest: null, summary: null, map: null, popup: null,
    data: { facilities: null, roads: null, adm2: null, adm1: null, inventory: null },
    state: {
      base: "outdoors", district: "",
      classes: { 1: false, 2: true, 3: true, 4: true, 5: true },
      visible: { susceptibility: true, runout: true, roads: true, facilities: true, adm2: true, inventory: false },
      opacity: { susceptibility: 75, runout: 75, roads: 100 },
      highlight: []
    },
    esc: esc,

    dataUrl: function (name) { return (CFG.dataBaseUrl || "./data/") + name; },

    start: function () {
      var self = this;
      document.getElementById("lang-en").onclick = function () { window.I18N.setLang("en"); };
      document.getElementById("lang-ru").onclick = function () { window.I18N.setLang("ru"); };
      document.getElementById("toggleDock").onclick = function () { document.body.classList.toggle("show-dock"); document.body.classList.remove("show-lc"); };
      document.getElementById("toggleLc").onclick = function () { document.body.classList.toggle("show-lc"); document.body.classList.remove("show-dock"); };
      window.I18N.init(CFG.defaultLang).then(function () { return self.loadData(); }).then(function () {
        self.buildUi();
        window.I18N.onChange(function () { self.refreshText(); });
        self.refreshText();
        if (window.Query) { window.Query.init(); }
        if (window.LLM) { window.LLM.init(); }
        if (window.Report) { window.Report.init(); }
        self.initMap();
        window.addEventListener("resize", function () { self.setTop(); });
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
    buildUi: function () {
      var self = this, m = this.manifest;
      if (m.synthetic) {
        document.getElementById("synthBanner").style.display = "block";
      }
      // layer rows
      var defs = [
        { id: "susceptibility", key: "layer.susceptibility", slider: true, sw: "linear-gradient(90deg,#fecc5c,#bd0026)" },
        { id: "runout", key: "layer.runout", slider: true, sw: "linear-gradient(90deg,#1f78b4 50%,#6a3d9a 50%)" },
        { id: "roads", key: "layer.roads", slider: true, sw: "#555" },
        { id: "facilities", key: "layer.facilities", sw: "#c51b7d" },
        { id: "adm2", key: "layer.adm2", sw: "#fff" }
      ];
      if (this.data.inventory) { defs.push({ id: "inventory", key: "layer.inventory", sw: "#000" }); }
      var box = document.getElementById("layerRows");
      box.innerHTML = "";
      defs.forEach(function (d) {
        var row = document.createElement("div");
        row.className = "row";
        row.innerHTML = '<input type="checkbox" id="L-' + d.id + '"' + (self.state.visible[d.id] ? " checked" : "") + ">" +
          '<span class="sw" style="background:' + d.sw + '"></span><label for="L-' + d.id + '" data-i18n="' + d.key + '"></label>';
        box.appendChild(row);
        row.querySelector("input").onchange = function () { self.state.visible[d.id] = this.checked; self.applyState(); };
        if (d.slider) {
          var s = document.createElement("div");
          s.className = "slider";
          s.innerHTML = '<div class="top"><span data-i18n="layers.opacity"></span><span id="o-' + d.id + '-v">' + self.state.opacity[d.id] + "%</span></div>" +
            '<input type="range" id="o-' + d.id + '" min="0" max="100" value="' + self.state.opacity[d.id] + '" aria-labelledby="L-' + d.id + '">';
          box.appendChild(s);
          s.querySelector("input").oninput = function () {
            self.state.opacity[d.id] = +this.value;
            document.getElementById("o-" + d.id + "-v").textContent = this.value + "%";
            self.applyState();
          };
        }
      });
      document.getElementById("base-outdoors").onclick = function () { self.setBase("outdoors"); };
      document.getElementById("base-satellite").onclick = function () { self.setBase("satellite"); };
      document.getElementById("d-select").onchange = function () { self.selectDistrict(this.value, true); };
    },

    /* Rebuild every piece of text that is not a static data-i18n element. */
    refreshText: function () {
      var self = this, s = this.summary;
      window.I18N.apply(document);
      var ruNote = window.I18N.lang === "ru" && window.I18N.unreviewed > 0;
      var b = document.getElementById("synthBanner");
      if (this.manifest.synthetic || ruNote) {
        b.style.display = "block";
        b.textContent = (this.manifest.synthetic ? t("banner.synthetic") : "") + (ruNote ? " " + t("banner.ru_unreviewed") : "");
        b.classList.toggle("ru", !this.manifest.synthetic);
      } else {
        b.style.display = "none";
      }
      this.setTop();
      if (this.popup) { this.popup.remove(); this.popup = null; }      // popup text is language-specific
      // region and district selects (unit names come from the boundary data and are not translated)
      function fill(sel, withAll) {
        var cur = sel.value, html = withAll ? '<option value="">' + esc(t("query.allarea")) + "</option>" : '<option value="">' + esc(t("district.choose")) + "</option>";
        html += '<optgroup label="' + esc(t("query.adm1")) + '">' + s.adm1.map(function (u) {
          return '<option value="adm1:' + esc(u.name) + '">' + esc(u.name) + "</option>";
        }).join("") + "</optgroup>";
        html += '<optgroup label="' + esc(t("query.adm2")) + '">' + s.adm2.slice().sort(function (a, c) { return a.name.localeCompare(c.name); }).map(function (u) {
          return '<option value="adm2:' + esc(u.name) + '">' + esc(u.name) + "</option>";
        }).join("") + "</optgroup>";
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
    },

    renderLegend: function () {
      var m = this.manifest, h = "";
      h += '<div class="subh" style="margin-top:0">' + esc(t("legend.susceptibility")) + "</div>";
      var filt = this.classFilterAvailable();
      if (filt) { h += '<div class="note" style="margin:0 0 4px">' + esc(t("legend.classfilter")) + "</div>"; }
      for (var c = 5; c >= 1; c--) {
        var drawn = c > 1, sw = '<span class="sw" style="background:' + m.class_colors[c - 1] + (c === 1 ? ";opacity:.45" : "") + '"></span>';
        if (filt && drawn) {
          h += '<div class="li"><input type="checkbox" class="clsf" id="clsf-' + c + '" data-c="' + c + '"' + (this.state.classes[c] ? " checked" : "") + ">" +
            sw + '<label for="clsf-' + c + '">' + esc(t("class." + c)) + "</label></div>";
        } else {
          h += '<div class="li">' + sw + esc(t("class." + c)) + (c === 1 ? " " + esc(t("legend.notdrawn")) : "") + "</div>";
        }
      }
      h += '<div class="subh">' + esc(t("legend.runout")) + "</div>";
      h += '<div class="li"><span class="sw" style="background:' + m.runout_colors.debris_flow + '"></span>' + esc(t("legend.debris_flow")) + "</div>";
      h += '<div class="li"><span class="sw" style="background:' + m.runout_colors.mudflow + '"></span>' + esc(t("legend.mudflow")) + "</div>";
      h += '<div class="subh">' + esc(t("legend.assets")) + "</div>";
      Object.keys(ASSET_COLORS).forEach(function (k) {
        h += '<div class="li"><span class="dot" style="background:' + ASSET_COLORS[k] + '"></span>' + esc(t("assettype." + k)) + "</div>";
      });
      h += '<div class="li"><span class="dot" style="background:#fff;border-color:#000"></span>' + esc(t("legend.exposed")) + "</div>";
      h += '<div class="li"><span class="ln" style="border-color:#f03b20"></span>' + esc(t("legend.roads")) + "</div>";
      h += '<div class="li"><span class="ln" style="border-color:#00e5ff"></span>' + esc(t("legend.highlight")) + "</div>";
      document.getElementById("legend").innerHTML = h;
      var self = this;
      document.querySelectorAll("#legend input.clsf").forEach(function (el) {
        el.onchange = function () { self.state.classes[+el.getAttribute("data-c")] = el.checked; self.filterClasses(); };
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

    /* Height of the header plus banner, used by the CSS to place the side panels. */
    setTop: function () {
      var el = document.getElementById("top");
      if (el) { document.documentElement.style.setProperty("--top", el.offsetHeight + "px"); }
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
      var u = hit.unit, h = "", P = u.population, F = u.facilities, B = u.buildings;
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
      h += '<div class="kv"><span>' + esc(t("district.road_total")) + "</span><span>" + num(u.road_km_total, 1) + " km</span>" +
        "<span>" + esc(t("district.road_exposed")) + "</span><span>" + num(u.road_km_exposed, 1) + " km</span>" +
        "<span>" + esc(t("district.road_df")) + "</span><span>" + num(u.road_km_runout.debris_flow, 1) + " km</span>" +
        "<span>" + esc(t("district.road_mf")) + "</span><span>" + num(u.road_km_runout.mudflow, 1) + " km</span></div>";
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
        "<span>" + esc(t("district.bld")) + "</span><span>" + esc(t("district.x_of_y", { x: num(B.exposed), y: num(B.total) })) + "</span></div>";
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
      var tok = CFG.mapboxToken || "";
      if (!CFG.styleOverride && (!tok || tok.indexOf("REPLACE") >= 0 || tok.indexOf("pk.") !== 0)) {
        this.mapMessage(t("map.notoken"));
        return;
      }
      mapboxgl.accessToken = tok;
      var wide = window.innerWidth > 900;
      this.pad = wide ? { top: 90, bottom: 60, left: 400, right: 290 } : { top: 70, bottom: 50, left: 16, right: 16 };
      var map;
      try {
        map = new mapboxgl.Map({
          container: "map", style: this.styleFor(this.state.base),
          bounds: [[m.bounds[0], m.bounds[1]], [m.bounds[2], m.bounds[3]]],
          fitBoundsOptions: { padding: this.pad }, attributionControl: false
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
      ["facilities", "roads"].forEach(function (id) {
        map.on("mouseenter", id, function () { map.getCanvas().style.cursor = "pointer"; });
        map.on("mouseleave", id, function () { map.getCanvas().style.cursor = ""; });
      });
    },

    setBase: function (base) {
      this.state.base = base;
      document.getElementById("base-outdoors").classList.toggle("on", base === "outdoors");
      document.getElementById("base-satellite").classList.toggle("on", base === "satellite");
      if (this.map && !CFG.styleOverride) { this.map.setStyle(this.styleFor(base)); }
    },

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
        lyr({ id: "relief", type: "raster", source: "relief", paint: { "raster-fade-duration": 0 } }, before);
      }
      m.layers.forEach(function (L) {
        src("r-" + L.id, self.rasterSource(L));
        lyr({ id: "r-" + L.id, type: "raster", source: "r-" + L.id,
              paint: { "raster-resampling": "nearest", "raster-fade-duration": 0 } }, before);
      });
      if (d.adm1) {
        src("adm1", { type: "geojson", data: d.adm1 });
        lyr({ id: "adm1-line", type: "line", source: "adm1", paint: { "line-color": "#10141b", "line-width": 1.2, "line-dasharray": [3, 2] } }, before);
      }
      if (d.adm2) {
        src("adm2", { type: "geojson", data: d.adm2 });
        lyr({ id: "adm2-fill", type: "fill", source: "adm2", paint: { "fill-color": "#000", "fill-opacity": 0 } }, before);
        lyr({ id: "adm2-line", type: "line", source: "adm2", paint: { "line-color": "#ffffff", "line-width": 2 } }, before);
        lyr({ id: "adm2-sel", type: "line", source: "adm2", paint: { "line-color": "#10141b", "line-width": 2.5 }, filter: ["==", ["get", "name"], ""] }, before);
      }
      if (d.roads) {
        src("roads", { type: "geojson", data: d.roads });
        var w = ["match", ["get", "road_group"], "primary", 4, "secondary", 3, "tertiary", 2.4, 1.8];
        lyr({ id: "hl-roads", type: "line", source: "roads", layout: { "line-cap": "round" },
              paint: { "line-color": "#00e5ff", "line-width": ["+", w, 7] }, filter: ["in", ["get", "asset_id"], ["literal", []]] });
        lyr({ id: "roads-case", type: "line", source: "roads", layout: { "line-cap": "round" }, paint: { "line-color": "#1b212b", "line-width": ["+", w, 2] } });
        lyr({ id: "roads", type: "line", source: "roads", layout: { "line-cap": "round" }, paint: { "line-color": cls, "line-width": w } });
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
              paint: { "circle-radius": 12, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#00e5ff", "circle-stroke-width": 4 },
              filter: ["in", ["get", "asset_id"], ["literal", []]] });
        lyr({ id: "facilities", type: "circle", source: "facilities",
              paint: {
                "circle-radius": 6,
                "circle-color": ["match", ["get", "asset_type"], "hospital", ASSET_COLORS.hospital, "clinic", ASSET_COLORS.clinic,
                                 "school", ASSET_COLORS.school, "bridge", ASSET_COLORS.bridge, "energy", ASSET_COLORS.energy, "#888888"],
                "circle-stroke-color": ["case", ["==", ["get", "exposed"], true], "#000000", "#ffffff"],
                "circle-stroke-width": ["case", ["==", ["get", "exposed"], true], 3, 1.5]
              } });
      }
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
      if (map.getLayer("r-susceptibility")) { map.setPaintProperty("r-susceptibility", "raster-opacity", st.opacity.susceptibility / 100); }
      if (map.getLayer("r-runout")) { map.setPaintProperty("r-runout", "raster-opacity", st.opacity.runout / 100); }
      ["roads", "roads-case"].forEach(function (id) {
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

    setHighlight: function (ids) { this.state.highlight = ids || []; this.applyState(); },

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
      kv(t("popup.df"), p.in_runout_debris_flow ? '<span class="chip df">' + esc(t("yes")) + "</span>" : esc(t("no")));
      kv(t("popup.mf"), p.in_runout_mudflow ? '<span class="chip mf">' + esc(t("yes")) + "</span>" : esc(t("no")));
      if (p.length_km !== undefined && p.length_km !== null) {
        kv(t("popup.length"), num(+p.length_km, 2) + " km");
        kv(t("popup.length_exposed"), num(+p.length_km_exposed, 2) + " km");
      }
      if (p.status) { kv(t("popup.status"), esc(p.status)); }
      if (p.capacity_mw !== undefined && p.capacity_mw !== null && p.capacity_mw !== "") { kv(t("popup.capacity"), num(+p.capacity_mw, 1) + " MW"); }
      kv(t("popup.district"), esc(p.adm2 || ""));
      return '<div class="pop"><h4>' + esc(p.name || t("popup.unnamed")) + "</h4>" +
        '<div class="pm">' + esc(this.assetLabel(p.asset_type)) + (p.subtype ? " · " + esc(p.subtype) : "") + "</div>" +
        '<div class="kv">' + rows + "</div>" +
        '<div class="src">' + esc(t("popup.source")) + ": " + esc(p.source || "") + "</div></div>";
    },

    showPopup: function (lngLat, props) {
      if (!this.map) { return; }
      if (this.popup) { this.popup.remove(); }
      this.popup = new mapboxgl.Popup({ maxWidth: "320px" }).setLngLat(lngLat).setHTML(this.popupHtml(props)).addTo(this.map);
    },

    onMapClick: function (e) {
      if (this.drawing) { return; }  // report box drawing owns the clicks
      var map = this.map;
      var ids = ["facilities", "roads"].filter(function (id) { return map.getLayer(id); });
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
