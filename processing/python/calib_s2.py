"""
calib_s2.py
Stage S2 of the calibration plan: fit and test on the S1 sample table.

Author: Oliver Fletcher-Burgess

Models (all scored on the same spatial cross-validation folds):
  M0  current expert index (params.json, no fitting)
  M1  expert factor scores, weights fitted (non-negative logistic regression), slope gate kept
  M2  expert factor scores plus a slope score, weights fitted, no multiplicative gate
  M3  frequency-ratio log-odds sum over decile bins (categorical factors by class)
  M4  random forest on raw values (comparison only)

Cross-validation: 10 km blocks, 5 folds, 10 repeats with random block offsets; random 5-fold CV for
the gap; leave-one-district-out (ADM2) for the chosen website model.
Outputs: calibration/s2_report.json, calibration/S2-REPORT.md, calibration/params_candidate_v0.2.0.json
(params.json itself is changed only in S4).

Usage: python calib_s2.py --raw work-calib/raw --calib ../../calibration
"""
import argparse
import copy
import json
from pathlib import Path

import numpy as np
import pandas as pd

import calib_common as cc
import lstk

BLOCK_M = 10000
FACTORS = ["plan_curvature", "profile_curvature", "contributing_area", "land_cover", "soil",
           "precip_mean", "precip_p99", "pga"]


def load(calib):
    parts = [pd.read_csv(p) for p in sorted((calib / "samples").glob("*.csv")) if p.stat().st_size > 50]
    df = pd.concat(parts, ignore_index=True)
    rp = calib / "rain_points.csv"
    if rp.exists():
        from scipy.spatial import cKDTree
        r = pd.read_csv(rp)
        r = r[r["done"] == 1]
        if len(r):
            d, i = cKDTree(r[["lon", "lat"]].values).query(df[["lon", "lat"]].values)
            ok = d <= 0.2
            df["precip_mean"] = np.where(ok, r["precip_mean_mm"].values[i], np.nan)
            df["precip_p99"] = np.where(ok, r["precip_p99_mm"].values[i], np.nan)
    if "pga_475" in df:
        df["pga"] = df["pga_475"]
    return df


def scores_at_points(df, P):
    raw = {k: df[k].values.astype(float) for k in ("elev", "slope", "plan", "profc", "log_area") if k in df}
    for k in ("landcover", "soil", "precip_mean", "precip_p99", "pga"):
        if k in df and df[k].notna().any():
            raw[k] = df[k].values.astype(float)
    raw["valid"] = np.isfinite(raw["elev"])
    return raw, cc.factor_scores(raw, P)


def fit_nonneg_logit(X, y, l2=1e-3):
    """Logistic regression with non-negative weights (intercept free), L-BFGS-B."""
    from scipy.optimize import minimize
    n, k = X.shape
    wpos = len(y) / (2 * max(y.sum(), 1)); wneg = len(y) / (2 * max((1 - y).sum(), 1))
    sw = np.where(y == 1, wpos, wneg)

    def f(theta):
        b, w = theta[0], theta[1:]
        z = b + X @ w
        p = 1 / (1 + np.exp(-z))
        eps = 1e-9
        loss = -np.sum(sw * (y * np.log(p + eps) + (1 - y) * np.log(1 - p + eps))) / n + l2 * np.sum(w * w)
        g = sw * (p - y) / n
        return loss, np.concatenate([[g.sum()], X.T @ g + 2 * l2 * w])

    res = minimize(f, np.zeros(k + 1), jac=True, method="L-BFGS-B", bounds=[(None, None)] + [(0, None)] * k)
    return res.x


def fr_model(train, test, cols, cats):
    """Frequency-ratio log-odds sum; bins from training data."""
    score = np.zeros(len(test))
    for c in cols:
        if c in cats:
            tb, sb = train[c].fillna(-1).values, test[c].fillna(-1).values
        else:
            q = np.unique(np.nanquantile(train[c], np.linspace(0, 1, 11)))
            tb = np.digitize(train[c].values, q[1:-1]); sb = np.digitize(test[c].values, q[1:-1])
        y = train["presence"].values
        tot1, tot = max(y.sum(), 1), len(y)
        fr = {}
        for b in np.unique(tb):
            m = tb == b
            p1 = (y[m].sum() + 0.5) / tot1
            pa = (m.sum() + 0.5) / tot
            fr[b] = np.log(p1 / pa)
        score += np.array([fr.get(b, 0.0) for b in sb])
    return score


def folds(df, rng, k=5, block=BLOCK_M):
    ox, oy = rng.uniform(0, block, 2)
    bx = np.floor((df["x_utm"].values + ox) / block).astype(int)
    by = np.floor((df["y_utm"].values + oy) / block).astype(int)
    bid = bx * 100000 + by
    # keep each landslide in one block: use the block of its first presence row
    pres = df["presence"].values == 1
    first = {}
    for pid, b in zip(df["poly_id"].values[pres], bid[pres]):
        first.setdefault(pid, b)
    bid = np.where(pres, [first.get(p, b) for p, b in zip(df["poly_id"].values, bid)], bid)
    ub = np.unique(bid)
    assign = dict(zip(ub, rng.permutation(len(ub)) % k))
    return np.array([assign[b] for b in bid])


def evaluate(df, P, repeats=10, k=5, seed=11):
    raw, sc = scores_at_points(df, P)
    y = df["presence"].values.astype(float)
    have = [f for f in FACTORS if f in sc]
    S = P["susceptibility"]
    lo, hi = S["slope_gate"]["ramp_deg"]
    gate = lstk.ramp(raw["slope"], lo, hi)
    Xs = np.column_stack([np.nan_to_num(sc[f], nan=0.5) for f in have])
    slope_score = lstk.ramp(raw["slope"], 10, 45)
    m0 = cc.index(raw, P, scores=sc)
    rawcols = [c for c in ("slope", "plan", "profc", "log_area", "landcover", "soil", "precip_mean", "precip_p99", "pga")
               if c in df and df[c].notna().any()]
    cats = {"landcover", "soil"}
    res = {m: [] for m in ("M0", "M1", "M2", "M3", "M4")}
    rnd = {m: [] for m in ("M1", "M3")}
    w1s, w2s = [], []
    rng = np.random.default_rng(seed)
    from sklearn.ensemble import RandomForestClassifier

    def run(fid, store, keep_w):
        for f in range(k):
            te, tr = fid == f, fid != f
            if y[te].sum() < 5 or (1 - y[te]).sum() < 5:
                continue
            out = {}
            out["M0"] = cc.auc(m0[te][y[te] == 1], m0[te][y[te] == 0], n_boot=0)["auc"]
            X1 = Xs * gate[:, None]
            th = fit_nonneg_logit(X1[tr], y[tr]); out["M1"] = cc.auc(*(lambda s: (s[y[te] == 1], s[y[te] == 0]))(X1[te] @ th[1:]), n_boot=0)["auc"]
            if keep_w: w1s.append(th[1:])
            X2 = np.column_stack([Xs, slope_score])
            th2 = fit_nonneg_logit(X2[tr], y[tr]); out["M2"] = cc.auc(*(lambda s: (s[y[te] == 1], s[y[te] == 0]))(X2[te] @ th2[1:]), n_boot=0)["auc"]
            if keep_w: w2s.append(th2[1:])
            s3 = fr_model(df[tr], df[te], rawcols, cats); out["M3"] = cc.auc(s3[y[te] == 1], s3[y[te] == 0], n_boot=0)["auc"]
            if "M4" in store:
                Xr = df[rawcols].fillna(-999).values
                rf = RandomForestClassifier(200, min_samples_leaf=20, n_jobs=-1, random_state=0, class_weight="balanced")
                rf.fit(Xr[tr], y[tr]); s4 = rf.predict_proba(Xr[te])[:, 1]
                out["M4"] = cc.auc(s4[y[te] == 1], s4[y[te] == 0], n_boot=0)["auc"]
            for m in store:
                if out.get(m) is not None:
                    store[m].append(out[m])

    for r in range(repeats):
        run(folds(df, rng, k), res, keep_w=True)
    for r in range(2):
        fid = rng.permutation(len(df)) % k
        run(fid, rnd, keep_w=False)

    def summ(v):
        v = np.array(v, float)
        return {"mean": round(float(v.mean()), 3), "p2_5": round(float(np.percentile(v, 2.5)), 3),
                "p97_5": round(float(np.percentile(v, 97.5)), 3), "n_folds": int(len(v))} if len(v) else None

    rep = {"factors": have, "rows": int(len(df)), "presence": int(y.sum()),
           "polygons": int(df.loc[df["presence"] == 1, "poly_id"].nunique()),
           "spatial_cv": {m: summ(v) for m, v in res.items()},
           "random_cv": {m: summ(v) for m, v in rnd.items()}}
    w1 = np.mean(w1s, axis=0); w2 = np.mean(w2s, axis=0)
    rep["weights_M1"] = dict(zip(have, np.round(w1 / max(w1.sum(), 1e-9), 4).tolist()))
    rep["weights_M2"] = dict(zip(have + ["slope_score_10_45"], np.round(w2 / max(w2.sum(), 1e-9), 4).tolist()))
    return rep


def lodo(df, P, adm2_path, model, weights):
    """Leave-one-district-out AUC for the chosen model (M1 or M2) with weights refitted each time."""
    import geopandas as gpd
    pts = gpd.GeoDataFrame(df[["lon", "lat"]], geometry=gpd.points_from_xy(df["lon"], df["lat"]), crs=4326)
    adm = gpd.read_file(adm2_path).to_crs(4326)
    j = gpd.sjoin(pts, adm[["shapeName", "geometry"]], how="left", predicate="within")
    dist = j["shapeName"].groupby(level=0).first().reindex(df.index).fillna("unknown").values
    raw, sc = scores_at_points(df, P)
    y = df["presence"].values.astype(float)
    have = [f for f in FACTORS if f in sc]
    Xs = np.column_stack([np.nan_to_num(sc[f], nan=0.5) for f in have])
    lo, hi = P["susceptibility"]["slope_gate"]["ramp_deg"]
    X = Xs * lstk.ramp(raw["slope"], lo, hi)[:, None] if model == "M1" else np.column_stack([Xs, lstk.ramp(raw["slope"], 10, 45)])
    out = {}
    for d in np.unique(dist):
        te = dist == d
        if y[te].sum() < 10 or (1 - y[te]).sum() < 10:
            continue
        th = fit_nonneg_logit(X[~te], y[~te])
        s = X[te] @ th[1:]
        out[d] = cc.auc(s[y[te] == 1], s[y[te] == 0], n_boot=0)["auc"]
    v = np.array(list(out.values()), float)
    return {"districts": len(out), "median_auc": round(float(np.median(v)), 3) if len(v) else None,
            "min_auc": round(float(v.min()), 3) if len(v) else None, "per_district": out}


def runout_summary(calib):
    parts = [pd.read_csv(p) for p in sorted((calib / "polygons").glob("*.csv")) if p.stat().st_size > 50]
    if not parts:
        return None
    pg = pd.concat(parts, ignore_index=True)
    ta = pg["travel_angle_deg"].dropna()
    flows = pg[pg["length_width_ratio"] > 4]["travel_angle_deg"].dropna()
    q = lambda s, p: round(float(np.percentile(s, p)), 1) if len(s) else None
    return {"polygons": int(len(pg)), "travel_angle_p10_p50_p90": [q(ta, 10), q(ta, 50), q(ta, 90)],
            "elongated_polygons_lw_gt_4": int(len(flows)),
            "elongated_travel_angle_p10_p50": [q(flows, 10), q(flows, 50)],
            "share_polygon_cells_below_10_deg_median": q(pg["share_below_10_deg"].dropna(), 50),
            "area_km2_p50_p90": [q(pg["area_km2"], 50), q(pg["area_km2"], 90)]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--calib", required=True)
    ap.add_argument("--repeats", type=int, default=10)
    a = ap.parse_args()
    import prep_pilot as pp
    calib, raw = Path(a.calib).resolve(), Path(a.raw).resolve()
    P = lstk.load_params()
    df = load(calib)
    lstk.log(f"S2: {len(df)} rows, {int(df['presence'].sum())} presence")
    rep = evaluate(df, P, repeats=a.repeats)
    sp = rep["spatial_cv"]
    best_site = max(("M1", "M2"), key=lambda m: sp[m]["mean"] if sp[m] else -1)
    rep["website_model"] = best_site
    try:
        rep["leave_one_district_out"] = lodo(df, P, pp.boundaries(raw)["ADM2"], best_site, None)
    except Exception as e:
        rep["leave_one_district_out"] = {"error": f"{type(e).__name__}: {e}"}
    rep["runout_from_polygons"] = runout_summary(calib)
    m0 = sp["M0"]["mean"] if sp["M0"] else None
    rep["targets"] = {"spatial_auc_0_75": bool(sp[best_site] and sp[best_site]["mean"] >= 0.75 and sp[best_site]["p2_5"] > 0.70),
                      "random_minus_spatial_gap": round(rep["random_cv"]["M1"]["mean"] - sp["M1"]["mean"], 3)
                      if rep["random_cv"].get("M1") and sp["M1"] else None}

    # candidate parameter file: fitted weights, each marked with its source
    P2 = copy.deepcopy(P)
    P2["version"] = "0.2.0-candidate"
    W = rep["weights_M1"] if best_site == "M1" else {k: v for k, v in rep["weights_M2"].items() if k in FACTORS}
    for k in P2["susceptibility"]["weights"]:
        if k in ("status", "source"):
            continue
        P2["susceptibility"]["weights"][k] = float(W.get(k, 0.0))
    P2["susceptibility"]["weights"]["status"] = "FITTED"
    P2["susceptibility"]["weights"]["source"] = (f"Non-negative logistic regression on {rep['rows']} S1 samples "
                                                  f"({rep['polygons']} SFRARR polygons); model {best_site}; spatial CV AUC "
                                                  f"{sp[best_site]['mean'] if sp[best_site] else 'n/a'}. calibration/s2_report.json")
    if best_site == "M2":
        P2["susceptibility"]["slope_gate"]["ramp_deg"] = [0, 0.001]
        P2["susceptibility"]["slope_gate"]["status"] = "REPLACED"
        P2["susceptibility"]["slope_gate"]["source"] = ("S2 chose an additive slope score (ramp 10 to 45 degrees, weight "
                                                        f"{rep['weights_M2'].get('slope_score_10_45')}); 01_susceptibility.py "
                                                        "needs the matching change before S4.")
    (calib / "params_candidate_v0.2.0.json").write_text(json.dumps(P2, indent=1), encoding="utf-8")
    (calib / "s2_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")

    names = {"M0": "Expert index (current)", "M1": "Fitted weights, slope gate kept", "M2": "Fitted weights, additive slope",
             "M3": "Frequency ratio", "M4": "Random forest (comparison)"}
    lines = ["# S2 fit and test", "", f"Rows {rep['rows']}, presence {rep['presence']}, polygons {rep['polygons']}. "
             f"Factors: {', '.join(rep['factors'])}.", "",
             "| Model | Spatial CV AUC mean | 2.5 to 97.5 % of folds |", "|---|---|---|"]
    for m, s in sp.items():
        if s:
            lines.append(f"| {m} {names[m]} | {s['mean']} | {s['p2_5']} to {s['p97_5']} |")
    lines += ["", f"Website model: {best_site}. Target spatial AUC 0.75 with lower bound above 0.70: "
                  f"{'met' if rep['targets']['spatial_auc_0_75'] else 'not met'}. Random minus spatial gap (M1): "
                  f"{rep['targets']['random_minus_spatial_gap']}.", "",
              f"Fitted weights ({best_site}): " + ", ".join(f"{k} {v}" for k, v in (rep['weights_M1'] if best_site == 'M1' else rep['weights_M2']).items())]
    lo = rep["leave_one_district_out"]
    if "median_auc" in lo:
        lines.append(f"\nLeave-one-district-out: {lo['districts']} districts, median AUC {lo['median_auc']}, minimum {lo['min_auc']}.")
    if rep["runout_from_polygons"]:
        r = rep["runout_from_polygons"]
        lines.append(f"\nInventory polygons: apparent travel angle 10th, 50th, 90th percentile {r['travel_angle_p10_p50_p90']} degrees; "
                     f"{r['elongated_polygons_lw_gt_4']} elongated polygons (length to width above 4) with 10th and 50th percentile "
                     f"{r['elongated_travel_angle_p10_p50']} degrees.")
    (calib / "S2-REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    lstk.log("S2 written: " + json.dumps(rep["spatial_cv"]))


if __name__ == "__main__":
    main()
