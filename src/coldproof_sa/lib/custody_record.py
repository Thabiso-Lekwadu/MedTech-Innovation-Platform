"""Tamper-evident cold-chain custody record ("proof of cold").

HONEST STATUS NOTE, kept in the source deliberately: the EcoTransit NC report
described a tamper-evident proof-of-cold certificate as a delivered feature. It
was not implemented -- a grep of the repository finds the phrase once, inside an
advisory string in `live_backend.py`, and no certificate generation, hashing or
signing anywhere. This module is that feature, built. Do not describe it as
having existed before this file.

Design: a hash-chained append-only log, per consignment. Each entry carries the
digest of its predecessor, so altering or removing any historical entry
invalidates every entry after it. The chain head is signed with HMAC-SHA256
under a per-facility key, which is what makes the record *attributable* as well
as *tamper-evident*.

Why HMAC and not a blockchain: the trust requirement here is "a provincial EPI
manager can prove to an auditor that a clinic's record was not edited after the
fact". That needs an append-only log with a key the clinic does not hold, not a
distributed consensus network. HMAC-SHA256 with keys held by the provincial
depot solves it at a cost of zero rand and zero connectivity. An offline clinic
can build the chain locally and have it verified on the next sync -- which is
what Track 3's "low-bandwidth and offline-first" requirement actually asks for.

Upgrade path, stated so it is not mistaken for a current claim: moving from HMAC
(symmetric, verifier must hold the key) to Ed25519 (asymmetric, anyone can
verify, signer alone can sign) is a ~30-line change and is the right thing to do
before any inter-organisation deployment. It is not done here.

POPIA note: entries record assets, products and facility identifiers. Handler
identity is stored as a salted hash of a staff number, not a name, so a leaked
record cannot be re-identified without the facility's own salt.
"""
from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

GENESIS = "0" * 64
RECORD_SCHEMA_VERSION = "1.0"


def _canonical(payload: dict) -> bytes:
    """Deterministic serialisation -- key order and separators must not vary,
    or the same content would hash differently on two machines."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _digest(prev_hash: str, payload: dict) -> str:
    h = hashlib.sha256()
    h.update(prev_hash.encode("ascii"))
    h.update(_canonical(payload))
    return h.hexdigest()


def pseudonymise(identifier: str, salt: str) -> str:
    """Salted one-way handle for a staff identifier (POPIA data minimisation)."""
    return hashlib.sha256((salt + "|" + identifier).encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class CustodyEntry:
    seq: int
    timestamp_iso: str
    event_type: str
    payload: dict
    prev_hash: str
    entry_hash: str

    def as_dict(self) -> dict:
        return {
            "seq": self.seq,
            "timestamp_iso": self.timestamp_iso,
            "event_type": self.event_type,
            "payload": self.payload,
            "prev_hash": self.prev_hash,
            "entry_hash": self.entry_hash,
        }


@dataclass
class CustodyChain:
    """Append-only hash chain for one consignment."""

    consignment_id: str
    product: str
    entries: list[CustodyEntry] = field(default_factory=list)
    schema_version: str = RECORD_SCHEMA_VERSION

    @property
    def head_hash(self) -> str:
        return self.entries[-1].entry_hash if self.entries else GENESIS

    def append(
        self,
        event_type: str,
        payload: dict,
        timestamp: datetime | None = None,
    ) -> CustodyEntry:
        """Add an event. `event_type` is one of:

        dispatch | leg_summary | receipt | storage_summary | excursion |
        intervention | disposition
        """
        ts = (timestamp or datetime.now(timezone.utc)).astimezone(timezone.utc)
        body = {
            "consignment_id": self.consignment_id,
            "product": self.product,
            "schema_version": self.schema_version,
            "seq": len(self.entries),
            "timestamp_iso": ts.isoformat(),
            "event_type": event_type,
            "payload": payload,
        }
        prev = self.head_hash
        entry = CustodyEntry(
            seq=body["seq"],
            timestamp_iso=body["timestamp_iso"],
            event_type=event_type,
            payload=payload,
            prev_hash=prev,
            entry_hash=_digest(prev, body),
        )
        self.entries.append(entry)
        return entry

    # --- verification ---------------------------------------------------
    def verify(self) -> dict:
        """Recompute the chain. Returns the first break, if any."""
        prev = GENESIS
        for i, e in enumerate(self.entries):
            if e.prev_hash != prev:
                return {
                    "valid": False,
                    "broken_at_seq": i,
                    "reason": "prev_hash_mismatch",
                }
            body = {
                "consignment_id": self.consignment_id,
                "product": self.product,
                "schema_version": self.schema_version,
                "seq": e.seq,
                "timestamp_iso": e.timestamp_iso,
                "event_type": e.event_type,
                "payload": e.payload,
            }
            if _digest(prev, body) != e.entry_hash:
                return {
                    "valid": False,
                    "broken_at_seq": i,
                    "reason": "entry_hash_mismatch",
                }
            prev = e.entry_hash
        return {"valid": True, "entries": len(self.entries), "head_hash": prev}

    # --- sealing --------------------------------------------------------
    def seal(self, facility_key: bytes, facility_id: str) -> dict:
        """Close the chain and sign the head. This is the certificate."""
        head = self.head_hash
        sealed_at = datetime.now(timezone.utc).isoformat()
        signed_body = _canonical(
            {
                "consignment_id": self.consignment_id,
                "product": self.product,
                "facility_id": facility_id,
                "head_hash": head,
                "entry_count": len(self.entries),
                "sealed_at": sealed_at,
                "schema_version": self.schema_version,
            }
        )
        signature = hmac.new(facility_key, signed_body, hashlib.sha256).hexdigest()
        return {
            "certificate_version": self.schema_version,
            "consignment_id": self.consignment_id,
            "product": self.product,
            "facility_id": facility_id,
            "sealed_at": sealed_at,
            "entry_count": len(self.entries),
            "head_hash": head,
            "algorithm": "HMAC-SHA256",
            "signature": signature,
            # Sealing is the DEPOT's attestation. It is not a delivery. The
            # record stays provisional, and its verdict withheld, until the
            # receiving facility countersigns with `confirm_receipt`.
            "state": "provisional",
            "entries": [e.as_dict() for e in self.entries],
        }

    @staticmethod
    def confirm_receipt(certificate: dict, receiver_key: bytes,
                        receiver_facility_id: str,
                        received_by: str | None = None) -> dict:
        """Countersign a sealed certificate at the point of delivery.

        A certificate signed only by the depot says "we dispatched this and this
        is what our record shows". It does not say anybody received it. Those
        are different claims, and a chain of custody that cannot tell them apart
        is not a chain of custody: it is one party's account of a handover.

        So a certificate is issued PROVISIONAL and its verdict is withheld. The
        receiving facility confirms with its own key on arrival, which adds a
        second signature over the first, and only then is the record FINAL and
        the verdict shown.

        The counter-signature covers the depot's signature, not just the head
        hash. That ordering is the point: the receiver is attesting to the exact
        document the depot produced, so neither party can later present a
        version the other did not see.

        Nothing is encrypted. An audit record that becomes unreadable when a key
        is lost is a worse record than one anybody can read and nobody can
        forge, and a receiver holding the only key to open it could refuse to
        open it, which is the opposite of what a countersignature is for.
        """
        if not certificate.get("signature"):
            raise ValueError("a certificate must be sealed before it can be "
                             "confirmed at delivery")
        confirmed_at = datetime.now(timezone.utc).isoformat()
        signed_body = _canonical({
            "consignment_id": certificate["consignment_id"],
            "head_hash": certificate["head_hash"],
            "dispatch_signature": certificate["signature"],
            "receiver_facility_id": receiver_facility_id,
            "confirmed_at": confirmed_at,
            "schema_version": certificate.get("certificate_version",
                                              RECORD_SCHEMA_VERSION),
        })
        countersignature = hmac.new(receiver_key, signed_body,
                                    hashlib.sha256).hexdigest()
        receipt = {
            "receiver_facility_id": receiver_facility_id,
            "confirmed_at": confirmed_at,
            "algorithm": "HMAC-SHA256",
            "countersignature": countersignature,
        }
        if received_by:
            receipt["received_by"] = received_by
        confirmed = dict(certificate)
        confirmed["receipt"] = receipt
        confirmed["state"] = "final"
        return confirmed

    @staticmethod
    def verify_receipt(certificate: dict, receiver_key: bytes) -> bool | None:
        """Check the delivery countersignature. None when there is not one yet.

        None and False are deliberately different: a certificate nobody has
        confirmed is provisional, and a certificate whose confirmation does not
        check out is broken. Collapsing them would let the second hide inside
        the first.
        """
        receipt = certificate.get("receipt")
        if not receipt or not receipt.get("countersignature"):
            return None
        signed_body = _canonical({
            "consignment_id": certificate["consignment_id"],
            "head_hash": certificate["head_hash"],
            "dispatch_signature": certificate["signature"],
            "receiver_facility_id": receipt["receiver_facility_id"],
            "confirmed_at": receipt["confirmed_at"],
            "schema_version": certificate.get("certificate_version",
                                              RECORD_SCHEMA_VERSION),
        })
        expected = hmac.new(receiver_key, signed_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, receipt["countersignature"])

    @staticmethod
    def certificate_state(certificate: dict) -> str:
        """`provisional` until the receiving facility has confirmed, then
        `final`. The verdict is only shown on a final certificate."""
        if certificate.get("receipt", {}).get("countersignature"):
            return "final"
        return "provisional"

    @staticmethod
    def embedded_entries_valid(certificate: dict) -> bool | None:
        """Do the entries CARRIED IN the certificate rebuild its signed head?

        The signature covers `head_hash` and `entry_count`, not the entries
        themselves. The entries are what a reader of the document actually
        sees (the journey, the temperatures, the verdict inputs), so a copy
        whose entries had been edited while `head_hash` was left alone would
        otherwise carry a valid seal over facts nobody signed. Recomputing the
        chain from the embedded entries closes that gap: any edit to any entry
        changes the head it rebuilds to.

        None when the certificate carries no entries at all, which is a
        legitimate compact form and is not the same thing as a mismatch.
        """
        entries = certificate.get("entries")
        if not entries:
            return None
        try:
            rebuilt = CustodyChain(
                consignment_id=certificate["consignment_id"],
                product=certificate["product"],
                schema_version=certificate.get("certificate_version",
                                               RECORD_SCHEMA_VERSION))
            for e in entries:
                rebuilt.entries.append(CustodyEntry(
                    seq=int(e["seq"]), timestamp_iso=e["timestamp_iso"],
                    event_type=e["event_type"], payload=e["payload"],
                    prev_hash=e["prev_hash"], entry_hash=e["entry_hash"]))
        except (KeyError, TypeError, ValueError):
            return False
        check = rebuilt.verify()
        return bool(check.get("valid")
                    and check.get("head_hash") == certificate.get("head_hash")
                    and len(entries) == int(certificate.get("entry_count", -1)))

    @staticmethod
    def verify_seal(certificate: dict, facility_key: bytes) -> bool:
        """Independently check a certificate's signature (constant-time).

        A certificate that carries its entries must also have entries that
        rebuild the signed head (`embedded_entries_valid`). Otherwise the
        signature would vouch for a document whose visible content had been
        changed underneath it.
        """
        if CustodyChain.embedded_entries_valid(certificate) is False:
            return False
        signed_body = _canonical(
            {
                "consignment_id": certificate["consignment_id"],
                "product": certificate["product"],
                "facility_id": certificate["facility_id"],
                "head_hash": certificate["head_hash"],
                "entry_count": certificate["entry_count"],
                "sealed_at": certificate["sealed_at"],
                "schema_version": certificate.get(
                    "certificate_version", RECORD_SCHEMA_VERSION
                ),
            }
        )
        expected = hmac.new(facility_key, signed_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, certificate["signature"])


# ---------------------------------------------------------------------------
# EPI stock-system handoff
# ---------------------------------------------------------------------------
def to_epi_stock_event(certificate: dict, exposure: dict) -> dict:
    """Project a sealed certificate into a stock-management event.

    This is the bridge that makes the record a Track 3 workflow contribution
    rather than a receipt: the provincial stock system receives a disposition
    (usable / review / discard) with the evidence hash that justifies it, so
    "discard" becomes an auditable, attributable decision instead of a line on
    a tally sheet. Field names follow the shape of a generic stock-adjustment
    message and must be mapped to whichever system the province runs
    (Stock Visibility System / RxSolution) at integration time.
    """
    verdict = exposure.get("verdict", {})
    return {
        "event_type": "cold_chain_disposition",
        "consignment_id": certificate["consignment_id"],
        "product": certificate["product"],
        "facility_id": certificate["facility_id"],
        "disposition": verdict.get("status"),
        "reason_code": verdict.get("reason"),
        "reason_detail": verdict.get("detail"),
        "mkt_c": exposure.get("mkt_c"),
        "vvm_budget_used_fraction": exposure.get("vvm_budget_used_fraction"),
        "freeze_event": exposure.get("freeze_event"),
        "evidence_head_hash": certificate["head_hash"],
        "evidence_signature": certificate["signature"],
        "sealed_at": certificate["sealed_at"],
    }
