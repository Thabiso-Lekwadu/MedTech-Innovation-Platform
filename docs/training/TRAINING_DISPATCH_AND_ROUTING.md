# ColdProof SA training: Dispatch & Routing

Training statement version 2026-10-06. For Managers, before first use of the
Dispatch & Routing tab. About 40 minutes, including the practice runs.

When you finish this guide you tick the box on the training screen. The
platform records that you confirmed it, with the time and this version. It
cannot check that you read it, so the confirmation is yours to make honestly.

## What you will be able to do

1. Plan a stock move from an appliance at risk to a safe destination.
2. Evaluate a trip and read its verdict before the vehicle leaves.
3. Choose a departure time that keeps the cargo coolest.
4. Raise, seal and confirm a consignment, and hand over the certificate.

## 1. What this tab is for

Moving vaccine is the riskiest thing that happens to it. Dispatch & Routing
answers three questions before the vehicle leaves:

- **Will the stock arrive usable?** The engine predicts the cargo temperature
  along the whole route and gives a verdict: usable, review or discard.
- **Which way, and when?** Routes are chosen to keep the cargo cold, not only
  to be short, and departure slots are ranked by predicted cargo temperature.
- **Can we prove it stayed cold?** The custody record and its signed
  certificate travel with the stock.

It supports your judgement. The provincial cold chain policy and the
pharmacist still decide what happens to stock.

## 2. Plan a move from an appliance at risk

At the top, the tab lists the appliances holding stock that should be moved,
most urgent first, with their doses and margin.

1. Press **Plan a move** beside the appliance. The origin, the products and the
   doses are filled in for you.
2. To move stock from an appliance that is not at risk, open **Move stock from
   any appliance**, choose it and press **Plan this move**.
3. **Clear** empties the form.

## 3. Choose the origin and destination

- **Origin**: where the stock is now. Type part of a name in the search box to
  narrow the list.
- **Destination (drop point)**: where it is going. Any facility in the
  country can be chosen. The **origin** starts at the facility this
  installation monitors; a consignment must leave from it or arrive at it.
- **Consignment**: tick the products in the load. The doses box for each
  appears below. The strictest product in the load governs the verdict.

**Nearest reachable drop points**, lower down, finds the closest clinics by
road from the origin when you do not yet know where to take the stock.

## 4. Evaluate the trip

1. **Day of travel** and **Departure hour**: the day the vehicle will drive.
   The SAWS warnings issued for that day on this route are applied to the
   simulation. Leave it on today to plan a departure now.
2. **Expected stop time (hours)**: how long the vehicle will stand still on the
   way, for example loading and a fuel stop.
2. **Cargo**: the container, for example an active refrigerated van or a cooler
   box. It decides how fast the load warms.
3. Press **Evaluate this trip**.

Read the result from the top:

- **Distance**, **Drive time**, **Arrival temp**, **Peak temp** and
  **Disposition** (USABLE, REVIEW or DISCARD).
- **Why each product got its result**: the reasons per product, including any
  SAWS warning for that day and the road estimate. A load that leaves its
  storage window at any point is REVIEW, never USABLE, even if little of its
  heat budget was used.
- **Road quality estimate (from map data)**: a score out of 100 with a
  confidence. It comes from OpenStreetMap map data, which is static: it knows
  nothing about closures, potholes, accidents or traffic. Unknown road surface
  counts against the score, never for it, and a worse road is simulated as
  extra stopped or slow time.
- A yellow **Straight-line estimate** box means the national road network was
  not available and the distance is a flagged estimate, not a road route.
- The **map** colours the route by predicted cargo temperature. **Run the trip**
  moves the vehicle along it.
- The **cargo temperature chart** shows the predicted temperature for every
  hour of the journey against the product's window. Hover to read the values.

If the verdict is REVIEW or DISCARD, do not send the vehicle. Change the cargo
container, the departure time or the destination, and evaluate again.

## 5. Choose when to leave

Open **Plan a future trip** to rank departure slots.

1. **Days ahead to consider**, **Slot size (hours)**, **Earliest departure
   hour** and **Latest departure hour** set the window.
2. Press **Rank departure slots**.

The slots are listed coolest-cargo first, using the weather forecast along the
route. The panel says which forecast it used and shows any South African
Weather Service warnings on the route. **Compare every condition side by side**
shows how the ranking changes on a hotter or cooler day.

On a hot day, leaving early in the morning often matters more than the road
you take.

## 6. The proof-of-cold record

This part produces the signed certificate. The full explanation is in
`docs/CERTIFICATE.md`, "Quick start". In short:

1. **Raise a consignment**: type a **Consignment ID** and your **Handler
   reference** (a staff number; it is stored scrambled, never as a name).
2. **Add an event**: choose `leg_summary` and press **Append**. That puts the
   evaluated trip into the record. Add `excursion` or `intervention` only if
   something actually happened.
3. **Seal at dispatch**: the panel shows the **Simulated risk before
   dispatch** for this consignment's own origin and destination. It must have
   been evaluated first. A DISCARD result cannot be sealed; a REVIEW result
   needs the box confirming the pharmacist was consulted. Sealing writes the
   risk you saw into the record (`risk_assessment`), then closes it and signs
   it with the depot key. The certificate is now provisional.
4. **Tracker** (optional): type the id of the tracker carrying the load and
   press **Assign tracker**. The Weather tab then shows the warnings for each
   place it passes.
5. **At the receiving facility**: the **receiving facility's Manager** (a
   Manager whose home facility is the destination, and not the person who
   sealed it) opens the consignment, types the facility's **Receiving
   facility key** and the current code from their **authenticator app**, and
   presses **Sign and confirm delivery**. The certificate becomes final.
6. **Verify**, then download the certificate as PDF (to read) and JSON (the
   file a verifier checks).

The step-by-step version for staff is "Guide: sending a consignment and
signing for it" in Help & training.

When the stock arrives, the clinic types the consignment ID into **Arrived on
consignment** as they record the delivery on the Cold Chain Monitor. The
journey's temperature history then becomes part of the batch's record.

## 7. When to trust the result less

- **Straight-line estimate**: no road network. Distances and times are rough.
- **UNCALIBRATED** or **assumed** parameters: the cargo model uses indicative
  values, not measurements of your container.
- **Demonstration key**: a certificate sealed with the demonstration key proves
  nothing. The System tab says whether a real key is set.
- A forecast is a forecast. Watch the weather on the day.

## 8. Practice before you confirm

With the demonstration estate loaded:

1. Press **Plan a move** on the top appliance. Evaluate the trip with an active
   refrigerated van, then with a cooler box. What changed?
2. Rank departure slots for the same trip. Which hour is coolest?
3. Raise a practice consignment, append a `leg_summary`, seal it, confirm it
   at the destination and verify it.

## 9. Check your understanding

1. The verdict says REVIEW. Do you send the vehicle?
2. The yellow box says Straight-line estimate. Is the distance a real road
   distance?
3. Why does a provisional certificate not show the verdict?
4. Where does the clinic type the consignment ID when the stock arrives?

**Answers:** (1) No. Change the container, the time or the destination and
evaluate again, and involve the pharmacist. (2) No; the route is an estimate,
not a road. (3) Because nobody has confirmed receiving the stock yet, and a
verdict is what people act on. (4) In **Arrived on consignment**, under Stock in
and out on the Cold Chain Monitor.

## 10. Confirming your training

Open Dispatch & Routing. The platform shows the training statement. Tick the
box to confirm you have completed this training and understand that the tab
supports your judgement and does not replace provincial policy or a
pharmacist's decision. The confirmation is written to the audit trail with your
name, the time and statement version 2026-10-06.
