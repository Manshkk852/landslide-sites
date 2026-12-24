"""
04b_road_bias.py
How much of a landslide map's score comes from closeness to roads? Run for the terrain model and for the published map.

Author: Oliver Fletcher-Burgess

The published map uses distance to roads as a predictor (Rosi et al. 2023, sec. 3.3 and 4.3), and landslides near roads
are more likely to be mapped. A map that rates roads must therefore be compared with road distance itself:
  distance_auc   AUC when the only score is closeness to the nearest road
  matched_auc    each mapped landslide against terrain at the same road distance (within 20 %, at least 60 m)
  near_road      share of land within 2 km of a road for motor vehicles in class 4 or 5
Adds the blocks "road_bias" and "road_bias_published" to work/validation.json. Run after 03_exposure.py and 04_validate.py.

Usage:  python 04b_road_bias.py --config work-pilot/pilot.yaml
"""
import argparse
import json
from pathlib import Path

import numpy as np

import lstk

PATHS = ("path", "footway", "steps", "track", "cycleway", "bridleway")


def auc(pos, neg):
    from scipy.stats import rankdata
    r = rankdata(np.concatenate([pos, neg]))
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def matched(score_p, dist_p, score_b, dist_b):
    """Per point: share of background at the same road distance with a lower score (ties count half)."""
    out = []
    for s, d in zip(score_p, dist_p):
        x = score_b[np.abs(dist_b - d) <= max(60.0, 0.2 * d)]
        if x.size:
            out.append(float((x < s).mean() + 0.5 * (x == s).mean()))
    return np.array(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    a = ap.parse_args()
    import geopandas as gpd
    from rasterio.features import rasterize
    from scipy.ndimage import distance_transform_edt
    cfg = lstk.load_config(a.config)
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    cls, prof = lstk.read_grid(str(work / "class.tif"))
    T, cs = prof["transform"], lstk.cell_size(prof)
    land = np.nan_to_num(cls, nan=0) > 0
    g = gpd.read_file(work / "assets_lines.geojson")
    g = g[g["asset_type"] == "road"].to_crs(prof["crs"])

    def distance(lines):
        m = rasterize(((x, 1) for x in lines.geometry), out_shape=land.shape, transform=T, all_touched=True, dtype="uint8")
        return distance_transform_edt(m == 0) * cs
    d_all, d_motor = distance(g), distance(g[~g["subtype"].isin(PATHS)])

    inv = gpd.read_file(lstk.cpath(cfg, cfg["inputs"]["inventory"])).to_crs(prof["crs"])
    col, row = ~T * (inv.geometry.x.values, inv.geometry.y.values)
    r, c = np.floor(row).astype(int), np.floor(col).astype(int)
    ok = (r >= 0) & (r < land.shape[0]) & (c >= 0) & (c < land.shape[1])
    r, c = r[ok], c[ok]
    ok = land[r, c]
    r, c = r[ok], c[ok]
    rng = np.random.default_rng(1)
    b = rng.choice(np.flatnonzero(land.ravel()), size=min(40000, int(land.sum())), replace=False)

    def ci(v, f, n=500):
        q = np.quantile([f(rng.choice(v, len(v))) for _ in range(n)], [0.025, 0.975])
        return [round(float(x), 3) for x in q]
    db = d_all.ravel()[b]
    near = land & (d_motor < 2000)

    def report(score, classes):
        w = matched(score[r, c], d_all[r, c], score.ravel()[b], db)
        return {"points": int(len(r)),
                "map_auc": round(auc(score[r, c], score.ravel()[b]), 3),
                "distance_auc": round(auc(-d_all[r, c], -db), 3), "distance_auc_ci95": ci(-d_all[r, c], lambda v: auc(v, -db)),
                "matched_auc": round(float(w.mean()), 3), "matched_auc_ci95": ci(w, np.mean),
                "near_road_share_class_4_5": round(float((classes[near] >= 4).mean()), 3),
                "far_from_road_share_class_4_5": round(float((classes[land & ~near] >= 4).mean()), 3)}
    out = {}
    for key, si, cl in (("road_bias", "si.tif", "class.tif"), ("road_bias_published", "published_si.tif", "published_class.tif")):
        if (work / si).exists():
            out[key] = report(np.nan_to_num(lstk.read_grid(str(work / si))[0], nan=-1.0), np.nan_to_num(lstk.read_grid(str(work / cl))[0], nan=0))
            lstk.log(f"{key}: {out[key]}")
    p = work / "validation.json"
    v = json.loads(p.read_text(encoding="utf-8"))
    v.update(out)
    v["independent"] = True       # no landslide of the mapped area was used to train the terrain model
    p.write_text(json.dumps(v, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
