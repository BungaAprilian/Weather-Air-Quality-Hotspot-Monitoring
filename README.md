# Pantau Lingkungan Indonesia

Dashboard **kualitas udara, cuaca, titik panas (hotspot), dan kekeringan** di **94 kota** Indonesia.
Empat sumber data, masing-masing satu database DuckDB, digabung menjadi satu **data lake** (opsional: **MotherDuck**).
Periode waktu **sama** untuk semua: **365 hari terakhir sampai hari ini**, diperbarui otomatis (LIVE).

```
 udara.duckdb ───────┐   harian
 cuaca.duckdb ───────┤   harian        ATTACH            ┌→ lake_parquet/*.parquet
 titik_panas.duckdb ─┼───────────────→ lake.duckdb ──────┤
 kekeringan.duckdb ──┘   TAHUNAN         (id_kota,       └→ MotherDuck (opsional)
                                          tanggal)
```

## Menjalankan

```bash
pip install -r requirements.txt
python -m streamlit run app/streamlit_app.py       # atau ./run.sh  /  run.bat  (jalankan dari folder proyek)
```
Kunci dibaca otomatis dari berkas **`.env`** di folder proyek (lihat `.env.example`); variabel yang diset di terminal tetap diutamakan.
**Jangan unggah `.env` ke GitHub** (sudah ada di `.gitignore`).

Pertama kali dibuka, dashboard **mengambil data 1 tahun sendiri** (±10-20 menit, ada layar progres), lalu memperbarui data di latar belakang.
**Kunci FIRMS** (gratis, hanya untuk titik panas): <https://firms.modaps.eosdis.nasa.gov/api/map_key/>. Tanpa kunci, tiga sumber lain tetap berjalan.

## Empat database + lake

| Database | Sumber | Periode | Tabel |
|---|---|---|---|
| `udara.duckdb` | Open-Meteo Air Quality (CAMS) | **harian** | `kota`, `udara` |
| `cuaca.duckdb` | Open-Meteo (arsip ERA5 + prakiraan) | **harian** | `kota`, `cuaca` |
| `titik_panas.duckdb` | NASA FIRMS (VIIRS) | **harian** (1 baris per deteksi) | `kota`, `titik_panas` |
| `kekeringan.duckdb` | NASA POWER (curah hujan) | **tahunan** | `kota`, `hujan_harian`, `kejadian_kekeringan`, `kekeringan_tahunan` |
| `lake.duckdb` | gabungan keempatnya | - | semua tabel + view `harian_kota`, `tahunan_kota` |

* **Kekeringan = tahunan.** `kekeringan_tahunan` berisi **jumlah kejadian per kota dalam 1 tahun**; `kejadian_kekeringan` mencatat tiap kejadian
  (mulai, selesai, lama). Satu kejadian = 21 hari berturut-turut dengan hujan < 1 mm (klasifikasi Hari Tanpa Hujan BMKG).
  `hujan_harian` hanya dasar hitungan dan tidak ditampilkan di dashboard.
* **Keterkaitan antar-database** lewat `id_kota` (semua) dan `tanggal` (data harian). Contoh langsung di DuckDB:
  ```sql
  ATTACH 'data/udara.duckdb' AS u (READ_ONLY);
  ATTACH 'data/kekeringan.duckdb' AS k (READ_ONLY);
  SELECT kt.kota, y.kejadian, ROUND(AVG(a.aqi_rata)) AS aqi
  FROM k.kekeringan_tahunan y
  JOIN u.udara a USING (id_kota)
  JOIN u.kota kt USING (id_kota)
  GROUP BY kt.kota, y.kejadian ORDER BY y.kejadian DESC, aqi DESC LIMIT 10;
  -- atau, lebih singkat, lewat view di lake:
  SELECT kota, kejadian_kekeringan, titik_panas, ROUND(aqi_rata) FROM tahunan_kota ORDER BY 2 DESC LIMIT 10;
  ```
* Setiap database memuat salinan kecil `kota` agar bisa berdiri sendiri. Skema lengkap & arti kolom: `datmin/schema.py` (juga di halaman *Data & Info*).
* `data/lake_parquet/` berisi salinan Parquet semua tabel lake (untuk alat lain).

## Dashboard (satu halaman per database)

| Menu | Database | Isi |
|---|---|---|
| Kualitas Udara | udara | peta kategori, 10 kota terburuk, detail & tren harian satu kota, peringkat |
| Cuaca | cuaca | suhu, hujan, kelembapan, angin; kota terpanas/terbasah |
| Titik Panas | titik_panas | peta kota (warna = kategori udara, ukuran = jumlah titik panas **di dalam kota**), peringkat, tren harian |
| Kekeringan | kekeringan | jumlah kejadian setahun per kota, peta, rincian kejadian |
| Gabungan | lake | 3 data harian berdampingan untuk satu kota; hubungan kemarau panjang ↔ titik panas antar kota |
| Data & Info | semua | status tiap database, tabel + unduh CSV, SQL di lake |

## Live updating

* Thread latar belakang (`datmin/live.py`) berjalan bersama dashboard (matikan: `DATMIN_LIVE=0`).
  Jadwal: udara & titik panas tiap 60 menit, cuaca 3 jam, kekeringan 12 jam; gagal → coba lagi 15 menit. Setelah itu **lake diperbarui** (dan MotherDuck bila token ada).
* Pembaruan **lanjut dari data terakhir** dan jendela 365 hari ikut bergeser. Dashboard memeriksa data tiap 20 detik dan memuat ulang sendiri.
* **Aturan DuckDB:** satu berkas hanya boleh ditulis satu proses. Jangan menjalankan `python -m datmin.pipeline` saat dashboard terbuka (akan ditolak kecuali `--force`).
* Tanpa dashboard: `python -m datmin.live` (server) atau `python -m datmin.pipeline` (sekali jalan; `--full`, `--only udara`, `--cities 8 --days 60`).
* GitHub Actions (`.github/workflows/update-data.yml`): memperbarui tiap 6 jam dan menerbitkan ke MotherDuck (secret `FIRMS_MAP_KEY`, `MOTHERDUCK_TOKEN`).

## Catatan & keterbatasan

* **Belum diuji dengan API asli.** Pengembangan dilakukan di lingkungan tanpa akses ke Open-Meteo / NASA; seluruh alur diuji dengan respons tiruan berformat sama dengan dokumentasi API.
  **Publikasi MotherDuck belum pernah dijalankan** (butuh token). Bila ada galat, statusnya muncul di *Data & Info*.
* **Jakarta = 1 titik** (5 kota administrasi digabung). **Batas kota:** 70 kota memakai poligon resmi, 24 kota memakai lingkaran seluas kota (poligon sumber rusak / memuat laut) - lihat `scripts/build_city_data.py`.
* **Data model, bukan sensor:** AQI (CAMS), hujan (ERA5 / NASA POWER) adalah estimasi model/satelit. Kekeringan di sini meteorologis, bukan penetapan bencana resmi.
* **Batas API gratis:** Open-Meteo ±600 permintaan berbobot/menit; pengambilan pertama sengaja diperlambat. Gunakan sesuai ketentuan non-komersial.

## Tampilan & navigasi

* Saat dibuka, aplikasi menampilkan **Beranda** (hero hutan, empat kategori, tentang aplikasi, sumber data) **tanpa sidebar**.
  Tombol **Buka Dashboard** (atau salah satu kartu kategori) masuk ke dashboard; **sidebar** muncul dengan enam halaman:
  Kualitas Udara · Cuaca · Titik Panas · Kekeringan · Gabungan · Data & Info, plus tombol **Beranda** untuk kembali.
* Angka/status di Beranda hanya dibaca dari status pembaruan data (`data/_meta/status.json`); bila belum ada, yang tampil hanya informasi kategori.
* Gambar hero: `app/assets/forest_hero.png` (sumber). Aplikasi memakai versi ringan `forest_hero_web.jpg` bila ada; bila kedua gambar hilang, dipakai latar gradien hijau.

## Struktur

```
app/streamlit_app.py   titik masuk: pengarah Beranda/Dashboard + enam halaman dashboard
app/home.py            Beranda (landing page)          app/sidebar.py     sidebar dashboard
app/nav.py             state & callback navigasi       app/livestatus.py  status data & panel LIVE
app/theme.py           palet, pemuat CSS, komponen UI  app/icons.py       ikon garis (CSS mask)
app/assets/            forest_hero.png, forest_hero_web.jpg, forest_thumb.jpg, css/{base,dashboard,landing}.css
datmin/   config · schema · store (DuckDB) · lake · scrape_* · wrangle · drought · geo · pipeline · live
datmin/data/           kota.json, batas_kota.json         scripts/build_city_data.py   pembangun data kota
tests/                 uji dengan API tiruan:  pip install -r requirements-dev.txt && pytest
```
Atribusi: Open-Meteo.com (CC BY 4.0) · NASA FIRMS/LANCE · NASA POWER · data wilayah Kemendagri via github.com/cahyadsn/wilayah.
