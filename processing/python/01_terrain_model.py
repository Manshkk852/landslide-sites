"""
01_terrain_model.py
Landslide classes from a terrain model that is trained on landslides mapped elsewhere in Tajikistan.

Author: Oliver Fletcher-Burgess

Why not the published map alone: Rosi et al. (2023) use distance to roads as a predictor, and nearly all land close to a
road is then rated 4 or 5, so the map cannot rank one road against another (04b_road_bias.py). The published map stays on
the site as a second layer.

Method
  1. Samples: cells in the upper fifth of each mapped landslide (SFRARR inventory, World Bank 0064180) and other cells
     within 15 km of a mapped landslide (calib_s1.py, terrain_features.py).
  2. Every sample inside the mapped area, and within 10 km of it, is left out of training. The landslides of the mapped
     area therefore test the map that is shown.
  3. Gradient-boosted decision trees on 19 terrain measures; each landslide has the same total weight, whatever its size.
  4. Classes by share of the land: the highest-scoring 5 % is class 5, then 10 %, 15 % and 25 %; the rest is class 1.
Writes class.tif, si.tif (score 0-1), susceptibility_meta.json and terrain_check.json.

Usage:  python 01_terrain_model.py --config work-pilot/pilot.yaml
"""
import argparse
import json
from pathlib import Path

import numpy as np

import lstk
import terrain_features as tf

ROOT = Path(__file__).resolve().parents[2]


def auc(y, s, w=None):
    from sklearn.metrics import roc_auc_score
    return float(roc_auc_score(y, s, sample_weight=w))


def equal_weights(d):
    """Weight 1 per landslide, shared by its cells; the other cells together weigh as much as all landslides."""
    pos = (d.presence == 1).values
    key = d.tile.astype(str) + "_" + d.poly_id.astype(str)
    n = key.groupby(key).transform("size").values
    w = np.where(pos, 1.0 / n, 0.0)
    w[~pos] = w[pos].sum() / max((~pos).sum(), 1)
    return w


def road_matched_weights(d, w, bins=10):
    """Reweight the other cells so that they lie as far from roads as the landslides do."""
    import pandas as pd
    pos = (d.presence == 1).values
    k = pd.cut(np.log10(d.d_road.values + 30.0), bins, labels=False)
    out = w.copy()
    for b in np.unique(k):
        q = k == b
        if (q & pos).any() and (q & ~pos).any():
            out[q & ~pos] *= w[q & pos].sum() / w[q & ~pos].sum()
        else:
            out[q] = 0.0
    return out


def fit(d, p):
    from sklearn.ensemble import HistGradientBoostingClassifier
    m = HistGradientBoostingClassifier(max_iter=p["trees"], learning_rate=p["learning_rate"], max_leaf_nodes=p["leaves"],
                                       min_samples_leaf=p["min_cells_per_leaf"], l2_regularization=p["l2"], random_state=1)
    return m.fit(d[tf.NAMES], d.presence, sample_weight=equal_weights(d))


def held_out_test(d, score, other=None, n_boot=300, seed=1):
    """AUC on the landslides of the mapped area, plain and at equal road distance. Intervals resample whole landslides."""
    d = d.reset_index(drop=True)
    pos = (d.presence == 1).values
    polys = d.poly_id[pos].unique()
    rows = {p: np.flatnonzero(pos & (d.poly_id.values == p)) for p in polys}
    bg = np.flatnonzero(~pos)

    def scores(ix, s):
        q = d.iloc[ix]
        w = equal_weights(q)
        return auc(q.presence, s[ix], w), auc(q.presence, s[ix], road_matched_weights(q, w))
    rng = np.random.default_rng(seed)
    sets = [np.concatenate([rows[p] for p in rng.choice(polys, len(polys))] + [rng.choice(bg, bg.size)]) for _ in range(n_boot)]
    out = {"landslides": int(len(polys)), "cells": int(len(d))}
    todo = {"terrain_model": score, "road_distance_only": -d.d_road.values.astype(float)}
    if other is not None:
        todo["published_map"] = other
    for name, s in todo.items():
        a = scores(np.arange(len(d)), s)
        b = np.array([scores(ix, s) for ix in sets])
        lo, hi = np.quantile(b, [0.025, 0.975], axis=0)
        out[name] = {"auc": round(a[0], 3), "auc_ci95": [round(float(lo[0]), 3), round(float(hi[0]), 3)],
                     "auc_same_road_distance": round(a[1], 3), "auc_same_road_distance_ci95": [round(float(lo[1]), 3), round(float(hi[1]), 3)]}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    a = ap.parse_args()
    import pandas as pd
    from rasterio.warp import transform_bounds
    cfg = lstk.load_config(a.config)
    P = lstk.load_params()["terrain_model"]
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    work.mkdir(parents=True, exist_ok=True)
    dem, prof = lstk.read_grid(lstk.cpath(cfg, cfg["inputs"]["dem"]))
    h, w = dem.shape
    T, cs = prof["transform"], lstk.cell_size(prof)
    box = (T.c, T.f - h * cs, T.c + w * cs, T.f)

    d = pd.read_parquet(ROOT / "calibration" / "terrain_samples.parquet")
    buf = P["left_out_margin_m"]["value"]
    around = d.x.between(box[0] - buf, box[2] + buf) & d.y.between(box[1] - buf, box[3] + buf)
    train = d[~around]
    model = fit(train, P["boosting"])
    lstk.log(f"trained on {int((train.presence == 1).sum())} cells of "
             f"{len(train[train.presence == 1].groupby(['tile', 'poly_id']))} landslides outside the mapped area")

    ll = transform_bounds(prof["crs"], "EPSG:4326", *box)
    m = tf.MARGIN_DEG
    z, tr, f = tf.layers(ll[0] - m, ll[1] - m, ll[2] + m, ll[3] + m)
    x = T.c + (np.arange(w) + 0.5) * cs
    y = T.f - (np.arange(h) + 0.5) * cs
    c, r = ((x - tr.c) / tf.CELL).astype(int), ((tr.f - y) / tf.CELL).astype(int)
    ok = ~np.isnan(dem)
    si = np.full(dem.shape, np.nan, np.float32)
    rr, cc = np.nonzero(ok)
    for i in range(0, rr.size, 2_000_000):
        q = slice(i, i + 2_000_000)
        X = pd.DataFrame({k: f[k][r[rr[q]], c[cc[q]]] for k in tf.NAMES})
        si[rr[q], cc[q]] = model.predict_proba(X)[:, 1]

    # class limits over the land that is shown (inside the national boundary)
    import geopandas as gpd
    from rasterio.features import geometry_mask
    adm0 = gpd.read_file(lstk.cpath(cfg, cfg["boundaries"]["adm0"])).to_crs(prof["crs"])
    inside = ok & geometry_mask(list(adm0.geometry), out_shape=dem.shape, transform=T, invert=True)
    shares = P["class_shares_5_to_2"]["value"]
    lim = [float(v) for v in np.quantile(si[inside], 1 - np.cumsum(shares))][::-1]      # limits of classes 2, 3, 4, 5
    cls = np.where(ok, np.digitize(np.nan_to_num(si, nan=-1.0), lim) + 1, 0).astype(np.uint8)
    counts = {str(k): int(((cls == k) & inside).sum()) for k in range(1, 6)}
    lstk.log(f"class cells inside the country: {counts}")

    # test on the landslides of the mapped area, none of which was used above
    here = d[d.x.between(box[0], box[2]) & d.y.between(box[1], box[3])]
    col, row = ((here.x - T.c) // cs).astype(int).values, ((T.f - here.y) // cs).astype(int).values
    keep = inside[row, col]
    here, row, col = here[keep], row[keep], col[keep]
    pub = work / "published_si.tif"
    other = None
    if pub.exists():
        other = np.nan_to_num(lstk.read_grid(str(pub))[0], nan=0.0)[row, col]
    chk = held_out_test(here, si[row, col], other)
    pos = here.presence.values == 1
    ew = equal_weights(here)
    chk["class_share_of_landslides"] = {str(k): round(float(ew[pos][cls[row, col][pos] == k].sum() / ew[pos].sum()), 3) for k in range(1, 6)}
    lstk.log(f"test: {chk}")
    (work / "terrain_check.json").write_text(json.dumps(chk, indent=2), encoding="utf-8")

    lstk.write_grid(str(work / "class.tif"), cls, prof, "uint8", 0)
    lstk.write_grid(str(work / "si.tif"), si, prof, "float32", -9999.0)
    (work / "susceptibility_meta.json").write_text(json.dumps({
        "author": "Oliver Fletcher-Burgess", "config": cfg.get("name"), "synthetic": False, "model": "terrain-1.0",
        "training_landslides": int(train[train.presence == 1].groupby(["tile", "poly_id"]).ngroups),
        "measures": tf.NAMES, "class_shares_5_to_2": shares, "class_limits": [round(v, 4) for v in lim],
        "cell_size_m": cs, "crs": str(prof["crs"]), "class_cell_counts": counts}, indent=2), encoding="utf-8")
    import yaml
    yp = Path(a.config)
    cy = yaml.safe_load(yp.read_text(encoding="utf-8"))
    cy["exposed_min_class"] = P["exposed_min_class"]["value"]        # read by 03_exposure.py and 05_build_web_data.py
    yp.write_text(yaml.safe_dump(cy, sort_keys=False), encoding="utf-8")


if __name__ == "__main__":
    main()
