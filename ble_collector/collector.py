"""BLE presence data collector: raw RSSI per (phone, listener) from Bermuda + ground-truth room events.

Feeds a later offset fit ("which offsets would have put Resident A in the room where a switch was pressed").
Runs outside HA and writes its own compact SQLite, so HA's recorder does not grow.

Every POLL s: bermuda.dump_devices -> new adverts (deduped by stamp) -> 15 s median per (device, listener).
Tracked devices: Bermuda's Private BLE Device entries, plus any rotating address that resolves with a key in IRKS.
Continuously: wall-switch/remote events (event.* entities, zha_event) -> labels(room, who was home).

env: HA_URL (ws://.../api/websocket), HA_TOKEN, DB (path), IRKS (json file {"name": "32 hex"}), POLL (s, default 30)
"""
import json, os, re, sqlite3, statistics, time
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from websocket import create_connection, WebSocketTimeoutException

BUCKET, KEEP_DAYS = 15, 120
SCHEMA = """
CREATE TABLE IF NOT EXISTS device(id INTEGER PRIMARY KEY, name TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS scanner(id INTEGER PRIMARY KEY, mac TEXT UNIQUE, name TEXT, area TEXT);
CREATE TABLE IF NOT EXISTS rssi(ts INTEGER, dev INTEGER, scanner INTEGER, rssi INTEGER, n INTEGER,
  PRIMARY KEY(dev, ts, scanner)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS offset(ts INTEGER, scanner INTEGER, offset INTEGER, PRIMARY KEY(scanner, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS area(ts INTEGER, dev INTEGER, area TEXT, PRIMARY KEY(dev, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS label(ts INTEGER, area TEXT, source TEXT, home TEXT);
CREATE INDEX IF NOT EXISTS label_ts ON label(ts);
"""


def ah(key, addr):
    """Bluetooth address hash: does rotating address `addr` (bytes, MSB first) belong to IRK `key`?"""
    e = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return (e.update(bytes(13) + addr[:3]) + e.finalize())[-3:] == addr[3:]


def resolves(keys, mac):
    h = mac.replace(":", "")
    if not re.fullmatch(r"[0-9A-Fa-f]{12}", h):  # iBeacon/UUID keys etc.
        return None
    b = bytes.fromhex(h)
    if b[0] >> 6 != 0b01:  # top bits 01 = resolvable private address
        return None
    for name, k in keys.items():
        if ah(k, b) or ah(k[::-1], b):
            return name
    return None


class Collector:
    def __init__(self):
        self.db = sqlite3.connect(os.environ.get("DB", "ble.db"))
        self.db.executescript(SCHEMA)
        irks = json.load(open(os.environ["IRKS"])) if os.environ.get("IRKS") else {}
        self.keys = {n: bytes.fromhex(h.replace(":", "")) for n, h in irks.items()}
        self.private_keys = set()  # Bermuda keys of Private BLE devices, learned from full dumps
        self.rpa_owner = {}      # mac -> name or "" (cache, rotating addresses live ~15 min)
        self.last_stamp = {}     # (mac, scanner) -> last advert stamp stored
        self.buf = {}            # (dev, scanner, bucket) -> [rssi]
        self.last_area, self.last_off = {}, {}
        self.persons, self.areas = {}, {}   # person.* -> state ; entity/device id -> area
        self.ws, self.i, self.pending = None, 0, {}

    # --- ids -------------------------------------------------------------
    def dev_id(self, name):
        self.db.execute("INSERT OR IGNORE INTO device(name) VALUES (?)", (name,))
        return self.db.execute("SELECT id FROM device WHERE name=?", (name,)).fetchone()[0]

    def scanner_id(self, mac, name, area):
        self.db.execute("INSERT INTO scanner(mac,name,area) VALUES (?,?,?) ON CONFLICT(mac) DO UPDATE SET name=?, area=?",
                        (mac, name, area, name, area))
        return self.db.execute("SELECT id FROM scanner WHERE mac=?", (mac,)).fetchone()[0]

    # --- websocket -------------------------------------------------------
    def send(self, msg, tag=None):
        self.i += 1
        self.ws.send(json.dumps({"id": self.i, **msg}))
        if tag:
            self.pending[self.i] = tag
        return self.i

    def call(self, msg):
        """Blocking call used only at startup (before subscriptions)."""
        i = self.send(msg)
        while True:
            r = json.loads(self.ws.recv())
            if r.get("id") == i and r.get("type") == "result":
                return r["result"]

    def connect(self):
        self.ws = create_connection(os.environ["HA_URL"], timeout=60)
        self.ws.recv()
        self.ws.send(json.dumps({"type": "auth", "access_token": os.environ["HA_TOKEN"]}))
        if json.loads(self.ws.recv())["type"] != "auth_ok":
            raise SystemExit("auth failed")
        dev_area = {d["id"]: d.get("area_id") for d in self.call({"type": "config/device_registry/list"})}
        for e in self.call({"type": "config/entity_registry/list"}):
            self.areas[e["entity_id"]] = e.get("area_id") or dev_area.get(e.get("device_id"))
        self.areas.update(dev_area)
        self.persons = {s["entity_id"]: s["state"] for s in self.call({"type": "get_states"})
                        if s["entity_id"].startswith("person.")}
        self.send({"type": "subscribe_events", "event_type": "state_changed"})
        self.send({"type": "subscribe_events", "event_type": "zha_event"})
        self.ws.settimeout(1)

    # --- labels ----------------------------------------------------------
    def label(self, area, source):
        if not area:
            return
        home = ",".join(sorted(p.split(".")[1] for p, s in self.persons.items() if s == "home"))
        self.db.execute("INSERT INTO label VALUES (?,?,?,?)", (int(time.time()), area, source, home))
        self.db.commit()

    def on_event(self, ev):
        d = ev.get("data", {})
        if ev.get("event_type") == "zha_event":
            self.label(self.areas.get(d.get("device_id")), f"zha:{d.get('command')}")
            return
        eid, new = d.get("entity_id", ""), d.get("new_state") or {}
        if eid.startswith("person."):
            self.persons[eid] = new.get("state")
        elif eid.startswith("event.") and new.get("state") not in (None, "unavailable", "unknown"):
            old = (d.get("old_state") or {}).get("state")
            if old not in (None, "unavailable"):   # skip restore-on-start
                self.label(self.areas.get(eid), f"{eid}:{new.get('attributes', {}).get('event_type')}")

    # --- rssi ------------------------------------------------------------
    def on_dump(self, dump):
        now = time.time()
        mono = max((v.get("last_seen") or 0) for v in dump.values() if isinstance(v, dict))  # HA monotonic ~ now
        tracked = []  # (device name, advert dict)
        for key, v in dump.items():
            if not isinstance(v, dict):
                continue
            ads = (v.get("adverts") or {}).values()
            if v.get("address_type") == "addr_type_private_ble_device":
                self.private_keys.add(key)
                name = (v.get("name") or key).lower().replace(" ", "_")
                tracked += [(name, a) for a in ads]
                self.store_area(name, v.get("area_id"), now)
            elif self.keys:
                mac = v.get("address", key).upper()
                if mac not in self.rpa_owner:
                    self.rpa_owner[mac] = resolves(self.keys, mac) or ""
                if self.rpa_owner[mac]:
                    tracked += [(self.rpa_owner[mac], a) for a in ads]
        for name, a in tracked:
            dev = self.dev_id(name)
            sc = self.scanner_id(a["scanner_address"].upper(), a.get("name"), a.get("area_id"))
            self.store_offset(sc, a.get("conf_rssi_offset") or 0, now)
            k = (a["device_address"], sc)
            last = self.last_stamp.get(k, 0)
            for st, rs in zip(a.get("hist_stamp") or [], a.get("hist_rssi") or []):
                if st and rs is not None and st > last:
                    ts = int(now - (mono - st))
                    self.buf.setdefault((dev, sc, ts - ts % BUCKET), []).append(rs)
            self.last_stamp[k] = max([last] + [s for s in (a.get("hist_stamp") or []) if s])
        self.flush(now)

    def store_area(self, name, area, now):
        if self.last_area.get(name) != area:
            self.last_area[name] = area
            self.db.execute("INSERT OR REPLACE INTO area VALUES (?,?,?)", (int(now), self.dev_id(name), area))

    def store_offset(self, sc, off, now):
        if self.last_off.get(sc) != off:
            self.last_off[sc] = off
            self.db.execute("INSERT OR REPLACE INTO offset VALUES (?,?,?)", (int(now), sc, off))

    def flush(self, now, force=False):
        done = [k for k in self.buf if force or k[2] < now - 3 * BUCKET]
        self.db.executemany(
            "INSERT OR REPLACE INTO rssi VALUES (?,?,?,?,?)",
            [(k[2], k[0], k[1], round(statistics.median(self.buf[k])), len(self.buf[k])) for k in done])
        for k in done:
            del self.buf[k]
        self.db.commit()

    def prune(self):
        cut = int(time.time()) - KEEP_DAYS * 86400
        for t in ("rssi", "area", "label"):
            self.db.execute(f"DELETE FROM {t} WHERE ts < ?", (cut,))
        self.db.commit()

    # --- main loop -------------------------------------------------------
    def run(self):
        poll = float(os.environ.get("POLL", 30))
        self.connect()
        next_poll, next_prune, next_full = 0, 0, 0
        while True:
            if time.time() >= next_poll:
                # A full dump is ~7 MB and stalls HA's event loop for seconds; only do it hourly (and with IRKS,
                # which needs every rotating address) to learn the Private BLE keys, otherwise ask for just those.
                data = {}
                if self.private_keys and not self.keys and time.time() < next_full:
                    data = {"addresses": " ".join(sorted(self.private_keys))}
                else:
                    next_full = time.time() + 3600
                self.send({"type": "call_service", "domain": "bermuda", "service": "dump_devices",
                           "service_data": data, "return_response": True}, tag="dump")
                next_poll = time.time() + poll
            if time.time() >= next_prune:
                self.prune()
                next_prune = time.time() + 86400
            try:
                r = json.loads(self.ws.recv())
            except WebSocketTimeoutException:
                continue
            if r.get("type") == "event":
                self.on_event(r["event"])
            elif r.get("type") == "result" and self.pending.pop(r.get("id"), None) == "dump":
                if r.get("success"):
                    self.on_dump((r["result"] or {}).get("response") or {})
                else:
                    print("dump failed:", r.get("error"), flush=True)


if __name__ == "__main__":
    while True:
        c = Collector()
        try:
            c.run()
        except Exception as e:  # HA restart, network: reconnect, keep the db
            print("reconnect after:", repr(e), flush=True)
            try:
                c.flush(time.time(), force=True)
            except Exception:
                pass
            time.sleep(15)
