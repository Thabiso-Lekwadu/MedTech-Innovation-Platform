"""The certificate as a page a person can read.

The JSON certificate is the artefact that gets verified. This is the same record
laid out for the people who actually receive it: a pharmacist signing for a
delivery, a provincial office filing it, an auditor pulling it out a year later.
None of them is going to open a JSON file, and none of them needs a SHA-256 to
answer the question they came with, which is "can I use this stock?".

So the document has two halves and they are kept apart on purpose.

**The first page answers the question.** A verdict in plain words at the top,
what was delivered, the journey it made, the temperatures it saw, and what
happened on the way written as sentences. No hashes. Somebody who reads only
this page has everything they need to accept or reject a consignment.

**The second page is for checking it.** The seal, the digests, the entry-by-entry
chain and the three ways to verify. Somebody disputing the record reads this.

Two rules survive from the first version, because both exist to stop the paper
being mistaken for the proof.

The PDF is not evidence on its own. It is a rendering, a rendering can be
retyped, and the page says so and prints the SHA-256 of the JSON it came from.
Handing somebody a printed page that looks authoritative without telling them
where the proof lives is how a document gets waved at an auditor and believed.

Whatever weakens the certificate goes first. If the record was sealed with the
demonstration key, that is the first thing on page one, above the verdict.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from .pdf import A4, Document, Layout

PRODUCT_LABEL = {
    "opv": "Oral polio vaccine (OPV)",
    "bcg": "BCG",
    "measles": "Measles",
    "rotavirus": "Rotavirus",
    "hexavalent_dtp_hepb_hib_ipv": "Hexavalent (DTaP-IPV-Hib-HepB)",
    "pcv": "Pneumococcal conjugate (PCV)",
    "hpv": "HPV",
    "td": "Td",
}

EVENT_LABEL = {
    "dispatch": "Dispatched",
    "leg_summary": "Journey",
    "receipt": "Received",
    "excursion": "Something went wrong",
    "intervention": "Something was done about it",
    "disposition": "Decision about the stock",
    "storage_summary": "Storage exposure",
}

#: The verdict, in the words a person would use, plus what to do about it and
#: the colour it wears. Colour is used in exactly one place on this document,
#: because "SAFE TO USE" and "DO NOT USE" in the same grey is a page that makes
#: a reader work the answer out instead of seeing it.
VERDICT = {
    "usable": ("SAFE TO USE",
               "This consignment stayed within the temperature range its label "
               "requires, for the whole journey.",
               (0.84, 0.93, 0.85), (0.04, 0.33, 0.16)),
    "review": ("CHECK BEFORE USE",
               "This consignment went outside its range, or something about it "
               "could not be confirmed. A pharmacist should decide before any "
               "of it is given.",
               (0.99, 0.92, 0.78), (0.50, 0.29, 0.02)),
    "discard": ("DO NOT USE",
                "This consignment went far enough outside its range that the "
                "stock should be discarded.",
                (0.98, 0.85, 0.85), (0.60, 0.09, 0.09)),
}


def _stamp(value, with_time: bool = True) -> str:
    """An ISO timestamp as something a person reads, UTC kept explicit."""
    if not value:
        return "not recorded"
    try:
        text = str(value).replace("Z", "+00:00")
        when = datetime.fromisoformat(text)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        when = when.astimezone(timezone.utc)
        return when.strftime("%d %B %Y at %H:%M UTC" if with_time
                             else "%d %B %Y")
    except Exception:
        return str(value)


def _number(value, suffix: str = "", places: int = 1):
    if value is None:
        return None
    try:
        text = ("%.*f" % (places, float(value))).rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return None
    return text + suffix


def _journey(entries: list) -> dict:
    """The trip's own figures, gathered from wherever the chain recorded them.

    A certificate should not need its reader to know that distance lives in a
    `leg_summary` payload and the destination in a `dispatch` one. Later entries
    win, because a receipt is a better account of what happened than a plan.
    """
    facts: dict = {}
    for entry in entries:
        payload = entry.get("payload")
        if not isinstance(payload, dict):
            continue
        for key in ("from_facility", "from_name", "to_facility", "to_name",
                    "doses", "distance_km", "drive_hours", "arrival_temp_c",
                    "peak_temp_c", "min_temp_c", "disposition",
                    "limiting_product", "origin_id", "destination_id"):
            if payload.get(key) is not None:
                facts[key] = payload[key]
        verdict = payload.get("verdict")
        if isinstance(verdict, dict) and verdict.get("disposition"):
            facts["disposition"] = verdict["disposition"]
        if entry.get("event_type") == "dispatch":
            facts.setdefault("dispatched_at", entry.get("timestamp_iso"))
        if entry.get("event_type") == "receipt":
            facts["received_at"] = entry.get("timestamp_iso")
    return facts


def _sentence(entry: dict) -> str:
    """One custody entry, written as something a person would say.

    The payload is a dict of field names, which is the right shape for a
    verifier and the wrong shape for a reader. `origin id DEP-GP-01; doses 600`
    is not a sentence.
    """
    payload = entry.get("payload")
    if not isinstance(payload, dict):
        return "" if payload is None else str(payload)
    event = entry.get("event_type", "")

    if event == "dispatch":
        bits = []
        origin = payload.get("from_name") or payload.get("from_facility") \
            or payload.get("origin_id")
        dest = payload.get("to_name") or payload.get("to_facility") \
            or payload.get("destination_id")
        if origin and dest:
            bits.append("Left %s for %s" % (origin, dest))
        elif dest:
            bits.append("Sent to %s" % dest)
        if payload.get("doses"):
            bits.append("%s doses" % payload["doses"])
        return ". ".join(bits) if bits else "Consignment opened."

    if event == "leg_summary":
        bits = []
        distance = _number(payload.get("distance_km"), " km", 0)
        hours = _number(payload.get("drive_hours"), " hours", 1)
        if distance and hours:
            bits.append("Drove %s over %s" % (distance, hours))
        elif distance:
            bits.append("Drove %s" % distance)
        peak = _number(payload.get("peak_temp_c"), " °C", 1)
        arrival = _number(payload.get("arrival_temp_c"), " °C", 1)
        if peak:
            bits.append("warmest %s" % peak)
        if arrival:
            bits.append("arrived at %s" % arrival)
        return ", ".join(bits) + "." if bits else "Journey recorded."

    if event == "receipt":
        where = payload.get("facility_id") or payload.get("to_facility")
        return "Received at %s." % where if where else "Received."

    for key in ("reason", "note", "detail"):
        if payload.get(key):
            return str(payload[key])

    if event == "disposition" and payload.get("disposition"):
        return "Decision: %s." % payload["disposition"]

    parts = []
    for key, value in payload.items():
        if key in ("handler", "handler_ref"):
            continue
        if isinstance(value, dict):
            value = value.get("disposition") or value.get("state") or "recorded"
        parts.append("%s %s" % (key.replace("_", " "), value))
    return "; ".join(parts[:4])


def certificate_pdf(certificate: dict,
                    key_status: dict | None = None,
                    verification: dict | None = None,
                    facility_name: str | None = None) -> bytes:
    """Render a sealed certificate: page one for the reader, page two to check."""
    canonical = json.dumps(certificate, indent=2, sort_keys=True)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    consignment = str(certificate.get("consignment_id", "unknown"))
    entries = certificate.get("entries") or []
    facts = _journey(entries)

    doc = Document(title="Cold chain certificate %s" % consignment)

    def furniture(layout: Layout) -> None:
        """On every page, so a second sheet is never an orphan."""
        page, top = layout.page, doc.size[1]
        page.text(layout.margin, top - 34, "ColdProof SA", "Helvetica-Bold", 9, 0.35)
        page.text_right(layout.right, top - 34,
                        "Cold chain certificate  %s" % consignment,
                        "Helvetica", 9, 0.35)
        page.line(layout.margin, top - 42, layout.right, top - 42, 0.85)
        page.line(layout.margin, 44, layout.right, 44, 0.88)
        page.text(layout.margin, 32,
                  "Checked against %s-certificate.json, SHA-256 %s"
                  % (consignment, digest[:16]), "Courier", 7, 0.5)
        page.text_right(layout.right, 32, "Page %d" % len(doc.pages),
                        "Helvetica", 7.5, 0.5)

    L = Layout(doc, on_new_page=furniture)

    # --- title ------------------------------------------------------------
    L.gap(12)
    L.y -= 20
    L.page.text(L.margin, L.y, "Cold chain certificate", "Helvetica-Bold", 19)
    L.y -= 14
    L.page.text(L.margin, L.y,
                "A record of one consignment of vaccine, from dispatch to "
                "arrival.", "Helvetica", 9.5, 0.4)

    # --- what undermines it, first ----------------------------------------
    demo = not (key_status or {}).get("configured", True)
    if demo:
        L.notice(
            "This seal is a demonstration and proves nothing about this "
            "consignment.",
            (key_status or {}).get("warning")
            or ("Sealed with the demonstration key published in this project's "
                "source, so anybody holding the repository can produce the same "
                "signature. Set COLDPROOF_SIGNING_KEY to a secret held by the "
                "provincial depot before relying on a certificate."),
            tone=0.88)

    # --- the verdict ------------------------------------------------------
    disposition = str(facts.get("disposition") or "").lower()
    receipt = certificate.get("receipt") or {}
    final = bool(receipt.get("countersignature"))

    if not final:
        # Provisional: the depot has signed, nobody has received. The verdict is
        # withheld rather than shown with a caveat, because a verdict on the
        # page is the thing people act on and a caveat beside it is the thing
        # they skip. It appears when the delivery is confirmed.
        L.notice("AWAITING CONFIRMATION AT DELIVERY",
                 "The depot has signed this record. Nobody has confirmed "
                 "receiving the stock yet, so the verdict is not shown. The "
                 "receiving facility confirms with its own key on arrival, and "
                 "this becomes a final certificate.",
                 rgb=(0.90, 0.92, 0.96), title_size=13,
                 title_rgb=(0.16, 0.24, 0.44))
    elif disposition in VERDICT:
        headline, meaning, fill, ink = VERDICT[disposition]
        L.notice(headline, meaning, rgb=fill, title_size=15, title_rgb=ink)
    else:
        L.notice("No verdict was recorded",
                 "This chain carries no disposition, so the certificate records "
                 "what happened without saying whether the stock may be used. "
                 "The receiving pharmacist decides.",
                 tone=0.93, title_size=13)

    # --- what was delivered -----------------------------------------------
    L.heading("What was delivered")
    product = certificate.get("product", "")
    L.field("Vaccine", PRODUCT_LABEL.get(product, product or "not recorded"))
    if facts.get("doses"):
        L.field("Doses", str(facts["doses"]))
    origin = facts.get("from_name") or facts.get("from_facility") \
        or facts.get("origin_id")
    if origin:
        L.field("From", str(origin))
    L.field("To", "%s%s" % (certificate.get("facility_id", "unknown"),
                            " (%s)" % facility_name if facility_name else ""))
    L.field("Consignment", consignment, value_font="Helvetica-Bold")
    if facts.get("dispatched_at"):
        L.field("Dispatched", _stamp(facts["dispatched_at"]))
    L.field("Signed by the depot", _stamp(certificate.get("sealed_at")))
    if final:
        L.field("Confirmed at delivery",
                "%s, %s" % (receipt.get("receiver_facility_id", "the facility"),
                            _stamp(receipt.get("confirmed_at"))))
    else:
        L.field("Confirmed at delivery", "not yet")

    # --- the journey ------------------------------------------------------
    journey_rows = [
        ("Distance", _number(facts.get("distance_km"), " km", 0)),
        ("Time on the road", _number(facts.get("drive_hours"), " hours", 1)),
        ("Warmest it got", _number(facts.get("peak_temp_c"), " °C", 1)),
        ("Coldest it got", _number(facts.get("min_temp_c"), " °C", 1)),
        ("Temperature on arrival",
         _number(facts.get("arrival_temp_c"), " °C", 1)),
    ]
    journey_rows = [(label, value) for label, value in journey_rows if value]
    if journey_rows:
        L.heading("The journey")
        for label, value in journey_rows:
            L.field(label, value)
        if facts.get("limiting_product"):
            L.field("Least tolerant item",
                    PRODUCT_LABEL.get(facts["limiting_product"],
                                      str(facts["limiting_product"])))
            L.gap(2)
            L.para("A load is only as safe as the product in it that copes "
                   "least well with heat, so the verdict is that product's "
                   "verdict." if final else
                   "A load is only as safe as the product in it that copes "
                   "least well with heat, so this is the product the verdict "
                   "will be set by.", size=8.5, leading=11.5, grey=0.35)

    # --- what happened ----------------------------------------------------
    L.heading("What happened on the way")
    if entries:
        for index, entry in enumerate(entries, start=1):
            event = entry.get("event_type", "")
            when = _stamp(entry.get("timestamp_iso")
                          or entry.get("recorded_at") or entry.get("at"))
            L.need(28)
            L.y -= 13
            L.page.text(L.margin, L.y, "%d.  %s"
                        % (index, EVENT_LABEL.get(event, event or "Event")),
                        "Helvetica-Bold", 9.5)
            L.page.text_right(L.right, L.y, when, "Helvetica", 8.5, 0.45)
            sentence = _sentence(entry)
            if sentence:
                L.para(sentence, size=9.0, leading=12.0, indent=18)
            L.gap(3)
    else:
        L.para("No events are carried in this certificate. The chain is held "
               "by the service that issued it.", size=9.0, grey=0.45)

    # --- what it means ----------------------------------------------------
    # Four lines, held together. The longer version of this belongs on the
    # verification page and in the documentation; on the page somebody reads at
    # a delivery it has to be short enough to actually be read.
    L.heading("What this tells you", keep=76)
    if final:
        L.para("These are the readings that were recorded, nobody has altered "
               "them since, and the facility that received the stock has "
               "confirmed it. It does not tell you the readings were correct, "
               "and staying in range is necessary rather than proof the vaccine "
               "works. The rest of this document is for anybody who wants to "
               "check the record itself.")
    else:
        L.para("These are the readings the depot recorded, and nobody has "
               "altered them since. Nobody has yet confirmed receiving the "
               "stock, so this is one party's account of a handover and not a "
               "completed chain of custody. Confirm the delivery to make it "
               "final.")

    # ======================================================================
    # Page two: checking it
    # ======================================================================
    # The second half starts here. It is NOT forced onto a fresh page: doing
    # that turned a document whose first half happened to end near the foot of
    # a page into a three-page file with a nearly blank sheet in the middle,
    # and a page somebody turns for nothing is worse than a page break in the
    # wrong place. The heading reserves enough room to bring its opening lines
    # with it, so it either fits or moves whole.
    L.gap(14)
    L.need(90)
    L.rule(0.55, gap=6)
    L.gap(10)
    L.y -= 16
    L.page.text(L.margin, L.y, "Checking this certificate", "Helvetica-Bold", 15)
    L.y -= 13
    L.page.text(L.margin, L.y,
                "Nothing below is needed to accept a delivery. It is here for "
                "anybody who disputes the record.", "Helvetica", 9, 0.4)

    L.heading("This is a rendering, not the evidence", keep=64)
    L.para("The signature is checked against the certificate FILE, never "
           "against this paper. Treat a printed copy as a summary and the file "
           "as the evidence. The digest below is the fingerprint of the exact "
           "file this page was made from, so a reader holding both can confirm "
           "they are one record.")

    L.heading("The seal")
    L.field("Algorithm", certificate.get("algorithm", "HMAC-SHA256"),
            value_font="Courier")
    rows = [("Head hash", certificate.get("head_hash", "")),
            ("Depot signature", certificate.get("signature", ""))]
    if final:
        rows.append(("Receiver countersignature",
                     receipt.get("countersignature", "")))
    rows.append(("File digest (SHA-256)", digest))
    for label, value in rows:
        L.field(label, _chunk(str(value)), value_font="Courier", leading=12.0)
    L.field("Events in chain", str(certificate.get("entry_count", len(entries))))
    L.gap(4)
    if final:
        L.para("Two signatures, and they are not interchangeable. The depot "
               "signed the record. The receiving facility signed the depot's "
               "signature, with a different key, which is what makes this a "
               "handover between two parties instead of one party's account of "
               "one. Neither can later produce a version the other did not see.",
               size=8.5, leading=11.5, grey=0.35)
    else:
        L.para("One signature so far. The depot signed the record; the "
               "receiving facility has not countersigned it, so this is not "
               "yet a completed chain of custody.",
               size=8.5, leading=11.5, grey=0.35)

    if verification:
        disk = verification.get("from_durable_record") or {}
        chain_ok = (verification.get("chain") or {}).get("valid")
        on_disk = disk.get("entries_on_disk")
        L.gap(6)
        L.field("Last verified",
                "chain %s, seal %s, %s on disk, stored copy matches the "
                "running service: %s"
                % ("valid" if chain_ok else "BROKEN",
                   "valid" if verification.get("seal_valid") else "INVALID",
                   ("%s %s" % (on_disk, "entry" if on_disk == 1 else "entries"))
                   if on_disk is not None else "an unknown number of entries",
                   "yes" if disk.get("matches_memory") else "no"))

    L.heading("The chain")
    L.para("Each entry's hash covers the entry before it, so altering or "
           "removing any one of them breaks every hash after it.",
           grey=0.4, size=8.5, leading=11.5)
    L.gap(4)
    widths = [26, 120, 150, 195]
    L.row(["#", "Event", "Recorded", "Hash"], widths,
          font="Helvetica-Bold", size=8.5, shade=True)
    for index, entry in enumerate(entries, start=1):
        event = entry.get("event_type", "")
        L.row([str(index),
               EVENT_LABEL.get(event, event or "event"),
               _stamp(entry.get("timestamp_iso")
                      or entry.get("recorded_at") or entry.get("at")),
               str(entry.get("entry_hash", ""))[:24]],
              widths, size=8.0, shade=(index % 2 == 0))
    if not entries:
        L.gap(2)
        L.para("No entries are carried in this certificate.",
               size=8.5, leading=11.5, grey=0.45)

    L.heading("Three ways to check it")
    for step in (
        "1.  Confirm the SHA-256 of %s-certificate.json matches the file "
        "digest above." % consignment,
        "2.  Ask the service that issued it: GET /v1/consignments/%s/verify. "
        "It recomputes every hash from the rows stored on disk, not from the "
        "copy the running process holds, and checks the signature."
        % consignment,
        "3.  Check it independently with the facility key: recompute the "
        "HMAC-SHA256 over the consignment id, product, facility id, head hash, "
        "entry count, sealed-at time and schema version, and compare it to the "
        "depot signature above. The receiver's countersignature covers the "
        "consignment id, head hash, the depot signature itself, the receiving "
        "facility and the confirmation time, under the receiver's own key.",
    ):
        L.para(step, size=9.0, leading=12.0, indent=6)
        L.gap(2)

    L.heading("Nothing here is encrypted", keep=64)
    L.para("Deliberately. An audit record that becomes unreadable when a key is "
           "lost is a worse record than one anybody can read and nobody can "
           "forge, and a receiver holding the only key that opens it could "
           "refuse to open it, which is the opposite of what a confirmation is "
           "for. The keys sign; they do not lock.")

    L.heading("Names are not stored")
    L.para("Where a member of staff handled this consignment, the record holds "
           "a one-way scrambled value and never a name or a staff number. It "
           "cannot be traced back to a person without that facility's own "
           "secret, which is what POPIA data minimisation asks for.",
           size=9.0, leading=12.0)

    L.gap(8)
    L.rule()
    L.para("Rendered %s. ColdProof SA is a working prototype at TRL 4 and is "
           "not a medical device. It makes no clinical decision about a "
           "patient."
           % datetime.now(timezone.utc).strftime("%d %B %Y at %H:%M UTC"),
           size=8.0, leading=11.0, grey=0.45)

    return doc.render()


def _chunk(value: str, size: int = 16) -> str:
    """Hex in blocks, so a person comparing a hash on screen with one on paper
    does not lose their place."""
    text = str(value)
    return " ".join(text[i:i + size] for i in range(0, len(text), size))


__all__ = ["certificate_pdf"]
