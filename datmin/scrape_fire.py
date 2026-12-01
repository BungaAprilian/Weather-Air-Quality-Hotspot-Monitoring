"""TITIK PANAS dari NASA FIRMS (satelit VIIRS). Hanya deteksi DI DALAM batas kota yang disimpan."""
import io
from datetime import timedelta

import pandas as pd

from . import config, geo
from .http_utils import ApiError, get_text


class MissingKey(RuntimeError):
    pass


def is_key_error(message: str) -> bool:
    """True hanya bila pesan FIRMS benar-benar soal kunci (bukan parameter lain seperti rentang hari)."""
    m = message.lower()
    if "day range" in m or "date" in m or "area" in m:
        return False
    return any(w in m for w in ("map_key", "mapkey", "api key", "api_key", "unauthor", "invalid key", "key is invalid", "not a valid key"))


def _chunk(source, d0, days):
    w, s, e, n = config.FIRMS_BBOX
    url = f"{config.FIRMS_AREA_URL}/{config.FIRMS_MAP_KEY}/{source}/{w},{s},{e},{n}/{days}/{d0.isoformat()}"
    text = get_text(url, timeout=120)
    if not text.strip():
        return pd.DataFrame()
    if not text.lstrip().lower().startswith("latitude"):
        raise ApiError(text.strip().splitlines()[0][:200])           # FIRMS membalas galat sebagai teks biasa
    df = pd.read_csv(io.StringIO(text))
    df["sumber"] = "VIIRS SNPP " + ("arsip" if source == config.FIRMS_SOURCE_ARCHIVE else "hampir real-time")
    return df


def fetch_hotspots(start, end, progress=None):
    """Return (DataFrame di dalam kota, daftar_gagal)."""
    key = config.FIRMS_MAP_KEY or __import__("os").environ.get("FIRMS_MAP_KEY", "")
    if not key:
        raise MissingKey("Kunci NASA FIRMS belum diisi. Daftar gratis di "
                         "https://firms.modaps.eosdis.nasa.gov/api/map_key/ lalu set env FIRMS_MAP_KEY.")
    config.FIRMS_MAP_KEY = key
    today = config.today_wib()
    jobs, d = [], start - timedelta(days=1)       # mundur 1 hari: tanggal UTC vs WIB
    while d <= end:
        days = min(config.FIRMS_CHUNK_DAYS, (end - d).days + 1)
        last = d + timedelta(days=days - 1)
        if d <= today - timedelta(days=30):
            jobs.append((config.FIRMS_SOURCE_ARCHIVE, d, days))
        if last >= today - timedelta(days=config.FIRMS_NRT_DAYS):
            jobs.append((config.FIRMS_SOURCE_NRT, d, days))
        d += timedelta(days=days)
    frames, failed = [], []
    for i, (src, d0, days) in enumerate(jobs, 1):
        try:
            frames.append(_chunk(src, d0, days))
        except ApiError as e:
            if is_key_error(str(e)):
                raise MissingKey(f"NASA FIRMS menolak kunci: {e}") from e
            failed.append((f"{src} {d0}", str(e)[:160]))
        except Exception as e:  # noqa: BLE001
            failed.append((f"{src} {d0}", str(e)[:160]))
        if progress:
            progress(i, len(jobs))
    frames = [f for f in frames if not f.empty]
    if not frames:
        if jobs and len(failed) == len(jobs):
            raise RuntimeError(f"Semua permintaan FIRMS gagal. Contoh galat: {failed[0][1]}")
        return pd.DataFrame(), failed
    raw = pd.concat(frames, ignore_index=True)
    raw["sumber"] = pd.Categorical(raw["sumber"], categories=["VIIRS SNPP arsip", "VIIRS SNPP hampir real-time"], ordered=True)
    raw = raw.sort_values("sumber").drop_duplicates(subset=["acq_date", "acq_time", "latitude", "longitude"], keep="first")
    raw["sumber"] = raw["sumber"].astype(str)
    hhmm = pd.to_numeric(raw["acq_time"], errors="coerce").fillna(0).astype(int).astype(str).str.zfill(4)
    out = pd.DataFrame({
        "waktu_utc": pd.to_datetime(raw["acq_date"].astype(str) + " " + hhmm.str[:2] + ":" + hhmm.str[2:], format="%Y-%m-%d %H:%M", errors="coerce"),
        "lintang": raw["latitude"], "bujur": raw["longitude"],
        "suhu_api_k": raw.get("bright_ti4", raw.get("brightness")), "frp_mw": raw.get("frp"),
        "keyakinan": raw["confidence"], "siang_malam": raw.get("daynight"), "sumber": raw["sumber"]})
    out["id_kota"] = geo.assign_city(out["lintang"], out["bujur"])
    out = out[out["id_kota"] > 0]                         # hanya yang berada di dalam kota
    return out, failed
