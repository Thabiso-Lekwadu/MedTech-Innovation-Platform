# Deployment-specific, route-aware and warning-aware: what changed

6 October 2026. This is the report for the modification brief: making the
system monitor one facility per installation (the reference place), score
roads from map data, and
fold SAWS warnings, including warnings forecast for a chosen day, into the
journey simulation and the consignment sign-off.

---

## 1. Discovery findings (before any change)

| Topic | What the project had | Where |
|---|---|---|
| "Fixed region" | No scope at all: the system was national everywhere. Only demo inputs were fixed: the demo estate and simulated feed (KZN, plus one Limpopo and two Northern Cape sites), the Kedro example register and OD pairs, the weather-provider check (Durban), and the map centre (national) | `app/backend.py` `DEMO_ESTATE`, `/v1/map/centre`; `conf/base/parameters.yml`; `lib/weather_engine.py` |
| Facilities | 1,831 rows (787 pharmacy, 631 clinic, 282 unknown, 122 hospital, 9 depot). There was **no city field**: `addr:city` is on 663 rows and inconsistent. Province is exact on 35 rows only | `data/03_primary/facility_registry.json`, `lib/facilities.py` |
| SAWS | AfriGIS warnings feed and history; matching by named area, road, then province; fixture file for tests. Adapter **unverified against a live payload**. There is no separate "forecast warnings" product: a future day's warnings are the issued ones whose window reaches that day | `lib/saws.py`, `lib/weather_warnings.py` |
| Simulator | Journey: `/v1/trip/evaluate` (did **not** use warnings) and `/v1/trip/plan` (did). Results USABLE / REVIEW / DISCARD per product. Interruption Simulator already applied warnings | `lib/trip_planner.py`, `lib/routing.py`, `lib/storage_risk.py` |
| OSM | Local networkx routing over the Geofabrik `south-africa-latest-free` shapefile. Tags available: `fclass`, `maxspeed` (+ `name`, `ref`, `oneway`, `bridge`, `tunnel`, `layer`). **No `surface`, `smoothness` or `tracktype`.** `surface_profile` was km per highway class, not surface | `lib/road_network.py`, `lib/routing.py` |
| Trackers | Fleet and OsmAnd ingest existed, but **nothing linked a tracker to a consignment** | `lib/telematics.py`, `/v1/fleet/*` |
| Sign-off | Raise, events, seal with the depot key, confirm with the receiving facility's key. Any Manager could confirm; users were not linked to facilities; the risk was not required before sealing | `/v1/consignments*`, `web/portal/views/dispatch.py` |
| Tests | pytest + pytest-django, 786 tests, no property-testing library, no browser E2E harness | `tests/`, `web/tests/` |

---

## 2. Decisions taken with you

- **Reference place = the hospital (or clinic, or depot) the installation
  monitors.** Configured per hospital: hospital A's installation never shows
  hospital B's stock. (A first version used a radius "city" around it; that
  was replaced the same day and the radius no longer limits anything.)
- **Consignments go anywhere in the country**, as long as the monitored
  facility is one end (leaving from it or arriving at it).
- **Roads are not touched**: no new download, no graph rebuild. The score uses
  the tags the graph already has (class, mapped maxspeed); surface,
  smoothness and tracktype are "unknown" until map data carries them.
- **The receiving facility's Manager signs** the delivery.

---

## 3. What was built, per requirement

**1. Reference place and scope.** `src/coldproof_sa/lib/deployment.py` (new);
service: only the monitored facility's appliances, stock, twins and
simulations, only consignments that leave from or arrive at it, and only the
vehicles carrying them, through a scope gate in the request middleware and
filtered lists; appliances can be registered only there; the facility
registry, routes and weather stay national. `/v1/deployment/reference` and
`/candidates`, demo estate at the monitored facility, map centre and
weather-provider check at it, all caches and the simulated feed cleared on
change (`app/backend.py`); store table `deployment_reference` (`lib/store.py`,
schema 6). Platform: System tab form, permission `configure_deployment`,
stock tabs closed to non-admins until set, origin preset to the monitored
facility, appliance registration fixed to it, sessions forget the old
facility (`web/portal/scope.py`, `decorators.py`, `views/system.py`,
`views/monitor.py`, `views/dispatch.py`, templates).

**2. Road quality estimate (from map data).** `src/coldproof_sa/lib/road_quality.py`
(new). Formula, bounds, confidence and unknown share are in the module's
docstring. Labelled exactly "Road quality estimate (from map data)" and never
claims live conditions.

**3. SAWS and the simulator.** The default warning view is the monitored
facility's (its SAWS areas and town); a route gets the warnings for every
place on it, in any province. `/v1/trip/evaluate` now
applies the warnings for the day of travel (thermal offset, road delay, not
advised) and the road estimate (extra stopped time), and returns per-product
reasons. A load that leaves its storage window is REVIEW, never USABLE
(`trip_planner.apply_excursion_rule`).

**4. Forecasts.** `date` on `/v1/weather/warnings`, `/v1/trip/evaluate`
(`depart_hour`) and `/v1/trip/plan`. Day selection, strict at midnight in
Africa/Johannesburg; "SAWS has not issued warnings that far ahead yet" is
reported as such (`weather_warnings.day_status`).

**5. Weather tab.** Starts at the reference place, has a day selector, and has
a "Consignments en route" panel from the tracker assigned to a consignment,
with explicit "no tracker assigned" and "no tracker data yet" states
(`lib/en_route.py`, `/v1/consignments/{id}/vehicle`, `/en-route`).

**6. Consignment and sign-off.** Consignments to or from anywhere in the
country, with the monitored facility at one end; sealing requires the
evaluated trip for that consignment, refuses DISCARD, needs an
acknowledgement for REVIEW, and records the risk in the chain
(`risk_assessment`). The receiving facility's Manager (home facility = the
destination, not the sealer) signs with their authenticator code plus the
facility key. Home facility is set on the Users tab, any registered facility
(`accounts` migration 0003). The record lives on the sending installation, so
a receiving Manager at another hospital signs there.
Staff guide: `docs/training/GUIDE_CONSIGNMENT_AND_SIGNING.md`.

---

## 4. Tests

`uv run pytest`: **820 passed** in my run (786 existing + 34 new), repeat runs
identical. New files:

| File | What it proves |
|---|---|
| `web/tests/test_web_e2e_deployment.py` | End to end, platform and real service together: not set up → admin sets the Kimberley hospital and home facilities → Manager plans tomorrow's trip to a clinic in Polokwane (another province) and sees the Heat Wave at one end and the snow at the other → seals (risk recorded) → sealer, other-facility Manager and wrong code refused → Polokwane Manager signs; another hospital's fridge is not shown; a change of place clears a Manager's session |
| `tests/test_deployment_scope.py` | Properties (1,000+ checks): no other facility's appliance, twin, consignment or vehicle through any list, URL or parameter, while every facility stays reachable as a place; default warnings are the monitored facility's, and none is missed; changing place leaves nothing behind |
| `tests/test_road_quality.py` | Properties (3,000 routes each): score in [0, 100]; never improves when a segment gets worse; more unknown never more confidence; journey effect monotone |
| `tests/test_forecast_and_simulator.py` | Properties: a day's forecast never shows another day's warning (2,000+ checks); an excursion is never "within range" (1,500 loads); old vs new trip evaluation |
| `tests/test_trip_warnings_and_tracking.py` | Warned day vs calm day; old vs new at the service (road estimate on/off) and old vs new region lookup; en-route states |

**Old vs new, every difference explained.** Trip evaluation: identical
temperatures on 1,500 random loads; the disposition differs only USABLE →
REVIEW where the load left its window (the intended rule). With the road
estimate on, the only change is the added stopped time it reports. Facility
lookup: identical to before (national) for every reference place.

**Not verified here:** the SAWS adapter against a live payload (still flagged
unverified in `lib/saws.py`); the pages in a real browser (they are rendered
by the tests, not looked at); Windows; the full national road graph (tests
run without it).

---

## 5. Open risks and decisions

- **OSM is static map data.** No closures, potholes, accidents or traffic.
  Options, not built: driver-reported hazards through the existing tracker
  app; a licensed incident feed (see section 6).
- **Map tiles** come from `tile.openstreetmap.org` (`app/route_map.py`), which
  the OSM Tile Usage Policy does not allow at the scale of ~1,800 sites. A tile
  provider or a self-hosted tile server is needed before deployment.
- **SAWS area names** are configured for 35 seed facilities only; elsewhere
  matching relies on facility names and `addr:city`. Add the facility's
  municipality and town on the System tab.
- **Not scoped:** the Validation, Audit Trail and Data tabs (administrator
  tools that read the databases directly).
- **Deliveries between two hospitals' installations.** The custody record
  lives on the sending installation, so the receiving Manager needs an account
  there. A shared central service (or syncing records between installations)
  is what removes this; it is not built.
- **Decisions for you:** where each facility's receiving key is kept; whether
  REVIEW needs a written pharmacist decision; whether an Administrator may sign
  when a facility has no Manager; how receiving Managers at other hospitals
  get accounts until a central service exists.

---

## 6. Recommendation: replacing the OSM data with a live routing engine

**What to aim for:** a routing service that returns the route, the drive time
with current and predicted traffic, and live incidents (closures, accidents,
roadworks) along it, with no graph to build. ColdProof keeps its own cold-chain
physics and only asks the engine for the road.

| Option | Live data | Preprocessing | Fit |
|---|---|---|---|
| **TomTom Routing + Traffic Incidents/Flow APIs** | Yes: South Africa is covered for both incidents and flow | None (hosted) | **Recommended primary.** Route with `traffic=true` for a departure time, then the incidents along the returned polyline |
| **HERE Routing v8 + Traffic API v7** | Yes: South Africa covered for flow and incidents | None (hosted) | Equal alternative; choose on price and terms |
| Google Routes API | Traffic-aware times | None | Works, but the terms are stricter about storing results, which matters for an evidence record |
| Self-hosted Valhalla or GraphHopper on the Geofabrik `.osm.pbf` | No live feed (historical speed profiles possible) | One command to build tiles, no custom pipeline | **Recommended offline fallback** for clinics without internet; reads `surface`, `smoothness` and `tracktype` from the full extract |

**How it would slot in:** behind the existing `routing.route_between` (one
adapter returning the same `RouteLeg`), with the incidents feeding the same
place where SAWS road warnings feed today (delay and "not advised"). The road
quality estimate would then use the provider's road attributes and incidents,
and its label would change only when the data really is live. Licensing,
per-request cost at ~1,800 sites, and storing provider data inside a
certificate need checking with the provider before you commit.

Sources: [TomTom Traffic API market coverage](https://docs.tomtom.com/traffic-api/documentation/tomtom-maps/v1/product-information/market-coverage),
[HERE Traffic API coverage](https://docs.here.com/traffic-api/docs/traffic-coverage-information),
[Mapzen: speed tiles and traffic-influenced routing (Valhalla)](https://mapzen.com/blog/speed-tiles/).

---

## 7. Commands, in order (PowerShell, in the project folder)

```powershell
uv sync --extra app --extra web                 # no new packages; refreshes the environment
uv run python web/manage.py migrate             # home facility column, new permission, role resync
uv run pytest                                   # expect 820 passed
# terminal 1
uv run uvicorn app.backend:app --host 127.0.0.1 --port 8000
# terminal 2
uv run python web/serve.py
```

Then at http://127.0.0.1:8080, as an Administrator: **System** → set the
reference place (the facility this installation monitors); **Users** → set each receiving Manager's home facility.
Managers confirm the updated training once. `.env` and
`conf/local/credentials.yml` need no change.
