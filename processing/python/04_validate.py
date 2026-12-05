"""
04_validate.py
Validate the susceptibility index against a landslide inventory and compare it with the
NASA global landslide susceptibility map.

Author: Oliver Fletcher-Burgess

Inventory: NASA Global Landslide Catalog export (CSV with latitude, longitude,
country_name, location_accuracy) or any point file readable by GeoPandas.
Metric: area under the ROC curve (AUC) of the continuous index, inventory points
against random background cells, with a bootstrap 95 % interval. The AUC is reported
only when at least `validation.min_points_for_auc` points fall on the grid.
Reference value: Stanley & Kirschbaum (2017) report AUC 0.85 globally against the GLC
and 0.61 for a Badakhshan inventory (sec. 4, Table 5), so low values in the Pamir are
expected for global-data models.

Usage:  python 04_validate.py --config config/sample.yaml [--radius-m 0] [--max-accuracy-km 5]
"""
import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from scipy.stats import rankdata, spearmanr

import lstk

ACC_KM = {"exact": 0, "1km": 1, "5km": 5, "10km": 10, "25km": 25, "50km": 50}


def auc(pos, neg):
    """Mann-Whitney estimate of the area under the ROC curve."""
    r = rankdata(np.concatenate([pos, neg]))
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def load_inventory(path, max_acc_km):
    if path.lower().endswith(".csv"):
        df = pd.read_csv(path)
        cols = {c.lower(): c for c in df.columns}
        if "country_name" in cols:
            df = df[df[cols["country_name"]].astype(str).str.contains("Tajikistan", case=False, na=False)]
        if "location_accuracy" in cols and max_acc_km is not None:
            acc = df[cols["location_accuracy"]].astype(str).str.lower().map(ACC_KM)
            df = df[acc.notna() & (acc <= max_acc_km)]
        return gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df[cols["longitude"]], df[cols["latitude"]]), crs=4326)
    return gpd.read_file(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--radius-m", type=float, default=0.0,
                    help="take the maximum index within this radius for inventory AND background points")
    ap.add_argument("--max-accuracy-km", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()
    cfg = lstk.load_config(args.config)
    P = lstk.load_params()["validation"]
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    rng = np.random.default_rng(args.seed)
    out = {"author": "Oliver Fletcher-Burgess", "synthetic": bool(cfg.get("synthetic", False))}

    with rasterio.open(work / "si.tif") as src:
        si = src.read(1).astype(np.float32)
        si[si == src.nodata] = np.nan
        T, crs = src.transform, src.crs
    with rasterio.open(work / "class.tif") as src:
        cls = src.read(1)
    cs = abs(T.a)
    if args.radius_m > 0:
        from scipy.ndimage import maximum_filter
        k = 2 * int(round(args.radius_m / cs)) + 1
        si_s = maximum_filter(np.nan_to_num(si, nan=-1), size=k)
        si_s[np.isnan(si)] = np.nan
    else:
        si_s = si

    inv_path = lstk.cpath(cfg, cfg["inputs"].get("inventory"))
    if inv_path:
        inv = load_inventory(inv_path, args.max_accuracy_km).to_crs(crs)
        xs, ys = inv.geometry.x.values, inv.geometry.y.values
        c = lstk.sample_max(cls, T, xs, ys, 0)
        on = c > 0
        col_f, row_f = ~T * (xs[on], ys[on])
        pos = si_s[np.floor(row_f).astype(int), np.floor(col_f).astype(int)]
        pos = pos[~np.isnan(pos)]
        n = int(pos.size)
        out["inventory"] = {"file": Path(inv_path).name, "points_on_grid": n,
                            "class_counts": {str(k): int((c[on] == k).sum()) for k in range(1, 6)},
                            "share_in_high_or_very_high": round(float((c[on] >= 4).mean()), 3) if n else None,
                            "radius_m": args.radius_m}
        lstk.log(f"inventory points on the grid: {n}; class counts {out['inventory']['class_counts']}")
        if n >= P["min_points_for_auc"]["value"]:
            valid = np.flatnonzero(~np.isnan(si_s.ravel()))
            neg = si_s.ravel()[rng.choice(valid, size=min(P["background_points"]["value"], valid.size), replace=False)]
            a = auc(pos, neg)
            boots = [auc(rng.choice(pos, pos.size), rng.choice(neg, neg.size)) for _ in range(500)]
            out["inventory"]["auc"] = round(a, 3)
            out["inventory"]["auc_ci95"] = [round(float(np.quantile(boots, 0.025)), 3), round(float(np.quantile(boots, 0.975)), 3)]
            lstk.log(f"AUC = {a:.3f} (95% bootstrap interval {out['inventory']['auc_ci95']})")
        else:
            out["inventory"]["auc"] = None
            out["inventory"]["note"] = (f"Fewer than {P['min_points_for_auc']['value']} points on the grid; "
                                        "AUC not reported. Class counts only.")
            lstk.log(out["inventory"]["note"])
    else:
        lstk.log("no inventory configured; skipping AUC")

    nasa = lstk.cpath(cfg, cfg["inputs"].get("nasa_susceptibility"))
    if nasa:
        from rasterio.enums import Resampling
        from rasterio.warp import reproject, transform_bounds
        with rasterio.open(work / "class.tif") as src:
            gb = transform_bounds(crs, "EPSG:4326", *src.bounds)
        with rasterio.open(nasa) as src:
            win = src.window(*gb).round_offsets().round_lengths()
            ref = src.read(1, window=win)
            rT, rcrs = src.window_transform(win), src.crs
        ours = np.zeros(ref.shape, np.uint8)
        reproject(cls, ours, src_transform=T, src_crs=crs, dst_transform=rT, dst_crs=rcrs,
                  resampling=Resampling.mode, src_nodata=0, dst_nodata=0)
        m = (ours > 0) & (ref >= 1) & (ref <= 5)
        if m.sum() > 10:
            tab = pd.crosstab(pd.Series(ours[m], name="this_model"), pd.Series(ref[m], name="nasa"))
            rho = spearmanr(ours[m], ref[m]).statistic
            out["nasa_comparison"] = {"cells_compared": int(m.sum()), "spearman_rho": round(float(rho), 3),
                                      "share_within_one_class": round(float((np.abs(ours[m].astype(int) - ref[m]) <= 1).mean()), 3),
                                      "crosstab": {str(i): {str(j): int(v) for j, v in row.items()} for i, row in tab.iterrows()}}
            lstk.log(f"NASA map: {int(m.sum())} cells compared, Spearman rho {rho:.3f}")
        else:
            out["nasa_comparison"] = {"note": "Too few overlapping cells with NASA classes 1-5."}
    else:
        lstk.log("no NASA susceptibility raster configured; skipping comparison")

    (work / "validation.json").write_text(json.dumps(out, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
