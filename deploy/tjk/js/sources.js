/* sources.js: source table of the methodology pages, built from data/manifest.json.
   Author: Oliver Fletcher-Burgess
   The table is generated from the record of the build, so it lists the inputs that were used and names those that were not. */
(function () {
  "use strict";
  var USE = { susceptibility_map: "src.sus", dem: "src.dem", landcover: "src.lc", soil: "src.soil", precipitation: "src.rain", pga: "src.pga", inventory: "src.inventory", osm: "src.osm",
              population: "src.pop", boundaries: "src.adm", faults: "src.faults", energy_trackers: "src.energy", buildings: "src.buildings" };
  // credits as the providers ask for them; shown when the source was used
  var CREDITS = [
    ["susceptibility_map", "Rosi, A., Frodella, W., Nocentini, N., et al. (2023): Comprehensive landslide susceptibility map of Central Asia. Nat. Hazards Earth Syst. Sci. 23, 2229-2250, doi.org/10.5194/nhess-23-2229-2023. Data: World Bank Data Catalog, CC BY 4.0. Changed here: classes drawn from the authors' limits, two lowest classes joined, cells copied to a 30 m grid."],
    ["dem", "Copernicus DEM GLO-30: Produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved. The organisations in charge of the Copernicus programme by law or by delegation do not incur any liability for any use of the Copernicus WorldDEM-30."],
    ["landcover", "ESA WorldCover: © ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium."],
    ["dem", "Avalanche snow: contains modified Copernicus Sentinel data 2017-2026."],
    ["osm", "OpenStreetMap: © OpenStreetMap contributors, ODbL 1.0."]];

  window.renderSources = function (el, manifest, extraRows) {
    var t = function (k) { return window.I18N.t(k); };
    var esc = function (s) { return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); };
    var src = (manifest || {}).sources || {}, unused = [];
    var h = '<table><thead><tr><th>' + esc(t("meth.col_dataset")) + "</th><th>" + esc(t("meth.col_use")) + "</th><th>" + esc(t("meth.col_licence")) + "</th></tr></thead><tbody>";
    Object.keys(src).forEach(function (k) {
      if (k === "boundaries_adm1" || k === "boundaries_adm2") { return; }  // same product as adm0
      var s = src[k], base = k.indexOf("boundaries") === 0 ? "boundaries" : k;
      if (!s.ok) { unused.push(t(USE[base])); return; }
      var name = base === "boundaries" ? "geoBoundaries gbOpen TJK" : (base === "population" ? "WorldPop 2025, 100 m (" + s.name + ")" : s.name);
      var url = base === "boundaries" ? "https://www.geoboundaries.org" : s.url;
      h += "<tr><td>" + (/^https:\/\//.test(url || "") ? '<a href="' + esc(url) + '" rel="noopener">' + esc(name) + "</a>" : esc(name)) + "</td><td>" +
        esc(t(USE[base])) + "</td><td>" + esc(s.licence) + "</td></tr>";
    });
    (extraRows || []).forEach(function (r) { h += "<tr>" + r.map(function (c) { return "<td>" + esc(c) + "</td>"; }).join("") + "</tr>"; });
    h += "</tbody></table>";
    if (unused.length) { h += "<p><b>" + esc(t("meth.not_used")) + ":</b> " + esc(unused.join("; ")) + ".</p>"; }
    h += "<p><b>" + esc(t("meth.credits")) + ":</b></p><ul>" + CREDITS.filter(function (c) { return (src[c[0]] || {}).ok; }).map(function (c) { return '<li lang="en">' + esc(c[1]) + "</li>"; }).join("") + "</ul>";
    el.innerHTML = h;
  };
})();
