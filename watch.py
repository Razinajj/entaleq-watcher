"""Entaleq appointments watcher.

Fetches https://www.entaleqgermany.com/api/appointments, compares it with
state.json from the previous run, and sends a phone push via ntfy.sh when
a meeting with free seats appears (new meeting, or a full one that reopened).
"""
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

API_URL = "https://www.entaleqgermany.com/api/appointments"
PAGE_URL = "https://www.entaleqgermany.com/appointments"
STATE_FILE = Path(__file__).with_name("state.json")
BERLIN = ZoneInfo("Europe/Berlin")


def fetch_events():
    req = urllib.request.Request(
        API_URL,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
            "Accept": "application/json",
            "Cache-Control": "no-cache",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return [e for e in json.load(r)["events"] if "طحنحكي" in "".join(e.get("title", "").split())]


def fmt(ms):
    return datetime.fromtimestamp(ms / 1000, BERLIN).strftime("%a %d %b, %H:%M")


def describe(e):
    line = f"{e['title']} | {fmt(e['starts_at'])}-{fmt(e['ends_at'])[-5:]} | {e['remaining']}/{e['capacity']} seats left"
    for g in e.get("groups") or []:
        if g.get("remaining", 0) > 0:
            line += f"\n   - {fmt(g['starts_at'])[-5:]}-{fmt(g['ends_at'])[-5:]}: {g['remaining']} free"
    return line


def find_alerts(events, previous):
    """Meetings with free seats that are new, or were full last time."""
    alerts = []
    for e in events:
        if not e.get("open", True) or e.get("remaining", 0) <= 0:
            continue
        before = previous.get(e["id"])
        if before is None or before <= 0:
            alerts.append(e)
    return alerts


def notify(alerts, topic):
    body = "\n\n".join(describe(e) for e in alerts) + f"\n\nBook: {PAGE_URL}"
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}",
        data=body.encode("utf-8"),
        headers={
            "Title": f"Entaleq: {len(alerts)} meeting(s) with free seats",
            "Priority": "urgent",
            "Tags": "calendar",
            "Click": PAGE_URL,
        },
        method="POST",
    )
    urllib.request.urlopen(req, timeout=30).read()


def main():
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        sys.exit("NTFY_TOPIC secret is not set")

    previous = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    events = fetch_events()
    alerts = find_alerts(events, previous)

    print(f"{len(events)} event(s) online, {len(alerts)} to alert")
    for e in events:
        print(" ", describe(e).replace("\n", " "))

    if alerts:
        notify(alerts, topic)
        print("Push sent")

    new_state = {e["id"]: e.get("remaining", 0) for e in events}
    if new_state != previous:
        STATE_FILE.write_text(json.dumps(new_state, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
