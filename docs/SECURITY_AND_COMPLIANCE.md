# Security, privacy and compliance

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

---

## Transport and device security

| Path | Current state | Gap |
|---|---|---|
| Sensor to service, MQTT | TLS supported, per-device credentials supported. Our bridge **refuses** public test brokers unless explicitly overridden, because telemetry on a public broker is world readable and world writable. | A full device identity and certificate scheme is designed, not implemented. |
| Sensor to service, HTTP | Works, and is plain HTTP by default in the prototype | Must be TLS in any deployment. |
| Vehicle to service | OsmAnd protocol over HTTP | Same. |
| Operator to service | Local network | No authentication on the service in the prototype, and CORS is open to every origin. A deployment needs both closed. |

We state these as gaps because they are gaps. The prototype is meant to run on a
laptop or a clinic machine on a local network, and hardening it for a provincial
deployment is scoped work we have not done.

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
