"""Audit entries in plain English, for people who read audit trails for a living.

The stored entry is the evidence: structured, hashed, signed. This module only
reads it back as a sentence, so an auditor does not have to decode
`consignment_sealed target=consignment:CON-1 detail={...}`. Nothing here
changes what is stored, and the export carries both the sentence and the raw
fields.
"""
from __future__ import annotations

PHRASES = {
    "login": "signed in",
    "login_failed": "failed to sign in",
    "logout": "signed out",
    "account_locked": "account was locked after repeated failed attempts",
    "session_expired": "session ended automatically",
    "mfa_enrolled": "set up an authenticator app",
    "mfa_verified": "entered a valid authenticator code",
    "mfa_failed": "entered a wrong authenticator code",
    "mfa_reset": "reset the authenticator of",
    "password_changed": "changed their password",
    "view": "opened",
    "personal_data_accessed": "opened personal information:",
    "access_denied": "was refused access to",
    "training_acknowledged": "confirmed training for",
    "advisory_requested": "asked for a plain-language briefing on",
    "export": "downloaded",
    "user_created": "created the account",
    "user_updated": "updated the account",
    "role_changed": "changed the role of",
    "user_unlocked": "unlocked the account",
    "user_deactivated": "deactivated the account",
    "user_reactivated": "reactivated the account",
    "config_changed": "changed the configuration:",
    "chain_verified": "checked the audit trail's integrity",
    "appliance_registered": "registered or updated appliance",
    "appliance_decommissioned": "took out of service appliance",
    "appliance_purged": "permanently deleted the record of appliance",
    "appliance_restored": "returned to service appliance",
    "demo_estate_loaded": "loaded the demonstration appliances",
    "room_sensor_registered": "registered room sensor",
    "stock_in": "recorded stock going into",
    "breakdown_recorded": "logged a breakdown of",
    "breakdown_restored": "recorded the repair of",
    "breakdown_predicted": "asked the breakdown model for a prediction from uploaded readings",
    "ml_retrain_requested": "asked the breakdown model to retrain",
    "ml_model_promoted": "put into production breakdown model",
    "stock_out": "recorded stock leaving",
    "simulator_started": "started the simulated feed",
    "simulator_stopped": "stopped the simulated feed",
    "simulator_event": "injected a simulated event on",
    "simulation_run": "ran an interruption simulation",
    "twin_calibrated": "recalibrated the digital twin of",
    "trip_evaluated": "evaluated a trip",
    "departure_plan_ranked": "ranked departure slots",
    "consignment_created": "raised consignment",
    "consignment_event": "added an event to consignment",
    "consignment_sealed": "sealed consignment",
    "consignment_confirmed": "confirmed delivery of consignment",
    "consignment_verified": "verified consignment",
    "validation_run": "ran the validation suite",
    "reference_place_set": "set the deployment's reference place to",
    "home_facility_set": "set the home facility of",
    "password_reset": "issued a new temporary password for the account",
    "consignment_vehicle_assigned": "assigned a tracker to consignment",
    "consignment_risk_recorded": "recorded the simulated journey risk on consignment",
    "privacy_acknowledged": "confirmed they read privacy notice version",
    "consent_given": "gave consent for their",
    "consent_withdrawn": "withdrew consent for their",
    "personal_data_exported": "downloaded a copy of their own information",
    "personal_data_erased": "erased the personal information of account",
    "action_requested": "asked for approval of",
    "action_recorded": "recorded a protective action,",
    "action_approved": "approved and signed",
    "action_rejected": "rejected",
    "action_reviewed": "reviewed and signed",
    "action_completed": "recorded as carried out",
    "action_cancelled": "cancelled",
    "action_signature_failed": "gave a wrong authenticator code while signing",
}

AREAS = {"monitor": "the Cold Chain Monitor", "simulation": "the Interruption Simulator",
         "twin": "Digital Twins", "dispatch": "Dispatch & Routing", "weather": "Weather & Ambient",
         "advisory": "Guidance", "breakdown": "Breakdown Risk", "validation": "Validation", "audit": "the Audit Trail",
         "users": "Users", "system": "System", "data": "the Data browser"}


def _d(event, key, default=""):
    return (event.detail or {}).get(key, default)


def describe(event) -> str:
    """One sentence: who did what, to what, with the facts that matter."""
    system_action = event.action in ("config_changed", "role_changed", "chain_verified") and not event.actor_username
    who = event.actor_username or ("The system" if system_action else "Someone (not signed in)")
    verb = PHRASES.get(event.action, event.action.replace("_", " "))
    a, t = event.action, event.target_id

    if a == "view":   # written before navigation stopped being recorded
        area = AREAS.get(event.target_type, event.target_type)
        return f"{who} opened {area}" + (f", appliance {t}" if t else "")
    if a == "personal_data_accessed":
        flt = _d(event, "filter")
        searched = {k: v for k, v in (event.detail or {}).items()
                    if k in ("action", "user", "outcome", "since", "until", "q") and v}
        tail = f" (filtered: {flt})" if flt else (
            " (searched: " + ", ".join(f"{k} {v}" for k, v in searched.items()) + ")" if searched else "")
        return f"{who} opened {_d(event, 'what') or AREAS.get(event.target_type, event.target_type)}{tail}"
    if a == "access_denied":
        return (f"{who} was refused {AREAS.get(t, t)} "
                f"(needs permission: {_d(event, 'permission', 'n/a')}; page {_d(event, 'path')})")
    if a == "login_failed":
        reason = _d(event, "reason", "unknown reason")
        return f"{who} failed to sign in ({reason})"
    if a == "export":
        what = {"audit": "the audit trail as CSV", "certificate": f"the {_d(event, 'format')} certificate of consignment {t}",
                "departure_plan": f"a departure plan from {t}", "briefing": f"the briefing for {t}",
                "validation_report": "the validation report", "forecast_record": "the forecast record",
                "data_table": f"the {t} table as CSV"}
        return f"{who} downloaded {what.get(event.target_type, event.target_type)}"
    if a == "stock_in":
        return (f"{who} recorded {_d(event, 'quantity')} {_d(event, 'unit')} of {_d(event, 'product')} "
                f"(lot {_d(event, 'lot') or 'not given'}) going into {t}, batch {_d(event, 'batch')}")
    if a == "stock_out":
        return f"{who} recorded {_d(event, 'doses')} doses leaving {_d(event, 'asset')} (batch {t}), reason: {_d(event, 'reason')}"
    if a == "trip_evaluated":
        return (f"{who} evaluated a trip from {_d(event, 'origin')} to {_d(event, 'destination')}; "
                f"the engine's verdict was {str(_d(event, 'disposition')).upper()}")
    if a == "departure_plan_ranked":
        return (f"{who} ranked departure slots from {_d(event, 'origin')} to {_d(event, 'destination')} "
                f"under the '{_d(event, 'scenario')}' scenario")
    if a == "simulation_run":
        return (f"{who} simulated a {_d(event, 'hours')} h interruption ({_d(event, 'cause')}, "
                f"{_d(event, 'trials')} trials)")
    if a == "validation_run":
        d = event.detail or {}
        return f"{who} ran the validation suite: {', '.join(f'{k} {v}' for k, v in d.items())}"
    if a == "consignment_created":
        return f"{who} raised consignment {t} from {_d(event, 'origin')} to {_d(event, 'destination')}"
    if a == "consignment_event":
        return f"{who} added a '{_d(event, 'event_type')}' entry to consignment {t}"
    if a in ("consignment_sealed", "consignment_confirmed"):
        return f"{who} {verb} {t} at {_d(event, 'facility')}"
    if a == "reference_place_set":
        return (f"{who} {verb} {_d(event, 'facility')} ({_d(event, 'name')}), "
                f"replacing {_d(event, 'previous') or 'nothing'}")
    if a == "home_facility_set":
        return f"{who} {verb} {_d(event, 'username')} to {_d(event, 'facility')}"
    if a == "consignment_vehicle_assigned":
        return f"{who} {verb} {t}: {_d(event, 'vehicle')}"
    if a == "consignment_risk_recorded":
        return f"{who} {verb} {t}: {_d(event, 'disposition')}"
    if a == "role_changed":
        return f"{who} changed the role of {_d(event, 'username') or 'user ' + t}: {_d(event, 'change')} {', '.join(_d(event, 'roles', []) or [])}"
    if a in ("user_created", "user_updated"):
        return f"{who} {verb} {_d(event, 'username') or t}" + ("" if _d(event, "is_active", True) else " (inactive)")
    if a == "config_changed":
        d = event.detail or {}
        if "roles_resynced" in d:
            return (f"{who} reset the permissions of {', '.join(d['roles_resynced'])} to the role matrix "
                    f"in portal/rbac.py (this happens when the platform is updated and migrate is run)")
        if "permissions" in d:
            return f"{who} changed the permissions of the {t} role ({d['permissions']})"
        return f"{who} changed the configuration: " + "; ".join(f"{k} {v}" for k, v in d.items())
    if a == "chain_verified":
        return f"{who} checked the audit trail: {_d(event, 'entries')} entries" + (
            " intact" if event.outcome == "success" else f", broken at entry {_d(event, 'first_bad_seq')}")
    if a == "advisory_requested":
        return f"{who} asked for a briefing on {t} ({_d(event, 'mode')} mode)"
    if a == "simulator_event":
        return f"{who} injected a '{_d(event, 'event')}' on {t} in the simulated feed"
    if a == "training_acknowledged":
        return f"{who} confirmed training for {AREAS.get(t, t)} (statement {_d(event, 'statement_version')})"
    if a == "personal_data_exported":
        return f"{who} {verb}"
    if a == "personal_data_erased":
        return f"{who} {verb} {_d(event, 'username') or t} ({_d(event, 'reason') or 'no reason given'})"
    if a.startswith("action_") and a != "action_signature_failed":
        what = _d(event, "label") or _d(event, "action")
        tail = f" ({what} on {_d(event, 'asset_id')})" if what else ""
        note = _d(event, "note")
        return f"{who} {verb} request {t}{tail}" + (f": \u201c{note}\u201d" if note else "")
    if t:
        return f"{who} {verb} {t}"
    return f"{who} {verb}"
