"""The owner's ruling, held on every programme (DESIGN.md §39.85):

    An omitted room should be closer to a working building than a building
    with no circulation.

`experiments/diag_ruling_omit_vs_circulation.py` builds both buildings for an
artefact -- the CHEAPEST single-room omission, and every circulation cell
absorbed by its neighbouring room -- and requires the first to score higher.
One artefact per programme, smallest to largest, so an objective change that
breaks the ordering for any programme size fails here. The self-test inflates
the missing-room cascade and must make the tool report a violation: without
it, a pass would mean nothing (CLAUDE.md, the negative-control rule).

`STAIR_ONLY` is a design whose whole circulation is a stair (`E`, §39.125).
The tool once absorbed only `C`, so on such a design "no circulation" was the
design unchanged and the ruling read as violated on most of the corpus
(homemaker-py-yqhn); `07b2058` s0 has corridors and could not see it.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from homemaker_layout import geometry

TOOL = Path(__file__).resolve().parent.parent / "experiments" / "diag_ruling_omit_vs_circulation.py"
CORPUS = "coldstart-07b2058+orth-500000-s0.dom"
STAIR_ONLY = "coldstart-a0a4a0b9+orth-500000-s1.dom"   # programme-house: three E, no C
pytestmark = pytest.mark.skipif(not TOOL.is_file(), reason="tool absent")


def _tool():
    spec = importlib.util.spec_from_file_location("diag_ruling", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _orth(monkeypatch):
    monkeypatch.setattr(geometry, "ORTHOGONAL_DIVISION", True)


@pytest.mark.parametrize("prog", ["programme-house", "health-centre",
                                  "harbor-house", "maple-court"])
def test_omitting_a_room_beats_losing_circulation(prog, capsys):
    assert _tool().main(["--programme", prog, "--corpus", CORPUS]) == 0, \
        capsys.readouterr().out


def test_stair_only_circulation_is_removed_too(capsys):
    tool = _tool()
    from homemaker_layout import dom
    from homemaker_layout.fitness import Fitness, load_config
    from homemaker_layout import programme
    prog = TOOL.parent.parent / "examples" / "programme-house"
    root = dom.load(str(prog / STAIR_ONLY))
    dom.link(root)
    kinds = {l.type for lv in dom.levels(root) for l in lv.leaves()}
    assert "E" in kinds and "C" not in kinds, "fixture is no longer stair-only"
    conf, cost = load_config(str(prog))
    dw = Fitness(conf, cost).conf("door_width") or 1.2
    reqs = programme.load_programme_dir(str(prog))
    rooms = {c for c in reqs if not dom.is_generic(c)}
    nc, left = tool.no_circulation(root, dw, rooms)
    assert left == 0
    assert not any(l.type in dom.GENERIC_INDOOR_CIRCULATION
                   for lv in dom.levels(nc) for l in lv.leaves())
    assert tool.main(["--programme", "programme-house",
                      "--corpus", STAIR_ONLY]) == 0, capsys.readouterr().out


def test_the_check_can_fail(monkeypatch, capsys):
    from homemaker_layout import graph
    monkeypatch.setattr(graph, "check_space_counts", graph.check_space_counts)
    assert _tool().main(["--programme", "programme-house", "--corpus", CORPUS,
                         "--self-test"]) == 0, capsys.readouterr().out
    assert "control fired" in capsys.readouterr().out
