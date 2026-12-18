# Changelog

## Unreleased

- README: room-level hit rate updated to 44.2 % (302 of 684 labels, 2026-11-22 to 2026-12-09), from 41.7 %
  (260 of 624, to 2026-12-04).

## 0.1.0 (2026-12-06)

First public release, exported from the private home repository.

- Bluetooth collector: raw signal strength per phone and listener from Bermuda, with ground-truth room
  labels, in SQLite outside the Home Assistant recorder.
- Accuracy scorer: Bermuda's room pick against the room a switch was pressed in, single-resident labels only.
- CI: tests and Portfolio checks on every push.
- README: Roadmap section (self-tuning is planned, not running).
- Home Assistant packages: presence and sleep flags for three residents, Bluetooth distance and timeout
  helpers, house in use and away on a trip.
