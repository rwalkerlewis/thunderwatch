#!/usr/bin/env python3
"""Overview map for a multi-day trip: one frame, each day's segment in its
own colour, camps, classified crests, and water sources with arrival
times, on 3DEP relief.

Usage (from repo root):
    python3 trip_map.py --out map.png --utc-offset -7 \
        --pace-factor 0.70 --climb-factor 0.62 --descent-factor 0.90 \
        --day "examples/hswp_d1b.gpx,2026-09-11T06:00,Day 1" \
        --day "examples/hswp_d2c.gpx,2026-09-12T08:00,Day 2" \
        --day "examples/hswp_d3d.gpx,2026-09-13T05:00,Day 3" [--water]
"""
import argparse
import math
import os
import sys
from datetime import datetime, timedelta, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import thunder_watch as tw
from relief import draw_relief

DAY_COLORS = ["#c0392b", "#2980b9", "#27ae60", "#8e44ad", "#d35400"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", action="append", required=True,
                    help='"gpx,ISO-start-local,label"')
    ap.add_argument("--out", required=True)
    ap.add_argument("--utc-offset", type=float, default=-7.0)
    ap.add_argument("--pace-factor", type=float, default=0.70)
    ap.add_argument("--climb-factor", type=float, default=None)
    ap.add_argument("--descent-factor", type=float, default=None)
    ap.add_argument("--treeline-m", type=float, default=3500.0)
    ap.add_argument("--water", action="store_true")
    ap.add_argument("--pad-km", type=float, default=2.5)
    ap.add_argument("--title", default=None)
    a = ap.parse_args()
    off = timedelta(hours=a.utc_offset)

    days = []
    for spec in a.day:
        gpx, start, label = [x.strip() for x in spec.split(",", 2)]
        pts = tw.load_gpx(gpx)
        st = datetime.fromisoformat(start).replace(tzinfo=timezone.utc) - off
        tl = tw.route_timeline(pts, st, a.pace_factor,
                               climb_factor=a.climb_factor,
                               descent_factor=a.descent_factor)
        days.append((label, pts, tl))

    all_lat = [p[0] for _, pts, _ in days for p in pts]
    all_lon = [p[1] for _, pts, _ in days for p in pts]
    padlat = a.pad_km / 111.195
    padlon = a.pad_km / (111.195 * math.cos(math.radians(
        sum(all_lat) / len(all_lat))))
    lat0, lat1 = min(all_lat) - padlat, max(all_lat) + padlat
    lon0, lon1 = min(all_lon) - padlon, max(all_lon) + padlon

    h = 11 * (lat1 - lat0) / ((lon1 - lon0) * math.cos(math.radians(lat0)))
    fig, ax = plt.subplots(figsize=(11, max(8, h)))
    if draw_relief(ax, lat0, lat1, lon0, lon1) is None:
        ax.set_facecolor("#f4f2ec")

    if a.water:
        try:
            from water_sources import find_sources
            offs = [(7, -9), (7, 7), (-9, -13), (-9, 11)]
            n = 0
            for label, pts, tl in days:
                for s in find_sources(pts, tl):
                    mk = "o" if "lake" in s["kind"] else "s"
                    ax.plot(s["lon"], s["lat"], mk, color="#3182bd", ms=7,
                            markeredgecolor="#08306b", mew=0.7, zorder=5)
                    nm = s["name"]
                    nm = ("lake" if nm == "unnamed lake" else
                          "" if nm == "unnamed" else nm.replace(" Creek", " Ck"))
                    lbl = f"{(s['t'] + off):%H%M}" + (f" {nm[:16]}" if nm else "")
                    dx, dy = offs[n % 4]
                    n += 1
                    ax.annotate(lbl, (s["lon"], s["lat"]), fontsize=6,
                                xytext=(dx, dy), textcoords="offset points",
                                color="#08306b", zorder=7,
                                ha="left" if dx > 0 else "right",
                                bbox=dict(fc="white", ec="none", alpha=0.7,
                                          pad=0.8))
            ax.plot([], [], "s", color="#3182bd", ls="",
                    markeredgecolor="#08306b", label=f"water sources ({n})")
        except Exception as e:
            print("water overlay failed:", e, file=sys.stderr)

    for i, (label, pts, tl) in enumerate(days):
        col = DAY_COLORS[i % len(DAY_COLORS)]
        ax.plot([p[1] for p in pts], [p[0] for p in pts], "-", color=col,
                lw=3, zorder=4,
                label=f"{label}  {(tl[0][0]+off):%a %H%M} to "
                      f"{(tl[-1][0]+off):%H%M}, {tl[-1][4]:.1f} km")
        for m in tw.find_crest_marks(tl, a.treeline_m):
            summit = m["kind"] == "summit"
            ax.plot(m["lon"], m["lat"], "^" if summit else "v",
                    color="#b30000" if summit else "#3b2f8f", ms=11,
                    markeredgecolor="k", zorder=6)
            tag = "summit" if summit else ("pass rtn" if "return_of" in m
                                           else "pass")
            ax.annotate(f"{tag} {m['ele']:.0f} m\n{(m['t']+off):%H%M}",
                        (m["lon"], m["lat"]), fontsize=7.5, zorder=8,
                        xytext=(9, 3), textcoords="offset points",
                        bbox=dict(fc="white", ec="none", alpha=0.8, pad=1.2))
        # camp at the end of every day but the last
        if i < len(days) - 1:
            ax.plot(pts[-1][1], pts[-1][0], "D", color="#f39c12", ms=11,
                    markeredgecolor="k", zorder=7)
            ax.annotate(f"camp {i+1}  {pts[-1][2]:.0f} m\n{(tl[-1][0]+off):%H%M}",
                        (pts[-1][1], pts[-1][0]), fontsize=8, zorder=8,
                        xytext=(10, -14), textcoords="offset points",
                        bbox=dict(fc="#fff8e6", ec="#f39c12", alpha=0.9,
                                  pad=1.5))
    p0 = days[0][1][0]
    pN = days[-1][1][-1]
    ax.plot(p0[1], p0[0], "o", color="#1a9850", ms=13, markeredgecolor="k",
            zorder=8)
    ax.annotate(f"start\n{(days[0][2][0][0]+off):%a %H%M}", (p0[1], p0[0]),
                fontsize=8, xytext=(10, -16), textcoords="offset points",
                zorder=8, bbox=dict(fc="white", ec="none", alpha=0.8))
    ax.plot(pN[1], pN[0], "s", color="#d73027", ms=12, markeredgecolor="k",
            zorder=8)
    ax.annotate(f"finish\n{(days[-1][2][-1][0]+off):%a %H%M}", (pN[1], pN[0]),
                fontsize=8, xytext=(10, 6), textcoords="offset points",
                zorder=8, bbox=dict(fc="white", ec="none", alpha=0.8))

    ax.plot([], [], "^", color="#b30000", ls="", markeredgecolor="k",
            label="summit")
    ax.plot([], [], "v", color="#3b2f8f", ls="", markeredgecolor="k",
            label="pass")
    ax.plot([], [], "D", color="#f39c12", ls="", markeredgecolor="k",
            label="camp")
    ax.legend(loc="lower right", fontsize=8, framealpha=0.92)
    ax.set_xlim(lon0, lon1)
    ax.set_ylim(lat0, lat1)
    ax.set_aspect(1 / math.cos(math.radians((lat0 + lat1) / 2)))
    ax.set_xlabel("longitude")
    ax.set_ylabel("latitude")
    tot = sum(tl[-1][4] for _, _, tl in days)
    ax.set_title(a.title or f"{len(days)}-day trip, {tot:.1f} km", fontsize=12)
    fig.tight_layout()
    fig.savefig(a.out, dpi=150)
    print(a.out)


if __name__ == "__main__":
    main()
