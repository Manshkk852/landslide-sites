"""
01_published_map.py
Landslide classes from the published Central Asia susceptibility map, in place of 01_susceptibility.py.

Author: Oliver Fletcher-Burgess

Map: Rosi et al. (2023), Comprehensive landslide susceptibility map of Central Asia, NHESS 23:2229-2250,
https://doi.org/10.5194/nhess-23-2229-2023. Data: World Bank Data Catalog 0064175, CC BY 4.0.
The raster holds the output of a random forest between 0 and 1. The class limits are the authors' (Table 3, p. 2241);
their two lowest classes, null and very low, share class 1 here because the site draws five classes.
Values are copied to the 30 m grid of the elevation model without interpolation, so the published cells stay visible.

Reason for the change: the site's own weighted index separated mapped landslides from other terrain no better than
chance on the pilot tile (AUC 0.45). See calibration/S0-REPORT.md and S2-REPORT.md.

Writes class.tif, si.tif and susceptibility_meta.json, the same files as 01_susceptibility.py.

Usage:  python 01_published_map.py --config work-pilot/pilot.yaml --raw work-pilot/raw --sources work-pilot/sources.json
"""
import argparse
import json
from pathlib import Path

import numpy as np

import lstk


def classify(p, limits):
    """Probability 0-1 -> class 1-5; a value on a limit goes to the higher class; NaN -> 0."""
    c = np.digitize(np.nan_to_num(p, nan=-1.0), limits) + 1
    return np.where(np.isfinite(p), c, 0).astype(np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--sources", required=True)
    a = ap.parse_args()
    from rasterio.warp import transform_bounds
    from shapely.geometry import box
    from calib_s0 import sfrarr_map

    cfg = lstk.load_config(a.config)
    P = lstk.load_params()["published_map"]
    limits = P["class_limits"]["value"]
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    work.mkdir(parents=True, exist_ok=True)
    dem, prof = lstk.read_grid(lstk.cpath(cfg, cfg["inputs"]["dem"]))
    h, w = dem.shape
    T = prof["transform"]
    ll = transform_bounds(prof["crs"], "EPSG:4326", T.c, T.f + h * T.e, T.c + w * T.a, T.f)
    p, name = sfrarr_map(Path(a.raw), prof, box(*ll))
    if p is None:
        raise SystemExit(f"published map not available: {name}")
    p = np.where(np.isnan(dem) | (p < 0) | (p > 1), np.nan, p).astype(np.float32)
    share = float(np.isfinite(p).sum() / np.isfinite(dem).sum())
    lstk.log(f"published map covers {100 * share:.1f} % of the elevation grid")
    if share < 0.95:
        raise SystemExit("published map leaves more than 5 % of the grid empty")
    cls = classify(p, limits)
    counts = {str(c): int((cls == c).sum()) for c in range(1, 6)}
    lstk.log(f"class cells: {counts}")
    lstk.write_grid(str(work / "class.tif"), cls, prof, "uint8", 0)
    lstk.write_grid(str(work / "si.tif"), p, prof, "float32", -9999.0)
    (work / "susceptibility_meta.json").write_text(json.dumps({
        "author": "Oliver Fletcher-Burgess", "config": cfg.get("name"), "synthetic": False,
        "published_map": "Rosi et al. 2023, doi.org/10.5194/nhess-23-2229-2023", "raster": Path(name).name,
        "class_limits": limits, "cell_size_m": lstk.cell_size(prof), "crs": str(prof["crs"]),
        "covered_share": round(share, 4), "class_cell_counts": counts}, indent=2), encoding="utf-8")
    import yaml
    y = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
    y["exposed_min_class"] = P["exposed_min_class"]["value"]          # read by 03_exposure.py and 05_build_web_data.py
    Path(a.config).write_text(yaml.safe_dump(y, sort_keys=False), encoding="utf-8")
    sp = Path(a.sources)
    src = {"susceptibility_map": {
        "ok": True, "name": "Central Asia landslide susceptibility map (Rosi et al. 2023; World Bank 0064175)", "licence": "CC BY 4.0",
        "url": "https://datacatalog.worldbank.org/search/dataset/0064175"}}
    src.update(json.loads(sp.read_text(encoding="utf-8")))
    sp.write_text(json.dumps(src, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
