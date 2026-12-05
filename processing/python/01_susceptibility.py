"""
01_susceptibility.py
Source-area susceptibility index and five classes on the DEM grid.

Author: Oliver Fletcher-Burgess

    SI = slope_gate x sum_i( w_i x f_i )          f_i in [0, 1]

Factors: plan and profile curvature, contributing area, land cover, soil, mean annual
precipitation, high-percentile daily precipitation, PGA, distance to active faults.
Every weight and threshold comes from ../params.json, which also records the source
and verification status of each value. A factor whose raster is missing in the
configuration is dropped and the remaining weights are renormalised; the output
metadata lists what was used.

Usage:  python 01_susceptibility.py --config config/sample.yaml
"""
import argparse
import json
from pathlib import Path

import numpy as np

import lstk


def fault_distance_km(cfg, prof, cs, max_km):
    """Distance to the nearest fault trace. Uses a ready raster if given, else rasterises
    the vector file on a grid padded by max_km so faults just outside the area count."""
    inp = cfg["inputs"]
    ready = lstk.cpath(cfg, inp.get("fault_distance"))
    if ready:
        return lstk.read_on_grid(ready, prof) / 1000.0      # raster expected in metres
    vec = lstk.cpath(cfg, inp.get("faults"))
    if not vec:
        return None
    import geopandas as gpd
    from rasterio import features
    from rasterio.transform import Affine
    from scipy.ndimage import distance_transform_edt
    g = gpd.read_file(vec).to_crs(prof["crs"])
    pad = int(np.ceil(max_km * 1000 / cs))
    t = prof["transform"]
    tp = Affine(t.a, t.b, t.c - pad * cs, t.d, t.e, t.f + pad * cs)
    shape = (prof["height"] + 2 * pad, prof["width"] + 2 * pad)
    geoms = [(geom, 1) for geom in g.geometry if geom is not None and not geom.is_empty]
    if not geoms:
        return np.full((prof["height"], prof["width"]), max_km * 2, np.float32)
    mask = features.rasterize(geoms, out_shape=shape, transform=tp, fill=0, all_touched=True, dtype="uint8")
    if mask.max() == 0:
        return np.full((prof["height"], prof["width"]), max_km * 2, np.float32)
    dist = distance_transform_edt(mask == 0) * cs / 1000.0
    return dist[pad:pad + prof["height"], pad:pad + prof["width"]].astype(np.float32)


def lookup(codes, table, default=0.5):
    out = np.full(codes.shape, default, np.float32)
    for k, v in table.items():
        if k.isdigit():
            out[codes == int(k)] = v
    out[np.isnan(codes)] = np.nan
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    args = ap.parse_args()
    cfg = lstk.load_config(args.config)
    P = lstk.load_params()
    S = P["susceptibility"]
    inp = cfg["inputs"]
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    work.mkdir(parents=True, exist_ok=True)

    dem, prof = lstk.read_grid(lstk.cpath(cfg, inp["dem"]))
    cs = lstk.cell_size(prof)
    valid = ~np.isnan(dem)
    lstk.log(f"DEM {dem.shape[1]} x {dem.shape[0]} cells at {cs:g} m, CRS {prof['crs']}")

    slope, plan, profc = lstk.derivatives(np.where(valid, dem, np.nanmean(dem)), cs,
                                          S["curvature_smoothing_window_cells"]["value"])

    upa = lstk.cpath(cfg, inp.get("upa"))
    if upa:
        area = lstk.read_on_grid(upa, prof, "nearest")          # MERIT Hydro upa, km2
        area_src = "MERIT Hydro upa raster"
    else:
        _, _, _, area = lstk.hydrology(dem, cs, P["runout"]["fill_epsilon_m"]["value"])
        area_src = "D8 on the depression-filled DEM"

    factors = {}
    a, b = S["plan_curvature_ramp_per_m"]["value"]
    factors["plan_curvature"] = lstk.ramp(plan, a, b)
    a, b = S["profile_curvature_ramp_per_m"]["value"]
    factors["profile_curvature"] = lstk.ramp(profc, a, b)
    a, b = S["contributing_area_ramp_log10_km2"]["value"]
    factors["contributing_area"] = lstk.ramp(np.log10(np.maximum(area, 1e-6)), a, b)

    def opt(key, resampling="bilinear"):
        p = lstk.cpath(cfg, inp.get(key))
        return lstk.read_on_grid(p, prof, resampling) if p else None

    lc = opt("landcover", "nearest")
    if lc is not None:
        factors["land_cover"] = lookup(lc, S["land_cover_scores"])
    soil = opt("soil", "nearest")
    if soil is not None:
        factors["soil"] = lookup(soil, S["soil_scores_usda_texture"])
    for key, pkey in (("precip_mean", "precip_mean_ramp_mm_per_yr"), ("precip_p99", "precip_p99_ramp_mm_per_day"),
                      ("pga", "pga_ramp_g")):
        r = opt(key)
        if r is not None:
            lo, hi = S[pkey]["value"]
            factors[key] = lstk.ramp(r, lo, hi)
    near, far = S["fault_distance_ramp_km"]["value"]
    fd = fault_distance_km(cfg, prof, cs, far)
    if fd is not None:
        factors["fault_distance"] = lstk.ramp(fd, far, near)      # 1 at the fault, 0 at `far`

    weights = {k: float(S["weights"][k]) for k in factors}
    wsum = sum(weights.values())
    weights = {k: v / wsum for k, v in weights.items()}
    missing = [k for k in S["weights"] if k not in factors and k not in ("status", "source")]

    combo = np.zeros(dem.shape, np.float32)
    for k, f in factors.items():
        combo += weights[k] * np.nan_to_num(f, nan=0.5)          # unknown factor value -> neutral 0.5
    lo, hi = S["slope_gate"]["ramp_deg"]
    si = lstk.ramp(slope, lo, hi) * combo
    si[~valid] = np.nan

    shares = S["class_breaks_cumulative_share"]["value"]
    breaks = [float(np.nanquantile(si, q)) for q in shares]
    # guard against repeated break values on very flat areas
    for i in range(1, len(breaks)):
        if breaks[i] <= breaks[i - 1]:
            breaks[i] = float(np.nextafter(np.float32(breaks[i - 1]), np.float32(np.inf)))
    cls = (1 + np.digitize(np.nan_to_num(si, nan=-1.0), breaks, right=False)).astype(np.uint8)
    cls[~valid] = 0

    lstk.write_grid(str(work / "si.tif"), si, prof, "float32", -9999.0)
    lstk.write_grid(str(work / "class.tif"), cls, prof, "uint8", 0)
    lstk.write_grid(str(work / "slope.tif"), slope, prof, "float32", -9999.0)

    counts = {str(c): int((cls == c).sum()) for c in range(1, 6)}
    meta = {
        "author": "Oliver Fletcher-Burgess",
        "config": cfg.get("name"), "synthetic": bool(cfg.get("synthetic", False)),
        "cell_size_m": cs, "crs": str(prof["crs"]),
        "factors_used": weights, "factors_missing": missing, "contributing_area_source": area_src,
        "class_breaks_si": breaks, "class_cell_counts": counts, "params_version": P["version"],
    }
    (work / "susceptibility_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    lstk.log(f"factors used: {', '.join(weights)}")
    if missing:
        lstk.log(f"WARNING factors missing, weights renormalised: {', '.join(missing)}")
    lstk.log(f"class breaks (SI): {[round(b, 4) for b in breaks]}; cells per class: {counts}")


if __name__ == "__main__":
    main()
