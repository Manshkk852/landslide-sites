"""
calib_s1.py
Stage S1 of the calibration plan: build the sample table for one 1-degree tile per run.

Author: Oliver Fletcher-Burgess

Each run:
  1. Creates calibration/tiles.csv on the first run (every 1-degree tile that touches Tajikistan).
  2. Takes the next pending tile (or a failed one with fewer than 3 attempts).
  3. Downloads the Copernicus DEM, ESA WorldCover and SoilGrids windows for the tile, computes terrain
     derivatives, and samples:
       presence  up to 20 random cells in the upper 20 % (by elevation) of each SFRARR inventory polygon
                 whose representative point lies in the tile, plus the polygon's highest cell;
       absence   random cells inside Tajikistan, slope 5 degrees or more, at least 250 m from any
                 inventory polygon; 5 per presence cell, at least 300 per tile.
     PGA (SFRARR, 475-year) is read at each point. Rainfall and the SFRARR susceptibility class are joined
     later in S2, so this job never waits for rate-limited services.
  4. Writes calibration/samples/<tile>.csv and calibration/polygons/<tile>.csv and updates tiles.csv.

Usage: python calib_s1.py --raw work-calib/raw --work work-calib/tile --out ../../calibration
"""
import argparse
import json
import shutil
import time
import traceback
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

import calib_common as cc
import lstk
import prep_pilot as pp

UTM = "EPSG:32642"
MAX_PER_POLY = 20
ABS_PER_PRES = 5
MIN_ABS = 300
BUFFER_M = 250
SEED = 20261206


def tile_id(lat, lon):
    return f"N{lat:02d}E{lon:03d}"


def init_tiles(adm0_path, state):
    import geopandas as gpd
    from shapely.geometry import box
    adm0 = gpd.read_file(adm0_path).to_crs(4326)
    g = adm0.union_all()
    w, s, e, n = g.bounds
    rows = []
    for lat in range(int(np.floor(s)), int(np.ceil(n))):
        for lon in range(int(np.floor(w)), int(np.ceil(e))):
            inter = g.intersection(box(lon, lat, lon + 1, lat + 1))
            if inter.area > 0:
                rows.append({"tile": tile_id(lat, lon), "lat": lat, "lon": lon,
                             "land_share": round(inter.area, 4), "status": "pending", "attempts": 0,
                             "run": "", "presence": "", "absence": "", "polygons": "", "seconds": "", "note": ""})
    df = pd.DataFrame(rows).sort_values(["lat", "lon"])
    state.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(state, index=False)
    lstk.log(f"tiles.csv created: {len(df)} tiles")
    return df


def all_inventory(raw):
    """All SFRARR inventory polygons, single-part, EPSG:4326, cached as GeoPackage in raw/."""
    import geopandas as gpd
    cache = raw / "inventory_single.gpkg"
    if cache.exists():
        return gpd.read_file(cache)
    z = raw / "sfrarr_inventory.zip"
    if not z.exists():
        urls = [u for u in pp.worldbank_files("0064180") if u.lower().endswith(".zip")]
        pp.download(urls[0], z)
    with zipfile.ZipFile(z) as zf:
        shp = [n for n in zf.namelist() if n.lower().endswith(".shp")][0]
    g = gpd.read_file(f"zip://{z}!{shp}").to_crs(4326).explode(index_parts=False).reset_index(drop=True)
    g["poly_id"] = np.arange(1, len(g) + 1)
    g[["poly_id", "geometry"]].to_file(cache, driver="GPKG")
    lstk.log(f"inventory cached: {len(g)} single-part polygons")
    return g[["poly_id", "geometry"]]


def pga_file(raw):
    d = raw / "sfrarr_pga"
    hits = sorted(d.rglob("*PGA-0.1.*tif")) if d.exists() else []
    if hits:
        return hits[0]
    pp.sfrarr_pga(raw, raw)                   # downloads and extracts; also writes raw/pga.tif
    hits = sorted(d.rglob("*PGA-0.1.*tif"))
    return hits[0] if hits else None


def sample_points(path, lon, lat):
    import rasterio
    from pyproj import Transformer
    with rasterio.open(path) as src:
        tr = Transformer.from_crs(4326, src.crs, always_xy=True)
        xs, ys = tr.transform(lon, lat)
        vals = np.array([v[0] for v in src.sample(zip(xs, ys))], float)
        if src.nodata is not None:
            vals[vals == src.nodata] = np.nan
    return vals


def sample_tile(raw_layers, prof, land, polys_utm, rng):
    """Return (samples DataFrame, polygon DataFrame) for one tile. Pure apart from rng; tested offline."""
    from rasterio.features import geometry_mask, rasterize
    from rasterio.windows import from_bounds
    T = prof["transform"]
    H, W = land.shape
    elev, slope = raw_layers["elev"], raw_layers["slope"]
    rows, prow = [], []
    for pid, g in zip(polys_utm["poly_id"], polys_utm.geometry):
        win = from_bounds(*g.bounds, transform=T).round_offsets(op="floor").round_lengths(op="ceil")
        r0, c0 = max(int(win.row_off), 0), max(int(win.col_off), 0)
        r1, c1 = min(int(win.row_off + win.height) + 1, H), min(int(win.col_off + win.width) + 1, W)
        if r1 <= r0 or c1 <= c0:
            continue
        m = ~geometry_mask([g], out_shape=(r1 - r0, c1 - c0), transform=T * T.translation(c0, r0))
        m &= land[r0:r1, c0:c1]
        rr, ccs = np.nonzero(m)
        if len(rr) == 0:
            continue
        rr, ccs = rr + r0, ccs + c0
        e = elev[rr, ccs]
        top = np.argmax(e)
        upper = np.flatnonzero(e >= np.quantile(e, 0.8))
        pick = rng.choice(upper, min(MAX_PER_POLY, len(upper)), replace=False)
        pick = np.unique(np.concatenate([pick, [top]]))
        for k in pick:
            rows.append((1, int(pid), int(rr[k]), int(ccs[k])))
        low = np.argmin(e)
        H_m = float(e[top] - e[low])
        x_t, y_t = T * (ccs[top] + 0.5, rr[top] + 0.5)
        x_l, y_l = T * (ccs[low] + 0.5, rr[low] + 0.5)
        L_m = float(np.hypot(x_t - x_l, y_t - y_l))
        mrr = g.minimum_rotated_rectangle
        xs, ys = mrr.exterior.coords.xy
        sides = sorted({round(float(np.hypot(xs[i + 1] - xs[i], ys[i + 1] - ys[i])), 1) for i in range(4)})
        lw = (max(sides) / max(min(sides), 1.0)) if sides else np.nan
        prow.append({"poly_id": int(pid), "area_km2": round(g.area / 1e6, 5), "cells": int(len(rr)),
                     "H_m": round(H_m, 1), "L_m": round(L_m, 1),
                     "travel_angle_deg": round(float(np.degrees(np.arctan2(H_m, L_m))), 2) if L_m > 0 else None,
                     "length_width_ratio": round(float(lw), 2),
                     "median_slope_deg": round(float(np.median(slope[rr, ccs])), 1),
                     "share_below_10_deg": round(float((slope[rr, ccs] < 10).mean()), 3)})
    n_pres = len(rows)
    if len(polys_utm):
        near = rasterize(((g, 1) for g in polys_utm.buffer(BUFFER_M).geometry), out_shape=land.shape,
                         transform=T, fill=0, dtype="uint8").astype(bool)
    else:
        near = np.zeros(land.shape, bool)
    cand = np.flatnonzero((land & ~near & (slope >= 5)).ravel())
    n_abs = min(len(cand), max(MIN_ABS, ABS_PER_PRES * n_pres))
    for k in rng.choice(cand, n_abs, replace=False) if n_abs else []:
        rows.append((0, 0, int(k // W), int(k % W)))
    if not rows:
        return pd.DataFrame(), pd.DataFrame(prow)
    arr = np.array(rows)
    kind, pid, r, c = arr.T
    x, y = T * (c + 0.5, r + 0.5)
    df = pd.DataFrame({"presence": kind, "poly_id": pid, "x_utm": np.round(x, 1), "y_utm": np.round(y, 1)})
    for key in ("elev", "slope", "plan", "profc", "log_area", "landcover", "soil"):
        if key in raw_layers:
            v = raw_layers[key][r, c]
            df[key] = np.round(v.astype(float), 6) if key not in ("landcover", "soil") else v
    return df, pd.DataFrame(prow)


def run_tile(row, raw, work, out, run_no):
    import geopandas as gpd
    from pyproj import Transformer
    from rasterio.features import geometry_mask
    from shapely.geometry import box
    lat, lon = int(row["lat"]), int(row["lon"])
    pp.TILE = {"south": float(lat), "north": float(lat + 1), "west": float(lon), "east": float(lon + 1)}
    pp.SOURCES.clear()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    b = pp.boundaries(raw)
    dem_path = pp.dem(raw, work, b["ADM0"])
    inputs = {"dem": str(dem_path)}
    for key, fn in (("landcover", pp.landcover), ("soil", pp.soil)):
        try:
            inputs[key] = str(fn(work))
        except Exception as e:
            lstk.log(f"{key} not available for this tile: {e}")
    P = lstk.load_params()
    cfg = {"inputs": inputs, "_base": str(work)}
    raw_l, prof = cc.raw_layers(cfg, P)
    adm0 = gpd.read_file(b["ADM0"]).to_crs(UTM)
    land = raw_l["valid"] & ~geometry_mask(list(adm0.geometry), out_shape=raw_l["elev"].shape, transform=prof["transform"])

    inv = all_inventory(raw)
    rp = inv.representative_point()
    sel = inv[rp.within(box(lon, lat, lon + 1, lat + 1))]
    polys_utm = sel.to_crs(UTM)
    rng = np.random.default_rng(SEED + lat * 1000 + lon)
    df, pdf = sample_tile(raw_l, prof, land, polys_utm, rng)
    if len(df):
        lons, lats = Transformer.from_crs(UTM, 4326, always_xy=True).transform(df["x_utm"].values, df["y_utm"].values)
        df.insert(2, "lon", np.round(lons, 6))
        df.insert(3, "lat", np.round(lats, 6))
        pg = pga_file(raw)
        df["pga_475"] = np.round(sample_points(pg, lons, lats), 4) if pg else np.nan
        df.insert(0, "tile", row["tile"])
    (out / "samples").mkdir(parents=True, exist_ok=True)
    (out / "polygons").mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "samples" / f"{row['tile']}.csv", index=False)
    if len(pdf):
        pdf.insert(0, "tile", row["tile"])
    pdf.to_csv(out / "polygons" / f"{row['tile']}.csv", index=False)
    pres = int(df["presence"].sum()) if len(df) else 0
    return {"presence": pres, "absence": int(len(df) - pres), "polygons": int(len(pdf)),
            "note": "; ".join(f"{k}: {'ok' if v['ok'] else 'missing'}" for k, v in pp.SOURCES.items()
                              if k in ("landcover", "soil"))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--run", default="")
    ap.add_argument("--tiles", type=int, default=1, help="tiles to process in this run")
    a = ap.parse_args()
    raw, work, out = Path(a.raw).resolve(), Path(a.work).resolve(), Path(a.out).resolve()
    raw.mkdir(parents=True, exist_ok=True)
    state = out / "tiles.csv"
    if not state.exists():
        b = pp.boundaries(raw)
        init_tiles(b["ADM0"], state)
    for _ in range(a.tiles):
        df = pd.read_csv(state, dtype={"run": str, "note": str})
        todo = df[(df["status"] == "pending") | ((df["status"] == "failed") & (df["attempts"] < 3))]
        if todo.empty:
            lstk.log("S1: no tile left")
            break
        i = todo.index[0]
        t0 = time.time()
        df.loc[i, "attempts"] += 1
        df.loc[i, "run"] = a.run
        try:
            res = run_tile(df.loc[i], raw, work, out, a.run)
            df.loc[i, "status"] = "done"
            for k, v in res.items():
                df.loc[i, k] = v
        except Exception as e:
            traceback.print_exc()
            df.loc[i, "status"] = "failed"
            df.loc[i, "note"] = f"{type(e).__name__}: {str(e)[:200]}"
        df.loc[i, "seconds"] = round(time.time() - t0)
        df.to_csv(state, index=False)
        lstk.log(f"S1 tile {df.loc[i, 'tile']}: {df.loc[i, 'status']} in {df.loc[i, 'seconds']} s; {df.loc[i, 'note']}")
    left = int(((df["status"] == "pending") | ((df["status"] == "failed") & (df["attempts"] < 3))).sum())
    (out / "s1_status.json").write_text(json.dumps({"tiles": int(len(df)), "done": int((df["status"] == "done").sum()),
                                                    "left": left}, indent=1))
    print(f"S1_LEFT={left}")


if __name__ == "__main__":
    main()
