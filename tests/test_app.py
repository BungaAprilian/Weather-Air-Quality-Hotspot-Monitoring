import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from streamlit.testing.v1 import AppTest

@pytest.fixture(scope="module", autouse=True)
def dev_lake(tmp_path_factory):
    """Bangun data tiruan (API palsu) sekali untuk seluruh uji dashboard."""
    import fake_apis
    lake = tmp_path_factory.mktemp("lake") / "data"
    os.environ["DATMIN_DATA_DIR"] = str(lake)
    os.environ["FIRMS_MAP_KEY"] = "x"
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    mp = pytest.MonkeyPatch()
    fake_apis.install(mp)
    from datmin import pipeline
    pipeline.run_all(log=lambda *a: None)
    mp.undo()
    os.environ["DEV_LAKE"] = str(lake)
    yield


MENU = ["Kualitas Udara", "Cuaca", "Titik Panas", "Kekeringan", "Gabungan", "Data & Info"]


@pytest.mark.parametrize("page", MENU)
def test_page_renders(page, monkeypatch):
    monkeypatch.setenv("DATMIN_DATA_DIR", os.environ["DEV_LAKE"])
    monkeypatch.setenv("DATMIN_LIVE", "0")
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=90)
    at.session_state["view"] = "dashboard"      # lewati Beranda; Beranda diuji di test_home
    at.run()
    assert not at.exception, at.exception
    at.sidebar.radio(key="menu").set_value(page).run()
    assert not at.exception, [e.value for e in at.exception]
    assert len(at.markdown) > 3


def test_empty_state(monkeypatch, tmp_path):
    monkeypatch.setenv("DATMIN_DATA_DIR", str(tmp_path / "kosong"))
    monkeypatch.setenv("DATMIN_LIVE", "0")
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=60)
    at.session_state["view"] = "dashboard"
    at.run()
    assert not at.exception, at.exception
    assert any("Menyiapkan data" in m.value for m in at.markdown)
