"""Sistem desain Pantau Lingkungan Indonesia: palet, pemuat CSS, dan komponen UI kecil.

Hanya urusan tampilan. Logika data ada di streamlit_app.py / datmin/, navigasi di nav.py.
CSS ada di app/assets/css/ (base.css, dashboard.css, landing.css).
"""
import base64
import html
from pathlib import Path

import streamlit as st

import icons

ASSETS = Path(__file__).resolve().parent / "assets"
CSS_DIR = ASSETS / "css"

# ---- Palet: forest green (utama), olive (sekunder), sage (aksen), latar terang ----
FOREST = "#1B5E20"
OLIVE = "#4C7C4A"
SAGE = "#A4C3A2"
MIST = "#F4F7F2"
INK = "#1B2A1F"

# Nama lama tetap dipertahankan karena dipakai di streamlit_app.py.
SAMUDRA = FOREST
LAUT = OLIVE
KABUT = MIST
GARIS = "#DCE6DA"
API = "#D65A32"
PASIR = "#D6A83D"
AIR = "#3F8FA6"     # air / hujan

AQI_COLORS = {
    "Baik": "#2E8B47",
    "Sedang": "#E7B83F",
    "Tidak sehat": "#D9772B",
    "Sangat tidak sehat": "#B94343",
    "Berbahaya": "#713B62",
    "Tidak ada data": "#73847F",
}
DROUGHT_COLORS = {
    "Tidak ada": "#C9DED5",
    "Kekeringan": "#E7B83F",
    "Kekeringan berat": "#D65A32",
    "Kekeringan ekstrem": "#873D2D",
}


# ------------------------------------------------------------------ aset & CSS
@st.cache_resource(show_spinner=False)
def _read_text(path):
    p = Path(path)
    return p.read_text(encoding="utf-8") if p.exists() else ""


@st.cache_resource(show_spinner=False)
def _data_uri(path):
    p = Path(path)
    if not p.exists():
        return ""
    mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode("ascii")


def image_uri(*names):
    """Data URI gambar pertama yang ada di app/assets; "" bila tidak ada satu pun (-> fallback gradien)."""
    for n in names:
        uri = _data_uri(str(ASSETS / n))
        if uri:
            return uri
    return ""


def _root_vars(with_hero):
    hero = image_uri("forest_hero_web.jpg", "forest_hero.png") if with_hero else ""
    thumb = image_uri("forest_thumb.jpg", "forest_hero_web.jpg", "forest_hero.png")
    css_url = lambda u: f'url("{u}")' if u else "none"
    return (
        ":root{"
        f"--forest:{FOREST};--olive:{OLIVE};--sage:{SAGE};--mist:{MIST};--ink:{INK};"
        f"--line:{GARIS};--fire:{API};--sand:{PASIR};--water:{AIR};"
        f"--hero-img:{css_url(hero)};--thumb-img:{css_url(thumb)};"
        "}"
    )


def _inject(*css_files, with_hero=False):
    css = "\n".join([_root_vars(with_hero), icons.css()] + [_read_text(str(CSS_DIR / f)) for f in css_files])
    st.markdown(f"<style>\n{css}\n</style>", unsafe_allow_html=True)


def inject_css():
    """CSS dasar + dashboard (sidebar hijau forest, area konten terang)."""
    _inject("base.css", "dashboard.css")


def inject_landing_css():
    """CSS dasar + Beranda (hero hutan, kaca buram, sidebar disembunyikan)."""
    _inject("base.css", "landing.css", with_hero=True)


# ------------------------------------------------------------------ util
def esc(x):
    return html.escape(str(x))


def fmt(n, d=0):
    """Angka gaya Indonesia: 12.345,6"""
    if n is None or n != n:
        return "-"
    s = f"{n:,.{d}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def _contrast_text(color):
    """Pilih teks hitam/putih dengan rasio kontras lebih tinggi."""
    c = color.lstrip("#")
    if len(c) != 6:
        return "#18332F"
    rgb = [int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lum = []
    for v in rgb:
        lum.append(v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)
    l = .2126 * lum[0] + .7152 * lum[1] + .0722 * lum[2]
    white = 1.05 / (l + .05)
    dark = (l + .05) / .05
    return "#FFFFFF" if white >= dark else "#18332F"


def badge(text, color):
    fg = _contrast_text(color)
    return f'<span class="badge" style="background:{color};color:{fg}">{esc(text)}</span>'


# ------------------------------------------------------------------ komponen
def hero(title, subtitle, chips=()):
    """Kepala halaman dashboard: judul + deskripsi di kiri, chip periode/database di kanan."""
    c = "".join(f'<span class="chip">{esc(x)}</span>' for x in chips)
    st.markdown(
        f'<div class="page-head"><div class="ph-text"><h1>{esc(title)}</h1><p>{esc(subtitle)}</p></div>'
        f'<div class="chips">{c}</div></div>',
        unsafe_allow_html=True,
    )


def db_chip(name):
    return f"Database: {name}.duckdb"


def kpi(col, label, value, note="", tone=LAUT, extra_html="", icon="dot"):
    col.markdown(
        f'<div class="card kpi" style="--tone:{tone}">'
        f'<span class="kico">{icons.i(icon)}</span>'
        f'<div class="kbody"><div class="l">{esc(label)}</div>'
        f'<div class="v">{esc(value)}</div>'
        + (f'<div class="b">{extra_html}</div>' if extra_html else "")
        + f'<div class="n">{esc(note)}</div></div></div>',
        unsafe_allow_html=True,
    )


def explain(text, warn=False):
    st.markdown(f'<div class="explain{" warn" if warn else ""}">{text}</div>', unsafe_allow_html=True)


def aqi_legend():
    items = [("Baik", "0-50"), ("Sedang", "51-100"), ("Tidak sehat", "101-200"), ("Sangat tidak sehat", "201-300"), ("Berbahaya", "> 300")]
    h = "".join(f'<span><i style="background:{AQI_COLORS[n]}"></i><b>{n}</b> ({r})</span>' for n, r in items)
    st.markdown(f'<div class="legend">{h}</div>', unsafe_allow_html=True)


def style_fig(fig, height=380, legend=True):
    fig.update_layout(
        height=height, margin=dict(l=8, r=8, t=30, b=8),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, DM Sans, Segoe UI, sans-serif", size=12, color=INK),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, title_text="") if legend else None,
        showlegend=legend, hoverlabel=dict(bgcolor="#fff", font_size=12, bordercolor=GARIS),
    )
    fig.update_xaxes(showgrid=False, linecolor=GARIS, zeroline=False, tickfont=dict(color="#5E7062"))
    fig.update_yaxes(gridcolor="#E6ECE4", zeroline=False, tickfont=dict(color="#5E7062"))
    return fig


PLOT_CONFIG = {"displayModeBar": False}
