"""Navigasi antar tampilan (Beranda <-> Dashboard) dan daftar halaman dashboard.

Semua perpindahan lewat callback `on_click` agar session state Streamlit tidak bentrok
dengan widget yang sudah dibuat pada run yang sama.
"""
from collections import namedtuple

import streamlit as st

Page = namedtuple("Page", "name material desc")

VIEW_KEY = "view"          # "home" | "dashboard"
MENU_KEY = "menu"          # nama halaman dashboard (kunci widget radio di sidebar)
LAST_MENU_KEY = "_last_menu"
HOME, DASHBOARD = "home", "dashboard"

# Enam halaman dashboard lama - urutan dan nama tidak berubah.
PAGES = [
    Page("Kualitas Udara", "air", "Pantau indeks dan polutan"),
    Page("Cuaca", "partly_cloudy_day", "Suhu, hujan, dan angin"),
    Page("Titik Panas", "local_fire_department", "Deteksi kebakaran"),
    Page("Kekeringan", "water_drop", "Kondisi kekeringan tahunan"),
    Page("Gabungan", "hub", "Keterkaitan antarindikator"),
    Page("Data & Info", "database", "Sumber dan status data"),
]
PAGE_NAMES = [p.name for p in PAGES]


def init_state():
    st.session_state.setdefault(VIEW_KEY, HOME)


def current_view():
    return st.session_state.get(VIEW_KEY, HOME)


def open_dashboard(page=None):
    """Callback: masuk ke dashboard, opsional langsung ke satu halaman."""
    if page not in PAGE_NAMES:
        page = st.session_state.get(LAST_MENU_KEY, PAGE_NAMES[0])
    st.session_state[VIEW_KEY] = DASHBOARD
    st.session_state[MENU_KEY] = page


def go_home():
    """Callback: kembali ke Beranda."""
    st.session_state[VIEW_KEY] = HOME


def format_page(name):
    """Label radio sidebar: ikon Material + nama halaman."""
    for p in PAGES:
        if p.name == name:
            return f":material/{p.material}: {p.name}"
    return name
