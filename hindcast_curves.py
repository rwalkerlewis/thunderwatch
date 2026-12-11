#!/usr/bin/env python3
"""Reconstruct what the forecast said, hour by hour, for past days.

For each day in the range, pulls the same-morning HRRR cycle (default 12Z,
0600 MDT - the run a same-day user would act on) from the AWS archive via
hrrr_direct, and the archived Open-Meteo blend for the same date, then
writes one CSV row per valid hour with both probability estimates and the
raw HRRR fields. Pair the output with glm_hourly.py's observation CSV in
verify_forecast.py.

Usage (from repo root):
    python3 hindcast_curves.py 39.085 -107.00 2026-08-17 4 \
        [--cycle-hour 12] [--out runs/fcst_4pl.csv]
"""
import argparse
import csv
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import thunder_watch as tw
from hrrr_direct import fetch_hrrr_curve


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lat", type=float)
    ap.add_argument("lon", type=float)
    ap.add_argument("start_date", help="YYYY-MM-DD (local hike days, UTC dates)")
    ap.add_argument("ndays", type=int)
    ap.add_argument("--cycle-hour", type=int, default=12,
                    help="HRRR cycle to score (12Z = 0600 MDT same-morning)")
    ap.add_argument("--out", default="runs/fcst_hindcast.csv")
    a = ap.parse_args()

    day0 = datetime.strptime(a.start_date, "%Y-%m-%d").replace(
        tzinfo=timezone.utc)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)

    rows = []
    for d in range(a.ndays):
        day = day0 + timedelta(days=d)
        cyc = day.replace(hour=a.cycle_hour)
        try:
            hrrr = fetch_hrrr_curve(
                a.lat, a.lon, hours_ahead=18, cycle=cyc,
                hourly_lightning_prob=tw.hourly_lightning_prob)
        except Exception as e:
            print(f"{cyc:%Y-%m-%d %HZ} HRRR failed: {e}")
            hrrr = {}
        try:
            blend = tw._fetch_openmeteo_curve(a.lat, a.lon, date_utc=day)
        except Exception as e:
            print(f"{day:%Y-%m-%d} blend failed: {e}")
            blend = {}
        for fh in range(1, 19):
            t = cyc + timedelta(hours=fh)
            h = hrrr.get(t, {})
            b = blend.get(t, {})
            rows.append({
                "hour_utc": f"{t:%Y-%m-%dT%H}Z",
                "cycle": f"{cyc:%Y%m%dt%Hz}",
                "p_hrrr": h.get("p", ""),
                "cape": h.get("cape", ""),
                "cin": h.get("cin", ""),
                "ltng": h.get("ltng", ""),
                "p_blend": b.get("p", ""),
            })
            print(f"{t:%m-%d %HZ}  p_hrrr={h.get('p','--'):>5}  "
                  f"cape={h.get('cape','--'):>6}  ltng={h.get('ltng','--'):>6}"
                  f"  p_blend={b.get('p','--'):>5}")
        with open(a.out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    print(f"\n{len(rows)} forecast hours -> {a.out}")


if __name__ == "__main__":
    main()
