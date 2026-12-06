"""
avalanche_probe.py
Exploration test: can open terrain data reproduce the known avalanche paths on the
Dushanbe-Khujand road (M34) in the Varzob gorge, km 45-74?

Author: Oliver Fletcher-Burgess

Reference figures (IWPHE NAST material received 6 Dec 2026, Pirov A.; not yet published):
  km 45-49  10-12 avalanche paths per km
  km 50-56  6-8 paths (text ambiguous: per section or per km)
  km 57-62  6-8 paths per km, left bank most active
  km 62-74  3-4 paths per km
  km 48.1-49.9  six catalogued paths, catchment 0.08-3.41 km2, release tops 1,995-3,420 m

Method (screening only, parameters UNVERIFIED and varied in a sensitivity loop):
  1. Copernicus GLO-30 DEM in UTM 42N, 30 m.
  2. Potential release area (PRA): slope 30-60 degrees, not ESA WorldCover tree cover (class 10),
     elevation >= ELEV_MIN. Slope band after Toft et al. 2024 and the avalanche literature they cite.
  3. Each PRA cell follows its D8 steepest-descent path. If the path enters the road band before the
     alpha angle line (atan(drop / horizontal length)) falls below ALPHA, the cell "reaches" the road
     at that entry cell. Alpha-angle runout after Lied and Bakkehoi 1980 (as summarised in Flow-Py,
     D'Amboise et al. 2022).
  4. Entry points closer than MERGE_M along the road are merged into one modelled path.
  5. Chainage: kilometre posts from the south portal of the longest OSM tunnel on the M34 inside the
     box, taken as km 74 (Istiklol tunnel, as stated in the reference text).
  6. Independent check: OSM avalanche galleries (tunnel=avalanche_protector or covered=yes) by km.

Usage: python avalanche_probe.py --raw work-pilot/raw --out ../../exploration/avalanche-varzob
"""
import argparse
import json
import math
import re
from pathlib import Path

import numpy as np

import lstk

BBOX = dict(west=68.55, east=69.05, south=38.70, north=39.25)
REFERENCE = [  # (km from, km to, paths per km low, high, note)
    (45, 49, 10, 12, "per km"),
    (57, 62, 6, 8, "per km"),
    (62, 74, 3, 4, "per km"),
]
REF_TABLE_48_50 = 6  # catalogued paths between km 48.1 and 49.9


def get(url, dest, timeout=600):
    import requests
    dest = Path(dest)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    r = requests.get(url, timeout=timeout, stream=True, headers={"User-Agent": "landslide-sites/0.1"})
    if r.status_code != 200:
        lstk.log(f"HTTP {r.status_code} {url}")
        return None
    tmp = dest.with_suffix(dest.suffix + ".part")
    with open(tmp, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
    tmp.rename(dest)
    return dest


def build_dem(raw, work):
    import rasterio
    from rasterio.merge import merge
    from rasterio.warp import calculate_default_transform, reproject, Resampling
    tiles = []
    for lat in range(int(math.floor(BBOX["south"])), int(math.ceil(BBOX["north"]))):
        for lon in range(int(math.floor(BBOX["west"])), int(math.ceil(BBOX["east"]))):
            name = f"Copernicus_DSM_COG_10_N{lat:02d}_00_E{lon:03d}_00_DEM"
            p = get(f"https://copernicus-dem-30m.s3.amazonaws.com/{name}/{name}.tif", raw / f"{name}.tif")
            if p:
                tiles.append(p)
    srcs = [rasterio.open(p) for p in tiles]
    bounds = (BBOX["west"], BBOX["south"], BBOX["east"], BBOX["north"])
    mosaic, mt = merge(srcs, bounds=bounds, nodata=-32767)
    src_crs = srcs[0].crs
    for s in srcs:
        s.close()
    dst_crs = "EPSG:32642"
    tr, w, h = calculate_default_transform(src_crs, dst_crs, mosaic.shape[2], mosaic.shape[1], *bounds, resolution=30)
    dem = np.full((h, w), np.nan, dtype=np.float32)
    reproject(mosaic[0].astype(np.float32), dem, src_transform=mt, src_crs=src_crs, src_nodata=-32767,
              dst_transform=tr, dst_crs=dst_crs, dst_nodata=np.nan, resampling=Resampling.bilinear)
    prof = dict(driver="GTiff", height=h, width=w, count=1, crs=dst_crs, transform=tr)
    for p in tiles:  # keep the cache small
        Path(p).unlink(missing_ok=True)
    return dem, prof


def worldcover_forest(prof):
    """Tree-cover mask (WorldCover class 10) on the DEM grid, read from the cloud-optimised tiles."""
    import rasterio
    from rasterio.warp import reproject, Resampling, transform_bounds
    from rasterio.windows import from_bounds
    out = np.zeros((prof["height"], prof["width"]), dtype=np.uint8)
    lat0s = sorted({int(math.floor(BBOX["south"] / 3) * 3), int(math.floor(BBOX["north"] / 3) * 3)})
    lon0s = sorted({int(math.floor(BBOX["west"] / 3) * 3), int(math.floor(BBOX["east"] / 3) * 3)})
    env = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif")
    for lat0 in lat0s:
        for lon0 in lon0s:
            name = f"ESA_WorldCover_10m_2021_v200_N{lat0:02d}E{lon0:03d}_Map.tif"
            url = f"/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/{name}"
            with rasterio.Env(**env), rasterio.open(url) as src:
                b = (max(BBOX["west"], lon0), max(BBOX["south"], lat0), min(BBOX["east"], lon0 + 3), min(BBOX["north"], lat0 + 3))
                if b[0] >= b[2] or b[1] >= b[3]:
                    continue
                win = from_bounds(*b, transform=src.transform)
                a = src.read(1, window=win)
                tmp = np.zeros_like(out)
                reproject(a, tmp, src_transform=src.window_transform(win), src_crs=src.crs, dst_transform=prof["transform"],
                          dst_crs=prof["crs"], resampling=Resampling.mode, src_nodata=0, dst_nodata=0)
                out = np.where(tmp > 0, tmp, out)
    return out


def road_and_galleries(raw):
    """M34 line, longest tunnel and avalanche galleries from the Geofabrik extract, in UTM 42N."""
    import geopandas as gpd
    import pyogrio
    from shapely.ops import linemerge, unary_union
    pbf = get("https://download.geofabrik.de/asia/tajikistan-latest.osm.pbf", raw / "tajikistan-latest.osm.pbf", timeout=900)
    bbox = (BBOX["west"], BBOX["south"], BBOX["east"], BBOX["north"])
    g = pyogrio.read_dataframe(pbf, layer="lines", bbox=bbox)
    tags = g["other_tags"].fillna("").astype(str)
    hw = g["highway"].fillna("").astype(str)
    is_m34 = tags.str.contains(r'"ref"=>"[MМ] ?34"', regex=True)
    road = g[is_m34 & hw.isin(["trunk", "primary", "trunk_link"])].to_crs(32642)
    if road.empty:
        road = g[hw == "trunk"].to_crs(32642)
    tun = road[tags.loc[road.index].str.contains('"tunnel"=>"yes"')]
    gal = g[tags.str.contains('"tunnel"=>"avalanche_protector"|"covered"=>"yes"|avalanche', regex=True) & (hw != "")].to_crs(32642)
    merged = linemerge(unary_union(list(road.geometry)))
    lines = list(merged.geoms) if merged.geom_type == "MultiLineString" else [merged]
    line = max(lines, key=lambda l: l.length)
    # orient south -> north (Dushanbe first)
    if line.coords[0][1] > line.coords[-1][1]:
        from shapely.geometry import LineString
        line = LineString(list(line.coords)[::-1])
    portal_s = None
    if not tun.empty:
        t = max(tun.geometry, key=lambda l: l.length)
        portal_s = min(line.project(t.interpolate(0)), line.project(t.interpolate(t.length)))
        tun_len = t.length
    else:
        tun_len = 0.0
    return line, portal_s, tun_len, gal, len(road)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    raw, out = Path(args.raw), Path(args.out)
    raw.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    import rasterio.features
    from shapely.geometry import Point

    dem, prof = build_dem(raw, out)
    cs = 30.0
    slope, _, _ = lstk.derivatives(np.nan_to_num(dem, nan=np.nanmean(dem)), cs, smooth=0)
    slope = np.where(np.isnan(dem), np.nan, slope)
    lc = worldcover_forest(prof)
    forest = lc == 10
    line, portal_s, tun_len, gal, n_road = road_and_galleries(raw)
    if portal_s is None:
        raise RuntimeError("no tunnel on the selected road: chainage cannot be fixed")
    offset_km = 74.0 - portal_s / 1000.0
    lstk.log(f"road parts {n_road}, merged length {line.length/1000:.1f} km, tunnel {tun_len:.0f} m, km offset {offset_km:.2f}")

    filled, order, recv, _ = lstk.hydrology(np.where(np.isnan(dem), np.nan, dem), cs, 1e-4)
    z = filled.ravel()
    results = {"bbox": BBOX, "km_offset": round(offset_km, 3), "tunnel_m": round(tun_len),
               "road_length_km": round(line.length / 1000, 2), "runs": []}
    # Road band: 45 m each side (3 cells, so diagonal D8 steps cannot skip it) or 150 m each side,
    # which also counts paths that stop in the river next to the road. Only km 44-75 is scored.
    for band_m in (45, 150):
        road_mask = rasterio.features.rasterize([(line.buffer(band_m), 1)], out_shape=dem.shape,
                                                transform=prof["transform"], dtype="uint8").astype(bool)
        rr, cc = np.nonzero(road_mask)
        xs, ys = rasterio.transform.xy(prof["transform"], rr, cc)
        chain = np.array([line.project(Point(x, y)) / 1000.0 + offset_km for x, y in zip(xs, ys)], dtype=np.float32)
        road_km = np.full(dem.shape, np.nan, dtype=np.float32)
        road_km[rr, cc] = chain
        road_km[(road_km < 44) | (road_km > 75)] = np.nan
        roadflat = road_km.ravel()
        for elev_min in (1500, 2000):
            for slo_lo in (28, 30):
                pra = (slope >= slo_lo) & (slope <= 60) & (~forest) & (dem >= elev_min) & np.isnan(road_km)
                src = np.flatnonzero(pra.ravel())
                entry, L, drop = trace(src, recv, z, roadflat, cs, prof["width"])
                for alpha in (18.0, 22.0, 26.0):
                    ok = (entry >= 0) & (np.degrees(np.arctan2(drop, np.maximum(L, 1))) >= alpha)
                    ent, cnt = np.unique(entry[ok], return_counts=True)
                    ekm = roadflat[ent]
                    srt = np.argsort(ekm)
                    clusters = cluster_area(ekm[srt], cnt[srt].astype(np.float64) * cs * cs / 1e6, 0.035)
                    run = {"band_m": band_m, "elev_min_m": elev_min, "slope_min_deg": slo_lo, "alpha_deg": alpha,
                           "pra_km2": round(float(pra.sum()) * cs * cs / 1e6, 1),
                           "release_km2_reaching": round(float(ok.sum()) * cs * cs / 1e6, 2)}
                    for amin in (0.01, 0.05):
                        paths = np.array([c for c, ar in clusters if ar >= amin])
                        per_km = [int(np.sum((paths >= k) & (paths < k + 1))) for k in range(45, 74)]
                        ref = [ref_mid(k) for k in range(45, 74)]
                        sect = []
                        for a0, b0, lo, hi, _ in REFERENCE:
                            n = sum(per_km[k - 45] for k in range(a0, b0))
                            sect.append({"km": f"{a0}-{b0}", "modelled_per_km": round(n / (b0 - a0), 2), "reference_per_km": f"{lo}-{hi}"})
                        n4850 = int(np.sum((paths >= 48.1) & (paths < 49.9)))
                        run[f"amin_{amin}"] = {"paths_45_74": int(len(paths)), "sections": sect, "paths_km48_1_49_9": n4850,
                                               "spearman_vs_reference": spearman([p for p, r in zip(per_km, ref) if r is not None],
                                                                                 [r for r in ref if r is not None]),
                                               "per_km": per_km, "path_km": [round(float(k), 3) for k in paths]}
                        lstk.log(f"band {band_m} elev>={elev_min} slope>={slo_lo} alpha {alpha} Amin {amin}: {len(paths)} paths; " +
                                 "; ".join(f"{x['km']}: {x['modelled_per_km']}/km (ref {x['reference_per_km']})" for x in sect) +
                                 f"; km48.1-49.9: {n4850} (ref 6); rho {run[f'amin_{amin}']['spearman_vs_reference']}")
                    exp = np.zeros(29)
                    for k in ekm:
                        if 45 <= k < 74:
                            exp[int(k) - 45] += 1
                    run["entry_cells_per_km"] = [int(v) for v in exp]
                    results["runs"].append(run)

    gal_km = []
    for geom in gal.geometry:
        mid = geom.interpolate(0.5, normalized=True)
        if line.distance(mid) < 100:
            gal_km.append(round(line.project(mid) / 1000 + offset_km, 2))
    results["osm_galleries_km"] = sorted(k for k in gal_km if 40 <= k <= 80)
    (out / "probe_results.json").write_text(json.dumps(results, indent=1))
    lstk.log(f"OSM galleries on the road, km: {results['osm_galleries_km']}")


@lstk.njit(cache=True)
def trace(src, recv, z, roadflat, cs, nc):
    n = src.size
    entry = np.full(n, -1, dtype=np.int64)
    L = np.zeros(n, dtype=np.float64)
    drop = np.zeros(n, dtype=np.float64)
    for s in range(n):
        idx = src[s]
        z0 = z[idx]
        dist = 0.0
        for _ in range(600):  # 600 steps: at most about 25 km
            r = recv[idx]
            if r < 0:
                break
            di = abs(r // nc - idx // nc)
            dj = abs(r % nc - idx % nc)
            dist += cs * (1.4142135 if di + dj == 2 else 1.0)
            idx = r
            if not np.isnan(roadflat[idx]):
                entry[s] = idx
                L[s] = dist
                drop[s] = z0 - z[idx]
                break
    return entry, L, drop


def ref_mid(k):
    for a, b, lo, hi, _ in REFERENCE:
        if a <= k < b:
            return (lo + hi) / 2
    return None


def spearman(x, y):
    from scipy.stats import spearmanr
    if len(set(x)) < 2:
        return None
    r = spearmanr(x, y)
    return round(float(r.statistic), 3)


def cluster_area(km_sorted, area, gap):
    """Group road entry cells closer than `gap` km; return (centre km, summed release area km2)."""
    out = []
    if km_sorted.size == 0:
        return out
    cur_k, cur_a = [km_sorted[0]], area[0]
    for k, a in zip(km_sorted[1:], area[1:]):
        if k - cur_k[-1] <= gap:
            cur_k.append(k)
            cur_a += a
        else:
            out.append((float(np.mean(cur_k)), float(cur_a)))
            cur_k, cur_a = [k], a
    out.append((float(np.mean(cur_k)), float(cur_a)))
    return out


def merge_hits(km_sorted, gap):
    """Group road entry chainages closer than `gap` km; return the group centres."""
    if km_sorted.size == 0:
        return km_sorted
    groups, cur = [], [km_sorted[0]]
    for k in km_sorted[1:]:
        if k - cur[-1] <= gap:
            cur.append(k)
        else:
            groups.append(np.mean(cur))
            cur = [k]
    groups.append(np.mean(cur))
    return np.array(groups)


if __name__ == "__main__":
    main()
