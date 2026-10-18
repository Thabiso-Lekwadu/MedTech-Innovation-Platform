# ColdProof SA guide: sending a consignment and signing for it

Version 2026-10-06. For the staff who send stock (the dispatching Manager)
and the staff who receive it (the receiving facility's Manager). No technical
knowledge is needed. About 15 minutes to read.

## Who does what

| Step | Who | Where in ColdProof |
|---|---|---|
| Set the hospital this system monitors (once) | System Administrator | System tab |
| Say which facility each Manager runs (once per person) | System Administrator | Users tab |
| Plan the trip and check the risk | Dispatching Manager | Dispatch & Routing |
| Raise the consignment | Dispatching Manager | Dispatch & Routing, Proof of cold |
| Seal it when the vehicle leaves | Dispatching Manager | Dispatch & Routing, Proof of cold |
| Say which tracker is carrying it (if there is one) | Dispatching Manager | Dispatch & Routing, Proof of cold |
| Watch the weather on the way | Either Manager | Weather & Ambient |
| Sign for it on arrival | **Receiving facility Manager** | Dispatch & Routing, Proof of cold |

Only the Manager of the facility that receives the stock can sign for it, and
not the person who sealed it. Two different people, two signatures.

Each ColdProof installation monitors **one** hospital, clinic or depot, set
when the system is configured. You see only that facility's fridges, stock
and consignments (the ones leaving from it or arriving at it), never another
hospital's. You can send stock to **any facility in the country**.

## Before you start (one time only)

1. You need a Manager account with an authenticator app on your phone (see
   the Manager manual).
2. The administrator must have set your **home facility** on the Users tab.
   That is what tells ColdProof you are the Manager of that facility.
3. The first time you open Dispatch & Routing, read the training guide and
   tick the box.

## Part 1. Sending stock (dispatching Manager)

### 1. Plan the trip

1. Open **Dispatch & Routing**.
2. The **Origin** is already set to your facility. Choose the **Destination**:
   any clinic, hospital or depot in the country. Type part of its name in the
   search box.
3. Under **Consignment**, tick each product in the load and type the doses.
4. Under **Trip evaluation**:
   - **Day of travel**: the day the vehicle will drive. Leave it on today if
     it leaves now.
   - **Departure hour**: for a later day, the hour it will leave.
   - **Expected stop time**: how long the vehicle will stand still on the way.
   - **Cargo**: refrigerated van or cooler box.
5. Press **Evaluate this trip**.

### 2. Read the result

- **Disposition** for the whole load: USABLE, REVIEW or DISCARD.
- **Why each product got its result**: open it. It lists, for every product,
  the reasons, for example a SAWS heat warning on that day or a long stretch
  of road with unknown surface.
- **SAWS warnings on this route that day**: any weather warning the national
  weather service has issued for the places on the route on the day you
  chose. If it says SAWS has *not issued warnings that far ahead yet*, that
  does not mean the day is safe. Check again closer to the day.
- **Road quality estimate (from map data)**: a score out of 100 from map
  data. Map data does **not** know about road closures, potholes, accidents,
  roadworks or traffic. Treat it as a rough guide only.

If the result is **DISCARD**, do not send the stock. Change the day, the time
or the cargo container and evaluate again. If it is **REVIEW**, speak to the
pharmacist before you go any further.

### 3. Raise the consignment

1. Scroll down to **Proof of cold, the custody record**.
2. Type a **Consignment ID** (the suggested one is fine) and your **Handler
   reference** (your staff number; it is stored scrambled, never as a name).
3. Press **Raise a consignment**.

### 4. Seal it when the vehicle leaves

1. Under **Simulated risk before dispatch**, check the result shown. It must
   be the trip you just evaluated, for the same origin and destination. If it
   says *Not evaluated yet*, go back to step 1.
2. If the result is REVIEW, tick **The pharmacist has been consulted**.
3. Press **Seal at dispatch**. The risk you saw is written into the record,
   and the record is closed and signed by the depot.

ColdProof will not let you seal a load the simulation says is DISCARD.

### 5. Say which tracker is carrying it (optional)

If the vehicle or driver's phone has a tracker, type its id in **Tracker
carrying it** and press **Assign tracker**. The Weather tab can then show the
warnings for each place the consignment passes.

## Part 2. Watching the journey (either Manager)

1. Open **Weather & Ambient**. It starts at your own facility.
2. Change **Day** to see the warnings SAWS has issued for another day.
3. Under **Consignments en route**, choose the consignment.
   - *No tracker assigned*: nobody has entered a tracker on the consignment.
   - *No tracker data yet*: a tracker is assigned, but no position has
     arrived since the consignment was raised.
   - Otherwise you see each place the vehicle passed and any warnings there.

## Part 3. Receiving stock (receiving facility Manager)

When the vehicle arrives:

1. Check the stock physically, as your facility's policy says.
2. Open **Dispatch & Routing**, go to **Proof of cold**, choose the
   consignment under **Open an existing consignment** and press **Open**.
3. Under **Sign for the delivery**:
   - **Receiving facility key**: the key your facility was given. Your
     administrator knows where it is kept.
   - **Your authenticator code**: the six-digit code from the app on your
     phone. This code is your signature.
4. Press **Sign and confirm delivery**.

The page then says **Delivered and confirmed**, and the certificate shows its
verdict. Press **Download the certificate (PDF)** for your file.

If ColdProof refuses, it says why:

| Message | What to do |
|---|---|
| *Only the Manager of … can sign for this delivery* | The consignment is going to another facility, or your home facility is not set. Ask your administrator. |
| *You sealed this consignment* | Another Manager at the receiving facility must sign. |
| *That code did not match* | Type the current code from your app. Five wrong codes lock your account for 15 minutes. |
| *That is not the receiving key for …* | The facility key is wrong. Nothing was signed; try again with the right key. |

Then record the stock in on the **Cold Chain Monitor** and type the
consignment ID in **Arrived on consignment**, as before.

## When the receiving facility is another hospital

The record of a consignment lives on the installation that sent it. So the
receiving facility's Manager signs **on the sending installation**: they need
an account there (the sending administrator creates it, and sets their home
facility to the receiving facility). Until hospitals share one central
system, that is how a delivery between two hospitals is signed.

## Open decisions for the organisation

- Where each facility's receiving key is kept, and who holds it.
- Whether a REVIEW result needs a written pharmacist decision (the system
  records only that the box was ticked).
- Whether an Administrator may ever sign a delivery when a facility has no
  Manager on duty. At present they cannot.
- How receiving Managers at other hospitals get accounts on a sending
  installation, until a central system exists.
