"""
03_exposure.py
Overlay assets on the susceptibility classes and runout zones.

Author: Oliver Fletcher-Burgess

Inputs (all paths in the YAML configuration):
  roads       OSM lines. Geofabrik shapefile layer gis_osm_roads_free_1 works directly
              (fields fclass, bridge, name). Inside a zip use "zip://C:/data/tajikistan-latest-free.shp.zip!gis_osm_roads_free_1.shp".
  pois        OSM points and/or polygons (gis_osm_pois_free_1, gis_osm_pois_a_free_1).
  gem         Global Energy Monitor tracker downloads, local CSV or XLSX (CC BY 4.0).
  buildings   footprints (GeoJSON, GeoPackage, FlatGeobuf or GeoParquet).
  population  raster of people per cell (WorldPop or GHS-POP).

Outputs in work_dir:
  assets_points.geojson   hospitals, clinics, schools, bridges, energy sites
  assets_lines.geojson    roads and linear energy assets
  assets.csv              flat table of every asset
  summary.json            ADM1 and ADM2 summaries

Per asset: max_class (1-5), runout_code (0 none, 1 extreme reach or smaller channel, 2 main zone; the field names
in_runout_mudflow and in_runout_debris_flow stand for codes 1 and 2), exposed, hazard_types, adm1, adm2.
exposed = class at or above exposed_min_class, or runout code at or above exposed_min_runout (configuration file).
If work_dir holds avalanche.tif, avalanche_code (0, 1 smaller path, 2 main path) and in_avalanche (code 2) are added.
Avalanches do not enter "exposed"; they are a separate filter on the site.

Usage:  python 03_exposure.py --config config/sample.yaml
"""
import argparse
import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import shapely
from rasterio import features
from rasterio.enums import Resampling
from rasterio.warp import reproject
from shapely.geometry import box

import lstk

ROAD_GROUPS = {
    "motorway": "primary", "motorway_link": "primary", "trunk": "primary", "trunk_link": "primary",
    "primary": "primary", "primary_link": "primary",
    "secondary": "secondary", "secondary_link": "secondary",
    "tertiary": "tertiary", "tertiary_link": "tertiary",
}
POI_TYPES = {
    "hospital": "hospital", "clinic": "clinic", "doctors": "clinic",
    "school": "school", "kindergarten": "school", "college": "school", "university": "school",
}
GEM_CANDIDATES = {
    "name": ["project name", "plant / project name", "plant name", "unit name", "pipeline name", "name"],
    "country": ["country/area", "country", "countries", "country/area 1"],
    "lat": ["latitude", "lat"], "lon": ["longitude", "lon", "lng"],
    "status": ["status"], "subtype": ["type", "technology type", "fuel"],
    "capacity": ["capacity (mw)", "capacity"], "wkt": ["wktformat", "wkt", "route"],
}


def truthy(v) -> bool:
    return str(v).strip().lower() in ("t", "true", "yes", "1", "y")


def hazard_fields(max_class, code, exposed_min, run_min, ava=None):
    df = code == 2
    mf = code >= 1
    hz = []
    if max_class >= exposed_min:
        hz.append("landslide")
    if df:
        hz.append("debris_flow")
    if mf:
        hz.append("mudflow")
    out = {"max_class": int(max_class), "runout_code": int(code),
           "in_runout_debris_flow": bool(df), "in_runout_mudflow": bool(mf),
           "exposed": bool(max_class >= exposed_min or code >= run_min)}
    if ava is not None:
        if ava == 2:
            hz.append("avalanche")
        out.update(avalanche_code=int(ava), in_avalanche=bool(ava == 2))
    out["hazard_types"] = ";".join(hz)
    return out


def read_vector(path, bbox_ll):
    """Read a vector file, limited to the grid bounding box (given in EPSG:4326)."""
    if str(path).lower().endswith((".parquet", ".geoparquet")):
        g = gpd.read_parquet(path)                      # needs pyarrow
        return g[g.intersects(box(*bbox_ll))]
    return gpd.read_file(path, bbox=tuple(bbox_ll))


def find_col(df, wanted, key):
    cols = {c.lower().strip(): c for c in df.columns}
    if wanted and wanted.lower().strip() in cols:
        return cols[wanted.lower().strip()]
    for cand in GEM_CANDIDATES[key]:
        if cand in cols:
            return cols[cand]
    return None


def load_gem(entry, cfg):
    path = lstk.cpath(cfg, entry["path"])
    if path.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(path, sheet_name=entry.get("sheet") or 0)
    else:
        df = pd.read_csv(path)
    m = entry.get("columns") or {}
    col = {k: find_col(df, m.get(k), k) for k in GEM_CANDIDATES}
    if col["country"]:
        df = df[df[col["country"]].astype(str).str.contains(entry.get("country", "Tajikistan"), case=False, na=False)]
    recs = []
    for _, r in df.iterrows():
        geom = None
        if col["wkt"] and isinstance(r[col["wkt"]], str) and r[col["wkt"]].strip():
            try:
                geom = shapely.from_wkt(r[col["wkt"]])
            except Exception:
                geom = None
        if geom is None and col["lat"] and col["lon"]:
            try:
                geom = shapely.Point(float(r[col["lon"]]), float(r[col["lat"]]))
            except Exception:
                geom = None
        if geom is None or geom.is_empty:
            continue
        recs.append({
            "asset_type": "energy",
            "subtype": str(r[col["subtype"]]) if col["subtype"] else entry.get("tracker", "energy"),
            "name": str(r[col["name"]]) if col["name"] else "",
            "status": str(r[col["status"]]) if col["status"] else "",
            "capacity_mw": (float(r[col["capacity"]]) if col["capacity"] and pd.notna(r[col["capacity"]])
                            and str(r[col["capacity"]]).replace(".", "", 1).isdigit() else None),
            "source": f"Global Energy Monitor, {entry.get('tracker', 'tracker')} (CC BY 4.0)",
            "geometry": geom,
        })
    lstk.log(f"GEM {Path(path).name}: {len(recs)} rows kept for {entry.get('country', 'Tajikistan')}")
    return gpd.GeoDataFrame(recs, geometry="geometry", crs="EPSG:4326") if recs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    args = ap.parse_args()
    cfg = lstk.load_config(args.config)
    P = lstk.load_params()
    exposed_min = cfg.get("exposed_min_class") or P["exposure"]["exposed_min_class"]["value"]
    run_min = cfg.get("exposed_min_runout") or P["exposure"]["exposed_min_runout"]["value"]
    radius = P["exposure"]["point_search_cells"]["value"]
    work = Path(lstk.cpath(cfg, cfg["work_dir"]))
    ex = cfg.get("exposure") or {}

    with rasterio.open(work / "class.tif") as src:
        cls = src.read(1)
        T, crs, shape = src.transform, src.crs, src.shape
        gb = src.bounds
    with rasterio.open(work / "runout.tif") as src:
        run = src.read(1)
    ava = None
    if (work / "avalanche.tif").exists():
        with rasterio.open(work / "avalanche.tif") as src:
            ava = src.read(1)
    cs = abs(T.a)
    grid_box = box(*gb)
    bbox_ll = gpd.GeoSeries([grid_box], crs=crs).to_crs(4326).total_bounds

    # ---- administrative units rasterised on the hazard grid
    b = cfg["boundaries"]
    nf, idf = b["name_field"], b["id_field"]
    adm2 = gpd.read_file(lstk.cpath(cfg, b["adm2"])).to_crs(crs)
    adm1 = gpd.read_file(lstk.cpath(cfg, b["adm1"])).to_crs(crs)
    rp = gpd.GeoDataFrame(adm2[[idf]], geometry=adm2.representative_point(), crs=crs)
    parent = gpd.sjoin(rp, adm1[[nf, "geometry"]], how="left", predicate="within")
    adm2["adm1_name"] = parent[nf].values
    adm2 = adm2[adm2.intersects(grid_box)].reset_index(drop=True)
    adm2["idx"] = np.arange(1, len(adm2) + 1)
    zone = features.rasterize(zip(adm2.geometry, adm2.idx), out_shape=shape, transform=T, fill=0, dtype="int32")
    nz = len(adm2) + 1
    cell_km2 = cs * cs / 1e6

    S = [None] + [{
        "id": str(r[idf]), "name": r[nf], "adm1": r["adm1_name"],
        "area_km2": round(float(r.geometry.area / 1e6), 1),
        "coverage_share": round(float(((zone == r.idx) & (cls > 0)).sum() * cell_km2 / (r.geometry.area / 1e6)), 3),
        "class_km2": {str(c): round(float(((zone == r.idx) & (cls == c)).sum() * cell_km2), 2) for c in range(1, 6)},
        "runout_km2": {"debris_flow": round(float(((zone == r.idx) & (run == 2)).sum() * cell_km2), 2),
                       "mudflow": round(float(((zone == r.idx) & (run >= 1)).sum() * cell_km2), 2)},
        "road_km": {g: {str(c): 0.0 for c in range(1, 6)} for g in ("primary", "secondary", "tertiary", "other")},
        "road_km_total": 0.0, "road_km_exposed": 0.0,
        "road_km_runout": {"debris_flow": 0.0, "mudflow": 0.0},
        "facilities": {t: {"total": 0, "exposed": 0, "in_runout": 0} for t in ("hospital", "clinic", "school", "bridge", "energy")},
        "population": {"total": 0.0, "by_class": {str(c): 0.0 for c in range(1, 6)}, "exposed": 0.0,
                       "runout_debris_flow": 0.0, "runout_mudflow": 0.0},
        "buildings": {"total": 0, "exposed": 0, "in_runout": 0},
        **({"avalanche": {"road_km": 0.0, "population": 0.0}} if ava is not None else {}),
    } for _, r in adm2.iterrows()]

    def zname(i):
        return (S[i]["name"], S[i]["adm1"]) if i > 0 else ("", "")

    points, lines = [], []

    def add_points(g, common):
        """Sample point geometries; common(row) returns the descriptive attributes."""
        if g is None or len(g) == 0:
            return
        g = g.to_crs(crs)
        g = g[g.intersects(grid_box)]
        xs, ys = g.geometry.x.values, g.geometry.y.values
        mc = lstk.sample_max(cls, T, xs, ys, radius)
        rc = lstk.sample_max(run, T, xs, ys, radius)
        ac = lstk.sample_max(ava, T, xs, ys, radius) if ava is not None else None
        zi = lstk.sample_max(zone, T, xs, ys, 0)
        gll = g.to_crs(4326)
        for k, (_, row) in enumerate(g.iterrows()):
            if mc[k] == 0:
                continue                                   # outside the processed area
            props = common(row)
            props.update(hazard_fields(mc[k], rc[k], exposed_min, run_min, None if ac is None else ac[k]))
            props["adm2"], props["adm1"] = zname(int(zi[k]))
            pt = gll.geometry.iloc[k]
            points.append({"type": "Feature", "properties": props,
                           "geometry": {"type": "Point", "coordinates": [round(pt.x, 6), round(pt.y, 6)]}})
            if zi[k] > 0:
                f = S[int(zi[k])]["facilities"].get(props["asset_type"])
                if f is not None:
                    f["total"] += 1
                    f["exposed"] += int(props["exposed"])
                    f["in_runout"] += int(props["runout_code"] > 0)

    def walk_lines(g, common, is_road):
        """Split each line into segments of about one cell and sample at segment midpoints."""
        if g is None or len(g) == 0:
            return
        g = g.to_crs(crs)
        g = g[g.intersects(grid_box)].copy()
        g["geometry"] = g.geometry.intersection(grid_box)
        g = g.explode(index_parts=False)
        g = g[g.geom_type == "LineString"]
        gll = g.to_crs(4326)
        for k, (_, row) in enumerate(g.iterrows()):
            xy = shapely.get_coordinates(shapely.segmentize(row.geometry, cs))
            if len(xy) < 2:
                continue
            mid = (xy[1:] + xy[:-1]) / 2
            seg_km = np.hypot(*(xy[1:] - xy[:-1]).T) / 1000.0
            mc = lstk.sample_max(cls, T, mid[:, 0], mid[:, 1], 0)
            rc = lstk.sample_max(run, T, mid[:, 0], mid[:, 1], 0)
            ac = lstk.sample_max(ava, T, mid[:, 0], mid[:, 1], 0) if ava is not None else None
            zi = lstk.sample_max(zone, T, mid[:, 0], mid[:, 1], 0)
            inside = mc > 0
            if not inside.any():
                continue
            props = common(row)
            props.update(hazard_fields(mc.max(), rc.max(), exposed_min, run_min, None if ac is None else ac[inside].max()))
            hit = (mc >= exposed_min) | (rc >= run_min)
            if ac is not None:
                props["length_km_avalanche"] = round(float(seg_km[inside & (ac == 2)].sum()), 3)
            props["length_km"] = round(float(seg_km[inside].sum()), 3)
            props["length_km_exposed"] = round(float(seg_km[inside & hit].sum()), 3)
            props["length_km_runout"] = round(float(seg_km[inside & (rc >= 1)].sum()), 3)
            zmain = int(np.bincount(zi[inside], weights=seg_km[inside], minlength=nz).argmax())
            props["adm2"], props["adm1"] = zname(zmain)
            lines.append({"type": "Feature", "properties": props,
                          "geometry": {"type": "LineString",
                                       "coordinates": np.round(shapely.get_coordinates(gll.geometry.iloc[k]), 6).tolist()}})
            if is_road:
                grp = props["road_group"]
                for z in np.unique(zi[inside]):
                    if z == 0:
                        continue
                    m = inside & (zi == z)
                    s = S[int(z)]
                    for c in range(1, 6):
                        s["road_km"][grp][str(c)] += float(seg_km[m & (mc == c)].sum())
                    s["road_km_total"] += float(seg_km[m].sum())
                    s["road_km_exposed"] += float(seg_km[m & hit].sum())
                    s["road_km_runout"]["debris_flow"] += float(seg_km[m & (rc == 2)].sum())
                    s["road_km_runout"]["mudflow"] += float(seg_km[m & (rc >= 1)].sum())
                    if ac is not None:
                        s["avalanche"]["road_km"] += float(seg_km[m & (ac == 2)].sum())

    # ---- roads and bridges
    rd = ex.get("roads")
    if rd and rd.get("path"):
        g = read_vector(lstk.cpath(cfg, rd["path"]), bbox_ll)
        cf, bf, nfld = rd.get("class_field", "fclass"), rd.get("bridge_field", "bridge"), rd.get("name_field", "name")
        lstk.log(f"roads: {len(g)} features in the grid bounding box")

        def road_props(row):
            fc = str(row.get(cf, ""))
            return {"asset_type": "road", "subtype": fc, "road_group": ROAD_GROUPS.get(fc, "other"),
                    "name": "" if pd.isna(row.get(nfld)) else str(row.get(nfld)),
                    "bridge": truthy(row.get(bf, "F")),
                    "source": "OpenStreetMap contributors (ODbL)", "asset_id": f"road-{row.get('osm_id', row.name)}"}
        walk_lines(g, road_props, True)
        br = g[g[bf].map(truthy)] if bf in g.columns else g.iloc[0:0]
        if len(br):
            brp = gpd.GeoDataFrame(br.drop(columns="geometry"), geometry=br.to_crs(crs).representative_point(), crs=crs)
            add_points(brp, lambda row: {"asset_type": "bridge", "subtype": str(row.get(cf, "")),
                                         "name": "" if pd.isna(row.get(nfld)) else str(row.get(nfld)),
                                         "source": "OpenStreetMap contributors (ODbL)",
                                         "asset_id": f"bridge-{row.get('osm_id', row.name)}"})

    # ---- hospitals, clinics, schools
    for entry in ex.get("pois") or []:
        g = read_vector(lstk.cpath(cfg, entry["path"]), bbox_ll)
        cf, nfld = entry.get("class_field", "fclass"), entry.get("name_field", "name")
        g = g[g[cf].isin(POI_TYPES.keys())].copy()
        if len(g) == 0:
            continue
        g["geometry"] = g.to_crs(crs).representative_point().to_crs(g.crs)
        lstk.log(f"POIs {Path(entry['path']).name}: {len(g)} hospitals, clinics and schools")
        add_points(g, lambda row: {"asset_type": POI_TYPES[row[cf]], "subtype": str(row[cf]),
                                   "name": "" if pd.isna(row.get(nfld)) else str(row.get(nfld)),
                                   "source": "OpenStreetMap contributors (ODbL)",
                                   "asset_id": f"poi-{row.get('osm_id', row.name)}"})

    # ---- Global Energy Monitor trackers
    for n, entry in enumerate(ex.get("gem") or []):
        g = load_gem(entry, cfg)
        if g is None:
            continue

        def gem_props(row, n=n):
            return {"asset_type": "energy", "subtype": row["subtype"], "name": row["name"], "status": row["status"],
                    "capacity_mw": row["capacity_mw"], "source": row["source"], "asset_id": f"gem-{n}-{row.name}"}
        add_points(g[g.geom_type == "Point"], gem_props)
        walk_lines(g[g.geom_type.isin(["LineString", "MultiLineString"])], gem_props, False)

    # ---- buildings (aggregated only)
    bd = ex.get("buildings")
    if bd and bd.get("path"):
        g = read_vector(lstk.cpath(cfg, bd["path"]), bbox_ll).to_crs(crs)
        c = g.representative_point()
        mc = lstk.sample_max(cls, T, c.x.values, c.y.values, 0)
        rc = lstk.sample_max(run, T, c.x.values, c.y.values, 0)
        zi = lstk.sample_max(zone, T, c.x.values, c.y.values, 0)
        ok = (mc > 0) & (zi > 0)
        tot = np.bincount(zi[ok], minlength=nz)
        exp = np.bincount(zi[ok & ((mc >= exposed_min) | (rc >= run_min))], minlength=nz)
        rin = np.bincount(zi[ok & (rc >= 1)], minlength=nz)
        for i in range(1, nz):
            S[i]["buildings"] = {"total": int(tot[i]), "exposed": int(exp[i]), "in_runout": int(rin[i])}
        lstk.log(f"buildings: {int(ok.sum())} footprints sampled")

    # ---- population: people of a 100 m cell are counted by the share of its land in each class or zone
    pp = lstk.cpath(cfg, ex.get("population"))
    if pp:
        with rasterio.open(pp) as src:
            win = src.window(*gpd.GeoSeries([grid_box], crs=crs).to_crs(src.crs).total_bounds)
            win = win.round_offsets().round_lengths().intersection(rasterio.windows.Window(0, 0, src.width, src.height))
            pop = src.read(1, window=win).astype(np.float64)
            if src.nodata is not None:
                pop[pop == src.nodata] = 0
            pop[~np.isfinite(pop) | (pop < 0)] = 0
            pT, pcrs = src.window_transform(win), src.crs

        def share(mask):
            """Part of each population cell that the mask covers. The people of a cell are spread evenly over its land."""
            out = np.zeros(pop.shape, np.float32)
            reproject(mask.astype(np.float32), out, src_transform=T, src_crs=crs, dst_transform=pT, dst_crs=pcrs,
                      resampling=Resampling.average)
            return out
        pz = np.zeros(pop.shape, zone.dtype)
        reproject(zone, pz, src_transform=T, src_crs=crs, dst_transform=pT, dst_crs=pcrs, resampling=Resampling.nearest)
        land = share(cls > 0)
        ok = (land > 0) & (pz > 0)
        per = np.where(ok, pop / np.maximum(land, 1e-6), 0.0)      # people per unit of mapped land in the cell
        layers = {("by_class", str(c)): cls == c for c in range(1, 6)}
        layers.update({("exposed",): (cls >= exposed_min) | ((run >= run_min) & (cls > 0)), ("runout_debris_flow",): (run == 2) & (cls > 0),
                       ("runout_mudflow",): (run >= 1) & (cls > 0)})
        if ava is not None:
            layers[("avalanche",)] = (ava == 2) & (cls > 0)
        for key, mask in layers.items():
            people = np.bincount(pz.ravel(), weights=(per * share(mask) * ok).ravel(), minlength=nz)
            for i in range(1, nz):
                if key[0] == "avalanche":
                    S[i]["avalanche"]["population"] = float(people[i])
                elif key[0] == "by_class":
                    S[i]["population"]["by_class"][key[1]] = float(people[i])
                else:
                    S[i]["population"][key[0]] = float(people[i])
        total = np.bincount(pz.ravel(), weights=(pop * ok).ravel(), minlength=nz)
        for i in range(1, nz):
            S[i]["population"]["total"] = float(total[i])
        lstk.log(f"population: {pop[ok].sum():,.0f} people on the processed area")

    # ---- round, aggregate to ADM1, write
    def rnd(o):
        if isinstance(o, dict):
            return {k: rnd(v) for k, v in o.items()}
        return round(o, 2) if isinstance(o, float) else o

    def add(a, b_):
        for k, v in b_.items():
            if isinstance(v, dict):
                add(a.setdefault(k, {}), v)
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                a[k] = a.get(k, 0) + v
    units2 = [rnd(s) for s in S[1:] if s["coverage_share"] > 0]
    agg = {}
    for s in units2:
        tgt = agg.setdefault(s["adm1"], {})
        add(tgt, {k: v for k, v in s.items() if k not in ("id", "name", "adm1", "coverage_share")})
    units1 = [dict(name=k, **rnd(v)) for k, v in sorted(agg.items(), key=lambda kv: str(kv[0]))]

    summary = {"author": "Oliver Fletcher-Burgess", "synthetic": bool(cfg.get("synthetic", False)),
               "exposed_definition": f"max class >= {exposed_min} or runout code >= {run_min}",
               "adm2": units2, "adm1": units1}
    (work / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    for name, feats in (("assets_points.geojson", points), ("assets_lines.geojson", lines)):
        (work / name).write_text(json.dumps({"type": "FeatureCollection", "features": feats}), encoding="utf-8")
    rows = [dict(f["properties"], lon=f["geometry"]["coordinates"][0] if f["geometry"]["type"] == "Point" else None,
                 lat=f["geometry"]["coordinates"][1] if f["geometry"]["type"] == "Point" else None)
            for f in points + lines]
    pd.DataFrame(rows).to_csv(work / "assets.csv", index=False)
    lstk.log(f"assets: {len(points)} points, {len(lines)} lines; ADM2 units with coverage: {len(units2)}")


if __name__ == "__main__":
    main()
