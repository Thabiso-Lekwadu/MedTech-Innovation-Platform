# The certificate: what it is and how to issue one

The certificate is the document this system exists to be able to produce. It is
a signed, tamper-evident record that a specific consignment of vaccine stayed
cold from the depot to the clinic.

This guide explains what it actually proves, then walks through issuing one.

---

## Part 1: What it is

### The problem it solves

Today, "this stock got warm and must be thrown away" is one person's word. There
is a paper form, or a note, or somebody remembers. If it is queried six months
later, during an audit or after a batch is questioned, there is nothing that can
be independently checked.

A certificate turns that into an auditable decision with evidence attached.

### The two things it proves

These are different and both are needed.

**1. The record has not been altered.** Every event in a consignment's history
is chained to the one before it using a cryptographic hash. Think of it as each
page of a logbook carrying a fingerprint of the previous page. Change anything
on page 3 and page 4's fingerprint no longer matches, and so does every page
after it. You cannot quietly edit history, and you cannot remove a page.

**2. A specific facility closed the record.** The end of the chain is signed
using a secret key held by the provincial depot. Only somebody with that key
could have produced that signature.

The first without the second is not enough. A chain nobody signed proves the
record is internally consistent, not that it is anybody's record. The signature
is what makes it attributable.

### Why the key must not live at the clinic

This is the part worth understanding properly, because it is the whole trust
model.

If the clinic that writes the record also holds the key that signs it, that
clinic can rewrite history and re-sign it. The signature would then prove
nothing about anybody, because the party with an interest in the record can
produce a valid signature over any version of it.

So the key is held by the **provincial depot**, one key per facility. The clinic
writes the record. The depot signs it. The signer and the record writer are
different parties, and that separation is where the trust comes from.

### What the certificate contains

| Field | What it is |
|---|---|
| `consignment_id` | Your reference for the shipment |
| `product` | What was carried |
| `facility_id` | The facility that took receipt and sealed the record |
| `sealed_at` | When it was closed |
| `entry_count` | How many events are in the chain |
| `head_hash` | The fingerprint of the final entry, covering everything before it |
| `algorithm` | `HMAC-SHA256` |
| `signature` | The signature over all of the above |
| `entries` | Every event, in order, each with its own hash and the previous one |

Handler identity is never stored as a name. It is stored as a one-way scrambled
value, so a leaked record cannot be traced back to a staff member without that
facility's own secret. This is a POPIA data-minimisation requirement and it is
built in rather than promised.

### What it does not prove

Being clear about this matters as much as the rest.

- It does not prove the temperature readings were **true**. It proves they are
  the readings that were recorded and that nobody changed them afterwards. If a
  sensor was faulty or a reading was simulated, the certificate faithfully
  records a faulty or simulated reading, and says which.
- It does not prove the vaccine is **effective**. It records that the stock
  stayed within the window its label requires, which is a necessary condition,
  not a sufficient one.
- Signed with the demo key, it proves **nothing at all**. See below.

---

## Part 2: Generate the signing key

Until you do this, the system signs with a demonstration key that is published
in its own source code. Anybody who can read the repository can forge a
signature. Every certificate issued in that state says so on its face, in the
interface and in the stored document.

```powershell
uv run coldproof-build --keygen --facility CLIN-KZN-01
```

This prints a random key once and stores it nowhere. Copy it immediately.

Put it in a `.env` file in the project root, which is excluded from version
control:

```
COLDPROOF_SIGNING_KEY=<the value that was printed>
COLDPROOF_SALT=<any other random string>
```

Or set it in the terminal that runs the service:

```powershell
$env:COLDPROOF_SIGNING_KEY="<the value that was printed>"
```

Restart the service, then confirm:

```powershell
uv run coldproof-build --check-keys
```

The custody signing key should now report `[OK]` instead of `[WARN]`.

### Rotating keys later

Certificates already sealed under an old key remain verifiable **only** under
that old key. Rotating does not invalidate anything signed before it, but you
need the key that signed a record in order to check that record. Keep retired
keys in your key store. Do not delete them.

---

## Part 3: Issue a certificate

Everything happens on the **Dispatch and Routing** tab, underneath the trip the
certificate is about. It is there rather than on a tab of its own because a
certificate certifies a specific journey, and the facilities, product, doses and
verdict are already on screen.

### Step 1: Evaluate the trip

Choose the origin and the destination, set the consignment, press **Evaluate
this trip**. You now have a distance, a drive time, predicted temperatures and a
verdict.

### Step 2: Raise the consignment

Scroll to **Proof of cold, the custody record**.

- **Consignment ID**: your own reference for this shipment.
- **Handler reference**: a staff number or initials. Stored scrambled, never as
  a name.

Press **Raise a consignment**. This opens the chain with its first entry, a
dispatch record holding the origin, destination, product and dose count.

### Step 3: Record what happened on the way

Choose an event type and press **Append**.

| Event | When to use it |
|---|---|
| `leg_summary` | The journey itself. Carries the trip's distance, drive time, peak and arrival temperature, and verdict straight into the record. |
| `receipt` | The consignment was received at the destination. |
| `excursion` | Something went wrong: a breakdown, a cooling failure, a long stop. |
| `intervention` | Something was done about it: ice packs replaced, load transferred. |
| `disposition` | The final decision about the stock. |

Add as many as the journey warrants. The entry table shows each one's hash and
the hash it links back to, so you can see the chain forming.

### Step 4: Seal it on arrival

Set **Seal at facility** to the facility taking receipt, then press **Seal on
arrival**.

Three things happen:

1. The chain closes. No further entries can be added, ever.
2. The final hash is signed with the facility key.
3. A stock disposition event is produced for the provincial stock system, with
   the evidence hash attached, so "discard" arrives as an auditable decision
   rather than a line on a tally sheet.

### Step 5: Verify it

Press **Verify**. This recomputes every hash in the chain from the rows stored
**on disk**, not from the copy the running program is holding, and checks the
signature.

That distinction matters. A record that verifies only in memory proves the
program did not corrupt it, which is not the question anybody is asking. The
question is whether what is stored is what was signed.

You will see whether the chain is valid, whether the seal is valid, and whether
the stored copy matches the one in memory.

### Step 6: Download it

Press **Download the certificate (JSON)**. That file is the evidence. It can be
attached to a stock record, emailed to a provincial office, or handed to an
auditor, and it can be checked by anybody holding the facility key.

---

## Part 4: Checking a certificate later

### From the interface

Open the consignment and press **Verify**.

### From the command line

```powershell
uv run coldproof-build --report certificates
uv run coldproof-build --report consignments
```

### From the service directly

```
GET /v1/consignments                       every chain, and which are sealed
GET /v1/consignments/{id}                  the full chain and its certificate
GET /v1/consignments/{id}/verify           chain and seal, checked against disk
```

### Proving tamper detection works

This is worth doing once, so you have seen it rather than been told it.

1. Seal a consignment.
2. Open `data/coldproof.sqlite3` in any SQLite tool.
3. Change one value inside a `payload` in the `custody_entry` table. For
   example, edit a recorded peak temperature from 9.4 to 4.0, which is exactly
   the edit somebody would make to hide an excursion.
4. Restart the service and press **Verify**.

The system reports the chain as broken, names the entry where the break starts,
and says the reason is a hash mismatch. It does **not** discard the record: a
record that fails verification is itself evidence, and hiding it would defeat
the purpose.

---

## Part 5: Common questions

**Do I need a certificate for every delivery?**
No. Raise one when the consignment matters enough to need proof: high value
stock, a journey with a known risk, a shipment that will be audited, or any
delivery where the receiving facility may need to justify a discard decision.

**Can I add to a chain after sealing?**
No, by design. Sealing closes it. If something further needs recording, raise a
new consignment that references the sealed one in its first entry.

**What if the power fails halfway through a journey?**
Record it as an `excursion` entry and, if you did something about it, an
`intervention`. The chain is a record of what happened, including what went
wrong. A chain showing a failure that was caught and handled is more valuable
than one that is silent about it.

**Does the certificate work offline?**
Yes. The chain is built and signed locally with no network involved. It can be
verified later, at a provincial office, when a connection is available.

**What if two people seal the same consignment?**
They cannot. The chain closes on the first seal, and a second attempt is
refused.
