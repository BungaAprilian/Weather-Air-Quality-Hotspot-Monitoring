"""
Penyimpanan DuckDB: satu berkas .duckdb per sumber + lake.duckdb.

Aturan emas DuckDB: satu berkas hanya boleh dibuka oleh SATU proses penulis. Karena itu:
  * setiap akses membuka database sebentar lalu menutupnya (context manager `db(...)`),
  * di dalam satu proses, akses diserialkan dengan kunci (`_LOCK`) sehingga dashboard dan
    updater latar belakang tidak saling bertabrakan,
  * antar-proses (mis. menjalankan pipeline lewat terminal saat dashboard terbuka) ada ulang-coba otomatis.
"""
import hashlib
import json
import os
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

from . import config
from .schema import DB_TABLES, TABLES

_LOCK = threading.RLock()
_status_lock = threading.Lock()


def data_dir() -> Path:
    d = Path(os.environ.get("DATMIN_DATA_DIR", config.DATA_DIR))
    d.mkdir(parents=True, exist_ok=True)
    return d


def meta_dir() -> Path:
    d = data_dir() / "_meta"
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path(name: str) -> Path:
    return data_dir() / f"{name}.duckdb"


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ====================================================================== koneksi
def _connect(path: Path, tries=40):
    last = None
    for _ in range(tries):
        try:
            return duckdb.connect(str(path))
        except Exception as e:  # noqa: BLE001 - berkas sedang dikunci proses lain
            last = e
            if "lock" not in str(e).lower() and "conflict" not in str(e).lower():
                raise
            time.sleep(0.5)
    raise RuntimeError(f"Database {path.name} sedang dipakai proses lain: {last}")


@contextmanager
def db(name: str):
    """Buka database `name` (udara | cuaca | titik_panas | kekeringan | lake) lalu tutup otomatis."""
    with _LOCK:
        con = _connect(db_path(name))
        try:
            for t in DB_TABLES.get(name, []):
                con.execute(TABLES[t].ddl())
            yield con
        finally:
            con.close()


def init_store():
    for name in config.SOURCE_DBS:
        with db(name):
            pass
    with db(config.LAKE_DB):
        pass


# ====================================================================== tulis / baca
def _frame(table: str, df: pd.DataFrame) -> pd.DataFrame:
    t = TABLES[table]
    out = pd.DataFrame({n: (df[n] if n in df.columns else None) for n in t.names}, index=df.index)
    return out.reset_index(drop=True)


def upsert(name: str, table: str, df: pd.DataFrame) -> int:
    """Baris dengan kunci yang sama DIGANTI, baris baru ditambahkan."""
    if df is None or df.empty:
        return 0
    t = TABLES[table]
    data = _frame(table, df)
    with db(name) as con:
        con.register("incoming", data)
        con.execute(f"INSERT OR REPLACE INTO {table} SELECT {t.select_cast()} FROM incoming")
        con.unregister("incoming")
    return len(data)


def replace(name: str, table: str, df: pd.DataFrame):
    """Ganti SELURUH isi tabel."""
    t = TABLES[table]
    data = _frame(table, df) if df is not None and not df.empty else None
    with db(name) as con:
        con.execute(f"DELETE FROM {table}")
        if data is not None:
            con.register("incoming", data)
            con.execute(f"INSERT INTO {table} SELECT {t.select_cast()} FROM incoming")
            con.unregister("incoming")


def prune(name: str, table: str, col: str, keep_from) -> None:
    """Jendela bergulir: buang baris yang lebih tua dari `keep_from`."""
    with db(name) as con:
        con.execute(f"DELETE FROM {table} WHERE {col} < ?", [pd.Timestamp(keep_from).date()])


def read_df(name: str, sql: str, params=None) -> pd.DataFrame:
    with db(name) as con:
        return con.execute(sql, params or []).df()


# ====================================================================== MotherDuck (khusus pembacaan dashboard)
def _motherduck_token() -> str:
    """Ambil token dari environment atau .env proyek; jangan pernah mencetak token."""
    token = os.environ.get("MOTHERDUCK_TOKEN") or os.environ.get("motherduck_token")
    if not token:
        # Baca .env langsung agar tetap terdeteksi walau Streamlit dijalankan dari
        # working directory berbeda atau config sudah terimpor sebelum .env tersedia.
        env_file = config.ROOT / ".env"
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    if key.strip() in ("MOTHERDUCK_TOKEN", "motherduck_token"):
                        token = value.strip().strip('"').strip("'")
                        if token:
                            os.environ["MOTHERDUCK_TOKEN"] = token
                            break
    if not token:
        raise RuntimeError("MOTHERDUCK_TOKEN tidak ditemukan di environment atau .env proyek.")
    return token


def motherduck_configured() -> bool:
    """True bila token MotherDuck dapat dibaca dari environment atau .env."""
    try:
        return bool(_motherduck_token())
    except Exception:
        return False


def motherduck_read_df(sql: str, params=None) -> pd.DataFrame:
    """Baca query dari database proyek di MotherDuck; tidak mengubah koneksi DuckDB lokal."""
    import re

    name = re.sub(r"[^A-Za-z0-9_]", "_", config.MOTHERDUCK_DB)
    con = duckdb.connect(f"md:?motherduck_token={_motherduck_token()}")
    try:
        con.execute(f'USE "{name}"')
        return con.execute(sql, params or []).df()
    finally:
        con.close()


def motherduck_has_data() -> bool:
    """Periksa apakah tabel utama di MotherDuck sudah berisi data."""
    result = motherduck_read_df("SELECT COUNT(*) AS n FROM udara")
    return int(result.iloc[0]["n"]) > 0


def motherduck_data_version() -> str:
    """Sidik jari ringkas isi cloud untuk invalidasi cache Streamlit."""
    tables = ("udara", "cuaca", "titik_panas", "hujan_harian",
              "kejadian_kekeringan", "kekeringan_tahunan")
    parts = []
    for table in tables:
        row = motherduck_read_df(f"SELECT COUNT(*) AS n FROM {table}").iloc[0]
        parts.append((table, int(row["n"])))
    # Timestamp publikasi berubah setiap sinkronisasi, termasuk saat baris lama dikoreksi.
    status = read_status().get("sumber", {}).get("motherduck", {})
    parts.append(status.get("terakhir_sukses", ""))
    return hashlib.md5(repr(parts).encode()).hexdigest()[:12]


def coverage(name: str, table: str, col: str = "tanggal"):
    """(tanggal_awal, tanggal_akhir, jumlah_baris); None bila kosong."""
    with db(name) as con:
        lo, hi, n = con.execute(f"SELECT MIN({col}), MAX({col}), COUNT(*) FROM {table}").fetchone()
    return (pd.Timestamp(lo).date(), pd.Timestamp(hi).date(), int(n)) if n else None


def has_data() -> bool:
    try:
        c = coverage("udara", "udara")
        return bool(c and c[2] > 0)
    except Exception:  # noqa: BLE001
        return False


def data_version() -> str:
    """Sidik jari semua database. Berubah bila ada data baru -> dashboard memuat ulang."""
    items = []
    for name in (*config.SOURCE_DBS, config.LAKE_DB):
        for suffix in (".duckdb", ".duckdb.wal"):
            p = data_dir() / f"{name}{suffix}"
            if p.exists():
                st = p.stat()
                items.append((p.name, st.st_mtime_ns, st.st_size))
    return hashlib.md5(repr(items).encode()).hexdigest()[:12]


# ====================================================================== status & kunci updater
def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _replace_with_retry(src: Path, dst: Path, tries=8):
    for i in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.4)


def _write_json(path: Path, obj: dict):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    _replace_with_retry(tmp, path)


def read_status() -> dict:
    return _read_json(meta_dir() / "status.json")


def update_status(source: str | None = None, **fields):
    with _status_lock:
        st = read_status()
        if source:
            st.setdefault("sumber", {}).setdefault(source, {}).update(fields)
        else:
            st.setdefault("umum", {}).update(fields)
        _write_json(meta_dir() / "status.json", st)


def acquire_updater(stale_sec=180) -> bool:
    """Hanya SATU updater live yang boleh aktif. Kunci dianggap basi bila detaknya berhenti."""
    p = meta_dir() / "updater.json"
    cur = _read_json(p)
    if cur and cur.get("pid") != os.getpid():
        try:
            age = (utc_now() - datetime.fromisoformat(cur["detak"])).total_seconds()
        except Exception:  # noqa: BLE001
            age = 1e9
        if age < stale_sec:
            return False
    _write_json(p, {"pid": os.getpid(), "detak": utc_now().isoformat()})
    return True


def heartbeat():
    _write_json(meta_dir() / "updater.json", {"pid": os.getpid(), "detak": utc_now().isoformat()})


def release_updater():
    p = meta_dir() / "updater.json"
    if _read_json(p).get("pid") == os.getpid():
        try:
            p.unlink()
        except OSError:
            pass


def updater_alive(stale_sec=180) -> bool:
    cur = _read_json(meta_dir() / "updater.json")
    try:
        return (utc_now() - datetime.fromisoformat(cur["detak"])).total_seconds() < stale_sec
    except Exception:  # noqa: BLE001
        return False
