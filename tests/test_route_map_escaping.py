"""The trip map is built from names anyone can edit (OpenStreetMap roads, the
facility register). They must reach the page as text, never as markup."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.route_map import route_map_html  # noqa: E402

EVIL = '</script><img src=x onerror=alert(1)>'


def test_names_cannot_close_the_script_or_inject_markup():
    html = route_map_html(
        {"type": "road", "coordinates": [[28.0, -26.0], [28.1, -26.1]],
         "roads": [EVIL], "point_roads": [EVIL, EVIL]},
        origin={"lat": -26.0, "lon": 28.0, "name": EVIL, "facility_id": "DEP-1"},
        destination={"lat": -26.1, "lon": 28.1, "name": "Clinic", "facility_id": EVIL},
        title=EVIL, drive_hours=1.0, distance_km=10.0)
    payload = html.split("const D = ", 1)[1].split("\n", 1)[0]
    assert "</script>" not in payload and "<img" not in payload
    assert html.count("</script>") == html.count("<script")       # only the real ones
    for use in ("esc(road)", "esc(D.origin.name)", "esc(D.destination.id)", "esc(D.title)"):
        assert use in html, use
