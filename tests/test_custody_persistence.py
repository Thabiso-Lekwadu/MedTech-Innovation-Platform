"""The custody record, and the fact that it now exists after a restart.

This project's central claim is a tamper-evident, attributable proof that a
consignment stayed cold. Until this change the chains and the certificates
lived in two module-level dictionaries inside the API process and nowhere else,
so a deploy, a laptop lid or a crash between sealing a consignment and showing
the certificate to an auditor destroyed every custody record the service had
ever produced — silently. "Tamper-evident" is not a meaningful property of a
record that does not survive the afternoon.

The tests below cover the three things that have to be true for the feature to
mean anything:

  * the chain and its certificate come back from disk;
  * verification recomputes the digests from **the stored rows**, so a record
    altered in the database is detected rather than trusted because it came out
    of our own table;
  * the seal is checked against the certificate **as issued**, not against a
    document rebuilt from the columns — a reconstruction that verifies proves
    only that the reconstruction was self-consistent.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.custody_record import CustodyChain, CustodyEntry   # noqa: E402
from coldproof_sa.lib.store import ColdProofStore                        # noqa: E402

KEY = b"test-facility-key"


def _chain_with(store, consignment_id="CON-1"):
    chain = CustodyChain(consignment_id=consignment_id, product="opv")
    store.upsert_consignment(consignment_id, "opv", chain.schema_version,
                             "DEP-KZN-01", "CLIN-KZN-01", 600)
    for event, payload in (("dispatch", {"doses": 600}),
                           ("leg_summary", {"peak_c": 9.4, "hours": 4.2}),
                           ("receipt", {"received_by": "hashed-handle"})):
        store.append_custody_entry(consignment_id, chain.append(event, payload).as_dict())
    return chain


def _replay(store, chain):
    """Rebuild a chain from what is ON DISK, exactly as the service does."""
    rebuilt = CustodyChain(consignment_id=chain.consignment_id,
                           product=chain.product,
                           schema_version=chain.schema_version)
    for row in store.custody_entries(chain.consignment_id):
        rebuilt.entries.append(CustodyEntry(
            seq=int(row["seq"]), timestamp_iso=row["timestamp_iso"],
            event_type=row["event_type"], payload=row["payload"],
            prev_hash=row["prev_hash"], entry_hash=row["entry_hash"]))
    return rebuilt


@pytest.fixture()
def store(tmp_path):
    db = ColdProofStore(tmp_path / "custody.sqlite3")
    yield db
    db.close()


def test_a_chain_survives_the_process(store):
    chain = _chain_with(store)
    store.close()

    reopened = ColdProofStore(store.path)
    try:
        rebuilt = _replay(reopened, chain)
        assert len(rebuilt.entries) == 3
        assert rebuilt.head_hash == chain.head_hash
        assert rebuilt.verify()["valid"] is True
    finally:
        reopened.close()


def test_the_certificate_is_returned_exactly_as_issued(store):
    """Not rebuilt from the columns.

    The signature covers a canonical serialisation of specific fields. A
    document re-derived from the table and then verified would prove the
    re-derivation was self-consistent and nothing about what was handed over.
    """
    chain = _chain_with(store)
    certificate = chain.seal(KEY, facility_id="CLIN-KZN-01")
    store.record_certificate(certificate)

    back = store.certificate("CON-1")
    assert back == certificate
    assert CustodyChain.verify_seal(back, KEY) is True
    assert CustodyChain.verify_seal(back, b"a-different-key") is False


def test_a_row_altered_in_the_database_is_detected(store):
    """The property the whole design exists for."""
    chain = _chain_with(store)
    assert _replay(store, chain).verify()["valid"] is True

    conn = sqlite3.connect(store.path)
    conn.execute("UPDATE custody_entry SET payload = ? "
                 "WHERE consignment_id = ? AND seq = 1",
                 (json.dumps({"peak_c": 4.0, "hours": 4.2}), "CON-1"))
    conn.commit()
    conn.close()

    broken = _replay(store, chain).verify()
    assert broken["valid"] is False
    assert broken["broken_at_seq"] == 1
    assert broken["reason"] == "entry_hash_mismatch"


def test_removing_an_entry_invalidates_everything_after_it(store):
    chain = _chain_with(store)
    conn = sqlite3.connect(store.path)
    conn.execute("DELETE FROM custody_entry WHERE consignment_id = ? AND seq = 1",
                 ("CON-1",))
    conn.commit()
    conn.close()
    assert _replay(store, chain).verify()["valid"] is False


def test_a_replayed_append_cannot_write_a_second_entry_at_one_sequence(store):
    """The chain is append-only, and a retry must not be able to fork it."""
    chain = _chain_with(store)
    first = store.custody_entries("CON-1")[1]
    store.append_custody_entry("CON-1", {**first, "payload": {"tampered": True}})
    rows = store.custody_entries("CON-1")
    assert len(rows) == 3
    assert rows[1]["payload"] == {"peak_c": 9.4, "hours": 4.2}


def test_an_unsealed_consignment_has_no_certificate(store):
    _chain_with(store)
    assert store.certificate("CON-1") is None
    listed = store.consignments()
    assert listed[0]["entry_count"] == 3
    assert listed[0]["sealed_at"] is None


def test_the_listing_reports_what_is_sealed(store):
    chain = _chain_with(store)
    store.record_certificate(chain.seal(KEY, facility_id="CLIN-KZN-01"))
    row = store.consignments()[0]
    assert row["sealed_at"]
    assert row["doses"] == 600
    assert row["origin_id"] == "DEP-KZN-01"


def test_a_confirmed_delivery_survives_a_restart(store):
    """The countersignature is half the record. A certificate that came back
    from disk having forgotten it would read as provisional forever, and the
    receiving facility would be asked to confirm a delivery it already made."""
    receiver_key = b"the-clinics-own-key"
    chain = _chain_with(store)
    provisional = chain.seal(KEY, facility_id="CLIN-KZN-01")
    store.record_certificate(provisional)

    confirmed = CustodyChain.confirm_receipt(
        provisional, receiver_key, receiver_facility_id="CLIN-KZN-01",
        received_by="9c2f00a1")
    store.record_certificate(confirmed)

    back = store.certificate("CON-1")
    assert CustodyChain.certificate_state(back) == "final"
    assert CustodyChain.verify_receipt(back, receiver_key) is True
    assert CustodyChain.verify_receipt(back, b"a-different-clinic") is False
    # And the depot's own signature is untouched by the second one.
    assert CustodyChain.verify_seal(back, KEY) is True
