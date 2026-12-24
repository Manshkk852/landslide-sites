"""
avalanche_model.py
Snow-avalanche release terrain and paths for the Varzob gorge. Writes the same work files as the landslide pipeline
(class.tif, runout.tif, *_meta.json), so 03_exposure.py, 05_build_web_data.py and pilot_post.py run unchanged.

Author: Oliver Fletcher-Burgess

Release terrain (class.tif). A release index per cell (hazard_paths.release_index): slope membership after Veitinger et
al. (2016) joined to an elevation ramp that stands in for snow supply; zero under trees, on built-up land and on water.
Classes are shares of the cells with an index of at least 0.05 (SHARES, UNVERIFIED project choice), so they rank terrain
within this box; they are not probabilities.

Paths (runout.tif). Every release cell sends its area downhill; each cell adds up the release area that drains through it
until an energy line of 24 degrees runs out (hazard_paths.avalanche_paths, settings in params.json).
  2  main path: at least 0.05 km2 of release terrain drains through the cell
  1  other path: at least 0.005 km2 of that high release terrain, or at least 0.02 km2 of any open slope of release steepness
     above 1,400 m. The second rule covers short slopes low in the valley, which the satellite evidence cannot show.
An earlier version marked every cell that any release area could reach. It covered 65 % of this box, so it could not rank
paths.

Check. Avalanche deposits seen by Sentinel-2 in the late springs of 2017 to 2026 (satellite_deposits.py). The settings were
chosen on these deposits; the map around Khorog uses the same settings on deposits that were not looked at before.

Road results (road_check.json): share of the M34 inside the paths and main paths per km, in 5 km sections measured south
from the Istiklol tunnel. The comparison with local records is kept out of this repository until their authors give
permission to publish.

Usage: python avalanche_model.py --config work-ava/pilot.yaml --raw work-ava/raw --deposits ../../calibration/deposits/varzob.tif
"""
import argparse
import importlib
import json
from pathlib import Path

import numpy as np

import avalanche_probe as probe
import hazard_paths as hp
import lstk

ROAD_KM = 25                        # length of the M34 south of the tunnel that is reported
ROAD_BAND_M = 45
SHARES = (0.10, 0.15, 0.20, 0.25)   # classes 5, 4, 3, 2 as shares of cells with index >= 0.05


def classify(idx, dem):
    elig = idx >= 0.05
    v = np.sort(idx[elig])[::-1]
    breaks = [float(v[min(v.size - 1, int(round(c * v.size)) - 1)]) for c in np.cumsum(SHARES)] if v.size else [1.0] * 4
    cls = np.ones(dem.shape, np.uint8)
    for k, b in zip((2, 3, 4, 5), breaks[::-1]):
        cls[elig & (idx >= b)] = k
    cls[np.isnan(dem)] = 0
    return cls, breaks


def road_check(raw, code, mass, prof):
    """Model results per 5 km of the M34 south of the tunnel, and one entry point per main path that meets the road."""
    import rasterio.features
    from shapely.geometry import Point
    line, portal_s, _, _, _ = probe.road_and_galleries(raw)
    mask = rasterio.features.rasterize([(line.buffer(ROAD_BAND_M), 1)], out_shape=code.shape, transform=prof["transform"],
                                       dtype="uint8").astype(bool)
    rr, cc = np.nonzero(mask)
    xs, ys = rasterio.transform.xy(prof["transform"], rr, cc)
    south = np.array([(portal_s - line.project(Point(x, y))) / 1000.0 for x, y in zip(xs, ys)])
    on = (south > 0) & (south <= ROAD_KM)
    south, k, m = south[on], code[rr, cc][on], mass[rr, cc][on]
    q = np.argsort(south[k == 2])                                   # main-path cells along the road
    s2, m2 = south[k == 2][q], m[k == 2][q]
    groups = np.split(np.arange(s2.size), np.flatnonzero(np.diff(s2) > 0.06) + 1) if s2.size else []
    entry = np.array([s2[g[np.argmax(m2[g])]] for g in groups])     # gaps above 60 m separate two paths
    sect = []
    for a in range(0, ROAD_KM, 5):
        kms = [k[(south > j) & (south <= j + 1)] for j in range(a, a + 5)]
        kms = [c for c in kms if c.size]
        sect.append({"from_km": a, "to_km": a + 5,
                     "share_large": round(float(np.mean([(c == 2).mean() for c in kms])), 3) if kms else None,
                     "share_any": round(float(np.mean([(c >= 1).mean() for c in kms])), 3) if kms else None,
                     "paths_per_km": round(float(((entry > a) & (entry <= a + 5)).sum()) / 5, 2)})
    pts = [line.interpolate(portal_s - e * 1000.0) for e in entry]
    return pts, {"note": "Model results per 5 km of the M34, measured south from the south portal of the Istiklol tunnel. "
                         f"Shares: 30 m road-band cells ({ROAD_BAND_M} m each side) inside the paths. paths_per_km: main paths "
                         "that meet the road.", "sections": sect}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--deposits", required=True)
    a = ap.parse_args()
    step = importlib.import_module("02b_avalanche")
    cfg = lstk.load_config(a.config)
    P = lstk.load_params()
    AP = P["avalanche_paths"]
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    work.mkdir(parents=True, exist_ok=True)
    dem, prof = lstk.read_grid(lstk.cpath(cfg, cfg["inputs"]["dem"]))
    cs = lstk.cell_size(prof)
    lc = np.nan_to_num(lstk.read_on_grid(lstk.cpath(cfg, cfg["inputs"]["landcover"]), prof, "nearest"), nan=0).astype(np.int16)
    slope, _, _ = lstk.derivatives(np.where(np.isnan(dem), np.nanmean(dem), dem), cs, 1)
    code, rel, mass, idx = hp.avalanche_paths(dem, slope, lc, cs, AP, P["runout"]["fill_epsilon_m"]["value"])
    cls, breaks = classify(idx, dem)
    years, seen = step.deposits_on_grid(a.deposits, prof, dem.shape)
    chk = step.paths_check(mass, code, dem, slope, lc, years, seen)
    km2 = {"main_path": round(float((code == 2).sum() * cs * cs / 1e6), 1), "any_path": round(float((code >= 1).sum() * cs * cs / 1e6), 1)}
    counts = {str(c): int((cls == c).sum()) for c in range(1, 6)}
    lstk.log(f"release classes (cells): {counts}; paths km2 {km2}; satellite check {chk}")

    lstk.write_grid(str(work / "class.tif"), cls, prof, "uint8", 0)
    lstk.write_grid(str(work / "runout.tif"), code, prof, "uint8", 0)
    lstk.write_grid(str(work / "si.tif"), idx, prof, "float32", -9999.0)
    lstk.write_grid(str(work / "deposits.tif"), np.where(years >= 3, 2, np.where(years >= 1, 1, 0)).astype(np.uint8), prof, "uint8", 0)
    (work / "susceptibility_meta.json").write_text(json.dumps({
        "author": "Oliver Fletcher-Burgess", "config": cfg.get("name"), "synthetic": False, "hazard": "snow_avalanche",
        "model": "avalanche-1.0", "index_breaks_5_4_3_2": [round(b, 4) for b in breaks], "class_shares": list(SHARES),
        "cell_size_m": cs, "crs": str(prof["crs"]), "class_cell_counts": counts}, indent=2), encoding="utf-8")
    (work / "runout_meta.json").write_text(json.dumps({
        "author": "Oliver Fletcher-Burgess", "model": "avalanche-1.0",
        "settings": {k: v.get("value", {x: v[x] for x in ("a", "b", "c") if x in v}) for k, v in AP.items()}, "area_km2": km2,
        "hazard_types": {"debris_flow": {"raster_code": 2, "meaning": "main avalanche path"},
                         "mudflow": {"raster_code": 1, "meaning": "smaller avalanche path"}}}, indent=2), encoding="utf-8")
    (work / "avalanche_meta.json").write_text(json.dumps({"model": "avalanche-1.0", "area_km2": km2, "satellite_check": chk,
                                                          "satellite_years": "2017-2026"}, indent=2), encoding="utf-8")
    import geopandas as gpd
    pts, rc = road_check(Path(a.raw), code, mass, prof)
    web = Path(lstk.cpath(cfg, cfg["web_data_dir"]))
    web.mkdir(parents=True, exist_ok=True)
    gpd.GeoDataFrame(geometry=pts, crs=prof["crs"]).to_crs(4326).to_file(web / "paths.geojson", driver="GeoJSON", COORDINATE_PRECISION=5)
    (web / "road_check.json").write_text(json.dumps(rc), encoding="utf-8")
    lstk.log(f"road sections: {rc['sections']}")


if __name__ == "__main__":
    main()
