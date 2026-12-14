"""Owner's ruling of 2026-12-14 (DESIGN.md §39.295), on §39.257's harbor-house
winner, whose plant room `me1` is 125.6 m^2 against a 25 m^2 target: a room at
twice its size target or more fails `oversized` as well as `size`. Every room,
whatever its usage; only where it already fails `size`. Each with its control.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from homemaker_layout import dom, fitness, geometry
from homemaker_layout.fitness import Fitness, load_config

REPO = Path(__file__).resolve().parent.parent
WINNER = REPO / "experiments/results/halving-harbor-rooms/winner.dom"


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


def _score(fit):
    if not WINNER.is_file():
        pytest.skip("no design")
    root = dom.load(str(WINNER))
    dom.link(root)
    geometry.clear_cache()
    return fit.score_with_fails(root)


def _oversized(fails):
    return sorted(f for f in fails if f.endswith(" oversized"))


def test_swollen_service_rooms_fail_oversized():
    s, fails = _score(_fit())
    over = _oversized(fails)
    assert len(over) == 2, over
    for f in over:                      # each one also fails size
        assert f.replace("oversized", "size") in fails


def test_control_rule_off():
    s_on, on = _score(_fit())
    s_off, off = _score(_fit(size_oversize_ratio=False))
    assert not _oversized(off)
    assert len(on) == len(off) + 2
    assert s_on == pytest.approx(s_off * 0.25, rel=1e-12)


def test_control_threshold_is_the_ratio():
    """At 8x neither room is far enough over (me1 5.0x, st2 7.0x); at 6x st2."""
    assert not _oversized(_score(_fit(size_oversize_ratio=8.0))[1])
    assert len(_oversized(_score(_fit(size_oversize_ratio=6.0))[1])) == 1


def test_only_where_size_fails(monkeypatch):
    """A tolerance wide enough to pass 2x is the programme's to declare."""
    fit = _fit()
    monkeypatch.setattr(Fitness, "quality_size", lambda self, leaf: 1.0)
    assert not _oversized(_score(fit)[1])


def test_oversized_is_a_soft_fail():
    assert fitness.classify_fail_tier("0/lr oversized") == "soft"
