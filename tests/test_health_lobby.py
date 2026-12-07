"""The entrance lobby and the public rooms (owner's rulings, 2026-12-07, DESIGN.md §39.280).

    "Presumably the health centre programme needs a new lobby cell that requires
    street, circulation and reception adjacency."            -- owner, 2026-11-17

Built as a programme ROOM (`lb1`) whose brief lists ``street``: met by a ground
cell with a wall on a public side of the plot, or opening onto a front garden.
A room that meets its ``street`` entry is a front door: it satisfies `no outside
public access` as a street-side corridor does, and the corridors beside it are
street exits for `dead end`.

And a new usage class, ``public`` (waiting room, lobby): ``none`` in everything
except that a plant room or a store is not reached through it.

The design is §39.251's health-centre winner, single storey, scored with today's
health-centre brief. Its street-side corridor cells are `rlrrrl` (the scorer's
lobby) and `lrr`.
"""

import copy
from pathlib import Path

import pytest

from homemaker_layout import dom, geometry, graph
from homemaker_layout.dom import Node
from homemaker_layout.fitness import Fitness, load_config

REPO = Path(__file__).resolve().parent.parent
DESIGN = REPO / "experiments/results/halving-health-rooms/winner.dom"
BRIEF = REPO / "examples/health-centre"

pytestmark = pytest.mark.skipif(not DESIGN.is_file(), reason="design not available")


@pytest.fixture
def orthogonal(monkeypatch):
    monkeypatch.setattr(geometry, "ORTHOGONAL_DIVISION", True)
    geometry.clear_cache()
    yield
    geometry.clear_cache()


def _fails(retypes):
    fit = Fitness(*load_config(BRIEF))
    root = dom.load(str(DESIGN))
    dom.link(root)
    ground = dom.levels(root)[0]
    for path, code in retypes.items():
        ground.by_id(path).type = code
    geometry.clear_cache()
    return fit.score_with_fails(copy.deepcopy(root))[1]


def test_a_lobby_on_the_street_meets_street(orthogonal):
    assert "0/rlrrrl (lb1) not adjacent to street" not in _fails({"rlrrrl": "lb1"})


def test_control_a_lobby_inside_does_not(orthogonal):
    assert "0/rlrl (lb1) not adjacent to street" in _fails({"rlrl": "lb1"})


def test_a_lobby_is_the_front_door(orthogonal):
    """With the other street corridor (`lrr`) made a plant room, the lobby
    room is the only way in -- and it is enough. The dead-end rule then
    measures from the corridor beside it: a building entered through a lobby
    room has street exits."""
    fails = _fails({"rlrrrl": "lb1", "lrr": "me1"})
    assert "no outside public access" not in fails
    assert "0/rrlrl dead end" in fails


def test_control_without_the_front_door_rule(orthogonal, monkeypatch):
    """The negative control: the same building, the rule off. No way in, and
    no exit for `dead end` to measure to (it reports nothing without one)."""
    monkeypatch.setattr(Fitness, "front_door", lambda self, *a, **k: False)
    fails = _fails({"rlrrrl": "lb1", "lrr": "me1"})
    assert "no outside public access" in fails
    assert not [f for f in fails if f.endswith("dead end")]


@pytest.mark.parametrize("usage, served", [
    ("public", False), ("bedroom", False), ("none", True), ("living", True),
])
def test_no_store_is_reached_through_a_public_room(usage, served):
    assert graph.serves_utility(Node(type="x"), {"x": usage}) is served


def test_street_is_met_by_geometry_not_by_a_code():
    assert not graph.code_matches_requirement("street", "street")
    assert not graph.code_matches_requirement("st2", "street")
    assert not graph.has_adjacency(Node(type="lb1"), "street", None)
    assert graph.has_adjacency(Node(type="lb1"), "Street", None, street=lambda n: True)
