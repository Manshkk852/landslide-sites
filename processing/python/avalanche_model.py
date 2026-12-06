"""
avalanche_model.py
Snow-avalanche release areas and runout for the Varzob gorge test site. Writes the same work files as
01_susceptibility.py and 02_runout.py (class.tif, runout.tif, *_meta.json), so 03_exposure.py,
05_build_web_data.py and pilot_post.py run unchanged and the site front end is shared.

Author: Oliver Fletcher-Burgess

Release potential (class.tif). A fuzzy release index (0-1) per cell:
  mu_slope = 1 / (1 + |(slope - 40) / 8|^6)        Cauchy membership, a = 8, b = 3, c = 40
                                                   (Veitinger et al. 2016, NHESS 16:2211, p. 2214)
  mu_elev  = 0 at 1,500 m rising linearly to 1 at 2,200 m (snow supply proxy; IWPHE: release from 2,200 m)
  index    = fuzzy AND of mu_slope and mu_elev (Werners operator, Veitinger et al. 2016, Eqs. 18-19, p. 2218),
             set to 0 under WorldCover tree cover (10), built-up (50) or water (80).
Roughness and wind shelter (also in Veitinger et al.) are not used: they need a finer DEM and a wind direction.
Classes are quantiles of the index over cells with index >= 0.05 (SHARES below, UNVERIFIED project choice),
so they rank terrain within this box; they are not probabilities.
  5 Most severe (top 10 %), 4 Moderately severe (next 15 %), 3 Moderate (next 20 %), 2 Low (next 25 %),
  1 Little to no potential (rest, and index < 0.05).

Runout (runout.tif): energy-line routing from lstk.propagate (multiple flow direction, Holmgren exponent from
params.json), travel angle ALPHA and velocity cap VMAX.
  2  reached from class 5 release areas of at least 0.05 km2 ("large-path runout")
  1  reached only from other class 4-5 release cells ("small-path runout")
ALPHA = 22 degrees is UNVERIFIED (the road test gave the same pattern at 18-26 degrees). No velocity cap:
a 15 m/s cap (Pirov, IWPHE, fresh-snow speeds) stopped flows on the first gentler stretch below each source,
while the IWPHE table records paths of 3.25-4.05 km reaching the road (overall angles about 25-28 degrees).

Road check (road_check.json): share of each M34 kilometre (km 45-73) inside the runout, compared with the
IWPHE path density per km by rank correlation. Kilometre posts as in avalanche_probe.py.

The raster field names in the asset files stay those of the landslide schema (in_runout_debris_flow = large-path
runout, in_runout_mudflow = small-path runout); the avalanche site's language files carry the meaning.

Usage: python avalanche_model.py --config work-ava/pilot.yaml --raw work-pilot/raw
"""
import argparse
import json
import math
import time
from pathlib import Path

import numpy as np

import lstk
import avalanche_probe as probe

ALPHA_DEG = 22.0
VMAX = 0.0   # 0 = no velocity cap: pure travel-angle (alpha) runout, as in the road probe
ELEV_MIN = 1500.0
MIN_FRAC = 1e-6   # UNVERIFIED: chosen so that 4 km paths are not dropped
LARGE_KM2 = 0.05
CATALOGUE = [  # IWPHE road sections, paths per km (Pirov, unpublished)
    {"km_from": 45.0, "km_to": 49.0, "paths_per_km": "10-12"},
    {"km_from": 57.0, "km_to": 62.0, "paths_per_km": "6-8"},
    {"km_from": 62.0, "km_to": 74.0, "paths_per_km": "3-4"},
    {"km_from": 48.1, "km_to": 49.9, "paths_per_km": "6 catalogued paths"},
]


SHARES = (0.10, 0.15, 0.20, 0.25)   # classes 5, 4, 3, 2 as shares of cells with index >= 0.05


def release_index(dem, slope, lc):
    mu_s = 1.0 / (1.0 + np.abs((slope - 40.0) / 8.0) ** 6)
    mu_e = np.clip((dem - ELEV_MIN) / (2200.0 - ELEV_MIN), 0, 1)
    lo = np.minimum(mu_s, mu_e)
    gamma = 1.0 - lo
    idx = gamma * lo + (1 - gamma) * (mu_s + mu_e) / 2.0
    idx[np.isin(lc, [10, 50, 80]) | np.isnan(dem) | (dem < ELEV_MIN)] = 0.0
    return np.nan_to_num(idx, nan=0.0).astype(np.float32)


def classify(dem, slope, lc, cs):
    from scipy.ndimage import label
    idx = release_index(dem, slope, lc)
    elig = idx >= 0.05
    v = np.sort(idx[elig])[::-1]
    cum = np.cumsum(SHARES)
    breaks = [float(v[min(len(v) - 1, int(round(c * len(v))) - 1)]) for c in cum] if v.size else [1, 1, 1, 1]
    cls = np.ones(dem.shape, np.uint8)
    cls[elig & (idx >= breaks[3])] = 2
    cls[elig & (idx >= breaks[2])] = 3
    cls[elig & (idx >= breaks[1])] = 4
    cls[elig & (idx >= breaks[0])] = 5
    cls[np.isnan(dem)] = 0
    lab, n = label(cls == 5, structure=np.ones((3, 3)))
    sizes = np.bincount(lab.ravel()) * cs * cs / 1e6
    large = (cls == 5) & (sizes[lab] >= LARGE_KM2)
    return cls, idx, large, breaks, int(n), int((sizes[1:] >= LARGE_KM2).sum())


def road_check(cfg, raw, runout, prof):
    import rasterio.features
    from shapely.geometry import Point
    line, portal_s, tun_len, _, _ = probe.road_and_galleries(raw)
    off = 74.0 - portal_s / 1000.0
    mask = rasterio.features.rasterize([(line.buffer(45), 1)], out_shape=runout.shape, transform=prof["transform"],
                                       dtype="uint8").astype(bool)
    rr, cc = np.nonzero(mask)
    xs, ys = rasterio.transform.xy(prof["transform"], rr, cc)
    km = np.array([line.project(Point(x, y)) / 1000.0 + off for x, y in zip(xs, ys)])
    code = runout[rr, cc]
    rows = []
    for k in range(45, 74):
        sel = (km >= k) & (km < k + 1)
        n = int(sel.sum())
        rows.append({"km": k, "cells": n,
                     "share_large": round(float((code[sel] == 2).mean()), 3) if n else None,
                     "share_any": round(float((code[sel] >= 1).mean()), 3) if n else None,
                     "reference_per_km": probe.ref_mid(k)})
    pairs = [(r["share_large"], r["reference_per_km"]) for r in rows if r["reference_per_km"] is not None and r["share_large"] is not None]
    pairs_any = [(r["share_any"], r["reference_per_km"]) for r in rows if r["reference_per_km"] is not None and r["share_any"] is not None]
    sect = []
    for c in CATALOGUE[:3]:
        sel = [r for r in rows if c["km_from"] <= r["km"] < c["km_to"] and r["share_large"] is not None]
        sect.append({"km": f"{c['km_from']:g}-{c['km_to']:g}", "reference_paths_per_km": c["paths_per_km"],
                     "share_large": round(float(np.mean([r["share_large"] for r in sel])), 3),
                     "share_any": round(float(np.mean([r["share_any"] for r in sel])), 3)})
    return line, off, {
        "km_offset": round(off, 3), "tunnel_m": round(tun_len), "rows": rows, "sections": sect,
        "spearman_share_large": probe.spearman([a for a, _ in pairs], [b for _, b in pairs]),
        "spearman_share_any": probe.spearman([a for a, _ in pairs_any], [b for _, b in pairs_any]),
        "note": "Share of 30 m road-band cells (45 m each side of the OSM M34 line) inside the modelled runout, per km. "
                "Reference: IWPHE path density per km (Pirov, unpublished); km 49-57 not scored."}


def catalogue_polygons(line, off, path):
    import geopandas as gpd
    from shapely.ops import substring
    feats = []
    for c in CATALOGUE:
        seg = substring(line, (c["km_from"] - off) * 1000, (c["km_to"] - off) * 1000)
        feats.append({"section": f"km {c['km_from']:g}-{c['km_to']:g}", "paths_per_km": c["paths_per_km"],
                      "source": "IWPHE NAST (Pirov), unpublished", "geometry": seg.buffer(120)})
    g = gpd.GeoDataFrame(feats, crs=32642).to_crs(4326)
    g.to_file(path, driver="GeoJSON")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--raw", required=True)
    args = ap.parse_args()
    cfg = lstk.load_config(args.config)
    P = lstk.load_params()
    R = P["runout"]
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    work.mkdir(parents=True, exist_ok=True)

    dem, prof = lstk.read_grid(lstk.cpath(cfg, cfg["inputs"]["dem"]))
    cs = lstk.cell_size(prof)
    valid = ~np.isnan(dem)
    lc = lstk.read_on_grid(lstk.cpath(cfg, cfg["inputs"]["landcover"]), prof, "nearest")
    lc = np.nan_to_num(lc, nan=0).astype(np.int16)
    t0 = time.time()
    slope, _, _ = lstk.derivatives(np.where(valid, dem, np.nanmean(dem)), cs, 1)
    slope = np.where(valid, slope, np.nan)
    cls, idx, large, breaks, n_areas, n_large = classify(dem, slope, lc, cs)
    counts = {str(c): int((cls == c).sum()) for c in range(1, 6)}
    lstk.log(f"index breaks for classes 5/4/3/2: {[round(b, 3) for b in breaks]}")
    lstk.log(f"release classes (cells): {counts}; release areas {n_areas}, of which >= {LARGE_KM2} km2: {n_large}")

    filled, order, _, _ = lstk.hydrology(dem, cs, R["fill_epsilon_m"]["value"])
    h_max = VMAX ** 2 / (2 * lstk.G) if VMAX > 0 else 1e9
    tan_a = math.tan(math.radians(ALPHA_DEG))
    # The debris-flow flux threshold (3e-4) cut off long avalanche paths: on open slopes the routed share falls
    # below it within about 100 cells (3 km), shorter than the 3.25-4.05 km paths in the IWPHE table.
    expo, minf = float(R["routing"]["holmgren_exponent"]), MIN_FRAC
    big = np.flatnonzero(large.ravel()).astype(np.int64)
    allsrc = np.flatnonzero((cls >= 4).ravel()).astype(np.int64)
    reach_big, _, _ = lstk.propagate(filled, order, big, cs, tan_a, h_max, True, expo, minf)
    reach_all, _, _ = lstk.propagate(filled, order, allsrc, cs, tan_a, h_max, True, expo, minf)
    run = np.zeros(dem.shape, np.uint8)
    run[reach_all & valid] = 1
    run[reach_big & valid] = 2
    secs = round(time.time() - t0, 1)
    lstk.log(f"runout km2: large {reach_big.sum() * cs * cs / 1e6:.1f}, any {reach_all.sum() * cs * cs / 1e6:.1f}; {secs} s")

    lstk.write_grid(str(work / "class.tif"), cls, prof, "uint8", 0)
    lstk.write_grid(str(work / "runout.tif"), run, prof, "uint8", 0)
    lstk.write_grid(str(work / "slope.tif"), slope.astype(np.float32), prof, "float32", -9999.0)
    lstk.write_grid(str(work / "si.tif"), idx, prof, "float32", -9999.0)
    (work / "susceptibility_meta.json").write_text(json.dumps({
        "author": "Oliver Fletcher-Burgess", "config": cfg.get("name"), "synthetic": False, "hazard": "snow_avalanche",
        "params_version": "avalanche-0.2.0", "index_breaks_5_4_3_2": [round(b, 4) for b in breaks],
        "class_shares": list(SHARES), "cell_size_m": cs, "crs": str(prof["crs"]),
        "class_rule": "Quantiles of a fuzzy release index (slope membership a=8, b=3, c=40 after Veitinger et al. 2016; "
                      "elevation ramp 1,500-2,200 m; Werners fuzzy AND); shares 10/15/20/25 % of cells with index >= 0.05",
        "class_cell_counts": counts, "release_areas": n_areas, "release_areas_large": n_large}, indent=2), encoding="utf-8")
    (work / "runout_meta.json").write_text(json.dumps({
        "author": "Oliver Fletcher-Burgess", "routing": "mfd", "holmgren_exponent": expo, "travel_angle_deg": ALPHA_DEG,
        "max_velocity_m_s": VMAX, "min_flow_fraction": minf,
        "area_km2": {"large_path": float(reach_big.sum() * cs * cs / 1e6), "any_path": float(reach_all.sum() * cs * cs / 1e6)},
        "hazard_types": {"debris_flow": {"raster_code": 2, "meaning": "large-path avalanche runout"},
                         "mudflow": {"raster_code": 1, "meaning": "small-path avalanche runout only"}},
        "seconds": secs}, indent=2), encoding="utf-8")

    line, off, rc = road_check(cfg, Path(args.raw), run, prof)
    probe_file = Path(__file__).resolve().parents[2] / "exploration" / "avalanche-varzob" / "probe_results.json"
    if probe_file.exists():
        pr = json.loads(probe_file.read_text())
        best = [r for r in pr["runs"] if r["band_m"] == 45 and r["elev_min_m"] == 1500 and r["slope_min_deg"] == 30 and r["alpha_deg"] == 22]
        if best:
            rc["d8_probe"] = {"paths_per_km": best[0]["amin_0.05"]["per_km"], "sections": best[0]["amin_0.05"]["sections"],
                              "spearman": best[0]["amin_0.05"]["spearman_vs_reference"]}
            # modelled path entry points on the road, for the map (steepest-descent probe, release area >= 0.05 km2)
            import geopandas as gpd
            pts = [line.interpolate((k - off) * 1000.0) for k in best[0]["amin_0.05"]["path_km"]]
            gp = gpd.GeoDataFrame({"km": best[0]["amin_0.05"]["path_km"]}, geometry=pts, crs=32642).to_crs(4326)
            webp = Path(lstk.cpath(cfg, cfg["web_data_dir"]))
            webp.mkdir(parents=True, exist_ok=True)
            gp.to_file(webp / "paths.geojson", driver="GeoJSON", COORDINATE_PRECISION=5)
    (work / "road_check.json").write_text(json.dumps(rc, indent=1), encoding="utf-8")
    web = Path(lstk.cpath(cfg, cfg["web_data_dir"]))
    web.mkdir(parents=True, exist_ok=True)
    (web / "road_check.json").write_text(json.dumps(rc), encoding="utf-8")
    (work / "validation.json").write_text(json.dumps({"method": "road check against the IWPHE path catalogue",
                                                      "spearman_share_large": rc["spearman_share_large"],
                                                      "spearman_share_any": rc["spearman_share_any"]}, indent=1), encoding="utf-8")
    lstk.log(f"road check: rho large {rc['spearman_share_large']}, any {rc['spearman_share_any']}; sections {rc['sections']}")

    cat = work / "iwphe_catalogue_sections.geojson"
    catalogue_polygons(line, off, cat)
    import yaml
    cfgp = Path(args.config)
    y = yaml.safe_load(cfgp.read_text(encoding="utf-8"))
    y["inputs"]["inventory"] = str(cat.resolve())
    cfgp.write_text(yaml.safe_dump(y, sort_keys=False), encoding="utf-8")


if __name__ == "__main__":
    main()
