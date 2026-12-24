/* shell.js: page layout shared by both maps: title bar, ribbon, layer pane, map, tool pane, table, status bar.
   Author: Oliver Fletcher-Burgess
   The arrangement follows desktop GIS software. Icons are drawn for this project; no vendor artwork is used.
   Panes sit beside the map and never cover it on a computer. On a phone one pane opens at a time as a sheet. */
(function () {
  "use strict";
  var S = window.APP_CONFIG.site, UP = S === "avalanche" ? "../" : "";
  var P = {
    layers: '<path d="M12 3 3 8l9 5 9-5zM3 12l9 5 9-5M3 16l9 5 9-5"/>',
    extent: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/>',
    plus: '<circle cx="10" cy="10" r="6.5"/><path d="M15 15l6 6M10 7v6M7 10h6"/>',
    minus: '<circle cx="10" cy="10" r="6.5"/><path d="M15 15l6 6M7 10h6"/>',
    query: '<path d="M4 5h16l-6 7v6l-4 2v-8z"/>',
    clear: '<path d="M4 4h10v4M4 4v10h4" stroke-dasharray="3 2"/><path d="M12 12l8 8M20 12l-8 8"/>',
    table: '<path d="M3 5h18v14H3zM3 10h18M3 14.5h18M9 5v14"/>',
    report: '<path d="M6 3h9l4 4v14H6zM15 3v4h4M9 17v-3M12.5 17v-6M16 17v-4"/>',
    district: '<path d="M4 6l5-2 6 3 5-2v13l-5 2-6-3-5 2zM9 4v13M15 7v13"/>',
    road: '<path d="M8 3 4 21M16 3l4 18M12 4v3M12 10.500v3M12 17v3"/>',
    records: '<path d="M12 21s-6.500-6-6.500-11a6.500 6.500 0 0 1 13 0c0 5-6.500 11-6.500 11zM9 10l2.200 2.200L15.200 8"/>',
    help: '<circle cx="12" cy="12" r="9"/><path d="M9.500 9.500a2.500 2.500 0 1 1 3.500 2.300c-.7.3-1 .8-1 1.700M12 16.500v.6"/>',
    book: '<path d="M4 5c3-1 6-1 8 1 2-2 5-2 8-1v14c-3-1-6-1-8 1-2-2-5-2-8-1zM12 6v14"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.6"/>',
    close: '<path d="M6 6l12 12M18 6 6 18"/>'
  };
  function icon(n) { return '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">' + P[n] + "</svg>"; }
  function btn(id, ic, key, cls) { return '<button type="button" class="rb ' + (cls || "") + '" id="' + id + '">' + icon(ic) + '<span data-i18n="' + key + '"></span></button>'; }
  function link(href, ic, key) { return '<a class="rb" href="' + href + '">' + icon(ic) + '<span data-i18n="' + key + '"></span></a>'; }
  function group(key, body, cls) { return '<div class="rg ' + (cls || "") + '"><div class="rg-b">' + body + '</div><div class="rg-t" data-i18n="' + key + '"></div></div>'; }
  function opt(v, key, sel) { return '<option value="' + v + '"' + (sel ? " selected" : "") + ' data-i18n="' + key + '"></option>'; }
  function closer(id) { return '<button type="button" class="px" id="' + id + '" data-i18n-label="ui.close">' + icon("close") + "</button>"; }
  function field(id, key, body) { return '<div><label class="f" for="' + id + '" data-i18n="' + key + '"></label>' + body + "</div>"; }

  var TABS = [["query", "nav.query"], ["report", "report.view"], ["district", "col.district"], ["records", "rec.tab"]];
  if (S === "avalanche") { TABS.splice(3, 0, ["road", "road.tab"]); }

  var html =
  '<div class="title"><div class="mark" aria-hidden="true"></div><h1 data-i18n="app.title"></h1><span class="tag" data-i18n="app.tag"></span>' +
    '<div class="lang" role="group" aria-label="Language / Язык / Забон">' +
      '<button data-lang="en" lang="en" title="English" type="button">EN</button><button data-lang="ru" lang="ru" title="Русский" type="button">RU</button>' +
      '<button data-lang="tg" lang="tg" title="Тоҷикӣ" type="button">ТҶ</button></div></div>' +

  '<div class="ribbon" role="toolbar" data-i18n-label="ui.tools">' +
    group("ui.g_map", btn("toggleLc", "layers", "nav.layers") + btn("b-extent", "extent", "ui.extent", "wide") + btn("b-in", "plus", "ui.zoomin", "wide") + btn("b-out", "minus", "ui.zoomout", "wide")) +
    group("ui.g_find", '<form id="findForm"><label class="f" for="find-in" data-i18n="find.label"></label><div class="findrow"><input type="text" id="find-in" list="find-list" autocomplete="off"/>' +
      '<datalist id="find-list"></datalist><button class="btn" type="submit" data-i18n="find.go"></button></div><div class="note" id="find-note" aria-live="polite"></div></form>', "find") +
    group("ui.g_sel", btn("toggleDock", "query", "nav.query") + btn("b-table", "table", "ui.table") + btn("b-clear", "clear", "ui.clear", "wide")) +
    group("ui.g_an", btn("b-report", "report", "report.view") + btn("b-district", "district", "col.district") + (S === "avalanche" ? btn("b-road", "road", "road.tab", "wide") : "") + btn("b-records", "records", "rec.tab", "wide")) +
    group("ui.g_help", link(UP + "help.html", "help", "ui.help") + '<a class="rb wide" href="methodology.html" id="methLink">' + icon("book") + '<span data-i18n="ui.method"></span></a>', "end") +
  "</div>" +

  '<div class="infobar" role="region" aria-label="Beta"><strong class="phase-tag" data-i18n="beta.tag"></strong><span class="ib-t" data-i18n="beta.text"></span>' +
    '<button type="button" class="lk" id="b-read" data-i18n="ui.read"></button><span id="synthBanner" data-review="' + UP + 'review.html"></span></div>' +

  '<main class="work">' +
    '<section class="pane contents" id="lc" data-i18n-label="layers.title"><div class="ph"><h2 data-i18n="layers.title"></h2>' + closer("x-lc") + '</div><div class="pb"><div id="layerRows"></div></div></section>' +

    '<div class="centre"><nav class="views">' +
        '<a href="' + (S === "avalanche" ? "../index.html" : "index.html") + '"' + (S === "landslide" ? ' class="on" aria-current="page"' : "") + ' data-i18n="nav.landslide"></a>' +
        '<a href="' + (S === "avalanche" ? "index.html" : "avalanche/") + '"' + (S === "avalanche" ? ' class="on" aria-current="page"' : "") + ' data-i18n="nav.avalanche"></a></nav>' +
      '<div class="mapbox"><div id="map"></div><div id="mapmsg"><div id="mapmsgText"></div></div><div id="maphint" role="status"></div></div>' +
      '<section class="table-pane" id="resultCard" data-i18n-label="results.title"><div class="ph"><h2 data-i18n="results.title"></h2><span class="cnt" id="resCount"></span>' +
        '<button class="btn small" type="button" id="csvBtn" disabled data-i18n="results.csv"></button>' +
        '<button class="btn small" type="button" id="aiBtn" style="display:none" disabled data-i18n="llm.summarise"></button>' + closer("x-table") + '</div>' +
        '<div id="resBody"></div><div id="aiOut"></div></section></div>' +

    '<section class="pane tools" id="dock" data-i18n-label="ui.tools"><div class="tabs" role="tablist">' + TABS.map(function (x) {
        return '<button type="button" role="tab" id="tab-' + x[0] + '" aria-controls="p-' + x[0] + '" data-tab="' + x[0] + '" data-i18n="' + x[1] + '"></button>';
      }).join("") + closer("x-dock") + '</div><div class="pb">' +

      '<div class="panel" role="tabpanel" id="p-query" aria-labelledby="tab-query"><h2 data-i18n="query.title"></h2><form id="queryForm">' +
        field("q-region", "query.region", '<select id="q-region"></select>') +
        field("q-asset", "query.asset", '<select id="q-asset">' + ["all", "road", "motor", "bridge", "hospital", "clinic", "school", "energy"].map(function (k) { return opt(k, "asset." + k); }).join("") + "</select>") +
        field("q-hazard", "query.hazard", '<select id="q-hazard">' + ["any", "susceptibility", "debris_flow", "mudflow"].concat(S === "avalanche" ? [] : ["avalanche", "avalanche_any"]).map(function (k) { return opt(k, "hazard." + k); }).join("") + "</select>") +
        field("q-class", "query.minclass", '<select id="q-class">' + [1, 2, 3, 4, 5].map(function (k) { return opt(k, "class." + k, k === 4); }).join("") + "</select>") +
        '<div class="btnrow"><button class="btn" type="submit" id="runQuery" data-i18n="query.run"></button><button class="btn ghost" type="button" id="resetQuery" data-i18n="query.reset"></button></div></form>' +
        '<p class="note" data-i18n="results.empty"></p>' +
        '<div id="llmCard" style="display:none"><h2 data-i18n="llm.title"></h2>' +
          field("llm-provider", "llm.provider", '<select id="llm-provider"><option value="openai">OpenAI</option><option value="anthropic">Anthropic</option></select>') +
          field("llm-key", "llm.key", '<input id="llm-key" type="password" autocomplete="off" spellcheck="false"/>') +
          '<div class="btnrow"><button class="btn ghost" type="button" id="llm-save" data-i18n="llm.save"></button><button class="btn ghost" type="button" id="llm-clear" data-i18n="llm.clear"></button></div>' +
          '<div class="note" id="llm-status"></div><div class="note" data-i18n="llm.note"></div></div></div>' +

      '<div class="panel" role="tabpanel" id="p-report" aria-labelledby="tab-report"><h2 data-i18n="report.card"></h2>' +
        field("r-area", "report.area", '<select id="r-area"></select>') +
        '<div class="btnrow"><button class="btn ghost" type="button" id="r-draw" data-i18n="report.draw"></button></div><div class="note" id="r-drawnote" aria-live="polite"></div>' +
        '<label class="chk"><input type="checkbox" id="r-nopaths" checked/> <span data-i18n="report.nopaths"></span></label>' +
        '<div class="btnrow"><button class="btn" type="button" id="r-run" data-i18n="report.run"></button></div>' +
        '<div class="btnrow"><button class="btn ghost" type="button" id="r-assump" aria-expanded="false" data-i18n="report.assump"></button></div><div id="r-assumptions" hidden></div></div>' +

      '<div class="panel" role="tabpanel" id="p-district" aria-labelledby="tab-district"><h2 data-i18n="district.title"></h2>' +
        field("d-select", "district.select", '<select id="d-select"></select>') + '<div id="districtBody"></div></div>' +

      '<div class="panel" role="tabpanel" id="p-records" aria-labelledby="tab-records"><h2 data-i18n="rec.title"></h2><p data-i18n="rec.intro"></p>' +
        '<h3 data-i18n="rec.add_h"></h3>' + field("rec-type", "rec.type", '<select id="rec-type">' + ["landslide", "debris_flow", "avalanche"].map(function (k) { return opt(k, "rec." + k, S === "avalanche" ? k === "avalanche" : k === "landslide"); }).join("") + "</select>") +
        field("rec-date", "rec.date", '<input type="date" id="rec-date"/>') +
        '<div class="btnrow"><button class="btn ghost" type="button" id="rec-mark" data-i18n="rec.mark"></button></div>' +
        '<div class="btnrow"><label class="btn ghost" for="rec-file" data-i18n="rec.load"></label><input type="file" id="rec-file" class="vh" accept=".csv,text/csv"/>' +
        '<button class="btn ghost" type="button" id="rec-template" data-i18n="rec.template"></button></div>' +
        '<div class="note" data-i18n="rec.columns"></div><div class="note" id="rec-note" role="status"></div>' +
        '<h3 data-i18n="rec.cmp_h"></h3>' + field("rec-against", "rec.against", '<select id="rec-against">' + opt("roads", "rec.against_roads") + opt("land", "rec.against_land") + "</select>") +
        field("rec-acc", "rec.acc", '<select id="rec-acc">' + [50, 100, 250, 500].map(function (m) { return '<option value="' + m + '"' + (m === 100 ? " selected" : "") + ">" + m + "</option>"; }).join("") + "</select>") +
        '<div class="btnrow"><button class="btn" type="button" id="rec-run" data-i18n="rec.run"></button></div><div id="rec-out" aria-live="polite"></div>' +
        '<div class="btnrow"><button class="btn ghost" type="button" id="rec-save" data-i18n="results.csv"></button><button class="btn ghost" type="button" id="rec-clear" data-i18n="rec.clear"></button></div><div id="rec-list"></div></div>' +

      (S === "avalanche" ? '<div class="panel" role="tabpanel" id="p-road" aria-labelledby="tab-road"><h2 data-i18n="road.title"></h2><div id="roadBody"><div class="empty" data-i18n="road.loading"></div></div></div>' : "") +
    "</div></section>" +
  "</main>" +

  '<footer class="status"><span id="st-scale"></span><span id="st-pos"></span><span id="st-sel"></span><span class="st-off" data-i18n="foot.official"></span></footer>' +

  '<dialog id="readme" aria-labelledby="rd-h"><h2 id="rd-h" data-i18n="disc.head"></h2><p data-i18n="disc.body"></p><p data-i18n="foot.preview"></p><p data-i18n="un.disclaimer"></p>' +
    '<form method="dialog"><button class="btn" data-i18n="ui.accept"></button></form></dialog>' +

  '<div id="reportView" tabindex="-1" role="dialog" aria-modal="true" data-i18n-label="report.view"><div class="rv-bar">' +
    '<button class="btn" type="button" id="rv-print" data-i18n="report.print"></button><button class="btn ghost" type="button" id="rv-html" data-i18n="report.dl_html"></button>' +
    '<button class="btn ghost" type="button" id="rv-csv" data-i18n="report.dl_csv"></button><button class="btn ghost" type="button" id="rv-close" data-i18n="report.close"></button></div><div id="rv-body"></div></div>';

  document.body.insertAdjacentHTML("afterbegin", html);

  /* ------------------------------------------------------------ pane behaviour */
  var $ = function (id) { return document.getElementById(id); }, B = document.body.classList;
  var PANES = { contents: "toggleLc", tools: "toggleDock", table: "b-table" };

  var UI = {
    tab: "query",
    phone: function () { return window.innerWidth <= 900; },
    isOpen: function (p) { return B.contains("open-" + p); },

    show: function (p, on) {
      if (on && this.phone()) { Object.keys(PANES).forEach(function (k) { B.remove("open-" + k); }); }
      B.toggle("open-" + p, on);
      this.sync();
    },

    openTab: function (name) {
      var same = this.isOpen("tools") && this.tab === name;
      this.tab = name;
      this.show("tools", !same);                                         // pressing the active ribbon button closes the pane
    },

    sync: function () {
      var self = this;
      TABS.forEach(function (x) {
        var on = self.tab === x[0], open = on && self.isOpen("tools");
        $("p-" + x[0]).hidden = !on;
        $("tab-" + x[0]).setAttribute("aria-selected", on ? "true" : "false");
        var b = x[0] === "query" ? $("toggleDock") : $("b-" + x[0]);
        b.setAttribute("aria-pressed", open ? "true" : "false");
      });
      $("toggleLc").setAttribute("aria-pressed", this.isOpen("contents") ? "true" : "false");
      $("b-table").setAttribute("aria-pressed", this.isOpen("table") ? "true" : "false");
    },

    /* scale of the screen at 96 dpi and the position of the pointer */
    scale: function (lat, zoom) { return 40075016.686 * Math.cos(lat * Math.PI / 180) / (512 * Math.pow(2, zoom)) / (0.0254 / 96); },

    status: function (lngLat) {
      var map = window.App.map, t = function (k, v) { return window.I18N.t(k, v); }, num = function (v, d) { return window.I18N.num(v, d); };
      if (map) {
        var s = this.scale(map.getCenter().lat, map.getZoom()), r = Math.pow(10, Math.floor(Math.log10(s)) - 1);
        $("st-scale").textContent = t("ui.scale", { n: num(Math.round(s / r) * r) });
        this.at = lngLat || this.at || map.getCenter();
        $("st-pos").textContent = num(this.at.lat, 4) + "° N, " + num(this.at.lng, 4) + "° E";
      }
      $("st-sel").textContent = t("ui.selected", { n: num(window.App.state.highlight.length) });
    },

    init: function () {
      var self = this;
      $("toggleLc").onclick = function () { self.show("contents", !self.isOpen("contents")); };
      $("toggleDock").onclick = function () { self.openTab("query"); };
      $("b-report").onclick = function () { self.openTab("report"); };
      $("b-district").onclick = function () { self.openTab("district"); };
      $("b-records").onclick = function () { self.openTab("records"); };
      if ($("b-road")) { $("b-road").onclick = function () { self.openTab("road"); }; }
      $("b-table").onclick = function () { self.show("table", !self.isOpen("table")); };
      $("x-lc").onclick = function () { self.show("contents", false); };
      $("x-dock").onclick = function () { self.show("tools", false); };
      $("x-table").onclick = function () { self.show("table", false); };
      document.querySelectorAll("[data-tab]").forEach(function (b) { b.onclick = function () { self.tab = b.getAttribute("data-tab"); self.sync(); }; });
      $("b-clear").onclick = function () { window.Query.reset(); };
      $("b-in").onclick = function () { if (window.App.map) { window.App.map.zoomIn(); } };
      $("b-out").onclick = function () { if (window.App.map) { window.App.map.zoomOut(); } };
      $("b-extent").onclick = function () { window.App.fullExtent(); };
      $("b-read").onclick = function () { $("readme").showModal(); };
      $("readme").addEventListener("close", function () { try { localStorage.setItem("tjk-read-v1", "1"); } catch (e) {} });
      if (!this.phone()) { B.add("open-contents", "open-tools"); }
      this.sync();
    },

    /* once per browser, after the language is known */
    firstVisit: function () {
      var seen = null;
      try { seen = localStorage.getItem("tjk-read-v1"); } catch (e) {}
      if (!seen) { $("readme").showModal(); }
    }
  };
  window.UI = UI;
  UI.init();
})();
