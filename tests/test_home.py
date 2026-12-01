"""Beranda (landing page) dan navigasi Beranda <-> Dashboard."""
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from streamlit.testing.v1 import AppTest

APP = str(ROOT / "app" / "streamlit_app.py")
PAGES = ["Kualitas Udara", "Cuaca", "Titik Panas", "Kekeringan", "Gabungan", "Data & Info"]


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("DATMIN_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DATMIN_LIVE", "0")
    monkeypatch.delenv("MOTHERDUCK_TOKEN", raising=False)


def test_first_open_is_home_without_sidebar():
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception, at.exception
    assert at.session_state["view"] == "home"
    assert len(at.sidebar.radio) == 0
    assert any("Pantau Lingkungan Indonesia" in m.value for m in at.markdown)


@pytest.mark.parametrize("key", ["nav_open", "hero_open", "cta_open"])
def test_open_dashboard_buttons(key):
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.button(key=key).click().run()
    assert not at.exception, at.exception
    assert at.session_state["view"] == "dashboard"
    assert list(at.sidebar.radio(key="menu").options) == PAGES


@pytest.mark.parametrize("cat,page", [("cuaca", "Cuaca"), ("udara", "Kualitas Udara"), ("panas", "Titik Panas"), ("kering", "Kekeringan")])
def test_category_cards_open_matching_page(cat, page):
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.button(key=f"catbtn_{cat}").click().run()
    assert not at.exception, at.exception
    assert at.sidebar.radio(key="menu").value == page


def test_back_to_home_from_dashboard():
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.button(key="hero_open").click().run()
    at.sidebar.button(key="nav_home").click().run()
    assert not at.exception, at.exception
    assert at.session_state["view"] == "home"
    assert len(at.sidebar.radio) == 0
