// Static checks of strings, files and the pure functions. Run from deploy/tjk: node tests/static.test.js
const assert = require("assert"), fs = require("fs"), path = require("path");
global.window = {};
const root = path.join(__dirname, ".."), rd = f => fs.readFileSync(path.join(root, f), "utf8"), js = f => JSON.parse(rd(f));
const Files = require("../js/files.js"), I18N = require("../js/i18n.js"), Names = require("../js/names.js"), Offline = require("../js/offline.js"), Review = require("../js/review.js");
window.I18N = I18N; window.Files = Files; window.Names = Names;
let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; };

// strings: same keys, same placeholders, no double spaces, no letters from the wrong alphabet
const tokens = s => (s.match(/\{\w+\}/g) || []).sort().join();
for (const d of ["i18n/", "avalanche/i18n/"]) {
  const en = js(d + "en.json"), K = Object.keys(en);
  for (const l of ["ru", "tg"]) {
    const o = js(d + l + ".json");
    assert.deepStrictEqual(Object.keys(o).filter(k => k[0] !== "_"), K, d + l + " keys"); n++;
    for (const k of K) {
      const s = o[k].text;
      ok(s && tokens(s) === tokens(en[k]), `${d}${l} ${k}: placeholders`);
      ok(!/ {2}|—/.test(s + en[k]), `${d}${l} ${k}: spacing or dash`);
      ok(!/[a-z][а-яё]|[а-яёғӣқӯҳҷ][a-z]/i.test(s), `${d}${l} ${k}: Latin letter inside a Cyrillic word`);
      if (l === "tg") { ok(!/[щыць]/i.test(s), `tg ${k}: letter outside the Tajik alphabet`); }
      else { ok(!/[ғӣқӯҳҷ]/i.test(s.replace("ТҶ", "")), `ru ${k}: Tajik letter`); }
    }
  }
}
// the avalanche catalogue figures stay out until their authors give permission to publish
for (const f of ["i18n/en.json", "i18n/ru.json", "i18n/tg.json", "methodology.html", "road.js", "data/road_check.json", "data/manifest.json"]) {
  ok(!/IWPHE|ИВП ГЭ|reference_p|spearman|inventory\.geojson/.test(rd("avalanche/" + f)), "avalanche/" + f + ": withheld catalogue");
}
// every key used in the pages and scripts exists
const base = js("i18n/en.json"), ava = { ...base, ...js("avalanche/i18n/en.json") };
// shell.js builds both maps; its road.* keys are only written on the avalanche map
const list = ["index.html", "methodology.html", "help.html", "review.html", "avalanche/index.html", "avalanche/methodology.html", "avalanche/road.js",
  ...fs.readdirSync(path.join(root, "js")).filter(f => f.endsWith(".js")).map(f => "js/" + f)];
for (const f of list) {
  const src = rd(f), dict = f.startsWith("avalanche") || f === "js/shell.js" ? ava : base;
  for (const m of [...src.matchAll(/data-i18n(?:-label)?=\\?"([\w.]+)\\?"/g), ...src.matchAll(/\bt\("([\w.]+)"[,)]/g)]) { if (!m[1].endsWith(".")) ok(dict[m[1]] !== undefined, f + " uses missing key " + m[1]); }
  if (f.endsWith(".html")) for (const m of src.matchAll(/(?:src|href)="([^"#:?]+)"/g)) {
    ok(fs.existsSync(path.join(root, path.dirname(f), m[1])), f + " links to missing " + m[1]);
  }
  ok(!/unpkg|googleapis|cdn\./.test(src), f + " loads nothing from other hosts");
  ok(!/(sk-|pk\.)[A-Za-z0-9]{12,}/.test(src), f + " no key-like string");
}
// data: every type, subtype and district has a label
for (const d of ["data/", "avalanche/data/"]) for (const f of ["facilities", "roads"]) for (const x of js(d + f + ".geojson").features) {
  const p = x.properties;
  if (!(base["sub." + p.subtype] && base["assettype." + p.asset_type] && (!p.adm2 || base["adm." + p.adm2]) && (!p.adm1 || base["adm." + p.adm1]))) { assert.fail("no label: " + JSON.stringify(p)); }
}
n++;
// offline list: files exist, size as stated, nothing in data/ forgotten
let size = 0;
for (const f of Offline.FILES) { const p = path.join(root, f.endsWith("/") || f === "" ? f + "index.html" : f); ok(fs.existsSync(p), "offline file " + f); size += fs.statSync(p).size; }
ok(Math.abs(size / 1e6 - Offline.MB) < 1, "offline size " + size / 1e6);
for (const d of ["data/", "avalanche/data/"]) for (const f of fs.readdirSync(path.join(root, d))) { ok(Offline.FILES.includes(d + f), "not saved offline: " + d + f); }

// numbers
const N = Files.parseNumber;
ok(N("1,5", true) === 1.5 && N("1.5", true) === 1.5 && N("2 000 000", true) === 2000000, "comma decimal");
ok(N("1,500", false) === 1500 && N("1,500.5", false) === 1500.5 && N("1.5", false) === 1.5, "English");
ok(N("1,5", false) === null, "1,5 in English is refused, not read as 15");
ok(N("-3", true) === null && N("abc", false) === null && N("", true) === null && N("1,2,3", true) === null, "bad input");
// CSV both ways, formula guard, quoting
for (const comma of [true, false]) {
  const txt = Files.toCsv(["a", "b", "c"], [{ a: 1.5, b: '=x;"y",z', c: null }], comma), back = Files.parseCsv(txt);
  ok(back.sep === (comma ? ";" : ","), "separator");
  assert.deepStrictEqual(back.rows[1], [comma ? "1,5" : "1.5", "'=x;\"y\",z", ""]); n++;
}
// names: 1 degree of latitude = 111.19 km
ok(Math.abs(Names.dist([71, 37], [71, 38]) - 111.19) < 0.1, "distance");
I18N.dict.en = base; for (const l of ["ru", "tg"]) { I18N.dict[l] = I18N.merge([js("i18n/" + l + ".json")]).text; }
const pl = (name, x, extra) => ({ properties: { name, ...extra }, geometry: { type: "Point", coordinates: x } });
const f = { properties: { asset_id: "s1", asset_type: "school", subtype: "school", name: "" }, geometry: { type: "Point", coordinates: [71, 37] } };
Names.init({ features: [pl("Abroad", [71, 37], { abroad: true }), pl("Хуҷанд", [71, 37.01], { ru: "Худжанд", en: "Khujand" })] }, {}, [f]);
I18N.lang = "tg"; ok(Names.asset(f.properties) === "Мактаб, дар наздикии Хуҷанд", Names.asset(f.properties));
I18N.lang = "en"; ok(Names.asset(f.properties) === "School near Khujand" && Names.asset({ ...f.properties, name: "No 5" }) === "No 5", "names");
ok(["хучанд", "Худжанд", "khuj", "Хуҷанд"].every(q => Names.find(q)) && !Names.find("zzz"), "search spellings");
ok(I18N.merge([{ a: { text: "x", reviewed: false } }, { a: { text: "y", reviewed: true } }]).unreviewed === 0, "override counts once");
ok(Review.sameTokens("{n} of {m}", "{m} аз {n}") && !Review.sameTokens("{n}", "{ n}"), "placeholders kept");
console.log("static tests passed:", n);
