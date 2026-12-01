"""Geospasial: menentukan sebuah titik berada di dalam batas wilayah KOTA yang mana (tanpa 'kota terdekat')."""
import json
from functools import lru_cache

import numpy as np

from . import config


@lru_cache(maxsize=1)
def _boundaries():
    """[(id_kota, [cincin Nx2 (lintang, bujur)], (lat_min, lat_max, lon_min, lon_max)), ...]"""
    with open(config.PKG_DATA / "batas_kota.json", encoding="utf-8") as f:
        raw = json.load(f)
    out = []
    for cid, rings in raw.items():
        arrs = [np.asarray(r, dtype=float) for r in rings]
        if not arrs:
            continue
        allp = np.vstack(arrs)
        out.append((int(cid), arrs, (allp[:, 0].min(), allp[:, 0].max(), allp[:, 1].min(), allp[:, 1].max())))
    return out


def _in_ring(py, px, ring):
    """Uji 'ray casting' untuk banyak titik sekaligus terhadap satu cincin poligon."""
    y, x = ring[:, 0], ring[:, 1]
    inside = np.zeros(len(py), dtype=bool)
    j = len(ring) - 1
    for i in range(len(ring)):
        yi, xi, yj, xj = y[i], x[i], y[j], x[j]
        if yi != yj:
            cond = ((yi > py) != (yj > py)) & (px < (xj - xi) * (py - yi) / (yj - yi) + xi)
            inside ^= cond
        j = i
    return inside


def assign_city(lat, lon) -> np.ndarray:
    """id_kota untuk tiap titik yang jatuh DI DALAM batas kota; 0 bila tidak di kota mana pun."""
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    result = np.zeros(len(lat), dtype=np.int32)
    for cid, rings, (la0, la1, lo0, lo1) in _boundaries():
        cand = np.where((result == 0) & (lat >= la0) & (lat <= la1) & (lon >= lo0) & (lon <= lo1))[0]
        if cand.size == 0:
            continue
        hit = np.zeros(cand.size, dtype=bool)
        for ring in rings:
            hit |= _in_ring(lat[cand], lon[cand], ring)
        result[cand[hit]] = cid
    return result
