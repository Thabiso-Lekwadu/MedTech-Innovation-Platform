"""CSV exports that a spreadsheet cannot turn into formulas (CSV injection).

A cell that starts with = + - @, or with a tab or carriage return before one
of those, can be run as a formula when the file is opened in Excel or
LibreOffice. Text that could do that is prefixed with an apostrophe, which the
spreadsheet shows as plain text. Real numbers, negative ones included, are
left alone so the columns still add up.
"""
from __future__ import annotations

import csv
import re

_NUMBER = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?%?$")
_TRIGGERS = ("=", "+", "-", "@", "\t", "\r", "\n")


def csv_safe(value) -> str | int | float:
    if value is None:
        return ""
    if isinstance(value, (bool, int, float)):
        return value
    text = str(value)
    if not text:
        return text
    if text[0] in _TRIGGERS or text.lstrip()[:1] in ("=", "+", "-", "@"):
        if _NUMBER.match(text.strip()):
            return text
        return "'" + text
    return text


class SafeWriter:
    """csv.writer with every cell passed through `csv_safe`."""

    def __init__(self, stream, **kw):
        self._w = csv.writer(stream, **kw)

    def writerow(self, row):
        return self._w.writerow([csv_safe(v) for v in row])

    def writerows(self, rows):
        for row in rows:
            self.writerow(row)
