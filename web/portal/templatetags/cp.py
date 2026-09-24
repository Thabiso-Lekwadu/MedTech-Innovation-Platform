"""Formatting filters shared by every tab. Each mirrors a formatting rule the
Streamlit console already applies, so the two show the same numbers the same
way."""
from __future__ import annotations

from django import template

register = template.Library()

TIER = {"act_now": ("tier-act", "Act now"), "at_risk": ("tier-risk", "At risk"),
        "watch": ("tier-watch", "Watch"), "nominal": ("tier-ok", "Nominal")}
DISPOSITION = {"usable": "ok", "review": "warn", "discard": "bad"}


@register.filter
def get(mapping, key):
    try:
        return mapping.get(key) if hasattr(mapping, "get") else mapping[key]
    except (KeyError, IndexError, TypeError):
        return None


@register.filter
def thousands(value):
    try:
        return f"{int(round(float(value))):,}"
    except (TypeError, ValueError):
        return "n/a" if value in (None, "") else value


@register.filter
def num(value, digits=2):
    try:
        return f"{float(value):.{int(digits)}f}"
    except (TypeError, ValueError):
        return "n/a"


@register.filter
def pct(fraction, digits=1):
    """0.1234 -> 12.3%"""
    try:
        return f"{float(fraction) * 100:.{int(digits)}f}%"
    except (TypeError, ValueError):
        return "n/a"


@register.filter
def pctv(value, digits=1):
    """12.34 -> 12.3% (already a percentage)"""
    try:
        return f"{float(value):.{int(digits)}f}%"
    except (TypeError, ValueError):
        return "n/a"


@register.filter
def minutes_text(minutes):
    if minutes is None:
        return "not within the horizon"
    m = float(minutes)
    if m <= 0:
        return "already"
    if m < 120:
        return f"{m:.0f} min"
    return f"{m / 60:.1f} h"


@register.filter
def ago(seconds):
    if seconds is None:
        return "n/a"
    s = float(seconds)
    if s < 90:
        return f"{s:.0f} s ago"
    if s < 5400:
        return f"{s / 60:.0f} min ago"
    if s < 172800:
        return f"{s / 3600:.1f} h ago"
    return f"{s / 86400:.1f} days ago"


@register.filter
def tier_class(key):
    return TIER.get(key or "", ("tier-none", ""))[0]


@register.filter
def disp_class(status):
    return DISPOSITION.get((status or "").lower(), "muted")


@register.filter
def provenance_class(label):
    label = label or ""
    if "GENUINE" in label:
        return "ok"
    if "SIMULATED" in label or "Wokwi" in label:
        return "warn"
    if "NO PROBE" in label or "STALE" in label:
        return "muted"
    return "bad"


@register.filter
def stamp(value, length=16):
    """ISO timestamp -> 'YYYY-MM-DD HH:MM' without parsing."""
    return (str(value or "")[: int(length)]).replace("T", " ") or "n/a"


@register.filter
def hash_short(value):
    return (str(value or "")[:16] + "…") if value else "n/a"


@register.filter
def signed(value, digits=2):
    try:
        return f"{float(value):+.{int(digits)}f}"
    except (TypeError, ValueError):
        return "n/a"


@register.filter
def label(key):
    return str(key or "").replace("_", " ")


@register.filter
def mul(value, factor):
    """value × factor, or "" when either is missing (hours to minutes, etc.)."""
    try:
        return float(value) * float(factor)
    except (TypeError, ValueError):
        return ""
