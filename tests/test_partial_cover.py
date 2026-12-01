"""Partial cover (owner's rulings, DESIGN.md §39.268-§39.270).

An outdoor cell is covered only where something stands over it, and counts as
covered outside when at least half its area is under indoor leaves (a tie stays
covered). A window onto an outside space is a window: daylight follows that one
predicate, unguessed. Cost is by area. Indoor cells keep Urb's rule -- is there a
storey above? -- which the stair rules read.

Each rule is pinned with Urb's old rule ("any indoor leaf above covers the whole
cell") as its negative control.
"""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from homemaker_layout import dom, geometry
from homemaker_layout.fitness import Fitness
from homemaker_layout.fitness_cmd import load_config

REPO = Path(__file__).resolve().parent.parent
MAPLE = REPO / "examples" / "maple-court"
HOUSE = REPO / "examples" / "programme-house"


def urb_is_covered(n) -> bool:
    return any(not dom.is_outside(lf) for lf in dom._above_leaves(n))


@pytest.fixture
def orth(monkeypatch):
    monkeypatch.setattr(geometry, "ORTHOGONAL_DIVISION", True)
    geometry.clear_cache()
    yield
    geometry.clear_cache()


def _load(path):
    root = dom.load(str(path))
    dom.link(root)
    geometry.clear_cache()
    return root


def test_a_cell_under_half_covered_is_an_outside_space(orth):
    """maple-court's cell 1/lrlr has a corridor and a room over 49.9% of it."""
    root = _load(MAPLE / "coldstart-1a24b6a+orth-500000-s0.dom")
    cell = dom.levels(root)[1].by_id("lrlr")
    assert dom.is_outside(cell)
    assert geometry.covered_fraction(cell) == pytest.approx(0.499, abs=1e-3)
    assert urb_is_covered(cell)                 # the control: Urb called it covered
    assert not dom.is_covered(cell)


def test_that_cell_stops_failing_and_lights_its_neighbours(orth):
    fit = Fitness(*load_config(MAPLE))
    _, fails = fit.score_with_fails(dom.load(str(MAPLE / "coldstart-1a24b6a+orth-500000-s0.dom")))
    assert "1/lrlr covered outside above ground" not in fails
    assert "1/lrrr crinkliness" not in fails     # the room beside it keeps its window


def _half_roofed(fraction: float, want=None):
    """programme-house with the open cell over an outdoor cell split at
    `fraction`, the low side roofed with a corridor; the first such cell whose
    covered fraction satisfies `want`, if given."""
    for path in sorted(HOUSE.glob("coldstart-*orth*.dom")) + sorted(MAPLE.glob("coldstart-*orth*.dom")):
        root = _load(path)
        for lvl in dom.levels(root)[:-1]:
            for cell in lvl.leaves():
                above = dom._above_node(cell)
                if (dom.is_outside(cell) and cell.id and above is not None
                        and not above.divided and dom.is_outside(above)):
                    saved = (above.division, above.left, above.right, above.type)
                    above.division = [fraction, fraction]
                    above.left = dom.Node(type="C")
                    above.right = dom.Node(type="O")
                    above.type = None
                    dom.link(root)
                    geometry.clear_cache()
                    if want is None or want(geometry.covered_fraction(cell)):
                        return root, cell
                    above.division, above.left, above.right, above.type = saved
                    dom.link(root)
                    geometry.clear_cache()
    pytest.skip("no open cell over an open cell (with that fraction) in the corpus")


def test_an_exact_half_stays_covered(orth):
    """A 0.5 cut halves a RECTANGULAR cell exactly, give or take float area."""
    _, cell = _half_roofed(0.5, want=lambda c: abs(c - 0.5) < 1e-9)
    assert dom.is_covered(cell)


@pytest.mark.parametrize("fraction", [0.3, 0.4])
def test_a_minority_roofed_cell_is_uncovered(orth, fraction):
    _, cell = _half_roofed(fraction)
    c = geometry.covered_fraction(cell)
    assert 0.0 < c < 0.5
    assert urb_is_covered(cell)                 # the control
    assert not dom.is_covered(cell)


def test_partly_covered_cost_is_by_area(orth):
    root, cell = _half_roofed(0.3)
    fit = Fitness(*load_config(HOUSE))
    c = geometry.covered_fraction(cell)
    a = geometry.area(cell)
    supported = dom.is_supported(cell)
    covered_rate = fit.cost("outside_covered_supported" if supported else "outside_covered")
    open_rate = fit.cost("outside_supported" if supported else "outside")
    assert fit.leaf_cost(cell) == pytest.approx((c * covered_rate + (1 - c) * open_rate) * a)
    assert c * covered_rate != pytest.approx(covered_rate)   # not Urb's whole-cell charge


def test_indoor_cells_keep_urbs_rule(orth):
    """For an indoor cell `is_covered` asks whether a storey stands above: any
    indoor leaf over it, however little."""
    root, cell = _half_roofed(0.3)
    saved = cell.type
    cell.type = "C"
    try:
        assert dom.is_covered(cell) and urb_is_covered(cell)
    finally:
        cell.type = saved


def test_whole_cells_are_unchanged(orth):
    """With only outdoor, or only indoor, leaves over it, a cell is what it was."""
    for path in sorted(HOUSE.glob("coldstart-*orth*.dom"))[:3]:
        root = _load(path)
        for lvl in dom.levels(root):
            for cell in lvl.leaves():
                c = geometry.covered_fraction(cell)
                if c in (0.0, 1.0) or not dom.is_outside(cell):
                    assert dom.is_covered(cell) == urb_is_covered(cell)
