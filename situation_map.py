#!/usr/bin/env python3
"""Plot the live weather situation around a route.

Draws the route, every tracked storm cell within a radius (with its
motion vector where known), and recent GLM lightning flashes, on a plain
geographic axes with distance rings around the hiker's projected
position. Needs neither GMT nor a DEM, so it works anywhere, including
low-elevation coastal routes where no SRTM tile is cached.

Usage (from repo root):
    python3 situation_map.py ROUTE.gpx --out map.png
        [--start-local ISO] [--utc-offset -7] [--pace-factor 1.0]
        [--radius-km 120] [--glm-min 30] [--title "..."]
"""
import argparse
import math
import os
import sys
from datetime import datetime, timedelta, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import thunder_watch as tw
from relief import draw_relief


def _in_range(c, clat, clon, kmlon, radius_km):
    try:
        lon, lat = c["geometry"]["coordinates"][:2]
    except Exception:
        return False
    return math.hypot((lon - clon) * kmlon,
                      (lat - clat) * 111.195) <= radius_km


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gpx")
    ap.add_argument("--out", required=True)
    ap.add_argument("--start-local", default=None)
    ap.add_argument("--utc-offset", type=float, default=-7.0)
    ap.add_argument("--pace-factor", type=float, default=1.0)
    ap.add_argument("--radius-km", type=float, default=120.0)
    ap.add_argument("--glm-min", type=float, default=30.0,
                    help="minutes of GLM history to plot")
    ap.add_argument("--title", default=None)
    a = ap.parse_args()

    pts = tw.load_gpx(a.gpx)
    now = datetime.now(timezone.utc)
    clat = sum(p[0] for p in pts) / len(pts)
    clon = sum(p[1] for p in pts) / len(pts)

    hiker = None
    if a.start_local:
        st = datetime.fromisoformat(a.start_local).replace(
            tzinfo=timezone.utc) - timedelta(hours=a.utc_offset)
        tl = tw.route_timeline(pts, st, a.pace_factor)
        hiker = tw.hiker_pos(tl, now)

    # fetch_glm_lightning returns distances, not positions; go to the
    # granules directly for lat/lon so flashes can be plotted
    flashes = []
    try:
        import concurrent.futures
        t1 = now
        t0 = now - timedelta(minutes=a.glm_min)
        bucket = tw.glm_bucket_for(clon, t1)
        keys = tw.list_glm_keys(bucket, t0, t1)
        url = f"https://{bucket}.s3.amazonaws.com/{{}}"
        blobs = []
        with concurrent.futures.ThreadPoolExecutor(tw.GLM_MAX_WORKERS) as ex:
            futs = [ex.submit(tw._http_get, url.format(k))
                    for _, k in keys]
            for f in concurrent.futures.as_completed(futs):
                try:
                    blobs.append(f.result())
                except Exception:
                    pass
        for b in blobs:
            try:
                for fa, fo, _en in tw._parse_glm_bytes(b):
                    if math.hypot((fo - clon) * 111.195
                                  * math.cos(math.radians(clat)),
                                  (fa - clat) * 111.195) <= a.radius_km:
                        flashes.append((fa, fo))
            except Exception:
                continue
    except Exception as e:
        print("GLM unavailable:", e, file=sys.stderr)

    cells = []
    try:
        cells = tw.fetch_json(tw.ATTR_URL).get("features", []) or []
    except Exception:
        try:
            cells = tw.fetch_archive_cells(clat, clon, a.radius_km, now) or []
        except Exception as e:
            print("cells unavailable:", e, file=sys.stderr)

    kmlon = 111.195 * math.cos(math.radians(clat))
    fig, ax = plt.subplots(figsize=(10, 10))
    span = a.radius_km * 1.05
    lat0, lat1 = clat - span / 111.195, clat + span / 111.195
    lon0, lon1 = clon - span / kmlon, clon + span / kmlon
    if draw_relief(ax, lat0, lat1, lon0, lon1) is None:
        print("relief unavailable; plain background", file=sys.stderr)

    for r in (15, 40, 100):
        if r <= a.radius_km:
            ax.add_patch(Circle((clon, clat), r / kmlon, fill=False,
                                ec="#888", ls="--", lw=0.8,
                                transform=ax.transData))
            ax.annotate(f"{r} km", (clon + r / kmlon * 0.71,
                                    clat + r / 111.195 * 0.71),
                        fontsize=7, color="#666")

    for c in cells:
        try:
            lon, lat = c["geometry"]["coordinates"][:2]
            p = c.get("properties", {})
        except Exception:
            continue
        d = math.hypot((lon - clon) * kmlon, (lat - clat) * 111.195)
        if d > a.radius_km:
            continue
        ax.plot(lon, lat, "o", ms=7, mfc="none", mec="#c0392b", mew=1.6,
                zorder=4)
        try:
            spd = float(p.get("motion_speed") or p.get("speed") or 0)
            deg = float(p.get("motion_direction") or p.get("drct") or 0)
            if spd:
                dx = spd * 0.5 * math.sin(math.radians(deg)) / kmlon
                dy = spd * 0.5 * math.cos(math.radians(deg)) / 111.195
                ax.arrow(lon, lat, dx, dy, head_width=0.006,
                         color="#c0392b", lw=1.0, zorder=4)
        except Exception:
            pass

    if flashes:
        fl_lat = [f[0] for f in flashes]
        fl_lon = [f[1] for f in flashes]
        ax.plot(fl_lon, fl_lat, "*", color="#f1c40f", ms=13,
                markeredgecolor="#8a6d00", mew=0.6, zorder=6,
                label=f"GLM flashes, last {a.glm_min:.0f} min "
                      f"({len(flashes)})")

    ax.plot([p[1] for p in pts], [p[0] for p in pts], "-",
            color="#0b3d91", lw=3, zorder=5, label="route")
    ax.plot(pts[0][1], pts[0][0], "o", color="#1a9850", ms=11,
            markeredgecolor="k", zorder=7)
    ax.plot(pts[-1][1], pts[-1][0], "s", color="#d73027", ms=10,
            markeredgecolor="k", zorder=7)
    if hiker:
        ax.plot(hiker[1], hiker[0], "o", color="#ff7f0e", ms=13,
                markeredgecolor="k", zorder=8, label="projected position")

    n_in = sum(1 for c in cells
               if _in_range(c, clat, clon, kmlon, a.radius_km))
    if n_in:
        ax.plot([], [], "o", mfc="none", mec="#c0392b", mew=1.6,
                ls="", label=f"tracked cells ({n_in} in "
                             f"{a.radius_km:.0f} km)")
    ax.legend(loc="upper left", fontsize=8, framealpha=0.9)
    ax.set_xlim(lon0, lon1)
    ax.set_ylim(lat0, lat1)
    ax.set_aspect(1 / math.cos(math.radians(clat)))
    ax.grid(alpha=0.15)
    ax.set_xlabel("longitude")
    ax.set_ylabel("latitude")
    ax.set_title(a.title or
                 f"Situation {now + timedelta(hours=a.utc_offset):%a %b %-d %H%M} local",
                 fontsize=11)
    fig.tight_layout()
    fig.savefig(a.out, dpi=140)
    print(a.out)


if __name__ == "__main__":
    main()
