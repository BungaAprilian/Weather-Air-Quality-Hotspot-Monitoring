"""Sidebar dashboard: merek, tombol Beranda, menu enam halaman, periode, dan panel LIVE."""
import streamlit as st

import icons
import livestatus
import nav
from datmin import config

DEFAULT_PERIOD = "1 tahun terakhir"


def render_sidebar(periods):
    """Gambar sidebar; kembalikan (nama_halaman, nama_periode)."""
    with st.sidebar:
        st.markdown(
            '<div class="brand"><span class="mark">' + icons.i("leaf") + '</span>'
            '<div><div class="t">Pantau Lingkungan Indonesia</div>'
            f'<div class="s">{len(config.CITIES)} kota · data 1 tahun terakhir</div></div></div>',
            unsafe_allow_html=True,
        )
        st.button("Beranda", icon=":material/home:", key="nav_home", on_click=nav.go_home, width="stretch")
        page = st.radio(
            "Menu",
            nav.PAGE_NAMES,
            format_func=nav.format_page,
            label_visibility="collapsed",
            key=nav.MENU_KEY,
        )
        st.markdown("<div class='side-gap'></div>", unsafe_allow_html=True)

        names = list(periods)
        last = st.session_state.get("_last_period", DEFAULT_PERIOD)
        period_name = st.selectbox(
            "Periode tampilan (data harian)",
            names,
            index=names.index(last) if last in names else len(names) - 1,
            key="period",
            help="Berlaku untuk udara, cuaca, dan titik panas. Kekeringan selalu 1 tahun penuh.",
        )
        livestatus.live_panel()

    st.session_state[nav.LAST_MENU_KEY] = page
    st.session_state["_last_period"] = period_name
    return page, period_name
