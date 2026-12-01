#!/usr/bin/env python
"""homemaker-py-vcop: price a partial-cover rule before proposing it (DESIGN.md §39.268).

``dom.is_covered`` (Urb's ``Is_Covered``) calls an outdoor cell covered when ANY
indoor leaf stands over any part of it. The owner accepts a rule under which a cell
is covered only where something stands over it. This re-scores designs with the
rule monkeypatched -- the counterfactual pattern of ``diag_m4d_stair_stack.py`` --
so its effect is measured, not argued, before the objective changes.

What "covered only where" means is three separate questions, one per kind of
reader of ``is_covered``, and each rule below answers all three:

  status    is the cell itself covered outside? (the ``covered outside above
            ground`` / ``unsupported covered outside`` / ``enclosed outside``
            fails, the void test, "uncovered outside is lit by definition",
            the width exemption). Indoor cells keep Urb's rule: there
            ``is_covered`` asks whether a storey stands above, for the stairs.
  daylight  how much of the wall a room shares with the cell lets light in
            (``Fitness.area_outside``, the whole of crinkliness);
  cost      what the cell's area costs (``Fitness.leaf_cost``).

Rules (``--rule``):

  any       today's objective, unpatched (the control: must reproduce exactly).
  majority  status by majority of area; daylight through the WHOLE shared wall
            when the cell is not covered by that status, none when it is (the
            owner's ruling, §39.270: a window onto an outside space is a window,
            and guessing what fraction of one it is waits for the daylight
            calculator); cost by area.
  wall      status by majority of area; daylight through the stretch of the
            shared wall that faces an OPEN part of the cell; cost by area.
  fraction  status by majority of area; daylight through the shared wall
            scaled by the cell's open fraction; cost by area.

A cell with nothing or only outdoor leaves above it, or only indoor ones, scores
exactly as today under every rule, so only partly covered cells can move.

    HOMEMAKER_ORTHOGONAL_DIVISION=1 python experiments/diag_vcop_partial_cover.py \\
        --rule wall examples/*/coldstart-*orth*.dom

``--self-test`` builds a partly covered cell (half of an upper storey over a
courtyard made indoor) and requires each rule to move what it says it moves.

Import ``patch(rule)`` to apply a rule inside another tool (the bridge census).
"""
from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from shapely.geometry import Polygon  # noqa: E402

from homemaker_layout import cells, dom, fitness, geometry, shapecurve, solver  # noqa: E402

RULES = ("any", "majority", "wall", "fraction")
TIE = 1e-6
_REAL_IS_COVERED = dom.is_covered
_REAL_AREA_OUTSIDE = fitness.Fitness.area_outside
_REAL_LEAF_COST = fitness.Fitness.leaf_cost


def _poly(n):
    return Polygon(geometry.polygon(n))


def cover(n) -> "tuple[float, list]":
    """``(covered fraction of n's area, the OPEN leaves above n)``. Exact 0 or 1
    without geometry when the leaves above are all one kind."""
    above = dom._above_leaves(n)
    indoor = [a for a in above if not dom.is_outside(a)]
    if not indoor:
        return 0.0, above
    if len(indoor) == len(above):
        return 1.0, []
    base = _poly(n)
    if not base.area:
        return 1.0, []
    under = sum(base.intersection(_poly(a)).area for a in indoor)
    return min(1.0, under / base.area), [a for a in above if dom.is_outside(a)]


def _is_covered(n) -> bool:
    if not dom.is_outside(n):
        return _REAL_IS_COVERED(n)
    # A tie stays covered, as today: ``mutate_divide`` cuts at 0.5, so exact
    # halves are common, and float area must not decide them either way.
    return cover(n)[0] >= 0.5 - TIE


def _leaf_cost(self, leaf):
    if not dom.is_outside(leaf):
        return _REAL_LEAF_COST(self, leaf)
    c, _ = cover(leaf)
    if c in (0.0, 1.0):
        return _REAL_LEAF_COST(self, leaf)
    supported = dom.is_supported(leaf)
    covered_rate = self.cost("outside_covered_supported" if supported else "outside_covered")
    if supported:
        open_rate = self.cost("outside_supported")
    elif dom.level_of(leaf) == 0:
        open_rate = self.cost("outside")
    else:
        open_rate = 0.0                       # a void: nothing built (v8n)
    return (c * covered_rate + (1 - c) * open_rate) * geometry.area(leaf)


def _make_area_outside(rule):
    def area_outside(self, leaf, G, groups):
        # today's sum, then add back the light partly covered neighbours let in
        length = _REAL_AREA_OUTSIDE(self, leaf, G, groups) / fitness._height(leaf)
        for nb in G.neighbors(leaf):
            if not dom.is_outside(nb):
                continue
            c, open_above = cover(nb)
            was = 0.0 if _REAL_IS_COVERED(nb) else 1.0     # what today credited
            if rule == "fraction":
                now = 1.0 - c
            else:                                          # wall
                if c == 0.0:
                    now = 1.0
                elif c == 1.0:
                    now = 0.0
                else:
                    width = G[leaf][nb]["width"]
                    lp = geometry.polygon(leaf)
                    lit = sum(cells.shared_wall(lp, geometry.polygon(a))[0] for a in open_above)
                    now = min(1.0, lit / width) if width else 0.0
            length += (now - was) * G[leaf][nb]["width"]
        return length * fitness._height(leaf)
    return area_outside


def patch(rule: str) -> None:
    if rule not in RULES:
        raise ValueError(rule)
    if rule == "any":
        unpatch()
        return
    for mod in (dom, solver, shapecurve):
        if hasattr(mod, "is_covered"):
            mod.is_covered = _is_covered
    if rule != "majority":      # majority: today's area_outside, which asks the patched is_covered
        fitness.Fitness.area_outside = _make_area_outside(rule)
    fitness.Fitness.leaf_cost = _leaf_cost
    geometry.clear_cache()


def unpatch() -> None:
    for mod in (dom, solver, shapecurve):
        if hasattr(mod, "is_covered"):
            mod.is_covered = _REAL_IS_COVERED
    fitness.Fitness.area_outside = _REAL_AREA_OUTSIDE
    fitness.Fitness.leaf_cost = _REAL_LEAF_COST
    geometry.clear_cache()


def partly_covered(root) -> list:
    out = []
    for lv in dom.levels(root):
        for leaf in lv.leaves():
            if dom.is_outside(leaf):
                c, _ = cover(leaf)
                if 0.0 < c < 1.0:
                    out.append((dom.level_of(leaf), leaf.id, c))
    return out


def score(path: Path, rule: str, conf: "Path | None" = None):
    """Score ``path`` under ``rule``, reading the programme from ``conf`` (default:
    the file's own directory, as ``homemaker-fitness`` does)."""
    from homemaker_layout.fitness_cmd import load_config
    patch(rule)
    try:
        fit = fitness.Fitness(*load_config(conf or path.parent))
        root = dom.load(str(path))
        s, fails = fit.score_with_fails(root)
        return s, sorted(fails)
    finally:
        unpatch()


def self_test() -> int:
    """A courtyard with half of the storey above built over it: each rule must move
    exactly what it claims, and `any` must reproduce the committed score."""
    import collections
    ok = True
    for path in sorted((REPO / "experiments" / "results").glob("halving-maple-*/final-*.dom")):
        root = dom.load(str(path))
        dom.link(root)
        geometry.clear_cache()
        for lv in dom.levels(root)[:-1]:
            for B in lv.leaves():
                above = dom._above_node(B)
                if not dom.is_outside(B) or above is None or above.divided \
                        or not dom.is_outside(above) or B.id == "":
                    continue
                # divide the open cell above B in two, as mutate_divide does,
                # and roof one half
                above.division = [0.5, 0.5]
                above.left = dom.Node(type="C")
                above.right = dom.Node(type="O")
                above.type = None
                dom.link(root)
                tmp = path.parent / f".vcop-selftest-{path.stem}.dom"
                tmp.write_text(dom.dumps(root))
                try:
                    res = {r: score(tmp, r, REPO / "examples" / "maple-court") for r in RULES}
                finally:
                    tmp.unlink()
                lid = f"{dom.level_of(B)}/{B.id}"
                cov_any = any(f.endswith(f"{lid} covered outside above ground") for f in res["any"][1])
                cov_wall = any(f.endswith(f"{lid} covered outside above ground") for f in res["wall"][1])
                print(f"self-test on {path.name} cell {lid}: half roofed over")
                for r in RULES:
                    print(f"  {r:9s} score {res[r][0]:.6g}  fails {len(res[r][1])}")
                if dom.level_of(B):
                    print(f"  'covered outside above ground' under any: {cov_any}, under wall: {cov_wall}")
                    ok &= cov_any and not cov_wall
                ok &= all(res[r][0] > res["any"][0] for r in RULES[1:])
                print("PASS" if ok else "FAIL")
                return 0 if ok else 1
    print("self-test: no open cell over an open cell found")
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("doms", nargs="*")
    ap.add_argument("--rule", choices=RULES[1:], default="majority")
    ap.add_argument("--programme", help="examples/<name> to score against (default: each file's directory)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    conf = REPO / "examples" / a.programme if a.programme else None
    if a.self_test:
        return self_test()
    moved = 0
    for p in map(Path, a.doms):
        root = dom.load(str(p))
        dom.link(root)
        geometry.clear_cache()
        part = partly_covered(root)
        if not part:
            continue
        s0, f0 = score(p, "any", conf)
        s1, f1 = score(p, a.rule, conf)
        moved += s1 != s0
        gone = sorted(set(f0) - set(f1))
        new = sorted(set(f1) - set(f0))
        print(f"{p}: {len(part)} partly covered "
              f"({', '.join(f'{l}/{i or chr(34)*2} {c:.2f}' for l, i, c in part)})")
        print(f"    score {s0:.4g} -> {s1:.4g} (x{s1 / s0 if s0 else float('nan'):.3g}), "
              f"fails {len(f0)} -> {len(f1)}")
        for f in gone:
            print(f"    - {f}")
        for f in new:
            print(f"    + {f}")
    print(f"{moved} of {len(a.doms)} designs moved under --rule {a.rule}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
