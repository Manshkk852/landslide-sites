"""
lstk: shared helpers for the Tajikistan landslide / debris-flow demo pipeline.

Author: Oliver Fletcher-Burgess
Every numeric parameter is read from ../params.json. Nothing is hard-coded here
except numerical constants (g, D8 neighbour offsets).

Sign conventions (checked by tests/test_pipeline.py):
  plan curvature    < 0  where flow converges (gullies, hollows)
  profile curvature > 0  where the slope steepens downhill (convex break)
"""
from __future__ import annotations

import heapq
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

try:  # numba makes the routing loops 50-200x faster; the code still runs without it
    from numba import njit
    HAVE_NUMBA = True
except Exception:  # pragma: no cover
    HAVE_NUMBA = False

    def njit(*a, **k):
        def deco(f):
            return f
        return deco if not (a and callable(a[0])) else a[0]

G = 9.81
HERE = Path(__file__).resolve().parent
PARAMS_PATH = HERE.parent / "params.json"

# D8 neighbours: row offset, col offset, distance factor
DR = np.array([-1, -1, 0, 1, 1, 1, 0, -1], dtype=np.int64)
DC = np.array([0, 1, 1, 1, 0, -1, -1, -1], dtype=np.int64)
DD = np.array([1.0, math.sqrt(2), 1.0, math.sqrt(2), 1.0, math.sqrt(2), 1.0, math.sqrt(2)])


# --------------------------------------------------------------------------- config
def load_params(path: str | os.PathLike | None = None) -> dict:
    with open(path or PARAMS_PATH, encoding="utf-8") as f:
        return json.load(f)


def load_config(path: str) -> dict:
    """Read a YAML run configuration. Relative paths resolve against the config file."""
    import yaml
    p = Path(path).resolve()
    with open(p, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg["_base"] = str(p.parent)
    return cfg


def cpath(cfg: dict, value: str | None) -> str | None:
    """Resolve a path from the config relative to the config file location."""
    if value in (None, "", False):
        return None
    if "://" in str(value):
        # URL or GDAL/fiona virtual path such as zip:///data/x.zip!layer.shp: keep as written
        return str(value)
    v = Path(value)
    return str(v if v.is_absolute() else (Path(cfg["_base"]) / v).resolve())


def log(msg: str) -> None:
    print(f"[lstk] {msg}", flush=True)


def ramp(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Linear score 0..1 between lo and hi. Works for hi < lo (descending ramp)."""
    return np.clip((x - lo) / (hi - lo), 0.0, 1.0).astype(np.float32)


# --------------------------------------------------------------------------- raster IO
def read_grid(path: str):
    """Read band 1 as float32 with nodata -> NaN. Returns (array, profile)."""
    import rasterio
    with rasterio.open(path) as src:
        a = src.read(1).astype(np.float32)
        if src.nodata is not None:
            a[a == src.nodata] = np.nan
        prof = src.profile.copy()
    return a, prof


def read_on_grid(path: str, ref_profile: dict, resampling: str = "bilinear") -> np.ndarray:
    """Read any raster and warp it onto the reference grid (CRS, transform, shape)."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT
    with rasterio.open(path) as src:
        with WarpedVRT(src, crs=ref_profile["crs"], transform=ref_profile["transform"],
                       width=ref_profile["width"], height=ref_profile["height"],
                       resampling=Resampling[resampling]) as vrt:
            a = vrt.read(1).astype(np.float32)
            nd = vrt.nodata
    if nd is not None:
        a[a == nd] = np.nan
    return a


def write_grid(path: str, arr: np.ndarray, ref_profile: dict, dtype: str, nodata) -> None:
    import rasterio
    prof = {k: ref_profile[k] for k in ("crs", "transform", "width", "height")}
    prof.update(driver="GTiff", count=1, dtype=dtype, nodata=nodata, compress="deflate",
                tiled=True, blockxsize=256, blockysize=256)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    out = arr
    if np.issubdtype(arr.dtype, np.floating) and nodata is not None:
        out = np.where(np.isnan(arr), nodata, arr)
    with rasterio.open(path, "w", **prof) as dst:
        dst.write(out.astype(dtype), 1)
        dst.update_tags(AUTHOR="Oliver Fletcher-Burgess")


def cell_size(profile: dict) -> float:
    t = profile["transform"]
    if abs(abs(t.a) - abs(t.e)) > 1e-6 * abs(t.a):
        raise ValueError("Non-square cells: reproject the DEM to a metric CRS first.")
    return float(abs(t.a))


# --------------------------------------------------------------------------- terrain derivatives
def derivatives(dem: np.ndarray, cs: float, smooth: int = 1):
    """Slope (degrees), plan curvature and profile curvature (1/m) from a metric DEM.

    Central differences on a 3 x 3 window (Zevenbergen & Thorne 1987 scheme).
    Slope always comes from the unsmoothed DEM. With smooth > 1 the curvatures are computed
    on a DEM passed through a smooth x smooth mean filter, which suppresses cell-level noise.
    The same expressions are used in processing/gee/02_susceptibility.js.
    """
    if smooth and smooth > 1:
        from scipy.ndimage import uniform_filter
        slope, _, _ = derivatives(dem, cs, 1)
        _, plan, prof = derivatives(uniform_filter(dem.astype(np.float64), int(smooth), mode="nearest"), cs, 1)
        return slope, plan, prof
    z = np.pad(dem.astype(np.float64), 1, mode="edge")
    zN, zS = z[:-2, 1:-1], z[2:, 1:-1]
    zW, zE = z[1:-1, :-2], z[1:-1, 2:]
    zNW, zNE, zSW, zSE = z[:-2, :-2], z[:-2, 2:], z[2:, :-2], z[2:, 2:]
    zc = z[1:-1, 1:-1]
    p = (zE - zW) / (2 * cs)                 # dz/dx
    q = (zN - zS) / (2 * cs)                 # dz/dy (north positive)
    r = (zE - 2 * zc + zW) / cs ** 2         # d2z/dx2
    t = (zN - 2 * zc + zS) / cs ** 2         # d2z/dy2
    s = (zNE - zNW - zSE + zSW) / (4 * cs ** 2)  # d2z/dxdy
    g2 = p * p + q * q
    slope = np.degrees(np.arctan(np.sqrt(g2)))
    with np.errstate(divide="ignore", invalid="ignore"):
        plan = -(q * q * r - 2 * p * q * s + p * p * t) / np.power(g2, 1.5)
        prof = -(p * p * r + 2 * p * q * s + q * q * t) / (g2 * np.power(1 + g2, 1.5))
    flat = g2 < 1e-8
    plan[flat] = 0.0
    prof[flat] = 0.0
    # sign: plan < 0 convergent; prof > 0 convex (slope steepens downhill)
    return slope.astype(np.float32), plan.astype(np.float32), prof.astype(np.float32)


# --------------------------------------------------------------------------- hydrology (numba)
@njit(cache=True)
def priority_flood(dem, eps):
    """Depression filling with a small gradient (Barnes et al. 2014, priority-flood + epsilon).
    NaN cells are treated as outside the grid; their neighbours act as outlets."""
    nr, nc = dem.shape
    filled = dem.copy()
    closed = np.zeros((nr, nc), dtype=np.bool_)
    heap = [(0.0, 0)]
    heap.pop()
    for i in range(nr):
        for j in range(nc):
            if np.isnan(dem[i, j]):
                closed[i, j] = True
                continue
            edge = i == 0 or j == 0 or i == nr - 1 or j == nc - 1
            if not edge:
                for k in range(8):
                    if np.isnan(dem[i + DR[k], j + DC[k]]):
                        edge = True
                        break
            if edge:
                closed[i, j] = True
                heapq.heappush(heap, (dem[i, j], i * nc + j))
    while len(heap) > 0:
        z, idx = heapq.heappop(heap)
        i = idx // nc
        j = idx % nc
        for k in range(8):
            a = i + DR[k]
            b = j + DC[k]
            if a < 0 or b < 0 or a >= nr or b >= nc or closed[a, b]:
                continue
            closed[a, b] = True
            if filled[a, b] <= z:
                filled[a, b] = z + eps
            heapq.heappush(heap, (filled[a, b], a * nc + b))
    return filled


@njit(cache=True)
def d8_accumulation(filled, order):
    """D8 receiver index (-1 at outlets) and contributing cell count, on a filled DEM.
    `order` is the flat index array sorted by descending elevation."""
    nr, nc = filled.shape
    recv = np.full(nr * nc, -1, dtype=np.int64)
    acc = np.ones(nr * nc, dtype=np.float64)
    for n in range(order.size):
        idx = order[n]
        i = idx // nc
        j = idx % nc
        z = filled[i, j]
        if np.isnan(z):
            acc[idx] = 0.0
            continue
        best = 0.0
        bk = -1
        for k in range(8):
            a = i + DR[k]
            b = j + DC[k]
            if a < 0 or b < 0 or a >= nr or b >= nc:
                continue
            zn = filled[a, b]
            if np.isnan(zn):
                continue
            g = (z - zn) / DD[k]
            if g > best:
                best = g
                bk = k
        if bk >= 0:
            r = (i + DR[bk]) * nc + (j + DC[bk])
            recv[idx] = r
            acc[r] += acc[idx]
    return recv, acc


@njit(cache=True)
def propagate(filled, order, sources, cs, tan_phi, h_max, mfd, expo, min_frac):
    """Energy-limited propagation from source cells (Flow-R style, Horton et al. 2013).

    Energy head h (m) = v^2 / 2g. Moving from a cell to a lower neighbour:
        h_new = min(h + dz - dx * tan(phi), h_max)        (Eq. 9-10, p. 874)
    The flow stops where h_new <= 0. Directions: D8 (mfd=False) or Holmgren multiple
    flow with exponent `expo` (Eq. 3, p. 872). `frac` carries the largest routed share
    reaching a cell; paths with a share below `min_frac` are dropped.
    Returns (reached mask, energy head, max fraction).
    """
    nr, nc = filled.shape
    h = np.full(nr * nc, -1.0, dtype=np.float32)
    frac = np.zeros(nr * nc, dtype=np.float32)
    for n in range(sources.size):
        h[sources[n]] = 0.0
        frac[sources[n]] = 1.0
    w = np.zeros(8, dtype=np.float64)
    for n in range(order.size):
        idx = order[n]
        if h[idx] < 0.0:
            continue
        i = idx // nc
        j = idx % nc
        z = filled[i, j]
        tot = 0.0
        best = 0.0
        bk = -1
        for k in range(8):
            w[k] = 0.0
            a = i + DR[k]
            b = j + DC[k]
            if a < 0 or b < 0 or a >= nr or b >= nc:
                continue
            zn = filled[a, b]
            if np.isnan(zn) or zn >= z:
                continue
            g = (z - zn) / (DD[k] * cs)
            if g > best:
                best = g
                bk = k
            if mfd:
                w[k] = g ** expo
                tot += w[k]
        if bk < 0:
            continue
        for k in range(8):
            if mfd:
                if w[k] <= 0.0:
                    continue
                share = w[k] / tot
            else:
                if k != bk:
                    continue
                share = 1.0
            f = frac[idx] * share
            if f < min_frac:
                continue
            a = i + DR[k]
            b = j + DC[k]
            dz = z - filled[a, b]
            hn = h[idx] + dz - DD[k] * cs * tan_phi
            if hn > h_max:
                hn = h_max
            if hn <= 0.0:
                continue
            r = a * nc + b
            if hn > h[r]:
                h[r] = hn
            if f > frac[r]:
                frac[r] = f
    reached = h >= 0.0
    return reached.reshape(nr, nc), h.reshape(nr, nc), frac.reshape(nr, nc)


def hydrology(dem: np.ndarray, cs: float, eps: float):
    """Filled DEM, descending order, D8 receivers and contributing area (km2)."""
    filled = priority_flood(dem.astype(np.float64), float(eps))
    flat = filled.ravel()
    order = np.argsort(-np.where(np.isnan(flat), -np.inf, flat), kind="stable").astype(np.int64)
    recv, acc = d8_accumulation(filled, order)
    area_km2 = (acc * cs * cs / 1e6).reshape(dem.shape).astype(np.float32)
    return filled, order, recv, area_km2


# --------------------------------------------------------------------------- vector helpers
def sample_max(arr: np.ndarray, transform, xs, ys, radius_cells: int = 0) -> np.ndarray:
    """Maximum of `arr` in a (2r+1)^2 window around each point. Outside the grid -> 0."""
    inv = ~transform
    cols, rows = inv * (np.asarray(xs, dtype=float), np.asarray(ys, dtype=float))
    rows = np.floor(rows).astype(int)
    cols = np.floor(cols).astype(int)
    nr, nc = arr.shape
    out = np.zeros(rows.shape, dtype=arr.dtype)
    for dr in range(-radius_cells, radius_cells + 1):
        for dc in range(-radius_cells, radius_cells + 1):
            r, c = rows + dr, cols + dc
            ok = (r >= 0) & (c >= 0) & (r < nr) & (c < nc)
            v = np.zeros(rows.shape, dtype=arr.dtype)
            v[ok] = arr[r[ok], c[ok]]
            out = np.maximum(out, v)
    return out


def self_check() -> None:
    """Quick numerical check of sign conventions; raises AssertionError on failure."""
    cs = 30.0
    y, x = np.mgrid[0:41, 0:41].astype(float)
    x = (x - 20) * cs
    yy = (20 - y) * cs  # north positive
    valley = 0.0005 * x ** 2 + 0.3 * yy          # flow converges on x = 0
    _, plan, _ = derivatives(valley, cs)
    assert plan[20, 20] < 0, "plan curvature must be negative in a valley"
    ridge = -0.0005 * x ** 2 + 0.3 * yy
    assert derivatives(ridge, cs)[1][20, 20] > 0, "plan curvature must be positive on a ridge"
    convex = -0.0005 * (yy.max() - yy) ** 2      # slope steepens toward the south (downhill)
    assert derivatives(convex, cs)[2][20, 20] > 0, "profile curvature must be positive on convex slopes"
    slope = derivatives(0.5 * x, cs)[0]
    assert abs(slope[20, 20] - math.degrees(math.atan(0.5))) < 1e-3


if __name__ == "__main__":
    self_check()
    print("lstk self-check passed; numba available:", HAVE_NUMBA)
    sys.exit(0)
