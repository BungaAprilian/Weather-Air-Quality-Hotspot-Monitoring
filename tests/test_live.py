import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))


def test_live_updater_backfills_then_refreshes(monkeypatch, tmp_path):
    monkeypatch.setenv("DATMIN_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FIRMS_MAP_KEY", "TESTKEY")
    monkeypatch.delenv("MOTHERDUCK_TOKEN", raising=False)
    import fake_apis
    fake_apis.install(monkeypatch)
    from datmin import config, live, store

    store.init_store()
    v0 = store.data_version()
    assert live.ensure_background() == "aktif"
    assert live.ensure_background() == "aktif"                      # panggilan ulang tidak membuat thread kedua
    t0 = time.time()
    while time.time() - t0 < 90:
        st = store.read_status().get("sumber", {})
        if all(st.get(x, {}).get("status") == "ok" for x in (*config.SOURCES, "lake")):
            break
        time.sleep(1)
    st = store.read_status()["sumber"]
    assert all(st[s]["status"] == "ok" for s in (*config.SOURCES, "lake")), st
    assert store.updater_alive()
    assert store.data_version() != v0                                # dashboard akan mendeteksi data baru
    assert store.has_data()

    # proses kedua tidak boleh ikut menulis: kunci dipegang thread ini (pid sama -> uji kunci basi)
    import json
    lock = store.meta_dir() / "updater.json"
    lock.write_text(json.dumps({"pid": 999999, "detak": store.utc_now().isoformat()}))
    assert store.acquire_updater() is False                          # updater 'lain' masih hidup
    lock.write_text(json.dumps({"pid": 999999, "detak": "2020-01-01T00:00:00"}))
    assert store.acquire_updater() is True                           # detak basi -> boleh diambil alih

    # tombol 'Perbarui sekarang' membuat semua sumber jatuh tempo
    assert not any(live._due(s) for s in config.SOURCES)
    live.request_refresh_now()
    assert all(live._due(s) for s in config.SOURCES)
    live._stop.set()
    live._wake.set()
