"""
05_build_web_data.py
Package pipeline outputs for the website: raster overlays, GeoJSON layers, summaries
and a manifest that the front end reads.

Author: Oliver Fletcher-Burgess

Raster delivery, two options:
  image (default)   One PNG per layer, warped to Web Mercator, drawn with a Mapbox GL JS
                    `image` source. Suits one district. No tile server, no R2.
  --pmtiles         Raster PMTiles archive of 256 px PNG tiles. Suits the national layer.
                    Mapbox GL JS reads the archive by HTTP range requests (vector since
                    v3.21.0, raster since v3.23.0) or through the Worker in /worker.

Vector delivery: GeoJSON. For national road layers convert to vector PMTiles, see
docs/DEPLOY.md section 9.

Usage:  python 05_build_web_data.py --config config/sample.yaml [--pmtiles] [--max-px 4096]
"""
import argparse
import datetime as dt
import io
import json
import math
import shutil
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.warp import calculate_default_transform, reproject, transform_bounds

import lstk

# Ordinal ramp for classes 1-5 (ColorBrewer YlOrRd); class 1 is drawn transparent so the basemap stays readable.
CLASS_COLORS = ["#ffffb2", "#fecc5c", "#fd8d3c", "#f03b20", "#bd0026"]
RUNOUT_COLORS = {1: "#b3a2d8", 2: "#6a3d9a"}       # extreme reach or smaller channel, main zone
AVALANCHE_COLORS = {1: "#9ecae1", 2: "#08519c"}    # smaller path, main path
DEPOSIT_COLORS = {1: "#74f1e8", 2: "#00b8a9"}      # satellite deposits in 1-2 years, in 3 or more years


def hex_rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def to_mercator(path, max_px):
    """Warp a uint8 class raster to EPSG:3857 with nearest-neighbour resampling."""
    with rasterio.open(path) as src:
        T, w, h = calculate_default_transform(src.crs, "EPSG:3857", src.width, src.height, *src.bounds)
        scale = max(w, h) / max_px
        if scale > 1:
            lstk.log(f"WARNING {Path(path).name}: {w} x {h} px exceeds --max-px; downsampling. Use --pmtiles for large areas.")
            T = T * T.scale(scale, scale)
            w, h = int(math.ceil(w / scale)), int(math.ceil(h / scale))
        out = np.zeros((h, w), np.uint8)
        reproject(rasterio.band(src, 1), out, dst_transform=T, dst_crs="EPSG:3857",
                  resampling=Resampling.nearest if scale <= 1 else Resampling.max, src_nodata=0, dst_nodata=0)
    bounds = rasterio.transform.array_bounds(h, w, T)
    return out, T, bounds


def palette_png(arr, colors, transparent=(0,)):
    """uint8 codes -> paletted PNG bytes with per-code alpha."""
    img = Image.fromarray(arr, mode="P")
    pal = [0] * 768
    alpha = [0] * 256
    for code, (hexc, a) in colors.items():
        pal[code * 3:code * 3 + 3] = hex_rgb(hexc)
        alpha[code] = a
    for t in transparent:
        alpha[t] = 0
    img.putpalette(pal)
    buf = io.BytesIO()
    img.save(buf, format="PNG", transparency=bytes(alpha), optimize=True)
    return buf.getvalue()


def write_pmtiles(arr, T, colors, out_path, minzoom, maxzoom, name):
    """Cut a Web Mercator array into 256 px PNG tiles and write a PMTiles v3 archive."""
    import mercantile
    from pmtiles.tile import Compression, TileType, zxy_to_tileid
    from pmtiles.writer import write as pm_write
    h, w = arr.shape
    left, bottom, right, top = rasterio.transform.array_bounds(h, w, T)
    wgs = transform_bounds("EPSG:3857", "EPSG:4326", left, bottom, right, top)
    n = 0
    with pm_write(str(out_path)) as writer:
        tiles = []
        for z in range(minzoom, maxzoom + 1):
            tiles += [(zxy_to_tileid(t.z, t.x, t.y), t) for t in mercantile.tiles(*wgs, zooms=z)]
        for tid, t in sorted(tiles, key=lambda p: p[0]):          # PMTiles wants ascending tile ids
            b = mercantile.xy_bounds(t)
            dst = np.zeros((256, 256), np.uint8)
            dT = rasterio.transform.from_bounds(b.left, b.bottom, b.right, b.top, 256, 256)
            reproject(arr, dst, src_transform=T, src_crs="EPSG:3857", dst_transform=dT, dst_crs="EPSG:3857",
                      resampling=Resampling.nearest if t.z == maxzoom else Resampling.max, src_nodata=0, dst_nodata=0)
            if dst.max() == 0:
                continue
            writer.write_tile(tid, palette_png(dst, colors))
            n += 1
        writer.finalize(
            {"tile_type": TileType.PNG, "tile_compression": Compression.NONE,
             "min_zoom": minzoom, "max_zoom": maxzoom,
             "min_lon_e7": int(wgs[0] * 1e7), "min_lat_e7": int(wgs[1] * 1e7),
             "max_lon_e7": int(wgs[2] * 1e7), "max_lat_e7": int(wgs[3] * 1e7),
             "center_zoom": min(maxzoom, minzoom + 3),
             "center_lon_e7": int((wgs[0] + wgs[2]) / 2 * 1e7), "center_lat_e7": int((wgs[1] + wgs[3]) / 2 * 1e7)},
            {"name": name, "attribution": "See Methodology and Data Sources page", "author": "Oliver Fletcher-Burgess"})
    lstk.log(f"{out_path.name}: {n} tiles, zoom {minzoom}-{maxzoom}, {out_path.stat().st_size / 1e6:.2f} MB")
    return list(wgs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--pmtiles", action="store_true", help="also write raster PMTiles archives")
    ap.add_argument("--max-px", type=int, default=4096, help="largest side of an image overlay")
    ap.add_argument("--minzoom", type=int, default=5)
    ap.add_argument("--maxzoom", type=int, default=None)
    ap.add_argument("--slim-roads", action="store_true",
                    help="web road layer keeps primary/secondary/tertiary roads and all lines in class 4 or 5, a runout zone or a main avalanche path, simplified")
    ap.add_argument("--slim-tolerance-m", type=float, default=15.0)
    args = ap.parse_args()
    cfg = lstk.load_config(args.config)
    P = lstk.load_params()
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    out = Path(lstk.cpath(cfg, cfg["web_data_dir"]))
    out.mkdir(parents=True, exist_ok=True)

    sus_colors = {c: (CLASS_COLORS[c - 1], 0 if c == 1 else 255) for c in range(1, 6)}
    ava_site = (meta_path := work / "susceptibility_meta.json").exists() and json.loads(meta_path.read_text(encoding="utf-8")).get("hazard") == "snow_avalanche"
    flow_colors = AVALANCHE_COLORS if ava_site else RUNOUT_COLORS      # on the avalanche map the paths are the runout layer
    run_colors = {c: (flow_colors[c], 255) for c in (1, 2)}
    layers = []
    todo = [("susceptibility", "class.tif", sus_colors, "landslide"), ("runout", "runout.tif", run_colors, "debris_flow;mudflow")]
    for lid, fname, colors, hz in (("published", "published_class.tif", sus_colors, "landslide"),
                                   ("avalanche", "avalanche.tif", {c: (AVALANCHE_COLORS[c], 255) for c in (1, 2)}, "avalanche"),
                                   ("deposits", "deposits.tif", {c: (DEPOSIT_COLORS[c], 255) for c in (1, 2)}, "avalanche")):
        if (work / fname).exists():                          # extra layers, only where the pipeline wrote them
            todo.append((lid, fname, colors, hz))
    for lid, fname, colors, hz in todo:
        arr, T, b = to_mercator(work / fname, args.max_px)
        (out / f"{lid}.png").write_bytes(palette_png(arr, colors))
        w, s, e, n = transform_bounds("EPSG:3857", "EPSG:4326", *b)
        layer = {"id": lid, "hazard_type": hz, "image": {"url": f"{lid}.png",
                 "coordinates": [[w, n], [e, n], [e, s], [w, s]]}}
        if args.pmtiles:
            with rasterio.open(work / fname) as src:
                lat = transform_bounds(src.crs, "EPSG:4326", *src.bounds)[1]
                cs = abs(src.transform.a)
                full, fT, _ = to_mercator(work / fname, 10 ** 9)
            mz = args.maxzoom or min(13, max(args.minzoom, math.ceil(math.log2(156543.03 * math.cos(math.radians(lat)) / cs))))
            write_pmtiles(full, fT, colors, out / f"{lid}.pmtiles", args.minzoom, mz, lid)
            layer["pmtiles"] = {"url": f"{lid}.pmtiles", "minzoom": args.minzoom, "maxzoom": mz, "tile_format": "png"}
        layers.append(layer)
        lstk.log(f"{lid}.png: {arr.shape[1]} x {arr.shape[0]} px")

    # ---- vectors
    vectors = {}
    for src_name, dst_name, key in (("assets_points.geojson", "facilities.geojson", "facilities"),
                                    ("assets_lines.geojson", "roads.geojson", "roads")):
        if not (work / src_name).exists():
            continue
        if key == "roads" and args.slim_roads:
            # National layer: keep classified roads and every exposed line, simplify, round coordinates.
            from shapely.geometry import shape, mapping
            fc = json.loads((work / src_name).read_text(encoding="utf-8"))
            keep = [f for f in fc["features"]
                    if not (f["properties"].get("asset_type") == "road" and f["properties"].get("road_group") == "other"
                            and not f["properties"].get("exposed") and f["properties"].get("max_class", 0) < 4
                            and not f["properties"].get("in_runout_mudflow") and not f["properties"].get("in_avalanche"))]
            geoms = gpd.GeoSeries([shape(f["geometry"]) for f in keep], crs=4326).to_crs(3857).simplify(args.slim_tolerance_m).to_crs(4326)
            kept = []
            for f, g in zip(keep, geoms):
                f["geometry"] = json.loads(json.dumps(mapping(g)), parse_float=lambda v: round(float(v), 5))
                kept.append(f)
            lstk.log(f"slim roads: kept {len(kept)} of {len(fc['features'])} lines (district summaries still count all roads)")
            (out / dst_name).write_text(json.dumps({"type": "FeatureCollection", "features": kept}, separators=(",", ":")), encoding="utf-8")
        else:
            shutil.copyfile(work / src_name, out / dst_name)
        vectors[key] = dst_name
        mb = (out / dst_name).stat().st_size / 2 ** 20
        if mb > 25:
            lstk.log(f"WARNING {dst_name} is {mb:.1f} MiB: above the 25 MiB Cloudflare Pages file limit. Use --slim-roads or host it in R2.")
    summary = json.loads((work / "summary.json").read_text(encoding="utf-8"))
    (out / "summary.json").write_text(json.dumps(summary), encoding="utf-8")

    b = cfg["boundaries"]
    nf, idf = b["name_field"], b["id_field"]
    covered = {u["id"] for u in summary["adm2"]}
    adm2 = gpd.read_file(lstk.cpath(cfg, b["adm2"]))
    a2 = adm2[adm2[idf].astype(str).isin(covered)][[idf, nf, "geometry"]].rename(columns={idf: "id", nf: "name"})
    a2["geometry"] = a2.to_crs(3857).simplify(60).to_crs(4326)
    a2.to_file(out / "adm2.geojson", driver="GeoJSON", COORDINATE_PRECISION=5)
    adm1 = gpd.read_file(lstk.cpath(cfg, b["adm1"]))[[nf, "geometry"]].rename(columns={nf: "name"})
    adm1["geometry"] = adm1.to_crs(3857).simplify(250).to_crs(4326)
    adm1.to_file(out / "adm1.geojson", driver="GeoJSON", COORDINATE_PRECISION=4)
    vectors.update(adm2="adm2.geojson", adm1="adm1.geojson")

    inv = lstk.cpath(cfg, cfg["inputs"].get("inventory"))
    if inv and inv.lower().endswith((".geojson", ".json", ".gpkg", ".shp")):
        g = gpd.read_file(inv).to_crs(4326)
        g[["geometry"]].to_file(out / "inventory.geojson", driver="GeoJSON", COORDINATE_PRECISION=5)
        vectors["inventory"] = "inventory.geojson"

    def meta(name):
        p = work / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    with rasterio.open(work / "class.tif") as src:
        w, s, e, n = transform_bounds(src.crs, "EPSG:4326", *src.bounds)
    manifest = {
        "schema": 1, "author": "Oliver Fletcher-Burgess",
        "name": cfg.get("name"), "synthetic": bool(cfg.get("synthetic", False)),
        "generated": dt.date.today().isoformat(),
        "pilot_adm2": cfg.get("pilot_adm2"),
        "bounds": [round(v, 5) for v in (w, s, e, n)],
        "hazard_types": {"landslide": {"enabled": True}, "debris_flow": {"enabled": True},
                         "mudflow": {"enabled": True},
                         "lahar": {"enabled": False, "reason": "No Holocene volcano is listed for Tajikistan by the Smithsonian Global Volcanism Program."}},
        "class_colors": CLASS_COLORS, "runout_colors": {"mudflow": flow_colors[1], "debris_flow": flow_colors[2]},
        "avalanche_colors": {"minor": AVALANCHE_COLORS[1], "main": AVALANCHE_COLORS[2]},
        "deposit_colors": {"some": DEPOSIT_COLORS[1], "often": DEPOSIT_COLORS[2]},
        "layers": layers, "vectors": vectors, "summary": "summary.json",
        "exposed_min_class": cfg.get("exposed_min_class") or P["exposure"]["exposed_min_class"]["value"],
        "exposed_min_runout": cfg.get("exposed_min_runout") or P["exposure"]["exposed_min_runout"]["value"],
        "meta": {"susceptibility": meta("susceptibility_meta.json"), "runout": meta("runout_meta.json"),
                 "validation": meta("validation.json"),
                 "published": meta("published_meta.json"), "avalanche": meta("avalanche_meta.json"), "terrain_check": meta("terrain_check.json")},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    total = sum(f.stat().st_size for f in out.iterdir())
    lstk.log(f"web data written to {out} ({total / 1e6:.2f} MB in {len(list(out.iterdir()))} files)")


if __name__ == "__main__":
    main()
