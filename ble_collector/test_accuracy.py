import os, sqlite3, tempfile
from accuracy import accuracy

# Same schema as collector.py (copied: importing collector would need cryptography/websocket).
SCHEMA = """
CREATE TABLE IF NOT EXISTS device(id INTEGER PRIMARY KEY, name TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS scanner(id INTEGER PRIMARY KEY, mac TEXT UNIQUE, name TEXT, area TEXT);
CREATE TABLE IF NOT EXISTS rssi(ts INTEGER, dev INTEGER, scanner INTEGER, rssi INTEGER, n INTEGER,
  PRIMARY KEY(dev, ts, scanner)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS offset(ts INTEGER, scanner INTEGER, offset INTEGER, PRIMARY KEY(scanner, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS area(ts INTEGER, dev INTEGER, area TEXT, PRIMARY KEY(dev, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS label(ts INTEGER, area TEXT, source TEXT, home TEXT);
"""


def make_db(path):
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.executemany("INSERT INTO device VALUES (?,?)", [(1, "iphone_resa"), (2, "iphone_(resb)")])
    db.executemany("INSERT INTO scanner VALUES (?,?,?,?)",
                   [(1, "aa:aa:aa:aa:aa:aa", "kitchen-listener", "kitchen"),
                    (2, "bb:bb:bb:bb:bb:bb", "bedroom-listener", "bedroom")])
    # Bermuda's reported room, on change.
    db.executemany("INSERT INTO area VALUES (?,?,?)",
                   [(900, 1, "kitchen"), (1500, 2, "bedroom"),
                    (2500, 1, "kitchen"), (2600, 2, "kitchen")])
    # At 2000 Resident A's strongest listener is the bedroom one, though Bermuda says kitchen.
    db.executemany("INSERT INTO rssi VALUES (?,?,?,?,?)",
                   [(990, 1, 1, -50, 3), (1990, 1, 1, -50, 3), (1990, 1, 2, -40, 3),
                    (1990, 2, 2, -50, 3), (2990, 2, 1, -50, 3)])
    db.executemany("INSERT INTO label VALUES (?,?,?,?)",
                   [(1000, "kitchen", "zha:on", "resa"),
                    (2000, "bedroom", "zha:on", "resa,resb"),  # two people home -> not scored
                    (3000, "kitchen", "zha:on", "resb"),
                    (4000, "kitchen", "zha:on", "resa")])  # no RSSI in window -> not scored
    db.commit()
    db.close()


def sql(path, statement):
    db = sqlite3.connect(path)
    db.execute(statement)
    db.commit()
    db.close()


with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "ble.db")
    make_db(path)

    r = accuracy(path)
    assert r["method"] == "bermuda"
    assert r["labelled_windows"] == 2
    assert r["phones"]["resa"] == {"hits": 1, "total": 1, "pct": 100.0}
    assert r["phones"]["resb"] == {"hits": 1, "total": 1, "pct": 100.0}
    assert r["date_range"] == {"start": "1970-01-01T00:16:40+00:00",
                               "end": "1970-01-01T00:50:00+00:00"}

    # No Bermuda areas -> strongest-RSSI baseline.
    sql(path, "DELETE FROM area")
    r = accuracy(path)
    assert r["method"] == "strongest-rssi-baseline"
    assert r["overall"] == {"hits": 2, "total": 2, "pct": 100.0}

    # No labels -> zero windows, no date range.
    sql(path, "DELETE FROM label")
    r = accuracy(path)
    assert r["labelled_windows"] == 0 and r["overall"]["pct"] is None and r["date_range"] is None

print("ok")
