"""The weather provider chain, and the rule that keeps it honest.

Ambient is the single input every downstream number depends on: how fast an
appliance warms, how long a cooler box holds, which road a consignment takes,
which departure slot is safest. So a weather provider that returns a plausible
number when it could not actually answer does more damage than one that is
switched off — the invention propagates into a holdover margin, a route and a
disposition, carrying none of the doubt that produced it.

The rule this file enforces is therefore: **every provider fails closed.** It
returns a reading or it returns None. It never partially fills one, never
substitutes a default for a field it could not find, and never lets an
unrecognised payload through as data.

The SAWS adapters are written against documented-but-unconfirmed field names,
because the payload shapes are behind credentials that have been requested and
not yet granted. `ADAPTERS_VERIFIED` says so everywhere the module is asked.
These tests pin the failure behaviour specifically so the unverified state is
safe to ship.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib import saws                                      # noqa: E402
from coldproof_sa.lib.trip_planner import condition_for_warnings       # noqa: E402


# --- failing closed --------------------------------------------------------
def test_a_payload_with_no_temperature_yields_nothing():
    """Not 25 degC, not the last known value — nothing."""
    assert saws.adapt_current({"result": [{"humidity": 44}]}) is None
    assert saws.adapt_current({"unexpected": "shape"}) is None
    assert saws.adapt_current(None) is None
    assert saws.adapt_current([1, 2, 3]) is None


def test_a_temperature_that_is_present_is_read():
    reading = saws.adapt_current({"result": [{"temperature": 31.4,
                                              "rainfall": 0.2}]})
    assert reading["temp_c"] == pytest.approx(31.4)
    assert reading["rain_mm"] == pytest.approx(0.2)
    assert reading["source"] == "saws"
    # And it says it has not been checked against a real payload.
    assert reading["verified_adapter"] is False


def test_an_hourly_series_with_no_usable_rows_yields_nothing():
    """A partial series is worse than none: the gaps are invisible downstream."""
    assert saws.adapt_hourly({"data": [{"temperature": 20.0}]}) is None   # no ts
    assert saws.adapt_hourly({"data": [{"time": "2026-09-18T06:00"}]}) is None
    assert saws.adapt_hourly({"data": []}) is None


def test_rows_that_are_usable_are_kept_and_the_rest_dropped():
    rows = saws.adapt_hourly({"data": [
        {"time": "2026-09-18T06:00", "temperature": 18.0},
        {"time": "2026-09-18T07:00"},
        {"time": "2026-09-18T08:00", "temperature": 23.5, "rainfall": 1.0},
    ]})
    assert [r["temp_c"] for r in rows] == [18.0, 23.5]
    assert all(r["source"] == "saws" for r in rows)


def test_nothing_is_requested_without_a_complete_credential_set(monkeypatch):
    """A partial set is treated as absent.

    A request carrying a bearer token and no `x-api-key` fails at the gateway
    with an error that reads like an outage rather than like a
    misconfiguration, which is how an afternoon gets lost.
    """
    monkeypatch.setenv("SAWS_CLIENT_ID", "abc")
    monkeypatch.delenv("SAWS_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("SAWS_API_KEY", raising=False)
    assert saws.resolve_credentials() == {}
    assert saws.is_configured() is False
    assert saws.current(-29.8, 31.0) is None
    assert saws.warnings() is None


def test_the_module_reports_itself_unverified():
    status = saws.credential_status()
    assert status["adapters_verified"] is False
    assert status["required"] is False
    assert len(status["warning_events"]) == 14


def test_the_status_never_carries_a_credential():
    """The same guard the other providers are held to.

    A field whose name advertises that it holds part of a key is one careless
    log line away from being treated as one, so the status reports a
    `fingerprint` and the serialised form must not contain the words at all.
    """
    import json

    serialised = json.dumps(saws.credential_status(), default=str)
    assert "api_key" not in serialised
    assert "client_secret" not in serialised
    assert "access_token" not in serialised


# --- warnings -------------------------------------------------------------
def test_an_unrecognised_event_is_kept_and_flagged():
    """Dropping a warning the build does not understand is the opposite of
    what a warning is for."""
    rows = saws.adapt_warnings({"warnings": [
        {"event": "Extreme Heat", "area": "Vhembe"},
        {"event": "Volcanic Ash", "area": "Nowhere"},
    ]})
    assert [r["event"] for r in rows] == ["Extreme Heat", "Volcanic Ash"]
    assert rows[0]["recognised_event"] is True
    assert rows[1]["recognised_event"] is False


def test_warnings_are_split_by_what_they_actually_change():
    """Extreme Heat changes the thermal problem. Flooding changes whether the
    van arrives. One undifferentiated badge would mishandle both."""
    rows = saws.adapt_warnings({"warnings": [
        {"event": "Extreme Heat"}, {"event": "Flooding"},
    ]})
    heat, flood = rows
    assert heat["affects_cold_chain"] is True and heat["affects_transit"] is False
    assert flood["affects_transit"] is True and flood["affects_cold_chain"] is False


def test_geojson_shaped_warnings_are_read():
    rows = saws.adapt_warnings({"features": [
        {"properties": {"event": "Heat Wave", "areaDesc": "Mopani"}}]})
    assert rows[0]["event"] == "Heat Wave"
    assert rows[0]["area"] == "Mopani"


# --- warnings driving a simulation ---------------------------------------
def test_no_warning_means_the_baseline_not_a_silent_escalation():
    picked = condition_for_warnings([])
    assert picked["condition"].key == "as_forecast"
    assert picked["driven_by"] == []


def test_a_heat_warning_selects_the_heatwave_case_and_says_why():
    picked = condition_for_warnings([{"event": "Extreme Heat", "area": "Vhembe"}])
    assert picked["condition"].key == "heatwave"
    assert picked["driven_by"][0]["event"] == "Extreme Heat"
    # And it does not claim the offset came from the warning.
    assert "a warning carries a category, not a temperature anomaly" in picked["reason"]


def test_a_transit_warning_becomes_a_delay_not_a_temperature():
    """A flood does not make the cargo hotter. It makes it later."""
    picked = condition_for_warnings([{"event": "Flooding"}])
    assert picked["condition"].key == "delayed_departure"
    assert picked["condition"].ambient_offset_c == 0.0
    assert picked["condition"].extra_idle_hours > 0


def test_the_most_severe_scenario_wins_rather_than_an_average():
    """A heat wave and a flood do not combine into a moderate afternoon."""
    picked = condition_for_warnings([{"event": "Flooding"},
                                     {"event": "Extreme Heat"}])
    assert picked["condition"].key == "heatwave"
    assert len(picked["driven_by"]) == 2


def test_an_unmapped_event_does_not_change_the_scenario():
    picked = condition_for_warnings([{"event": "High Seas"}])
    assert picked["condition"].key == "as_forecast"


# --- the OpenWeatherMap forecast path -------------------------------------
#
# This path did not exist: forecasts went to Open-Meteo regardless of whether a
# key was configured, on the reasoning that Open-Meteo serves 16 days and the
# free OpenWeatherMap tier stops at 5. The concern behind that — a planner
# silently degrading to a third of its window because of which key happens to be
# set — was right. Refusing to use a configured provider at all was not the fix.
def _owm_payload(entries=40, start=1_800_000_000, step_hours=3):
    return {"list": [
        {"dt": start + i * step_hours * 3600,
         "main": {"temp": 18.0 + 8.0 * ((i % 8) / 8.0)},
         **({"rain": {"3h": 6.0}} if i == 2 else {})}
        for i in range(entries)]}


def _stub_owm(monkeypatch, payload, status=200):
    import types as _types

    from coldproof_sa.lib import weather_engine as we

    class _Resp:
        status_code = status

        def raise_for_status(self):
            if status >= 400:
                raise RuntimeError("HTTP %d" % status)

        def json(self):
            return payload

    monkeypatch.setattr(we, "requests",
                        _types.SimpleNamespace(get=lambda *a, **k: _Resp()))
    monkeypatch.setattr(we, "OPENWEATHERMAP_API_KEY", "f" * 32)
    return we


def test_three_hourly_points_become_an_hourly_series(monkeypatch):
    """The planner ranks slots an hour apart.

    Handing it 3-hourly points would make two of every three candidate
    departure hours invisible — and it would still produce a ranking, over a
    third of the times an operator can actually leave.
    """
    we = _stub_owm(monkeypatch, _owm_payload())
    rows = we._fetch_openweathermap_hourly(-29.86, 31.02, days=5)
    assert len(rows) > 100
    gaps = {round((_parse(rows[i + 1]["ts"]) - _parse(rows[i]["ts"])) / 3600.0)
            for i in range(len(rows) - 1)}
    assert gaps == {1}


def _parse(ts):
    from datetime import datetime

    return datetime.fromisoformat(ts).timestamp()


def test_every_filled_hour_says_it_was_filled(monkeypatch):
    """An interpolated hour is an estimate of a smooth curve, not a forecast
    for that hour, and the difference belongs in the data."""
    we = _stub_owm(monkeypatch, _owm_payload())
    rows = we._fetch_openweathermap_hourly(-29.86, 31.02, days=5)
    observed = [r for r in rows if r["source"] == "openweathermap"]
    filled = [r for r in rows if r["source"] == "openweathermap (interpolated)"]
    assert observed and filled
    assert len(observed) + len(filled) == len(rows)
    # Two in three hours are filled, at a 3-hourly step.
    assert len(filled) > len(observed)


def test_rain_is_not_divided_between_hours(monkeypatch):
    """4 mm in a 3-hour window does not mean 1.3 mm per hour.

    Temperature is smooth and interpolates honestly. Precipitation does not,
    so each hour carries its enclosing window's figure and nothing is invented
    between them.
    """
    we = _stub_owm(monkeypatch, _owm_payload())
    rows = we._fetch_openweathermap_hourly(-29.86, 31.02, days=5)
    wet = [r["rain_mm"] for r in rows if r["rain_mm"] > 0]
    assert wet, "the fixture's rain entry was dropped"
    assert set(wet) == {6.0}


def test_the_horizon_is_respected(monkeypatch):
    we = _stub_owm(monkeypatch, _owm_payload())
    two_days = we._fetch_openweathermap_hourly(-29.86, 31.02, days=2)
    assert 46 <= len(two_days) <= 50


def test_a_rejected_key_falls_through_rather_than_failing(monkeypatch):
    """A brand-new key can take hours to activate. That must degrade to the
    next provider, not to an error page."""
    we = _stub_owm(monkeypatch, {}, status=401)
    assert we._fetch_openweathermap_hourly(-29.86, 31.02, days=5) is None


def test_too_few_points_yields_nothing(monkeypatch):
    """A one-point 'series' is not a series."""
    we = _stub_owm(monkeypatch, _owm_payload(entries=1))
    assert we._fetch_openweathermap_hourly(-29.86, 31.02, days=5) is None


def test_the_summary_counts_filled_hours_rather_than_listing_them():
    """"openweathermap+openweathermap (interpolated)" says both appear. It does
    not say two in three hours were filled, which is the thing worth knowing
    before ranking departures an hour apart."""
    from coldproof_sa.lib.weather_engine import forecast_summary

    rows = [{"ts": "t%d" % i, "temp_c": 20.0, "rain_mm": 0.0,
             "source": "openweathermap" if i % 3 == 0
             else "openweathermap (interpolated)"} for i in range(24)]
    summary = forecast_summary(rows)
    assert summary["observed_hours"] == 8
    assert summary["interpolated_hours"] == 16
    assert summary["is_forecast"] is True
    assert "filled by linear interpolation" in summary["note"]


def test_a_climatology_curve_is_never_called_a_forecast():
    from coldproof_sa.lib.weather_engine import forecast_summary

    summary = forecast_summary([{"ts": "t", "temp_c": 25.0, "rain_mm": 0.0,
                                 "source": "climatology"}])
    assert summary["is_forecast"] is False
    assert "NOT A FORECAST" in summary["note"]
