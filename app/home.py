"""Beranda (landing page) Pantau Lingkungan Indonesia.

Hanya menampilkan informasi kategori, deskripsi aplikasi, dan sumber data yang memang dipakai
project. Angka/status yang tampil dibaca dari status pembaruan data (data/_meta/status.json);
bila tidak tersedia, yang tampil hanya informasi kategori.
"""
import streamlit as st

import icons
import livestatus as LS
import nav
import theme as T
from datmin import config, store

# Urutan kartu mengikuti desain: Cuaca, Kualitas Udara, Titik Panas, Kekeringan.
CATEGORIES = [
    dict(key="cuaca", page="Cuaca", icon="cloud-sun", source="cuaca",
         desc="Kondisi cuaca terkini dan tren perubahannya: suhu, hujan, kelembapan, dan angin."),
    dict(key="udara", page="Kualitas Udara", icon="wind", source="udara",
         desc="Tingkat kualitas udara (AQI) dan partikel PM2.5 di berbagai kota."),
    dict(key="panas", page="Titik Panas", icon="flame", source="titik_panas",
         desc="Sebaran titik panas hasil deteksi satelit sebagai indikasi potensi kebakaran lahan dan hutan."),
    dict(key="kering", page="Kekeringan", icon="droplet", source="kekeringan",
         desc="Analisis kondisi kekeringan berdasarkan rentetan hari tanpa hujan."),
]

# Hanya sumber yang benar-benar dipakai (lihat datmin/config.py dan README).
SOURCES = [
    ("OM", "Open-Meteo", "Kualitas udara (CAMS)", "udara", False),
    ("OM", "Open-Meteo", "Cuaca (arsip ERA5 + prakiraan)", "cuaca", False),
    ("NASA", "NASA FIRMS", "Titik panas (satelit VIIRS)", "titik_panas", True),
    ("NASA", "NASA POWER", "Curah hujan harian (kekeringan)", "kekeringan", True),
]

BENEFITS = [
    "Memantau kondisi lingkungan terkini dengan pembaruan data otomatis (LIVE)",
    f"Membandingkan {len(config.CITIES)} kota di Indonesia dalam satu tampilan",
    "Menghubungkan udara, cuaca, titik panas, dan kekeringan pada halaman Gabungan",
    "Menyediakan tabel data yang dapat dilihat dan diunduh (CSV)",
]


def _states():
    """Status pembaruan tiap sumber; kosong bila berkasnya belum ada / tidak terbaca."""
    try:
        return LS.source_states() or {}
    except Exception:  # noqa: BLE001 - Beranda tidak boleh gagal hanya karena status
        return {}


def _category_meta(state):
    """Baris info kecil di kartu kategori - hanya dari data yang benar-benar tercatat."""
    if state.get("status") == "butuh_kunci":
        return "Butuh kunci NASA FIRMS"
    if state.get("terisi_sampai"):
        return f"Data sampai {LS.tgl(state['terisi_sampai'])}"
    return ""


def _status_pill(states):
    """Pil status LIVE di hero (nyata, dari updater). Kosong bila belum ada informasi."""
    done = [s.get("terakhir_sukses") for s in states.values() if s.get("terakhir_sukses")]
    try:
        alive = store.updater_alive()
    except Exception:  # noqa: BLE001
        alive = False
    if not done and not alive:
        return ""
    when = LS.rel_time(max(done)) if done else "belum pernah"
    if alive:
        return f'<span class="lp-status"><span class="dot on"></span>LIVE · data diperbarui {T.esc(when)}</span>'
    return f'<span class="lp-status"><span class="dot off"></span>Mode manual · diperbarui {T.esc(when)}</span>'


def _open(label, key, page=None, primary=False, width="content"):
    return st.button(
        label, key=key, type="primary" if primary else "secondary",
        on_click=nav.open_dashboard, args=(page,), width=width,
    )


def render_home():
    T.inject_landing_css()
    states = _states()

    st.markdown('<div id="beranda" class="anchor"></div>', unsafe_allow_html=True)

    # ------------------------------------------------------------ Hero
    with st.container(key="hero"):
        with st.container(key="hero_nav"):
            c_brand, c_links, c_btn = st.columns([3.2, 4, 1.7], vertical_alignment="center")
            c_brand.markdown(
                f'<div class="lp-brand"><span class="mark">{icons.i("leaf")}</span>'
                '<span class="nm">Pantau Lingkungan<br>Indonesia</span></div>',
                unsafe_allow_html=True,
            )
            c_links.markdown(
                '<nav class="lp-links" aria-label="Navigasi Beranda">'
                '<a href="#beranda" target="_self">Beranda</a>'
                '<a href="#tentang" target="_self">Tentang</a>'
                '<a href="#sumber" target="_self">Sumber Data</a></nav>',
                unsafe_allow_html=True,
            )
            with c_btn:
                _open("Buka Dashboard  →", "nav_open", primary=True, width="stretch")

        with st.container(key="hero_panel"):
            st.markdown(
                f'<div class="lp-eyebrow">{icons.i("leaf")}<span>Pemantauan Lingkungan Nasional</span></div>'
                '<h1>Pantau Lingkungan Indonesia</h1>'
                '<p class="lp-desc">Memantau kondisi cuaca, kualitas udara, titik panas, dan kekeringan '
                'di berbagai kota Indonesia dalam satu dashboard yang terintegrasi dan mudah diakses.</p>',
                unsafe_allow_html=True,
            )
            b1, b2, _ = st.columns([1.25, 1.35, 0.6], vertical_alignment="center")
            with b1:
                _open("Buka Dashboard  →", "hero_open", primary=True, width="stretch")
            b2.markdown(
                f'<a class="btn-ghost" href="#tentang" target="_self">Pelajari Lebih Lanjut {icons.i("arrow-down")}</a>',
                unsafe_allow_html=True,
            )

        pill = _status_pill(states)
        if pill:
            with st.container(key="hero_status"):
                st.markdown(pill, unsafe_allow_html=True)

    # ------------------------------------------------------------ Kategori
    st.markdown(
        '<div id="aspek" class="anchor"></div><div class="lp-sec"><h2>Pantau 4 Aspek Lingkungan Utama</h2>'
        '<p>Empat indikator yang saling berkaitan, masing-masing punya halaman sendiri di dashboard.</p></div>',
        unsafe_allow_html=True,
    )
    for col, cat in zip(st.columns(4), CATEGORIES):
        with col:
            with st.container(key=f"cat_{cat['key']}"):
                meta = _category_meta(states.get(cat["source"], {}))
                st.markdown(
                    f'<div class="cat-ico">{icons.i(cat["icon"])}</div>'
                    f'<div class="cat-name">{T.esc(cat["page"])}</div>'
                    f'<p class="cat-desc">{T.esc(cat["desc"])}</p>'
                    + (f'<div class="cat-meta">{T.esc(meta)}</div>' if meta else ""),
                    unsafe_allow_html=True,
                )
                _open(f"Buka {cat['page']}  →", f"catbtn_{cat['key']}", page=cat["page"])

    # ------------------------------------------------------------ Tentang
    st.markdown('<div id="tentang" class="anchor"></div>', unsafe_allow_html=True)
    with st.container(key="about"):
        c_img, c_txt, c_ben = st.columns([1.1, 2.1, 1.7], vertical_alignment="center")
        c_img.markdown('<div class="about-img" role="img" aria-label="Lanskap hutan tropis"></div>', unsafe_allow_html=True)
        c_txt.markdown(
            '<div class="about-t">Tentang Aplikasi</div>'
            '<p class="about-p">Pantau Lingkungan Indonesia adalah dashboard pemantauan lingkungan yang '
            'menggabungkan data kualitas udara, cuaca, titik panas, dan kekeringan agar kondisi lingkungan '
            'di Indonesia dapat dilihat secara menyeluruh, bukan sepotong-sepotong. '
            f'Data mencakup {len(config.CITIES)} kota selama {config.WINDOW_DAYS} hari terakhir.</p>',
            unsafe_allow_html=True,
        )
        items = "".join(f'<div class="benefit">{icons.i("check-circle")}<span>{T.esc(b)}</span></div>' for b in BENEFITS)
        c_ben.markdown(f'<div class="vdiv"><div class="benefit-t">Manfaat</div>{items}</div>', unsafe_allow_html=True)

    # ------------------------------------------------------------ Sumber data
    st.markdown(
        '<div id="sumber" class="anchor"></div><div class="lp-sec"><h2>Sumber Data</h2>'
        '<p>Dashboard ini memakai data terbuka dari sumber berikut. Seluruh angka berasal dari model atau satelit, bukan sensor lokal.</p></div>',
        unsafe_allow_html=True,
    )
    cards = ""
    for mono, name, desc, src, nasa in SOURCES:
        s = states.get(src, {})
        until = f"Data sampai {LS.tgl(s['terisi_sampai'])}" if s.get("terisi_sampai") else ""
        cards += (
            f'<div class="src-card"><span class="src-mono{" nasa" if nasa else ""}">{mono}</span>'
            f'<div><div class="src-nm">{T.esc(name)}</div><div class="src-ds">{T.esc(desc)}</div>'
            + (f'<div class="src-st">{T.esc(until)}</div>' if until else "")
            + "</div></div>"
        )
    st.markdown(f'<div class="src-grid">{cards}</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="lp-note">Atribusi: Open-Meteo.com (CC BY 4.0) · NASA FIRMS / LANCE · NASA POWER · '
        'data wilayah Kemendagri via cahyadsn/wilayah</div>',
        unsafe_allow_html=True,
    )

    # ------------------------------------------------------------ Navigasi ke dashboard
    with st.container(key="cta"):
        st.markdown(
            '<h2>Jelajahi kondisi lingkungan Indonesia</h2>'
            '<p>Masuk ke dashboard untuk melihat peta, grafik, tabel, dan unduhan data.</p>',
            unsafe_allow_html=True,
        )
        _, mid, _ = st.columns([1.2, 1, 1.2])
        with mid:
            _open("Buka Dashboard  →", "cta_open", primary=True, width="stretch")

    st.markdown(
        '<div class="lp-footer"><span>© Pantau Lingkungan Indonesia</span>'
        '<span>Data: Open-Meteo · NASA FIRMS · NASA POWER</span></div>',
        unsafe_allow_html=True,
    )
