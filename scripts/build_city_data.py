"""
Membangun data kota Indonesia (SEKALI saja; hasilnya sudah ada di datmin/data/).

Sumber : https://github.com/cahyadsn/wilayah  (db/wilayah_level_1_2.sql, sesuai Kepmendagri)
Keluar : datmin/data/kota.json         -> id, nama, provinsi, pulau, koordinat, jumlah penduduk
         datmin/data/batas_kota.json   -> poligon batas wilayah tiap kota (disederhanakan)

Catatan:
  * Ada 98 kota di Indonesia. Lima kota administrasi DKI Jakarta digabung menjadi
    satu titik "Jakarta" (agar peringkat tidak dipenuhi lima Jakarta) -> 94 kota.
  * Poligon disederhanakan (toleransi ~90 m) supaya file kecil; cukup akurat untuk
    memeriksa apakah sebuah titik panas berada di dalam kota.
  * VALIDASI: sebagian poligon di dump sumber rusak (mis. Langsa hanya 7 titik, Semarang terpecah
    jadi potongan kecil). Luas tiap poligon dibandingkan dengan luas resmi kota (kolom `luas`);
    bila selisihnya terlalu besar, poligon diganti LINGKARAN dengan luas yang sama di pusat kota.
    Daftar kota yang memakai lingkaran dicetak saat skrip dijalankan.

Jalankan (butuh internet):  python scripts/build_city_data.py
"""
import json
import os
import re
import urllib.request

import numpy as np

SQL_URL = "https://raw.githubusercontent.com/cahyadsn/wilayah/master/db/wilayah_level_1_2.sql"
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "datmin", "data")
TOLERANCE_DEG = 0.0008

PULAU = {"11": "Sumatera", "12": "Sumatera", "13": "Sumatera", "14": "Sumatera", "15": "Sumatera",
         "16": "Sumatera", "17": "Sumatera", "18": "Sumatera", "19": "Sumatera", "21": "Sumatera",
         "31": "Jawa", "32": "Jawa", "33": "Jawa", "34": "Jawa", "35": "Jawa", "36": "Jawa",
         "51": "Bali & Nusa Tenggara", "52": "Bali & Nusa Tenggara", "53": "Bali & Nusa Tenggara",
         "61": "Kalimantan", "62": "Kalimantan", "63": "Kalimantan", "64": "Kalimantan", "65": "Kalimantan",
         "71": "Sulawesi", "72": "Sulawesi", "73": "Sulawesi", "74": "Sulawesi", "75": "Sulawesi", "76": "Sulawesi",
         "81": "Maluku", "82": "Maluku", "91": "Papua", "92": "Papua", "93": "Papua", "94": "Papua",
         "95": "Papua", "96": "Papua", "97": "Papua"}

# Penyeragaman penulisan nama agar mudah dibaca / dicari
NAMA = {"Palangkaraya": "Palangka Raya", "Bau Bau": "Baubau", "Pangkal Pinang": "Pangkalpinang",
        "Tanjung Pinang": "Tanjungpinang", "Lubuk Linggau": "Lubuklinggau", "Padangsidimpuan": "Padang Sidempuan"}
PROVINSI = {"Daerah Istimewa Yogyakarta": "DI Yogyakarta", "Kepulauan Bangka Belitung": "Kep. Bangka Belitung"}


def rdp(points, eps):
    """Douglas-Peucker (iteratif) pada array Nx2."""
    n = len(points)
    if n < 4:
        return points
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        p, s, e = points[a + 1:b], points[a], points[b]
        d = e - s
        norm = np.hypot(*d)
        dist = np.hypot(*(p - s).T) if norm == 0 else np.abs(d[0] * (p[:, 1] - s[1]) - d[1] * (p[:, 0] - s[0])) / norm
        i = int(np.argmax(dist))
        if dist[i] > eps:
            k = a + 1 + i
            keep[k] = True
            stack += [(a, k), (k, b)]
    return points[keep]


def _is_point(p):
    return isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) for v in p)


def flatten_rings(node):
    """Ratakan struktur bersarang apa pun menjadi daftar cincin (tiap cincin = daftar [lat, lon])."""
    if not isinstance(node, list) or not node:
        return []
    if _is_point(node[0]):
        return [[p for p in node if _is_point(p)]]
    out = []
    for child in node:
        out += flatten_rings(child)
    return out


def ring_area_km2(ring):
    a = np.asarray(ring, dtype=float)
    y = a[:, 0] * 110.57
    x = a[:, 1] * 111.32 * np.cos(np.radians(a[:, 0].mean()))
    return 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def circle_ring(lat, lon, area_km2, n=36):
    r = (area_km2 / np.pi) ** 0.5
    th = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return [[round(lat + r / 110.57 * np.cos(t), 4), round(lon + r / (111.32 * np.cos(np.radians(lat))) * np.sin(t), 4)]
            for t in th] + [[round(lat + r / 110.57, 4), round(lon, 4)]]


def parse_rings(path_str, lat, lon, luas):
    """Return (cincin, metode, rasio_luas). metode = 'poligon' atau 'lingkaran'."""
    diff = path_str.count("[") - path_str.count("]")      # beberapa baris sumber kurang kurung penutup
    if diff > 0:
        path_str += "]" * diff
    try:
        rings = [r for r in flatten_rings(json.loads(path_str)) if len(r) >= 4]
    except ValueError:
        rings = []
    area = sum(ring_area_km2(r) for r in rings) if rings else 0.0
    ratio = area / luas if luas else 0.0
    if rings and 0.6 <= ratio <= 1.6:
        simp = []
        for r in rings:
            sr = rdp(np.asarray(r, dtype=float), TOLERANCE_DEG)
            if len(sr) >= 4:
                simp.append([[round(la, 4), round(lo, 4)] for la, lo in sr])
        return simp, "poligon", ratio
    return [circle_ring(lat, lon, luas)], "lingkaran", ratio


def main():
    print("Mengunduh", SQL_URL)
    sql = urllib.request.urlopen(SQL_URL, timeout=120).read().decode("utf-8", "ignore")
    head = re.compile(r"^\('(\d\d(?:\.\d\d)?)','([^']*)','([^']*)',\s*(-?[\d.]+),\s*(-?[\d.]+),\s*(-?[\d.]+),\s*(-?\d+),\s*([\d.]+),\s*([\d.]+)", re.M)
    prov, rows = {"31": "DKI Jakarta"}, []
    for m in head.finditer(sql):
        kode, nama, _, lat, lng, _, _, luas, pend = m.groups()
        if "." not in kode:
            prov[kode] = nama
        elif nama.startswith("Kota "):
            line = sql[m.start(): sql.index("\n", m.start())]
            path = line[line.index(", '[[") + 3: line.rindex("]', ") + 1]
            rings, metode, rasio = parse_rings(path, float(lat), float(lng), float(luas))
            rows.append(dict(kode=kode, nama=nama[5:], lat=float(lat), lng=float(lng), luas=float(luas),
                             penduduk=int(float(pend)), rings=rings, metode=metode, rasio=rasio))

    # gabungkan 5 kota administrasi Jakarta
    jak = [r for r in rows if r["kode"].startswith("31.")]
    rows = [r for r in rows if not r["kode"].startswith("31.")]
    w = np.array([r["penduduk"] for r in jak], dtype=float)
    rows.append(dict(kode="31", nama="Jakarta", lat=float(np.average([r["lat"] for r in jak], weights=w)),
                     lng=float(np.average([r["lng"] for r in jak], weights=w)), penduduk=int(w.sum()),
                     luas=sum(r["luas"] for r in jak), rings=[ring for r in jak for ring in r["rings"]],
                     metode="poligon" if all(r["metode"] == "poligon" for r in jak) else "campuran", rasio=1.0))
    rows.sort(key=lambda r: r["kode"])

    kota, batas = [], {}
    for i, r in enumerate(rows, start=1):
        kd = r["kode"][:2]
        nm = NAMA.get(r["nama"], r["nama"])
        pv = prov[kd]
        kota.append(dict(id_kota=i, kode_wilayah=r["kode"], kota=nm, provinsi=PROVINSI.get(pv, pv),
                         pulau=PULAU[kd], lintang=round(r["lat"], 4), bujur=round(r["lng"], 4),
                         penduduk=r["penduduk"]))
        batas[str(i)] = r["rings"]
    fallback = [f"{r['nama']} (rasio luas {r['rasio']:.2f})" for r in rows if r["metode"] != "poligon"]
    print(f"Poligon valid: {len(rows) - len(fallback)} kota | memakai lingkaran seluas kota: {len(fallback)}")
    for f in fallback:
        print("   -", f)
    os.makedirs(OUT_DIR, exist_ok=True)
    json.dump(kota, open(os.path.join(OUT_DIR, "kota.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    json.dump(batas, open(os.path.join(OUT_DIR, "batas_kota.json"), "w"), separators=(",", ":"))
    print(f"{len(kota)} kota tersimpan di {OUT_DIR}")


if __name__ == "__main__":
    main()
