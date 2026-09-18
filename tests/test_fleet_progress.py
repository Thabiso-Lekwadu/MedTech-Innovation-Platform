"""What a live vehicle panel may and may not claim.

Every test here comes from one screenshot. A phone's last fix was nineteen
hours old and 428 km from the planned route, and the panel reported:

  * the position captioned **live**;
  * an **ETA of 2.1 hours**, in the same response that declared the plan void
    because the vehicle was not on it;
  * **two different distances** for one journey, 243 km in the map's readout
    and 328 km in its own status badge, with no way to tell which any
    percentage referred to.

None of those is a rounding error. Each is a confident statement the data does
not support, which is worse than no statement at all: a dispatcher reads "live,
arriving in two hours" and stops worrying about a van nobody has heard from
since yesterday.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.telematics import (                              # noqa: E402
    LIVE_FIX_MAX_AGE_S,
    Position,
    PositionTrack,
    progress_report,
)

# Johannesburg to Polokwane, roughly.
ROUTE = [[28.03, -26.20], [28.60, -25.40], [29.10, -24.60], [29.45, -23.90]]
ON_ROUTE = (28.60, -25.40)
BLOEMFONTEIN = (26.21, -29.09)


def _track(age_seconds: float, lon: float, lat: float,
           speed_kmh: float | None = None) -> PositionTrack:
    track = PositionTrack("77829362")
    stamp = time.time() - age_seconds
    track.fixes.append(Position(
        asset_id="77829362", lon=lon, lat=lat, speed_kmh=speed_kmh,
        bearing_deg=None, measured_epoch=stamp, received_epoch=stamp,
        source="osmand", device_id="77829362", accuracy_m=None,
        battery_pct=None))
    return track


# --- the ETA --------------------------------------------------------------
def test_a_diverted_vehicle_is_given_no_arrival_time():
    """The defect from the screenshot.

    The fallback was `planned_hours * (1 - fraction)`, so a stationary van
    hundreds of kilometres from the route was reported as arriving in 2.1
    hours: the plan's own remaining time, for a plan the same response was
    declaring no longer applicable. An ETA is a claim about arrival. Derived
    from a route the vehicle is demonstrably not on, it has no referent.
    """
    report = progress_report(_track(60, *BLOEMFONTEIN), ROUTE, planned_hours=2.1)
    assert report["on_route"] is False
    assert report["eta_hours"] is None
    assert "not on this route" in report["eta_basis"]


def test_a_stale_fix_is_given_no_arrival_time_either():
    """Where it was three hours ago does not say when it arrives."""
    report = progress_report(_track(3 * 3600, *ON_ROUTE), ROUTE, planned_hours=2.1)
    assert report["on_route"] is True
    assert report["eta_hours"] is None
    assert "too old" in report["eta_basis"]


def test_a_fresh_on_route_vehicle_does_get_one():
    report = progress_report(_track(60, *ON_ROUTE), ROUTE, planned_hours=2.1)
    assert report["eta_hours"] is not None
    assert "plan's remaining drive time" in report["eta_basis"]


def test_an_observed_speed_beats_the_plan():
    """A van doing 40 km/h on a route planned at 90 is not arriving on time,
    and the ETA has to come from what it is actually doing."""
    report = progress_report(_track(60, *ON_ROUTE, speed_kmh=40.0), ROUTE,
                             planned_hours=2.1)
    assert report["eta_basis"] == "observed speed from the track"
    assert report["eta_hours"] == pytest.approx(
        report["remaining_km"] / 40.0, rel=0.01)


# --- freshness ------------------------------------------------------------
def test_an_old_fix_is_not_live_and_says_how_old():
    report = progress_report(_track(1130 * 60, *BLOEMFONTEIN), ROUTE)
    assert report["fix_is_live"] is False
    assert report["fix_age_seconds"] == pytest.approx(1130 * 60, rel=0.01)
    assert "18.8 hours old" in report["staleness_alert"]
    # The banner is one line so it does not crowd out the numbers it is about.
    assert len(report["staleness_alert"]) < 120
    # The reason a tracker goes quiet still has to be available, because the
    # failure is silent and an old fix looks exactly like a parked vehicle. It
    # moved beside the alert rather than out of it.
    assert "without saying so" in report["staleness_detail"]


def test_a_recent_fix_is_live_and_raises_nothing():
    report = progress_report(_track(30, *ON_ROUTE), ROUTE)
    assert report["fix_is_live"] is True
    assert "staleness_alert" not in report


def test_the_freshness_boundary_is_where_it_says_it_is():
    assert progress_report(_track(LIVE_FIX_MAX_AGE_S - 30, *ON_ROUTE),
                           ROUTE)["fix_is_live"] is True
    assert progress_report(_track(LIVE_FIX_MAX_AGE_S + 30, *ON_ROUTE),
                           ROUTE)["fix_is_live"] is False


# --- the diversion itself -------------------------------------------------
def test_the_diversion_is_reported_rather_than_snapped_away():
    """The vehicle is where it is. A marker quietly pulled onto the planned
    line would show smooth progress while the van drove somewhere else."""
    report = progress_report(_track(60, *BLOEMFONTEIN), ROUTE)
    assert report["off_route_km"] > 300
    assert "not making this journey" in report["alert"]
    # The nearest point on the plan is returned so the map can draw the gap.
    assert report["nearest_lon"] and report["nearest_lat"]


def test_progress_is_measured_against_the_line_the_fix_was_projected_onto():
    report = progress_report(_track(60, *ON_ROUTE), ROUTE)
    assert 0.0 < report["fraction"] < 1.0
    assert report["along_km"] + report["remaining_km"] == pytest.approx(
        report["route_length_km"], rel=0.01)


# --- how the vehicle stands to the route ------------------------------------
#
# "471 km off route, DIVERTED" beside "893 km along the route" is two
# meaningless numbers presented as measurements. Nothing binds a phone to a
# consignment, so a phone near Bloemfontein compared against a Mbombela to
# Mthatha route is not a van that has gone astray: it is a phone that was never
# on that trip, and the reader has to be told which of the two they are looking
# at.
def test_a_vehicle_on_the_route_is_reported_as_on_the_route():
    report = progress_report(_track(30, *ON_ROUTE), ROUTE)
    assert report["route_relationship"] == "on_route"
    assert "alert" not in report


def test_a_genuine_detour_is_a_diversion_to_re_plan():
    """Off the road it should be on, but recognisably making this journey."""
    lon, lat = ON_ROUTE
    report = progress_report(_track(30, lon + 0.15, lat + 0.15), ROUTE)
    assert report["route_relationship"] == "diverted"
    assert "off the planned route" in report["alert"]
    assert "Re-plan" in report["alert"]


def test_a_vehicle_hundreds_of_kilometres_away_is_a_different_journey():
    report = progress_report(_track(30, *BLOEMFONTEIN), ROUTE)
    assert report["route_relationship"] == "different_journey"
    assert "not making this journey" in report["alert"]
    # And it is NOT called a diversion, because there is nothing to re-plan.
    assert "Re-plan" not in report["alert"]


def test_the_two_states_are_split_where_the_constant_says():
    from coldproof_sa.lib.telematics import DIFFERENT_JOURNEY_KM
    assert 2.0 < DIFFERENT_JOURNEY_KM < 100.0, (
        "past any real detour, short of a different journey")
