"""
DATA LAKE: menggabungkan 4 database sumber menjadi satu `lake.duckdb`.

  udara.duckdb ─┐
  cuaca.duckdb ─┤  ATTACH (hanya-baca)  →  lake.duckdb  →  (opsional) MotherDuck  +  salinan Parquet
  titik_panas.duckdb ┤                        │
  kekeringan.duckdb ─┘                        └─ view gabungan: harian_kota, tahunan_kota

Keterkaitan antar-database memakai `id_kota` (semua) dan `tanggal` (data harian).
"""
import os
import re
import time

import duckdb

from . import config, store
from .schema import DB_TABLES, TABLES

VIEW_HARIAN = """
CREATE OR REPLACE VIEW harian_kota AS
SELECT k.id_kota, k.kota, k.provinsi, d.tanggal, u.aqi_rata, u.pm25, u.kategori, c.suhu_rata, c.hujan_mm,
       COALESCE(p.n, 0) AS titik_panas
FROM kota k
CROSS JOIN (SELECT tanggal FROM udara UNION SELECT tanggal FROM cuaca) d
LEFT JOIN udara u ON u.id_kota = k.id_kota AND u.tanggal = d.tanggal
LEFT JOIN cuaca c ON c.id_kota = k.id_kota AND c.tanggal = d.tanggal
LEFT JOIN (SELECT id_kota, tanggal, COUNT(*) AS n FROM titik_panas WHERE keyakinan <> 'rendah' GROUP BY 1, 2) p
       ON p.id_kota = k.id_kota AND p.tanggal = d.tanggal
"""

VIEW_TAHUNAN = """
CREATE OR REPLACE VIEW tahunan_kota AS
SELECT k.id_kota, k.kota, k.provinsi, k.pulau, k.penduduk,
       u.aqi_rata, COALESCE(u.hari_tidak_sehat, 0) AS hari_tidak_sehat, u.pm25_rata,
       c.suhu_rata, c.hujan_total_mm,
       COALESCE(p.n, 0) AS titik_panas,
       COALESCE(d.kejadian, 0) AS kejadian_kekeringan, d.hari_kering_terpanjang, d.status AS status_kekeringan
FROM kota k
LEFT JOIN (SELECT id_kota, AVG(aqi_rata) AS aqi_rata, COUNT(*) FILTER (WHERE aqi_rata > 100) AS hari_tidak_sehat,
                  AVG(pm25) AS pm25_rata FROM udara GROUP BY 1) u ON u.id_kota = k.id_kota
LEFT JOIN (SELECT id_kota, AVG(suhu_rata) AS suhu_rata, SUM(hujan_mm) AS hujan_total_mm FROM cuaca GROUP BY 1) c ON c.id_kota = k.id_kota
LEFT JOIN (SELECT id_kota, COUNT(*) AS n FROM titik_panas WHERE keyakinan <> 'rendah' GROUP BY 1) p ON p.id_kota = k.id_kota
LEFT JOIN kekeringan_tahunan d ON d.id_kota = k.id_kota
"""


def refresh_lake() -> dict:
    """Bangun ulang isi lake dari 4 database sumber. Return ringkasan jumlah baris."""
    store.init_store()
    counts = {}
    with store._LOCK:
        con = store._connect(store.db_path(config.LAKE_DB))
        try:
            for src in config.SOURCE_DBS:
                con.execute(f"ATTACH '{store.db_path(src).as_posix()}' AS src_{src} (READ_ONLY)")
            con.execute("CREATE OR REPLACE TABLE kota AS SELECT * FROM src_udara.kota")
            for src, tables in DB_TABLES.items():
                for t in tables:
                    if t != "kota":
                        con.execute(f"CREATE OR REPLACE TABLE {t} AS SELECT * FROM src_{src}.{t}")
            con.execute(VIEW_HARIAN)
            con.execute(VIEW_TAHUNAN)
            for t in [*TABLES, "harian_kota", "tahunan_kota"]:
                counts[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for src in config.SOURCE_DBS:
                con.execute(f"DETACH src_{src}")
            out = store.data_dir() / "lake_parquet"            # salinan Parquet (untuk dibuka di alat lain)
            out.mkdir(exist_ok=True)
            for t in [*TABLES, "harian_kota", "tahunan_kota"]:
                con.execute(f"COPY (SELECT * FROM {t}) TO '{(out / (t + '.parquet')).as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)")
        finally:
            con.close()
    return counts


def publish_motherduck() -> str | None:
    """Publikasikan/sinkronkan lake lokal ke database proyek di MotherDuck.

    Database lain tidak disentuh. Jika database proyek sudah ada, hanya tabel proyek
    yang diganti dari snapshot lake lokal; view gabungan dibuat ulang setelahnya.
    """
    if not store.motherduck_configured():
        return None
    token = store._motherduck_token()

    name = re.sub(r"[^A-Za-z0-9_]", "_", config.MOTHERDUCK_DB)

    with store._LOCK:
        con = duckdb.connect(f"md:?motherduck_token={token}")
        try:
            databases = con.execute("SHOW DATABASES").fetchdf()
            existing = databases["database_name"].tolist()

            if name not in existing:
                con.execute(
                    f"ATTACH '{store.db_path(config.LAKE_DB).as_posix()}' AS lake_local"
                )
                con.execute(f"CREATE DATABASE {name} FROM lake_local")
            else:
                # Pilih hanya database proyek. Jangan pernah USE/DROP database lain.
                con.execute(f'USE "{name}"')
                con.execute(
                    f"ATTACH '{store.db_path(config.LAKE_DB).as_posix()}' AS lake_local"
                )
                for table in TABLES:
                    con.execute(
                        f"CREATE OR REPLACE TABLE {table} AS SELECT * FROM lake_local.{table}"
                    )
                # View gabungan dibangun ulang dari tabel cloud yang baru disinkronkan.
                con.execute(VIEW_HARIAN)
                con.execute(VIEW_TAHUNAN)
        finally:
            con.close()

    return name


def run_lake(log=print) -> bool:
    """Perbarui lake (+ MotherDuck). Mencatat status; tidak pernah melempar galat."""
    t0 = time.time()
    store.update_status("lake", status="berjalan", pesan="")
    try:
        counts = refresh_lake()
        store.update_status("lake", status="ok", terakhir_sukses=store.utc_now().isoformat(), pesan="",
                            catatan=f"{sum(v for k, v in counts.items() if k in TABLES):,} baris dari 4 database", baris=counts)
        log(f"[lake] diperbarui dalam {time.time() - t0:.1f} dtk")
    except Exception as e:  # noqa: BLE001
        store.update_status("lake", status="gagal", pesan=str(e)[:300])
        log(f"[lake] GAGAL - {e}")
        return False
    if store.motherduck_configured():
        try:
            name = publish_motherduck()
            store.update_status("motherduck", status="ok", terakhir_sukses=store.utc_now().isoformat(), pesan="", catatan=f"database '{name}'")
            log(f"[motherduck] terbit sebagai '{name}'")
        except Exception as e:  # noqa: BLE001
            store.update_status("motherduck", status="gagal", pesan=str(e)[:300])
            log(f"[motherduck] GAGAL - {e}")
    else:
        store.update_status("motherduck", status="nonaktif", pesan="Isi MOTHERDUCK_TOKEN untuk mengaktifkan")
    return True
