/* files.js: CSV writing and reading, number entry, file download. Shared by query.js and report.js.
   Author: Oliver Fletcher-Burgess

   Excel on a computer set to Russian or Tajik expects ";" between columns and a decimal comma. A comma-separated
   file with decimal points opens there in one column, or turns 1.5 into a date. The CSV therefore follows the
   interface language, and the reader accepts both forms. */
(function () {
  "use strict";
  var Files = {
    /* "1,5" is 1.5 in Russian and Tajik; "1,500" is 1500 in English. */
    parseNumber: function (v, commaDecimal) {
      if (v === "" || v === null || v === undefined) { return null; }
      var s = String(v).replace(/[\s\u00a0\u202f]/g, "");
      if (commaDecimal) {
        if ((s.match(/,/g) || []).length > 1) { return null; }
        s = s.replace(",", ".");
      } else if (/,/.test(s)) {
        if (!/^\d{1,3}(,\d{3})+(\.\d*)?$/.test(s)) { return null; }        // "1,5" in English is a likely slip: refuse, do not read 15
        s = s.replace(/,/g, "");
      }
      if (!/^\d*\.?\d+$|^\d+\.$/.test(s)) { return null; }
      return Number(s);
    },

    toCsv: function (cols, rows, commaDecimal) {
      var sep = commaDecimal ? ";" : ",";
      function cell(v) {
        if (v === null || v === undefined) { return ""; }
        if (typeof v === "number") { var n = String(v); return commaDecimal ? n.replace(".", ",") : n; }
        var s = String(v);
        if (/^[=+\-@\t\r]/.test(s)) { s = "'" + s; }                      // stop spreadsheet formula injection from OSM names
        return s.indexOf(sep) >= 0 || /["\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
      }
      return "\ufeff" + [cols.join(sep)].concat(rows.map(function (r) {     // BOM so that Excel reads Cyrillic
        return cols.map(function (c) { return cell(r[c]); }).join(sep);
      })).join("\r\n") + "\r\n";
    },

    /* Returns { sep, rows: [[...]] }. Handles quoted cells. */
    parseCsv: function (text) {
      text = String(text).replace(/^\ufeff/, "");
      var head = text.split(/\r?\n/)[0] || "";
      var sep = (head.match(/;/g) || []).length > (head.match(/,/g) || []).length ? ";" : ",";
      var rows = [], row = [], cur = "", q = false;
      for (var i = 0; i < text.length; i++) {
        var c = text[i];
        if (q) {
          if (c === '"' && text[i + 1] === '"') { cur += '"'; i++; } else if (c === '"') { q = false; } else { cur += c; }
        } else if (c === '"') { q = true; }
        else if (c === sep) { row.push(cur); cur = ""; }
        else if (c === "\n") { row.push(cur.replace(/\r$/, "")); rows.push(row); row = []; cur = ""; }
        else { cur += c; }
      }
      if (cur || row.length) { row.push(cur.replace(/\r$/, "")); rows.push(row); }
      return { sep: sep, rows: rows.filter(function (r) { return r.some(function (x) { return x.trim(); }); }) };
    },

    save: function (name, content, type) {
      var a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([content], { type: type }));
      a.download = name;
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    }
  };
  window.Files = Files;
  if (typeof module !== "undefined") { module.exports = Files; }
})();
