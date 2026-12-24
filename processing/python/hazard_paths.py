"""
hazard_paths.py
Path functions shared by the debris-flow step (02_runout.py) and the avalanche step (02b_avalanche.py, avalanche_model.py).

Author: Oliver Fletcher-Burgess

  routed_mass()    release area carried down by multiple-flow routing with an energy line; ranks cells by how much
                   release terrain drains through them
  channel_mass()   the same along single steepest-descent channels, ending at main rivers
  spread()         fan spreading from channel cells: a surface that starts at channel height plus flow depth and falls at a
                   fixed angle; every connected cell below that surface is reached
"""
import heapq
import math

import numpy as np

import lstk
from lstk import DC, DD, DR, njit


@njit(cache=True)
def _routed(filled, order, src, cs, tan_a, expo, min_mass, DR, DC, DD):
    nr, nc = filled.shape
    n = nr * nc
    head = np.full(n, -1.0, np.float32)
    mass = np.zeros(n, np.float32)
    for i in range(n):
        if src[i] > 0:
            head[i] = 0.0
            mass[i] = src[i]
    w = np.zeros(8)
    for q in range(order.size):
        x = order[q]
        if head[x] < 0:
            continue
        i, j = x // nc, x % nc
        z = filled[i, j]
        tot = 0.0
        for k in range(8):
            w[k] = 0.0
            a, b = i + DR[k], j + DC[k]
            if a < 0 or b < 0 or a >= nr or b >= nc:
                continue
            zn = filled[a, b]
            if np.isnan(zn) or zn >= z:
                continue
            w[k] = ((z - zn) / (DD[k] * cs)) ** expo
            tot += w[k]
        if tot <= 0:
            continue
        for k in range(8):
            if w[k] <= 0:
                continue
            f = mass[x] * w[k] / tot
            if f < min_mass:
                continue
            a, b = i + DR[k], j + DC[k]
            h = head[x] + z - filled[a, b] - DD[k] * cs * tan_a
            if h <= 0:
                continue
            r = a * nc + b
            if h > head[r]:
                head[r] = h
            mass[r] += f
    return mass.reshape(nr, nc)


def routed_mass(filled, order, source, cs, angle_deg, expo):
    """Release area in km2 that is routed through each cell. source: 1 for release cells, 0 elsewhere."""
    m = _routed(filled, order, source.ravel().astype(np.float32), float(cs), math.tan(math.radians(angle_deg)), float(expo),
                1e-3, DR, DC, DD)
    return m * cs * cs / 1e6


@njit(cache=True)
def _channel(filled, order, recv, src, area, cs, tan_a, area_max):
    nc = filled.shape[1]
    f = filled.ravel()
    mass = src.copy()
    head = np.full(src.size, -1.0, np.float32)
    for i in range(src.size):
        if src[i] > 0:
            head[i] = 0.0
    for q in range(order.size):
        x = order[q]
        r = recv[x]
        if head[x] < 0 or r < 0 or r == x or area[x] > area_max:
            continue
        d = cs * (1.4142135623730951 if abs(x // nc - r // nc) + abs(x % nc - r % nc) == 2 else 1.0)
        h = head[x] + f[x] - f[r] - d * tan_a
        if h <= 0:
            continue
        if h > head[r]:
            head[r] = h
        mass[r] += mass[x]
    return mass.reshape(filled.shape), head.reshape(filled.shape)


def channel_mass(filled, order, recv, source, area, cs, angle_deg, area_max):
    """Source area in km2 collected along channels, 0 where the energy line has run out."""
    m, h = _channel(filled, order, recv, source.ravel().astype(np.float32), area.ravel(), float(cs),
                    math.tan(math.radians(angle_deg)), float(area_max))
    return np.where(h >= 0, m, 0.0) * cs * cs / 1e6


@njit(cache=True)
def _spread(z, start, depth, tan_s, cs, max_m, DR, DC, DD):
    nr, nc = z.shape
    lev = np.full(nr * nc, -1e9, np.float64)
    dist = np.zeros(nr * nc, np.float32)
    heap = [(0.0, 0)]
    heap.pop()
    for i in range(nr * nc):
        if start[i] and not np.isnan(z[i // nc, i % nc]):
            lev[i] = z[i // nc, i % nc] + depth
            heapq.heappush(heap, (-lev[i], i))
    while heap:
        neg, x = heapq.heappop(heap)
        if -neg < lev[x]:
            continue
        i, j = x // nc, x % nc
        for k in range(8):
            a, b = i + DR[k], j + DC[k]
            if a < 0 or b < 0 or a >= nr or b >= nc or np.isnan(z[a, b]):
                continue
            y = a * nc + b
            s = DD[k] * cs
            v = lev[x] - s * tan_s
            if dist[x] + s > max_m or v <= lev[y] or z[a, b] > v:
                continue
            lev[y] = v
            dist[y] = dist[x] + s
            heapq.heappush(heap, (-v, y))
    return (lev > -1e8).reshape(nr, nc)


def spread(z, start, depth_m, angle_deg, cs, max_m):
    """Cells reached from the start cells. z is smoothed first (5 x 5 median), because tree rows and houses stand in the
    surface model like walls."""
    from scipy.ndimage import median_filter
    zs = np.where(np.isnan(z), np.nan, median_filter(np.nan_to_num(z, nan=0.0), 5)).astype(np.float64)
    return _spread(zs, start.ravel(), float(depth_m), math.tan(math.radians(angle_deg)), float(cs), float(max_m), DR, DC, DD)


def release_index(dem, slope, landcover, p):
    """Avalanche release index 0-1: slope membership (Veitinger et al. 2016) joined to an elevation ramp as a stand-in for
    snow supply, by the same fuzzy AND. Zero under trees, on built-up land and on water (ESA WorldCover 10, 50, 80)."""
    s = p["slope_membership"]
    lo, hi = p["elevation_ramp_m"]["value"]
    ms = 1.0 / (1.0 + np.abs((slope - s["c"]) / s["a"]) ** (2 * s["b"]))
    me = np.clip((dem - lo) / (hi - lo), 0, 1)
    least = np.minimum(ms, me)
    idx = (1 - least) * least + least * (ms + me) / 2.0
    idx = np.where(np.isin(landcover, [10, 50, 80]) | np.isnan(dem), 0.0, idx)
    return np.nan_to_num(idx, nan=0.0).astype(np.float32)


def avalanche_paths(dem, slope, landcover, cs, p, eps):
    """Codes 0 none, 1 smaller path, 2 main path, with the release mask and the routed release area in km2.

    The satellite evidence only shows large deposits from high ground, so settings fitted to it miss short slopes low in the
    valley. Code 1 therefore also takes every open slope of release steepness above a low height limit (all_slopes)."""
    filled, order, _, _ = lstk.hydrology(dem, cs, eps)
    idx = release_index(dem, slope, landcover, p)
    rel = idx >= p["min_release_index"]["value"]
    angle, spread_exp = p["travel_angle_deg"]["value"], p["spread_exponent"]["value"]
    m = routed_mass(filled, order, rel, cs, angle, spread_exp)
    s, low = p["slope_membership"], p["all_slopes"]["value"]
    ms = 1.0 / (1.0 + np.abs((slope - s["c"]) / s["a"]) ** (2 * s["b"]))
    every = (ms >= low["min_slope_membership"]) & (dem >= low["min_elevation_m"]) & ~np.isin(landcover, [10, 50, 80])
    m_all = routed_mass(filled, order, every, cs, angle, spread_exp)
    side = (m >= p["side_release_km2"]["value"]) | (m_all >= low["release_km2"])
    code = np.where(m >= p["main_release_km2"]["value"], 2, np.where(side, 1, 0)).astype(np.uint8)
    code[np.isnan(dem)] = 0
    return code, rel, m, idx
