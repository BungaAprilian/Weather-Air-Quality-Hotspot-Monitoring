"""
CUACA HARIAN per kota dari Open-Meteo.
  * Arsip (ERA5)   : data pengamatan ulang, tertinggal ~5 hari      -> sumber = "arsip"
  * Prakiraan      : model terbaru untuk hari-hari terakhir s.d. hari ini -> sumber = "prakiraan"
"""
from datetime import timedelta

import pandas as pd

from . import config
from .http_utils import get_json, open_meteo_limiter
from .scrape_common import fetch_in_batches

DAILY = {"temperature_2m_mean": "suhu_rata", "temperature_2m_max": "suhu_maks", "temperature_2m_min": "suhu_min",
         "precipitation_sum": "hujan_mm", "wind_speed_10m_max": "angin_maks_kmj"}


def _call(url, batch, start=None, end=None, past_days=None):
    params = {"latitude": ",".join(str(c["lintang"]) for c in batch),
              "longitude": ",".join(str(c["bujur"]) for c in batch),
              "daily": ",".join(DAILY), "hourly": "relative_humidity_2m", "timezone": "Asia/Jakarta"}
    if start:
        params.update(start_date=start.isoformat(), end_date=end.isoformat())
        days = (end - start).days + 1
    else:
        params.update(past_days=past_days, forecast_days=1)
        days = past_days + 1
    weight = len(batch) * max(1.0, days / 14)
    data = get_json(url, params, limiter=open_meteo_limiter, weight=weight)
    return data if isinstance(data, list) else [data]


def _parse(payload, city, tag):
    d = payload["daily"]
    df = pd.DataFrame({"tanggal": d["time"]})
    for api, local in DAILY.items():
        df[local] = d.get(api)
    h = payload.get("hourly") or {}
    if h.get("relative_humidity_2m"):
        hh = pd.DataFrame({"t": pd.to_datetime(h["time"]), "rh": h["relative_humidity_2m"]})
        rh = hh.groupby(hh["t"].dt.strftime("%Y-%m-%d"))["rh"].mean()
        df["kelembapan_rata"] = df["tanggal"].map(rh)
    else:
        df["kelembapan_rata"] = None
    df["id_kota"] = city["id_kota"]
    df["sumber"] = tag
    return df


def fetch_weather(cities, start, end, progress=None):
    """Return (DataFrame harian, daftar_gagal)."""
    today = config.today_wib()
    archive_end = min(end, today - timedelta(days=config.ARCHIVE_LAG_DAYS))
    frames, failed = [], []
    if start <= archive_end:
        df, f = fetch_in_batches(
            cities, config.WEATHER_BATCH,
            lambda b: _call(config.OPEN_METEO_ARCHIVE_URL, b, start, archive_end),
            lambda p, c: _parse(p, c, "arsip"),
            (lambda d, t: progress("arsip", d, t)) if progress else None)
        frames.append(df)
        failed += f
    recent_start = max(start, archive_end + timedelta(days=1))
    if recent_start <= end:
        back = min(92, (today - recent_start).days)
        df, f = fetch_in_batches(
            cities, config.WEATHER_BATCH,
            lambda b: _call(config.OPEN_METEO_FORECAST_URL, b, past_days=back),
            lambda p, c: _parse(p, c, "prakiraan"),
            (lambda d, t: progress("terbaru", d, t)) if progress else None)
        frames.append(df)
        failed += f
    out = pd.concat(frames, ignore_index=True)
    out = out[(pd.to_datetime(out["tanggal"]).dt.date >= start) & (pd.to_datetime(out["tanggal"]).dt.date <= end)]
    return out, failed
