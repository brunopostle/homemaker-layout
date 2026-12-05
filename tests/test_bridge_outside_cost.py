"""`bridge_circulation`'s price for crossing an outside cell (homemaker-py-c0jw,
DESIGN.md §39.267).

On maple-court a bridge routed free through `O` cells -- 149 of 158 bridged cells
-- and so roofed a courtyard: `dom.is_covered` counts an outdoor cell covered if
anything indoor stands over any part of it, so its neighbours lost their daylight
and the bridge cost a median +8 fails. `operators.BRIDGE_OUTSIDE_COST` prices that
crossing; 0 is the original and stays the default.
"""

from __future__ import annotations

import copy
from pathlib import Path

import numpy as np
import pytest

from homemaker_layout import dom, geometry, operators, programme

REPO = Path(__file__).resolve().parent.parent
MAPLE = REPO / "examples" / "maple-court"
DESIGN = REPO / "experiments" / "results" / "halving-maple-clean" / "clean-12.dom"

pytestmark = pytest.mark.skipif(not DESIGN.exists(), reason="artefact absent")


def _bridged_types(monkeypatch, cost):
    monkeypatch.setattr(geometry, "ORTHOGONAL_DIVISION", True)
    monkeypatch.setattr(operators, "BRIDGE_OUTSIDE_COST", cost)
    monkeypatch.setattr(operators, "BRIDGE_CUT", False)
    reqs = programme.load_programme_dir(str(MAPLE))
    root = dom.load(str(DESIGN))
    dom.link(root)
    try:
        geometry.clear_cache()
        _child, desc = operators.mutate_bridge_circulation(
            copy.deepcopy(root), np.random.default_rng(0), sorted(reqs) + ["C", "O"],
            reqs=reqs)
    finally:
        geometry.clear_cache()
    li = int(desc.split("lvl")[1].split(":")[0])
    ids = desc.split(": ", 1)[1].split(" -> ")[0].split(",")
    return [dom.levels(root)[li].by_id(i).type for i in ids]


def test_free_outside_routes_through_the_courtyard(monkeypatch):
    """The original price, and the negative control for the test below."""
    assert _bridged_types(monkeypatch, 0) == ["O", "O"]


def test_priced_outside_routes_round_it(monkeypatch):
    assert _bridged_types(monkeypatch, 6).count("O") < 2


def test_default_is_the_ruled_bridge(monkeypatch):
    # owner's ruling on DESIGN.md §39.276: the cut bridge at cost 6 is the default
    monkeypatch.delenv("HOMEMAKER_BRIDGE_OUTSIDE_COST", raising=False)
    monkeypatch.delenv("HOMEMAKER_BRIDGE_CUT", raising=False)
    from homemaker_layout import evolve
    assert evolve._parse_args(["init.dom"]).bridge_outside_cost == 6
    assert evolve._parse_args(["init.dom"]).bridge_cut is True
