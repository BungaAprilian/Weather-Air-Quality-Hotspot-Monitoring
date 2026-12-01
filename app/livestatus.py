"""Status data & pembaruan LIVE: dipakai bersama oleh Beranda, sidebar, dan dashboard.

Isinya dipindahkan apa adanya dari streamlit_app.py (tanpa perubahan logika) agar
modul-modul lain bisa memakainya tanpa import melingkar.
"""
from datetime import datetime

import pandas as pd
import streamlit as st

import theme as T
from datmin import config, live, store

BLN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
SOURCE_INFO = {
    "udara": ("Kualitas udara", "Open-Meteo Air Quality (CAMS) → udara.duckdb"),
    "cuaca": ("Cuaca", "Open-Meteo (arsip ERA5 + prakiraan) → cuaca.duckdb"),
    "titik_panas": ("Titik panas", "NASA FIRMS (satelit VIIRS) → titik_panas.duckdb"),
    "kekeringan": ("Kekeringan", "NASA POWER (curah hujan) → kekeringan.duckdb"),
    "lake": ("Data lake lokal", "Gabungan 4 database → lake.duckdb"),
    "motherduck": ("MotherDuck", "Database cloud yang dibaca dashboard"),
}
STATUS_LABEL = {
    "ok": "Berjalan baik",
    "berjalan": "Sedang memperbarui",
    "gagal": "Gagal diperbarui",
    "butuh_kunci": "Butuh kunci",
    "menunggu": "Belum berjalan",
    "nonaktif": "Nonaktif",
}
STATUS_COLOR = {
    "ok": "#2E9E5B",
    "berjalan": T.LAUT,
    "gagal": "#D64545",
    "butuh_kunci": T.API,
    "nonaktif": "#9AA9AD",
}


def tgl(d):
    d = pd.Timestamp(d)
    return f"{d.day} {BLN[d.month - 1]} {d.year}"


def rel_time(iso):
    if not iso:
        return "belum pernah"
    m = (store.utc_now() - datetime.fromisoformat(iso)).total_seconds() / 60
    if m < 1:
        return "baru saja"
    if m < 60:
        return f"{int(m)} menit lalu"
    if m < 1440:
        return f"{int(m // 60)} jam lalu"
    return f"{int(m // 1440)} hari lalu"


# ====================================================================== LIVE
def check_new_data():
    v = store.data_version()
    prev = st.session_state.get("_dv")
    st.session_state["_dv"] = v
    if prev is not None and prev != v:
        st.rerun()


def source_states():
    return store.read_status().get("sumber", {})


@st.fragment(run_every="20s")
def live_panel():
    check_new_data()
    srcs = source_states()
    running = [(n, s) for n, s in srcs.items() if s.get("status") == "berjalan"]
    done = [s.get("terakhir_sukses") for s in srcs.values() if s.get("terakhir_sukses")]
    alive = store.updater_alive()

    if running:
        n, s = running[0]
        prog = f" ({s['progres']})" if s.get("progres") else ""
        body = f'<span class="dot run"></span><b>Memperbarui data</b><br>{T.esc(SOURCE_INFO[n][0])}{T.esc(prog)}'
    elif alive:
        body = f'<span class="dot on"></span><b>LIVE</b><br>Diperbarui {rel_time(max(done) if done else None)}'
    else:
        body = f'<span class="dot off"></span><b>Mode manual</b><br>Diperbarui {rel_time(max(done) if done else None)}'

    st.markdown(f'<div class="live">{body}</div>', unsafe_allow_html=True)

    if alive and not running and st.button("Perbarui sekarang", key="refresh_now", width="stretch"):
        live.request_refresh_now()
        st.rerun(scope="fragment")


@st.cache_data(ttl=60, show_spinner=False)
def motherduck_connection_status():
    """Status koneksi aktual; tidak bergantung pada status lama dari updater lokal."""
    if not store.motherduck_configured():
        return {"status": "nonaktif", "pesan": "Token tidak ditemukan di environment atau .env"}
    try:
        result = store.motherduck_read_df("SELECT COUNT(*) AS n FROM udara")
        n = int(result.iloc[0]["n"])
        previous = source_states().get("motherduck", {})
        return {
            "status": "ok",
            "terakhir_sukses": previous.get("terakhir_sukses"),
            "pesan": f"Terhubung · {config.MOTHERDUCK_DB} · {n:,} baris tabel udara".replace(",", "."),
        }
    except Exception as exc:
        return {"status": "gagal", "pesan": f"Token terbaca, tetapi koneksi gagal: {str(exc)[:180]}"}


def source_card(col, name, with_extra=True):
    title, desc = SOURCE_INFO[name]
    s = motherduck_connection_status() if name == "motherduck" else source_states().get(name, {})
    stt = s.get("status", "menunggu")
    until = f"<br>Data sampai {tgl(s['terisi_sampai'])}" if s.get("terisi_sampai") else ""
    note = s.get("pesan") or s.get("catatan") or ""

    col.markdown(
        f'<div class="src"><div class="n">{title}</div><div class="d">{desc}</div>'
        f'{T.badge(STATUS_LABEL.get(stt, stt), STATUS_COLOR.get(stt, "#9AA9AD"))}'
        f'<div class="d" style="margin-top:8px">Diperbarui {rel_time(s.get("terakhir_sukses"))}{until if with_extra else ""}'
        f'<br>{T.esc(s.get("progres") or note)}</div></div>',
        unsafe_allow_html=True,
    )
