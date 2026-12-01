"""
KEKERINGAN: dari curah hujan harian -> hitungan hari kering berturut-turut -> daftar kejadian -> JUMLAH PER TAHUN.

Aturan (mengacu klasifikasi Hari Tanpa Hujan BMKG):
  hari kering      = hujan < 1 mm
  KEJADIAN         = satu rentetan hari kering yang mencapai 21 hari
  status           = 21-30 hari: Kekeringan | 31-60: Kekeringan berat | >= 61: Kekeringan ekstrem
Kejadian dihitung pada tahun (jendela 365 hari) saat hari ke-21 tercapai.
"""
import numpy as np
import pandas as pd

from . import config


def status_of(streak):
    return np.select([streak >= config.DROUGHT_EXTREME_DAYS, streak >= config.DROUGHT_SEVERE_DAYS,
                      streak >= config.DROUGHT_MIN_DAYS],
                     ["Kekeringan ekstrem", "Kekeringan berat", "Kekeringan"], "Tidak ada")


def compute_daily(rain: pd.DataFrame) -> pd.DataFrame:
    """rain: id_kota, tanggal, hujan_mm  ->  + hari_kering, hari_kering_berturut, status."""
    rain = rain.copy()
    rain["tanggal"] = pd.to_datetime(rain["tanggal"])
    parts = []
    for cid, g in rain.sort_values("tanggal").groupby("id_kota"):
        full = g.set_index("tanggal")["hujan_mm"].reindex(pd.date_range(g["tanggal"].min(), g["tanggal"].max(), freq="D"))
        dry = (full < config.DRY_DAY_MM).fillna(False)          # hari tanpa data memutus rentetan (hitungan konservatif)
        streak = dry.astype(int).groupby((~dry).cumsum()).cumsum()
        d = pd.DataFrame({"id_kota": cid, "tanggal": full.index, "hujan_mm": full.values,
                          "hari_kering": dry.values, "hari_kering_berturut": streak.values})
        parts.append(d[d["hujan_mm"].notna()])
    if not parts:
        return pd.DataFrame()
    out = pd.concat(parts, ignore_index=True)
    out["status"] = status_of(out["hari_kering_berturut"])
    return out


def events(daily: pd.DataFrame, start, end) -> pd.DataFrame:
    """Daftar kejadian kekeringan (rentetan >= 21 hari) yang terdeteksi di dalam jendela [start, end]."""
    cols = ["id_kota", "mulai", "selesai", "lama_hari", "terdeteksi", "berlangsung", "status"]
    d = daily[daily["hari_kering_berturut"] >= config.DROUGHT_MIN_DAYS].copy()
    if d.empty:
        return pd.DataFrame(columns=cols)
    d["tanggal"] = pd.to_datetime(d["tanggal"])
    d["mulai"] = d["tanggal"] - pd.to_timedelta(d["hari_kering_berturut"] - 1, unit="D")
    g = d.groupby(["id_kota", "mulai"]).agg(selesai=("tanggal", "max"), lama_hari=("hari_kering_berturut", "max")).reset_index()
    g["terdeteksi"] = g["mulai"] + pd.Timedelta(days=config.DROUGHT_MIN_DAYS - 1)
    last = pd.to_datetime(daily["tanggal"]).groupby(daily["id_kota"]).max()
    g["berlangsung"] = g["selesai"] == g["id_kota"].map(last)
    g["status"] = status_of(g["lama_hari"])
    g = g[(g["terdeteksi"] >= pd.Timestamp(start)) & (g["terdeteksi"] <= pd.Timestamp(end))]
    return g[cols].sort_values(["id_kota", "mulai"]).reset_index(drop=True)


def yearly(daily: pd.DataFrame, ev: pd.DataFrame, start, end) -> pd.DataFrame:
    """Ringkasan 1 tahun per kota. `kejadian` = JUMLAH kejadian kekeringan dalam setahun."""
    d = daily.copy()
    d["tanggal"] = pd.to_datetime(d["tanggal"])
    w = d[(d["tanggal"] >= pd.Timestamp(start)) & (d["tanggal"] <= pd.Timestamp(end))].copy()
    w["dalam"] = w["hari_kering_berturut"] >= config.DROUGHT_MIN_DAYS
    w["hujan_hari"] = w["hujan_mm"] >= config.DRY_DAY_MM
    y = w.groupby("id_kota").agg(hari_kekeringan=("dalam", "sum"), hari_kering_terpanjang=("hari_kering_berturut", "max"),
                                 hujan_total_mm=("hujan_mm", "sum"), hari_hujan=("hujan_hari", "sum"),
                                 hari_data=("hujan_mm", "count"), periode_akhir=("tanggal", "max")).reset_index()
    y["kejadian"] = y["id_kota"].map(ev.groupby("id_kota").size() if len(ev) else {}).fillna(0).astype(int)
    y["periode_mulai"] = pd.Timestamp(start)
    y["status"] = status_of(y["hari_kering_terpanjang"])
    y["dihitung_pada"] = pd.Timestamp.now(tz="UTC").tz_localize(None)
    return y
