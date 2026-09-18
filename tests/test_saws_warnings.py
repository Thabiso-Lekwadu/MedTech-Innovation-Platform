"""SAWS weather warnings: the AfriGIS payload, what it means, where and when.

Written against the published `weather-warnings` v1.0.0 OpenAPI description,
before live credentials exist. The example record below is the one AfriGIS
publishes for both `/v1/feed` and `/v1/history`, verbatim.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib import saws                                    # noqa: E402
from coldproof_sa.lib import weather_warnings as ww                  # noqa: E402
from coldproof_sa.lib.facilities import Facility                     # noqa: E402
from coldproof_sa.lib.routing import RouteLeg                        # noqa: E402
from coldproof_sa.lib.trip_planner import (                          # noqa: E402
    ConsignmentLine, condition_for_warnings, plan_departures, plan_summary)

PUBLISHED_EXAMPLE = {
    "code": 200,
    "result": [{
        "id": 58800,
        "sent": "2020-12-31T07:15:28Z",
        "messageType": "Update",
        "event": "Disruptive Rain",
        "alertType": "Warning Level 2",
        "certainty": "Observed",
        "description": "Flooding of low lying areas and bridges may be possible. "
                       "Wet roads, pooling and poor visibility is expected over "
                       "main roads such as the N3, N1 and N12, which may lead to "
                       "increased accidents and heavier than normal traffic.\n",
        "expires": "2021-01-01T21:59:59Z",
        "instruction": "If possible stay indoors and off the roads.",
        "startTime": "2021-01-01T13:00:00Z",
        "urgency": "Future",
        "affectedAreas": [{"province": "FS",
                           "area": "Ventersdorp/Tlokwe - Potch / Potchefstroom"}],
    }],
    "source": "weather-issued-alerts.api.feed.get",
}
FIXTURE = ROOT / "data" / "01_raw" / "weather" / "saws_warnings_sample.json"
UTC = timezone.utc


@pytest.fixture(autouse=True)
def _no_saws_credentials(monkeypatch):
    for name in ("SAWS_CLIENT_ID", "SAWS_CLIENT_SECRET", "SAWS_API_KEY",
                 "SAWS_WARNINGS_FIXTURE", "SAWS_PRODUCTS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(saws, "_from_credentials_file", lambda: ({}, ""))


# --- the adapter, on the published payload ---------------------------------
def test_the_published_example_is_read_in_full():
    (row,) = saws.adapt_warnings(PUBLISHED_EXAMPLE)
    assert row["id"] == 58800
    assert row["event"] == "Disruptive Rain"
    assert row["level"] == 2 and row["colour"] == "yellow"
    assert row["alert_kind"] == "warning"
    assert row["message_type"] == "Update"
    assert row["certainty"] == "Observed" and row["urgency"] == "Future"
    assert row["start_time"] == "2021-01-01T13:00:00Z"
    assert row["expires"] == "2021-01-01T21:59:59Z"
    assert row["provinces"] == ["Free State"]
    assert row["affected_areas"][0]["area"].startswith("Ventersdorp")
    assert row["instruction"].startswith("If possible")
    assert row["simulated"] is False and row["source"] == "saws"


def test_an_impact_based_name_is_classified_not_dropped():
    """"Disruptive Rain" is not one of the fourteen headline names, and it is
    the name SAWS actually sends. It must still mean "the road"."""
    (row,) = saws.adapt_warnings(PUBLISHED_EXAMPLE)
    assert row["recognised_event"] is True
    assert row["class"] == "road"
    assert row["affects_transit"] is True and row["affects_cold_chain"] is False


def test_an_error_body_is_not_read_as_an_empty_feed():
    assert saws.adapt_warnings({"code": 401, "message": "Unauthorized"}) is None


@pytest.mark.parametrize("event,klass", [
    ("Extreme Heat", "hot"), ("Heat Wave", "hot"), ("High Discomfort", "warm"),
    ("Fire Danger", "warm"), ("Extreme Cold", "cold"), ("Flooding", "road"),
    ("Heavy Rain", "road"), ("Disruptive Snow", "road"),
    ("Severe Thunderstorms", "road"), ("Damaging Winds", "road"),
    ("Sand Dust Storms", "road"), ("Adverse Cyclonic Conditions", "road"),
    ("High Seas", "marine"), ("Damaging Waves", "marine"),
    ("Weather Advisory", "advisory"), ("Volcanic Ash", "unrecognised"),
])
def test_every_published_event_has_a_class(event, klass):
    assert ww.classify_event(event)["class"] == klass


@pytest.mark.parametrize("alert,level,colour", [
    ("Warning Level 1", 1, "yellow"), ("Warning Level 4", 4, "yellow"),
    ("Warning Level 5", 5, "orange"), ("Warning Level 8", 8, "orange"),
    ("Warning Level 9", 9, "red"), ("Watch", None, None), ("", None, None),
])
def test_levels_are_parsed_never_invented(alert, level, colour):
    assert ww.parse_level(alert) == level
    assert ww.colour_band(ww.parse_level(alert)) == colour


# --- request parameters ----------------------------------------------------
def _configured(monkeypatch, captured):
    monkeypatch.setenv("SAWS_CLIENT_ID", "id")
    monkeypatch.setenv("SAWS_CLIENT_SECRET", "secret")
    monkeypatch.setenv("SAWS_API_KEY", "key")

    def fake_get(path, params):
        captured.append((path, dict(params)))
        return PUBLISHED_EXAMPLE
    monkeypatch.setattr(saws, "_get", fake_get)


def test_the_feed_sends_timeLastRequest_clamped_to_yesterday(monkeypatch):
    captured = []
    _configured(monkeypatch, captured)
    saws.warnings(since="2016-08-21T00:00:00Z")
    path, params = captured[-1]
    assert path == "/weather-warnings/v1/feed"
    floor = (datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
             - timedelta(days=1))
    assert params["timeLastRequest"] == floor.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    assert "lat" not in params and "since" not in params


def test_history_sends_startTime_and_endTime(monkeypatch):
    captured = []
    _configured(monkeypatch, captured)
    saws.warnings(start="2026-09-01T00:00:00Z", end="2026-09-10T00:00:00Z")
    path, params = captured[-1]
    assert path == "/weather-warnings/v1/history"
    assert params == {"startTime": "2026-09-01T00:00:00.000Z",
                      "endTime": "2026-09-10T00:00:00.000Z"}


def test_history_over_31_days_is_refused_before_the_gateway(monkeypatch):
    captured = []
    _configured(monkeypatch, captured)
    assert saws.warnings(start="2026-07-01T00:00:00Z",
                         end="2026-08-15T00:00:00Z") is None
    assert captured == []


def test_a_warnings_only_account_never_calls_the_forecast(monkeypatch):
    captured = []
    _configured(monkeypatch, captured)
    assert saws.products() == frozenset({"warnings"})
    assert saws.current(-29.0, 30.0) is None
    assert saws.hourly(-29.0, 30.0, 3) is None
    assert saws.forecast_enabled() is False
    assert captured == []


def test_status_reports_warnings_only_and_no_secret(monkeypatch):
    _configured(monkeypatch, [])
    monkeypatch.setenv("SAWS_CLIENT_SECRET", "s3cr3t-value-that-must-not-leak")
    monkeypatch.setenv("SAWS_API_KEY", "api-key-value-that-must-not-leak")
    status = saws.credential_status()
    assert status["warnings_enabled"] is True
    assert status["forecast_enabled"] is False
    assert status["warnings_adapter_verified"] is False
    serialised = json.dumps(status)
    assert "s3cr3t-value" not in serialised
    assert "api-key-value" not in serialised


# --- the fixture -------------------------------------------------------------
def test_fixture_warnings_are_labelled_simulated(monkeypatch):
    monkeypatch.setenv("SAWS_WARNINGS_FIXTURE", str(FIXTURE))
    rows = saws.warnings()
    assert rows and all(r["simulated"] and r["source"] == "saws_fixture"
                        for r in rows)
    # Relative times resolve to real ones around now.
    start = ww.parse_time(rows[0]["start_time"])
    assert abs((start - datetime.now(UTC)).total_seconds()) < 4 * 86400


def test_live_credentials_outrank_the_fixture(monkeypatch):
    monkeypatch.setenv("SAWS_WARNINGS_FIXTURE", str(FIXTURE))
    _configured(monkeypatch, [])
    assert saws.fixture_path() == ""
    assert all(not r["simulated"] for r in saws.warnings())


# --- what is in force ---------------------------------------------------------
def _w(**kw):
    base = {"id": 1, "sent": "2026-09-18T08:00:00Z", "message_type": "Alert",
            "event": "Heat Wave", "class": "hot", "level": 2,
            "start_time": "2026-09-19T08:00:00Z",
            "expires": "2026-09-20T18:00:00Z",
            "affected_areas": [{"province": "KZN", "area": "Jozini"}],
            "provinces": ["KwaZulu-Natal"]}
    base.update(kw)
    return base


NOW = datetime(2026, 9, 18, 12, tzinfo=UTC)


def test_the_latest_update_wins():
    rows = ww.current_set([_w(level=2), _w(sent="2026-09-18T10:00:00Z", level=4,
                                          message_type="Update")], now=NOW)
    assert len(rows) == 1 and rows[0]["level"] == 4


def test_a_cancel_removes_the_warning():
    rows = ww.current_set([_w(), _w(sent="2026-09-18T11:00:00Z",
                                    message_type="Cancel")], now=NOW)
    assert rows == []


def test_an_expired_warning_is_not_in_force():
    assert ww.current_set([_w(expires="2026-09-18T09:00:00Z")], now=NOW) == []


# --- where ----------------------------------------------------------------------
JOZINI = Facility("CLIN-KZN-01", "Jozini Clinic (uMkhanyakude)", 32.056, -27.43,
                  province="KwaZulu-Natal", source="seed")
DURBAN = Facility("HOSP-KZN-01", "Inkosi Albert Luthuli Central Hospital",
                  30.99, -29.87, province="KwaZulu-Natal", source="seed")


def test_a_named_area_matches_by_area():
    found = ww.match_place(_w(), ww.place_for_facility(JOZINI))
    assert found["basis"] == "area"


def test_a_configured_municipality_matches_a_multi_word_area():
    warning = _w(affected_areas=[{"province": "WC", "area": "City of Cape Town"}],
                 provinces=["Western Cape"])
    place = ww.Place("DEP-WC-01", "Western Cape", True, ("City of Cape Town",), ())
    assert ww.match_place(warning, place)["basis"] == "area"
    # ...and "Cape" alone does not pull in another Cape municipality.
    other = _w(affected_areas=[{"province": "WC", "area": "Cape Agulhas"}],
               provinces=["Western Cape"])
    assert ww.match_place(other, place)["basis"] == "province"


def test_the_same_province_is_only_a_province_match():
    found = ww.match_place(_w(), ww.place_for_facility(DURBAN))
    assert found["basis"] == "province"
    assert not ww.applies(found, include_province=False)
    assert ww.applies(found, include_province=True)


def test_a_road_warning_matches_a_route_that_uses_the_named_road():
    rain = saws.adapt_warnings(PUBLISHED_EXAMPLE)[0]
    found = ww.match_route(rain, [ww.place_for_facility(JOZINI)],
                           route_roads=["N3", "R22"],
                           route_provinces=["KwaZulu-Natal"])
    assert found["basis"] == "road" and "N3" in found["detail"]


def test_a_warning_elsewhere_does_not_touch_the_route():
    rain = saws.adapt_warnings(PUBLISHED_EXAMPLE)[0]
    assert ww.match_route(rain, [ww.place_for_facility(JOZINI)],
                          route_roads=["N2"],
                          route_provinces=["KwaZulu-Natal"]) is None


# --- when, and what it does to a plan ------------------------------------------
def _leg():
    return RouteLeg(origin_id="DEP-KZN-01", destination_id="CLIN-KZN-01",
                    origin_name="Depot", destination_name="Jozini",
                    distance_km=357.0, drive_hours=4.0, path_nodes=[],
                    method="road", weighting="time", estimated=False,
                    surface_profile={})


START = datetime(2026, 9, 18, 0, tzinfo=UTC)


def _plan(warnings, cooling=False):
    return plan_departures(
        _leg(), [ConsignmentLine("hexavalent_dtp_hepb_hib_ipv", doses=100)],
        lambda moment: 22.0, start=START, days=2, slot_hours=3.0,
        active_cooling=cooling, warnings=warnings)


def test_no_warnings_leaves_the_plan_unchanged():
    assert ([s["mean_ambient_c"] for s in _plan([])]
            == [s["mean_ambient_c"] for s in _plan(None)])


def test_a_heat_warning_warms_only_the_hours_it_covers():
    heat = _w(start_time="2026-09-18T12:00:00Z", expires="2026-09-18T20:00:00Z")
    slots = {s["depart_at"][:13]: s for s in _plan([heat])}
    inside = slots["2026-09-18T13"]
    outside = slots["2026-09-19T04"]
    assert inside["mean_ambient_c"] > outside["mean_ambient_c"]
    assert inside["warnings"][0]["event"] == "Heat Wave"
    assert outside["warnings"] == []


def test_an_orange_road_warning_is_not_advised_and_ranks_after_clean_slots():
    rain = _w(event="Disruptive Rain", **{"class": "road"}, level=5,
              start_time="2026-09-18T00:00:00Z", expires="2026-09-18T12:00:00Z")
    slots = _plan([rain], cooling=True)
    blocked = [s for s in slots if s["not_advised"]]
    assert blocked, "slots under an orange road warning must be flagged"
    assert all(not s["not_advised"] for s in slots[:len(slots) - len(blocked)])
    assert blocked[0]["idle_hours"] > slots[0]["idle_hours"]
    summary = plan_summary(slots)
    assert summary["slots_not_advised"] == len(blocked)
    assert "not advised" in summary["headline"]


def test_flooding_is_not_advised_at_any_level():
    flood = _w(event="Flooding", **{"class": "road"}, level=1,
               start_time="2026-09-18T00:00:00Z", expires="2026-09-18T12:00:00Z")
    assert any(s["not_advised"] for s in _plan([flood], cooling=True))


def test_the_impact_based_rain_name_selects_the_delay_case():
    picked = condition_for_warnings([{"event": "Disruptive Rain"}])
    assert picked["condition"].key == "delayed_departure"


# --- storage ------------------------------------------------------------------
def test_a_heat_warning_raises_storage_ambient_by_its_share_of_the_outage():
    heat = _w(start_time="2026-09-18T12:00:00Z", expires="2026-09-18T14:00:00Z")
    effect = ww.storage_effect([heat], NOW, hours=4.0)
    assert effect["ambient_offset_c"] == pytest.approx(5.0)   # +10 for half
    assert effect["suggested_cause"] is None


def test_a_storm_suggests_a_distribution_fault_without_imposing_it():
    storm = _w(event="Severe Thunderstorms", **{"class": "road"})
    effect = ww.storage_effect([storm], datetime(2026, 9, 19, 10, tzinfo=UTC), 2.0)
    assert effect["suggested_cause"] == "distribution_fault"
    assert effect["ambient_offset_c"] == 0.0


def test_a_marine_warning_does_not_touch_a_slot():
    seas = _w(event="High Seas", **{"class": "marine"},
              start_time="2026-09-18T00:00:00Z", expires="2026-09-20T00:00:00Z")
    assert all(not s["warnings"] for s in _plan([seas]))


def test_a_failed_weather_request_never_logs_the_key(caplog):
    """The exception text of a failed request carries the URL, and
    OpenWeatherMap's key rides in it as `appid`."""
    import logging
    from coldproof_sa.lib import weather_engine

    with caplog.at_level(logging.WARNING, logger="coldproof_sa.lib.weather"):
        weather_engine.logger.warning(
            "failed: %s", "https://api.openweathermap.org/data/2.5/weather?"
            "lat=1&appid=0123456789abcdef0123456789abcdef&units=metric")
    assert "0123456789abcdef0123456789abcdef" not in caplog.text
    assert "appid=<redacted>" in caplog.text
