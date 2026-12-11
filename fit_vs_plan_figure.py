#!/usr/bin/env python3
"""Figure comparing a route projection against what a FIT file recorded.

Three panels:
  1. distance vs clock time - planned curve against the actual track,
     with the gap at named marks annotated
  2. elevation profile, planned geometry against recorded geometry
  3. pace decomposition - moving vs stopped, and the factor the model
     assumed against the factor the activity actually ran

Usage (from repo root):
    python3 fit_vs_plan_figure.py ACTIVITY.fit ROUTE.gpx \
        --pace-factor 0.54 --utc-offset -6 --out runs/fig_plan_vs_fit.png
        [--climb-factor 0.62] [--descent-factor 0.48]
        [--mark "West Maroon=2.7" --mark "Frigid Air=7.2"]
"""
import argparse
import os
import sys
from datetime import timedelta

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fit_analyze import load_fit, tobler_hours
from thunder_watch import load_gpx, route_timeline

PLAN_C = "#c0392b"
ACT_C = "#1f6feb"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fit")
    ap.add_argument("route")
    ap.add_argument("--pace-factor", type=float, default=0.7)
    ap.add_argument("--climb-factor", type=float, default=None)
    ap.add_argument("--descent-factor", type=float, default=None)
    ap.add_argument("--utc-offset", type=float, default=-6.0)
    ap.add_argument("--start", default=None,
                    help="planned start, local HH:MM (default: FIT start)")
    ap.add_argument("--mark", action="append", default=[],
                    help='named point as "Label=route_km", repeatable')
    ap.add_argument("--title", default=None)
    ap.add_argument("--out", default="runs/fig_plan_vs_fit.png")
    a = ap.parse_args()
    off = timedelta(hours=a.utc_offset)

    R = load_fit(a.fit)
    pts = load_gpx(a.route)
    t0 = R[0]["t"]
    if a.start:
        hh, mm = (int(x) for x in a.start.split(":"))
        t0 = (R[0]["t"] + off).replace(hour=hh, minute=mm, second=0) - off
    tl = route_timeline(pts, t0, a.pace_factor,
                        climb_factor=a.climb_factor,
                        descent_factor=a.descent_factor)

    fig = plt.figure(figsize=(12.5, 9))
    gs = fig.add_gridspec(3, 1, height_ratios=[2.3, 1.5, 1.2], hspace=0.35)

    # ---- panel 1: distance vs clock ----
    ax = fig.add_subplot(gs[0])
    ax.plot([p[0] + off for p in tl], [p[4] for p in tl], "-", lw=2.2,
            color=PLAN_C, label=f"planned (factor {a.pace_factor})")
    ax.plot([r["t"] + off for r in R], [(r["d"] or 0) / 1000.0 for r in R],
            "-", lw=2.2, color=ACT_C, label="actual (FIT)")
    for spec in a.mark:
        label, _, kmtxt = spec.partition("=")
        km = float(kmtxt)
        pt = next((p for p in tl if p[4] >= km), tl[-1])
        act = next((r for r in R if (r["d"] or 0) / 1000.0 >= km), R[-1])
        dt_min = (act["t"] - pt[0]).total_seconds() / 60.0
        ax.plot([pt[0] + off, act["t"] + off], [km, km], "k-", lw=1, alpha=.5)
        ax.plot(pt[0] + off, km, "o", color=PLAN_C, ms=6)
        ax.plot(act["t"] + off, km, "o", color=ACT_C, ms=6)
        ax.annotate(f"{label}  {dt_min:+.0f} min",
                    ((act["t"] + off), km), fontsize=8,
                    xytext=(8, -3), textcoords="offset points")
    end_gap = (R[-1]["t"] - tl[-1][0]).total_seconds() / 60.0
    ax.annotate(f"end {end_gap:+.0f} min",
                (R[-1]["t"] + off, (R[-1]["d"] or 0) / 1000.0), fontsize=8,
                xytext=(8, -3), textcoords="offset points")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H%M"))
    ax.set_ylabel("distance (km)")
    ax.legend(loc="upper left", fontsize=9)
    ax.set_title(a.title or "Plan vs recorded")
    ax.grid(alpha=.25)

    # ---- panel 2: elevation profiles ----
    ax2 = fig.add_subplot(gs[1])
    ax2.plot([p[4] for p in tl], [p[3] for p in tl], "-", lw=1.8,
             color=PLAN_C, label=f"route file ({tl[-1][4]:.2f} km)")
    ax2.plot([(r["d"] or 0) / 1000.0 for r in R], [r["ele"] for r in R],
             "-", lw=1.8, color=ACT_C,
             label=f"recorded ({(R[-1]['d'] or 0)/1000.0:.2f} km)")
    ax2.set_xlabel("distance (km)")
    ax2.set_ylabel("elevation (m)")
    ax2.legend(fontsize=8, loc="lower center")
    ax2.grid(alpha=.25)

    # ---- panel 3: decomposition ----
    ax3 = fig.add_subplot(gs[2])
    ax3.axis("off")
    ipass = max(range(len(R)), key=lambda i: R[i]["ele"])
    mv = st = 0.0
    mvd = 0.0
    for x, y in zip(R, R[1:]):
        dt = (y["t"] - x["t"]).total_seconds()
        if dt <= 0 or dt > 600 or x["d"] is None or y["d"] is None:
            continue
        v = (y["d"] - x["d"]) / dt
        if v < 0.3:
            st += dt
        else:
            mv += dt
            mvd += (y["d"] - x["d"]) / 1000.0
    obs_h = (R[-1]["t"] - R[0]["t"]).total_seconds() / 3600.0
    f_day = tobler_hours(R, 0, len(R) - 1) / obs_h
    f_climb = tobler_hours(R, 0, ipass) / max(
        (R[ipass]["t"] - R[0]["t"]).total_seconds() / 3600.0, 1e-6)
    rows = [
        ("planned duration", f"{(tl[-1][0]-tl[0][0]).total_seconds()/3600:.2f} h",
         "actual duration", f"{obs_h:.2f} h"),
        ("route file length", f"{tl[-1][4]:.2f} km",
         "odometer", f"{(R[-1]['d'] or 0)/1000.0:.2f} km"),
        ("assumed factor", f"{a.pace_factor:.2f} (route geometry)",
         "true factor", f"{f_day:.2f} day / {f_climb:.2f} climb"),
        ("", "", "moving vs stopped",
         f"{mv/3600:.2f} h at {mvd/(mv/3600):.2f} km/h  |  "
         f"{st/3600:.2f} h stopped ({st/(st+mv)*100:.0f}%)"),
    ]
    y = 0.92
    for l1, v1, l2, v2 in rows:
        if l1:
            ax3.text(0.00, y, l1, fontsize=9, color="#555")
            ax3.text(0.20, y, v1, fontsize=9, color=PLAN_C, weight="bold")
        ax3.text(0.45, y, l2, fontsize=9, color="#555")
        ax3.text(0.65, y, v2, fontsize=9, color=ACT_C, weight="bold")
        y -= 0.26

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    fig.savefig(a.out, dpi=140, bbox_inches="tight")
    print(a.out)


if __name__ == "__main__":
    main()
