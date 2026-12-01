"""
Konfigurasi utama. Semua pengaturan yang mungkin ingin Anda ubah ada di sini.

Empat sumber data = empat database DuckDB (semuanya gratis, periode waktu SAMA: 365 hari terakhir):
  udara.duckdb       <- Open-Meteo Air Quality (CAMS)    PM2.5, PM10, gas, indeks AQI   per kota per HARI
  cuaca.duckdb       <- Open-Meteo (arsip + prakiraan)   suhu, hujan, kelembapan, angin per kota per HARI
  titik_panas.duckdb <- NASA FIRMS (satelit VIIRS)       deteksi titik panas di dalam batas kota
  kekeringan.duckdb  <- NASA POWER (curah hujan harian)  jumlah kejadian kekeringan per kota per TAHUN
Keempatnya digabung menjadi lake.duckdb (opsional: dipublikasikan ke MotherDuck).
"""
import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path):
    """Baca berkas .env sederhana (BARIS: NAMA=nilai). Variabel yang sudah ada di terminal tidak ditimpa."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")
PKG_DATA = Path(__file__).resolve().parent / "data"

# ------------------------------------------------------------------ penyimpanan
# Semua database ada di folder ini (bisa diubah lewat env DATMIN_DATA_DIR).
DATA_DIR = Path(os.environ.get("DATMIN_DATA_DIR", ROOT / "data"))
SOURCE_DBS = ("udara", "cuaca", "titik_panas", "kekeringan")     # 4 database sumber
LAKE_DB = "lake"                                                # gabungan keempatnya
MOTHERDUCK_DB = os.environ.get("MOTHERDUCK_DB", "datmin_lake")  # nama database di MotherDuck (opsional)

# ------------------------------------------------------------------ waktu
WIB = timezone(timedelta(hours=7))          # semua tanggal memakai WIB agar seragam
WINDOW_DAYS = 365                           # "1 tahun terakhir" dihitung mundur dari HARI INI (inklusif)
DROUGHT_LOOKBACK_DAYS = 90                  # hujan tambahan sebelum jendela, agar hitungan hari kering tidak terpotong


def now_wib() -> datetime:
    return datetime.now(WIB)


def today_wib() -> date:
    return now_wib().date()


def window(today: date | None = None) -> tuple[date, date]:
    """(tanggal_awal, tanggal_akhir) = 365 hari terakhir sampai hari ini."""
    end = today or today_wib()
    return end - timedelta(days=WINDOW_DAYS - 1), end


# ------------------------------------------------------------------ kota
def load_cities() -> list[dict]:
    with open(PKG_DATA / "kota.json", encoding="utf-8") as f:
        return json.load(f)


CITIES = load_cities()                      # 94 kota di seluruh Indonesia

# ------------------------------------------------------------------ API
USER_AGENT = "datmin-dashboard/2.0 (proyek kuliah; data lingkungan kota Indonesia)"
REQUEST_TIMEOUT = 60
MAX_RETRIES = 4

OPEN_METEO_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
OPEN_METEO_AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
NASA_POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
FIRMS_AREA_URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"

# Batas kerja Open-Meteo (gratis): ~600 "bobot"/menit. Kita tahan di bawahnya.
OPEN_METEO_WEIGHT_PER_MIN = 450
WEATHER_BATCH = 8                           # jumlah kota per permintaan
AIR_BATCH = 4
ARCHIVE_LAG_DAYS = 7                        # arsip ERA5 tertinggal beberapa hari -> sisanya dari prakiraan

# NASA FIRMS: daftar gratis di https://firms.modaps.eosdis.nasa.gov/api/map_key/
FIRMS_MAP_KEY = os.environ.get("FIRMS_MAP_KEY", "")
FIRMS_BBOX = (94.5, -11.5, 141.5, 6.5)      # west,south,east,north = seluruh Indonesia
FIRMS_SOURCE_ARCHIVE = "VIIRS_SNPP_SP"      # data standar (arsip, tertunda beberapa bulan)
FIRMS_SOURCE_NRT = "VIIRS_SNPP_NRT"         # data hampir real-time (beberapa bulan terakhir)
FIRMS_NRT_DAYS = 120                        # NRT hanya diminta untuk rentang sejauh ini
FIRMS_CHUNK_DAYS = 5                        # batas API per permintaan (FIRMS: 1-5 hari)

# ------------------------------------------------------------------ kekeringan
# Mengikuti klasifikasi "Hari Tanpa Hujan" (HTH) BMKG:
#   hari tanpa hujan = curah hujan < 1 mm/hari
#   21-30 hari berturut-turut = panjang | 31-60 = sangat panjang | > 60 = kekeringan ekstrem
DRY_DAY_MM = 1.0
DROUGHT_MIN_DAYS = 21                       # rentetan hari kering sepanjang ini = 1 kejadian kekeringan
DROUGHT_SEVERE_DAYS = 31
DROUGHT_EXTREME_DAYS = 61

# ------------------------------------------------------------------ kategori udara
# Skala US AQI dengan nama kategori seperti ISPU Indonesia.
AQI_CATEGORIES = [                          # (batas atas, nama)
    (50, "Baik"),
    (100, "Sedang"),
    (200, "Tidak sehat"),
    (300, "Sangat tidak sehat"),
    (float("inf"), "Berbahaya"),
]
AQI_ORDER = [name for _, name in AQI_CATEGORIES]
WHO_PM25_DAILY = 15                         # pedoman harian WHO 2021 (µg/m³)

# ------------------------------------------------------------------ update otomatis
# Selang minimal (menit) antar pembaruan tiap sumber saat mode LIVE berjalan.
REFRESH_MINUTES = {"udara": 60, "titik_panas": 60, "cuaca": 180, "kekeringan": 720}
SOURCES = ("udara", "cuaca", "titik_panas", "kekeringan")
OVERLAP_DAYS = {"udara": 2, "cuaca": 3, "titik_panas": 2, "kekeringan": 10}   # tumpang tindih saat melanjutkan
