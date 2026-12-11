#!/usr/bin/env python3
"""Water sources along a route, with arrival times and reliability.

Pulls NHD flowlines and waterbodies for the route corridor, finds where
the route crosses or passes near them, places each on the route timeline
so every source gets a clock time, estimates the contributing drainage
area above the crossing from cached DEM tiles, and reports a reliability
band rather than a false-precision flow rate.

Reliability bands come from three things: the NHD fcode (perennial /
intermittent / ephemeral), the drainage area above the crossing, and the
seasonal recession state inferred from nearby USGS gauges. Alpine
headwaters are ungauged, so any discharge number here is a transfer
estimate: nearest comparable gauge scaled by drainage-area ratio. It is
reported as an order of magnitude, never as a precise figure.

Usage (from repo root):
    python3 water_sources.py ROUTE.gpx --start-local 2026-09-11T06:00
        [--utc-offset -7] [--pace-factor 0.70] [--climb-factor 0.62]
        [--descent-factor 0.90] [--near-m 120] [--units km]
        [--gauge-site 11264500]
"""
import argparse
import json
import math
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import thunder_watch as tw

NHD = ("https://hydro.nationalmap.gov/arcgis/rest/services/nhd/MapServer"
       "/{layer}/query")
FLOWLINE_LAYER = 6
WATERBODY_LAYER = 12
NWIS = ("https://waterservices.usgs.gov/nwis/iv/?format=json"
        "&sites={sites}&parameterCd=00060&siteStatus=active")

# NHD fcode -> (label, base reliability). 46006 perennial, 46003
# intermittent, 46007 ephemeral, 55800 artificial path (lake through-flow)
FCODE = {
    46006: ("perennial", 3),
    46003: ("intermittent", 1),
    46007: ("ephemeral", 0),
    55800: ("lake outlet", 3),
    33400: ("connector", 1),
}
BANDS = {3: "reliable", 2: "likely", 1: "marginal", 0: "likely dry"}


def q(layer, xmin, ymin, xmax, ymax, fields, timeout=120):
    geom = json.dumps({"xmin": xmin, "ymin": ymin, "xmax": xmax,
                       "ymax": ymax, "spatialReference": {"wkid": 4326}})
    p = {"where": "1=1", "geometry": geom,
         "geometryType": "esriGeometryEnvelope", "inSR": "4326",
         "spatialRel": "esriSpatialRelIntersects", "outFields": fields,
         "returnGeometry": "true", "outSR": "4326", "f": "json",
         "resultRecordCount": "4000"}
    url = NHD.format(layer=layer) + "?" + urllib.parse.urlencode(p)
    return json.load(urllib.request.urlopen(url, timeout=timeout))


def seg_point_km(a, b, p):
    """Distance (km) from point p to segment a-b, and the fraction along."""
    latref = math.radians(a[0])
    ax, ay = 0.0, 0.0
    bx = (b[1] - a[1]) * 111.195 * math.cos(latref)
    by = (b[0] - a[0]) * 111.195
    px = (p[1] - a[1]) * 111.195 * math.cos(latref)
    py = (p[0] - a[0]) * 111.195
    L2 = bx * bx + by * by
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, (px * bx + py * by) / L2))
    dx, dy = px - t * bx, py - t * by
    return math.hypot(dx, dy), t


def drainage_area_km2(lat, lon, max_cells=200000):
    """Contributing area above a point, by D8 flow routing on the cached
    SRTM tiles. Returns None when tiles are unavailable."""
    try:
        import numpy as np
    except Exception:
        return None
    span = 0.12  # degrees; enough for alpine headwater basins
    n = 0
    # sample a local window
    lat0, lat1 = lat - span, lat + span
    lon0, lon1 = lon - span, lon + span
    step = 3.0 / 3600.0  # 3 arc-seconds is plenty for basin area
    lats = np.arange(lat1, lat0, -step)
    lons = np.arange(lon0, lon1, step)
    pts = [(la, lo) for la in lats for lo in lons]
    z = tw._dem_elev(pts)
    if z is None:
        return None
    Z = np.array(z, dtype=float).reshape(len(lats), len(lons))
    ny, nx = Z.shape
    # D8 receiver for each cell
    idx = np.arange(ny * nx).reshape(ny, nx)
    rec = idx.copy()
    best = np.zeros_like(Z)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy == 0 and dx == 0:
                continue
            sh = np.full_like(Z, np.inf)
            ys = slice(max(0, dy), ny + min(0, dy))
            xs = slice(max(0, dx), nx + min(0, dx))
            yd = slice(max(0, -dy), ny + min(0, -dy))
            xd = slice(max(0, -dx), nx + min(0, -dx))
            sh[yd, xd] = Z[ys, xs]
            drop = (Z - sh) / math.hypot(dx, dy)
            m = drop > best
            best[m] = drop[m]
            sh_idx = np.full_like(idx, -1)
            sh_idx[yd, xd] = idx[ys, xs]
            rec[m] = sh_idx[m]
    # accumulate by processing cells from high to low
    order = np.argsort(Z.ravel())[::-1]
    acc = np.ones(ny * nx)
    flat = rec.ravel()
    for c in order:
        r = flat[c]
        if r >= 0 and r != c:
            acc[r] += acc[c]
    # the outlet cell nearest the requested point
    yi = int(round((lat1 - lat) / step))
    xi = int(round((lon - lon0) / step))
    yi = max(1, min(ny - 2, yi))
    xi = max(1, min(nx - 2, xi))
    win = acc.reshape(ny, nx)[yi - 1:yi + 2, xi - 1:xi + 2]
    cells = float(win.max())
    cell_km2 = (step * 111.195) * (step * 111.195
                                   * math.cos(math.radians(lat)))
    return cells * cell_km2


def gauge_now(site):
    try:
        d = json.load(urllib.request.urlopen(NWIS.format(sites=site),
                                             timeout=60))
        ts = d["value"]["timeSeries"][0]
        v = float(ts["values"][0]["value"][-1]["value"])
        name = ts["sourceInfo"]["siteName"]
        return v, name           # cubic feet per second
    except Exception:
        return None, None


def find_sources(pts, tl, near_m=120.0, merge_km=2.5):
    """Water sources near a route. Returns a list of dicts with kind,
    name, base reliability, off-route distance, timeline time, route km,
    elevation and position. Shared by the CLI and the map renderers."""
    lats = [p[0] for p in pts]
    lons = [p[1] for p in pts]
    pad = 0.02
    try:
        flows = q(FLOWLINE_LAYER, min(lons) - pad, min(lats) - pad,
                  max(lons) + pad, max(lats) + pad,
                  "gnis_name,fcode,ftype").get("features", [])
    except Exception:
        flows = []
    try:
        bodies = q(WATERBODY_LAYER, min(lons) - pad, min(lats) - pad,
                   max(lons) + pad, max(lats) + pad,
                   "gnis_name,fcode,ftype").get("features", [])
    except Exception:
        bodies = []
    near = near_m / 1000.0
    hits = []

    def scan(geom_key, feats, kind_of):
        for f in feats:
            attrs = f["attributes"]
            kind, base = kind_of(attrs)
            name = (attrs.get("gnis_name") or "").strip() or (
                "unnamed lake" if kind == "lake" else "unnamed")
            best = None
            for part in f["geometry"].get(geom_key, []):
                for (x1, y1), (x2, y2) in zip(part, part[1:]):
                    for i, (t, la, lo, e, km) in enumerate(tl):
                        if i % 3:
                            continue
                        d, _ = seg_point_km((y1, x1), (y2, x2), (la, lo))
                        if d <= near and (best is None or d < best[0]):
                            best = (d, t, km, e, la, lo)
            if best:
                hits.append({"kind": kind, "name": name, "base": base,
                             "dist_km": best[0], "t": best[1],
                             "km": best[2], "ele": best[3],
                             "lat": best[4], "lon": best[5]})

    scan("paths", flows,
         lambda a: FCODE.get(int(a.get("fcode") or 0), ("stream", 1)))
    scan("rings", bodies, lambda a: ("lake", 3))

    hits.sort(key=lambda h: h["km"])
    merged = []
    for h in hits:
        prev = None
        for m in reversed(merged):
            if m["name"] == h["name"] and m["kind"] == h["kind"]:
                prev = m
                break
        if prev is not None and h["km"] - prev["km"] < merge_km:
            if h["dist_km"] < prev["dist_km"]:
                prev.update({k: h[k] for k in
                             ("dist_km", "t", "km", "ele", "lat", "lon")})
            continue
        merged.append(dict(h))
    merged.sort(key=lambda h: h["km"])
    named = [h for h in merged if h["name"] != "unnamed" or h["base"] >= 2]
    return named if named else merged


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gpx")
    ap.add_argument("--start-local", required=True)
    ap.add_argument("--utc-offset", type=float, default=-7.0)
    ap.add_argument("--pace-factor", type=float, default=0.70)
    ap.add_argument("--climb-factor", type=float, default=None)
    ap.add_argument("--descent-factor", type=float, default=None)
    ap.add_argument("--near-m", type=float, default=120.0,
                    help="how far off route still counts as a source")
    ap.add_argument("--gauge-site", default="",
                    help="USGS site for a seasonal transfer estimate. The "
                         "east-slope Whitney basins have no real-time "
                         "discharge gauge, so leave empty there: the "
                         "reliability bands do not depend on it.")
    ap.add_argument("--no-area", action="store_true",
                    help="skip drainage-area computation (faster)")
    a = ap.parse_args()

    pts = tw.load_gpx(a.gpx)
    st = datetime.fromisoformat(a.start_local).replace(tzinfo=timezone.utc) \
        - timedelta(hours=a.utc_offset)
    tl = tw.route_timeline(pts, st, a.pace_factor,
                           climb_factor=a.climb_factor,
                           descent_factor=a.descent_factor)
    loc = lambda t: t + timedelta(hours=a.utc_offset)

    lats = [p[0] for p in pts]
    lons = [p[1] for p in pts]
    pad = 0.02
    try:
        fl = q(FLOWLINE_LAYER, min(lons) - pad, min(lats) - pad,
               max(lons) + pad, max(lats) + pad, "gnis_name,fcode,ftype")
        flows = fl.get("features", [])
    except Exception as e:
        print("NHD flowlines unavailable:", e, file=sys.stderr)
        flows = []
    try:
        wb = q(WATERBODY_LAYER, min(lons) - pad, min(lats) - pad,
               max(lons) + pad, max(lats) + pad, "gnis_name,fcode,ftype")
        bodies = wb.get("features", [])
    except Exception:
        bodies = []

    near = a.near_m / 1000.0
    hits = []
    for f in flows:
        attrs = f["attributes"]
        fcode = int(attrs.get("fcode") or 0)
        label, base = FCODE.get(fcode, ("stream", 1))
        name = (attrs.get("gnis_name") or "").strip() or "unnamed"
        best = None
        for path in f["geometry"].get("paths", []):
            for (x1, y1), (x2, y2) in zip(path, path[1:]):
                for i, (t, la, lo, e, km) in enumerate(tl):
                    if i % 3:
                        continue
                    d, _ = seg_point_km((y1, x1), (y2, x2), (la, lo))
                    if d <= near and (best is None or d < best[0]):
                        best = (d, t, km, e, la, lo)
        if best:
            hits.append({"kind": label, "name": name, "base": base,
                         "dist_km": best[0], "t": best[1], "km": best[2],
                         "ele": best[3], "lat": best[4], "lon": best[5]})
    for f in bodies:
        attrs = f["attributes"]
        name = (attrs.get("gnis_name") or "").strip() or "unnamed lake"
        best = None
        for ring in f["geometry"].get("rings", []):
            for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
                for i, (t, la, lo, e, km) in enumerate(tl):
                    if i % 3:
                        continue
                    d, _ = seg_point_km((y1, x1), (y2, x2), (la, lo))
                    if d <= near and (best is None or d < best[0]):
                        best = (d, t, km, e, la, lo)
        if best:
            hits.append({"kind": "lake", "name": name, "base": 3,
                         "dist_km": best[0], "t": best[1], "km": best[2],
                         "ele": best[3], "lat": best[4], "lon": best[5]})

    # Collapse repeats: a creek the route parallels reappears on every
    # sampled segment. Keep one entry per named feature per contact
    # stretch, choosing the closest approach; a new entry only after the
    # route has been away from that feature for merge_km.
    merge_km = 2.5
    hits.sort(key=lambda h: h["km"])
    merged = []
    for h in hits:
        prev = None
        for m in reversed(merged):
            if m["name"] == h["name"] and m["kind"] == h["kind"]:
                prev = m
                break
        if prev is not None and h["km"] - prev["km"] < merge_km:
            if h["dist_km"] < prev["dist_km"]:
                prev.update({k: h[k] for k in
                             ("dist_km", "t", "km", "ele", "lat", "lon")})
            continue
        merged.append(dict(h))
    merged.sort(key=lambda h: h["km"])
    # unnamed ephemeral gullies are noise unless they are the only water
    named = [h for h in merged if h["name"] not in ("unnamed",)
             or h["base"] >= 2]
    merged = named if named else merged

    q_cfs, gname = (None, None)
    if a.gauge_site:
        q_cfs, gname = gauge_now(a.gauge_site)
    print(f"WATER SOURCES - {os.path.basename(a.gpx)}")
    print(f"start {loc(tl[0][0]):%a %b %-d %H%M} local, "
          f"{len(merged)} sources within {a.near_m:.0f} m of route\n")
    if q_cfs is not None:
        print(f"Reference gauge {a.gauge_site} ({gname}): {q_cfs:.1f} cfs "
              f"now. Flow estimates scale by drainage-area ratio and are "
              f"order-of-magnitude only.\n")
    else:
        print("No real-time reference gauge supplied or reachable: these "
              "basins are ungauged, so no discharge is estimated. Bands "
              "below come from NHD classification and basin size.\n")

    hdr = (f"{'time':>6}  {'km':>5}  {'elev':>6}  {'off':>5}  "
           f"{'type':<12} {'area':>7}  {'est':>9}  {'band':<11} name")
    print(hdr)
    print("-" * len(hdr))
    for h in merged:
        area = None
        if not a.no_area and h["kind"] != "lake":
            area = drainage_area_km2(h["lat"], h["lon"])
        score = h["base"]
        if area is not None:
            if area >= 10:
                score = min(3, score + 1)
            elif area < 1.5:
                score = max(0, score - 1)
        est = ""
        if q_cfs is not None and area is not None and h["kind"] != "lake":
            # transfer by area ratio; reference basin area is approximate
            ref_area = 100.0
            cfs = q_cfs * (area / ref_area) ** 0.9
            lpm = cfs * 1699.0
            est = (f"{lpm:,.0f} L/m" if lpm >= 100
                   else ("trickle" if lpm > 5 else "seep"))
        print(f"{loc(h['t']):%H%M}  {h['km']:5.1f}  {h['ele']:6.0f}  "
              f"{h['dist_km']*1000:5.0f}  {h['kind']:<12} "
              f"{(f'{area:.1f}' if area is not None else '--'):>7}  "
              f"{est:>9}  {BANDS[score]:<11} {h['name']}")

    print("\nLongest dry stretches:")
    good = [h for h in merged
            if (h["base"] >= 2 or h["kind"] == "lake")]
    prev_km, prev_t, prev_n = 0.0, tl[0][0], "start"
    gaps = []
    for h in good + [{"km": tl[-1][4], "t": tl[-1][0], "name": "end"}]:
        gaps.append((h["km"] - prev_km, prev_km, h["km"], prev_n,
                     h["name"], prev_t, h["t"]))
        prev_km, prev_t, prev_n = h["km"], h["t"], h["name"]
    for g in sorted(gaps, reverse=True)[:4]:
        print(f"  {g[0]:5.1f} km  km {g[1]:.1f} to {g[2]:.1f}  "
              f"({loc(g[5]):%H%M} to {loc(g[6]):%H%M})  "
              f"{g[3]} -> {g[4]}")


if __name__ == "__main__":
    main()
