# Increment 4 — God's Eye View bridge: contracts and security assessment

## Source and attribution

The reference project is `https://github.com/bilawalsidhu/gods-eye-view`,
MIT-licensed, cloned for review into a temporary folder outside this repository.
No source file, image or dependency from it is vendored here. The bridge is an
independent implementation of a small subset of its public-signal idea, using
only `requests` and libraries already in `requirements.txt`.

## What is implemented

| Layer | Provider | Real contract | Boundary |
|---|---|---|---|
| Flights | OpenSky Network `states/all` | Aircraft inside the caller's radius, with bearing/altitude/speed only when the feed reports them | Anonymous access is rate-limited; failures are shown, never filled with invented traffic |
| Earthquakes | USGS FDSN event query | Reported events inside the bounding box, sorted by distance | Magnitudes and places are reporter values; no local estimate |
| Satellite records | CelesTrak active TLEs | Count of TLE records actually received | No SGP4 propagation, no overhead claim, no pass times |
| Weather | Open-Meteo current values | Temperature, wind and WMO code at the exact supplied coordinates | No key, no forecast invention, no geolocation lookup |

`scan()` takes explicit `latitude` and `longitude`, an optional radius, feed
list and contact limit. A transport callable can be injected for offline tests.
Real requests run in parallel with short timeouts and a hard total cutoff. Each
layer carries its source URL and a note; the result carries a privacy block
stating `geolocation=none`, `camera=none`, `screen=none`, no provider writes and
no person tracking.

## What is declared only

Vessels (needs a user-owned AIS key), public cameras, cockpit view, FLIR and
named-person tracking are list entries with `implemented=false`. No code path
sets them true. A plugin answer that mentions them says "not implemented".

## Security and privacy assessment

- **No new surface.** No Qt widget is created by the core service or plugin;
  the plugin uses the thread-safe `JarvisUI.show_review` method. No second GUI
  process, no npm/Vite/Cesium build and no new Python dependency.
- **No silent location access.** Coordinates are arguments. A missing or
  out-of-range value returns `status=failed`; the module never queries the
  machine, a browser geolocation API or a paired phone.
- **No camera or screen feed.** Public camera layers from the reference are
  excluded deliberately. No webcam frame, screenshot or local file leaves the
  machine through this bridge.
- **No personal tracking.** The catalogue tracks aircraft, quakes, satellite
  records and weather. Named-person queries are declared unavailable.
- **Read-only providers.** Every HTTP call is a GET; no token is read, stored
  or sent. There is no transport for AIS or any metered feed.
- **Fail closed.** Provider errors, timeouts and malformed payloads become an
  `unavailable` or `invalid` layer with an explicit "nothing was invented"
  message. The plugin still returns a short, truthful sentence.
- **No approval bypass.** The scan is observation only. It performs no action
  on the computer and cannot grant itself autonomy. High-impact actions in the
  rest of the app keep their fresh inline Yes/No gate.

## Test evidence

`tests/test_gods_eye.py` is fully offline: it injects deterministic feed
answers and verifies radius filtering, source attribution, failed-feed
honesty, coordinate validation, declared-only surfaces, the structured review
and the 220-character spoken reply. `tests/run_all.py` includes it in the
full suite required before every local commit.
