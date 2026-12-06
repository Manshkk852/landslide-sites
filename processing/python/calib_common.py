"""
calib_common.py
Shared functions for the calibration stages S0 to S2.

Author: Oliver Fletcher-Burgess

raw_layers()  factor inputs on the DEM grid, in physical units (no scoring)
index()       the susceptibility index of 01_susceptibility.py, with switches for the S0 ablation
polygon_stats() per-polygon class statistics, including the upper 20 % of each polygon by elevation
auc()         rank-based AUC (Mann-Whitney) with a bootstrap 95 % interval
"""
import importlib

import numpy as np

import lstk

S01 = importlib.import_module("01_susceptibility")


def raw_layers(cfg, P):
    """Return (raw dict, profile). Raw values: elevation (m), slope (deg), plan and profile curvature (1/m),
    log10 contributing area (km2), land-cover code, soil texture code, precip mean (mm/yr), precip p99 (mm/day),
    PGA (g). Missing optional inputs are left out of the dict."""
    S = P["susceptibility"]
    inp = cfg["inputs"]
    dem, prof = lstk.read_grid(lstk.cpath(cfg, inp["dem"]))
    cs = lstk.cell_size(prof)
    valid = ~np.isnan(dem)
    filled_dem = np.where(valid, dem, np.nanmean(dem))
    slope, plan, profc = lstk.derivatives(filled_dem, cs, S["curvature_smoothing_window_cells"]["value"])
    _, _, _, area = lstk.hydrology(dem, cs, P["runout"]["fill_epsilon_m"]["value"])
    raw = {"valid": valid, "elev": dem, "slope": slope, "plan": plan, "profc": profc,
           "log_area": np.log10(np.maximum(area, 1e-6)).astype(np.float32)}
    for key, rs in (("landcover", "nearest"), ("soil", "nearest"), ("precip_mean", "bilinear"),
                    ("precip_p99", "bilinear"), ("pga", "bilinear")):
        p = lstk.cpath(cfg, inp.get(key))
        if p:
            raw[key] = lstk.read_on_grid(p, prof, rs)
    return raw, prof


def factor_scores(raw, P):
    """Scores 0 to 1 per factor, exactly as 01_susceptibility.py computes them."""
    S = P["susceptibility"]
    f = {}
    a, b = S["plan_curvature_ramp_per_m"]["value"]
    f["plan_curvature"] = lstk.ramp(raw["plan"], a, b)
    a, b = S["profile_curvature_ramp_per_m"]["value"]
    f["profile_curvature"] = lstk.ramp(raw["profc"], a, b)
    a, b = S["contributing_area_ramp_log10_km2"]["value"]
    f["contributing_area"] = lstk.ramp(raw["log_area"], a, b)
    if "landcover" in raw:
        f["land_cover"] = S01.lookup(raw["landcover"], S["land_cover_scores"])
    if "soil" in raw:
        f["soil"] = S01.lookup(raw["soil"], S["soil_scores_usda_texture"])
    for key, pkey in (("precip_mean", "precip_mean_ramp_mm_per_yr"), ("precip_p99", "precip_p99_ramp_mm_per_day"),
                      ("pga", "pga_ramp_g")):
        if key in raw:
            lo, hi = S[pkey]["value"]
            f[key] = lstk.ramp(raw[key], lo, hi)
    return f


def index(raw, P, scores=None, gate=None, drop=()):
    """Susceptibility index. gate=None uses params; gate=False removes the slope gate; gate=(lo, hi) overrides it."""
    S = P["susceptibility"]
    scores = scores or factor_scores(raw, P)
    use = {k: v for k, v in scores.items() if k not in drop}
    w = {k: float(S["weights"][k]) for k in use}
    tot = sum(w.values())
    combo = np.zeros(raw["elev"].shape, np.float32)
    for k, v in use.items():
        combo += (w[k] / tot) * np.nan_to_num(v, nan=0.5)
    if gate is False:
        si = combo
    else:
        lo, hi = gate or S["slope_gate"]["ramp_deg"]
        si = lstk.ramp(raw["slope"], lo, hi) * combo
    si = si.astype(np.float32)
    si[~raw["valid"]] = np.nan
    return si


def classes(si, mask, shares=(0.52, 0.78, 0.91, 0.97)):
    """Quantile classes 1 to 5 computed over the cells in mask (the national area)."""
    vals = si[mask & np.isfinite(si)]
    breaks = np.quantile(vals, shares)
    for i in range(1, len(breaks)):
        if breaks[i] <= breaks[i - 1]:
            breaks[i] = np.nextafter(np.float32(breaks[i - 1]), np.float32(np.inf))
    c = (1 + np.digitize(np.nan_to_num(si, nan=-1.0), breaks)).astype(np.uint8)
    c[~(mask & np.isfinite(si))] = 0
    return c


def auc(pos, neg, n_boot=500, seed=1):
    """AUC = probability that a random positive outranks a random negative (ties count half)."""
    pos = np.asarray(pos, float); neg = np.asarray(neg, float)
    pos = pos[np.isfinite(pos)]; neg = neg[np.isfinite(neg)]
    if len(pos) < 5 or len(neg) < 5:
        return {"auc": None, "ci95": None, "n_pos": int(len(pos)), "n_neg": int(len(neg))}

    def one(p, n):
        allv = np.concatenate([p, n])
        from scipy.stats import rankdata
        r = rankdata(allv)
        return (r[:len(p)].sum() - len(p) * (len(p) + 1) / 2) / (len(p) * len(n))

    a = float(one(pos, neg))
    if not n_boot:
        return {"auc": round(a, 3), "ci95": None, "n_pos": int(len(pos)), "n_neg": int(len(neg))}
    rng = np.random.default_rng(seed)
    boots = [one(rng.choice(pos, len(pos)), rng.choice(neg, len(neg))) for _ in range(n_boot)]
    return {"auc": round(a, 3), "ci95": [round(float(np.percentile(boots, 2.5)), 3),
                                         round(float(np.percentile(boots, 97.5)), 3)],
            "n_pos": int(len(pos)), "n_neg": int(len(neg))}


def label_polygons(geoms, prof, shape):
    """Raster of polygon ids (1..n) on the grid; 0 where no polygon. Later polygons overwrite earlier ones."""
    from rasterio.features import rasterize
    return rasterize(((g, i + 1) for i, g in enumerate(geoms)), out_shape=shape, transform=prof["transform"],
                     fill=0, dtype="int32", all_touched=False)


def polygon_stats(labels, n, elev, values, upper_share=0.2):
    """For each polygon id 1..n: max and mean of `values` over the polygon and over its upper part
    (cells at or above the (1 - upper_share) elevation quantile). Returns arrays of length n (NaN if empty)."""
    from scipy import ndimage
    out = {k: np.full(n, np.nan) for k in ("max", "mean", "upper_max", "upper_mean", "cells")}
    objs = ndimage.find_objects(labels, max_label=n)
    for i, sl in enumerate(objs):
        if sl is None:
            continue
        m = labels[sl] == i + 1
        v = values[sl][m].astype(float)
        e = elev[sl][m].astype(float)
        ok = np.isfinite(v) & np.isfinite(e)
        if ok.sum() == 0:
            continue
        v, e = v[ok], e[ok]
        thr = np.quantile(e, 1 - upper_share)
        up = v[e >= thr]
        out["max"][i], out["mean"][i] = v.max(), v.mean()
        out["upper_max"][i], out["upper_mean"][i] = up.max(), up.mean()
        out["cells"][i] = len(v)
    return out


def geom_stats(geoms, prof, elev, values, upper_share=0.2):
    """Same statistics as polygon_stats, computed polygon by polygon on a small window around each
    geometry, so thousands of polygons need no full-size label raster."""
    from rasterio.features import geometry_mask
    from rasterio.windows import from_bounds
    T = prof["transform"]
    H, W = elev.shape
    n = len(geoms)
    out = {k: np.full(n, np.nan) for k in ("max", "mean", "upper_max", "upper_mean", "cells")}
    for i, g in enumerate(geoms):
        win = from_bounds(*g.bounds, transform=T).round_offsets(op="floor").round_lengths(op="ceil")
        r0, c0 = max(int(win.row_off), 0), max(int(win.col_off), 0)
        r1, c1 = min(int(win.row_off + win.height) + 1, H), min(int(win.col_off + win.width) + 1, W)
        if r1 <= r0 or c1 <= c0:
            continue
        wt = T * T.translation(c0, r0)
        m = ~geometry_mask([g], out_shape=(r1 - r0, c1 - c0), transform=wt)
        v = values[r0:r1, c0:c1][m].astype(float)
        e = elev[r0:r1, c0:c1][m].astype(float)
        ok = np.isfinite(v) & np.isfinite(e)
        if ok.sum() == 0:
            continue
        v, e = v[ok], e[ok]
        up = v[e >= np.quantile(e, 1 - upper_share)]
        out["max"][i], out["mean"][i] = v.max(), v.mean()
        out["upper_max"][i], out["upper_mean"][i] = up.max(), up.mean()
        out["cells"][i] = len(v)
    return out
