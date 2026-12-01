"""
SKEMA: definisi tabel di tiap database DuckDB (kolom, tipe, kunci, arti kolom).

  udara.duckdb        kota, udara                  udara     = 1 baris per kota per HARI
  cuaca.duckdb        kota, cuaca                  cuaca     = 1 baris per kota per HARI
  titik_panas.duckdb  kota, titik_panas            titik_panas = 1 baris per deteksi satelit di dalam kota
  kekeringan.duckdb   kota, hujan_harian,          hujan_harian = dasar hitungan (hujan per hari)
                      kejadian_kekeringan,         kejadian_kekeringan = daftar kejadian (mulai - selesai)
                      kekeringan_tahunan           kekeringan_tahunan = JUMLAH kejadian per kota per TAHUN
  lake.duckdb         semua tabel di atas + view gabungan: harian_kota, tahunan_kota

Setiap database memuat salinan kecil tabel `kota` agar bisa berdiri sendiri. Antar-database
disambungkan lewat `id_kota` (dan `tanggal` untuk data harian).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Table:
    name: str
    label: str
    grain: str
    columns: tuple          # ((nama, tipe DuckDB, arti), ...)
    key: tuple

    @property
    def names(self):
        return [c[0] for c in self.columns]

    @property
    def docs(self):
        return {c[0]: c[2] for c in self.columns}

    def ddl(self):
        cols = ",\n  ".join(f"{n} {t}" for n, t, _ in self.columns)
        return f"CREATE TABLE IF NOT EXISTS {self.name} (\n  {cols},\n  PRIMARY KEY ({', '.join(self.key)})\n)"

    def select_cast(self):
        return ", ".join(f"CAST({n} AS {t}) AS {n}" for n, t, _ in self.columns)


C = lambda *a: tuple(a)  # noqa: E731

TABLES = {t.name: t for t in [
    Table("kota", "Daftar kota", "1 baris = 1 kota", (
        C("id_kota", "SMALLINT", "Nomor kota (penghubung semua database)"), C("kode_wilayah", "VARCHAR", "Kode wilayah Kemendagri"),
        C("kota", "VARCHAR", "Nama kota"), C("provinsi", "VARCHAR", "Provinsi"), C("pulau", "VARCHAR", "Kelompok pulau"),
        C("lintang", "DOUBLE", "Garis lintang pusat kota (derajat)"), C("bujur", "DOUBLE", "Garis bujur pusat kota (derajat)"),
        C("penduduk", "INTEGER", "Jumlah penduduk")), ("id_kota",)),

    Table("udara", "Kualitas udara (harian)", "1 baris = 1 kota × 1 hari", (
        C("id_kota", "SMALLINT", "Nomor kota"), C("tanggal", "DATE", "Tanggal (WIB)"),
        C("pm25", "FLOAT", "PM2.5 - partikel halus (µg/m³)"), C("pm10", "FLOAT", "PM10 - partikel debu (µg/m³)"),
        C("no2", "FLOAT", "Nitrogen dioksida (µg/m³)"), C("so2", "FLOAT", "Sulfur dioksida (µg/m³)"),
        C("co", "FLOAT", "Karbon monoksida (µg/m³)"), C("o3", "FLOAT", "Ozon (µg/m³)"),
        C("aqi_rata", "FLOAT", "Indeks kualitas udara (AQI) rata-rata harian - makin kecil makin baik"),
        C("aqi_maks", "FLOAT", "AQI tertinggi pada hari itu"),
        C("kategori", "VARCHAR", "Baik / Sedang / Tidak sehat / Sangat tidak sehat / Berbahaya"),
        C("jam_data", "TINYINT", "Jumlah jam yang tercatat pada hari itu (maks. 24)"),
        C("diambil_pada", "TIMESTAMP", "Waktu data diambil (UTC)")), ("id_kota", "tanggal")),

    Table("cuaca", "Cuaca (harian)", "1 baris = 1 kota × 1 hari", (
        C("id_kota", "SMALLINT", "Nomor kota"), C("tanggal", "DATE", "Tanggal (WIB)"),
        C("suhu_rata", "FLOAT", "Suhu rata-rata (°C)"), C("suhu_maks", "FLOAT", "Suhu tertinggi (°C)"),
        C("suhu_min", "FLOAT", "Suhu terendah (°C)"), C("hujan_mm", "FLOAT", "Total curah hujan (mm)"),
        C("kelembapan_rata", "FLOAT", "Kelembapan udara rata-rata (%)"),
        C("angin_maks_kmj", "FLOAT", "Kecepatan angin tertinggi (km/jam)"),
        C("sumber", "VARCHAR", "arsip = pengamatan ulang, prakiraan = data terbaru"),
        C("diambil_pada", "TIMESTAMP", "Waktu data diambil (UTC)")), ("id_kota", "tanggal")),

    Table("titik_panas", "Titik panas (hotspot)", "1 baris = 1 deteksi satelit di dalam batas kota", (
        C("waktu_utc", "TIMESTAMP", "Waktu satelit mendeteksi (UTC)"), C("tanggal", "DATE", "Tanggal deteksi (WIB)"),
        C("id_kota", "SMALLINT", "Kota tempat titik panas berada (di dalam batas wilayah kota)"),
        C("lintang", "DOUBLE", "Garis lintang titik panas"), C("bujur", "DOUBLE", "Garis bujur titik panas"),
        C("suhu_api_k", "FLOAT", "Suhu kecerlangan (Kelvin)"),
        C("frp_mw", "FLOAT", "Daya radiasi api / FRP (megawatt) - makin besar makin intens"),
        C("keyakinan", "VARCHAR", "Tingkat keyakinan satelit: rendah / sedang / tinggi"),
        C("skor_keyakinan", "SMALLINT", "Keyakinan dalam angka (30/60/90)"), C("siang_malam", "VARCHAR", "Terdeteksi siang atau malam"),
        C("sumber", "VARCHAR", "Produk satelit (arsip standar atau hampir real-time)"),
        C("diambil_pada", "TIMESTAMP", "Waktu data diambil (UTC)")), ("waktu_utc", "lintang", "bujur")),

    Table("hujan_harian", "Hujan harian (dasar hitungan kekeringan)", "1 baris = 1 kota × 1 hari", (
        C("id_kota", "SMALLINT", "Nomor kota"), C("tanggal", "DATE", "Tanggal"), C("hujan_mm", "FLOAT", "Curah hujan harian (mm)"),
        C("hari_kering", "BOOLEAN", "Benar bila hujan kurang dari 1 mm"),
        C("hari_kering_berturut", "SMALLINT", "Sudah berapa hari berturut-turut tanpa hujan"),
        C("diambil_pada", "TIMESTAMP", "Waktu data diambil (UTC)")), ("id_kota", "tanggal")),

    Table("kejadian_kekeringan", "Daftar kejadian kekeringan", "1 baris = 1 kejadian (rentetan ≥ 21 hari tanpa hujan)", (
        C("id_kota", "SMALLINT", "Nomor kota"), C("mulai", "DATE", "Hari pertama tanpa hujan"),
        C("selesai", "DATE", "Hari terakhir tanpa hujan (atau data terbaru bila masih berlangsung)"),
        C("lama_hari", "SMALLINT", "Lama rentetan hari tanpa hujan"),
        C("terdeteksi", "DATE", "Tanggal saat rentetan mencapai 21 hari (kejadian dihitung)"),
        C("berlangsung", "BOOLEAN", "Benar bila masih berlangsung pada data terbaru"),
        C("status", "VARCHAR", "Kekeringan / Kekeringan berat / Kekeringan ekstrem")), ("id_kota", "mulai")),

    Table("kekeringan_tahunan", "Kekeringan (tahunan)", "1 baris = 1 kota, untuk 1 tahun terakhir", (
        C("id_kota", "SMALLINT", "Nomor kota"), C("periode_mulai", "DATE", "Awal periode (1 tahun)"),
        C("periode_akhir", "DATE", "Akhir periode (data terbaru)"),
        C("kejadian", "SMALLINT", "JUMLAH KEJADIAN kekeringan dalam setahun"),
        C("hari_kekeringan", "SMALLINT", "Jumlah hari dalam status kekeringan"),
        C("hari_kering_terpanjang", "SMALLINT", "Rentetan hari tanpa hujan terpanjang"),
        C("hujan_total_mm", "FLOAT", "Total hujan setahun (mm)"), C("hari_hujan", "SMALLINT", "Jumlah hari hujan (≥ 1 mm)"),
        C("hari_data", "SMALLINT", "Jumlah hari yang datanya tersedia"),
        C("status", "VARCHAR", "Status terparah: Tidak ada / Kekeringan / Kekeringan berat / Kekeringan ekstrem"),
        C("dihitung_pada", "TIMESTAMP", "Waktu perhitungan (UTC)")), ("id_kota",)),
]}

# tabel di tiap database sumber (semuanya memuat salinan kecil `kota`)
DB_TABLES = {
    "udara": ["kota", "udara"],
    "cuaca": ["kota", "cuaca"],
    "titik_panas": ["kota", "titik_panas"],
    "kekeringan": ["kota", "hujan_harian", "kejadian_kekeringan", "kekeringan_tahunan"],
}
DB_LABEL = {"udara": ("Kualitas udara", "harian"), "cuaca": ("Cuaca", "harian"),
            "titik_panas": ("Titik panas", "harian"), "kekeringan": ("Kekeringan", "tahunan")}
LAKE_VIEWS = {
    "harian_kota": ("Gabungan harian", "1 baris = 1 kota × 1 hari: udara + cuaca + jumlah titik panas",
                    {"id_kota": "Nomor kota", "kota": "Nama kota", "provinsi": "Provinsi", "tanggal": "Tanggal", "aqi_rata": "Indeks udara (AQI)",
                     "pm25": "PM2.5 (µg/m³)", "kategori": "Kategori udara", "suhu_rata": "Suhu rata-rata (°C)", "hujan_mm": "Hujan (mm)",
                     "titik_panas": "Jumlah titik panas di kota hari itu (tanpa keyakinan rendah)"}),
    "tahunan_kota": ("Gabungan tahunan", "1 baris = 1 kota: ringkasan 1 tahun dari keempat database",
                     {"id_kota": "Nomor kota", "kota": "Nama kota", "provinsi": "Provinsi", "pulau": "Pulau", "penduduk": "Penduduk",
                      "aqi_rata": "Rata-rata AQI setahun", "hari_tidak_sehat": "Hari dengan AQI di atas 100", "pm25_rata": "Rata-rata PM2.5",
                      "suhu_rata": "Suhu rata-rata (°C)", "hujan_total_mm": "Total hujan cuaca (mm)", "titik_panas": "Titik panas setahun",
                      "kejadian_kekeringan": "Jumlah kejadian kekeringan setahun", "hari_kering_terpanjang": "Hari tanpa hujan terpanjang",
                      "status_kekeringan": "Status kekeringan terparah"}),
}
