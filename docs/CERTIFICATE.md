# The certificate: what it proves and how to issue one

The certificate is the thing we built this system to be able to produce. It is a
signed, tamper-evident record that a particular consignment of vaccine stayed
cold from the depot to the clinic, and that somebody at the clinic agrees it
arrived.

This document explains what it proves, then walks you through issuing one.

If you only want to get a real certificate out of the new platform, read the
quick start directly below. Parts 1 to 5 explain why each step exists.

---

## Quick start: your first real certificate on the platform

This is the whole job in order, in plain English. It assumes the service and
the platform are already running (see `docs/RUN_ORDER.md`).

### Who can do it

You need to be signed in as a **Manager** or an **Administrator**. A Clinical
User cannot see Dispatch and Routing. The first time a Manager opens it, the
platform asks them to confirm they have been trained on it; that happens once.

### A. Make the keys (once)

A key is just a long random password that the computer uses to sign things. You
need two kinds:

- **One signing key** for the depot that sends the stock. It seals the record at
  dispatch.
- **One receiver key for each clinic** that receives stock. The clinic uses it
  to countersign on delivery.

Make each key by running this in the project folder. Run it once per key you
need; every run prints a new random value.

```powershell
uv run coldproof-build --keygen --facility DEP-GP-01
```

It prints a line like `COLDPROOF_SIGNING_KEY=Xy7...`. Copy the value straight
away; it is not saved anywhere. If you prefer, this does the same thing:

```powershell
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

### B. Put the keys where the system reads them

Open the file called `.env` in the project folder (the same folder as
`pyproject.toml`) in Notepad. Add one line for the depot and one line per
clinic:

```
COLDPROOF_SIGNING_KEY=<the first value you generated>
COLDPROOF_RECEIVER_KEY_CLIN_KZN_02=<a second, different value>
```

The clinic's line is named after its facility id, in capitals, with every
hyphen turned into an underscore. `CLIN-KZN-02` becomes
`COLDPROOF_RECEIVER_KEY_CLIN_KZN_02`. You can find a facility's id in the
destination list on Dispatch and Routing; it is the code after the dot.

Save the file.

### C. Restart, then check

The service reads keys only when it starts. Stop both terminals (Ctrl+C) and
start them again in the usual order. Then, as an Administrator, open the
**System** tab:

- **Custody signing key** should say it is configured, not "demo key in use".
- **COLDPROOF_RECEIVER_KEY_&lt;FACILITY&gt;** should list your clinic.

If either still shows the demo value, the `.env` line has a typo, or the
service was not restarted. `uv run coldproof-build --check-keys` gives the same
answer from the command line.

### D. Raise and seal the consignment (at the depot)

All on **Dispatch and Routing**.

1. Pick the **Origin** (the depot) and the **Destination (drop point)** (the
   clinic whose key you set).
2. Tick the products in the load and enter the doses.
3. Press **Evaluate this trip**. Read the verdict. The certificate will be
   about this journey.
4. Scroll to **Proof of cold, the custody record**. Type a **Consignment ID**
   (your own reference, for example `CON-2026-0925-01`) and a **Handler
   reference** (a staff number or initials; it is stored scrambled, never as a
   name). Press **Raise a consignment**.
5. Under **Add an event**, choose `leg_summary` and press **Append**. That puts
   the trip's distance, time, temperatures and verdict into the record. Add
   `excursion` or `intervention` entries only if something actually happened.
6. Check **Consigned to** shows the clinic, then press **Seal at dispatch**.
   The record is now closed and signed with the depot key. The panel says it is
   waiting for confirmation, and the certificate is **provisional**: it shows
   the journey but withholds the verdict.

### E. Confirm the delivery (at the clinic)

1. In the same panel, **Confirm at facility** is the clinic. It must be the
   clinic the consignment was sealed for; any other is refused.
2. Paste the clinic's own key into **Receiving facility key**. This is the value
   you put on the `COLDPROOF_RECEIVER_KEY_...` line. Once a clinic has a key,
   leaving this box empty is refused.
3. Type a staff number in **Received by** and press **Confirm delivery**.

A wrong key is refused and nothing is stored, so you can simply try again with
the right one. A delivery can only be confirmed once.

### F. Verify and download

1. Press **Verify**. All three lines should say valid: the chain, the depot's
   seal and the clinic's countersignature.
2. Press **Download the certificate (PDF)** for the readable copy, and
   **Download the certificate (JSON)** for the file a verifier checks. Keep the
   JSON: the signature is checked against that file, not against the paper.

### If something goes wrong

| What you see | What it means | What to do |
|---|---|---|
| The certificate says it was sealed with the demonstration key | The service did not find `COLDPROOF_SIGNING_KEY` | Check the `.env` line, restart the service, check the System tab |
| "... has its own receiving key configured. Enter it to confirm delivery." | The key box was left empty | Paste the clinic's key |
| "That is not the receiving key for ..." | The key pasted is not the clinic's key | Copy the value again from `.env`, with no spaces |
| Confirmation refused, wrong facility | You chose a different clinic from the one on the consignment | Confirm at the facility named in **Consigned to** |
| No Dispatch and Routing tab | Your role is Clinical User | Ask an Administrator to change your role on the Users tab |

### What real use would change

On one computer, as in this prototype, both keys sit in the same `.env`. That
proves the steps work. It does not give you the separation the design relies
on: in real use the signing key lives only at the depot and each receiver key
only at its clinic, so neither side can produce the other's signature. The
signatures are HMAC, which means the service that checks a key can also sign
with it; an inter-organisation deployment should move to public-key signatures
(Ed25519). Parts 1 and 2 explain both points.

---

## Part 1: What it is

### The problem it solves

Today, "this stock got warm and has to be thrown away" is one person's word.
There is a paper form, or a note, or somebody remembers. If it gets queried six
months later in an audit, or after a batch is questioned, there is nothing
anybody can independently check.

A certificate turns that into a decision with evidence attached.

### The three things it proves

These are different and we need all three.

**The record has not been altered.** Every event in a consignment's history is
chained to the one before it with a cryptographic hash. Think of each page of a
logbook carrying a fingerprint of the previous page. Change anything on page 3
and page 4's fingerprint stops matching, and so does every page after it. You
cannot quietly edit history and you cannot remove a page.

**The depot closed the record.** The end of the chain is signed with a secret
key held by the provincial depot. Only somebody holding that key could have
produced that signature.

**The receiving facility agrees it arrived.** The clinic adds a second
signature, with its own key, on delivery. That signature covers the depot's
signature, so the clinic is agreeing to the exact document the depot produced.

The first without the second is not enough. A chain nobody signed proves the
record is internally consistent, not that it is anybody's record. The second
without the third is not enough either, and that is the part we got wrong first
and fixed: a certificate carrying only the sender's signature is one party's
account of a handover. It cannot tell an auditor whether anybody received the
stock.

### Provisional and final

So a certificate has two states, and the interface, the JSON and the PDF all
say which one you are looking at.

| State | What it means | What the document shows |
|---|---|---|
| `provisional` | Sealed at the depot. Nobody has confirmed receiving the stock. | The journey, the temperatures and the events. **The verdict is withheld.** |
| `final` | The receiving facility has countersigned. | Everything, including the verdict and who confirmed it. |

Withholding the verdict is deliberate and it is the part worth arguing about.
We could print **SAFE TO USE** on a provisional certificate with a caveat beside
it. We do not, because the verdict is the thing people act on and the caveat is
the thing people skip. A page that says a consignment is safe to use, produced
before anybody received it, is a page that can be issued without a delivery
having happened at all.

### Why it is not encrypted

You might expect a certificate to be locked with a key and opened at the clinic.
We built the second signature instead, for two reasons.

An audit record that becomes unreadable when a key is lost is worse than one
anybody can read and nobody can forge. The whole value of the record is that it
survives long enough to settle an argument years later.

And a clinic holding the only key that opens a certificate could refuse to open
it. That inverts the trust model. The point of a countersignature is that the
receiving facility commits to what it received, not that it controls who gets to
see the record.

Nothing in the certificate is secret. The only thing that is secret is the key
that makes a signature, and neither party holds the other's.

### Where the keys live

This is the whole trust model, so it is worth a paragraph.

If one key did both signatures, the party holding it could produce a confirmed
delivery on its own, and the confirmation would attest to nothing. So there are
two:

| Key | Held by | Signs | Environment variable |
|---|---|---|---|
| Signing key | The provincial depot | The chain head at dispatch | `COLDPROOF_SIGNING_KEY` |
| Receiver key | The receiving facility | The depot's signature, on delivery | `COLDPROOF_RECEIVER_KEY_<FACILITY_ID>` |

The facility id goes in uppercase with hyphens as underscores, so
`CLIN-KZN-01` becomes `COLDPROOF_RECEIVER_KEY_CLIN_KZN_01`.

The clinic writes the record. The depot signs it. The clinic countersigns the
signature. No single party can produce a complete certificate, and that
separation is where the trust comes from.

Until you set a receiver key, we derive one per facility from the signing key so
the mechanism is demonstrable. The interface says so on screen every time it
does that, in those words: it demonstrates the mechanism, it does not prove the
facility was present.

### What is in the certificate

| Field | What it is |
|---|---|
| `consignment_id` | Your reference for the shipment |
| `product` | What was carried |
| `facility_id` | The facility the consignment was sealed for |
| `sealed_at` | When the depot closed it |
| `entry_count` | How many events are in the chain |
| `head_hash` | The fingerprint of the final entry, covering everything before it |
| `algorithm` | `HMAC-SHA256` |
| `signature` | The depot's signature over all of the above |
| `state` | `provisional` or `final` |
| `receipt` | Present once delivery is confirmed: the receiving facility, the time, who signed for it, and the countersignature |
| `entries` | Every event, in order, each with its own hash and the previous one |

We never store a handler's name, on either signature. We store a one-way
scrambled value, so a leaked record cannot be traced back to a staff member
without that facility's own secret. POPIA asks for data minimisation and we
built it in.

### What it does not prove

Being clear about this matters as much as the rest.

- It does not prove the temperature readings were **true**. It proves they are
  the readings that were recorded and that nobody changed them afterwards. If a
  sensor was faulty or a reading was simulated, the certificate faithfully
  records a faulty or simulated reading, and says which.
- It does not prove the vaccine is **effective**. It records that the stock
  stayed inside the window its label requires. That is necessary, and it is not
  the same as proof the vaccine works.
- A confirmation proves somebody holding the receiving facility's key signed for
  the delivery. It does not prove they opened the box and counted the vials.
- Signed with the demo key, it proves **nothing at all**. See the next section.

---

## Part 2: Generate the keys

Until you do this, we sign with a demonstration key that is published in our own
source code. Anybody who can read the repository can forge a signature. Every
certificate issued in that state says so on its face, in the interface and in
the stored document.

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

Then give each receiving facility its own key. Run the generator again for a
value, and set it under that facility's name:

```
COLDPROOF_RECEIVER_KEY_CLIN_KZN_01=<a different random value>
```

That value belongs to the clinic. If it is kept in the same place as the signing
key, you have one key wearing two hats, and the countersignature stops meaning
anything.

Restart the service, then confirm:

```powershell
uv run coldproof-build --check-keys
```

The custody signing key should now report `[OK]` instead of `[WARN]`.

### Rotating keys later

A certificate sealed under an old key stays verifiable **only** under that old
key, and the same is true of a confirmation. Rotating invalidates nothing signed
before it, but you need the key that signed a record in order to check that
record. Keep retired keys in your key store. Do not delete them.

---

## Part 3: Issue a certificate

It all happens on the **Dispatch and Routing** tab, underneath the trip the
certificate is about. We put it there because a certificate certifies a specific
journey, and the facilities, product, doses and verdict are already on screen.

### Step 1: Evaluate the trip

Choose the origin and the destination, set the consignment, press **Evaluate
this trip**. You now have a distance, a drive time, predicted temperatures and a
verdict.

### Step 2: Raise the consignment

Scroll to **Proof of cold, the custody record**.

- **Consignment ID**: your own reference for this shipment.
- **Handler reference**: a staff number or initials. Stored scrambled, never as
  a name.

Press **Raise a consignment**. That opens the chain with its first entry, a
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
the hash it links back to, so you can watch the chain forming.

### Step 4: Seal it at dispatch

Check that **Consigned to** names the facility the stock is going to (it is
pre-filled with the trip's destination), then press **Seal at dispatch**.

Three things happen:

1. The chain closes. No further entries can ever be added.
2. The final hash is signed with the depot key. The certificate now exists, in
   its provisional state.
3. A stock disposition event goes to the provincial stock system with the
   evidence hash attached, so "discard" arrives as an auditable decision and not
   a line on a tally sheet.

The panel says **Sealed by the depot, awaiting confirmation at delivery**, and
the certificate you can download from this point carries everything except the
verdict.

#### Which stock the certificate is about

Sealing takes a `facility_id`, an optional `asset_id` and an optional `batch_id`.

A fridge holds several batches, and they have not been through the same things: a
delivery from last month has spent more of its heat budget than one that arrived
on Tuesday. So naming a batch is the honest option. Give `batch_id` (with the
`asset_id` of the appliance holding it) and the certificate carries **that
batch's own** exposure, and its own verdict basis, and nothing about the other
stock sharing the fridge.

Leave `batch_id` out and the **worst active batch** in that appliance is used.
That is the conservative default and it is deliberate: without being told which
stock you mean, the only safe answer is the one that overstates the damage.

Two refusals are worth knowing:

- An appliance that **holds no stock** is refused. There is no storage history to
  seal, and a certificate about nothing is worse than no certificate.
- A batch that has already **left** the appliance is refused, as is a batch whose
  product is not the consignment's product. Seal the stock from where it actually
  is.

```
POST /v1/consignments/{id}/seal?facility_id=CLIN-KZN-01
                               &asset_id=JOZ-ILR-01
                               &batch_id=BATCH-2026-0412
```

### Step 5: Confirm the delivery

This is the step done at the other end, by the facility receiving the stock.

- **Confirm at facility**: the facility taking receipt. It is pre-filled with
  the destination on the trip, and it has to be that facility: the consignment
  names where it was sent, and a confirmation from anywhere else is refused.
- **Receiving facility key**: that facility's own key. Leave it blank to use the
  one this instance derives, which demonstrates the mechanism and proves
  nothing.
- **Received by**: a staff number. Stored scrambled, never as a name.

Press **Confirm delivery**. The certificate becomes final, the verdict appears,
and a second signature is added alongside the depot's.

We check the key by using it. If it is the wrong one, the countersignature does
not verify and we refuse the confirmation instead of storing it, so the
certificate stays provisional and the right key still works afterwards. Once a
facility has its own receiver key configured, leaving the key box blank is
refused too: a blank box never signs on the facility's behalf.

A version of this check before 18 September 2026 compared the new
countersignature against the key that had just produced it, which always
agreed. A wrong key was therefore accepted, stored, turned the certificate
final and then read back as INVALID, and the real receiver could never confirm
it. The pre-deployment audit caught it, and `tests/test_api_contract.py` now
drives the wrong key, the wrong facility and the blank box through the service.

A delivery is confirmed once. A second attempt is refused, and the refusal names
the facility and time of the first.

### Step 6: Verify it

Press **Verify**. We recompute every hash in the chain from the rows stored **on
disk**, not from the copy the running program is holding, and check both
signatures.

That distinction matters. A record that verifies only in memory proves the
program did not corrupt it, which is not the question anybody is asking. The
question is whether what is stored is what was signed.

You will see whether the chain is valid, whether the depot's seal is valid,
whether the delivery countersignature is valid, and whether the stored copy
matches the one in memory.

The countersignature has three states, not two, and the difference matters.
**Not confirmed yet** means nobody has signed for the delivery. **INVALID**
means somebody did and it does not hold. Collapsing those two would let a forged
receipt hide inside a missing one.

### Step 7: Download it

Two buttons, and they are not interchangeable.

**Download the certificate (JSON)** gives you the evidence. The signature covers
a specific serialisation of specific fields, so this file, byte for byte, is
what a verifier checks. Attach it to a stock record, email it to a provincial
office, hand it to an auditor.

**Download the certificate (PDF)** gives you the same record laid out for
somebody who is not going to open a JSON file, and it is built in two halves.

The first half answers the question a pharmacist actually has. On a final
certificate that is a verdict in plain words at the top, colour coded: **SAFE TO
USE**, **CHECK BEFORE USE** or **DO NOT USE**, with a sentence saying what to
do. On a provisional one it is a blue panel reading **AWAITING CONFIRMATION AT
DELIVERY**, which says the depot has signed and nobody has received. Then what
was delivered, the journey it made with its distance, time and temperatures, and
what happened on the way written as sentences instead of field names. No hashes.
Somebody who reads only that has everything they need to accept or reject a
delivery.

The second half is headed **Checking this certificate** and says on its face
that nothing in it is needed to accept a delivery. That is where the seal, the
countersignature, the digests, the entry-by-entry chain and the three ways to
verify live, along with the SHA-256 of the JSON it was rendered from, so anybody
holding both can prove they are one record. It states in that section that
nothing in the document is encrypted, so a reader does not assume the copy they
were emailed is a leak.

The PDF says on its own face that it is a rendering and that the signature is
checked against the file and never against the paper. We were deliberate about
that. A printed page that looks authoritative and can be retyped is exactly the
document that gets waved at an auditor and believed, and we would rather the
paper tell you where the proof actually lives.

If the record was sealed with the demonstration key, that sits at the top of
page one, above the facts. A reader who gets to the signature block before
learning the signature is forgeable has already formed a view.

You can also fetch it straight from the service:

```
GET /v1/consignments/{id}/certificate.pdf
```

It renders from the certificate stored **on disk** when there is one, for the
same reason verification recomputes from disk. The document somebody walks away
with should be the record that was kept, not the copy the running service
happens to be holding.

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
GET  /v1/consignments                       every chain, and which are sealed
GET  /v1/consignments/{id}                  the full chain and its certificate
POST /v1/consignments/{id}/seal             close the chain and sign the head
POST /v1/consignments/{id}/confirm          confirm delivery and countersign
GET  /v1/consignments/{id}/verify           chain and both signatures, from disk
GET  /v1/consignments/{id}/certificate.pdf  the readable copy
```

`confirm` takes `facility_id`, an optional `key`, and an optional `received_by`.
Its answers:

| Code | When |
|---|---|
| 200 | Confirmed. The certificate is now final. |
| 401 | The facility has its own receiver key configured and none was entered. |
| 403 | The facility is not the consignment's destination, or the key is not that facility's key. Nothing is stored. |
| 404 | No certificate exists yet, because a certificate exists only once the chain has been sealed. |
| 409 | The delivery was already confirmed. |

`seal` takes `facility_id`, an optional `asset_id` and an optional `batch_id`. It
answers 409 when the chain has already been sealed, 409 when the named appliance
holds no stock or the named batch has already left it, 422 when a `batch_id`
arrives without an `asset_id` or names a batch of a different product, and 404
for an unknown facility, appliance or batch. `event` answers 400
for an event type outside `leg_summary`, `receipt`, `storage_summary`,
`excursion`, `intervention` and `disposition`: a chain has exactly one
`dispatch` entry, written when the consignment is raised.

### Proving tamper detection works

Do this once, so you have seen it instead of being told it.

1. Seal a consignment and confirm the delivery.
2. Open `data/coldproof.sqlite3` in any SQLite tool.
3. Change one value inside a `payload` in the `custody_entry` table. Edit a
   recorded peak temperature from 9.4 to 4.0, which is exactly the edit somebody
   would make to hide an excursion.
4. Restart the service and press **Verify**.

We report the chain as broken, name the entry where the break starts, and say
the reason is a hash mismatch. We do **not** discard the record. A record that
fails verification is itself evidence, and hiding it would defeat the point.

The file itself can be tested the same way. The signature covers the head hash
and the entry count, and the certificate also carries every entry, which is what
a reader actually sees. Edit a temperature inside one of those embedded entries
while leaving the head hash alone, and the seal reports invalid: verification
rebuilds the chain from the entries the certificate carries and checks it lands
on the signed head. A copy with its visible facts changed cannot keep a valid
seal.

The countersignature is worth breaking too. Edit the `receiver_facility_id` in
the stored certificate document and verify again: the chain and the depot's seal
still pass, and the delivery countersignature reports INVALID. The second
signature covers who signed and what they signed over, so changing either one
shows up on its own without disturbing the first.

---

## Part 5: Common questions

**Do I need a certificate for every delivery?**
No. Raise one when the consignment matters enough to need proof: high value
stock, a journey with a known risk, a shipment that will be audited, or any
delivery where the receiving facility may have to justify a discard decision.

**Can I add to a chain after sealing?**
No, by design. Sealing closes it. If something further needs recording, raise a
new consignment that references the sealed one in its first entry.

**The stock arrived but nobody confirmed it. What now?**
The certificate stays provisional, and it is still a valid, verifiable record of
what the depot sent. It just does not carry a verdict, and it does not claim
anybody received the stock. Confirm it whenever the receiving facility is ready.
There is no time limit.

**Can the depot confirm its own delivery?**
Only if somebody has put both keys in the same place. That is the failure mode
the two keys exist to prevent, and it is why the interface says so loudly when
it falls back to a derived receiver key.

**What if the receiving facility loses its key?**
The confirmation cannot be made, and certificates for that facility stay
provisional until it has a new one. Nothing already confirmed is affected, and
nothing becomes unreadable, which is the reason we sign instead of encrypt.

**What if the power fails halfway through a journey?**
Record it as an `excursion` entry and, if you did something about it, an
`intervention`. The chain records what happened, including what went wrong. A
chain showing a failure that was caught and handled is worth more than one that
is silent about it.

**Does the certificate work offline?**
Yes. We build and sign the chain locally with no network involved, and the
confirmation at the other end needs no network either. Both can be verified
later, at a provincial office, when a connection is available.

**What if two people seal the same consignment?**
They cannot. The chain closes on the first seal and we refuse the second
attempt with a 409, so an issued certificate, and any countersignature already
on it, can never be replaced by a fresh one. The same holds for confirming a
delivery.

**Can I just keep the PDF?**
Keep both. The PDF is readable and the JSON is checkable, and a rendering with
nothing behind it proves nothing. If you only have the PDF, the digest printed
on it lets you confirm the JSON when somebody produces it, which is the next
best thing.
