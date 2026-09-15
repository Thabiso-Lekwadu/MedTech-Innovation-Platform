"""ColdProof SA — operations dashboard.

Successor to EcoTransit's 5-tab Streamlit app (Tracker / Reporting Desk /
Prediction / AI Report / Weather), remapped to the vaccine domain and with a sixth
tab the original lacked.

  1. Cold Chain Monitor   was Customer Route Tracker
  2. Interruption Risk    NEW — the storage leg, where vaccines actually live
  3. Dispatch & Routing   was Journey Prediction (keeps the departure-slot matrix)
  4. Weather & Ambient    was Route Weather Analytics
  5. AI Advisory          was AI Business Report
  6. Validation           NEW — the evidence tab, failures included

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
SLOW_PATHS = {"/v1/ai/advisory": 600.0}


def _timeout_for(path: str) -> float:
    for prefix, seconds in SLOW_PATHS.items():
        if path.startswith(prefix):
            return seconds
    return TIMEOUT


def _explain_request_failure(path: str, exc: Exception) -> str:
    """Say which failure this is. They have different fixes.

    A read timeout means the backend ANSWERED the connection and is still
    working — calling that "unreachable" sends you to check whether the server
    is running, which it demonstrably is.
    """
    if isinstance(exc, requests.exceptions.ReadTimeout):
        return (f"The backend accepted the request to `{path}` but did not "
                f"answer within {_timeout_for(path):.0f}s. It is running — it is "
                f"still working. The first AI briefing loads a 1.5B model and "
                f"generates on CPU, which can take minutes; watch the uvicorn "
                f"log for `[AI] Local model ready`, then try again (the model "
                f"stays loaded, so later calls are fast).")
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return (f"Could not open a connection to {BACKEND} — nothing accepted "
                f"it. Is uvicorn running, and on that host and port?")
    if isinstance(exc, requests.exceptions.ConnectionError):
        return (f"Backend unreachable at {BACKEND} — connection refused. Start "
                f"it with `uv run uvicorn app.backend:app --port 8000`.")
    return f"Request to `{path}` failed — {exc}"


def api_get(path: str, silent: bool = False, **params):
    try:
        r = requests.get(f"{BACKEND}{path}", params=params,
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


def api_post(path: str, body: dict | None = None, silent: bool = False, **params):
    try:
        r = requests.post(f"{BACKEND}{path}", json=body or {}, params=params,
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


def disposition_tag(status: str) -> str:
    colour = {"usable": PALETTE["ok"], "review": PALETTE["warn"],
              "discard": PALETTE["bad"]}.get(status, PALETTE["muted"])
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
        # is in a degraded run's metrics — and None * 100 raises. The default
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
            st.caption("No twin has field evidence yet — every calibration so far "
                       "came from simulated telemetry and is labelled as such.")
    else:
        st.caption("**Digital twins:** none yet — `kedro run --pipeline digital_twin`")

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
    "⚡ Interruption Risk",
    "🧬 Digital Twins",
    "🚚 Dispatch & Routing",
    "🌤️ Weather & Ambient",
    "🤖 AI Advisory",
    "🧪 Validation",
])

# ===========================================================================
# 1. COLD CHAIN MONITOR
# ===========================================================================
# ---------------------------------------------------------------------------
# The live monitor, as a FRAGMENT.
#
# Streamlit re-runs the whole script on interaction, so the obvious way to show
# new readings — `st.rerun()` on a timer — repaints every tab and the page
# visibly blinks. A fragment re-runs ONLY its own subtree: the surrounding page,
# the tab strip, the sidebar and the other six tabs are untouched, so new
# readings appear in place with no flash, no scroll jump and no lost widget
# state.
#
# Two further things keep it unnoticeable:
#   * `api_get_sticky` holds the last good payload, so a transient miss
#     re-renders the previous numbers instead of blanking the panel. A blank
#     frame between two good frames IS the flicker people notice.
#   * failures are silent inside the panel. An auto-refreshing widget that
#     raises a red banner every few seconds is worse than a slightly stale
#     number.
# ---------------------------------------------------------------------------
def _monitor_body():
    assets, stale = api_get_sticky("/v1/assets", "assets")

    # One quiet line, not a banner: enough to tell a live panel from a frozen
    # one, small enough that nobody watches it. Rendered first so the rest of
    # the panel keeps a stable position between refreshes — content that
    # changes height is read as flicker even when nothing flashes.
    age = sticky_age_seconds("assets")
    if _FRAGMENT is not None and LIVE_REFRESH_SECONDS > 0:
        if stale and age is not None:
            note = (f"⟳ live · last successful read {age:.0f}s ago "
                    f"(the backend did not answer the last poll — showing the "
                    f"previous values)")
        else:
            note = (f"⟳ live · updated {datetime.now().strftime('%H:%M:%S')} · "
                    f"refreshing every {LIVE_REFRESH_SECONDS:.0f}s")
    else:
        note = (f"Snapshot {datetime.now().strftime('%H:%M:%S')} — auto-refresh "
                f"is off (COLDPROOF_DASHBOARD_REFRESH=0).")
    st.caption(f"<span style='color:{PALETTE['muted']};font-size:.78rem'>{note}"
               f"</span>", unsafe_allow_html=True)

    if not assets or not assets["assets"]:
        st.info("No assets registered yet. Register one below, or start the probe feed:\n\n"
                "`python -m app.local_probe_feed --asset JOZ-FRIDGE-03 --scenario outage`")
    else:
        rows = assets["assets"]
        c = st.columns(4)
        c[0].metric("Appliances", len(rows))
        c[1].metric("In specification", sum(1 for r in rows if r["in_spec"]))
        c[2].metric("Needing review", sum(1 for r in rows if r["disposition"] == "review"))
        c[3].metric("For discard", sum(1 for r in rows if r["disposition"] == "discard"))

        st.divider()

        for r in rows:
            with st.container():
                head = st.columns([3, 1.4, 1.4, 1.4, 2.4])
                head[0].markdown(f"**{r['asset_id']}** · `{r['product']}`  \n"
                                 f"<span style='color:{PALETTE['muted']};font-size:.82rem'>"
                                 f"{r['facility_id']} · {r['doses']} doses</span>",
                                 unsafe_allow_html=True)

                temp = r["last_temp_c"]
                lo, hi = r["target_range_c"]
                head[1].metric("Temperature",
                               f"{temp:.2f} °C" if temp is not None else "—",
                               delta=None if temp is None else
                               ("in range" if lo <= temp <= hi else "OUT OF RANGE"),
                               delta_color="normal" if (temp is not None and lo <= temp <= hi)
                               else "inverse")

                exp = r["exposure"]
                mkt = exp.get("mkt_c")
                head[2].metric("MKT", f"{mkt:.2f} °C" if mkt is not None else "—",
                               help="Mean Kinetic Temperature — the single temperature "
                                    "that would do the same cumulative damage. Exceeds "
                                    "the arithmetic mean whenever there have been "
                                    "excursions.")

                used = exp.get("vvm_budget_used_fraction")
                head[3].metric("VVM budget",
                               f"{used * 100:.2f}%" if used is not None else "n/a",
                               help="Share of this product's WHO vaccine-vial-monitor "
                                    "heat budget consumed. 100% is the discard endpoint.")

                head[4].markdown(
                    disposition_tag(r["disposition"]) + "<br>"
                    + provenance_tag(r["data_feed_source"]), unsafe_allow_html=True)

                cal = r.get("calibration", {})
                k_used = r.get("k_per_hour_in_use", r["k_per_hour"])
                if cal.get("parameter_source") == "digital_twin":
                    k_note = (f"decay constant **k = {k_used:.3f}/h** "
                              f"±{cal['k_uncertainty_pct']:.0f}% "
                              f"*(twin, {cal['calibrations']} episode"
                              f"{'s' if cal['calibrations'] != 1 else ''}"
                              f"{'' if cal['field_calibrated'] else ', simulated'})*")
                else:
                    k_note = f"decay constant **k = {k_used:.3f}/h** *(assumed)*"
                detail = st.columns([1, 1, 1, 1])
                detail[0].caption(k_note)
                detail[1].caption(f"latent reserve **{r['latent_reserve_hours']:.1f} h**")
                detail[2].caption(f"min **{exp.get('min_temp_c', '—')}** °C · "
                                  f"max **{exp.get('max_temp_c', '—')}** °C")
                detail[3].caption(f"**{exp.get('total_hours', 0):.1f} h** recorded · "
                                  f"{r['reading_count']} readings")

                sa = r.get("sensor_assessment") or {}
                spec = sa.get("sensor") or {}
                if sa.get("freeze_detection") == "blind":
                    st.error(
                        f"**{spec.get('name', 'This probe')} cannot detect "
                        f"freezing.** Its range starts at "
                        f"{spec.get('range_c', [0, 50])[0]:.0f} °C, so a sub-zero "
                        f"excursion would not appear in this record at all. "
                        f"\"No freeze event\" from this instrument means \"no "
                        f"freeze event **measurable**\", and for an adjuvanted "
                        f"product those are not the same claim — which is why "
                        f"this asset reads REVIEW rather than USABLE. "
                        f"Fit a TMP117 (±0.1 °C, −55 to +150 °C) or an SHT4x.",
                        icon="🌡️")
                elif sa.get("freeze_detection") == "simulated":
                    st.info(f"Simulated feed ({spec.get('name', 'no instrument')}) "
                            f"— demonstrates the pipeline, proves nothing about a "
                            f"physical appliance.", icon="🧪")
                elif spec and not spec.get("meets_pqs_accuracy", True):
                    st.warning(f"**{spec.get('name')}** accuracy "
                               f"±{spec.get('accuracy_c')} °C against a 6 °C window. "
                               f"WHO PQS E006 asks for ±0.5 °C.")
                elif spec.get("can_detect_freezing") and not spec.get("calibration_verified_here"):
                    st.caption(f"Probe: **{spec.get('name')}** "
                               f"(±{spec.get('accuracy_c')} °C, "
                               f"{spec.get('range_c', [0, 0])[0]:.0f} to "
                               f"{spec.get('range_c', [0, 0])[1]:.0f} °C) — covers both "
                               f"sides of the window. Not yet verified against a "
                               f"reference in this installation.")

                if exp.get("freeze_event"):
                    st.error(f"**Freeze excursion recorded** — "
                             f"{exp.get('minutes_below_freeze_point', 0):.0f} minutes below "
                             f"the freeze point. For an adjuvanted product this is "
                             f"irreversible, and a vaccine vial monitor would show nothing.")

                hist = api_get(f"/v1/assets/{r['asset_id']}/history", silent=True, limit=400)
                if hist and len(hist["readings"]) > 1:
                    df = pd.DataFrame(hist["readings"])
                    df["ts"] = pd.to_datetime(df["ts"])
                    chart = df.set_index("ts")[["temp_c"]].rename(
                        columns={"temp_c": "Cargo temperature (°C)"})
                    st.line_chart(chart, height=170)
                st.divider()

    with st.expander("Register an appliance"):
        f1, f2, f3 = st.columns(3)
        a_id = f1.text_input("Asset ID", "NEW-FRIDGE-01", key="asset_id")
        fac = f2.text_input("Facility ID", "CLIN-KZN-01", key="facility_id")
        prods = api_get("/v1/products", silent=True) or {}
        prod = f3.selectbox("Product", list(prods) or ["hexavalent_dtp_hepb_hib_ipv"], key="product_2")
        g1, g2, g3, g4 = st.columns(4)
        k = g1.number_input("Decay constant k (/h)", 0.05, 5.0, 0.8, 0.05,
                            help="Fit this from a real holdover test rather than guessing.", key="decay_constant_k_h")
        reserve = g2.number_input("Latent reserve (h)", 0.0, 40.0, 0.0, 0.5,
                                  help="Ice-lined refrigerators hold on phase change. "
                                       "A domestic fridge is 0.", key="latent_reserve_h")
        setp = g3.number_input("Setpoint (°C)", 0.0, 12.0, 5.0, 0.5, key="setpoint_c")
        doses = g4.number_input("Doses", 0, 100000, 0, 50, key="doses_2")
        if st.button("Register", type="primary", key="register"):
            out = api_post("/v1/assets", {
                "asset_id": a_id, "facility_id": fac, "product": prod,
                "k_per_hour": k, "latent_reserve_hours": reserve,
                "setpoint_c": setp, "doses": int(doses)})
            if out:
                st.success(f"Registered {out['asset_id']}")
                st.rerun()

    with st.expander("Teach a twin from a holdover test"):
        st.caption("Unplug the appliance with a logger inside and paste the warming "
                   "curve here. The curve is folded into that appliance's twin as "
                   "**evidence**, not installed as the truth — one curve is a noisy "
                   "look at a quantity that also drifts, so it moves the estimate in "
                   "proportion to how well the twin already knew the appliance.")
        fc1, fc2, fc3 = st.columns(3)
        fit_asset = fc1.text_input("Asset ID", "JOZ-FRIDGE-02", key="fit_asset")
        interval = fc2.number_input("Sample interval (hours)", 0.001, 2.0, 1 / 12, 0.001,
                                    format="%.4f", key="sample_interval_hours")
        amb = fc3.number_input("Room ambient during the test (°C)", 5.0, 50.0, 28.0, 0.5, key="room_ambient_during_the_test")
        src = st.selectbox(
            "Where did this curve come from?",
            ["field", "hardware", "holdover_test", "local_sim"],
            help="Only real sources count as field evidence. A twin fed nothing but "
                 "simulated curves stays marked `synthetic_only` permanently.", key="where_did_this_curve_come_fr")
        raw = st.text_area("Temperatures, comma or newline separated",
                           "4.0, 6.2, 8.1, 9.8, 11.3, 12.6, 13.8, 14.8, 15.7, 16.5, 17.2, 17.8", key="temperatures_comma_or_newlin")
        if st.button("Fold into the twin", key="fold_into_the_twin"):
            try:
                temps = [float(x) for x in raw.replace("\n", ",").split(",") if x.strip()]
            except ValueError:
                st.error("Could not parse those numbers.")
                temps = []
            if len(temps) >= 4:
                out = api_post("/v1/assets/fit", {
                    "asset_id": fit_asset, "temps_c": temps,
                    "interval_hours": interval, "ambient_c": amb, "source": src})
                if out:
                    m1, m2, m3, m4 = st.columns(4)
                    m1.metric("Measured this curve",
                              f"{out['measured_k_per_hour']:.3f} /h")
                    m2.metric("Twin's estimate", f"{out['k_per_hour']:.3f} /h",
                              delta=f"{out['k_per_hour'] - out['previous_k_per_hour']:+.3f}")
                    m3.metric("Uncertainty", f"±{out['k_uncertainty_pct']:.1f}%")
                    m4.metric("R²", f"{out['r_squared']:.4f}")
                    st.caption(out["confidence_note"])
                    st.info(out["interpretation"])


if _FRAGMENT is not None and LIVE_REFRESH_SECONDS > 0:
    _monitor_panel = _FRAGMENT(run_every=LIVE_REFRESH_SECONDS)(_monitor_body)
else:
    # No fragment support in this Streamlit, or auto-refresh disabled by
    # COLDPROOF_DASHBOARD_REFRESH=0. Render once, exactly as before.
    _monitor_panel = _monitor_body


with tabs[0]:
    st.title("Cold Chain Monitor")
    st.caption("Appliance and consignment state. Every reading carries its "
               "provenance — a simulated feed can never be mistaken for hardware.")
    _monitor_panel()

# ===========================================================================
# 2. INTERRUPTION RISK
# ===========================================================================
with tabs[1]:
    st.title("Interruption Risk")
    st.caption("Will this appliance breach before the power comes back — and how "
               "many minutes does the person standing in front of it have? "
               "This is the question no threshold alarm can answer, because the "
               "answer is a property of the asset, not of the reading.")

    st.info("**On load shedding:** South Africa passed 300 consecutive days without "
            "load shedding on 12 March 2026. The engine takes an interruption "
            "*window* and is indifferent to its cause — scheduled load reduction "
            "(05:00–09:00, 17:00–22:00), municipal maintenance, a distribution "
            "fault, or a failed compressor all produce the same physics.",
            icon="ℹ️")

    c1, c2, c3, c4 = st.columns(4)
    hours = c1.number_input("Expected duration (hours)", 0.25, 48.0, 2.0, 0.25, key="expected_duration_hours")
    source = c2.selectbox("Cause", ["load_reduction", "municipal_planned",
                                    "distribution_fault", "equipment_failure"], key="cause")
    ambient_override = c3.number_input("Ambient (°C, 0 = live)", 0.0, 50.0, 0.0, 0.5, key="ambient_c_0_live")
    trials = c4.select_slider("Monte-Carlo trials", [500, 1500, 3000, 8000], 1500, key="monte_carlo_trials")

    scheduled = source in ("load_reduction", "municipal_planned")
    if st.button("Run simulation", type="primary", key="run_simulation"):
        st.session_state["sim"] = api_post("/v1/storage/simulate", {
            "expected_hours": hours, "source": source, "scheduled": scheduled,
            "ambient_c": ambient_override or None, "trials": trials})

    sim = st.session_state.get("sim")
    if sim:
        st.subheader("Triage — the order to act in")
        st.caption("A district pharmacist with one cooler box and four hours does "
                   "not need forty readings. They need an order.")

        action_style = {
            "evacuate_stock_now": ("🛑", PALETTE["bad"], "Evacuate stock now"),
            "stage_backup_cooling": ("⚠️", PALETTE["warn"], "Stage backup cooling"),
            "prepare_contingency": ("◐", PALETTE["warn"], "Prepare contingency"),
            "monitor": ("✔", PALETTE["ok"], "Monitor"),
            "no_action": ("✔", PALETTE["ok"], "No action"),
        }
        for row in sim["triage"]:
            icon, colour, label = action_style.get(row["recommended_action"],
                                                   ("•", PALETTE["muted"],
                                                    row["recommended_action"]))
            mins = row.get("minutes_available")
            window = row.get("window_minutes")
            prob = row.get("prob_breach") or 0.0

            # `minutes_available` is None when the appliance never crosses the
            # threshold in the modelled window — the BEST outcome, which is why
            # `triage_assets` maps it to monitor/no_action. Formatting it with
            # `{:.0f}` raised "unsupported format string passed to
            # NoneType.__format__" and took down the whole tab on exactly the
            # good case: an ice-lined fridge that holds is what success looks
            # like, and the panel refused to render it.
            if mins is None:
                margin_text = (
                    f"holds through the {window:.0f}-minute window — no breach "
                    f"predicted" if window is not None
                    else "no breach predicted within the window")
            elif window is not None:
                margin_text = (f"{mins:.0f} minutes of margin against a "
                               f"{window:.0f}-minute window")
            else:
                margin_text = f"{mins:.0f} minutes of margin"

            st.markdown(
                f"<div class='cp-card' style='border-left:4px solid {colour}'>"
                f"<b>{row['rank']}. {row['asset_id']}</b> &nbsp; "
                f"<span style='color:{colour};font-weight:600'>{icon} {label}</span><br>"
                f"<span style='color:{PALETTE['muted']};font-size:.85rem'>"
                f"{margin_text} · "
                f"P(breach) {prob * 100:.0f}%</span></div>",
                unsafe_allow_html=True)

        st.subheader("Detail")
        detail = pd.DataFrame([{
            "Asset": r["asset_id"],
            "k (/h)": r["k_per_hour"],
            "P(breach)": f"{r['prob_breach'] * 100:.1f}%",
            "P(freeze)": f"{r['prob_freeze'] * 100:.1f}%",
            "Safe margin (min)": r["safe_margin_minutes"],
            "Worst case (min)": r["p05_minutes_to_breach"],
            "Peak temp p95 (°C)": r["p95_peak_temp_c"],
            "VVM budget consumed": f"{r['mean_vvm_budget_consumed'] * 100:.3f}%",
        } for r in sim["results"]])
        st.dataframe(detail, use_container_width=True, hide_index=True)

        chart_df = pd.DataFrame({
            "Asset": [r["asset_id"] for r in sim["results"]],
            "Minutes of margin": [r["safe_margin_minutes"] or 0 for r in sim["results"]],
        }).set_index("Asset")
        st.bar_chart(chart_df, height=240)
        st.caption("Same room, same interruption, different answers. The difference "
                   "is the appliance's own thermal decay constant, fitted from its "
                   "own history.")

        founded = [r.get("calibration", {}) for r in sim["results"]]
        guessed = [c for c in founded if not c.get("field_calibrated")]
        if guessed:
            st.warning(
                f"**{len(guessed)} of {len(founded)} of these results rest on "
                f"UNCALIBRATED parameters.** Those margins are order-of-magnitude "
                f"guides, not measurements of the appliance in front of you. Feed "
                f"the twin real telemetry and they become measurements — see the "
                f"Digital Twins tab.", icon="⚠️")

# ===========================================================================
# 3. DIGITAL TWINS
# ===========================================================================
with tabs[2]:
    st.title("Digital Twins")
    st.caption("Each appliance carries a persistent model of itself that improves "
               "the longer it is installed. It recalibrates from ordinary "
               "operation — no holdover test, no scheduled downtime — and it "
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

            with st.expander(f"{r['asset_id']} — calibration history and forecast"):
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
                                   "plausibly change — which is what separates real "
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
                            "episodes — power cuts, long door-opens, defrost cycles — "
                            "and folds each one in. The source of the readings decides "
                            "whether the result counts as field evidence.")
            st.divider()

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

    options = {f"{f['name']}  ·  {f['facility_id']}": f["facility_id"]
               for f in facs["facilities"]}
    depots = {k: v for k, v in options.items() if v.startswith(("DEP-", "HOSP-"))} or options

    r1, r2, r3 = st.columns([2, 2, 1])
    o_label = r1.selectbox("Origin (depot)", list(depots), key="origin_depot")
    d_label = r2.selectbox("Destination (drop point)", list(options),
                           index=min(len(options) - 1, 24), key="destination_drop_point")
    prods = api_get("/v1/products", silent=True) or {}
    product = r3.selectbox("Product", list(prods) or ["hexavalent_dtp_hepb_hib_ipv"], key="product")
    origin_id, dest_id = depots[o_label], options[d_label]

    st.subheader("Trip evaluation")
    t1, t2, t3 = st.columns(3)
    idle = t1.number_input("Expected stop time (hours)", 0.0, 12.0, 0.5, 0.25, key="expected_stop_time_hours")
    cooling = t2.selectbox("Cargo", ["Active refrigerated van", "Passive cooler box"], key="cargo") \
        == "Active refrigerated van"
    doses = t3.number_input("Doses", 0, 100000, 600, 50, key="doses")

    if st.button("Evaluate this trip", type="primary", key="evaluate_this_trip"):
        st.session_state["trip"] = api_post("/v1/trip/evaluate", {
            "origin_id": origin_id, "destination_id": dest_id, "product": product,
            "idle_hours": idle, "active_cooling": cooling, "doses": int(doses)})

    trip = st.session_state.get("trip")
    if trip:
        leg = trip["leg"]
        if leg["estimated"]:
            st.warning(f"**Straight-line estimate, not a road route.** {leg['note']}")
        m = st.columns(5)
        m[0].metric("Distance", f"{leg['distance_km']:,.0f} km")
        m[1].metric("Drive time", f"{leg['drive_hours']:.1f} h")
        m[2].metric("Arrival temp", f"{trip['arrival_temp_c']:.2f} °C")
        m[3].metric("Peak temp", f"{trip['peak_temp_c']:.2f} °C")
        m[4].markdown("**Disposition**<br>" + disposition_tag(trip["disposition"]),
                      unsafe_allow_html=True)
        st.caption(trip["detail"])
        if leg.get("surface_profile"):
            st.caption("**Road classes on this route (km):** " + " · ".join(
                f"{k} {v:,.0f}" for k, v in list(leg["surface_profile"].items())[:6]))

        geom = trip.get("geometry")
        if geom and geom.get("coordinates"):
            window = (prods.get(product) or {}) if isinstance(prods, dict) else {}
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
                "route** — the same integration that produced the disposition "
                "above, so the picture and the verdict cannot disagree. Press "
                "**Run the trip** to move the vehicle along it."
                + (f" Drawn from {geom['source_nodes']:,} road-graph nodes."
                   if geom.get("source_nodes") else "")
            )
            if trip.get("trace"):
                tdf = pd.DataFrame(trip["trace"])
                tdf["Hours elapsed"] = tdf["hours"]
                st.line_chart(tdf.set_index("Hours elapsed")[["temp_c"]].rename(
                    columns={"temp_c": "Cargo temperature (°C)"}), height=200)

    st.divider()
    st.subheader("Departure-window recommendation")
    st.caption("The transport decision that actually pays. Our own validation shows "
               "spoilage-weighted *route* selection beats time-optimal routing by "
               "only 0.4% on long-haul South African pairs — the roads are good "
               "enough that the safest road is usually the fastest. Departure "
               "**timing** routinely moves peak cargo temperature by several degrees.")

    w1, w2 = st.columns(2)
    n_windows = w1.slider("Windows to score", 4, 16, 8, key="windows_to_score")
    w_hours = w2.slider("Window spacing (hours)", 1.0, 6.0, 3.0, 0.5, key="window_spacing_hours")

    if st.button("Rank departure windows", key="rank_departure_windows"):
        st.session_state["windows"] = api_post("/v1/trip/departure-windows", {
            "origin_id": origin_id, "destination_id": dest_id, "product": product,
            "windows": n_windows, "window_hours": w_hours, "idle_hours": idle})

    win = st.session_state.get("windows")
    if win:
        rec = win.get("recommended")
        if rec:
            st.success(f"**Dispatch at {rec['departure_local_hour']:02d}:00** — "
                       f"mean ambient {rec['mean_ambient_c']:.1f} °C, peak cargo "
                       f"{rec['peak_cargo_temp_c']:.2f} °C.")
        wdf = pd.DataFrame([{
            "Rank": r["rank"],
            "Depart": f"{r['departure_local_hour']:02d}:00",
            "Mean ambient (°C)": r["mean_ambient_c"],
            "Peak cargo (°C)": r["peak_cargo_temp_c"],
            "Arrival (°C)": r["arrival_temp_c"],
            "VVM budget used": f"{r['vvm_budget_used_pct']:.4f}%",
            "In spec": "✔" if r["in_spec_on_arrival"] else "✘",
        } for r in win["windows"]])
        st.dataframe(wdf, use_container_width=True, hide_index=True)
        st.bar_chart(wdf.set_index("Depart")[["Peak cargo (°C)"]], height=240)

        st.markdown("**Watch a departure**")
        st.caption("Same road, same van, same cargo — only the hour of departure "
                   "changes. This is the comparison the whole transport claim "
                   "rests on, so it is worth watching rather than reading.")
        labels = {f"{r['departure_local_hour']:02d}:00  ·  peak "
                  f"{r['peak_cargo_temp_c']:.2f} °C"
                  f"{'   ← recommended' if r.get('recommended') else ''}": r
                  for r in win["windows"]}
        chosen = st.selectbox("Departure slot", list(labels), key="window_preview")
        slot = labels[chosen]
        preview = api_post("/v1/trip/evaluate", {
            "origin_id": origin_id, "destination_id": dest_id, "product": product,
            "idle_hours": idle, "active_cooling": cooling, "doses": int(doses),
            "ambient_c": slot["mean_ambient_c"]}, silent=True)
        if preview and preview.get("geometry", {}).get("coordinates"):
            pw = (prods.get(product) or {}) if isinstance(prods, dict) else {}
            components.html(route_map_html(
                geometry=preview["geometry"],
                origin=preview["origin"], destination=preview["destination"],
                trace=preview.get("trace"),
                target_min_c=float(pw.get("target_min_c", 2.0)),
                target_max_c=float(pw.get("target_max_c", 8.0)),
                drive_hours=float(preview["leg"]["drive_hours"]),
                distance_km=float(preview["leg"]["distance_km"]),
                vehicle="🚚" if cooling else "🧊",
                title=f"Departing {slot['departure_local_hour']:02d}:00 · "
                      f"mean ambient {slot['mean_ambient_c']:.1f} °C",
            ), height=555)

    st.divider()
    with st.expander("Is spoilage-weighted routing actually worth it? (honest check)"):
        st.caption("This endpoint exists so the claim keeps being tested rather than "
                   "repeated. It reports the difference, whatever it is.")
        if st.button("Compare weightings", key="compare_weightings"):
            cmp = api_get("/v1/trip/compare-weightings",
                          origin_id=origin_id, destination_id=dest_id)
            if cmp:
                st.write(f"**{cmp['verdict']}**")
                st.json({k: cmp[k] for k in
                         ("same_path", "extra_minutes_for_spoilage_route")})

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
    st.subheader("Live vehicle — Traccar")
    st.caption("A dot on a map is not an answer. What a dispatcher needs is how "
               "far along the plan the van is, whether it is still on it, and "
               "whether the cargo is tracking the projection — the last being "
               "available hours before arrival rather than at the door.")

    fleet = api_get("/v1/fleet", silent=True)
    if not fleet or not fleet["vehicles"]:
        st.info(
            "**No vehicle has reported a position yet.** Two ways in, and they "
            "are alternatives rather than a primary and a fallback:\n\n"
            "**1. A phone, nothing else to host.** Install Traccar Client and set\n"
            "- Server URL: `" + BACKEND + "/v1/telematics/incoming`\n"
            "- Identifier: the asset id (or a device id mapped in "
            "`parameters.yml: telematics.devices`)\n\n"
            "**2. An existing Traccar server.** A province already tracking its "
            "fleet will not re-point its drivers' phones at a prototype:\n\n"
            "```\npython -m app.traccar_client --server https://traccar.example.org \\\n"
            "    --user dispatch@example.org --interval 20\n```")
    else:
        vehicles = {f"{v['asset_id']}  ·  {v['fix_count']} fixes": v["asset_id"]
                    for v in fleet["vehicles"]}
        pick_v = st.selectbox("Vehicle", list(vehicles), key="fleet_vehicle")
        progress = api_post("/v1/fleet/progress", {
            "asset_id": vehicles[pick_v], "origin_id": origin_id,
            "destination_id": dest_id, "product": product,
            "idle_hours": idle, "active_cooling": cooling}, silent=True)

        if progress and progress.get("available"):
            if progress.get("plan_warning"):
                st.warning(progress["plan_warning"])
            g = st.columns(5)
            g[0].metric("Along the route",
                        f"{progress['along_km']:,.0f} km",
                        delta=f"{progress['fraction'] * 100:.0f}% of "
                              f"{progress['route_length_km']:,.0f} km",
                        delta_color="off")
            g[1].metric("Remaining", f"{progress['remaining_km']:,.0f} km")
            g[2].metric("Speed (observed)",
                        f"{progress['observed_speed_kmh']:.0f} km/h"
                        if progress.get("observed_speed_kmh") else "—",
                        help="Derived from the track itself. A parked phone that "
                             "keeps pinging reports 0 km/h; the track does not.")
            g[3].metric("ETA",
                        f"{progress['eta_hours']:.1f} h"
                        if progress.get("eta_hours") is not None else "—")
            off = progress["off_route_km"]
            g[4].metric("Off route", f"{off:.2f} km",
                        delta="on plan" if progress["on_route"] else "DIVERTED",
                        delta_color="normal" if progress["on_route"] else "inverse")

            if progress.get("alert"):
                st.error(progress["alert"])
            if progress.get("temp_gap_c") is not None:
                gap = progress["temp_gap_c"]
                line = (f"Plan predicted **{progress['predicted_temp_c']:.2f} °C** "
                        f"at this point; the probe reports "
                        f"**{progress['observed_temp_c']:.2f} °C** "
                        f"({gap:+.2f} °C). {progress['cargo_note']}")
                (st.error if abs(gap) > 3 else st.warning if abs(gap) > 1.5
                 else st.success)(line)
            elif progress.get("cargo_note"):
                st.caption(progress["cargo_note"])

            pw = (prods.get(product) or {}) if isinstance(prods, dict) else {}
            components.html(route_map_html(
                geometry=progress["geometry"],
                origin=progress["plan"]["origin"],
                destination=progress["plan"]["destination"],
                trace=progress.get("trace"),
                target_min_c=float(pw.get("target_min_c", 2.0)),
                target_max_c=float(pw.get("target_max_c", 8.0)),
                drive_hours=float(progress["plan"]["drive_hours"]),
                distance_km=float(progress["plan"]["distance_km"]),
                vehicle="🚚" if cooling else "🧊",
                title=f"{vehicles[pick_v]} · live",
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
            st.caption("The vehicle is drawn where it actually is, not snapped "
                       "onto the plan. If it is off route a dashed tether shows "
                       "the gap — a marker quietly pulled onto the line would "
                       "report smooth progress while the van drove elsewhere.")
        elif progress:
            st.warning(progress.get("reason", "No progress available."))

# ===========================================================================
# 4. WEATHER & AMBIENT
# ===========================================================================
with tabs[4]:
    st.title("Weather & Ambient Risk")
    st.caption("Ambient drives everything downstream: how fast an appliance warms "
               "when it loses power, and how long a cooler box holds. Live from "
               "OpenWeatherMap when a key is configured, Open-Meteo otherwise.")

    facs_w = api_get("/v1/facilities", limit=3000)
    if facs_w:
        w_options = {f"{f['name']}  ·  {f['facility_id']}": f["facility_id"]
                     for f in facs_w["facilities"]}
        pick = st.selectbox("Facility", list(w_options), key="weather_facility")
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
                st.error(f"**{alert}** — {note}")
            elif alert == "Freeze Risk":
                st.error(f"**{alert}** — {note}")
            elif alert in ("Elevated Heat", "Heavy Rain / Access Risk"):
                st.warning(f"**{alert}** — {note}")
            else:
                st.success(f"**{alert}** — {note}")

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
        st.success(f"**Local model active** — `{ai.get('model')}`, running offline on "
                   f"CPU. No cloud call, no data leaves the machine.")
    else:
        st.info(f"**Deterministic mode.** {ai.get('error') or 'The local model is not loaded.'}\n\n"
                "Briefings are template-generated and fully usable. Install "
                "`transformers` and `torch` to enable the local model — the system "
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

        with st.expander("What each check does — and does not — demonstrate"):
            for c in rep["checks"]:
                if c.get("notes"):
                    st.markdown(f"**{c['metric']}** — {c['notes']}")

        md = api_get("/v1/validation/markdown", silent=True)
        if md:
            st.download_button("Download the report (.md)", md["markdown"],
                               file_name=f"validation_report_{datetime.now():%Y%m%d}.md", key="download_the_report_md")
    else:
        st.info("Run the suite to generate a report you can submit as evidence.")
