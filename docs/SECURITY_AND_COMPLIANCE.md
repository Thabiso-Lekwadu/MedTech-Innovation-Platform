# Security, privacy and compliance

> **Update, October 2026.** The transformer language model described in earlier versions of this document has been removed, and a machine-learning breakdown-prediction model has been added beside the digital twin (`docs/ML_BREAKDOWN_MODEL.md`). Where this document still mentions the language model, read it as historical.


Written against the "Technical support and security robustness" evaluation
criterion in section 7 of the Pre-Application Guidelines, and Track 3's POPIA
requirement.

---

## What personal information we hold

Almost none, and we designed it that way.

| Data | Personal? | How we handle it |
|---|---|---|
| Temperature and humidity readings | No | Stored in full with provenance |
| Appliance and facility identifiers | No | Stored in full |
| Vaccine product and dose counts | No | Stored in full |
| Vehicle GPS positions | Potentially, since a vehicle links to a driver | Stored against an asset identifier, not a person. See below. |
| Handler identity on a custody record | Yes | **Never stored.** We store a salted one-way hash of a staff number instead. |
| Patient information | Not applicable | **We hold none.** We never touch a patient record. |

That last row is our strongest privacy property. This is cold chain
infrastructure, not a clinical system. It knows about refrigerators and vials,
not about people.

### Handler pseudonymisation

When a custody record names who dispatched or received a consignment, we store a
salted one-way hash of the staff identifier, truncated. Nobody can recover the
staff number from it without that facility's own secret salt.

That satisfies POPIA's data minimisation principle concretely: a leaked custody
record cannot be re-identified. It also keeps the property we need, which is
that the same handler produces the same value within a facility, so a pattern
can be seen without a name being exposed.

### Vehicle tracking

A GPS trace of a delivery vehicle can reveal a driver's movements. We mitigate
that in three ways and one gap remains.

- We record positions against an asset identifier, never against a person.
- The mapping from a device to an asset is explicit configuration, never
  inferred. An unmapped device is tracked under its own identifier and reported
  as unmapped, not attached to whichever vehicle seems likely.
- Positions serve an operational purpose during a trip and have no clinical
  value afterwards.

**The gap:** we have no automatic retention limit on position history. A
deployment should set one, and the schema supports pruning. We are stating that
and not claiming it solved.

---

## Integrity of the record

### The custody chain

Covered in full in [CERTIFICATE.md](CERTIFICATE.md). In short: append-only, each
entry hashed with its predecessor's hash, the head signed with HMAC-SHA256 under
a key held by the provincial depot and not by the reporting clinic. We verify
from what is on disk and not from memory, and a chain that fails verification is
reported as broken and never discarded.

Two signatures, under two keys held by two parties. The depot signs the chain
head at dispatch. The receiving facility countersigns that signature on
delivery, under `COLDPROOF_RECEIVER_KEY_<FACILITY_ID>`, and until it does the
certificate is provisional and its verdict is withheld. If one key made both
signatures, the party holding it could produce a confirmed delivery on its own
and the confirmation would attest to nothing, so the interface says on screen
whenever it falls back to a derived receiver key. Verification reports the
countersignature in three states, because "nobody has confirmed yet" and "a
confirmation exists and does not hold" are different findings and collapsing
them would let a forged receipt hide inside a missing one.

Four checks guard the confirmation, and each was verified through the running
service on 18 September 2026:

- only the facility the consignment was dispatched to may confirm it;
- a key that does not produce a countersignature valid under that facility's
  receiver key is refused, and nothing is stored;
- once a facility has its own receiver key configured, a blank key is refused,
  so the service never signs on a facility's behalf;
- a chain is sealed once, so an issued certificate and any countersignature on
  it can never be replaced by a second seal.

The depot's seal is also checked against the entries the certificate carries.
The signature covers the head hash, and verification rebuilds the chain from the
embedded entries and requires it to land on that head, so a copy whose visible
facts were edited cannot keep a valid seal.

Nothing in the certificate is encrypted. That is a decision and not an
oversight. An audit record that becomes unreadable when a key is lost is worse
than one anybody can read and nobody can forge, and a receiving facility holding
the only key that opens a record could refuse to open it.

### Provenance of every reading

Every reading carries where it came from, permanently. That is a security
property as much as an honesty one. It is what stops anybody presenting
simulated data as evidence, deliberately or by accident.

### What the durable record guarantees

SQLite in write-ahead logging mode. The commit is atomic and survives a power
cut mid-write, which is worth saying plainly given what this system is for. The
moment our database is most likely to be interrupted is a power interruption,
and a power interruption is exactly the event whose readings matter most.

Replays are idempotent. A node that buffers through a network outage and
re-delivers readings it already sent cannot double count an exposure, because a
custody record that double counts is as wrong as one that misses.

### Stock movements are a record, not a field

Stock goes in and out through dated, attributable movements. Each delivery is its
own batch with the time it went in, and leaving is a `removed_at` and a reason
from a fixed list: `used`, `discarded`, `transferred`, `returned`, `correction`.
Nothing is deleted, so a batch discarded in March is still answerable in June.
On the platform, a Clinical User cannot record stock as discarded, transferred
or returned without the number of an action request a Manager has approved and
signed with an authenticator code, and each approval covers one batch and dose
count and can be used once. A correction is recorded by a Manager only.

A batch's accumulated exposure is deliberately **not stored**. It is recomputed
at start-up by replaying the readings taken while that batch was actually in the
fridge, from whatever history it carried in with it. Two stored records of the
same quantity can drift apart, and the one that should win an argument is the one
derivable from the underlying evidence. It also means a certificate's storage
history can be re-derived by anybody holding the readings, which is the property
that makes it evidence.

A certificate can be sealed against a named batch, so what it attests to is that
batch's own history and not that of other stock that happened to share a fridge.
Sealed without a named batch, it uses the worst batch present, which is the
conservative reading, and an appliance holding no stock is refused outright.

---

## Transport and device security

| Path | Current state | Gap |
|---|---|---|
| Sensor to service, LoRaWAN (hospitals) | LoRaWAN 1.1: each node has its own keys; every uplink is signed and encrypted (AES-128) and frame counters refuse replays. ChirpStack runs on the hospital server with only the gateway port (UDP 1700) open to the network; its console and broker listen on the server only; the stack will not start without its own database password and API secret (`deploy/lorawan/lorawan.env`, git-ignored). Node keys live in a git-ignored `secrets.h`; a lost node is revoked by deleting it in ChirpStack. The bridge refuses a remote broker without TLS. | ICASA type approval of the node as a product; a penetration test of the server, ChirpStack and the gateway. |
| Sensor to service, MQTT (Wi-Fi development nodes) | TLS supported, per-device credentials supported. Our bridge **refuses** public test brokers unless explicitly overridden, because telemetry on a public broker is world readable and world writable. | A full device identity and certificate scheme is designed, not implemented. |
| Sensor to service, HTTP | Works, and is plain HTTP by default in the prototype | Must be TLS in any deployment. |
| Vehicle to service | OsmAnd protocol over HTTP | Same. |
| Person to platform | **Closed on 24 Sep 2026.** Sign-in with Argon2id passwords, lockout, a per-address rate limit, 15-minute idle sessions and an 8-hour absolute session limit. Managers and Administrators also use an authenticator app. Server-side role checks on every route. See [PLATFORM.md](PLATFORM.md). | Plain HTTP, but only on the computer's loopback address. The platform refuses to start for any other host name until HTTPS is switched on. The TLS proxy itself is not set up. |
| Platform and tools to service | **Closed on 24 Sep 2026.** With `COLDPROOF_SERVICE_TOKEN` set, every route except `/health` needs the token. Probes get a separate ingest token that opens the four ingest routes and nothing else. CORS is closed by default (it was open to every origin). | Loopback only, same as above. The Streamlit console, which had no sign-in, was retired from this copy on 24 Sep 2026. |

We state these as gaps because they are gaps. The prototype is meant to run on a
laptop or a clinic machine on a local network, and hardening it for a provincial
deployment is scoped work we have not done.

---

## People and accountability (the platform)

Who did what is now recorded, not assumed. Every sign-in, failed sign-in,
sign-out, refused access, change to accounts, roles and settings, action on the
cold chain, signed decision, export, and every opening of other people's
personal information goes into an append-only audit trail. Ordinary page
navigation is not recorded: it proves nothing and buried what does
(`docs/PLATFORM.md`, section 3). Each entry is hash-chained to the one
before it with the same construction as the custody record, and signed with a
key that is not stored in the database. Database triggers refuse edits and
deletions. A one-click check reports the first entry that does not verify.
This is how we meet POPIA's accountability condition (section 8) and its
security safeguards condition (section 19) in practice, not only in a policy.

What the platform adds to the personal information we hold: a username, an
optional name and email, a role, and optionally a staff number. The staff
number is stored only as the same salted one-way hash the custody record uses.
We also hold client IP addresses and browser descriptions in the audit trail,
second-factor secrets (encrypted at rest), and sign-in failure counters. There
is still no patient data anywhere in the system.

**Staff personal information** (added 24 September): a privacy notice everyone
confirms before use, email and staff number only on the person's own
withdrawable consent, "My information" for access and download, refusal of ID
numbers in free text, an erasure command, and POPIA notices on every paper
form. The full register of processing and the organisation's own obligations
are in `docs/POPIA.md`.

**Gaps:** no retention limit on the audit trail yet (POPIA section 14 needs one
to be set and justified by the responsible party, see `docs/POPIA.md`); the head hash is not anchored outside the database;
keys sit in `.env` beside the database on the demonstration machine. One page
is allowed inline script: the route map, a Leaflet page built by
`app/route_map.py` (carried over from the retired console) and served in a
frame. It gets its own policy (itself, OpenStreetMap tiles, framed
only by the platform). Every other page runs no inline script at all. Full
detail is in [PLATFORM.md](PLATFORM.md), sections 5 and 6.

---

## Credential handling

- We never commit a secret to the repository. Credential files hold placeholders
  and the real file is excluded from version control.
- Our credential check reports a fingerprint, meaning the last four characters
  and the length, never a key. That is enough to tell two keys apart and not
  enough to use one. An automated test asserts that the string "api_key" never
  appears in a serialised credential status, precisely so nobody can add a field
  later that leaks one into a log.
- We read the custody signing key from the environment and never write it to
  disk.
- **Known issue, stated:** an OpenWeatherMap key was published in an earlier
  project's committed example file. Anything committed to a repository is
  disclosed. That key has to be rotated, and it sits on our outstanding list
  instead of being quietly ignored.
- **Found in the pre-deployment audit and fixed:** `.env.example` in this
  project held that same OpenWeatherMap key and a custody signing key value.
  Both are emptied. Both values have to be treated as disclosed: rotate the
  weather key, and generate a fresh signing key with
  `uv run coldproof-build --keygen` for any `.env` that used the old one.
- **Found 24 October 2026 and fixed:** the probe-node sketch held the Wi-Fi
  password and the MQTT broker's address, username and password, and an
  earlier `.env.example` had been committed with a real OpenWeatherMap key and
  a signing key. The sketch now reads its credentials from a git-ignored
  `secrets.h`; `.env.template` (blank) replaces `.env.example`; and the values
  were scrubbed from the repository's history. Scrubbing history does not
  un-disclose a secret, so each must also be rotated: new Wi-Fi and broker
  passwords, a new weather key and a new signing key. Per-node broker accounts and topic ACLs are
  set out in `docs/HOSPITAL_DEPLOYMENT_GUIDE.md`, part C3.
- A failed weather request used to write the OpenWeatherMap key to the service
  log, because the exception text carries the full URL and the key travels in
  it as `appid`. Every message from the weather and SAWS loggers, and every
  probe message the API returns, now passes through a redaction step that
  removes `appid`, `api_key`, `x-api-key` and bearer-token values.
- SAWS credentials follow the same rules as the others: read from the
  environment or `conf/local/credentials.yml`, reported only as fingerprints,
  and the key travels in a request header, never in a URL.
- The health endpoint no longer publishes absolute file paths from the machine
  that built the graph (they carried the Windows account name). It reports file
  names only.

---

## Failure behaviour

A security property people usually skip: what the system does when something it
depends on is unavailable.

Every external provider fails **closed**. A weather provider returns a reading
or it returns nothing. None of them partially fills a reading or substitutes a
default for a field it could not find, because an invented ambient temperature
propagates into a holdover margin, a route and a disposition, carrying none of
the doubt that produced it.

Severe weather warnings are stricter still. A warning cannot be estimated into
existence, so with no credentials we report the feature as unavailable instead
of simulating one somebody would then act on.

---

## Regulatory position

**Not determined, and it is an open item.**

We make no clinical decision about a patient. We assess the condition of stored
medicine and produce a disposition recommendation about that stock. Our reading
is that this sits outside the medical device definition and alongside quality
management infrastructure, but that is an applicant's reading and not a
regulator's.

We need a formal SAHPRA opinion before deployment, and it is listed in
[IMPACT_AND_READINESS.md](IMPACT_AND_READINESS.md) as a partnership gap.

We designed for that conversation. If a regulatory view required it, our
deterministic engine is fully separable and auditable: every disposition comes
from explicit published physics with its inputs recorded, and the language model
is architecturally prevented from influencing any decision. That separation
would be the basis of any submission.
