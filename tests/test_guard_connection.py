"""The connection guard (`homemaker-py-2g7.13.1.10`, DESIGN.md §39.167).

In the maple spine race the winner sold all three storeys' connection in one
stage, because three `level N not connected` fails cost less than whatever a
connected circulation cost the rooms around it. With the guard on, a bred
child that leaves a storey `not connected` which its parent had connected is
declined: its evaluations are spent, and it is never ranked, bred from or best.

Since the owner's ruling of §39.179 (`homemaker-py-1d5p`) the default mode is
`connected`: only a parent with EVERY storey connected is guarded. `any` is the
guard as §39.173/§39.178 raced it.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from homemaker_layout import dom, driver, geometry

REPO = Path(__file__).resolve().parent.parent
PH = REPO / "examples" / "programme-house"

pytestmark = pytest.mark.skipif(not (PH / "init.dom").exists(), reason="examples absent")


def test_only_a_new_disconnection_counts():
    assert driver.disconnects(["level 1 not connected"], [])
    assert driver.disconnects(["level 0 not connected", "level 2 not connected"],
                              ["level 0 not connected"])
    # a storey already in pieces may stay so, and joining one is welcome
    assert not driver.disconnects(["level 1 not connected"], ["level 1 not connected"])
    assert not driver.disconnects([], ["level 1 not connected"])
    # the other connectivity fails are not a storey coming apart
    assert not driver.disconnects(["level 1 not connected to level 0",
                                   "3 inaccessible usable space"], [])
    assert not driver.disconnects(["0/lrl width"], [])


def test_connected_mode_guards_only_a_fully_connected_parent():
    child = ["level 1 not connected"]
    assert driver.guard_declines(child, [], "connected")
    assert driver.guard_declines(child, [], "any")
    assert not driver.guard_declines(child, [], "off")
    # a parent already in pieces on storey 0 breeds unguarded by default ...
    partly = ["level 0 not connected"]
    assert not driver.guard_declines(child + partly, partly, "connected")
    # ... where the guard as raced turned the child away
    assert driver.guard_declines(child + partly, partly, "any")
    # and no mode declines a child that disconnects nothing new
    for mode in driver.GUARD_MODES:
        assert not driver.guard_declines(partly, partly, mode)


def test_guard_modes_parse_and_default_to_pieces(monkeypatch):
    assert driver.guard_mode("1") == driver.guard_mode("on") == "connected"
    assert driver.guard_mode("0") == "off"
    assert driver.guard_mode("ANY") == "any"
    with pytest.raises(ValueError):
        driver.guard_mode("sometimes")
    from homemaker_layout import evolve
    monkeypatch.delenv("HOMEMAKER_GUARD_CONNECTION", raising=False)
    # owner's ruling on DESIGN.md §39.276: the guard with the best final design
    assert evolve._parse_args(["init.dom"]).guard_connection == "pieces"
    assert evolve._parse_args(["init.dom", "--guard-connection"]).guard_connection == "connected"
    assert evolve._parse_args(["init.dom", "--guard-connection=any"]).guard_connection == "any"
    assert evolve._parse_args(["init.dom", "--no-guard-connection"]).guard_connection == "off"


def _search_where_every_child_disconnects(monkeypatch, guard: str):
    """A tiny search whose every BRED child is made to fail a storey its
    parent did not. Seeds (lineage `construct/...`) are left as scored."""
    monkeypatch.setattr(driver, "GUARD_DOUBLE_LOADED", False)   # its own guard, not this one
    real = driver._evaluate

    def evaluate(*a, **k):
        ind, used = real(*a, **k)
        if not ind.lineage.startswith(("construct/", "pruned/")):
            ind = dataclasses.replace(ind, fails=ind.fails + ("level 9 not connected",))
        return ind, used

    monkeypatch.setattr(driver, "_evaluate", evaluate)
    monkeypatch.setattr(driver, "GUARD_CONNECTION", guard)
    monkeypatch.setattr(geometry, "ORTHOGONAL_DIVISION", True)
    try:
        return driver.search(dom.load(str(PH / "init.dom")), str(PH),
                             budget=900, child_budget=20, seed=2)
    finally:
        geometry.clear_cache()


def test_the_guard_declines_every_disconnecting_child(monkeypatch):
    r = _search_where_every_child_disconnects(monkeypatch, guard="any")
    assert r.n_declined > 0
    assert all(p.lineage.startswith("construct/") for p in r.population)
    assert r.best.lineage.startswith("construct/")


def test_without_the_guard_those_children_are_admitted(monkeypatch):
    """The negative control: the same search, guard off, keeps bred children,
    so the test above is not passing because no child was ever admissible."""
    r = _search_where_every_child_disconnects(monkeypatch, guard="off")
    assert r.n_declined == 0
    assert any(not p.lineage.startswith("construct/") for p in r.population)


def _seed_search_where_the_retune_disconnects(monkeypatch, guard: str):
    """A search from a finished design whose seed RE-TUNE (lineage `seed`) is
    made to fail a storey the seed as written did not (homemaker-py-dbo3)."""
    real = driver._evaluate

    def evaluate(*a, **k):
        ind, used = real(*a, **k)
        if ind.lineage == "seed":
            ind = dataclasses.replace(ind, fails=ind.fails + ("level 9 not connected",))
        return ind, used

    monkeypatch.setattr(driver, "_evaluate", evaluate)
    monkeypatch.setattr(driver, "GUARD_CONNECTION", guard)
    monkeypatch.setattr(geometry, "ORTHOGONAL_DIVISION", True)
    try:
        return driver.search(dom.load(str(PH / "hand-3storey.dom")), str(PH),
                             budget=1, seed_budget=20, bootstrap=False,
                             leaf_sharing=False)
    finally:
        geometry.clear_cache()


def test_the_guard_keeps_the_seed_when_its_retune_disconnects(monkeypatch):
    r = _seed_search_where_the_retune_disconnects(monkeypatch, guard="any")
    assert "level 9 not connected" not in r.best.fails


def test_without_the_guard_the_seed_retune_is_admitted(monkeypatch):
    """Negative control for the test above."""
    r = _seed_search_where_the_retune_disconnects(monkeypatch, guard="off")
    assert "level 9 not connected" in r.best.fails


def test_score_as_is_is_the_canonical_score(monkeypatch):
    """The untuned seed is scored by the same evaluator a re-tune uses."""
    from homemaker_layout.fitness import Fitness
    from homemaker_layout.fitness_cmd import load_config

    monkeypatch.setattr(geometry, "ORTHOGONAL_DIVISION", True)
    try:
        root = dom.load(str(PH / "hand-3storey.dom"))
        ind = driver._score_as_is(root, str(PH), collapse_insearch=False)
        score, fails = Fitness(*load_config(PH)).score_with_fails(
            dom.load(str(PH / "hand-3storey.dom")))
        assert (ind.fitness, ind.fails) == (score, tuple(fails))
    finally:
        geometry.clear_cache()


def test_pieces_mode_counts_pieces_as_the_objective_does():
    """homemaker-py-h3ie (§39.264): since §39.215 a storey pays one fail per
    piece beyond the first; `any` sees only WHICH storeys, `pieces` how many."""
    one, two = ["level 1 not connected"], ["level 1 not connected"] * 2
    assert not driver.guard_declines(two, one, "any")     # the hole
    assert driver.guard_declines(two, one, "pieces")
    assert driver.guard_declines(one, [], "pieces")       # a new storey, as `any`
    assert not driver.guard_declines(one, two, "pieces")  # joining is welcome
    assert not driver.guard_declines(two, two, "pieces")
    assert driver.guard_mode("pieces") == "pieces"
    from homemaker_layout import evolve
    assert evolve._parse_args(["init.dom", "--guard-connection=pieces"]).guard_connection == "pieces"


def test_search_defaults_are_the_bridge_with_the_pieces_guard(monkeypatch):
    """Owner's ruling on DESIGN.md §39.276: use the combination that gave the
    best final design, the cut bridge at outside cost 6 under the pieces guard."""
    from homemaker_layout import evolve
    for v in ("HOMEMAKER_GUARD_CONNECTION", "HOMEMAKER_BRIDGE_CIRCULATION",
              "HOMEMAKER_BRIDGE_CUT", "HOMEMAKER_BRIDGE_OUTSIDE_COST"):
        monkeypatch.delenv(v, raising=False)
    a = evolve._parse_args(["init.dom"])
    assert a.guard_connection == "pieces"
    assert a.bridge_circulation is True
    assert a.bridge_cut is True
    assert a.bridge_outside_cost == 6.0
    b = evolve._parse_args(["init.dom", "--no-bridge-circulation", "--no-bridge-cut",
                            "--bridge-outside-cost", "0", "--guard-connection=connected"])
    assert (b.guard_connection, b.bridge_circulation, b.bridge_cut,
            b.bridge_outside_cost) == ("connected", False, False, 0.0)
