"""ColdProof SA, operations dashboard.

Successor to EcoTransit's 5-tab Streamlit app (Tracker / Reporting Desk /
Prediction / AI Report / Weather), remapped to the vaccine domain and with a sixth
tab the original lacked.

  1. Cold Chain Monitor   was Customer Route Tracker
  2. Interruption Risk    NEW, the storage leg, where vaccines actually live
  3. Dispatch & Routing   was Journey Prediction (keeps the departure-slot matrix)
  4. Weather & Ambient    was Route Weather Analytics
  5. AI Advisory          was AI Business Report
  6. Validation           NEW, the evidence tab, failures included

Design rule carried over from the original and worth keeping: the dashboard never
invents data. If the backend has not produced something, the tab says so.

Run:  streamlit run app/dashboard.py
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime

import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from route_map import route_map_html  # noqa: E402

# The service now requires COLDPROOF_SERVICE_TOKEN once the platform is set up
# (web/init_platform.py writes it to `.env`). This process imported nothing
# that reads `.env`, so it is loaded here, before the first os.environ read.
try:
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
    from coldproof_sa.lib.weather_engine import load_dotenv as _load_dotenv
    _load_dotenv()
except Exception:  # pragma: no cover - the console still runs without it
    pass

BACKEND = os.environ.get("COLDPROOF_BACKEND_URL", "http://127.0.0.1:8000")
TIMEOUT = 20.0

#: Seconds between silent refreshes of the live monitor panel. 0 disables it.
#: Five seconds is a deliberate choice: a probe posts at most every couple of
#: seconds, a fridge is a slow thermal system, and a shorter interval only adds
#: request load for numbers that cannot have moved meaningfully.
LIVE_REFRESH_SECONDS = float(os.environ.get("COLDPROOF_DASHBOARD_REFRESH", "5"))

#: `st.fragment` landed in Streamlit 1.37 (as `st.experimental_fragment` before
#: that). Resolve it once rather than assuming a version: an older Streamlit
#: then degrades to a single render instead of crashing the whole dashboard.
_FRAGMENT = getattr(st, "fragment", None) or getattr(st, "experimental_fragment", None)

st.set_page_config(page_title="ColdProof SA", page_icon="💉", layout="wide",
                   initial_sidebar_state="expanded")

# ---------------------------------------------------------------------------
PALETTE = {
    "ok": "#1a7f5a", "warn": "#b5730f", "bad": "#b3261e",
    "cold": "#1f6feb", "muted": "#6b7280",
}

st.markdown("""
<style>
  .block-container {padding-top: 2.2rem; max-width: 1500px;}
  div[data-testid="stMetricValue"] {font-size: 1.55rem;}
  .cp-card {border:1px solid rgba(128,128,128,.25); border-radius:10px;
            padding:.85rem 1rem; margin-bottom:.6rem;}
  .cp-tag {display:inline-block; padding:.1rem .5rem; border-radius:999px;
           font-size:.72rem; font-weight:600; letter-spacing:.02em;}
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
#: Endpoints that are legitimately slow and must not be judged by TIMEOUT.
#: The first advisory loads a 1.5B-parameter model and then generates up to 700
#: tokens on CPU; 20 s is not remotely enough, and the timeout was being
#: reported as "Backend unreachable" while the server was working perfectly
#: (the log showed the model loading and `[AI] Local model ready` seconds
#: after the dashboard had already given up).
SLOW_PATHS = {
    "/v1/ai/advisory": 600.0,
    # Routing walks the national graph. A cold pair on a 1.6 million node graph
    # is seconds, not milliseconds, and the same pair a second time is served
    # from the route cache. 20 s was cutting off work that was about to finish.
    "/v1/trip/evaluate": 90.0,
    "/v1/trip/plan": 180.0,
    "/v1/fleet/progress": 90.0,
    "/v1/routes/compare": 180.0,
}

#: What each slow path is actually doing, so a timeout names the right cause.
#: Every read timeout used to claim a language model was loading, including on
#: the routing endpoints, which never touch it. That sent the reader to watch
#: the log for a line that was never going to appear.
SLOW_PATH_REASON = {
    "/v1/ai/advisory": ("The first briefing loads a 1.5B model and generates on "
                        "CPU, which can take minutes. Watch the log for `[AI] "
                        "Local model ready`; the model stays loaded, so later "
                        "calls are fast."),
    "/v1/trip/evaluate": ("Routing walks the national road graph. The first "
                          "search on a pair takes a few seconds; the same pair "
                          "again is served from cache."),
    "/v1/trip/plan": ("Ranking departure windows evaluates the trip once per "
                      "candidate slot, so it costs more than a single trip."),
    "/v1/fleet/progress": ("This evaluates the planned trip before it can "
                           "measure the vehicle against it."),
    "/v1/routes/compare": ("This searches the graph three times, once per "
                           "weighting, to report the difference honestly."),
}


def _svc_headers() -> dict:
    """The service token, when the service requires one (see app/backend.py).

    This console is the legacy operator view. It has no sign-in of its own, so
    it must only ever run on the same machine as the service, bound to
    127.0.0.1. The platform in web/ is the signed-in, role-checked interface.
    """
    token = os.environ.get("COLDPROOF_SERVICE_TOKEN", "").strip()
    return {"Authorization": f"Bearer {token}"} if token else {}


def _timeout_for(path: str) -> float:
    for prefix, seconds in SLOW_PATHS.items():
        if path.startswith(prefix):
            return seconds
    return TIMEOUT


def _why_slow(path: str) -> str:
    for prefix, reason in SLOW_PATH_REASON.items():
        if path.startswith(prefix):
            return reason
    return ""


def _explain_request_failure(path: str, exc: Exception) -> str:
    """Say which failure this is. They have different fixes.

    A read timeout means the backend ANSWERED the connection and is still
    working, calling that "unreachable" sends you to check whether the server
    is running, which it demonstrably is.
    """
    if isinstance(exc, requests.exceptions.ReadTimeout):
        return (f"`{path}` did not answer within {_timeout_for(path):.0f}s. The "
                f"backend is running and still working. "
                f"{_why_slow(path) or 'Try again in a moment.'}")
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return (f"Could not open a connection to {BACKEND}, nothing accepted "
                f"it. Is uvicorn running, and on that host and port?")
    if isinstance(exc, requests.exceptions.ConnectionError):
        return (f"Backend unreachable at {BACKEND}, connection refused. Start "
                f"it with `uv run uvicorn app.backend:app --port 8000`.")
    return f"Request to `{path}` failed, {exc}"


def api_get(path: str, silent: bool = False, **params):
    try:
        r = requests.get(f"{BACKEND}{path}", params=params, headers=_svc_headers(),
                         timeout=_timeout_for(path))
        if r.status_code == 503:
            if not silent:
                st.warning(f"Not available yet: {r.json().get('detail', path)}")
            return None
        r.raise_for_status()
        return r.json()
    except requests.RequestException as exc:
        if not silent:
            st.error(_explain_request_failure(path, exc))
        return None


def api_get_bytes(path: str, **params) -> bytes | None:
    """GET something that is not JSON, such as the certificate PDF.

    Returns None on any failure so a download button can be withheld rather
    than offered and then handing over an error page with a .pdf on the end of
    its name.
    """
    try:
        r = requests.get(f"{BACKEND}{path}", params=params, headers=_svc_headers(),
                         timeout=_timeout_for(path))
        if r.status_code >= 400:
            return None
        return r.content
    except requests.RequestException:
        return None


def api_post(path: str, body: dict | None = None, silent: bool = False, **params):
    try:
        r = requests.post(f"{BACKEND}{path}", json=body or {}, params=params,
                          headers=_svc_headers(),
                          timeout=_timeout_for(path))
        if r.status_code >= 400:
            if not silent:
                st.error(f"{r.status_code}: {r.json().get('detail', r.text[:200])}")
            return None
        return r.json()
    except requests.RequestException as exc:
        if not silent:
            st.error(_explain_request_failure(path, exc))
        return None


def api_delete(path: str, silent: bool = False, **params):
    """DELETE, returning `(payload, error_text)`.

    Unlike the other two helpers this hands the error text back rather than
    only painting it, because a refused delete is something the caller has to
    react to, a purge without its confirmation, for instance, comes back as a
    400 whose body is the instruction for how to proceed, and swallowing it
    would leave a button that silently does nothing.
    """
    try:
        r = requests.delete(f"{BACKEND}{path}", params=params, headers=_svc_headers(),
                            timeout=_timeout_for(path))
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text[:300])
            except ValueError:
                detail = r.text[:300]
            if not silent:
                st.error("%s: %s" % (r.status_code, detail))
            return None, str(detail)
        return r.json(), None
    except requests.RequestException as exc:
        message = _explain_request_failure(path, exc)
        if not silent:
            st.error(message)
        return None, message


def api_get_sticky(path: str, cache_key: str, **params):
    """Fetch, but keep the last good payload when a poll misses.

    Returns `(payload, is_stale)`. Inside an auto-refreshing panel a transient
    failure must not blank the numbers: an empty frame between two good frames
    is exactly the flicker this design is trying to avoid, and it also makes a
    working system look broken. The panel shows the previous values and marks
    them stale instead.
    """
    data = api_get(path, silent=True, **params)
    stamp_key, value_key = f"_sticky_at::{cache_key}", f"_sticky::{cache_key}"
    if data is not None:
        st.session_state[value_key] = data
        st.session_state[stamp_key] = datetime.now()
        return data, False
    return st.session_state.get(value_key), True


def sticky_age_seconds(cache_key: str) -> float | None:
    stamp = st.session_state.get(f"_sticky_at::{cache_key}")
    return None if stamp is None else (datetime.now() - stamp).total_seconds()


def _humanise_seconds(seconds: float) -> str:
    """An age in the units a person would say it in.

    "2 min ago" and "1.7 h ago" read instantly; "6120 seconds" does not, and a
    freshness figure nobody can read at a glance is not a freshness figure.
    """
    seconds = float(seconds)
    if seconds < 90:
        return "%.0f s ago" % seconds
    if seconds < 5400:
        return "%.0f min ago" % (seconds / 60.0)
    if seconds < 172800:
        return "%.1f h ago" % (seconds / 3600.0)
    return "%.1f days ago" % (seconds / 86400.0)


def disposition_tag(status: str) -> str:
    colour = {"usable": PALETTE["ok"], "review": PALETTE["warn"],
              "discard": PALETTE["bad"]}.get(status, PALETTE["muted"])
    status = status or "n/a"
    return (f"<span class='cp-tag' style='background:{colour}22;color:{colour};"
            f"border:1px solid {colour}55'>{status.upper()}</span>")


def provenance_tag(label: str) -> str:
    if "GENUINE" in label:
        colour, icon = PALETTE["ok"], "✔"
    elif "SIMULATED" in label or "Wokwi" in label:
        colour, icon = PALETTE["warn"], "◐"
    elif "NO PROBE" in label or "STALE" in label:
        colour, icon = PALETTE["muted"], "○"
    else:
        colour, icon = PALETTE["bad"], "!"
    return (f"<span class='cp-tag' style='background:{colour}18;color:{colour};"
            f"border:1px solid {colour}44'>{icon} {label}</span>")


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
health = api_get("/health", silent=True)

with st.sidebar:
    st.markdown("### 💉 ColdProof SA")
    st.caption("Vaccine & perishable-medicine cold-chain integrity")

    if health is None:
        st.error("Backend offline")
        st.code("uvicorn app.backend:app --port 8000", language="bash")
        st.stop()

    st.success("Backend online")
    st.metric("Facilities registered", f"{health['facilities']:,}")
    st.metric("Assets monitored", health["assets_monitored"])

    graph_ok = health.get("graph_loaded")
    meta = health.get("graph_meta") or {}
    if graph_ok:
        st.metric("Road graph edges", f"{meta.get('edges_main', 0):,}")
        # `.get(key, 0)` returns None when the key is PRESENT and null, which it
        # is in a degraded run's metrics, and None * 100 raises. The default
        # only applies to a missing key.
        stranded = (meta.get("stranded_fraction") or 0) * 100
        if stranded > 5:
            st.warning(f"{stranded:.1f}% of nodes stranded on islands")
    else:
        st.warning("No national road graph")
        st.caption("Routing returns flagged straight-line estimates. "
                   "Build it with `uv run coldproof-build --roads --graph` "
                   "(needs the geo extra: `uv sync --extra geo`).")
        reason = meta.get("reason")
        if reason:
            # Surface WHY, not just that it is absent: "no extract on disk" and
            # "the extract on disk was built for a different bbox" look identical
            # here but have different fixes, and this panel is where someone
            # decides what to run next.
            st.caption(f"Reason: {reason}")

    tw = health.get("twins") or {}
    if tw.get("count"):
        st.metric("Digital twins", tw["count"],
                  delta=f"{tw['field_calibrated']} field-calibrated",
                  delta_color="normal" if tw["field_calibrated"] else "off")
        if not tw["field_calibrated"]:
            st.caption("No twin has field evidence yet, every calibration so far "
                       "came from simulated telemetry and is labelled as such.")
    else:
        st.caption("**Digital twins:** none yet, `kedro run --pipeline digital_twin`")

    ai = health.get("ai", {})
    st.caption(f"**AI:** {ai.get('mode', '?')}"
               + (f" ({ai.get('model')})" if ai.get("mode") == "local_llm" else ""))
    st.caption(f"**Weather:** {health.get('weather_provider', '?')}")

    src = health.get("facility_sources", {})
    if src:
        st.caption("**Facility sources:** " + ", ".join(f"{k} {v}" for k, v in src.items()))

    st.divider()
    st.caption("TRL 4 prototype. Not a registered medical device. "
               "Simulated data is labelled as such throughout.")


tabs = st.tabs([
    "🌡️ Cold Chain Monitor",
    "⚡ Interruption Simulator",
    "🧬 Digital Twins",
    "🚚 Dispatch & Routing",
    "🌤️ Weather & Ambient",
    "🤖 AI Advisory",
    "🧪 Validation",
])

# ---------------------------------------------------------------------------
# Shared pickers
#
# These exist because the register form used to be three free-text boxes with
# "CLIN-KZN-01" typed into one of them. A free-text facility id, in a system
# holding 1,831 real registered facilities, is not a shortcut, it is a way to
# create an appliance nobody can find: the id resolves to nothing, the ambient
# lookup silently falls back to 25 degC, and the routing engine cannot place it.
# ---------------------------------------------------------------------------
@st.cache_data(ttl=300, show_spinner=False)
def _facility_search(term: str, kind: str | None, limit: int = 40):
    """Facility lookup against the real register.

    Cached: the register does not change between keystrokes, and an uncached
    search would re-query the backend on every rerun of every widget on the page.
    """
    params = {"limit": limit}
    if term:
        params["q"] = term
    if kind:
        params["kind"] = kind
    payload = api_get("/v1/facilities", silent=True, **params)
    return (payload or {}).get("facilities", [])


@st.cache_data(ttl=300, show_spinner=False)
def _product_catalogue() -> dict:
    """The product catalogue, from the engine.

    The picker is GENERATED from this rather than maintained beside it, so a
    product added to `EPI_PRODUCTS` shows up here without anybody having to
    remember a second list.
    """
    return api_get("/v1/products", silent=True) or {}


def facility_picker(label: str, key: str, default_query: str = "",
                    kind: str | None = None, help: str | None = None):
    """Search-and-select over the real facility register.

    Returns a facility dict, or None when nothing matched, and says so, rather
    than falling back to a plausible-looking default.
    """
    col_q, col_pick = st.columns([1, 2])
    term = col_q.text_input("Search %s" % label.lower(), default_query,
                            key="%s_q" % key,
                            placeholder="clinic, hospital or depot name",
                            help=help)
    matches = _facility_search(term.strip(), kind)
    if not matches:
        col_pick.selectbox(label, ["no match"], key="%s_empty" % key,
                           disabled=True)
        st.caption("<span style='color:%s'>No registered facility matches that. "
                   "Try part of the name, or clear the box to list the "
                   "register.</span>" % PALETTE["bad"], unsafe_allow_html=True)
        return None
    labels = []
    for f in matches:
        suffix = " · %s" % f["province"] if f.get("province") else ""
        labels.append("%s · %s%s" % (f["name"], f["facility_id"], suffix))
    chosen = col_pick.selectbox(label, labels, key=key)
    return matches[labels.index(chosen)]


def product_picker(label: str, key: str, default: str | None = None):
    """Select a product by its display name, and show what that choice means.

    Returns (product_key, product_payload). The payload carries the storage
    window, freeze point, VVM class and presentation, so nothing downstream has
    to know anything about vaccines.
    """
    catalogue = _product_catalogue()
    if not catalogue:
        st.warning("Product catalogue unavailable, the backend did not answer.")
        return None, {}
    keys = list(catalogue)
    labels = [catalogue[k].get("label", k) for k in keys]
    index = keys.index(default) if default in keys else 0
    chosen = st.selectbox(label, labels, index=index, key=key)
    product_key = keys[labels.index(chosen)]
    return product_key, catalogue[product_key]


def product_facts(product: dict) -> None:
    """The three facts about a product that change what an operator should do.

    Rendered wherever a product is chosen, because "hexavalent" tells a user
    nothing and "2-8 degC, destroyed by one freeze, VVM7" tells them everything
    they need.
    """
    if not product:
        return
    lo, hi = product.get("storage_window_c", [2.0, 8.0])
    cols = st.columns(3)
    cols[0].metric("Storage window", "%g to %g °C" % (lo, hi),
                   help="The manufacturer's label limits. A regulatory "
                        "boundary, not a destruction threshold.")
    if product.get("freeze_sensitive"):
        cols[1].metric("Freeze point", "%g °C" % product["freeze_point_c"],
                       delta="destroyed by one freeze", delta_color="inverse",
                       help="Freeze-sensitive. %.0f minutes below this point is "
                            "irreversible, and a vaccine vial monitor registers "
                            "nothing at all."
                            % product.get("freeze_dwell_minutes", 15.0))
    else:
        cols[1].metric("Freeze point", "tolerates freezing",
                       help="Freeze-dried. The sealed vial survives freezing, "
                            "but the diluent does not, and a reconstituted vial "
                            "does not.")
    vvm = product.get("vvm_class", "none")
    days = product.get("vvm_days_at_37c")
    cols[2].metric("Heat budget", vvm if vvm != "none" else "no VVM",
                   delta=None if days is None else "%g days at 37 °C" % days,
                   delta_color="off",
                   help="Heat damage is cumulative, not a threshold. This is "
                        "the WHO vial-monitor category: days to the discard "
                        "endpoint at a sustained 37 degC.")
    # A bordered block and not an expander, deliberately.
    #
    # Streamlit refuses to nest an expander inside an expander, and it refuses
    # at render time with an exception that takes the whole page down, not with
    # a warning. This panel is drawn wherever a product is chosen, and one of
    # those places is inside the register-an-appliance expander, so an expander
    # here is a crash waiting for somebody to open that form. The rule the
    # harness now enforces is the same one Streamlit enforces, so a helper that
    # opens an expander can never be called from inside one again.
    box = st.container(border=True)
    box.markdown("**Why there is no single spoiling temperature**")
    box.markdown(product.get("spoil_point_note", ""))
    if product.get("storage_note"):
        box.markdown("**This product:** %s" % product["storage_note"])
    if product.get("presentation"):
        line = "Presentation: %s · %s dose(s) per vial" % (
            product["presentation"], product.get("doses_per_vial", 1))
        if product.get("epi_schedule"):
            line += " · EPI schedule: %s" % product["epi_schedule"]
        box.caption(line)
    if product.get("stability_source"):
        box.caption("Thermal figures from: %s" % product["stability_source"])


# ===========================================================================
# 1. COLD CHAIN MONITOR
# ===========================================================================
# ---------------------------------------------------------------------------
# The live monitor, as a FRAGMENT.
#
# Streamlit re-runs the whole script on interaction, so the obvious way to show
# new readings, `st.rerun()` on a timer, repaints every tab and the page
# visibly blinks. A fragment re-runs ONLY its own subtree: the surrounding page,
# the tab strip, the sidebar and the other tabs are untouched, so new readings
# appear in place with no flash, no scroll jump and no lost widget state.
#
# Two further things keep it unnoticeable:
#   * `api_get_sticky` holds the last good payload, so a transient miss
#     re-renders the previous numbers instead of blanking the panel. A blank
#     frame between two good frames IS the flicker people notice.
#   * failures are silent inside the panel. An auto-refreshing widget that
#     raises a red banner every few seconds is worse than a slightly stale
#     number.
#
# WHAT MUST NOT GO IN HERE: anything a user interacts with and then reads the
# result of. The register form and the holdover-test form were originally inside
# this function, and the consequence was a bug that only appeared when you
# actually used the product, you pressed "Fold into the twin", the fit results
# rendered, and five seconds later the fragment re-ran, the button read False
# again, and the results VANISHED. Same for the "Registered" confirmation. Both
# forms now live outside the fragment, below.
# ---------------------------------------------------------------------------
def _reading_chart(asset: dict) -> None:
    """The appliance's recent trace, drawn against the limits that govern it.

    Plotting the temperature on its own was a missed opportunity: a reading only
    means something relative to its window, so the window is drawn with it.
    """
    asset_id = asset["asset_id"]
    history = api_get("/v1/assets/%s/history" % asset_id, silent=True, limit=400)
    readings = (history or {}).get("readings", [])

    if len(readings) > 1:
        frame = pd.DataFrame(readings)
        frame["ts"] = pd.to_datetime(frame["ts"], format="mixed", utc=True)
        chart = frame.set_index("ts")[["temp_c"]].rename(
            columns={"temp_c": "Temperature (°C)"})
        limits = asset.get("limits") or {}
        lower, upper = limits.get("lower_c"), limits.get("upper_c")
        colours = None
        if lower is not None and upper is not None:
            chart["Lower limit"] = lower
            chart["Upper limit"] = upper
            colours = [PALETTE["cold"], PALETTE["muted"], PALETTE["muted"]]
        st.line_chart(chart, height=190, color=colours)
        st.caption("The **appliance's own probe trace**: the air (or buffered "
                   "probe) temperature inside this unit, against the limits "
                   "that govern it. It is one line per appliance, not per "
                   "batch. Each batch's estimated vial temperature, which lags "
                   "this line by its packaging, is in the stock panel above.")
        return

    # No trace. Say why, and say what to do about it, rather than leaving a gap
    # where a chart should be. An appliance with no feed is the NORMAL case for
    # an estate where one probe has been fitted so far, and a dash with no
    # explanation beside it reads as a broken panel.
    st.markdown(
        "<div class='cp-card' style='border-left:4px solid %s'>"
        "<b>No readings yet for %s.</b><br>"
        "<span style='color:%s;font-size:.85rem'>"
        "This appliance is registered, and its thermal model is in use for the "
        "risk numbers above, but no probe has reported against it, so there is "
        "nothing to chart and the live KPIs read “n/a”. That is the honest state, "
        "not a fault.</span></div>"
        % (PALETTE["muted"], asset_id, PALETTE["muted"]),
        unsafe_allow_html=True)
    with st.expander("Start a feed for %s" % asset_id):
        st.markdown(
            "**A physical probe**: flash `hardware/esp32_coldproof` with "
            "`ASSET_ID \"%s\"` and point it at the MQTT bridge. Readings arrive "
            "tagged `hardware` and count as field evidence.\n\n"
            "**A simulated feed**, for a demonstration: press **Start live "
            "feed** in the Live feed panel at the top of this screen. Every "
            "appliance then runs its own registered thermal model and publishes "
            "what its probe would read, tagged `local_sim`, so it can never "
            "become evidence about a physical appliance." % asset_id)


TIER_STYLE = {
    "act_now": ("🛑", "bad", "Act now"),
    "at_risk": ("⚠️", "warn", "At risk"),
    "watch": ("◐", "muted", "Watch"),
    "nominal": ("✔", "ok", "Nominal"),
}


def _asset_card(asset: dict) -> None:
    priority = asset.get("priority") or {}
    tier_key = priority.get("tier_key")
    if tier_key in TIER_STYLE:
        icon, colour_key, label = TIER_STYLE[tier_key]
        colour = PALETTE[colour_key]
        st.markdown(
            "<span class='cp-tag' style='background:%s22;color:%s;"
            "border:1px solid %s55'>%s %s &nbsp;·&nbsp; #%s</span> "
            "<span style='color:%s;font-size:.82rem'>%s</span>"
            % (colour, colour, colour, icon, label, priority.get("rank", "?"),
               PALETTE["muted"], priority.get("headline", "")),
            unsafe_allow_html=True)

    head = st.columns([3, 1.4, 1.4, 1.4, 2.4])

    doses_note = "%s doses" % format(asset.get("doses") or 0, ",")
    if asset.get("doses_are_estimated") and asset.get("vials") is not None:
        doses_note = "%s vials ≈ %s doses (est.)" % (
            format(asset["vials"], ","), format(asset.get("doses") or 0, ","))
    product = asset.get("product_detail") or {}
    head[0].markdown(
        "**%s** · %s  \n<span style='color:%s;font-size:.82rem'>%s · %s</span>"
        % (asset["asset_id"], product.get("label", asset["product"]),
           PALETTE["muted"],
           asset.get("appliance_model") or asset.get("kind", "appliance"),
           doses_note), unsafe_allow_html=True)

    temp = asset["last_temp_c"]
    limits = asset.get("limits") or {}
    lo = limits.get("lower_c", asset["target_range_c"][0])
    hi = limits.get("upper_c", asset["target_range_c"][1])
    in_range = temp is not None and lo <= temp <= hi
    head[1].metric(
        "Temperature", "%.2f °C" % temp if temp is not None else "n/a",
        delta=None if temp is None else ("in range" if in_range
                                         else "OUT OF RANGE"),
        delta_color="normal" if in_range else "inverse",
        help="Judged against %g–%g °C, the tighter of this product's label "
             "window and this appliance's own alarm band. Upper bound from: %s."
             % (lo, hi, limits.get("upper_source", "product label")))

    exposure = asset["exposure"]
    mkt = exposure.get("mkt_c")
    head[2].metric("MKT", "%.2f °C" % mkt if mkt is not None else "n/a",
                   help="Mean Kinetic Temperature, the single steady "
                        "temperature that would do the same cumulative damage "
                        "as the whole recorded history. Exceeds the arithmetic "
                        "mean whenever there have been excursions.")

    used = exposure.get("vvm_budget_used_fraction")
    head[3].metric("Heat budget used",
                   "%.2f%%" % (used * 100) if used is not None else "n/a",
                   help="Share of this product's WHO vial-monitor heat budget "
                        "consumed (%s). 100%% is the discard endpoint. Heat "
                        "damage is cumulative, so this only ever rises."
                        % product.get("vvm_class", "no VVM"))

    head[4].markdown(disposition_tag(asset["disposition"]) + "<br>"
                     + provenance_tag(asset["data_feed_source"]),
                     unsafe_allow_html=True)

    calibration = asset.get("calibration", {})
    k_used = asset.get("k_per_hour_in_use", asset["k_per_hour"])
    source = calibration.get("parameter_source")
    if source == "digital_twin":
        episodes = calibration.get("calibrations", 0)
        k_note = ("decay constant **k = %.3f/h** ±%.0f%% *(learned from %d "
                  "episode%s%s)*"
                  % (k_used, calibration.get("k_uncertainty_pct") or 0.0,
                     episodes, "s" if episodes != 1 else "",
                     "" if calibration.get("field_calibrated") else ", simulated"))
    elif source == "digital_twin_conservative_bound":
        k_note = ("decay constant **k = %.3f/h** *(configured, the twin learned "
                  "%s/h from simulated data only, which would lengthen the "
                  "margin, so it is not used)*"
                  % (k_used, calibration.get("k_learned_per_hour")))
    else:
        k_note = "decay constant **k = %.3f/h** *(assumed, not measured)*" % k_used

    detail = st.columns([1, 1, 1, 1])
    detail[0].caption(k_note)
    minutes = asset.get("minutes_to_limit")
    if minutes is None:
        margin_text = "**holds**, the room is cooler than its limit"
    else:
        margin_text = "**%.0f min** to a limit if cooling stops now" % minutes
    detail[1].caption("latent reserve **%.1f h** · limits **%g–%g °C**  \n%s"
                      % (asset["latent_reserve_hours"], lo, hi, margin_text))
    detail[2].caption("min **%s** °C · max **%s** °C"
                      % (exposure.get("min_temp_c", "n/a"),
                         exposure.get("max_temp_c", "n/a")))
    detail[3].caption("**%.1f h** recorded · %s readings"
                      % (exposure.get("total_hours", 0),
                         asset["reading_count"]))

    # A device-level finding is not a product-level finding, and separating them
    # is what stops a failing thermostat hiding behind a wide label.
    if asset.get("device_alarm"):
        st.warning("**%s is %s.** The stock may still be inside its product "
                   "window, this is a finding about the appliance, and it is "
                   "how a degrading unit announces itself before it spoils "
                   "anything." % (asset["asset_id"], asset["device_alarm"]),
                   icon="🔧")

    assessment = asset.get("sensor_assessment") or {}
    spec = assessment.get("sensor") or {}
    spec_range = spec.get("range_c", [0, 0])
    if assessment.get("freeze_detection") == "blind":
        st.error(
            "**%s cannot detect freezing.** Its range starts at %.0f °C, so a "
            "sub-zero excursion would not appear in this record at all. “No "
            "freeze event” from this instrument means “no freeze event "
            "**measurable**”, and for a freeze-sensitive product those are not "
            "the same claim, which is why this asset reads REVIEW rather than "
            "USABLE. Fit a DHT22 (−40 to +80 °C), a TMP117 (±0.1 °C) or an "
            "SHT4x." % (spec.get("name", "This probe"), spec_range[0]),
            icon="🌡️")
    elif assessment.get("freeze_detection") == "simulated":
        st.info("Simulated feed (%s), demonstrates the pipeline, proves "
                "nothing about a physical appliance."
                % spec.get("name", "no instrument"), icon="🧪")
    elif spec and not spec.get("meets_pqs_accuracy", True):
        st.warning("**%s** accuracy ±%s °C against a %g °C window. WHO PQS "
                   "E006 asks for ±0.5 °C."
                   % (spec.get("name"), spec.get("accuracy_c"), hi - lo))
    elif spec.get("can_detect_freezing") and not spec.get("calibration_verified_here"):
        st.caption("Probe: **%s** (±%s °C, %.0f to %.0f °C), covers both sides "
                   "of the window. Not yet verified against a reference in this "
                   "installation."
                   % (spec.get("name"), spec.get("accuracy_c"),
                      spec_range[0], spec_range[1]))

    if exposure.get("freeze_event"):
        st.error("**Freeze excursion recorded**, %.0f minutes below the freeze "
                 "point. For a freeze-sensitive product this is irreversible, "
                 "and a vaccine vial monitor would show nothing."
                 % exposure.get("minutes_below_freeze_point", 0))

    _stock_panel(asset)
    _reading_chart(asset)


def _minutes_text(minutes) -> str:
    if minutes is None:
        return "not within the horizon"
    if minutes <= 0:
        return "already"
    if minutes < 120:
        return "%.0f min" % minutes
    return "%.1f h" % (minutes / 60.0)


def _stock_panel(asset: dict) -> None:
    """What is inside this appliance, batch by batch. Read-only; the forms that
    change stock live outside the auto-refreshing panel (see _stock_form)."""
    batches = [b for b in (asset.get("batches") or []) if b.get("active")]
    if asset.get("stock_tracking") != "batches":
        st.caption("Stock is judged as **one load** with this appliance's whole "
                   "history. Record a delivery under *Stock in and out* below to "
                   "track batches separately, so fresh stock does not inherit "
                   "an old heat dose.")
        return
    stock = asset.get("stock") or {}
    title = ("Stock: %d batch%s · %s doses"
             % (len(batches), "" if len(batches) == 1 else "es",
                format(stock.get("doses") or 0, ",")))
    with st.expander(title, expanded=bool(stock.get("by_status", {}).get("review")
                                          or stock.get("by_status", {}).get("discard"))):
        if not batches:
            st.caption("No stock is recorded in this appliance.")
            return
        rows = []
        for b in batches:
            ageing = b.get("ageing_now") or {}
            used = b.get("vvm_budget_used_fraction")
            rows.append({
                "Batch": b["batch_id"],
                "Product": b.get("product_label", b["product_key"]),
                "Doses": b.get("doses"),
                "Lot": b.get("lot") or "",
                "Days in": b.get("days_in_fridge"),
                "Air °C": b.get("air_temp_c"),
                "Vials °C (est.)": b.get("vial_temp_c"),
                "Ageing vs 5 °C": (None if ageing.get("rate_vs_5c") is None
                                   else "%.1fx" % ageing["rate_vs_5c"]),
                "Budget used": "n/a" if used is None else "%.1f%%" % (used * 100),
                "Freeze": "YES" if b.get("freeze_event") else "",
                "Status": (b.get("disposition") or "").upper(),
            })
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
        st.caption(
            "**Where these numbers come from.** You give the product, the "
            "quantity, the lot and the packaging when the stock goes in. "
            "Everything else is computed: *Air °C* is this appliance's own "
            "probe reading, *Vials °C* is that reading followed through the "
            "packaging you chose, *Ageing* is how much faster the product "
            "degrades at that temperature than at 5 °C, and *Budget used* is "
            "the share of its vial-monitor heat budget spent since it went in "
            "(plus anything it arrived with). A new batch starts at 0%.")
        worst = next((b for b in batches if b["batch_id"] == stock.get("worst")), None)
        if worst and worst.get("disposition") != "usable":
            st.warning("**%s**: %s" % (worst["batch_id"], worst.get("detail", "")))

        outlook = asset.get("stock_outlook") or {}
        if outlook.get("batches"):
            fridge_m = outlook.get("fridge_minutes_to_limit")
            st.markdown(
                "**If cooling stops now** (room %.1f °C): the air crosses its "
                "limit in **%s**. Each batch is then aged along that same curve "
                "from where it stands:"
                % (asset.get("ambient_c") or 0.0, _minutes_text(fridge_m)))
            st.dataframe(pd.DataFrame([{
                "Batch": o["batch_id"],
                "Now": o["status_now"].upper(),
                "Reaches REVIEW in": _minutes_text(o["minutes_to_review"]),
                "Reaches DISCARD in": _minutes_text(o["minutes_to_discard"]),
                "Budget used after %gh" % outlook["horizon_hours"]:
                    "%.1f%%" % (o["budget_used_at_horizon"] * 100),
            } for o in outlook["batches"]]), hide_index=True, use_container_width=True)
            st.caption("Crossing the limit is not the same as losing the stock. "
                       "Heat damage is a budget, so a fresh batch can ride out an "
                       "outage that sends a half-spent one to review. Move the "
                       "top row first.")


def _monitor_body():
    assets, stale = api_get_sticky("/v1/assets", "assets")

    # One quiet line, not a banner: enough to tell a live panel from a frozen
    # one, small enough that nobody watches it. Rendered first so the rest of
    # the panel keeps a stable position between refreshes, content that changes
    # height is read as flicker even when nothing flashes.
    age = sticky_age_seconds("assets")
    if _FRAGMENT is not None and LIVE_REFRESH_SECONDS > 0:
        if stale and age is not None:
            note = ("⟳ live · last successful read %.0fs ago (the backend did "
                    "not answer the last poll, showing the previous values)"
                    % age)
        else:
            note = ("⟳ live · updated %s · refreshing every %.0fs"
                    % (datetime.now().strftime("%H:%M:%S"), LIVE_REFRESH_SECONDS))
    else:
        note = ("Snapshot %s, auto-refresh is off "
                "(COLDPROOF_DASHBOARD_REFRESH=0)."
                % datetime.now().strftime("%H:%M:%S"))
    st.caption("<span style='color:%s;font-size:.78rem'>%s</span>"
               % (PALETTE["muted"], note), unsafe_allow_html=True)

    if not assets or not assets["assets"]:
        st.info("No appliances registered yet. Register one below.")
        return

    rows = assets["assets"]
    reporting = [r for r in rows if r["last_temp_c"] is not None]
    summary = assets.get("summary") or {}

    # The order to act in, first. A list sorted by register order is fine with
    # three appliances and useless with thirty: the one that matters is
    # somewhere in the middle of the page looking exactly like the rest. The
    # backend ranks by action tier (see lib/priority.py) and re-ranks on every
    # poll, so this reorders itself as conditions change.
    if summary.get("act_now") or summary.get("at_risk"):
        st.error("**%s**  \n%s"
                 % (summary.get("headline", ""),
                    (summary.get("first_action") or {}).get("why", "")),
                 icon="🚨")
    elif summary:
        st.success(summary.get("headline", "Nothing needs attention."),
                   icon="✅")

    cols = st.columns(5)
    cols[0].metric("Appliances", len(rows))
    cols[1].metric("Reporting", "%d/%d" % (len(reporting), len(rows)),
                   help="Appliances that have delivered at least one reading. "
                        "The rest are registered and modelled but have no probe "
                        "fitted, their live KPIs read “n/a”, which is correct.")
    cols[2].metric("Act now", summary.get("act_now", 0),
                   delta=None if not summary.get("at_risk")
                   else "%d more at risk" % summary["at_risk"],
                   delta_color="inverse",
                   help="Already damaged, or minutes from a limit. Ranked "
                        "lexicographically by action tier, then by least "
                        "remaining time, then by most doses, never by a "
                        "weighted score, so the order can always be explained.")
    cols[3].metric("Doses exposed",
                   format(summary.get("doses_at_risk", 0), ","),
                   help="Doses held by appliances in the act-now and at-risk "
                        "tiers. Stock sitting comfortably is not counted, "
                        "however much of it there is.")
    cols[4].metric("For discard",
                   sum(1 for r in rows if r["disposition"] == "discard"))

    if len(reporting) < len(rows):
        st.caption(
            "<span style='color:%s;font-size:.82rem'>%d of %d appliances have "
            "no probe reporting yet. They are still modelled, the risk engine "
            "uses their registered thermal parameters, but nothing on their "
            "card is a measurement. Each one below says how to start a feed."
            "</span>" % (PALETTE["muted"], len(rows) - len(reporting), len(rows)),
            unsafe_allow_html=True)

    order = st.radio(
        "Order by", ["Priority", "Facility"], horizontal=True,
        key="monitor_order",
        help="Priority is the order to deal with them in, and it re-sorts "
             "itself on every refresh as conditions change. Facility groups "
             "them by site, which is how a stock-take reads.")

    st.divider()

    if order == "Priority":
        for row in rows:                       # already ranked by the backend
            with st.container():
                _asset_card(row)
                st.divider()
    else:
        # Grouped by facility. A flat list of seven appliances across four
        # provinces reads as one undifferentiated estate; the facility is the
        # unit a district pharmacist takes a stock-take against.
        by_facility: dict[str, list[dict]] = {}
        for row in rows:
            by_facility.setdefault(row["facility_id"], []).append(row)

        for facility_id, group in by_facility.items():
            total_doses = sum(r.get("doses") or 0 for r in group)
            st.markdown(
                "#### %s<span style='color:%s;font-size:.8rem;font-weight:400'> "
                "&nbsp;%d appliance%s · %s doses</span>"
                % (facility_id, PALETTE["muted"], len(group),
                   "s" if len(group) != 1 else "", format(total_doses, ",")),
                unsafe_allow_html=True)
            for row in group:
                with st.container():
                    _asset_card(row)
                    st.divider()


if _FRAGMENT is not None and LIVE_REFRESH_SECONDS > 0:
    _monitor_panel = _FRAGMENT(run_every=LIVE_REFRESH_SECONDS)(_monitor_body)
else:
    # No fragment support in this Streamlit, or auto-refresh disabled by
    # COLDPROOF_DASHBOARD_REFRESH=0. Render once, exactly as before.
    _monitor_panel = _monitor_body


# ---------------------------------------------------------------------------
# Forms. OUTSIDE the auto-refreshing fragment, see the note above.
# ---------------------------------------------------------------------------
def _register_form() -> None:
    """Register the APPLIANCE. Stock goes in through Stock in and out.

    These used to be one form, which taught the wrong model: it asked how many
    doses were in a fridge at the moment somebody registered the fridge, and
    then had no way to change that number honestly. An appliance is a piece of
    equipment with a thermal model; what is inside it arrives and leaves, and
    every one of those movements is dated and attributable.
    """
    with st.expander("Register or update an appliance"):
        st.caption("This screen describes the **unit**: where it is, what it "
                   "may hold, what it alarms at, how it behaves when the power "
                   "goes. Stock is recorded separately under **Stock in and "
                   "out**, above. Registering an appliance that already exists "
                   "updates it and keeps its whole reading history.")

        facility = facility_picker(
            "Facility", key="reg_facility", default_query="Jozini",
            help="Searches the real registered facility list. Type part of a "
                 "name or a district. A free-text id that resolves to nothing "
                 "would create an appliance nobody can find, so it is refused.")

        col_a, col_b = st.columns([2, 3])
        asset_id = col_a.text_input(
            "Asset ID", "NEW-FRIDGE-01", key="reg_asset_id",
            help="Your own label for the physical unit, as it is written on the "
                 "unit or in the asset register. Letters, numbers and dashes. "
                 "It is what the probe will report under, so keep it stable.")
        appliance_model = col_b.text_input(
            "Appliance description", "", key="reg_model",
            placeholder="e.g. WHO PQS E003 ice-lined refrigerator, ward 3",
            help="Free text for whoever reads this later: make, model, PQS "
                 "code, where in the building it stands. Not used in any "
                 "calculation.")

        kind = st.selectbox(
            "Type", ["domestic_refrigerator", "ice_lined_refrigerator",
                     "cooler_box", "freezer", "cold_room"], key="reg_kind",
            help="What kind of unit this is. It sets sensible defaults for the "
                 "thermal model below and is shown on the appliance card.")

        catalogue = _product_catalogue()
        keys = list(catalogue)
        labels = {catalogue[k].get("label", k): k for k in keys}
        chosen = st.multiselect(
            "Products this unit may hold", list(labels),
            default=[next(iter(labels))] if labels else [],
            key="reg_products",
            help="Everything this fridge is commissioned to store. A clinic "
                 "fridge usually holds several. The first one is treated as the "
                 "usual product and is used for planning while the unit is "
                 "empty. What is ACTUALLY inside comes from Stock in and out, "
                 "and the tightest storage window among the stock actually "
                 "inside is what governs the unit.")
        product_keys = [labels[c] for c in chosen]
        if product_keys:
            product = catalogue[product_keys[0]]
            product_facts(product)
        else:
            product = {}
            st.warning("Choose at least one product this unit may hold.")

        st.markdown("**Temperature thresholds: this appliance's own alarm band**")
        st.caption(
            "What this unit is commissioned to alarm at, which is not the same "
            "thing as what the product tolerates. The **tighter** of the two "
            "governs the verdict: you can warn yourself earlier than the label "
            "requires, and you cannot loosen a clinical limit by setting a "
            "thermostat wide. Leave these at the product window if the unit has "
            "not been commissioned.")
        window_lo, window_hi = (product.get("storage_window_c", [2.0, 8.0])
                                if product else [2.0, 8.0])
        col_lo, col_hi, col_sp = st.columns(3)
        alarm_min = col_lo.number_input(
            "Low alarm (°C)", -60.0, 60.0, float(window_lo), 0.5,
            key="reg_alarm_min",
            help="The temperature this unit's own thermostat or alarm is set to "
                 "warn below. Decimal degrees Celsius.")
        alarm_max = col_hi.number_input(
            "High alarm (°C)", -60.0, 60.0, float(window_hi), 0.5,
            key="reg_alarm_max",
            help="The temperature this unit's own alarm is set to warn above. "
                 "Decimal degrees Celsius.")
        setpoint = col_sp.number_input(
            "Setpoint (°C)", -40.0, 20.0,
            float((window_lo + window_hi) / 2.0), 0.5, key="reg_setpoint",
            help="What the thermostat is set to hold. Used as the starting "
                 "temperature for predictions when no probe has reported yet.")

        st.markdown("**Thermal model**")
        col_k, col_r, col_s = st.columns(3)
        k_per_hour = col_k.number_input(
            "Decay constant k (/h)", 0.05, 10.0, 0.8, 0.05, key="reg_k",
            help="How fast this unit warms once it stops cooling, per hour. "
                 "Indicative ranges: ice-lined 0.10 to 0.25, a full domestic "
                 "fridge 0.40 to 0.90, a near-empty or badly sealed one 1.20 to "
                 "2.50, a cooler box with the ice gone 3.0 and up. Leave it "
                 "and the system learns this unit's own value from every "
                 "outage it lives through.")
        reserve = col_r.number_input(
            "Latent reserve (h)", 0.0, 40.0, 0.0, 0.5, key="reg_reserve",
            help="Phase-change holdover: how long the load stays put while ice "
                 "melts. A WHO PQS ice-lined refrigerator is 18 to 24 h at "
                 "43 °C ambient; a domestic fridge with nothing frozen in it "
                 "is 0; water bottles in the empty space are 2 to 4.")
        sensor = col_s.selectbox(
            "Probe fitted", ["", "tmp117", "sht4x", "ds18b20", "dht22", "dht11",
                             "pt100", "simulated"], key="reg_sensor",
            help="What you intend to fit. A node that reports a different model "
                 "overrides this and the mismatch is logged. The probe decides "
                 "what a verdict may claim: one that cannot read below zero "
                 "can never certify that stock did not freeze.")

        if alarm_min >= alarm_max:
            st.error("The low alarm must be below the high alarm.")
        elif st.button("Register / update", type="primary", key="reg_submit",
                       disabled=not product_keys):
            if facility is None:
                st.error("Pick a facility first.")
            else:
                out = api_post("/v1/assets", {
                    "asset_id": asset_id,
                    "facility_id": facility["facility_id"],
                    "kind": kind, "products": product_keys,
                    "product": product_keys[0],
                    "k_per_hour": k_per_hour,
                    "latent_reserve_hours": reserve,
                    "setpoint_c": setpoint,
                    "alarm_min_c": alarm_min, "alarm_max_c": alarm_max,
                    "appliance_model": appliance_model,
                    "sensor": sensor or None})
                if out:
                    verb = "Registered" if out.get("created") else "Updated"
                    extra = ("" if out.get("created") else
                             ", %d existing readings kept"
                             % out.get("readings_preserved", 0))
                    st.success("%s **%s** at %s, may hold %d product(s), alarm "
                               "band %g–%g °C%s. Put stock in from **Stock in "
                               "and out**."
                               % (verb, out["asset_id"],
                                  out.get("facility_name", facility["facility_id"]),
                                  len(product_keys), alarm_min, alarm_max, extra))
                    compatibility = out.get("compatibility") or {}
                    status = compatibility.get("status")
                    for finding in compatibility.get("findings", []):
                        if status == "incompatible":
                            st.error(finding, icon="🚫")
                        elif status == "wider_than_label":
                            st.warning(finding, icon="⚠️")
                        else:
                            st.info(finding, icon="ℹ️")
                    _facility_search.clear()


def _feed_controls() -> None:
    """Start and stop the simulated estate, and push one appliance around.

    There used to be a line of Python here for the operator to copy into a
    terminal. Anything a demonstration needs every single time belongs on a
    button.
    """
    status = api_get("/v1/simulator", silent=True) or {}
    running = bool(status.get("running"))
    assets = api_get("/v1/assets", silent=True) or {}
    estate = assets.get("assets") or []

    with st.expander("Live feed %s" % ("· RUNNING" if running else "· stopped"),
                     expanded=not estate or running):
        if not estate:
            st.info("No appliances are registered yet. Register one below, or "
                    "load the demonstration estate to have something to watch.")
            if st.button("Load demonstration estate", key="feed_demo_estate",
                         help="Registers seven example appliances across five "
                              "real facilities: three in one room with three "
                              "different thermal models, an ice-lined unit in "
                              "another province, and a cooler box at a depot. "
                              "They hold no stock until you record a delivery."):
                out = api_post("/v1/demo/estate", {})
                if out:
                    st.success("Registered %d appliance(s): %s"
                               % (len(out["created"]), ", ".join(out["created"])))
                    st.rerun()
            return

        st.caption("Each appliance runs its **own** registered thermal model: "
                   "its decay constant, its ice reserve, its compressor cycle, "
                   "its own luck with the grid, in real time. Every reading is "
                   "tagged "
                   "`local_sim` and can never count as evidence about a "
                   "physical appliance.")

        cols = st.columns([1.3, 1.6, 1.3])
        interval = cols[0].selectbox(
            "Reading every", [5, 10, 30, 60], index=0, key="feed_interval",
            format_func=lambda v: "%d s" % v,
            help="Seconds between readings. A real probe reports every few "
                 "minutes; five seconds keeps a demonstration moving.")
        outage_mean = cols[1].selectbox(
            "Power cuts, about every", [3, 6, 12, 36, 168], index=3,
            key="feed_outage_mean", format_func=lambda v: "%d h" % v,
            help="Mean hours between power interruptions per appliance, before "
                 "each unit's own luck is applied. 36 hours is an ordinary "
                 "district. The feed runs in real time, so a short setting is "
                 "what makes an outage likely while somebody is watching.")
        if running:
            if cols[2].button("Stop feed", key="feed_stop", type="primary"):
                api_post("/v1/simulator/stop", {})
                st.rerun()
        else:
            if cols[2].button("Start live feed", key="feed_start", type="primary"):
                out = api_post("/v1/simulator/start", {
                    "interval_s": float(interval),
                    "outage_mean_hours": float(outage_mean)})
                if out:
                    st.rerun()

        if running:
            rows = status.get("appliances") or []
            st.dataframe(pd.DataFrame([{
                "Appliance": r["asset_id"],
                "Probe reads (°C)": r["temp_c"],
                "Power": "ON" if r["powered"] else "CUT (%s)" % (r["outage_cause"] or "?"),
                "Outage left (h)": r["outage_hours_left"],
                "Next cut in (h)": r["hours_to_next_outage"],
                "Readings sent": r["readings"],
            } for r in rows]), hide_index=True, use_container_width=True)
            st.caption("Published %s reading(s) since start, in real time. To "
                       "watch a fridge warm, cut its power below: a unit with a "
                       "perished seal bends its trace within a minute."
                       % format(status.get("readings_published", 0), ","))

            ev = st.columns([2, 1, 1, 1])
            pick = ev[0].selectbox("Appliance", [r["asset_id"] for r in rows],
                                   key="feed_event_asset")
            if ev[1].button("Cut power", key="feed_event_outage",
                            help="Starts an outage now on this appliance, with a "
                                 "duration drawn from the same cause model the "
                                 "risk engine uses."):
                api_post("/v1/simulator/event", {"asset_id": pick, "event": "outage"})
                st.rerun()
            if ev[2].button("Restore power", key="feed_event_restore"):
                api_post("/v1/simulator/event", {"asset_id": pick, "event": "restore"})
                st.rerun()
            if ev[3].button("Open door", key="feed_event_door",
                            help="One door opening: a step of warm air that then "
                                 "decays away."):
                api_post("/v1/simulator/event", {"asset_id": pick, "event": "door"})
                st.rerun()
        elif status.get("readings_published"):
            st.caption("Stopped after %s reading(s)."
                       % format(status["readings_published"], ","))


def _stock_form() -> None:
    """Record stock going into or coming out of an appliance.

    Everything the batch table shows is derived from three things you give here
    (product, quantity, packaging) and one thing the appliance gives (its probe
    trace), so the help text says which is which. Nobody should have to guess
    where a number on a screen came from.
    """
    with st.expander("Stock in and out"):
        assets = api_get("/v1/assets", silent=True) or {}
        rows = assets.get("assets") or []
        if not rows:
            st.caption("No appliances in service. Register one below first.")
            return
        labels = {"%s  ·  %s" % (r["asset_id"], r.get("facility_id") or "n/a"):
                  r["asset_id"] for r in rows}
        asset_id = labels[st.selectbox(
            "Appliance", list(labels), key="stock_asset",
            help="The unit the stock is going into or coming out of.")]
        info = api_get("/v1/assets/%s/stock" % asset_id, silent=True) or {}
        options = info.get("options") or {}
        current = next((r for r in rows if r["asset_id"] == asset_id), {})
        pooled = info.get("pooled_stock")
        if pooled and (pooled.get("doses") or 0):
            st.info("This appliance's stock is tracked as one load (%s doses) "
                    "from before batches existed. Recording a delivery turns "
                    "that stock into its own batch, which keeps the appliance's "
                    "whole history, and tracks the new stock from the moment it "
                    "goes in." % format(pooled.get("doses") or 0, ","))

        add_tab, remove_tab = st.tabs(["Put stock in", "Take stock out"])

        # --- in ----------------------------------------------------------
        with add_tab:
            with st.form("stock_add_form", clear_on_submit=True):
                allowed = current.get("products_allowed") or [current.get("product")]
                catalogue = _product_catalogue()
                labels_p = {catalogue.get(k, {}).get("label", k): k
                            for k in allowed if k}
                for k in catalogue:                 # anything else, if needed
                    labels_p.setdefault(catalogue[k].get("label", k), k)
                product_label = st.selectbox(
                    "Product", list(labels_p), key="stock_product",
                    help="What is going in. The list starts with the products "
                         "this appliance is commissioned to hold; any other "
                         "product can still be recorded, and the appliance is "
                         "then judged against the tightest window of what is "
                         "actually inside it.")
                product_key = labels_p[product_label]

                c = st.columns(2)
                unit = c[0].radio(
                    "Count in", ["Vials", "Doses"], horizontal=True,
                    key="stock_unit",
                    help="Count whichever you can actually see. Vials are "
                         "converted with this product's typical presentation "
                         "and the result is labelled as an estimate, because "
                         "the vial in the fridge is whatever the depot sent.")
                qty = c[1].number_input(
                    "Quantity", min_value=1, value=10, step=1, key="stock_qty",
                    help="Whole number. Adding the same product and lot again "
                         "later increases that batch instead of creating a "
                         "second one.")

                c2 = st.columns(3)
                lot = c2[0].text_input(
                    "Lot number", key="stock_lot",
                    placeholder="e.g. 3001A",
                    help="As printed on the vial or the carton. Optional, but "
                         "it is what lets two deliveries of the same product be "
                         "told apart, and what a recall is issued against. The "
                         "same product and lot going in again adds to that "
                         "batch.")
                expiry = c2[1].text_input(
                    "Expiry date", key="stock_expiry",
                    placeholder="YYYY-MM-DD or YYYY-MM",
                    help="As printed on the vial. Use YYYY-MM-DD, or YYYY-MM "
                         "where only a month is printed (for example 2027-04). "
                         "Stored as text exactly as you type it; it does not "
                         "enter any calculation yet.")
                pack_opts = options.get("packaging") or [
                    {"key": "as_probe", "label": "Same as probe"}]
                pack_labels = [o["label"] for o in pack_opts]
                pack = c2[2].selectbox(
                    "Packaging", pack_labels, key="stock_pack",
                    help="How the vials sit in the fridge. This is the ONLY "
                         "thing that sets the estimated vial temperature: vials "
                         "in a closed box follow the air more slowly than loose "
                         "vials. Pick 'Same as probe' if the probe sits in a "
                         "buffered bottle or you do not know. The time "
                         "constants are engineering estimates, and the verdict "
                         "always takes the worse of the probe reading and the "
                         "vial estimate, so this can never make stock look "
                         "better than the probe says.")

                c3 = st.columns(2)
                arrival_temp = c3[0].number_input(
                    "Temperature on arrival (°C), optional", -40.0, 60.0, 0.0,
                    0.5, key="stock_arrival_temp",
                    help="If the cold box logger or a stem thermometer gave you "
                         "a reading as the stock went in, put it here. Leave it "
                         "at 0 to start the vials at whatever the fridge probe "
                         "is reading now, which is the usual case.")
                use_arrival = c3[1].checkbox(
                    "Use that arrival temperature", key="stock_use_arrival",
                    help="Tick only if you actually measured it.")

                consignment = st.text_input(
                    "Arrived on consignment (optional)", key="stock_consignment",
                    placeholder="e.g. CON-2026-0471",
                    help="Not a yes or no: type the consignment id of the "
                         "delivery this stock came on, if it was raised in the "
                         "Dispatch screen. The system then carries that "
                         "consignment's recorded transport history into the "
                         "batch, so a hot run on the road is not forgotten when "
                         "the stock reaches the fridge. Leave it empty for "
                         "stock that came in without a record here. A "
                         "consignment can only be received once.")
                prior = st.number_input(
                    "Heat budget already used on arrival, %", 0.0, 200.0, 0.0,
                    1.0, key="stock_prior",
                    help="Only if the stock came from outside this system AND "
                         "you know what it went through, for example from a "
                         "logger download that came with it. 0 means treat it "
                         "as fresh, which is what the system assumes.")
                note = st.text_input(
                    "Note", key="stock_note",
                    placeholder="e.g. delivered by district van, seal intact",
                    help="Free text kept with the batch record: who brought it, "
                         "what the cold box looked like, anything a person "
                         "reading this record later would want to know. "
                         "Optional.")
                go = st.form_submit_button("Record delivery", type="primary")

            if go:
                body = {"product": product_key, "lot": lot, "expiry": expiry,
                        "packaging": pack_opts[pack_labels.index(pack)]["key"],
                        "note": note}
                body["vials" if unit == "Vials" else "doses"] = int(qty)
                if use_arrival:
                    body["initial_temp_c"] = float(arrival_temp)
                if consignment.strip():
                    body["consignment_id"] = consignment.strip()
                if prior > 0:
                    body["prior_budget_used_fraction"] = prior / 100.0
                out = api_post("/v1/assets/%s/stock" % asset_id, body)
                if out:
                    added = out["added"]
                    if out.get("merged_into_existing"):
                        st.success("Added %s doses to the existing batch **%s**, "
                                   "now %s doses."
                                   % (format(out["doses_added"], ","),
                                      added["batch_id"],
                                      format(added["doses"], ",")))
                    else:
                        st.success("Recorded **%s**: %s doses, %s."
                                   % (added["batch_id"],
                                      format(added["doses"], ","),
                                      added["disposition"].upper()))
                    if out.get("adopted_existing"):
                        st.info("The stock already in %s became batch **%s** and "
                                "keeps its history."
                                % (asset_id, out["adopted_existing"]["batch_id"]))
                    st.rerun()

        # --- out ---------------------------------------------------------
        with remove_tab:
            active = [b for b in (info.get("batches") or []) if b.get("active")]
            if not active:
                st.caption("No stock is recorded in this appliance.")
            else:
                blabels = {"%s · %s · %s doses · %s"
                           % (b["batch_id"], b.get("product_label"),
                              format(b.get("doses") or 0, ","),
                              (b.get("disposition") or "").upper()): b["batch_id"]
                           for b in active}
                # Outside the form: the quantity limit and the warning below
                # depend on WHICH batch is selected, and a widget inside a form
                # does not report its value until the form is submitted.
                chosen = st.selectbox(
                    "Batch", list(blabels), key="stock_rm_batch",
                    help="Which batch is leaving the fridge. Each line shows "
                         "the lot's own status.")
                batch = next(b for b in active if b["batch_id"] == blabels[chosen])
                held = int(batch.get("doses") or 0)
                reason = st.selectbox(
                    "Why", options.get("removal_reasons") or ["used", "discarded"],
                    key="stock_rm_reason",
                    help="used: given to patients. discarded: thrown away, for "
                         "example after an excursion. transferred: moved to "
                         "another facility or fridge. returned: sent back to "
                         "the depot. correction: fixing a count that was wrong. "
                         "The reason is kept with the batch's temperature "
                         "history, which is what makes a discard defensible.")
                part = st.number_input(
                    "Doses taken out", min_value=0, max_value=held, value=0,
                    step=1, key="stock_rm_qty",
                    help="Leave at 0 to take the whole batch out (%s doses). "
                         "Any smaller number decreases the batch and leaves the "
                         "rest in the fridge, still carrying its own history."
                         % format(held, ","))
                rnote = st.text_input(
                    "Note", key="stock_rm_note",
                    placeholder="e.g. quarantined after the Tuesday outage",
                    help="Free text kept with the removal record. Optional.")
                if batch.get("disposition") == "discard" and reason != "discarded":
                    st.warning("This batch's verdict is DISCARD. If it is being "
                               "thrown away, record it as discarded so the "
                               "record says what happened to it.")
                if st.button("Record removal", key="stock_rm_go", type="primary"):
                    body = {"reason": reason, "note": rnote}
                    if part:
                        body["doses"] = int(part)
                    out = api_post("/v1/assets/%s/stock/%s/remove"
                                   % (asset_id, blabels[chosen]), body)
                    if out:
                        at = out.get("exposure_at_removal") or {}
                        st.success("Recorded: %s doses %s. At removal the batch "
                                   "was %s."
                                   % (format(out["doses_removed"], ","),
                                      out["reason"],
                                      (at.get("disposition") or "").upper()))
                        st.rerun()


def _decommission_form() -> None:
    """Take an appliance out of service, the other half of registering one.

    The register screen could create and it could update, and there was no way
    to remove anything at all. That is not a small omission: an estate you can
    only ever add to fills up with units that were sold, scrapped, moved to a
    facility this instance does not cover, or typed in wrong the first time.
    Every one of them keeps a card, keeps a place in the priority ranking, and
    keeps offering its stock to the dispatch panel, so the screen that is
    supposed to tell an operator what to deal with next slowly fills with
    appliances that do not exist.

    Two verbs, because they are two different acts:

      * **Decommission**, the unit leaves the live estate and every reading,
        calibration and forecast it ever produced stays exactly where it is.
        This is what almost every removal actually is, it is reversible, and it
        is the default. The custody record of a batch that sat in that fridge
        is still answerable years after the fridge itself is gone.
      * **Purge**, the record is destroyed. For the mistyped registration with
        four simulated readings, not for a unit that has been in service. It
        cannot be undone, so it asks for the asset id to be typed back and it
        reports the row counts it destroyed rather than a bare success.
    """
    with st.expander("Decommission or delete an appliance"):
        assets = api_get("/v1/assets", silent=True) or {}
        rows = assets.get("assets") or []
        if not rows:
            st.caption("No appliances in service.")
        else:
            labels = {
                "%s  ·  %s  ·  %s doses"
                % (r["asset_id"], r.get("facility_id") or ", ",
                   format(r.get("doses") or 0, ",")): r["asset_id"]
                for r in rows}
            picked_label = st.selectbox("Appliance", list(labels),
                                        key="decom_asset")
            asset_id = labels[picked_label]
            detail = api_get("/v1/assets/%s" % asset_id, silent=True) or {}
            held = int(detail.get("reading_count") or 0)

            st.caption(
                "**%s**, %s at %s. %s doses on the books.%s"
                % (asset_id,
                   (detail.get("product_detail") or {}).get(
                       "label", detail.get("product", "n/a")),
                   detail.get("facility_id", "n/a"),
                   format(detail.get("doses") or 0, ","),
                   "" if not held
                   else " %s reading(s) held." % format(held, ",")))

            mode = st.radio(
                "What should happen to its record?",
                ["Decommission, keep every reading",
                 "Purge, destroy the record permanently"],
                key="decom_mode",
                help="Decommissioning takes the appliance out of the live "
                     "estate, the priority ranking and the dispatch panel "
                     "while leaving its evidence intact, and can be undone. "
                     "Purging cannot.")
            purging = mode.startswith("Purge")

            if purging:
                st.error(
                    "**This destroys the record.** Every reading, GPS fix, "
                    "calibration and scored forecast recorded for **%s** is "
                    "deleted and cannot be recovered. If the unit was ever in "
                    "real service, decommission it instead, the custody "
                    "record for stock that sat in it is the thing this system "
                    "exists to be able to produce." % asset_id, icon="🔥")
                typed = st.text_input(
                    "Type the asset id to confirm", "", key="decom_confirm",
                    placeholder=asset_id)
                go = st.button("Purge permanently", type="primary",
                               key="decom_purge",
                               disabled=typed.strip() != asset_id)
                if typed and typed.strip() != asset_id:
                    st.caption("The id does not match yet.")
                if go:
                    out, err = api_delete("/v1/assets/%s" % asset_id,
                                          mode="purge", confirm=asset_id)
                    if out:
                        st.warning(out["detail"], icon="🔥")
                        st.session_state.pop("decom_confirm", None)
                        _facility_search.clear()
                    elif err:
                        st.error(err)
            else:
                reason = st.text_input(
                    "Reason (recorded against the retirement)", "",
                    key="decom_reason",
                    placeholder="e.g. compressor failed, unit removed from site")
                if st.button("Decommission", type="primary", key="decom_go"):
                    out, err = api_delete("/v1/assets/%s" % asset_id,
                                          mode="decommission",
                                          reason=reason or None)
                    if out:
                        st.success(out["detail"], icon="📦")
                        _facility_search.clear()
                    elif err:
                        st.error(err)

        # --- what has left service ---------------------------------------
        retired = api_get("/v1/assets/decommissioned", silent=True) or {}
        gone = retired.get("decommissioned") or []
        if gone:
            st.divider()
            st.markdown("**Out of service**, %d appliance(s)" % len(gone))
            st.caption("Nothing recorded for these has been deleted. They are "
                       "simply not part of the live estate, so they do not "
                       "rank, do not alarm and do not appear on the dispatch "
                       "panel. Any of them can be put back with its history "
                       "intact.")
            for entry in gone:
                row = st.columns([3.4, 1.6, 1.2])
                row[0].markdown(
                    "**%s** · %s  \n<span style='color:%s;font-size:.82rem'>"
                    "retired %s, %s</span>"
                    % (entry["asset_id"],
                       entry.get("facility_name") or entry.get("facility_id")
                       or ", ",
                       PALETTE["muted"],
                       (entry.get("decommissioned_at") or "")[:16].replace("T", " "),
                       entry.get("reason") or "no reason recorded"),
                    unsafe_allow_html=True)
                row[1].caption("%s reading(s) kept"
                               % format(entry.get("readings_kept") or 0, ","))
                if row[2].button("Restore", key="restore_%s" % entry["asset_id"]):
                    out = api_post("/v1/assets/%s/restore" % entry["asset_id"])
                    if out:
                        st.success(
                            "**%s** is back in service with %d reading(s) "
                            "replayed, its accumulated exposure and heat "
                            "budget came back with it, so nothing it had "
                            "already spent is forgotten."
                            % (out["asset_id"], out.get("readings_replayed", 0)))
                        st.rerun()


# The "Teach a twin from a deliberate holdover test" form used to live here.
#
# It asked an operator to unplug an appliance with a logger inside and paste the
# warming curve in by hand. That was the ONLY way a twin learned anything when
# the form was written, and it has not been since auto-calibration was wired
# up. Every power cut, long door-open and defrost cycle already in an
# appliance's own telemetry is detected and folded in automatically, with the
# episode's provenance attached, and the Digital Twins tab shows what each
# appliance has taught itself.
#
# So the form was a second, manual path to a thing the system now does by
# itself, sitting on the busiest screen, asking for a deliberate outage. The
# endpoint it posted to, `POST /v1/assets/fit`, is NOT removed: automatic
# calibration folds episodes through the same Kalman update, the API is a
# legitimate way to seed a twin for an appliance that has not happened to have
# an outage yet, and the test harness exercises it. What went is the invitation
# to do it by hand.

with tabs[0]:
    st.title("Cold Chain Monitor")
    st.caption("Appliance and consignment state, as it is right now. Every "
               "reading carries its provenance, a simulated feed can never be "
               "mistaken for hardware.")
    _feed_controls()
    _monitor_panel()
    _stock_form()
    _register_form()
    _decommission_form()


# ===========================================================================
# 2. INTERRUPTION SIMULATOR
# ===========================================================================
# This tab SIMULATES. The Cold Chain Monitor measures. Both act on the same real
# appliances, and the distinction is stated on the page rather than left for the
# user to infer, because a predicted margin and a measured temperature look
# equally authoritative in a metric tile.
#
# The input signature below exists because of a real usability failure. The
# results were held in `st.session_state["sim"]` and rendered on every rerun, so
# changing the cause or the duration and NOT pressing Run left the previous
# answer on screen looking like the new one. Combined with the engine defect
# that made the cause do nothing at all, the honest conclusion a user drew was
# "the simulation does not recalculate". It now says plainly when what is shown
# no longer matches what is selected.
# ---------------------------------------------------------------------------
def _sim_signature(hours, source, ambient, trials, doors) -> tuple:
    return (round(float(hours), 4), str(source),
            None if not ambient else round(float(ambient), 2),
            int(trials), round(float(doors), 3))


@st.cache_data(ttl=600, show_spinner=False)
def _interruption_causes() -> list[dict]:
    """The causes the ENGINE models, fetched from it.

    Hard-coding this list beside the engine is how a control ends up offering an
    option the engine does not recognise, which then silently falls back to the
    conservative "unknown" profile while the label claims otherwise.
    """
    payload = api_get("/v1/storage/causes", silent=True)
    if payload and payload.get("causes"):
        return payload["causes"]
    # Older backend. Degrade to the four keys it will accept, without guidance.
    return [{"key": k, "label": k.replace("_", " ").title(), "guidance": ""}
            for k in ("load_reduction", "municipal_planned",
                      "distribution_fault", "equipment_failure")]


with tabs[1]:
    st.title("Interruption Simulator")
    st.caption("Will this appliance breach before the cooling comes back, and "
               "how many minutes does the person standing in front of it have? "
               "This is the question no threshold alarm can answer, because the "
               "answer is a property of the appliance, not of the reading.")

    st.info(
        "**This tab is a simulation, run against your real appliances.** It "
        "takes each appliance's own thermal parameters, measured where the "
        "appliance has taught the system anything, assumed where it has not, "
        "and asks what would happen if cooling stopped now. The Cold Chain "
        "Monitor tab shows what is *actually* happening. Nothing here is a "
        "measurement of the future; the value is that the uncertainty is "
        "quantified rather than hidden.", icon="🔬")

    with st.expander("On load shedding, load reduction, and why the cause matters"):
        st.markdown(
            "**National load shedding has not been implemented in South Africa "
            "since 16 May 2025**, Eskom reported 441 consecutive days without "
            "it as at 31 July 2026. Generation shortfall is no longer the main "
            "threat to a clinic fridge.\n\n"
            "What has *not* gone away:\n\n"
            "* **Load reduction**, targeted cuts to overloaded distribution "
            "networks, still applied to roughly 7% of Eskom's 7.2 million "
            "customers, down from a peak of 23.5%. **KwaZulu-Natal, Gauteng "
            "and the Eastern Cape are the only three provinces where it is "
            "still in force.**\n"
            "* **Municipal maintenance and local distribution faults**, which "
            "are unscheduled and heavy-tailed.\n"
            "* **The appliance failing on its own**, a compressor or a door "
            "seal, which no amount of grid stability fixes.\n\n"
            "So the engine takes an interruption *window* rather than a "
            "load-shedding stage. But it is **not** indifferent to the cause: "
            "the cause sets the shape of the duration distribution, and that is "
            "what decides how much risk sits in the tail. A published four-hour "
            "window and a fault 'expected to take about four hours' have the "
            "same expectation and very different consequences.")

    causes = _interruption_causes()
    cause_labels = [c["label"] for c in causes]
    cause_keys = [c["key"] for c in causes]

    c1, c2 = st.columns([1, 2])
    hours = c1.number_input(
        "Expected duration (hours)", 0.25, 48.0, 2.0, 0.25,
        key="sim_hours",
        help="For a published window this is its length. For anything "
             "unplanned it is the MEDIAN, half of those outages run longer.")
    cause_label = c2.selectbox("Cause of the interruption", cause_labels,
                               key="sim_cause")
    source = cause_keys[cause_labels.index(cause_label)]
    cause = causes[cause_labels.index(cause_label)]

    if cause.get("guidance"):
        icon = "🔧" if cause.get("cooling_returns") is False else "⚡"
        st.caption("%s **%s**, %s" % (icon, cause["label"], cause["guidance"]))

    c3, c4, c5 = st.columns(3)
    ambient_override = c3.number_input(
        "Ambient (°C, 0 = live)", 0.0, 50.0, 0.0, 0.5, key="sim_ambient",
        help="Leave at 0 to look the outdoor temperature up per facility. A "
             "fixed number here makes the run reproducible offline.")
    doors = c4.number_input(
        "Door openings (mean count)", 0.0, 20.0, 0.5, 0.5, key="sim_doors",
        help="Each opening injects warm air as an instantaneous step and costs "
             "phase-change reserve. Sampled as a Poisson count.")
    trials = c5.select_slider("Monte-Carlo trials",
                              [500, 1500, 3000, 8000], 1500, key="sim_trials")

    apply_warnings = st.checkbox(
        "Apply SAWS weather warnings for each appliance's facility",
        value=False, key="sim_apply_warnings",
        help="Heat or cold warnings that name an appliance's municipality and "
             "overlap the interruption shift that facility's ambient by this "
             "system's own stress offsets, for the share of the interruption "
             "they cover. Storm-type warnings are reported as suggesting an "
             "unplanned distribution fault; the cause you chose is kept.")

    signature = _sim_signature(hours, source, ambient_override, trials, doors) \
        + (bool(apply_warnings),)

    run_now = st.button("Run simulation", type="primary", key="sim_run")
    if run_now:
        payload = api_post("/v1/storage/simulate", {
            "expected_hours": hours, "source": source,
            "ambient_c": ambient_override or None, "trials": trials,
            "door_openings_lambda": doors,
            "apply_warnings": bool(apply_warnings)})
        if payload:
            st.session_state["sim"] = payload
            st.session_state["sim_signature"] = signature

    sim = st.session_state.get("sim")
    stale = sim is not None and st.session_state.get("sim_signature") != signature

    if sim is None:
        st.info("Set the interruption above and press **Run simulation**.")
    else:
        if stale:
            st.warning(
                "**The inputs have changed since this was run.** What is shown "
                "below is the previous answer, not the one your current "
                "selection would produce. Press **Run simulation** again.",
                icon="♻️")

        warn_info = sim.get("warnings") or {}
        if warn_info.get("applied"):
            touched = [r for r in sim.get("results") or []
                       if (r.get("warnings") or {}).get("thermal_warnings")
                       or (r.get("warnings") or {}).get("road_warnings")]
            (st.warning if touched else st.success)(
                "**SAWS warnings %s%s.** %s"
                % ("applied" if touched else "checked",
                   " (SIMULATED fixture)" if warn_info.get("simulated") else "",
                   "; ".join("%s: %s" % (r["asset_id"], r["warnings"]["note"])
                             for r in touched)
                   or "None names these facilities during the interruption."),
                icon="🌩️")
        elif warn_info.get("note") and warn_info.get("note") != "Not requested.":
            st.info(warn_info["note"], icon="🌩️")

        window = dict(sim.get("window", {}) or {})
        used = window.get("cause", {}) or {}
        # An older backend reports the sampled duration only inside each
        # result. Fall back to the first one rather than showing dashes.
        if window.get("duration_hours_p95") is None and sim.get("results"):
            first = sim["results"][0].get("window") or {}
            for field in ("duration_hours_p50", "duration_hours_p95",
                          "duration_hours_mean"):
                if window.get(field) is None:
                    window[field] = first.get(field)
            if not used:
                used = first.get("cause", {}) or {}

        # The duration distribution the cause produced. This block is the direct
        # answer to "nothing changes when I change the cause": these numbers move
        # even where the deterministic margin cannot.
        st.subheader("What this cause means for the duration")
        d1, d2, d3, d4 = st.columns(4)
        d1.metric("You entered", "%g h" % window.get("expected_hours", hours),
                  help="Treated as the median for an unplanned cause.")
        d2.metric("Median sampled",
                  "%.2f h" % window.get("duration_hours_p50", float("nan"))
                  if window.get("duration_hours_p50") is not None else "n/a")
        d3.metric("95th percentile",
                  "%.2f h" % window.get("duration_hours_p95", float("nan"))
                  if window.get("duration_hours_p95") is not None else "n/a",
                  help="The duration to hold backup cooling ready for. Planning "
                       "against the median means being wrong half the time.")
        d4.metric("Distribution",
                  "symmetric" if used.get("duration_shape") == "normal"
                  else "long-tailed",
                  delta="σ = %g" % used["dispersion"]
                  if used.get("dispersion") is not None else None,
                  delta_color="off",
                  help="A published window is symmetric about its stated "
                       "length. Repair times are multiplicative and strongly "
                       "right-skewed, so they are drawn lognormally.")
        if used.get("cooling_returns") is False:
            st.caption("🔧 Cooling does **not** resume when grid power does, "
                       "the appliance itself has failed, so the duration above "
                       "is time-to-intervention, not time-to-restoration.")

        st.subheader("Triage, the order to act in")
        st.caption("A district pharmacist with one cooler box and four hours "
                   "does not need forty readings. They need an order.")

        action_style = {
            "evacuate_stock_now": ("🛑", PALETTE["bad"], "Evacuate stock now"),
            "stage_backup_cooling": ("⚠️", PALETTE["warn"], "Stage backup cooling"),
            "prepare_contingency": ("◐", PALETTE["warn"], "Prepare contingency"),
            "monitor": ("✔", PALETTE["ok"], "Monitor"),
            "no_action": ("✔", PALETTE["ok"], "No action"),
            "no_stock": ("○", PALETTE["muted"], "No stock inside"),
        }
        for row in sim["triage"]:
            icon, colour, label = action_style.get(
                row["recommended_action"],
                ("•", PALETTE["muted"], row["recommended_action"]))
            mins = row.get("minutes_available")
            horizon = row.get("window_minutes")
            prob = row.get("prob_breach") or 0.0

            # `minutes_available` is None when the appliance never crosses the
            # threshold in the modelled window, the BEST outcome, which is why
            # `triage_assets` maps it to monitor/no_action. Formatting it with
            # `{:.0f}` raised "unsupported format string passed to
            # NoneType.__format__" and took down the whole tab on exactly the
            # good case: an ice-lined fridge that holds is what success looks
            # like, and the panel refused to render it.
            if mins is None:
                margin_text = ("holds through the %.0f-minute horizon, no "
                               "breach predicted" % horizon
                               if horizon is not None
                               else "no breach predicted within the horizon")
            elif horizon is not None:
                margin_text = ("%.0f minutes of margin against a %.0f-minute "
                               "planning horizon" % (mins, horizon))
            else:
                margin_text = "%.0f minutes of margin" % mins

            peak = row.get("p95_peak_temp_c")
            severity = ("" if peak is None
                        else " · reaches %.1f °C in the worst 5%%" % peak)

            st.markdown(
                "<div class='cp-card' style='border-left:4px solid %s'>"
                "<b>%s. %s</b> &nbsp; "
                "<span style='color:%s;font-weight:600'>%s %s</span><br>"
                "<span style='color:%s;font-size:.85rem'>%s · P(breach) %.0f%%%s"
                "</span></div>"
                % (colour, row["rank"], row["asset_id"], colour, icon, label,
                   PALETTE["muted"], margin_text, prob * 100, severity),
                unsafe_allow_html=True)

        basis = (sim["triage"][0].get("window_basis") if sim["triage"] else None)
        if basis:
            st.caption("Margins are judged against the **%s**, not the stated "
                       "duration. The margin itself is a property of the "
                       "appliance, the load temperature and the room, an "
                       "appliance holds for as long as it holds, whatever "
                       "knocked the power out. What the cause changes is the "
                       "horizon that margin is measured against, and that is "
                       "enough to move an appliance between actions." % basis)

        st.subheader("Likelihood and severity are different questions")
        st.caption(
            "Read these two columns together. At the same stated duration, a "
            "long-tailed cause can be **less likely** to breach than a "
            "published window and **much worse** when it does, half of all "
            "faults are restored sooner than the median, so fewer runs cross "
            "the limit at all, but the ones that do run far longer and end far "
            "hotter. That is the arithmetic of a skewed distribution, not a "
            "defect. A published window, by contrast, lasts its stated length "
            "essentially every time, so it breaches almost always and lands in "
            "the same place each time.")

        detail = pd.DataFrame([{
            "Appliance": r["asset_id"],
            "Facility": r.get("facility_id", "n/a"),
            "Doses": r.get("doses", 0),
            "k (/h)": r["k_per_hour"],
            "Breach limits (°C)": "%g – %g" % (
                (r.get("limits") or {}).get("lower_c", 2.0),
                (r.get("limits") or {}).get("upper_c", 8.0)),
            "Limit set by": (r.get("limits") or {}).get("upper_source", "n/a"),
            "P(breach)": "%.1f%%" % (r["prob_breach"] * 100),
            "P(freeze)": "%.1f%%" % (r["prob_freeze"] * 100),
            "Never breached": "%.0f%%" % ((r.get("no_breach_fraction") or 0) * 100),
            "Margin (min)": r["safe_margin_minutes"],
            "Peak p95 (°C)": r["p95_peak_temp_c"],
            "Peak p99 (°C)": r.get("p99_peak_temp_c"),
            "Heat budget mean": "%.3f%%" % (r["mean_vvm_budget_consumed"] * 100),
            "Heat budget p95": "%.3f%%" % ((r.get("p95_vvm_budget_consumed") or 0) * 100),
        } for r in sim["results"]])
        st.dataframe(detail, use_container_width=True, hide_index=True)
        st.caption("*Never breached* is the share of runs in which the load "
                   "stayed inside its limits for the whole outage. It matters "
                   "because the time-to-breach percentiles are conditional on "
                   "breaching: a worst case drawn from 2% of runs is a "
                   "statement about that 2%, not about the appliance.")

        chart_df = pd.DataFrame({
            "Appliance": [r["asset_id"] for r in sim["results"]],
            "Minutes of margin": [r["safe_margin_minutes"] or 0
                                  for r in sim["results"]],
        }).set_index("Appliance")
        st.bar_chart(chart_df, height=240)
        st.caption("Same room, same interruption, different answers. The "
                   "difference is each appliance's own thermal decay constant "
                   "and phase-change reserve, fitted from its own history "
                   "where it has one.")

        founded = [r.get("calibration", {}) for r in sim["results"]]
        guessed = [c for c in founded if not c.get("field_calibrated")]
        if guessed:
            st.warning(
                "**%d of %d of these results rest on UNCALIBRATED parameters.** "
                "Those margins are order-of-magnitude guides, not measurements "
                "of the appliance in front of you. They become measurements as "
                "soon as each appliance lives through one outage with a probe "
                "fitted, the system folds that curve in by itself. See the "
                "Digital Twins tab." % (len(guessed), len(founded)), icon="⚠️")
        bounded = [c for c in founded if c.get("conservative_bound_applied")]
        if bounded:
            st.info(
                "**%d appliance(s) had a learned parameter overridden.** Their "
                "twins were calibrated from simulated telemetry only, and the "
                "learned value would have LENGTHENED the margin. Simulated data "
                "may tighten a margin; it may never loosen one, so the "
                "configured value was used instead." % len(bounded), icon="🧪")


# ===========================================================================
# 3. DIGITAL TWINS
# ===========================================================================
with tabs[2]:
    st.title("Digital Twins")
    st.caption("Each appliance carries a persistent model of itself that improves "
               "the longer it is installed. It recalibrates from ordinary "
               "operation, no holdover test, no scheduled downtime, and it "
               "reports how well it knows what it claims to know.")

    twins_payload = api_get("/v1/twins")
    if not twins_payload or not twins_payload["twins"]:
        st.info("No twins yet. They are created on the first pipeline run:\n\n"
                "`uv run kedro run --pipeline digital_twin`")
    else:
        rows = twins_payload["twins"]
        m = st.columns(4)
        m[0].metric("Twins", twins_payload["count"])
        m[1].metric("Field-calibrated", twins_payload["field_calibrated"],
                    help="Calibrated from at least one episode recorded by real "
                         "hardware. Simulated telemetry never counts.")
        m[2].metric("Degrading", len(twins_payload["degrading"]),
                    delta="inspect" if twins_payload["degrading"] else None,
                    delta_color="inverse")
        m[3].metric("Total calibrations",
                    sum(r["calibrations_accepted"] for r in rows))

        if twins_payload["field_calibrated"] == 0:
            st.warning(
                "**No twin has field evidence yet.** Everything below was learned "
                "from simulated telemetry and is marked `synthetic_only`. It "
                "demonstrates that the calibration loop works; it is not evidence "
                "about any physical appliance. That distinction is enforced in "
                "code, not by convention.", icon="🧪")

        status_style = {
            "field_calibrated": ("✅", PALETTE["ok"], "Field-calibrated"),
            "field_provisional": ("◐", PALETTE["warn"], "Field, provisional"),
            "synthetic_only": ("🧪", PALETTE["warn"], "Simulated data only"),
            "uncalibrated": ("○", PALETTE["muted"], "Uncalibrated"),
        }
        drift_style = {
            "degrading": ("📈", PALETTE["bad"], "Degrading"),
            "improving": ("📉", PALETTE["ok"], "Improving"),
            "stable": ("→", PALETTE["muted"], "Stable"),
            "insufficient_data": ("·", PALETTE["muted"], "Too little history"),
        }

        st.divider()
        for r in rows:
            icon, colour, label = status_style.get(
                r["calibration_status"], ("?", PALETTE["muted"], r["calibration_status"]))
            k = r["k"]
            head = st.columns([2.6, 1.6, 1.4, 1.4, 2.2])
            head[0].markdown(f"**{r['asset_id']}**  \n"
                             f"<span style='color:{PALETTE['muted']};font-size:.82rem'>"
                             f"{r['kind']} · {r['facility_id']} · {r['doses']} doses</span>",
                             unsafe_allow_html=True)
            head[1].metric("Decay constant k", f"{k['value']:.3f} /h",
                           help=f"95% interval {k['ci95_low']:.3f} – "
                                f"{k['ci95_high']:.3f} /h, from "
                                f"{k['observations']} observation(s).")
            head[2].metric("Uncertainty", f"±{k['relative_sd'] * 100:.1f}%",
                           help="Standard deviation of the estimate, in relative "
                                "terms. It shrinks with evidence and grows on its "
                                "own while the appliance goes unmeasured.")
            head[3].metric("Episodes", r["calibrations_accepted"],
                           delta=(f"-{r['calibrations_rejected']} rejected"
                                  if r["calibrations_rejected"] else None),
                           delta_color="off")
            d_icon, d_colour, d_label = drift_style.get(
                r["drift"]["status"], ("?", PALETTE["muted"], r["drift"]["status"]))
            head[4].markdown(
                f"<span style='background:{colour}22;color:{colour};padding:2px 9px;"
                f"border-radius:11px;font-size:.78rem;border:1px solid {colour}44'>"
                f"{icon} {label}</span><br>"
                f"<span style='background:{d_colour}22;color:{d_colour};padding:2px 9px;"
                f"border-radius:11px;font-size:.78rem;border:1px solid {d_colour}44'>"
                f"{d_icon} {d_label}</span>", unsafe_allow_html=True)

            st.caption(r["confidence_note"])
            if r["drift"]["status"] == "degrading":
                st.error(r["drift"]["detail"])
            elif r["drift"]["status"] == "improving":
                st.success(r["drift"]["detail"])

            with st.expander(f"{r['asset_id']}, calibration history and forecast"):
                detail = api_get(f"/v1/twins/{r['asset_id']}", silent=True)
                if detail and detail.get("calibration_history"):
                    hist = pd.DataFrame(detail["calibration_history"])
                    show = hist[["timestamp", "source", "samples", "k_measured",
                                 "r_squared", "k_before", "k_after", "accepted",
                                 "reason"]]
                    st.dataframe(show, use_container_width=True, hide_index=True)
                    accepted = hist[hist["accepted"]]
                    if len(accepted) > 1:
                        series = accepted.set_index("timestamp")[
                            ["k_measured", "k_after"]].rename(columns={
                                "k_measured": "Measured this episode",
                                "k_after": "Twin's estimate"})
                        st.line_chart(series, height=200)
                        st.caption("The twin does not chase each measurement. It "
                                   "folds each one in against how well it already "
                                   "knew the appliance and how fast a fridge can "
                                   "plausibly change, which is what separates real "
                                   "drift from a noisy afternoon.")

                fc1, fc2, fc3 = st.columns(3)
                f_hours = fc1.number_input("Hours without power", 0.5, 48.0, 6.0, 0.5,
                                           key=f"h_{r['asset_id']}")
                f_amb = fc2.number_input("Ambient (°C)", 5.0, 50.0, 30.0, 0.5,
                                         key=f"a_{r['asset_id']}")
                f_thr = fc3.number_input("Threshold (°C)", 2.0, 40.0, 8.0, 0.5,
                                         key=f"t_{r['asset_id']}")
                fc = api_get(f"/v1/twins/{r['asset_id']}/forecast", silent=True,
                             hours=f_hours, ambient_c=f_amb, threshold_c=f_thr)
                if fc:
                    g = st.columns(3)
                    g[0].metric(f"Predicted after {f_hours:g} h",
                                f"{fc['expected_c']:.2f} °C",
                                help="The expected value. The band beside it is what "
                                     "the parameter's own uncertainty implies.")
                    g[1].metric("Range", f"{fc['cool_bound_c']:.1f} – "
                                         f"{fc['warm_bound_c']:.1f} °C")
                    cons = fc["minutes_to_threshold_conservative"]
                    exp_m = fc["minutes_to_threshold_expected"]
                    g[2].metric(f"Minutes to {f_thr:g} °C",
                                f"{cons:.0f}" if cons is not None else "never",
                                delta=(f"expected {exp_m:.0f}"
                                       if exp_m is not None and cons is not None else None),
                                delta_color="off")
                    st.caption(fc["margin_note"])

                cc1, cc2 = st.columns([1, 2])
                if cc1.button("Calibrate from recorded readings",
                              key=f"cal_{r['asset_id']}"):
                    out = api_post("/v1/twins/calibrate",
                                   {"asset_id": r["asset_id"]})
                    if out:
                        st.success(
                            f"{out['episodes_accepted']} of {out['episodes_found']} "
                            f"episode(s) accepted · k = {out['k_per_hour']:.3f}/h "
                            f"±{out['k_uncertainty_pct']:.1f}% · "
                            f"{out['calibration_status']}")
                        st.rerun()
                cc2.caption("Scans the readings this service has recorded for warming "
                            "episodes, power cuts, long door-opens, defrost cycles, "
                            "and folds each one in. The source of the readings decides "
                            "whether the result counts as field evidence.")
            st.divider()

def _proof_of_cold(trip: dict, origin_id: str, dest_id: str,
                   lines: list, product_labels: dict) -> None:
    """The certificate, where the trip it certifies actually is.

    The custody record is this project's central claim, a tamper-evident,
    attributable proof that a consignment stayed cold, and until now it could
    not be reached from the interface at all. It existed as four API endpoints
    and nothing else: no way to raise a consignment, append an event, seal one
    on arrival or verify a certificate without a terminal and a JSON body. A
    demonstration of the system could not show the feature the system is
    about.

    It belongs here rather than on a tab of its own because a certificate is
    not a standalone document. It certifies *this* trip, with *this*
    consignment's accumulated exposure and *this* disposition, and every one of
    those is on screen directly above. A separate tab would mean retyping the
    facilities, the product and the doses, exactly the disconnect the dispatch
    pre-fill was built to remove.
    """
    st.divider()
    st.subheader("Proof of cold, the custody record")

    key_status = None
    existing = api_get("/v1/consignments", silent=True) or {}
    key_status = existing.get("key_status") or {}
    if key_status.get("warning"):
        st.warning("**%s** %s" % (key_status.get("level", "demonstration").upper(),
                                  key_status["warning"]), icon="🔓")

    st.caption(
        "An append-only hash chain per consignment: each entry carries the "
        "digest of the one before it, so altering or removing any historical "
        "entry invalidates every entry after it. Sealing signs the chain head "
        "under a facility key, which is what makes the record *attributable* "
        "as well as tamper-evident. Chains and certificates are stored in the "
        "durable record and survive a restart, before that they lived in "
        "process memory, which meant a deploy destroyed every custody record "
        "the service had produced.")

    raised = st.session_state.get("consignment_id")
    chain = api_get("/v1/consignments/%s" % raised, silent=True) if raised else None

    if not chain:
        default_id = "CON-%s-%s" % (datetime.now().strftime("%Y%m%d"),
                                    str(abs(hash((origin_id, dest_id)))) [:4])
        c1, c2 = st.columns([2, 2])
        consignment_id = c1.text_input(
            "Consignment ID", default_id, key="custody_new_id",
            help="Your own reference for this shipment. It is the key the "
                 "chain and the certificate are stored under.")
        handler = c2.text_input(
            "Handler reference", "", key="custody_handler",
            placeholder="staff number or initials",
            help="Stored as a salted one-way hash, never as a name, POPIA "
                 "data minimisation. A leaked record cannot be re-identified "
                 "without this facility's own salt.")
        total_doses = sum(int(line.get("doses") or 0) for line in lines)
        product_key = (lines[0].get("product") if lines else None)
        st.caption("Raises a chain for **%s doses of %s**, %s → %s, opening it "
                   "with a dispatch entry."
                   % (format(total_doses, ","),
                      product_labels.get(product_key, product_key or "n/a"),
                      origin_id, dest_id))
        if st.button("Raise a consignment", key="custody_create",
                     type="primary"):
            out = api_post("/v1/consignments", {
                "consignment_id": consignment_id,
                "origin_id": origin_id, "destination_id": dest_id,
                "product": product_key, "doses": total_doses,
                "handler_ref": handler or "unspecified"})
            if out:
                # Re-read and carry on down the page rather than rerunning.
                # A full-page rerun repaints every tab, and this panel has the
                # chain it needs the moment the call returns, there is nothing
                # upstream of here that the new consignment changes.
                st.session_state["consignment_id"] = out["consignment_id"]
                chain = api_get("/v1/consignments/%s" % out["consignment_id"],
                                silent=True)
        if not chain:
            return

    # --- an open or sealed chain ----------------------------------------
    certificate = chain.get("certificate")
    verification = chain.get("verification") or {}
    head = st.columns([2.4, 1.2, 1.2, 1.2])
    head[0].markdown("**%s** · %s" % (chain["consignment_id"],
                                      product_labels.get(chain.get("product"),
                                                         chain.get("product", "n/a"))))
    head[1].metric("Entries", verification.get("entries", len(chain.get("entries") or [])))
    head[2].metric("Chain", "valid" if verification.get("valid") else "BROKEN")
    head[3].metric("Durable", "yes" if chain.get("durable") else "in memory only",
                   help="Whether these entries have reached the database. A "
                        "chain held only in this process is not a custody "
                        "record.")
    if not verification.get("valid"):
        st.error("**This chain does not verify.** Broken at entry %s (%s). It "
                 "is shown rather than hidden: a record that fails "
                 "verification is itself evidence."
                 % (verification.get("broken_at_seq"),
                    verification.get("reason")), icon="🚨")

    entries = chain.get("entries") or []
    if entries:
        st.dataframe(pd.DataFrame([{
            "#": e["seq"],
            "When": e["timestamp_iso"][:19].replace("T", " "),
            "Event": e["event_type"],
            "Entry hash": e["entry_hash"][:16] + "…",
            "Links to": e["prev_hash"][:16] + "…",
        } for e in entries]), use_container_width=True, hide_index=True)

    if certificate is None:
        a1, a2 = st.columns([2, 2])
        event_type = a1.selectbox(
            "Add an event", ["leg_summary", "receipt", "excursion",
                             "intervention", "disposition"],
            key="custody_event_type")
        note = a2.text_input("Note", "", key="custody_event_note",
                             placeholder="what happened")
        b1, b2, b3 = st.columns([1.4, 1.4, 2])
        if b1.button("Append", key="custody_append"):
            payload = {"note": note} if note else {}
            if event_type == "leg_summary" and trip:
                # The leg the operator is looking at, not a blank form. The
                # numbers that justify a disposition belong IN the record.
                leg = trip.get("leg") or {}
                payload.update({
                    "distance_km": leg.get("distance_km"),
                    "drive_hours": leg.get("drive_hours"),
                    "arrival_temp_c": trip.get("arrival_temp_c"),
                    "peak_temp_c": trip.get("peak_temp_c"),
                    "disposition": trip.get("disposition"),
                    "limiting_product": trip.get("limiting_product"),
                })
            out = api_post("/v1/consignments/%s/event" % chain["consignment_id"],
                           payload, event_type=event_type)
            if out:
                chain = api_get("/v1/consignments/%s" % chain["consignment_id"],
                                silent=True) or chain
                entries = chain.get("entries") or []
        seal_facility = b3.text_input(
            "Consigned to", dest_id, key="custody_seal_facility",
            help="The facility this consignment is addressed to, recorded on "
                 "the certificate. The depot's signing key seals the chain "
                 "head; this facility countersigns later, on delivery.")
        if b2.button("Seal at dispatch", key="custody_seal", type="primary"):
            out = api_post("/v1/consignments/%s/seal" % chain["consignment_id"],
                           None, facility_id=seal_facility)
            if out:
                certificate = out["certificate"]
        if certificate is None:
            st.caption("Sealing closes the chain: no further entries can be "
                       "appended, the head is signed, and an EPI "
                       "stock-disposition event is emitted alongside the "
                       "certificate.")

    if certificate is not None:
        # Sealing is the depot's attestation. A delivery is a second, separate
        # act by a second party, and until it happens the certificate is
        # provisional and its verdict is withheld. A record carrying only the
        # sender's signature cannot tell an auditor whether anybody received
        # the stock, which is most of what a chain of custody is for.
        receipt = certificate.get("receipt") or {}
        is_final = bool(receipt.get("countersignature"))

        if is_final:
            st.success("**Delivered and confirmed** at %s on %s. Two "
                       "signatures: the depot sealed it, %s countersigned it."
                       % (receipt.get("receiver_facility_id", "the facility"),
                          str(receipt.get("confirmed_at", ""))[:19].replace("T", " "),
                          receipt.get("receiver_facility_id", "the receiver")),
                       icon="✅")
        else:
            st.info("**Sealed by the depot, awaiting confirmation at delivery.** "
                    "%d entries, signed %s. The verdict on the certificate is "
                    "withheld until the receiving facility confirms."
                    % (certificate["entry_count"], certificate["algorithm"]),
                    icon="🔒")
            c1, c2, c3 = st.columns([1.6, 1.6, 1.4])
            confirm_facility = c1.text_input(
                "Confirm at facility", certificate.get("facility_id", dest_id),
                key="custody_confirm_facility",
                help="The facility taking receipt. Its own key signs the "
                     "delivery, which is what makes this a handover between two "
                     "parties instead of one party's account of one.")
            confirm_key = c2.text_input(
                "Receiving facility key", "", type="password",
                key="custody_confirm_key",
                help="Leave blank to use the key this instance derives for that "
                     "facility. Set COLDPROOF_RECEIVER_KEY_<FACILITY> for a real "
                     "one.")
            confirm_by = c3.text_input(
                "Received by", "", key="custody_confirm_by",
                placeholder="staff number",
                help="Stored scrambled, never as a name.")
            if st.button("Confirm delivery", key="custody_confirm",
                         type="primary"):
                out = api_post(
                    "/v1/consignments/%s/confirm" % chain["consignment_id"],
                    {"facility_id": confirm_facility, "key": confirm_key,
                     "received_by": confirm_by})
                if out:
                    certificate = out["certificate"]
                    receipt = certificate.get("receipt") or {}
                    is_final = True
                    st.session_state.pop("custody_verification", None)
                    if not out.get("receiver_key_configured"):
                        st.warning(
                            "Confirmed with a key this instance derived for %s, "
                            "because no COLDPROOF_RECEIVER_KEY_%s is set. That "
                            "demonstrates the mechanism; it does not prove the "
                            "facility was present."
                            % (confirm_facility,
                               confirm_facility.upper().replace("-", "_")),
                            icon="🔑")
                    st.rerun()

        lines = ["head hash          %s" % certificate["head_hash"],
                 "depot signature    %s" % certificate["signature"]]
        if is_final:
            lines.append("receiver signature %s" % receipt["countersignature"])
        st.code("\n".join(lines), language="text")
        v1, v2 = st.columns([1.3, 3])
        if v1.button("Verify", key="custody_verify"):
            st.session_state["custody_verification"] = api_get(
                "/v1/consignments/%s/verify" % chain["consignment_id"])
        proof = st.session_state.get("custody_verification")
        if proof:
            disk = proof.get("from_durable_record") or {}
            # Three states, not two. None means nobody has confirmed the
            # delivery yet, which is the normal state of a certificate in
            # transit. False means somebody did and it does not hold.
            receipt_valid = proof.get("receipt_valid")
            receipt_word = ("not confirmed yet" if receipt_valid is None
                            else "valid" if receipt_valid else "INVALID")
            v2.markdown(
                "Chain in memory **%s** · depot seal **%s** · delivery "
                "countersignature **%s** · on disk: %s entries, chain **%s**, "
                "seal **%s**, matches memory **%s**"
                % ("valid" if (proof.get("chain") or {}).get("valid") else "BROKEN",
                   "valid" if proof.get("seal_valid") else "INVALID",
                   receipt_word,
                   disk.get("entries_on_disk", "n/a"),
                   "valid" if (disk.get("chain") or {}).get("valid") else "BROKEN",
                   "valid" if disk.get("seal_valid") else "INVALID",
                   "yes" if disk.get("matches_memory") else "NO"))
            st.caption(
                "Verification recomputes every digest from the rows **on "
                "disk**, not from the copy this process is holding. A record "
                "that verifies only in memory demonstrates that the process "
                "did not corrupt it, which is not the question anyone is "
                "asking.")
        # Two files, and they are not interchangeable. The JSON is the thing
        # that gets verified, because the signature covers a specific
        # serialisation of specific fields. The PDF is the same record laid out
        # for somebody who is not going to open a JSON file, and it prints the
        # SHA-256 of the JSON it was rendered from so a reader holding both can
        # prove they are one record. The PDF says on its own face that it is a
        # rendering and that the signature is checked against the file.
        d1, d2 = st.columns(2)
        d1.download_button(
            "Download the certificate (JSON)",
            data=json.dumps(certificate, indent=2, sort_keys=True),
            file_name="%s-certificate.json" % chain["consignment_id"],
            mime="application/json", key="custody_download",
            help="The verifiable artefact. This is what a verifier checks.")
        pdf = api_get_bytes("/v1/consignments/%s/certificate.pdf"
                            % chain["consignment_id"])
        if pdf:
            d2.download_button(
                "Download the certificate (PDF)",
                data=pdf,
                file_name="%s-certificate.pdf" % chain["consignment_id"],
                mime="application/pdf", key="custody_download_pdf",
                help="The readable copy, for a stock file, an email to a "
                     "provincial office, or an auditor.")
        else:
            d2.caption("The readable PDF is not available from the service "
                       "right now. The JSON is the evidence either way.")

    if st.button("Start a different consignment", key="custody_clear"):
        for stale in ("consignment_id", "custody_verification"):
            st.session_state.pop(stale, None)
        st.rerun()


# ===========================================================================
# 4. DISPATCH & ROUTING
# ===========================================================================
with tabs[3]:
    st.title("Dispatch & Routing")
    st.caption("National coverage: any facility in the registry to any other, over "
               "the OpenStreetMap road network.")

    facs = api_get("/v1/facilities", limit=3000)
    if not facs:
        st.stop()

    prods = api_get("/v1/products", silent=True) or {}
    product_keys = list(prods) or ["hexavalent_dtp_hepb_hib_ipv"]
    product_labels = {k: (prods.get(k) or {}).get("label", k) for k in product_keys}

    # ---------------------------------------------------------------------
    # Any facility can be an origin.
    #
    # The origin list used to be filtered to ids beginning DEP- or HOSP-, on
    # the assumption that stock only ever flows outward from a depot. That is
    # wrong about the case this screen exists for. When a clinic fridge fails,
    # the move that saves the doses starts AT THE CLINIC, and the clinic was
    # not in the list, so "Plan a move" from JOZ-FRIDGE-03 set an origin the
    # picker could not show and silently left it on whatever was selected
    # before. The operator saw a note saying the screen had been pre-filled
    # from a failing fridge in KwaZulu-Natal, above a route from a depot in the
    # Eastern Cape. Every facility is offered now; depots and hospitals are
    # merely listed first, because they are still the common starting point.
    # ---------------------------------------------------------------------
    def _facility_label(facility: dict) -> str:
        return "%s  ·  %s" % (facility["name"], facility["facility_id"])

    all_facilities = list(facs["facilities"])
    hubs = [f for f in all_facilities
            if str(f["facility_id"]).startswith(("DEP-", "HOSP-"))]
    spokes = [f for f in all_facilities
              if not str(f["facility_id"]).startswith(("DEP-", "HOSP-"))]
    origin_options = {_facility_label(f): f["facility_id"] for f in hubs + spokes}
    options = {_facility_label(f): f["facility_id"] for f in all_facilities}
    label_for_facility = {f["facility_id"]: _facility_label(f)
                          for f in all_facilities}

    def _raise_move(candidate: dict) -> None:
        """Carry an appliance's facility, product and dose count onto this screen.

        Writing the WIDGET keys, not just private ones, is the whole trick and
        the reason the old version did not work. Streamlit restores a keyed
        widget from `st.session_state` and IGNORES the `index=` or `default=`
        the script passes, so computing a default index from a pre-filled
        facility had no effect from the second render onward, the pickers kept
        whatever the operator had last chosen while the banner claimed they had
        been filled in. Setting the keys and rerunning makes the screen arrive
        genuinely pre-filled.
        """
        st.session_state["dispatch_from"] = candidate["facility_id"]
        st.session_state["dispatch_lines"] = candidate["consignment"]
        st.session_state["dispatch_note"] = (
            "Pre-filled from **%s** at %s, %s"
            % (candidate["asset_id"],
               candidate.get("facility_name") or candidate["facility_id"],
               candidate.get("why") or ""))
        label = label_for_facility.get(candidate["facility_id"])
        if label:
            st.session_state["origin_depot"] = label
        chosen = [product_labels[line["product"]]
                  for line in candidate.get("consignment") or []
                  if line.get("product") in product_labels]
        if chosen:
            st.session_state["dispatch_products"] = chosen
        for line in candidate.get("consignment") or []:
            if line.get("product") in product_labels:
                st.session_state["dispatch_doses_%s" % line["product"]] = \
                    int(line.get("doses") or 0)
        # A verdict computed for a different load must not survive the change
        # of load. Leaving it on screen is how a dispatcher reads yesterday's
        # "release" against today's consignment.
        st.session_state.pop("trip", None)
        st.session_state.pop("plan", None)
        st.rerun()

    # ---------------------------------------------------------------------
    # Stock that CAN be moved, the link between watching and acting.
    #
    # Before this, the monitor knew which appliances were in trouble and what
    # was in them, the routing engine knew how to get a van there, and the two
    # screens had no connection at all: an operator who had just been told to
    # evacuate JOZ-FRIDGE-03 retyped its facility, product and dose count into
    # another tab. One click now carries all of it across.
    #
    # One ranked list, read to two depths. The red panel is the act-now and
    # at-risk tiers, stock that warrants moving on its own. The picker beneath
    # it is the whole estate, in the same order, because most real vaccine
    # movements have nothing to do with a failing appliance: a depot pushing
    # routine stock out to clinics, a campaign that needs doses somewhere,
    # emptying a unit before it is serviced, redistributing before expiry.
    # Restricting dispatch to alarmed appliances quietly asserted that the only
    # reason to move vaccines is that something has gone wrong.
    # ---------------------------------------------------------------------
    roster = api_get("/v1/dispatch/candidates", silent=True, limit=200,
                     max_tier=3)
    entries = (roster or {}).get("candidates") or []
    pending = [c for c in entries if c.get("urgent")]

    if pending:
        st.error(
            "**%d appliance(s) hold stock that should be moved.** In priority "
            "order, from the Cold Chain Monitor." % len(pending), icon="🚨")
        for candidate in pending[:8]:
            row = st.columns([3.2, 1.3, 1.3, 1.4])
            row[0].markdown(
                "**%s** · %s  \n<span style='color:%s;font-size:.82rem'>%s</span>"
                % (candidate["asset_id"],
                   candidate.get("facility_name") or candidate["facility_id"],
                   PALETTE["muted"], (candidate.get("why") or "")[:150]),
                unsafe_allow_html=True)
            row[1].metric("Doses", format(candidate["doses"], ","))
            minutes = candidate.get("minutes_to_limit")
            row[2].metric("Margin",
                          ", " if minutes is None else "%.0f min" % minutes)
            if row[3].button("Plan a move",
                             key="dispatch_%s" % candidate["asset_id"]):
                _raise_move(candidate)
    elif entries:
        st.success("Nothing is at risk. This panel fills from the priority "
                   "ranking, so empty means nothing is wrong. Any appliance "
                   "below can still be moved.", icon="✅")

    routine = [c for c in entries if not c.get("urgent")]
    if entries:
        with st.expander("Move stock from any appliance, %d registered, %d "
                         "not currently at risk" % (len(entries), len(routine))):
            st.caption(
                "The same ranking, all the way down. Most moves are routine: "
                "distribution, campaign supply, emptying a unit before a "
                "service visit. Picking one fills in the trip the same way the "
                "red panel does.")
            chooser = {
                "%s%s  ·  %s  ·  %s doses  ·  %s"
                % ("🚨 " if c.get("urgent") else "",
                   c["asset_id"],
                   c.get("facility_name") or c.get("facility_id") or ", ",
                   format(c.get("doses") or 0, ","),
                   c.get("tier_label") or ""): c
                for c in entries}
            picked_label = st.selectbox(
                "Appliance", list(chooser), key="dispatch_any_asset",
                help="Ordered worst-first, the same order the monitor uses. "
                     "The 🚨 ones are also in the red panel above.")
            picked = chooser[picked_label]
            note_cols = st.columns([3, 1.4])
            note_cols[0].caption(
                "**%s** · %s · %s · %s"
                % (picked["asset_id"],
                   product_labels.get(picked["consignment"][0]["product"],
                                      picked["consignment"][0]["product"])
                   if picked.get("consignment") else "n/a",
                   picked.get("tier_label") or "",
                   picked.get("why") or ""))
            if note_cols[1].button("Plan this move", key="dispatch_any_go",
                                   use_container_width=True):
                _raise_move(picked)
    st.divider()

    if st.session_state.get("dispatch_note"):
        note_row = st.columns([5, 1])
        note_row[0].info(st.session_state["dispatch_note"], icon="📋")
        if note_row[1].button("Clear", key="dispatch_clear",
                              help="Drop the pre-fill and start from a blank "
                                   "consignment."):
            for stale in ("dispatch_note", "dispatch_from", "dispatch_lines",
                          "trip", "plan"):
                st.session_state.pop(stale, None)
            st.rerun()

    r1, r2 = st.columns(2)
    origin_labels = list(origin_options)
    destination_labels = list(options)
    o_label = r1.selectbox(
        "Origin", origin_labels, key="origin_depot",
        help="Where the consignment starts. Any facility in the registry, a "
             "provincial depot pushing stock out, or the clinic whose fridge "
             "has just failed. Depots and hospitals are listed first.")
    d_label = r2.selectbox(
        "Destination (drop point)", destination_labels,
        index=min(len(destination_labels) - 1, 24),
        key="destination_drop_point")
    origin_id, dest_id = origin_options[o_label], options[d_label]

    if origin_id == dest_id:
        st.warning("Origin and destination are the same facility. Pick a "
                   "different drop point before evaluating.", icon="⚠️")

    # ---------------------------------------------------------------------
    # The consignment. A van does not carry one product.
    #
    # Four products in one cooler box ride at the same temperature and have
    # completely different tolerances: OPV reaches its heat endpoint fifteen
    # times faster than a VVM30 product, while BCG survives freezing that
    # destroys the hexavalent. Evaluating one and calling it the load's verdict
    # is not a simplification, it is the wrong answer, and which product it is
    # wrong about depends on which way the temperature went.
    # ---------------------------------------------------------------------
    st.subheader("Consignment")
    # `prods` / `product_labels` are fetched once at the top of this tab, where
    # the pre-fill needs them to translate a candidate's product key into the
    # label the multiselect below stores.
    prefill_lines = st.session_state.get("dispatch_lines") or []
    default_products = [product_labels[line["product"]]
                        for line in prefill_lines
                        if line.get("product") in product_labels]
    if not default_products:
        default_products = [product_labels[product_keys[0]]]

    chosen_labels = st.multiselect(
        "Products in this load", [product_labels[k] for k in product_keys],
        default=default_products, key="dispatch_products",
        help="Select every product travelling together. Each is evaluated at "
             "the same temperatures, and the consignment's verdict is set by "
             "whichever copes least well, named, so you know what is limiting "
             "the load.")
    label_to_key = {v: k for k, v in product_labels.items()}
    chosen_keys = [label_to_key[label] for label in chosen_labels] or [product_keys[0]]

    prefill_doses = {line["product"]: line.get("doses") or 0
                     for line in prefill_lines}
    lines_payload = []
    dose_cols = st.columns(min(4, max(1, len(chosen_keys))))
    for position, key in enumerate(chosen_keys):
        detail = prods.get(key) or {}
        column = dose_cols[position % len(dose_cols)]
        value = int(prefill_doses.get(key, 600))
        doses_for_line = column.number_input(
            "%s, doses" % product_labels[key], 0, 1000000, value, 50,
            key="dispatch_doses_%s" % key,
            help="%s · window %g–%g °C · %s"
                 % (detail.get("presentation", "n/a"),
                    (detail.get("storage_window_c") or [2, 8])[0],
                    (detail.get("storage_window_c") or [2, 8])[1],
                    detail.get("vvm_class", "no VVM")))
        lines_payload.append({"product": key, "doses": int(doses_for_line)})

    windows = {tuple((prods.get(k) or {}).get("storage_window_c") or [2.0, 8.0])
               for k in chosen_keys}
    if len(windows) > 1:
        st.warning(
            "**These products do not share one storage window** (%s). No single "
            "transport temperature satisfies all of them equally, so the "
            "verdict below is set by the tightest, check which product is "
            "named as limiting before deciding the load is fine."
            % " and ".join("%g–%g °C" % w for w in sorted(windows)), icon="⚠️")
    freezers = [product_labels[k] for k in chosen_keys
                if (prods.get(k) or {}).get("freeze_sensitive")]
    tolerant = [product_labels[k] for k in chosen_keys
                if not (prods.get(k) or {}).get("freeze_sensitive")]
    if freezers and tolerant:
        st.caption(
            "This load mixes freeze-sensitive products (%s) with freeze-tolerant "
            "ones (%s). Packing conditioned ice packs against the "
            "freeze-sensitive cartons is the classic way a consignment is "
            "destroyed while its vial monitors stay unchanged."
            % (", ".join(freezers), ", ".join(tolerant)))

    st.subheader("Trip evaluation")
    t1, t2 = st.columns(2)
    idle = t1.number_input("Expected stop time (hours)", 0.0, 12.0, 0.5, 0.25,
                           key="expected_stop_time_hours")
    cooling = t2.selectbox("Cargo", ["Active refrigerated van",
                                     "Passive cooler box"],
                           key="cargo") == "Active refrigerated van"
    product = chosen_keys[0]

    if st.button("Evaluate this trip", type="primary", key="evaluate_this_trip"):
        st.session_state["trip"] = api_post("/v1/trip/evaluate", {
            "origin_id": origin_id, "destination_id": dest_id,
            "products": lines_payload,
            "idle_hours": idle, "active_cooling": cooling})

    trip = st.session_state.get("trip")
    if trip:
        leg = trip["leg"]
        if leg["estimated"]:
            st.warning(f"**Straight-line estimate, not a road route.** {leg['note']}")
        # A road shorter than the straight line between its own endpoints is
        # not a close call, so it is said here and not left in a caption. The
        # drive time is built from the same edge lengths, so it is understated
        # by the same amount and the arrival temperature with it.
        if leg.get("distance_is_impossible"):
            st.error(
                "%.0f km is below the %.0f km straight line, so this graph "
                "understates distance. Read the figures below as floors."
                % (leg["distance_km"], leg.get("straight_line_km") or 0.0),
                icon="📏")
            with st.expander("Why"):
                st.markdown(
                    "No road is shorter than the straight line between its own "
                    "endpoints, so this is not a rounding wobble.\n\n"
                    "The graph loaded here was built before the edge-length "
                    "fix. It charged each 150 m cluster cell at the gap "
                    "between two adjacent map vertices instead of the road "
                    "across the cell, which loses most of a densely-drawn "
                    "road. The loss is one-sided and worst on winding roads, "
                    "so it understates distance, drive time and the heat the "
                    "cargo takes on.\n\n"
                    "Rebuild once with `uv run coldproof-build --roads --graph` "
                    "and this goes away.")
        m = st.columns(5)
        m[0].metric("Distance", f"{leg['distance_km']:,.0f} km",
                    help="Summed from the graph's own edge lengths, plus the "
                         "unmapped hop from each facility to its nearest road "
                         "node.")
        m[1].metric("Drive time", f"{leg['drive_hours']:.1f} h")
        m[2].metric("Arrival temp", f"{trip['arrival_temp_c']:.2f} °C")
        m[3].metric("Peak temp", f"{trip['peak_temp_c']:.2f} °C")
        m[4].markdown("**Disposition**<br>" + disposition_tag(trip["disposition"]),
                      unsafe_allow_html=True)
        st.caption(trip["detail"])

        # Per-product breakdown. The consignment's verdict is its worst line,
        # and showing only that verdict hides which product produced it, which
        # is the actionable half. "This load is limited by the OPV" tells a
        # dispatcher what to repack; "the load is at risk" does not.
        lines = trip.get("lines") or []
        if len(lines) > 1:
            st.markdown("**Each product in this load, at the same temperatures**")
            st.dataframe(pd.DataFrame([{
                "Product": line["product_label"],
                "Doses": line["doses"],
                "Window (°C)": "%g – %g" % tuple(line["storage_window_c"]),
                "Freeze-sensitive": "yes" if line["freeze_sensitive"] else "no",
                "VVM": line["vvm_class"],
                "Peak (°C)": line["peak_temp_c"],
                "Arrival (°C)": line["arrival_temp_c"],
                "Heat budget": "%.4f%%" % line["vvm_budget_used_pct"],
                "Froze": "yes" if line["freeze_event"] else "",
                "Disposition": line["disposition"],
            } for line in lines]), use_container_width=True, hide_index=True)
            if trip.get("limiting_product_label"):
                st.caption("**Limited by the %s.** %s"
                           % (trip["limiting_product_label"],
                              trip.get("summary", "")))
        elif lines:
            st.caption(trip.get("summary", ""))

        if leg.get("surface_profile"):
            st.caption("**Road classes on this route (km):** " + " · ".join(
                f"{k} {v:,.0f}" for k, v in list(leg["surface_profile"].items())[:6]))

        geom = trip.get("geometry")
        if geom and geom.get("coordinates"):
            # The colour scale is a window, and a mixed load has more than one.
            # Drawing it against `chosen_keys[0]`, whichever product happened
            # to be selected first, meant a route could be drawn green against
            # a 2–8 °C product while the OPV riding beside it was already out
            # of specification. The limiting product is the one the disposition
            # was decided by, so it is the one the picture is drawn against.
            limiting = trip.get("limiting_product") or product
            window = (prods.get(limiting) or prods.get(product) or {}) \
                if isinstance(prods, dict) else {}
            components.html(route_map_html(
                geometry=geom,
                origin=trip["origin"], destination=trip["destination"],
                trace=trip.get("trace"),
                target_min_c=float(window.get("target_min_c", 2.0)),
                target_max_c=float(window.get("target_max_c", 8.0)),
                drive_hours=float(leg["drive_hours"]),
                distance_km=float(leg["distance_km"]),
                vehicle="🚚" if cooling else "🧊",
                title=f"{leg['origin_name']} → {leg['destination_name']}",
            ), height=555)
            st.caption(
                "The line is the road the optimiser chose, coloured by the cargo "
                "temperature the risk engine predicts **at that point on the "
                "route**, the same integration that produced the disposition "
                "above, so the picture and the verdict cannot disagree. Press "
                "**Run the trip** to move the vehicle along it."
                + (f" Drawn from {geom['source_nodes']:,} road-graph nodes."
                   if geom.get("source_nodes") else "")
                + (" **Hover the line** for the road you are on, the predicted "
                   "cargo temperature there and which side of the %g–%g °C "
                   "window it falls on."
                   % (float(window.get("target_min_c", 2.0)),
                      float(window.get("target_max_c", 8.0)))
                   if geom.get("point_roads") else "")
            )

            # The route as roads. "312 km, 4.1 hours" is not a route; "N2 to
            # Hluhluwe, then R22 north" is, so the ordered itinerary is still
            # here, where it can be read, copied and handed to a driver.
            #
            # It is no longer drawn ON the map, and no longer open by default.
            # A thirty-line itinerary pinned over the north-west corner of a
            # national route answered a question nobody was asking for the
            # whole session, in the one place where the answer costs you the
            # map. The road under the cursor is the one an operator actually
            # wants, and hovering the line gives it, with the predicted cargo
            # temperature there. The full list is one click away for the case
            # where a list is genuinely what is wanted.
            roads = geom.get("roads") or []
            if roads:
                significant = [r for r in roads if r["distance_km"] >= 0.5]
                named_km = sum(r["distance_km"] for r in significant
                               if r["label"] != "unnamed road")
                total_km = sum(r["distance_km"] for r in significant) or 1.0
                with st.expander("Roads on this route, %d segment%s, %.0f%% "
                                 "named" % (len(significant),
                                            "" if len(significant) == 1 else "s",
                                            100.0 * named_km / total_km)):
                    road_df = pd.DataFrame([{
                        "#": i + 1,
                        "Road": r["label"],
                        "Class": r.get("fclass") or ", ",
                        "Distance (km)": round(r["distance_km"], 1),
                    } for i, r in enumerate(significant)])
                    st.dataframe(road_df, use_container_width=True,
                                 hide_index=True)
                    st.caption(
                        "Road names come from the same OpenStreetMap extract as "
                        "the graph itself, matched to each route vertex by "
                        "nearest named segment. **%.0f%% of this route matched "
                        "a named road**; the rest is reported as *unnamed road* "
                        "rather than attributed to whatever happened to be "
                        "closest, because a map that labels the wrong road is "
                        "worse than one that says it does not know."
                        % (100.0 * named_km / total_km))
            elif geom.get("roads_indexed") is False and not geom.get("estimated"):
                st.info(
                    "**Road names are not indexed on this instance,** so the "
                    "route is drawn without them. Build the index once, it "
                    "reads the road extract you already have and does **not** "
                    "rebuild the graph:", icon="🛣️")
                st.code("uv run coldproof-build --road-names",
                        language="powershell")
            if trip.get("trace"):
                tdf = pd.DataFrame(trip["trace"])
                tdf["Hours elapsed"] = tdf["hours"]
                st.line_chart(tdf.set_index("Hours elapsed")[["temp_c"]].rename(
                    columns={"temp_c": "Cargo temperature (°C)"}), height=200)

        # --- what this route was chosen FOR ------------------------------
        cost_model = trip.get("cost_model") or {}
        if cost_model:
            with st.expander("Why this road, the cost this route was minimised for"):
                st.caption(cost_model.get("explanation", ""))
                if cost_model.get("weighting") == "thermal":
                    cm = st.columns(4)
                    cm[0].metric("Optimised for",
                                 cost_model.get("vvm_class", "n/a"),
                                 help="The least heat-tolerant product in the "
                                      "load. Choosing the road for one product "
                                      "and reporting the verdict of another is "
                                      "how a van ends up on a road picked for "
                                      "the hexavalent while the OPV beside it "
                                      "pays for it.")
                    cm[1].metric("Heat budget",
                                 "%.0f h" % cost_model.get(
                                     "heat_budget_hours_at_37c", 0),
                                 help="Equivalent hours at 37 °C before this "
                                      "product reaches its vial-monitor "
                                      "endpoint.")
                    cm[2].metric("Accrues above",
                                 "%g °C" % cost_model.get(
                                     "heat_accrual_threshold_c", 8))
                    cm[3].metric("Detour rate",
                                 "%g h / 1%%" % cost_model.get(
                                     "detour_hours_per_pct_budget", 1.0),
                                 help="Hours of extra driving accepted to save "
                                      "1% of the heat budget. A policy, not a "
                                      "measurement, argue with it.")
                    ambient_field = cost_model.get("ambient_field") or {}
                    if ambient_field:
                        st.caption(
                            "**Ambient along the corridor:** %.1f–%.1f °C from "
                            "%d sample(s) (%s). %s"
                            % (ambient_field.get("min_c", 0),
                               ambient_field.get("max_c", 0),
                               ambient_field.get("samples", 0),
                               ambient_field.get("source", "unknown"),
                               ambient_field.get("note", "")))
                st.caption(
                    "This replaced a surface-roughness cost inherited from a "
                    "seafood cold chain. A rough road bruises a fish and does "
                    "nothing to a vaccine, so that cost was biasing every "
                    "route away from rural access roads for no reason.")

        _proof_of_cold(trip, origin_id, dest_id, lines_payload,
                       product_labels)

    st.divider()
    st.subheader("Plan a future trip")
    st.caption("Route choice moves peak cargo temperature by a fraction of a "
               "degree. **Departure timing moves it by several.**")

    conditions_payload = api_get("/v1/trip/conditions", silent=True,
                                 facility_id=origin_id) or {}
    conditions = conditions_payload.get("conditions") or []
    live = conditions_payload.get("live") or {}
    if live.get("available") and live.get("driven_by"):
        st.error(
            "**SAWS has warnings in force for %s%s.** The planner suggests the "
            "**%s** scenario. %s"
            % (origin_id,
               " (SIMULATED fixture)" if live.get("simulated") else "",
               live.get("recommended_label", "n/a"),
               live.get("reason", "")), icon="🌩️")
    condition_labels = [c["label"] for c in conditions] or ["As forecast"]
    condition_keys = [c["key"] for c in conditions] or ["as_forecast"]

    p1, p2, p3 = st.columns([1, 1, 2])
    horizon_days = p1.number_input(
        "Days ahead to consider", 1, 16, 5, 1, key="plan_days",
        help="Open-Meteo publishes 16 days of hourly data. Beyond about seven "
             "the forecast is weak enough that the ranking is indicative.")
    slot_hours = p2.select_slider("Slot size (hours)", [1.0, 2.0, 3.0, 4.0, 6.0],
                                  3.0, key="plan_slot")
    condition_label = p3.selectbox("Conditions", condition_labels,
                                   key="plan_condition")
    scenario_key = condition_keys[condition_labels.index(condition_label)]
    scenario = next((c for c in conditions if c["key"] == scenario_key), None)
    if scenario and scenario.get("description"):
        st.caption("**%s**, %s" % (scenario["label"], scenario["description"]))

    w1, w2 = st.columns(2)
    earliest = w1.number_input(
        "Earliest departure hour", 0, 23, 5, 1, key="plan_earliest",
        help="A 02:00 slot may be thermally ideal and operationally "
             "impossible. A planner that keeps recommending one stops being "
             "used.")
    latest = w2.number_input("Latest departure hour", 0, 23, 18, 1,
                             key="plan_latest")

    u1, u2 = st.columns(2)
    use_warnings = u1.checkbox(
        "Score each slot against SAWS warnings on this route", value=True,
        key="plan_use_warnings",
        help="Warnings that name a stop on the route, or a road it uses, are "
             "applied to the slots whose hours they overlap: heat and cold "
             "shift the ambient for those hours, road warnings add a delay "
             "and, at orange or red level or for flooding or snow, make the "
             "slot not advised.")
    province_level = u2.checkbox(
        "Also apply province-only matches", value=False,
        key="plan_warnings_province",
        help="Off by default. A warning for one municipality says little about "
             "a clinic hundreds of kilometres away in the same province.")

    if st.button("Rank departure slots", type="primary", key="plan_run"):
        st.session_state["plan"] = api_post("/v1/trip/plan", {
            "origin_id": origin_id, "destination_id": dest_id,
            "products": lines_payload, "days": int(horizon_days),
            "slot_hours": float(slot_hours), "idle_hours": idle,
            "active_cooling": cooling, "scenario": scenario_key,
            "earliest_hour": int(earliest), "latest_hour": int(latest),
            "use_warnings": bool(use_warnings),
            "warnings_province_level": bool(province_level)})

    plan = st.session_state.get("plan")
    if plan:
        forecast = plan.get("forecast") or {}
        summary = plan.get("summary") or {}

        # Provenance first, and prominently. A plan made against a climatology
        # curve because the network was down must never be mistaken for one made
        # against a forecast, it demonstrates the mechanism and nothing else.
        if forecast.get("is_forecast"):
            st.caption("Forecast: **%s**, %s hourly readings covering %s days, "
                       "%.1f–%.1f °C along the route."
                       % (forecast.get("source"), forecast.get("hours"),
                          forecast.get("days"), forecast.get("min_temp_c", 0),
                          forecast.get("max_temp_c", 0)))
        else:
            st.error("**This is not a forecast.** %s"
                     % forecast.get("note", ""), icon="🌐")

        warn = plan.get("warnings") or {}
        if warn.get("used") and warn.get("matched_to_route"):
            st.warning("**%s**%s"
                       % (warn.get("note", ""),
                          "" if not warn.get("simulated") else
                          " These are SIMULATED warnings from the fixture "
                          "file, not issued by SAWS."), icon="🌩️")
            with st.expander("SAWS warnings on this route (%d)"
                             % warn.get("matched_to_route", 0)):
                st.dataframe(pd.DataFrame([{
                    "Event": w.get("event"),
                    "Level": w.get("level") or ", ",
                    "Colour": w.get("colour") or ", ",
                    "From": (w.get("start_time") or "")[:16].replace("T", " "),
                    "Until": (w.get("expires") or "")[:16].replace("T", " "),
                    "Area": w.get("area") or ", ",
                    "Why it applies": w.get("match_detail") or ", ",
                } for w in warn.get("warnings") or []]),
                    use_container_width=True, hide_index=True)
        elif warn.get("note"):
            st.caption("🌩️ " + warn["note"])

        if summary.get("headline"):
            if summary.get("best", {}).get("doses_at_discard"):
                st.error(summary["headline"], icon="🛑")
            else:
                st.success(summary["headline"], icon="📅")

        slots = plan.get("slots") or []
        if slots:
            best = slots[0]
            g = st.columns(5)
            g[0].metric("Depart", best["depart_label"])
            g[1].metric("Peak cargo", "%.1f °C" % best["peak_cargo_temp_c"])
            g[2].metric("Mean ambient", "%.1f °C" % best["mean_ambient_c"])
            g[3].metric("Limited by", best["limiting_product_label"] or ", ",
                        help="The product in this load that copes least well. "
                             "A mixed consignment is exactly as good as its "
                             "most vulnerable line.")
            g[4].metric("Safe slots", "%d/%d" % (summary.get("safe_slots", 0),
                                                 summary.get("slots", 0)),
                        help="Slots where every product in the load arrives "
                             "usable with nothing discarded.")

            frame = pd.DataFrame([{
                "Rank": s["rank"],
                "Depart": s["depart_label"],
                "Days ahead": s["days_ahead"],
                "Mean ambient (°C)": s["mean_ambient_c"],
                "Max ambient (°C)": s["max_ambient_c"],
                "Peak cargo (°C)": s["peak_cargo_temp_c"],
                "Arrival (°C)": s["arrival_temp_c"],
                "Disposition": s["disposition"],
                "Limited by": s["limiting_product_label"],
                "Doses lost": s["doses_at_discard"],
                "Heat budget": "%.3f%%" % s["vvm_budget_used_pct"],
                "Freeze risk": "yes" if s["any_freeze"] else "",
                "SAWS warnings": ", ".join(sorted({w.get("event") or "?"
                                                   for w in s.get("warnings") or []})),
                "Advised": "NO" if s.get("not_advised") else "",
            } for s in slots])
            st.dataframe(frame, use_container_width=True, hide_index=True,
                         height=360)

            chart = pd.DataFrame({
                "Departure": [s["depart_label"] for s in slots],
                "Peak cargo (°C)": [s["peak_cargo_temp_c"] for s in slots],
            })
            # Sorted by TIME for the chart, not by rank, the shape of the day
            # is the point, and a chart sorted by rank hides it.
            chart["_at"] = [s["depart_at"] for s in slots]
            chart = chart.sort_values("_at").drop(columns=["_at"])
            st.bar_chart(chart.set_index("Departure"), height=260)
            st.caption("Same road, same van, same load, only the departure "
                       "slot changes. The spread across this chart is what "
                       "timing is worth, and it is free.")

            st.download_button(
                "Download the plan (.csv)", frame.to_csv(index=False),
                file_name="departure_plan_%s_%s.csv"
                          % (origin_id, datetime.now().strftime("%Y%m%d")),
                key="download_plan")

            hourly = plan.get("hourly") or []
            if hourly:
                with st.expander("The forecast this plan was built on"):
                    curve = pd.DataFrame(hourly)
                    curve["ts"] = pd.to_datetime(curve["ts"], format="mixed",
                                                 utc=True)
                    st.line_chart(
                        curve.set_index("ts")[["temp_c"]].rename(
                            columns={"temp_c": "Ambient along the route (°C)"}),
                        height=220)
                    st.caption("Averaged hour by hour between the origin and "
                               "the destination. A 380 km leg can span a "
                               "coastal depot and an interior clinic ten "
                               "degrees apart, so planning the whole drive "
                               "against the depot's weather is how a van leaves "
                               "into conditions nobody looked up.")

            with st.expander("Compare every condition side by side"):
                st.caption("The same slots, re-scored under each scenario. A "
                           "departure that is optimal as forecast and "
                           "catastrophic if the refrigeration fails is worth "
                           "knowing about before the van leaves.")
                if st.button("Run every condition", key="plan_all_conditions"):
                    rows = []
                    for entry in conditions:
                        result = api_post("/v1/trip/plan", {
                            "origin_id": origin_id, "destination_id": dest_id,
                            "products": lines_payload, "days": int(horizon_days),
                            "slot_hours": float(slot_hours),
                            "idle_hours": idle, "active_cooling": cooling,
                            "scenario": entry["key"],
                            "earliest_hour": int(earliest),
                            "latest_hour": int(latest)}, silent=True)
                        if not result or not result.get("slots"):
                            continue
                        top = result["slots"][0]
                        info = result.get("summary") or {}
                        rows.append({
                            "Condition": entry["label"],
                            "Best departure": top["depart_label"],
                            "Peak cargo (°C)": top["peak_cargo_temp_c"],
                            "Disposition": top["disposition"],
                            "Limited by": top["limiting_product_label"],
                            "Doses lost at best slot": top["doses_at_discard"],
                            "Safe slots": "%d/%d" % (info.get("safe_slots", 0),
                                                     info.get("slots", 0)),
                        })
                    if rows:
                        st.session_state["plan_conditions"] = rows
                if st.session_state.get("plan_conditions"):
                    st.dataframe(pd.DataFrame(st.session_state["plan_conditions"]),
                                 use_container_width=True, hide_index=True)
                    st.caption("If the recommended departure changes between "
                               "conditions, the plan is fragile and the "
                               "contingency needs stating before dispatch, not "
                               "after.")
        else:
            st.warning("No departure slot fell inside the working window. "
                       "Widen the earliest/latest hours.")
    else:
        st.info("Choose the load and the conditions above, then press **Rank "
                "departure slots** to see which day and hour to send it.")

    with st.expander("Nearest reachable drop points"):
        if st.button("Find nearest clinics", key="find_nearest_clinics"):
            near = api_get("/v1/facilities/nearest", facility_id=origin_id,
                           kind="clinic", limit=8)
            if near:
                st.dataframe(pd.DataFrame([{
                    "Facility": c["facility"]["name"],
                    "Straight line (km)": c["straight_line_km"],
                    "Road (km)": c["road_km"],
                    "Drive (h)": c["drive_hours"],
                    "Estimated?": "yes" if c["estimated"] else "no",
                } for c in near["candidates"]]), use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("Live vehicle")
    st.caption("Where the van is, how cold the cargo is, and when it last "
               "reported.")

    fleet = api_get("/v1/fleet", silent=True)
    if not fleet or not fleet["vehicles"]:
        st.info("**No vehicle is reporting yet.** Setting a phone up to report "
                "positions takes a minute and is written up in "
                "`docs/RUN_ORDER.md`.")
    else:
        vehicles = {f"{v['asset_id']}  ·  {v['fix_count']} fixes": v["asset_id"]
                    for v in fleet["vehicles"]}
        pick_v = st.selectbox("Vehicle", list(vehicles), key="fleet_vehicle")
        progress = api_post("/v1/fleet/progress", {
            "asset_id": vehicles[pick_v], "origin_id": origin_id,
            "destination_id": dest_id, "product": product,
            "idle_hours": idle, "active_cooling": cooling}, silent=True)

        if progress and progress.get("available"):
            # The map first. Somebody opening this panel wants to see where the
            # van is, and everything else on the screen is a caption on that
            # picture. It used to sit under five metrics, two red banners and
            # three explanatory paragraphs, most of which were measurements
            # against a route the phone was never on.
            pw = (prods.get(product) or {}) if isinstance(prods, dict) else {}
            relationship = progress.get("route_relationship") or (
                "on_route" if progress.get("on_route") else "diverted")
            components.html(route_map_html(
                geometry=progress["geometry"],
                origin=progress["plan"]["origin"],
                destination=progress["plan"]["destination"],
                trace=progress.get("trace"),
                target_min_c=float(pw.get("target_min_c", 2.0)),
                target_max_c=float(pw.get("target_max_c", 8.0)),
                drive_hours=float(progress["plan"]["drive_hours"]),
                # The SAME distance the progress figures are against, so the
                # map's readout and the numbers beside it cannot disagree.
                distance_km=float(progress.get("route_length_km")
                                  or progress["plan"]["distance_km"]),
                vehicle="🚚" if cooling else "🧊",
                title="%s · %s" % (vehicles[pick_v],
                                   "live" if progress.get("fix_is_live")
                                   else "last known position"),
                live={
                    "lat": progress["position"]["lat"],
                    "lon": progress["position"]["lon"],
                    "fraction": progress["fraction"],
                    "along_km": progress["along_km"],
                    "route_length_km": progress["route_length_km"],
                    "on_route": progress["on_route"],
                    "off_route_km": progress["off_route_km"],
                    "nearest_lat": progress["nearest_lat"],
                    "nearest_lon": progress["nearest_lon"],
                    "age_seconds": progress["position"]["age_seconds"],
                    "observed_speed_kmh": progress.get("observed_speed_kmh"),
                    "eta_hours": progress.get("eta_hours"),
                },
            ), height=555)

            # Four things, in the order somebody asks them. Cargo first: it is
            # the only one on this screen that decides whether vaccine is still
            # good. Arrival is shown only when the vehicle is actually on this
            # route, because an arrival time computed from a journey the van is
            # not making is a number with nothing behind it.
            observed = progress.get("observed_temp_c")
            m = st.columns(4)
            if observed is not None:
                lo = float(pw.get("target_min_c", 2.0))
                hi = float(pw.get("target_max_c", 8.0))
                inside = lo <= observed <= hi
                m[0].metric("Cargo", "%.1f °C" % observed,
                            delta="in specification" if inside
                                  else "OUTSIDE %g to %g °C" % (lo, hi),
                            delta_color="normal" if inside else "inverse")
            else:
                m[0].metric("Cargo", ", ",
                            help="No cargo probe is reporting on this vehicle. "
                                 "A phone carries a position; a probe carries a "
                                 "temperature.")
            age = progress.get("fix_age_seconds")
            m[1].metric("Last reported",
                        _humanise_seconds(age) if age is not None else "n/a",
                        delta="live" if progress.get("fix_is_live") else "stale",
                        delta_color="normal" if progress.get("fix_is_live")
                                    else "inverse")
            m[2].metric("Speed",
                        "%.0f km/h" % progress["observed_speed_kmh"]
                        if progress.get("observed_speed_kmh") is not None else "n/a",
                        help="Worked out from the track itself. A parked phone "
                             "that keeps reporting says 0; the track agrees.")
            if relationship == "on_route" and progress.get("eta_hours") is not None:
                m[3].metric("Arriving in", "%.1f h" % progress["eta_hours"])
            else:
                m[3].metric("Arriving in", ", ",
                            help=progress.get("eta_basis")
                                 or "No arrival time can be derived yet.")

            # One line about how this vehicle stands to the selected trip.
            if relationship == "on_route":
                st.success("On the selected trip: %s of %s km covered."
                           % (f"{progress['along_km']:,.0f}",
                              f"{progress['route_length_km']:,.0f}"), icon="✅")
            elif relationship == "different_journey":
                st.info("%s Tracking only." % progress.get("alert", ""), icon="📍")
            else:
                st.warning(progress.get("alert", "Off the planned route."),
                           icon="↗")

            if progress.get("staleness_alert"):
                st.warning(progress["staleness_alert"], icon="📡")

            if progress.get("temp_gap_c") is not None:
                gap = progress["temp_gap_c"]
                line = ("Predicted %.1f °C here, probe reads %.1f °C (%+.1f)."
                        % (progress["predicted_temp_c"],
                           progress["observed_temp_c"], gap))
                (st.error if abs(gap) > 3 else st.warning if abs(gap) > 1.5
                 else st.success)(line)

            # Everything a dispatcher or a judge might want to interrogate,
            # in one place, closed by default.
            with st.expander("Detail"):
                st.markdown("**Measured against** %s, the route selected above. "
                            "Nothing links a phone to a consignment yet, so "
                            "this comparison is only meaningful when the "
                            "vehicle is actually making that trip."
                            % (progress.get("plan") or {}).get(
                                "route_label", "the current plan"))
                d = st.columns(4)
                d[0].metric("Along the route", f"{progress['along_km']:,.0f} km",
                            delta=f"{progress['fraction'] * 100:.0f}% of "
                                  f"{progress['route_length_km']:,.0f} km drawn",
                            delta_color="off")
                d[1].metric("Remaining", f"{progress['remaining_km']:,.0f} km")
                d[2].metric("Off route", f"{progress['off_route_km']:,.2f} km")
                d[3].metric("Fixes received", f"{progress.get('fix_count', 0):,}")

                if progress.get("eta_basis"):
                    st.caption("Arrival time: %s" % progress["eta_basis"])
                for key in ("staleness_detail", "alert_detail", "cargo_note"):
                    if progress.get(key):
                        st.caption(progress[key])
                if progress.get("plan_warning"):
                    st.caption(progress["plan_warning"])

                distances = progress.get("distances") or {}
                if distances:
                    st.caption("Road %.0f km, drawn %.0f km. Positional figures "
                               "are measured against the drawn line."
                               % (distances.get("road_distance_km", 0),
                                  distances.get("geometry_length_km", 0)))
                    if distances.get("warning"):
                        st.caption("⚠ %s %s" % (distances["warning"],
                                                distances.get("warning_detail", "")))
                st.caption("The vehicle is drawn where it is, not snapped onto "
                           "the plan. A dashed tether shows the gap when it is "
                           "off route.")
        elif progress:
            st.warning(progress.get("reason", "No progress available."))

# ===========================================================================
# 4. WEATHER & AMBIENT
# ===========================================================================
def _severe_weather_panel(facility_id: str) -> None:
    """Severe-weather warnings from SAWS, and what each one means here.

    A warning is not a number this system could have computed. A forecast feed
    gives temperatures; a heat-wave warning is a meteorologist's judgement
    about a synoptic situation, and there is no honest way to derive one. So
    when SAWS is not configured this panel says the feature is unavailable
    rather than simulating something that would then be acted on.

    Warnings are split by what they actually change. Extreme Heat changes the
    thermal problem, appliances warm faster, cooler boxes hold for less time,
    departure windows move. Flooding does not change the thermal problem at
    all; it changes whether the van arrives. One undifferentiated "severe
    weather" badge would either over-react to the second or under-react to the
    first.
    """
    payload = api_get("/v1/weather/warnings", silent=True,
                      facility_id=facility_id)
    if not payload:
        return

    if not payload.get("available"):
        with st.expander("Severe-weather warnings, not available"):
            st.info(payload.get("note", ""), icon="🌩️")
            events = payload.get("events_covered") or []
            if events:
                st.caption("SAWS issues warnings for: " + ", ".join(events) + ".")
        return

    thermal = payload.get("affecting_cold_chain") or []
    transit = payload.get("affecting_transit") or []
    if not payload.get("count"):
        st.success("**No severe-weather warnings** in force for this area.",
                   icon="✅")
        return

    if thermal:
        st.error("**%d warning(s) affecting the cold chain.** Appliances warm "
                 "faster and cooler boxes hold for less time under these "
                 "conditions." % len(thermal), icon="🌡️")
    if transit:
        st.warning("**%d warning(s) affecting transit.** These do not change "
                   "the thermal problem, they change whether the van arrives, "
                   "which the planner models as a delay." % len(transit),
                   icon="🚧")

    if payload.get("simulated"):
        st.info("These warnings are **SIMULATED**, read from the fixture file "
                "named by SAWS_WARNINGS_FIXTURE. They were not issued by SAWS.",
                icon="🧪")
    st.dataframe(pd.DataFrame([{
        "Event": w.get("event"),
        "Affects": ("cold chain" if w.get("affects_cold_chain")
                    else "transit" if w.get("affects_transit") else "n/a"),
        "Level": w.get("level") or ", ",
        "Colour": w.get("colour") or ", ",
        "Area": w.get("area") or ", ",
        "Match": w.get("match_basis") or ", ",
        "From": (w.get("start_time") or "")[:16].replace("T", " "),
        "Until": (w.get("expires") or "")[:16].replace("T", " "),
    } for w in payload["warnings"]]), use_container_width=True, hide_index=True)
    for w in payload["warnings"]:
        if w.get("instruction"):
            st.caption("**%s, %s:** %s" % (w.get("event"), w.get("area") or "",
                                           w["instruction"]))

    unknown = payload.get("unrecognised_events") or []
    if unknown:
        st.caption(
            "**%s**, this build does not recognise %s as one of the fourteen "
            "published event types, so it is shown without being classified. "
            "Hiding a warning the system does not understand is the opposite "
            "of what a warning is for."
            % (", ".join(unknown), "them" if len(unknown) > 1 else "it"))


with tabs[4]:
    st.title("Weather & Ambient Risk")
    st.caption("Ambient drives everything downstream: how fast an appliance warms "
               "when it loses power, and how long a cooler box holds. The "
               "provider chain is **SAWS → OpenWeatherMap → Open-Meteo → "
               "labelled climatology**, and every reading names the provider "
               "that actually served it, not the one this build would have "
               "preferred.")

    facs_w = api_get("/v1/facilities", limit=3000)
    if facs_w:
        w_options = {f"{f['name']}  ·  {f['facility_id']}": f["facility_id"]
                     for f in facs_w["facilities"]}
        pick = st.selectbox("Facility", list(w_options), key="weather_facility")
        _severe_weather_panel(w_options[pick])
        wx = api_get(f"/v1/weather/facility/{w_options[pick]}")
        if wx:
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Ambient", f"{wx['temp_c']:.1f} °C")
            k2.metric("Rain", f"{wx['rain_mm']:.1f} mm")
            k3.metric("Alert", wx["alert"])
            k4.metric("Source", wx["source"])

            alert = wx["alert"]
            note = wx["cold_chain_note"]
            if alert == "Extreme Heat":
                st.error(f"**{alert}**, {note}")
            elif alert == "Freeze Risk":
                st.error(f"**{alert}**, {note}")
            elif alert in ("Elevated Heat", "Heavy Rain / Access Risk"):
                st.warning(f"**{alert}**, {note}")
            else:
                st.success(f"**{alert}**, {note}")

            st.caption("The fish system tracked heat only. A 2–8 °C biological fails "
                       "in both directions, and the cold direction is the one the "
                       "installed base of vaccine vial monitors cannot see.")

    st.divider()
    st.subheader("Ambient along a route")
    if st.session_state.get("trip"):
        leg = st.session_state["trip"]["leg"]
        prof = api_get("/v1/weather/route", origin_id=leg["origin_id"],
                       destination_id=leg["destination_id"], samples=5)
        if prof:
            pdf = pd.DataFrame([{
                "Point": p["label"], "Ambient (°C)": p["temp_c"],
                "Rain (mm)": p["rain_mm"], "Alert": p["alert"], "Source": p["source"],
            } for p in prof["points"]])
            st.dataframe(pdf, use_container_width=True, hide_index=True)
            st.line_chart(pdf.set_index("Point")[["Ambient (°C)"]], height=220)
    else:
        st.info("Evaluate a trip on the **Dispatch & Routing** tab to see the ambient "
                "profile along its route.")

# ===========================================================================
# 5. AI ADVISORY
# ===========================================================================
with tabs[5]:
    st.title("AI Advisory")

    ai = health.get("ai", {})
    if ai.get("mode") == "local_llm":
        st.success(f"**Local model active**, `{ai.get('model')}`, running offline on "
                   f"CPU. No cloud call, no data leaves the machine.")
    else:
        st.info(f"**Deterministic mode.** {ai.get('error') or 'The local model is not loaded.'}\n\n"
                "Briefings are template-generated and fully usable. Install "
                "`transformers` and `torch` to enable the local model, the system "
                "is designed to work without it, which is what makes it safe to "
                "deploy on a clinic machine that cannot host 1.5B parameters.")

    st.warning("**The boundary, stated plainly:** the deterministic potency engine "
               "makes every disposition decision. The language model only explains a "
               "decision already made, from figures it is passed and never "
               "re-derives. It cannot change a disposition, and it is never asked a "
               "clinical question.", icon="🛡️")

    assets_ai = api_get("/v1/assets", silent=True)
    if assets_ai and assets_ai["assets"]:
        ids = [a["asset_id"] for a in assets_ai["assets"]]
        a1, a2 = st.columns([3, 1])
        target = a1.selectbox("Appliance", ids, key="appliance")
        force_det = a2.checkbox("Force deterministic", value=False,
                                help="Compare the template briefing against the model's.", key="force_deterministic")
        if st.button("Generate briefing", type="primary", key="generate_briefing"):
            with st.spinner("Generating…"):
                out = api_post("/v1/ai/advisory", {"asset_id": target,
                                                   "force_deterministic": force_det})
            if out:
                st.session_state["advisory"] = out
        adv = st.session_state.get("advisory")
        if adv:
            mode_note = ("generated by the local model" if adv["ai_available"]
                         else "deterministic template")
            st.caption(f"*Briefing {mode_note}.*")
            if adv.get("error"):
                st.caption(f"*Model unavailable: {adv['error']}*")
            st.markdown(adv["markdown"])
            st.download_button("Download briefing (.md)", adv["markdown"],
                               file_name=f"briefing_{target}_{datetime.now():%Y%m%d_%H%M}.md", key="download_briefing_md")
    else:
        st.info("Register an appliance on the **Cold Chain Monitor** tab first.")

# ===========================================================================
# 6. VALIDATION
# ===========================================================================
with tabs[6]:
    st.title("Validation & Evidence")
    st.caption("Failures and skips are reported, not suppressed. A SKIP is not a PASS.")
    st.info("This tab exists because the predecessor project's most credible "
            "artefact was a validation report that showed **two failing checks with "
            "their root-cause analysis**. An applicant who shows a failing test is "
            "more believable than one who shows only green ticks.", icon="🧪")

    if st.button("Run the validation suite", type="primary", key="run_the_validation_suite"):
        st.session_state["validation"] = api_get("/v1/validation/run")

    rep = st.session_state.get("validation")
    if rep:
        t = rep["tally"]
        v = st.columns(4)
        v[0].metric("Pass", t.get("PASS", 0))
        v[1].metric("Warn", t.get("WARN", 0))
        v[2].metric("Fail", t.get("FAIL", 0))
        v[3].metric("Skip", t.get("SKIP", 0))

        icon = {"PASS": "✅", "WARN": "⚠️", "FAIL": "❌", "SKIP": "⏭️"}
        vdf = pd.DataFrame([{
            "": icon.get(c["status"], ""),
            "Suite": c["suite"], "Check": c["metric"],
            "Result": c["value"], "Tolerance": c["tolerance"], "Status": c["status"],
        } for c in rep["checks"]])
        st.dataframe(vdf, use_container_width=True, hide_index=True, height=560)

        with st.expander("What each check does, and does not, demonstrate"):
            for c in rep["checks"]:
                if c.get("notes"):
                    st.markdown(f"**{c['metric']}**, {c['notes']}")

        md = api_get("/v1/validation/markdown", silent=True)
        if md:
            st.download_button("Download the report (.md)", md["markdown"],
                               file_name=f"validation_report_{datetime.now():%Y%m%d}.md", key="download_the_report_md")
    else:
        st.info("Run the suite to generate a report you can submit as evidence.")

    # ---------------------------------------------------------------------
    # Predict, then check. The part judges asked for and the part a physics
    # argument cannot supply on its own.
    #
    # Everything above this line verifies that the system is internally
    # consistent, the graph is national, the boundary is real, the engine
    # behaves the way its tests say. None of it establishes that a PREDICTION
    # was right, because that can only be settled by waiting and looking.
    #
    # So the system writes its own forecasts down and scores them later. Three
    # defaults below are deliberate, and each one is a way the number could
    # otherwise be made to look better than it is:
    #
    #   * hardware-only, scoring against a simulated reading measures the
    #     simulator's agreement with the model, which is evidence about nothing.
    #   * excursion regime, a powered fridge sits at its setpoint, so "still
    #     about 5 °C in thirty minutes" is right essentially always and would
    #     dominate the average.
    #   * coverage reported beside error, a point estimate without a
    #     calibrated interval is not something an operator can act on.
    # ---------------------------------------------------------------------
    st.divider()
    st.subheader("Predict, then check, the system's own accuracy")
    st.caption("Every few readings, each appliance's twin writes down what that "
               "appliance will be at +30 minutes and +2 hours, with the "
               "uncertainty band it gave. When the appliance has lived through "
               "that horizon, the real reading nearest the target time is "
               "matched to the prediction and the error recorded. These are "
               "measurements of this instance's predictions, not a claim about "
               "the method in general.")

    fc1, fc2, fc3 = st.columns([2, 1, 1])
    assets_payload = api_get("/v1/assets", silent=True) or {}
    asset_ids = ["All appliances"] + [a["asset_id"]
                                      for a in assets_payload.get("assets", [])]
    which = fc1.selectbox("Appliance", asset_ids, key="fc_asset")
    regime = fc2.selectbox(
        "Regime", ["excursion", "all", "steady"], key="fc_regime",
        help="`excursion` keeps only forecasts where the model committed to a "
             "temperature materially different from the starting one. That is "
             "the honest headline. `steady` is a working fridge staying put, "
             "correct almost by default.")
    hardware_only = fc3.toggle(
        "Real probes only", value=True, key="fc_hardware",
        help="Off, this pools in forecasts scored against simulated readings. "
             "Those measure the simulator, not the appliance.")

    forecasts = api_get("/v1/validation/forecasts", silent=True,
                        asset_id=None if which == "All appliances" else which,
                        regime=regime, hardware_only=hardware_only)

    if not forecasts:
        st.info("The forecast record is not available, the backend did not "
                "answer. It is created automatically once telemetry is "
                "flowing; nothing needs to be run by hand.")
    else:
        metrics = forecasts.get("metrics") or {}
        n = metrics.get("n") or 0

        # Whether these figures are safe to quote at all, stated ABOVE them.
        # A reading dated in the future is matched to forecasts it has nothing
        # to do with, so every number below is computed from evidence that did
        # not happen at the time it claims. That belongs at the top of the
        # panel, not in a log.
        integrity = forecasts.get("data_integrity") or {}
        future = integrity.get("future_dated_readings") or {}
        if future.get("count"):
            st.error(
                "**These figures are not trustworthy: %s reading(s) in this "
                "database are dated in the future**, the furthest at %s, and "
                "%s forecast score(s) were computed against one.\n\n"
                "A prediction is scored against the reading nearest its target "
                "time. A reading stamped at a moment it did not happen "
                "satisfies that match, so the error recorded is the difference "
                "between a prediction and a temperature the appliance never had "
                "then.\n\nThis is a clock problem, not a model problem. It "
                "comes from a device with a wrong time, or from the compressed "
                "demonstration feed left running until its simulated clock "
                "outran real time. Clear it with:"
                % (format(future["count"], ","), (future.get("furthest") or "")[:19],
                   format(integrity.get("scores_from_future_readings", 0), ",")),
                icon="🕳️")
            st.code("uv run coldproof-build --purge-future-readings",
                    language="powershell")

        expired = forecasts.get("expired") or {}
        g = st.columns(4)
        g[0].metric("Forecasts scored", n,
                    delta=("%d awaiting their horizon" % forecasts["pending"]
                           if forecasts.get("pending") else None),
                    delta_color="off",
                    help="Predictions matched to a real reading near their "
                         "target time. The delta counts those whose horizon "
                         "has not arrived yet, and is separate from any that "
                         "expired unmatched.")
        g[1].metric("Mean absolute error",
                    "%.2f °C" % metrics["mae_c"] if metrics.get("mae_c")
                    is not None else "n/a",
                    help="How far the point prediction lands from reality, on "
                         "average, in degrees.")
        g[2].metric("Bias",
                    "%+.2f °C" % metrics["bias_c"] if metrics.get("bias_c")
                    is not None else "n/a",
                    delta="warm" if (metrics.get("bias_c") or 0) > 0.2
                    else ("cold" if (metrics.get("bias_c") or 0) < -0.2
                          else "balanced"),
                    delta_color="inverse" if abs(metrics.get("bias_c") or 0) > 0.2
                    else "off",
                    help="Whether predictions run systematically warm or cold. "
                         "A biased predictor is more dangerous than a noisy "
                         "one: the errors do not cancel, and the direction "
                         "tells you which way you will be wrong.")
        coverage = metrics.get("interval_coverage")
        g[3].metric("95% interval coverage",
                    "%.1f%%" % (coverage * 100) if coverage is not None else "n/a",
                    delta=None if coverage is None else "target ≈ 95%",
                    delta_color="off",
                    help="The share of outcomes that landed inside the stated "
                         "95%% band. This validates the UNCERTAINTY rather "
                         "than the estimate. Well below 95%% means the bands "
                         "are dishonest; 100%% means they are too wide to act "
                         "on.")

        if metrics.get("note"):
            if n == 0:
                st.info(metrics["note"], icon="🕓")
            elif n < 30:
                st.warning(metrics["note"], icon="🧪")
            else:
                st.success(metrics["note"], icon="📏")

        by_regime = forecasts.get("by_regime") or {}
        if by_regime.get("excursion") and by_regime.get("steady"):
            comparison = pd.DataFrame([{
                "Regime": name,
                "What it is": ("the model committing to a change"
                               if name == "excursion"
                               else "a working fridge staying put"),
                "Scored": payload.get("n") or 0,
                "MAE (°C)": payload.get("mae_c"),
                "Bias (°C)": payload.get("bias_c"),
                "Coverage": (None if payload.get("interval_coverage") is None
                             else "%.1f%%" % (payload["interval_coverage"] * 100)),
            } for name, payload in by_regime.items()])
            st.dataframe(comparison, use_container_width=True, hide_index=True)
            st.caption("Shown side by side on purpose. If the two columns are "
                       "far apart, quoting the pooled figure would be "
                       "measuring how often fridges work rather than how well "
                       "warming is predicted.")

        # Predictions that can never be scored. A coverage figure, not an error
        # figure, and the one a system is tempted to leave out: scoring only
        # the occasions when everything was working flatters the accuracy
        # exactly when the estate was least healthy.
        if (expired or {}).get("count"):
            with st.expander("%d prediction(s) expired unscored"
                             % expired["count"]):
                st.caption(expired.get("note", ""))
                by_asset = expired.get("by_asset") or []
                if by_asset:
                    st.dataframe(pd.DataFrame([{
                        "Appliance": r["asset_id"],
                        "Horizon (h)": r["horizon_hours"],
                        "Expired": r["n"],
                        "Oldest target": (r.get("oldest") or "")[:19].replace("T", " "),
                        "Newest target": (r.get("newest") or "")[:19].replace("T", " "),
                    } for r in by_asset]), use_container_width=True,
                        hide_index=True)
                st.caption(
                    "An appliance appearing here repeatedly was not reporting "
                    "when its predictions came due. That is worth chasing as a "
                    "probe or connectivity fault, separately from anything the "
                    "model is doing.")

        by_horizon = forecasts.get("by_horizon") or {}
        rows = [{"Horizon (h)": float(h), "Scored": p.get("n") or 0,
                 "MAE (°C)": p.get("mae_c"), "Bias (°C)": p.get("bias_c"),
                 "Coverage": (None if p.get("interval_coverage") is None
                              else "%.1f%%" % (p["interval_coverage"] * 100))}
                for h, p in sorted(by_horizon.items(), key=lambda kv: float(kv[0]))]
        if rows:
            st.dataframe(pd.DataFrame(rows), use_container_width=True,
                         hide_index=True)
            st.caption("A thirty-minute claim and a two-hour claim are not "
                       "equally hard, so they are not averaged together.")

        recent = forecasts.get("recent") or []
        if recent:
            frame = pd.DataFrame([{
                "Appliance": r["asset_id"],
                "Made at": r["made_at"][:19].replace("T", " "),
                "Horizon (h)": r["horizon_hours"],
                "Predicted (°C)": r["predicted_c"],
                "Band (°C)": (None if r["lower_c"] is None
                              else "%.1f – %.1f" % (r["lower_c"], r["upper_c"])),
                "Observed (°C)": r["observed_c"],
                "Error (°C)": (None if r["error_c"] is None
                               else round(r["error_c"], 2)),
                "In band": (", " if r["inside_interval"] is None
                            else ("yes" if r["inside_interval"] else "no")),
                "Observed by": r["observed_origin"],
                "Calibrated twin": bool(r["field_calibrated"]),
            } for r in recent])
            with st.expander("Every scored forecast (%d)" % len(recent)):
                st.dataframe(frame, use_container_width=True, hide_index=True,
                             height=420)
                st.download_button(
                    "Download the forecast record (.csv)",
                    frame.to_csv(index=False),
                    file_name="forecast_record_%s.csv" % datetime.now().strftime("%Y%m%d"),
                    key="download_forecast_record")

            scored_rows = [r for r in recent if r["observed_c"] is not None]
            if len(scored_rows) > 2:
                scatter = pd.DataFrame({
                    "Predicted (°C)": [r["predicted_c"] for r in scored_rows],
                    "Observed (°C)": [r["observed_c"] for r in scored_rows],
                }).sort_values("Predicted (°C)")
                st.scatter_chart(scatter, x="Predicted (°C)",
                                 y="Observed (°C)", height=300)
                st.caption("Predicted against observed. A model with no bias "
                           "scatters evenly about the diagonal; a cloud that "
                           "sits consistently to one side of it is a "
                           "systematic error, which is the failure worth "
                           "finding.")
        elif n == 0:
            st.markdown(
                "**Nothing has been scored yet, and that is the honest state.** "
                "To produce this evidence, run a feed long enough for a "
                "forecast horizon to elapse, thirty minutes of readings is "
                "enough for the short horizon:\n")
            st.code("python -m app.local_probe_feed --asset JOZ-FRIDGE-03 "
                    "--scenario outage --cycles 2", language="powershell")
            st.caption("Readings from `local_probe_feed` are tagged "
                       "`local_sim`, so they will appear only with **Real "
                       "probes only** switched off. For evidence that counts, "
                       "the feed has to be a physical probe.")

    st.info(
        "**What this does and does not prove.** It measures whether this "
        "system's predictions matched what its appliances actually did, over "
        "the forecasts it has made so far. It does not establish clinical "
        "outcomes, it is not a controlled study, and a figure computed over a "
        "handful of forecasts from one appliance is indicative rather than "
        "conclusive, which is why the count is shown next to every number.",
        icon="⚖️")

