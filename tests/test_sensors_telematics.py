"""Sensor capability and live telematics.

The sensor tests are about one claim: a probe that cannot measure below 0 degC
must never be allowed to support "no freeze excursion". Freezing destroys
adjuvanted vaccine irreversibly and a VVM shows nothing, so if this check is
wrong the whole system certifies destroyed stock as usable — and does it
confidently, which is worse.

The telematics tests are about the other half: a position is only useful once it
is measured against a plan.
"""
from __future__ import annotations

import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from coldproof_sa.lib.potency import EPI_PRODUCTS, ExposureState  # noqa: E402
from coldproof_sa.lib.sensors import (  # noqa: E402
    PQS_ACCURACY_REQUIREMENT_C,
    SENSORS,
    assess_sensor,
    get_sensor,
    qualify_verdict,
)
from coldproof_sa.lib.telematics import (  # noqa: E402
    ON_ROUTE_TOLERANCE_KM,
    Position,
    PositionTrack,
    fields_from_body,
    haversine_km,
    locate_on_route,
    parse_osmand,
    progress_report,
)

HEXA = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]      # freeze-sensitive
MR = EPI_PRODUCTS["measles_rubella"]                    # freeze-tolerant


# --- sensor capability -----------------------------------------------------
def test_the_dht11_cannot_detect_freezing():
    """A genuine 0–50 degC part. This is the fact the whole module exists for."""
    assert SENSORS["dht11"].can_detect_freezing is False
    assert SENSORS["dht11"].min_c == 0.0


def test_the_dht22_is_not_a_dht11_and_does_cover_freezing():
    """Regression guard on a real error this codebase carried for several
    revisions: the DHT22/AM2302 was listed as a 0–50 degC part, which is the
    DHT11's range, and every DHT22-fed appliance was wrongly marked
    freeze-blind. The AM2302 datasheet says -40 to +80 degC at +/-0.5 degC.
    If someone "tidies" these numbers from memory again, this fails."""
    spec = SENSORS["dht22"]
    assert spec.min_c == -40.0
    assert spec.max_c == 80.0
    assert spec.accuracy_c == 0.5
    assert spec.resolution_c == 0.1
    assert spec.can_detect_freezing is True
    assert spec.meets_pqs_accuracy is True
    assert spec.covers(-5.0, 45.0)


def test_a_dht22_fed_freeze_sensitive_asset_is_not_downgraded():
    """The consequence of the fix above: a clean run on a part that CAN see
    freezing is passed, not held at `review`."""
    state = ExposureState(product=HEXA)
    state.observe_series([5.0] * 48, interval_hours=1.0)
    assessment = assess_sensor("dht22", HEXA, probe_origin="hardware")
    assert assessment.freeze_detection == "covered"
    qualified = qualify_verdict(state.verdict(), assessment)
    assert qualified["status"] == "usable"
    assert qualified["downgraded_by_sensor"] is False


def test_the_recommended_parts_cover_both_sides():
    for key in ("tmp117", "sht4x", "ds18b20"):
        spec = SENSORS[key]
        assert spec.can_detect_freezing, key
        assert spec.meets_pqs_accuracy, key
        assert spec.covers(-5.0, 45.0), key


def test_dht11_fails_on_accuracy_as_well_as_range():
    """±2 degC against a 6 degC window cannot police the upper bound either."""
    assert SENSORS["dht11"].accuracy_c > PQS_ACCURACY_REQUIREMENT_C
    assessment = assess_sensor("dht11", HEXA, probe_origin="hardware")
    assert assessment.adequacy == "inadequate"
    assert any("Accuracy" in f for f in assessment.findings)


def test_an_unknown_probe_gets_no_benefit_of_the_doubt():
    """Silence is not a capability."""
    spec = get_sensor("some-unlabelled-thermistor")
    assert spec.can_detect_freezing is False
    assert spec.meets_pqs_accuracy is False
    assert "not in the capability registry" in spec.note


def test_sensor_lookup_is_forgiving_about_spelling():
    for spelling in ("TMP117", "tmp-117", " TMP 117 "):
        assert get_sensor(spelling).key == "tmp117"


def test_a_freeze_blind_probe_downgrades_a_clean_verdict():
    """The central check. A clean run measured by an instrument that cannot see
    the failure mode is UNVERIFIED, not passed."""
    state = ExposureState(product=HEXA)
    state.observe_series([5.0] * 48, interval_hours=1.0)
    verdict = state.verdict()
    assert verdict["status"] == "usable"

    assessment = assess_sensor("dht11", HEXA, probe_origin="hardware")
    qualified = qualify_verdict(verdict, assessment)
    assert qualified["status"] == "review"
    assert qualified["reason"] == "freeze_detection_unavailable"
    assert qualified["downgraded_by_sensor"] is True
    assert "cannot measure below 0" in qualified["detail"]


def test_a_capable_probe_leaves_a_clean_verdict_alone():
    state = ExposureState(product=HEXA)
    state.observe_series([5.0] * 48, interval_hours=1.0)
    assessment = assess_sensor("tmp117", HEXA, probe_origin="hardware")
    qualified = qualify_verdict(state.verdict(), assessment)
    assert qualified["status"] == "usable"
    assert qualified["downgraded_by_sensor"] is False
    assert qualified["freeze_detection"] == "covered"


def test_a_freeze_tolerant_product_is_not_downgraded_for_freeze_blindness():
    """Measles-rubella survives freezing, so a 0 degC floor is a limitation, not
    a disqualification. Being unforgiving is not the same as being indiscriminate.

    Uses the DHT11, which is genuinely freeze-blind. (The DHT22 reads to
    -40 degC — see test_the_dht22_is_not_a_dht11_and_does_cover_freezing.)"""
    state = ExposureState(product=MR)
    state.observe_series([5.0] * 48, interval_hours=1.0)
    assessment = assess_sensor("dht11", MR, probe_origin="hardware")
    qualified = qualify_verdict(state.verdict(), assessment)
    assert qualified["status"] == "usable"
    assert qualified["downgraded_by_sensor"] is False
    assert assessment.freeze_detection == "blind"


def test_a_downgrade_never_rescues_a_discard():
    """Qualification only ever holds a verdict back. A destroyed consignment
    cannot be talked up by a better instrument."""
    state = ExposureState(product=HEXA)
    state.observe(-2.0, hours=1.0)
    assert state.verdict()["status"] == "discard"
    for key in ("dht22", "tmp117"):
        qualified = qualify_verdict(state.verdict(),
                                    assess_sensor(key, HEXA, "hardware"))
        assert qualified["status"] == "discard"


def test_a_simulated_feed_is_never_an_instrument():
    for origin in ("local_sim", "wokwi", "simulator"):
        assessment = assess_sensor("tmp117", HEXA, probe_origin=origin)
        assert assessment.freeze_detection == "simulated"
        assert assessment.adequacy == "inadequate"
        assert "not a measurement" in assessment.headline() or \
               "not a measurement" in " ".join(assessment.findings)


def test_no_shipped_sensor_claims_verified_calibration():
    """A datasheet is a promise. Nothing here has been checked against a
    reference in this installation, and the field must say so."""
    assert all(not spec.verified for spec in SENSORS.values())


# --- telematics ------------------------------------------------------------
def straight_route(n: int = 40) -> list:
    """A synthetic leg: Durban to Jozini, roughly north-east."""
    return [[31.02 + 0.026 * i, -29.86 + 0.06 * i] for i in range(n)]


def test_a_fix_on_the_route_reports_progress_not_just_a_dot():
    route = straight_route()
    midpoint = route[len(route) // 2]
    located = locate_on_route(midpoint[0], midpoint[1], route)
    assert located["on_route"] is True
    assert located["off_route_km"] < 0.1
    assert 0.45 < located["fraction"] < 0.55
    assert located["remaining_km"] == pytest.approx(
        located["route_length_km"] - located["along_km"], abs=0.05)


def test_a_vehicle_on_a_different_road_is_flagged_not_snapped():
    """Snapping a 40 km deviation onto the plan would report smooth progress
    while the van drives somewhere else entirely."""
    route = straight_route()
    located = locate_on_route(route[20][0] + 0.45, route[20][1], route)
    assert located["off_route_km"] > ON_ROUTE_TOLERANCE_KM
    assert located["on_route"] is False


def test_progress_reports_an_eta_from_observed_speed():
    route = straight_route()
    track = PositionTrack("VAN-01")
    base = 1_780_000_000.0
    for i, point in enumerate(route[:10]):
        track.add(Position("VAN-01", point[0], point[1],
                           measured_epoch=base + i * 600, source="traccar"))
    report = progress_report(track, route, planned_hours=6.0)
    assert report["available"] is True
    assert report["observed_speed_kmh"] > 0
    assert report["eta_hours"] is not None
    assert report["fraction"] < 0.3


def test_out_of_order_fixes_do_not_corrupt_the_track():
    """A phone buffering through a dead spot delivers late. Sorted by
    MEASUREMENT time, the track stays monotonic and the derived speed sane."""
    route = straight_route()
    track = PositionTrack("VAN-02")
    base = 1_780_000_000.0
    order = [0, 3, 1, 4, 2, 5]
    for i in order:
        track.add(Position("VAN-02", route[i][0], route[i][1],
                           measured_epoch=base + i * 600, source="traccar"))
    stamps = [p.measured_epoch for p in track.fixes]
    assert stamps == sorted(stamps)
    assert track.observed_speed_kmh() > 0


def test_the_cargo_gap_against_plan_is_reported():
    """The number that is useful hours before arrival."""
    route = straight_route()
    trace = [{"fraction_of_drive": i / 10, "temp_c": 4.0 + 0.3 * i, "hours": i * 0.5}
             for i in range(11)]
    track = PositionTrack("VAN-03")
    track.add(Position("VAN-03", route[20][0], route[20][1],
                       measured_epoch=1_780_000_000.0, source="traccar"))
    report = progress_report(track, route, trace=trace, planned_hours=5.0,
                             observed_temp_c=11.0)
    assert report["temp_gap_c"] > 3.0
    assert "WARMER than planned" in report["cargo_note"]


def test_a_cold_running_cargo_is_called_out_as_the_dangerous_direction():
    route = straight_route()
    trace = [{"fraction_of_drive": i / 10, "temp_c": 6.0, "hours": i * 0.5}
             for i in range(11)]
    track = PositionTrack("VAN-04")
    track.add(Position("VAN-04", route[10][0], route[10][1],
                       measured_epoch=1_780_000_000.0, source="traccar"))
    report = progress_report(track, route, trace=trace, observed_temp_c=1.5)
    assert report["temp_gap_c"] < -1.5
    assert "COLDER" in report["cargo_note"]


def test_progress_says_so_plainly_when_there_is_no_fix():
    assert progress_report(PositionTrack("VAN-05"), straight_route())["available"] is False


# --- the OsmAnd protocol ---------------------------------------------------
def test_speed_is_converted_from_knots():
    """Traccar reports knots. Treating them as km/h overstates every speed by
    85% and makes a late consignment look on time."""
    parsed = parse_osmand({"id": "phone1", "lat": "-29.86", "lon": "31.02",
                           "speed": "54.0"})
    assert parsed["speed_kmh"] == pytest.approx(54.0 * 1.852, abs=0.01)
    assert parsed["speed_kmh"] > 99.0


def test_millisecond_timestamps_are_recognised():
    seconds = parse_osmand({"timestamp": "1780000000"})["measured_epoch"]
    millis = parse_osmand({"timestamp": "1780000000000"})["measured_epoch"]
    assert seconds == millis == 1_780_000_000.0


def test_missing_fields_are_none_not_zero():
    """A missing speed is not a stationary vehicle."""
    parsed = parse_osmand({"id": "phone1", "lat": "-29.86", "lon": "31.02"})
    assert parsed["speed_kmh"] is None
    assert parsed["battery_pct"] is None
    assert parsed["temperature_c"] is None


def test_a_ping_can_carry_cargo_temperature_alongside_the_fix():
    parsed = parse_osmand({"id": "phone1", "lat": "-29.86", "lon": "31.02",
                           "temperature": "6.4", "humidity": "51"})
    assert parsed["temperature_c"] == 6.4
    assert parsed["humidity_pct"] == 51.0


def test_haversine_matches_a_known_distance():
    """Durban to Johannesburg is about 500 km great-circle."""
    km = haversine_km(31.0218, -29.8587, 28.0473, -26.2041)
    assert 490 < km < 510


def test_a_stale_fix_is_not_a_live_position():
    old = Position("VAN-06", 31.0, -29.8, measured_epoch=1.0, source="traccar")
    assert old.is_fresh is False
    assert old.is_gps is True
    assert Position("VAN-06", 31.0, -29.8, source="local_sim").is_gps is False


# --- credentials -----------------------------------------------------------
# A key that is present but rejected is the failure worth catching; "configured:
# true" hides it. These tests cover the RESOLUTION path only — the live probe is
# a network call and the suite does not make those.
def test_a_key_in_credentials_yml_is_actually_used():
    """The gap this closes: the Kedro hook injected conf/local/credentials.yml
    into the environment during `kedro run`, but the FastAPI service never runs
    that hook — so a key placed there worked for the pipeline and was silently
    ignored by the API, which fell back to Open-Meteo without telling anyone."""
    import importlib
    import tempfile
    from pathlib import Path as _Path

    from coldproof_sa.lib import weather_engine

    original = _Path("conf/local/credentials.yml")
    backup = original.read_text(encoding="utf-8") if original.exists() else None
    try:
        original.parent.mkdir(parents=True, exist_ok=True)
        original.write_text('openweathermap:\n  api_key: "k" \n', encoding="utf-8")
        key, path = weather_engine._key_from_credentials_file()
        assert key == "k"
        assert "credentials.yml" in path
    finally:
        if backup is None:
            original.unlink(missing_ok=True)
        else:
            original.write_text(backup, encoding="utf-8")


def test_placeholders_are_never_treated_as_keys():
    from coldproof_sa.lib.weather_engine import _is_placeholder

    for value in ("", "your-openweathermap-key-here", "PASTE_KEY", "xxx",
                  "<your key>", "changeme"):
        assert _is_placeholder(value), value
    assert not _is_placeholder("1234567890abcdef1234567890abcdef")


def test_the_status_report_never_returns_the_key():
    """It reports a fingerprint — enough to tell two keys apart, not enough to
    use one."""
    from coldproof_sa.lib import weather_engine

    status = weather_engine.credential_status()
    fingerprint = status["openweathermap"]["fingerprint"]
    if weather_engine.OPENWEATHERMAP_API_KEY:
        assert weather_engine.OPENWEATHERMAP_API_KEY not in str(fingerprint)
        assert fingerprint.startswith("…")
    assert "api_key" not in json_dumps_safe(status)


def json_dumps_safe(obj) -> str:
    import json

    return json.dumps(obj, default=str)


def test_the_system_works_with_no_weather_key_at_all():
    """The weather layer must never be a single point of failure: no key means
    Open-Meteo, not an outage."""
    from coldproof_sa.lib import weather_engine

    assert weather_engine.ACTIVE_PROVIDER in ("openweathermap", "open-meteo")
    if not weather_engine.WEATHER_KEY_CONFIGURED:
        assert weather_engine.ACTIVE_PROVIDER == "open-meteo"


# --- where a client actually puts the fields --------------------------------
#
# `parse_osmand` normalises fields once they are in hand. Getting them in hand
# was the untested half, and it is where the endpoint broke: Traccar Client
# POSTs a urlencoded body, the endpoint read it with Starlette's
# `request.form()`, and `request.form()` refuses to run at all unless
# `python-multipart` is installed. On a machine without that package every ping
# came back 422 while the log talked about a multipart library, which points at
# a missing dependency instead of at a body three lines of `urllib` could read.
#
# `fields_from_body` is stdlib only for exactly that reason, and these tests
# hold it there.
_PING = ("id=77829362&timestamp=1789000000&lat=-26.2041&lon=28.0473"
         "&speed=12.5&bearing=90&altitude=1750&accuracy=8&batt=87")


def test_a_urlencoded_body_is_read_without_a_form_parser():
    """The shape Traccar Client actually sends."""
    fields, how = fields_from_body(_PING.encode(),
                                   "application/x-www-form-urlencoded")
    assert how == "urlencoded"
    assert fields["id"] == "77829362"
    assert fields["lat"] == "-26.2041" and fields["lon"] == "28.0473"


def test_a_urlencoded_body_with_no_content_type_is_still_read():
    """Some clients send the body and no header. Refusing that would be
    correct and useless."""
    fields, how = fields_from_body(_PING.encode(), "")
    assert how == "urlencoded"
    assert fields["lat"] == "-26.2041"


def test_a_json_body_is_read_whether_or_not_it_is_declared():
    declared, how_a = fields_from_body(b'{"id":"p1","lat":-26.2,"lon":28.0}',
                                       "application/json")
    sniffed, how_b = fields_from_body(b'{"id":"p1","lat":-26.2,"lon":28.0}', "")
    assert how_a == how_b == "json"
    assert declared == sniffed
    assert declared["id"] == "p1"


def test_the_fields_survive_the_round_trip_into_a_position():
    """The body reader and the field parser have to agree, including the knots
    conversion: 12.5 knots is 23.15 km/h, not 12.5 km/h."""
    fields, _ = fields_from_body(_PING.encode(),
                                 "application/x-www-form-urlencoded")
    parsed = parse_osmand(fields)
    assert parsed["device_id"] == "77829362"
    assert parsed["lat"] == pytest.approx(-26.2041)
    assert parsed["lon"] == pytest.approx(28.0473)
    assert parsed["speed_kmh"] == pytest.approx(12.5 * 1.852, rel=1e-3)
    assert parsed["bearing_deg"] == pytest.approx(90.0)


def test_an_empty_body_says_so_rather_than_failing_vaguely():
    fields, how = fields_from_body(b"", "application/x-www-form-urlencoded")
    assert fields == {}
    assert how == "empty"


def test_multipart_is_named_as_needing_a_parser_not_guessed_at():
    """No OsmAnd client sends multipart, so it stays a courtesy. What matters
    is that it is reported and not silently read as something else."""
    fields, how = fields_from_body(b"--b\r\n", "multipart/form-data; boundary=b")
    assert fields == {}
    assert "multipart" in how and "parser" in how


def test_a_body_that_is_none_of_these_is_reported_as_unrecognised():
    fields, how = fields_from_body(b"hello", "text/plain")
    assert fields == {}
    assert how == "an unrecognised body"


def test_broken_json_is_reported_as_broken_json():
    """So the error names the body, not the endpoint."""
    fields, how = fields_from_body(b'{"lat": }', "application/json")
    assert fields == {}
    assert "JSON" in how or "json" in how
