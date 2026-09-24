# ColdProof SA user manual: Manager

Version 2026-09-24. For facility managers, pharmacists in charge and district
cold chain coordinators. Read the Clinical User manual first; everything in it
applies to you too. About 40 minutes, plus the two training guides.

## What a Manager can do

On top of the Cold Chain Monitor and stock records, a Manager can:

- register, update, take out of service and return appliances;
- run the **Interruption Simulator** (training required first);
- use **Dispatch & Routing** to plan stock moves, give drivers directions and
  issue proof-of-cold certificates (training required first);
- read **Weather & Ambient**.

The left sidebar shows you the estate at a glance: facilities registered,
assets monitored, the road network and the digital twins.

## Signing in with an authenticator app

Managers must use a second factor.

1. The first time you sign in, the platform shows a QR code. Scan it with an
   authenticator app on your phone (Google Authenticator, Microsoft
   Authenticator or similar).
2. Type the six-digit code the app shows, then choose your own password.
3. Every sign-in after that asks for the current six-digit code.

If you lose your phone, ask an Administrator to **Reset authenticator** on the
Users tab. You then set it up again.

## Training gates

The Interruption Simulator and Dispatch & Routing can change what happens to
stock and vehicles. The first time you open either one, the platform asks you
to confirm you have been trained. Each gate links to its training guide:

- ColdProof SA training: Interruption Simulator
- ColdProof SA training: Dispatch & Routing

Read the guide, do the practice runs, then tick the box. Your confirmation is
recorded with the time and the statement version. Your facility should also
keep the signed training record form (see Help & training).

## Registering an appliance

Open **Register or update an appliance** on the Cold Chain Monitor.

1. **Search facility** and choose the **Facility**.
2. Give it an **Asset ID**, for example `JOZ-FRIDGE-04`. Use the facility's own
   naming rule and never reuse an id.
3. **Appliance description**: the make, model and where it stands.
4. **Products this unit may hold**: click each product it is commissioned for.
   At least one is required. The panel below shows each product's storage
   window, freeze point and heat budget.
5. **Type**: domestic refrigerator, ice-lined refrigerator, and so on.
6. **Temperature thresholds**: the appliance's own alarm band. Leave these at
   the product window unless the unit was commissioned with tighter alarms. The
   tighter of the two always governs; you cannot loosen a clinical limit here.
7. **Thermal model**: leave the decay constant and latent reserve at their
   defaults unless you have measured them. The system learns them from real
   outages once a probe is fitted.
8. **Probe fitted**: the sensor model, once one is installed.
9. Press **Register / update**.

Registering an id that already exists updates it and keeps its history.

## Taking an appliance out of service

Open **Decommission or delete an appliance**.

- **Decommission, keep every reading**: the usual choice. Give a reason and
  press **Decommission**. Its history stays in the record and it can be
  restored later with **Restore**.
- **Purge, destroy the record permanently**: Administrators only.

## Approving and reviewing action requests

The **Action Requests** tab shows a red number when requests are waiting for
you. Clinical Users submit two kinds (see the Clinical User manual):

- **Protective actions** were done already to protect the stock. You
  **review** them: check what was done was right, and sign.
- **Executive decisions** have not been done yet. You **approve** or
  **reject** them. Nothing happens to the stock until you approve.

To sign, open the request. Read what the nurse saw and the monitor's readings
saved at that moment (**The monitor at the moment of the request**). Then
choose **Approve** or **Reject**, add a note (required to reject, so the nurse
knows what to do instead), type the **current code from your authenticator
app**, and press **Sign this decision**. The code is your signature.

Rules the platform enforces:

- You cannot sign your own request. Another Manager or an Administrator must.
- A wrong code signs nothing, and the failed attempt is written to the audit
  trail. Five wrong codes in a row lock your account for 15 minutes, the same
  as five wrong passwords, and sign you out.
- Each signature covers a fingerprint of the request. If the stored request is
  ever changed afterwards, the page says the signature no longer verifies.
- An approved discard, transfer or return is used once: the stock removal that
  quotes its number marks it as carried out.
- An approval covers what was asked for: the batch named on the request, and
  no more than the number of doses on it. If the request names neither, it
  covers any batch in that appliance. So when you approve, check the batch and
  the number; ask the nurse to submit a corrected request if either is wrong.
- Only the person who asked, or a Manager, can quote the approval. A colleague
  on the next shift asks you to record it, or submits their own request.

Managers can record a discard, transfer or return directly, on their own
authority; it is audited under their name. Quote a request number anyway when
there is one.

**Stock corrections** (fixing a count that was recorded wrongly) are recorded
by Managers only, because they change the record itself. A nurse who finds a
wrong count tells you the batch and the right number.

Print the **Printable form** for the facility's file when your policy needs a
wet signature as well.

## The Interruption Simulator

Answers: if cooling stops now, which appliances breach first, and how many
minutes does each have? Set the expected duration and the cause, press **Run
simulation**, and act on the **Triage** list from the top down. The full guide
is "ColdProof SA training: Interruption Simulator".

## Dispatch & Routing

Plans stock moves by temperature risk, not distance, gives the driver
road-by-road directions, and produces the signed proof-of-cold certificate.
The full guide is "ColdProof SA training: Dispatch & Routing", and
`docs/CERTIFICATE.md` explains the certificate in detail.

## Weather & Ambient

Shows South African Weather Service warnings, the temperature forecast for a
facility, and the ambient temperature along a route. Use it before planning a
trip on a hot day or a cold night. Every figure names the provider that
supplied it.

## Your daily routine

1. Open the Cold Chain Monitor. Deal with any **Act now** card first.
2. Check that every appliance is reporting (the **Reporting** figure).
3. Make sure deliveries and removals from the previous day were recorded.
4. If power is interrupted, run the Interruption Simulator and follow the
   triage order.
5. For any stock move, evaluate the trip on Dispatch & Routing and raise a
   consignment, so the journey is part of the stock's record.

## Where the platform stops

- It does not know about a fridge nobody registered.
- A margin marked **UNCALIBRATED** is a rough guide until the appliance has
  lived through one real outage with a probe fitted.
- A reading marked **SIMULATED** comes from the demonstration feed.
- The platform supports the decision. The provincial policy and the
  pharmacist decide what happens to stock.
