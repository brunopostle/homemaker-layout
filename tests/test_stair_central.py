"""Owner's ruling of 2026-12-19 (DESIGN.md §39.298-§39.299,
`homemaker-py-5fje.29`): "in real buildings we like to have stairs at the
centre where they are equally accessible from every room". A shaft fails
`stair not central`, once, when moving it to the best column that is
circulation on every storey it serves would cut the building's total
room-to-nearest-stair walk by more than `stair_central_max` (1.3).

The design is §39.297's harbor-house race winner, copied under tests/data so a
new corpus cannot move it: its stair `ll` reads 1.31 against the column `lrl`.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from homemaker_layout import dom, geometry, graph
from homemaker_layout.fitness import Fitness, load_config

REPO = Path(__file__).resolve().parent.parent
DESIGN = Path(__file__).resolve().parent / "data/stair-central/harbor-seed-16.dom"


@pytest.fixture(autouse=True)
def _orth(monkeypatch):
    monkeypatch.setattr(geometry, "ORTHOGONAL_DIVISION", True)
    geometry.clear_cache()
    yield
    geometry.clear_cache()


def _fit(**conf):
    fit = Fitness(*load_config(REPO / "examples" / "harbor-house"))
    fit._conf.update(conf)
    return fit


def _root(move=False):
    root = dom.load(str(DESIGN))
    dom.link(root)
    if move:       # the shaft to the column the measure calls best
        for lv in dom.levels(root):
            a, b = lv.by_id("ll"), lv.by_id("lrl")
            a.type, b.type = b.type, a.type
    geometry.clear_cache()
    return root


def _central(fails):
    return [f for f in fails if "stair not central" in f]


def test_a_stair_far_from_its_best_column_fails_once():
    _, fails = _fit().score_with_fails(_root())
    assert _central(fails) == ["0/ll stair not central"]


def test_the_stair_moved_to_that_column_does_not():
    """The control: the same building with the shaft relabelled into the
    column the rule points at. The fail follows the stair, not the plan."""
    _, fails = _fit().score_with_fails(_root(move=True))
    assert _central(fails) == []


def test_off_and_threshold():
    assert _central(_fit(stair_central_max=False).score_with_fails(_root())[1]) == []
    assert _central(_fit(stair_central_max=1.4).score_with_fails(_root())[1]) == []


def test_the_fail_costs_one_halving():
    s_on, f_on = _fit().score_with_fails(_root())
    s_off, f_off = _fit(stair_central_max=False).score_with_fails(_root())
    assert len(f_on) == len(f_off) + 1
    assert s_on == pytest.approx(s_off * 0.5, rel=1e-12)


def test_a_building_without_a_shaft_has_nothing_to_move():
    root = _root()
    for lv in dom.levels(root):
        for leaf in lv.leaves():
            if leaf.type == "E":
                leaf.type = "C"
    geometry.clear_cache()
    _, fails = _fit().score_with_fails(root)
    assert _central(fails) == []
    assert any("too few stairs" in f for f in fails)
