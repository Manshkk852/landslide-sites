"""
terrain_features.py
Terrain measures used by the landslide terrain model, computed the same way for the training points and for the map.

Author: Oliver Fletcher-Burgess

All measures come from the Copernicus GLO-30 elevation model. Roads, settlements, land cover, rainfall, seismicity and
position are left out on purpose: they describe where landslides were looked for as much as where they happen
(calibration/S2B-RF-REPORT.md: longitude and latitude alone reach the same score as the full set of factors).

  layers(w, s, e, n)   dictionary of rasters for a box in degrees, with the grid transform
  python overture_roads.py --release 2026-12-16.0 --out roads.parquet
  python terrain_features.py --samples ../../calibration/samples --roads roads.parquet --out ../../calibration/terrain_samples.parquet
                       adds the measures and the distance to the nearest road to the calibration samples (31 one-degree
                       tiles, about 25 minutes on 2 cores). The road distance is used for testing only.
"""
import argparse
import math
import os
from pathlib import Path

import numpy as np

import lstk

CELL = 30.0
CRS = "EPSG:32642"
MARGIN_DEG = 0.05          # read around each tile, so that windows of 3 km are complete at its edge
NAMES = ["elev", "slope30", "slope150", "slope500", "northness", "eastness", "tpi300", "relief300", "tpi1000", "relief1000",
         "tpi3000", "relief3000", "rough", "curv150", "log_area", "dstream1", "hstream1", "dstream10", "hstream10"]


def elevation(w, s, e, n):
    """Copernicus GLO-30 on a 30 m UTM grid whose origin is a multiple of 30 m."""
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject, transform_bounds
    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    os.environ.setdefault("AWS_NO_SIGN_REQUEST", "YES")
    le, b, r, t = transform_bounds("EPSG:4326", CRS, w, s, e, n)
    le, t = math.floor(le / CELL) * CELL, math.ceil(t / CELL) * CELL
    h, wd = int((t - b) // CELL), int((r - le) // CELL)
    tr = from_origin(le, t, CELL, CELL)
    z = np.full((h, wd), np.nan, np.float32)
    for la in range(math.floor(s), math.ceil(n)):
        for lo in range(math.floor(w), math.ceil(e)):
            m = f"Copernicus_DSM_COG_10_N{la:02d}_00_E{lo:03d}_00_DEM"
            try:
                with rasterio.open(f"/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/{m}/{m}.tif") as d:
                    x = np.full((h, wd), np.nan, np.float32)
                    reproject(rasterio.band(d, 1), x, dst_transform=tr, dst_crs=CRS, dst_nodata=np.nan, resampling=Resampling.bilinear)
                    z = np.where(np.isnan(z), x, z)
            except rasterio.errors.RasterioIOError as err:
                lstk.log(f"no elevation tile {m}: {err}")
    return z, tr


def measures(z):
    """The 19 measures of NAMES for one elevation grid."""
    from scipy.ndimage import distance_transform_edt, gaussian_filter, maximum_filter, minimum_filter, uniform_filter
    v = np.nan_to_num(z, nan=float(np.nanmean(z)))
    f = {"elev": v}
    gy, gx = np.gradient(v, CELL)
    f["slope30"] = np.degrees(np.arctan(np.hypot(gx, gy)))
    for r in (150, 500):
        gy, gx = np.gradient(gaussian_filter(v, r / CELL / 2), CELL)
        f[f"slope{r}"] = np.degrees(np.arctan(np.hypot(gx, gy)))
    gy, gx = np.gradient(gaussian_filter(v, 5), CELL)
    g = np.maximum(np.hypot(gx, gy), 1e-6)
    f["northness"], f["eastness"] = gy / g, -gx / g
    for r in (300, 1000, 3000):
        k = int(2 * r / CELL) | 1
        f[f"tpi{r}"] = v - uniform_filter(v, k)
        f[f"relief{r}"] = maximum_filter(v, k) - minimum_filter(v, k)
    f["rough"] = np.sqrt(np.maximum(uniform_filter(f["slope30"] ** 2, 11) - uniform_filter(f["slope30"], 11) ** 2, 0))
    f["curv150"] = gaussian_filter(v, 3) - gaussian_filter(v, 6)
    _, _, _, area = lstk.hydrology(z, CELL, 0.001)
    f["log_area"] = np.log10(np.maximum(area, 1e-4))
    for a in (1, 10):                       # streams that drain at least 1 and 10 km2
        d, ix = distance_transform_edt(~(area >= a), return_indices=True)
        f[f"dstream{a}"] = d * CELL
        f[f"hstream{a}"] = v - v[ix[0], ix[1]]
    return {k: f[k].astype(np.float32) for k in NAMES}


def layers(w, s, e, n):
    z, tr = elevation(w, s, e, n)
    return z, tr, measures(z)


def road_distance(xy, roads):
    """Metres from each point to the nearest road; road lines are filled in to one vertex per 60 m."""
    import pyarrow.parquet as pq
    import shapely
    from pyproj import Transformer
    from scipy.spatial import cKDTree
    g = shapely.transform(shapely.from_wkb(pq.read_table(roads, columns=["geometry"])["geometry"].to_numpy(zero_copy_only=False)),
                          lambda c: np.column_stack(Transformer.from_crs(4326, CRS, always_xy=True).transform(c[:, 0], c[:, 1])))
    return cKDTree(shapely.get_coordinates(shapely.segmentize(g, 60.0))).query(xy, workers=-1)[0]


def thin(d, seed=1):
    """Keep every landslide cell, and about half of the other cells within 15 km of a mapped landslide.
    Land further away may simply never have been mapped, so it says nothing about stability."""
    from scipy.spatial import cKDTree
    pos = (d.presence == 1).values
    near = cKDTree(d.loc[pos, ["x", "y"]].values).query(d[["x", "y"]].values)[0] < 15000
    return d[pos | (near & (np.random.default_rng(seed).random(len(d)) < 0.55))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--samples", required=True)
    ap.add_argument("--roads", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    import pandas as pd
    from pyproj import Transformer
    to_utm = Transformer.from_crs(4326, CRS, always_xy=True)
    parts = []
    for p in sorted(Path(a.samples).glob("N*.csv")):
        d = pd.read_csv(p)
        if d.empty:
            continue
        la, lo = int(p.stem[1:3]), int(p.stem[4:7])
        z, tr, f = layers(lo - MARGIN_DEG, la - MARGIN_DEG, lo + 1 + MARGIN_DEG, la + 1 + MARGIN_DEG)
        x, y = to_utm.transform(d.lon.values, d.lat.values)
        c, r = ((x - tr.c) / CELL).astype(int), ((tr.f - y) / CELL).astype(int)
        o = d[["tile", "presence", "poly_id"]].assign(x=np.round(x).astype(np.int32), y=np.round(y).astype(np.int32))
        for k in NAMES:
            o[k] = f[k][r, c]
        parts.append(o)
        lstk.log(f"{p.stem}: {len(o)} samples")
    d = pd.concat(parts, ignore_index=True)
    d["d_road"] = np.round(road_distance(d[["x", "y"]].values, a.roads)).astype(np.int32)
    thin(d).to_parquet(a.out, compression="zstd", index=False)


if __name__ == "__main__":
    main()
