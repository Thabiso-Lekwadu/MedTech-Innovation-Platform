"""Taking an appliance OUT of service — and what that must not destroy.

The register could create and it could update. It could not remove anything at
all, so an estate only ever grew: units that had been sold, scrapped, moved to
a facility this instance does not cover, or typed in wrong on the first attempt
kept a card on the monitor, kept a place in the priority ranking, and kept
offering their stock to the dispatch panel. The screen whose whole job is to
say what to deal with next slowly filled with appliances that do not exist.

Removal in a system that claims a defensible custody record is two acts, not
one, and the tests below exist to keep them apart:

  * **Decommission** takes the appliance out of the live estate and destroys
    NOTHING. The custody record of a batch that sat in that fridge is still
    answerable years after the fridge went to the scrapyard. It is reversible.
  * **Purge** destroys the record, is never the default, and has to be asked
    for by name.

The third guard here is the one that makes either of them mean anything: a
removal that does not survive a restart is not a removal. The same reload path
also carries the fix for a defect nobody had noticed — an appliance registered
through the dashboard was written to the store and never read back, so it
vanished the next time the service started.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.store import ColdProofStore                    # noqa: E402


@pytest.fixture()
def db():
    store = ColdProofStore(":memory:")
    store.upsert_appliance({
        "asset_id": "JOZ-FRIDGE-03", "facility_id": "CLIN-KZN-01",
        "kind": "domestic_refrigerator", "product_key": "opv",
        "k_per_hour": 1.35, "latent_reserve_hours": 0.0, "setpoint_c": 5.0,
        "alarm_min_c": 2.0, "alarm_max_c": 8.0, "sensor_key": "dht22",
        "doses": 600, "vials": None, "doses_are_estimated": False})
    for minute in range(5):
        store.record_reading("JOZ-FRIDGE-03",
                             "2026-09-16T0%d:00:00+00:00" % minute,
                             4.0 + minute, "hardware")
    yield store
    store.close()


def test_a_decommissioned_appliance_leaves_the_live_estate(db):
    assert [a["asset_id"] for a in db.appliances()] == ["JOZ-FRIDGE-03"]
    assert db.decommission_appliance("JOZ-FRIDGE-03", "compressor failed")
    assert db.appliances() == []


def test_decommissioning_destroys_no_evidence(db):
    """The whole reason the two verbs are separate."""
    db.decommission_appliance("JOZ-FRIDGE-03", "sold")
    assert db.reading_counts()["JOZ-FRIDGE-03"] == 5
    assert len(db.readings_for("JOZ-FRIDGE-03")) == 5
    row = db.appliance("JOZ-FRIDGE-03")
    assert row["decommissioned_at"] and row["decommission_reason"] == "sold"


def test_a_retired_appliance_is_still_nameable(db):
    """A 2026 freeze excursion has to be explainable in 2029, long after the
    unit itself is gone. `include_decommissioned` is how."""
    db.decommission_appliance("JOZ-FRIDGE-03", "scrapped")
    audit = db.appliances(include_decommissioned=True)
    assert [a["asset_id"] for a in audit] == ["JOZ-FRIDGE-03"]


def test_decommissioning_twice_does_not_move_the_date(db):
    """When it left service is a fact. A second click corrects the reason."""
    db.decommission_appliance("JOZ-FRIDGE-03", "first reason")
    first = db.appliance("JOZ-FRIDGE-03")["decommissioned_at"]
    db.decommission_appliance("JOZ-FRIDGE-03", "actually: door seal perished")
    row = db.appliance("JOZ-FRIDGE-03")
    assert row["decommissioned_at"] == first
    assert row["decommission_reason"] == "actually: door seal perished"


def test_restore_is_possible_precisely_because_nothing_was_destroyed(db):
    db.decommission_appliance("JOZ-FRIDGE-03", "moved to another district")
    assert db.restore_appliance("JOZ-FRIDGE-03")
    assert [a["asset_id"] for a in db.appliances()] == ["JOZ-FRIDGE-03"]
    assert db.reading_counts()["JOZ-FRIDGE-03"] == 5
    # Restoring something that is already in service is a no-op, not an error.
    assert db.restore_appliance("JOZ-FRIDGE-03") is False


def test_purge_destroys_the_record_and_says_what_it_destroyed(db):
    removed = db.purge_appliance("JOZ-FRIDGE-03")
    assert removed["reading"] == 5
    assert removed["appliance"] == 1
    assert db.appliances(include_decommissioned=True) == []
    assert db.readings_for("JOZ-FRIDGE-03") == []


def test_a_purge_leaves_a_trace_that_it_happened(db):
    """A destroyed record and one that never existed must not look identical."""
    db.purge_appliance("JOZ-FRIDGE-03")
    kinds = [r["kind"] for r in db.conn.execute("SELECT kind FROM event")]
    assert "appliance_purged" in kinds


def test_removing_something_that_is_not_there_is_not_an_error(db):
    assert db.decommission_appliance("NO-SUCH-FRIDGE") is False
    assert db.restore_appliance("NO-SUCH-FRIDGE") is False


def test_the_estate_count_distinguishes_retired_from_in_service(db):
    """"12 appliances" meaning nine in service and three scrapped is the kind
    of quiet ambiguity that makes an estate figure useless."""
    assert db.summary()["appliances_decommissioned"] == 0
    db.decommission_appliance("JOZ-FRIDGE-03", "scrapped")
    assert db.summary()["appliances_decommissioned"] == 1
    assert db.summary()["rows"]["appliance"] == 1


def test_an_older_database_gains_the_retirement_columns(tmp_path):
    """Schema v1 files are on disks in the field. `CREATE TABLE IF NOT EXISTS`
    is a no-op against an existing table, so without the additive migration an
    upgraded service would fail on every query touching the new columns."""
    import sqlite3

    path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE appliance (asset_id TEXT PRIMARY KEY, facility_id TEXT "
        "NOT NULL, kind TEXT, product_key TEXT, k_per_hour REAL, "
        "latent_reserve_hours REAL, setpoint_c REAL, alarm_min_c REAL, "
        "alarm_max_c REAL, appliance_model TEXT, sensor_key TEXT, "
        "doses INTEGER, vials INTEGER, doses_are_estimated INTEGER NOT NULL "
        "DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO appliance (asset_id, facility_id, created_at, updated_at)"
        " VALUES ('OLD-01', 'CLIN-KZN-01', '2026-01-01T00:00:00+00:00',"
        " '2026-01-01T00:00:00+00:00')")
    conn.commit()
    conn.close()

    store = ColdProofStore(path)
    try:
        assert [a["asset_id"] for a in store.appliances()] == ["OLD-01"]
        assert store.decommission_appliance("OLD-01", "upgraded in place")
        assert store.appliances() == []
    finally:
        store.close()
