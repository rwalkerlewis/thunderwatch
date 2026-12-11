#!/usr/bin/env python3
"""Observed hourly lightning near a point from the GLM archive.

For each requested hour, samples GLM L2 granules from the NOAA S3 archive
(every Nth 20-second file), extracts flash positions, and records the
flash count and minimum distance within two radii of the target point.
Results are cached to CSV so repeated analysis runs are free.

Usage (from repo root):
    python3 glm_hourly.py 39.085 -107.00 2026-08-17T15:00Z 2026-08-21T02:00Z \
        --out runs/glm_hours.csv [--sample 10]
"""
import argparse
import csv
import math
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import thunder_watch as tw


def hour_stats(lat, lon, h0, sample):
    """Flash stats for [h0, h0+1h): counts within radii, min distance (km).
    Downloads every Nth 20-s granule concurrently, parses serially (HDF5
    is not thread-safe), reusing thunder_watch's GLM helpers."""
    import concurrent.futures
    bucket = tw.glm_bucket_for(lon, h0)
    if bucket is None:
        return {"files": 0, "n15": "", "n40": "", "n100": "", "dmin_km": ""}
    keys = tw.list_glm_keys(bucket, h0, h0 + timedelta(hours=1)
                            - timedelta(seconds=1))
    keys = keys[::sample]
    counts = {15.0: 0, 40.0: 0, 100.0: 0}
    dmin = None
    blobs = []
    url = f"https://{bucket}.s3.amazonaws.com/{{}}"
    with concurrent.futures.ThreadPoolExecutor(tw.GLM_MAX_WORKERS) as pool:
        futs = [pool.submit(tw._http_get, url.format(key)) for _, key in keys]
        for fut in concurrent.futures.as_completed(futs):
            try:
                blobs.append(fut.result())
            except Exception:
                pass
    for data in blobs:
        try:
            flashes = tw._parse_glm_bytes(data)
        except Exception:
            continue
        for fa, fo, _en in flashes:
            dk = math.hypot((fo - lon) * 111.195 * math.cos(math.radians(lat)),
                            (fa - lat) * 111.195)
            if dmin is None or dk < dmin:
                dmin = dk
            for r in counts:
                if dk <= r:
                    counts[r] += 1
    return {"files": len(blobs), "n15": counts[15.0], "n40": counts[40.0],
            "n100": counts[100.0],
            "dmin_km": round(dmin, 1) if dmin is not None else ""}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lat", type=float)
    ap.add_argument("lon", type=float)
    ap.add_argument("start", help="UTC ISO, e.g. 2026-08-17T15:00Z")
    ap.add_argument("end")
    ap.add_argument("--sample", type=int, default=10,
                    help="use every Nth 20-s granule (10 -> 18 files/hour)")
    ap.add_argument("--out", default="runs/glm_hours.csv")
    a = ap.parse_args()

    def parse(sv):
        return datetime.strptime(sv.replace("Z", ""), "%Y-%m-%dT%H:%M") \
            .replace(tzinfo=timezone.utc)

    t0, t1 = parse(a.start), parse(a.end)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)

    done = {}
    if os.path.exists(a.out):
        with open(a.out) as f:
            for row in csv.DictReader(f):
                done[row["hour_utc"]] = row

    fields = ["hour_utc", "files", "n15", "n40", "n100", "dmin_km"]

    def flush():
        # union of everything ever fetched, not just this run's range
        allrows = sorted(done.values(), key=lambda r: r["hour_utc"])
        with open(a.out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(allrows)

    t = t0
    n_new = 0
    while t < t1:
        key = f"{t:%Y-%m-%dT%H}Z"
        if key not in done:
            st = hour_stats(a.lat, a.lon, t, a.sample)
            done[key] = {"hour_utc": key,
                         **{k: str(v) for k, v in st.items()}}
            n_new += 1
            print(f"{key}  files={st['files']:2d}  n15={st['n15']:3d} "
                  f"n40={st['n40']:3d} n100={st['n100']:4d} "
                  f"dmin={st['dmin_km']}")
            flush()
        t += timedelta(hours=1)
    flush()
    print(f"\n{n_new} new hours, {len(done)} total -> {a.out}")


if __name__ == "__main__":
    main()
