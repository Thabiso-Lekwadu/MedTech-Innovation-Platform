# ColdProof SA user manual: Clinical User

Version 2026-09-24. For nurses, pharmacist assistants and anyone who looks after
a vaccine fridge day to day. About 20 minutes to read.

## What ColdProof SA does for you

ColdProof SA watches the temperature inside each vaccine fridge, works out how
much damage the stock has taken, and tells you which fridge needs attention
first. It also keeps a record of the stock that goes in and comes out, so that
every batch has its own history.

It supports your judgement. It does not replace the provincial cold chain
policy or a pharmacist's decision.

## Signing in

1. Open the address your facility manager gave you (on the clinic computer it
   is usually http://127.0.0.1:8080).
2. Type your username and password and press **Sign in**.
3. The first time, you are given a one-time password. The platform asks you to
   choose your own straight away.

The first time you sign in, the platform shows its **privacy notice**: what it
keeps about you and why. Read it and tick the box to confirm. Two things are
optional and kept only if you agree: your email address and your staff number.
You can change your mind at any time under **My information** (top right),
where you can also see everything the platform keeps about you and download it
as a PDF you can read and print.

Keep your password to yourself. Everything you do is recorded under your name
in the audit trail.

After 15 minutes without activity you are signed out automatically, and after
8 hours in any case. The monitor refreshing itself does not count as activity,
so a screen left open on a shared computer signs itself out. Five wrong passwords in a row lock the account for 15
minutes; ask your facility manager if you need it unlocked sooner.

## What you can see

As a Clinical User you have three tabs: the **Cold Chain Monitor**, **AI
Advisory** and **Action Requests**. The left side
of the screen says **Service online** when everything is working. If it ever
says **Service offline**, tell your facility manager.

## Reading the Cold Chain Monitor

The page refreshes itself every few seconds. You do not need to reload it.

**The red or yellow banner at the top** summarises what needs action now, for
example "2 appliance(s) need action now, 1 more at risk, 100 doses exposed".

**The row of figures** shows how many appliances there are, how many are
reporting, how many need action now, how many doses are exposed, and how many
are marked for discard.

**Order by** lets you sort the appliances by **Priority** (most urgent first,
the default) or by **Facility**.

**Each appliance card** shows:

- A tag such as **Act now**, **At risk** or **Watch**, with its place in the
  priority order, and one sentence saying why.
- **Temperature**: the latest probe reading, and whether it is in range.
- **MKT** (mean kinetic temperature): one number that sums up the heat the
  stock has been through. It is higher than the average whenever there were
  warm spells, because warm spells do more damage than cool ones.
- **Heat budget used**: how much of the vaccine's heat allowance has been used.
  At 100% the vial monitor on the vial would reach its discard point.
- **Time allowance used** (blood only, in place of the heat budget): red cells
  may spend only 30 minutes in total above 6 °C, and must never go above
  10 °C. This shows how much of those 30 minutes is used. Any time above 6 °C
  puts the blood on REVIEW; tell the blood bank or your facility manager.
- **Margin if cooling stops**: how long before the fridge would cross a limit
  if the power went off now. "holds" means it would stay inside its limits.
- A coloured line chart of the probe temperature, with the upper and lower
  limits as dashed lines. Hover over the chart to see the exact value at any
  moment. Drag across it to zoom in; double-click to zoom out.

**Words to watch for on a card:**

- **USABLE**, **REVIEW** or **DISCARD** is the verdict on the stock.
- **SIMULATED** or **Simulated feed** means the reading came from the
  demonstration feed, not a real probe. It proves nothing about a real fridge.
- **OUT OF RANGE** means the fridge is outside its limits right now.
- **Freeze excursion** means the stock was below freezing long enough to be
  damaged. For freeze-sensitive vaccines (hexavalent, hepatitis B, PCV, HPV)
  this cannot be undone, and the vials look normal afterwards.

Click an appliance's name to open its own page with the full record.

## Recording stock going in

Open **Stock in and out** under the appliance cards.

1. Choose the **Appliance**.
2. Press **Put stock in**.
3. Choose the **Product**, then whether you are counting **Vials** or
   **Doses**, and the **Quantity**.
4. Type the **Lot number** and **Expiry date** from the box.
5. **Packaging**: leave it as it is unless you know better. It tells the system
   how quickly the vials follow the fridge temperature.
6. **Temperature on arrival**: only if you measured it. Tick the box beside it
   only if you did.
7. **Arrived on consignment**: if the delivery came with a ColdProof
   consignment number, type it here. The journey's temperature history then
   carries into the batch.
8. **Heat budget already used on arrival**: leave at 0 unless the delivery
   paperwork says otherwise.
9. Press **Record delivery**.

The monitor updates at once, and the new batch has its own history from now
on. It does not inherit heat damage the fridge's older stock went through.

## Recording stock going out

1. In **Stock in and out**, choose the appliance and press **Take stock out**.
2. Choose the **Batch**.
3. Choose **Why**: used, discarded, transferred or returned. (A **correction**
   to a wrong count is recorded by your facility manager: tell them the batch
   and the right number.)
4. Type the **Doses taken out**, and a note if it helps.
5. For discarded, transferred or returned, type the **Approved request number**
   (see Action requests below). The approval covers the batch and the number of
   doses on your request, so enter that batch and no more than that number.
6. Press **Record removal**.

## "What should I do?": the AI Advisory tab

Every appliance card has a **What should I do?** button. It opens the AI
Advisory tab for that appliance, which shows:

- **What to do now**: numbered steps, worked out from the engine's own verdict
  on the appliance. They are the same whether or not a language model is
  installed.
- **Record it or ask for a decision**: the actions that fit the situation, each
  marked either **do now, review after** or **needs approval first**, with a
  button to record or request it.
- **Explain it in plain language**: press the button for a short written
  explanation of the numbers. It explains; it never decides.

## Action requests: protect first, then record; decide only with approval

There are two kinds of action.

**Protective actions** protect the stock and are done straight away: moving
stock to a packed cooler box, quarantining stock (setting it aside, labelled,
not used), preparing backup cooling, reporting a faulty fridge. **Never wait
for anyone's approval to protect stock.** Do it, then record it: press
**Record this action** (or **New action request** on the Action Requests tab),
describe what you saw and did, tick "I have done this, or am doing it now" and
press **Submit**. A Manager reviews and signs it afterwards.

**Executive decisions** change what happens to the stock or the fridge:
discarding stock, using stock marked REVIEW, transferring it to another
facility, returning it to the depot, taking a fridge out of service. For these:

1. Press **Request approval** (or choose the action on a new request).
2. Describe what you saw and why, and submit. You get a number like
   **AR-2026-0001**. The monitor's readings at that moment are saved with it.
3. **Do not carry it out yet.** The request shows "Awaiting approval".
4. A Manager approves or rejects it, signing with their authenticator code.
   If rejected, their reason is shown; do what it says instead.
5. Once approved, carry it out. When you record the stock removal (above), type
   the request number in **Approved request number**. That links the two and
   marks the request as carried out.

The platform will not let you record stock as **discarded**, **transferred** or
**returned** without an approved request number. **Used** does not need one.
Name the batch and the number of doses on the request when you know them: the
approval then covers exactly that.

**Printable form** on each request gives a paper copy with signature lines for
the facility's file. If the platform is down, use the paper **Action request
form** from Help & training, and enter it on the platform when it is back.

## What to do when the monitor warns you

- **Act now**: press **What should I do?** on the card and follow the steps.
  Tell your facility manager immediately. Keep the fridge door shut unless you
  are moving stock out. If you move stock to a cooler box, record it as a
  protective action.
- **At risk**: tell your facility manager and check the fridge.
- **OUT OF RANGE, too cold**: check the thermostat and whether anything is
  blocking the vents. Do not use freeze-sensitive stock until a pharmacist has
  decided.
- **Service offline**: the monitor cannot see the fridges. Use the manual
  temperature log and tell your facility manager.

## Good habits

- Never type a patient's name, an ID number or anyone's health information into
  a note or a request. The platform does not need them and will refuse an ID
  number.

- Open the fridge door as little as possible. Every opening lets warm air in.
- Record every delivery and every removal on the day it happens.
- Never type someone else's username, and sign out when you leave the
  computer (**Sign out**, top right).

## If something does not look right

Write down the appliance name, the time and what you saw, and tell your
facility manager. The audit trail keeps a record of every screen opened and
every change made, which helps them find out what happened.
