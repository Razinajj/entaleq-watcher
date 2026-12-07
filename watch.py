"""Entaleq appointments watcher.

Checks https://www.entaleqgermany.com/api/appointments every 2 minutes
(Friday to Monday, Germany time) and sends a phone push via ntfy.sh when a
"طحن حكي" meeting with free seats appears (new, or a full one that reopened).
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

API_URL = "https://www.entaleqgermany.com/api/appointments"
PAGE_URL = "https://www.entaleqgermany.com/appointments"
STATE_FILE = Path(__file__).with_name("state.json")
BERLIN = ZoneInfo("Europe/Berlin")

CHECK_EVERY_SECONDS = 120          # 2 minutes
RUN_FOR_MINUTES = 340              # one GitHub job lasts at most 6 hours
WATCH_DAYS = {4, 5, 6, 0}          # Fri, Sat, Sun, Mon (Python: Mon=0)
MAX_FAILURES_IN_A_ROW = 5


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


def push(topic, title, body):
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}",
        data=body.encode("utf-8"),
        headers={"Title": title, "Priority": "urgent", "Tags": "calendar", "Click": PAGE_URL},
        method="POST",
    )
    urllib.request.urlopen(req, timeout=30).read()


def notify(alerts, topic):
    body = "\n\n".join(describe(e) for e in alerts) + f"\n\nBook: {PAGE_URL}"
    push(topic, f"Entaleq: {len(alerts)} meeting(s) with free seats", body)


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    try:
        subprocess.run(["git", "commit", "-qam", "Update seen meetings"], check=True)
        subprocess.run(["git", "pull", "-q", "--rebase"], check=True)
        subprocess.run(["git", "push", "-q"], check=True)
    except subprocess.CalledProcessError as err:
        print(f"Could not save state to GitHub: {err}")


def check_once(topic, previous):
    events = fetch_events()
    alerts = find_alerts(events, previous)
    stamp = datetime.now(BERLIN).strftime("%a %H:%M")
    print(f"[{stamp}] {len(events)} طحن حكي meeting(s), {len(alerts)} to alert")
    for e in events:
        print("   ", describe(e).replace("\n", " "))
    if alerts:
        notify(alerts, topic)
        print("    Push sent")
    state = {e["id"]: e.get("remaining", 0) for e in events}
    if state != previous:
        save_state(state)
    return state


def in_watch_window():
    return datetime.now(BERLIN).weekday() in WATCH_DAYS


def main():
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        sys.exit("NTFY_TOPIC secret is not set")

    if os.environ.get("TEST_PUSH", "").lower() == "true":
        push(topic, "Entaleq watcher TEST", "Test from GitHub: alerts reach your phone.\n\n"
             f"Checks every 2 minutes, Friday to Monday.\n\n{PAGE_URL}")
        print("Test push sent")

    previous = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    deadline = time.time() + RUN_FOR_MINUTES * 60
    failures = 0
    first = True

    while first or (in_watch_window() and time.time() < deadline):
        first = False
        try:
            previous = check_once(topic, previous)
            failures = 0
        except Exception as err:  # network hiccups: retry on the next round
            failures += 1
            print(f"Check failed ({failures} in a row): {err}")
            if failures >= MAX_FAILURES_IN_A_ROW:
                sys.exit("Entaleq site unreachable 5 times in a row")
        if in_watch_window() and time.time() + CHECK_EVERY_SECONDS < deadline:
            time.sleep(CHECK_EVERY_SECONDS)
        else:
            break

    if not in_watch_window():
        print("Outside Friday-Monday window, stopping")


if __name__ == "__main__":
    main()
