"""Which actions exist, which need a Manager's approval first, and what the
monitor's state suggests. Deterministic: this is the engine's decision turned
into steps, not a language model's opinion.

The rule that shapes it: approval must never delay protecting the stock. A
fridge with four minutes of margin cannot wait for a signature, so moving the
stock to safety is a PROTECTIVE action, done at once and reviewed afterwards.
Decisions that change what happens to the stock or the appliance are
EXECUTIVE and wait for a signed approval.
"""
from __future__ import annotations

PROTECTIVE = "protective"
EXECUTIVE = "executive"

#: code -> (label, kind, what it means)
ACTIONS: dict[str, tuple[str, str, str]] = {
    "move_to_cooler": ("Move stock to a packed cooler box", PROTECTIVE,
                       "Protects the stock while the fridge cannot. Do it now; record it after."),
    "quarantine": ("Quarantine the stock (set aside, label, do not use)", PROTECTIVE,
                   "Keeps doubtful stock out of use until a decision is made. Nothing is thrown away."),
    "backup_cooling": ("Prepare backup cooling (cooler box and ice packs ready)", PROTECTIVE,
                       "Readiness only. The stock stays where it is."),
    "report_fault": ("Report the appliance to maintenance", PROTECTIVE,
                     "The fridge itself looks faulty: door seal, thermostat, compressor, power."),
    "discard_stock": ("Discard stock", EXECUTIVE,
                      "Destroys stock. Needs a Manager's signed approval before it is done."),
    "release_review": ("Release REVIEW stock for use", EXECUTIVE,
                       "Uses stock the engine has flagged for review. Needs approval first."),
    "transfer_stock": ("Transfer stock to another facility", EXECUTIVE,
                       "Moves stock out of this facility. Needs approval first; plan the trip on Dispatch & Routing."),
    "return_to_depot": ("Return stock to the depot", EXECUTIVE,
                        "Sends stock back up the chain. Needs approval first."),
    "take_out_of_service": ("Take the appliance out of service", EXECUTIVE,
                            "Stops the appliance being used. Needs approval first."),
}

#: Stock removal reasons that are executive decisions, and the approved
#: actions that authorise each. A Clinical User must quote one.
REMOVAL_NEEDS_APPROVAL = {
    "discarded": {"discard_stock"},
    "transferred": {"transfer_stock"},
    "returned": {"return_to_depot"},
}


def kind_of(action: str) -> str:
    return ACTIONS[action][1]


def label_of(action: str) -> str:
    return ACTIONS.get(action, (action,))[0]


def guidance(asset: dict) -> dict:
    """What to do about one appliance, from the engine's own verdicts.

    Returns {"level", "summary", "now": [steps], "suggest": [(action, why)]}.
    `now` are things anyone may do at once; `suggest` are actions to record
    (protective) or request (executive).
    """
    pr = asset.get("priority") or {}
    tier = pr.get("tier_key") or "nominal"
    exposure = asset.get("exposure") or {}
    disposition = (asset.get("disposition") or "").lower()
    temp = asset.get("last_temp_c")
    limits = asset.get("limits") or {}
    lower = limits.get("lower_c", 2.0)
    upper = limits.get("upper_c", 8.0)
    minutes = asset.get("minutes_to_limit")
    side = asset.get("minutes_to_limit_side")
    doses = int(asset.get("doses") or 0)
    simulated = str(asset.get("probe_origin") or "").lower() in (
        "local_sim", "simulator", "simulated", "wokwi")

    now: list[str] = []
    suggest: list[tuple[str, str]] = []

    if exposure.get("freeze_event"):
        level = "act_now"
        summary = ("This stock has been frozen long enough to be damaged. For freeze-sensitive "
                   "vaccines that cannot be undone, and the vials look normal afterwards.")
        now += ["Do not use this stock.", "Set it aside and label it QUARANTINE.",
                "Tell your facility manager now."]
        suggest += [("quarantine", "Record that the stock was set aside."),
                    ("discard_stock", "A freeze-sensitive product that froze is normally discarded. The Manager decides.")]
    elif disposition == "discard":
        level = "act_now"
        summary = "The engine has judged this stock no longer of assured potency."
        now += ["Do not use this stock.", "Set it aside and label it QUARANTINE.",
                "Tell your facility manager."]
        suggest += [("quarantine", "Record that the stock was set aside."),
                    ("discard_stock", "Request approval to discard it.")]
    elif tier == "act_now":
        level = "act_now"
        why = pr.get("headline") or "The appliance needs action now."
        summary = why
        if temp is not None and temp < lower:
            now += ["Check the thermostat setting and whether anything blocks the vents.",
                    "Move freeze-sensitive stock away from the back wall and the cooling plate."]
        else:
            now += ["Keep the door shut except to move stock out.",
                    "If the fridge has no power or will not cool, move the stock to a packed cooler box now."]
        now.append("Tell your facility manager now.")
        if doses:
            suggest.append(("move_to_cooler", "If you moved the stock, record it here."))
        suggest.append(("report_fault", "If the fridge itself is at fault, report it."))
    elif tier == "at_risk":
        level = "at_risk"
        summary = pr.get("headline") or "The appliance is at risk."
        now += ["Check the fridge: door closed, power on, thermostat as set.",
                "Get a cooler box and ice packs ready in case the fridge fails.",
                "Tell your facility manager."]
        suggest.append(("backup_cooling", "Record that backup cooling is ready."))
    elif disposition == "review":
        level = "watch"
        summary = ("The stock is usable but has used a large share of its heat budget. The usual "
                   "practice is to use it before other stock and not send it onward.")
        now += ["Do not transfer this stock to another facility.",
                "Ask your facility manager before using it."]
        suggest.append(("release_review", "Request approval to use it first."))
    else:
        level = "nominal"
        summary = "In range and reporting. Nothing needs doing beyond routine checks."
        now.append("Keep checking the monitor as usual.")

    if minutes is not None and side == "cold" and level != "nominal":
        now.append("The room is colder than the lower limit: if the power fails, the stock will "
                   "freeze, not warm. Do not put ice packs directly against freeze-sensitive vials.")
    if simulated:
        now.insert(0, "These readings come from the demonstration feed, not a real probe.")
    return {"level": level, "summary": summary, "now": now,
            "suggest": [(a, why, label_of(a), kind_of(a)) for a, why in suggest],
            "upper": upper, "lower": lower}
