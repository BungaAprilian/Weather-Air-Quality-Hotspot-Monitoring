"""
UPDATE LIVE: memperbarui data di latar belakang sesuai jadwal tiap sumber.

    python -m datmin.live                 # proses terpisah (cocok untuk server)
    (dashboard) menjalankannya otomatis di thread latar belakang, kecuali DATMIN_LIVE=0

Jadwal (config.REFRESH_MINUTES): udara & titik panas tiap 60 menit, cuaca 3 jam, kekeringan 12 jam.
Pertama kali (data kosong) otomatis mengambil 1 tahun penuh. Hanya satu updater boleh aktif.
"""
import threading
import time
from datetime import datetime

from . import config, lake, store
from .pipeline import run_source, sync_kota

_thread = None
_stop = threading.Event()
_wake = threading.Event()


def _due(name) -> bool:
    st = store.read_status().get("sumber", {}).get(name, {})
    last = st.get("terakhir_coba")
    if not last:
        return True
    minutes = config.REFRESH_MINUTES[name]
    if st.get("status") in ("gagal", "butuh_kunci"):
        minutes = min(minutes, 15)                       # coba lagi lebih cepat bila gagal
    age = (store.utc_now() - datetime.fromisoformat(last)).total_seconds() / 60
    return age >= minutes


def tick(log=print):
    store.init_store()
    due = [s for s in config.SOURCES if _due(s)]
    if not due:
        return
    sync_kota()
    store.update_status(None, berjalan=True, mulai=store.utc_now().isoformat())
    for s in due:
        if _stop.is_set():
            break
        run_source(s, log=log)
    lake.run_lake(log)                                   # gabungkan ulang ke lake setelah ada data baru
    store.update_status(None, berjalan=False, selesai=store.utc_now().isoformat())


def _beat():
    while not _stop.is_set():
        store.heartbeat()
        _stop.wait(30)


def _retry_failed_now():
    """Setelah aplikasi dijalankan ulang (mis. kunci/kode sudah diperbaiki), sumber yang belum 'ok' dicoba lagi sekarang."""
    for s, info in store.read_status().get("sumber", {}).items():
        if s in config.SOURCES and info.get("status") in ("gagal", "butuh_kunci", "berjalan"):
            store.update_status(s, terakhir_coba=None, status="menunggu")


def _loop(log=print):
    _retry_failed_now()
    threading.Thread(target=_beat, daemon=True).start()
    while not _stop.is_set():
        try:
            tick(log)
        except Exception as e:  # noqa: BLE001
            log(f"[live] galat: {e}")
        _wake.wait(30)
        _wake.clear()
    store.release_updater()


def ensure_background(log=lambda *_: None) -> str:
    """Mulai updater di thread latar belakang bila belum ada. Return 'aktif' | 'proses-lain'."""
    global _thread
    if _thread and _thread.is_alive():
        return "aktif"
    if not store.acquire_updater():
        return "proses-lain"
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(log,), daemon=True, name="datmin-live")
    _thread.start()
    return "aktif"


def request_refresh_now():
    """Paksa semua sumber dianggap jatuh tempo (tombol 'Perbarui sekarang')."""
    for s in config.SOURCES:
        st = store.read_status().get("sumber", {}).get(s, {})
        if st.get("status") != "berjalan":
            store.update_status(s, terakhir_coba=None)
    _wake.set()


def main():
    import atexit
    if not store.acquire_updater():
        print("Updater lain sudah berjalan.")
        return
    atexit.register(store.release_updater)
    print("Updater LIVE aktif. Tekan Ctrl+C untuk berhenti.")
    try:
        _loop(print)
    except KeyboardInterrupt:
        _stop.set()
        print("Dihentikan.")


if __name__ == "__main__":
    main()
