"""A safe reader for the service's briefing text. Every piece of text from the
service is escaped before it is placed in markup. Charts are in charts.py."""
from __future__ import annotations

import re

from django.utils.html import escape
from django.utils.safestring import SafeString, mark_safe

# ---------------------------------------------------------------------------
# Briefing text
# ---------------------------------------------------------------------------
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ITAL = re.compile(r"(?<![\*\w])\*(?!\s)(.+?)(?<!\s)\*(?![\*\w])")
_ORDERED = re.compile(r"^\d+\.\s+")
_PICTO = re.compile("[\U0001F300-\U0001FAFF☀-➿️]")


def _inline(text: str) -> str:
    text = escape(text)
    text = _BOLD.sub(r"<strong>\1</strong>", text)
    return _ITAL.sub(r"<em>\1</em>", text)


def briefing_html(markdown: str) -> SafeString:
    """The small subset of Markdown the briefing uses: headings, paragraphs,
    bold, italic, numbered and bulleted lists. Escapes first, then marks up,
    so nothing in the text can become a tag. Pictographs are dropped; the
    disposition is shown as a word, not an emoji."""
    out: list[str] = []
    para: list[str] = []
    list_tag: str | None = None

    def flush_para():
        if para:
            out.append(f"<p>{' '.join(para)}</p>")
            para.clear()

    def close_list():
        nonlocal list_tag
        if list_tag:
            out.append(f"</{list_tag}>")
            list_tag = None

    for raw in (markdown or "").splitlines():
        line = _PICTO.sub("", raw).rstrip()
        stripped = line.strip()
        if not stripped:
            flush_para()
            close_list()
            continue
        if stripped.startswith("#"):
            flush_para()
            close_list()
            level = min(len(stripped) - len(stripped.lstrip("#")) + 1, 4)
            out.append(f"<h{level}>{_inline(stripped.lstrip('#').strip())}</h{level}>")
            continue
        if _ORDERED.match(stripped) or stripped.startswith(("- ", "* ")):
            flush_para()
            tag = "ol" if _ORDERED.match(stripped) else "ul"
            if list_tag != tag:
                close_list()
                out.append(f"<{tag}>")
                list_tag = tag
            item = _ORDERED.sub("", stripped) if tag == "ol" else stripped[2:]
            out.append(f"<li>{_inline(item)}</li>")
            continue
        if list_tag and raw[:1] in (" ", "\t") and out and out[-1].endswith("</li>"):
            # An indented line continues the list item above it.
            out[-1] = out[-1][:-5] + " " + _inline(stripped) + "</li>"
            continue
        close_list()
        para.append(_inline(stripped))
    flush_para()
    close_list()
    return mark_safe("\n".join(out))  # noqa: S308 - built from escaped text only
