"""
PIPELINE: scraping -> wrangling -> 4 database DuckDB -> lake.

    python -m datmin.pipeline                      # otomatis: isi 1 tahun bila kosong, selain itu lanjut dari data terakhir
    python -m datmin.pipeline --full               # ambil ulang seluruh 1 tahun
    python -m datmin.pipeline --only udara cuaca   # hanya sumber tertentu
    python -m datmin.pipeline --cities 8 --days 60 # uji cepat

Tiap sumber berjalan terpisah: kegagalan satu sumber tidak menghentikan yang lain.
"""
import argparse
import traceback
from datetime import timedelta

import pandas as pd

from . import config, drought, lake, store, wrangle
from .scrape_air_quality import fetch_air_quality
from .scrape_drought import fetch_rain
from .scrape_fire import MissingKey, fetch_hotspots
from .scrape_weather import fetch_weather


def _iso(d):
    return pd.Timestamp(d).date().isoformat()


TABLE_OF = {"udara": ("udara", "tanggal"), "cuaca": ("cuaca", "tanggal"), "titik_panas": ("titik_panas", "tanggal"),
            "kekeringan": ("hujan_harian", "tanggal")}


def _plan(name, start, end, full):
    """Tentukan rentang ambil: penuh (backfill) atau lanjut dari data terakhir (+ tumpang tindih)."""
    if full:
        return start, end, True
    st = store.read_status().get("sumber", {}).get(name, {})
    lo, hi = st.get("terisi_dari"), st.get("terisi_sampai")
    if not lo or not hi:
        cov = store.coverage(name, TABLE_OF[name][0]) if name != "titik_panas" else None
        if not cov:
            return start, end, True
        lo, hi = cov[0].isoformat(), cov[1].isoformat()
    lo, hi = pd.Timestamp(lo).date(), pd.Timestamp(hi).date()
    if lo > start + timedelta(days=7):
        return start, end, True
    return max(start, hi - timedelta(days=config.OVERLAP_DAYS[name])), end, False


def _progress(name):
    def cb(*a):
        d, t = a[-2], a[-1]
        label = f"{a[0]} " if len(a) == 3 else ""
        store.update_status(name, progres=f"{label}{d}/{t}")
    return cb


def _note(stats, failed):
    n = f"{stats['baris_keluar']:,} baris"
    if failed:
        n += f"; {len(failed)} kota/permintaan gagal (mis. {failed[0][0]})"
    return n


def _run_udara(cities, start, end, full):
    a, b, backfill = _plan("udara", start, end, full)
    raw, failed = fetch_air_quality(cities, a, b, _progress("udara"))
    df, st = wrangle.clean_udara(raw)
    store.upsert("udara", "udara", df)
    store.prune("udara", "udara", "tanggal", start)
    return dict(terisi_dari=_iso(start if backfill else store.read_status()["sumber"]["udara"].get("terisi_dari", start)),
                terisi_sampai=_iso(b), baris_terakhir=len(df), catatan=_note(st, failed), pembersihan=st)


def _run_cuaca(cities, start, end, full):
    a, b, backfill = _plan("cuaca", start, end, full)
    raw, failed = fetch_weather(cities, a, b, _progress("cuaca"))
    df, st = wrangle.clean_cuaca(raw)
    store.upsert("cuaca", "cuaca", df)
    store.prune("cuaca", "cuaca", "tanggal", start)
    return dict(terisi_dari=_iso(start if backfill else store.read_status()["sumber"]["cuaca"].get("terisi_dari", start)),
                terisi_sampai=_iso(b), baris_terakhir=len(df), catatan=_note(st, failed), pembersihan=st)


def _run_titik_panas(cities, start, end, full):
    a, b, backfill = _plan("titik_panas", start, end, full)
    raw, failed = fetch_hotspots(a, b, _progress("titik_panas"))
    df, st = wrangle.clean_titik_panas(raw)
    store.upsert("titik_panas", "titik_panas", df)
    store.prune("titik_panas", "titik_panas", "tanggal", start)
    return dict(terisi_dari=_iso(start if backfill else store.read_status()["sumber"]["titik_panas"].get("terisi_dari", start)),
                terisi_sampai=_iso(b), baris_terakhir=len(df), catatan=_note(st, failed), pembersihan=st)


def _run_kekeringan(cities, start, end, full):
    lookback = start - timedelta(days=config.DROUGHT_LOOKBACK_DAYS)
    a, b, backfill = _plan("kekeringan", lookback, end, full)
    raw, failed = fetch_rain(cities, a, b, _progress("kekeringan"))
    new, st = wrangle.clean_hujan(raw)
    old = store.read_df("kekeringan", "SELECT id_kota, tanggal, hujan_mm FROM hujan_harian")
    rain = pd.concat([old, new[["id_kota", "tanggal", "hujan_mm"]]], ignore_index=True)
    rain["tanggal"] = pd.to_datetime(rain["tanggal"])
    rain = rain.drop_duplicates(subset=["id_kota", "tanggal"], keep="last")
    rain = rain[rain["tanggal"] >= pd.Timestamp(lookback)]
    daily = drought.compute_daily(rain)                      # hitung ulang rentetan dari seluruh data hujan
    daily["diambil_pada"] = store.utc_now()
    last = pd.to_datetime(daily["tanggal"]).max()
    ev = drought.events(daily, start, end)
    year = drought.yearly(daily, ev, start, end)
    store.replace("kekeringan", "hujan_harian", daily)
    store.replace("kekeringan", "kejadian_kekeringan", ev)
    store.replace("kekeringan", "kekeringan_tahunan", year)
    return dict(terisi_dari=_iso(start if backfill else store.read_status()["sumber"]["kekeringan"].get("terisi_dari", start)),
                terisi_sampai=_iso(last), baris_terakhir=len(year), catatan=_note(st, failed) + f"; {int(year['kejadian'].sum())} kejadian",
                pembersihan=st)


RUNNERS = {"udara": _run_udara, "cuaca": _run_cuaca, "titik_panas": _run_titik_panas, "kekeringan": _run_kekeringan}


def run_source(name, cities=None, days=None, full=False, log=print):
    """Jalankan satu sumber & catat statusnya (dibaca dashboard). Tidak pernah melempar galat."""
    cities = cities or config.CITIES
    end = config.today_wib()
    start = end - timedelta(days=(days or config.WINDOW_DAYS) - 1)
    store.update_status(name, status="berjalan", progres="", pesan="", terakhir_coba=store.utc_now().isoformat())
    try:
        info = RUNNERS[name](cities, start, end, full)
        store.update_status(name, status="ok", progres="", pesan="", terakhir_sukses=store.utc_now().isoformat(), **info)
        log(f"[{name}] selesai - {info['catatan']}")
        return True
    except MissingKey as e:
        store.update_status(name, status="butuh_kunci", progres="", pesan=str(e))
        log(f"[{name}] dilewati - {e}")
    except Exception as e:  # noqa: BLE001
        store.update_status(name, status="gagal", progres="", pesan=str(e)[:400])
        log(f"[{name}] GAGAL - {e}")
        log(traceback.format_exc(limit=3))
    return False


def sync_kota():
    """Salinan tabel `kota` di setiap database sumber."""
    store.init_store()
    for name in config.SOURCE_DBS:
        store.replace(name, "kota", pd.DataFrame(config.CITIES))


def run_all(sources=None, cities=None, days=None, full=False, log=print):
    sync_kota()
    store.update_status(None, berjalan=True, mulai=store.utc_now().isoformat())
    result = {s: run_source(s, cities, days, full, log) for s in (sources or config.SOURCES)}
    lake.run_lake(log)                                       # gabungkan 4 database -> lake (+ MotherDuck)
    store.update_status(None, berjalan=False, selesai=store.utc_now().isoformat())
    return result


def main():
    p = argparse.ArgumentParser(description="Ambil & perbarui data lingkungan 94 kota Indonesia (DuckDB)")
    p.add_argument("--full", action="store_true", help="ambil ulang seluruh 1 tahun")
    p.add_argument("--only", nargs="+", choices=config.SOURCES, help="hanya sumber tertentu")
    p.add_argument("--cities", type=int, help="batasi jumlah kota (uji cepat)")
    p.add_argument("--days", type=int, help="batasi jumlah hari ke belakang (uji cepat)")
    p.add_argument("--force", action="store_true", help="jalan walau updater live sedang aktif")
    a = p.parse_args()
    store.init_store()
    if store.updater_alive() and not a.force:
        print("Updater LIVE sedang berjalan; data diperbarui otomatis. Gunakan --force untuk tetap menjalankan.")
        return
    run_all(a.only, config.CITIES[: a.cities] if a.cities else None, a.days, a.full)


if __name__ == "__main__":
    main()
