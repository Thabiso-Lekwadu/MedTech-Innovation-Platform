"""Facility-to-facility routing with cumulative thermal exposure along the way.

Generic in both endpoints. The EcoTransit router optimised toward a fixed set of
seven named Northern Cape towns; this one takes any two facilities from the
national registry, or any two coordinates.

Two departures from the original that matter:

**1. The route is scored for potency, not for "spoilage cost".**
`evaluate_route` walks the chosen path, models the cargo temperature along it, and
folds it into a `potency.ExposureState`. The answer is a disposition, usable /
review / discard, with the MKT and the fraction of the product's VVM heat budget
consumed, not an abstract index. And the exposure accumulated on this leg is
*added to whatever the consignment already carried*, so a vial's history survives
the handover between depot, road and clinic fridge.

**2. Route choice is deliberately not the headline.**
The original project's own validation found spoilage-weighted routing beat
time-optimal routing by 0.4% against a 5% target, across 20 long-haul pairs. That
is a real finding, not a bug: on South Africa's national network the
spoilage-optimal road and the fastest road are usually the same road. So this
module still offers both weightings and reports the difference honestly, but the
decision it is built to support is **when to dispatch**, not which road to take.
`compare_departure_windows` is the function that earns its keep.
"""
from __future__ import annotations

import copy

import itertools
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Sequence

import networkx as nx

from .potency import R_GAS, EPI_PRODUCTS, ExposureState, ProductProfile, c_to_k
from .road_network import GraphBundle, haversine_km

logger = logging.getLogger("coldproof_sa.lib.routing")

# Straight-line detour factor applied to fallback estimates. Road distance in
# South Africa typically runs 1.2-1.4x great-circle over long hauls.
STRAIGHT_LINE_DETOUR_FACTOR = 1.30
FALLBACK_SPEED_KMH = 70.0

# Thermal behaviour of an active refrigerated vehicle carrying 2-8 degC stock.
# The cargo box holds setpoint while the unit copes, and drifts upward once
# ambient outpaces it. Same shape as the EcoTransit reefer derate, retuned from
# a -18 degC frozen setpoint to a +5 degC chilled one.
VAN_SETPOINT_C = 5.0
VAN_DERATE_ONSET_C = 30.0          # ambient above which the unit starts losing ground
VAN_DERATE_SLOPE = 0.12            # degC of cargo rise per degC of ambient above onset
VAN_IDLE_ONSET_C = 18.0            # stopped, no airflow: drifts much sooner
VAN_IDLE_SLOPE = 0.45
VAN_K_DRIVE_PER_HOUR = 0.20
VAN_K_IDLE_PER_HOUR = 0.75

# --- a passive cooler box (no active cooling) -------------------------------
# Holdover, RATED AT A REFERENCE AMBIENT, not a flat allowance.
#
# This used to be a flat 6 hours at any ambient, and that is wrong in the
# direction that costs vaccine. A cooler box protects its load by melting ice,
# and melt rate is proportional to the temperature difference driving heat in:
# the same box that holds for most of a day in a 15 degC store is exhausted in
# a few hours at 40 degC. Measured against the old constant, the model gave an
# identical 6-hour hold at 15 degC and at 45 degC, so a van whose refrigeration
# failed on the hottest afternoon of the year was reported as no worse off than
# one that failed at dawn.
#
# `storage_risk.FridgeThermalProfile._effective_reserve_hours` already did this
# correctly for stationary appliances. The two engines now scale their reserve
# the same way, which is also why the numbers from the two are comparable.
COOLER_BOX_LATENT_HOURS = 6.0
# The ambient the rating above is quoted at. WHO PQS rates cold boxes and
# vaccine carriers at 43 degC, so that is the reference used throughout.
COOLER_BOX_REFERENCE_AMBIENT_C = 43.0
# Below some ambient the gradient stops being the limiting factor and the box's
# own insulation does, extrapolating the ratio without a bound would claim a
# week of holdover in a cold room. Four times the rated figure is generous and
# finite.
from .storage_risk import LATENT_RESERVE_MAX_MULTIPLE as COOLER_BOX_MAX_RESERVE_MULTIPLE  # noqa: E402
# Decay constant once the ice is spent. A cooler box is not a fridge: it has no
# thermal mass left and a poor R-value compared with an appliance, so it warms
# fast. The indicative table in `storage_risk.FridgeThermalProfile` puts "cooler
# box with exhausted ice packs" at 3.0+/hour; the old value here was 0.55, a
# well-packed domestic fridge, which again understated the warming.
COOLER_BOX_K_PER_HOUR = 2.4


def cooler_box_reserve_hours(ambient_c: float, load_c: float,
                             rated_hours: float = COOLER_BOX_LATENT_HOURS,
                             reference_ambient_c: float = COOLER_BOX_REFERENCE_AMBIENT_C) -> float:
    """Holdover actually available at this ambient, from a rating at 43 degC.

    Scales inversely with the driving gradient, bounded above so a cold room
    does not produce an absurd figure.
    """
    if rated_hours <= 0:
        return 0.0
    gradient = max(1.0, float(ambient_c) - float(load_c))
    reference_gradient = max(1.0, float(reference_ambient_c) - float(load_c))
    scaled = rated_hours * (reference_gradient / gradient)
    return min(scaled, rated_hours * COOLER_BOX_MAX_RESERVE_MULTIPLE)


# ---------------------------------------------------------------------------
# What a road costs a vaccine
#
# The cost this router minimised was inherited, almost unchanged, from a
# fish-and-seafood cold chain:
#
#     spoilage_cost_edge = travel_time_hr * (0.5 + 0.5 * roughness ** 1.0)
#
# `roughness` was a per-road-class constant, 1.0 on a motorway, 2.1 on an
# unclassified road, described in the original project's own data dictionary
# as a modelling assumption rather than a fitted value. For fish it is
# defensible: a bumpy road bruises a carcass, and bruising is how that cargo
# loses value.
#
# **A vaccine does not bruise.** Potency is lost to an Arrhenius reaction whose
# rate depends on TEMPERATURE and whose damage accumulates with TIME. There is
# no mechanism by which a rough road surface degrades a vial's antigen, so
# every route this system chose was being biased by a quantity with no causal
# link to the outcome it claimed to protect, and the bias was not neutral: it
# systematically preferred motorways over the unclassified roads that are often
# the only mapped access to a rural clinic. (Vibration is not entirely
# irrelevant to vaccines, agitation can aggregate an adjuvanted product, but
# that is a packing and handling failure with a different mechanism, a
# different remedy and no representation in this model. Pretending the
# roughness term stood in for it would be a rationalisation after the fact.)
#
# What replaces it is the same physics that produces the disposition:
#
#     heat dose on an edge  =  time on the edge  x  Arrhenius rate at the cargo
#                              temperature that edge's AMBIENT implies
#
#     cost(edge)  =  travel_time_hr
#                    + detour_hours_per_pct_budget
#                      * 100 * (heat dose / this product's VVM heat budget)
#
# Three properties are worth stating, because each one was a defect before:
#
#   * **It is the product's own budget.** OPV reaches its heat endpoint about
#     fifteen times faster than a VVM30 product, so the same hot road is worth
#     detouring around for one and not the other. A single roughness constant
#     could not express that, and did not try.
#   * **The exchange rate is a policy, and it is named.** `detour_hours_per_
#     pct_budget` says how many extra hours of driving you will accept to save
#     one percent of the heat budget. An EPI manager can disagree with 1.0 and
#     change it. Nobody could disagree with `mech_weight = 0.5`, because it did
#     not mean anything.
#   * **With nothing accruing, it IS the time-optimal path.** Below the
#     product's heat-accrual threshold the Arrhenius term is zero and the cost
#     collapses to travel time. That is the correct behaviour, if no road on
#     the network is damaging this cargo, take the fastest one, and it also
#     removes a real hazard in the old formula, where a degenerate all-zero
#     cost would have let Dijkstra return an arbitrary path.
#
# This is computed at QUERY time, not baked into the graph, and that is the
# other half of the change. Ambient is not a property of a road: it depends on
# where the road is, what day it is and what hour the van leaves. A cost welded
# into the graph at build time could never respond to any of that, and the
# national graph takes about forty minutes to build, so it could not be
# recomputed either. A callable weight costs a little speed per query and makes
# the route answer the question that was actually asked.
# ---------------------------------------------------------------------------

# Hours of extra driving accepted to avoid spending 1% of the product's heat
# budget. Deliberately a round number: it is a policy position, not a
# measurement, and it should be read and argued with rather than trusted.
DEFAULT_DETOUR_HOURS_PER_PCT_BUDGET = 1.0

# Used for a product with no VVM category, so the cost stays on the same scale
# instead of dividing by nothing. VVM30 is the most common EPI category.
REFERENCE_VVM_BUDGET_HOURS = 30.0 * 24.0


def heat_rate_ratio(temp_c: float, product: ProductProfile) -> float:
    """Arrhenius damage rate at `temp_c`, relative to the rate at 37 degC.

    The same expression `ExposureState.observe` integrates, exposed so the
    router can price an edge with the identical physics that later produces the
    verdict. Below the product's heat-accrual threshold it is exactly zero:
    stock inside its window is not accruing damage, and a cost function that
    charged for it anyway would invent a preference between two safe roads.
    """
    if temp_c <= product.heat_accrual_threshold_c:
        return 0.0
    return product.heat_rate_vs(float(temp_c), 37.0)


def thermal_cost_is_flat(product: ProductProfile, ambient, active_cooling: bool) -> bool:
    """Whether the heat term is zero on every edge, so the cost IS travel time.

    Interpolation between samples cannot produce a temperature outside their
    range, so the hottest the cargo can get anywhere on this route is the
    hottest sample. If the cargo is still below the product's heat-accrual
    threshold there, `heat_rate_ratio` returns exactly zero at every point, the
    cost function reduces to `travel_time_hr`, and the route is provably the
    same one the time-optimal search finds.

    That is not an edge case, it is the normal case for a refrigerated van: the
    unit holds its setpoint until ambient outruns it, and at 45 degC outside the
    cargo is still under 7 degC. Knowing it in advance is worth real time,
    because a Python callable weight makes every edge relaxation a function call
    and turns a national search from seconds into tens of seconds.

    Conservative by construction: when it cannot tell, it says False and the
    full cost function runs.
    """
    try:
        if isinstance(ambient, (int, float)):
            hottest = float(ambient)
        else:
            hottest = float(ambient.span()[1])
    except Exception:                                            # pragma: no cover
        return False
    cargo_c = _van_equilibrium(hottest, True) if active_cooling else hottest
    return heat_rate_ratio(cargo_c, product) == 0.0


class AmbientField:
    """Ambient temperature anywhere on the route, interpolated from samples.

    Asking a weather provider for the temperature at each of a national graph's
    1.6 million edges is not an option, so the field is built from a handful of
    real samples along the corridor and interpolated between them by inverse
    distance weighting.

    That is an approximation and it is labelled as one, `as_dict()` reports how
    many samples it was built from and where they came from, and a field built
    from a single sample says so, because a single sample is a constant wearing
    the costume of a field. It is still a considerable improvement on what it
    replaces, which was one ambient figure averaged across an entire
    cross-country route and then not used for route choice at all.
    """

    __slots__ = ("samples", "source", "power", "_cache")

    def __init__(self, samples: Sequence[tuple], source: str = "unknown",
                 power: float = 2.0) -> None:
        self.samples = [(float(lon), float(lat), float(t)) for lon, lat, t in samples]
        self.source = source
        self.power = float(power)
        self._cache: dict = {}

    @classmethod
    def constant(cls, temp_c: float, source: str = "constant") -> "AmbientField":
        """A single figure for the whole route, what the system used to do."""
        return cls([(0.0, 0.0, temp_c)], source=source)

    def at(self, lon: float, lat: float) -> float:
        if len(self.samples) == 1:
            return self.samples[0][2]
        # Rounded to ~1 km before caching. Adjacent graph vertices are metres
        # apart and ambient does not vary at that scale, so this turns millions
        # of interpolations into thousands without changing any answer.
        key = (round(lon, 2), round(lat, 2))
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        num = den = 0.0
        for s_lon, s_lat, temp in self.samples:
            d = haversine_km(lon, lat, s_lon, s_lat)
            if d < 1e-6:
                num, den = temp, 1.0
                break
            w = 1.0 / (d ** self.power)
            num += w * temp
            den += w
        value = num / den if den else self.samples[0][2]
        self._cache[key] = value
        return value

    def span(self) -> tuple:
        temps = [t for _, _, t in self.samples]
        return (min(temps), max(temps))

    @property
    def is_constant(self) -> bool:
        """True when the field cannot vary along the route.

        One sample is a constant, and so are several samples that all carry
        the same figure, which is what a fallback provider returns for every
        point when the weather service could not be reached. Reporting the
        second case as a field would claim a spatial variation that was never
        measured.
        """
        lo, hi = self.span()
        return len(self.samples) == 1 or (hi - lo) < 1e-9

    def as_dict(self) -> dict:
        lo, hi = self.span()
        if len(self.samples) == 1:
            note = ("One sample, this is a single ambient figure applied to "
                    "the whole route, not a field. Route choice cannot "
                    "respond to temperature that does not vary.")
        elif self.is_constant:
            note = ("%d sampled points, all at the same %.1f degC, so this is a "
                    "constant, not a field. Usually it means the weather "
                    "service could not be reached and every point fell back "
                    "to the same figure. Route choice cannot respond to "
                    "temperature that does not vary." % (len(self.samples), lo))
        else:
            note = ("Inverse-distance interpolation between %d sampled "
                    "points. Between samples this is an estimate, not a "
                    "measurement." % len(self.samples))
        return {
            "samples": len(self.samples),
            "source": self.source,
            "min_c": round(lo, 2), "max_c": round(hi, 2),
            "is_constant": self.is_constant,
            "note": note,
        }


def thermal_edge_cost(
    bundle,
    product: ProductProfile,
    ambient: "AmbientField",
    detour_hours_per_pct_budget: float = DEFAULT_DETOUR_HOURS_PER_PCT_BUDGET,
    active_cooling: bool = True,
    journey_hours: float | None = None,
) -> Callable:
    """A networkx edge-weight callable pricing each road in potency terms.

    Returned rather than precomputed so the graph is never rebuilt: Dijkstra
    calls this per edge it relaxes, and the ambient field it closes over is
    whatever this particular journey faces.

    **The cooler-box correction, and why it is a journey-level scalar.**
    A passive box holds its setpoint until the ice is gone and only then rides
    at ambient, so the first hours of a passive trip accrue nothing. Pricing
    every passive edge at full ambient would make the router detour around heat
    the cargo never actually meets, on a two-hour run with six hours of ice,
    all of it.

    The correct answer depends on how far into the journey an edge sits, and
    Dijkstra cannot express that: a shortest-path weight must be a function of
    the edge alone, or the algorithm's optimality guarantee does not hold. So
    the reserve is applied as one journey-level fraction, the share of the
    expected trip that happens after the ice is spent, estimated from a
    time-optimal first pass, rather than pretended to be per-edge state. It is
    an approximation, it is stated as one, and it is a great deal closer than
    either ignoring the reserve or ignoring the ambient.
    """
    budget_hours = ((product.vvm_days_at_37c or 0.0) * 24.0) or REFERENCE_VVM_BUDGET_HOURS
    price = float(detour_hours_per_pct_budget) * 100.0 / budget_hours
    nodes = bundle.G_main.nodes

    exposed_fraction = 1.0
    if not active_cooling and journey_hours and journey_hours > 0:
        mean_ambient = sum(t for _, _, t in ambient.samples) / len(ambient.samples)
        reserve = cooler_box_reserve_hours(mean_ambient, VAN_SETPOINT_C)
        exposed_fraction = max(0.0, journey_hours - reserve) / journey_hours
    price *= exposed_fraction

    def weight(u, v, data) -> float:
        tt = float(data.get("travel_time_hr", 0.0) or 0.0)
        if tt <= 0.0:
            return 0.0
        # The midpoint of the edge. A graph vertex is metres from its
        # neighbour, so either endpoint would do; the midpoint is simply the
        # least arbitrary of the three.
        a, b = nodes[u], nodes[v]
        lon = (a.get("lon", 0.0) + b.get("lon", 0.0)) / 2.0
        lat = (a.get("lat", 0.0) + b.get("lat", 0.0)) / 2.0
        ambient_c = ambient.at(lon, lat)
        # Cargo temperature, not air temperature. A refrigerated van holds its
        # setpoint until ambient outruns the unit; a passive box does not, and
        # rides at ambient once its ice is gone. Charging the route for outside
        # air would price a journey the cargo never takes.
        cargo_c = _van_equilibrium(ambient_c, True) if active_cooling else ambient_c
        return tt + price * tt * heat_rate_ratio(cargo_c, product)

    return weight


# ---------------------------------------------------------------------------
# Searching the graph
# ---------------------------------------------------------------------------
def _shortest_path(bundle, source, target, weight):
    """Dijkstra, deliberately, and this comment is why.

    The obvious optimisation for a national leg is A* with a straight-line
    heuristic, on the reasoning that Dijkstra expands in every direction until
    it happens to reach the far end while A* walks towards it. We built it and
    measured it on a 160,000 node road-shaped graph with motorway corridors
    through it, using both a haversine heuristic and a cheap equirectangular
    one, and A* came out 20% to 100% SLOWER on every pair we tried. The
    heuristic has to be evaluated for every node the search touches, and in
    Python that costs more than the expansions it saves.

    It is recorded here so nobody spends an afternoon re-deriving it. If this is
    revisited, the thing to change is the graph, not the search: contracting the
    long chains of degree-two vertices that a 150 m grid produces would cut the
    search space by far more than a heuristic ever will.
    """
    return nx.shortest_path(bundle.G_main, source, target, weight=weight)


# Resolved routes, keyed by everything that changes the answer. Pressing
# "Evaluate this trip" twice on the same pair should not walk the national graph
# twice, and a demonstration is mostly the same few pairs over and over. Small
# and bounded: a national path is a long list of node ids, so this is a cache,
# not a store.
_ROUTE_CACHE: dict = {}
_ROUTE_CACHE_LIMIT = 64


def clear_route_cache() -> None:
    """Drop every cached path. Call after the graph is rebuilt or reloaded."""
    _ROUTE_CACHE.clear()


_next_bundle_token = itertools.count(1)


def _bundle_token(bundle) -> int:
    """A stable identity for this graph, minted once and kept on the bundle.

    `id()` would have been the obvious thing and is the wrong thing: CPython
    reuses the id of a freed object, so a bundle released after a reload could
    hand its id to the next one and the cache would serve paths found in a
    graph that no longer exists. Rare, and silently wrong when it happens,
    which is the combination worth spending six lines on.
    """
    token = getattr(bundle, "_route_cache_token", None)
    if token is None:
        token = next(_next_bundle_token)
        try:
            bundle._route_cache_token = token
        except Exception:                                        # pragma: no cover
            return 0                                             # never cache
    return token


def _ambient_signature(ambient) -> tuple:
    """Enough of the ambient to know whether two routes would price the same.

    Two fields built from the same samples price every edge identically, so the
    samples are the signature. Rounded, because a hundredth of a degree does not
    change a road and float noise should not cost a cache hit.
    """
    if ambient is None:
        return ("none",)
    if isinstance(ambient, (int, float)):
        return ("constant", round(float(ambient), 2))
    try:
        return ("field", tuple(sorted(
            (round(lon, 4), round(lat, 4), round(temp, 2))
            for lon, lat, temp in ambient.samples)))
    except Exception:                                            # pragma: no cover
        return ("unhashable", id(ambient))


@dataclass
class RouteLeg:
    """One resolved route between two points."""
    origin_id: str
    destination_id: str
    origin_name: str
    destination_name: str
    distance_km: float
    drive_hours: float
    path_nodes: list
    method: str                    # "road" | "estimated"
    weighting: str                 # "spoilage" | "time"
    estimated: bool
    surface_profile: dict
    note: str = ""
    # The straight line between the two facilities, and whether the route came
    # back shorter than it. No road can be, so a leg that fails this is not a
    # rounding wobble, it is a measurement that cannot be true, and it is worth
    # a field of its own instead of a sentence buried in `note`.
    straight_line_km: float = 0.0
    distance_is_impossible: bool = False
    # What this route was actually minimised for, in terms a reader can check.
    # A route is a decision, and a decision whose criterion is not written down
    # beside it cannot be audited or argued with.
    cost_model: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if k != "path_nodes"}
        d["hop_count"] = len(self.path_nodes)
        return d


# ---------------------------------------------------------------------------
# Path finding
# ---------------------------------------------------------------------------
def _cost_model_description(weighting, product, ambient,
                            detour_hours_per_pct_budget) -> dict:
    """Say, in the response, what the route was minimised for."""
    if weighting == "estimated":
        return {"weighting": "estimated",
                "explanation": "No path was found, so nothing was optimised. "
                               "This is a straight line."}
    if weighting == "time":
        return {"weighting": "time",
                "explanation": "Minimises travel time. Nothing is priced for "
                               "potency."}
    if weighting == "spoilage":
        return {"weighting": "spoilage",
                "deprecated": True,
                "explanation": "LEGACY. Minimises travel time scaled by a "
                               "per-road-class surface-roughness constant "
                               "inherited from a seafood cold chain. Road "
                               "surface has no causal link to vaccine potency; "
                               "this is retained only for comparison."}
    budget_hours = ((product.vvm_days_at_37c or 0.0) * 24.0
                    or REFERENCE_VVM_BUDGET_HOURS)
    return {
        "weighting": "thermal",
        "product": product.key if hasattr(product, "key") else None,
        "vvm_class": product.vvm_class,
        "heat_budget_hours_at_37c": round(budget_hours, 1),
        "heat_accrual_threshold_c": product.heat_accrual_threshold_c,
        "detour_hours_per_pct_budget": float(detour_hours_per_pct_budget),
        "ambient_field": ambient.as_dict() if ambient is not None else None,
        "explanation": (
            "Minimises travel time plus the potency lost to the ambient each "
            "road passes through, priced against THIS product's own heat "
            "budget (%s, %.0f equivalent hours at 37 degC). The exchange rate "
            "is %g hour(s) of extra driving per 1%% of that budget saved. "
            "Below %g degC cargo temperature nothing accrues and the cost is "
            "travel time alone."
            % (product.vvm_class, budget_hours,
               float(detour_hours_per_pct_budget),
               product.heat_accrual_threshold_c)),
    }


def route_between(
    bundle: GraphBundle | None,
    origin,
    destination,
    snapped: dict | None = None,
    weighting: str = "thermal",
    product: ProductProfile | None = None,
    ambient: "AmbientField | float | None" = None,
    detour_hours_per_pct_budget: float = DEFAULT_DETOUR_HOURS_PER_PCT_BUDGET,
    active_cooling: bool = True,
) -> RouteLeg:
    """Shortest path between two facilities.

    `weighting`:

      * **"thermal"** (default), minimise travel time plus the potency this
        product loses to the ambient each road passes through. See the long
        note above `RouteLeg` for why this replaced the inherited roughness
        cost, and why it is computed here rather than baked into the graph.
      * **"time"**, minimise travel time alone.
      * **"spoilage"**, the legacy roughness-weighted cost stored on the graph
        edges. Kept ONLY so an existing graph can still be scored against the
        old behaviour and the change can be measured rather than asserted. It
        prices a vaccine by road surface and should not be used for a decision.

    `ambient` may be an `AmbientField`, a bare number (treated as one constant
    sample, and reported as such), or None. With no ambient and no product
    there is nothing to price, so "thermal" degrades to "time" and the leg says
    so rather than inventing a temperature.

    Falls back to a **flagged straight-line estimate** when the graph is absent,
    either endpoint is unmapped, or no path exists between components. It never
    raises and never silently pretends an estimate is a road route: `estimated`
    and `method` carry that, and the dashboard surfaces it.
    """
    if isinstance(ambient, (int, float)):
        ambient = AmbientField.constant(float(ambient), source="single figure")

    cost_note = ""
    if weighting == "thermal" and (product is None or ambient is None):
        # Silently falling back to the roughness cost here is how the old
        # behaviour would survive as a default nobody chose. Fall back to TIME,
        # and say why on the leg.
        weighting = "time"
        cost_note = ("No product or no ambient field was supplied, so this leg "
                     "was routed on travel time alone. Nothing was priced for "
                     "potency.")

    def fallback(note: str) -> RouteLeg:
        straight = haversine_km(origin.lon, origin.lat, destination.lon, destination.lat)
        dist = straight * STRAIGHT_LINE_DETOUR_FACTOR
        return RouteLeg(
            origin_id=origin.facility_id, destination_id=destination.facility_id,
            origin_name=origin.name, destination_name=destination.name,
            distance_km=round(dist, 2), drive_hours=round(dist / FALLBACK_SPEED_KMH, 3),
            path_nodes=[], method="estimated", weighting=weighting, estimated=True,
            surface_profile={}, note=note,
            straight_line_km=round(straight, 2),
            cost_model=_cost_model_description(
                "estimated", product, ambient, detour_hours_per_pct_budget),
        )

    if bundle is None or bundle.G_main.number_of_nodes() == 0:
        return fallback("No national road graph loaded, straight-line estimate "
                        "(x1.30 detour factor). Build it with "
                        "`uv run coldproof-build --roads --graph`.")

    snapped = snapped or {}
    o_snap = snapped.get(origin.facility_id)
    d_snap = snapped.get(destination.facility_id)
    if not o_snap or not d_snap:
        return fallback("One or both facilities are not snapped to the road graph, "
                        "straight-line estimate.")
    if not o_snap.get("reachable") or not d_snap.get("reachable"):
        return fallback("A facility is more than 25 km from any mapped road "
                        "(likely an OSM coverage gap), straight-line estimate.")

    flat_cost = False
    if weighting == "thermal":
        # Ask first whether the heat term can be anything but zero on this
        # route. When it cannot, the cost IS travel time, and saying so up front
        # replaces a Python call per edge relaxation with a dictionary lookup.
        # The path is identical, which is the only reason this is allowed.
        flat_cost = thermal_cost_is_flat(product, ambient, active_cooling)
        if flat_cost:
            weight_key = "travel_time_hr"
        else:
            journey_hours = None
            if not active_cooling:
                # One cheap time-optimal pass, only to size the journey against
                # the cooler box's ice reserve. Skipped entirely for an active
                # van, where there is no reserve to model.
                try:
                    journey_hours = nx.shortest_path_length(
                        bundle.G_main, o_snap["node"], d_snap["node"],
                        weight="travel_time_hr")
                except (nx.NetworkXNoPath, nx.NodeNotFound):
                    journey_hours = None
            weight_key = thermal_edge_cost(
                bundle, product, ambient,
                detour_hours_per_pct_budget=detour_hours_per_pct_budget,
                active_cooling=active_cooling, journey_hours=journey_hours)
    elif weighting == "spoilage":
        weight_key = "spoilage_cost_edge"
    else:
        weight_key = "travel_time_hr"

    # Everything that changes which path comes back. The ambient field is in
    # here by its span and sample count, because two different fields that
    # agree on both produce the same edge costs.
    token = _bundle_token(bundle)
    cache_key = (
        token, o_snap["node"], d_snap["node"],
        weight_key if isinstance(weight_key, str) else "thermal",
        getattr(product, "key", None) or getattr(product, "name", None),
        bool(active_cooling), float(detour_hours_per_pct_budget),
        _ambient_signature(ambient), flat_cost,
    )
    path = _ROUTE_CACHE.get(cache_key) if token else None
    if path is None:
        try:
            path = _shortest_path(bundle, o_snap["node"], d_snap["node"], weight_key)
        except (nx.NetworkXNoPath, nx.NodeNotFound) as exc:
            return fallback(f"No road path found between these facilities ({exc.__class__.__name__}) "
                            ",  they are probably on disconnected components of the national "
                            "graph. Straight-line estimate.")
        if token:
            if len(_ROUTE_CACHE) >= _ROUTE_CACHE_LIMIT:
                _ROUTE_CACHE.pop(next(iter(_ROUTE_CACHE)))
            _ROUTE_CACHE[cache_key] = path

    dist_km = 0.0
    hours = 0.0
    surface: dict[str, float] = {}
    for u, v in zip(path[:-1], path[1:]):
        d = bundle.G_main[u][v]
        km = float(d.get("length_km", 0.0))
        dist_km += km
        hours += float(d.get("travel_time_hr", 0.0))
        surface[str(d.get("fclass", "unknown"))] = surface.get(str(d.get("fclass", "unknown")), 0.0) + km

    # Add the unmapped hops from each facility to its snapped node.
    approach_km = o_snap["distance_km"] + d_snap["distance_km"]
    dist_km += approach_km
    hours += approach_km / 40.0  # slow local approach

    notes = []
    if approach_km > 0.5:
        notes.append("%.1f km of unmapped local approach included." % approach_km)
    if cost_note:
        notes.append(cost_note)

    # The one check on a road distance that needs no reference data: a road
    # between two points cannot be shorter than the straight line between them.
    # A leg that fails it is not slightly off, it is impossible, and the cause
    # is the graph rather than the router. A tolerance of 1% keeps rounding and
    # the coarse boundary clip from raising it.
    straight_km = haversine_km(origin.lon, origin.lat,
                               destination.lon, destination.lat)
    impossible = dist_km > 0 and straight_km > 0 and dist_km < straight_km * 0.99
    if impossible:
        notes.append(
            "This leg measures %.0f km, which is shorter than the %.0f km "
            "straight line between the two facilities, so it cannot be right. "
            "The graph was built before the edge-length fix and drops the road "
            "covered inside each %.0f m cluster cell. Rebuild it with "
            "`uv run coldproof-build --roads --graph`."
            % (dist_km, straight_km,
               float((getattr(bundle, "meta", {}) or {})
                     .get("snap_tolerance_m") or 150.0)))

    leg = RouteLeg(
        origin_id=origin.facility_id, destination_id=destination.facility_id,
        origin_name=origin.name, destination_name=destination.name,
        distance_km=round(dist_km, 2), drive_hours=round(hours, 3),
        path_nodes=path, method="road", weighting=weighting, estimated=False,
        surface_profile={k: round(v, 2) for k, v in
                         sorted(surface.items(), key=lambda kv: -kv[1])},
        note=" ".join(notes),
        straight_line_km=round(straight_km, 2),
        distance_is_impossible=impossible,
    )
    leg.cost_model = _cost_model_description(
        weighting, product, ambient, detour_hours_per_pct_budget)
    return leg


def compare_weightings(bundle, origin, destination, snapped=None,
                       product: ProductProfile | None = None,
                       ambient: "AmbientField | float | None" = None,
                       detour_hours_per_pct_budget: float =
                       DEFAULT_DETOUR_HOURS_PER_PCT_BUDGET,
                       active_cooling: bool = True) -> dict:
    """Score the potency-optimal path against the time-optimal path, and
    against the roughness-weighted path it replaced.

    Reports the difference rather than assuming one. The original project's
    validation measured 0.4% for the OLD cost function on long-haul South
    African pairs, and this function is how that claim stays honest instead of
    becoming folklore. The legacy line is kept deliberately: a cost function
    was replaced on a causal argument, and the honest thing is to show what the
    replacement actually changes on a real pair rather than to assert that it
    must be better.
    """
    time_ = route_between(bundle, origin, destination, snapped, "time")
    legacy = route_between(bundle, origin, destination, snapped, "spoilage")

    thermal = None
    if product is not None and ambient is not None:
        thermal = route_between(
            bundle, origin, destination, snapped, "thermal",
            product=product, ambient=ambient,
            detour_hours_per_pct_budget=detour_hours_per_pct_budget,
            active_cooling=active_cooling)

    out = {
        "time_optimal": time_.as_dict(),
        "legacy_roughness_optimal": legacy.as_dict(),
        "legacy_same_path": legacy.path_nodes == time_.path_nodes,
        "legacy_note": (
            "The roughness weighting is retained for comparison only. It "
            "prices a vaccine by road surface, which has no causal link to "
            "potency."),
    }
    if thermal is None:
        out["potency_optimal"] = None
        out["verdict"] = ("No product or ambient field was supplied, so the "
                          "potency-weighted route was not computed. Only the "
                          "time-optimal and legacy paths are shown.")
        return out

    same = thermal.path_nodes == time_.path_nodes
    delta_h = thermal.drive_hours - time_.drive_hours
    out.update({
        "potency_optimal": thermal.as_dict(),
        "same_path": same,
        "extra_minutes_for_potency_route": round(delta_h * 60.0, 1),
        "verdict": (
            "Identical path, at this ambient the safest road for %s is also "
            "the fastest. That is a finding, not a failure: on a good trunk "
            "network it is the usual answer, and it means the decision worth "
            "making is WHEN to leave, not which road to take."
            % thermal.cost_model.get("vvm_class", "this product")
            if same else
            "Different paths. The potency-weighted route costs %.0f extra "
            "minutes of driving to avoid hotter road." % (delta_h * 60.0)
        ),
    })
    return out


# ---------------------------------------------------------------------------
# Thermal evaluation along a route
# ---------------------------------------------------------------------------
def _van_equilibrium(ambient_c: float, moving: bool) -> float:
    if moving:
        return VAN_SETPOINT_C + max(0.0, ambient_c - VAN_DERATE_ONSET_C) * VAN_DERATE_SLOPE
    return VAN_SETPOINT_C + max(0.0, ambient_c - VAN_IDLE_ONSET_C) * VAN_IDLE_SLOPE


def evaluate_route(
    leg: RouteLeg,
    product: ProductProfile,
    ambient_c: float,
    idle_hours: float = 0.0,
    start_temp_c: float | None = None,
    prior_exposure: ExposureState | None = None,
    dt_hours: float = 0.05,
    active_cooling: bool = True,
    trace_points: int = 0,
) -> dict:
    """Model cargo temperature along the leg and return a potency disposition.

    `prior_exposure` is the consignment's accumulated history. Pass it and the
    leg's damage is *added* to it, which is the whole point: the depot leg is not
    forgotten when the van arrives.

    `active_cooling=False` models a passive cooler box for the last mile, which
    holds on latent heat and then climbs.
    """
    # A copy: the caller's history is theirs. Folding the leg into it in place
    # made two lines of the same product share, and double count, one object.
    state = (copy.deepcopy(prior_exposure) if prior_exposure is not None
             else ExposureState(product=product))
    temp = VAN_SETPOINT_C if start_temp_c is None else start_temp_c
    peak = temp
    trough = temp

    # Ambient-scaled, not flat. See `cooler_box_reserve_hours`.
    latent_left = (0.0 if active_cooling
                   else cooler_box_reserve_hours(ambient_c, temp))

    drive_hours = max(0.0, leg.drive_hours)
    # A sampled cargo-temperature profile along the leg, for the map and the
    # chart. Sampled from the same integration the disposition comes from , 
    # never recomputed separately, so the picture and the verdict cannot
    # disagree.
    trace: list[dict] = []
    trace_every = None
    if trace_points > 0:
        total_steps = max(1, int((drive_hours + max(0.0, idle_hours)) / dt_hours))
        trace_every = max(1, total_steps // max(1, trace_points))
        trace.append({"hours": 0.0, "temp_c": round(temp, 3),
                      "fraction_of_drive": 0.0, "moving": True})

    elapsed = 0.0
    step_index = 0
    for phase_hours, moving in ((drive_hours, True), (max(0.0, idle_hours), False)):
        eq = _van_equilibrium(ambient_c, moving) if active_cooling else ambient_c
        k = ((VAN_K_DRIVE_PER_HOUR if moving else VAN_K_IDLE_PER_HOUR)
             if active_cooling else COOLER_BOX_K_PER_HOUR)
        steps = int(phase_hours / dt_hours)
        for _ in range(steps):
            if latent_left > 0.0:
                latent_left -= dt_hours
            else:
                temp = eq + (temp - eq) * math.exp(-k * dt_hours)
            peak = max(peak, temp)
            trough = min(trough, temp)
            state.observe(temp, dt_hours)
            elapsed += dt_hours
            step_index += 1
            if trace_every and step_index % trace_every == 0:
                trace.append({
                    "hours": round(elapsed, 4),
                    "temp_c": round(temp, 3),
                    # Where the van is along the ROAD. During the stop it has
                    # arrived, so the fraction stays at 1.0 and the marker waits
                    # there rather than sliding off the end of the route.
                    "fraction_of_drive": round(min(elapsed / drive_hours, 1.0), 5)
                    if drive_hours > 0 else 1.0,
                    "moving": moving,
                })
    if trace_every and (not trace or trace[-1]["hours"] < elapsed):
        trace.append({"hours": round(elapsed, 4), "temp_c": round(temp, 3),
                      "fraction_of_drive": 1.0, "moving": False})

    verdict = state.verdict()
    return {
        "trace": trace,
        "leg": leg.as_dict(),
        "ambient_c": ambient_c,
        "idle_hours": idle_hours,
        "active_cooling": active_cooling,
        "arrival_temp_c": round(temp, 2),
        "peak_temp_c": round(peak, 2),
        "min_temp_c": round(trough, 2),
        "exposure": state.as_dict(),
        "disposition": verdict["status"],
        "reason": verdict["reason"],
        "detail": verdict["detail"],
        "in_spec_on_arrival": product.target_min_c <= temp <= product.target_max_c,
    }


# ---------------------------------------------------------------------------
# The decision that actually matters: when to dispatch
# ---------------------------------------------------------------------------
def compare_departure_windows(
    leg: RouteLeg,
    product: ProductProfile,
    ambient_by_hour: Callable[[datetime], float],
    start: datetime | None = None,
    windows: int = 8,
    window_hours: float = 3.0,
    idle_hours: float = 0.5,
) -> list[dict]:
    """Score candidate departure slots and rank them.

    This is the transport contribution that survives scrutiny. Route choice gains
    0.4%; departure timing routinely changes the peak cargo temperature by several
    degrees, because a van leaving at 05:00 and one leaving at 13:00 drive through
    completely different thermal days.

    `ambient_by_hour(dt) -> degC` is supplied by the caller so this stays testable
   , pass a forecast lookup in production, a closure in tests.
    """
    start = start or datetime.now(timezone.utc)
    results = []
    for i in range(windows):
        depart = start + timedelta(hours=i * window_hours)
        # Sample ambient across the drive rather than at departure only.
        samples = max(2, int(leg.drive_hours) + 1)
        temps = [ambient_by_hour(depart + timedelta(hours=h * leg.drive_hours / (samples - 1)))
                 for h in range(samples)]
        mean_ambient = sum(temps) / len(temps)
        peak_ambient = max(temps)

        ev = evaluate_route(leg, product, ambient_c=mean_ambient, idle_hours=idle_hours,
                            prior_exposure=ExposureState(product=product))
        results.append({
            "departure_iso": depart.isoformat(),
            "departure_local_hour": depart.hour,
            "mean_ambient_c": round(mean_ambient, 1),
            "peak_ambient_c": round(peak_ambient, 1),
            "arrival_temp_c": ev["arrival_temp_c"],
            "peak_cargo_temp_c": ev["peak_temp_c"],
            "vvm_budget_used_pct": round(
                (ev["exposure"]["vvm_budget_used_fraction"] or 0.0) * 100, 3),
            "disposition": ev["disposition"],
            "in_spec_on_arrival": ev["in_spec_on_arrival"],
        })

    results.sort(key=lambda r: (r["vvm_budget_used_pct"], r["peak_cargo_temp_c"]))
    for rank, r in enumerate(results, start=1):
        r["rank"] = rank
    best, worst = results[0], results[-1]
    for r in results:
        r["recommended"] = r is best
    logger.info("[ROUTING] Best departure %s (peak cargo %.1f degC) vs worst %s (%.1f degC) "
                ",  a %.1f degC difference from timing alone.",
                best["departure_iso"], best["peak_cargo_temp_c"],
                worst["departure_iso"], worst["peak_cargo_temp_c"],
                worst["peak_cargo_temp_c"] - best["peak_cargo_temp_c"])
    return results


def nearest_reachable_facilities(
    bundle, registry, origin, snapped: dict | None = None,
    kind: str | None = None, limit: int = 5,
) -> list[dict]:
    """Rank candidate drop points by actual road time from an origin.

    Shortlists on great-circle distance (cheap) then routes the shortlist
    (expensive), so a national registry does not mean a national Dijkstra sweep.
    """
    shortlist = registry.nearest(origin.lon, origin.lat, kind=kind, limit=limit * 4)
    out = []
    for facility, straight_km in shortlist:
        if facility.facility_id == origin.facility_id:
            continue
        leg = route_between(bundle, origin, facility, snapped, "spoilage")
        out.append({
            "facility": facility.as_dict(),
            "straight_line_km": round(straight_km, 1),
            "road_km": leg.distance_km,
            "drive_hours": leg.drive_hours,
            "estimated": leg.estimated,
        })
    out.sort(key=lambda r: r["drive_hours"])
    return out[:limit]
