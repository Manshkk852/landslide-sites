"""
satellite_deposits.py
Avalanche deposits seen from space: snow that is still lying in late spring far below the snow line.

Author: Oliver Fletcher-Burgess

Idea after Caiserman et al. (2022), The Cryosphere 16:3295-3312, who map avalanche deposits in Afghan Badakhshan as snow
patches that outlast the snow around them. That study uses Landsat, fixed dates and a 200 m strip along streams; here
Sentinel-2 is used, and the snow line is measured in every image.

For each year from 2017 and each of the clearest days between 10 May and 10 July:
  1. Snow: NDSI (green, short-wave infrared) above 0.4 and green reflectance above 0.11. Clouds after the scene classification.
  2. Snow line: for each of 8 slope directions, the lowest 100 m height band with at least 15 % snow (mean of 3 bands).
  3. Deposit: snow at least 100 m below that line, in patches of 3 cells (1,200 m2) to 1.5 km2, not on water.
A year counts when a cell is a deposit on at least two dates.

Limits: snow drifts in shaded gullies look the same; small deposits melt before May; deposits above the snow line cannot be
told apart; no field check has been made. Hafner et al. (2021), The Cryosphere 15:983-1004, find Sentinel-2 too coarse to map
single avalanches after a storm (6 % found); the late-spring method sees only large or repeated deposits.

Output (GeoTIFF, 20 m, UTM 42N): band 1 years with a deposit, band 2 years in which the cell was seen below the snow line
on at least two dates.

The two files in calibration/deposits were made with the first version of this script. A new run for Varzob on 24 December
2026 gave the same value in 98 % of the cells and 4 % less area with deposits in 3 or more years.

Usage: python satellite_deposits.py --box 68.55,38.70,69.05,39.25 --tiles 42SVH,42SVJ,42SWH,42SWJ --out varzob.tif --cache work-s2
       python satellite_deposits.py --box 71.0,37.0,72.0,38.0 --tiles 42SXG,42SYG,42SXH,42SYH --out khorog.tif --cache work-s2k
Runs for 10 to 25 minutes; images are read from the public Sentinel-2 archive on AWS (Copernicus data).
"""
import argparse
import math
import os
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import lstk

BUCKET = "https://sentinel-cogs.s3.us-west-2.amazonaws.com/"
CELL = 20.0
CRS = "EPSG:32642"
FIRST, LAST = "0510", "0710"
YEARS = range(2017, 2027)


def grid(box):
    from rasterio.transform import from_origin
    from rasterio.warp import transform_bounds
    le, b, r, t = transform_bounds("EPSG:4326", CRS, *box)
    le, t = math.floor(le / CELL) * CELL, math.ceil(t / CELL) * CELL
    return from_origin(le, t, CELL, CELL), int((t - b) // CELL), int((r - le) // CELL)


def read(url, g, how):
    import rasterio
    from rasterio.vrt import WarpedVRT
    tr, h, w = g
    with rasterio.open(url) as s, WarpedVRT(s, crs=CRS, transform=tr, width=w, height=h, resampling=how, nodata=0) as v:
        return v.read(1)


def scenes(tiles, year):
    """Scene folders between the two dates with cloud cover, no-data share and reflectance offset."""
    import requests

    def listing(prefix):
        out, token = [], None
        while True:
            q = {"list-type": "2", "prefix": prefix, "delimiter": "/"}
            if token:
                q["continuation-token"] = token
            t = requests.get(BUCKET, params=q, timeout=60).text
            out += re.findall(r"<CommonPrefixes><Prefix>(.*?)</Prefix>", t)
            m = re.search(r"<NextContinuationToken>(.*?)<", t)
            if not m:
                return out
            token = m.group(1)

    def meta(p):
        n = p.rstrip("/").split("/")[-1]
        r = requests.get(BUCKET + p + n + ".json", timeout=60)
        if r.status_code != 200:
            return None
        j = r.json()["properties"]
        shifted = float(j.get("s2:processing_baseline") or 0) >= 4 and not j.get("earthsearch:boa_offset_applied")
        return {"path": p, "tile": n[4:9], "date": n[10:18], "cloud": j.get("eo:cloud_cover") or 0.0,
                "empty": j.get("s2:nodata_pixel_percentage") or 0.0, "offset": 1000 if shifted else 0}
    pre = [f"sentinel-s2-l2a-cogs/{t[:2]}/{t[2]}/{t[3:]}/{year}/{m}/" for t in tiles for m in range(int(FIRST[:2]), int(LAST[:2]) + 1)]
    with ThreadPoolExecutor(16) as ex:
        found = [p for r in ex.map(listing, pre) for p in r]
        found = [p for p in found if FIRST <= p.rstrip("/").split("/")[-1][14:18] <= LAST]
        return [m for m in ex.map(meta, found) if m]


def snow_map(items, g):
    """One day: 0 no data, 1 clear ground, 2 snow, 3 cloud."""
    from rasterio.enums import Resampling
    out = np.zeros(g[1:], np.uint8)
    for m in items:
        base = "/vsicurl/" + BUCKET + m["path"]
        try:
            scl = read(base + "SCL.tif", g, Resampling.nearest)
            if not scl.any():
                continue
            green = read(base + "B03.tif", g, Resampling.average).astype(np.float32) - m["offset"]
            swir = read(base + "B11.tif", g, Resampling.average).astype(np.float32) - m["offset"]
        except Exception as e:                                   # a few scenes lack a band file
            lstk.log(f"scene skipped {m['path']}: {str(e)[:80]}")
            continue
        ok = (scl > 0) & (green > 0)
        snow = ok & ((green - swir) / np.maximum(green + swir, 1) > 0.4) & (green > 1100)
        x = np.where(ok, 1, 0).astype(np.uint8)
        x[snow] = 2
        x[ok & ((np.isin(scl, [3, 8, 9, 10]) & ~snow) | (np.isin(scl, [8, 9]) & (swir > 1800)))] = 3
        out = np.where(out == 0, x, out)
    return out


def deposits_of_day(day, z, facing, water):
    """Deposit cells and cells that were clearly seen below the snow line."""
    from scipy.ndimage import label, uniform_filter1d
    band = np.clip((z // 100).astype(int), 0, 79)
    key = band * 8 + facing
    snow, clear = day == 2, (day == 1) | (day == 2)
    n = np.bincount(key[clear], minlength=640).reshape(80, 8)
    s = np.bincount(key[snow], minlength=640).reshape(80, 8)
    share = np.where(n > 30, s / np.maximum(n, 1), 0.0)
    line = np.full(8, 9999.0)
    for k in range(8):
        hit = np.flatnonzero(uniform_filter1d(share[:, k], 3) >= 0.15)
        if hit.size:
            line[k] = hit[0] * 100
    below = z < line[facing] - 100
    cand = snow & below & ~water
    lab, _ = label(cand, np.ones((3, 3)))
    size = np.bincount(lab.ravel())
    return cand & (size[lab] >= 3) & (size[lab] * CELL * CELL <= 1.5e6), clear & below


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--box", required=True, help="west,south,east,north in degrees")
    ap.add_argument("--tiles", required=True, help="Sentinel-2 tiles that cover the box")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--days", type=int, default=6, help="clearest days per year")
    ap.add_argument("--years", help="first,last; default all")
    ap.add_argument("--workers", type=int, default=4, help="days read at the same time; each needs about 1 GB on a one-degree box")
    a = ap.parse_args()
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.warp import reproject
    from scipy.ndimage import gaussian_filter
    for k, v in (("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR"), ("AWS_NO_SIGN_REQUEST", "YES"), ("GDAL_HTTP_MAX_RETRY", "4")):
        os.environ.setdefault(k, v)
    box = [float(v) for v in a.box.split(",")]
    g = grid(box)
    tr, h, w = g
    tiles = a.tiles.split(",")
    cache = Path(a.cache)
    cache.mkdir(parents=True, exist_ok=True)
    z = np.full((h, w), np.nan, np.float32)
    for la in range(math.floor(box[1] - 0.01), math.ceil(box[3] + 0.01)):
        for lo in range(math.floor(box[0] - 0.05), math.ceil(box[2] + 0.05)):
            m = f"Copernicus_DSM_COG_10_N{la:02d}_00_E{lo:03d}_00_DEM"
            with rasterio.open(f"/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/{m}/{m}.tif") as d:
                x = np.full((h, w), np.nan, np.float32)
                reproject(rasterio.band(d, 1), x, dst_transform=tr, dst_crs=CRS, dst_nodata=np.nan, resampling=Resampling.bilinear)
                z = np.where(np.isnan(z), x, z)
    z = np.nan_to_num(z, nan=float(np.nanmean(z)))
    gy, gx = np.gradient(gaussian_filter(z, 3), CELL)
    facing = ((np.degrees(np.arctan2(-gx, gy)) + 22.5) % 360 // 45).astype(int) % 8
    water = np.zeros((h, w), bool)
    for la in sorted({int(box[1] // 3 * 3), int((box[3] - 1e-6) // 3 * 3)}):
        for lo in sorted({int(box[0] // 3 * 3), int((box[2] - 1e-6) // 3 * 3)}):
            n = f"ESA_WorldCover_10m_2021_v200_N{la:02d}E{lo:03d}_Map.tif"
            water |= read(f"/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/{n}", g, Resampling.nearest) == 80

    y0, y1 = (int(v) for v in a.years.split(",")) if a.years else (YEARS[0], YEARS[-1])
    years, seen = np.zeros((h, w), np.uint8), np.zeros((h, w), np.uint8)
    for y in range(y0, y1 + 1):
        by = defaultdict(list)
        for m in scenes(tiles, y):
            by[m["date"]].append(m)
        rank = []
        for d, items in by.items():
            cloud = float(np.mean([m["cloud"] for m in items]))
            full = sum(100 - m["empty"] for m in items) / len(tiles)
            if cloud < 55 and full > 50:
                rank.append((cloud, d))

        def day(d):
            f = cache / f"{d}.npy"
            if not f.exists():
                np.save(f, snow_map(by[d], g))
            return deposits_of_day(np.load(f), z, facing, water)
        dep, ok = np.zeros((h, w), np.uint8), np.zeros((h, w), np.uint8)
        with ThreadPoolExecutor(a.workers) as ex:
            for c, s in ex.map(day, [d for _, d in sorted(rank)[:a.days]]):
                dep += c
                ok += s
        years += dep >= 2
        seen += ok >= 2
        lstk.log(f"{y}: {min(len(rank), a.days)} days, deposits {(dep >= 2).sum() * CELL * CELL / 1e4:.0f} ha")
    with rasterio.open(a.out, "w", driver="GTiff", width=w, height=h, count=2, dtype="uint8", crs=CRS, transform=tr,
                       compress="deflate", tiled=True) as dst:
        dst.write(years, 1)
        dst.write(seen, 2)
        dst.set_band_description(1, "years with a deposit seen on two or more dates")
        dst.set_band_description(2, "years in which the cell was seen below the snow line on two or more dates")


if __name__ == "__main__":
    main()
