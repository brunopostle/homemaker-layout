"""The search credits ``adjacency:`` as the scorer does (homemaker-py-28nc).

§39.285 made a public room circulation for ``adjacency: c``, and §39.138 /
§39.280 let a store or a plant room meet ``c`` through any room but a bedroom
or a public room. The scorer asks :func:`graph.adjacency_serves` for both. The
labellings the search runs read codes alone, so they optimised a relation the
scorer does not check, the defect §39.4 and §39.64 fixed for other rules.
``--adjacency-as-scored`` makes them ask the same thing:

* the collapse, through :meth:`Fitness._collapse_meets`, which must agree with
  :func:`graph.check_adjacency` on every cell of the health-centre corpus. The
  control is the switch off, which must disagree somewhere, or the parity test
  proves nothing;
* CP-SAT, through :func:`graph.code_matches_requirement` with ``usages``.
"""

import copy
from pathlib import Path

import pytest

from homemaker_layout import cpsat, dom, geometry, graph
from homemaker_layout.fitness import Fitness, load_config
from homemaker_layout.programme import SpaceReq

REPO = Path(__file__).resolve().parent.parent
BRIEF = REPO / "examples/health-centre"
# the two sweeps on the brief §39.280 rewrote, the only one with public rooms
CORPUS = [p for stamp in ("a0a4a0b9", "05efa03a")
          for p in sorted(BRIEF.glob(f"coldstart-{stamp}+orth-500000-s*.dom"))]


@pytest.fixture(autouse=True)
def orthogonal(monkeypatch):
    monkeypatch.setattr(geometry, "ORTHOGONAL_DIVISION", True)
    geometry.clear_cache()
    yield
    geometry.clear_cache()


USAGES = {"wa1": "public", "gp1": "bedroom", "dp1": "utility", "kt1": "kitchen",
          "br1": "living"}


def test_codes_alone_unchanged():
    assert not graph.code_matches_requirement("wa1", "c")
    assert graph.code_matches_requirement("C", "c")
    assert not graph.code_matches_requirement("wa1", "c", None, "gp1")


def test_public_room_meets_c_for_a_room():
    assert graph.code_matches_requirement("wa1", "c", USAGES, "gp1")
    assert graph.code_matches_requirement("C", "c", USAGES, "gp1")
    assert not graph.code_matches_requirement("kt1", "c", USAGES, "gp1")


def test_service_room_is_reached_as_serves_utility_says():
    # not through a public room (§39.280), nor a bedroom; through a kitchen
    assert not graph.code_matches_requirement("wa1", "c", USAGES, "dp1")
    assert not graph.code_matches_requirement("gp1", "c", USAGES, "dp1")
    assert graph.code_matches_requirement("kt1", "c", USAGES, "dp1")
    assert graph.code_matches_requirement("O", "c", USAGES, "dp1")


def test_only_c_widens():
    assert not graph.code_matches_requirement("wa1", "o", USAGES, "gp1")
    assert graph.code_matches_requirement("wa1", "wa1", USAGES, "gp1")


def _cpsat_reqs():
    return {"gp1": SpaceReq(code="gp1", usage="bedroom", adjacency=["c"]),
            "dp1": SpaceReq(code="dp1", usage="utility", adjacency=["c"])}


def test_cpsat_puts_a_room_off_the_waiting_room():
    # slot A meets only the waiting room, slot B only a kitchenette: gp1 is
    # served by A alone, dp1 by B alone
    slots = ["A", "B"]
    ctx = {"A": {"wa1"}, "B": {"kt1"}}
    nbrs = {"A": set(), "B": set()}
    got = cpsat.solve_room_labels(slots, ["gp1", "dp1"], _cpsat_reqs(), nbrs, ctx,
                                  usages={**USAGES})
    pytest.importorskip("ortools")
    assert got == {"A": "gp1", "B": "dp1"}


def test_cpsat_control_codes_alone_sees_no_difference():
    # without usages neither slot satisfies anything, so the solver has no
    # reason to prefer the labelling above: the symmetry-broken order decides
    pytest.importorskip("ortools")
    slots = ["A", "B"]
    ctx = {"A": {"wa1"}, "B": {"kt1"}}
    nbrs = {"A": set(), "B": set()}
    reqs = _cpsat_reqs()
    for flip in (False, True):
        ordered = ["dp1", "gp1"] if flip else ["gp1", "dp1"]
        got = cpsat.solve_room_labels(slots, ordered, reqs, nbrs, ctx)
        assert set(got.values()) == {"gp1", "dp1"}
    with_usages = cpsat.solve_room_labels(slots, ["dp1", "gp1"], reqs, nbrs, ctx,
                                          usages={**USAGES})
    assert with_usages == {"A": "gp1", "B": "dp1"}


def _mismatches(as_scored: bool) -> "list[str]":
    """Cells where the collapse's ``meets`` and the scorer's
    ``check_adjacency`` disagree, over the corpus, for ``c`` and ``street``."""
    conf, cost = load_config(BRIEF, overrides=(
        {"collapse_adjacency_as_scored": True} if as_scored else None))
    fit = Fitness(conf, cost)
    prog = fit._programme
    out = []
    for path in CORPUS:
        root = dom.load(str(path), native=True)
        dom.link(root)
        geometry.clear_cache()
        root = copy.deepcopy(root)
        fit.preprocess_building(root)
        door = fit.conf("door_width") or 1.2
        G0 = graph.storey_graphs(root, door, fit.usages())[0]
        fails = set(graph.check_adjacency(
            root, prog, G0, [],
            street=lambda lf, G: fit.meets_street(lf, G, root)))
        meets = fit._collapse_meets(root, prog)
        for li, lvl in enumerate(dom.levels(root)):
            for lf in lvl.leaves():
                req = prog.get(lf.type)
                if req is None:
                    continue
                for ac in req.adjacency:
                    if ac.lower() not in ("c", "street"):
                        continue
                    scorer = f"{li}/{lf.id} ({lf.type}) not adjacent to {ac}" not in fails
                    if meets(lf, lf.type, ac, G0[li]) != scorer:
                        out.append(f"{path.name} {li}/{lf.id} {lf.type} {ac}")
    return out


@pytest.mark.skipif(len(CORPUS) < 3, reason="artefacts not available")
def test_collapse_credits_adjacency_as_the_scorer_does():
    assert _mismatches(as_scored=True) == []


@pytest.mark.skipif(len(CORPUS) < 3, reason="artefacts not available")
def test_control_codes_alone_disagrees_with_the_scorer():
    # the negative control: without it a parity of zero would mean nothing
    assert _mismatches(as_scored=False)
