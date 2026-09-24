"""A small PDF writer, with no dependencies.

Why this exists rather than a library
-------------------------------------
The certificate has to be readable by somebody who is not going to open a JSON
file: a receiving pharmacist, a provincial office, an auditor. That means a
PDF. It also has to be produced on the machine sitting in the clinic, which is
the machine least likely to have had anything installed on it, and possibly
never had a network. Making the one human-readable output of this system
depend on an optional install is how a feature becomes "it works on the
developer's laptop".

So the writer is here, it is about three hundred lines, and it uses only the
standard library. It supports exactly what a certificate needs and nothing
else: the four Base-14 fonts every reader already has, left and right aligned
text, wrapping, horizontal rules, and filled rectangles. There is no image
support, no font embedding, no compression and no encryption, because none of
those are needed to print a page of facts and hashes.

The output is PDF 1.4 and opens in Acrobat, Preview, Chrome, Edge and Firefox.
"""

from __future__ import annotations

import zlib
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Font metrics
# ---------------------------------------------------------------------------
# Adobe's standard widths for the Base-14 fonts, in 1/1000 em, for ASCII 32 to
# 126. Every PDF reader ships these fonts, so nothing has to be embedded and the
# file stays a few kilobytes. Characters outside this range are measured as a
# space, which affects wrapping only.
_HELV = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333,
         278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278,
         584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278,
         500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944,
         667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556,
         278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500,
         278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]

_HELV_BOLD = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278,
              333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556,
              333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611,
              778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667,
              611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333,
              556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889,
              611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500,
              389, 280, 389, 584]

FONTS = {
    "Helvetica": ("Helvetica", _HELV),
    "Helvetica-Bold": ("Helvetica-Bold", _HELV_BOLD),
    "Courier": ("Courier", None),            # monospace: 600 for every glyph
    "Courier-Bold": ("Courier-Bold", None),
}


def text_width(text: str, font: str, size: float) -> float:
    """Width of `text` in points."""
    table = FONTS.get(font, FONTS["Helvetica"])[1]
    if table is None:
        return len(text) * 600 * size / 1000.0
    total = 0
    for ch in text:
        code = ord(ch)
        total += table[code - 32] if 32 <= code <= 126 else table[0]
    return total * size / 1000.0


def wrap(text: str, font: str, size: float, width: float) -> list[str]:
    """Greedy word wrap to `width` points. A single word too long to fit is
    broken rather than allowed to run off the page."""
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        words, line = paragraph.split(), ""
        for word in words:
            trial = word if not line else line + " " + word
            if text_width(trial, font, size) <= width:
                line = trial
                continue
            if line:
                lines.append(line)
            while text_width(word, font, size) > width and len(word) > 1:
                cut = len(word)
                while cut > 1 and text_width(word[:cut], font, size) > width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    return lines or [""]


def _escape(text: str) -> str:
    """PDF string escaping. Non-Latin-1 characters are dropped rather than
    mangled: the alternative is embedding a font, and a certificate that cannot
    be produced is worse than one without a degree sign."""
    out = []
    for ch in str(text):
        if ch in "()\\":
            out.append("\\" + ch)
        elif ord(ch) < 32:
            out.append(" ")
        elif ord(ch) < 256:
            out.append(ch)
        else:
            replacement = {"‘": "'", "’": "'", "“": '"',
                           "”": '"', "–": "-", ", ": "-",
                           "·": "-", "…": "..."}.get(ch)
            out.append(replacement if replacement else "?")
    return "".join(out)


# ---------------------------------------------------------------------------
# The document
# ---------------------------------------------------------------------------
A4 = (595.28, 841.89)


class Page:
    def __init__(self, width: float, height: float):
        self.width, self.height = width, height
        self.ops: list[str] = []

    def text(self, x: float, y: float, s: str, font: str = "Helvetica",
             size: float = 10, grey: float = 0.0) -> None:
        self.ops.append(
            "BT /%s %.2f Tf %.3f g %.2f %.2f Td (%s) Tj ET"
            % (font, size, grey, x, y, _escape(s)))

    def text_right(self, x: float, y: float, s: str, font: str = "Helvetica",
                   size: float = 10, grey: float = 0.0) -> None:
        self.text(x - text_width(s, font, size), y, s, font, size, grey)

    def line(self, x0: float, y0: float, x1: float, y1: float,
             grey: float = 0.75, weight: float = 0.6) -> None:
        self.ops.append("%.3f G %.2f w %.2f %.2f m %.2f %.2f l S"
                        % (grey, weight, x0, y0, x1, y1))

    def rect(self, x: float, y: float, w: float, h: float,
             grey: float = 0.93, rgb: tuple | None = None) -> None:
        """A filled block. `rgb` takes precedence over `grey` when given.

        Colour earns its place in exactly one spot on this document: the
        verdict. "SAFE TO USE" and "DO NOT USE" in the same shade of grey is a
        page that makes a reader work out the answer instead of seeing it.
        """
        if rgb is not None:
            self.ops.append("%.3f %.3f %.3f rg %.2f %.2f %.2f %.2f re f"
                            % (rgb[0], rgb[1], rgb[2], x, y, w, h))
        else:
            self.ops.append("%.3f g %.2f %.2f %.2f %.2f re f" % (grey, x, y, w, h))

    def text_rgb(self, x: float, y: float, s: str, font: str = "Helvetica",
                 size: float = 10, rgb: tuple = (0.0, 0.0, 0.0)) -> None:
        self.ops.append(
            "BT /%s %.2f Tf %.3f %.3f %.3f rg %.2f %.2f Td (%s) Tj ET"
            % (font, size, rgb[0], rgb[1], rgb[2], x, y, _escape(s)))

    def stream(self) -> bytes:
        return ("\n".join(self.ops)).encode("latin-1", "replace")


class Document:
    """Pages, and the writer that turns them into a file.

    Coordinates are PDF points with the origin at the bottom left, which is
    what the format uses. The layout helpers in `certificate_pdf` work top-down
    and convert, because nobody lays out a page from the bottom.
    """

    def __init__(self, title: str = "", author: str = "ColdProof SA",
                 size: tuple = A4):
        self.title, self.author, self.size = title, author, size
        self.pages: list[Page] = []

    def new_page(self) -> Page:
        page = Page(*self.size)
        self.pages.append(page)
        return page

    def render(self) -> bytes:
        objects: list[bytes] = []

        def add(body: bytes) -> int:
            objects.append(body)
            return len(objects)                    # 1-based object number

        font_ids = {}
        for name in FONTS:
            font_ids[name] = add(
                b"<< /Type /Font /Subtype /Type1 /BaseFont /%s "
                b"/Encoding /WinAnsiEncoding >>" % name.encode())

        resources = b"<< /Font << " + b" ".join(
            b"/%s %d 0 R" % (n.encode(), i) for n, i in font_ids.items()
        ) + b" >> >>"

        # The page objects have to name their parent, and the parent cannot be
        # written until its children exist, so its number is worked out in
        # advance: everything written so far, plus a content object and a page
        # object each, plus one.
        pages_id = len(objects) + 2 * len(self.pages) + 1
        page_ids = []
        for page in self.pages:
            raw = page.stream()
            packed = zlib.compress(raw)
            content_id = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n"
                             % len(packed) + packed + b"\nendstream")
            page_ids.append(add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] "
                b"/Resources %s /Contents %d 0 R >>"
                % (pages_id, page.width, page.height, resources, content_id)))

        kids = b" ".join(b"%d 0 R" % i for i in page_ids)
        actual_pages_id = add(b"<< /Type /Pages /Kids [%s] /Count %d >>"
                              % (kids, len(page_ids)))
        # The page objects were written with a forward reference to the Pages
        # node. Assert it landed where it was promised rather than emitting a
        # file that opens on one reader and not another.
        assert actual_pages_id == pages_id, "page tree reference is wrong"

        stamp = datetime.now(timezone.utc).strftime("D:%Y%m%d%H%M%SZ")
        info_id = add(b"<< /Title (%s) /Author (%s) /Producer (ColdProof SA) "
                      b"/CreationDate (%s) >>"
                      % (_escape(self.title).encode("latin-1", "replace"),
                         _escape(self.author).encode("latin-1", "replace"),
                         stamp.encode()))
        catalog_id = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = [0]
        for number, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % number + body + b"\nendobj\n"

        start_xref = len(out)
        out += b"xref\n0 %d\n" % (len(objects) + 1)
        out += b"0000000000 65535 f \n"
        for off in offsets[1:]:
            out += b"%010d 00000 n \n" % off
        out += (b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\n"
                b"startxref\n%d\n%%%%EOF\n"
                % (len(objects) + 1, catalog_id, info_id, start_xref))
        return bytes(out)


# ---------------------------------------------------------------------------
# Top-down layout
# ---------------------------------------------------------------------------
class Layout:
    """A cursor that walks down a page and starts a new one when it runs out.

    Everything the certificate needs is here so the renderer reads as a
    description of the document rather than as arithmetic.
    """

    def __init__(self, doc: Document, margin: float = 52.0,
                 top: float = 56.0, bottom: float = 58.0,
                 on_new_page=None):
        self.doc, self.margin = doc, margin
        self.top_margin, self.bottom_margin = top, bottom
        self.on_new_page = on_new_page
        self.page = None
        self.y = 0.0
        self.break_page()

    @property
    def width(self) -> float:
        return self.doc.size[0] - 2 * self.margin

    @property
    def right(self) -> float:
        return self.doc.size[0] - self.margin

    def break_page(self) -> None:
        self.page = self.doc.new_page()
        self.y = self.doc.size[1] - self.top_margin
        if self.on_new_page is not None:
            self.on_new_page(self)

    @property
    def is_fresh(self) -> bool:
        """Nothing has been written on this page below the running head."""
        return self.y >= self.doc.size[1] - self.top_margin - 0.5

    def start_page(self) -> None:
        """Begin a section on a page of its own, without making a blank one.

        Calling `break_page` unconditionally after a paragraph that had just
        spilled produced a sheet with three words on it followed by the real
        break. This does nothing when the page is already empty.
        """
        if not self.is_fresh:
            self.break_page()

    def need(self, height: float) -> None:
        if self.y - height < self.bottom_margin:
            self.break_page()

    def gap(self, height: float) -> None:
        self.y -= height

    def para(self, text: str, font: str = "Helvetica", size: float = 9.5,
             leading: float = 13.0, grey: float = 0.0,
             indent: float = 0.0, min_lines: int = 2) -> None:
        """A paragraph, broken across pages only where it does not orphan.

        `min_lines` is what stops a page ending with the first line of a
        paragraph, or a new page starting with its last three words. A sheet
        carrying "the whole story." and nothing else is a page somebody has to
        turn for no reason.
        """
        lines = wrap(text, font, size, self.width - indent)
        keep = min(len(lines), max(1, min_lines))
        self.need(leading * keep)
        for index, line in enumerate(lines):
            remaining = len(lines) - index
            self.need(leading * min(remaining, max(1, min_lines)))
            self.y -= leading
            self.page.text(self.margin + indent, self.y, line, font, size, grey)

    def heading(self, text: str, size: float = 11.5, gap_before: float = 16.0,
                rule: bool = True, keep: float = 26.0) -> None:
        """`keep` is how much of what follows must fit on the same page.

        A heading alone at the foot of a page, with its section on the next
        one, is the other half of the orphan problem `para` solves. The default
        holds a couple of lines with it; pass the section's own height to move
        the whole thing.
        """
        self.need(gap_before + size + 10 + keep)
        self.gap(gap_before)
        self.y -= size
        self.page.text(self.margin, self.y, text, "Helvetica-Bold", size)
        if rule:
            self.y -= 5
            self.page.line(self.margin, self.y, self.right, self.y, 0.78)

    def field(self, label: str, value: str, label_w: float = 132.0,
              size: float = 9.5, leading: float = 14.0,
              value_font: str = "Helvetica") -> None:
        lines = wrap(str(value), value_font, size, self.width - label_w)
        self.need(leading * len(lines))
        first = True
        for line in lines:
            self.y -= leading
            if first:
                self.page.text(self.margin, self.y, label, "Helvetica", size, 0.42)
                first = False
            self.page.text(self.margin + label_w, self.y, line, value_font, size)

    def row(self, cells: list, widths: list, size: float = 8.5,
            leading: float = 12.0, font: str = "Helvetica",
            grey: float = 0.0, shade: bool = False) -> None:
        wrapped = [wrap(str(c), font, size, w - 8) for c, w in zip(cells, widths)]
        height = leading * max(len(w) for w in wrapped)
        self.need(height + 2)
        if shade:
            self.page.rect(self.margin, self.y - height, sum(widths), height, 0.955)
        top = self.y
        x = self.margin
        for column, width in zip(wrapped, widths):
            yy = top
            for line in column:
                yy -= leading
                self.page.text(x + 3, yy + 3, line, font, size, grey)
            x += width
        self.y = top - height

    def rule(self, grey: float = 0.82, gap: float = 3.0) -> None:
        self.need(gap + 2)
        self.gap(gap)
        self.page.line(self.margin, self.y, self.right, self.y, grey)

    def notice(self, title: str, body: str, tone: float = 0.90,
               rgb: tuple | None = None, title_size: float = 9.5,
               title_rgb: tuple | None = None) -> None:
        """A shaded block for something the reader must not miss."""
        size = 9.0
        lines = wrap(body, "Helvetica", size, self.width - 20)
        height = 14 + (title_size + 3) + 12 * len(lines) + 8
        self.need(height + 10)
        self.gap(10)
        self.page.rect(self.margin, self.y - height, self.width, height,
                       tone, rgb)
        y = self.y - 8 - (title_size + 3)
        if title_rgb is not None:
            self.page.text_rgb(self.margin + 10, y, title, "Helvetica-Bold",
                               title_size, title_rgb)
        else:
            self.page.text(self.margin + 10, y, title, "Helvetica-Bold",
                           title_size)
        for line in lines:
            y -= 12
            self.page.text(self.margin + 10, y, line, "Helvetica", size)
        self.y -= height
