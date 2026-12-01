import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.fixture()
def lake(monkeypatch, tmp_path):
    monkeypatch.setenv("DATMIN_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FIRMS_MAP_KEY", "TESTKEY")
    monkeypatch.delenv("MOTHERDUCK_TOKEN", raising=False)
    import fake_apis
    fake_apis.install(monkeypatch)
    return tmp_path / "data"


def q(db, sql):
    from datmin import store
    return store.read_df(db, sql)


def test_four_databases_and_lake(lake):
    from datmin import config, pipeline, store
    res = pipeline.run_all()
    assert all(res.values()), store.read_status()
    n = len(config.CITIES)
    start, end = config.window()

    # empat berkas database sumber + lake
    for name in (*config.SOURCE_DBS, "lake"):
        assert (lake / f"{name}.duckdb").exists(), name

    # periode SAMA untuk data harian: 365 hari terakhir sampai hari ini
    for db, tb in (("udara", "udara"), ("cuaca", "cuaca")):
        lo, hi, cnt = q(db, f"SELECT MIN(tanggal), MAX(tanggal), COUNT(*) FROM {tb}").iloc[0]
        assert pd.Timestamp(lo).date() == start and pd.Timestamp(hi).date() == end, db
        assert cnt == n * config.WINDOW_DAYS
    assert q("udara", "SELECT COUNT(*) c FROM udara WHERE kategori NOT IN ('Baik','Sedang','Tidak sehat','Sangat tidak sehat','Berbahaya')").c[0] == 0
    # NaN harus menjadi NULL, bukan NaN
    assert q("cuaca", "SELECT COUNT(*) c FROM cuaca WHERE isnan(suhu_rata)").c[0] == 0

    # titik panas: hanya di dalam kota, keyakinan berbahasa awam
    p = q("titik_panas", "SELECT * FROM titik_panas")
    assert len(p) > 0 and (p["id_kota"] > 0).all() and p["keyakinan"].isin(["rendah", "sedang", "tinggi"]).all()

    # kekeringan = TAHUNAN: satu baris per kota
    y = q("kekeringan", "SELECT * FROM kekeringan_tahunan")
    assert len(y) == n and y["id_kota"].is_unique
    ev = q("kekeringan", "SELECT * FROM kejadian_kekeringan")
    assert y["kejadian"].sum() == len(ev) > 0
    assert (ev["lama_hari"] >= config.DROUGHT_MIN_DAYS).all()
    assert (pd.to_datetime(ev["terdeteksi"]) >= pd.Timestamp(start)).all()

    # lake: semua tabel + view gabungan, konsisten dengan database sumber
    L = lambda s: q("lake", s)  # noqa: E731
    assert L("SELECT COUNT(*) c FROM udara").c[0] == n * config.WINDOW_DAYS
    assert L("SELECT COUNT(*) c FROM tahunan_kota").c[0] == n
    assert L("SELECT SUM(kejadian_kekeringan) s FROM tahunan_kota").s[0] == y["kejadian"].sum()
    assert L("SELECT SUM(titik_panas) s FROM tahunan_kota").s[0] == (p["keyakinan"] != "rendah").sum()
    h = L("SELECT COUNT(*) c, COUNT(aqi_rata) a, COUNT(suhu_rata) t FROM harian_kota").iloc[0]
    assert h.c == n * config.WINDOW_DAYS and h.a == h.c and h.t == h.c
    for t in ("udara", "cuaca", "titik_panas", "kekeringan_tahunan", "tahunan_kota", "harian_kota"):
        assert (lake / "lake_parquet" / f"{t}.parquet").exists()

    # jalankan lagi -> lanjut (incremental): jumlah baris tidak berubah, tidak ada duplikat
    before = {t: q(db, f"SELECT COUNT(*) c FROM {t}").c[0] for db, t in (("udara", "udara"), ("cuaca", "cuaca"), ("titik_panas", "titik_panas"))}
    pipeline.run_all()
    after = {t: q(db, f"SELECT COUNT(*) c FROM {t}").c[0] for db, t in (("udara", "udara"), ("cuaca", "cuaca"), ("titik_panas", "titik_panas"))}
    assert before == after
    st = store.read_status()["sumber"]
    assert all(st[s]["status"] == "ok" for s in config.SOURCES) and st["lake"]["status"] == "ok"
    assert st["motherduck"]["status"] == "nonaktif"


def test_missing_firms_key_does_not_break_others(monkeypatch, lake):
    monkeypatch.setattr("datmin.config.FIRMS_MAP_KEY", "")
    monkeypatch.delenv("FIRMS_MAP_KEY", raising=False)
    from datmin import pipeline, store
    res = pipeline.run_all(days=30)
    assert res["titik_panas"] is False and res["udara"] is True
    assert store.read_status()["sumber"]["titik_panas"]["status"] == "butuh_kunci"
    assert q("lake", "SELECT COUNT(*) c FROM tahunan_kota").c[0] > 0       # lake tetap terbentuk


def test_cross_database_attach(lake):
    """Contoh keterkaitan: dua database sumber digabung langsung lewat ATTACH + id_kota."""
    import duckdb
    from datmin import pipeline, store
    pipeline.run_all(days=60, cities=None)
    con = duckdb.connect()
    con.execute(f"ATTACH '{store.db_path('udara').as_posix()}' AS u (READ_ONLY)")
    con.execute(f"ATTACH '{store.db_path('kekeringan').as_posix()}' AS k (READ_ONLY)")
    r = con.execute("SELECT COUNT(*) FROM u.udara a JOIN k.kekeringan_tahunan b USING (id_kota)").fetchone()[0]
    assert r > 0


def test_firms_day_range_error_is_not_reported_as_bad_key():
    from datmin.scrape_fire import is_key_error
    assert not is_key_error("HTTP 400: Invalid day range. Expects [1..5].")
    assert is_key_error("Invalid MAP_KEY.")
    assert is_key_error("HTTP 401: Unauthorized")


def test_requests_never_exceed_five_days(lake):
    from datmin import config
    assert 1 <= config.FIRMS_CHUNK_DAYS <= 5
