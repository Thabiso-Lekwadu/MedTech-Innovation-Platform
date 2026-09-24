"""Turn form_answers.SECTIONS into a docx spec for build_docx.js."""
import json
import sys

import form_answers as f

blocks = [
    ["h1", "About these responses", False],
    ["p", "These are the answers to the application form questions for ColdProof SA, grouped the same way as the form. Each answer is kept under 300 words."],
    ["callout", "**Current status.** ColdProof SA is a working prototype. It is not deployed at any facility, has no paying customers and has not been clinically validated. Where a question asks about something not yet in place, the answer says so and describes what is planned as part of the growth plan. Figures quoted come from the project's own automated tests and simulations unless stated otherwise."],
    ["p", "A longer supporting report (ColdProof SA Comprehensive Application Report) and the Technical Architecture Report give the detail behind these answers."],
]
qn = 0
for si, (section, qs) in enumerate(f.SECTIONS, 1):
    blocks.append(["h1", f"{si}. {section}"])
    for q, parts in qs:
        qn += 1
        blocks.append(["h2", f"Q{qn}. {q}"])
        for part in parts:
            if isinstance(part, list):
                blocks.append(["bullets", part])
            else:
                blocks.append(["p", part])

spec = {
    "title": "ColdProof SA",
    "subtitle": "Application Form Responses",
    "header": "ColdProof SA | Application Form Responses",
    "meta": [
        ["Applicant", "Thabiso Lekwadu, Founder, Tech Trail Digital Solutions"],
        ["Product", "ColdProof SA: cold-chain prediction, routing and custody evidence for vaccines and blood"],
        ["Stage", "Working prototype, not yet deployed"],
        ["Support", "mLab Northern Cape (incubation and mentorship)"],
        ["Date", "September 2026"],
    ],
    "blocks": blocks,
}
json.dump(spec, open(sys.argv[1], "w"), indent=1)
print(qn, "questions")
