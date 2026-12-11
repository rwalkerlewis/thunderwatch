#!/usr/bin/env python3
"""Render a route map with hillshaded terrain, without GMT.

Reads SRTM .hgt tiles directly (same reader thunder_watch uses for crest
classification), builds a hillshade, and draws the route with its start,
end, and classified crest marks. Written because the container's GMT
install is not always present; this depends only on numpy and matplotlib.

Usage (from repo root):
    python3 route_map.py ROUTE.gpx --out map.png [--start-local ISO]
        [--pace-factor 0.70] [--climb-factor 0.62] [--descent-factor 0.90]
        [--utc-offset -7] [--pad-km 3] [--title "..."]
"""
import argparse
import math
import os
import struct
import sys
from datetime import datetime, timedelta, timezone

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LightSource, LinearSegmentedColormap

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import thunder_watch as tw
from relief import draw_relief

HGT_DIRS = ["/home/claude/dem",
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "dem")]


def load_tile(ilat, ilon):
    name = (f"{'N' if ilat >= 0 else 'S'}{abs(ilat):02d}"
            f"{'E' if ilon >= 0 else 'W'}{abs(ilon):03d}.hgt")
    path = next((os.path.join(d, name) for d in HGT_DIRS
                 if os.path.exists(os.path.join(d, name))), None)
    if path is None:
        return None
    raw = open(path, "rb").read()
    n = int(round(math.sqrt(len(raw) / 2)))
    a = np.frombuffer(raw, dtype=">i2").astype(float).reshape(n, n)
    a[a == -32768] = np.nan
    return a


def grid_for(lat0, lat1, lon0, lon1):
    """Mosaic the tiles covering the box; return (Z, extent)."""
    tiles = {}
    for ilat in range(math.floor(lat0), math.floor(lat1) + 1):
        for ilon in range(math.floor(lon0), math.floor(lon1) + 1):
            t = load_tile(ilat, ilon)
            if t is None:
                return None, None
            tiles[(ilat, ilon)] = t
    n = next(iter(tiles.values())).shape[0]
    lats = np.arange(math.floor(lat0), math.floor(lat1) + 1)
    lons = np.arange(math.floor(lon0), math.floor(lon1) + 1)
    rows = []
    for ilat in sorted(lats)[::-1]:
        row = [tiles[(ilat, ilon)][:, :] for ilon in sorted(lons)]
        rows.append(np.hstack(row))
    Z = np.vstack(rows)
    ext = [sorted(lons)[0], sorted(lons)[-1] + 1,
           sorted(lats)[0], sorted(lats)[-1] + 1]
    # crop to the requested box
    ny, nx = Z.shape
    c0 = int((lon0 - ext[0]) / (ext[1] - ext[0]) * nx)
    c1 = int((lon1 - ext[0]) / (ext[1] - ext[0]) * nx)
    r0 = int((ext[3] - lat1) / (ext[3] - ext[2]) * ny)
    r1 = int((ext[3] - lat0) / (ext[3] - ext[2]) * ny)
    Z = Z[max(r0, 0):min(r1, ny), max(c0, 0):min(c1, nx)]
    return Z, [lon0, lon1, lat0, lat1]


TERRAIN = LinearSegmentedColormap.from_list("terr", [
    (0.00, "#5b7f52"), (0.25, "#8fa06a"), (0.50, "#c2b184"),
    (0.75, "#d8c4a0"), (1.00, "#f2ecdf")])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gpx")
    ap.add_argument("--out", required=True)
    ap.add_argument("--start-local", default=None)
    ap.add_argument("--utc-offset", type=float, default=-7.0)
    ap.add_argument("--pace-factor", type=float, default=0.70)
    ap.add_argument("--climb-factor", type=float, default=None)
    ap.add_argument("--descent-factor", type=float, default=None)
    ap.add_argument("--treeline-m", type=float, default=3500.0)
    ap.add_argument("--pad-km", type=float, default=3.0)
    ap.add_argument("--title", default=None)
    ap.add_argument("--water", action="store_true",
                    help="overlay NHD water sources with arrival times")
    ap.add_argument("--near-m", type=float, default=120.0)
    a = ap.parse_args()

    pts = tw.load_gpx(a.gpx)
    lats = [p[0] for p in pts]
    lons = [p[1] for p in pts]
    padlat = a.pad_km / 111.195
    padlon = a.pad_km / (111.195 * math.cos(math.radians(sum(lats) / len(lats))))
    lat0, lat1 = min(lats) - padlat, max(lats) + padlat
    lon0, lon1 = min(lons) - padlon, max(lons) + padlon

    fig, ax = plt.subplots(figsize=(10, 10 * (lat1 - lat0) / (lon1 - lon0)
                                    / math.cos(math.radians(lat0))))

    def srtm_loader(la0, la1, lo0, lo1):
        return grid_for(la0, la1, lo0, lo1)

    ext = [lon0, lon1, lat0, lat1]
    if draw_relief(ax, lat0, lat1, lon0, lon1,
                   srtm_loader=srtm_loader) is None:
        ax.set_facecolor("#f4f2ec")
        ax.grid(alpha=0.3)

    if a.water and a.start_local:
        try:
            from water_sources import find_sources
            _st = datetime.fromisoformat(a.start_local).replace(
                tzinfo=timezone.utc) - timedelta(hours=a.utc_offset)
            _tl = tw.route_timeline(pts, _st, a.pace_factor,
                                    climb_factor=a.climb_factor,
                                    descent_factor=a.descent_factor)
            srcs = find_sources(pts, _tl, near_m=a.near_m)
            SYM = {"lake": ("o", "#1f78b4"), "lake outlet": ("o", "#1f78b4"),
                   "perennial": ("s", "#1f78b4"),
                   "intermittent": ("s", "#7fb3d5"),
                   "ephemeral": ("s", "#c7dcea"),
                   "stream": ("s", "#7fb3d5"),
                   "connector": ("s", "#7fb3d5")}
            # stagger labels: dense source clusters otherwise overprint
            offs = [(7, -9), (7, 7), (-9, -13), (-9, 11)]
            for i_, s_ in enumerate(srcs):
                mk, col = SYM.get(s_["kind"], ("s", "#7fb3d5"))
                ax.plot(s_["lon"], s_["lat"], mk, color=col, ms=8,
                        markeredgecolor="#08306b", mew=0.8, zorder=5)
                nm = s_["name"]
                for junk in (" Creek", "unnamed lake", "unnamed"):
                    if nm == "unnamed lake":
                        nm = "lake"
                    elif nm == "unnamed":
                        nm = ""
                    else:
                        nm = nm.replace(" Creek", " Ck")
                lbl = f"{(s_['t'] + timedelta(hours=a.utc_offset)):%H%M}"
                if nm:
                    lbl += f" {nm[:18]}"
                dx_, dy_ = offs[i_ % len(offs)]
                ax.annotate(lbl, (s_["lon"], s_["lat"]), fontsize=6.5,
                            zorder=7, xytext=(dx_, dy_),
                            textcoords="offset points", color="#08306b",
                            ha="left" if dx_ > 0 else "right",
                            bbox=dict(fc="white", ec="none", alpha=0.75,
                                      pad=1.0))
            if srcs:
                ax.plot([], [], "s", color="#1f78b4", ls="",
                        markeredgecolor="#08306b",
                        label=f"water sources ({len(srcs)})")
        except Exception as _e:
            print("water overlay failed:", _e, file=sys.stderr)

    ax.plot(lons, lats, "-", color="#0b3d91", lw=2.4, zorder=4)
    ax.plot(lons[0], lats[0], "o", color="#1a9850", ms=11, zorder=6,
            markeredgecolor="k")
    ax.plot(lons[-1], lats[-1], "s", color="#d73027", ms=10, zorder=6,
            markeredgecolor="k")

    if a.start_local:
        st = datetime.fromisoformat(a.start_local).replace(
            tzinfo=timezone.utc) - timedelta(hours=a.utc_offset)
        tl = tw.route_timeline(pts, st, a.pace_factor,
                               climb_factor=a.climb_factor,
                               descent_factor=a.descent_factor)
        for m in tw.find_crest_marks(tl, a.treeline_m):
            col = "#b30000" if m["kind"] == "summit" else "#3b2f8f"
            ax.plot(m["lon"], m["lat"], "^" if m["kind"] == "summit" else "v",
                    color=col, ms=10, zorder=6, markeredgecolor="k")
            lbl = (f"{m['kind']} {m['ele']:.0f} m\n"
                   f"{(m['t'] + timedelta(hours=a.utc_offset)):%H%M}")
            ax.annotate(lbl, (m["lon"], m["lat"]), fontsize=7.5, zorder=7,
                        xytext=(7, 4), textcoords="offset points",
                        bbox=dict(fc="white", ec="none", alpha=0.75, pad=1.2))
        ax.annotate(f"start {(tl[0][0] + timedelta(hours=a.utc_offset)):%H%M}",
                    (lons[0], lats[0]), fontsize=8, zorder=7,
                    xytext=(8, -12), textcoords="offset points",
                    bbox=dict(fc="white", ec="none", alpha=0.75, pad=1.2))
        ax.annotate(f"end {(tl[-1][0] + timedelta(hours=a.utc_offset)):%H%M}",
                    (lons[-1], lats[-1]), fontsize=8, zorder=7,
                    xytext=(8, -12), textcoords="offset points",
                    bbox=dict(fc="white", ec="none", alpha=0.75, pad=1.2))

    if ax.get_legend_handles_labels()[0]:
        ax.legend(loc="upper left", fontsize=8, framealpha=0.9)
    ax.set_xlim(ext[0], ext[1])
    ax.set_ylim(ext[2], ext[3])
    ax.set_aspect(1 / math.cos(math.radians((lat0 + lat1) / 2)))
    ax.set_xlabel("longitude")
    ax.set_ylabel("latitude")
    if a.title:
        ax.set_title(a.title, fontsize=11)
    fig.tight_layout()
    fig.savefig(a.out, dpi=140)
    print(a.out)


if __name__ == "__main__":
    main()
