"""Offline probe simulator, vaccine-domain replacement for the fish demo feed.

EcoTransit's `local_probe_feed.py` drove a frozen-cargo story: -18 degC, a door
opening up to +10 degC, then recovery. This drives the two stories that matter for
a 2-8 degC biological, and it is honest about what it is: every reading is tagged
`probe_origin="local_sim"`, which the backend surfaces as "SIMULATED FALLBACK
FEED" and never as hardware.

Scenarios:

  hold        Steady 5 degC with compressor duty-cycle ripple. The boring baseline.
  outage      Power lost: the fridge warms on its own decay constant through the
              2-8 degC ceiling. This is what the storage risk engine predicts.
  freeze      An ice pack placed against the stock drives it below 0 degC. The
              failure a vaccine vial monitor cannot see, and the one that
              destroys adjuvanted product irreversibly.
  transport   A depot-to-clinic run: cool at load, warming through the day, a
              stop in the sun, then recovery on arrival.

A note on time, which is not a detail here. Each scenario compresses hours of
thermal physics into a couple of minutes of wall clock, so the reading it sends
is stamped with the **simulated measurement time**, not `now()`. Stamping wall
time would tell the backend that a fridge warmed 23 degC in two minutes: the
curve would fit beautifully and imply a decay constant around 80/h, which is not
a refrigerator. The digital twin refuses such an episode outright, so a feed
that lied about its clock would teach nothing and look broken while doing it.
`--speed` controls the compression and the timestamps follow it.

Run (backend already up):
    python -m app.local_probe_feed --asset JOZ-FRIDGE-03 --scenario outage
    python -m app.local_probe_feed --asset JOZ-ILR-01 --scenario freeze --interval 1
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time
from datetime import datetime, timezone

import requests

DEFAULT_BACKEND = "http://127.0.0.1:8000"
# Wall-clock seconds for one full scenario cycle.
CYCLE_SECONDS = 240.0

# How many SIMULATED hours each scenario's cycle represents. This is what makes
# the emitted timestamps physically consistent with the curve being emitted, and
# the phase fractions below are proportioned to it.
CYCLE_SIM_HOURS = {"hold": 4.0, "outage": 6.0, "freeze": 8.0, "transport": 6.0}


def hold(elapsed: float) -> tuple[float, float]:
    """Steady in-spec storage, with the ripple a real duty cycle produces."""
    temp = 5.0 + 0.9 * math.sin(elapsed / 25.0)
    return temp, 48.0 + 4.0 * math.sin(elapsed / 37.0)


def outage(elapsed: float, k_per_hour: float = 1.2, ambient: float = 28.0) -> tuple[float, float]:
    """Power lost, Newton warming, then recovery when it comes back.

    The phase boundaries are proportioned to a 6-hour simulated cycle, 0.5 h
    powered, 3 h unpowered, 2 h recovering, 0.5 h settled, so the shape of the
    curve and the timestamps carrying it describe the same event. Get that wrong
    and the warming episode this scenario exists to demonstrate is the one the
    twin throws away.
    """
    phase = (elapsed % CYCLE_SECONDS) / CYCLE_SECONDS
    if phase < 1 / 12:                                # 0.5 h, still powered
        temp = 5.0 + 0.6 * math.sin(elapsed / 20.0)
    elif phase < 7 / 12:                              # 3 h unpowered, warming
        hours = (phase - 1 / 12) * 6.0            # 0.5 of the cycle -> 3 hours
        temp = ambient + (5.0 - ambient) * math.exp(-k_per_hour * hours)
    elif phase < 11 / 12:                             # 2 h, power back
        hours = (phase - 7 / 12) * 6.0
        peak = ambient + (5.0 - ambient) * math.exp(-k_per_hour * 3.0)
        temp = 5.0 + (peak - 5.0) * math.exp(-1.6 * hours)
    else:                                             # 0.5 h settled
        temp = 5.0 + 0.4 * math.sin(elapsed / 20.0)
    return temp, 55.0 + 6.0 * math.sin(elapsed / 29.0)


def freeze(elapsed: float) -> tuple[float, float]:
    """A conditioned ice pack placed against the stock. Slow, quiet, fatal."""
    phase = (elapsed % CYCLE_SECONDS) / CYCLE_SECONDS
    if phase < 0.20:
        temp = 4.6 + 0.5 * math.sin(elapsed / 18.0)
    elif phase < 0.55:                                # drifting below zero
        f = (phase - 0.20) / 0.35
        temp = 4.6 + (-3.2 - 4.6) * (f ** 0.8)
    elif phase < 0.80:                                # sitting frozen
        temp = -3.2 + 0.4 * math.sin(elapsed / 15.0)
    else:                                             # pack removed, recovering
        f = (phase - 0.80) / 0.20
        temp = -3.2 + (5.0 + 3.2) * f
    return temp, 62.0 + 5.0 * math.sin(elapsed / 31.0)


def transport(elapsed: float) -> tuple[float, float]:
    """A depot-to-clinic run through a hot afternoon, with a stop."""
    phase = (elapsed % CYCLE_SECONDS) / CYCLE_SECONDS
    if phase < 0.10:                                  # loading, cold
        temp = 4.2
    elif phase < 0.45:                                # driving, slow drift
        temp = 4.2 + 2.1 * ((phase - 0.10) / 0.35)
    elif phase < 0.62:                                # stopped in the sun
        f = (phase - 0.45) / 0.17
        temp = 6.3 + 4.4 * (f ** 0.9)
    elif phase < 0.85:                                # moving again, recovering
        f = (phase - 0.62) / 0.23
        temp = 10.7 + (5.4 - 10.7) * f
    else:                                             # into the clinic fridge
        temp = 5.4 + (4.6 - 5.4) * ((phase - 0.85) / 0.15)
    return temp, 50.0 + 7.0 * math.sin(elapsed / 23.0)


SCENARIOS = {"hold": hold, "outage": outage, "freeze": freeze, "transport": transport}

DESCRIPTIONS = {
    "hold": "steady 5 degC storage with duty-cycle ripple",
    "outage": "power loss, Newton warming past 8 degC, then recovery",
    "freeze": "sub-zero excursion, the failure a VVM cannot detect",
    "transport": "depot-to-clinic run with a stop in the sun",
}


def _discover_assets(backend: str) -> list:
    """Every appliance the backend is currently monitoring."""
    try:
        _svc = os.environ.get("COLDPROOF_SERVICE_TOKEN", "").strip()
        resp = requests.get(f"{backend.rstrip('/')}/v1/assets", timeout=10,
                            headers={"Authorization": f"Bearer {_svc}"} if _svc else {})
        resp.raise_for_status()
        return [a["asset_id"] for a in (resp.json().get("assets") or [])]
    except Exception as exc:
        print(f"[FEED] Could not list appliances ({exc}). Is the backend up?")
        return []


def _live(args, url: str, fn) -> int:
    """Feed indefinitely, at real time, for as long as the process is up.

    ## Why this mode has to exist separately

    The compressed scenarios below run 90x, so one cycle packs six simulated
    hours into four minutes of wall clock. That is exactly right for showing an
    outage to somebody in a demo, and it CANNOT run indefinitely. The
    simulated clock is anchored so the newest reading lands at about now; keep
    running and the stamps march forward at 90x and are soon hours in the
    future. The existing code warns about this, and the warning is the honest
    half of a mode that was never meant to be left running.

    Future-dated readings are not a cosmetic problem. `detect_warming_episodes`
    orders by measurement time, so simulated data stamped ahead of real time
    sorts as *newer* than the first genuine hardware reading, burying the one
    measurement that turns verification into validation, and inverting the
    drift comparison.

    So: **compression and an unbounded run are mutually exclusive, and this
    mode picks the unbounded one.** The physics advances at 1x, every reading
    carries the wall clock, and the two therefore describe the same event
    forever. A `hold` scenario at 1x is a fridge sitting at 5 degC with its
    duty-cycle ripple, which is precisely what an always-on monitor should be
    showing.
    """
    assets = ([a for a in _discover_assets(args.backend)] if args.all
              else [args.asset])
    if not assets:
        print("[FEED] No appliances to feed.")
        return 1

    scenario = args.scenario
    if args.all and scenario == "outage":
        # Putting every appliance in the estate into a simultaneous power cut
        # is not a monitor, it is a fire drill, and it would leave the priority
        # ranking with nothing to rank because everything is equally on fire.
        scenario = "hold"
        fn = SCENARIOS[scenario]
        print("[FEED] --all defaults to the 'hold' scenario: feeding every "
              "appliance a simultaneous outage would leave the priority "
              "ranking with nothing to distinguish. Pass --scenario "
              "explicitly to override.")

    print(f"[FEED] LIVE, {len(assets)} appliance(s), scenario '{scenario}', "
          f"1x real time, every {args.interval}s.")
    print(f"[FEED] {', '.join(assets)}")
    print("[FEED] Readings carry the WALL CLOCK and the physics advances at "
          "real time, so nothing is ever dated in the future and this can run "
          "for as long as the system is up. One cycle of this scenario is "
          f"{CYCLE_SIM_HOURS[scenario]:.0f} real hours.")
    print("[FEED] Every reading is tagged probe_origin='local_sim'. The "
          "dashboard shows it as a SIMULATED FALLBACK FEED, never as hardware.")
    print("[FEED] Ctrl+C to stop.\n")

    session = requests.Session()
    _tok = (os.environ.get("COLDPROOF_INGEST_TOKEN") or os.environ.get("COLDPROOF_SERVICE_TOKEN") or "").strip()
    if _tok:
        session.headers["Authorization"] = f"Bearer {_tok}"
    start = time.monotonic()
    # One real second of wall clock is one simulated second. The scenario
    # functions are written against CYCLE_SECONDS of *scenario* time, so real
    # elapsed seconds are mapped onto that cycle.
    cycle_real_seconds = CYCLE_SIM_HOURS[scenario] * 3600.0
    sent = failed = 0
    # Appliances are staggered around the cycle rather than marched in lockstep.
    # A whole estate warming and cooling in unison is not an estate, it is one
    # appliance drawn several times, and it would make the monitor's ordering
    # meaningless.
    offsets = {asset: (index / max(1, len(assets))) * cycle_real_seconds
               for index, asset in enumerate(assets)}

    while True:
        elapsed = time.monotonic() - start
        for asset in assets:
            position = (elapsed + offsets[asset]) % cycle_real_seconds
            temp, humidity = fn(position / cycle_real_seconds * CYCLE_SECONDS)
            body = {
                "asset_id": asset,
                "temperature": round(temp, 2),
                "humidity": round(humidity, 1),
                "timestamp": datetime.now(timezone.utc).timestamp(),
                "probe_origin": "local_sim",
            }
            try:
                resp = session.post(url, json=body, timeout=5)
                if resp.ok:
                    sent += 1
                    detail = resp.json()
                    flag = "" if detail.get("in_spec") else "  <-- OUT OF SPEC"
                    print(f"[FEED] {asset:16s} {temp:7.2f} C  "
                          f"-> {detail.get('disposition','?'):8s}{flag}")
                else:
                    failed += 1
                    print(f"[FEED] {asset}: backend {resp.status_code}: "
                          f"{resp.text[:90]}")
            except requests.RequestException as exc:
                failed += 1
                # A live feed must SURVIVE the backend restarting under it.
                # Exiting here would mean the monitor goes quiet for good the
                # first time somebody reloads the API, which is the opposite of
                # what this mode is for.
                print(f"[FEED] {asset}: backend unreachable ({exc}), "
                      "retrying on the next tick.")
        if sent and sent % 100 == 0:
            print(f"[FEED] {sent} reading(s) delivered, {failed} failed.")
        time.sleep(args.interval)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ColdProof SA simulated probe feed.")
    ap.add_argument("--asset", default="JOZ-FRIDGE-03", help="Target asset_id.")
    ap.add_argument("--all", action="store_true",
                    help="Feed EVERY registered appliance from this one "
                         "process, discovered from the backend. Implies --live.")
    ap.add_argument("--live", action="store_true",
                    help="Run indefinitely at real time: the physics advances "
                         "at 1x and every reading is stamped with the wall "
                         "clock, so the curve and the clock agree and nothing "
                         "is ever dated in the future. This is the mode for "
                         "keeping the monitor fed while the system is up. "
                         "Compression and an unbounded run are mutually "
                         "exclusive, see the note in --cycles.")
    ap.add_argument("--scenario", choices=sorted(SCENARIOS), default="outage")
    ap.add_argument("--backend", default=DEFAULT_BACKEND)
    ap.add_argument("--interval", type=float, default=2.0, help="Seconds between readings.")
    ap.add_argument("--cycles", type=float, default=0.0,
                    help="Stop after this many cycles (0 = run until interrupted).")
    ap.add_argument("--speed", type=float, default=None,
                    help="Simulated seconds per real second. Default: whatever "
                         "makes one scenario cycle take CYCLE_SECONDS of wall "
                         "clock. Timestamps follow this, so the physics and the "
                         "clock always agree.")
    ap.add_argument("--realtime", action="store_true",
                    help="Stamp readings with wall-clock time instead of the "
                         "simulated clock. Only honest at --speed 1; at any "
                         "compression it produces a curve no thermal model "
                         "should believe, and the twin will reject it.")
    args = ap.parse_args(argv)

    url = f"{args.backend.rstrip('/')}/v1/telemetry/incoming"
    fn = SCENARIOS[args.scenario]

    if args.all or args.live:
        return _live(args, url, fn)

    speed = args.speed if args.speed else (
        CYCLE_SIM_HOURS[args.scenario] * 3600.0 / CYCLE_SECONDS)
    sim_interval_s = args.interval * speed

    # Anchor the simulated clock BACKWARDS so the episode ENDS at about now,
    # instead of starting at now and running forward at `speed`.
    #
    # Starting at now stamped every reading after the first in the future, a
    # 90x run puts 3 h of simulated time roughly 3 h ahead, and repeated runs
    # pushed the twin's `last_updated` ~36 h past real time. That is not
    # cosmetic: `detect_warming_episodes` orders by measurement time and splits
    # into contiguous same-source runs, so the FIRST REAL hardware reading
    # would sort as older than the simulation and be filed as the twin's
    # "early" history, with simulated data as "recent", inverting the drift
    # comparison and burying the one measurement that turns verification into
    # validation. Simulated data must never be dated ahead of real data.
    span_s = (args.cycles or 1.0) * CYCLE_SECONDS * speed
    sim_start = datetime.now(timezone.utc).timestamp() - span_s

    print(f"[FEED] Scenario '{args.scenario}', {DESCRIPTIONS[args.scenario]}")
    print(f"[FEED] Asset {args.asset} -> {url} every {args.interval}s")
    if args.realtime:
        print("[FEED] --realtime: stamping WALL-CLOCK time onto a "
              f"{speed:.0f}x-compressed curve. The twin will refuse these "
              "episodes, and it is right to.")
    else:
        print(f"[FEED] Time compression {speed:.0f}x, each reading is stamped "
              f"with its SIMULATED measurement time, "
              f"{sim_interval_s / 60:.1f} min apart, so the curve and the clock "
              "describe the same event.")
        print(f"[FEED] Simulated window ends at ~now and starts "
              f"{span_s / 3600:.1f} h ago, so nothing is dated in the future "
              "and a real hardware reading always sorts as the newest.")
        if not args.cycles:
            print(f"[FEED] NOTE: unbounded run. The anchor covers one cycle, so "
                  f"after ~{CYCLE_SECONDS:.0f}s of wall clock the stamps pass "
                  f"real time and start running ahead of it. Compressing time "
                  f"{speed:.0f}x and keeping the newest reading at 'now' are "
                  f"not both possible indefinitely. Use `--cycles 1` (or set "
                  f"--cycles to what you intend to run) before feeding a twin "
                  f"you care about.")
    print("[FEED] Every reading is tagged probe_origin='local_sim'. The dashboard "
          "will show it as a SIMULATED FALLBACK FEED, never as hardware.")
    print("[FEED] Ctrl+C to stop.\n")

    session = requests.Session()
    _tok = (os.environ.get("COLDPROOF_INGEST_TOKEN") or os.environ.get("COLDPROOF_SERVICE_TOKEN") or "").strip()
    if _tok:
        session.headers["Authorization"] = f"Bearer {_tok}"
    start = time.monotonic()
    while True:
        elapsed = time.monotonic() - start
        if args.cycles and elapsed > args.cycles * CYCLE_SECONDS:
            print("\n[FEED] Requested cycles complete.")
            return 0

        temp, humidity = fn(elapsed)
        body = {
            "asset_id": args.asset,
            "temperature": round(temp, 2),
            "humidity": round(humidity, 1),
            "timestamp": (datetime.now(timezone.utc).timestamp() if args.realtime
                          else sim_start + elapsed * speed),
            "probe_origin": "local_sim",
        }
        try:
            resp = session.post(url, json=body, timeout=5)
            if resp.ok:
                d = resp.json()
                flag = "" if d.get("in_spec") else "  <-- OUT OF SPEC"
                print(f"[FEED] {temp:7.2f} C / {humidity:4.1f}%  "
                      f"-> {d.get('disposition','?'):8s}{flag}")
            else:
                print(f"[FEED] backend {resp.status_code}: {resp.text[:100]}")
        except requests.RequestException as exc:
            print(f"[FEED] backend unreachable: {exc}, is app/backend.py running?")
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
