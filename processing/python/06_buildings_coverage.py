"""
06_buildings_coverage.py
Compare building-footprint coverage of three open datasets for an area in Tajikistan.

Author: Oliver Fletcher-Burgess

STATUS: NOT RUN in the build sandbox (no access to the data hosts). Run it once on your
machine and paste the printed table into docs/DATA_SOURCES.md section 6.

What it checks:
  Google Open Buildings v3   Country list in the dataset FAQ. Tajikistan (TJK) was not in
                             the list when checked on 2026-11-17, so the expected count is 0.
                             The script confirms by intersecting the published tile index.
  Microsoft Global ML        Rows for 'Tajikistan' in dataset-links.csv; with --download it
  Building Footprints        fetches the quadkey files that intersect the area and counts footprints.
  Overture Maps buildings    Downloaded for the bounding box with the `overturemaps` CLI
                             (pip install overturemaps); counts footprints per contributing source.
  OSM (reference)            Optional: Geofabrik layer gis_osm_buildings_a_free_1.

Usage (PowerShell):
  python 06_buildings_coverage.py --adm2 "Shughnon District" `
      --boundaries ..\\..\\sample-data\\inputs\\boundaries\\geoBoundaries-TJK-ADM2.geojson `
      --out C:\\data\\tjk\\buildings --download `
      --osm "zip://C:/data/tjk/osm/tajikistan-latest-free.shp.zip!gis_osm_buildings_a_free_1.shp"
"""
import argparse
import gzip
import io
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import shape

MS_LINKS = "https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv"   # UNVERIFIED URL: check the repository README
GOOGLE_TILES = "https://sites.research.google/open-buildings/tiles.geojson"                       # UNVERIFIED URL: check the dataset page


def fetch(url):
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


def quadkey_bounds(qk):
    import mercantile
    return mercantile.bounds(mercantile.quadkey_to_tile(str(qk)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--boundaries", required=True)
    ap.add_argument("--adm2", default=None, help="district name (shapeName); omit for the whole country")
    ap.add_argument("--out", required=True)
    ap.add_argument("--download", action="store_true", help="download Microsoft and Overture data for the area")
    ap.add_argument("--osm", default=None)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    g = gpd.read_file(args.boundaries)
    if args.adm2:
        g = g[g["shapeName"] == args.adm2]
        if g.empty:
            sys.exit(f"District not found: {args.adm2}")
    aoi = g.union_all() if hasattr(g, "union_all") else g.unary_union
    w, s, e, n = aoi.bounds
    area_km2 = gpd.GeoSeries([aoi], crs=4326).to_crs(32642).area.iloc[0] / 1e6
    rows = []

    # ---- Google Open Buildings v3
    try:
        tiles = gpd.read_file(io.BytesIO(fetch(GOOGLE_TILES)))
        hit = tiles[tiles.intersects(aoi)]
        rows.append(("Google Open Buildings v3", f"{len(hit)} index tiles intersect the area",
                     "CC BY 4.0 or ODbL 1.0"))
    except Exception as ex:
        rows.append(("Google Open Buildings v3", f"tile index not reachable ({ex}); FAQ country list has no TJK", "CC BY 4.0 or ODbL 1.0"))

    # ---- Microsoft Global ML Building Footprints
    try:
        links = pd.read_csv(io.BytesIO(fetch(MS_LINKS)))
        tj = links[links["Location"].astype(str).str.contains("Tajikistan", case=False)]
        note = f"{len(tj)} quadkey files listed for Tajikistan"
        if args.download and len(tj):
            count = 0
            for _, r in tj.iterrows():
                b = quadkey_bounds(r["QuadKey"])
                if b.east < w or b.west > e or b.north < s or b.south > n:
                    continue
                raw = gzip.decompress(fetch(r["Url"])).decode("utf-8")
                feats = [json.loads(line) for line in raw.splitlines() if line.strip()]
                gdf = gpd.GeoDataFrame(geometry=[shape(f["geometry"]) for f in feats], crs=4326)
                gdf = gdf[gdf.representative_point().within(aoi)]
                count += len(gdf)
                if len(gdf):
                    gdf.to_file(out / f"ms_{r['QuadKey']}.gpkg", driver="GPKG")
            note += f"; {count:,} footprints inside the area ({count / area_km2:.1f} per km2)"
        rows.append(("Microsoft Global ML Building Footprints", note, "ODbL 1.0"))
    except Exception as ex:
        rows.append(("Microsoft Global ML Building Footprints", f"not reachable ({ex})", "ODbL 1.0"))

    # ---- Overture Maps
    ov = out / "overture_buildings.parquet"
    try:
        if args.download:
            subprocess.run(["overturemaps", "download", f"--bbox={w},{s},{e},{n}", "-f", "geoparquet",
                            "--type=building", "-o", str(ov)], check=True)
        if ov.exists():
            b = gpd.read_parquet(ov)
            b = b[b.representative_point().within(aoi)]
            src = b["sources"].map(lambda v: v[0]["dataset"] if v is not None and len(v) else "unknown")
            by = ", ".join(f"{k}: {v:,}" for k, v in src.value_counts().items())
            rows.append(("Overture Maps buildings", f"{len(b):,} footprints ({len(b) / area_km2:.1f} per km2); by source: {by}", "ODbL 1.0"))
        else:
            rows.append(("Overture Maps buildings", "not downloaded (run with --download)", "ODbL 1.0"))
    except Exception as ex:
        rows.append(("Overture Maps buildings", f"failed ({ex})", "ODbL 1.0"))

    if args.osm:
        try:
            o = gpd.read_file(args.osm, bbox=(w, s, e, n))
            o = o[o.representative_point().within(aoi)]
            rows.append(("OpenStreetMap buildings (reference)", f"{len(o):,} footprints ({len(o) / area_km2:.1f} per km2)", "ODbL 1.0"))
        except Exception as ex:
            rows.append(("OpenStreetMap buildings (reference)", f"failed ({ex})", "ODbL 1.0"))

    print(f"\nArea: {args.adm2 or 'Tajikistan'} ({area_km2:,.0f} km2)\n")
    print("| Dataset | Result | Licence |\n|---|---|---|")
    for r in rows:
        print("| " + " | ".join(r) + " |")
    (out / "buildings_coverage.md").write_text("\n".join("| " + " | ".join(r) + " |" for r in rows), encoding="utf-8")


if __name__ == "__main__":
    main()
