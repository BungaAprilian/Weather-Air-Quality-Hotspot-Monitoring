"""
DATA WRANGLING: pembersihan data SEBELUM disimpan ke Parquet.

Tiap fungsi clean_* menerima DataFrame hasil scraping dan mengembalikan (DataFrame bersih, statistik).

Langkah (urut):
  1. Standarisasi tipe   : tanggal -> datetime, angka -> numerik (gagal = kosong)
  2. Validasi rentang    : nilai mustahil secara fisik -> kosong (bukan membuang baris)
  3. Validasi kunci      : baris tanpa kota/tanggal dibuang
  4. Deduplikasi         : satu baris per kunci alami
  5. Pelengkapan         : celah pendek (<= 2 hari) diisi interpolasi linear per kota
  6. Kolom turunan       : kategori udara, tingkat keyakinan titik panas, tanggal WIB
"""
import numpy as np
import pandas as pd

from . import config

RANGES = {
    "cuaca": {"suhu_rata": (-10, 50), "suhu_maks": (-10, 55), "suhu_min": (-10, 50), "hujan_mm": (0, 1000),
              "kelembapan_rata": (0, 100), "angin_maks_kmj": (0, 300)},
    "udara": {"pm25": (0, 1000), "pm10": (0, 2000), "no2": (0, 2000), "so2": (0, 2000), "co": (0, 50000),
              "o3": (0, 1000), "aqi_rata": (0, 500), "aqi_maks": (0, 500)},
    "titik_panas": {"frp_mw": (0, 5000), "suhu_api_k": (200, 500)},
    "hujan": {"hujan_mm": (0, 1500)},
}
IMPUTE_LIMIT_DAYS = 2
INDONESIA_LAT = (-11.5, 6.5)
INDONESIA_LON = (94.5, 141.5)
KEYAKINAN = {"l": ("rendah", 30), "n": ("sedang", 60), "h": ("tinggi", 90)}


def _stats(n_in):
    return {"baris_masuk": n_in, "baris_keluar": 0, "duplikat": 0, "tidak_valid": 0, "di_luar_rentang": 0, "diimputasi": 0}


def _numeric(df, cols):
    for c in cols:
        if c in df:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def _ranges(df, table, st):
    for col, (lo, hi) in RANGES[table].items():
        if col in df:
            bad = df[col].notna() & ((df[col] < lo) | (df[col] > hi))
            st["di_luar_rentang"] += int(bad.sum())
            df.loc[bad, col] = np.nan
    return df


def _impute(df, cols, st, limit=IMPUTE_LIMIT_DAYS):
    df = df.sort_values(["id_kota", "tanggal"]).reset_index(drop=True)
    for col in cols:
        before = int(df[col].isna().sum())
        df[col] = df.groupby("id_kota")[col].transform(
            lambda s: s.interpolate(method="linear", limit=limit, limit_area="inside"))
        st["diimputasi"] += before - int(df[col].isna().sum())
    return df


def aqi_category(aqi: pd.Series) -> pd.Series:
    """US AQI -> kategori (Baik / Sedang / Tidak sehat / Sangat tidak sehat / Berbahaya)."""
    edges = [-np.inf] + [hi for hi, _ in config.AQI_CATEGORIES[:-1]] + [np.inf]
    cat = pd.cut(aqi.round(0), bins=edges, labels=config.AQI_ORDER, right=True)
    return cat.astype(object).where(aqi.notna(), None)


def clean_cuaca(df):
    st = _stats(len(df))
    if df.empty:
        return df, st
    df = df.copy()
    df["tanggal"] = pd.to_datetime(df["tanggal"], errors="coerce")
    df = _numeric(df, list(RANGES["cuaca"]) + ["id_kota"])
    n0 = len(df)
    df = df.dropna(subset=["id_kota", "tanggal"])
    st["tidak_valid"] += n0 - len(df)
    df = _ranges(df, "cuaca", st)
    n0 = len(df)
    df = df.drop_duplicates(subset=["id_kota", "tanggal"], keep="first")
    st["duplikat"] = n0 - len(df)
    df = _impute(df, ["suhu_rata", "suhu_maks", "suhu_min", "kelembapan_rata", "angin_maks_kmj"], st)
    measures = ["suhu_rata", "suhu_maks", "suhu_min", "hujan_mm", "kelembapan_rata", "angin_maks_kmj"]
    n0 = len(df)
    df = df.dropna(subset=measures, how="all")           # hari tanpa satu pun pengukuran (mis. belum tersedia)
    st["tidak_valid"] += n0 - len(df)
    st["baris_keluar"] = len(df)
    return df.reset_index(drop=True), st


def clean_udara(df):
    st = _stats(len(df))
    if df.empty:
        return df, st
    df = df.copy()
    df["tanggal"] = pd.to_datetime(df["tanggal"], errors="coerce")
    df = _numeric(df, list(RANGES["udara"]) + ["id_kota", "jam_data"])
    n0 = len(df)
    df = df.dropna(subset=["id_kota", "tanggal"])
    st["tidak_valid"] += n0 - len(df)
    df = _ranges(df, "udara", st)
    n0 = len(df)
    df = df.drop_duplicates(subset=["id_kota", "tanggal"], keep="last")
    st["duplikat"] = n0 - len(df)
    df = _impute(df, ["pm25", "pm10", "no2", "so2", "co", "o3", "aqi_rata", "aqi_maks"], st)
    n0 = len(df)
    df = df.dropna(subset=["aqi_rata", "pm25"], how="all")
    st["tidak_valid"] += n0 - len(df)
    df["kategori"] = aqi_category(df["aqi_rata"])
    df["jam_data"] = df["jam_data"].fillna(0).astype("int8")
    st["baris_keluar"] = len(df)
    return df.reset_index(drop=True), st


def clean_titik_panas(df):
    st = _stats(len(df))
    if df.empty:
        return df, st
    df = df.copy()
    df["waktu_utc"] = pd.to_datetime(df["waktu_utc"], errors="coerce")
    df = _numeric(df, ["lintang", "bujur", "suhu_api_k", "frp_mw", "id_kota"])
    n0 = len(df)
    df = df.dropna(subset=["waktu_utc", "lintang", "bujur", "id_kota"])
    df = df[df["lintang"].between(*INDONESIA_LAT) & df["bujur"].between(*INDONESIA_LON) & (df["id_kota"] > 0)]
    st["tidak_valid"] += n0 - len(df)
    df = _ranges(df, "titik_panas", st)
    raw = df["keyakinan"].astype("string").str.strip().str.lower()
    num = pd.to_numeric(raw, errors="coerce")
    label = raw.map({k: v[0] for k, v in KEYAKINAN.items()})
    score = raw.map({k: v[1] for k, v in KEYAKINAN.items()}).astype("Float64")
    # cadangan bila sumber memberi angka 0-100 (produk MODIS)
    nv = num.to_numpy(dtype=float, na_value=np.nan)
    fallback = np.select([nv >= 80, nv >= 30, nv >= 0], ["tinggi", "sedang", "rendah"], default="")
    label = label.fillna(pd.Series(np.where(fallback == "", None, fallback), index=df.index, dtype="object"))
    score = score.fillna(num.astype("Float64"))
    df["keyakinan"] = label.astype(object)
    df["skor_keyakinan"] = score.fillna(0).astype("int16")
    sm = df["siang_malam"].astype("string").str.strip().str.upper()
    df["siang_malam"] = sm.map({"D": "Siang", "N": "Malam"}).astype(object)
    df["tanggal"] = (df["waktu_utc"] + pd.Timedelta(hours=7)).dt.normalize()     # UTC -> WIB
    n0 = len(df)
    df = df.drop_duplicates(subset=["waktu_utc", "lintang", "bujur"], keep="first")
    st["duplikat"] = n0 - len(df)
    st["baris_keluar"] = len(df)
    return df.reset_index(drop=True), st


def clean_hujan(df):
    st = _stats(len(df))
    if df.empty:
        return df, st
    df = df.copy()
    df["tanggal"] = pd.to_datetime(df["tanggal"], errors="coerce")
    df = _numeric(df, ["id_kota", "hujan_mm"])
    n0 = len(df)
    df = df.dropna(subset=["id_kota", "tanggal"])
    st["tidak_valid"] += n0 - len(df)
    df = _ranges(df, "hujan", st)
    n0 = len(df)
    df = df.drop_duplicates(subset=["id_kota", "tanggal"], keep="last")
    st["duplikat"] = n0 - len(df)
    st["baris_keluar"] = len(df)
    return df.sort_values(["id_kota", "tanggal"]).reset_index(drop=True), st
