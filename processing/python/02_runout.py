"""
02_runout.py
Debris-flow and mudflow reach.

Author: Oliver Fletcher-Burgess

  1. Source cells after Horton et al. (2013), sec. 2.1: slope of at least 15 degrees, at least 0.01 km2 of land above,
     slope above the "extreme" slope-area curve, hollow ground. The landslide classes play no part, so closeness to roads
     cannot enter.
  2. Source area is added up along each channel. A channel ends where an energy line of 9 degrees from its highest source
     runs out (Dasht 2002: 9.3 degrees, Mergili & Schneider 2011) or where it joins a main river.
  3. Channels that collect enough source area spread over the fan: the flow surface starts 5 m above the channel and falls
     at 4 degrees.
Codes in runout.tif: 2 main debris-flow zone, 1 extreme reach of the main channels or a smaller channel.

An earlier version routed flows with a travel angle of 11 and 7 degrees and a speed limit of 15 m/s. It stopped at the head
of the fans: it covered 6 % of the Barsem deposit of 2015 and 35 % of the Dasht deposit of 2002.

Usage:  python 02_runout.py --config work-pilot/pilot.yaml
"""
import argparse
import json
from pathlib import Path

import numpy as np

import hazard_paths as hp
import lstk

ROOT = Path(__file__).resolve().parents[2]


def source_cells(dem, area, cs, D, window):
    v = np.where(np.isnan(dem), np.nanmean(dem), dem)
    slope, _, _ = lstk.derivatives(v, cs, 1)
    _, plan, _ = lstk.derivatives(v, cs, window)
    c = D["slope_area_curve"]
    tan_min = np.where(area < c["area_cap_km2"], c["coef"] * np.power(np.maximum(area, 1e-9), c["exp"]), c["tan_cap"])
    return (~np.isnan(dem) & (slope >= D["min_slope_deg"]["value"]) & (slope < D["max_slope_deg"]["value"])
            & (area >= D["min_contributing_area_km2"]["value"]) & (np.tan(np.radians(slope)) >= tan_min)
            & (plan <= D["max_plan_curvature_per_m"]["value"]))


def zones(dem, cs, P):
    """Codes 0, 1, 2 and the source mask."""
    R = P["debris_flow_reach"]
    val = {k: v["value"] for k, v in R.items()}
    filled, order, recv, area = lstk.hydrology(dem, cs, P["runout"]["fill_epsilon_m"]["value"])
    src = source_cells(dem, area, cs, P["debris_flow_sources"], P["susceptibility"]["curvature_smoothing_window_cells"]["value"])
    m = hp.channel_mass(filled, order, recv, src, area, cs, val["travel_angle_deg"], val["river_area_km2"])

    def reach(km2, dist):
        return hp.spread(dem, m >= km2, val["flow_depth_m"], val["spread_angle_deg"], cs, dist)
    main = reach(val["main_source_km2"], val["main_spread_m"])
    wide = reach(val["main_source_km2"], val["extreme_spread_m"]) | reach(val["side_source_km2"], val["main_spread_m"])
    code = np.where(main, 2, np.where(wide, 1, 0)).astype(np.uint8)
    code[np.isnan(dem)] = 0
    return code, src


def event_check(code, prof):
    """Share of the documented deposits that the zones cover. These two fans were used to choose the settings."""
    from rasterio.features import geometry_mask
    from rasterio.warp import transform_geom
    p = ROOT / "calibration" / "debris-events.json"
    out = {}
    for f in json.loads(p.read_text(encoding="utf-8"))["features"]:
        g = transform_geom("EPSG:4326", prof["crs"].to_string(), f["geometry"])
        m = geometry_mask([g], out_shape=code.shape, transform=prof["transform"], invert=True)
        if m.sum() >= 20:
            out[f["properties"]["name"]] = {"main_zone": round(float((code[m] == 2).mean()), 2),
                                            "any_zone": round(float((code[m] >= 1).mean()), 2)}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    a = ap.parse_args()
    cfg = lstk.load_config(a.config)
    P = lstk.load_params()
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    work.mkdir(parents=True, exist_ok=True)
    dem, prof = lstk.read_grid(lstk.cpath(cfg, cfg["inputs"]["dem"]))
    cs = lstk.cell_size(prof)
    code, src = zones(dem, cs, P)
    lstk.write_grid(str(work / "runout.tif"), code, prof, "uint8", 0)
    lstk.write_grid(str(work / "sources.tif"), src.astype(np.uint8), prof, "uint8", 0)
    ev = event_check(code, prof)
    km2 = {"main": round(float((code == 2).sum() * cs * cs / 1e6), 1), "any": round(float((code >= 1).sum() * cs * cs / 1e6), 1)}
    lstk.log(f"debris-flow zones km2 {km2}; documented deposits covered {ev}")
    (work / "runout_meta.json").write_text(json.dumps({
        "author": "Oliver Fletcher-Burgess", "model": "debris-fan-1.0", "source_cells": int(src.sum()), "area_km2": km2,
        "settings": {k: v["value"] for k, v in P["debris_flow_reach"].items()}, "documented_deposits": ev,
        "hazard_types": {"debris_flow": {"raster_code": 2, "enabled": True, "meaning": "main debris-flow zone"},
                         "mudflow": {"raster_code": 1, "enabled": True, "meaning": "extreme reach or smaller channel"},
                         "lahar": {"enabled": False, "note": "No Holocene volcano listed for Tajikistan by the Smithsonian GVP."}}},
        indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
