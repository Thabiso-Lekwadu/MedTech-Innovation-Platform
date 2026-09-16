"""Storage interruption risk — the core of the pivot.

The stationary leg, where vaccines spend more than 99% of their life and where
the predecessor system had nothing at all.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import pandas as pd

from coldproof_sa.lib.potency import EPI_PRODUCTS
from coldproof_sa.lib.storage_risk import (
    FridgeThermalProfile,
    InterruptionWindow,
    simulate_storage_interruption,
    triage_assets,
)

logger = logging.getLogger("coldproof_sa")


def build_asset_register(asset_params: dict, registry_rows: list[dict]) -> list[dict]:
    """Resolve the declared appliances against the facility registry.

    An asset pointing at a facility that does not exist is reported, not
    silently accepted with a made-up location — the ambient lookup and every
    margin computed from it depend on that coordinate being real.
    """
    known = {row["facility_id"]: row for row in registry_rows}
    register = []
    for entry in asset_params.get("register", []):
        facility_id = entry.get("facility_id")
        facility = known.get(facility_id)
        if facility is None:
            logger.warning("[STORAGE RISK] Asset %s references unknown facility %s — "
                           "included, but with no coordinate, so its ambient cannot "
                           "be looked up live.", entry.get("asset_id"), facility_id)
        product = entry.get("product", "hexavalent_dtp_hepb_hib_ipv")
        if product not in EPI_PRODUCTS:
            raise ValueError(
                f"Asset {entry.get('asset_id')} declares product '{product}', which is "
                f"not in the product catalogue. Known: {sorted(EPI_PRODUCTS)}")
        register.append({
            **entry,
            "product": product,
            "facility_name": facility["name"] if facility else None,
            "lon": facility["lon"] if facility else None,
            "lat": facility["lat"] if facility else None,
            "facility_resolved": facility is not None,
        })

    logger.info("[STORAGE RISK] Asset register: %d appliances, %d resolved to a "
                "known facility.", len(register),
                sum(1 for a in register if a["facility_resolved"]))
    return register


def _as_float_or_none(value) -> float | None:
    return None if value is None else float(value)


def _with_alarm_band(profile: FridgeThermalProfile, asset: dict) -> FridgeThermalProfile:
    """Attach this appliance's commissioned alarm thresholds to a profile."""
    from dataclasses import replace as _replace

    return _replace(
        profile,
        alarm_min_c=_as_float_or_none(asset.get("alarm_min_c")),
        alarm_max_c=_as_float_or_none(asset.get("alarm_max_c")),
        appliance_model=str(asset.get("appliance_model", "")),
    )


def _profile_for(asset: dict, twins: dict | None = None) -> tuple[FridgeThermalProfile, dict]:
    """Prefer the twin's CALIBRATED parameters over the configured guess.

    This is where the calibration loop closes. `parameters.yml` carries an
    indicative k for every appliance; the twin carries what that appliance has
    actually demonstrated. Once a twin has field evidence its number wins, and
    the provenance travels with the result so a margin computed from a guess is
    never mistaken for one computed from a measurement.

    **A twin WITHOUT field evidence cannot lengthen a margin.** This function
    used to let any accepted calibration win, field or simulated — which
    contradicted the paragraph above and had a real consequence: the demo probe
    feed (`local_sim`, k~0.19) taught JOZ-FRIDGE-03 a decay constant 7x slower
    than its configured k=1.32, the margin rose from minutes to 49, and the
    triage recommendation softened from `evacuate_stock_now` to
    `stage_backup_cooling`. Every warning fired and the status correctly read
    `synthetic_only` — but a simulator had still moved field advice, in the
    unsafe direction. For a system informing a discard decision, the failure
    mode "you have more time than you do" is the wrong way round.

    So for a non-field-calibrated twin we take the CONSERVATIVE bound: the
    faster-warming of {configured, learned}. Simulated data can still tighten a
    margin (that is informative and safe) but can never loosen one.
    """
    from dataclasses import replace

    from coldproof_sa.lib.digital_twin import AssetTwin

    asset_id = asset["asset_id"]
    record = (twins or {}).get("twins", {}).get(asset_id)
    if record:
        twin = AssetTwin.from_dict(record)
        if twin.accepted_calibrations:
            profile = twin.to_profile()
            lo, hi = twin.k.interval()
            provenance = {
                "parameter_source": "digital_twin",
                "calibration_status": twin.calibration_status,
                "field_calibrated": twin.is_field_calibrated,
                "k_ci95": [round(lo, 4), round(hi, 4)],
                "k_uncertainty_pct": round(twin.k.relative_sd * 100, 1),
                "calibrations": len(twin.accepted_calibrations),
                "drift": twin.drift_report()["status"],
                "confidence_note": twin.confidence_note(),
                "k_learned_per_hour": round(float(profile.k_per_hour), 4),
                "conservative_bound_applied": False,
            }

            if not twin.is_field_calibrated:
                configured_k = float(asset.get("k_per_hour", 0.8))
                if configured_k > float(profile.k_per_hour):
                    profile = replace(profile, k_per_hour=configured_k)
                    provenance.update({
                        "parameter_source": "digital_twin_conservative_bound",
                        "conservative_bound_applied": True,
                        "confidence_note": (
                            f"Calibrated from SIMULATED telemetry only "
                            f"(k={provenance['k_learned_per_hour']}/h). That is "
                            f"slower than this appliance's configured "
                            f"k={configured_k}/h, and simulated data must not "
                            f"lengthen a margin, so the configured value is used. "
                            f"A real holdover test replaces both."),
                    })

            provenance["k_used_per_hour"] = round(float(profile.k_per_hour), 4)
            # The twin learns THERMAL parameters. The appliance's own alarm
            # thresholds are commissioning facts from the register and the twin
            # knows nothing about them, so they are re-attached here — dropping
            # them would silently widen a tightly commissioned appliance back
            # to the product label as soon as it became calibrated.
            return _with_alarm_band(profile, asset), provenance

    return FridgeThermalProfile(
        asset_id=asset_id,
        k_per_hour=float(asset.get("k_per_hour", 0.8)),
        setpoint_c=float(asset.get("setpoint_c", 5.0)),
        latent_reserve_hours=float(asset.get("latent_reserve_hours", 0.0)),
        latent_reference_ambient_c=float(asset.get("latent_reference_ambient_c", 43.0)),
        alarm_min_c=_as_float_or_none(asset.get("alarm_min_c")),
        alarm_max_c=_as_float_or_none(asset.get("alarm_max_c")),
        appliance_model=str(asset.get("appliance_model", "")),
    ), {
        "parameter_source": "configured",
        "calibration_status": "uncalibrated",
        "field_calibrated": False,
        "k_ci95": None,
        "k_uncertainty_pct": None,
        "calibrations": 0,
        "drift": "insufficient_data",
        "confidence_note": ("Using the indicative value from parameters.yml. This "
                            "appliance has taught the system nothing yet — treat the "
                            "margin as an order-of-magnitude guide."),
        "k_learned_per_hour": None,
        "k_used_per_hour": round(float(asset.get("k_per_hour", 0.8)), 4),
        "conservative_bound_applied": False,
    }


def _ambient_for(asset: dict, configured: float | None) -> float:
    """Configured ambient wins; otherwise look it up live; otherwise a baseline.

    Preferring the configured value is what makes a pipeline run reproducible.
    A live lookup makes it correct but non-deterministic, so it is opt-in.
    """
    if configured is not None:
        return float(configured)
    if asset.get("lat") is None:
        return 25.0
    try:
        from coldproof_sa.lib.weather_engine import get_current_weather

        return float(get_current_weather(asset["lat"], asset["lon"])["temp_c"])
    except Exception as exc:
        logger.warning("[STORAGE RISK] Live ambient lookup failed for %s (%s) — "
                       "using 25.0 degC.", asset["asset_id"], exc)
        return 25.0


def run_interruption_simulation(register: list[dict], twins: dict,
                                storage_params: dict, repro_params: dict) -> dict:
    """Monte-Carlo every appliance against every configured interruption window."""
    seed = int(repro_params.get("random_seed", 42))
    trials = int(storage_params.get("trials", 1500))
    configured_ambient = storage_params.get("ambient_c")
    generated_at = datetime.now(timezone.utc).isoformat()

    results_by_window: dict[str, list[dict]] = {}
    for window_spec in storage_params.get("windows", []):
        # `duration_std_hours` is passed through ONLY when a window explicitly
        # sets it. Defaulting it (as this did) forced every window onto a
        # symmetric duration distribution and overrode the cause profile, which
        # is what made the cause selector cosmetic. Absent it, the cause decides
        # the shape and dispersion -- see storage_risk.InterruptionCause.
        window = InterruptionWindow(
            start_iso=generated_at,
            expected_hours=float(window_spec["expected_hours"]),
            source=str(window_spec.get("source", "unknown")),
            duration_std_hours=(float(window_spec["duration_std_hours"])
                                if "duration_std_hours" in window_spec else None),
            scheduled=(bool(window_spec["scheduled"])
                       if "scheduled" in window_spec else None),
        )
        rows = []
        for asset in register:
            ambient = _ambient_for(asset, configured_ambient)
            profile, provenance = _profile_for(asset, twins)
            result = simulate_storage_interruption(
                fridge=profile,
                window=window,
                product=EPI_PRODUCTS[asset["product"]],
                ambient_mean_c=ambient,
                ambient_std_c=float(storage_params.get("ambient_std_c", 2.5)),
                door_openings_lambda=float(storage_params.get("door_openings_lambda", 0.5)),
                trials=trials,
                seed=seed,
            )
            result["facility_id"] = asset.get("facility_id")
            result["facility_name"] = asset.get("facility_name")
            result["doses"] = asset.get("doses", 0)
            result["ambient_c"] = round(ambient, 2)
            result["calibration"] = provenance
            rows.append(result)
        results_by_window[str(window_spec["name"])] = rows
        logger.info("[STORAGE RISK] Window '%s' (%.1f h, %s): %d appliances, "
                    "%d with P(breach) >= 15%%.",
                    window_spec["name"], window.expected_hours, window.source,
                    len(rows), sum(1 for r in rows if r["prob_breach"] >= 0.15))

    calibrated = sum(1 for rows in results_by_window.values() for r in rows
                     if r["calibration"]["field_calibrated"])
    total = sum(len(rows) for rows in results_by_window.values())
    if total and calibrated < total:
        logger.warning("[STORAGE RISK] %d of %d appliance-window results use "
                       "UNCALIBRATED parameters. Those margins are guides, not "
                       "measurements.", total - calibrated, total)
    return {"generated_at": generated_at, "trials": trials, "seed": seed,
            "ambient_source": "configured" if configured_ambient is not None else "live",
            "field_calibrated_results": calibrated, "total_results": total,
            "by_window": results_by_window}


def build_triage(simulation: dict, storage_params: dict) -> dict:
    """Rank appliances per window: the order to act in.

    This is the Track 2 output proper. A district pharmacist with one generator,
    one cooler box and four hours does not need forty temperature readings; they
    need to know which appliances to move stock out of, in what order, and how
    long they have.
    """
    threshold = float(storage_params.get("breach_threshold", 0.15))
    triage = {}
    for window_name, rows in simulation.get("by_window", {}).items():
        ranked = triage_assets(rows, breach_threshold=threshold)
        for entry, source in zip(ranked, sorted(
                rows, key=lambda r: (r.get("safe_margin_minutes") or float("inf")))):
            entry["facility_id"] = source.get("facility_id")
            entry["facility_name"] = source.get("facility_name")
            entry["doses"] = source.get("doses", 0)
            entry["calibration"] = source.get("calibration", {})
        triage[window_name] = ranked
        urgent = [r for r in ranked if r["recommended_action"] == "evacuate_stock_now"]
        if urgent:
            logger.warning("[STORAGE RISK] '%s': %d appliance(s) need stock evacuated "
                           "now: %s", window_name, len(urgent),
                           ", ".join(r["asset_id"] for r in urgent))
    return {"breach_threshold": threshold, "by_window": triage}


def triage_table(triage: dict) -> pd.DataFrame:
    """Flat triage table, one row per appliance per window."""
    rows = []
    for window_name, entries in triage.get("by_window", {}).items():
        for entry in entries:
            rows.append({
                "window": window_name,
                "rank": entry["rank"],
                "asset_id": entry["asset_id"],
                "facility": entry.get("facility_name") or entry.get("facility_id"),
                "product": entry.get("product"),
                "doses": entry.get("doses", 0),
                "prob_breach_pct": round(entry.get("prob_breach", 0.0) * 100, 1),
                "minutes_available": entry.get("minutes_available"),
                "window_minutes": entry.get("window_minutes"),
                "recommended_action": entry["recommended_action"],
                "parameter_source": entry.get("calibration", {}).get("parameter_source"),
                "field_calibrated": entry.get("calibration", {}).get("field_calibrated"),
                "k_uncertainty_pct": entry.get("calibration", {}).get("k_uncertainty_pct"),
            })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(["window", "rank"]).reset_index(drop=True)
    return df
