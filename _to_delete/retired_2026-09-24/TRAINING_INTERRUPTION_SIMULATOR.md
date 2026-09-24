# ColdProof SA training: Interruption Simulator

Training statement version 2026-09-24. For Managers, before first use of the
Interruption Simulator tab. About 30 minutes, including the practice runs.

When you finish this guide you tick the box on the training screen. The
platform records that you confirmed it, with the time and this version. It
cannot check that you read it, so the confirmation is yours to make honestly.

## What you will be able to do

1. Say in one sentence what the simulator answers, and what it does not.
2. Set up a run that matches the interruption you are actually facing.
3. Read the triage list and act on it in the right order.
4. Tell a likely breach from a severe one, and know why both matter.
5. Recognise when a result rests on assumed numbers rather than measured ones.

## 1. What the simulator answers

**The question:** if cooling stops now, which appliances will cross their
temperature limit before it comes back, and how many minutes does each one
have?

A threshold alarm cannot answer that. It only tells you a fridge is already
too warm. The simulator uses each appliance's own thermal behaviour (how fast
it warms when the power goes, and how much ice lining it has) to say what will
happen before it happens.

**What it is not:**

- It is not a measurement. It is a simulation run against your real
  appliances. The Cold Chain Monitor shows what is actually happening.
- It does not decide what happens to stock. It supports your judgement. The
  provincial cold chain policy and the pharmacist's decision still apply.
- It does not know when the power will really come back. You tell it what you
  expect, and it shows what happens across the realistic range around that.

## 2. Why the cause of the interruption matters

Two interruptions with the same expected length can carry very different risk.

- **Eskom load reduction (published window).** Announced in advance and kept
  to closely. If it says two hours, it is almost always two hours.
- **Planned municipal maintenance.** Announced, but it often overruns.
- **Unplanned distribution fault.** No warning. Most are fixed near the
  expected time, but some run much longer.
- **Appliance or compressor failure.** The fridge itself has failed. Cooling
  does not come back when the grid does, so the duration you enter is the time
  until someone moves the stock, not the time until power returns.
- **Unspecified.** Use this only when you do not know. It is treated as
  unplanned with moderate spread.

The simulator uses the cause to decide how spread out the possible durations
are. For anything unplanned, the number you enter is treated as the middle
case: half of such outages run longer. That is why it plans against the long
end (the 95th percentile), not the number you typed.

National load shedding has not been implemented since 16 May 2025. Load
reduction, municipal faults and appliance failures are the threats that
remain, which is why the tab asks for a cause rather than a stage.

## 3. Setting up a run

Open **Interruption Simulator**. Fill in the form from left to right.

1. **Expected duration (hours).** For a published window, its length. For
   anything unplanned, your best estimate of the typical case.
2. **Cause of the interruption.** Choose the one that matches. The note under
   the list explains what that choice does.
3. **Ambient (°C, 0 = live).** Leave it at 0 to use the real outdoor
   temperature at each facility. Type a number only to repeat a run offline or
   to test a hot day.
4. **Door openings (mean count).** How many times the door is likely to be
   opened during the interruption. Each opening lets warm air in. Be honest:
   during an outage, staff often open the fridge to check it, which makes
   things worse.
5. **Monte-Carlo trials.** How many possible outages the simulator plays out.
   1,500 is enough for day-to-day use. Use 8,000 for a report you will keep.
6. **Apply SAWS weather warnings.** Tick this when a heat or cold warning is
   out for the area. It adjusts the room temperature for the facilities it
   names.
7. Press **Run simulation**.

If you change any input after a run, a yellow note says the result shown is
the previous answer. Press **Run simulation** again before acting on it.

## 4. Reading the result

### The duration panel

It repeats what you entered, then shows the middle (median) and the long end
(95th percentile) of the durations it sampled. The margins below are judged
against the 95th percentile.

### Triage, the order to act in

This is the part you act on. Appliances are listed most urgent first, each
with an action:

- **Evacuate stock now.** 30 minutes of margin or less, and a real chance of
  breaching. Move the stock to a packed cooler box immediately.
- **Stage backup cooling.** Up to 90 minutes. Get the cooler box and ice packs
  ready now, so you can move the stock the moment it is needed.
- **Prepare contingency.** More than 90 minutes, but not enough to last the
  whole interruption. Plan who will move the stock and where to.
- **Monitor.** The appliance should hold through the interruption on its own.
  Keep watching the Cold Chain Monitor.
- **No action.** No breach was predicted in any run.
- **No stock inside.** It may breach, but there is nothing in it to protect.

Work down the list in order. One person with one cooler box can only do one
thing at a time, and the list tells them which.

### Likelihood and severity

The table under the triage list has two columns that answer different
questions:

- **P(breach)** is how likely the appliance is to cross its limit.
- **Peak p95 and p99** is how hot it gets in the worst runs.

An unplanned fault can be *less likely* to cause a breach than a published
window of the same length, and *much worse* when it does, because the rare
long outages run far longer. Read both columns together.

**Never breached** is the share of runs where the appliance stayed inside its
limits the whole time. If a worst case comes from only 2% of runs, it is a
statement about those 2%.

**P(freeze)** matters for freeze-sensitive vaccines such as hexavalent,
hepatitis B, PCV and HPV. One freeze destroys them, and they look normal
afterwards.

### The margin chart

Same room, same interruption, different answers. The difference between the
bars is each appliance's own decay constant and ice lining. Hover to see the
exact minutes.

## 5. When to trust the numbers less

Look for these notes under the results:

- **UNCALIBRATED parameters.** The appliance has not yet lived through an
  outage with a probe fitted, so its warming rate is assumed. Treat its margin
  as a rough guide, not a measurement. It becomes a measurement after one real
  outage; the Digital Twins tab shows which appliances have learned.
- **Learned parameter overridden.** The system learned a value from simulated
  data that would have made the margin longer, and refused to use it.
  Simulated data may make a margin shorter, never longer.
- **Simulated feed.** If the monitor says a reading came from the simulated
  feed, the whole result is a demonstration, not a prediction about a real
  fridge.

## 6. Worked example

The appliances and minutes below are illustrative; your own run will differ.

A fault takes out power at a KwaZulu-Natal clinic at 14:00. The municipality
says about three hours.

1. Duration 3, cause **Unplanned distribution fault**, ambient 0, door
   openings 1, trials 1,500. Run.
2. The duration panel shows a median near 3 h and a 95th percentile near
   9 h. You plan for about 9 hours, not 3.
3. Triage shows JOZ-FRIDGE-03 as **Evacuate stock now** with 25 minutes, and
   JOZ-ILR-01 as **Monitor**, because its ice lining holds for many hours.
4. You move the stock from JOZ-FRIDGE-03 first. You keep the ice-lined
   refrigerator shut, because every door opening costs it reserve.
5. You note that JOZ-FRIDGE-03's parameters are UNCALIBRATED, so its 25
   minutes may be off. You act on it anyway, because being early costs little.

## 7. Practice before you confirm

Run these three on the platform with the demonstration appliances loaded.

1. Duration 2, **Eskom load reduction**. Note which appliances need action.
2. Same, but **Unplanned distribution fault**. Which appliances moved up the
   list, and why?
3. Same fault, door openings 4. What happened to the ice-lined appliances?

## 8. Check your understanding

1. You type 4 hours for an unplanned fault. What duration does the simulator
   plan against?
2. An appliance shows P(breach) 10% and Peak p99 21 °C. Is it safe to ignore?
3. A compressor has failed. Will cooling return when the power does?
4. The result says UNCALIBRATED. What does that change about how you act?
5. You changed the door openings after a run. What must you do before acting?

**Answers:** (1) The 95th percentile of the sampled durations, which is longer
than 4 hours. (2) Not entirely. Triage will say Monitor, because the chance is
under 15%, but the rare case is severe. If the stock is valuable or
freeze-sensitive, staging a cooler box costs little. (3) No. Choose
**Appliance / compressor failure**; the duration is the time until someone
moves the stock. (4) The margin is a rough guide; act earlier rather than
later. (5) Run the simulation again; the yellow note means the result shown
is the old one.

## 9. Confirming your training

Open the Interruption Simulator. The platform shows the training statement.
Tick the box to confirm you have completed this training and understand that
the simulator supports your judgement and does not replace provincial policy
or a pharmacist's decision. The confirmation is written to the audit trail
with your name, the time and statement version 2026-09-24.

If the statement version changes, you will be asked to confirm again.
