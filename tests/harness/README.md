# Dashboard render harness

`app/dashboard.py` is a 1,900-line single-file Streamlit script. Streamlit
scripts cannot be imported and run outside a Streamlit server, so the usual
consequence is that a `KeyError`, or a `None` reaching a format string, stays
hidden until somebody clicks that tab — which, in practice, means during a demo.

This harness executes the whole dashboard against a stubbed widget layer and a
fake backend, with every button pressed. It verifies that the script runs, that
it renders no unexpected error banners, and that the things a user asked for are
actually on the page.

## Run it

    uv run python tests/harness/run_dashboard.py .

or, as part of the suite:

    uv run pytest tests/test_dashboard_renders.py -v

## Scenarios

| Scenario       | What it simulates                                        |
|----------------|----------------------------------------------------------|
| `healthy`      | Everything answers. Must render with no unexpected errors |
| `interactive`  | Every button pressed. Exercises results, maps, tables     |
| `uncalibrated` | No twin has field evidence                                |
| `degraded`     | The twin registry and weather time out                    |
| `nobackend`    | Every call times out — must degrade, not traceback        |

## What it does and does not check

It checks control flow, payload handling and formatting. It does **not** check
layout, styling, or Streamlit's own behaviour — for those, run the real thing.

## Keeping it honest

`fakebackend.py` builds its payloads by calling the **real** library wherever
that is cheap: the product catalogue, the storage simulation, `evaluate_route`,
`compare_departure_windows`, `AssetTwin.summary()`, `generate_advisory`. That is
deliberate. A harness whose hand-written payload shapes drift from the backend's
verifies the harness rather than the product, and every payload here that was
hand-written was wrong within a day.

The fixture also deliberately contains an appliance with a **freeze excursion**
and one **above its own alarm threshold**, because those banners firing is the
product working. `run_dashboard.py` asserts the freeze banner appears; its
absence is a failure.
