// Known-answer tests for js/report.js pure functions. Run: node tests/report.test.js
const assert = require("assert");
global.window = {};
window.Files = require("../js/files.js");
const R = require("../js/report.js");
const pt = (id, type, cls, df, mf, adm2, xy) => ({ type: "Feature", geometry: { type: "Point", coordinates: xy || [71.5, 37.5] },
  properties: { asset_id: id, asset_type: type, max_class: cls, runout_code: df ? 2 : (mf ? 1 : 0), in_runout_debris_flow: df, in_runout_mudflow: mf, adm2: adm2 || "A", adm1: "GBAO", name: id } });
const road = (id, cls, km, coords) => ({ type: "Feature", geometry: { type: "LineString", coordinates: coords || [[71.1, 37.1], [71.2, 37.2]] },
  properties: { asset_id: id, asset_type: "road", max_class: cls, runout_code: 0, in_runout_debris_flow: false, in_runout_mudflow: false, length_km: km, adm2: "B", adm1: "GBAO" } });
let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; };

// level rule
ok(R.level({ max_class: 1, in_runout_debris_flow: true }) === 4, "main debris-flow zone -> 4");
ok(R.level({ max_class: 5 }) === 4, "class 5 -> 4");
ok(R.level({ max_class: 4 }) === 3, "class 4 -> 3");
ok(R.level({ max_class: 2, in_runout_mudflow: true }) === 2 && R.level({ max_class: 4, in_runout_mudflow: true }) === 3, "other zone only -> 2, class 4 stays 3");
ok(R.level({ max_class: 3 }) === 2, "class 3 -> 2");
ok(R.level({ max_class: 2 }) === 1 && R.level({ max_class: 0 }) === 1, "class 0-2 -> 1");

const F = [pt("h1", "hospital", 5, false, false), pt("s1", "school", 3, false, false), pt("s2", "school", 2, false, true, "C"),
  pt("s3", "school", 1, false, false), road("r1", 4, 2.5), road("r2", 2, 1.5, [[72.5, 38.5], [72.6, 38.6]])];

// area filter
ok(R.inArea(F[2], { kind: "adm2", value: "C" }) && !R.inArea(F[1], { kind: "adm2", value: "C" }), "adm2 filter");
ok(R.inArea(F[4], { kind: "bbox", bbox: [71.15, 37.15, 71.3, 37.3] }), "road with a vertex in box");
ok(!R.inArea(F[5], { kind: "bbox", bbox: [71, 37, 72, 38] }), "road outside box");
ok(F.filter(f => R.inArea(f, { kind: "all" })).length === 6, "all");

// summary: schools levels 2,2,1 (class 3; other zone only; none); roads km 2.5 at level 3, 1.5 at level 1
const s = R.summarise(F);
ok(s.total === 6, "total 6");
ok(s.types.school.n === 3 && s.types.school.byLevel[1] === 1 && s.types.school.byLevel[2] === 2 && s.types.school.byLevel[3] === 0, "school matrix");
ok(Math.abs(s.types.road.km - 4.0) < 1e-9 && s.types.road.kmByLevel[3] === 2.5 && s.types.road.kmByLevel[1] === 1.5, "road km by level");
const sumLv = [1, 2, 3, 4].reduce((a, l) => a + s.types.school.byLevel[l], 0);
ok(sumLv === s.types.school.n, "levels sum to count");

// valuation blank by default -> null outputs
const A = JSON.parse(JSON.stringify(R.assumptions));
ok(R.valuate(F[0], A).damage === null && R.valuate(F[0], A).casualties === null, "blank gives null");

// hand-worked valuation: hospital 2,000,000 USD, 50 people; level 4 damage 40 %, casualty 10 %
A.types.hospital = { value: 2000000, people: 50 }; A.levels[4] = { damage: 40, casualty: 10 };
const v = R.valuate(F[0], A);
ok(v.damage === 800000 && v.casualties === 5, "hospital 800,000 USD and 5 people");
// road per km: 1,000,000 USD/km, 2 people/km; level 3 damage 25 %, casualty 1 % -> r1 2.5 km: 625,000 USD, 0.05
A.types.road = { value: 1000000, people: 2 }; A.levels[3] = { damage: 25, casualty: 1 };
const vr = R.valuate(F[4], A);
ok(vr.damage === 625000 && Math.abs(vr.casualties - 0.05) < 1e-12, "road per km");
// override replaces type value
A.overrides = R.parseOverrides("﻿asset_id,value_usd,people\r\nh1,\"\",\nh1,3000000,20\n");
const vo = R.valuate(F[0], A);
ok(vo.damage === 1200000 && vo.casualties === 2, "override 3,000,000 x 40 % and 20 x 10 %");
ok(R.parseOverrides("asset_id,value_usd\nx,1 000\n").x.value === 1000, "spaces in numbers");
ok(R.parseOverrides("asset_id,value_usd\nx,-5\n").x === undefined, "negative rejected, line ignored");
ok(R.parseOverrides("asset_id;value_usd;people\nx;1 000,5;2\n").x.value === 1000.5, "file saved by Excel in Russian or Tajik");
assert.throws(() => R.parseOverrides("id,value\n1,2"), /asset_id/); n++;

// ranking and totals
const ranked = R.rank(F, A);
ok(ranked[0].f.properties.asset_id === "h1", "hospital first (level 4)");
ok(ranked[ranked.length - 1].v.level === 1, "level 1 last");
const t = R.totals(ranked);
ok(t.damage === 1200000 + 625000 && t.damageN === 2, "total damage = sum of valued assets");
ok(Math.abs(t.byLevel[4].damage + t.byLevel[3].damage - t.damage) < 1e-9, "level totals sum to total");
console.log("report tests passed:", n);
