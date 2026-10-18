"""Deterministic briefing: what the monitor's numbers mean, and what to do.

This replaces the earlier `ai_advisor` module. That module ran a local
transformer language model to write a narrative next to this template; the
model was removed because generated prose was a poor fit for explaining a
decision that a validated deterministic model has already made. What remains
is the part that was always the floor:

  * The disposition (usable / review / discard) is decided by `potency.py`
    before anything here runs, and is stated in the header unchanged.
  * Every figure is passed in. Nothing is computed, estimated or invented here.
  * The steps any member of staff may take come from the verdict, are the same
    for every role, and never include a decision that belongs to the facility
    manager.

The output is markdown with three sections: Situation, What the numbers mean,
What to do.
"""
from __future__ import annotations

MODE = "deterministic"


def _header(ctx: dict) -> str:
    """The decision line, exactly as the potency model decided it."""
    status = str(ctx.get("disposition", "unknown")).upper()
    icon = {"USABLE": "✅", "REVIEW": "⚠️", "DISCARD": "🛑"}.get(status, "•")
    lines = [
        f"# {icon} Cold-chain briefing, {ctx.get('subject', 'consignment')}",
        "",
        f"**Disposition: {status}**, {ctx.get('reason', 'n/a')}  ",
        "*Determined by the deterministic potency model. "
        "This briefing explains the decision; it does not make it.*",
        "",
    ]
    return "\n".join(lines)


def _deterministic_briefing(ctx: dict) -> str:
    """The briefing body. Template-driven, always available."""
    status = str(ctx.get("disposition", "unknown")).lower()
    parts = ["## Situation", ""]

    if status == "empty":
        subject = ctx.get("subject", "This appliance")
        return "\n".join([
            "## Situation", "",
            f"{subject} holds no recorded stock, so there is nothing whose potency "
            "is at risk.", "",
            "## What to do", "",
            "1. Nothing needs doing for stock. Record the next delivery on the platform when it "
            "arrives, so it starts with its own history."])
    if status == "unassessed":
        subject = ctx.get("subject", "This consignment")
        return "\n".join([
            "## Situation", "",
            f"{subject} has not been assessed yet: no storage or transport "
            "exposure has been recorded against it, so no disposition can be "
            "stated.", "",
            "## What to do", "",
            "1. Nothing to act on yet. Tell your facility manager if this consignment has "
            "already arrived."])

    subject = ctx.get("subject", "This consignment")
    facility = ctx.get("facility")
    product = ctx.get("product")
    where = f" at {facility}" if facility else ""
    what = f" ({product})" if product else ""
    parts.append(f"{subject}{what}{where} has been assessed against its "
                 f"temperature history.")

    if ctx.get("freeze_event"):
        parts.append(
            f"\nA **freeze excursion** was recorded (minimum "
            f"{ctx.get('min_temp_c', 'n/a')} degC). For an aluminium-adjuvanted "
            f"product this is irreversible: potency does not return when the vial "
            f"warms back to range, and a vaccine vial monitor will not show it.")
    elif ctx.get("vvm_budget_used_pct") is not None:
        parts.append(
            f"\nHeat exposure has consumed **{ctx['vvm_budget_used_pct']:.1f}%** of "
            f"this product's vaccine-vial-monitor heat budget, at a mean kinetic "
            f"temperature of {ctx.get('mkt_c', 'n/a')} degC over "
            f"{ctx.get('total_hours', 'n/a')} recorded hours.")

    if ctx.get("safe_margin_minutes") is not None:
        parts.append(
            f"\nAt current ambient ({ctx.get('ambient_c', 'n/a')} degC) this appliance "
            f"has approximately **{ctx['safe_margin_minutes']:.0f} minutes** before the "
            f"load crosses {ctx.get('limit_c', 8):g} degC, based on a decay constant "
            f"of {ctx.get('k_per_hour', 'n/a')} per hour "
            f"({ctx.get('k_basis', 'assumed, not yet measured on this appliance')}).")

    parts += ["", "## What the numbers mean", ""]
    if status == "discard":
        parts.append(
            "This stock is no longer of assured potency. Administering it would "
            "record children as immunised without protecting them, which raises "
            "reported coverage while leaving real coverage lower, the failure mode "
            "that matters more than the cost of the doses.")
    elif status == "review":
        parts.append(
            "This stock remains usable but has consumed a substantial share of its "
            "thermal budget. It has less protection left than fresher stock if the "
            "fridge warms again, which is why using it or moving it is a decision "
            "for the facility manager.")
    else:
        parts.append(
            "This stock is within specification. Exposure is being accumulated "
            "across every leg, so the figure above is the consignment's whole "
            "history, not just the most recent episode.")

    return "\n".join(parts) + "\n" + _actions_section(ctx)



# ---------------------------------------------------------------------------


def general_actions(ctx: dict) -> list[str]:
    """Steps any member of staff may take, from the engine's verdict.

    Deliberately limited to protecting the stock, recording what was done and
    telling the facility manager. Decisions (discard, release, transfer, return,
    inspections, orders, training) belong to the manager through a signed action
    request, so they are never written here as instructions.
    """
    status = str(ctx.get("disposition", "")).lower()
    margin = ctx.get("safe_margin_minutes")
    steps: list[str] = []
    if margin is not None and margin <= 30:
        steps.append("If the fridge has lost power or will not cool, move the stock to a packed cooler "
                     "box now. Record it on the platform as a protective action.")
    if ctx.get("freeze_event") or status == "discard":
        steps += ["Do not use this stock. Set it aside, label it QUARANTINE, and keep it cold until a "
                  "decision is made.",
                  "Tell your facility manager. What happens to the stock is their decision, made through "
                  "a signed action request."]
    elif status == "review":
        steps += ["Do not send this stock to another facility.",
                  "Ask your facility manager before using it. Using it is their decision, made through a "
                  "signed action request."]
    elif not steps:
        steps.append("Nothing needs doing beyond the usual checks. Keep the fridge door shut.")
    else:
        steps.append("Keep the fridge door shut, and tell your facility manager.")
    return steps


def _actions_section(ctx: dict) -> str:
    lines = ["", "## What to do", ""]
    lines += [f"{i}. {a}" for i, a in enumerate(general_actions(ctx), start=1)]
    lines += ["", "*These steps are the same for every role and come from the engine's verdict, not from "
                  "the language model.*"]
    return "\n".join(lines)


def _actions_section(ctx: dict) -> str:
    lines = ["", "## What to do", ""]
    lines += [f"{i}. {a}" for i, a in enumerate(general_actions(ctx), start=1)]
    lines += ["", "*These steps are the same for every role and come from the engine's "
                  "verdict.*"]
    return "\n".join(lines)


def generate_briefing(ctx: dict) -> dict:
    """Produce the briefing for one appliance or consignment.

    Returns {"markdown", "mode"}. Always succeeds: it is a template over
    figures the engine has already calculated.
    """
    return {"markdown": _header(ctx) + _deterministic_briefing(ctx), "mode": MODE}


def context_from_storage_result(result: dict, exposure: dict | None = None,
                                facility: str | None = None,
                                doses: int | None = None) -> dict:
    """Build an advisory context from a `storage_risk` simulation result."""
    ctx = {
        "subject": f"Appliance {result.get('asset_id')}",
        "facility": facility,
        "product": result.get("product"),
        "doses": doses,
        "ambient_c": None,
        "safe_margin_minutes": result.get("safe_margin_minutes"),
        "prob_breach_pct": round(result.get("prob_breach", 0.0) * 100, 1),
        "window_hours": (result.get("window") or {}).get("expected_hours"),
        "window_source": (result.get("window") or {}).get("source"),
        "k_per_hour": result.get("k_per_hour"),
        "disposition": "review" if result.get("prob_breach", 0) > 0.15 else "usable",
        "reason": "interruption_risk",
    }
    if exposure:
        verdict = exposure.get("verdict", {})
        ctx.update({
            "disposition": verdict.get("status", ctx["disposition"]),
            "reason": verdict.get("reason", ctx["reason"]),
            "mkt_c": exposure.get("mkt_c"),
            "vvm_budget_used_pct": (exposure.get("vvm_budget_used_fraction") or 0) * 100,
            "freeze_event": exposure.get("freeze_event"),
            "min_temp_c": exposure.get("min_temp_c"),
            "max_temp_c": exposure.get("max_temp_c"),
            "total_hours": exposure.get("total_hours"),
        })
    return ctx
