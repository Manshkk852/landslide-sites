"""
calib_s0.py
Stage S0 of the calibration plan: diagnose the failed validation of pilot run 4 on the pilot tile.

Author: Oliver Fletcher-Burgess

Tests, all on the pilot tile (37-38 N, 71-72 E) with the cached pilot inputs:
  1. Polygon test: highest and mean class over each inventory polygon and over its upper 20 % by
     elevation, against matched random polygons placed away from known landslides.
  2. Slope inside inventory polygons: share of cells below 10 degrees.
  3. Ablation: polygon AUC for the index with the parameter-file slope gate, with no gate, with a
     5 to 25 degree gate, without PGA and without precipitation (one change per variant).
  4. Agreement with the SFRARR susceptibility map (World Bank dataset 0064175).

Usage: python calib_s0.py --config work-pilot/pilot.yaml --raw work-pilot/raw --out ../../calibration
"""
import argparse
import json
import shutil
import zipfile
from pathlib import Path

import numpy as np

import calib_common as cc
import lstk
import prep_pilot as pp

UTM = "EPSG:32642"


def inventory_polygons(raw, tile_box_ll):
    import geopandas as gpd
    z = raw / "sfrarr_inventory.zip"
    if not z.exists():
        urls = [u for u in pp.worldbank_files("0064180") if u.lower().endswith(".zip")]
        pp.download(urls[0], z)
    with zipfile.ZipFile(z) as zf:
        shp = [n for n in zf.namelist() if n.lower().endswith(".shp")][0]
    g = gpd.read_file(f"zip://{z}!{shp}").to_crs(4326).explode(index_parts=False).reset_index(drop=True)
    g = g[g.intersects(tile_box_ll)].to_crs(UTM).reset_index(drop=True)
    return g


def random_polygons(polys, valid_mask, prof, avoid, n_per=10, seed=7):
    """Copies of each inventory polygon shifted to random positions inside valid land and away from `avoid`."""
    from rasterio.features import geometry_mask
    from shapely import affinity
    rng = np.random.default_rng(seed)
    T = prof["transform"]
    h, w = valid_mask.shape
    x0, y1 = T.c, T.f
    x1, y0 = x0 + w * T.a, y1 + h * T.e
    out = []
    for g in polys.geometry:
        c = g.centroid
        got, tries = 0, 0
        while got < n_per and tries < 200:
            tries += 1
            nx, ny = rng.uniform(x0, x1), rng.uniform(y0, y1)
            cand = affinity.translate(g, nx - c.x, ny - c.y)
            if cand.intersects(avoid):
                continue
            minx, miny, maxx, maxy = cand.bounds
            if minx < x0 or maxx > x1 or miny < y0 or maxy > y1:
                continue
            m = ~geometry_mask([cand], out_shape=valid_mask.shape, transform=T)
            if m.sum() == 0 or valid_mask[m].mean() < 0.99:
                continue
            out.append(cand)
            got += 1
    return out


def sfrarr_map(raw, prof, tile_box_ll):
    """SFRARR susceptibility class on the grid (nearest), or None."""
    import rasterio
    from rasterio.warp import transform_bounds
    z = raw / "sfrarr_susceptibility.zip"
    if not z.exists():
        urls = [u for u in pp.worldbank_files("0064175") if u.lower().endswith(".zip")]
        lstk.log(f"SFRARR susceptibility links: {urls[:5]}")
        if not urls:
            return None, "no zip link found"
        pp.download(urls[0], z, timeout=1800)
    with zipfile.ZipFile(z) as zf:
        tifs = [n for n in zf.namelist() if n.lower().endswith((".tif", ".tiff"))]
        lstk.log(f"SFRARR susceptibility zip rasters: {tifs}")
        # random access inside a deflated zip is very slow; extract once to disk
        for n in tifs:
            dest = raw / ("sfrarr_" + Path(n).name)
            if not dest.exists():
                with zf.open(n) as src_f, open(dest, "wb") as out_f:
                    shutil.copyfileobj(src_f, out_f, 1 << 22)
    for n in tifs:
        path = str(raw / ("sfrarr_" + Path(n).name))
        with rasterio.open(path) as src:
            lstk.log(f"{path}: {src.width} x {src.height}, {src.crs}, dtype {src.dtypes[0]}, nodata {src.nodata}")
            b = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
            tb = tile_box_ll.bounds
            if b[0] <= tb[0] and b[2] >= tb[2] and b[1] <= tb[1] and b[3] >= tb[3]:
                # crop a window around the tile first, then warp the small crop onto the grid
                from rasterio.windows import from_bounds
                wb = transform_bounds("EPSG:4326", src.crs, tb[0] - 0.05, tb[1] - 0.05, tb[2] + 0.05, tb[3] + 0.05)
                win = from_bounds(*wb, transform=src.transform).round_offsets().round_lengths()
                a = src.read(1, window=win, boundless=True, fill_value=src.nodata if src.nodata is not None else 0)
                crop = raw / "sfrarr_susceptibility_crop.tif"
                pr = src.profile.copy()
                pr.update(driver="GTiff", width=a.shape[1], height=a.shape[0], transform=src.window_transform(win),
                          compress="deflate", tiled=False)
                pr.pop("blockxsize", None); pr.pop("blockysize", None)
                with rasterio.open(crop, "w", **pr) as dst:
                    dst.write(a, 1)
                arr = lstk.read_on_grid(str(crop), prof, "nearest")
                if src.nodata is not None:
                    arr = np.where(arr == src.nodata, np.nan, arr)
                return arr, n
    return None, "no raster covers the tile"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    import geopandas as gpd
    from rasterio.features import geometry_mask
    from shapely.geometry import box

    cfg = lstk.load_config(a.config)
    P = lstk.load_params()
    raw_dir = Path(a.raw)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    shares = P["susceptibility"]["class_breaks_cumulative_share"]["value"]
    tile = box(pp.TILE["west"], pp.TILE["south"], pp.TILE["east"], pp.TILE["north"])

    raw, prof = cc.raw_layers(cfg, P)
    adm0 = gpd.read_file(cfg["boundaries"]["adm0"]).to_crs(UTM)
    tjk = ~geometry_mask(list(adm0.geometry), out_shape=raw["elev"].shape, transform=prof["transform"])
    land = tjk & raw["valid"]
    polys = inventory_polygons(raw_dir, tile)
    n = len(polys)
    lstk.log(f"{n} inventory polygons in the tile; median area {polys.area.median() / 1e6:.3f} km2")
    rnd = random_polygons(polys, land, prof, polys.buffer(250).union_all())
    lstk.log(f"{len(rnd)} random comparison polygons")

    lab = cc.label_polygons(list(polys.geometry), prof, raw["elev"].shape)
    geoms = list(polys.geometry)

    report = {"author": "Oliver Fletcher-Burgess", "stage": "S0", "tile": pp.TILE,
              "inventory_polygons": n, "random_polygons": len(rnd),
              "polygon_area_km2": {"median": round(float(polys.area.median() / 1e6), 4),
                                   "max": round(float(polys.area.max() / 1e6), 3)}}

    # 2. slope inside polygons
    inside = (lab > 0) & land
    s = raw["slope"][inside]
    report["slope_in_polygons"] = {"cells": int(inside.sum()), "share_below_10_deg": round(float((s < 10).mean()), 3),
                                   "share_below_5_deg": round(float((s < 5).mean()), 3),
                                   "median_deg": round(float(np.median(s)), 1),
                                   "share_below_10_deg_all_land": round(float((raw["slope"][land] < 10).mean()), 3)}

    # 1 and 3. polygon tests for each variant
    scores = cc.factor_scores(raw, P)
    variants = {"baseline_gate_10_30": {}, "no_slope_gate": {"gate": False}, "gate_5_25": {"gate": (5, 25)},
                "no_pga": {"drop": ("pga",)}, "no_precipitation": {"drop": ("precip_mean", "precip_p99")}}
    res = {}
    for name, kw in variants.items():
        si = cc.index(raw, P, scores=scores, **kw)
        cl = cc.classes(si, land, shares).astype(float)
        cl[cl == 0] = np.nan
        st = cc.geom_stats(geoms, prof, raw["elev"], cl)
        rs = cc.geom_stats(rnd, prof, raw["elev"], cl)
        r = {k: cc.auc(st[k], rs[k]) for k in ("max", "mean", "upper_max", "upper_mean")}
        r["share_polygons_max_class_4_or_5"] = round(float(np.nanmean(st["max"] >= 4)), 3)
        r["share_polygons_upper_max_class_4_or_5"] = round(float(np.nanmean(st["upper_max"] >= 4)), 3)
        r["share_random_max_class_4_or_5"] = round(float(np.nanmean(rs["max"] >= 4)), 3)
        res[name] = r
        lstk.log(f"{name}: upper-mean AUC {r['upper_mean']['auc']}, polygons max>=4 {r['share_polygons_max_class_4_or_5']}")
    report["variants"] = res

    # 4. SFRARR
    try:
        sf, note = sfrarr_map(raw_dir, prof, tile)
        if sf is not None:
            sf = np.where(land, sf, np.nan).astype(float)
            fin = sf[np.isfinite(sf)]
            vals_u = np.unique(fin[:200000])
            continuous = len(vals_u) > 10
            st = cc.geom_stats(geoms, prof, raw["elev"], sf)
            rs = cc.geom_stats(rnd, prof, raw["elev"], sf)
            base_cl = cc.classes(cc.index(raw, P, scores=scores), land, shares)
            m = land & np.isfinite(sf)
            # SFRARR layer may be a continuous score: put it in the same 5 quantile classes for the cross-table
            sf_cl = cc.classes(sf.astype(np.float32), m, shares) if continuous else sf
            ct = {}
            for o in range(1, 6):
                row = base_cl[m] == o
                ct[str(o)] = {str(int(v)): int(((sf_cl[m] == v) & row).sum()) for v in range(0 if not continuous else 1, 6)}
            value_summary = {"continuous": bool(continuous), "min": round(float(fin.min()), 4), "max": round(float(fin.max()), 4),
                             "p50": round(float(np.median(fin)), 4), "distinct_values_in_first_200000": int(len(vals_u))}
            from scipy.stats import spearmanr
            idx = np.flatnonzero(m.ravel())
            pick = np.random.default_rng(3).choice(idx, min(200000, len(idx)), replace=False)
            rho = spearmanr(base_cl.ravel()[pick], sf.ravel()[pick]).statistic
            vals = None
            report["sfrarr"] = {"raster": note, "values": value_summary,
                                "polygon_auc": {k: cc.auc(st[k], rs[k])
                                                for k in ("max", "upper_mean")},
                                "cross_table_this_model_rows_sfrarr_columns": ct,
                                "spearman_rho_cells": round(float(rho), 3)}
        else:
            report["sfrarr"] = {"error": note}
    except Exception as e:
        report["sfrarr"] = {"error": f"{type(e).__name__}: {e}"}

    (out / "s0_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    lines = ["# S0 diagnosis, pilot tile 37-38 N, 71-72 E", "",
             f"Inventory polygons: {n}; random comparison polygons: {len(rnd)}.", "",
             f"Slope inside polygons: median {report['slope_in_polygons']['median_deg']} degrees; "
             f"{100 * report['slope_in_polygons']['share_below_10_deg']:.0f} % of cells below 10 degrees "
             f"(all land: {100 * report['slope_in_polygons']['share_below_10_deg_all_land']:.0f} %).", "",
             "| Variant | AUC max | AUC upper mean | Polygons max class 4-5 | Random max class 4-5 |", "|---|---|---|---|---|"]
    for k, r in res.items():
        lines.append(f"| {k} | {r['max']['auc']} {r['max']['ci95']} | {r['upper_mean']['auc']} {r['upper_mean']['ci95']} | "
                     f"{r['share_polygons_max_class_4_or_5']} | {r['share_random_max_class_4_or_5']} |")
    sfr = report.get("sfrarr", {})
    if "polygon_auc" in sfr:
        lines += ["", f"SFRARR map on the same polygons: AUC max {sfr['polygon_auc']['max']['auc']}, "
                      f"upper mean {sfr['polygon_auc']['upper_mean']['auc']}; Spearman rho with this model's classes "
                      f"{sfr['spearman_rho_cells']}."]
    else:
        lines += ["", f"SFRARR comparison not done: {sfr.get('error')}"]
    (out / "S0-REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    lstk.log("S0 report written")


if __name__ == "__main__":
    main()
