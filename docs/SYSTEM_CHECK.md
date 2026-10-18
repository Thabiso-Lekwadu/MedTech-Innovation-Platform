# System check, 24 September 2026

> **Update, 18 October 2026.** The transformer language model was removed
> (`lib/ai_advisor.py`, `/v1/ai/*`, the `ai` extra) and the AI Advisory tab
> renamed **Guidance**; its steps and briefing are deterministic. A breakdown
> prediction model with automated pipelines, validation, drift monitoring and an
> API was added (`docs/ML_BREAKDOWN_MODEL.md`). The full test suite was re-run;
> see the README for the current count. Entries below are the record as of
> 24 September.

What was checked on this build, what it found, what was fixed, and what is still
a risk. Written for the person who has to decide whether to rely on it.

## Summary

| Area | Result |
|---|---|
| Automated tests | 786 passed, 0 failed (after the final round below; 719 at the time of this check) |
| Physics and mathematics against independent references | 32 of 32 agree |
| Monte Carlo simulation against closed-form statistics | 30 of 30 agree (final round) |
| Validation suite | 19 PASS, 1 SKIP (accuracy against real hardware: no real probe data yet) |
| Real data through the validation loop | Works end to end, after two fixes below |
| Django system check | No issues. With the production flags on, one advisory about HSTS preload, which only matters once a public domain exists |
| Database migrations | Up to date |
| Static code check (pyflakes) | No undefined names or real defects. Unused imports only |

Seven defects were found and fixed in this pass. None had corrupted stored
data; each would have misled someone.

## How it was checked

1. **The full test suite**, run with a realistic `.env` in place (service token,
   ingest token and signing key set), because that is how it will run on the
   Windows machine.
2. **Physics and mathematics against the textbook.** `tests/test_physics_reference.py`
   writes each formula out again, independently of the engine, and compares:
   - Mean kinetic temperature (ICH Q1A(R2), USP <1079>): a two-temperature case
     worked by hand, dwell weighting, the running (incremental) form against the
     batch form, and the rule that MKT sits between the average and the maximum
     for 200 random traces.
   - Arrhenius kinetics: the activation energy of each WHO vial monitor category
     derived from its two published points (WHO/PQS/E006/IN05.4 Table 1a); the
     rate ratio; Q10; the heat budget reaching exactly 100% after 193 days at
     25 °C for VVM30, and at the matching time for 10, 37 and 42 °C; budget
     additivity over split intervals.
   - Freezing: 14 minutes below the freeze point is not a freeze, 15 is, and
     two 10-minute runs with a break are not.
   - Newton's law of cooling: the closed form against a 200,000-step brute-force
     integration, including a cold room; the half-life of the temperature gap;
     time-to-limit as the exact inverse of the temperature curve for 300 random
     appliances with and without ice lining; the latent-heat reserve scaling;
     exact recovery of the decay constant from a clean trace.
3. **Real data through the validation loop.** `tests/test_real_data_validation.py`
   posts readings tagged `hardware` with the probe's own timestamps, as the MQTT
   bridge sends them: ten steady minutes, then a cooling failure following
   Newton's law. It then reads `/v1/validation/forecasts` and
   `/v1/validation/run`.
4. **The validation suite** itself (`python -m coldproof_sa.lib.validation`).
5. **Django's own checks**, `manage.py check --deploy` with HTTPS and a public
   host name set, and `makemigrations --check`.
6. **Screenshots of every changed page** in a headless browser.

## Defects found and fixed

| # | What was wrong | Who it would have misled | Fix |
|---|---|---|---|
| 1 | **Forecasts were anchored to arrival time, not measurement time.** A probe that buffered through a network drop and uploaded later got forecasts that started from an hours-old temperature, scored against the wrong moment | Anyone reading forecast accuracy once real probes with patchy connections are in use | Forecasts start at the reading's measured time (`app/backend.py`, `_record_forecasts`). A buffered reading older than 2 hours gets no forecast, because today's room temperature no longer describes that moment |
| 2 | **Forecasts were scored too early during a backlog upload.** The wall clock was already past every target, so a forecast was matched to the first reading within 7.5 minutes of its target, before the closer reading had been uploaded. Up to 1 °C of error that was not the model's | The same | Scoring waits until the appliance's own readings reach the target, or until two hours after it for a probe that went silent (`src/coldproof_sa/lib/store.py`, `score_due_forecasts`). The test shows forecasts made during an outage now score to within 0.01 °C |
| 3 | **"Margin if cooling stops" ignored cold rooms.** It only counted down to the upper limit. In a room below 2 °C, an unpowered fridge drifts down, and freezing is the irreversible failure for most EPI vaccines, but the card said it never breaches | A nurse on a Highveld winter night | The margin now counts down to the lower limit when the room is below it, and the card says "to the lower limit, cold room". The ice-lining reserve is left out on the cold side, which gives the earlier warning. It also feeds the priority ranking |
| 4 | **A blank line in `.env` hid a real key.** Copying `.env.example` leaves `COLDPROOF_SIGNING_KEY=`; the loader kept the first value it saw, so a real key added lower down was ignored and the demonstration key stayed in use | Anyone following the certificate guide | A blank value now counts as not set (`weather_engine.load_dotenv`). Tests in `tests/test_dotenv.py` |
| 5 | **A missing clinic key was reported as a service token problem.** The service answers "enter the clinic's key" with HTTP 401, and the platform treated every 401 as "the service refused the platform's token" | The person confirming a delivery | The platform only treats the service's own token refusal as a token problem; everything else reaches the user as written |
| 6 | **The test suite failed on a configured workstation.** With a real service token in `.env`, 11 tests got 401 | The developer running `uv run pytest` before the demo | Tests no longer read `.env` (`COLDPROOF_NO_DOTENV=1`, set by the test configuration) |
| 7 | **System events in the audit trail read "Someone (not signed in) changed the configuration: roles_resynced"** | An auditor | They now read "The system reset the permissions of Administrator to the role matrix in portal/rbac.py" |

Two display issues were also fixed: the tab row scrolled sideways and hid
Audit, System and Users from an Administrator on a normal-width screen (it now
wraps), and the driver directions could list the same road twice either side
of a short hop (now joined).

## Risks that remain

Ordered by what would hurt most. None of these is hidden anywhere else in the
system; they are collected here so they can be weighed together.

### Would stop a real deployment

1. **No field calibration.** Every thermal constant is indicative or learned
   from simulated data. The margin figures are guides, not measurements, and
   the system says so on every card. One real holdover test (unplug a fridge
   with a logger inside, fit `k`, compare) is the missing evidence.
2. **No real probe has fed the forecast loop.** Predictive accuracy is
   UNMEASURED and the validation suite reports SKIP, deliberately. The loop is
   now shown to work with hardware-tagged data; it has not seen real hardware.
3. **Custody signatures are HMAC.** The service that checks a clinic's key can
   also sign with it. Fine for a depot and its own clinics; an inter-organisation
   deployment needs public-key signatures (Ed25519).
4. **On one computer, the depot key and the clinic keys sit in the same `.env`.**
   That demonstrates the steps, not the separation the design relies on.
5. **No automatic backups.** The two database files hold the custody record and
   the audit trail. A disk failure loses both. Until hosting is decided, copy
   them daily with the service stopped, or while running with
   `sqlite3 data\coldproof.sqlite3 ".backup data\backup\coldproof.sqlite3"`
   (and the same for `platform.sqlite3`).

### Would mislead if not understood

6. **The heat budget spends nothing inside the label window** (at or below
   8 °C). That is the stated convention. A real vial monitor does react, very
   slowly, at fridge temperature; over a year at 5 °C the difference is small
   but not zero.
7. **Forecasts from buffered readings use today's room temperature.** Limited to
   readings under 2 hours old (`COLDPROOF_FORECAST_MAX_LAG_H`), but inside that
   window the ambient is an approximation.
8. **The map needs the internet for its background tiles.** Offline, the route
   line still works; the street map behind it is
   blank.
9. **(Closed.)** The AI Advisory tab, whose generated wording was not checked
   against the numbers, was removed from the platform on request.
10. **Straight-line routes have no directions.** Without the national road graph
    built, a trip is a flagged straight-line estimate and the directions panel
    says so instead of inventing roads.

### Operational

11. **The service must run as one process.** Appliance state is held in memory;
    two uvicorn workers would disagree with each other. Run it exactly as
    `docs/RUN_ORDER.md` shows, with no `--workers`.
12. **Restart the platform after every update.** It indexes its static files
    (styles and scripts) when it starts. A copy updated while it is running can
    serve a half-old script until the restart.
13. **Changing the audit or field key after users exist** breaks the chain check
    or every enrolled authenticator. `docs/CONFIGURATION.md` says so beside the
    keys.
14. **Not tested in the build environment:** Kedro itself (its contract tests
    ran against the project's stub), Argon2 password hashing (the Scrypt fallback
    ran), PostgreSQL, Windows and the map tiles. Run `uv run pytest` and
    `uv run kedro run` on the Windows machine before relying on the build.

## Re-running these checks yourself

```powershell
uv run pytest                                          # everything, about 40 s
uv run pytest tests/test_physics_reference.py -v       # the physics, one line each
uv run pytest tests/test_real_data_validation.py -v    # the real-data loop
uv run python -m coldproof_sa.lib.validation           # the validation suite report
uv run python web/manage.py check                      # the platform's own checks
```

## Follow-up, later on 24 September

All seven defects above were re-checked after the next round of changes and
remain fixed; each has its own test, and all 719 tests pass. That round also:

- removed the AI Advisory tab (service endpoints kept) and retired the
  Streamlit console from this copy, with its 17 tests and its dependency;
- made live refreshes silent: pages are morphed in place instead of replaced,
  and a browser check confirmed the chart canvas survives each refresh
  untouched and open expanders stay open;
- gave chart legends a filled colour swatch per line and the latest values
  when the pointer is not on the chart;
- limited the sidebar by role (a Clinical User sees service status only);
- added the Data tab (read-only, Administrator only), with tests that password
  hashes and session contents never appear and that a table name from the
  address bar is checked against the real list before any query;
- added the Interruption Simulator training guide, linked from its training
  gate, and moved duplicate and generated files out of `reports/`.

## Follow-up, action requests (24 September)

The AI Advisory tab is back for every role, with a deterministic "What to do
now" panel, and a new Action Requests tab separates protective actions (done at
once, reviewed after) from executive decisions (signed approval first). A
Clinical User can no longer record stock as discarded, transferred or returned
without an approved request. Checked with 9 new tests and a browser run of the
whole flow: a nurse submits, an Administrator signs with an authenticator code,
the signature verifies, and the printable form shows both fingerprints.

One risk to know: protective actions are never blocked, by design. The control
on them is the review afterwards, not a gate before.

## Follow-up, POPIA (24 September)

A privacy notice everyone confirms before use; email and staff number only on
the person's own withdrawable consent (administrators can no longer enter
them); "My information" for access and download; ID numbers refused in free
text; an erasure command for the end of retention; POPIA notices on every paper
form, with staff numbers removed from them. 8 new tests. What the software
cannot do, and the organisation must (Information Officer, retention periods,
operator agreement, breach procedure), is listed in `docs/POPIA.md`.

## Follow-up, refresh on a slow machine (24 September)

Reported: the page blinked, jumped to the top and lost typed text. Reproduced by
slowing refreshes and failing some: a failed refresh swapped an error page into
the panel, the page shrank and the browser jumped up; fields that had lost
focus were reset by the next refresh; "Working…" labels flashed on every
automatic refresh. All fixed in `web/static/portal/app.js` and the stylesheet,
and re-tested under the same conditions. See `docs/PLATFORM.md`, section 13.

## Follow-up, AI briefing scope and error log (24 September)

The local model was writing its own "Recommended actions", some of them a
manager's decisions (inventory inspections, staff training). The model now
writes only an explanation; its action lists are removed in code; every
briefing ends with the same general steps for every role. Tests:
`tests/test_lib.py` (steps never managerial; a model's own action list is
removed). Server errors are now also written, with the traceback, to
`logs/platform-errors.log`.

## Final round: production readiness (24 September, evening)

Everything above was re-run, a Monte Carlo test file was added
(`tests/test_simulation_reference.py`, 30 tests against closed-form
statistics), and an independent security review read every view, template,
export and service route. It found 17 things, none giving access without an
account. The fixes (an approval bound to its batch and dose count and usable
once, corrections for Managers only, an idle sign-out that automatic refreshes
no longer defeat, a service that refuses to run without a token, escaping on
the trip map, a lockout on approval codes, and eight smaller ones) each have a
test in `web/tests/test_web_hardening.py`. Also in this round: "My information"
downloads a readable PDF, and the Change password rules no longer overflow.

All 786 tests pass. The full account, including what still blocks a real
deployment and who closes each item, is in `docs/PRODUCTION_READINESS.md`.

## Follow-up, blood and two faults (24 September, night)

**Blood.** The engine has always carried one blood product, whole blood and
packed red cells, but the demonstration had no blood appliance, so it never
showed. Its rules were checked against the published standards and tightened:

| Rule | Before | Now | Source |
|---|---|---|---|
| Storage window | 2 to 6 °C | unchanged | UK Guidelines for the Blood Transfusion Services; SANBS practice |
| Ceiling | none | never above 10 °C, in storage or transit; one reading above it discards | AABB Standards (1 to 10 °C in transport); UK Red Book |
| Time above 6 °C | any time: review; over 30 min in total: discard | unchanged, and now shown on the card as "Time allowance used" | the common 30-minute rule; a configurable programme default, not a blood-service figure |
| Freezing | 15 unbroken minutes at or below -0.5 °C discards | unchanged | red cells haemolyse when frozen |
| "Ageing x times faster" | an Arrhenius figure borrowed from vaccines | removed for blood: there is no published rate | |

Red cells have no vial monitor and no potency to lose gradually: a unit is
either within these rules or it is not, so "heat budget" is replaced for blood
by the share of the permitted time above 6 °C already used. MKT is still shown,
for reference only. The demonstration estate now has a blood bank refrigerator
(MAN-BLOOD-01, 2 to 6 °C alarms) so the rules can be seen working; the margin
if cooling stops and the Interruption Simulator judge it against 6 °C. Tests:
`tests/test_blood.py` (12).

Not covered, and not claimed: platelets (20 to 24 °C with agitation, harmed by
cold) and plasma (frozen at -25 °C or below). Each needs its own appliance type
and rule set; the claim in the documents is red cells only. Confirm the rules
against the issuing SANBS or WCBS unit's SOP before real use.

**AI Advisory kept showing the same appliance.** Choosing another appliance
sent a synthetic "submit" event that a plain form ignores, so the page never
changed. Fixed in `web/static/portal/app.js` (the same fix applies to the
status filter on Action Requests).

**"Something went wrong" on Users and New action request.** The error log
shows `TemplateDoesNotExist: django/forms/widgets/select.html`, a file inside
the installed Django package. Every test renders those pages without error, so
the installed copy on the Windows machine is missing files; the project and its
`.venv` sit inside OneDrive, which is the likely cause. `web/serve.py` now
checks for this at start and refuses to run with a damaged installation,
printing the repair command.
