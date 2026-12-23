"""places.py: settlement names and multilingual asset names for the web maps.
Author: Oliver Fletcher-Burgess

Reads the Geofabrik OSM extract once and writes, for each site data folder:
  places.geojson  settlements inside the map box: kind, name, tg, ru, en
  names.json      {asset_id: {tg, ru, en}} for assets that carry name:tg, name:ru or name:en in OSM

The hazard data files are not touched, so this can be re-run at any time.
Usage: python places.py --pbf tajikistan-latest.osm.pbf --site ../../deploy/tjk/data [--site ...]
"""
import argparse
import json
import re
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

KINDS = ["city", "town", "village", "hamlet"]
PAIR = re.compile(r'"((?:[^"\\]|\\.)*)"=>"((?:[^"\\]|\\.)*)"')


def tags(text):
    """GDAL hstore text to dict."""
    if not isinstance(text, str):
        return {}
    return {k: re.sub(r"\\(.)", r"\1", v) for k, v in PAIR.findall(text)}


def names(row):
    t = tags(row.get("other_tags"))
    out = {"tg": t.get("name:tg"), "ru": t.get("name:ru"), "en": t.get("name:en") or t.get("int_name")}
    return {k: v for k, v in out.items() if v}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pbf", required=True)
    ap.add_argument("--site", action="append", required=True)
    a = ap.parse_args()
    assert tags('"name:tg"=>"Хоруғ","a"=>"b \\"c\\""') == {"name:tg": "Хоруғ", "a": 'b "c"'}
    for site in map(Path, a.site):
        b = json.loads((site / "manifest.json").read_text(encoding="utf-8"))["bounds"]
        bb = tuple(b)
        pts = pyogrio.read_dataframe(a.pbf, layer="points", bbox=bb, columns=["osm_id", "name", "place", "other_tags"])
        # places across the border stay on the map but must not name Tajik assets
        country = gpd.read_file(site / "adm1.geojson").union_all()
        feats = []
        for _, r in pts[pts["place"].isin(KINDS)].iterrows():
            n = names(r)
            local = r["name"] if isinstance(r["name"], str) else None  # a missing name arrives as NaN
            if not (local or n):
                continue
            t = tags(r["other_tags"])
            inside = country.covers(r.geometry)
            p = {"kind": r["place"], "name": local or next(iter(n.values())), **n}
            if str(t.get("population", "")).isdigit():
                p["population"] = int(t["population"])
            if not inside:
                p["abroad"] = True
            feats.append({"type": "Feature", "properties": p,
                          "geometry": {"type": "Point", "coordinates": [round(r.geometry.x, 5), round(r.geometry.y, 5)]}})
        feats.sort(key=lambda f: (KINDS.index(f["properties"]["kind"]), f["properties"]["name"]))
        (site / "places.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats},
                                             ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        ids = set()
        for f in ("facilities", "roads"):
            g = json.loads((site / f"{f}.geojson").read_text(encoding="utf-8"))
            ids |= {x["properties"]["asset_id"] for x in g["features"]}
        lines = pyogrio.read_dataframe(a.pbf, layer="lines", bbox=bb, columns=["osm_id", "name", "other_tags"], read_geometry=False)
        polys = pyogrio.read_dataframe(a.pbf, layer="multipolygons", bbox=bb, columns=["osm_id", "osm_way_id", "name", "other_tags"], read_geometry=False)
        polys["osm_id"] = polys["osm_id"].fillna(polys["osm_way_id"])
        out = {}
        for df, prefixes in ((lines, ("road", "bridge")), (pd.concat([pts, polys]), ("poi",))):
            for _, r in df.iterrows():
                n = names(r)
                for pre in prefixes:
                    key = f"{pre}-{r['osm_id']}"
                    if n and key in ids:
                        out[key] = n
        (site / "names.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
        have = {k: sum(k in f["properties"] for f in feats) for k in ("tg", "ru", "en")}
        print(site, "places", len(feats), have, "assets with extra names", len(out), "of", len(ids))


if __name__ == "__main__":
    main()
