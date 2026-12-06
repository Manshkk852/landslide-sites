"""
calib_rain.py
Stage S1 rainfall: country rainfall grid from the Open-Meteo historical API, fetched in small chunks.

Author: Oliver Fletcher-Burgess

Points on a 0.2 degree grid over Tajikistan (plus 0.15 degree margin). Each run fetches up to
--points points (8 per request, 8 s pause between requests) for 2014-2023 daily precipitation_sum
and stores mean annual total (mm) and 99th percentile daily value (mm). State and results live in
calibration/rain_points.csv. Open-Meteo data are CC BY 4.0 per its terms (UNVERIFIED for this use).

Usage: python calib_rain.py --raw work-calib/raw --out ../../calibration --points 48
"""
import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd

import lstk
import prep_pilot as pp

STEP = 0.2
YEARS = (2014, 2023)


def init_points(adm0_path, path):
    import geopandas as gpd
    from shapely.geometry import Point
    g = gpd.read_file(adm0_path).to_crs(4326).union_all()
    area = g.buffer(0.15)
    w, s, e, n = area.bounds
    lats = np.round(np.arange(np.floor(s / STEP) * STEP + STEP / 2, n, STEP), 3)
    lons = np.round(np.arange(np.floor(w / STEP) * STEP + STEP / 2, e, STEP), 3)
    rows = [{"lat": la, "lon": lo, "done": 0, "precip_mean_mm": np.nan, "precip_p99_mm": np.nan, "days": np.nan}
            for la in lats for lo in lons if area.contains(Point(lo, la))]
    df = pd.DataFrame(rows)
    df.to_csv(path, index=False)
    lstk.log(f"rain_points.csv created: {len(df)} points")
    return df


def fetch(chunk):
    url = ("https://archive-api.open-meteo.com/v1/archive?"
           f"latitude={','.join(str(v) for v in chunk['lat'])}&longitude={','.join(str(v) for v in chunk['lon'])}"
           f"&start_date={YEARS[0]}-01-01&end_date={YEARS[1]}-12-31&daily=precipitation_sum&timezone=GMT")
    r = pp.get(url, timeout=180, tries=3)
    if r is None:
        return None
    js = r.json()
    return js if isinstance(js, list) else [js]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--points", type=int, default=48)
    a = ap.parse_args()
    raw, out = Path(a.raw).resolve(), Path(a.out).resolve()
    raw.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "rain_points.csv"
    if path.exists():
        df = pd.read_csv(path)
    else:
        df = init_points(pp.boundaries(raw)["ADM0"], path)
    for c in ("precip_mean_mm", "precip_p99_mm", "days"):
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    todo = df.index[df["done"] == 0][:a.points]
    n_years = YEARS[1] - YEARS[0] + 1
    for i in range(0, len(todo), 8):
        idx = todo[i:i + 8]
        js = fetch(df.loc[idx])
        if js is None:
            lstk.log("Open-Meteo request failed; stopping this run")
            break
        for k, j in zip(idx, js):
            v = np.array([np.nan if x is None else x for x in j["daily"]["precipitation_sum"]], float)
            df.loc[k, "precip_mean_mm"] = round(float(np.nansum(v) / n_years), 1)
            df.loc[k, "precip_p99_mm"] = round(float(np.nanpercentile(v, 99)), 2)
            df.loc[k, "days"] = int(np.isfinite(v).sum())
            df.loc[k, "done"] = 1
        df.to_csv(path, index=False)
        time.sleep(8)
    left = int((df["done"] == 0).sum())
    lstk.log(f"rain points done {int(df['done'].sum())} of {len(df)}")
    print(f"RAIN_LEFT={left}")


if __name__ == "__main__":
    main()
