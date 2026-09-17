# Security, privacy and compliance

Written against the "Technical support and security robustness" evaluation
criterion in section 7 of the Pre-Application Guidelines, and Track 3's POPIA
requirement.

---

## What personal information the system holds

Almost none, and that is a design decision rather than a happy accident.

| Data | Personal? | How it is handled |
|---|---|---|
| Temperature and humidity readings | No | Stored in full with provenance |
| Appliance and facility identifiers | No | Stored in full |
| Vaccine product and dose counts | No | Stored in full |
| Vehicle GPS positions | Potentially, since a vehicle links to a driver | Stored against an asset identifier, not a person. See below. |
| Handler identity on a custody record | Yes | **Never stored.** A salted one-way hash of a staff number is stored instead. |
| Patient information | Not applicable | **The system holds none.** It never touches a patient record. |

The strongest privacy property is the last one: this is cold chain
infrastructure, not a clinical system. It knows about refrigerators and vials,
not about people.

### Handler pseudonymisation

When a custody record names who dispatched or received a consignment, the system
stores a salted one-way hash of the staff identifier, truncated. The staff
number cannot be recovered from it without that facility's own secret salt.

This satisfies POPIA's data minimisation principle concretely: a leaked custody
record cannot be re-identified. It also preserves the useful property, which is
that the same handler produces the same value within a facility, so a pattern
can be seen without a name being exposed.

### Vehicle tracking

A GPS trace of a delivery vehicle is capable of revealing a driver's movements.
The system mitigates this in three ways, and one gap remains.

- Positions are recorded against an asset identifier, never against a person.
- The mapping from a device to an asset is explicit configuration, never
  inferred. An unmapped device is tracked under its own identifier and reported
  as unmapped rather than being attached to whichever vehicle seems likely.
- Positions serve an operational purpose during a trip and have no clinical
  value afterwards.

**The gap:** there is no automatic retention limit on position history. A
deployment should set one, and the schema supports pruning. This is stated
rather than claimed as solved.

---

## Integrity of the record

### The custody chain

Covered in full in [CERTIFICATE.md](CERTIFICATE.md). In summary: append-only,
each entry hashed with its predecessor's hash, the head signed with HMAC-SHA256
under a key held by the provincial depot rather than the reporting clinic.

Verification recomputes from what is on disk rather than from memory, and a
chain that fails verification is reported as broken rather than discarded.

### Provenance of every reading

Every reading carries where it came from, permanently. This is a security
property as much as an honesty one: it is what prevents somebody from presenting
simulated data as evidence, deliberately or by accident.

### What the durable record guarantees

SQLite in write-ahead logging mode. The commit is atomic and survives a power
cut mid-write, which is worth stating plainly given what this system is for: the
moment the database is most likely to be interrupted is a power interruption,
and a power interruption is precisely the event whose readings matter most.

Replays are idempotent. A node that buffers through a network outage and
re-delivers readings it already sent cannot double count an exposure, because a
custody record that double counts is as wrong as one that misses.

---

## Transport and device security

| Path | Current state | Gap |
|---|---|---|
| Sensor to service, MQTT | TLS supported, per-device credentials supported. The bridge **refuses** public test brokers unless explicitly overridden, because telemetry on a public broker is world readable and world writable. | A full device identity and certificate scheme is designed, not implemented. |
| Sensor to service, HTTP | Works, and is plain HTTP by default in the prototype | Must be TLS in any deployment. |
| Vehicle to service | OsmAnd protocol over HTTP | Same. |
| Operator to service | Local network | No authentication on the service in the prototype. A deployment needs it. |

These are stated as gaps because they are gaps. The prototype is designed to be
run on a laptop or a clinic machine on a local network, and hardening it for a
provincial deployment is scoped work that has not been done.

---

## Credential handling

- No secret is ever committed to the repository. Credential files hold
  placeholders and the real file is excluded from version control.
- The credential check reports a fingerprint, meaning the last four characters
  and the length, never a key. This is enough to tell two keys apart and not
  enough to use one. An automated test asserts that the string "api_key" never
  appears in a serialised credential status, precisely so that a field cannot be
  added later that leaks one into a log.
- The custody signing key is read from the environment and is never written to
  disk by the system.
- **Known issue, stated:** an OpenWeatherMap key was published in a predecessor
  project's committed example file. Anything committed to a repository is
  disclosed. That key must be rotated, and it is on the outstanding list rather
  than quietly ignored.

---

## Failure behaviour

A security property that is usually overlooked: what the system does when a
component it depends on is unavailable.

Every external provider fails **closed**. A weather provider returns a reading
or it returns nothing. None of them partially fills a reading or substitutes a
default for a field it could not find, because an invented ambient temperature
propagates into a holdover margin, a route and a disposition, carrying none of
the doubt that produced it.

Severe weather warnings are stronger still: a warning cannot be estimated into
existence, so with no credentials the system reports the feature as unavailable
rather than simulating one that would then be acted on.

---

## Regulatory position

**Not determined, and this is an open item.**

The system makes no clinical decision about a patient. It assesses the condition
of stored medicine and produces a disposition recommendation about that stock.
Our reading is that this places it outside the medical device definition and
alongside quality management infrastructure, but that is an applicant's reading
and not a regulator's.

A formal SAHPRA opinion is required before deployment, and is listed in
[IMPACT_AND_READINESS.md](IMPACT_AND_READINESS.md) as a partnership gap.

The system is designed so that, if a regulatory view required it, the
deterministic engine is fully separable and auditable: every disposition is
produced by explicit published physics with its inputs recorded, and the
language model is architecturally prevented from influencing any decision. That
separation would be the basis of any submission.
