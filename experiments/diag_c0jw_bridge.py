#!/usr/bin/env python
"""homemaker-py-c0jw: what does ``bridge_circulation`` do to a design whose storeys are in pieces?

DESIGN.md §39.266: the connection guards keep what a design has, but nothing in the
search joins storeys that start in pieces. ``operators.mutate_bridge_circulation``
(homemaker-py-8sh, default off since §22's null) is the move that would: on a storey
in pieces it retypes every cell on the cheapest path between two pieces to ``C``.
§22 measured it on cold runs, under an older objective, with no guard. Before a race
on maple-court's edge field, this asks the operator-census question (§39.73-§39.75):
applied to each design, and each child re-tuned as the search would, how often does
it remove a piece, what does it cost elsewhere, and would ``--guard-connection=pieces``
keep it?

Each design is compared with ITSELF re-tuned on the same budget (the control), so
the re-tune's own gain is not credited to the move. Children are re-tuned with the
search's evaluator (``driver._evaluate``, in-search collapse on, no leaf sharing).

    HOMEMAKER_PIVOT3=1 HOMEMAKER_ORTHOGONAL_DIVISION=1 \\
        python experiments/diag_c0jw_bridge.py ~/halving-maple-guard-pieces/s0/*/out.dom

``--self-test`` checks the census can see a join: it splits a connected design's
corridor and requires the operator, on that, to report a cleared piece.
"""
from __future__ import annotations

import argparse
import copy
import multiprocessing as mp
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

import collections  # noqa: E402

import numpy as np  # noqa: E402

from homemaker_layout import dom, driver, geometry, operators, programme  # noqa: E402

PROG = REPO / "examples" / "maple-court"


def pieces(fails) -> int:
    return sum(1 for f in fails if f.startswith("level ") and f.endswith(" not connected"))


def missing(fails) -> int:
    return sum(1 for f in fails if f.startswith("missing required space:")
               and not f.endswith("(critical)"))


def family(line: str) -> str:
    """A fail line's family, as decompose_coldstart.py names them."""
    import importlib.util as u
    global _decompose
    if _decompose is None:
        spec = u.spec_from_file_location("dc", REPO / "experiments" / "decompose_coldstart.py")
        _decompose = u.module_from_spec(spec)
        spec.loader.exec_module(_decompose)
    return _decompose.family(line)


_decompose = None


def tuned(root, budget):
    geometry.clear_cache()
    ind, _ = driver._evaluate(root, str(PROG), x0=None, budget=budget, inner_kw={},
                              lineage="census")
    return ind


def one(args):
    path, draws, budget, outside_cost = args
    operators.BRIDGE_OUTSIDE_COST = outside_cost
    reqs = programme.load_programme_dir(str(PROG))
    types = sorted(reqs) + ["C", "O"]
    root = dom.load(str(path))
    dom.link(root)
    geometry.clear_cache()
    parent = driver._score_as_is(copy.deepcopy(root), str(PROG))
    if not pieces(parent.fails):
        return {"path": str(path), "pieces": 0,
                "cover": geometry.covered_fraction.__module__ + "." + geometry.covered_fraction.__name__}
    control = tuned(copy.deepcopy(root), budget)
    rows = []
    for seed in range(draws):
        geometry.clear_cache()
        child, desc = operators.mutate_bridge_circulation(
            copy.deepcopy(root), np.random.default_rng(seed), types, reqs=reqs)
        if "noop" in desc:
            rows.append({"noop": True})
            continue
        geometry.clear_cache()
        raw = driver._score_as_is(copy.deepcopy(child), str(PROG))
        t = tuned(child, budget)
        rows.append({
            "noop": False, "desc": desc,
            "cells": desc.split(": ", 1)[1].split(" -> ")[0].removesuffix(" cut").count(",") + 1,
            "cut": desc.endswith(" cut"),
            "raw_pieces": pieces(raw.fails), "pieces": pieces(t.fails),
            "fails": t.n_fails, "missing": missing(t.fails),
            "guard_pieces": driver.guard_declines(t.fails, parent.fails, "pieces"),
            "fam": collections.Counter(map(family, t.fails)),
        })
    return {"path": str(path), "pieces": pieces(parent.fails),
            "cover": geometry.covered_fraction.__module__ + "." + geometry.covered_fraction.__name__,
            "parent_fails": parent.n_fails, "parent_missing": missing(parent.fails),
            "control_fails": control.n_fails,
            "control_fam": collections.Counter(map(family, control.fails)), "control_pieces": pieces(control.fails),
            "rows": rows}


def report(results, draws):
    split = [r for r in results if r["pieces"]]
    print(f"{len(results)} designs, {len(split)} with a storey in pieces; "
          f"{draws} draw(s) each\n")
    fired = [(r, c) for r in split for c in r["rows"] if not c["noop"]]
    noop = sum(1 for r in split for c in r["rows"] if c["noop"])
    print(f"  fired {len(fired)}, noop {noop}")
    if not fired:
        return
    print(f"  cut a strip: {sum(c['cut'] for _, c in fired)}, retyped whole cells: "
          f"{sum(not c['cut'] for _, c in fired)}")
    print(f"  cells per bridge: median {statistics.median(c['cells'] for _, c in fired)}, "
          f"max {max(c['cells'] for _, c in fired)}")
    joined_raw = sum(c["raw_pieces"] < r["pieces"] for r, c in fired)
    joined = sum(c["pieces"] < r["control_pieces"] for r, c in fired)
    more = sum(c["pieces"] > r["control_pieces"] for r, c in fired)
    print(f"  fewer pieces than the parent, raw:            {joined_raw}/{len(fired)}")
    print(f"  fewer pieces than the re-tuned parent, tuned: {joined}/{len(fired)}  "
          f"(more: {more})")
    d = [c["fails"] - r["control_fails"] for r, c in fired]
    dm = [c["missing"] - r["parent_missing"] for r, c in fired]
    print(f"  total fails vs the re-tuned parent: median {statistics.median(d):+}, "
          f"mean {statistics.mean(d):+.2f}, better in {sum(x < 0 for x in d)}, "
          f"worse in {sum(x > 0 for x in d)}")
    print(f"  missing rooms vs the parent: mean {statistics.mean(dm):+.2f}, "
          f"a room lost in {sum(x > 0 for x in dm)}")
    print(f"  declined by --guard-connection=pieces: {sum(c['guard_pieces'] for _, c in fired)}")
    delta = collections.Counter()
    for r, c in fired:
        delta.update(c["fam"])
        delta.subtract(r["control_fam"])
    for label, want in (("cut", True), ("retyped", False)):
        sub = [(r, c) for r, c in fired if c["cut"] == want]
        if sub:
            dd = [c["fails"] - r["control_fails"] for r, c in sub]
            cr = [c["fam"]["crinkliness"] - r["control_fam"]["crinkliness"] for r, c in sub]
            print(f"  {label:8s} n={len(sub):3d}: fails vs re-tuned parent median "
                  f"{statistics.median(dd):+}, mean {statistics.mean(dd):+.2f}, "
                  f"better in {sum(x < 0 for x in dd)}; crinkliness mean {statistics.mean(cr):+.2f}")
    print("  fail families, child minus re-tuned parent, mean per bridge:")
    for k, v in sorted(delta.items(), key=lambda kv: -abs(kv[1])):
        if v:
            print(f"    {k:32s} {v / len(fired):+.2f}")
    good = sum(c["pieces"] < r["control_pieces"] and c["fails"] <= r["control_fails"]
               for r, c in fired)
    print(f"  joined a piece AND no worse in total: {good}/{len(fired)}")
    print("\n  per design (pieces parent -> control; each draw: pieces, fails vs control, cells)")
    for r in sorted(split, key=lambda r: r["path"]):
        name = Path(r["path"]).parent.name
        cells = " ".join("noop" if c["noop"] else
                         f"{c['pieces']}p/{c['fails'] - r['control_fails']:+}/{c['cells']}c"
                         for c in r["rows"])
        print(f"  {name:10s} {r['pieces']} -> {r['control_pieces']}   {cells}")


def _apply_cover(rule: str) -> None:
    """Score under ``rule`` (``diag_vcop_partial_cover.RULES``) in this process."""
    sys.path.insert(0, str(REPO / "experiments"))
    import diag_vcop_partial_cover
    diag_vcop_partial_cover.patch(rule)


def self_test() -> int:
    """The census must be able to see a join: give it a design whose storey was
    split by retyping one corridor cell, and require a bridge that clears it."""
    reqs = programme.load_programme_dir(str(PROG))
    types = sorted(reqs) + ["C", "O"]
    for path in sorted(Path.home().glob("halving-maple-guard-pieces/s0/*/out.dom")):
        root = dom.load(str(path))
        dom.link(root)
        geometry.clear_cache()
        base = driver._score_as_is(copy.deepcopy(root), str(PROG))
        for lvl in dom.levels(root):
            for leaf in [n for n in lvl.leaves() if n.type == "C"]:
                saved = leaf.type
                leaf.type = "O"
                geometry.clear_cache()
                hurt = driver._score_as_is(copy.deepcopy(root), str(PROG))
                if pieces(hurt.fails) > pieces(base.fails):
                    child, desc = operators.mutate_bridge_circulation(
                        copy.deepcopy(root), np.random.default_rng(0), types, reqs=reqs)
                    geometry.clear_cache()
                    fixed = driver._score_as_is(child, str(PROG))
                    ok = pieces(fixed.fails) < pieces(hurt.fails)
                    print(f"self-test on {path.parent.name}: split {leaf.id} "
                          f"({pieces(base.fails)} -> {pieces(hurt.fails)} pieces), "
                          f"bridge {desc!r} -> {pieces(fixed.fails)}: "
                          f"{'PASS' if ok else 'FAIL'}")
                    return 0 if ok else 1
                leaf.type = saved
    print("self-test: no corridor cell whose loss splits a storey; nothing tested")
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("doms", nargs="*")
    ap.add_argument("--draws", type=int, default=3)
    ap.add_argument("--budget", type=int, default=80, help="re-tune evals (the child budget)")
    ap.add_argument("--slots", type=int, default=8)
    ap.add_argument("--outside-cost", type=float, default=operators.BRIDGE_OUTSIDE_COST,
                    help="the bridge's cost to cross an O cell (operators.BRIDGE_OUTSIDE_COST)")
    ap.add_argument("--cover", default="majority",
                    help="cover rule, from diag_vcop_partial_cover.py (majority = today's "
                         "objective, any = Urb's rule before §39.272)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.cover != "majority":
        _apply_cover(a.cover)
    if not geometry.ORTHOGONAL_DIVISION:
        sys.exit("set HOMEMAKER_ORTHOGONAL_DIVISION=1")
    if a.self_test:
        return self_test()
    # Each worker patches itself: Python 3.14 starts workers by forkserver, so a
    # patch made here before the pool would not reach them.
    with mp.Pool(a.slots, initializer=_apply_cover, initargs=(a.cover,)) as pool:
        results = pool.map(one, [(p, a.draws, a.budget, a.outside_cost) for p in a.doms], chunksize=1)
    print(f"bridge outside cost {a.outside_cost:g}, cut {operators.BRIDGE_CUT}, cover {a.cover}")
    # §39.269: a patch made in the parent once failed to reach the workers and
    # three rules reported identical numbers. Say which rule each worker scored.
    seen = sorted({r.get("cover", "?") for r in results})
    print(f"  covered_fraction in the workers: {', '.join(seen)}")
    if (a.cover == "majority") != (seen == ["homemaker_layout.geometry.covered_fraction"]):
        sys.exit(f"!!! --cover {a.cover} did not reach the workers ({seen})")
    report(results, a.draws)
    return 0


if __name__ == "__main__":
    sys.exit(main())
