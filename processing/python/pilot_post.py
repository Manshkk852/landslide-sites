"""
pilot_post.py
Two small steps around the standard pipeline for the pilot tile.

Author: Oliver Fletcher-Burgess

  mask    after 02_runout.py: set class and runout to 0 outside Tajikistan. The DEM keeps a
          2 km strip beyond the border so that valley floors on the Panj route correctly;
          results are shown only inside the national boundary.
  finish  after 05_build_web_data.py: write a shaded-relief image of the real DEM, add it and
          the data-source record to manifest.json, and copy the web data into the site.

Usage:  python pilot_post.py mask   --config PILOT.yaml
        python pilot_post.py finish --config PILOT.yaml --sources sources.json --site ../../deploy/tjk/data
"""
import argparse
import json
import shutil
from pathlib import Path

import numpy as np

import lstk


def mask(cfg):
    import geopandas as gpd
    import rasterio
    from rasterio.features import geometry_mask
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    adm0 = gpd.read_file(cfg["boundaries"]["adm0"])
    for name in ("class.tif", "runout.tif", "published_class.tif", "avalanche.tif", "deposits.tif"):
        p = work / name
        if not p.exists():
            continue
        with rasterio.open(p) as src:
            a = src.read(1)
            prof = src.profile.copy()
            outside = geometry_mask(list(adm0.to_crs(src.crs).geometry), out_shape=a.shape, transform=src.transform)
        before = int((a > 0).sum())
        a[outside] = 0
        with rasterio.open(p, "w", **prof) as dst:
            dst.write(a, 1)
        lstk.log(f"{name}: {before - int((a > 0).sum())} cells outside Tajikistan set to 0")


def hillshade(z, cs, az=315.0, alt=45.0):
    gy, gx = np.gradient(z, cs)
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, gy)
    a, b = np.radians(az), np.radians(alt)
    hs = np.sin(b) * np.cos(slope) + np.cos(b) * np.sin(slope) * np.cos(a - aspect)
    return np.clip(hs, 0, 1)


def finish(cfg, sources, site):
    import rasterio
    from PIL import Image
    from rasterio.enums import Resampling
    from rasterio.warp import calculate_default_transform, reproject, transform_bounds
    web = Path(lstk.cpath(cfg, cfg["web_data_dir"]))
    with rasterio.open(lstk.cpath(cfg, cfg["inputs"]["dem"])) as src:
        z = src.read(1).astype(np.float32)
        z[z == src.nodata] = np.nan
        cs = abs(src.transform.a)
        hs = hillshade(np.where(np.isnan(z), np.nanmean(z), z), cs)
        hs[np.isnan(z)] = np.nan
        T3, w3, h3 = calculate_default_transform(src.crs, "EPSG:3857", src.width, src.height, *src.bounds)
        scale = max(1.0, max(w3, h3) / 2400)          # keep the image near 2400 px on the long side
        w3, h3 = int(w3 / scale), int(h3 / scale)
        T3 = T3 * T3.scale(scale, scale)
        out = np.full((h3, w3), np.nan, np.float32)
        reproject(hs, out, src_transform=src.transform, src_crs=src.crs, dst_transform=T3, dst_crs="EPSG:3857",
                  src_nodata=np.nan, dst_nodata=np.nan, resampling=Resampling.bilinear)
    img = np.where(np.isnan(out), 235, 60 + 185 * np.nan_to_num(out)).astype(np.uint8)
    Image.fromarray(img, "L").convert("RGB").save(web / "relief.jpg", quality=82)
    b = (T3.c, T3.f + T3.e * h3, T3.c + T3.a * w3, T3.f)
    w, s, e, n = transform_bounds("EPSG:3857", "EPSG:4326", *b)
    m = json.loads((web / "manifest.json").read_text(encoding="utf-8"))
    m["relief"] = {"url": "relief.jpg", "coordinates": [[w, n], [e, n], [e, s], [w, s]],
                   "note": "Shaded relief of Copernicus DEM GLO-30, shown in place of a basemap"}
    m["sources"] = json.loads(Path(sources).read_text(encoding="utf-8"))
    (web / "manifest.json").write_text(json.dumps(m, indent=1), encoding="utf-8")

    site = Path(site)
    keep = {f: (site / f).read_bytes() for f in ("places.geojson", "names.json") if (site / f).exists()}   # written by places.py
    if site.exists():
        shutil.rmtree(site)
    shutil.copytree(web, site)
    for f, data in keep.items():
        (site / f).write_bytes(data)
    sizes = {f.name: round(f.stat().st_size / 2 ** 20, 2) for f in site.iterdir()}
    lstk.log(f"site data files (MiB): {sizes}")
    big = [k for k, v in sizes.items() if v > 24]
    if big:
        raise SystemExit(f"files above the Cloudflare 25 MiB limit: {big}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["mask", "finish"])
    ap.add_argument("--config", required=True)
    ap.add_argument("--sources")
    ap.add_argument("--site")
    a = ap.parse_args()
    cfg = lstk.load_config(a.config)
    if a.step == "mask":
        mask(cfg)
    else:
        finish(cfg, a.sources, a.site)


if __name__ == "__main__":
    main()
