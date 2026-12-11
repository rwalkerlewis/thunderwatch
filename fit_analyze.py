#!/usr/bin/env python3
"""Analyze a Garmin FIT activity against the trip model.

Extracts the record stream and reports: exact start/end/duration, odometer
distance, elevation profile, the pass crossing (max-elevation time and
position), moving-vs-stopped decomposition (the thing coarse inReach fixes
can never give), true moving speed, Tobler pace factors for climb and
descent computed on the activity's own track, and optional scoring of a
prior projection (--pace-factor + --route GPX) against what actually
happened. Heart rate summarized when present.

Usage (from repo root):
    python3 fit_analyze.py ACTIVITY.fit [--utc-offset -6]
        [--stop-ms 0.3] [--route examples/x.gpx --pace-factor 0.50]
"""
import argparse
import math
import os
import sys
from datetime import timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SEMI = 180.0 / 2 ** 31


def load_fit(path):
    from fitparse import FitFile
    rows = []
    for r in FitFile(path).get_messages("record"):
        v = {d.name: d.value for d in r}
        lat, lon = v.get("position_lat"), v.get("position_long")
        rows.append({
            "t": v["timestamp"].replace(tzinfo=timezone.utc),
            "lat": lat * SEMI if lat is not None else None,
            "lon": lon * SEMI if lon is not None else None,
            "ele": v.get("enhanced_altitude", v.get("altitude")),
            "d": v.get("distance"),
            "spd": v.get("enhanced_speed", v.get("speed")) or 0.0,
            "hr": v.get("heart_rate"),
        })
    return [r for r in rows if r["ele"] is not None]


def tobler_hours(rows, i0, i1, seg_m=50.0):
    """Model time at factor 1.0 over the activity's own geometry.
    Decimates to >= seg_m segments and clamps slope to +/-60 percent so
    GPS jitter (centimeter distance steps with meter elevation noise)
    cannot blow up the exponential."""
    h = 0.0
    last = rows[i0]
    for b in rows[i0 + 1:i1 + 1]:
        if last["d"] is None or b["d"] is None:
            continue
        dm = b["d"] - last["d"]
        if dm < seg_m:
            continue
        de = b["ele"] - last["ele"]
        slope = max(-0.6, min(0.6, de / dm))
        v = 6.0 * math.exp(-3.5 * abs(slope + 0.05))
        h += (dm / 1000.0) / v
        last = b
    return h * 1.125  # same break inflation the route model uses


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fit")
    ap.add_argument("--utc-offset", type=float, default=-6.0)
    ap.add_argument("--stop-ms", type=float, default=0.3,
                    help="speed below this (m/s) counts as stopped")
    ap.add_argument("--route", default=None,
                    help="optional GPX the projection used, for scoring")
    ap.add_argument("--pace-factor", type=float, default=None)
    a = ap.parse_args()
    off = timedelta(hours=a.utc_offset)
    R = load_fit(a.fit)
    loc = lambda t: t + off

    t0, t1 = R[0]["t"], R[-1]["t"]
    dist_km = (R[-1]["d"] or 0) / 1000.0
    dur_h = (t1 - t0).total_seconds() / 3600.0
    print(f"ACTIVITY  {loc(t0):%Y-%m-%d %H%M%S} -> {loc(t1):%H%M%S} local  "
          f"({dur_h:.2f} h)")
    print(f"  odometer {dist_km:.2f} km ({dist_km*0.621371:.2f} mi), "
          f"ele {R[0]['ele']:.0f} -> {max(r['ele'] for r in R):.0f} "
          f"-> {R[-1]['ele']:.0f} m")

    # pass = max elevation
    ipass = max(range(len(R)), key=lambda i: R[i]["ele"])
    P = R[ipass]
    print(f"  PASS  {loc(P['t']):%H%M%S} local  {P['ele']:.0f} m "
          f"({P['ele']*3.28084:.0f} ft)  km {P['d']/1000:.2f}"
          + (f"  ({P['lat']:.5f}, {P['lon']:.5f})" if P["lat"] else ""))

    # moving vs stopped, from odometer-derived speed (the device speed
    # field is unreliable under smart recording)
    stopped_s = moving_s = 0.0
    mv_dist = 0.0
    for x, y in zip(R, R[1:]):
        dt = (y["t"] - x["t"]).total_seconds()
        if dt <= 0 or dt > 600 or x["d"] is None or y["d"] is None:
            continue
        v_ms = (y["d"] - x["d"]) / dt
        if v_ms < a.stop_ms:
            stopped_s += dt
        else:
            moving_s += dt
            mv_dist += (y["d"] - x["d"]) / 1000.0
    print(f"  MOVING {moving_s/3600:.2f} h at "
          f"{mv_dist/(moving_s/3600):.2f} km/h "
          f"({mv_dist/(moving_s/3600)*0.621371:.2f} mph); "
          f"STOPPED {stopped_s/3600:.2f} h "
          f"({stopped_s/(stopped_s+moving_s)*100:.0f}% of the day)")

    # Tobler factors on the activity's own geometry
    for name, i0, i1 in [("climb (start->pass)", 0, ipass),
                         ("descent (pass->end)", ipass, len(R) - 1),
                         ("whole day", 0, len(R) - 1)]:
        mod = tobler_hours(R, i0, i1)
        obs = (R[i1]["t"] - R[i0]["t"]).total_seconds() / 3600.0
        if obs > 0 and mod > 0:
            print(f"  factor {name:20s} {mod/obs:.2f}  "
                  f"(model@1.0 {mod:.2f} h vs observed {obs:.2f} h)")

    hrs = [r["hr"] for r in R if r["hr"]]
    if hrs:
        up = [r["hr"] for r in R[:ipass] if r["hr"]]
        dn = [r["hr"] for r in R[ipass:] if r["hr"]]
        print(f"  HR avg climb {sum(up)/len(up):.0f}, "
              f"descent {sum(dn)/len(dn):.0f}, max {max(hrs)}")

    if a.route and a.pace_factor:
        from thunder_watch import load_gpx, route_timeline
        pts = load_gpx(a.route)
        tl = route_timeline(pts, t0, a.pace_factor)
        crest = max(tl, key=lambda p: p[3])
        print(f"\n  PROJECTION SCORE (route {os.path.basename(a.route)}, "
              f"factor {a.pace_factor}):")
        print(f"    pass: projected {loc(crest[0]):%H%M} vs actual "
              f"{loc(P['t']):%H%M}  "
              f"({(P['t']-crest[0]).total_seconds()/60:+.0f} min)")
        print(f"    end:  projected {loc(tl[-1][0]):%H%M} vs actual "
              f"{loc(t1):%H%M}  "
              f"({(t1-tl[-1][0]).total_seconds()/60:+.0f} min)")
        print(f"    route length {tl[-1][4]:.2f} km vs odometer "
              f"{dist_km:.2f} km ({dist_km/tl[-1][4]-1:+.0%} vs model)")


if __name__ == "__main__":
    main()
