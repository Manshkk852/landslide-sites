"""
prep_pilot.py
Download the open input data for the pilot tile and write config/pilot.yaml.

Author: Oliver Fletcher-Burgess

Runs in GitHub Actions (network access to AWS, UCSB, World Bank, Geofabrik, geoBoundaries,
ISRIC, WorldPop). Each optional input is fetched in its own try block: if a source fails,
the factor is left out (01_susceptibility.py renormalises the weights) and the failure is
recorded in sources.json, which the website shows on the methodology page.

Pilot tile: 37-38 N, 71-72 E (Khorog, Rushon, Pamir Highway along the Panj).

Usage:  python prep_pilot.py --out ../../work-pilot
"""
import argparse
import concurrent.futures as cf
import gzip
import io
import json
import math
import re
import sys
import time
import traceback
import zipfile
from pathlib import Path

import numpy as np
import requests

TILE = {"south": 37.0, "north": 38.0, "west": 71.0, "east": 72.0}
PAD = 0.15                     # degrees of context read around the tile for warping
UTM = "EPSG:32642"
CELL = 30.0
BORDER_BUFFER_M = 2000         # DEM kept 2 km beyond the national border so valley floors route
UA = {"User-Agent": "landslide-sites pilot builder (non-commercial research; github.com/Manshkk852)"}
SOURCES = {}


def log(msg):
    print(f"[prep] {msg}", flush=True)


def get(url, timeout=120, stream=False, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=timeout, stream=stream)
            if r.status_code == 200:
                return r
            log(f"HTTP {r.status_code} for {url}")
            if r.status_code in (403, 404, 410):
                return None
        except requests.RequestException as e:
            log(f"error {type(e).__name__} for {url}: {e}")
        time.sleep(2 * (i + 1))
    return None


def download(url, dest, timeout=600):
    dest = Path(dest)
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    r = get(url, timeout=timeout, stream=True)
    if r is None:
        return None
    tmp = dest.with_suffix(dest.suffix + ".part")
    with open(tmp, "wb") as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
    tmp.rename(dest)
    log(f"downloaded {dest.name} ({dest.stat().st_size / 1e6:.1f} MB)")
    return dest


def record(key, ok, **kw):
    SOURCES[key] = {"ok": bool(ok), **kw}
    log(f"{key}: {'OK' if ok else 'NOT USED'} {kw.get('note', '')}")


def bbox_ll(pad=PAD):
    return (TILE["west"] - pad, TILE["south"] - pad, TILE["east"] + pad, TILE["north"] + pad)


# ------------------------------------------------------------------ boundaries
def boundaries(raw):
    out = {}
    for lvl in ("ADM0", "ADM1", "ADM2"):
        meta = get(f"https://www.geoboundaries.org/api/current/gbOpen/TJK/{lvl}/")
        if meta is None:
            raise RuntimeError(f"geoBoundaries API failed for {lvl}")
        j = meta.json()
        p = download(j["gjDownloadURL"], raw / f"geoBoundaries-TJK-{lvl}.geojson")
        if p is None:
            raise RuntimeError(f"geoBoundaries download failed for {lvl}")
        out[lvl] = p
        record(f"boundaries_{lvl.lower()}", True, name=f"geoBoundaries gbOpen TJK {lvl}",
               licence=j.get("boundaryLicense"), source=j.get("boundarySource"),
               year=j.get("boundaryYearRepresented"), url=j["gjDownloadURL"])
    return out


# ------------------------------------------------------------------ DEM
def dem(raw, prep, adm0_path):
    import geopandas as gpd
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.features import geometry_mask
    from rasterio.merge import merge
    from rasterio.warp import calculate_default_transform, reproject, transform_bounds

    tiles = []
    for lat in range(int(math.floor(TILE["south"] - PAD)), int(math.ceil(TILE["north"] + PAD))):
        for lon in range(int(math.floor(TILE["west"] - PAD)), int(math.ceil(TILE["east"] + PAD))):
            ns, ew = ("N" if lat >= 0 else "S"), ("E" if lon >= 0 else "W")
            name = f"Copernicus_DSM_COG_10_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM"
            p = download(f"https://copernicus-dem-30m.s3.amazonaws.com/{name}/{name}.tif", raw / f"{name}.tif")
            if p is not None:
                tiles.append(p)
    if not tiles:
        raise RuntimeError("no Copernicus DEM tile downloaded")
    srcs = [rasterio.open(p) for p in tiles]
    mosaic, mt = merge(srcs, bounds=bbox_ll(), nodata=-32767)
    mprof = srcs[0].profile.copy()
    for s in srcs:
        s.close()
    mprof.update(height=mosaic.shape[1], width=mosaic.shape[2], transform=mt, nodata=-32767, count=1)

    # target grid: the tile itself (no pad) in UTM 42N at 30 m
    w, s, e, n = transform_bounds("EPSG:4326", UTM, TILE["west"], TILE["south"], TILE["east"], TILE["north"])
    width, height = int(math.ceil((e - w) / CELL)), int(math.ceil((n - s) / CELL))
    from rasterio.transform import from_origin
    T = from_origin(math.floor(w / CELL) * CELL, math.ceil(n / CELL) * CELL, CELL, CELL)
    out = np.full((height, width), np.nan, np.float32)
    reproject(mosaic[0].astype(np.float32), out, src_transform=mt, src_crs="EPSG:4326", src_nodata=-32767,
              dst_transform=T, dst_crs=UTM, dst_nodata=np.nan, resampling=Resampling.bilinear)

    adm0 = gpd.read_file(adm0_path).to_crs(UTM)
    keep = adm0.buffer(BORDER_BUFFER_M)
    inside_buf = ~geometry_mask(list(keep.geometry), out_shape=out.shape, transform=T)
    out[~inside_buf] = np.nan
    prof = {"driver": "GTiff", "dtype": "float32", "count": 1, "height": height, "width": width,
            "crs": UTM, "transform": T, "nodata": -9999.0, "compress": "deflate", "tiled": True}
    o = out.copy()
    o[np.isnan(o)] = -9999.0
    with rasterio.open(prep / "dem.tif", "w", **prof) as dst:
        dst.write(o, 1)
    log(f"DEM grid {width} x {height} cells; valid cells {int(np.isfinite(out).sum())}; "
        f"elevation {np.nanmin(out):.0f} to {np.nanmax(out):.0f} m")
    record("dem", True, name="Copernicus DEM GLO-30 (AWS open data)", licence="Copernicus DEM licence",
           note=f"{len(tiles)} tile(s); grid {width} x {height} at 30 m, EPSG:32642",
           url="https://registry.opendata.aws/copernicus-dem/")
    return prep / "dem.tif"


# ------------------------------------------------------------------ crop helper
def crop_remote(url, dest, band=1):
    """Read the pilot window of a remote cloud-optimised raster and save it locally."""
    import rasterio
    from rasterio.warp import transform_bounds
    from rasterio.windows import from_bounds
    with rasterio.Env(GDAL_HTTP_USERAGENT=UA["User-Agent"], GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
                      CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.vrt,.tiff"):
        with rasterio.open(url) as src:
            b = transform_bounds("EPSG:4326", src.crs, *bbox_ll())
            win = from_bounds(*b, transform=src.transform).round_offsets().round_lengths()
            a = src.read(band, window=win, boundless=True, fill_value=src.nodata if src.nodata is not None else 0)
            prof = src.profile.copy()
            prof.update(driver="GTiff", height=a.shape[0], width=a.shape[1],
                        transform=src.window_transform(win), count=1, compress="deflate", tiled=False)
            prof.pop("blockxsize", None); prof.pop("blockysize", None)
    with rasterio.open(dest, "w", **prof) as dst:
        dst.write(a, 1)
    return a, prof


# ------------------------------------------------------------------ land cover
def landcover(prep):
    # ESA WorldCover v200 (2021), 3 x 3 degree tiles named by their SW corner. A window that spans two
    # tiles is read from each and combined (0 is the no-data value of the tiles).
    w, s_, e, n = bbox_ll()
    a = prof = None
    for lat0 in sorted({int(math.floor(s_ / 3) * 3), int(math.floor(n / 3) * 3)}):
        for lon0 in sorted({int(math.floor(w / 3) * 3), int(math.floor(e / 3) * 3)}):
            name = f"ESA_WorldCover_10m_2021_v200_N{lat0:02d}E{lon0:03d}_Map.tif"
            url = f"/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/{name}"
            b, pb = crop_remote(url, prep / "landcover_part.tif")
            if a is None:
                a, prof = b, pb
            else:
                h, w2 = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])
                a = np.where(a[:h, :w2] > 0, a[:h, :w2], b[:h, :w2])  # tiles share the 10 m lattice
                prof.update(height=h, width=w2)
    import rasterio
    with rasterio.open(prep / "landcover.tif", "w", **prof) as dst:
        dst.write(a, 1)
    (prep / "landcover_part.tif").unlink(missing_ok=True)
    record("landcover", True, name="ESA WorldCover 10 m v200 (2021)", licence="CC BY 4.0",
           note=f"classes present: {sorted(int(v) for v in np.unique(a))}",
           url="https://esa-worldcover.org")
    return prep / "landcover.tif"


# ------------------------------------------------------------------ soil texture
def usda_texture(clay, sand):
    """USDA texture class from clay and sand percent (silt = 100 - clay - sand).
    Codes follow OpenLandMap: 1 Cl, 2 SiCl, 3 SaCl, 4 ClLo, 5 SiClLo, 6 SaClLo, 7 Lo, 8 SiLo, 9 SaLo, 10 Si, 11 LoSa, 12 Sa."""
    silt = 100 - clay - sand
    c = np.zeros(clay.shape, np.uint8)
    rules = [
        (12, (silt + 1.5 * clay) < 15),
        (11, ((silt + 1.5 * clay) >= 15) & ((silt + 2 * clay) < 30)),
        (9, (((clay >= 7) & (clay < 20) & (sand > 52) & ((silt + 2 * clay) >= 30)) |
             ((clay < 7) & (silt < 50) & ((silt + 2 * clay) >= 30)))),
        (7, (clay >= 7) & (clay < 27) & (silt >= 28) & (silt < 50) & (sand <= 52)),
        (8, ((silt >= 50) & (clay >= 12) & (clay < 27)) | ((silt >= 50) & (silt < 80) & (clay < 12))),
        (10, (silt >= 80) & (clay < 12)),
        (6, (clay >= 20) & (clay < 35) & (silt < 28) & (sand > 45)),
        (4, (clay >= 27) & (clay < 40) & (sand > 20) & (sand <= 45)),
        (5, (clay >= 27) & (clay < 40) & (sand <= 20)),
        (3, (clay >= 35) & (sand > 45)),
        (2, (clay >= 40) & (silt >= 40)),
        (1, (clay >= 40) & (sand <= 45) & (silt < 40)),
    ]
    for code, m in rules:
        c[(c == 0) & m] = code
    return c


def soil(prep):
    import rasterio
    vals = {}
    for prop in ("clay", "sand"):
        url = f"/vsicurl/https://files.isric.org/soilgrids/latest/data/{prop}/{prop}_5-15cm_mean.vrt"
        a, prof = crop_remote(url, prep / f"soil_{prop}.tif")
        vals[prop] = np.where(a > 0, a / 10.0, np.nan)          # g/kg -> percent
    tex = usda_texture(np.nan_to_num(vals["clay"], nan=-1), np.nan_to_num(vals["sand"], nan=-1))
    tex[np.isnan(vals["clay"]) | np.isnan(vals["sand"])] = 0
    prof.update(dtype="uint8", nodata=0)
    with rasterio.open(prep / "soil.tif", "w", **prof) as dst:
        dst.write(tex, 1)
    u, n = np.unique(tex, return_counts=True)
    record("soil", True, name="SoilGrids 250 m v2.0, clay and sand 5-15 cm, converted to USDA texture class",
           licence="CC BY 4.0", note=f"texture classes (code: cells) {dict(zip(u.tolist(), n.tolist()))}",
           url="https://docs.isric.org/globaldata/soilgrids/")
    return prep / "soil.tif"


# ------------------------------------------------------------------ rainfall
def chirps(raw, prep, years=range(2014, 2024)):
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.windows import from_bounds
    days = []
    import datetime as dt
    for y in years:
        d = dt.date(y, 1, 1)
        while d.year == y:
            days.append(d)
            d += dt.timedelta(days=1)
    base = "https://data.chc.ucsb.edu/products/CHIRPS-2.0/global_daily/tifs/p05"
    W = {}

    def one(d):
        url = f"{base}/{d.year}/chirps-v2.0.{d:%Y.%m.%d}.tif.gz"
        r = get(url, timeout=30, tries=2)
        if r is None:
            return d, None, None
        with MemoryFile(gzip.decompress(r.content)) as mf, mf.open() as src:
            win = from_bounds(*bbox_ll(0.3), transform=src.transform).round_offsets().round_lengths()
            a = src.read(1, window=win).astype(np.float32)
            a[a < 0] = np.nan
            return d, a, (src.window_transform(win), src.crs)

    # probe first: the UCSB server refuses many connections from cloud runners
    ok = sum(get(f"{base}/{d.year}/chirps-v2.0.{d:%Y.%m.%d}.tif.gz", timeout=20, tries=1) is not None
             for d in days[:3])
    if ok < 2:
        raise RuntimeError(f"CHIRPS server reachable for only {ok} of 3 probe files")
    t0 = time.time()
    stack, geo, failed = {}, None, 0
    with cf.ThreadPoolExecutor(6) as ex:
        for d, a, g in ex.map(one, days):
            if a is None:
                failed += 1
                if failed > 0.1 * len(days):
                    ex.shutdown(cancel_futures=True)
                    raise RuntimeError(f"CHIRPS: more than 10 % of days failed after {time.time() - t0:.0f} s")
                continue
            stack[d] = a
            geo = geo or g
    log(f"CHIRPS: {len(stack)} days read, {failed} failed, {time.time() - t0:.0f} s")
    if len(stack) < 0.9 * len(days):
        raise RuntimeError(f"only {len(stack)} of {len(days)} CHIRPS days available")
    arr = np.stack([stack[d] for d in sorted(stack)])
    n_years = len(set(d.year for d in stack))
    mean_annual = np.nansum(arr, axis=0) / n_years
    p99 = np.nanpercentile(arr, 99, axis=0)
    T, crs = geo
    prof = {"driver": "GTiff", "dtype": "float32", "count": 1, "height": arr.shape[1], "width": arr.shape[2],
            "crs": crs, "transform": T, "nodata": -9999.0}
    for name, a in (("precip_mean", mean_annual), ("precip_p99", p99)):
        with rasterio.open(prep / f"{name}.tif", "w", **prof) as dst:
            dst.write(np.nan_to_num(a, nan=-9999.0).astype(np.float32), 1)
    note = (f"{years[0]}-{years[-1]}, {len(stack)} days; mean annual {np.nanmin(mean_annual):.0f} to "
            f"{np.nanmax(mean_annual):.0f} mm; 99th percentile daily {np.nanmin(p99):.1f} to {np.nanmax(p99):.1f} mm")
    record("precipitation", True, name="CHIRPS v2.0 daily, 0.05 degree", licence="CC0 (data.gov record)",
           note=note, url="https://www.chc.ucsb.edu/data/chirps")
    return prep / "precip_mean.tif", prep / "precip_p99.tif"


def open_meteo(raw, prep, years=(2014, 2023), step=0.2):
    """Fallback rainfall: daily precipitation from the Open-Meteo historical API (ERA5 family)
    on a regular grid of points, written as a small GeoTIFF in EPSG:4326."""
    import shutil
    import rasterio
    from rasterio.transform import from_origin
    cached = [raw / f"om_{k}.tif" for k in ("precip_mean", "precip_p99")]
    if all(c.exists() for c in cached) and (raw / "om_record.json").exists():
        for c in cached:
            shutil.copy(c, prep / c.name[3:])
        SOURCES["precipitation"] = json.loads((raw / "om_record.json").read_text())
        log("precipitation: reused cached Open-Meteo grid")
        return prep / "precip_mean.tif", prep / "precip_p99.tif"
    w, s_, e, n = bbox_ll(0.3)
    lats = np.round(np.arange(n - step / 2, s_, -step), 3)
    lons = np.round(np.arange(w + step / 2, e, step), 3)
    pts = [(la, lo) for la in lats for lo in lons]
    series = {}
    for i in range(0, len(pts), 8):
        chunk = pts[i:i + 8]
        url = ("https://archive-api.open-meteo.com/v1/archive?"
               f"latitude={','.join(str(p[0]) for p in chunk)}&longitude={','.join(str(p[1]) for p in chunk)}"
               f"&start_date={years[0]}-01-01&end_date={years[1]}-12-31&daily=precipitation_sum&timezone=GMT")
        r = None
        for k in range(4):
            r = get(url, timeout=120, tries=1)
            if r is not None:
                break
            time.sleep(30)
        if r is None:
            raise RuntimeError("Open-Meteo request failed")
        js = r.json()
        js = js if isinstance(js, list) else [js]
        for p, j in zip(chunk, js):
            series[p] = np.array([np.nan if v is None else v for v in j["daily"]["precipitation_sum"]], np.float32)
        time.sleep(8)
    n_years = years[1] - years[0] + 1
    mean = np.array([[np.nansum(series[(la, lo)]) / n_years for lo in lons] for la in lats], np.float32)
    p99 = np.array([[np.nanpercentile(series[(la, lo)], 99) for lo in lons] for la in lats], np.float32)
    T = from_origin(lons[0] - step / 2, lats[0] + step / 2, step, step)
    prof = {"driver": "GTiff", "dtype": "float32", "count": 1, "height": len(lats), "width": len(lons),
            "crs": "EPSG:4326", "transform": T, "nodata": -9999.0}
    for name, a in (("precip_mean", mean), ("precip_p99", p99)):
        with rasterio.open(prep / f"{name}.tif", "w", **prof) as dst:
            dst.write(a, 1)
    record("precipitation", True, name="Open-Meteo historical weather API, daily precipitation_sum (ERA5 family reanalysis), "
           f"{step} degree point grid", licence="CC BY 4.0 per Open-Meteo (UNVERIFIED for this use)",
           note=f"{years[0]}-{years[1]}, {len(pts)} points; mean annual {mean.min():.0f} to {mean.max():.0f} mm; "
                f"99th percentile daily {p99.min():.1f} to {p99.max():.1f} mm. Used because the CHIRPS server refused "
                "connections from the build runner. Reanalysis smooths convective peaks, so the p99 factor is likely "
                "biased low.", url="https://open-meteo.com/en/docs/historical-weather-api")
    for k in ("precip_mean", "precip_p99"):
        shutil.copy(prep / f"{k}.tif", raw / f"om_{k}.tif")
    (raw / "om_record.json").write_text(json.dumps(SOURCES["precipitation"]))
    return prep / "precip_mean.tif", prep / "precip_p99.tif"


# ------------------------------------------------------------------ World Bank SFRARR
def worldbank_files(dataset_id):
    """Find downloadable file URLs for a World Bank Data Catalog dataset."""
    urls = set()
    for api in (f"https://datacatalog.worldbank.org/search/dataset/{dataset_id}",):
        r = get(api, timeout=60, tries=2)
        if r is None:
            continue
        found = re.findall(r"https://datacatalogfiles\.worldbank\.org/[^\"'\s<>\\]+", r.text)
        found = [u for u in found if f"/{dataset_id}/" in u] or found
        log(f"{api}: {len(found)} file links for this dataset: {sorted(set(found))[:6]}")
        urls.update(u.rstrip(").,") for u in found)
        if urls:
            break
    return sorted(urls)


def sfrarr_pga(raw, prep):
    import rasterio
    urls = [u for u in worldbank_files("0064172") if u.lower().endswith(".zip")]
    if not urls:
        raise RuntimeError("no zip link found for dataset 0064172")
    z = download(urls[0], raw / "sfrarr_pga.zip")
    with zipfile.ZipFile(z) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith((".tif", ".tiff"))]
        log(f"SFRARR PGA zip contains: {names}")
        # files are named by probability of exceedance in 50 years: 0.1 (10 %) = 475-year return period
        pick = [n for n in names if "475" in n] or [n for n in names if re.search(r"pga-0\.1\.", n.lower())]
        if not pick:
            raise RuntimeError("no 475-year file identified in the PGA zip")
        zf.extract(pick[0], raw / "sfrarr_pga")
    src_path = raw / "sfrarr_pga" / pick[0]
    with rasterio.open(src_path) as src:
        a = src.read(1, masked=True)
        vmax = float(a.max())
        units = "g"
        scale = 1.0
        if vmax > 50:
            units, scale = "cm/s2 converted to g", 1 / 981.0
        elif vmax > 3:
            units, scale = "m/s2 converted to g", 1 / 9.81
        prof = src.profile.copy()
        data = (a.filled(np.nan) * scale).astype(np.float32)
    prof.update(dtype="float32", nodata=-9999.0, driver="GTiff")
    with rasterio.open(prep / "pga.tif", "w", **prof) as dst:
        dst.write(np.nan_to_num(data, nan=-9999.0), 1)
    record("pga", True, name=f"SFRARR PSHA PGA, 10 % in 50 years = 475-year return period ({pick[0]})", licence="CC BY 4.0",
           note=f"raw maximum {vmax:.3f}; units read as {units}; cell size {abs(prof['transform'].a)}",
           url="https://datacatalog.worldbank.org/search/dataset/0064172")
    return prep / "pga.tif"


def sfrarr_inventory(raw, prep):
    import geopandas as gpd
    from shapely.geometry import box
    urls = [u for u in worldbank_files("0064180") if u.lower().endswith(".zip")]
    if not urls:
        raise RuntimeError("no zip link found for dataset 0064180")
    z = download(urls[0], raw / "sfrarr_inventory.zip")
    with zipfile.ZipFile(z) as zf:
        shp = [n for n in zf.namelist() if n.lower().endswith(".shp")]
        log(f"inventory zip shapefiles: {shp}")
    g = gpd.read_file(f"zip://{z}!{shp[0]}")
    log(f"inventory: {len(g)} features, CRS {g.crs}, columns {list(g.columns)[:15]}")
    g = g.to_crs(4326).explode(index_parts=False).reset_index(drop=True)
    log(f"inventory after splitting multipart features: {len(g)} polygons")
    g = g[g.intersects(box(TILE["west"], TILE["south"], TILE["east"], TILE["north"]))]
    pts = gpd.GeoDataFrame(geometry=g.to_crs(UTM).representative_point().to_crs(4326), crs=4326)
    pts.to_file(prep / "inventory_points.geojson", driver="GeoJSON")
    record("inventory", True, name="SFRARR Central Asia landslide inventory (dataset 0064180)", licence="CC BY 4.0",
           note=f"{len(g)} polygons in the pilot tile, used as representative points",
           url="https://datacatalog.worldbank.org/search/dataset/0064180")
    return prep / "inventory_points.geojson"


# ------------------------------------------------------------------ OSM
def osm(raw, prep):
    """Roads, POIs and power plants from the Geofabrik .osm.pbf, written in the field layout the
    pipeline expects (fclass, name, bridge T/F, osm_id)."""
    import geopandas as gpd
    import pandas as pd
    import pyogrio
    p = download("https://download.geofabrik.de/asia/tajikistan-latest.osm.pbf", raw / "tajikistan-latest.osm.pbf", timeout=900)
    if p is None:
        raise RuntimeError("Geofabrik Tajikistan .osm.pbf not available")
    bb = bbox_ll(0.05)

    def tag(other, key):
        m = re.search(r'"%s"=>"([^"]*)"' % re.escape(key), other if isinstance(other, str) else "")
        return m.group(1) if m else None

    lines = pyogrio.read_dataframe(p, layer="lines", bbox=bb, columns=["osm_id", "name", "highway", "other_tags"])
    rd = lines[lines["highway"].notna()].copy()
    rd["fclass"] = rd["highway"]
    rd["bridge"] = ["T" if tag(o, "bridge") not in (None, "no") else "F" for o in rd["other_tags"]]
    rd[["osm_id", "name", "fclass", "bridge", "geometry"]].to_file(prep / "osm_roads.geojson", driver="GeoJSON")

    pts = pyogrio.read_dataframe(p, layer="points", bbox=bb, columns=["osm_id", "name", "other_tags"])
    pts["fclass"] = [tag(o, "amenity") for o in pts["other_tags"]]
    pts["power"] = [tag(o, "power") for o in pts["other_tags"]]
    polys = pyogrio.read_dataframe(p, layer="multipolygons", bbox=bb, columns=["osm_id", "osm_way_id", "name", "amenity", "other_tags"])
    polys["fclass"] = polys["amenity"]
    polys["osm_id"] = polys["osm_id"].fillna(polys["osm_way_id"])
    polys["power"] = [tag(o, "power") for o in polys["other_tags"]]
    polys = polys.set_geometry(polys.to_crs(UTM).representative_point().to_crs(4326))
    allp = pd.concat([pts[["osm_id", "name", "fclass", "power", "geometry"]], polys[["osm_id", "name", "fclass", "power", "geometry"]]])
    allp = gpd.GeoDataFrame(allp, geometry="geometry", crs=4326)
    allp[allp["fclass"].notna()][["osm_id", "name", "fclass", "geometry"]].to_file(prep / "osm_pois.geojson", driver="GeoJSON")
    pw = allp[allp["power"].isin(["plant", "substation"])]
    pd.DataFrame({"Project Name": pw["name"].fillna("unnamed " + pw["power"]), "Country/Area": "Tajikistan",
                  "Latitude": pw.geometry.y, "Longitude": pw.geometry.x, "Status": "operating (OSM)",
                  "Type": "power " + pw["power"], "Capacity (MW)": None}).to_csv(prep / "osm_power.csv", index=False)
    note = (f"{len(rd)} road lines ({int((rd['bridge'] == 'T').sum())} bridges), "
            f"{int(allp['fclass'].isin(['school', 'hospital', 'clinic', 'doctors', 'kindergarten']).sum())} schools and health sites, "
            f"{len(pw)} power plants or substations")
    record("osm", True, name="OpenStreetMap via Geofabrik (tajikistan-latest.osm.pbf)", licence="ODbL 1.0",
           note=note, url="https://download.geofabrik.de/asia/tajikistan.html")
    return prep / "osm_roads.geojson", prep / "osm_pois.geojson", prep / "osm_power.csv"


# ------------------------------------------------------------------ population
def population(prep):
    candidates = [
        "https://data.worldpop.org/GIS/Population/Global_2015_2030/R2025A/2025/TJK/v1/100m/constrained/tjk_pop_2025_CN_100m_R2025A_v1.tif",
        "https://data.worldpop.org/GIS/Population/Global_2000_2020_Constrained/2020/BSGM/TJK/tjk_ppp_2020_UNadj_constrained.tif",
        "https://data.worldpop.org/GIS/Population/Global_2000_2020_Constrained/2020/maxar_v1/TJK/tjk_ppp_2020_UNadj_constrained.tif",
    ]
    for url in candidates:
        try:
            f = download(url, prep / ("full_" + Path(url).name), timeout=900)
            if f is None:
                continue
            a, _ = crop_remote(str(f), prep / "population.tif")
            tot = float(np.nansum(np.where(a > 0, a, 0)))
            record("population", True, name=Path(url).name, licence="WorldPop terms (CC BY 4.0, UNVERIFIED for this release)",
                   note=f"people in the read window (incl. pad and Afghanistan): {tot:,.0f}", url=url)
            return prep / "population.tif"
        except Exception as e:
            log(f"population source failed: {url}: {e}")
    raise RuntimeError("no WorldPop raster readable")


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--tile", help="west,south,east,north in degrees; default is the Khorog-Rushon pilot tile")
    ap.add_argument("--skip", default="", help="comma list of optional inputs to skip: soil,precipitation,pga,inventory,population")
    ap.add_argument("--name", default="khorog-rushon-pilot")
    args = ap.parse_args()
    if args.tile:
        w, s_, e, n = (float(v) for v in args.tile.split(","))
        TILE.update(west=w, south=s_, east=e, north=n)
    skip = {v.strip() for v in args.skip.split(",") if v.strip()}
    out = Path(args.out).resolve()
    raw, prep = out / "raw", out / "prep"
    raw.mkdir(parents=True, exist_ok=True)
    prep.mkdir(parents=True, exist_ok=True)

    b = boundaries(raw)                             # required
    dem_path = dem(raw, prep, b["ADM0"])            # required

    def attempt(key, fn, *a):
        if key in skip:
            record(key, False, note="Not used for this build.")
            return None
        try:
            return fn(*a)
        except Exception as e:
            traceback.print_exc()
            record(key, False, note=f"{type(e).__name__}: {e}")
            return None

    lc = attempt("landcover", landcover, prep)
    so = attempt("soil", soil, prep)
    pr = attempt("precipitation", chirps, raw, prep)
    if pr is None:
        pr = attempt("precipitation", open_meteo, raw, prep) or (None, None)
    pga = attempt("pga", sfrarr_pga, raw, prep)
    inv = attempt("inventory", sfrarr_inventory, raw, prep)
    o = attempt("osm", osm, raw, prep)
    pop = attempt("population", population, prep)
    record("faults", False, note="Not included in the pilot: the CC BY fault database (Mohadjer et al. 2016) has no "
           "direct download link; the GEM global fault file is CC BY-SA. Weight renormalised.")
    record("energy_trackers", False, note="Global Energy Monitor trackers need a download form; OSM power plants and substations used instead.")
    record("buildings", False, note="Not in the pilot.")

    def rel(p):
        return None if p is None else str(Path(p).resolve())

    exposure = {"gem": []}
    if o:
        roads, pois, power = o
        exposure["roads"] = {"path": rel(roads), "class_field": "fclass", "bridge_field": "bridge", "name_field": "name"}
        exposure["pois"] = [{"path": rel(pois), "class_field": "fclass", "name_field": "name"}]
        exposure["gem"] = [{"path": rel(power), "tracker": "OpenStreetMap power=plant and power=substation", "sheet": None,
                            "country": "Tajikistan",
                            "columns": {"name": "Project Name", "country": "Country/Area", "lat": "Latitude", "lon": "Longitude",
                                        "status": "Status", "subtype": "Type", "capacity": "Capacity (MW)", "wkt": None}}]
    exposure["buildings"] = None
    exposure["population"] = rel(pop)

    cfg = {
        "name": args.name, "synthetic": False, "pilot_adm2": None,
        "inputs": {"dem": rel(dem_path), "landcover": rel(lc), "soil": rel(so),
                   "precip_mean": rel(pr[0]), "precip_p99": rel(pr[1]), "pga": rel(pga),
                   "faults": None, "fault_distance": None, "upa": None,
                   "inventory": rel(inv), "nasa_susceptibility": None},
        "boundaries": {"adm1": rel(b["ADM1"]), "adm2": rel(b["ADM2"]), "adm0": rel(b["ADM0"]),
                       "name_field": "shapeName", "id_field": "shapeID"},
        "exposure": exposure,
        "work_dir": str(out / "work"),
        "web_data_dir": str(out / "web-data"),
    }
    import yaml
    (out / "pilot.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    (out / "sources.json").write_text(json.dumps(SOURCES, indent=1), encoding="utf-8")
    log("config written: " + str(out / "pilot.yaml"))
    log("summary: " + ", ".join(f"{k}={'ok' if v['ok'] else 'missing'}" for k, v in SOURCES.items()))


if __name__ == "__main__":
    sys.exit(main())
