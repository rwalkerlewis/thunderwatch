#!/usr/bin/env python3
"""Figures for a forecast-vs-observation verification episode.

Reads hindcast_curves.py and glm_hourly.py CSVs and renders:
  1. fig_timeseries.png  - forecast P curves vs observed lightning, with
     on-trail windows and pass crossings overlaid
  2. fig_reliability.png - reliability diagram, raw vs calibration v0
  3. fig_anatomy.png     - forecast P vs nearest observed flash distance
     (the corridor-vs-point finding in one scatter)

Usage (from repo root):
    python3 verify_figures.py runs/fcst_4pl.csv runs/glm_4pl.csv \
        [--utc-offset -6] [--outdir runs]
"""
import argparse
import csv
import os
from datetime import datetime, timedelta, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

CAL_EXP = 1.35

# Four Pass Loop, Aug 2026: on-trail windows and verified pass crossings,
# local time. Edit for other episodes.
TRAIL_WINDOWS = [("2026-08-17 05:30", "2026-08-17 14:30"),
                 ("2026-08-18 06:10", "2026-08-18 19:28"),
                 ("2026-08-19 06:27", "2026-08-19 11:15"),
                 ("2026-08-20 05:57", "2026-08-20 13:30")]
PASSES = [("2026-08-18 09:00", "W Maroon"), ("2026-08-18 10:40", "Frigid Air"),
          ("2026-08-19 09:30", "Trail Rider"), ("2026-08-20 09:30", "Buckskin")]


def fnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fcst_csv")
    ap.add_argument("obs_csv")
    ap.add_argument("--utc-offset", type=float, default=-6.0)
    ap.add_argument("--outdir", default="runs")
    a = ap.parse_args()
    off = timedelta(hours=a.utc_offset)

    fc = {r["hour_utc"]: r for r in csv.DictReader(open(a.fcst_csv))}
    ob = {r["hour_utc"]: r for r in csv.DictReader(open(a.obs_csv))}

    def t_local(k):
        return datetime.strptime(k, "%Y-%m-%dT%HZ").replace(
            tzinfo=timezone.utc) + off

    # ---------- figure 1: timeseries ----------
    fig, (ax, axd) = plt.subplots(
        2, 1, figsize=(13, 6.5), sharex=True,
        gridspec_kw={"height_ratios": [2.4, 1]})
    ks = sorted(set(fc) | set(ob))
    th = [(t_local(k), fnum(fc[k]["p_hrrr"])) for k in sorted(fc)]
    tb = [(t_local(k), fnum(fc[k]["p_blend"])) for k in sorted(fc)]
    ax.plot([t for t, p in th], [p for t, p in th], "-", lw=1.8,
            color="#c0392b", label="P HRRR (12Z same-morning)")
    ax.plot([t for t, p in tb],
            [p for t, p in tb], "--", lw=1.4,
            color="#2980b9", label="P blend (archived)")
    for k in sorted(ob):
        t = t_local(k)
        n15, n40, n100 = (fnum(ob[k]["n15"]) or 0, fnum(ob[k]["n40"]) or 0,
                          fnum(ob[k]["n100"]) or 0)
        if n15:
            ax.plot(t, 1.0, "v", ms=11, color="red", zorder=5)
        elif n40:
            ax.plot(t, 1.0, "v", ms=8, color="darkorange", zorder=5)
        elif n100:
            ax.plot(t, 1.0, "v", ms=5, color="grey", zorder=5)
    for w0, w1 in TRAIL_WINDOWS:
        ax.axvspan(datetime.fromisoformat(w0).replace(tzinfo=timezone(off)),
                   datetime.fromisoformat(w1).replace(tzinfo=timezone(off)),
                   color="green", alpha=0.10)
    for pt, name in PASSES:
        t = datetime.fromisoformat(pt).replace(tzinfo=timezone(off))
        ax.axvline(t, color="green", lw=0.8, ls=":")
        ax.annotate(name, (t, 0.93), rotation=90, fontsize=8,
                    ha="right", va="top", color="darkgreen")
    ax.plot([], [], "v", ms=11, color="red", ls="",
            label="observed flash <=15 km (hour)")
    ax.plot([], [], "v", ms=8, color="darkorange", ls="", label="<=40 km")
    ax.plot([], [], "v", ms=5, color="grey", ls="", label="<=100 km")
    ax.fill_between([], [], color="green", alpha=0.10)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("P(lightning near route, hour)")
    ax.legend(loc="upper left", fontsize=8, ncol=2)
    ax.set_title("Four Pass Loop Aug 17-20 2026: same-morning forecast vs "
                 "observed GLM lightning (green = on trail)")

    td = [(t_local(k), fnum(ob[k]["dmin_km"])) for k in sorted(ob)]
    axd.plot([t for t, d in td], [d for t, d in td], "-", lw=1.2,
             color="#555", drawstyle="steps-mid")
    axd.axhline(15, color="red", lw=0.8, ls="--")
    axd.axhline(40, color="darkorange", lw=0.8, ls="--")
    axd.set_ylim(0, 160)
    axd.set_ylabel("nearest flash (km)")
    axd.invert_yaxis()
    axd.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d\n%H00"))
    for lab, x in (("15 km", 15), ("40 km", 40)):
        axd.annotate(lab, (ax.get_xlim()[0], x), fontsize=7, va="bottom")
    fig.tight_layout()
    p1 = os.path.join(a.outdir, "fig_timeseries.png")
    fig.savefig(p1, dpi=140)

    # ---------- figure 2: reliability ----------
    pairs = []
    for k in set(fc) & set(ob):
        p, n = fnum(fc[k]["p_hrrr"]), fnum(ob[k]["n15"])
        if p is not None and n is not None:
            pairs.append((p, 1.0 if n else 0.0))
    bins = [(0, .05), (.05, .2), (.2, .35), (.35, .5), (.5, 1.01)]
    fig2, ax2 = plt.subplots(figsize=(5.6, 5.6))
    ax2.plot([0, 1], [0, 1], "k:", lw=1)
    for name, xf, color in [("HRRR raw", lambda p: p, "#c0392b"),
                            (f"HRRR ^{CAL_EXP} (cal v0)",
                             lambda p: p ** CAL_EXP, "#27ae60")]:
        xs, ys, ns = [], [], []
        for lo, hi in bins:
            inb = [(xf(p), o) for p, o in pairs if lo <= xf(p) < hi]
            if not inb:
                continue
            xs.append(sum(p for p, _ in inb) / len(inb))
            ys.append(sum(o for _, o in inb) / len(inb))
            ns.append(len(inb))
        ax2.plot(xs, ys, "o-", color=color, label=name)
        for x, y, n in zip(xs, ys, ns):
            ax2.annotate(f"n={n}", (x, y), fontsize=7,
                         xytext=(4, 4), textcoords="offset points")
    ax2.set_xlabel("forecast P (15 km event)")
    ax2.set_ylabel("observed frequency")
    ax2.set_xlim(0, 0.7)
    ax2.set_ylim(0, 0.7)
    ax2.legend(fontsize=8)
    ax2.set_title("Reliability, 67 h (perfect = dotted)")
    fig2.tight_layout()
    p2 = os.path.join(a.outdir, "fig_reliability.png")
    fig2.savefig(p2, dpi=140)

    # ---------- figure 3: false-alarm anatomy ----------
    fig3, ax3 = plt.subplots(figsize=(7, 5))
    for k in sorted(set(fc) & set(ob)):
        p, d = fnum(fc[k]["p_hrrr"]), fnum(ob[k]["dmin_km"])
        if p is None or p < 0.005:
            continue
        d = d if d is not None else 700
        t = t_local(k)
        color = {17: "#8e44ad", 18: "#2980b9", 19: "#c0392b",
                 20: "#e67e22"}.get(t.day, "grey")
        ax3.plot(max(d, 3), p, "o", ms=7, color=color, alpha=0.85)
        if d <= 15:
            ax3.annotate(f"{t:%d %H}00", (d, p), fontsize=7,
                         xytext=(6, -2), textcoords="offset points")
    ax3.axvline(15, color="red", ls="--", lw=1)
    ax3.axvline(40, color="darkorange", ls="--", lw=1)
    ax3.set_xscale("log")
    ax3.set_xlabel("nearest observed flash that hour (km, log)")
    ax3.set_ylabel("forecast P HRRR")
    for day, color in [(17, "#8e44ad"), (18, "#2980b9"), (19, "#c0392b"),
                       (20, "#e67e22")]:
        ax3.plot([], [], "o", color=color, label=f"Aug {day}")
    ax3.legend(fontsize=8)
    ax3.set_title("Forecast conviction vs where lightning actually was\n"
                  "(left of red line = point-scale hit; corridor skill "
                  "lives between the lines)")
    fig3.tight_layout()
    p3 = os.path.join(a.outdir, "fig_anatomy.png")
    fig3.savefig(p3, dpi=140)

    print(p1, p2, p3, sep="\n")


if __name__ == "__main__":
    main()
