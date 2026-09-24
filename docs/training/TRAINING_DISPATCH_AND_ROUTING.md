# ColdProof SA training: Dispatch & Routing

Training statement version 2026-09-24. For Managers, before first use of the
Dispatch & Routing tab. About 40 minutes, including the practice runs.

When you finish this guide you tick the box on the training screen. The
platform records that you confirmed it, with the time and this version. It
cannot check that you read it, so the confirmation is yours to make honestly.

## What you will be able to do

1. Plan a stock move from an appliance at risk to a safe destination.
2. Evaluate a trip and read its verdict before the vehicle leaves.
3. Give the driver road-by-road directions.
4. Choose a departure time that keeps the cargo coolest.
5. Raise, seal and confirm a consignment, and hand over the certificate.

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
- **Destination (drop point)**: where it is going. Any facility in the national
  register can be chosen.
- **Consignment**: tick the products in the load. The doses box for each
  appears below. The strictest product in the load governs the verdict.

**Nearest reachable drop points**, lower down, finds the closest clinics by
road from the origin when you do not yet know where to take the stock.

## 4. Evaluate the trip

1. **Expected stop time (hours)**: how long the vehicle will stand still on the
   way, for example loading and a fuel stop.
2. **Cargo**: the container, for example an active refrigerated van or a cooler
   box. It decides how fast the load warms.
3. Press **Evaluate this trip**.

Read the result from the top:

- **Distance**, **Drive time**, **Arrival temp**, **Peak temp** and
  **Disposition** (USABLE, REVIEW or DISCARD).
- A yellow **Straight-line estimate** box means the national road network was
  not available and the distance is a flagged estimate. Do not give a driver
  directions from a straight-line estimate.
- The **map** colours the route by predicted cargo temperature. **Run the trip**
  moves the vehicle along it.
- The **cargo temperature chart** shows the predicted temperature for every
  hour of the journey against the product's window. Hover to read the values.

If the verdict is REVIEW or DISCARD, do not send the vehicle. Change the cargo
container, the departure time or the destination, and evaluate again.

## 5. Directions for the driver

Below the map, **Directions for the driver** lists the route one road at a
time, in the order the driver meets them, with the distance on each road and
the running total. Stretches under 300 metres are folded into the road before
them, so the list stays readable.

Press **Open printable directions** for a clean page to print or send to the
driver.

A stretch the map data does not name is shown as **unnamed road**. The system
never guesses a name, because directions that name the wrong road are worse
than directions that admit they do not know.

## 6. Choose when to leave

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

## 7. The proof-of-cold record

This part produces the signed certificate. The full explanation is in
`docs/CERTIFICATE.md`, "Quick start". In short:

1. **Raise a consignment**: type a **Consignment ID** and your **Handler
   reference** (a staff number; it is stored scrambled, never as a name).
2. **Add an event**: choose `leg_summary` and press **Append**. That puts the
   evaluated trip into the record. Add `excursion` or `intervention` only if
   something actually happened.
3. **Seal at dispatch**: check **Consigned to** names the destination, then
   seal. The record is closed and signed by the depot. The certificate is now
   provisional: it shows the journey but not the verdict.
4. **At the receiving clinic**: **Confirm at facility**, paste the clinic's
   **Receiving facility key**, type **Received by**, and press **Confirm
   delivery**. The certificate becomes final and shows the verdict.
5. **Verify**, then download the certificate as PDF (to read) and JSON (the
   file a verifier checks).

When the stock arrives, the clinic types the consignment ID into **Arrived on
consignment** as they record the delivery on the Cold Chain Monitor. The
journey's temperature history then becomes part of the batch's record.

## 8. When to trust the result less

- **Straight-line estimate**: no road network. Distances and times are rough.
- **UNCALIBRATED** or **assumed** parameters: the cargo model uses indicative
  values, not measurements of your container.
- **Demonstration key**: a certificate sealed with the demonstration key proves
  nothing. The System tab says whether a real key is set.
- A forecast is a forecast. Watch the weather on the day.

## 9. Practice before you confirm

With the demonstration estate loaded:

1. Press **Plan a move** on the top appliance. Evaluate the trip with an active
   refrigerated van, then with a cooler box. What changed?
2. Rank departure slots for the same trip. Which hour is coolest?
3. Open the printable directions and read them as a driver would.
4. Raise a practice consignment, append a `leg_summary`, seal it, confirm it
   at the destination and verify it.

## 10. Check your understanding

1. The verdict says REVIEW. Do you send the vehicle?
2. The yellow box says Straight-line estimate. Can you give the driver
   directions?
3. Why does a provisional certificate not show the verdict?
4. Where does the clinic type the consignment ID when the stock arrives?
5. Directions show "unnamed road" for 2 km. What does that mean?

**Answers:** (1) No. Change the container, the time or the destination and
evaluate again, and involve the pharmacist. (2) No; the route is an estimate,
not a road. (3) Because nobody has confirmed receiving the stock yet, and a
verdict is what people act on. (4) In **Arrived on consignment**, under Stock in
and out on the Cold Chain Monitor. (5) The map data has no name for that
stretch; the system does not guess one.

## 11. Confirming your training

Open Dispatch & Routing. The platform shows the training statement. Tick the
box to confirm you have completed this training and understand that the tab
supports your judgement and does not replace provincial policy or a
pharmacist's decision. The confirmation is written to the audit trail with your
name, the time and statement version 2026-09-24.
