"""Unit tests for ColdProof SA. Run: python -m pytest tests/ -q"""
from __future__ import annotations

import json
import math
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from coldproof_sa.lib.custody_record import CustodyChain, pseudonymise
from coldproof_sa.lib.potency import (
    EPI_PRODUCTS,
    ExposureState,
    ProductProfile,
    mean_kinetic_temperature_c,
)
from coldproof_sa.lib.storage_risk import (
    FridgeThermalProfile,
    InterruptionWindow,
    simulate_storage_interruption,
    triage_assets,
)


# --- potency ---------------------------------------------------------------
def test_mkt_equals_temperature_for_isothermal_trace():
    assert mean_kinetic_temperature_c([5.0] * 50) == pytest.approx(5.0, abs=1e-9)


def test_mkt_exceeds_arithmetic_mean_when_excursions_present():
    trace = [3.0] * 20 + [23.0, 23.0, 3.0, 3.0]
    assert mean_kinetic_temperature_c(trace) > float(np.mean(trace))


def test_mkt_rejects_empty_and_mismatched_weights():
    with pytest.raises(ValueError):
        mean_kinetic_temperature_c([])
    with pytest.raises(ValueError):
        mean_kinetic_temperature_c([5.0, 6.0], weights_hours=[1.0])


def test_freeze_is_irreversible_and_total_for_adjuvanted_product():
    hexa = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    st = ExposureState(product=hexa)
    st.observe(-2.0, hours=1.0)
    assert st.freeze_event is True
    assert st.verdict()["status"] == "discard"
    # Returning to spec must NOT rehabilitate the consignment.
    st.observe_series([5.0] * 48, interval_hours=1.0)
    assert st.freeze_event is True
    assert st.verdict()["reason"] == "freeze_excursion"


def test_freeze_tolerant_product_survives_the_same_excursion():
    st = ExposureState(product=EPI_PRODUCTS["measles_rubella"])
    st.observe(-2.0, hours=1.0)
    assert st.freeze_event is False
    assert st.verdict()["status"] == "usable"


def test_brief_dip_below_freezing_does_not_trip_on_sensor_noise():
    """A 5-minute dip is below the 15-minute dwell threshold."""
    st = ExposureState(product=EPI_PRODUCTS["hepatitis_b"])
    st.observe(-1.0, hours=5.0 / 60.0)
    assert st.freeze_event is False


def test_heat_budget_reaches_endpoint_at_the_vvm_definition():
    """A VVM7 product held at 37 degC for 7 days must sit at ~100% of budget."""
    p = ProductProfile(name="vvm7_test", vvm_days_at_37c=7.0, freeze_sensitive=False)
    st = ExposureState(product=p)
    st.observe(37.0, hours=7 * 24)
    assert st.vvm_budget_used_fraction == pytest.approx(1.0, rel=1e-6)
    assert st.verdict()["status"] == "discard"


def test_heat_accrues_nothing_inside_the_label_window():
    st = ExposureState(product=EPI_PRODUCTS["hepatitis_b"])
    st.observe_series([5.0] * 100, interval_hours=1.0)
    assert st.heat_dose_equiv_hours_37c == pytest.approx(0.0)
    assert st.verdict()["status"] == "usable"


def test_exposure_is_cumulative_across_episodes():
    """Budget must carry across legs -- the depot leg is not forgotten."""
    st = ExposureState(product=EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"])
    st.observe(20.0, hours=4.0)
    first = st.vvm_budget_used_fraction
    st.observe(20.0, hours=4.0)
    assert st.vvm_budget_used_fraction == pytest.approx(2 * first, rel=1e-9)


def test_q10_is_positive_and_greater_than_one():
    q = EPI_PRODUCTS["hepatitis_b"].q10_at(5.0)
    assert q > 1.0


# --- storage risk ----------------------------------------------------------
def test_decay_constant_recovered_from_noisy_trace():
    rng = np.random.default_rng(3)
    true_k, ambient, interval = 0.9, 30.0, 1.0 / 12
    t = np.arange(0, 4.0, interval)
    trace = ambient + (4.0 - ambient) * np.exp(-true_k * t) + rng.normal(0, 0.1, t.size)
    prof = FridgeThermalProfile.fit_decay_constant("T", trace, interval, ambient)
    assert prof.k_per_hour == pytest.approx(true_k, rel=0.10)
    assert prof.fit_r_squared > 0.95


def test_fit_rejects_traces_it_cannot_support():
    with pytest.raises(ValueError):
        FridgeThermalProfile.fit_decay_constant("T", [4.0, 5.0], 0.1, 30.0)
    with pytest.raises(ValueError):
        # ambient below the start temperature is not a warming curve
        FridgeThermalProfile.fit_decay_constant("T", [20.0] * 10, 0.1, 5.0)


def test_no_breach_when_ambient_is_below_the_threshold():
    f = FridgeThermalProfile("cool-room", k_per_hour=1.0)
    assert f.time_to_threshold_hours(start_c=5.0, ambient_c=7.0, threshold_c=8.0) is None


def test_time_to_threshold_matches_the_closed_form():
    f = FridgeThermalProfile("x", k_per_hour=0.5)
    hours = f.time_to_threshold_hours(5.0, 27.0, 8.0)
    assert f.temp_after(5.0, 27.0, hours) == pytest.approx(8.0, abs=1e-6)


def test_latent_reserve_delays_the_breach():
    plain = FridgeThermalProfile("plain", k_per_hour=0.5, latent_reserve_hours=0.0)
    iced = FridgeThermalProfile("iced", k_per_hour=0.5, latent_reserve_hours=10.0)
    assert iced.time_to_threshold_hours(5.0, 27.0, 8.0) > plain.time_to_threshold_hours(
        5.0, 27.0, 8.0
    )


def test_latent_reserve_shortens_as_ambient_rises():
    iced = FridgeThermalProfile(
        "iced", k_per_hour=0.5, latent_reserve_hours=20.0, latent_reference_ambient_c=43.0
    )
    mild = iced.time_to_threshold_hours(5.0, 25.0, 8.0)
    harsh = iced.time_to_threshold_hours(5.0, 40.0, 8.0)
    assert mild > harsh


def test_higher_k_means_higher_breach_probability():
    window = InterruptionWindow("2026-09-16T17:00:00+02:00", expected_hours=2.0)
    product = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    common = dict(window=window, product=product, ambient_mean_c=27.0, trials=400, seed=5)
    slow = simulate_storage_interruption(
        FridgeThermalProfile("slow", k_per_hour=0.3, latent_reserve_hours=6.0), **common
    )
    fast = simulate_storage_interruption(
        FridgeThermalProfile("fast", k_per_hour=1.5), **common
    )
    assert fast["prob_breach"] > slow["prob_breach"]
    assert fast["safe_margin_minutes"] < slow["safe_margin_minutes"]


def test_simulation_is_reproducible_under_a_fixed_seed():
    args = dict(
        fridge=FridgeThermalProfile("r", k_per_hour=0.8),
        window=InterruptionWindow("2026-01-01T00:00:00+02:00", expected_hours=2.0),
        product=EPI_PRODUCTS["hepatitis_b"],
        ambient_mean_c=26.0,
        trials=200,
        seed=99,
    )
    assert simulate_storage_interruption(**args) == simulate_storage_interruption(**args)


def test_triage_puts_the_most_urgent_asset_first():
    window = InterruptionWindow("2026-09-16T17:00:00+02:00", expected_hours=2.0)
    product = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    results = [
        simulate_storage_interruption(
            fridge=FridgeThermalProfile(name, k_per_hour=k, latent_reserve_hours=res),
            window=window, product=product, ambient_mean_c=27.0, trials=300, seed=5,
        )
        for name, k, res in [("safe", 0.3, 12.0), ("urgent", 1.6, 0.0), ("mid", 0.6, 1.0)]
    ]
    ranked = triage_assets(results)
    assert ranked[0]["asset_id"] == "urgent"
    assert ranked[0]["recommended_action"] == "evacuate_stock_now"
    assert ranked[-1]["asset_id"] == "safe"


# --- custody record --------------------------------------------------------
def _chain():
    c = CustodyChain(consignment_id="CON-1", product="hexavalent")
    c.append("dispatch", {"doses": 100})
    c.append("leg_summary", {"max_c": 9.2})
    c.append("receipt", {"temp_at_receipt_c": 5.1})
    return c


def test_untampered_chain_verifies():
    assert _chain().verify()["valid"] is True


def test_editing_history_breaks_the_chain_at_the_edited_entry():
    c = _chain()
    old = c.entries[1]
    c.entries[1] = type(old)(
        seq=old.seq, timestamp_iso=old.timestamp_iso, event_type=old.event_type,
        payload={"max_c": 7.4},  # quietly lower the excursion
        prev_hash=old.prev_hash, entry_hash=old.entry_hash,
    )
    result = c.verify()
    assert result["valid"] is False
    assert result["broken_at_seq"] == 1


def test_removing_an_entry_breaks_the_chain():
    c = _chain()
    del c.entries[1]
    assert c.verify()["valid"] is False


def test_seal_verifies_under_the_right_key_only():
    c = _chain()
    cert = c.seal(b"depot-key", facility_id="CLINIC-1")
    assert CustodyChain.verify_seal(cert, b"depot-key") is True
    assert CustodyChain.verify_seal(cert, b"wrong-key") is False


def test_seal_signature_covers_the_head_hash():
    c = _chain()
    cert = c.seal(b"depot-key", facility_id="CLINIC-1")
    cert["head_hash"] = "0" * 64
    assert CustodyChain.verify_seal(cert, b"depot-key") is False


def test_pseudonymisation_is_stable_salted_and_not_reversible_across_salts():
    a = pseudonymise("staff-1", "salt-a")
    assert a == pseudonymise("staff-1", "salt-a")
    assert a != pseudonymise("staff-1", "salt-b")
    assert "staff-1" not in a


# ===========================================================================
# National coverage: boundary, facilities, routing
# ===========================================================================
from coldproof_sa.lib.facilities import (  # noqa: E402
    FacilityRegistry, haversine_km, nearest_province, province_of,
)
from coldproof_sa.lib.routing import (  # noqa: E402
    compare_departure_windows, evaluate_route, route_between,
)
from coldproof_sa.lib.sa_boundary import (  # noqa: E402
    SA_BBOX, classify_point, in_bbox, point_in_south_africa,
)


def test_major_sa_cities_are_inside():
    for lon, lat in [(28.0473, -26.2041), (18.4241, -33.9249), (31.0218, -29.8587),
                     (29.4689, -23.9045), (21.2561, -28.4478), (25.6403, -25.8560)]:
        assert point_in_south_africa(lon, lat)


def test_lesotho_and_eswatini_are_excluded():
    """Both are separate countries with their own EPI programmes."""
    assert not point_in_south_africa(27.4854, -29.3151)   # Maseru
    assert not point_in_south_africa(29.0669, -29.2889)   # Mokhotlong
    assert not point_in_south_africa(31.1367, -26.3054)   # Mbabane
    assert not point_in_south_africa(31.3667, -26.4833)   # Manzini
    assert classify_point(27.4854, -29.3151)["reason"] == "lesotho"
    assert classify_point(31.1367, -26.3054)["reason"] == "eswatini"


def test_neighbouring_capitals_are_excluded():
    for lon, lat in [(25.9231, -24.6282), (17.0658, -22.5609), (32.5732, -25.9692)]:
        assert not point_in_south_africa(lon, lat)


def test_bbox_is_national_not_provincial():
    """Regression guard: the old NC bbox was [16.45,-31.85,25.30,-24.60]."""
    assert SA_BBOX[2] > 30.0, "east edge must reach the Mozambique border"
    assert SA_BBOX[1] < -34.0, "south edge must reach Cape Agulhas"
    assert in_bbox(31.0218, -29.8587)   # Durban, outside the old NC bbox
    assert in_bbox(18.4241, -33.9249)   # Cape Town, outside the old NC bbox


def test_registry_seeds_cover_all_nine_provinces():
    reg = FacilityRegistry()
    provinces = {province_of(f)[0] for f in reg}
    assert len(provinces) == 9, f"expected all 9 provinces, got {sorted(provinces)}"


def test_registry_search_and_resolve():
    reg = FacilityRegistry()
    assert reg.resolve("DEP-KZN-01").kind == "depot"
    assert "Jozini" in reg.search("jozini")[0].name
    assert reg.search("") == []


def test_declared_province_beats_the_centroid_approximation():
    """Kimberley is Northern Cape but sits nearer the Free State centroid."""
    reg = FacilityRegistry()
    kimberley = reg.get("DEP-NC-01")
    assert nearest_province(kimberley.lon, kimberley.lat) == "Free State"
    assert province_of(kimberley) == ("Northern Cape", True)
    assert kimberley in reg.by_province("Northern Cape")


def test_nearest_returns_sorted_distances():
    reg = FacilityRegistry()
    joz = reg.get("CLIN-KZN-01")
    hits = reg.nearest(joz.lon, joz.lat, kind="depot", limit=4)
    assert [d for _, d in hits] == sorted(d for _, d in hits)


def test_route_without_graph_is_flagged_not_failed():
    reg = FacilityRegistry()
    leg = route_between(None, reg.get("DEP-GP-01"), reg.get("CLIN-LP-01"))
    assert leg.estimated and leg.method == "estimated"
    assert leg.distance_km > 0 and leg.drive_hours > 0
    assert leg.note, "an estimate must carry its reason"


def test_route_distance_exceeds_great_circle():
    reg = FacilityRegistry()
    o, d = reg.get("DEP-WC-01"), reg.get("CLIN-KZN-01")
    leg = route_between(None, o, d)
    assert leg.distance_km > haversine_km(o.lon, o.lat, d.lon, d.lat)


def test_the_map_trace_is_the_same_integration_as_the_verdict():
    """The polyline on the map is coloured by this trace. If it were computed
    separately from the disposition, the picture and the verdict could disagree
    — and the picture is what an operator actually looks at."""
    reg = FacilityRegistry()
    leg = route_between(None, reg.get("DEP-WC-01"), reg.get("CLIN-KZN-01"))
    hexa = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    result = evaluate_route(leg, hexa, ambient_c=34.0, idle_hours=1.0,
                            trace_points=60)
    trace = result["trace"]
    assert 30 <= len(trace) <= 130
    assert trace[0]["hours"] == 0.0
    assert trace[-1]["temp_c"] == pytest.approx(result["arrival_temp_c"], abs=0.05)
    # 0.01 covers the reported peak being rounded to 2 dp and the trace to 3.
    assert max(s["temp_c"] for s in trace) <= result["peak_temp_c"] + 0.01
    assert all(0.0 <= s["fraction_of_drive"] <= 1.0 for s in trace)
    assert [s["hours"] for s in trace] == sorted(s["hours"] for s in trace)


def test_the_vehicle_stops_at_the_destination_during_the_stop():
    """During the idle phase the van has ARRIVED. The marker must wait at the
    drop point rather than slide off the end of the drawn route."""
    reg = FacilityRegistry()
    leg = route_between(None, reg.get("DEP-KZN-01"), reg.get("CLIN-KZN-01"))
    result = evaluate_route(leg, EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"],
                            ambient_c=30.0, idle_hours=4.0, trace_points=60)
    stopped = [s for s in result["trace"] if not s["moving"]]
    assert stopped, "a 4-hour stop must appear in the trace"
    assert all(s["fraction_of_drive"] == 1.0 for s in stopped)


def test_no_trace_is_produced_unless_it_is_asked_for():
    """The trace exists for the map. The pipeline scores thousands of legs and
    should not pay for it."""
    reg = FacilityRegistry()
    leg = route_between(None, reg.get("DEP-KZN-01"), reg.get("CLIN-KZN-01"))
    result = evaluate_route(leg, EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"],
                            ambient_c=30.0)
    assert result["trace"] == []


def test_hotter_ambient_raises_arrival_temperature():
    reg = FacilityRegistry()
    leg = route_between(None, reg.get("DEP-KZN-01"), reg.get("CLIN-KZN-01"))
    hexa = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    cool = evaluate_route(leg, hexa, ambient_c=16.0)
    hot = evaluate_route(leg, hexa, ambient_c=40.0)
    assert hot["arrival_temp_c"] > cool["arrival_temp_c"]
    assert hot["peak_temp_c"] > cool["peak_temp_c"]


def test_route_exposure_accumulates_onto_prior_history():
    """A vial's depot history must survive the handover to the road leg."""
    reg = FacilityRegistry()
    leg = route_between(None, reg.get("DEP-KZN-01"), reg.get("CLIN-KZN-01"))
    hexa = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    prior = ExposureState(product=hexa)
    prior.observe(20.0, hours=6.0)
    before = prior.heat_dose_equiv_hours_37c
    # A long stop with the engine off is what actually breaches; a van that is
    # moving holds 2-8 degC even at 38 degC ambient, which is what it is for.
    out = evaluate_route(leg, hexa, ambient_c=38.0, idle_hours=6.0, prior_exposure=prior)
    assert out["exposure"]["heat_dose_equiv_hours_37c"] > before
    # ...and the caller's own record is not mutated: two lines sharing one
    # history object used to double count it.
    assert prior.heat_dose_equiv_hours_37c == before


def test_moving_van_holds_specification_in_extreme_ambient():
    """A working refrigerated van should NOT breach at 38 degC while driving.

    Guards against over-tuning the derate: if this fails, the thermal model has
    been made pessimistic enough to cry wolf on every summer delivery.
    """
    reg = FacilityRegistry()
    leg = route_between(None, reg.get("DEP-KZN-01"), reg.get("CLIN-KZN-01"))
    hexa = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]
    ev = evaluate_route(leg, hexa, ambient_c=38.0, idle_hours=0.0)
    assert ev["in_spec_on_arrival"]
    assert ev["peak_temp_c"] <= hexa.target_max_c


def test_passive_cooler_box_holds_within_its_reserve_then_loses():
    """A packed cooler box beats an active van on a short run and loses on a long one.

    Within the ice reserve the box holds setpoint exactly, which is why cooler
    boxes are the right tool for the last mile. Past it there is nothing left
    to absorb the heat and it climbs to ambient.
    """
    reg = FacilityRegistry()
    leg = route_between(None, reg.get("DEP-KZN-01"), reg.get("CLIN-KZN-01"))
    hexa = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"]

    # Drive is ~5.5 h, inside the 6 h reserve: the box holds.
    short_active = evaluate_route(leg, hexa, ambient_c=32.0, active_cooling=True)
    short_passive = evaluate_route(leg, hexa, ambient_c=32.0, active_cooling=False)
    assert short_passive["peak_temp_c"] <= short_active["peak_temp_c"]

    # Add a long stop and the reserve is spent; now the box is far worse.
    long_active = evaluate_route(leg, hexa, ambient_c=32.0, idle_hours=6.0,
                                 active_cooling=True)
    long_passive = evaluate_route(leg, hexa, ambient_c=32.0, idle_hours=6.0,
                                  active_cooling=False)
    assert long_passive["peak_temp_c"] > long_active["peak_temp_c"]


def test_departure_timing_changes_peak_cargo_temperature():
    """The transport claim that survives scrutiny, as a test."""
    from datetime import datetime, timezone

    reg = FacilityRegistry()
    leg = route_between(None, reg.get("DEP-KZN-01"), reg.get("CLIN-KZN-01"))

    def ambient(dt):
        h = dt.hour + dt.minute / 60
        return 22.0 + 11.0 * math.cos((h - 15) / 24 * 2 * math.pi)

    rows = compare_departure_windows(
        leg, EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ifv"]
        if False else EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"],
        ambient, start=datetime(2026, 9, 16, 0, 0, tzinfo=timezone.utc), windows=8)
    peaks = [r["peak_cargo_temp_c"] for r in rows]
    assert max(peaks) - min(peaks) >= 1.0
    assert rows[0]["rank"] == 1 and rows[0]["recommended"] is True
    assert sum(1 for r in rows if r["recommended"]) == 1


# ===========================================================================
# Weather and AI
# ===========================================================================
from coldproof_sa.lib import weather_engine as we  # noqa: E402
from coldproof_sa.lib.ai_advisor import (  # noqa: E402
    ai_status, context_from_storage_result, generate_advisory,
)


def test_weather_alerts_are_two_sided():
    assert we._classify_alert(38.0, 0.0) == "Extreme Heat"
    assert we._classify_alert(2.0, 0.0) == "Freeze Risk"
    assert we._classify_alert(20.0, 0.0) == "Normal"


def test_cold_chain_note_mentions_freezing_when_cold():
    assert "freez" in we.cold_chain_note(1.0).lower()
    assert "heat" in we.cold_chain_note(40.0).lower()


def test_placeholder_api_key_is_rejected(monkeypatch):
    """A shipped placeholder must never be sent to the provider as a key.

    Isolated from `conf/local/credentials.yml` deliberately. `resolve_owm_api_key`
    falls back to that file when the environment carries nothing usable, which
    is correct behaviour and made this test pass or fail depending on whether
    the developer running it happened to have real credentials configured. The
    claim being tested is about the placeholder, so the fallback is stubbed out
    and tested separately below.
    """
    monkeypatch.setattr(we, "_key_from_credentials_file", lambda: ("", ""))
    for placeholder in ("your-openweathermap-key-here", "REPLACE_ME", "paste-key",
                        "<your key>", "changeme"):
        monkeypatch.setenv("OPENWEATHERMAP_API_KEY", placeholder)
        assert we.resolve_owm_api_key() == ""


def test_a_real_key_in_the_environment_is_used(monkeypatch):
    monkeypatch.setattr(we, "_key_from_credentials_file", lambda: ("", ""))
    monkeypatch.setenv("OPENWEATHERMAP_API_KEY", "a" * 32)
    assert we.resolve_owm_api_key() == "a" * 32


def test_the_credentials_file_is_the_fallback(monkeypatch):
    """The gap this closed: the Kedro hook injects that file into the
    environment during a pipeline run and the service never runs that hook, so
    a key placed there worked for the pipeline and was silently ignored by the
    API, which then fell back to a keyless provider without telling anyone."""
    monkeypatch.delenv("OPENWEATHERMAP_API_KEY", raising=False)
    monkeypatch.delenv("OWM_API_KEY", raising=False)
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.setattr(we, "_key_from_credentials_file",
                        lambda: ("b" * 32, "conf/local/credentials.yml"))
    assert we.resolve_owm_api_key() == "b" * 32
    assert we.KEY_SOURCE == "conf/local/credentials.yml"


def test_advisory_always_returns_a_briefing():
    ctx = {"subject": "Appliance T-1", "disposition": "discard",
           "reason": "freeze_excursion", "freeze_event": True, "min_temp_c": -2.4}
    out = generate_advisory(ctx, force_deterministic=True)
    assert out["markdown"] and out["mode"] == "deterministic"
    assert out["ai_available"] is False


def test_disposition_appears_outside_the_generated_text():
    """The model must not be able to alter the decision."""
    for status in ("usable", "review", "discard"):
        out = generate_advisory({"subject": "X", "disposition": status, "reason": "r"},
                                force_deterministic=True)
        assert status.upper() in out["markdown"].split("## ")[0]


def test_freeze_briefing_states_irreversibility_and_vvm_blindness():
    out = generate_advisory(
        {"subject": "A", "disposition": "discard", "reason": "freeze_excursion",
         "freeze_event": True, "min_temp_c": -3.0}, force_deterministic=True)
    low = out["markdown"].lower()
    assert "irreversible" in low and "vial monitor" in low


def test_short_margin_promotes_evacuation_to_the_first_action():
    out = generate_advisory(
        {"subject": "A", "disposition": "review", "reason": "interruption_risk",
         "safe_margin_minutes": 12, "ambient_c": 31.0, "k_per_hour": 1.4},
        force_deterministic=True)
    actions = out["markdown"].split("## What to do")[1]
    first = next(line for line in actions.splitlines() if line.strip().startswith("1."))
    assert "cooler box" in first


MANAGERIAL = ("training", "inspection", "inventory", "order", "schedule", "notify the sub-district",
              "raise a replacement", "flag the appliance")


@pytest.mark.parametrize("ctx", [
    {"subject": "A", "disposition": "discard", "reason": "freeze_excursion", "freeze_event": True},
    {"subject": "A", "disposition": "review", "reason": "r", "safe_margin_minutes": 12},
    {"subject": "A", "disposition": "usable", "reason": "r"},
])
def test_briefing_steps_are_general_not_managerial(ctx):
    """The same steps for a nurse and a manager: protect, record, tell the manager.
    Decisions stay with the manager, through a signed action request."""
    md = generate_advisory(ctx, force_deterministic=True)["markdown"].lower()
    steps = md.split("## what to do")[1]
    assert not any(word in steps for word in MANAGERIAL), steps
    assert "recommended actions" not in md


def test_model_action_lists_are_removed_and_replaced(monkeypatch):
    """A model that writes its own 'Recommended actions' anyway does not get them shown."""
    from coldproof_sa.lib import ai_advisor

    model_text = ("## Situation\nThe OPV is warm.\n\n## What the numbers mean\nMKT is high.\n\n"
                  "## Recommended Actions\n1. **Review Next Batch**: Schedule an inspection of the "
                  "entire inventory.\n2. **Training and Awareness**: Conduct training.\n")
    monkeypatch.setattr(ai_advisor, "_load_pipeline",
                        lambda: (lambda *a, **k: [{"generated_text": model_text}]))
    out = ai_advisor.generate_advisory({"subject": "A", "disposition": "review", "reason": "r"})
    md = out["markdown"]
    assert out["ai_available"] and "MKT is high." in md
    assert "Recommended Actions" not in md and "Training and Awareness" not in md
    assert "## What to do" in md and "facility manager" in md


def test_context_from_storage_result_carries_the_verdict():
    from coldproof_sa.lib.storage_risk import (
        FridgeThermalProfile, InterruptionWindow, simulate_storage_interruption,
    )

    st = ExposureState(product=EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"])
    st.observe(-2.0, hours=1.0)
    res = simulate_storage_interruption(
        fridge=FridgeThermalProfile("A", k_per_hour=1.2),
        window=InterruptionWindow("2026-01-01T00:00:00+02:00", expected_hours=2.0),
        product=EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"],
        ambient_mean_c=28.0, trials=200, seed=1)
    ctx = context_from_storage_result(res, st.as_dict(), facility="Test Clinic")
    assert ctx["disposition"] == "discard" and ctx["freeze_event"] is True
    assert ctx["facility"] == "Test Clinic"


def test_ai_status_reports_a_mode():
    assert ai_status()["mode"] in ("local_llm", "deterministic")


# ===========================================================================
# Validation suite
# ===========================================================================
def test_validation_suite_runs_and_reports_no_failures():
    from coldproof_sa.lib.validation import run_suite, to_markdown

    report = run_suite()
    assert report["tally"]["FAIL"] == 0, [
        c for c in report["checks"] if c["status"] == "FAIL"]
    assert report["total"] >= 15
    md = to_markdown(report)
    assert "Open items" in md and "SKIP is not a PASS" in md


def test_graph_check_skips_rather_than_passes_when_absent():
    """A missing national graph must never read as a pass."""
    from coldproof_sa.lib.validation import check_graph_coverage

    assert check_graph_coverage(None).status == "SKIP"
    assert check_graph_coverage({"edges_main": 500_000, "stranded_fraction": 0.01}).status == "PASS"
    assert check_graph_coverage({"edges_main": 1_000, "stranded_fraction": 0.0}).status == "WARN"


# ===========================================================================
# Regression: HDX export reading and coastal containment
# ===========================================================================
def test_zip_mislabelled_as_geojson_is_read(tmp_path=None):
    """HDX serves hotosm_zaf_health_facilities as a ZIP but declares 'geojson'.

    The download lands as `..._points_geojson.zip.geojson`, and trusting the
    extension raises UnicodeDecodeError on the zip's first non-UTF-8 byte.
    """
    import json as _json
    import tempfile
    import zipfile
    from pathlib import Path as _Path

    from coldproof_sa.lib.facilities import FacilityRegistry

    with tempfile.TemporaryDirectory() as tmp:
        d = _Path(tmp)
        inner = d / "hotosm_zaf_health_facilities_points.geojson"
        inner.write_text(_json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature",
             "geometry": {"type": "Point", "coordinates": [28.0473, -26.2041]},
             "properties": {"name": "Test Clinic JHB", "amenity": "clinic",
                            "osm_id": 1}},
        ]}))
        bad = d / "hotosm_zaf_health_facilities_points_geojson.zip.geojson"
        with zipfile.ZipFile(bad, "w") as z:
            z.write(inner, inner.name)
            z.writestr("__MACOSX/._junk", b"\x00\xa6")
        inner.unlink()

        reg = FacilityRegistry.from_hdx_export(bad, include_seed=False)
        assert any(f.name == "Test Clinic JHB" for f in reg)


def test_polygon_facilities_reduce_to_a_centroid():
    import json as _json
    import tempfile
    from pathlib import Path as _Path

    from coldproof_sa.lib.facilities import FacilityRegistry

    with tempfile.TemporaryDirectory() as tmp:
        path = _Path(tmp) / "poly.geojson"
        path.write_text(_json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [[
                [28.04, -26.20], [28.05, -26.20], [28.05, -26.21],
                [28.04, -26.21], [28.04, -26.20]]]},
             "properties": {"name": "Hillbrow CHC", "amenity": "clinic"}}]}))
        reg = FacilityRegistry.from_hdx_export(path, include_seed=False)
        hit = next(f for f in reg if f.name == "Hillbrow CHC")
        assert 28.04 <= hit.lon <= 28.05 and -26.21 <= hit.lat <= -26.20


def test_coastal_hospitals_are_not_dropped():
    """Beachfront facilities sit within metres of the coastline.

    The hand-drawn outline this replaced cut coastal corners and silently
    dropped every one of these. The shipped boundary is the real OSM relation,
    so they are simply inside — no tolerance band required, and none present.
    """
    for name, lon, lat in [("Addington, Durban", 31.0400, -29.8700),
                           ("Gqeberha beachfront", 25.6500, -33.9800),
                           ("Mossel Bay", 22.1460, -34.1830),
                           ("East London", 27.9116, -33.0153),
                           ("Port Nolloth", 16.8690, -29.2530)]:
        assert point_in_south_africa(lon, lat), name


def test_border_towns_stay_out():
    """No tolerance band exists to readmit them — the earlier fix's failure mode."""
    for name, lon, lat in [("Gaborone", 25.9231, -24.6282),
                           ("Lobatse", 25.6800, -25.2200),
                           ("Maseru", 27.4854, -29.3151),
                           ("Mbabane", 31.1367, -26.3054)]:
        assert not point_in_south_africa(lon, lat), name


def test_prince_edward_islands_are_south_africa_but_not_routable():
    """Marion Island is SA territory, 1,800 km out. Inside, and honestly so —
    but no road graph reaches it, and the two facts are reported separately
    rather than conflated into a single wrong answer."""
    from coldproof_sa.lib.sa_boundary import in_routable_area

    lon, lat = 37.7500, -46.9000        # Marion Island
    assert point_in_south_africa(lon, lat)
    assert not in_routable_area(lon, lat)
    verdict = classify_point(lon, lat)
    assert verdict["inside"] is True
    assert verdict["routable"] is False
    assert verdict["reason"] == "prince_edward_islands"


def test_boundary_is_the_real_osm_relation_not_a_sketch():
    """Regression guard: this shipped as a 60-point hand-typed outline."""
    from coldproof_sa.lib.sa_boundary import boundary_info

    info = boundary_info()
    assert info["vertices"] > 2000, "a few dozen points is a sketch, not a boundary"
    assert info["polygons"] >= 2, "mainland + Prince Edward Islands"


def test_enclaves_are_holes_not_afterthoughts():
    """Lesotho is fully enclosed; Eswatini is a notch in the eastern border."""
    assert classify_point(27.4854, -29.3151)["reason"] == "lesotho"
    assert classify_point(31.1367, -26.3054)["reason"] == "eswatini"
    assert classify_point(25.9231, -24.6282)["reason"] == "outside_national_boundary"


def test_bulk_filter_agrees_with_the_scalar_test():
    """`filter_points_in_south_africa` is the vectorised path the HDX loader
    uses for 15,000 rows. A fast path that disagrees with the slow one is worse
    than no fast path."""
    from coldproof_sa.lib.sa_boundary import filter_points_in_south_africa

    pts = [(28.0473, -26.2041), (18.4241, -33.9249), (27.4854, -29.3151),
           (31.1367, -26.3054), (25.9231, -24.6282), (31.0400, -29.8700),
           (17.0658, -22.5609), (29.4689, -23.9045)]
    bulk = list(filter_points_in_south_africa(pts))
    scalar = [point_in_south_africa(lon, lat) for lon, lat in pts]
    assert [bool(b) for b in bulk] == scalar


def test_facility_rows_reject_non_json_gracefully():
    """A corrupt export must log and return nothing, not raise."""
    import tempfile
    from pathlib import Path as _Path

    from coldproof_sa.lib.facilities import _read_facility_rows

    with tempfile.TemporaryDirectory() as tmp:
        bad = _Path(tmp) / "broken.geojson"
        bad.write_bytes(b"\xa6\xa6 not json at all")
        assert _read_facility_rows(bad) == []


# ---------------------------------------------------------------------------
# Road extract signature diagnostics
# ---------------------------------------------------------------------------
def test_signature_mismatch_names_the_bbox_that_differs():
    """"The signatures differ" is true and useless.

    The real incident: an extract cached with bbox [16.0, -35.0, 33.0, -22.0]
    against a request for [16.0, -35.1, 33.2, -22.0]. The old message said "No
    valid extract", which reads as "missing or corrupt" for a 137 MB file that
    is sitting right there, and sends you off to re-download 1.16 GB.
    """
    from coldproof_sa.lib.road_network import describe_signature_mismatch

    detail = describe_signature_mismatch(
        {"bbox": [16.0, -35.0, 33.0, -22.0], "fclasses": ["motorway"], "url": "u"},
        {"bbox": [16.0, -35.1, 33.2, -22.0], "fclasses": ["motorway"], "url": "u"},
    )
    assert "bbox" in detail
    assert "-35.0" in detail and "-35.1" in detail
    assert "road classes" not in detail
    assert "url" not in detail


def test_signature_mismatch_names_added_and_removed_classes():
    from coldproof_sa.lib.road_network import describe_signature_mismatch

    detail = describe_signature_mismatch(
        {"bbox": [1], "fclasses": ["motorway", "track"], "url": "u"},
        {"bbox": [1], "fclasses": ["motorway", "trunk"], "url": "u"},
    )
    assert "road classes differ" in detail
    assert "trunk" in detail and "track" in detail
    assert "bbox" not in detail


def test_signature_mismatch_survives_an_unrecognised_sidecar():
    """A schema change must not be reported as a data problem."""
    from coldproof_sa.lib.road_network import describe_signature_mismatch

    detail = describe_signature_mismatch({"version": 2}, {"bbox": [1],
                                                          "fclasses": [],
                                                          "url": "u"})
    assert "unrecognised shape" in detail


def test_missing_extract_points_at_the_current_build_command(tmp_path):
    """The error string reaches the dashboard sidebar, so it must name a command
    that still exists. It used to name `scripts/build_national_data.py`, which is
    the superseded predecessor entry point."""
    import pytest as _pytest

    from coldproof_sa.lib.road_network import extract_national_roads

    with _pytest.raises(FileNotFoundError) as err:
        extract_national_roads(tmp_path / "nope.gpkg", bbox=[16.0, -35.0, 33.0, -22.0],
                               allow_download=False)

    message = str(err.value)
    assert "coldproof-build --roads" in message
    assert "build_national_data" not in message


def test_mismatched_extract_explains_itself_instead_of_claiming_absence(tmp_path):
    from coldproof_sa.lib.road_network import extract_national_roads

    target = tmp_path / "south_africa_roads.gpkg"
    target.write_bytes(b"not really a gpkg, but it exists")
    sidecar = target.with_suffix(target.suffix + ".build.json")
    sidecar.write_text(json.dumps({"signature": {
        "bbox": [16.0, -35.0, 33.0, -22.0],
        "fclasses": ["motorway"],
        "url": "https://example.invalid/sa.zip",
    }}), encoding="utf-8")

    with pytest.raises(FileNotFoundError) as err:
        extract_national_roads(target, bbox=[16.0, -35.1, 33.2, -22.0],
                               download_url="https://example.invalid/sa.zip",
                               fclasses=frozenset({"motorway"}),
                               allow_download=False)

    message = str(err.value)
    assert "exists but was built with a different signature" in message
    assert "-35.1" in message
    assert "coldproof-build --roads" in message
    # The old wording, which is what caused the wasted re-download.
    assert "No valid extract" not in message


# ---------------------------------------------------------------------------
# Interruption cause profiles
#
# These exist because of a defect a user found by using the product: the cause
# selector in the dashboard changed nothing. The cause was carried as a bare
# string and reached the physics only through a boolean, so `load_reduction` and
# `municipal_planned` produced bit-identical output, and so did
# `distribution_fault` and `equipment_failure`. The tests below are the guard
# against that regressing, and they assert the DIRECTION of each effect rather
# than snapshot values, so refitting the dispersions does not break them.
# ---------------------------------------------------------------------------
def _sim_for_cause(cause_key, expected_hours=4.0, trials=3000, seed=42):
    from coldproof_sa.lib.storage_risk import (
        FridgeThermalProfile, InterruptionWindow, simulate_storage_interruption)
    from coldproof_sa.lib.potency import EPI_PRODUCTS

    fridge = FridgeThermalProfile(asset_id="T-01", k_per_hour=0.55,
                                  latent_reserve_hours=1.5)
    window = InterruptionWindow("2026-09-16T17:00:00+02:00",
                               expected_hours=expected_hours, source=cause_key)
    return simulate_storage_interruption(
        fridge=fridge, window=window,
        product=EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"],
        ambient_mean_c=27.0, trials=trials, seed=seed,
        door_openings_lambda=0.5)


def test_every_cause_produces_a_distinct_result():
    """The regression this file exists for. Four causes, four answers."""
    from coldproof_sa.lib.storage_risk import INTERRUPTION_CAUSES

    signatures = set()
    for key in INTERRUPTION_CAUSES:
        r = _sim_for_cause(key)
        signatures.add((r["prob_breach"], r["p95_peak_temp_c"],
                        r["mean_vvm_budget_consumed"]))
    assert len(signatures) == len(INTERRUPTION_CAUSES), (
        "causes collapsed onto each other again: %d distinct results for %d "
        "causes" % (len(signatures), len(INTERRUPTION_CAUSES)))


def test_an_unplanned_cause_has_a_longer_tail_than_a_published_window():
    """The whole point of modelling the cause. Same stated duration; the
    unplanned ones must reach further."""
    p95 = {k: _sim_for_cause(k)["window"]["duration_hours_p95"]
           for k in ("load_reduction", "municipal_planned",
                     "distribution_fault", "equipment_failure")}
    assert (p95["load_reduction"] < p95["municipal_planned"]
            < p95["distribution_fault"] < p95["equipment_failure"]), p95


def test_the_stated_duration_is_the_median_for_an_unplanned_cause():
    """`expected_hours` must mean something specific, and for a skewed
    distribution 'expected' is ambiguous. It is the median."""
    r = _sim_for_cause("distribution_fault", expected_hours=4.0, trials=6000)
    assert abs(r["window"]["duration_hours_p50"] - 4.0) < 0.25
    # Right-skewed: the mean sits above the median, never on it.
    assert r["window"]["duration_hours_mean"] > r["window"]["duration_hours_p50"]


def test_severity_rises_with_the_tail_even_where_likelihood_falls():
    """The counterintuitive result, asserted so nobody 'fixes' it.

    A heavy-tailed fault with the same median as a published window is LESS
    likely to breach -- half of all faults are restored sooner than the median,
    so fewer trials cross the limit at all. But the breaches it does produce run
    longer and end hotter. Both halves of that are load-bearing, so both are
    pinned here."""
    published = _sim_for_cause("load_reduction")
    failure = _sim_for_cause("equipment_failure")
    assert failure["p95_peak_temp_c"] > published["p95_peak_temp_c"]
    assert failure["p95_vvm_budget_consumed"] >= published["p95_vvm_budget_consumed"]
    assert failure["prob_breach"] < published["prob_breach"]


def test_the_planning_horizon_is_the_p95_not_the_stated_duration():
    from coldproof_sa.lib.storage_risk import planning_horizon_minutes

    r = _sim_for_cause("equipment_failure", expected_hours=2.0)
    horizon = planning_horizon_minutes(r)
    assert horizon > 2.0 * 60.0 * 1.5, (
        "planning against the median means being wrong half the time; "
        "got %.0f min for a 120-minute median" % horizon)


def test_the_cause_can_move_an_asset_between_actions():
    """Cause-sensitivity where it counts: the recommendation, not just a number."""
    from coldproof_sa.lib.storage_risk import triage_assets

    published = triage_assets([_sim_for_cause("load_reduction", expected_hours=2.0)])
    failure = triage_assets([_sim_for_cause("equipment_failure", expected_hours=2.0)])
    assert published[0]["window_minutes"] < failure[0]["window_minutes"]
    assert published[0]["recommended_action"] != failure[0]["recommended_action"], (
        "a compressor failure and a published window produced the same advice "
        "for the same appliance")


def test_an_unrecognised_cause_is_conservative_rather_than_benign():
    from coldproof_sa.lib.storage_risk import cause_profile

    unknown = cause_profile("a-cause-nobody-implemented")
    assert unknown.key == "unknown"
    assert unknown.scheduled is False
    assert unknown.duration_shape == "lognormal"
    # Silence must not buy a tighter distribution than the honest worst planned
    # case. Compare against the published window, the tightest profile there is.
    assert unknown.dispersion > cause_profile("load_reduction").dispersion


def test_equipment_failure_records_that_cooling_does_not_return():
    """A dead compressor does not restart when the grid does, and the advice
    has to be able to say so."""
    from coldproof_sa.lib.storage_risk import cause_profile

    assert cause_profile("equipment_failure").cooling_returns is False
    for key in ("load_reduction", "municipal_planned", "distribution_fault"):
        assert cause_profile(key).cooling_returns is True, key


def test_a_legacy_explicit_std_still_overrides_the_cause_profile():
    """Older configuration and stored windows must keep their exact behaviour."""
    from coldproof_sa.lib.storage_risk import InterruptionWindow

    w = InterruptionWindow("x", expected_hours=4.0, source="distribution_fault",
                           duration_std_hours=0.2)
    assert w.cause.duration_shape == "normal"
    assert w.cause.dispersion == 0.2


def test_no_breach_fraction_is_reported_with_the_conditional_percentiles():
    """`p05_minutes_to_breach` is conditional on breaching. Quoting it without
    the share of trials that never breached overstates it badly."""
    r = _sim_for_cause("load_reduction")
    assert abs(r["no_breach_fraction"] + r["prob_breach"] - 1.0) < 1e-9


# ---------------------------------------------------------------------------
# Appliance alarm thresholds, and the product catalogue
# ---------------------------------------------------------------------------
def test_the_tighter_of_label_and_alarm_band_governs():
    """An appliance may warn itself EARLIER than the product label requires,
    and must never be able to warn later by having its thermostat set wide."""
    from coldproof_sa.lib.potency import EPI_PRODUCTS
    from coldproof_sa.lib.storage_risk import FridgeThermalProfile, effective_limits

    product = EPI_PRODUCTS["pcv13"]        # 2-8 degC label

    none_set = effective_limits(
        FridgeThermalProfile(asset_id="A", k_per_hour=0.5), product)
    assert (none_set["lower_c"], none_set["upper_c"]) == (2.0, 8.0)
    assert none_set["upper_source"] == "product label"

    tighter = effective_limits(
        FridgeThermalProfile(asset_id="A", k_per_hour=0.5,
                             alarm_min_c=3.0, alarm_max_c=7.0), product)
    assert (tighter["lower_c"], tighter["upper_c"]) == (3.0, 7.0)
    assert tighter["upper_source"] == "appliance alarm"

    # A wide thermostat cannot loosen a clinical limit.
    wider = effective_limits(
        FridgeThermalProfile(asset_id="A", k_per_hour=0.5,
                             alarm_min_c=0.0, alarm_max_c=12.0), product)
    assert (wider["lower_c"], wider["upper_c"]) == (2.0, 8.0)
    assert wider["upper_source"] == "product label"


def test_a_tighter_thermostat_shortens_the_reported_margin():
    from coldproof_sa.lib.potency import EPI_PRODUCTS
    from coldproof_sa.lib.storage_risk import (
        FridgeThermalProfile, InterruptionWindow, simulate_storage_interruption)

    window = InterruptionWindow("x", expected_hours=3.0, source="distribution_fault")
    margins = []
    for lo, hi in ((2.0, 8.0), (3.0, 7.0)):
        result = simulate_storage_interruption(
            fridge=FridgeThermalProfile(asset_id="A", k_per_hour=0.55,
                                        latent_reserve_hours=1.5,
                                        alarm_min_c=lo, alarm_max_c=hi),
            window=window, product=EPI_PRODUCTS["pcv13"],
            ambient_mean_c=27.0, trials=1200, seed=42)
        margins.append(result["safe_margin_minutes"])
    assert margins[1] < margins[0], margins


def test_an_appliance_that_cannot_hold_the_product_is_flagged_at_registration():
    """The check is worth running before an outage rather than during one. A
    2-8 degC vaccine in a freezer would otherwise be reported as a very urgent
    fridge, when the finding is that the stock is in the wrong appliance."""
    from coldproof_sa.lib.potency import EPI_PRODUCTS
    from coldproof_sa.lib.storage_risk import (
        FridgeThermalProfile, appliance_compatibility)

    freezer = FridgeThermalProfile(asset_id="FRZ", k_per_hour=0.4,
                                   alarm_min_c=-25.0, alarm_max_c=-15.0)
    verdict = appliance_compatibility(freezer, EPI_PRODUCTS["pcv13"])
    assert verdict["status"] == "incompatible"
    assert verdict["findings"]

    ok = FridgeThermalProfile(asset_id="OK", k_per_hour=0.4,
                              alarm_min_c=2.0, alarm_max_c=8.0)
    assert appliance_compatibility(ok, EPI_PRODUCTS["pcv13"])["status"] == "ok"


def test_allowing_sub_zero_on_a_freeze_sensitive_product_is_incompatible():
    """Not merely 'wider than the label'. An appliance allowed below the freeze
    point can destroy the stock without sounding its own alarm, and a vial
    monitor shows nothing afterwards."""
    from coldproof_sa.lib.potency import EPI_PRODUCTS
    from coldproof_sa.lib.storage_risk import (
        FridgeThermalProfile, appliance_compatibility)

    unit = FridgeThermalProfile(asset_id="A", k_per_hour=0.5,
                                alarm_min_c=-3.0, alarm_max_c=8.0)
    verdict = appliance_compatibility(
        unit, EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"])
    assert verdict["status"] == "incompatible", verdict
    assert any("freez" in f.lower() for f in verdict["findings"])

    # The same appliance is merely limited for a freeze-tolerant product.
    tolerant = appliance_compatibility(unit, EPI_PRODUCTS["bcg"])
    assert tolerant["status"] != "incompatible"


def test_an_inverted_alarm_band_is_rejected_rather_than_stored():
    from coldproof_sa.lib.storage_risk import FridgeThermalProfile

    with pytest.raises(ValueError):
        FridgeThermalProfile(asset_id="A", k_per_hour=0.5,
                             alarm_min_c=8.0, alarm_max_c=2.0)


def test_rotavirus_is_freeze_sensitive():
    """A clinical correction, guarded. This was `freeze_sensitive=False`, which
    is wrong in the unsafe direction: a frozen rotavirus consignment would have
    been certified `usable`. The manufacturer's instruction is 'Do not freeze.
    Discard if the vaccine has been frozen.'"""
    from coldproof_sa.lib.potency import EPI_PRODUCTS

    assert EPI_PRODUCTS["rotavirus"].freeze_sensitive is True


def test_the_lyophilised_products_remain_freeze_tolerant():
    """Being unforgiving is not the same as being indiscriminate. Freeze-dried
    products genuinely do tolerate freezing, and marking them sensitive would
    condemn good stock."""
    from coldproof_sa.lib.potency import EPI_PRODUCTS

    for key in ("bcg", "measles_rubella", "opv"):
        assert EPI_PRODUCTS[key].freeze_sensitive is False, key


def test_every_product_carries_what_a_picker_needs():
    """The dashboard generates its product picker from this payload instead of
    hard-coding keys and dose counts beside it."""
    from coldproof_sa.lib.potency import EPI_PRODUCTS

    for key, profile in EPI_PRODUCTS.items():
        payload = profile.as_dict()
        for field in ("label", "storage_window_c", "freeze_point_c", "vvm_class",
                      "doses_per_vial", "presentation", "storage_note",
                      "stability_source", "spoil_point_note"):
            assert payload.get(field) not in (None, "", []), (key, field)
        assert payload["doses_per_vial"] >= 1
        lo, hi = payload["storage_window_c"]
        assert lo < hi


def test_there_is_no_single_spoiling_temperature():
    """Deliberate: freezing is a threshold and heat is a budget. Presenting a
    matching pair of limits would teach the wrong model of the product, so the
    payload carries an explicit null and an explanation instead."""
    from coldproof_sa.lib.potency import EPI_PRODUCTS

    payload = EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"].as_dict()
    assert payload["spoil_point_c"] is None
    assert payload["heat_damage_is_cumulative"] is True
    assert "budget" in payload["spoil_point_note"]


def test_vials_convert_to_doses_by_presentation():
    from coldproof_sa.lib.potency import EPI_PRODUCTS

    assert EPI_PRODUCTS["opv"].doses_from_vials(30) == 600     # 20-dose vials
    assert EPI_PRODUCTS["measles_rubella"].doses_from_vials(4) == 40
    assert EPI_PRODUCTS["pcv13"].doses_from_vials(7) == 7      # single-dose


def test_vvm_class_is_derived_not_stored_twice():
    from coldproof_sa.lib.potency import EPI_PRODUCTS

    assert EPI_PRODUCTS["opv"].vvm_class == "VVM2"
    assert EPI_PRODUCTS["hexavalent_dtp_hepb_hib_ipv"].vvm_class == "VVM7"
    assert EPI_PRODUCTS["measles_rubella"].vvm_class == "VVM14"
    assert EPI_PRODUCTS["bcg"].vvm_class == "VVM30"
    assert EPI_PRODUCTS["whole_blood_red_cells"].vvm_class == "none"

