"""
calib_s2b_rf.py
Follow-up to S2: is the random forest's spatial AUC (0.801) real skill, or does it come from smooth regional
inputs that stand in for location?

Author: Oliver Fletcher-Burgess

Tests, on the S1 sample table (same rows as S2):
  1. Leave-one-district-out (ADM2) AUC for three random forests:
       ALL       slope, plan and profile curvature, log contributing area, land cover, soil, mean and
                 99th percentile precipitation, PGA (the S2 M4 inputs)
       LOCAL     the same without the regional fields (precipitation and PGA)
       LOCATION  longitude and latitude only (a model that can only learn where landslides were mapped)
     A district is scored when it holds at least 10 presence and 10 absence samples; within a district the
     AUC measures ranking of landslide against non-landslide cells there, which regional fields cannot help.
  2. Spatial block cross-validation (10 km blocks, 5 folds, 2 repeats) for LOCAL and LOCATION, to set
     against the S2 figure for ALL.
  3. Impurity importance of each input in the ALL forest fitted on every row.
Comparison: the S2 website candidate M2 had leave-one-district-out median 0.594, minimum 0.129.

Forest settings: 150 trees, min_samples_leaf 20, max_samples 0.3 (to fit the free runner time), balanced
class weights. S2 used 200 trees without max_samples; the spatial CV for ALL is therefore taken from S2.

Usage: python calib_s2b_rf.py --raw work-pilot/raw --calib ../../calibration
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np

import calib_common as cc
import calib_s2 as s2
import lstk

SETS = {
    "ALL": ["slope", "plan", "profc", "log_area", "landcover", "soil", "precip_mean", "precip_p99", "pga"],
    "LOCAL": ["slope", "plan", "profc", "log_area", "landcover", "soil"],
    "LOCATION": ["lon", "lat"],
}


def forest():
    from sklearn.ensemble import RandomForestClassifier
    return RandomForestClassifier(150, min_samples_leaf=20, max_samples=0.3, n_jobs=-1, random_state=0,
                                  class_weight="balanced")


def districts(df, adm2_path):
    import geopandas as gpd
    pts = gpd.GeoDataFrame(df[["lon", "lat"]], geometry=gpd.points_from_xy(df["lon"], df["lat"]), crs=4326)
    adm = gpd.read_file(adm2_path).to_crs(4326)
    j = gpd.sjoin(pts, adm[["shapeName", "geometry"]], how="left", predicate="within")
    return j["shapeName"].groupby(level=0).first().reindex(df.index).fillna("unknown").values


def lodo(X, y, dist):
    out = {}
    for d in np.unique(dist):
        te = dist == d
        if d == "unknown" or y[te].sum() < 10 or (1 - y[te]).sum() < 10:
            continue
        rf = forest().fit(X[~te], y[~te])
        s = rf.predict_proba(X[te])[:, 1]
        out[d] = cc.auc(s[y[te] == 1], s[y[te] == 0], n_boot=0)["auc"]
    v = np.array(list(out.values()), float)
    return {"districts": len(out), "median_auc": round(float(np.median(v)), 3), "min_auc": round(float(v.min()), 3),
            "max_auc": round(float(v.max()), 3), "share_above_0_7": round(float((v > 0.7).mean()), 3),
            "per_district": {str(k): round(float(a), 3) for k, a in out.items()}}


def spatial_cv(df, X, y, repeats=2, k=5, seed=11):
    rng = np.random.default_rng(seed)
    v = []
    for _ in range(repeats):
        fid = s2.folds(df, rng, k)
        for f in range(k):
            te, tr = fid == f, fid != f
            if y[te].sum() < 5 or (1 - y[te]).sum() < 5:
                continue
            s = forest().fit(X[tr], y[tr]).predict_proba(X[te])[:, 1]
            v.append(cc.auc(s[y[te] == 1], s[y[te] == 0], n_boot=0)["auc"])
    v = np.array(v, float)
    return {"mean": round(float(v.mean()), 3), "p2_5": round(float(np.percentile(v, 2.5)), 3),
            "p97_5": round(float(np.percentile(v, 97.5)), 3), "n_folds": int(len(v))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--calib", required=True)
    a = ap.parse_args()
    import prep_pilot as pp
    calib, raw = Path(a.calib).resolve(), Path(a.raw).resolve()
    t0 = time.time()
    df = s2.load(calib)
    y = df["presence"].values.astype(float)
    dist = districts(df, pp.boundaries(raw)["ADM2"])
    lstk.log(f"S2b: {len(df)} rows, {int(y.sum())} presence, {len(np.unique(dist))} districts")
    s2rep = json.loads((calib / "s2_report.json").read_text())
    rep = {"rows": int(len(df)), "presence": int(y.sum()),
           "forest": "150 trees, min_samples_leaf 20, max_samples 0.3, balanced class weights",
           "reference": {"M4_ALL_spatial_cv_S2": s2rep["spatial_cv"]["M4"],
                         "M2_lodo_S2": {k: s2rep["leave_one_district_out"][k] for k in ("districts", "median_auc", "min_auc")}},
           "sets": {k: v for k, v in SETS.items()}, "lodo": {}, "spatial_cv": {}}
    for name, cols in SETS.items():
        cols = [c for c in cols if c in df and df[c].notna().any()]
        X = df[cols].fillna(-999).values
        rep["lodo"][name] = lodo(X, y, dist)
        lstk.log(f"LODO {name}: median {rep['lodo'][name]['median_auc']}, min {rep['lodo'][name]['min_auc']} "
                 f"({rep['lodo'][name]['districts']} districts); {time.time() - t0:.0f} s")
        if name != "ALL":
            rep["spatial_cv"][name] = spatial_cv(df, X, y)
            lstk.log(f"Spatial CV {name}: {rep['spatial_cv'][name]}")
        else:
            rf = forest().fit(X, y)
            rep["importance_ALL"] = {c: round(float(v), 4) for c, v in sorted(zip(cols, rf.feature_importances_), key=lambda t: -t[1])}
    rep["seconds"] = round(time.time() - t0)
    (calib / "s2b_rf_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")

    L, S = rep["lodo"], rep["spatial_cv"]
    lines = ["# S2b random forest checks", "",
             f"Rows {rep['rows']}, presence {rep['presence']}. Forest: {rep['forest']}.", "",
             "| Model | Inputs | Spatial CV AUC (2.5 to 97.5 %) | Leave-one-district-out median (min to max) | Districts above 0.7 |",
             "|---|---|---|---|---|"]
    m4 = rep["reference"]["M4_ALL_spatial_cv_S2"]
    lines.append(f"| RF ALL | {', '.join(SETS['ALL'])} | {m4['mean']} ({m4['p2_5']} to {m4['p97_5']}), from S2 | "
                 f"{L['ALL']['median_auc']} ({L['ALL']['min_auc']} to {L['ALL']['max_auc']}) | {round(100 * L['ALL']['share_above_0_7'])} % of {L['ALL']['districts']} |")
    for n in ("LOCAL", "LOCATION"):
        lines.append(f"| RF {n} | {', '.join(SETS[n])} | {S[n]['mean']} ({S[n]['p2_5']} to {S[n]['p97_5']}) | "
                     f"{L[n]['median_auc']} ({L[n]['min_auc']} to {L[n]['max_auc']}) | {round(100 * L[n]['share_above_0_7'])} % of {L[n]['districts']} |")
    m2 = rep["reference"]["M2_lodo_S2"]
    lines += [f"| M2 fitted index (S2) | expert scores | 0.59 | {m2['median_auc']} (min {m2['min_auc']}) | |", "",
              "Importance in the ALL forest: " + ", ".join(f"{k} {v}" for k, v in rep["importance_ALL"].items()) + "."]
    (calib / "S2B-RF-REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    lstk.log(f"S2b done in {rep['seconds']} s")


if __name__ == "__main__":
    main()
