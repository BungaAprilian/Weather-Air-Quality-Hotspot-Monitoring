"""CURAH HUJAN HARIAN dari NASA POWER (sumber ke-4) -> dasar perhitungan kejadian kekeringan."""
import time
from datetime import timedelta

import pandas as pd

from . import config
from .http_utils import ApiError, get_json


def _fetch_city(city, start, end):
    params = {"parameters": "PRECTOTCORR", "community": "AG", "format": "JSON",
              "latitude": city["lintang"], "longitude": city["bujur"],
              "start": start.strftime("%Y%m%d"), "end": end.strftime("%Y%m%d")}
    try:
        data = get_json(config.NASA_POWER_URL, params, timeout=120)
    except ApiError:                                    # tanggal akhir belum tersedia -> mundur seminggu
        params["end"] = (end - timedelta(days=7)).strftime("%Y%m%d")
        data = get_json(config.NASA_POWER_URL, params, timeout=120)
    series = data["properties"]["parameter"]["PRECTOTCORR"]
    df = pd.DataFrame({"tanggal": pd.to_datetime(list(series.keys()), format="%Y%m%d"),
                       "hujan_mm": pd.to_numeric(list(series.values()), errors="coerce")})
    df.loc[df["hujan_mm"] <= -990, "hujan_mm"] = float("nan")       # -999 = tidak ada data
    valid = df["hujan_mm"].notna()
    if valid.any():                                                # buang hari-hari kosong di ujung (data belum rilis)
        df = df[df["tanggal"] <= df.loc[valid, "tanggal"].max()]
    df["id_kota"] = city["id_kota"]
    return df


def fetch_rain(cities, start, end, progress=None):
    frames, failed = [], []
    for i, c in enumerate(cities, 1):
        try:
            frames.append(_fetch_city(c, start, end))
        except Exception as e:  # noqa: BLE001
            failed.append((c["kota"], str(e)[:160]))
        if progress:
            progress(i, len(cities))
        time.sleep(0.3)
    if not frames:
        raise RuntimeError(f"Semua kota gagal. Contoh galat: {failed[0][1] if failed else '-'}")
    return pd.concat(frames, ignore_index=True), failed
