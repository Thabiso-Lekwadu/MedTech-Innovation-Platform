"""Planning a consignment that has not left yet.

## Two things the transport model could not previously answer

**"I am sending a mixed load."** A van does not carry one product. It carries
hexavalent, PCV, BCG and OPV in the same cooler box, at the same temperature,
and those four have completely different tolerances: OPV reaches its heat
endpoint fifteen times faster than a VVM30 product, while BCG survives freezing
that destroys the hexavalent. Evaluating one product and calling it the
consignment's verdict is not a simplification, it is the wrong answer, and
which product it is wrong about depends on which way the temperature went.

So a consignment is evaluated **per product, at the same temperatures**, and its
verdict is the worst across them. The product that produced that verdict is
named: "this load is limited by the OPV" is an actionable sentence, and "the
load is at risk" is not.

**"I am sending it on Thursday."** Everything in the transport engine assumed
departure now. But the cheapest intervention in this entire system is choosing
*when* to drive, route choice moves peak cargo temperature by a fraction of a
degree, departure timing moves it by several, and that choice is made days in
advance, against a forecast, not against the current reading outside the depot.

So `plan_departures` scores every candidate slot across a horizon of days using
an hourly forecast, and returns them ranked, with the forecast's provenance
attached. A plan made against a climatology curve because the network was down
is labelled as such and must not be confused with one made against a forecast.

## Conditions

Planners are asked "what if it is worse than forecast". `CONDITIONS` holds named
scenarios, a heatwave, a cooling failure, a delay at the depot, each a small,
explicit set of overrides rather than a hidden fudge factor. Every result
carries the condition it was computed under, so two numbers from two scenarios
can never be compared by accident.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Sequence

from .potency import EPI_PRODUCTS, ExposureState, ProductProfile
from .routing import RouteLeg, evaluate_route
from .weather_warnings import slot_effect, thermal_offset_at
from .weather_warnings import classify_event

# Ranked worst-first, so "the worst disposition across the load" is a max().
DISPOSITION_SEVERITY = {"usable": 0, "review": 1, "discard": 2}


@dataclass(frozen=True)
class Condition:
    """A named what-if. Every field is an explicit override, not a fudge.

    `ambient_offset_c` shifts the whole forecast curve, which is what a heatwave
    or a cold snap does to a plan. `active_cooling=False` models the reefer
    failing, or a passive cooler box for the last mile. `extra_idle_hours` is
    the load sitting on a loading bay while paperwork happens, the most common
    real-world deviation and the one nobody plans for.
    """

    key: str
    label: str
    ambient_offset_c: float = 0.0
    active_cooling: bool | None = None
    extra_idle_hours: float = 0.0
    description: str = ""


CONDITIONS: dict[str, Condition] = {
    "as_forecast": Condition(
        key="as_forecast", label="As forecast",
        description="The forecast as published, active cooling working, no "
                    "delay. The baseline every other scenario is read against."),
    "hot_day": Condition(
        key="hot_day", label="Hotter than forecast (+5 °C)",
        ambient_offset_c=5.0,
        description="A forecast that verifies five degrees warm. Not a freak "
                    "event: a 5 °C error at the tail of a summer forecast is "
                    "ordinary, and it is the direction that costs vaccine."),
    "heatwave": Condition(
        key="heatwave", label="Heatwave (+10 °C)",
        ambient_offset_c=10.0,
        description="The extreme case, for deciding whether a route needs a "
                    "refrigerated vehicle rather than a cooler box at all."),
    "cold_snap": Condition(
        key="cold_snap", label="Cold snap (−8 °C)",
        ambient_offset_c=-8.0,
        description="The direction people forget. A cooler box packed with "
                    "conditioned ice packs in a cold vehicle can FREEZE a "
                    "freeze-sensitive load, which is irreversible and which a "
                    "vial monitor does not show."),
    "cooling_failure": Condition(
        key="cooling_failure", label="Refrigeration fails en route",
        active_cooling=False,
        description="The vehicle's cooling stops and the load rides on its own "
                    "thermal mass. The scenario that decides whether a route is "
                    "survivable when something goes wrong, not just when "
                    "everything works."),
    "delayed_departure": Condition(
        key="delayed_departure", label="Three-hour delay at the depot",
        extra_idle_hours=3.0,
        description="Loaded, then left on the bay. The most common real "
                    "deviation from plan, and the one least often modelled."),
    "worst_case": Condition(
        key="worst_case", label="Worst case (+10 °C, no cooling, 3 h delay)",
        ambient_offset_c=10.0, active_cooling=False, extra_idle_hours=3.0,
        description="Everything that can reasonably go wrong, at once. A route "
                    "that survives this needs no contingency; one that does not "
                    "needs a stated fallback before the van leaves."),
}


def condition(key: str | None) -> Condition:
    """Look up a scenario. An unknown key is the baseline, never a silent one."""
    return CONDITIONS.get(str(key or "as_forecast"), CONDITIONS["as_forecast"])


# How a SAWS warning maps onto the thermal scenario it implies.
#
# The scenarios above are all hypotheticals with numbers someone chose:
# "hotter than forecast (+5 degC)" is a reasonable stress test and nothing
# more. A warning is different in kind, it is the national meteorological
# authority saying a specific district will experience a specific condition in
# a specific window, and running a hypothetical when a real warning exists for
# the route is a waste of the better information.
#
# The offsets are DELIBERATELY the same ones the hypothetical scenarios use.
# Nothing here claims to know how many degrees above forecast an Extreme Heat
# warning implies; a warning carries a category, not an anomaly. What the
# mapping does is pick which already-defined stress case applies, and say that
# it was chosen by a real warning rather than by a person guessing. Inventing a
# precise offset from a warning category would be exactly the kind of false
# precision the rest of this system refuses.
WARNING_SCENARIOS: dict[str, str] = {
    "Extreme Heat": "heatwave",
    "Heat Wave": "heatwave",
    "High Discomfort": "hot_day",
    "Fire Danger": "hot_day",
    "Extreme Cold": "cold_snap",
    # Transit warnings do not change the thermal problem; they change whether
    # the van arrives. The honest thermal consequence of a road closure is a
    # DELAY, which the system already models.
    "Flooding": "delayed_departure",
    "Heavy Rain": "delayed_departure",
    "Snow": "delayed_departure",
    "Severe Thunderstorms": "delayed_departure",
    "Damaging Winds": "delayed_departure",
    "Sand Dust Storms": "delayed_departure",
    "Adverse Cyclonic Conditions": "delayed_departure",
}


def condition_for_warnings(warnings: list) -> dict:
    """Pick the scenario a live set of warnings implies, and explain the choice.

    Returns `{"condition": Condition, "driven_by": [...], "reason": str}`.
    With no warnings, or none that maps, the baseline is returned and the
    reason says so, never a silently escalated scenario.

    When several warnings apply the most severe scenario wins, ordered by the
    ambient offset each implies. Averaging them would be meaningless: a heat
    wave and a flood warning do not combine into a moderate afternoon.
    """
    chosen_key, driven_by = "as_forecast", []
    for entry in warnings or []:
        event = (entry or {}).get("event")
        # Exact published names first, then the classifier, so the
        # impact-based names SAWS actually sends ("Disruptive Rain",
        # "Damaging Winds") map as well as the fourteen headline types.
        mapped = WARNING_SCENARIOS.get(event) or classify_event(event)["scenario"]
        if not mapped:
            continue
        driven_by.append({"event": event,
                          "scenario": mapped,
                          "area": entry.get("area"),
                          "start_time": entry.get("start_time"),
                          "expires": entry.get("expires")})
        if (abs(CONDITIONS[mapped].ambient_offset_c)
                > abs(CONDITIONS[chosen_key].ambient_offset_c)):
            chosen_key = mapped
        elif chosen_key == "as_forecast":
            chosen_key = mapped

    scenario = CONDITIONS[chosen_key]
    if not driven_by:
        reason = ("No live warning applies to this route, so the baseline is "
                  "used. That is a real answer, not a missing one.")
    else:
        reason = ("Selected by %d live SAWS warning(s): %s. The scenario's "
                  "numbers are this system's own stress cases, a warning "
                  "carries a category, not a temperature anomaly, but WHICH "
                  "case to run was decided by a real warning rather than by "
                  "someone guessing."
                  % (len(driven_by),
                     ", ".join(sorted({d["event"] for d in driven_by}))))
    return {"condition": scenario, "driven_by": driven_by, "reason": reason}


@dataclass
class ConsignmentLine:
    """One product in a mixed load."""

    product_key: str
    doses: int = 0
    vials: int | None = None

    @property
    def product(self) -> ProductProfile:
        return EPI_PRODUCTS[self.product_key]

    def resolved_doses(self) -> int:
        if self.vials is not None:
            return self.product.doses_from_vials(self.vials)
        return int(self.doses or 0)


def normalise_lines(raw: Sequence[dict] | None,
                    fallback_product: str = "hexavalent_dtp_hepb_hib_ipv",
                    fallback_doses: int = 0) -> list[ConsignmentLine]:
    """Accept either the new multi-product shape or the old single-product one.

    Older callers pass `product` and `doses`; the dashboard now passes a list.
    Both arrive here and leave as lines, so nothing downstream has two paths.
    """
    lines: list[ConsignmentLine] = []
    for entry in raw or []:
        key = entry.get("product") or entry.get("product_key")
        if key not in EPI_PRODUCTS:
            continue
        lines.append(ConsignmentLine(product_key=key,
                                     doses=int(entry.get("doses") or 0),
                                     vials=entry.get("vials")))
    if not lines:
        lines.append(ConsignmentLine(product_key=fallback_product,
                                     doses=int(fallback_doses or 0)))
    return lines


def evaluate_consignment(
    leg: RouteLeg,
    lines: Sequence[ConsignmentLine],
    ambient_c: float,
    idle_hours: float = 0.5,
    active_cooling: bool = True,
    trace_points: int = 0,
    prior_exposure: dict | None = None,
) -> dict:
    """Evaluate every product in a mixed load over the same journey.

    The temperatures are identical for every line, they are in the same box , 
    so the trace is computed once, from whichever product is evaluated first,
    and each line differs only in what that temperature history DOES to it.

    The consignment's disposition is the worst across the lines, and the line
    that produced it is named.
    """
    lines = list(lines) or [ConsignmentLine("hexavalent_dtp_hepb_hib_ipv")]
    results: list[dict] = []
    shared_trace: list | None = None

    for position, line in enumerate(lines):
        prior = None
        if prior_exposure and line.product_key in prior_exposure:
            prior = prior_exposure[line.product_key]
        outcome = evaluate_route(
            leg, line.product, ambient_c=ambient_c, idle_hours=idle_hours,
            active_cooling=active_cooling,
            trace_points=trace_points if position == 0 else 0,
            prior_exposure=prior)
        if position == 0:
            shared_trace = outcome.get("trace") or []
        results.append({
            "product": line.product_key,
            "product_label": line.product.label,
            "doses": line.resolved_doses(),
            "vials": line.vials,
            "storage_window_c": [line.product.target_min_c,
                                 line.product.target_max_c],
            "freeze_sensitive": line.product.freeze_sensitive,
            "vvm_class": line.product.vvm_class,
            "disposition": outcome["disposition"],
            "reason": outcome["reason"],
            "detail": outcome["detail"],
            "arrival_temp_c": outcome["arrival_temp_c"],
            "peak_temp_c": outcome["peak_temp_c"],
            "min_temp_c": outcome["min_temp_c"],
            "in_spec_on_arrival": outcome["in_spec_on_arrival"],
            "vvm_budget_used_pct": round(
                (outcome["exposure"].get("vvm_budget_used_fraction") or 0) * 100, 4),
            "freeze_event": bool(outcome["exposure"].get("freeze_event")),
            "exposure": outcome["exposure"],
        })
        apply_excursion_rule(results[-1])

    worst = max(results,
                key=lambda r: (DISPOSITION_SEVERITY.get(r["disposition"], 0),
                               r["vvm_budget_used_pct"]))
    doses_total = sum(r["doses"] for r in results)
    doses_lost = sum(r["doses"] for r in results
                     if r["disposition"] == "discard")
    doses_review = sum(r["doses"] for r in results
                       if r["disposition"] == "review")

    return {
        "lines": results,
        "trace": shared_trace or [],
        "leg": leg.as_dict(),
        "ambient_c": ambient_c,
        "idle_hours": idle_hours,
        "active_cooling": active_cooling,
        # The consignment's verdict is its worst line. A mixed load is exactly
        # as good as the product in it that copes least well.
        "disposition": worst["disposition"],
        "reason": worst["reason"],
        "detail": worst["detail"],
        "limiting_product": worst["product"],
        "limiting_product_label": worst["product_label"],
        "arrival_temp_c": worst["arrival_temp_c"],
        "peak_temp_c": max(r["peak_temp_c"] for r in results),
        "min_temp_c": min(r["min_temp_c"] for r in results),
        "in_spec_on_arrival": all(r["in_spec_on_arrival"] for r in results),
        "doses": doses_total,
        "doses_at_discard": doses_lost,
        "doses_needing_review": doses_review,
        "exposure": worst["exposure"],
        "summary": _consignment_summary(results, worst, doses_total, doses_lost),
    }


def apply_excursion_rule(line: dict) -> dict:
    """A simulated temperature excursion is never reported as within range.

    The potency model judges stability budget, and can rate a load USABLE
    ("within_specification") after a short trip above 8 degC because little of
    the heat budget was spent. That verdict is about potency, not about the
    storage window, and a load that left its window is a load a pharmacist has
    to review before use (WHO cold-chain practice). So any excursion outside
    the product's storage window lifts USABLE to REVIEW and says why. A REVIEW
    or DISCARD verdict is never softened.
    """
    lo, hi = line.get("storage_window_c") or (None, None)
    peak, low = line.get("peak_temp_c"), line.get("min_temp_c")
    above = hi is not None and peak is not None and peak > hi
    below = lo is not None and low is not None and low < lo
    line["excursion"] = bool(above or below)
    line["within_range"] = not line["excursion"]
    if line["excursion"]:
        parts = []
        if above:
            parts.append("peak %.1f degC above the %.0f degC limit" % (peak, hi))
        if below:
            parts.append("low %.1f degC below the %.0f degC limit" % (low, lo))
        text = "Simulated temperature excursion: " + " and ".join(parts) + "."
        line["excursion_detail"] = text
        if line.get("disposition") == "usable":
            line["potency_verdict"] = {"disposition": "usable",
                                       "reason": line.get("reason"),
                                       "detail": line.get("detail")}
            line["disposition"] = "review"
            line["reason"] = "temperature_excursion"
            line["detail"] = (text + " The heat budget used is small, but stock "
                              "that left its storage window is reviewed by a "
                              "pharmacist before use.")
    return line


def _consignment_summary(results, worst, doses_total, doses_lost) -> str:
    if len(results) == 1:
        return ("Single-product load: %s, %s doses, arriving %s."
                % (worst["product_label"], format(results[0]["doses"], ","),
                   worst["disposition"]))
    windows = {tuple(r["storage_window_c"]) for r in results}
    mixed_note = ""
    if len(windows) > 1:
        mixed_note = (" Note that these products do not share one storage "
                      "window, so no single temperature satisfies all of them "
                      "equally.")
    return ("Mixed load of %d products, %s doses. The verdict is set by the "
            "%s (%s)%s%s"
            % (len(results), format(doses_total, ","), worst["product_label"],
               worst["disposition"],
               "" if not doses_lost
               else ", and %s doses would be discarded" % format(doses_lost, ","),
               "." + mixed_note))


# ---------------------------------------------------------------------------
# Departure planning across future days
# ---------------------------------------------------------------------------
def plan_departures(
    leg: RouteLeg,
    lines: Sequence[ConsignmentLine],
    ambient_by_hour: Callable[[datetime], float],
    start: datetime | None = None,
    days: int = 5,
    slot_hours: float = 3.0,
    idle_hours: float = 0.5,
    active_cooling: bool = True,
    scenario: Condition | None = None,
    earliest_hour: int | None = None,
    latest_hour: int | None = None,
    warnings: Sequence[dict] | None = None,
) -> list[dict]:
    """Score every candidate departure slot across `days`, worst-product-first.

    Returns slots ranked best-first. "Best" is: fewest doses lost, then the
    lowest peak cargo temperature, then the least heat budget consumed. Peak
    temperature rather than arrival temperature because the damage is done at
    the peak, a load that touched 19 °C at noon and cooled to 7 °C by arrival
    is not a load that arrived at 7 °C.

    `earliest_hour` / `latest_hour` constrain departures to a working window;
    a slot at 02:00 may be thermally ideal and operationally impossible, and a
    planner that keeps recommending one stops being used.

    `warnings` are SAWS warnings ALREADY MATCHED to this route (see
    `weather_warnings.match_route`). Each slot is scored against the ones whose
    active window overlaps it, on top of the chosen scenario:

      * a thermal warning shifts the ambient of the hours it covers, and only
        those hours, by this system's own named stress offsets;
      * a road warning adds its delay to the time the load waits, and at an
        orange or red level, or for flooding or snow, marks the slot
        `not_advised`, which ranks it after every advised slot.

    A slot touched by no warning is scored exactly as before, so a plan with
    no warnings is identical to one made without this argument.
    """
    warnings = list(warnings or [])
    scenario = scenario or CONDITIONS["as_forecast"]
    start = start or datetime.now(timezone.utc)
    # Begin at the next whole slot boundary rather than at an arbitrary minute,
    # so the recommendation is a time somebody can actually be told.
    start = start.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)

    effective_cooling = (active_cooling if scenario.active_cooling is None
                         else scenario.active_cooling)
    effective_idle = idle_hours + scenario.extra_idle_hours

    slots: list[dict] = []
    total_slots = max(1, int(days * 24 / max(0.5, slot_hours)))
    for index in range(total_slots):
        depart = start + timedelta(hours=index * slot_hours)
        if earliest_hour is not None and depart.hour < earliest_hour:
            continue
        if latest_hour is not None and depart.hour > latest_hour:
            continue

        # Mean ambient over the drive, sampled along it, the load experiences
        # the whole journey, not the temperature at the moment it left.
        samples = 12
        drive = max(0.1, float(leg.drive_hours))
        effect = slot_effect(warnings, depart, drive + effective_idle) \
            if warnings else None
        slot_idle = effective_idle + (effect["extra_delay_hours"] if effect else 0.0)
        temps, warmed = [], 0
        for i in range(samples):
            moment = depart + timedelta(hours=drive * i / (samples - 1))
            value = ambient_by_hour(moment) + scenario.ambient_offset_c
            if warnings:
                offset, _drivers = thermal_offset_at(moment, warnings)
                if offset:
                    warmed += 1
                    value += offset
            temps.append(value)
        mean_ambient = sum(temps) / len(temps)

        outcome = evaluate_consignment(
            leg, lines, ambient_c=mean_ambient, idle_hours=slot_idle,
            active_cooling=effective_cooling, trace_points=0)

        slots.append({
            "depart_at": depart.isoformat(),
            "depart_date": depart.strftime("%Y-%m-%d"),
            "depart_hour": depart.hour,
            "depart_label": depart.strftime("%a %d %b, %H:%M"),
            "days_ahead": round((depart - start).total_seconds() / 86400.0, 2),
            "mean_ambient_c": round(mean_ambient, 2),
            "max_ambient_c": round(max(temps), 2),
            "min_ambient_c": round(min(temps), 2),
            "peak_cargo_temp_c": outcome["peak_temp_c"],
            "min_cargo_temp_c": outcome["min_temp_c"],
            "arrival_temp_c": outcome["arrival_temp_c"],
            "disposition": outcome["disposition"],
            "limiting_product": outcome["limiting_product"],
            "limiting_product_label": outcome["limiting_product_label"],
            "doses": outcome["doses"],
            "doses_at_discard": outcome["doses_at_discard"],
            "doses_needing_review": outcome["doses_needing_review"],
            "in_spec_on_arrival": outcome["in_spec_on_arrival"],
            "any_freeze": any(line["freeze_event"] for line in outcome["lines"]),
            "vvm_budget_used_pct": max(line["vvm_budget_used_pct"]
                                       for line in outcome["lines"]),
            "scenario": scenario.key,
            "scenario_label": scenario.label,
            "idle_hours": round(slot_idle, 2),
            "warnings": (effect or {}).get("warnings", []),
            "warning_hours_share": round(warmed / samples, 2),
            "not_advised": bool((effect or {}).get("not_advised")),
            "road_warning_level": (effect or {}).get("road_severity", 0),
            "warning_note": (effect or {}).get("reason", ""),
        })

    # A slot that loses doses is worst whatever else is true. After that, a
    # departure the weather service advises against (an orange or red road
    # warning, flooding or snow) ranks after every advised one: it is not a
    # thermal question, it is whether the van should be on that road at all.
    slots.sort(key=lambda s: (s["doses_at_discard"], s["not_advised"],
                             s["doses_needing_review"], s["road_warning_level"],
                             s["peak_cargo_temp_c"], s["vvm_budget_used_pct"]))
    for position, slot in enumerate(slots, start=1):
        slot["rank"] = position
        slot["recommended"] = position == 1
    return slots


def plan_summary(slots: Sequence[dict], forecast_meta: dict | None = None) -> dict:
    """What the ranking adds up to, in a sentence a dispatcher can act on."""
    if not slots:
        return {"slots": 0, "headline": "No departure slot could be evaluated.",
                "forecast": forecast_meta or {}}
    best = slots[0]
    worst = max(slots, key=lambda s: (s["doses_at_discard"],
                                      s["peak_cargo_temp_c"]))
    spread = round(worst["peak_cargo_temp_c"] - best["peak_cargo_temp_c"], 2)
    safe = [s for s in slots if s["disposition"] == "usable"
            and not s["doses_at_discard"] and not s.get("not_advised")]
    touched = [s for s in slots if s.get("warnings")]
    not_advised = [s for s in slots if s.get("not_advised")]

    headline = ("Depart %s. Peak cargo %.1f °C against %.1f °C at the worst "
                "slot in this horizon, a %.1f °C spread from timing alone."
                % (best["depart_label"], best["peak_cargo_temp_c"],
                   worst["peak_cargo_temp_c"], spread))
    if touched:
        headline += (" SAWS warnings touch %d of %d slots%s."
                     % (len(touched), len(slots),
                        "" if not not_advised else
                        ", and %d are not advised" % len(not_advised)))
    if best.get("not_advised"):
        headline = ("Every slot in this horizon overlaps a road warning the "
                    "weather service rates orange or red, or flooding or snow. "
                    "The least bad is %s. Consider waiting for the warning to "
                    "expire." % best["depart_label"])
    if best["doses_at_discard"]:
        headline = ("No slot in this horizon is safe for the whole load: even "
                    "the best loses %s doses. Change the packaging, the "
                    "vehicle, or the load."
                    % format(best["doses_at_discard"], ","))

    return {
        "slots": len(slots),
        "best": best,
        "worst": worst,
        "peak_spread_c": spread,
        "safe_slots": len(safe),
        "unsafe_slots": len(slots) - len(safe),
        "slots_touched_by_warnings": len(touched),
        "slots_not_advised": len(not_advised),
        "headline": headline,
        "forecast": forecast_meta or {},
    }
