"""Shared tables for the comprehensive report (docx) and Part B of the
technical architecture report (markdown). One source, two renderings, so the
numbers cannot drift between documents.

Every table is a dict: widths (relative), header, rows. Money is ZAR.
Anything that is a plan or an estimate says so in the row itself.
"""

STATUS_SUMMARY = {
    "widths": [3, 2, 5],
    "header": ["Area", "Status", "Notes"],
    "rows": [
        ["Software (service, dashboard, pipeline)", "Built and tested", "72 API endpoints, 7 dashboard tabs, 15-step analysis pipeline, 599 automated tests passing"],
        ["Stock tracking by batch", "Built and tested", "Fresh stock starts clean; removed stock keeps its record; rebuilt from readings after a restart"],
        ["Probe node", "Working prototype", "ESP32 with DHT22 today; TMP117 or SHT4x specified for field units"],
        ["National coverage", "Built", "1,831 facilities, 9 provinces, national road graph of 1.62 million nodes"],
        ["SAWS weather warnings", "Built, awaiting live key", "Adapter written to the AfriGIS schema and tested on a labelled sample feed"],
        ["Field deployment", "Not started", "No site, facility or region is using the system"],
        ["Clinical or field validation", "Not started", "Technical validation only (19 of 20 checks pass, one needs a real probe)"],
        ["Customers, contracts, revenue", "None", "Self-funded; no external investment"],
        ["User authentication, Ed25519 signing", "Planned", "Required before any networked or multi-organisation pilot"],
        ["POPIA Information Officer registration", "Planned", "Before the first pilot"],
        ["SAHPRA regulatory opinion", "Planned", "Before deployment"],
        ["Stock-system (SVS, RxSolution) connection", "Message built, not connected", "Needs a provincial test instance"],
        ["Incubation and mentorship", "In place", "mLab Northern Cape, Kimberley"],
    ],
}

COMPONENTS = {
    "widths": [2, 3, 5],
    "header": ["Layer", "Component", "What it does"],
    "rows": [
        ["Device", "Probe node (ESP32 + TMP117 / SHT4x)", "Reads fridge or cooler temperature every few minutes, publishes over MQTT with TLS, buffers through outages and replays with original timestamps"],
        ["Device", "Vehicle tracking (Traccar Client)", "Driver's phone reports position to the service; compared with the planned route"],
        ["Transport", "MQTT bridge", "TLS by default, per-device credentials, refuses public test brokers"],
        ["Service", "FastAPI backend (72 endpoints)", "Ingest, prediction, planning, custody records, reporting, health"],
        ["Data", "SQLite store, schema v5, 12 tables", "Readings, appliances, twins, forecasts, custody chains, vehicle positions, weather warnings; WAL mode survives power loss"],
        ["Intelligence", "Digital twin per appliance", "Learns each fridge's warming rate (Kalman update) and states its certainty"],
        ["Intelligence", "Monte Carlo storage risk", "Minutes until stock is at risk, with an uncertainty band, per appliance"],
        ["Intelligence", "Stock batches", "Each delivery tracked separately; vials lag the air by packaging; Arrhenius ageing; every batch aged along the fridge's outage curve from its own state"],
        ["Intelligence", "Potency model", "Arrhenius heat dose, mean kinetic temperature, WHO VVM categories, separate freeze rule, blood time-above-window rule"],
        ["Planning", "Route and departure planner", "Potency-priced routing on the national road graph; ranks departure slots over a 16-day forecast and SAWS warnings"],
        ["Evidence", "Custody record and certificate", "SHA-256 hash chain, two-party HMAC signatures, PDF certificate, stock disposition message"],
        ["Explanation", "Local language model (optional)", "Writes plain briefings; has no role in any verdict"],
        ["Interface", "Streamlit dashboard (7 tabs)", "Priority list, appliance detail, trip planning, custody, weather, validation, system health"],
    ],
}

SECURITY_CONTROLS = {
    "widths": [3, 2, 5],
    "header": ["Control", "Status", "Detail"],
    "rows": [
        ["No patient data", "In place", "The data model has no patient fields at all"],
        ["Staff pseudonymisation", "In place", "Staff numbers stored only as salted one-way hashes"],
        ["Hash-chained custody records", "In place", "Each entry includes the SHA-256 hash of the one before; verification recomputes from disk"],
        ["Two-party signatures", "In place", "Depot seals with its key; only the destination clinic's key can confirm delivery"],
        ["Single seal", "In place", "A record can be sealed once; a second attempt is refused"],
        ["Sensor transport security", "In place", "MQTT over TLS with per-device credentials; public brokers refused"],
        ["Credential handling", "In place", "Keys in environment variables or a git-ignored file; status shows fingerprints only; a log filter strips keys from errors"],
        ["Data provenance", "In place", "Every reading permanently tagged with its source; simulated data can never count as evidence"],
        ["Input validation", "In place", "Future timestamps, impossible warming rates and malformed readings rejected"],
        ["Idempotent ingest", "In place", "Repeated deliveries are recognised and not double counted"],
        ["User login and role-based access", "Planned (before pilot)", "Service is currently intended for a closed local network only"],
        ["Restricted network origins (CORS)", "Planned (before pilot)", "Limit to the district network"],
        ["HTTPS for vehicle and sensor HTTP traffic", "Planned (before pilot)", "Reverse proxy with a certificate"],
        ["Ed25519 public-key signatures", "Planned (before multi-organisation use)", "Lets any party verify a certificate without holding a secret"],
        ["Vehicle position retention limit", "Planned (before pilot)", "Retention period agreed with the pilot province, then automatic pruning"],
        ["Independent security review", "Planned (growth plan)", "External penetration test before provincial rollout"],
    ],
}

MEASURED = {
    "widths": [4, 3, 3],
    "header": ["Measure", "Result", "Date and basis"],
    "rows": [
        ["Automated test suite", "599 of 599 pass (24 modules)", "24 Sep 2026, test environment"],
        ["Internal validation suite", "19 pass, 0 fail, 1 skip of 20", "18 Sep 2026; the skip needs a physical probe"],
        ["Dashboard interface harness", "8 scenarios and 32 structural checks", "24 Sep 2026, includes a backend-down case"],
        ["Analysis pipeline", "15 of 15 steps in about 26 to 31 s", "18 Sep 2026"],
        ["Live API smoke test", "About 70 calls, 0 server errors, all under 3 s", "18 Sep 2026, normal and error paths"],
        ["Trip plan on the national graph", "1 to 6 s per plan", "18 Sep 2026"],
        ["Service start-up with national graph", "About 16 s, about 2.5 GB memory", "18 Sep 2026"],
        ["Pre-deployment audit", "22 defects found and fixed; a second audit found and fixed 29 more", "18 to 24 Sep 2026"],
        ["Field uptime", "Not available", "Not deployed"],
    ],
}

PILOT_TARGETS = {
    "widths": [4, 2, 4],
    "header": ["Metric", "Pilot target", "How it is measured"],
    "rows": [
        ["Service availability", "At least 99.5% per month", "Health endpoint polled every 5 minutes"],
        ["Reading completeness", "At least 98% per appliance per day", "Readings received against readings expected"],
        ["Reading loss after buffering", "Zero", "Probe sequence numbers checked for gaps"],
        ["Silent probe detection", "Within 30 minutes", "Stale-feed flag time against last reading"],
        ["Critical incident restore", "Within 4 working hours", "Incident log"],
        ["Probe hardware failure rate", "Under 5% per year", "Failed nodes against installed nodes"],
        ["Prediction error (30 min horizon)", "To be set after the Step 1 holdover test", "Built-in forecast scoring"],
    ],
}

RISKS = {
    "widths": [3, 1.4, 1.1, 5],
    "header": ["Risk", "Likelihood", "Impact", "Control"],
    "rows": [
        ["Wrong usable verdict on damaged stock", "Low", "High", "Verdicts from published pharmaceutical science with inputs recorded; language model cannot change a verdict; predictions scored against outcomes"],
        ["Freeze damage not detected", "Medium", "High", "Separate freeze rule; sensors that cannot read below 0 °C cannot certify freeze-free stock"],
        ["Thermal model constants wrong for real fridges", "Medium", "High", "Step 1 holdover test with a stop condition; twins learn per appliance; uncertainty shown"],
        ["Simulated data mistaken for real", "Low", "High", "Permanent source tag on every reading; simulated readings excluded from evidence and calibration"],
        ["Probe goes silent or fails", "Medium", "Medium", "Stale feed raises priority; spare-probe pool; paper chart as fallback"],
        ["Power or network outage at facility", "High", "Medium", "Node battery and buffer; offline service; readings replayed later"],
        ["Tampered custody record", "Low", "High", "Hash chain and two signatures; tampering shown, never hidden"],
        ["Key disclosure", "Medium", "High", "Fingerprints only in status; log redaction; rotation procedure; Ed25519 planned"],
        ["Unauthorised access to the service", "Medium", "Medium", "Closed network today; login and roles before pilot"],
        ["Weather feed unavailable", "Medium", "Low", "Labelled fallback; the system reports the fallback and never invents a value"],
        ["Regulatory classification as a medical device", "Medium", "Medium", "SAHPRA opinion before deployment; ISO 13485 path prepared"],
        ["Single-founder dependency", "High", "High", "Documentation, tests and run order written so another engineer can take over; early hire and advisory board in growth plan"],
        ["Pilot site not secured", "Medium", "High", "mLab Northern Cape network; approach several districts in parallel"],
    ],
}

SEVERITY = {
    "widths": [1, 3, 3, 3],
    "header": ["Level", "Definition", "Example", "Response"],
    "rows": [
        ["1", "Stock at risk or data integrity in doubt", "Wrong verdict suspected; custody chain broken", "Facility and district pharmacist told within 1 hour; manual fallback; fix within 4 working hours"],
        ["2", "Service down", "Backend not reachable", "Restore within 4 working hours; probes keep buffering"],
        ["3", "Degraded", "Weather fallback in use; one probe silent", "Fix within 2 working days"],
        ["4", "Minor", "Display or report issue", "Next planned release"],
    ],
}

SUPPORT_LEVELS = {
    "widths": [1, 3, 6],
    "header": ["Level", "Who", "Role"],
    "rows": [
        ["1", "Facility champion (trained staff member)", "First questions, probe checks, reboots, reporting a fault"],
        ["2", "District pharmacist or district IT", "Priority list questions, spare-probe swaps, escalation"],
        ["3", "Tech Trail Digital Solutions", "Software faults, data questions, updates; phone, email and remote session; 4-hour response for critical issues in working hours"],
    ],
}

MAINTENANCE = {
    "widths": [3, 2, 5],
    "header": ["Task", "Frequency", "Detail"],
    "rows": [
        ["Database backup", "Daily, automatic", "Single-file SQLite copy kept off the machine"],
        ["Health and completeness check", "Continuous", "Stale feeds, fallbacks and missing readings reported by the service itself"],
        ["Software update", "Monthly window", "Passes full test suite, tested at one site first, can be rolled back"],
        ["Probe accuracy check", "Quarterly", "Against a reference thermometer; drift beyond 0.5 °C means recalibrate or replace"],
        ["Credential rotation", "Every 6 months or on disclosure", "Signing keys, broker credentials and API keys"],
        ["Service report to district", "Monthly", "Uptime, completeness, incidents, prediction accuracy"],
        ["Risk register review", "Monthly (quarterly with advisory board)", "New risks, control status, incident causes"],
    ],
}

COMPLIANCE = {
    "widths": [3, 4, 2, 3],
    "header": ["Requirement", "How ColdProof SA addresses it", "Status", "Next step"],
    "rows": [
        ["POPIA (Act 4 of 2013)", "Minimal personal information; staff hashed; no patient data; positions tied to assets", "By design", "Register Information Officer; set retention period"],
        ["POPIA section 22 (breach notification)", "Incident process includes notifying the Information Regulator and affected people", "Process defined", "Test during pilot"],
        ["Medicines and Related Substances Act / SAHPRA device regulation", "No patient-level decision; our reading is that it is not a medical device", "Our view only", "Request SAHPRA opinion; ISO 13485 and s22C licence if classified"],
        ["SAHPRA guidance on AI/ML-enabled devices (2025)", "Deterministic engine separated from the language model; model has no decision role", "Designed for it", "Use in SAHPRA discussion"],
        ["WHO PQS temperature monitoring", "Sensor rules enforce plus or minus 0.5 °C accuracy; freeze rule", "In software", "Field units use TMP117 or SHT4x"],
        ["ICH Q1A, USP chapter 1079", "Mean kinetic temperature computed to these definitions", "In software", "None"],
        ["National Health Normative Standards Framework for Interoperability", "Guides the stock-system and reporting interfaces", "Planned", "Agree profile with pilot province"],
        ["HL7 FHIR", "Device, Observation and SupplyDelivery resources", "Planned", "Implement after pilot"],
        ["ECT Act (Act 25 of 2002)", "Signed, hash-chained electronic records designed to stand as evidence", "By design", "Legal review in growth plan"],
        ["ISO 13485 quality management", "Only needed if classified as a device", "Not started", "Depends on SAHPRA opinion"],
    ],
}

POPIA_CONDITIONS = {
    "widths": [3, 7],
    "header": ["POPIA condition", "Application"],
    "rows": [
        ["Accountability", "Founder acts as Information Officer; registration before the first pilot"],
        ["Processing limitation", "Only what cold-chain monitoring needs; no patient data"],
        ["Purpose specification", "Stock integrity and custody evidence only; retention period set with the province"],
        ["Further processing limitation", "Data not used for any other purpose"],
        ["Information quality", "Validation on ingest; source tag on every reading"],
        ["Openness", "Plain-language notice for staff and drivers at pilot sites"],
        ["Security safeguards", "See security controls table"],
        ["Data subject participation", "Staff and drivers can ask what is held about them"],
    ],
}

BOM = {
    "widths": [4, 1, 2, 3],
    "header": ["Part", "Qty", "Indicative cost (R)", "Notes"],
    "rows": [
        ["ESP32 development board", "1", "90 to 160", "Wi-Fi microcontroller"],
        ["TMP117 or SHT4x sensor board", "1", "120 to 230", "Plus or minus 0.1 to 0.2 °C class; replaces the prototype DHT22"],
        ["Sealed enclosure and cable gland", "1", "60 to 120", "Probe lead passes through the fridge seal"],
        ["Probe lead and connectors", "1", "30 to 60", ""],
        ["Li-ion cell and charge module", "1", "60 to 130", "Keeps the node reporting during a power cut"],
        ["USB power supply", "1", "40 to 100", ""],
        ["**Total components**", "", "**400 to 800**", "Supplier list prices, September 2026; not quotes"],
    ],
}

PRODUCTION = {
    "widths": [2, 2, 3, 4],
    "header": ["Stage", "Volume", "Who builds", "Notes"],
    "rows": [
        ["Pilot batch", "20 to 50 nodes", "In-house", "About 8 to 10 nodes per person-day including flashing, two-point calibration and a 24-hour soak test"],
        ["District scale", "100 to 500 nodes", "South African contract manufacturer (not yet selected)", "Simple custom board to cut wiring and cost"],
        ["Provincial scale", "500+ nodes", "Contract manufacturer", "Batch quality control, serial numbers, traceable calibration record per node"],
    ],
}

QC_STEPS = [
    "Flash firmware and run the built-in self-test.",
    "Compare against a reference thermometer at two temperatures (about 5 °C and about 25 °C).",
    "Log for 24 hours and check for gaps and drift.",
    "Register the unit with its serial number and calibration record in the system.",
]

ROLLOUT = {
    "widths": [2, 2, 4, 4],
    "header": ["Step", "Duration", "Scope", "Exit condition"],
    "rows": [
        ["1. Holdover test", "One afternoon", "One logger in one real fridge, unplugged for three hours", "If measured warming rates differ from our starting values by more than about double, rebuild the model before going further"],
        ["2. Single clinic", "Two weeks", "One ESP32 + TMP117 node in one clinic", "Forecast accuracy check turns from skip to a result; completeness at least 98%"],
        ["3. District pilot", "Three months", "10 to 20 fridges in one district; preferred Northern Cape", "Pilot KPIs met; login, roles and Ed25519 in place; user acceptance measured"],
        ["4. Provincial rollout", "12 months+", "All facilities in a province", "SAHPRA opinion received; stock-system integration live; PostgreSQL"],
    ],
}

UNIT_ECONOMICS = {
    "widths": [5, 2, 3],
    "header": ["Item", "Amount (R)", "Basis"],
    "rows": [
        ["Once-off per monitored fridge", "1,500", "Proposed pilot price"],
        ["of which components", "400 to 800", "Bill of materials"],
        ["of which assembly, calibration and test", "about 250", "Labour estimate"],
        ["of which installation and travel share", "about 200", "Estimate for a clustered district"],
        ["Monthly per fridge (software, support, updates)", "150", "Proposed pilot price"],
        ["Licence fee during the pilot", "0", ""],
        ["**Five-year cost per fridge**", "**10,500**", "1,500 + 60 months x 150"],
        ["Cloud or per-message fees", "0", "Runs on one district computer, offline"],
    ],
}

PILOT_BUDGET = {
    "widths": [5, 2, 3],
    "header": ["Item", "Estimate (R)", "Notes"],
    "rows": [
        ["50 calibrated probe nodes (20 installed, spares, test units)", "40,000", "At upper component cost"],
        ["Reference logger and calibration equipment", "15,000", ""],
        ["District computer", "15,000", "If the district cannot provide one"],
        ["Mobile data routers and three months of data", "22,000", "Where clinic Wi-Fi is not available"],
        ["Travel, installation and on-site training (Northern Cape)", "40,000", ""],
        ["Regulatory advice for the SAHPRA opinion", "30,000", ""],
        ["Independent security review", "40,000", ""],
        ["POPIA and legal review", "10,000", ""],
        ["Contingency (10%)", "21,200", ""],
        ["**Total**", "**233,200**", "Planning estimate, not quotes"],
    ],
}

INTERFACES = {
    "widths": [3, 2, 5],
    "header": ["Interface", "Status", "Detail"],
    "rows": [
        ["REST API (JSON)", "Built", "72 documented endpoints for every function"],
        ["MQTT sensor ingest", "Built", "Per-device topics, TLS"],
        ["HTTP sensor ingest and logger CSV import", "Built", "Lets existing loggers feed the system"],
        ["Traccar vehicle positions", "Built", "Direct from phones or by polling an existing Traccar server"],
        ["SAWS warnings (AfriGIS API)", "Built, live verification pending", "OAuth2; feed and 31-day history"],
        ["Weather forecasts (OpenWeatherMap, Open-Meteo)", "Built", "With labelled fallback"],
        ["Stock disposition message for SVS / RxSolution", "Message built, not connected", "Needs a provincial test instance"],
        ["HL7 FHIR resources", "Planned", "Device, Observation, SupplyDelivery"],
        ["District health information system indicators", "Planned", "Monthly excursions, doses at risk, completeness"],
    ],
}

WORKFLOW_CHANGE = {
    "widths": [2, 4, 4],
    "header": ["Role", "Today", "With ColdProof SA"],
    "rows": [
        ["Facility nurse", "Reads the fridge thermometer twice a day and writes it on a paper chart", "Checks a screen that says which fridge to deal with first and how long it has"],
        ["District pharmacist", "Hears about problems after stock is lost", "Plans stock moves from a ranked list, with departure times checked against weather warnings"],
        ["Depot", "Paper dispatch note", "Seals a signed custody record; the clinic countersigns on arrival"],
        ["Quality manager", "Relies on one person's note to justify a discard", "Has a verifiable certificate with the full temperature history"],
    ],
}

PARTNERS = {
    "widths": [3, 2, 5],
    "header": ["Organisation", "Relationship", "Role"],
    "rows": [
        ["mLab Northern Cape (Galeshewe, Kimberley)", "Current: incubation and mentorship", "Business development mentorship; link to Northern Cape pilot"],
        ["South African Weather Service via AfriGIS", "Supplier (data access)", "Official severe weather warnings"],
        ["OpenStreetMap, Humanitarian Data Exchange", "Open data", "National road network, health facility register"],
        ["OpenWeatherMap, Open-Meteo", "Supplier (data access)", "Weather forecasts"],
        ["Traccar", "Open-source software", "Vehicle tracking"],
        ["Provincial Department of Health", "Sought", "Host a district pilot"],
        ["University research group", "Sought", "Independent validation study"],
        ["Electronics contract manufacturer", "Sought", "Hardware at district scale"],
        ["Regulatory adviser", "Sought", "SAHPRA opinion"],
        ["Cold-chain equipment suppliers, NGOs", "Sought", "Distribution and installation"],
    ],
}

INFRA = {
    "widths": [2, 4, 4],
    "header": ["Where", "Requirement", "Notes"],
    "rows": [
        ["Each fridge or cooler", "One probe node and a power outlet", "Battery keeps it reporting during a power cut"],
        ["Each facility", "Wi-Fi or a small mobile data router", "Readings buffered on the node if the link drops"],
        ["District or depot", "One computer: modern processor, 8 GB memory or more, 10 GB disk, Windows or Linux", "National road map uses about 2.5 GB of memory"],
        ["District or depot", "Internet optional", "Needed for forecasts, warnings and remote support"],
        ["Province (later)", "PostgreSQL server", "Same schema; one database for many districts"],
    ],
}

STAFFING = {
    "widths": [3, 3, 4],
    "header": ["Role", "Time", "Notes"],
    "rows": [
        ["Facility nurse or pharmacy assistant", "About 5 minutes, twice a day", "Replaces most paper chart time"],
        ["District pharmacist", "About 30 minutes a day", "Priority review and stock moves"],
        ["Depot staff", "A few minutes per consignment", "Create, seal and hand over the custody record"],
        ["Facility champion", "As needed", "First-line support"],
        ["Tech Trail support technician (growth)", "One per 150 to 200 fridges", "Installation, swaps, level 3 support"],
        ["Clinical pharmacist adviser (growth)", "Part-time", "Clinical safety sign-off"],
    ],
}

DIFFERENTIATION = {
    "widths": [3, 3, 3, 3],
    "header": ["Capability", "Paper chart", "Typical alarm monitor", "ColdProof SA"],
    "rows": [
        ["Tells you something is wrong", "Twice a day at best", "When the limit is crossed", "Before the limit is crossed"],
        ["Says how long each fridge has", "No", "No", "Yes, with an uncertainty band"],
        ["Learns each fridge's behaviour", "No", "No", "Yes (digital twin)"],
        ["Detects freezing reliably", "Rarely", "If configured", "Yes, and refuses to certify with a sensor that cannot read below 0 °C"],
        ["Judges a mixed load by product", "No", "No", "Yes, names the weakest product"],
        ["Plans departures against weather", "No", "No", "Yes, including SAWS warnings"],
        ["Tamper-evident evidence", "No", "Logs, usually single-party", "Two-signature certificate"],
        ["Works offline on one computer", "Yes", "Often needs cloud", "Yes"],
    ],
}

SEGMENTS = {
    "widths": [2, 4, 4],
    "header": ["Segment", "Who", "Why they buy"],
    "rows": [
        ["Primary", "Provincial Departments of Health (pharmaceutical services, EPI units), starting with rural districts", "Fewer lost doses, defensible stock decisions, visibility where power and connectivity are poor"],
        ["Secondary", "NGOs and donor-funded immunisation and outreach programmes", "Proof that stock stayed cold"],
        ["Adjacent", "Blood services; insulin, oxytocin and other temperature-sensitive medicines; private pharmacy chains and wholesalers", "Same engine with new product rules"],
        ["Later", "Neighbouring SADC countries", "Similar conditions; needs a facility list, road extract and weather source"],
    ],
}

IMPROVEMENTS = {
    "widths": [3, 4, 3],
    "header": ["Measure", "Result", "Basis"],
    "rows": [
        ["Warning time before breach", "6.5, 160 and 2,080 minutes for three fridge types in one outage", "Simulation"],
        ["Warming-rate recovery", "Within 2.1% (R² 0.99)", "Synthetic noisy data"],
        ["Twin learning from a wrong start", "1.20 to 0.64 per hour against a true 0.62 in one episode (within 3.1%)", "End-to-end test"],
        ["Departure timing effect", "About 2 °C on six routes; up to 5.7 °C with warnings", "National road graph and forecasts"],
        ["Route choice effect", "0.4%", "Same study"],
        ["Freeze detection", "Flag after 15 min below -0.5 °C; vial monitors detect none", "Model rule"],
        ["Holdover with ice reserve", "2,090 min against 18 min for a simple model", "Model comparison"],
        ["Tamper detection", "Every edited entry and wrong key detected", "Automated tests"],
        ["Probe cost", "R400 to R800 in parts", "Bill of materials"],
    ],
}

KPIS = {
    "widths": [3, 4, 2, 2],
    "header": ["KPI", "Definition", "Target", "Status"],
    "rows": [
        ["Prediction error", "Mean absolute error, predicted against actual, at 30 min and 2 h", "Set after Step 1", "Built in, test data only"],
        ["Prediction bias", "Average signed error", "Close to 0", "Built in, test data only"],
        ["Interval coverage", "Share of outcomes inside the stated 95% range", "About 95%", "Built in, test data only"],
        ["Real-instrument share", "Share of readings from real probes", "100% in pilot", "Built in"],
        ["Service availability", "Monthly uptime", "At least 99.5%", "Pilot"],
        ["Reading completeness", "Received against expected per fridge per day", "At least 98%", "Pilot"],
        ["Silent probe detection", "Time to flag", "Under 30 min", "Pilot"],
        ["Doses discarded for temperature", "Per facility per quarter, against previous year", "Reduction", "Pilot"],
        ["Excursions caught early", "Caught before stock was lost", "Increase", "Pilot"],
        ["Freeze events detected", "Count per quarter", "All", "Pilot"],
        ["Time to action", "Excursion to response", "Reduction", "Pilot"],
        ["Custody completeness", "Movements with a countersigned record", "At least 90%", "Pilot"],
        ["Staff time on temperature recording", "Minutes per week", "Reduction", "Pilot"],
        ["System Usability Scale", "Standard 10-question score", "Above 70", "Pilot"],
    ],
}

STUDIES = {
    "widths": [3, 2, 5],
    "header": ["Study", "Status", "Result"],
    "rows": [
        ["System validation suite (20 checks)", "Done, internal, unpublished", "19 pass, 0 fail, 1 skip (needs a probe)"],
        ["Parameter recovery", "Done, internal", "2.1% error, R² 0.99"],
        ["End-to-end calibration", "Done, internal", "1.20 to 0.64 per hour (true 0.62); simulated curve correctly not counted as evidence"],
        ["Departure timing (6 routes, 6 provinces)", "Done, internal", "About 2 °C spread from timing alone"],
        ["Weather warnings (simulated SAWS feed)", "Done, internal", "5 to 12 of 24 slots marked not advised; up to 5.7 °C spread"],
        ["Custody tamper tests", "Done, internal", "All tampering detected or refused"],
        ["Pre-deployment audit", "Done, internal", "22 defects found and fixed"],
        ["Fridge holdover study", "Planned", "Step 1 of the growth plan"],
        ["Single-clinic study (2 weeks)", "Planned", "Scores real predictions"],
        ["District pilot (3 months)", "Planned", "Impact KPIs; ideally led by a university group"],
        ["Usability study", "Planned", "Nurses and pharmacists; SUS and interviews"],
        ["Cost-effectiveness study", "Planned", "Cost per dose saved, break-even, five-year comparison"],
    ],
}

TRAINING = {
    "widths": [3, 2, 5],
    "header": ["Audience", "Length", "Content"],
    "rows": [
        ["Facility nurses and pharmacy assistants", "45 minutes", "Priority screen, colours, what to do in an outage; laminated card"],
        ["District pharmacists", "Half a day", "Stock planning, departure scheduling with warnings, reports"],
        ["Depot staff", "Half a day", "Custody records and certificates"],
        ["Facility champions", "Extra session", "First-line support and probe checks"],
        ["New sites (after the first)", "Varies", "Train-the-trainer by district champions; short screen recordings for refreshers"],
    ],
}

ADVISORY = {
    "widths": [4, 6],
    "header": ["Planned role", "Purpose"],
    "rows": [
        ["Clinical pharmacist (immunisation programme experience)", "Clinical safety sign-off for changes that affect a verdict"],
        ["Cold-chain logistics specialist", "Operational fit and distribution"],
        ["Regulatory and quality adviser", "SAHPRA opinion; ISO 13485 if required"],
        ["Information security adviser", "Security review and POPIA"],
    ],
}

HIRING = {
    "widths": [3, 2, 5],
    "header": ["Hire", "When", "Why"],
    "rows": [
        ["Field support technician", "District pilot", "Installation, swaps, level 3 support in the field"],
        ["Hardware and quality lead", "Before district-scale production", "Contract manufacturer management, calibration records"],
        ["Part-time clinical pharmacist", "District pilot", "Clinical input and sign-off"],
        ["Software engineer", "Provincial rollout", "Reduce single-founder dependency; integration work"],
    ],
}

ROADMAP = {
    "widths": [2, 8],
    "header": ["When", "Milestones"],
    "rows": [
        ["Q4 2026", "Verify SAWS warnings against the live feed; rotate disclosed keys; Step 1 holdover test; register Information Officer; approach pilot districts through mLab Northern Cape"],
        ["Q1 2027", "Step 2 single clinic; user login, roles, HTTPS and Ed25519; request SAHPRA opinion; form advisory board; build pilot batch"],
        ["Q2 to Q3 2027", "Step 3 district pilot (10 to 20 fridges, three months); usability study; independent security review; first hire"],
        ["Q4 2027", "Publish pilot results and cost-effectiveness analysis; first paid support agreement; custom circuit board; select contract manufacturer"],
        ["2028", "Provincial rollout; PostgreSQL; SVS / RxSolution connection; FHIR and district indicators; blood and other medicines"],
        ["2029 onward", "Further provinces; private sector; neighbouring SADC countries"],
    ],
}

GAPS = [
    "Not deployed anywhere; no field uptime or outcome data.",
    "No customers, contracts, revenue or external funding.",
    "Thermal constants are indicative until the Step 1 holdover test.",
    "No user login or role-based access yet; closed network only.",
    "Signatures are symmetric (HMAC); Ed25519 is planned.",
    "SAWS warnings adapter not yet verified against a live response.",
    "Stock-system message built but not connected to a live system.",
    "No regulatory opinion, POPIA registration or independent security review yet.",
    "Single-founder team.",
]


def md_table(t):
    lines = ["| " + " | ".join(t["header"]) + " |",
             "|" + "|".join("---" for _ in t["header"]) + "|"]
    for r in t["rows"]:
        lines.append("| " + " | ".join(str(c).replace("|", "/") for c in r) + " |")
    return "\n".join(lines)
