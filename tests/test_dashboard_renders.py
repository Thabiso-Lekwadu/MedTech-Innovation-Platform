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

SCENARIOS = ["healthy", "interactive", "uncalibrated", "degraded", "nobackend"]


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
