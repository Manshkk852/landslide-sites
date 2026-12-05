"""
00_make_synthetic_sample.py
Generate a SYNTHETIC input dataset so the pipeline and the website can be tested
before real data are downloaded.

Author: Oliver Fletcher-Burgess

IMPORTANT: terrain, land cover, rainfall, seismic values, roads, facilities, buildings,
population and the landslide inventory written by this script are computer-generated
placeholders. They do not describe real conditions anywhere. Only the administrative
boundaries (geoBoundaries, ODbL) are real. The window sits in Shughnon District (GBAO),
the pilot district, so that the district summary panel has a real unit to report on.

Usage:  python 00_make_synthetic_sample.py --out ../../sample-data/inputs [--seed 7]
"""
import argparse
import json
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.transform import from_origin

import lstk

CRS = "EPSG:32642"
N = 640            # cells per side
CS = 30.0          # metres
CENTER_LONLAT = (71.85, 37.62)   # approximate window centre in Shughnon District


def fractal(n, beta, rng):
    """Spectral synthesis of a random surface with power spectrum ~ f^-beta."""
    fx = np.fft.fftfreq(n)[:, None]
    fy = np.fft.fftfreq(n)[None, :]
    f = np.sqrt(fx ** 2 + fy ** 2)
    f[0, 0] = 1.0
    amp = f ** (-beta / 2.0)
    amp[0, 0] = 0.0
    phase = rng.uniform(0, 2 * np.pi, (n, n))
    a = np.real(np.fft.ifft2(amp * np.exp(1j * phase)))
    return (a - a.mean()) / a.std()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(args.seed)

    to_utm = Transformer.from_crs("EPSG:4326", CRS, always_xy=True)
    to_ll = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)
    cx, cy = to_utm.transform(*CENTER_LONLAT)
    half = N * CS / 2
    x0, y0 = round(cx - half, -1), round(cy + half, -1)      # upper-left corner
    transform = from_origin(x0, y0, CS, CS)
    prof = dict(crs=CRS, transform=transform, width=N, height=N)

    # ---- terrain: a west-draining main valley, side valleys every ~4 km, fractal relief
    jj, ii = np.meshgrid(np.arange(N), np.arange(N))
    X = jj * CS                       # metres east of the west edge
    Y = (N / 2 - ii) * CS             # metres north of the window centre line
    axis = 900 * np.sin(X / 5200.0)   # meandering valley axis
    d = np.abs(Y - axis)
    side = 1 - 0.38 * np.cos(2 * np.pi * (X + 0.25 * Y) / 4000.0) ** 2
    dem = 2300 + 250 * X / (N * CS) + 1900 * (d / 9600.0) ** 1.1 * side
    dem += 140 * fractal(N, 3.2, rng) * np.clip(d / 1500.0, 0.05, 1.0)
    dem = dem.astype(np.float32)
    lstk.write_grid(str(out / "dem.tif"), dem, prof, "float32", -9999.0)

    # ---- conditioning factors
    lc = np.full((N, N), 30, np.uint8)
    lc[dem > 3400] = 60
    lc[dem > 4100] = 70
    lc[(dem <= 3400) & (fractal(N, 3.0, rng) > 0.6)] = 20
    lc[(d < 600) & (dem < 2700)] = 40
    lc[(d < 250) & (fractal(N, 3.0, rng) > 0.9)] = 50
    lc[d < 45] = 80
    lstk.write_grid(str(out / "landcover.tif"), lc, prof, "uint8", 0)

    soil_field = fractal(N, 3.2, rng)
    soil = np.select([soil_field < -0.6, soil_field < 0.2, soil_field < 0.9], [9, 7, 8], 5).astype(np.uint8)
    lstk.write_grid(str(out / "soil.tif"), soil, prof, "uint8", 0)

    pmean = (250 + 0.15 * (dem - 2300) + 15 * fractal(N, 3.5, rng)).astype(np.float32)
    p99 = (12 + 0.006 * (dem - 2300) + 1.5 * fractal(N, 3.5, rng)).astype(np.float32)
    pga = (0.30 + 0.10 * X / (N * CS)).astype(np.float32)
    lstk.write_grid(str(out / "precip_mean.tif"), pmean, prof, "float32", -9999.0)
    lstk.write_grid(str(out / "precip_p99.tif"), p99, prof, "float32", -9999.0)
    lstk.write_grid(str(out / "pga.tif"), pga, prof, "float32", -9999.0)

    def ll(x, y):
        lon, lat = to_ll.transform(x, y)
        return [round(float(lon), 6), round(float(lat), 6)]

    def fc(features):
        return {"type": "FeatureCollection", "synthetic": True, "features": features}

    def dump(name, obj):
        (out / name).write_text(json.dumps(obj), encoding="utf-8")

    # fault trace crossing the window (synthetic)
    fx = np.linspace(x0 + 500, x0 + N * CS - 500, 20)
    fy = y0 - N * CS / 2 + 4200 + 0.15 * (fx - x0)
    dump("faults.geojson", fc([{"type": "Feature", "properties": {"name": "Synthetic fault"},
                                "geometry": {"type": "LineString", "coordinates": [ll(a, b) for a, b in zip(fx, fy)]}}]))

    # ---- settlements on tributary fans at the edge of the valley floor (as many real villages are)
    _, _, _, area = lstk.hydrology(dem, CS, 0.001)
    cand = np.flatnonzero(((d > 300) & (d < 420) & (area > 0.8)).ravel())
    cand = cand[np.argsort(-area.ravel()[cand])]
    villages = []
    for flat in cand:
        r, c = divmod(int(flat), N)
        vx, vy = x0 + (c + 0.5) * CS, y0 - (r + 0.5) * CS
        if 1500 < vx - x0 < N * CS - 1500 and all(abs(vx - a) > 2600 for a, _ in villages):
            villages.append((vx, vy))
        if len(villages) == 5:
            break
    villages.sort()
    assert len(villages) == 5, "synthetic terrain produced fewer than 5 fan sites; change --seed"
    names = ["Sample village A", "Sample village B", "Sample village C", "Sample village D", "Sample village E"]

    # population raster on a 100 m grid (people per cell)
    PN = int(N * CS / 100)
    ptr = from_origin(x0, y0, 100.0, 100.0)
    pj, pi = np.meshgrid(np.arange(PN), np.arange(PN))
    px, py = x0 + (pj + 0.5) * 100, y0 - (pi + 0.5) * 100
    pop = np.zeros((PN, PN), np.float32)
    for (vx, vy), size in zip(villages, [900, 2200, 1500, 700, 1200]):
        g = np.exp(-(((px - vx) / 450.0) ** 2 + ((py - vy) / 220.0) ** 2))
        pop += size * g / g.sum()
    with rasterio.open(out / "population.tif", "w", driver="GTiff", width=PN, height=PN, count=1,
                       dtype="float32", crs=CRS, transform=ptr, nodata=-9999.0, compress="deflate") as dst:
        dst.write(pop, 1)

    # ---- roads (Geofabrik-style attributes: fclass, bridge)
    rx = np.linspace(x0 + 200, x0 + N * CS - 200, 160)
    ry = y0 - N * CS / 2 + 900 * np.sin((rx - x0) / 5200.0) + 150
    roads = [{"type": "Feature",
              "properties": {"osm_id": "S1", "fclass": "primary", "name": "Sample valley road", "bridge": "F"},
              "geometry": {"type": "LineString", "coordinates": [ll(a, b) for a, b in zip(rx, ry)]}}]
    for k, (vx, vy) in enumerate(villages[1:4]):
        sign = 1 if vy > y0 - N * CS / 2 + 900 * np.sin((vx - x0) / 5200.0) else -1
        t = np.linspace(0, 1, 40)
        sx = vx + 600 * t + 250 * np.sin(4 * t)
        sy = vy + sign * (100 + 4200 * t)
        roads.append({"type": "Feature",
                      "properties": {"osm_id": f"S{k + 2}", "fclass": ["secondary", "tertiary", "track"][k],
                                     "name": f"Sample side-valley road {k + 1}", "bridge": "F"},
                      "geometry": {"type": "LineString", "coordinates": [ll(a, b) for a, b in zip(sx, sy)]}})
    bx = villages[2][0] + np.array([-40.0, 40.0])
    by = y0 - N * CS / 2 + 900 * np.sin((villages[2][0] - x0) / 5200.0) + np.array([70.0, -70.0])
    roads.append({"type": "Feature",
                  "properties": {"osm_id": "S9", "fclass": "tertiary", "name": "Sample river bridge", "bridge": "T"},
                  "geometry": {"type": "LineString", "coordinates": [ll(a, b) for a, b in zip(bx, by)]}})
    dump("roads.geojson", fc(roads))

    # ---- points of interest (Geofabrik-style fclass)
    pois = []
    kinds = ["school", "hospital", "school", "clinic", "school"]
    for k, ((vx, vy), nm) in enumerate(zip(villages, names)):
        pois.append({"type": "Feature", "properties": {"osm_id": f"P{k}", "fclass": kinds[k],
                                                       "name": f"{nm} {kinds[k]}"},
                     "geometry": {"type": "Point", "coordinates": ll(vx + 60, vy + 40)}})
    for k, (vx, vy) in enumerate(villages[1:4]):
        pois.append({"type": "Feature", "properties": {"osm_id": f"P{k + 10}", "fclass": "school",
                                                       "name": f"Sample upper school {k + 1}"},
                     "geometry": {"type": "Point", "coordinates": ll(vx + 380, vy + (1 if vy > y0 - N * CS / 2 + 900 * np.sin((vx - x0) / 5200.0) else -1) * 2600)}})
    dump("pois.geojson", fc(pois))

    # ---- buildings (small squares around villages)
    blds = []
    for (vx, vy), n in zip(villages, [60, 160, 110, 50, 90]):
        ox = rng.normal(0, 380, n)
        oy = rng.normal(0, 170, n)
        for a, b in zip(ox, oy):
            s = 6.0
            ring = [ll(vx + a - s, vy + b - s), ll(vx + a + s, vy + b - s), ll(vx + a + s, vy + b + s),
                    ll(vx + a - s, vy + b + s), ll(vx + a - s, vy + b - s)]
            blds.append({"type": "Feature", "properties": {"source": "synthetic"},
                         "geometry": {"type": "Polygon", "coordinates": [ring]}})
    dump("buildings.geojson", fc(blds))

    # ---- energy assets in a GEM-tracker-like CSV (column names are configurable in the YAML)
    hx, hy = villages[0][0] - 500, y0 - N * CS / 2 + 900 * np.sin((villages[0][0] - 500 - x0) / 5200.0) + 60
    lon, lat = ll(hx, hy)
    lon2, lat2 = ll(villages[3][0] + 120, villages[3][1] + 90)
    (out / "gem_sample_tracker.csv").write_text(
        "Project Name,Country/Area,Latitude,Longitude,Capacity (MW),Status,Type\n"
        f"Synthetic hydropower plant 1,Tajikistan,{lat},{lon},28,operating,hydropower\n"
        f"Synthetic hydropower plant 2,Tajikistan,{lat2},{lon2},9,construction,hydropower\n"
        "Out-of-country row,Kyrgyzstan,41.5,74.0,100,operating,hydropower\n", encoding="utf-8")

    # ---- synthetic landslide inventory, biased toward steep cells (tests the validation code only)
    slope, _, _ = lstk.derivatives(dem, CS)
    w = np.clip(slope - 15, 0, None).ravel() ** 2
    idx = rng.choice(w.size, size=60, replace=False, p=w / w.sum())
    inv = []
    for k, flat in enumerate(idx):
        r, c = divmod(int(flat), N)
        inv.append({"type": "Feature", "properties": {"event_id": f"SYN{k:03d}", "landslide_category": "synthetic"},
                    "geometry": {"type": "Point", "coordinates": ll(x0 + (c + 0.5) * CS, y0 - (r + 0.5) * CS)}})
    dump("inventory.geojson", fc(inv))

    (out / "README.txt").write_text(
        "SYNTHETIC SAMPLE INPUTS. Generated by processing/python/00_make_synthetic_sample.py.\n"
        "Terrain, factors, assets, population and inventory are computer-generated placeholders and do not\n"
        "describe real conditions. The boundaries folder holds real geoBoundaries data (ODbL).\n", encoding="utf-8")
    lstk.log(f"synthetic inputs written to {out} ({N}x{N} cells at {CS:.0f} m)")


if __name__ == "__main__":
    main()
