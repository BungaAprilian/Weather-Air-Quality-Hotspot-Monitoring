"""Pembantu scraping: pecah kota menjadi batch, dengan cadangan per-kota bila satu batch gagal."""
import pandas as pd


def chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def fetch_in_batches(cities, batch_size, call, parse, progress=None):
    """call(list_kota) -> list payload (urut sama). parse(payload, kota) -> DataFrame.
    Bila satu batch gagal, tiap kota dicoba sendiri-sendiri. Return (DataFrame, daftar_gagal)."""
    frames, failed, done = [], [], 0
    for batch in chunks(cities, batch_size):
        try:
            payloads = call(batch)
            if len(payloads) != len(batch):
                raise RuntimeError("jumlah lokasi pada jawaban API tidak sama dengan permintaan")
        except Exception:  # noqa: BLE001
            payloads = []
            for c in batch:
                try:
                    payloads.append(call([c])[0])
                except Exception as e:  # noqa: BLE001
                    payloads.append(None)
                    failed.append((c["kota"], str(e)[:160]))
        for c, p in zip(batch, payloads):
            if p is not None:
                try:
                    frames.append(parse(p, c))
                except Exception as e:  # noqa: BLE001
                    failed.append((c["kota"], f"format data tak terduga: {e}"[:160]))
        done += len(batch)
        if progress:
            progress(done, len(cities))
    if not frames:
        first = failed[0][1] if failed else "tidak ada data"
        raise RuntimeError(f"Semua kota gagal. Contoh galat: {first}")
    return pd.concat(frames, ignore_index=True), failed
