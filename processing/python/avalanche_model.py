"""
avalanche_model.py
Snow-avalanche release areas and runout for the Varzob gorge test site. Writes the same work files as
01_susceptibility.py and 02_runout.py (class.tif, runout.tif, *_meta.json), so 03_exposure.py,
05_build_web_data.py and pilot_post.py run unchanged and the site front end is shared.

Author: Oliver Fletcher-Burgess

Release potential (class.tif). A fuzzy release index (0-1) per cell:
  mu_slope = 1 / (1 + |(slope - 40) / 8|^6)        Cauchy membership, a = 8, b = 3, c = 40
                                                   (Veitinger et al. 2016, NHESS 16:2211, p. 2214)
  mu_elev  = 0 at 1,500 m rising linearly to 1 at 2,200 m (snow supply proxy; UNVERIFIED,
             the upper limit follows unpublished local material)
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
ALPHA = 22 degrees is UNVERIFIED. No velocity cap: a 15 m/s cap stopped flows on the first gentler stretch
below each source.

Road results (road_check.json): share of the M34 inside the runout and modelled paths per km, in 5 km sections
measured south from the Istiklol tunnel. The comparison with a local catalogue is kept out of this repository
until its authors give permission to publish.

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
ROAD_KM = 25    # length of the M34 south of the tunnel that is reported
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


def road_check(raw, runout, prof, path_km):
    """Model results per 5 km of the M34 south of the tunnel. path_km: chainage of modelled paths (avalanche_probe.py)."""
    import rasterio.features
    from shapely.geometry import Point
    line, portal_s, _, _, _ = probe.road_and_galleries(raw)
    mask = rasterio.features.rasterize([(line.buffer(45), 1)], out_shape=runout.shape, transform=prof["transform"],
                                       dtype="uint8").astype(bool)
    rr, cc = np.nonzero(mask)
    xs, ys = rasterio.transform.xy(prof["transform"], rr, cc)
    south = np.array([(portal_s - line.project(Point(x, y))) / 1000.0 for x, y in zip(xs, ys)])
    code = runout[rr, cc]
    paths = probe.PORTAL_KM - np.array(path_km, dtype=float)
    sect = []
    for a in range(0, ROAD_KM, 5):
        kms = [code[(south > k) & (south <= k + 1)] for k in range(a, a + 5)]
        kms = [c for c in kms if c.size]
        sect.append({"from_km": a, "to_km": a + 5,
                     "share_large": round(float(np.mean([(c == 2).mean() for c in kms])), 3) if kms else None,
                     "share_any": round(float(np.mean([(c >= 1).mean() for c in kms])), 3) if kms else None,
                     "paths_per_km": round(float(((paths > a) & (paths <= a + 5)).sum()) / 5, 2)})
    return line, portal_s, {
        "note": "Model results per 5 km of the M34, measured south from the south portal of the Istiklol tunnel. "
                "Shares: 30 m road-band cells (45 m each side) inside the modelled runout.", "sections": sect}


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
    # below it within about 100 cells (3 km), which is short for the relief of this gorge.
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

    probe_file = Path(__file__).resolve().parents[2] / "exploration" / "avalanche-varzob" / "probe_results.json"
    path_km = []
    if probe_file.exists():
        best = [r for r in json.loads(probe_file.read_text())["runs"]
                if r["band_m"] == 45 and r["elev_min_m"] == 1500 and r["slope_min_deg"] == 30 and r["alpha_deg"] == 22]
        path_km = best[0]["amin_0.05"]["path_km"] if best else []
    line, portal_s, rc = road_check(Path(args.raw), run, prof, path_km)
    web = Path(lstk.cpath(cfg, cfg["web_data_dir"]))
    web.mkdir(parents=True, exist_ok=True)
    if path_km:
        # modelled path entry points on the road, for the map (steepest-descent probe, release area >= 0.05 km2)
        import geopandas as gpd
        pts = [line.interpolate(portal_s - (probe.PORTAL_KM - k) * 1000.0) for k in path_km]
        gpd.GeoDataFrame(geometry=pts, crs=32642).to_crs(4326).to_file(web / "paths.geojson", driver="GeoJSON", COORDINATE_PRECISION=5)
    (web / "road_check.json").write_text(json.dumps(rc), encoding="utf-8")
    lstk.log(f"road sections: {rc['sections']}")


if __name__ == "__main__":
    main()
