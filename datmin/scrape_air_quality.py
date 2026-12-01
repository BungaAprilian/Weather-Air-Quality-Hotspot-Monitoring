"""KUALITAS UDARA per kota dari Open-Meteo Air Quality (data per jam, diringkas menjadi per HARI)."""
import pandas as pd

from . import config
from .http_utils import ApiError, get_json, open_meteo_limiter
from .scrape_common import fetch_in_batches

HOURLY = {"pm2_5": "pm25", "pm10": "pm10", "nitrogen_dioxide": "no2", "sulphur_dioxide": "so2",
          "carbon_monoxide": "co", "ozone": "o3", "us_aqi": "aqi"}


def _call(batch, start, end):
    params = {"latitude": ",".join(str(c["lintang"]) for c in batch),
              "longitude": ",".join(str(c["bujur"]) for c in batch),
              "hourly": ",".join(HOURLY), "timezone": "Asia/Jakarta",
              "start_date": start.isoformat(), "end_date": end.isoformat()}
    days = (end - start).days + 1
    weight = len(batch) * max(1.0, days / 14) * 0.7
    try:
        data = get_json(config.OPEN_METEO_AIR_URL, params, limiter=open_meteo_limiter, weight=weight)
    except ApiError:
        # cadangan: bila rentang tanggal ditolak, ambil maksimum 92 hari terakhir
        for k in ("start_date", "end_date"):
            params.pop(k)
        params.update(past_days=min(92, days), forecast_days=1)
        data = get_json(config.OPEN_METEO_AIR_URL, params, limiter=open_meteo_limiter, weight=weight)
    return data if isinstance(data, list) else [data]


def _parse(payload, city):
    h = payload["hourly"]
    df = pd.DataFrame({"t": pd.to_datetime(h["time"])})
    for api, local in HOURLY.items():
        df[local] = pd.to_numeric(pd.Series(h.get(api)), errors="coerce") if h.get(api) is not None else float("nan")
    now = pd.Timestamp(config.now_wib().replace(tzinfo=None))
    df = df[df["t"] <= now]                                  # jangan pakai jam yang belum terjadi
    df["tanggal"] = df["t"].dt.normalize()
    g = df.groupby("tanggal")
    out = pd.DataFrame({"pm25": g["pm25"].mean(), "pm10": g["pm10"].mean(), "no2": g["no2"].mean(),
                        "so2": g["so2"].mean(), "co": g["co"].mean(), "o3": g["o3"].mean(),
                        "aqi_rata": g["aqi"].mean(), "aqi_maks": g["aqi"].max(),
                        "jam_data": g["aqi"].count()}).reset_index()
    out["id_kota"] = city["id_kota"]
    return out


def fetch_air_quality(cities, start, end, progress=None):
    return fetch_in_batches(cities, config.AIR_BATCH, lambda b: _call(b, start, end), _parse, progress)
