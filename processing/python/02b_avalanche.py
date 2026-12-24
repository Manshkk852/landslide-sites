"""
02b_avalanche.py
Avalanche paths on the landslide map, with the satellite check.

Author: Oliver Fletcher-Burgess

Codes in avalanche.tif: 2 main path (at least 0.05 km2 of release terrain drains through the cell), 1 smaller path.
The settings were chosen on satellite deposits around Varzob (avalanche_model.py) and are used here unchanged, so the
deposits around Khorog test them. The deposits come from satellite_deposits.py.

  paths_check()   used by both maps: how well the paths agree with the deposits

Usage:  python 02b_avalanche.py --config work-pilot/pilot.yaml --deposits ../../calibration/deposits/khorog.tif
"""
import argparse
import json
from pathlib import Path

import numpy as np

import hazard_paths as hp
import lstk


RELEASE_STEPS_KM2 = (0.003, 0.01, 0.03, 0.1, 0.3)


def deposits_on_grid(path, prof, shape):
    """Bands of the deposit file on the map grid: years with a deposit, years in which one could have been seen."""
    import rasterio
    from rasterio.warp import Resampling, reproject
    out = []
    with rasterio.open(path) as src:
        for b in (1, 2):
            a = np.zeros(shape, np.uint8)
            reproject(rasterio.band(src, b), a, dst_transform=prof["transform"], dst_crs=prof["crs"],
                      resampling=Resampling.nearest)
            out.append(a)
    return out


def paths_check(m, code, dem, slope, landcover, years, seen, seed=1, n_boot=60):
    """Compares cells with a deposit in at least 3 years with cells that never had one, on ground gentler than 35 degrees
    where a deposit could have been seen in at least 6 years. The second AUC compares cells of the same 100 m height band,
    because snow lasts longer higher up. Intervals resample blocks of 5 km."""
    from sklearn.metrics import roc_auc_score
    dom = (seen >= 6) & ~np.isin(landcover, [70, 80]) & ~np.isnan(dem) & (slope < 35)
    pos, neg = np.flatnonzero((dom & (years >= 3)).ravel()), np.flatnonzero((dom & (years == 0)).ravel())
    if pos.size < 200:
        return None
    rng = np.random.default_rng(seed)
    pos = rng.choice(pos, min(40000, pos.size), replace=False)
    neg = rng.choice(neg, min(120000, neg.size), replace=False)
    ix = np.r_[pos, neg]
    y = np.r_[np.ones(pos.size), np.zeros(neg.size)]
    s, band = m.ravel()[ix], (np.nan_to_num(dem).ravel()[ix] // 100).astype(int)
    k = int(5000 / 30)
    blk = (ix // dem.shape[1] // k) * 1000 + (ix % dem.shape[1]) // k
    groups = [np.flatnonzero(blk == b) for b in np.unique(blk)]

    def same_height(q):
        t = n = 0.0
        for e in np.unique(band[q][y[q] == 1]):
            j = q[band[q] == e]
            p = y[j].sum()
            if p >= 20 and j.size - p >= 20:
                t += p * roc_auc_score(y[j], s[j])
                n += p
        return t / n if n else np.nan
    allx = np.arange(ix.size)
    boot = []
    for _ in range(n_boot):
        q = np.concatenate([groups[g] for g in rng.integers(0, len(groups), len(groups))])
        boot.append((roc_auc_score(y[q], s[q]), same_height(q)))
    lo, hi = np.nanquantile(np.array(boot), [0.025, 0.975], axis=0)
    c = code.ravel()
    cell = 0.0009
    step = np.digitize(m[dom], RELEASE_STEPS_KM2)                  # how often deposits lie below more and more release area
    n = np.bincount(step, minlength=len(RELEASE_STEPS_KM2) + 1)
    often = np.bincount(step, weights=years[dom] >= 3, minlength=n.size) / np.maximum(n, 1)
    return {"auc": round(float(roc_auc_score(y, s)), 3), "auc_ci95": [round(float(lo[0]), 3), round(float(hi[0]), 3)],
            "auc_same_height": round(float(same_height(allx)), 3), "auc_same_height_ci95": [round(float(lo[1]), 3), round(float(hi[1]), 3)],
            "deposits_in_main_paths": round(float((c[pos] == 2).mean()), 3), "deposits_in_any_path": round(float((c[pos] >= 1).mean()), 3),
            "other_land_in_main_paths": round(float((c[neg] == 2).mean()), 3), "other_land_in_any_path": round(float((c[neg] >= 1).mean()), 3),
            "release_steps_km2": list(RELEASE_STEPS_KM2), "share_with_deposits": [round(float(v), 4) for v in often],
            "deposit_km2": round(float((dom & (years >= 3)).sum() * cell), 1), "compared_km2": round(float(dom.sum() * cell), 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--deposits", required=True)
    a = ap.parse_args()
    cfg = lstk.load_config(a.config)
    P = lstk.load_params()
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    dem, prof = lstk.read_grid(lstk.cpath(cfg, cfg["inputs"]["dem"]))
    cs = lstk.cell_size(prof)
    lc = np.nan_to_num(lstk.read_on_grid(lstk.cpath(cfg, cfg["inputs"]["landcover"]), prof, "nearest"), nan=0).astype(np.int16)
    slope, _, _ = lstk.derivatives(np.where(np.isnan(dem), np.nanmean(dem), dem), cs, 1)
    code, rel, m, _ = hp.avalanche_paths(dem, slope, lc, cs, P["avalanche_paths"], P["runout"]["fill_epsilon_m"]["value"])
    years, seen = deposits_on_grid(a.deposits, prof, dem.shape)
    chk = paths_check(m, code, dem, slope, lc, years, seen)
    dep = np.where(years >= 3, 2, np.where(years >= 1, 1, 0)).astype(np.uint8)
    lstk.write_grid(str(work / "avalanche.tif"), code, prof, "uint8", 0)
    lstk.write_grid(str(work / "deposits.tif"), dep, prof, "uint8", 0)
    km2 = {"main": round(float((code == 2).sum() * cs * cs / 1e6), 1), "any": round(float((code >= 1).sum() * cs * cs / 1e6), 1)}
    lstk.log(f"avalanche paths km2 {km2}; satellite check {chk}")
    (work / "avalanche_meta.json").write_text(json.dumps({
        "author": "Oliver Fletcher-Burgess", "model": "avalanche-1.0", "area_km2": km2, "release_share": round(float(rel.mean()), 3),
        "satellite_check": chk, "satellite_years": "2017-2026"}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
