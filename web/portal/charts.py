"""Charts: the server prepares the data, the browser draws it with uPlot.

uPlot (MIT, 50 KB, served from this platform, no CDN) gives the interaction
the Streamlit console's charts have and a little more: a readout of every
series' value under the pointer, drag to zoom, double-click to reset, and
click a legend entry to hide or show that series. A zoom survives the live
panel's five-second refresh.

Each function returns a <figure> carrying the chart as JSON in a data
attribute, escaped, so nothing from the service can become markup. A small
table of the same numbers sits inside <noscript> for a browser without
JavaScript.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime

from django.utils.html import escape
from django.utils.safestring import SafeString, mark_safe

W = 1100  # kept for callers that pass a width; uPlot sizes to its container


def _ts(value) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _num(v):
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def _figure(spec: dict, rows: list[tuple[str, str]]) -> SafeString:
    blob = json.dumps(spec, separators=(",", ":"), allow_nan=False)
    cid = hashlib.sha1((spec.get("title", "") + str(spec.get("kind")) +
                        str(len(spec.get("x", [])))).encode()).hexdigest()[:10]
    spec_id = escape(re.sub(r"[^A-Za-z0-9_-]+", "-", str(spec.get("id") or cid)).strip("-") or cid)
    table = "".join(f"<tr><td>{escape(a)}</td><td>{escape(b)}</td></tr>" for a, b in rows[:200])
    return mark_safe(  # noqa: S308 - every value escaped above
        f'<figure class="uchart" id="chart-{spec_id}" data-chart-id="{spec_id}" data-spec="{escape(blob)}">'
        f'<div class="uhost"></div>'
        f'<noscript><table class="data"><tbody>{table}</tbody></table></noscript></figure>')


def line_chart(series: list[dict], *, x_kind: str = "time", height: int = 220,
               y_unit: str = "", x_label: str = "", hlines: list[dict] | None = None,
               band: tuple[float, float] | None = None, title: str = "",
               width: int = W, chart_id: str = "") -> SafeString | None:
    """`series`: [{"name": str, "points": [(x, y), ...], "style": "s0".."s3"}].

    x is an ISO timestamp or epoch seconds (x_kind="time") or a number.
    Returns None when no series has two points, so a page can say "not enough
    readings" rather than draw a misleading dot.
    """
    clean = []
    for i, s in enumerate(series):
        pts = {}
        for x, y in s.get("points") or []:
            xv = _ts(x) if x_kind == "time" else _num(x)
            yv = _num(y)
            if xv is not None and yv is not None:
                pts[xv] = yv
        if pts:
            clean.append({"name": s.get("name", f"series {i + 1}"), "pts": pts,
                          "style": s.get("style") or f"s{i % 4}"})
    if not any(len(s["pts"]) >= 2 for s in clean):
        return None
    xs = sorted({x for s in clean for x in s["pts"]})
    out_series = [{"name": s["name"], "style": s["style"],
                   "values": [s["pts"].get(x) for x in xs]} for s in clean]
    for h in hlines or []:
        out_series.append({"name": h.get("label") or "limit", "style": "limit",
                           "values": [float(h["y"])] * len(xs)})
    spec = {"kind": "line", "x": xs, "xTime": x_kind == "time", "series": out_series,
            "band": [float(band[0]), float(band[1])] if band else None, "yUnit": y_unit,
            "xLabel": x_label, "height": height, "title": title, "id": chart_id or title}
    rows = [(str(x), ", ".join(f"{s['name']} {s['values'][i]}" for s in out_series))
            for i, x in enumerate(xs)]
    return _figure(spec, rows)


def bar_chart(labels: list[str], values: list[float | None], *, height: int = 260,
              y_unit: str = "", styles: list[str] | None = None, title: str = "",
              chart_id: str = "") -> SafeString | None:
    vals = [_num(v) for v in values]
    if not any(v is not None for v in vals):
        return None
    spec = {"kind": "bar", "x": list(range(len(labels))), "categories": [str(lab) for lab in labels],
            "series": [{"name": title or "value", "style": "s0", "values": vals}],
            "yUnit": y_unit, "height": height, "title": title, "id": chart_id or title}
    return _figure(spec, [(str(lab), str(v)) for lab, v in zip(labels, vals)])


def scatter_chart(points: list[tuple[float, float]], *, height: int = 320,
                  x_label: str = "", y_label: str = "", diagonal: bool = True,
                  chart_id: str = "") -> SafeString | None:
    pts = sorted((_num(x), _num(y)) for x, y in points if _num(x) is not None and _num(y) is not None)
    if len(pts) < 2:
        return None
    series = [{"name": y_label or "observed", "style": "s0", "values": [p[1] for p in pts],
               "points": True}]
    if diagonal:
        series.append({"name": "perfect prediction", "style": "limit", "values": [p[0] for p in pts]})
    spec = {"kind": "scatter", "x": [p[0] for p in pts], "xTime": False, "series": series,
            "xLabel": x_label, "yUnit": "", "height": height, "title": y_label, "id": chart_id or "scatter"}
    return _figure(spec, [(str(x), str(y)) for x, y in pts])
