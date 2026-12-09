"""A public room is general circulation (owner's ruling, 2026-12-09, DESIGN.md §39.285).

    "Yes a waiting room in a health centre is general circulation"
                                                        -- owner, 2026-12-09

Every ``public`` room (the waiting room ``wa1`` and the entrance lobby ``lb1``)
counts as circulation where the scorer joins a building up: the pieces of a
storey's circulation, the access a room gets from a neighbour, and
``adjacency: c``. It stays a room everywhere else, and §39.280 stands: no store
or plant room is reached through it.

Each test has its control: the same design scored with the public rooms'
usage set back to ``none``, which must bring the fails back.
"""

import copy
from pathlib import Path

import pytest

from homemaker_layout import dom, geometry, graph
from homemaker_layout.fitness import Fitness, load_config

REPO = Path(__file__).resolve().parent.parent
BRIEF = REPO / "examples/health-centre"
# a0a4a0b9 s1: reception `lrrrl` opens off the waiting room only, and the
# waiting room joins two pieces of corridor
JOINED = BRIEF / "coldstart-a0a4a0b9+orth-500000-s1.dom"
# 0d79403 s1: a corridor piece with two WCs reached only THROUGH the minor
# surgery room, which also opens off the waiting room
THROUGH = BRIEF / "coldstart-0d79403+orth-500000-s1.dom"

pytestmark = pytest.mark.skipif(not (JOINED.is_file() and THROUGH.is_file()),
                                reason="artefacts not available")


@pytest.fixture(autouse=True)
def orthogonal(monkeypatch):
    monkeypatch.setattr(geometry, "ORTHOGONAL_DIVISION", True)
    geometry.clear_cache()
    yield
    geometry.clear_cache()


def _fails(path, public_is_circulation=True):
    fit = Fitness(*load_config(BRIEF))
    if not public_is_circulation:
        for req in fit._programme.values():
            if req.usage == "public":
                req.usage = "none"
    root = dom.load(str(path))
    dom.link(root)
    geometry.clear_cache()
    return fit.score_with_fails(copy.deepcopy(root))[1]


RECEPTION = ("0/lrrrl (rc1) not adjacent to c", "0/lrrrl access")


def test_a_room_off_the_waiting_room_is_on_circulation():
    fails = _fails(JOINED)
    assert not any(f in fails for f in RECEPTION), fails


def test_control_not_while_the_waiting_room_is_a_plain_room():
    fails = _fails(JOINED, public_is_circulation=False)
    assert all(f in fails for f in RECEPTION), fails


def test_the_waiting_room_joins_the_corridors():
    assert "level 0 not connected" not in _fails(JOINED)


def test_control_the_corridors_are_two_pieces_without_it():
    assert "level 0 not connected" in _fails(JOINED, public_is_circulation=False)


def test_a_consulting_room_is_no_longer_a_way_through():
    """The surgery room keeps one circulation door, as every terminal room
    does, now that the waiting room is circulation: the WCs' corridor beyond
    it is cut off."""
    assert "0 inaccessible usable space" in _fails(THROUGH)


def test_control_it_was_one_while_the_waiting_room_was_a_room():
    assert "0 inaccessible usable space" not in _fails(THROUGH, public_is_circulation=False)


def test_a_store_is_still_not_reached_through_a_public_room():
    """§39.280 stands: circulation to the rest of the building, but not a way
    in to a utility room or a workshop."""
    usages = {"wa1": "public", "st1": "utility"}
    waiting = dom.Node(type="wa1")
    assert graph.circulates(waiting, usages)
    assert not graph.serves_utility(waiting, usages)
    assert not graph.circulates(dom.Node(type="wa1"), {"wa1": "none"})
