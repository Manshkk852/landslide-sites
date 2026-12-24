/* figures.js: the drawings and charts of the methodology page.
   Author: Oliver Fletcher-Burgess
   Drawings carry numbers only; the words stand in a list below each drawing, so every language fits and can be read by a
   screen reader. The drawings are schematic and not to scale. Chart values come from the data build. */
(function () {
  "use strict";
  var INK = "#151515", GROUND = "#b9b2a3", ROCK = "#8d8676", DF = "#6a3d9a", DF2 = "#cfc4e6", AV = "#08519c", AV2 = "#9ecae1", RIVER = "#5b9bd5", TEAL = "#00a89a", RED = "#bd0026", LAND = "#9aa0a6";
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function pin(n, x, y) {
    return '<g class="pin"><circle cx="' + x + '" cy="' + y + '" r="12" fill="#fff" stroke="' + INK + '" stroke-width="1.6"/><text x="' + x + '" y="' + (y + 5) + '" text-anchor="middle" font-size="14" font-weight="700" fill="' + INK + '">' + n + "</text></g>";
  }
  function svg(w, h, body, label) { return '<svg viewBox="0 0 ' + w + " " + h + '" role="img" aria-label="' + esc(label) + '">' + body + "</svg>"; }
  var line = function (d, c, w, extra) { return '<path d="' + d + '" fill="none" stroke="' + c + '" stroke-width="' + w + '" stroke-linejoin="round" stroke-linecap="round"' + (extra || "") + "/>"; };
  var area = function (d, c, extra) { return '<path d="' + d + '" fill="' + c + '"' + (extra || "") + "/>"; };
  var house = function (x, y) { return '<path d="M' + (x - 8) + " " + y + "v-9l8-7 8 7v9z" + '" fill="#fff" stroke="' + INK + '" stroke-width="1.5"/>'; };
  var frame = '<rect x="370" y="6" width="344" height="288" fill="#efece4" stroke="#d0d0d0"/><rect x="6" y="6" width="344" height="288" fill="#f4f8fb" stroke="#d0d0d0"/>';

  var DRAW = {
    holdout: function (cap) {
      var pts = [[60, 70], [95, 120], [48, 170], [110, 205], [150, 60], [170, 150], [205, 95], [215, 215], [255, 55], [90, 245], [165, 250], [270, 160], [300, 235], [560, 60], [610, 95], [650, 60], [600, 250], [660, 215], [545, 262], [325, 45], [480, 40], [330, 268], [440, 275]];
      var out = [[345, 105], [505, 118], [520, 205], [400, 238]], inn = [[385, 130], [420, 165], [455, 140], [470, 195], [400, 200], [440, 208]];
      var dots = function (l, c, x) { return l.map(function (p) { return '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="6" fill="' + c + '" stroke="#fff" stroke-width="1.5"' + (x || "") + "/>"; }).join(""); };
      return svg(720, 300, '<path d="M20 60 90 22 210 34 330 16 470 24 600 20 700 70 690 190 640 275 520 288 350 282 200 288 70 272 24 190z" fill="#efece4" stroke="' + ROCK + '" stroke-width="2"/>' +
        '<rect x="325" y="85" width="210" height="165" fill="#fff" fill-opacity=".75" stroke="' + INK + '" stroke-dasharray="6 5"/><rect x="365" y="112" width="130" height="110" fill="#fff" stroke="' + INK + '" stroke-width="2.5"/>' +
        dots(pts, "#00619b") + dots(out, "#c9c9c9") + dots(inn, RED) + pin(1, 128, 150) + pin(2, 345, 170) + pin(3, 436, 180), cap);
    },

    debris: function (cap) {
      // side view: slope falls to the right, the fan starts where the profile flattens
      var prof = "M14 50 L60 78 L104 122 L150 166 L196 200 L244 222 L292 236 L342 244";
      var side = area(prof + " L342 294 L14 294z", GROUND) + line(prof, ROCK, 2) + line("M60 78 L104 122 L132 149", RED, 6) +
        area("M150 166 L196 200 L244 222 L292 236 L292 229 L244 213 L196 190 L154 160z", DF) + line("M60 74 L342 238", INK, 1.8, ' stroke-dasharray="7 5"') + house(262, 224) + house(318, 238) +
        pin(1, 78, 122) + pin(3, 226, 150) + pin(4, 214, 250);
      // from above: channels join, the flow spreads on the fan, a river closes it off
      var up = area("M520 150 L420 262 L650 262z", DF2) + area("M520 146 L466 262 L584 262z", DF) + area("M650 176 l-26 40 h52z", DF2) +
        line("M430 22 L470 70 L508 104", DF, 2) + line("M520 16 L516 60 L508 104", DF, 3) + line("M596 24 L560 74 L508 104 L520 150", DF, 3) + line("M508 104 L520 150", DF, 8) +
        line("M676 40 L664 110 L650 178", DF2, 5) + line("M372 272 C450 262 560 284 712 270", RIVER, 11) +
        '<circle cx="430" cy="22" r="6" fill="' + RED + '"/><circle cx="520" cy="16" r="6" fill="' + RED + '"/><circle cx="596" cy="24" r="6" fill="' + RED + '"/><circle cx="676" cy="40" r="6" fill="' + RED + '"/>' +
        house(498, 226) + house(548, 214) + house(606, 246) + pin(2, 478, 112) + pin(4, 524, 192) + pin(5, 446, 218) + pin(5, 690, 178);
      return svg(720, 300, frame + side + up, cap);
    },

    avalanche: function (cap) {
      var prof = "M14 30 L56 62 L96 106 L134 150 L176 188 L224 216 L278 232 L342 240";
      var side = area(prof + " L342 294 L14 294z", GROUND) + line(prof, ROCK, 2) + area("M56 62 L96 106 L126 141 L132 134 L102 98 L62 55z", "#fff", ' stroke="' + AV + '" stroke-width="2"') +
        area("M134 150 L176 188 L224 216 L262 228 L264 221 L226 207 L180 178 L140 142z", AV) + line("M58 58 L262 226", INK, 1.8, ' stroke-dasharray="7 5"') +
        '<rect x="226" y="211" width="30" height="7" fill="#333"/>' + pin(1, 112, 72) + pin(2, 190, 138) + pin(5, 246, 190);
      var patch = function (x, y, r) { return '<ellipse cx="' + x + '" cy="' + y + '" rx="' + r + '" ry="' + r * 0.55 + '" fill="#fff" stroke="' + AV + '" stroke-width="2"/>'; };
      var up = line("M440 58 L470 100 L486 130", AV2, 8) + line("M500 50 L494 90 L486 130", AV2, 8) + line("M560 60 L520 104 L486 130", AV2, 9) + line("M486 130 L484 180 L478 236", AV, 17) +
        line("M650 70 L648 140 L640 214", AV2, 8) + line("M372 246 C450 232 560 252 712 236", "#333", 6) + line("M372 246 C450 232 560 252 712 236", "#fff", 1.4, ' stroke-dasharray="8 7"') +
        patch(440, 48, 26) + patch(502, 40, 24) + patch(566, 50, 28) + patch(650, 60, 20) +
        pin(1, 604, 40) + pin(3, 624, 150) + pin(4, 516, 180) + pin(5, 560, 262);
      return svg(720, 300, frame + side + up, cap);
    },

    satellite: function (cap) {
      var body = '<rect x="6" y="6" width="708" height="288" fill="#e9f1f7" stroke="#d0d0d0"/>' + area("M6 270 L140 150 L250 60 L330 24 L420 70 L520 140 L640 236 L714 262 L714 294 L6 294z", GROUND) +
        area("M206 96 L250 60 L330 24 L420 70 L456 95 L430 104 L398 92 L360 110 L322 96 L286 114 L250 98z", "#fff", ' stroke="#9db7c9" stroke-width="1.5"') +
        line("M150 104 L520 104", INK, 1.8, ' stroke-dasharray="7 5"') + area("M340 178 L364 172 L376 196 L388 236 L372 252 L350 246 L346 214z", "#fff", ' stroke="' + TEAL + '" stroke-width="4"') +
        line("M362 116 L360 168", AV2, 5) + line("M560 104 L560 200", INK, 1.6) + line("M552 104 h16 M552 200 h16", INK, 1.6) + '<text x="574" y="158" font-size="15" fill="' + INK + '">100 m</text>' +
        '<g transform="translate(618 40) rotate(20)"><rect x="-9" y="-8" width="18" height="16" fill="#4a4a4a"/><rect x="-40" y="-5" width="26" height="10" fill="#00619b"/><rect x="14" y="-5" width="26" height="10" fill="#00619b"/></g>' +
        line("M600 58 L420 180", "#4a4a4a", 1.2, ' stroke-dasharray="3 5"') + pin(1, 176, 104) + pin(2, 316, 214) + pin(3, 654, 74);
      return svg(720, 300, body, cap);
    }
  };

  /* horizontal or vertical bars with their values written on them; no colour-only information */
  function bars(rows, series, max, unit) {
    return '<div class="bars">' + (series.length > 1 ? '<div class="blg">' + series.map(function (s) { return '<span><i style="background:' + s[1] + '"></i>' + esc(s[0]) + "</span>"; }).join("") + "</div>" : "") +
      rows.map(function (r) {
        return '<div class="brow"><div class="bl">' + r.label + '</div><div class="bs">' + r.v.map(function (v, i) {
          return '<div class="b" title="' + esc(series[i][0]) + '"><i style="width:' + (78 * v / max).toFixed(1) + "%;background:" + series[i][1] + '"></i><span>' + window.I18N.num(v, v < 10 ? 1 : 0) + (unit || " %") + "</span></div>";
        }).join("") + "</div></div>";
      }).join("") + "</div>";
  }

  var Figures = {
    /* flow chart in plain HTML so that it wraps on a phone */
    overview: function () {
      var word = function (k) { return esc(window.I18N.t("fig1." + k)); }, h = '<div class="flow"><div class="fh">' + word("c1") + '</div><div class="fh">' + word("c2") + '</div><div class="fh">' + word("c3") + "</div>";
      ["ls", "df", "av"].forEach(function (c, i) {
        var n = i + 1;
        h += '<div class="fb">' + word("d" + n) + '</div><div class="fb m ' + c + '">' + word("m" + n) + '</div><div class="fb l ' + c + '">' + word("l" + n) + "</div>";
      });
      return h + '<div class="fd" aria-hidden="true"></div><div class="fb w"><b>' + word("e_h") + "</b>" + word("e") + '</div><div class="fb w"><b>' + word("u_h") + "</b>" + word("u") + '</div><div class="fb w t"><b>' + word("t_h") + "</b>" + word("t") + "</div></div>";
    },

    html: function (n, kind, keys, vars, data) {
      var t = function (k, v) { return window.I18N.t(k, v); }, id = "fig" + n, cap = t(id + ".cap", vars), body;
      if (kind === "overview") { body = this.overview(); }
      else if (kind === "classes") {
        var land = [45, 25, 15, 10, 5];
        body = bars([5, 4, 3, 2, 1].map(function (c) { return { label: '<span class="chip c' + c + '">' + c + "</span>", v: [100 * data[c], land[c - 1]] }; }), [[t("fig3.a"), "#00619b"], [t("fig3.b"), LAND]], 50);
      } else if (kind === "release") {
        var s = data.release_steps_km2.map(function (x) { return window.I18N.num(100 * x, 1); });
        body = '<div class="bx">' + esc(t("fig7.x")) + "</div>" + bars(data.share_with_deposits.map(function (v, i) {
          return { label: i === 0 ? "&lt; " + s[0] : (i === s.length ? "&gt; " + s[i - 1] : s[i - 1] + "-" + s[i]), v: [100 * v] };
        }), [[t("fig7.cap"), "#08519c"]], 40);
      } else { body = DRAW[kind](cap); }
      return '<figure id="' + id + '">' + body + (keys ? '<ol class="keys">' + Array.apply(null, Array(keys)).map(function (_, i) { return "<li>" + esc(t(id + ".k" + (i + 1))) + "</li>"; }).join("") + "</ol>" : "") +
        "<figcaption><b>" + esc(t("meth.fig", { n: n })) + "</b> " + esc(cap) + "</figcaption></figure>";
    }
  };
  window.Figures = Figures;
})();
