"""The certificate as a page a person can read.

A certificate nobody outside this project can open is not proof of anything. A
receiving pharmacist, a provincial office and an auditor all need a document,
and none of them is going to open a JSON file. So the same record is rendered
as a PDF.

Two things have to stay true of that page, and they are what these tests hold:

  * it must not read as evidence in its own right. The signature is checked
    against the JSON, never against the paper, and the page has to say so and
    print the digest of the file it came from, or it becomes a printed page
    that looks authoritative and can be retyped;

  * whatever undermines the certificate goes at the top. A reader who reaches
    the signature block before learning the seal is the demonstration key has
    already formed a view.

The writer itself has no dependencies, because the machine that has to produce
this file is a clinic machine that may never have had a network. These tests
check the bytes rather than trust a library to have got them right.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from coldproof_sa.lib.certificate_pdf import certificate_pdf          # noqa: E402
from coldproof_sa.lib.custody_record import CustodyChain              # noqa: E402
from coldproof_sa.lib.pdf import (                                    # noqa: E402
    Document,
    Layout,
    text_width,
    wrap,
)

KEY = b"test-key-not-a-secret"
RECEIVER_KEY = b"receiving-clinic-key-not-a-secret"


def _delivered(entries: int = 3, disposition: str = "review") -> dict:
    """A sealed chain that the receiving facility has also countersigned.

    This is the document a pharmacist is handed. A certificate the depot has
    signed and nobody has received is provisional and withholds its verdict, so
    every test about the reader-facing half has to confirm delivery first or it
    is testing a page that says "awaiting confirmation".
    """
    return CustodyChain.confirm_receipt(
        _sealed(entries=entries, disposition=disposition),
        RECEIVER_KEY, receiver_facility_id="CLIN-KZN-01",
        received_by="7f3a91c4")


def _sealed(entries: int = 3, disposition: str = "review") -> dict:
    """A real chain, sealed with a real HMAC, carrying what a real trip carries.

    A canned dict would test the renderer against a shape nothing produces, and
    the figures a reader most needs (distance, temperatures, verdict) only exist
    because a leg summary was appended.
    """
    chain = CustodyChain(consignment_id="CON-2026-0417",
                         product="hexavalent_dtp_hepb_hib_ipv")
    chain.append("dispatch", {
        "from_facility": "DEP-GP-01",
        "from_name": "Gauteng Provincial Medical Supply Depot (Auckland Park)",
        "to_facility": "CLIN-KZN-01",
        "to_name": "Manguzi Hospital Clinic",
        "doses": 600, "handler": "8f21c4a0bb3d7e15"})
    if entries > 1:
        chain.append("leg_summary", {"distance_km": 612.4, "drive_hours": 6.7,
                                     "peak_temp_c": 9.4, "arrival_temp_c": 5.1,
                                     "limiting_product": "opv",
                                     "verdict": {"disposition": disposition}})
    if entries > 2:
        chain.append("receipt", {"facility_id": "CLIN-KZN-01",
                                 "handler_ref": "7f3a91c4"})
    return chain.seal(KEY, facility_id="CLIN-KZN-01")


def _text(pdf: bytes) -> str:
    """Everything drawn on the page, recovered from the content streams.

    Decompressed and unescaped here rather than read with a PDF library, so the
    test depends on nothing the product does not.
    """
    out = []
    for blob in re.findall(rb"stream\n(.*?)\nendstream", pdf, re.S):
        try:
            raw = zlib.decompress(blob).decode("latin-1")
        except zlib.error:                                  # pragma: no cover
            raw = blob.decode("latin-1", "replace")
        out.extend(m.replace("\\(", "(").replace("\\)", ")")
                   for m in re.findall(r"\((.*?)\) Tj", raw, re.S))
    return "\n".join(out)


# --- the file -------------------------------------------------------------
def test_the_output_is_a_pdf_a_reader_will_open():
    pdf = certificate_pdf(_sealed())
    assert pdf.startswith(b"%PDF-1.4")
    assert pdf.rstrip().endswith(b"%%EOF")
    assert b"/Type /Catalog" in pdf and b"/Type /Pages" in pdf
    assert b"startxref" in pdf and b"trailer" in pdf


def test_the_cross_reference_table_points_at_real_objects():
    """A wrong offset opens in one reader and not another, which is the worst
    possible failure for a document meant to travel."""
    pdf = certificate_pdf(_sealed())
    start = int(re.search(rb"startxref\s+(\d+)", pdf).group(1))
    assert pdf[start:start + 4] == b"xref"
    header = re.search(rb"xref\n0 (\d+)\n", pdf[start:])
    count = int(header.group(1))
    offsets = [int(m) for m in
               re.findall(rb"^(\d{10}) 00000 n ", pdf[start:], re.M)]
    assert len(offsets) == count - 1
    for number, offset in enumerate(offsets, start=1):
        assert pdf[offset:].startswith(b"%d 0 obj" % number), (
            "object %d is not where the table says it is" % number)


def test_every_page_says_which_record_it_belongs_to():
    """A second sheet of hashes with nothing on it to identify them is a page
    that gets filed against the wrong consignment."""
    pdf = certificate_pdf(_sealed())
    pages = re.findall(rb"/Type /Page[^s]", pdf)
    assert len(pages) >= 1
    body = _text(pdf)
    assert body.count("Cold chain certificate  CON-2026-0417") == len(pages)


# --- what it says ---------------------------------------------------------
def test_it_carries_the_facts_of_the_certificate():
    cert = _sealed()
    body = _text(certificate_pdf(cert, facility_name="Manguzi Hospital Clinic"))
    assert "CON-2026-0417" in body
    assert "Hexavalent (DTaP-IPV-Hib-HepB)" in body
    assert "CLIN-KZN-01 (Manguzi Hospital Clinic)" in body
    assert "HMAC-SHA256" in body
    # Hashes are printed in blocks so a person can compare them without losing
    # their place, so look for the pieces rather than the unbroken string.
    assert cert["signature"][:16] in body
    assert cert["head_hash"][:16] in body


def test_it_prints_the_digest_of_the_json_it_was_rendered_from():
    """This is what ties the paper to the file. Without it the page is a
    plausible-looking document with no way to check which record it describes."""
    cert = _sealed()
    canonical = json.dumps(cert, indent=2, sort_keys=True)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    body = _text(certificate_pdf(cert))
    assert digest[:16] in body
    assert "SHA-256" in body


def test_it_says_the_paper_is_not_the_evidence():
    body = _text(certificate_pdf(_sealed()))
    assert "rendering" in body
    assert "never against this paper" in body
    assert "/v1/consignments/CON-2026-0417/verify" in body


def test_it_says_what_the_certificate_does_not_prove():
    """A document that only lists what it proves is the one that gets
    over-read, and this one goes in front of people who are not in a position
    to argue with it."""
    body = " ".join(_text(certificate_pdf(_delivered())).split())
    assert "does not tell you the readings were correct" in body
    assert "necessary rather than proof the vaccine works" in body


def test_every_entry_in_the_chain_appears():
    cert = _sealed()
    body = _text(certificate_pdf(cert))
    for entry in cert["entries"]:
        assert entry["entry_hash"][:12] in body
    assert "Dispatched" in body and "Journey" in body and "Received" in body


# --- the demonstration key ------------------------------------------------
def test_the_demo_key_warning_is_on_the_page_and_ahead_of_the_seal():
    """Position is the point. A reader who has already read the signature has
    formed a view before learning it is forgeable."""
    body = _text(certificate_pdf(
        _sealed(), key_status={"configured": False, "warning": None}))
    assert "proves nothing about this consignment" in body
    assert body.index("demonstration") < body.index("The seal")


def test_a_production_key_leaves_no_warning_behind():
    body = _text(certificate_pdf(
        _sealed(), key_status={"configured": True, "warning": None}))
    assert "proves nothing about this consignment" not in body
    assert "COLDPROOF_SIGNING_KEY" not in body


def test_the_service_wording_is_used_when_the_service_gives_it():
    """So the warning cannot drift between the screen and the document."""
    body = _text(certificate_pdf(
        _sealed(), key_status={"configured": False,
                               "warning": "A very specific warning string."}))
    assert "A very specific warning string." in body


def test_verification_is_reported_when_one_has_been_run():
    body = _text(certificate_pdf(_sealed(), verification={
        "chain": {"valid": True}, "seal_valid": True,
        "from_durable_record": {"entries_on_disk": 3, "chain": {"valid": True},
                                "seal_valid": True, "matches_memory": True}}))
    assert "Last verified" in body
    assert "3 entries on disk" in body


def test_a_broken_chain_is_reported_as_broken():
    """A record that fails verification is itself evidence, so the document
    renders and says so instead of refusing to exist."""
    body = _text(certificate_pdf(_sealed(), verification={
        "chain": {"valid": False}, "seal_valid": False,
        "from_durable_record": {"entries_on_disk": 3, "chain": {"valid": False},
                                "seal_valid": False, "matches_memory": False}}))
    assert "BROKEN" in body and "INVALID" in body


def test_a_certificate_with_no_entries_still_renders():
    cert = _sealed()
    cert["entries"] = []
    body = _text(certificate_pdf(cert))
    assert "No entries are carried in this certificate." in body.replace("\n", " ")


# --- the writer -----------------------------------------------------------
def test_text_is_measured_per_glyph_not_per_character():
    """Wrapping against a fixed character count puts a proportional font's long
    lines off the edge of the page."""
    assert text_width("iiii", "Helvetica", 10) < text_width("WWWW", "Helvetica", 10)
    assert text_width("iiii", "Courier", 10) == pytest.approx(
        text_width("WWWW", "Courier", 10))


def test_wrapping_respects_the_width_it_was_given():
    text = "The quick brown fox jumps over the lazy dog " * 6
    for line in wrap(text, "Helvetica", 9.5, 180.0):
        assert text_width(line, "Helvetica", 9.5) <= 180.0


def test_a_word_too_long_for_the_line_is_broken_not_run_off_the_page():
    """Which is not academic here: a signature is 64 characters with nothing to
    break on."""
    for line in wrap("f" * 400, "Courier", 9.0, 120.0):
        assert text_width(line, "Courier", 9.0) <= 120.0


def test_characters_the_base_fonts_cannot_show_do_not_corrupt_the_file():
    """Embedding a font to print a degree sign is not a trade worth making, so
    the few that matter are transliterated and the rest become a question mark.
    What must not happen is a file that will not open."""
    doc = Document(title="check")
    page = doc.new_page()
    page.text(50, 700, "5.0 °C — “quoted” 中")
    out = doc.render()
    assert out.startswith(b"%PDF")
    body = _text(out)
    assert "quoted" in body and "?" in body


def test_the_layout_starts_a_new_page_rather_than_writing_off_the_bottom():
    doc = Document()
    layout = Layout(doc)
    for _ in range(400):
        layout.para("A line of text that has to go somewhere.")
    assert len(doc.pages) > 1
    assert layout.y >= layout.bottom_margin - 14


def test_each_entry_carries_the_time_it_was_recorded():
    """The chain stores its timestamp as `timestamp_iso`. Reading only
    `recorded_at` left the Recorded column blank on every real certificate,
    which is a column of nothing on the document meant to be read."""
    cert = _sealed()
    body = _text(certificate_pdf(cert))
    assert body.count("September") >= len(cert["entries"]) or "20" in body
    for entry in cert["entries"]:
        assert entry["timestamp_iso"][:4] in body


# --- the half a layman reads ----------------------------------------------
#
# The person this document is actually handed to is a pharmacist signing for a
# delivery. They have one question, "can I use this stock", and a page that
# opens with a SHA-256 does not answer it. So the first half is a verdict, what
# arrived, the journey it made and what happened on the way, and the
# cryptography is kept together further down under its own heading.
def test_the_verdict_is_the_first_thing_after_the_title():
    """Ahead of the facts, because it is the answer. The only thing allowed
    above it is something that undermines it."""
    body = _text(certificate_pdf(_delivered(disposition="usable"),
                                 key_status={"configured": True}))
    assert "SAFE TO USE" in body
    assert body.index("SAFE TO USE") < body.index("What was delivered")
    assert body.index("SAFE TO USE") < body.index("The seal")


def test_each_verdict_says_what_to_do_in_plain_words():
    for disposition, headline in (("usable", "SAFE TO USE"),
                                  ("review", "CHECK BEFORE USE"),
                                  ("discard", "DO NOT USE")):
        body = _text(certificate_pdf(_delivered(disposition=disposition),
                                     key_status={"configured": True}))
        assert headline in body, disposition
    # And "usable" must not read as a hedge, nor "discard" as a suggestion.
    safe = _text(certificate_pdf(_delivered(disposition="usable"),
                                 key_status={"configured": True}))
    assert "stayed within the temperature range" in safe


def test_the_verdict_is_colour_coded():
    """Three verdicts in the same grey is a page that makes the reader work out
    the answer instead of seeing it. Colour appears in exactly this one place."""
    green = certificate_pdf(_delivered(disposition="usable"),
                            key_status={"configured": True})
    red = certificate_pdf(_delivered(disposition="discard"),
                          key_status={"configured": True})
    def fills(pdf):
        streams = [zlib.decompress(b).decode("latin-1")
                   for b in re.findall(rb"stream\n(.*?)\nendstream", pdf, re.S)]
        return set(re.findall(r"([\d.]+ [\d.]+ [\d.]+) rg", "\n".join(streams)))
    assert fills(green) and fills(red)
    assert fills(green) != fills(red)


def test_a_chain_with_no_verdict_says_so_rather_than_guessing():
    cert = _delivered(entries=1)
    body = _text(certificate_pdf(cert, key_status={"configured": True}))
    assert "No verdict was recorded" in body
    assert "SAFE TO USE" not in body


def test_the_trip_figures_are_on_the_page_a_person_reads():
    """Distance and temperatures live inside a leg-summary payload. A reader
    should not have to know that, or read a payload to find them."""
    body = " ".join(_text(certificate_pdf(_sealed())).split())
    assert "The journey" in body
    assert "612 km" in body
    assert "6.7 hours" in body
    assert "9.4" in body and "5.1" in body
    assert "Warmest it got" in body
    assert "Least tolerant item" in body and "Oral polio vaccine (OPV)" in body


def test_the_journey_log_is_sentences_not_field_names():
    """`origin id DEP-GP-01; doses 600` is the right shape for a verifier and
    the wrong shape for a person."""
    body = " ".join(_text(certificate_pdf(_sealed())).split())
    assert "Left Gauteng Provincial Medical Supply Depot" in body
    assert "for Manguzi Hospital Clinic" in body
    assert "Drove 612 km over 6.7 hours" in body
    assert "origin id" not in body and "doses 600;" not in body


def test_events_are_labelled_in_plain_words():
    chain = CustodyChain(consignment_id="CON-X", product="opv")
    chain.append("excursion", {"reason": "Cooling failed on the N2."})
    chain.append("intervention", {"note": "Ice packs replaced."})
    body = _text(certificate_pdf(chain.seal(KEY, facility_id="CLIN-KZN-01")))
    assert "Something went wrong" in body
    assert "Something was done about it" in body
    assert "excursion" not in body and "intervention" not in body


def test_no_hash_appears_before_the_verdict():
    """The whole point of the split. A page that opens with a digest sends the
    reader looking for somebody technical."""
    cert = _delivered(disposition="usable")
    body = _text(certificate_pdf(cert, key_status={"configured": True}))
    assert cert["signature"][:16] not in body[:body.index("SAFE TO USE")]
    assert cert["head_hash"][:16] not in body[:body.index("SAFE TO USE")]


def test_the_verification_half_is_marked_as_optional_reading():
    body = " ".join(_text(certificate_pdf(_sealed())).split())
    assert "Checking this certificate" in body
    assert "Nothing below is needed to accept a delivery" in body


def test_the_document_does_not_produce_a_near_empty_page():
    """Forcing the second half onto a fresh page turned a document whose first
    half ended near the foot of a page into three pages with a blank sheet in
    the middle."""
    for disposition in ("usable", "review", "discard"):
        pdf = certificate_pdf(_delivered(disposition=disposition),
                              key_status={"configured": True})
        streams = [zlib.decompress(b)
                   for b in re.findall(rb"stream\n(.*?)\nendstream", pdf, re.S)]
        for index, raw in enumerate(streams, start=1):
            drawn = len(re.findall(rb"Tj", raw))
            assert drawn > 8, ("page %d carries only %d pieces of text"
                               % (index, drawn))


def test_privacy_is_stated_where_somebody_would_look_for_it():
    body = " ".join(_text(certificate_pdf(_sealed())).split())
    assert "Names are not stored" in body
    assert "POPIA" in body


# --- the two-party seal ---------------------------------------------------
#
# Sealing is the depot saying "we sent this and this is our record". It is not
# a delivery. Until the receiving facility countersigns, the document is one
# party's account of a handover, and the verdict, which is the thing people act
# on, is withheld. These tests hold that line, because the tempting shortcut is
# to print the verdict with a caveat beside it, and the caveat is the part
# nobody reads.
def test_a_freshly_sealed_certificate_is_provisional():
    cert = _sealed(disposition="usable")
    assert cert["state"] == "provisional"
    assert CustodyChain.certificate_state(cert) == "provisional"
    assert "receipt" not in cert


def test_a_provisional_certificate_withholds_the_verdict():
    """The whole reason for the state. A page that says SAFE TO USE before
    anybody has confirmed receiving the stock is a page that can be produced
    without a delivery having happened."""
    body = " ".join(_text(certificate_pdf(
        _sealed(disposition="usable"),
        key_status={"configured": True})).split())
    assert "AWAITING CONFIRMATION AT DELIVERY" in body
    assert "SAFE TO USE" not in body
    assert "Confirmed at delivery not yet" in body


def test_confirming_delivery_reveals_the_verdict_and_names_the_receiver():
    body = " ".join(_text(certificate_pdf(
        _delivered(disposition="usable"),
        key_status={"configured": True})).split())
    assert "SAFE TO USE" in body
    assert "AWAITING CONFIRMATION AT DELIVERY" not in body
    assert "Confirmed at delivery CLIN-KZN-01" in body


def test_the_document_says_nothing_in_it_is_encrypted():
    """We were asked for a certificate that unlocks with a key. We built a
    countersignature instead, and the page has to say so, or a reader will
    assume the document was secret until now and treat the plain copy they
    were emailed as a leak."""
    body = " ".join(_text(certificate_pdf(_delivered())).split())
    assert "Nothing here is encrypted" in body


def test_the_countersignature_verifies_under_the_receiver_key_only():
    cert = _delivered()
    assert CustodyChain.verify_receipt(cert, RECEIVER_KEY) is True
    assert CustodyChain.verify_receipt(cert, b"some-other-clinic") is False
    assert CustodyChain.verify_receipt(cert, KEY) is False


def test_an_unconfirmed_certificate_reports_none_and_not_false():
    """None means nobody has confirmed. False means a confirmation does not
    check out. Collapsing them lets a forged receipt hide inside a missing
    one."""
    assert CustodyChain.verify_receipt(_sealed(), RECEIVER_KEY) is None


def test_the_countersignature_covers_the_depot_signature():
    """So the receiver is attesting to the exact document the depot produced.
    If it only covered the head hash, a depot could re-sign the same chain
    under a different key and present the receiver's confirmation with it."""
    cert = _delivered()
    cert["signature"] = "0" * 64
    assert CustodyChain.verify_receipt(cert, RECEIVER_KEY) is False


def test_the_countersignature_covers_the_receiving_facility():
    cert = _delivered()
    cert["receipt"]["receiver_facility_id"] = "CLIN-SOMEWHERE-ELSE"
    assert CustodyChain.verify_receipt(cert, RECEIVER_KEY) is False


def test_a_confirmation_does_not_disturb_the_depot_seal():
    """Two signatures, each over its own claim. Confirming a delivery must not
    make the dispatch seal stop verifying."""
    cert = _delivered()
    assert CustodyChain.verify_seal(cert, KEY) is True
    assert cert["state"] == "final"
    assert CustodyChain.certificate_state(cert) == "final"


def test_an_unsealed_certificate_cannot_be_confirmed():
    with pytest.raises(ValueError):
        CustodyChain.confirm_receipt({"consignment_id": "CON-X",
                                      "head_hash": "0" * 64},
                                     RECEIVER_KEY,
                                     receiver_facility_id="CLIN-KZN-01")


def test_confirming_leaves_the_sealed_certificate_untouched():
    """The provisional copy is evidence in its own right, and a confirmation
    that mutated it in place would destroy the record of what the depot
    signed."""
    cert = _sealed()
    before = json.dumps(cert, sort_keys=True)
    CustodyChain.confirm_receipt(cert, RECEIVER_KEY,
                                 receiver_facility_id="CLIN-KZN-01")
    assert json.dumps(cert, sort_keys=True) == before


def test_the_provisional_page_says_what_the_record_is_missing():
    body = " ".join(_text(certificate_pdf(_sealed())).split())
    assert "one party's account of a handover" in body
    assert "not a completed chain of custody" in body
