"""A synthetic, seeded country for the deployment-scope tests.

Two dense cities (Kimberley and Polokwane, at their real coordinates), a
scatter of towns elsewhere, a SAWS warnings fixture naming those towns, and a
running service against them. Nothing here touches the working copy's data,
the network, or any real key: weather lookups are replaced with an offline
curve, and SAWS reads only the generated fixture (SAWS_WARNINGS_FIXTURE_FORCE),
so live credentials on the workstation are never used.
"""
from __future__ import annotations

import importlib
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CITIES = {"Kimberley": (24.7499, -28.7282), "Polokwane": (29.4486, -23.9045)}
_SYLLABLES = ["ka", "zo", "mbi", "tlo", "nge", "su", "wa", "ri", "phe", "do",
              "lu", "qwa", "bo", "xe", "ni", "va"]


def town_name(rng: random.Random, used: set) -> str:
    while True:
        name = "".join(rng.choice(_SYLLABLES) for _ in range(3)).capitalize()
        if len(name) >= 5 and name not in used:
            used.add(name)
            return name


def km_offset(lon: float, lat: float, dx_km: float, dy_km: float) -> tuple[float, float]:
    return (lon + dx_km / (111.32 * math.cos(math.radians(lat))), lat + dy_km / 110.57)


def build_world(seed: int = 7, per_city: int = 40, scattered: int = 120) -> dict:
    rng = random.Random(seed)
    used: set = set(CITIES)
    rows, town_of = [], {}
    kinds = ["clinic", "clinic", "hospital", "pharmacy", "depot"]
    n = 0
    for city, (lon, lat) in CITIES.items():
        for i in range(per_city):
            r = rng.uniform(0, 45) if i else 0.0
            a = rng.uniform(0, 2 * math.pi)
            flon, flat = km_offset(lon, lat, r * math.cos(a), r * math.sin(a))
            kind = "hospital" if i == 0 else rng.choice(kinds)
            n += 1
            fid = f"F{n:04d}"
            rows.append({"facility_id": fid, "name": f"{city} {kind.title()} {i}",
                         "lon": round(flon, 6), "lat": round(flat, 6), "kind": kind,
                         "province": None, "source": "test",
                         "tags": {"addr:city": city}})
            town_of[fid] = city
    for _ in range(scattered):
        town = town_name(rng, used)
        flon, flat = rng.uniform(17.5, 32.5), rng.uniform(-33.8, -22.5)
        n += 1
        fid = f"F{n:04d}"
        kind = rng.choice(kinds)
        rows.append({"facility_id": fid, "name": f"{town} {kind.title()}",
                     "lon": round(flon, 6), "lat": round(flat, 6), "kind": kind,
                     "province": None, "source": "test", "tags": {"addr:city": town}})
        town_of[fid] = town
    towns = sorted(set(town_of.values()))
    events = [("Heat Wave", "hot"), ("Extreme Cold", "cold"), ("Disruptive Rain", "road"),
              ("Disruptive Snow", "road"), ("Damaging Winds", "road"), ("Fire Danger", "warm")]
    warnings = []
    for wid in range(1, 161):
        event, _klass = rng.choice(events)
        start = rng.randint(-60, 300)
        warnings.append({
            "id": 70000 + wid, "sent": "-1h", "messageType": "Alert", "event": event,
            "alertType": f"Warning Level {rng.randint(1, 9)}", "certainty": "Likely",
            "description": "Generated for tests.", "instruction": "Generated.",
            "startTime": f"{start:+d}h", "expires": f"{start + rng.randint(3, 72):+d}h",
            "urgency": "Future",
            "affectedAreas": [{"province": "", "area": rng.choice(towns)}]})
    return {"facilities": rows, "town_of": town_of, "towns": towns,
            "warnings": {"code": 200, "result": warnings}}


def haversine_km(lon1, lat1, lon2, lat2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin(math.radians(lat2 - lat1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6371.0088 * math.asin(min(1.0, math.sqrt(a)))


def _offline_weather(backend):
    we = backend.weather_engine

    def current(lat, lon):
        return {"temp_c": 26.0, "rain_mm": 0.0, "source": "test", "alert": "Normal",
                "cold_chain_note": "test", "lat": lat, "lon": lon}

    def profile(coords):
        return [current(lat, lon) for lon, lat in coords]

    def hourly(lat, lon, days=7):
        return we._climatology_hourly(lat, lon, days)

    return current, profile, hourly


def start_service(tmp_path, monkeypatch, world: dict):
    """Import app.backend against the synthetic world and return a TestClient."""
    from fastapi.testclient import TestClient

    data = tmp_path / "svc"
    data.mkdir()
    (data / "facilities.json").write_text(json.dumps(world["facilities"]), encoding="utf-8")
    (data / "warnings.json").write_text(json.dumps(world["warnings"]), encoding="utf-8")
    monkeypatch.setenv("COLDPROOF_DATA_DIR", str(data))
    monkeypatch.setenv("COLDPROOF_DB", str(data / "coldproof.sqlite3"))
    monkeypatch.setenv("COLDPROOF_FACILITIES", str(data / "facilities.json"))
    monkeypatch.setenv("COLDPROOF_GRAPH", str(data / "no_graph.pkl"))
    monkeypatch.setenv("COLDPROOF_AUTOCAL", "0")
    monkeypatch.setenv("COLDPROOF_FORECAST", "0")
    monkeypatch.setenv("SAWS_WARNINGS_FIXTURE", str(data / "warnings.json"))
    monkeypatch.setenv("SAWS_WARNINGS_FIXTURE_FORCE", "1")
    monkeypatch.setenv("COLDPROOF_ALLOW_OPEN_SERVICE", "1")
    monkeypatch.delenv("COLDPROOF_SERVICE_TOKEN", raising=False)
    monkeypatch.delenv("COLDPROOF_AUTOREGISTER", raising=False)
    monkeypatch.delenv("COLDPROOF_SIGNING_KEY", raising=False)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    store_module = importlib.import_module("coldproof_sa.lib.store")
    store_module.reset_store()
    sys.modules.pop("app.backend", None)
    backend = importlib.import_module("app.backend")
    current, profile, hourly = _offline_weather(backend)
    monkeypatch.setattr(backend.weather_engine, "get_current_weather", current)
    monkeypatch.setattr(backend.weather_engine, "get_weather_profile", profile)
    monkeypatch.setattr(backend.weather_engine, "get_hourly_forecast", hourly)
    client = TestClient(backend.app)
    client.__enter__()
    client.backend = backend
    client.store_module = store_module
    return client


def stop_service(client) -> None:
    client.__exit__(None, None, None)
    client.store_module.reset_store()
    sys.modules.pop("app.backend", None)
