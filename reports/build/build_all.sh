#!/bin/bash
# Builds both Word documents. Two passes for the report so the contents page has real page numbers.
set -e
cd "$(dirname "$0")"
OUT=${1:-out}; mkdir -p "$OUT"
SOFF=$(ls /root/.claude/skills/synced/*/docx/scripts/office/soffice.py | head -1)
python3 make_form_spec.py "$OUT/form.json"
node build_docx.js "$OUT/form.json" "$OUT/ColdProof_SA_Application_Form_Responses.docx"
python3 make_report_spec.py "$OUT/report.json"
node build_docx.js "$OUT/report.json" "$OUT/ColdProof_SA_Comprehensive_Application_Report.docx"
(cd "$OUT" && python3 "$SOFF" --headless --convert-to pdf ColdProof_SA_Comprehensive_Application_Report.docx >/dev/null 2>&1)
python3 toc_pages.py "$OUT/report.json" "$OUT/ColdProof_SA_Comprehensive_Application_Report.pdf"
node build_docx.js "$OUT/report.json" "$OUT/ColdProof_SA_Comprehensive_Application_Report.docx"
(cd "$OUT" && python3 "$SOFF" --headless --convert-to pdf *.docx >/dev/null 2>&1)
python3 toc_pages.py "$OUT/report.json" "$OUT/ColdProof_SA_Comprehensive_Application_Report.pdf" --check
