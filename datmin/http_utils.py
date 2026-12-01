"""Pemanggilan HTTP dengan ulang-coba otomatis dan pembatas laju (agar tidak kena batas API gratis)."""
import time
from collections import deque

import requests

from . import config

_session = requests.Session()
_session.headers.update({"User-Agent": config.USER_AGENT})


class ApiError(RuntimeError):
    """Kesalahan permanen dari API (mis. parameter ditolak) - tidak perlu diulang."""


class RateLimiter:
    """Menjaga total 'bobot' permintaan dalam 60 detik terakhir tidak melewati batas."""

    def __init__(self, per_minute: float):
        self.per_minute = per_minute
        self.events = deque()

    def wait(self, weight: float = 1.0):
        weight = min(weight, self.per_minute)
        while True:
            now = time.monotonic()
            while self.events and now - self.events[0][0] > 60:
                self.events.popleft()
            used = sum(w for _, w in self.events)
            if used + weight <= self.per_minute or not self.events:
                self.events.append((now, weight))
                return
            time.sleep(max(0.5, 60 - (now - self.events[0][0]) + 0.1))


open_meteo_limiter = RateLimiter(config.OPEN_METEO_WEIGHT_PER_MIN)


def _request(url, params, limiter=None, weight=1.0, timeout=None, retries=None, backoff=3):
    retries = retries or config.MAX_RETRIES
    timeout = timeout or config.REQUEST_TIMEOUT
    last = None
    for attempt in range(1, retries + 1):
        if limiter:
            limiter.wait(weight)
        try:
            r = _session.get(url, params=params, timeout=timeout)
            if r.status_code == 429:                       # kena batas laju -> tunggu lebih lama
                time.sleep(20 * attempt)
                last = "HTTP 429 (batas permintaan)"
                continue
            if 400 <= r.status_code < 500:
                try:
                    reason = r.json().get("reason") or r.text[:200]
                except Exception:  # noqa: BLE001
                    reason = r.text[:200]
                raise ApiError(f"HTTP {r.status_code}: {reason}")
            r.raise_for_status()
            return r
        except ApiError:
            raise
        except Exception as e:  # noqa: BLE001 - jaringan putus, timeout, 5xx
            last = e
            time.sleep(backoff * attempt)
    raise RuntimeError(f"Gagal memanggil {url} setelah {retries} percobaan: {last}")


def get_json(url, params, limiter=None, weight=1.0, **kw):
    return _request(url, params, limiter, weight, **kw).json()


def get_text(url, params=None, limiter=None, weight=1.0, **kw):
    return _request(url, params, limiter, weight, **kw).text
