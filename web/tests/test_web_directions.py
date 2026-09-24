"""Driver directions built from the service's road itinerary."""
from portal.views.dispatch import directions


def _trip(roads):
    return {"leg": {"origin_name": "Depot"}, "geometry": {"roads": roads}}


def test_same_road_joined_and_short_hops_folded():
    steps = directions(_trip([
        {"label": "N2", "distance_km": 10.0},
        {"label": "N2", "distance_km": 2.0},
        {"label": "unnamed road", "distance_km": 0.1},
        {"label": "N2", "distance_km": 5.0},
        {"label": "R102", "distance_km": 3.0},
    ]))
    assert [s["road"] for s in steps] == ["N2", "R102"]
    assert abs(steps[0]["km"] - 17.1) < 1e-9
    assert abs(steps[-1]["cum_km"] - 20.1) < 1e-9
    assert steps[0]["text"] == "Leave Depot on N2"
    assert steps[1]["text"] == "Continue onto R102"


def test_unnamed_road_is_never_given_a_name():
    steps = directions(_trip([{"label": None, "distance_km": 4.0},
                              {"label": "M1", "distance_km": 2.0}]))
    assert steps[0]["text"] == "Leave Depot on an unnamed road"


def test_straight_line_has_no_steps():
    assert directions({"leg": {}, "geometry": {"type": "straight"}}) == []
