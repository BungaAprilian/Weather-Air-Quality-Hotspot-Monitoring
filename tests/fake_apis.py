"""API tiruan (format sama dengan dokumentasi resmi) untuk menguji seluruh pipeline tanpa internet."""
from datetime import date, datetime, timedelta

import numpy as np

from datmin import config

RNG = np.random.default_rng(7)


def _dates(start, end):
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _coords(params):
    la = [float(x) for x in str(params["latitude"]).split(",")]
    lo = [float(x) for x in str(params["longitude"]).split(",")]
    return list(zip(la, lo))


def _range(params):
    if "start_date" in params:
        return date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])
    today = config.today_wib()
    return today - timedelta(days=int(params["past_days"])), today


def fake_weather(url, params, **kw):
    s, e = _range(params)
    out = []
    for la, lo in _coords(params):
        days = _dates(s, e)
        n = len(days)
        rain = np.where(RNG.random(n) < 0.4, RNG.gamma(2, 6, n), 0).round(1)
        t = 27 + 3 * np.sin(np.arange(n) / 58) + RNG.normal(0, 0.5, n)
        hours = [datetime.combine(d, datetime.min.time()) + timedelta(hours=h) for d in days for h in range(24)]
        out.append({"latitude": la, "longitude": lo,
                    "daily": {"time": [d.isoformat() for d in days], "temperature_2m_mean": t.round(1).tolist(),
                              "temperature_2m_max": (t + 4).round(1).tolist(), "temperature_2m_min": (t - 4).round(1).tolist(),
                              "precipitation_sum": rain.tolist(), "wind_speed_10m_max": RNG.uniform(5, 30, n).round(1).tolist()},
                    "hourly": {"time": [h.strftime("%Y-%m-%dT%H:%M") for h in hours],
                               "relative_humidity_2m": RNG.uniform(55, 95, len(hours)).round(0).tolist()}})
    return out if len(out) > 1 else out[0]


def fake_air(url, params, **kw):
    s, e = _range(params)
    out = []
    for la, lo in _coords(params):
        base = 40 + (hash((round(la, 1), round(lo, 1))) % 120)         # tiap kota punya tingkat polusi berbeda
        times = [datetime.combine(d, datetime.min.time()) + timedelta(hours=h) for d in _dates(s, e) for h in range(24)]
        n = len(times)
        aqi = np.clip(base + RNG.normal(0, 25, n), 5, 320)
        out.append({"hourly": {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in times],
                               "pm2_5": (aqi / 3).round(1).tolist(), "pm10": (aqi / 2).round(1).tolist(),
                               "nitrogen_dioxide": RNG.uniform(2, 30, n).round(1).tolist(),
                               "sulphur_dioxide": RNG.uniform(1, 15, n).round(1).tolist(),
                               "carbon_monoxide": RNG.uniform(100, 400, n).round(0).tolist(),
                               "ozone": RNG.uniform(10, 80, n).round(0).tolist(), "us_aqi": aqi.round(0).tolist()}})
    return out if len(out) > 1 else out[0]


def fake_power(url, params, **kw):
    s = datetime.strptime(params["start"], "%Y%m%d").date()
    e = datetime.strptime(params["end"], "%Y%m%d").date()
    lat = float(params["latitude"])
    base = date(2025, 1, 1)
    rng = np.random.default_rng(int(abs(lat) * 1000) + 1)
    full = np.where(rng.random(1200) < 0.45, rng.gamma(2, 5, 1200), 0.2).round(2)   # deret tetap per kota
    if int(abs(lat) * 10) % 3 == 0:                                    # sepertiga kota: kemarau panjang 40 hari
        k = (config.today_wib() - base).days
        full[k - 80:k - 40] = 0.1
    days = _dates(s, e)
    vals = [float(full[(d - base).days]) for d in days]
    vals[-2:] = [-999.0, -999.0]                                       # data terbaru belum rilis
    return {"properties": {"parameter": {"PRECTOTCORR": {d.strftime("%Y%m%d"): v for d, v in zip(days, vals)}}}}


def fake_firms(url, params=None, **kw):
    from datmin.http_utils import ApiError
    parts = url.split("/")
    source, days, d0 = parts[-4], int(parts[-2]), date.fromisoformat(parts[-1])
    if not 1 <= days <= 5:                                           # FIRMS asli menolak rentang > 5 hari
        raise ApiError("HTTP 400: Invalid day range. Expects [1..5].")
    head = "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,version,bright_ti5,frp,daynight\n"
    rows = []
    cities = [c for c in config.CITIES if c["kota"] in ("Palangka Raya", "Pontianak", "Dumai", "Jambi", "Semarang", "Surabaya")]
    for i in range(days):
        d = d0 + timedelta(days=i)
        RNG = np.random.default_rng(d.toordinal())          # deterministik per hari, seperti data asli
        for c in cities:
            for _ in range(RNG.integers(0, 4)):                        # titik di sekitar pusat kota (sebagian jatuh di dalam batas)
                la, lo = c["lintang"] + RNG.normal(0, 0.04), c["bujur"] + RNG.normal(0, 0.04)
                rows.append(f"{la:.5f},{lo:.5f},{RNG.uniform(300,360):.1f},0.4,0.4,{d},{RNG.integers(0,2359)},N,VIIRS,{RNG.choice(['l','n','n','h'])},2.0NRT,290,{RNG.uniform(1,40):.1f},{RNG.choice(['D','N'])}")
        for _ in range(5):                                             # titik di laut/hutan: harus tersaring
            rows.append(f"{RNG.uniform(-10,5):.5f},{RNG.uniform(120,140):.5f},330,0.4,0.4,{d},530,N,VIIRS,n,2.0NRT,290,9.5,N")
    return head + "\n".join(rows) + "\n"


def install(monkeypatch):
    import datmin.scrape_air_quality as aq, datmin.scrape_drought as dr, datmin.scrape_fire as fi, datmin.scrape_weather as we
    monkeypatch.setattr(we, "get_json", fake_weather)
    monkeypatch.setattr(aq, "get_json", fake_air)
    monkeypatch.setattr(dr, "get_json", fake_power)
    monkeypatch.setattr(fi, "get_text", fake_firms)
    monkeypatch.setattr(dr.time, "sleep", lambda *_: None)
