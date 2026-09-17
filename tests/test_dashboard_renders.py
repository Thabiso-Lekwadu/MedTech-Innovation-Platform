"""The dashboard must render — every tab, every button — before a demo.

Run in a SUBPROCESS, deliberately. The harness replaces `streamlit` and
`requests` in `sys.modules`, and doing that inside the pytest process would
corrupt every other test in the session (and break outright on a machine where
Streamlit is genuinely installed). A subprocess keeps the substitution contained
and makes the check safe to run anywhere.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tests" / "harness" / "run_dashboard.py"

SCENARIOS = ["healthy", "interactive", "removal", "uncalibrated", "degraded",
             "nobackend"]


def _run(scenario: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(RUNNER), str(ROOT), scenario],
        capture_output=True, text=True, timeout=600, cwd=str(ROOT))


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_the_dashboard_renders(scenario):
    """No traceback, and no unexpected error banner."""
    result = _run(scenario)
    assert result.returncode == 0, (
        "dashboard scenario %r failed:\n%s\n%s"
        % (scenario, result.stdout[-4000:], result.stderr[-2000:]))


def test_the_live_monitor_is_a_fragment_on_a_timer():
    """The seamless-refresh guarantee. A full-page `st.rerun()` on a timer
    repaints every tab and the page visibly blinks; a fragment re-runs only its
    own subtree. If somebody replaces the fragment with a rerun, this fails."""
    result = _run("healthy")
    assert "'_monitor_body'" in result.stdout
    assert "'run_every': 5.0" in result.stdout or "run_every" in result.stdout
    assert "full reruns    : 0" in result.stdout, (
        "a full-page rerun fired on load, which is the blink this was fixed to "
        "remove:\n%s" % result.stdout[-3000:])


def test_a_move_can_be_raised_from_an_appliance_that_is_not_in_trouble():
    """Dispatch is not only an alarm queue.

    The panel was fed by act-now and at-risk appliances alone, and nothing
    else on the screen could start a trip. That quietly asserted something
    false: that the only reason to move vaccines is that a fridge is failing.
    Routine distribution, campaign supply, emptying a unit before a service
    visit and redistributing before expiry are all moves nobody is alarmed
    about, and none of them could be planned here.
    """
    result = _run("interactive")
    assert "Move stock from any appliance" in result.stdout
    assert "does not have to be in trouble" in result.stdout


def test_the_origin_picker_accepts_any_facility():
    """The defect behind the screenshot.

    Origins were filtered to ids beginning DEP- or HOSP-. Pressing "Plan a
    move" on a failing CLINIC fridge set an origin the picker could not show,
    so it silently kept whatever was selected before — a note saying the screen
    had been filled from a fridge in KwaZulu-Natal, above a route starting at a
    depot in the Eastern Cape.
    """
    result = _run("interactive")
    assert "origin accepts any facility" in result.stdout
    assert "offers only depots and hospitals" not in result.stdout


def test_an_appliance_can_be_taken_out_of_service():
    """The register could create and update, and never remove."""
    result = _run("removal")
    assert result.returncode == 0, result.stdout[-4000:]
    assert "Decommission or delete an appliance" in result.stdout
    assert "has left the live estate" in result.stdout
    # And the destructive verb must never be the one that happens by default.
    assert "destroy the record permanently" in result.stdout


def test_the_map_carries_no_permanent_overlays():
    """The itinerary and the colour key are off the map.

    Both sat on top of a national route for the whole session answering
    questions nobody was asking at that moment. The road under the cursor is
    what an operator wants, and hovering gives it — with the predicted cargo
    temperature and which side of the window it is on. The ordered itinerary
    is still available, beneath the map.
    """
    result = _run("interactive")
    assert "Roads on this route" in result.stdout, \
        "the itinerary was removed entirely rather than moved off the map"
    assert "Hover the line" in result.stdout
