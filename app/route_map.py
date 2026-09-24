"""Leaflet route map for the dashboard, the road, and the van on it.

Why this exists and why it is hand-built rather than a plugin:

A national route drawn as one flat blue line tells an operator nothing they did
not already know. What they need to see is **where on that road the cargo gets
into trouble**, so the polyline is coloured by the cargo temperature the risk
engine predicted at that point, and the vehicle marker carries its temperature
with it as it moves. Nothing here is decorative: every colour on the map comes
from the same integration that produced the disposition, so the picture and the
verdict cannot disagree.

Two honesty rules are enforced in the drawing itself:

  * A **straight-line estimate is never drawn like a road route.** It is dashed,
    grey-red, and carries a banner saying so. A straight line rendered in the
    same style as a routed path is exactly how an estimate starts being read as
    a measurement.
  * The **colour scale is the product's own window**, not a generic gradient,
    so green means in-specification for *this* product rather than merely
    cold. The scale is never explained by a floating key: the HUD and the
    hover readout both say, in words, which side of the window the cargo is
    on, and a legend that decodes something already stated in plain language
    is decoration sitting on top of the map.

The map carries **no permanent overlays** beyond the HUD and the playback
control. Road names arrive on hover, where the question is actually asked, and
the ordered itinerary lives beneath the map where it can be read and copied.

No Python map dependency is required (no folium, no pydeck, no API key): this
builds a self-contained Leaflet page and hands it to `st.components.v1.html`.
Tiles come from OpenStreetMap, the same source as the road graph underneath.
"""
from __future__ import annotations

import json

LEAFLET_CSS = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"
LEAFLET_JS = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"


def route_map_html(geometry: dict,
                   origin: dict,
                   destination: dict,
                   trace: list[dict] | None = None,
                   target_min_c: float = 2.0,
                   target_max_c: float = 8.0,
                   drive_hours: float = 0.0,
                   distance_km: float = 0.0,
                   vehicle: str = "🚚",
                   height: int = 520,
                   title: str = "",
                   live: dict | None = None) -> str:
    """Build the map page.

    `geometry`   , {"type": "road"|"straight_line", "coordinates": [[lon, lat], …]}
    `trace`      , cargo temperature samples from `evaluate_route(trace_points=…)`
    `target_*_c` , the product's storage window, used for the colour scale
    `live`       , a real fix from `/v1/fleet/progress`. When present the
                    vehicle is drawn WHERE IT ACTUALLY IS, and the plan becomes
                    the thing it is measured against rather than the thing being
                    animated. An off-route vehicle gets a dashed tether to the
                    route and the map says how far off it is, because a marker
                    snapped silently onto the plan would show smooth progress
                    while the van drove somewhere else.
    """
    coords = [[float(c[1]), float(c[0])] for c in geometry.get("coordinates", [])]
    if len(coords) < 2:
        return _empty(height, "No geometry for this leg.")

    estimated = bool(geometry.get("estimated"))
    payload = {
        "coords": coords,
        "estimated": estimated,
        "trace": trace or [],
        "targetMin": target_min_c,
        "targetMax": target_max_c,
        "driveHours": drive_hours,
        "distanceKm": distance_km,
        "vehicle": vehicle,
        "origin": {"lat": origin["lat"], "lon": origin["lon"],
                   "name": origin.get("name", "Origin"),
                   "id": origin.get("facility_id", "")},
        "destination": {"lat": destination["lat"], "lon": destination["lon"],
                        "name": destination.get("name", "Destination"),
                        "id": destination.get("facility_id", "")},
        "note": geometry.get("note", ""),
        "title": title,
        "live": live or None,
        # Road names, when the index has been built. `pointRoads` is one label
        # per drawn vertex (for the hover readout) and `roads` is the route
        # collapsed into an ordered itinerary (for the panel). Both are absent
        # rather than faked when the index is missing, and the map says so.
        "pointRoads": geometry.get("point_roads") or [],
        "roads": geometry.get("roads") or [],
        "roadsIndexed": bool(geometry.get("roads_indexed")),
        "roadsNote": geometry.get("roads_note", ""),
    }
    # Escaped as Django's json_script does, so a name containing "</script>"
    # cannot end the script block.
    safe_json = (json.dumps(payload).replace("<", "\\u003c").replace(">", "\\u003e")
                 .replace("&", "\\u0026"))
    return _PAGE.replace("__PAYLOAD__", safe_json) \
                .replace("__HEIGHT__", str(height)) \
                .replace("__LEAFLET_CSS__", LEAFLET_CSS) \
                .replace("__LEAFLET_JS__", LEAFLET_JS)


def _empty(height: int, message: str) -> str:
    return (f"<div style='height:{height}px;display:flex;align-items:center;"
            f"justify-content:center;border:1px dashed rgba(128,128,128,.4);"
            f"border-radius:10px;color:#6b7280;font-family:system-ui'>{message}</div>")


_PAGE = """
<link rel="stylesheet" href="__LEAFLET_CSS__"/>
<script src="__LEAFLET_JS__"></script>
<style>
  html,body {margin:0;padding:0;}
  #wrap {position:relative;font-family:system-ui,-apple-system,Segoe UI,sans-serif;}
  #map {height:__HEIGHT__px;border-radius:10px;}
  .van {font-size:26px;line-height:26px;text-align:center;
        filter:drop-shadow(0 1px 2px rgba(0,0,0,.45));}
  .chip {position:absolute;z-index:500;background:rgba(255,255,255,.94);
         border:1px solid rgba(0,0,0,.12);border-radius:9px;padding:7px 11px;
         font-size:12px;box-shadow:0 1px 6px rgba(0,0,0,.14);color:#111;}
  #hud {top:10px;left:56px;min-width:190px;}
  #hud b {font-size:17px;}
  #banner {top:10px;right:10px;max-width:290px;background:rgba(179,38,30,.94);
           color:#fff;border-color:transparent;line-height:1.35;}
  #ctrl {bottom:14px;right:10px;display:flex;gap:6px;align-items:center;}
  #ctrl button {font:inherit;font-size:12px;cursor:pointer;border-radius:7px;
     border:1px solid rgba(0,0,0,.18);background:#fff;padding:4px 10px;}
  #ctrl button:hover {background:#f3f4f6;}
  #ctrl input {width:92px;}
  #note {bottom:14px;left:10px;max-width:250px;color:#4b5563;font-size:11px;
         line-height:1.35;display:none;}
  .road-tip {font:12px system-ui,-apple-system,Segoe UI,sans-serif;}
</style>
<div id="wrap">
  <div id="map"></div>
  <div class="chip" id="hud"></div>
  <div class="chip" id="note"></div>
  <div class="chip" id="ctrl">
    <button id="play">▶ Run the trip</button>
    <input id="scrub" type="range" min="0" max="1000" value="0" step="1"/>
    <button id="reset">↺</button>
  </div>
</div>
<script>
const D = __PAYLOAD__;
// Road and facility names come from OpenStreetMap and the national register,
// which anyone can edit. They are text, never markup.
function esc(v) {
  return String(v === undefined || v === null ? '' : v)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

// An initial view is set immediately, before anything is added. Leaflet needs
// a centre and a zoom before it will accept a layer, and a payload with no
// drawable geometry would otherwise throw on the first marker and leave a
// blank box with no explanation in it.
const map = L.map('map', {scrollWheelZoom: false, zoomControl: true})
             .setView([-29.0, 25.0], 5);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom: 18, attribution: '© OpenStreetMap contributors'
}).addTo(map);

// --- temperature -> colour, anchored to THIS product's window ---------------
function colourFor(t) {
  if (t === null || t === undefined) return '#1f6feb';
  if (t < D.targetMin) return '#2563eb';                    // freezing risk
  if (t <= D.targetMax) return '#1a7f5a';                   // in specification
  if (t <= D.targetMax + 4) return '#d97706';               // drifting out
  return '#b3261e';                                         // well out
}

// Cumulative distance along the drawn line, so "40% of the drive" lands 40% of
// the way along the ROAD rather than 40% of the way through the vertex list , 
// vertices are dense in towns and sparse on the N1.
const cum = [0];
for (let i = 1; i < D.coords.length; i++) {
  const a = L.latLng(D.coords[i-1]), b = L.latLng(D.coords[i]);
  cum.push(cum[i-1] + a.distanceTo(b));
}
const total = cum[cum.length - 1] || 1;

function pointAt(frac) {
  // Nothing to interpolate along. Returning the origin keeps the animation and
  // the hover readout working instead of handing Leaflet a pair of NaNs.
  if (D.coords.length < 2) return [D.origin.lat, D.origin.lon];
  const target = Math.max(0, Math.min(1, frac)) * total;
  let i = 1;
  while (i < cum.length - 1 && cum[i] < target) i++;
  const span = (cum[i] - cum[i-1]) || 1;
  const t = (target - cum[i-1]) / span;
  const a = D.coords[i-1], b = D.coords[i];
  return [a[0] + (b[0]-a[0])*t, a[1] + (b[1]-a[1])*t];
}

function tempAt(frac) {
  if (!D.trace.length) return null;
  let best = D.trace[0];
  for (const s of D.trace) { if (s.fraction_of_drive <= frac) best = s; else break; }
  return best.temp_c;
}

// --- draw the route --------------------------------------------------------
if (D.estimated) {
  L.polyline(D.coords, {color:'#b3261e', weight:3, opacity:.85,
                        dashArray:'8 9'}).addTo(map);
} else if (D.trace.length) {
  // One segment per sample, coloured by the temperature predicted there. This
  // is the whole point of the map: you can see WHERE the cargo gets into
  // trouble, not merely that it did.
  const casing = L.polyline(D.coords, {color:'#111', weight:7, opacity:.18}).addTo(map);
  for (let i = 1; i < D.trace.length; i++) {
    const f0 = D.trace[i-1].fraction_of_drive, f1 = D.trace[i].fraction_of_drive;
    if (f1 <= f0) continue;
    const pts = [];
    const steps = Math.max(2, Math.round((f1 - f0) * 220));
    for (let s = 0; s <= steps; s++) pts.push(pointAt(f0 + (f1-f0)*s/steps));
    L.polyline(pts, {color: colourFor(D.trace[i].temp_c), weight:4.5,
                     opacity:.95}).addTo(map);
  }
} else {
  L.polyline(D.coords, {color:'#1a7f5a', weight:4.5, opacity:.95}).addTo(map);
}

// --- which road am I looking at? ------------------------------------------
// A wide, fully transparent polyline laid over the coloured route. It exists
// only to catch the pointer: the coloured segments are rebuilt per temperature
// sample and binding a tooltip to each of them would give a different answer
// depending on which sub-segment the cursor happened to land on. One hit layer
// over the whole line gives one consistent answer.
//
// The label comes from the nearest DRAWN VERTEX rather than from an
// interpolated position, because that is the resolution at which the backend
// matched road names, reporting anything finer would be inventing precision.
if (D.pointRoads && D.pointRoads.length) {
  const tip = L.tooltip({sticky: true, className: 'road-tip', opacity: 0.95});
  const hit = L.polyline(D.coords, {color:'#000', weight:16, opacity:0,
                                    interactive:true}).addTo(map);
  function nearestVertex(latlng) {
    let best = 0, bestD = Infinity;
    for (let i = 0; i < D.coords.length; i++) {
      const d = latlng.distanceTo(L.latLng(D.coords[i]));
      if (d < bestD) { bestD = d; best = i; }
    }
    return best;
  }
  hit.on('mouseover mousemove', function (e) {
    const i = nearestVertex(e.latlng);
    const road = D.pointRoads[Math.min(i, D.pointRoads.length - 1)]
                 || 'unnamed road';
    const frac = (cum[Math.min(i, cum.length - 1)] || 0) / total;
    const t = tempAt(frac);
    let html = '<b>' + esc(road) + '</b>';
    if (t !== null && t !== undefined) {
      // The verdict travels with the number. With no legend on the map, a
      // bare "9.4 °C" would leave the reader to remember this product's
      // window; saying which side of it we are on does not.
      const verdict = t < D.targetMin ? 'below the window, freeze risk'
                    : t <= D.targetMax ? 'in specification'
                    : 'above the window, accruing heat damage';
      html += '<br>predicted cargo <b style="color:' + colourFor(t) + '">' +
              t.toFixed(1) + ' °C</b>' +
              '<br><span style="color:' + colourFor(t) + '">' + verdict +
              '</span>' +
              '<br><span style="color:#6b7280">window ' +
              D.targetMin.toFixed(0) + '–' + D.targetMax.toFixed(0) +
              ' °C</span>';
    }
    html += '<br><span style="color:#6b7280">' +
            (cum[Math.min(i, cum.length - 1)] / 1000).toFixed(0) +
            ' km along the route</span>';
    tip.setContent(html).setLatLng(e.latlng);
    if (!map.hasLayer(tip)) tip.addTo(map);
  });
  hit.on('mouseout', function () { if (map.hasLayer(tip)) map.removeLayer(tip); });
}

// --- what the map does NOT put on top of itself ----------------------------
//
// There used to be two permanent chips here: a numbered itinerary of every
// road on the route, and a colour key for the temperature scale. Both were
// removed, and the reason is the same for each, they were answering a
// question nobody was asking at that moment, in the one place on the screen
// where the answer costs you the map.
//
// The itinerary covered the north-west quadrant of a national route for the
// whole session, whether or not anyone wanted to read thirty road names. The
// road you actually care about is the one under the cursor, and hovering the
// line gives you that: its name, the predicted cargo temperature there, and
// how far along you are. That is a better answer than the list AND it costs
// nothing when you are not asking for it. The full ordered itinerary is still
// available beneath the map for handing to a driver.
//
// The legend was a colour ramp against the product window. The HUD already
// says the same thing in words as the vehicle moves, "in specification",
// "ABOVE the product window, accruing heat damage", and the hover readout
// gives the number outright. A key that decodes something already stated in
// plain language is decoration.
//
// The one note that survives is the honest failure case: if road names are not
// indexed the map cannot silently pretend otherwise.
const noteBox = document.getElementById('note');
if (!D.roadsIndexed && !D.estimated && !(D.roads && D.roads.length)) {
  noteBox.innerHTML = '<b>Road names not indexed</b><br>' + esc(D.roadsNote ||
    'Build the index with: uv run coldproof-build --road-names');
  noteBox.style.display = 'block';
}

L.marker([D.origin.lat, D.origin.lon]).addTo(map)
 .bindPopup('<b>' + esc(D.origin.name) + '</b><br>' + esc(D.origin.id) + '<br>Depot / origin');
L.circleMarker([D.destination.lat, D.destination.lon],
  {radius:8, color:'#111', weight:2, fillColor:'#fff', fillOpacity:1}).addTo(map)
 .bindPopup('<b>' + esc(D.destination.name) + '</b><br>' + esc(D.destination.id) + '<br>Drop point');

// --- a real fix, if there is one ------------------------------------------
if (D.live && D.live.lat !== undefined) {
  const lv = D.live;
  const here = [lv.lat, lv.lon];
  if (lv.nearest_lat !== undefined && lv.on_route === false) {
    // The tether is the honest part: it shows the distance between where the
    // van is and where the plan assumes it is.
    L.polyline([here, [lv.nearest_lat, lv.nearest_lon]],
               {color:'#b3261e', weight:2, dashArray:'4 6', opacity:.9}).addTo(map);
  }
  L.circleMarker(here, {radius:11, color:'#b3261e', weight:2,
                        fillColor:'#b3261e', fillOpacity:.18}).addTo(map);
}

const vanHome = (D.live && D.live.lat !== undefined)
                ? [D.live.lat, D.live.lon]
                : (D.coords.length ? D.coords[0]
                                   : [D.origin.lat, D.origin.lon]);
const van = L.marker(vanHome, {
  icon: L.divIcon({className:'', html:'<div class="van">' + D.vehicle + '</div>',
                   iconSize:[26,26], iconAnchor:[13,13]}),
  zIndexOffset: 1000,
}).addTo(map);

// --- framing ---------------------------------------------------------------
//
// Leaflet chooses a zoom from the size of the container it can measure at the
// moment fitBounds is called. This page runs inside an iframe the host sizes
// after the document has already executed, so on an unlucky render the map
// measured zero width, took the smallest zoom that could satisfy that, and
// drew the whole world with the van sitting on a national route two pixels
// long. Re-measuring and re-framing after layout settles, and again on every
// later resize, is the whole fix.
//
// A vehicle off the route is framed WITH the route. The van is the thing the
// operator opened the panel to find, and a picture that crops it out to keep
// the plan centred hides exactly the case the panel exists for.
function frameMap() {
  map.invalidateSize({animate: false});
  const pts = D.coords.slice();
  if (D.live && D.live.lat !== undefined) pts.push([D.live.lat, D.live.lon]);
  if (pts.length >= 2) {
    map.fitBounds(L.latLngBounds(pts).pad(0.12));
  } else if (pts.length === 1) {
    map.setView(pts[0], 11);
  } else {
    map.setView([-29.0, 25.0], 5);          // South Africa, so it is never blank
  }
}
frameMap();
window.addEventListener('load', frameMap);
setTimeout(frameMap, 50);
setTimeout(frameMap, 250);
setTimeout(frameMap, 900);
if (window.ResizeObserver) {
  let settled = null;
  new ResizeObserver(function () {
    clearTimeout(settled);
    settled = setTimeout(frameMap, 80);
  }).observe(document.getElementById('map'));
}

// --- HUD -------------------------------------------------------------------
const hud = document.getElementById('hud');
if (D.estimated) {
  const b = document.createElement('div');
  b.className = 'chip'; b.id = 'banner';
  b.innerHTML = '<b>Straight-line estimate</b><br>' +
     esc(D.note || 'No road path was found, so this line is not a route anyone can drive.');
  document.getElementById('wrap').appendChild(b);
}

function render(frac) {
  const p = pointAt(frac);
  van.setLatLng(p);
  const t = tempAt(frac);
  const hrs = D.driveHours * frac;
  hud.innerHTML =
    (D.title ? '<div style="color:#6b7280;font-size:11px">' + esc(D.title) + '</div>' : '') +
    '<b style="color:' + colourFor(t) + '">' +
      (t === null ? ', ' : t.toFixed(2) + ' °C') + '</b>' +
    '<div style="color:#4b5563">' + (D.distanceKm * frac).toFixed(0) + ' / ' +
      D.distanceKm.toFixed(0) + ' km · ' + hrs.toFixed(1) + ' h elapsed</div>' +
    '<div style="color:#6b7280;font-size:11px">' +
      (t === null ? 'no temperature model for this leg'
       : t < D.targetMin ? 'BELOW the product window, freeze risk'
       : t <= D.targetMax ? 'in specification'
       : 'ABOVE the product window, accruing heat damage') + '</div>';
}

// --- playback --------------------------------------------------------------
const scrub = document.getElementById('scrub');
const play = document.getElementById('play');
let timer = null;

function stop() { if (timer) { clearInterval(timer); timer = null; } play.textContent = '▶ Run the trip'; }
function step() {
  let v = parseInt(scrub.value, 10) + 4;
  if (v >= 1000) { v = 1000; stop(); }
  scrub.value = v; render(v / 1000);
}
play.onclick = () => {
  if (timer) { stop(); return; }
  if (parseInt(scrub.value, 10) >= 1000) scrub.value = 0;
  play.textContent = '⏸ Pause';
  timer = setInterval(step, 40);
};
document.getElementById('reset').onclick = () => { stop(); scrub.value = 0; render(0); };
scrub.oninput = () => { stop(); render(parseInt(scrub.value, 10) / 1000); };

if (D.live && D.live.fraction !== undefined) {
  // Start the scrub where the vehicle actually is, so the plan is read from
  // the present moment forward rather than from the depot.
  scrub.value = Math.round(D.live.fraction * 1000);
  render(D.live.fraction);
  van.setLatLng([D.live.lat, D.live.lon]);

  const badge = document.createElement('div');
  badge.className = 'chip'; badge.id = 'live';
  badge.style.top = '10px'; badge.style.right = '10px';
  badge.style.background = 'rgba(26,127,90,.95)'; badge.style.color = '#fff';
  badge.style.borderColor = 'transparent';
  const age = D.live.age_seconds;
  const fresh = age !== undefined && age <= 300;
  if (!fresh) { badge.style.background = 'rgba(107,114,128,.95)'; }
  badge.innerHTML =
    '<b>' + (fresh ? '● LIVE' : '○ LAST FIX') + '</b>' +
    (age !== undefined ? ' &nbsp;' + (age < 90 ? Math.round(age) + ' s'
                                               : Math.round(age/60) + ' min') + ' ago' : '') +
    '<div style="font-size:11px;opacity:.92">' +
      (D.live.along_km !== undefined
        ? D.live.along_km.toFixed(0) + ' / ' + D.live.route_length_km.toFixed(0) + ' km' : '') +
      (D.live.observed_speed_kmh ? ' · ' + D.live.observed_speed_kmh.toFixed(0) + ' km/h' : '') +
      (D.live.eta_hours !== undefined && D.live.eta_hours !== null
        ? ' · ETA ' + D.live.eta_hours.toFixed(1) + ' h' : '') +
    '</div>' +
    (D.live.on_route === false
      ? '<div style="font-size:11px;background:#b3261e;margin:4px -11px -7px;' +
        'padding:4px 11px;border-radius:0 0 9px 9px">' +
        D.live.off_route_km.toFixed(1) + ' km OFF ROUTE</div>' : '');
  document.getElementById('wrap').appendChild(badge);
} else {
  render(0);
}
</script>
"""
