# ha-presence

How the house knows who is home. Three sources feed it: each phone's GPS, Bluetooth sightings
through Bermuda listener nodes, and the room a wall switch was pressed in. Home Assistant keeps the
decisions; a small collector runs outside it so the raw Bluetooth signal strength never enters the
recorder, and a scorer measures how often Bermuda's room pick matches the room a switch was really
pressed in.

## What is here

| Part | What it does | Files |
|---|---|---|
| Bluetooth collector | Runs outside Home Assistant, polls Bermuda every 30 s and stores a 15 s median signal strength per phone and listener in SQLite. It also records the room of each switch press, with the residents home at that moment. Keeps 120 days. | [ble_collector/collector.py](ble_collector/collector.py), [ble_collector/Dockerfile](ble_collector/Dockerfile) |
| Accuracy scorer | Scores Bermuda's room pick against the switch-press labels, only where exactly one resident was home. Falls back to the strongest listener when the database has no Bermuda rooms. | [ble_collector/accuracy.py](ble_collector/accuracy.py) |
| Presence packages | Home/away and sleep flags for three residents, a Bluetooth distance sensor for one phone, and one house-occupancy sensor for the maintenance automations. | [ha/people.yaml](ha/people.yaml), [ha/house_occupancy.yaml](ha/house_occupancy.yaml) |
| Tests | The address-hash resolver against the Bluetooth Core spec sample, and the scorer's counting rules against a small invented database. | [ble_collector/test_collector.py](ble_collector/test_collector.py), [ble_collector/test_accuracy.py](ble_collector/test_accuracy.py) |

## Results so far

| Measure | Value | Source |
|---|---|---|
| Room-level hit rate of Bermuda's room pick | 41.7 % (260 of 624 labels) | [accuracy.py](https://github.com/petekaik/ha-presence/blob/d959a26c5033ca69866beb27b4ae072bbf02153b/ble_collector/accuracy.py) |

41.7 % is the share of labelled room events where Bermuda named the same room as the switch that
was pressed, measured 2026-11-22 to 2026-12-04 with one resident home. The scorer counts a label
only when exactly one resident was home, because with more than one it cannot tell whose hand
pressed the switch. Labels from the entrance and the yards always count as misses, because Bermuda
has no area there. The number is the baseline that a later offset fit has to beat. The database is
private, so the number cannot be recomputed from this repo.

## Not measured

- GPS and home/away accuracy. There is no ground truth for when a phone really left, so the presence
  automations are not scored here.
- The effect of the occupancy automations on heating, lighting or vacuuming. They run, but nothing
  compares their output with a counterfactual.
- Multi-person scoring. The scorer skips every label with more than one resident home, so it says
  nothing about telling two people apart in one room.

## Run the checks

```
python3 ble_collector/test_collector.py
python3 ble_collector/test_accuracy.py
```

The collector test imports the collector, so it needs `cryptography` and `websocket-client`, both
pinned in the Dockerfile. The scorer test needs only the standard library.

## Roadmap

The aim is a presence system that tunes itself: the scorer above measures each change, a fit adjusts
Bermuda's per-listener offsets against the labelled events, and an LLM agent proposes the next change
and reads the result. None of that tuning runs yet. Today the repo collects data and measures. The
41.7 % figure is the baseline the first tuning round has to beat, and this README will report each
round's measured result.

## How it was made

Built with AI agents as co-developers. Agents wrote most of the collector, the scorer, the tests and
the presence packages. Petteri Kaikkonen chose the architecture (raw signal strength in its own
SQLite instead of the Home Assistant recorder, decisions kept in Home Assistant, room accuracy
scored against switch presses rather than guessed), set the limits, reviewed every change and
decided what ships. Names and identifiers are replaced here; the automations and comments are in
Finnish, the language of the home.

## Not published

The private home repository: the BLE database and its ground-truth labels, IRKs, tokens, real
listener and phone identifiers, and the rest of the house's configuration and entity names.
