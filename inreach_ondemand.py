#!/usr/bin/env python3
"""On-demand forecasts over inReach.

The device sends a short command to the Twilio number; this script polls
the inbound log, runs the matching report, and replies on the same
thread at the requested level of detail. Designed to run from cron every
few minutes (`poll`, one pass) or as a loop (`listen`).

Commands the device can send (case-insensitive, any order of tokens):

    WX              oneline for the next trip day          (1 fragment)
    WX 2            compact report for the next day        (2-3 fragments)
    WX 3            full inReach report for the next day   (3-5 fragments)
    WX SUN          oneline for a named day
    WX SUN 3        full report for a named day
    NOW             current cells and lightning around the route, 1 fragment
    ALL             onelines for every remaining day, one fragment each
    SUB             (re)register this device's reply route
    HELP            list of commands

Detail levels: 1 = oneline, 2 = compact, 3 = plain (full). Days are
matched by weekday name (FRI, SAT, SUN), date (12, SEP12), or ordinal
(D1, D2). With no day given, the next day whose start is in the future
is used, or today's if the hike is under way.

Trip definition lives in runs/trip.json:

    {
      "utc_offset": -7,
      "units": "km",
      "pace_factor": 0.70, "climb_factor": 0.62, "descent_factor": 0.90,
      "days": [
        {"label": "FRI", "gpx": "examples/hswp_late_d1.gpx",
         "start_local": "2026-09-11T10:00"},
        ...
      ]
    }

Usage (from repo root):
    python3 inreach_ondemand.py poll   --label bud [--trip runs/trip.json]
    python3 inreach_ondemand.py listen --label bud --interval 300
    python3 inreach_ondemand.py simulate --label bud --text "WX SUN 3"
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import inreach_gateway as gw

HERE = os.path.dirname(os.path.abspath(__file__))
TRIP_DEFAULT = os.path.join(HERE, "runs", "trip.json")
STYLE = {1: "oneline", 2: "compact", 3: "plain"}
DAYNAMES = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


def load_trip(path):
    with open(path) as f:
        t = json.load(f)
    for d in t["days"]:
        d["start_dt"] = datetime.fromisoformat(d["start_local"]).replace(
            tzinfo=timezone(timedelta(hours=t.get("utc_offset", -7))))
    return t


def pick_day(trip, token, now_utc):
    days = trip["days"]
    if token:
        tok = token.upper()
        for i, d in enumerate(days):
            sd = d["start_dt"]
            if tok in (d["label"].upper(), f"D{i+1}",
                       sd.strftime("%a").upper(), sd.strftime("%d"),
                       sd.strftime("%b%d").upper(),
                       sd.strftime("%b").upper() + sd.strftime("%d")):
                return d
        return None
    # default: today's day if any started within the last 20 h, else next
    for d in days:
        if timedelta(0) <= now_utc - d["start_dt"] <= timedelta(hours=20):
            return d
    for d in days:
        if d["start_dt"] > now_utc:
            return d
    return days[-1]


def report(trip, day, level):
    cmd = [sys.executable, os.path.join(HERE, "inreach_report.py"),
           os.path.join(HERE, day["gpx"]), day["start_local"],
           "--pace-factor", str(trip.get("pace_factor", 0.7)),
           "--utc-offset", str(trip.get("utc_offset", -7)),
           "--units", trip.get("units", "mi"),
           "--style", STYLE.get(level, "oneline")]
    if trip.get("climb_factor"):
        cmd += ["--climb-factor", str(trip["climb_factor"])]
    if trip.get("descent_factor"):
        cmd += ["--descent-factor", str(trip["descent_factor"])]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    out = r.stdout.strip()
    if not out:
        return "report failed: " + (r.stderr.strip()[-120:] or "no output")
    if level == 1:
        return out.splitlines()[-1].strip()
    return out


def now_line(trip, day):
    pts = None
    try:
        import thunder_watch as tw
        pts = tw.load_gpx(os.path.join(HERE, day["gpx"]))
    except Exception:
        return "NOW: route unavailable"
    clat = sum(p[0] for p in pts) / len(pts)
    clon = sum(p[1] for p in pts) / len(pts)
    cmd = [sys.executable, os.path.join(HERE, "thunder_watch.py"),
           f"{clat:.4f}", f"{clon:.4f}", "--json", "--search-radius-km", "150"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
        j = json.loads(r.stdout)
    except Exception:
        return "NOW: check failed"
    cells = j.get("cells_within_search_radius", 0)
    tier = j.get("tier", "?")
    g = j.get("lightning_glm", {})
    if g.get("available"):
        fl = (f"fl {g.get('flashes_within_100km', 0)}/{g.get('flashes_within_40km', 0)}"
              f"/{g.get('flashes_within_15km', 0)} at 100/40/15km")
        near = g.get("nearest_flash_km")
        if near is not None:
            fl += f", nearest {near:.0f}km"
    else:
        fl = "GLM n/a"
    stamp = datetime.now(timezone(timedelta(
        hours=trip.get("utc_offset", -7)))).strftime("%H%M")
    return f"NOW {stamp}: {tier}. {cells} cells 150km. {fl}."


def handle(text, trip, label, now_utc):
    """Return the reply text for a command, or None if not a command."""
    toks = re.findall(r"[A-Za-z0-9]+", text.upper())
    if not toks:
        return None
    verb = toks[0]
    if verb == "HELP":
        return ("WX=oneline, WX 2=compact, WX 3=full, WX SUN 3=day+level, "
                "NOW=current sky, ALL=every day oneline, SUB=re-register")
    if verb == "SUB":
        return "route active. send WX for a forecast."
    if verb == "NOW":
        return now_line(trip, pick_day(trip, None, now_utc))
    if verb == "ALL":
        lines = []
        for d in trip["days"]:
            if d["start_dt"] + timedelta(hours=20) < now_utc:
                continue
            lines.append(report(trip, d, 1))
        return lines if lines else "no remaining days"
    if verb == "WX":
        level = 1
        daytok = None
        for t in toks[1:]:
            if t in ("1", "2", "3"):
                level = int(t)
            else:
                daytok = t
        day = pick_day(trip, daytok, now_utc)
        if day is None:
            return f"no day matches {daytok}. days: " + " ".join(
                d["label"] for d in trip["days"])
        return report(trip, day, level)
    return None


def frags_for(reply):
    """A reply is either one text (split by the gateway rules) or a list
    of texts that must each stay whole (one fragment per day for ALL)."""
    if isinstance(reply, list):
        out = []
        for r in reply:
            out.extend(gw.split_message(r))
        return out
    return gw.split_message(reply)


def poll_once(label, trip, state_path):
    c = gw.creds()
    if not c:
        print("no credentials: cannot poll", file=sys.stderr)
        return 0
    sid, tok, num = c
    st = gw.load_state()
    route = st["routes"].get(label)
    if not route:
        print(f"no route {label!r}; register first", file=sys.stderr)
        return 0
    seen = set(st.setdefault("seen_sids", []))
    msgs = gw._tw("Messages", sid, tok,
                  params={"To": num, "PageSize": 30}).get("messages", [])
    handled = 0
    for m in reversed(msgs):          # oldest first
        if not m.get("direction", "").startswith("inbound"):
            continue
        if m.get("from") != route["to"] or m["sid"] in seen:
            continue
        seen.add(m["sid"])
        body = m.get("body") or ""
        reply = handle(body, trip, label, datetime.now(timezone.utc))
        if reply is None:
            continue
        frags = frags_for(reply)
        print(f"[{m['sid']}] {body!r} -> {len(frags)} fragment(s)")
        for frag in frags:
            gw._tw("Messages", sid, tok,
                   data={"From": num, "To": route["to"], "Body": frag})
        handled += 1
    st["seen_sids"] = list(seen)[-500:]
    gw.save_state(st)
    return handled


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("poll", "listen", "simulate"):
        p = sub.add_parser(name)
        p.add_argument("--label", required=True)
        p.add_argument("--trip", default=TRIP_DEFAULT)
        if name == "listen":
            p.add_argument("--interval", type=int, default=300)
        if name == "simulate":
            p.add_argument("--text", required=True)
    a = ap.parse_args()
    trip = load_trip(a.trip)

    if a.cmd == "simulate":
        reply = handle(a.text, trip, a.label, datetime.now(timezone.utc))
        if reply is None:
            print("not a command")
            return
        frags = frags_for(reply)
        print(f"reply: {len(frags)} fragment(s)")
        for i, f in enumerate(frags, 1):
            print(f"  [{i}] ({len(f)}) {f}")
        return
    if a.cmd == "poll":
        n = poll_once(a.label, trip, gw.STATE)
        print(f"handled {n}")
        return
    while True:
        try:
            poll_once(a.label, trip, gw.STATE)
        except Exception as e:
            print("poll error:", e, file=sys.stderr)
        time.sleep(a.interval)


if __name__ == "__main__":
    main()
