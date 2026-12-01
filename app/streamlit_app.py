
"""
Pantau Lingkungan Indonesia - 4 database DuckDB (udara, cuaca, titik_panas, kekeringan) + data lake.
Jalankan:  streamlit run app/streamlit_app.py
"""
import os
import re
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import home
import livestatus
import nav
import sidebar
import theme as T
from datmin import config, live, store
from datmin.schema import DB_LABEL, DB_TABLES, LAKE_VIEWS, TABLES
from datmin.wrangle import aqi_category
from livestatus import check_new_data, motherduck_connection_status, source_card, source_states, tgl  # noqa: F401

st.set_page_config(
    page_title="Pantau Lingkungan Indonesia",
    page_icon="🌿",
    layout="wide",
    initial_sidebar_state="expanded",
)

PERIODS = {"7 hari terakhir": 7, "30 hari terakhir": 30, "90 hari terakhir": 90, "1 tahun terakhir": 365}


# ====================================================================== data
def read_dashboard_df(sql, params=None):
    """Dashboard membaca MotherDuck bila token tersedia; fallback ke DuckDB lokal."""
    if store.motherduck_configured():
        return store.motherduck_read_df(sql, params)
    return store.read_df("lake", sql, params)


@st.cache_data(show_spinner=False)
def load(version):
    """Muat seluruh tabel dashboard dari snapshot data lake MotherDuck."""
    read = read_dashboard_df
    d = {
        "udara": read("SELECT * FROM udara"),
        "cuaca": read("SELECT * FROM cuaca"),
        "panas": read("SELECT * FROM titik_panas"),
        "tahunan": read("SELECT * FROM kekeringan_tahunan"),
        "kejadian": read("SELECT * FROM kejadian_kekeringan"),
    }
    kota = read("SELECT * FROM kota")
    d["kota"] = kota if len(kota) else pd.DataFrame(config.CITIES)

    for t, col in (
        ("udara", "tanggal"),
        ("cuaca", "tanggal"),
        ("panas", "tanggal"),
        ("kejadian", "mulai"),
        ("kejadian", "selesai"),
        ("tahunan", "periode_mulai"),
        ("tahunan", "periode_akhir"),
    ):
        d[t][col] = pd.to_datetime(d[t][col])

    info = d["kota"][["id_kota", "kota", "provinsi", "pulau"]]
    for t in ("udara", "cuaca", "panas", "tahunan", "kejadian"):
        d[t] = d[t].merge(info, on="id_kota", how="left")

    return d


@st.cache_data(show_spinner=False)
def lake_query(sql, version):
    return read_dashboard_df(sql)


@st.cache_data(show_spinner=False)
def raw_table(db, table, version):
    # Semua tabel sumber dan gabungan berada dalam satu database MotherDuck.
    return read_dashboard_df(f"SELECT * FROM {table}")


def in_period(df, start, end, col="tanggal"):
    return df[(df[col] >= start) & (df[col] <= end)]


def hotspots(D, start, end, include_low=False, pulau=None):
    p = in_period(D["panas"], start, end)
    if not include_low:
        p = p[p["keyakinan"] != "rendah"]
    if pulau:
        p = p[p["pulau"].isin(pulau)]
    return p


def city_air(D, start, end, include_low=False, pulau=None):
    """Satu baris per kota: rata-rata AQI periode, kategorinya, dan jumlah titik panas di dalam kota."""
    k = D["kota"].copy()
    k["aqi"] = k["id_kota"].map(
        in_period(D["udara"], start, end).groupby("id_kota")["aqi_rata"].mean()
    )
    k["kategori"] = aqi_category(k["aqi"]).fillna("Tidak ada data")
    k["panas"] = (
        k["id_kota"]
        .map(hotspots(D, start, end, include_low).groupby("id_kota").size())
        .fillna(0)
        .astype(int)
    )
    return k[k["pulau"].isin(pulau)] if pulau else k


def city_map(df, cat_col, colors, extra, height=470, size_by=None):
    """Peta kota. `extra` = [(label, kolom)] untuk teks saat kursor diarahkan."""
    fig = go.Figure()
    for cat, color in colors.items():
        sub = df[df[cat_col] == cat]
        if sub.empty:
            continue
        size = np.clip(12 + 3.2 * np.sqrt(sub[size_by]), 12, 42) if size_by else 13
        cd = np.stack([sub["kota"], sub["provinsi"]] + [sub[c] for _, c in extra], axis=-1)
        lines = "".join(f"<br>{lab}: %{{customdata[{i + 2}]}}" for i, (lab, _) in enumerate(extra))
        fig.add_trace(
            go.Scattermap(
                lat=sub["lintang"],
                lon=sub["bujur"],
                mode="markers",
                name=cat,
                marker=dict(size=size, color=color, opacity=0.92),
                customdata=cd,
                hovertemplate=f"<b>%{{customdata[0]}}</b> · %{{customdata[1]}}{lines}<br>{cat}<extra></extra>",
            )
        )
    fig.update_layout(
        map=dict(style="carto-positron", center=dict(lat=-2.6, lon=118), zoom=3.0),
        height=height,
        margin=dict(l=0, r=0, t=0, b=0),
        legend=dict(orientation="h", y=0.01, x=0.01, bgcolor="rgba(255,255,255,.85)"),
        paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def show(fig):
    st.plotly_chart(fig, width="stretch", config=T.PLOT_CONFIG)


def hbar(names, values, colors, xtitle, height=440, fmt=None):
    fig = go.Figure(
        go.Bar(
            x=values,
            y=names,
            orientation="h",
            marker_color=colors,
            text=values if fmt is None else [fmt(v) for v in values],
            textposition="outside",
            cliponaxis=False,
            hovertemplate="%{y}: %{x}<extra></extra>",
        )
    )
    fig.update_xaxes(title=xtitle, range=[0, float(max(values)) * 1.18 if len(values) else 1])
    return T.style_fig(fig, height, legend=False)


# ====================================================================== NAVIGASI & SIDEBAR
# Pembaruan LIVE berjalan di latar belakang sejak halaman pertama (termasuk saat di Beranda).
if os.environ.get("DATMIN_LIVE", "1") != "0":
    live.ensure_background()

nav.init_state()
if nav.current_view() == nav.HOME:
    # Beranda: tidak ada widget sidebar sama sekali, jadi sidebar tidak muncul.
    home.render_home()
    st.stop()

# Dashboard
T.inject_css()
page, period_name = sidebar.render_sidebar(PERIODS)


# ====================================================================== BELUM ADA DATA
if not (store.motherduck_has_data() if store.motherduck_configured() else store.has_data()):
    T.hero(
        "Menyiapkan data untuk pertama kali",
        "Dashboard mengambil data 1 tahun terakhir untuk seluruh kota ke 4 database. "
        "Proses ini hanya sekali dan memakan waktu sekitar 10-20 menit. Halaman ini akan terisi sendiri.",
    )

    @st.fragment(run_every="4s")
    def setup_panel():
        check_new_data()
        cols = st.columns(4)
        for col, name in zip(cols, config.SOURCES):
            source_card(col, name, with_extra=False)

    setup_panel()

    if os.environ.get("DATMIN_LIVE", "1") == "0":
        st.code("python -m datmin.pipeline", language="bash")
        st.caption("Pembaruan otomatis dimatikan (DATMIN_LIVE=0). Jalankan perintah di atas, lalu muat ulang halaman.")
    st.stop()


# ====================================================================== SIAPKAN DATA & PERIODE
V = (
    store.motherduck_data_version()
    if store.motherduck_configured()
    else store.data_version()
)
D = load(V)
end = D["udara"]["tanggal"].max()
days = PERIODS[period_name]
start = max(end - timedelta(days=days - 1), D["udara"]["tanggal"].min())
period_text = f"{tgl(start)} - {tgl(end)}"


def need(df, text):
    if df.empty:
        T.explain(text, warn=True)
        st.stop()


def city_select(default):
    names = sorted(D["kota"]["kota"])
    return st.selectbox("Pilih kota", names, index=names.index(default) if default in names else 0)


# ====================================================================== 1. KUALITAS UDARA
if page == "Kualitas Udara":
    T.hero(
        "Kualitas udara",
        "Indeks kualitas udara tiap kota, per hari. Angka kecil berarti udara bersih.",
        [T.db_chip("udara"), period_text, "Data harian"],
    )
    T.explain(
        "<b>Cara membaca:</b> indeks kualitas udara (AQI) memakai skala 0-500; "
        "<b>makin kecil makin bersih</b>. "
        f"<b>PM2.5</b> adalah partikel sangat halus yang bisa masuk ke paru-paru; "
        f"pedoman harian WHO: <b>{config.WHO_PM25_DAILY} µg/m³</b>."
    )
    U = in_period(D["udara"], start, end)
    L = D["udara"][D["udara"]["tanggal"] == end].dropna(subset=["aqi_rata"])
    need(L, "Belum ada data kualitas udara.")

    k1, k2, k3 = st.columns(3)
    w = L.sort_values("aqi_rata", ascending=False).iloc[0]
    bad = L[L["kategori"].isin(["Tidak sehat", "Sangat tidak sehat", "Berbahaya"])]
    pend = D["kota"][D["kota"]["id_kota"].isin(bad["id_kota"])]["penduduk"].sum()

    T.kpi(
        k1,
        f"Udara terburuk · {tgl(end)}",
        w["kota"],
        f"AQI {T.fmt(w['aqi_rata'])} · {w['provinsi']}",
        T.AQI_COLORS[w["kategori"]],
        T.badge(w["kategori"], T.AQI_COLORS[w["kategori"]]),
        icon="wind",
    )
    T.kpi(
        k2,
        "Kota dengan udara tidak sehat",
        f"{len(bad)} dari {len(L)}",
        f"Sekitar {T.fmt(pend / 1e6, 1)} juta penduduk tinggal di kota-kota ini",
        T.AQI_COLORS["Tidak sehat"],
        icon="users",
    )
    T.kpi(k3, "Rata-rata AQI seluruh kota", T.fmt(U["aqi_rata"].mean()), f"selama {period_name.lower()}", T.LAUT, icon="bar-chart")

    st.markdown("")
    c1, c2 = st.columns([3, 2])
    with c1:
        st.subheader(f"Kategori udara tiap kota · {tgl(end)}")
        T.aqi_legend()
        m = D["kota"].merge(L[["id_kota", "aqi_rata", "kategori"]], on="id_kota")
        m["aqi"] = m["aqi_rata"].round(0)
        show(city_map(m, "kategori", T.AQI_COLORS, [("Indeks udara (AQI)", "aqi")]))
    with c2:
        st.subheader("10 kota paling tercemar")
        top = L.sort_values("aqi_rata", ascending=False).head(10).iloc[::-1]
        show(hbar(top["kota"], top["aqi_rata"].round(0), [T.AQI_COLORS[c] for c in top["kategori"]], "Indeks kualitas udara (AQI)", 470))

    st.subheader("Lihat satu kota")
    T.aqi_legend()
    city = city_select("Jakarta")
    uc = U[U["kota"] == city].sort_values("tanggal")
    need(uc, "Belum ada data untuk kota ini.")
    avg = uc["aqi_rata"].mean()
    cat = aqi_category(pd.Series([avg])).iloc[0]
    worst = uc.loc[uc["aqi_rata"].idxmax()]

    a, b, c, d = st.columns(4)
    T.kpi(a, "Rata-rata AQI", T.fmt(avg), "", T.AQI_COLORS[cat], T.badge(cat, T.AQI_COLORS[cat]))
    T.kpi(b, "Hari tidak sehat", f"{int((uc['aqi_rata'] > 100).sum())} hari", f"dari {len(uc)} hari (AQI di atas 100)", T.AQI_COLORS["Tidak sehat"])
    T.kpi(c, "Rata-rata PM2.5", f"{T.fmt(uc['pm25'].mean(), 1)} µg/m³", f"{T.fmt(uc['pm25'].mean() / config.WHO_PM25_DAILY, 1)}× pedoman WHO", T.LAUT)
    T.kpi(d, "Hari terburuk", tgl(worst["tanggal"]), f"AQI {T.fmt(worst['aqi_rata'])} · {worst['kategori']}", T.AQI_COLORS[worst["kategori"]])

    ymax = max(120, float(uc["aqi_rata"].max()) * 1.12)
    fig = go.Figure()
    lo = 0
    for hi, name in config.AQI_CATEGORIES:
        if lo >= ymax:
            break
        fig.add_hrect(y0=lo, y1=min(hi, ymax), fillcolor=T.AQI_COLORS[name], opacity=0.13, line_width=0)
        lo = hi
    fig.add_trace(
        go.Scatter(
            x=uc["tanggal"],
            y=uc["aqi_rata"].round(0),
            mode="lines",
            line=dict(color=T.SAMUDRA, width=2.2),
            hovertemplate="%{x|%d %b %Y}<br>AQI %{y}<extra></extra>",
        )
    )
    fig.update_yaxes(title="Indeks kualitas udara (AQI)", range=[0, ymax])
    st.markdown(f"**Indeks udara harian · {city}**")
    show(T.style_fig(fig, 340, legend=False))

    st.subheader("Peringkat seluruh kota")
    g = U.groupby(["kota", "provinsi"]).agg(
        aqi=("aqi_rata", "mean"),
        pm25=("pm25", "mean"),
        hari=("aqi_rata", lambda s: int((s > 100).sum())),
    ).reset_index()
    g["Kategori"] = aqi_category(g["aqi"])
    g = g.sort_values("aqi", ascending=False)
    g.insert(0, "No", range(1, len(g) + 1))
    g = g.rename(
        columns={
            "kota": "Kota",
            "provinsi": "Provinsi",
            "aqi": "Rata-rata AQI",
            "pm25": "PM2.5 (µg/m³)",
            "hari": "Hari tidak sehat",
        }
    )
    st.dataframe(
        g,
        hide_index=True,
        width="stretch",
        height=420,
        column_config={
            "Rata-rata AQI": st.column_config.ProgressColumn("Rata-rata AQI", min_value=0, max_value=150, format="%.0f"),
            "PM2.5 (µg/m³)": st.column_config.NumberColumn(format="%.1f"),
        },
    )


# ====================================================================== 2. CUACA
elif page == "Cuaca":
    T.hero(
        "Cuaca",
        "Suhu, curah hujan, kelembapan, dan angin di tiap kota, per hari.",
        [T.db_chip("cuaca"), period_text, "Data harian"],
    )
    W = in_period(D["cuaca"], start, end)
    need(W, "Data cuaca belum tersedia. Lihat status pembaruan di halaman Data & Info.")
    city = city_select("Surabaya")
    wc = W[W["kota"] == city].sort_values("tanggal")
    need(wc, "Belum ada data cuaca untuk kota ini.")

    k1, k2, k3, k4 = st.columns(4)
    T.kpi(k1, "Suhu rata-rata", f"{T.fmt(wc['suhu_rata'].mean(), 1)} °C", f"Tertinggi {T.fmt(wc['suhu_maks'].max(), 1)} °C · terendah {T.fmt(wc['suhu_min'].min(), 1)} °C", T.API, icon="thermo")
    T.kpi(k2, "Total hujan", f"{T.fmt(wc['hujan_mm'].sum())} mm", f"selama {period_name.lower()}", T.AIR, icon="cloud-rain")
    T.kpi(k3, "Hari hujan", f"{int((wc['hujan_mm'] >= 1).sum())} hari", f"dari {len(wc)} hari (hujan 1 mm atau lebih)", T.AIR, icon="droplet")
    T.kpi(k4, "Kelembapan rata-rata", f"{T.fmt(wc['kelembapan_rata'].mean())} %", f"Angin tertinggi {T.fmt(wc['angin_maks_kmj'].max())} km/jam", T.SAMUDRA)

    st.markdown("")
    st.subheader(f"Suhu harian · {city}")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=wc["tanggal"], y=wc["suhu_maks"], mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=wc["tanggal"], y=wc["suhu_min"], mode="lines", line=dict(width=0), fill="tonexty", fillcolor="rgba(76,124,74,.22)", name="Rentang suhu hari itu", hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=wc["tanggal"], y=wc["suhu_rata"], mode="lines", name="Suhu rata-rata", line=dict(color=T.API, width=2.2), hovertemplate="%{x|%d %b %Y}: %{y:.1f} °C<extra></extra>"))
    fig.update_yaxes(title="Suhu (°C)")
    show(T.style_fig(fig, 330))

    st.subheader("Curah hujan harian")
    fig = go.Figure(go.Bar(x=wc["tanggal"], y=wc["hujan_mm"], marker_color=T.AIR, hovertemplate="%{x|%d %b %Y}: %{y:.1f} mm<extra></extra>"))
    fig.update_yaxes(title="Hujan (mm)")
    show(T.style_fig(fig, 280, legend=False))

    st.subheader("Perbandingan antar kota")
    t1, t2 = st.tabs(["Kota terpanas", "Kota terbasah"])
    with t1:
        s = W.groupby("kota")["suhu_rata"].mean().sort_values(ascending=False).head(10).iloc[::-1].round(1)
        show(hbar(s.index, s.values, T.API, "Suhu rata-rata (°C)", 380))
    with t2:
        s = W.groupby("kota")["hujan_mm"].sum().sort_values(ascending=False).head(10).iloc[::-1].round(0)
        show(hbar(s.index, s.values, T.AIR, "Total hujan (mm)", 380))


# ====================================================================== 3. TITIK PANAS
elif page == "Titik Panas":
    T.hero(
        "Titik panas",
        "Setiap lingkaran adalah satu kota. Warna = kategori kualitas udara kota itu, ukuran = banyaknya titik panas di dalam wilayah kota.",
        [T.db_chip("titik_panas"), period_text, "Data harian"],
    )
    T.explain(
        "<b>Apa itu titik panas (hotspot)?</b> Lokasi yang suhunya sangat tinggi menurut satelit, sering tanda adanya api atau pembakaran lahan. "
        "Ini <b>deteksi satelit</b>, bukan konfirmasi kebakaran. Yang dihitung hanya titik di <b>dalam batas wilayah kota</b>. "
        "Kategori udara diambil dari database <b>udara</b> (contoh keterkaitan antar database)."
    )

    f1, f2, f3 = st.columns([2, 2, 2])
    pulau_sel = f1.multiselect("Tampilkan pulau", sorted(D["kota"]["pulau"].unique()), placeholder="Semua pulau")
    show_all = f2.checkbox("Tampilkan kota tanpa titik panas", value=False)
    inc_low = f3.checkbox("Sertakan keyakinan rendah", value=False, help="Deteksi yang satelit kurang yakin; sering bukan api.")

    ct = city_air(D, start, end, inc_low, pulau_sel)
    P = hotspots(D, start, end, inc_low, pulau_sel)

    if P.empty:
        if source_states().get("titik_panas", {}).get("status") == "butuh_kunci":
            T.explain(
                "<b>Data titik panas belum aktif.</b> Daftar gratis di <i>firms.modaps.eosdis.nasa.gov/api/map_key</i>, "
                "lalu jalankan dashboard dengan variabel <code>FIRMS_MAP_KEY</code> berisi kunci Anda (lihat README).",
                warn=True,
            )
        else:
            T.explain("Tidak ada titik panas di dalam kota pada periode dan filter ini.", warn=True)

    k1, k2, k3 = st.columns(3)
    top1 = ct.sort_values("panas", ascending=False).iloc[0] if len(ct) else None
    T.kpi(k1, "Titik panas di dalam kota", T.fmt(len(P)), period_text, T.API, icon="flame")
    T.kpi(k2, "Kota yang memiliki titik panas", f"{int((ct['panas'] > 0).sum())} dari {len(ct)}", "kota", T.API)
    T.kpi(
        k3,
        "Kota terbanyak",
        top1["kota"] if top1 is not None and top1["panas"] > 0 else "-",
        f"{T.fmt(top1['panas'])} titik panas" if top1 is not None and top1["panas"] > 0 else "",
        T.API,
    )

    st.markdown("")
    T.aqi_legend()
    shown = ct if show_all else ct[ct["panas"] > 0]
    if shown.empty:
        st.info("Belum ada kota untuk ditampilkan di peta.")
    else:
        shown = shown.assign(aqi_txt=shown["aqi"].round(0))
        show(city_map(shown, "kategori", T.AQI_COLORS, [("Indeks udara (AQI)", "aqi_txt"), ("Titik panas di kota", "panas")], 560, size_by="panas"))

    st.caption("Kategori udara = rata-rata indeks kualitas udara (AQI) kota itu selama periode yang dipilih.")
    tab = ct[ct["panas"] > 0].sort_values("panas", ascending=False)
    if len(tab):
        st.subheader("Kota dengan titik panas terbanyak")
        a, b = st.columns([1, 1])
        t15 = tab.head(15).iloc[::-1]
        a.plotly_chart(
            hbar(t15["kota"], t15["panas"], [T.AQI_COLORS[c] for c in t15["kategori"]], "Jumlah titik panas", 460),
            width="stretch",
            config=T.PLOT_CONFIG,
        )
        b.dataframe(
            tab[["kota", "provinsi", "panas", "kategori"]].rename(
                columns={
                    "kota": "Kota",
                    "provinsi": "Provinsi",
                    "panas": "Titik panas",
                    "kategori": "Kategori udara",
                }
            ),
            hide_index=True,
            width="stretch",
            height=460,
        )
        per = P.groupby("tanggal").size().reindex(pd.date_range(start, end), fill_value=0)
        fig = go.Figure(go.Bar(x=per.index, y=per.values, marker_color=T.API, hovertemplate="%{x|%d %b %Y}: %{y} titik<extra></extra>"))
        fig.update_yaxes(title="Jumlah titik panas")
        st.subheader("Titik panas per hari")
        show(T.style_fig(fig, 300, legend=False))


# ====================================================================== 4. KEKERINGAN (TAHUNAN)
elif page == "Kekeringan":
    Y, EV = D["tahunan"], D["kejadian"]
    need(Y, "Data kekeringan belum tersedia. Lihat status pembaruan di halaman Data & Info.")
    p0, p1 = Y["periode_mulai"].min(), Y["periode_akhir"].max()

    T.hero(
        "Kekeringan",
        "Jumlah kejadian kekeringan di tiap kota dalam 1 tahun terakhir.",
        [T.db_chip("kekeringan"), f"{tgl(p0)} - {tgl(p1)}", "Data tahunan"],
    )
    T.explain(
        f"<b>Apa yang disebut 1 kejadian kekeringan?</b> Satu rentetan <b>{config.DROUGHT_MIN_DAYS} hari berturut-turut tanpa hujan berarti</b> "
        f"(hujan kurang dari {config.DRY_DAY_MM:g} mm per hari), mengikuti klasifikasi Hari Tanpa Hujan BMKG. "
        f"Status: <b>Kekeringan</b> ({config.DROUGHT_MIN_DAYS}-{config.DROUGHT_SEVERE_DAYS - 1} hari) · "
        f"<b>berat</b> ({config.DROUGHT_SEVERE_DAYS}-{config.DROUGHT_EXTREME_DAYS - 1} hari) · "
        f"<b>ekstrem</b> ({config.DROUGHT_EXTREME_DAYS}+ hari). Jumlah kejadian dihitung <b>per tahun</b>, bukan per hari. "
        "Ini kekeringan menurut data hujan, bukan penetapan bencana resmi."
    )

    top = Y.sort_values(["kejadian", "hari_kering_terpanjang"], ascending=False)
    longest = Y.loc[Y["hari_kering_terpanjang"].idxmax()]
    k1, k2, k3, k4 = st.columns(4)
    T.kpi(k1, "Total kejadian setahun", T.fmt(Y["kejadian"].sum()), f"di seluruh {len(Y)} kota", T.PASIR, icon="droplet")
    T.kpi(k2, "Kota yang mengalami", f"{int((Y['kejadian'] > 0).sum())} dari {len(Y)}", "kota dengan 1 kejadian atau lebih", T.API)
    T.kpi(k3, "Kota terbanyak", top.iloc[0]["kota"] if top.iloc[0]["kejadian"] > 0 else "-", f"{int(top.iloc[0]['kejadian'])} kejadian" if top.iloc[0]["kejadian"] > 0 else "Tidak ada kejadian", T.API)
    T.kpi(k4, "Hari tanpa hujan terpanjang", f"{int(longest['hari_kering_terpanjang'])} hari", longest["kota"], "#8C2F1B")

    st.markdown("")
    st.subheader("Peta: jumlah kejadian kekeringan tiap kota")
    st.markdown(
        '<div class="legend">'
        + "".join(f'<span><i style="background:{c}"></i><b>{n}</b></span>' for n, c in T.DROUGHT_COLORS.items())
        + "<span>· ukuran lingkaran = jumlah kejadian</span></div>",
        unsafe_allow_html=True,
    )
    m = D["kota"].merge(Y[["id_kota", "kejadian", "hari_kering_terpanjang", "status"]], on="id_kota")
    show(city_map(m, "status", T.DROUGHT_COLORS, [("Kejadian setahun", "kejadian"), ("Hari tanpa hujan terpanjang", "hari_kering_terpanjang")], 500, size_by="kejadian"))

    a, b = st.columns([1, 1])
    with a:
        st.subheader("Kota dengan kejadian terbanyak")
        t = top[top["kejadian"] > 0].head(15).iloc[::-1]
        if len(t):
            st.plotly_chart(
                hbar(t["kota"], t["kejadian"], [T.DROUGHT_COLORS[s] for s in t["status"]], "Jumlah kejadian dalam setahun", 460),
                width="stretch",
                config=T.PLOT_CONFIG,
            )
        else:
            st.info("Tidak ada kejadian kekeringan pada 1 tahun terakhir.")
    with b:
        st.subheader("Semua kota")
        st.dataframe(
            top[["kota", "kejadian", "hari_kering_terpanjang", "status"]].rename(
                columns={
                    "kota": "Kota",
                    "kejadian": "Kejadian",
                    "hari_kering_terpanjang": "Terpanjang (hari)",
                    "status": "Status",
                }
            ),
            hide_index=True,
            width="stretch",
            height=460,
        )

    st.subheader("Rincian kejadian di satu kota")
    default = top.iloc[0]["kota"] if top.iloc[0]["kejadian"] > 0 else None
    city = city_select(default or "Pontianak")
    yc = Y[Y["kota"] == city].iloc[0]
    ec = EV[EV["kota"] == city].sort_values("mulai")
    a, b, c = st.columns(3)
    T.kpi(a, "Kejadian setahun", f"{int(yc['kejadian'])}", city, T.PASIR)
    T.kpi(b, "Hari dalam status kekeringan", f"{int(yc['hari_kekeringan'])} hari", f"dari {int(yc['hari_data'])} hari data", T.API)
    T.kpi(c, "Total hujan setahun", f"{T.fmt(yc['hujan_total_mm'])} mm", f"{int(yc['hari_hujan'])} hari hujan", T.AIR, icon="cloud-rain")

    if ec.empty:
        st.info(f"Tidak ada kejadian kekeringan di {city} pada 1 tahun terakhir.")
    else:
        out = ec[["mulai", "selesai", "lama_hari", "status", "berlangsung"]].copy()
        out["mulai"], out["selesai"] = out["mulai"].map(tgl), out["selesai"].map(tgl)
        out["berlangsung"] = np.where(out["berlangsung"], "Ya", "Tidak")
        st.dataframe(
            out.rename(
                columns={
                    "mulai": "Mulai",
                    "selesai": "Selesai",
                    "lama_hari": "Lama (hari)",
                    "status": "Status",
                    "berlangsung": "Masih berlangsung",
                }
            ),
            hide_index=True,
            width="stretch",
        )


# ====================================================================== 5. GABUNGAN (LAKE)
elif page == "Gabungan":
    T.hero(
        "Hubungan antar data",
        "Dashboard membaca tabel gabungan dari MotherDuck; DuckDB lokal menjadi sumber pembaruan dan sinkronisasi.",
        [f"Database: {config.MOTHERDUCK_DB}" if store.motherduck_configured() else "Database: lake.duckdb", period_text],
    )
    st.markdown(
        '<div class="legend"><span><i style="background:#2A9D9F"></i>udara.duckdb</span>'
        '<span><i style="background:#2A9D9F"></i>cuaca.duckdb</span>'
        '<span><i style="background:#2A9D9F"></i>titik_panas.duckdb</span>'
        '<span><i style="background:#2A9D9F"></i>kekeringan.duckdb</span>'
        '<span>→ <b>MotherDuck</b> (dashboard membaca data cloud)</span></div>',
        unsafe_allow_html=True,
    )

    st.subheader("Satu kota, tiga data harian berdampingan")
    st.caption("Geser kursor pada satu grafik untuk membandingkan hari yang sama di ketiganya.")
    city = city_select("Palangka Raya")
    hk = lake_query("SELECT * FROM harian_kota", V)
    need(hk, "Data lake belum terbentuk. Tunggu pembaruan pertama selesai (lihat Data & Info).")
    hk["tanggal"] = pd.to_datetime(hk["tanggal"])
    hc = hk[(hk["kota"] == city) & (hk["tanggal"] >= start) & (hk["tanggal"] <= end)].sort_values("tanggal")

    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.06,
        subplot_titles=(
            "Indeks kualitas udara (AQI) · udara.duckdb",
            "Curah hujan (mm) · cuaca.duckdb",
            "Titik panas di kota · titik_panas.duckdb",
        ),
    )
    fig.add_trace(go.Scatter(x=hc["tanggal"], y=hc["aqi_rata"].round(0), mode="lines", line=dict(color=T.SAMUDRA, width=2), hovertemplate="AQI %{y}<extra></extra>"), 1, 1)
    fig.add_trace(go.Bar(x=hc["tanggal"], y=hc["hujan_mm"], marker_color=T.AIR, hovertemplate="%{y:.1f} mm<extra></extra>"), 2, 1)
    fig.add_trace(go.Bar(x=hc["tanggal"], y=hc["titik_panas"], marker_color=T.API, hovertemplate="%{y} titik<extra></extra>"), 3, 1)
    fig.update_layout(hovermode="x unified")
    show(T.style_fig(fig, 560, legend=False))

    yr = lake_query("SELECT * FROM tahunan_kota", V)
    row = yr[yr["kota"] == city]
    if len(row):
        r = row.iloc[0]
        st.markdown(
            f"**{city} dalam setahun (kekeringan.duckdb):** {int(r['kejadian_kekeringan'])} kejadian kekeringan, "
            f"hari tanpa hujan terpanjang {int(r['hari_kering_terpanjang']) if pd.notna(r['hari_kering_terpanjang']) else '-'} hari."
        )

    st.subheader("Antar kota: apakah kemarau panjang berkaitan dengan titik panas?")
    st.caption("Setiap titik adalah satu kota (data 1 tahun penuh). Warna = kategori udara rata-rata, ukuran = jumlah penduduk.")
    T.aqi_legend()
    yy = yr.dropna(subset=["hari_kering_terpanjang"]).copy()
    yy["kategori"] = aqi_category(yy["aqi_rata"]).fillna("Tidak ada data")
    fig = go.Figure()

    for cat, color in T.AQI_COLORS.items():
        sub = yy[yy["kategori"] == cat]
        if sub.empty:
            continue
        fig.add_trace(
            go.Scatter(
                x=sub["hari_kering_terpanjang"],
                y=sub["titik_panas"],
                mode="markers",
                name=cat,
                marker=dict(
                    color=color,
                    size=np.clip(sub["penduduk"] / 1.2e5, 9, 36),
                    opacity=0.8,
                    line=dict(width=1, color="#fff"),
                ),
                customdata=np.stack([sub["kota"], sub["kejadian_kekeringan"]], axis=-1),
                hovertemplate="<b>%{customdata[0]}</b><br>Hari tanpa hujan terpanjang: %{x}<br>Titik panas: %{y}<br>Kejadian kekeringan: %{customdata[1]}<extra></extra>",
            )
        )

    fig.update_xaxes(title="Rentetan hari tanpa hujan terpanjang dalam setahun (hari)")
    fig.update_yaxes(title="Jumlah titik panas dalam setahun")
    show(T.style_fig(fig, 430))

    if len(yy) >= 10 and yy["titik_panas"].nunique() > 1 and yy["hari_kering_terpanjang"].nunique() > 1:
        r = yy["hari_kering_terpanjang"].corr(yy["titik_panas"], method="spearman")
        strength = "hampir tidak terlihat" if abs(r) < 0.2 else ("lemah" if abs(r) < 0.4 else ("sedang" if abs(r) < 0.6 else "cukup kuat"))
        arah = "makin lama tanpa hujan, cenderung makin banyak titik panas" if r > 0 else "makin lama tanpa hujan, cenderung makin sedikit titik panas"
        T.explain(
            f"<b>Cara membaca:</b> hubungan antar kota {strength} (korelasi Spearman {T.fmt(r, 2)}). "
            + (f"Artinya {arah}. " if abs(r) >= 0.2 else "")
            + "Ini hanya <b>kecenderungan</b>, bukan bukti sebab-akibat."
        )

    st.subheader("Tabel gabungan 1 tahun")
    tb = yr.rename(
        columns={
            "kota": "Kota",
            "provinsi": "Provinsi",
            "pulau": "Pulau",
            "penduduk": "Penduduk",
            "aqi_rata": "Rata-rata AQI",
            "hari_tidak_sehat": "Hari udara tidak sehat",
            "pm25_rata": "Rata-rata PM2.5",
            "suhu_rata": "Suhu rata-rata (°C)",
            "hujan_total_mm": "Total hujan (mm)",
            "titik_panas": "Titik panas",
            "kejadian_kekeringan": "Kejadian kekeringan",
            "hari_kering_terpanjang": "Hari tanpa hujan terpanjang",
            "status_kekeringan": "Status kekeringan",
        }
    ).drop(columns=["id_kota"])
    num = tb.select_dtypes("number").columns
    tb[num] = tb[num].round(1)
    st.dataframe(tb.sort_values("Kejadian kekeringan", ascending=False), hide_index=True, width="stretch", height=420)
    st.download_button(
        "Unduh tabel gabungan (CSV)",
        tb.to_csv(index=False).encode("utf-8"),
        file_name="tahunan_kota.csv",
        mime="text/csv",
    )


# ====================================================================== 6. DATA & INFO
else:
    T.hero("Data & informasi", "Status tiap database, tabel yang bisa dilihat atau diunduh, dan penjelasan data.")
    st.subheader("Status database")

    for row in (("udara", "cuaca", "titik_panas"), ("kekeringan", "lake", "motherduck")):
        for col, name in zip(st.columns(3), row):
            source_card(col, name)

    if source_states().get("titik_panas", {}).get("status") == "butuh_kunci":
        T.explain(
            "<b>Mengaktifkan titik panas:</b> daftar gratis di <i>firms.modaps.eosdis.nasa.gov/api/map_key</i>, "
            "lalu jalankan dashboard dengan <code>FIRMS_MAP_KEY</code> berisi kunci tersebut. "
            "Sumber lain tetap berjalan tanpa kunci.",
            warn=True,
        )

    st.subheader("Lihat & unduh tabel")
    dbs = {
        **{f"{DB_LABEL[d][0]} ({d}.duckdb)": d for d in config.SOURCE_DBS},
        "Gabungan (lake.duckdb)": "lake",
    }
    dbname = dbs[st.selectbox("Database", list(dbs))]

    if dbname == "lake":
        opts = {
            **{TABLES[t].label + f" · {t}": ("t", t) for t in TABLES if t != "kota"},
            **{v[0] + f" · {k}": ("v", k) for k, v in LAKE_VIEWS.items()},
        }
    else:
        opts = {TABLES[t].label + f" · {t}": ("t", t) for t in DB_TABLES[dbname]}

    kind, tname = opts[st.selectbox("Tabel", list(opts))]
    df = raw_table(dbname, tname, V)
    meta = TABLES[tname] if kind == "t" else None
    docs = meta.docs if meta else LAKE_VIEWS[tname][2]

    st.caption(
        f"{(meta.grain if meta else LAKE_VIEWS[tname][1])} · {len(df):,} baris · "
        f"`MotherDuck/{config.MOTHERDUCK_DB}` → `{tname}`".replace(",", ".")
    )
    st.dataframe(df.head(500), hide_index=True, width="stretch", height=320)
    st.download_button(
        "Unduh tabel (CSV)",
        df.to_csv(index=False).encode("utf-8"),
        file_name=f"{tname}.csv",
        mime="text/csv",
    )

    with st.expander("Arti setiap kolom"):
        st.table(pd.DataFrame({"Kolom": list(docs), "Arti": list(docs.values())}))

    with st.expander("Untuk pengguna lanjutan: tulis SQL di data lake"):
        st.caption("Tabel di lake: " + ", ".join(f"`{t}`" for t in [*TABLES, *LAKE_VIEWS]) + ". Hanya perintah SELECT.")
        sql = st.text_area(
            "SQL",
            height=150,
            label_visibility="collapsed",
            value=(
                "-- Contoh keterkaitan: kota dengan kekeringan terbanyak beserta kualitas udaranya\n"
                "SELECT kota, kejadian_kekeringan, titik_panas, ROUND(aqi_rata) AS aqi\n"
                "FROM tahunan_kota\n"
                "ORDER BY kejadian_kekeringan DESC LIMIT 10"
            ),
        )

        if st.button("Jalankan"):
            cleaned_sql = re.sub(r"/\\*.*?\\*/|--[^\\n]*", "", sql, flags=re.S).strip()
            is_read_query = (
                cleaned_sql.lower().startswith(("select", "with"))
                and cleaned_sql.count(";") <= 1
                and (";" not in cleaned_sql or cleaned_sql.rstrip().endswith(";"))
            )
            if not is_read_query:
                st.error("Hanya satu perintah SELECT atau WITH ... SELECT yang diizinkan.")
            else:
                try:
                    st.dataframe(read_dashboard_df(cleaned_sql).head(1000), hide_index=True, width="stretch")
                except Exception as e:  # noqa: BLE001
                    st.error(f"Query gagal: {e}")

    st.subheader("Tentang data")
    st.markdown(f"""
- **Cakupan & periode:** {len(D['kota'])} kota di seluruh Indonesia (lima kota administrasi DKI Jakarta digabung menjadi satu titik). Keempat database memakai periode yang **sama**: 365 hari terakhir sampai hari ini (WIB).
- **Harian vs tahunan:** udara, cuaca, dan titik panas bisa dilihat per hari. Kekeringan dihitung **per tahun**, karena satu kejadian butuh minimal {config.DROUGHT_MIN_DAYS} hari.
- **Indeks kualitas udara (AQI):** skala US AQI dari model CAMS dengan nama kategori seperti ISPU; nilai harian = rata-rata nilai per jam. Estimasi model, bukan pengukuran stasiun.
- **Titik panas:** deteksi satelit VIIRS di dalam batas wilayah kota (poligon resmi bila valid; untuk beberapa kota dipakai lingkaran seluas kota). Bukan konfirmasi kebakaran.
- **Kekeringan:** dihitung dari curah hujan harian NASA POWER (data model/satelit) dengan aturan hari tanpa hujan BMKG. Kekeringan meteorologis, **bukan** penetapan bencana resmi.

Sumber & atribusi: Open-Meteo.com (CC BY 4.0), NASA FIRMS / LANCE, NASA POWER, data wilayah Kemendagri (via cahyadsn/wilayah, MIT).
""")
