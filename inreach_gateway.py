#!/usr/bin/env python3
"""Deliver ThunderWatch messages directly to an inReach device.

Garmin's consumer messaging is deliberately device-initiated: an inReach
has no standing address, and reply routes to a device exist only after the
device messages you first, via a dynamic gateway number whose reply
window lasts weeks. This gateway automates that reality over Twilio:

  1. PRIME: at trip start the device sends one message containing the
     handshake word (default SUB) to your Twilio number.
  2. REGISTER: `inreach_gateway.py register --label kristie` polls the
     Twilio inbound log, captures the Garmin gateway number that message
     came from, and stores it as the active route.
  3. SEND: `inreach_gateway.py send --label kristie --text "..."` (or
     daily_report.py --send-inreach kristie) delivers, enforcing the
     160-char budget with sentence-boundary splitting and the trip
     protocol's rate limit (one scheduled send per 10 min unless --force).

Credentials via environment: TWILIO_SID, TWILIO_TOKEN, TWILIO_NUMBER.
Without them every command runs in dry-run and prints what it would do.
Routes and rate-limit state live in runs/inreach_routes.json. Routes
older than STALE_DAYS warn: have the device re-prime with any message.
The professional-tier upgrade path (Garmin IPC API, true standing
delivery) is documented in CLAUDE.md; this module is the consumer path.
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "runs", "inreach_routes.json")
STALE_DAYS = 14
MAX_CHARS = 160
MIN_INTERVAL_MIN = 10


def creds():
    sid = os.environ.get("TWILIO_SID")
    tok = os.environ.get("TWILIO_TOKEN")
    num = os.environ.get("TWILIO_NUMBER")
    return (sid, tok, num) if sid and tok and num else None


def _tw(path, sid, tok, data=None, params=None):
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/{path}.json"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode(data).encode() if data else None)
    req.add_header("Authorization", "Basic " + base64.b64encode(
        f"{sid}:{tok}".encode()).decode())
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def load_state():
    try:
        return json.load(open(STATE))
    except Exception:
        return {"routes": {}, "last_send": {}}


def save_state(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(st, open(STATE, "w"), indent=1)


def split_message(text):
    """Sentence-boundary packing into <=160-char fragments; a sentence
    never splits across fragments (each must stand alone if one drops)."""
    sents = re.split(r"(?<=[.!?])\s+", text.strip())
    out, cur = [], ""
    for s in sents:
        if len(s) > MAX_CHARS:
            # hard wrap an oversize sentence on word boundaries
            words, piece = s.split(), ""
            for w in words:
                if len(piece) + len(w) + 1 > MAX_CHARS:
                    out.append(piece)
                    piece = w
                else:
                    piece = (piece + " " + w).strip()
            s = piece
        cand = (cur + " " + s).strip()
        if len(cand) <= MAX_CHARS:
            cur = cand
        else:
            if cur:
                out.append(cur)
            cur = s
    if cur:
        out.append(cur)
    return out


def cmd_register(a):
    st = load_state()
    c = creds()
    if not c:
        print("dry-run (no TWILIO_* env): would poll inbound messages to "
              f"your number for handshake {a.handshake!r} and store the "
              f"sender as route {a.label!r}")
        return
    sid, tok, num = c
    msgs = _tw("Messages", sid, tok,
               params={"To": num, "PageSize": 50}).get("messages", [])
    hit = next((m for m in msgs
                if a.handshake.lower() in (m.get("body") or "").lower()
                and m.get("direction", "").startswith("inbound")), None)
    if not hit:
        print(f"no inbound message containing {a.handshake!r} found; "
              "send it from the device, wait for satellite delivery "
              "(~10 min checks), then rerun")
        sys.exit(1)
    st["routes"][a.label] = {"to": hit["from"],
                             "registered": datetime.now(timezone.utc)
                             .isoformat(),
                             "sample": (hit.get("body") or "")[:60]}
    save_state(st)
    print(f"route {a.label!r} -> {hit['from']} registered")


def cmd_send(a):
    # guard: @inreach.garmin.com addresses are inReach-to-inReach ONLY.
    # Garmin does not deliver external email to them - by design - so
    # they are not a valid target for any email or SMS sender, including
    # this gateway. The consumer paths to a device are the primed SMS
    # thread (this tool) or Garmin Messenger app-to-app.
    tgt = a.to or ""
    if tgt.endswith("@inreach.garmin.com"):
        print(f"{tgt} is an inReach-to-inReach address: Garmin only "
              "accepts messages to it FROM another inReach device over "
              "Iridium. External email is silently dropped. To reach "
              "this device: send SUB from it to the Twilio number, then "
              "run register.")
        sys.exit(1)
    if "@" in tgt:
        print("email targets are not deliverable to consumer inReach "
              "devices; use the primed SMS route (register).")
        sys.exit(1)
    st = load_state()
    route = st["routes"].get(a.label)
    if not route and not a.to:
        print(f"no route {a.label!r}; run register first (or pass --to)")
        sys.exit(1)
    to = a.to or route["to"]
    if route:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(
            route["registered"])
        if age > timedelta(days=STALE_DAYS):
            print(f"WARNING: route is {age.days} d old; Garmin reply "
                  "windows last weeks, not months - have the device "
                  "re-prime with any message and re-register")
    last = st["last_send"].get(a.label)
    if last and not a.force:
        since = datetime.now(timezone.utc) - datetime.fromisoformat(last)
        if since < timedelta(minutes=MIN_INTERVAL_MIN):
            print(f"rate limit: last send {since.seconds//60} min ago "
                  f"(min {MIN_INTERVAL_MIN}); use --force for tier alerts")
            sys.exit(1)
    text = a.text if a.text is not None else sys.stdin.read()
    frags = split_message(text)
    c = creds()
    for i, f in enumerate(frags, 1):
        tag = f"[{i}/{len(frags)}] " if len(frags) > 1 and a.tag else ""
        body = (tag + f)[:MAX_CHARS]
        if c:
            sid, tok, num = c
            r = _tw("Messages", sid, tok,
                    data={"From": num, "To": to, "Body": body})
            print(f"sent {len(body)} chars -> {to}  sid {r.get('sid','?')}")
        else:
            print(f"dry-run -> {to}: ({len(body)}) {body}")
    st["last_send"][a.label] = datetime.now(timezone.utc).isoformat()
    save_state(st)


def cmd_status(a):
    st = load_state()
    if not st["routes"]:
        print("no routes registered")
    for lbl, r in st["routes"].items():
        age = (datetime.now(timezone.utc)
               - datetime.fromisoformat(r["registered"])).days
        stale = "  STALE - re-prime" if age > STALE_DAYS else ""
        print(f"{lbl}: {r['to']}  registered {age} d ago{stale}  "
              f"last send {st['last_send'].get(lbl, 'never')}")
    print("credentials:", "present" if creds() else
          "absent (dry-run mode)")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("register")
    r.add_argument("--label", required=True)
    r.add_argument("--handshake", default="SUB")
    s = sub.add_parser("send")
    s.add_argument("--label", required=True)
    s.add_argument("--text", default=None,
                   help="message text (reads stdin if omitted)")
    s.add_argument("--to", default=None,
                   help="override destination (skip registration)")
    s.add_argument("--force", action="store_true",
                   help="bypass rate limit (tier-change alerts)")
    s.add_argument("--tag", action="store_true",
                   help="prefix [n/N] on multi-fragment sends")
    sub.add_parser("status")
    a = ap.parse_args()
    {"register": cmd_register, "send": cmd_send,
     "status": cmd_status}[a.cmd](a)


if __name__ == "__main__":
    main()
