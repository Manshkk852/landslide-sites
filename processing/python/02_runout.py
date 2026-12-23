"""
02_runout.py
Debris-flow and mudflow propagation from source cells, run offline on the DEM grid.

Author: Oliver Fletcher-Burgess

Method (Flow-R approach, Horton et al. 2013, NHESS 13:869-885):
  1. Source cells: slope, contributing area, slope-area curve and plan curvature
     criteria (sec. 2.1), restricted to cells at or above a susceptibility class.
  2. Routing on the depression-filled DEM: Holmgren multiple flow direction (default)
     or D8 steepest descent (sec. 2.2.1).
  3. Runout limit: energy line with a travel angle and a velocity cap (sec. 2.2.2,
     Eq. 9-10). Two runs: debris flow (default 11 degrees) and mudflow (default 7).

Output raster `runout.tif` (uint8): 0 none, 1 mudflow reach only, 2 debris-flow reach.
The data model keeps a hazard_type for each zone (debris_flow, mudflow; lahar is
reserved and disabled for Tajikistan, see docs/METHODOLOGY.md section 5).

Usage:  python 02_runout.py --config config/sample.yaml [--routing mfd|d8]
                            [--angle-debris 11] [--angle-mud 7] [--vmax 15]
"""
import argparse
import json
import math
import time
from pathlib import Path

import numpy as np

import lstk


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--routing", choices=["mfd", "d8"])
    ap.add_argument("--angle-debris", type=float)
    ap.add_argument("--angle-mud", type=float)
    ap.add_argument("--vmax", type=float, help="velocity cap in m/s; 0 disables the cap")
    ap.add_argument("--min-class", type=int, help="lowest susceptibility class of a source cell; default from params.json")
    ap.add_argument("--dry-run", action="store_true", help="log the extent only; write nothing")
    args = ap.parse_args()

    cfg = lstk.load_config(args.config)
    P = lstk.load_params()
    D, R = P["debris_flow_sources"], P["runout"]
    min_class = args.min_class or D["min_susceptibility_class"]["value"]
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))

    dem, prof = lstk.read_grid(lstk.cpath(cfg, cfg["inputs"]["dem"]))
    cs = lstk.cell_size(prof)
    cls, _ = lstk.read_grid(str(work / "class.tif"))
    valid = ~np.isnan(dem)

    t0 = time.time()
    slope, plan, _ = lstk.derivatives(np.where(valid, dem, np.nanmean(dem)), cs,
                                      P["susceptibility"]["curvature_smoothing_window_cells"]["value"])
    filled, order, _, area = lstk.hydrology(dem, cs, R["fill_epsilon_m"]["value"])
    t_hydro = time.time() - t0

    # ---- source cells (Horton et al. 2013, sec. 2.1)
    c = D["slope_area_curve"]
    tan_thr = np.where(area < c["area_cap_km2"], c["coef"] * np.power(np.maximum(area, 1e-9), c["exp"]), c["tan_cap"])
    tan_b = np.tan(np.radians(slope))
    src = (valid
           & (slope >= D["min_slope_deg"]["value"])
           & (area >= D["min_contributing_area_km2"]["value"])
           & (tan_b >= tan_thr)
           & (plan <= D["max_plan_curvature_per_m"]["value"])
           & (cls >= min_class))
    sources = np.flatnonzero(src.ravel()).astype(np.int64)
    lstk.log(f"source cells (class {min_class} or higher): {sources.size} ({100 * sources.size / max(valid.sum(), 1):.2f}% of valid cells)")

    routing = args.routing or R["routing"]["default"]
    vmax = R["max_velocity_m_s"]["value"] if args.vmax is None else args.vmax
    h_max = (vmax ** 2) / (2 * lstk.G) if vmax > 0 else 1e9
    angles = {
        "debris_flow": args.angle_debris or R["travel_angle_deg"]["debris_flow"],
        "mudflow": args.angle_mud or R["travel_angle_deg"]["mudflow"],
    }
    reach = {}
    t1 = time.time()
    for hz, ang in angles.items():
        reached, _, _ = lstk.propagate(filled, order, sources, cs, math.tan(math.radians(ang)), h_max,
                                       routing == "mfd", float(R["routing"]["holmgren_exponent"]),
                                       float(R["min_flow_fraction"]["value"]))
        reach[hz] = reached & valid
        lstk.log(f"{hz}: travel angle {ang:g} deg, {int(reach[hz].sum())} cells "
                 f"({reach[hz].sum() * cs * cs / 1e6:.2f} km2)")
    t_prop = time.time() - t1

    if args.dry_run:
        return
    out = np.zeros(dem.shape, np.uint8)
    out[reach["mudflow"]] = 1
    out[reach["debris_flow"]] = 2
    lstk.write_grid(str(work / "runout.tif"), out, prof, "uint8", 0)
    lstk.write_grid(str(work / "sources.tif"), src.astype(np.uint8), prof, "uint8", 0)

    meta = {
        "author": "Oliver Fletcher-Burgess",
        "routing": routing, "holmgren_exponent": R["routing"]["holmgren_exponent"],
        "travel_angle_deg": angles, "max_velocity_m_s": vmax,
        "min_flow_fraction": R["min_flow_fraction"]["value"],
        "source_cells": int(sources.size), "min_source_class": min_class,
        "area_km2": {k: float(v.sum() * cs * cs / 1e6) for k, v in reach.items()},
        "hazard_types": {"debris_flow": {"raster_code": 2, "enabled": True},
                         "mudflow": {"raster_code": 1, "enabled": True, "note": "codes 1 and 2 both lie in mudflow reach"},
                         "lahar": {"enabled": False, "note": "No Holocene volcano listed for Tajikistan by the Smithsonian GVP."}},
        "cells": int(dem.size), "numba": lstk.HAVE_NUMBA,
        "seconds": {"terrain_and_hydrology": round(t_hydro, 2), "propagation_two_runs": round(t_prop, 2)},
    }
    (work / "runout_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    lstk.log(f"timing: hydrology {t_hydro:.1f} s, propagation {t_prop:.1f} s on {dem.size:,} cells")


if __name__ == "__main__":
    main()
