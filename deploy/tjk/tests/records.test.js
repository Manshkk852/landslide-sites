// Known-answer tests for the pure functions of js/records.js. Run: node tests/records.test.js
const assert = require("assert");
global.window = {};
window.Files = require("../js/files.js");
const R = require("../js/records.js");
let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; };

// reading: English and Russian/Tajik files, words in three languages, bad lines counted
let p = R.parse("lon,lat,date,type,note\n71.5,37.5,2023-02-16,Avalanche,x\n71.6,abc,,,\n200,37,,,\n", "landslide");
ok(p.rows.length === 1 && p.bad === 2 && p.rows[0].type === "avalanche" && p.rows[0].date === "2023-02-16", "English file");
p = R.parse("Широта;Долгота;Дата;Тип\n37,5;71,5;16.02.2023;сель\n37,6;71,6;;\n", "landslide");
ok(p.rows.length === 2 && p.rows[0].lat === 37.5 && p.rows[0].lon === 71.5 && p.rows[0].type === "debris_flow" && p.rows[1].type === "landslide", "Russian file, decimal comma, default type");
p = R.parse("Арз;Тӯл;Сана;Навъ\n37,5;71,5;2024;тарма\n", "landslide");
ok(p.rows[0].type === "avalanche" && p.rows[0].lat === 37.5, "Tajik file");
ok(R.kind("Ярч") === "landslide" && R.kind("оползень") === "landslide" && R.kind("mudflow") === "debris_flow" && R.kind("лавина") === "avalanche" && R.kind("zzz") === null, "event words");
assert.throws(() => R.parse("a,b\n1,2", "landslide"), /columns/); n++;

// class lookup on a 10 x 10 image over 0.01 degrees at the equator: one pixel is 111.32 m
const g = { w: 10, h: 10, west: 0, east: 0.01, north: 0.01, south: 0, codes: new Uint8Array(100), mask: new Uint8Array(100).fill(1) };
g.codes[5 * 10 + 5] = 4; g.mask[0] = 0;
const c = i => (i + 0.5) / 1000;
ok(R.codeAt(g, c(5), 0.01 - c(5), 0) === 4 && R.codeAt(g, c(4), 0.01 - c(5), 0) === 0, "own cell only");
ok(R.codeAt(g, c(4), 0.01 - c(5), 120) === 4 && R.codeAt(g, c(3), 0.01 - c(5), 120) === 0, "within 120 m: next cell yes, second cell no");
ok(R.codeAt(g, 0.02, 0.005, 0) === null && R.codeAt(g, c(0), 0.01 - c(0), 0) === null, "outside the image or the mask");

// AUC by hand: records 2,2,1 against random 2,1,0,0 -> (3.5 + 3.5 + 2.5) / 12
const a = [2, 2, 1], b = [2, 1, 0, 0];
ok(R.stats(a, b, 2).auc === null, "no score below 10 records");
const big = [].concat(a, a, a, a), s = R.stats(big, b, 2);
ok(Math.abs(s.auc - 9.5 / 12) < 1e-12, "AUC " + s.auc);
ok(s.ci[0] <= s.auc && s.auc <= s.ci[1] && s.ci[0] > 0.6, "interval holds the score");
ok(s.records.join() === "0,4,8" && s.random.join() === "2,1,1" && s.n === 12, "counts");
const same = R.stats(Array(50).fill(1), Array(50).fill(1), 2);
ok(same.auc === 0.5 && same.ci[0] === 0.5, "all ties give 0.5");
ok(JSON.stringify(R.stats(big, b, 2)) === JSON.stringify(s), "repeatable");
console.log("records tests passed:", n);
