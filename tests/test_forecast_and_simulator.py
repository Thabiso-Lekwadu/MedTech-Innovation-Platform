"""Forecast day selection, and the journey simulator's guarantees.

Properties (seeded, thousands of cases):
  * a forecast for day D never shows a warning that applies only to another
    day, and never drops one that reaches into D;
  * a simulated temperature excursion is never reported as within range;
  * replacing the old trip evaluation: with the road estimate and warnings
    switched off, the new evaluation equals the old one except where the
    excursion rule lifts USABLE to REVIEW, and every difference is explained.
"""
from __future__ import annotations

import random
from datetime import date, datetime, timedelta, timezone

import pytest

from coldproof_sa.lib import weather_warnings as ww
from coldproof_sa.lib.potency import EPI_PRODUCTS
from coldproof_sa.lib.routing import RouteLeg, evaluate_route
from coldproof_sa.lib.trip_planner import ConsignmentLine, evaluate_consignment

NOW = datetime(2026, 10, 6, 8, 0, tzinfo=timezone.utc)


def _warning(rng, wid):
    start = NOW + timedelta(hours=rng.uniform(-120, 400))
    end = start + timedelta(hours=rng.uniform(0.5, 96))
    row = {"id": wid, "event": "Heat Wave", "class": "hot",
           "start_time": start.isoformat(), "expires": end.isoformat()}
    if rng.random() < 0.03:
        row["start_time"] = None
    if rng.random() < 0.03:
        row["expires"] = None
    return row


def _leg(hours, km=None):
    return RouteLeg(origin_id="A", destination_id="B", origin_name="A", destination_name="B",
                    distance_km=km or hours * 70, drive_hours=hours, path_nodes=[], method="estimated",
                    weighting="time", estimated=True, surface_profile={})


# --- forecast day -----------------------------------------------------------
def test_day_window_is_local_midnight_to_midnight():
    start, end = ww.day_window(date(2026, 10, 7))
    assert start == datetime(2026, 10, 6, 22, 0, tzinfo=timezone.utc)
    assert end - start == timedelta(hours=24)


def test_edges_are_strict():
    start, end = ww.day_window(date(2026, 10, 7))
    ends_at_midnight = {"start_time": (start - timedelta(hours=5)).isoformat(),
                        "expires": start.isoformat()}
    starts_at_midnight = {"start_time": end.isoformat(),
                          "expires": (end + timedelta(hours=5)).isoformat()}
    assert not ww.active_on_day(ends_at_midnight, date(2026, 10, 7))
    assert not ww.active_on_day(starts_at_midnight, date(2026, 10, 7))


def test_day_status_says_not_issued_yet_rather_than_none():
    rows = [{"id": 1, "start_time": NOW.isoformat(), "expires": (NOW + timedelta(hours=30)).isoformat()}]
    far = date(2026, 10, 15)
    st = ww.day_status(rows, [], far, now=NOW)
    assert st["state"] == "none_issued_yet" and "not the same as no warnings" in st["note"]
    assert ww.day_status(rows, rows, date(2026, 10, 6), now=NOW)["state"] == "issued"
    assert ww.day_status(rows, [], date(2026, 10, 6), now=NOW)["state"] == "none_in_force"
    assert ww.day_status(rows, [], date(2026, 10, 1), now=NOW)["state"] == "none_recorded"


def test_property_forecast_for_day_never_shows_another_days_warning():
    rng = random.Random(42)
    checks = 0
    for _ in range(400):
        rows = [_warning(rng, i) for i in range(rng.randint(0, 20))]
        day = (NOW + timedelta(days=rng.randint(-6, 16))).date()
        start, end = ww.day_window(day)
        picked = ww.warnings_for_day(rows, day)
        ids = {r["id"] for r in picked}
        for r in rows:
            w_start, w_end = ww.window_of(r)
            reaches = (w_start is None or w_start < end) and (w_end is None or w_end > start)
            assert (r["id"] in ids) == reaches, (r, day)
            checks += 1
    assert checks > 2000


# --- excursions -------------------------------------------------------------
def test_short_hot_trip_is_review_not_within_specification():
    """The potency model alone rated this USABLE ('within_specification')."""
    leg = _leg(2.0)
    line = ConsignmentLine("hexavalent_dtp_hepb_hib_ipv", doses=10)
    old = evaluate_route(leg, line.product, ambient_c=44.0, idle_hours=3.0, active_cooling=True)
    new = evaluate_consignment(leg, [line], ambient_c=44.0, idle_hours=3.0)
    assert old["peak_temp_c"] > 8.0 and old["disposition"] == "usable"
    ln = new["lines"][0]
    assert ln["excursion"] and not ln["within_range"]
    assert ln["disposition"] == "review" and ln["reason"] == "temperature_excursion"
    assert ln["potency_verdict"]["disposition"] == "usable"


@pytest.mark.parametrize("seed", [5])
def test_property_excursion_never_reported_within_range(seed):
    rng = random.Random(seed)
    products = list(EPI_PRODUCTS)
    excursions = 0
    for _ in range(1500):
        leg = _leg(rng.uniform(0.2, 8.0))
        keys = rng.sample(products, rng.randint(1, 3))
        lines = [ConsignmentLine(k, doses=10) for k in keys]
        out = evaluate_consignment(leg, lines, ambient_c=rng.uniform(-12, 48),
                                   idle_hours=rng.uniform(0, 6),
                                   active_cooling=rng.random() < 0.6)
        for ln in out["lines"]:
            lo, hi = ln["storage_window_c"]
            outside = ln["peak_temp_c"] > hi or ln["min_temp_c"] < lo
            if outside:
                excursions += 1
                assert ln["within_range"] is False
                assert ln["disposition"] != "usable"
            else:
                assert ln["within_range"] is True
    assert excursions > 100


# --- old vs new ---------------------------------------------------------------
def test_old_vs_new_trip_evaluation_on_random_inputs():
    """Old: per product, `evaluate_route` (what evaluate_consignment returned
    before). New: `evaluate_consignment` with the excursion rule. They must
    agree on every number; the disposition may differ ONLY by USABLE -> REVIEW
    on a line that left its window, which is the intended change."""
    rng = random.Random(9)
    products = list(EPI_PRODUCTS)
    differences = {"usable->review on excursion": 0}
    for _ in range(1500):
        leg = _leg(rng.uniform(0.2, 8.0))
        key = rng.choice(products)
        ambient, idle, cooling = rng.uniform(-12, 48), rng.uniform(0, 6), rng.random() < 0.6
        line = ConsignmentLine(key, doses=10)
        old = evaluate_route(leg, line.product, ambient_c=ambient, idle_hours=idle,
                             active_cooling=cooling)
        new = evaluate_consignment(leg, [line], ambient_c=ambient, idle_hours=idle,
                                   active_cooling=cooling)["lines"][0]
        for k in ("arrival_temp_c", "peak_temp_c", "min_temp_c"):
            assert new[k] == old[k]
        if new["disposition"] != old["disposition"]:
            assert old["disposition"] == "usable" and new["disposition"] == "review"
            assert new["excursion"]
            differences["usable->review on excursion"] += 1
    assert differences["usable->review on excursion"] > 0
