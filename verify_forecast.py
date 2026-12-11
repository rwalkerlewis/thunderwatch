#!/usr/bin/env python3
"""Score hindcast forecast curves against observed GLM lightning.

Joins hindcast_curves.py output (p_hrrr, p_blend per hour) with
glm_hourly.py output (flash counts within 15/40/100 km), defines the
verification event as >=1 flash within EVENT_KM of the point during the
hour, and reports: per-day hour tables, Brier scores against climatology,
reliability by probability bin, and a 2x2 contingency at a threshold.

Usage (from repo root):
    python3 verify_forecast.py runs/fcst_4pl.csv runs/glm_4pl.csv \
        [--event-km 15] [--threshold 0.25] [--utc-offset -6]
"""
import argparse
import csv
from datetime import datetime, timedelta, timezone

EVENT_COL = {15.0: "n15", 40.0: "n40", 100.0: "n100"}


def load(path, key="hour_utc"):
    out = {}
    with open(path) as f:
        for row in csv.DictReader(f):
            out[row[key]] = row
    return out


def fnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def brier(pairs):
    return sum((p - o) ** 2 for p, o in pairs) / len(pairs) if pairs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fcst_csv")
    ap.add_argument("obs_csv")
    ap.add_argument("--event-km", type=float, default=15.0)
    ap.add_argument("--threshold", type=float, default=0.25)
    ap.add_argument("--utc-offset", type=float, default=-6.0)
    a = ap.parse_args()

    fc = load(a.fcst_csv)
    ob = load(a.obs_csv)
    ecol = EVENT_COL[a.event_km]
    joined = []
    for k in sorted(set(fc) & set(ob)):
        ph = fnum(fc[k]["p_hrrr"])
        pb = fnum(fc[k]["p_blend"])
        n = fnum(ob[k][ecol])
        n40 = fnum(ob[k]["n40"])
        n100 = fnum(ob[k]["n100"])
        dmin = fnum(ob[k]["dmin_km"])
        if n is None:
            continue
        t = datetime.strptime(k, "%Y-%m-%dT%HZ").replace(tzinfo=timezone.utc)
        joined.append({"k": k, "t": t, "p_hrrr": ph, "p_blend": pb,
                       "obs": 1.0 if n > 0 else 0.0, "n": int(n),
                       "n40": int(n40 or 0), "n100": int(n100 or 0),
                       "dmin": dmin})
    if not joined:
        print("no overlapping hours")
        return

    print(f"{len(joined)} scored hours, event = >=1 flash within "
          f"{a.event_km:.0f} km\n")
    day = None
    for r in joined:
        loc = r["t"] + timedelta(hours=a.utc_offset)
        if loc.date() != day:
            day = loc.date()
            print(f"--- {day} (local) "
                  f"{'hr':>4} {'p_hrrr':>7} {'p_blend':>8} {'obs':>4} "
                  f"{'n15':>4} {'n40':>4} {'n100':>5} {'dmin_km':>8}")
        ph = "" if r["p_hrrr"] is None else f"{r['p_hrrr']:.2f}"
        pb = "" if r["p_blend"] is None else f"{r['p_blend']:.2f}"
        flag = " <-- EVENT" if r["obs"] else ""
        print(f"{'':17}{loc:%H}00 {ph:>7} {pb:>8} {int(r['obs']):>4} "
              f"{r['n']:>4} {r['n40']:>4} {r['n100']:>5} "
              f"{'' if r['dmin'] is None else r['dmin']:>8}{flag}")

    base = sum(r["obs"] for r in joined) / len(joined)
    print(f"\nBase rate: {base:.3f} "
          f"({int(sum(r['obs'] for r in joined))}/{len(joined)} hours)")
    for name in ("p_hrrr", "p_blend"):
        pairs = [(r[name], r["obs"]) for r in joined if r[name] is not None]
        if not pairs:
            continue
        bs = brier(pairs)
        bs_clim = brier([(base, o) for _, o in pairs])
        skill = 1 - bs / bs_clim if bs_clim else float("nan")
        print(f"\n{name}: {len(pairs)} hrs  Brier {bs:.4f}  "
              f"climatology {bs_clim:.4f}  skill {skill:+.2f}")
        # reliability
        bins = [(0, .05), (.05, .2), (.2, .35), (.35, .5), (.5, 1.01)]
        print("  bin        n   mean_p  obs_freq")
        for lo, hi in bins:
            inb = [(p, o) for p, o in pairs if lo <= p < hi]
            if not inb:
                continue
            mp = sum(p for p, _ in inb) / len(inb)
            of = sum(o for _, o in inb) / len(inb)
            print(f"  {lo:.2f}-{hi:.2f} {len(inb):4d}   {mp:.3f}   {of:.3f}")
        # contingency at threshold
        hit = sum(1 for p, o in pairs if p >= a.threshold and o)
        fa = sum(1 for p, o in pairs if p >= a.threshold and not o)
        miss = sum(1 for p, o in pairs if p < a.threshold and o)
        cn = sum(1 for p, o in pairs if p < a.threshold and not o)
        print(f"  >= {a.threshold:.2f}: hits {hit}  false alarms {fa}  "
              f"misses {miss}  correct nulls {cn}")

    # distance context for forecast-high hours that did not verify at 15 km
    print("\nForecast-high (p_hrrr >= 0.35) hours vs nearest observed flash:")
    for r in joined:
        if r["p_hrrr"] is not None and r["p_hrrr"] >= 0.35:
            loc = r["t"] + timedelta(hours=a.utc_offset)
            print(f"  {loc:%m-%d %H}00 local  p={r['p_hrrr']:.2f}  "
                  f"n15={r['n']} n40={r['n40']} n100={r['n100']} "
                  f"dmin={r['dmin']}")


if __name__ == "__main__":
    main()
