"""Which appliance should a person deal with first?

## Why this is not a sort key

A district pharmacist with one cooler box, one generator and forty minutes does
not need forty temperature readings; they need an order. The monitor used to
list appliances in whatever order the register happened to hold them, which is
fine with three appliances and useless with thirty, the one that matters is
somewhere in the middle of the page, looking exactly like the twenty-nine that
do not.

The obvious fix is a weighted score: `0.4 * urgency + 0.3 * consequence + …`.
That is rejected here. A weighted sum lets a large consequence quietly outrank
an immediate danger, six hundred doses sitting comfortably at 5 °C can float
above a small load that is actively freezing, and when somebody asks "why is
this one third?" the honest answer is "because 0.4 times something plus 0.3
times something else". That is not an answer a person can check.

So ranking is **lexicographic over tiers**, and the tiers are the actions:

| Tier | Meaning | What has happened |
|---|---|---|
| 0 | `act_now` | Already damaged, or minutes from it |
| 1 | `at_risk` | Outside a limit, or inside an hour and a half of one |
| 2 | `watch` | Not in trouble, but not trustworthy either |
| 3 | `nominal` | In specification, reporting, and modelled |

Within a tier, the order is **least time first, then most doses**. Time first
because urgency is what a tier is about; doses only to break ties, where two
appliances are equally urgent and one holds twice the stock.

Every entry carries `reasons`, the specific findings that put it where it is , 
so the ranking can be argued with rather than merely obeyed. A ranking a person
cannot interrogate is one they will stop trusting the first time it surprises
them.

## What counts as "no data"

An appliance with no probe is not nominal and it is not in danger: it is
**unmonitored**, and that is its own finding. It sorts into `watch` with the
reason stated, because "we cannot see this one" is exactly the thing a
supervisor needs surfaced rather than hidden at the bottom of a green list.
"""
from __future__ import annotations

from typing import Sequence

# Tier boundaries, in minutes of remaining margin. These mirror the triage
# thresholds in `storage_risk.triage_assets` on purpose, an appliance that the
# simulator would tell you to evacuate must not be sitting fourth on the
# monitor.
ACT_NOW_MINUTES = 30.0
AT_RISK_MINUTES = 90.0

# A feed quieter than this is not a live feed. Long enough to survive a phone
# buffering through a dead spot, short enough that a dead node is noticed within
# a shift.
STALE_FEED_MINUTES = 30.0

TIERS = {
    0: ("act_now", "Act now"),
    1: ("at_risk", "At risk"),
    2: ("watch", "Watch"),
    3: ("nominal", "Nominal"),
}


def _first(mapping: dict, *names, default=None):
    for name in names:
        if mapping.get(name) is not None:
            return mapping[name]
    return default


def assess_appliance(asset: dict) -> dict:
    """Tier one appliance, and say why.

    Takes an `/v1/assets` snapshot. Everything it reads is optional: a payload
    from an older backend, or one where the probe has never reported, still
    produces a usable answer rather than a KeyError.
    """
    asset_id = asset.get("asset_id", "?")
    temp = asset.get("last_temp_c")
    doses = int(asset.get("doses") or 0)
    disposition = (asset.get("disposition") or "").lower()
    exposure = asset.get("exposure") or {}
    limits = asset.get("limits") or {}
    lower = _first(limits, "lower_c", default=(asset.get("target_range_c") or [2.0, 8.0])[0])
    upper = _first(limits, "upper_c", default=(asset.get("target_range_c") or [2.0, 8.0])[1])
    minutes = asset.get("minutes_to_limit")
    fresh = bool(asset.get("sensor_fresh"))
    reporting = temp is not None
    calibration = asset.get("calibration") or {}

    reasons: list[str] = []
    tier = 3

    def escalate(to: int, why: str) -> None:
        nonlocal tier
        tier = min(tier, to)
        reasons.append(why)

    # --- already damaged ------------------------------------------------
    if disposition == "discard":
        escalate(0, "Disposition is DISCARD, this stock is already lost and "
                    "the record has to be closed out, not watched.")
    if exposure.get("freeze_event"):
        escalate(0, "A freeze excursion is on record (%.0f minutes below the "
                    "freeze point). For a freeze-sensitive product that is "
                    "irreversible and a vial monitor shows nothing."
                 % (exposure.get("minutes_below_freeze_point") or 0))

    # --- out of limits now ----------------------------------------------
    if reporting and temp is not None:
        if temp > upper:
            escalate(1, "Currently %.1f °C, above the %.1f °C limit that "
                        "governs it." % (temp, upper))
        elif temp < lower:
            escalate(1, "Currently %.1f °C, below the %.1f °C limit that "
                        "governs it." % (temp, lower))

    # --- how long is left -----------------------------------------------
    if minutes is not None:
        if minutes <= ACT_NOW_MINUTES:
            escalate(0, "About %.0f minutes before it crosses a limit if "
                        "cooling stops now." % minutes)
        elif minutes <= AT_RISK_MINUTES:
            escalate(1, "About %.0f minutes of margin if cooling stops now."
                     % minutes)

    # --- can we even see it ---------------------------------------------
    if not reporting:
        escalate(2, "No probe has ever reported against this appliance. It is "
                    "modelled, not measured, unmonitored is a finding, not a "
                    "clean bill of health.")
    elif not fresh:
        escalate(2, "The feed has gone quiet; the last reading is stale and the "
                    "thermal model has resumed.")

    if asset.get("device_alarm"):
        escalate(1, "The appliance is %s. That is a finding about the unit, and "
                    "it is how a degrading fridge announces itself before it "
                    "spoils anything." % asset["device_alarm"])

    if disposition == "review":
        escalate(2, "Disposition is REVIEW, %s"
                 % (asset.get("reason") or "the verdict is qualified"))

    # With stock tracked by batch, say what an outage would cost the stock
    # itself. It never changes the tier: crossing a limit is still the thing
    # to act on. It tells a person which batch to move first.
    outlook = asset.get("stock_outlook") or {}
    first = (outlook.get("batches") or [None])[0]
    if first and tier <= 1:
        review = first.get("minutes_to_review")
        if review == 0:
            reasons.append("Batch %s is already at review; move it first."
                           % first.get("batch_id"))
        elif review is not None:
            reasons.append("If cooling stops, batch %s reaches review in about "
                           "%.0f minutes; move it first." % (first.get("batch_id"), review))

    # An appliance whose stock has all been taken out has nothing at risk. The
    # appliance findings above still stand (a failing unit is worth knowing
    # about before it is restocked), but it is never "act now".
    if disposition == "empty":
        if tier < 2:
            tier = 2
        reasons.insert(0, "No stock is recorded in this appliance, so nothing "
                          "is at risk. Findings about the unit itself still apply "
                          "before it is restocked.")
        doses = 0

    if not calibration.get("field_calibrated", False) and reporting:
        reasons.append("Thermal parameters are not field-calibrated, so the "
                       "margin above is an order-of-magnitude guide rather than "
                       "a measurement of this appliance.")

    if not reasons:
        reasons.append("In specification, reporting, and within its limits.")

    key, label = TIERS[tier]
    return {
        "asset_id": asset_id,
        "facility_id": asset.get("facility_id"),
        "tier": tier,
        "tier_key": key,
        "tier_label": label,
        "doses_at_risk": doses if tier <= 1 else 0,
        "doses": doses,
        "minutes_to_limit": minutes,
        "last_temp_c": temp,
        "reporting": reporting,
        "reasons": reasons,
        "headline": reasons[0],
    }


def rank_appliances(assets: Sequence[dict]) -> list[dict]:
    """Order a fleet by what to deal with first.

    Lexicographic: tier, then least remaining time, then most doses. An
    appliance with no margin figure sorts after those that have one within its
    tier, "unknown" is not the same as "plenty", and putting it last inside an
    urgent tier would be wrong, so it is placed by its tier and then by dose
    count alone.
    """
    assessed = [assess_appliance(asset) for asset in assets]

    def sort_key(entry: dict):
        minutes = entry.get("minutes_to_limit")
        return (
            entry["tier"],
            float("inf") if minutes is None else float(minutes),
            -int(entry.get("doses") or 0),
            entry["asset_id"],
        )

    ranked = sorted(assessed, key=sort_key)
    for position, entry in enumerate(ranked, start=1):
        entry["rank"] = position
    return ranked


def fleet_summary(ranked: Sequence[dict]) -> dict:
    """One line a supervisor can read without opening anything."""
    by_tier: dict[str, int] = {}
    for entry in ranked:
        by_tier[entry["tier_key"]] = by_tier.get(entry["tier_key"], 0) + 1
    doses_at_risk = sum(e["doses_at_risk"] for e in ranked)
    unmonitored = sum(1 for e in ranked if not e["reporting"])
    top = ranked[0] if ranked else None
    return {
        "appliances": len(ranked),
        "by_tier": by_tier,
        "act_now": by_tier.get("act_now", 0),
        "at_risk": by_tier.get("at_risk", 0),
        "doses_at_risk": doses_at_risk,
        "unmonitored": unmonitored,
        "first_action": None if top is None else {
            "asset_id": top["asset_id"], "facility_id": top["facility_id"],
            "tier_label": top["tier_label"], "why": top["headline"]},
        "headline": (
            "Nothing needs attention." if not by_tier.get("act_now")
            and not by_tier.get("at_risk") else
            "%d appliance(s) need action now, %d more at risk, %s doses "
            "exposed." % (by_tier.get("act_now", 0), by_tier.get("at_risk", 0),
                          format(doses_at_risk, ","))),
    }
