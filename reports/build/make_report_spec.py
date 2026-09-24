"""Comprehensive application report: docx spec for build_docx.js."""
import json
import sys

import growth_data as g

B = []
h1 = lambda t: B.append(["h1", t])
h2 = lambda t: B.append(["h2", t])
h3 = lambda t: B.append(["h3", t])
p = lambda t: B.append(["p", t])
bl = lambda xs: B.append(["bullets", xs])
nl = lambda xs: B.append(["numbered", xs])
tb = lambda t: B.append(["table", t])
co = lambda t: B.append(["callout", t])

B.append(["toc"])

# 1
h1("1. Summary")
p("ColdProof SA is cold-chain software and a low-cost probe for vaccines, blood and other temperature-sensitive medicines in South Africa. It predicts how long each fridge has before its stock is at risk, ranks what to deal with first, plans when and how to move stock (including against official weather warnings), and produces a signed, tamper-evident record of what happened to every consignment.")
p("It is built by Tech Trail Digital Solutions, a Johannesburg company founded by Thabiso Lekwadu, and is supported through incubation and mentorship at mLab Northern Cape.")
co("**Where we are.** ColdProof SA is a working, tested prototype at technology readiness level 4. It is not deployed at any site, has no customers or revenue, and has not been clinically or field validated. It has been self-funded. Many of the items in this report are plans, set out as our growth plan, and every table says which items exist today and which are planned.")
h2("1.1 Status at a glance")
tb(g.STATUS_SUMMARY)
h2("1.2 What we are asking for")
p("Support to move from a tested prototype to field evidence: a real fridge holdover study, a pilot batch of calibrated probes, and a three-month district pilot, together with the regulatory opinion and security review needed before any wider rollout. An indicative pilot budget is in section 11.")
h2("1.3 How to read this report")
p("The sections follow the application form: technical support and security (sections 3 to 8), scalability and health-system integration (9 to 16), innovation and value (17 to 21), clinical utility and usability (22 to 26), and team (27). Section 28 is the growth plan and section 29 lists what is not yet done. Appendix A maps each form question to the section that answers it.")

# 2
h1("2. The problem and our answer")
p("Vaccines lose potency when they get too warm, and many are destroyed outright when they freeze. Frozen vaccine looks normal. In South African public facilities, temperatures are often still written on a paper chart twice a day, fridges run on unreliable power, and a loss is usually found after the fact. When load shedding or a fault cuts power, a nurse has no way of knowing which fridge will fail first or how long there is to act.")
p("Existing alarm products report that a limit has been crossed. By then the damage has started, and the alarm does not say what to do next. They also tend to assume reliable power and connectivity.")
p("ColdProof SA answers the questions staff actually have:")
bl(["Which fridge do I empty first, and how many minutes do I have?",
    "Is this stock still usable, does it need review, or must it be discarded, and why?",
    "If stock has to move, when should it leave and by which road, given the forecast and any weather warnings?",
    "Can we prove later that the stock stayed cold?"])

# 3
h1("3. Full system description")
p("The system has three connected parts: a device layer, an intelligence and decision layer, and a workflow and evidence layer. Everything runs on one ordinary computer and works offline.")
tb(g.COMPONENTS)
h2("3.1 Device")
p("Each fridge or cooler box gets a small probe node: an ESP32 microcontroller with a TMP117 or SHT4x sensor (the prototype uses a DHT22). It sends a timestamped reading every few minutes over MQTT with TLS. When the network drops it stores readings and sends them later with their original timestamps, and each message carries a sequence number so gaps can be found. Vehicles report their position through the free Traccar Client app on the driver's phone.")
h2("3.2 Intelligence and decision support")
bl(["**Digital twin.** Each appliance has its own model of how fast it warms when power is lost. It starts from a published estimate for that type of fridge and updates itself (a Kalman filter on the log of the warming rate) each time it sees an outage or long door opening in its own data. It reports how confident it is, and data marked as simulated can never count as field calibration.",
    "**Storage risk.** A Monte Carlo engine runs many possible outage lengths and ambient temperatures to estimate how many minutes each fridge has before its stock is at risk, with an uncertainty band.",
    "**Priority.** Appliances are ranked into act now (under 30 minutes), at risk (under 90 minutes) and stable. A probe that has gone quiet for 30 minutes moves up, not down.",
    "**Potency.** Every usable, review or discard verdict comes from published science: Arrhenius heat dose against the WHO vaccine vial monitor budgets, mean kinetic temperature (ICH Q1A, USP chapter 1079), a separate freeze rule (15 minutes below minus 0.5 °C) and a time-above-window rule for blood.",
    "**Planning.** Routes on the national road graph are priced by potency loss, not only distance. Departure slots over a 16-day forecast are ranked by peak cargo temperature, and official SAWS warnings (through the AfriGIS API) mark slots as not advised hour by hour.",
    "**Explanation.** An optional local language model writes a plain briefing. It has no role in any verdict."])
h2("3.3 Workflow and evidence")
p("Each consignment gets a custody record. Every event is chained to the previous one with a SHA-256 hash. The depot signs at dispatch and the receiving clinic countersigns on arrival with its own key; only then does the certificate show its verdict. Sealing also produces a stock disposition message shaped for the Stock Visibility System and RxSolution, and a PDF certificate.")
h2("3.4 National coverage")
p("The system already holds all 1,831 facilities in the national register, all nine provinces and the national road network (about 1.62 million nodes and 1.67 million road segments). For example, Auckland Park to Manguzi is 581.7 km by road against 480.5 km in a straight line, and the system plans on the road distance.")

# 4
h1("4. Cybersecurity and data protection")
p("The design principle is to hold as little sensitive data as possible, and to make any change to the records visible. The table shows what is in place today and what will be added before a pilot.")
tb(g.SECURITY_CONTROLS)
h2("4.1 Trust model of the certificate")
p("A certificate is only as good as the keys behind it. The depot and the destination clinic each hold their own key. A delivery can only be confirmed by the destination's key, a wrong key is refused, and a record can only be sealed once. Verification recomputes every hash from what is stored, so an edited entry, a dropped entry or an edited certificate all show as broken. Today the signatures use HMAC-SHA256, which means a verifier must hold the key. Before more than one organisation relies on the certificates we will move to Ed25519 public-key signatures, so anyone can verify without a secret.")

# 5
h1("5. Reliability and performance")
p("There are no field uptime figures because the system is not deployed. The figures below were measured in our test environment, followed by the targets we will measure in the pilot.")
h2("5.1 Measured")
tb(g.MEASURED)
h2("5.2 Built-in resilience")
bl(["Probes buffer readings through network drops and replay them with their original times.",
    "Repeated deliveries of the same reading are recognised and not counted twice.",
    "The database runs in write-ahead logging mode and survives a power cut mid-write.",
    "Custody records and twins survive restarts.",
    "If a weather source is unavailable the system uses a labelled fallback and says so."])
h2("5.3 Pilot targets")
tb(g.PILOT_TARGETS)
p("These figures will be reported monthly to the pilot district.")

# 6
h1("6. Risk management and incident response")
p("Risks are managed in two ways: a risk register reviewed monthly (and quarterly with the planned advisory board), and controls built into the software. The register below is the current version.")
h2("6.1 Risk register")
tb(g.RISKS)
h2("6.2 Severity levels")
tb(g.SEVERITY)
h2("6.3 Incident response steps")
nl(["**Detect** through health checks, stale-feed alerts and user reports.",
    "**Classify** using the severity levels above.",
    "**Contain and communicate.** For Severity 1, tell the facility and district pharmacist within one hour and fall back to the paper temperature chart.",
    "**Recover and verify.** Restore service, then re-run custody verification and the validation suite.",
    "**Review.** Written review within five working days, with a new automated test for the cause."])
p("If personal information is ever compromised, the Information Regulator and affected people will be notified as section 22 of POPIA requires. The process is documented and will run for the first time during the pilot.")

# 7
h1("7. Maintenance and support")
h2("7.1 In place today")
bl(["A full technical manual, run order, plain-English guide and certificate guide.",
    "599 automated tests and an interface harness run before every change.",
    "A one-command credential check that tests every external service and reports exactly what failed.",
    "Built-in health reporting: service state, silent appliances, fallbacks in use.",
    "Reversible data operations: appliances can be retired and restored without losing history; the database is one file that is easy to back up."])
p("Support today is given directly by the founder.")
h2("7.2 Support model (planned)")
tb(g.SUPPORT_LEVELS)
h2("7.3 Maintenance schedule (planned)")
tb(g.MAINTENANCE)
h2("7.4 Release management")
p("Every release passes the full test suite and harness, is installed at one site first, and can be rolled back. A spare-probe pool at district level allows a same-day swap. Once more than one district is live we plan to train a regional technician through the mLab Northern Cape network.")

# 8
h1("8. Regulatory and POPIA compliance")
h2("8.1 Compliance matrix")
tb(g.COMPLIANCE)
h2("8.2 POPIA conditions for lawful processing")
tb(g.POPIA_CONDITIONS)
h2("8.3 Medical device position")
p("The system assesses stored medicine and recommends what to do with that stock. It makes no decision about a patient. Our reading is that this falls outside the definition of a medical device, but that is our view and not a regulator's. We will ask SAHPRA for a formal opinion before deployment. If the product is classed as a device, we will follow SAHPRA's classification guidance and its 2025 guidance on AI and machine-learning enabled devices, which includes an ISO 13485 quality system and an establishment licence under section 22C. Keeping the verdict engine deterministic and separate from the language model was a deliberate choice for that discussion.")

# 9
h1("9. Manufacturing readiness and production capacity")
p("We are not manufacturing yet. The probe node is a working prototype made from standard parts available from South African suppliers, and no custom circuit board is needed for the first batches. The same firmware runs on every node; only the asset name and credentials change.")
h2("9.1 Bill of materials (per node)")
tb(g.BOM)
h2("9.2 Production stages")
tb(g.PRODUCTION)
h2("9.3 Quality steps for every unit")
nl(g.QC_STEPS)
p("Facilities that already own loggers can feed them into the software, so new hardware is not always needed.")

# 10
h1("10. Deployment status and rollout plan")
co("ColdProof SA is not deployed at any site, facility or region.")
p("The demonstration uses simulated fridge readings, clearly labelled as simulated everywhere, attached to real facility records from the national register, such as Jozini Clinic and Manguzi Hospital Clinic in KwaZulu-Natal and the Northern Cape Provincial Depot in Kimberley. No equipment has been installed at these places and they are not involved in the project. They were chosen to show behaviour in hot, rural and power-affected areas. For example, one simulated outage at Jozini gives 6.5, 160 and 2,080 minutes of margin for three different fridge types in the same room.")
h2("10.1 Staged rollout")
tb(g.ROLLOUT)
p("Our preferred pilot location is the Northern Cape, close to mLab Northern Cape in Kimberley.")

# 11
h1("11. Cost per unit and pricing")
co("The prices below are a proposal for the pilot and have not been agreed with any customer.")
h2("11.1 Unit economics")
tb(g.UNIT_ECONOMICS)
h2("11.2 Indicative pilot budget")
tb(g.PILOT_BUDGET)
p("There are no cloud subscriptions or per-message fees, so the running cost stays low and the system keeps working if funding pauses.")

# 12
h1("12. Integration into health systems")
p("ColdProof SA holds no patient data and does not connect to patient records. It connects to the supply-chain and stock systems that manage vaccines and medicines, and to the daily work of the people who look after them.")
h2("12.1 Workflow")
tb(g.WORKFLOW_CHANGE)
h2("12.2 Technical interfaces")
tb(g.INTERFACES)
h2("12.3 Standards")
p("Integration will follow the National Health Normative Standards Framework for Interoperability. We plan to publish HL7 FHIR Device, Observation and SupplyDelivery resources and to send monthly cold-chain indicators (excursions, doses at risk, completeness) to the district health information system. These steps will be agreed with the pilot province.")

# 13
h1("13. Distribution channels and logistics")
p("The main channel is direct sale to provincial Departments of Health through their pharmaceutical services and immunisation programme units, using normal public procurement. Clinics do not buy the system themselves.")
bl(["**Software** is installed on one district or depot computer from a single installer or container image. Updates go out remotely, or by USB where there is no connection.",
    "**Probe nodes** are assembled and calibrated by us and couriered to the district in batches with spares. District staff install them in about 15 minutes per fridge using a printed card and remote support.",
    "**Training** is on site for the first facility in each district, then train-the-trainer."])
p("Today our logistics are what a small company can do directly: in-house assembly, national courier, and remote support from Johannesburg, with a Northern Cape presence through mLab. As we grow we plan to add contract manufacturing and bulk shipping, partnerships with integrators and cold-chain equipment suppliers who already service provincial fridges, NGOs and donor programmes, private pharmacy groups, and later neighbouring SADC countries.")
p("Logistics is also part of the product itself: depots get route and departure planning for their deliveries.")

# 14
h1("14. Strategic partners and ecosystem")
tb(g.PARTNERS)
p("Only mLab Northern Cape is a current collaboration. Data providers are suppliers, not partners. ColdProof SA grew from EcoTransit NC, our cold-chain project for the MICT SETA hackathon.")

# 15
h1("15. Replication in new settings")
bl(["**Configuration, not code.** Facilities, appliances, products, thresholds and weather regions live in one settings file.",
    "**National already.** All nine provinces and the full road network are loaded.",
    "**New products as rules.** Blood is included; insulin or oxytocin can be added as storage rules.",
    "**Appliances calibrate themselves** after their first outages, with no technician visit.",
    "**Low infrastructure.** One ordinary computer, offline, one database file.",
    "**Scale path.** The same schema runs on PostgreSQL for a province or the country."])
p("For other countries the system needs a facility list, a road map extract and a weather source. On the organisational side, replication depends on a deployment playbook written during the pilot, trained district champions, a contract manufacturer and local installation partners, all part of the growth plan.")

# 16
h1("16. Operational requirements")
h2("16.1 Infrastructure")
tb(g.INFRA)
h2("16.2 Staffing")
tb(g.STAFFING)
p("No new posts are needed at facilities. Training takes about 45 minutes for facility staff and half a day for district and depot staff.")

# 17
h1("17. Differentiation and competitive advantage")
tb(g.DIFFERENTIATION)
p("Our advantage is the prediction, learning and evidence layer, built for South African conditions. It can also sit on top of loggers a province already owns. The benefit for the customer is fewer lost doses, faster and clearer decisions during outages, and stock decisions that can be defended in an audit.")

# 18
h1("18. Market positioning and target segments")
p("ColdProof SA is positioned as cold-chain decision and evidence software for the public immunisation system, sold to government and supported locally. We are not trying to be the cheapest logger.")
tb(g.SEGMENTS)
p("Users inside each customer are the nurse at the fridge, the district pharmacist, the depot and the quality manager. The business model is a once-off fee per monitored fridge plus a monthly support fee per fridge, with no per-user licence.")

# 19
h1("19. Traction")
co("No customers, contracts, revenue or deployments yet.")
h2("19.1 Achieved")
bl(["Complete working prototype (TRL 4), built August to September 2026.",
    "National coverage: 1,831 facilities, nine provinces, full road network.",
    "599 automated tests passing, 19 of 20 validation checks passing, 51 audit defects fixed across two audits.",
    "Incubation and mentorship with mLab Northern Cape.",
    "SAWS warnings access through AfriGIS being set up (September 2026).",
    "Origin in EcoTransit NC, pitched at the MICT SETA hackathon."])
h2("19.2 Next milestones")
nl(["One real fridge holdover test.",
    "A letter of intent from a provincial Department of Health or district.",
    "A three-month district pilot with 10 to 20 fridges.",
    "A first paid support agreement."])

# 20
h1("20. Quantified improvements")
p("These come from our own simulations and tests, not from the field.")
tb(g.IMPROVEMENTS)
p("Field measures such as doses saved and staff time will be measured in the pilot against the previous year's records.")

# 21
h1("21. Funding history")
p("ColdProof SA is self-funded. It has received no grants, prizes, loans or equity, and has no investors. Development has been covered by the founder's time and resources through Tech Trail Digital Solutions, using open-source tools and free or low-cost data. mLab Northern Cape provides non-financial support.")
p("We are seeking funding for field validation (holdover study, pilot batch and district pilot), then follow-on funding for the regulatory opinion, security review and the first contract-manufactured batch. After a successful pilot, support agreements provide revenue.")

# 22
h1("22. Key performance indicators")
p("The KPIs are defined and several are built into the software, but none has yet been validated in a live setting.")
tb(g.KPIS)

# 23
h1("23. Evidence of effectiveness and validation studies")
p("All studies so far are internal, unpublished and run on simulated or bench data. There is no clinical or health-system outcome evidence yet.")
tb(g.STUDIES)
p("The one validation check that cannot yet pass needs a real probe in a real fridge. The software already scores every prediction automatically once real data arrives.")

# 24
h1("24. Cost-effectiveness")
p("No field cost-effectiveness study has been done. What we can show is the cost structure (section 11) and how value will be measured.")
bl(["One ice-lined fridge can hold several hundred doses. Preventing one loss of that stock is likely to cover the cost of monitoring the fridge for years.",
    "Freeze damage is currently invisible; preventing it avoids revaccination and outbreak costs, which we have not yet estimated.",
    "Staff time on paper charts goes down.",
    "Warming-rate drift on a twin can flag a failing seal before a loss."])
p("In the pilot we will compare doses discarded, excursions caught and staff time with the previous year, and calculate cost per dose saved and the break-even point using the province's own vaccine prices. We will compare total five-year cost with commercial remote monitoring devices.")

# 25
h1("25. Training")
p("No training has been delivered yet. The written materials exist: a plain-English guide, a walkthrough of every screen, a run order, a certificate guide, and help text inside the dashboard.")
tb(g.TRAINING)
p("Training will be measured through observed task completion and the System Usability Scale. We plan to draw on mLab Northern Cape's experience in digital skills training for sessions in the province.")

# 26
h1("26. Patient and user acceptance and trust")
p("Patients do not use the system and it holds no patient information. Its users are nurses, pharmacists and depot staff. No acceptance evidence has been collected yet.")
bl(["It protects patients indirectly, by making sure the vaccine they receive still works.",
    "Every verdict shows its reason and numbers; simulated data and uncertainty are always shown.",
    "It recommends; a qualified person decides.",
    "Staff are never named in records.",
    "Signed certificates let a clinic show its stock stayed cold."])
p("Planned: user acceptance testing with the System Usability Scale and interviews, tracking how often staff act on or override recommendations and why, community engagement through clinic committees where the province supports it, and reporting results back to the facilities.")

# 27
h1("27. Team and governance")
h2("27.1 Leadership")
p("Thabiso Lekwadu, founder and CEO of Tech Trail Digital Solutions, designed and built the whole system: firmware, data pipeline, models, dashboard, routing and custody records. He has a data science background and leads product, technology, partnerships and support. Tech Trail offers data and AI solutions, web development and hosting, business intelligence, compliance, business systems consulting and branding to South African small businesses and organisations. Earlier work includes EcoTransit NC (MICT SETA hackathon) and a crime hotspot prediction system built with the same pipeline tools.")
p("We have not yet scaled a product to many sites or raised investment.")
h2("27.2 Governance today")
bl(["Every change passes 599 tests and the interface harness before release.",
    "All thresholds and settings are version-controlled.",
    "A written list of open risks and gaps is kept with the project.",
    "The founder will act as Information Officer under POPIA."])
h2("27.3 Planned advisory board")
tb(g.ADVISORY)
h2("27.4 Planned hires")
tb(g.HIRING)
p("A formal quality management system will follow ISO 13485 if the product is classed as a medical device.")

# 28
h1("28. Growth plan")
tb(g.ROADMAP)

# 29
h1("29. What is not yet done")
bl(g.GAPS)
p("We list these so that reviewers can see exactly where the project stands. Each one has a place in the growth plan above.")

# Appendix A
h1("Appendix A. Form questions and where they are answered")
tb({"widths": [7, 3], "header": ["Form question", "Section"], "rows": [
    ["Full system (device, AI, workflow)", "3"],
    ["Cybersecurity and data protection", "4"],
    ["Reliability metrics", "5"],
    ["Risk management and incident response", "6"],
    ["Maintenance and support", "7"],
    ["POPIA and other regulations", "8"],
    ["Manufacturing readiness and capacity", "9"],
    ["Deployed locations", "10"],
    ["Cost per unit or service (ZAR)", "11"],
    ["Integration into health systems", "12"],
    ["Distribution and logistics", "13"],
    ["Strategic partners", "14"],
    ["Replication in new settings", "15"],
    ["Operational requirements", "16"],
    ["Differentiation and competitive advantage", "17"],
    ["Market positioning and segments", "18"],
    ["Traction", "19"],
    ["Quantified improvements", "20"],
    ["Funding history and investors", "21"],
    ["Validated KPIs", "22"],
    ["Initial evidence of effectiveness; validation studies", "23"],
    ["Cost-effectiveness", "24"],
    ["Training programmes", "25"],
    ["Patient acceptance and trust", "26"],
    ["Leadership, governance, track record", "27"],
]})

h1("Appendix B. Sources")
bl(["mLab Northern Cape: mlab.co.za (Northern Cape hub, Galeshewe, Kimberley).",
    "SAHPRA: communication on AI and machine-learning enabled medical devices (2025) and medical device classification guidance, sahpra.org.za.",
    "Protection of Personal Information Act 4 of 2013; Electronic Communications and Transactions Act 25 of 2002.",
    "National Health Normative Standards Framework for Interoperability in eHealth, gov.za.",
    "WHO Performance, Quality and Safety (PQS) specifications for temperature monitoring devices.",
    "ICH Q1A(R2) and USP chapter 1079 on mean kinetic temperature.",
    "AfriGIS weather warnings API documentation (SAWS warnings).",
    "Component prices from South African and international electronics supplier listings, September 2026.",
    "ColdProof SA Technical Architecture Report (18 to 20 September 2026) for all measured results."])

spec = {
    "title": "ColdProof SA",
    "subtitle": "Comprehensive Application Report: current state and growth plan",
    "header": "ColdProof SA | Comprehensive Application Report",
    "meta": [
        ["Prepared by", "Thabiso Lekwadu, Founder, Tech Trail Digital Solutions"],
        ["Supported by", "mLab Northern Cape (incubation and mentorship)"],
        ["Stage", "TRL 4 working prototype; not deployed"],
        ["Date", "September 2026"],
        ["Companion documents", "Application Form Responses; Technical Architecture Report"],
    ],
    "blocks": B,
}
json.dump(spec, open(sys.argv[1], "w"), indent=1)
print(len(B), "blocks")
