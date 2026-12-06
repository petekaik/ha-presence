"""Room-level accuracy of Bermuda's reported presence against the ground-truth labels in ble.db.

Each `label` row is a room event at a timestamp, with `home` naming the people home at the time.
Only labels with exactly one person home are scored: with more, we cannot tell whose hand pressed
the switch. A person maps to the device whose name contains their name (`resa` -> `iphone_resa`).
The label counts if that phone reported RSSI in `[ts - WINDOW, ts]` (so a stale belief is not counted):

  bermuda              room from `area`, the latest row at/before the label (Bermuda's current pick)
  strongest-rssi-baseline  area of the listener with the strongest RSSI in the window, used only
                       when the DB stores no Bermuda areas; the output says so under "method"

Usage: python3 accuracy.py /path/to/ble.db
"""
import json, sqlite3, sys
from datetime import datetime, timezone

WINDOW = 300  # seconds a phone's RSSI must be this recent for its window to count


def _rate(hits, total):
    return {"hits": hits, "total": total, "pct": round(100 * hits / total, 1) if total else None}


def _bermuda(db, dev, ts, window):
    seen = db.execute("SELECT 1 FROM rssi WHERE dev=? AND ts BETWEEN ? AND ? LIMIT 1",
                      (dev, ts - window, ts)).fetchone()
    if not seen:
        return None
    row = db.execute("SELECT area FROM area WHERE dev=? AND ts<=? ORDER BY ts DESC LIMIT 1",
                     (dev, ts)).fetchone()
    return row[0] if row else None


def _baseline(db, dev, ts, window):
    row = db.execute("""SELECT s.area FROM rssi r JOIN scanner s ON s.id = r.scanner
                        WHERE r.dev=? AND r.ts BETWEEN ? AND ? AND s.area IS NOT NULL
                        ORDER BY r.rssi DESC LIMIT 1""", (dev, ts - window, ts)).fetchone()
    return row[0] if row else None


def accuracy(path, window=WINDOW):
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    has_area = db.execute("SELECT 1 FROM area LIMIT 1").fetchone() is not None
    method = "bermuda" if has_area else "strongest-rssi-baseline"
    predict = _bermuda if has_area else _baseline
    names = list(db.execute("SELECT name, id FROM device ORDER BY id"))

    phones, scored = {}, []
    for ts, truth, home in db.execute("SELECT ts, area, home FROM label ORDER BY ts"):
        people = [p.strip() for p in (home or "").split(",") if p.strip()]
        if len(people) != 1:
            continue
        for person in people:
            dev = next((i for n, i in names if person in n), None)
            if dev is None:
                continue
            guess = predict(db, dev, ts, window)
            if guess is None:
                continue
            rate = phones.setdefault(person, {"hits": 0, "total": 0})
            rate["total"] += 1
            rate["hits"] += guess == truth
            scored.append(ts)

    hits = sum(p["hits"] for p in phones.values())
    total = sum(p["total"] for p in phones.values())
    iso = lambda ts: datetime.fromtimestamp(ts, timezone.utc).isoformat()
    return {
        "db": path,
        "method": method,
        "window_s": window,
        "labelled_windows": total,
        "date_range": {"start": iso(min(scored)), "end": iso(max(scored))} if scored else None,
        "phones": {name: _rate(p["hits"], p["total"]) for name, p in sorted(phones.items())},
        "overall": _rate(hits, total),
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: accuracy.py /path/to/ble.db")
    print(json.dumps(accuracy(sys.argv[1]), indent=2))
