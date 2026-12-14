"""How often a room swells far past its target, and what a rule against it
would cost (``homemaker-py-s36o``, DESIGN.md §39.294).

§39.257's harbor-house winner fills its north strip with a 125.6 m^2 plant
room (target 25) on the ground and a 125.6 m^2 store (target 18) above it.
Under A0 an oversized room already earns no value for its area (its size
factor is ~0, so ``quality * rate * area`` is ~0) and still pays for it, and
it carries ONE size fail however far over it is. This census asks, of every
committed design:

* which rooms are over target, by how much, and of which ``usage:``;
* what each candidate rule would add, as exact arithmetic on A0's
  ``value/cost * 0.5**n`` (a rule here only adds fails, so the score moves by
  ``0.5**extra``; no monkeypatch);
* whether the rule changes which design is best for each programme.

Rules priced (``ratio`` = area / target, target as ``quality_size`` reads it,
k x target for a shared leaf, summed for a fused one):

* ``over2``: one more fail for a room at ``ratio >= 2``;
* ``per-target``: one more fail per whole target beyond the first, for a room
  at ``ratio >= 2`` (``floor(ratio) - 1``);
* the same two restricted to ``usage: utility``, to see whether service rooms
  are the whole story.

Usage::

    HOMEMAKER_ORTHOGONAL_DIVISION=1 python experiments/diag_s36o_oversize.py \\
        [--jobs 6] [--json out.json] [--self-test]

Old non-orthogonal corpora (``coldstart-055d710``, ``coldstart-99c85ec``) are
skipped: they were made with the switch off.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PROGS = {"harbor": "harbor-house", "maple": "maple-court",
         "health": "health-centre", "programme-house": "programme-house"}
SKIP = ("coldstart-055d710", "coldstart-99c85ec")
SIZE_FAIL = re.compile(r"^(\d+)/([lr]*) size$")


def programme_of(p: Path) -> str | None:
    s = str(p.relative_to(REPO))
    if "/e4r" in s and not re.search(r"harbor|maple|health", s):
        return "programme-house"
    hits = re.findall(r"harbor|maple|health|programme-house2|programme-house", s)
    if not hits or hits[-1] == "programme-house2":
        return None
    return PROGS[hits[-1]]


def designs() -> list[tuple[Path, str]]:
    seen, out = set(), []
    for base in ("examples", "experiments/results"):
        for p in sorted((REPO / base).rglob("*.dom")):
            if any(k in p.name for k in SKIP):
                continue
            prog = programme_of(p)
            if prog is None:
                continue
            h = hashlib.sha1(p.read_bytes()).hexdigest()
            if (h, prog) in seen:
                continue
            seen.add((h, prog))
            out.append((p, prog))
    return out


_FIT: dict = {}


def fitness(prog: str):
    from homemaker_layout.fitness import Fitness, load_config
    if prog not in _FIT:
        _FIT[prog] = Fitness(*load_config(REPO / "examples" / prog))
    return _FIT[prog]


def size_target(fit, leaf) -> float | None:
    """The area ``quality_size`` centres its gaussian on, or None for a cell
    with no size requirement. Mirrors ``Fitness.quality_size``."""
    from homemaker_layout import fitness as F, graph
    t0 = F._generic_class(leaf)
    if t0 in ("o", "s", "c"):
        return None
    target = fit.get_space_params(leaf.type, "size")[0]
    if not target or target <= 0:
        return None
    k = graph.leaf_share(leaf, fit._max_share) if fit._leaf_sharing else 1
    co = None if k > 1 else fit._leaf_co_type(leaf)
    if k > 1:
        return target * k
    if co:
        return target + fit.get_space_params(co, "size")[0]
    return target


def cells(root) -> dict:
    """(level, id) -> leaf for every storey of the building."""
    from homemaker_layout import dom
    return {(lv, lf.id): lf for lv, node in enumerate(dom.levels(root))
            for lf in node.leaves()}


def one(args) -> dict:
    p, prog = args
    from homemaker_layout import dom, geometry
    os.environ.setdefault("HOMEMAKER_ORTHOGONAL_DIVISION", "1")
    geometry.ORTHOGONAL_DIVISION = True
    fit = fitness(prog)
    try:
        root = dom.load(str(p), native=True)
    except Exception as e:  # noqa: BLE001 -- a census reports, never stops
        return {"path": str(p.relative_to(REPO)), "prog": prog, "error": repr(e)}
    work = copy.deepcopy(root)
    geometry.clear_cache()
    try:
        score, fails = fit.score_with_fails(work)
    except Exception as e:  # noqa: BLE001
        return {"path": str(p.relative_to(REPO)), "prog": prog, "error": repr(e)}
    leaves = cells(work)
    rooms = []
    for f in fails:
        m = SIZE_FAIL.match(f)
        if not m:
            continue
        lf = leaves.get((int(m[1]), m[2]))
        if lf is None:
            rooms.append({"fail": f, "lost": True})
            continue
        tgt = size_target(fit, lf)
        if tgt is None:
            continue
        area = geometry.area(lf)
        req = (fit._programme or {}).get(lf.type)
        rooms.append({"fail": f, "type": lf.type, "area": round(area, 2),
                      "target": round(tgt, 2), "ratio": round(area / tgt, 3),
                      "usage": getattr(req, "usage", None)})
    return {"path": str(p.relative_to(REPO)), "prog": prog, "score": score,
            "n_fails": len(fails), "rooms": rooms}


RULES = {
    "over2": lambda r: 1 if r["ratio"] >= 2 else 0,
    "per-target": lambda r: max(0, math.floor(r["ratio"]) - 1) if r["ratio"] >= 2 else 0,
    "over2-utility": lambda r: 1 if r["ratio"] >= 2 and r["usage"] == "utility" else 0,
    "per-target-utility": lambda r: (max(0, math.floor(r["ratio"]) - 1)
                                     if r["ratio"] >= 2 and r["usage"] == "utility" else 0),
}


def extra(rec, rule) -> int:
    return sum(RULES[rule](r) for r in rec["rooms"] if not r.get("lost"))


def report(recs: list[dict]) -> None:
    ok = [r for r in recs if "error" not in r]
    print(f"designs {len(recs)}, scored {len(ok)}, errors {len(recs) - len(ok)}")
    for prog in PROGS.values():
        rs = [r for r in ok if r["prog"] == prog]
        if not rs:
            continue
        over = [x for r in rs for x in r["rooms"] if not x.get("lost") and x["ratio"] > 1]
        under = [x for r in rs for x in r["rooms"] if not x.get("lost") and x["ratio"] < 1]
        print(f"\n== {prog}: {len(rs)} designs; size fails {len(over)} over, "
              f"{len(under)} under")
        for lo in (1.5, 2, 3, 5):
            d = sum(1 for r in rs if any(not x.get("lost") and x["ratio"] >= lo
                                         for x in r["rooms"]))
            print(f"  designs with a room >= {lo}x target: {d}")
        u = Counter(x["usage"] for x in over if x["ratio"] >= 2)
        c = Counter(x["type"] for x in over if x["ratio"] >= 2)
        print(f"  rooms >= 2x by usage: {dict(u.most_common())}")
        print(f"  rooms >= 2x by code: {dict(c.most_common(8))}")
        if over:
            worst = sorted(over, key=lambda x: -x["ratio"])[:3]
            print("  largest: " + "; ".join(
                f"{x['type']} {x['area']}/{x['target']} ({x['ratio']}x)" for x in worst))
        best = max(rs, key=lambda r: (-r["n_fails"], r["score"]))
        print(f"  best today (fewest fails, then score): {best['path']} "
              f"{best['n_fails']} fails {best['score']:.3g}")
        for rule in RULES:
            gains = [extra(r, rule) for r in rs]
            hit = sum(1 for g in gains if g)
            nb = max(rs, key=lambda r: (-(r["n_fails"] + extra(r, rule)),
                                        r["score"] * 0.5 ** extra(r, rule)))
            moved = "same" if nb is best else (
                f"-> {nb['path']} {nb['n_fails'] + extra(nb, rule)} fails")
            print(f"  {rule:20s} designs gaining a fail {hit:4d}, fails added "
                  f"{sum(gains):4d}, max on one {max(gains)}; best: {moved}"
                  f"; best's own +{extra(best, rule)}")


def self_test() -> int:
    """The detector must fire on the case that prompted the bead (§39.257's
    harbor winner: me1 and st2, both ~5-7x) and read an UNDER-size fail as
    under. A census that cannot see me1 reports zero for nothing."""
    p = REPO / "experiments/results/halving-harbor-rooms/winner.dom"
    rec = one((p, "harbor-house"))
    assert "error" not in rec, rec
    got = {x["type"]: x["ratio"] for x in rec["rooms"] if not x.get("lost")}
    print("harbor winner size fails:", got)
    bad = 0
    for code in ("me1", "st2"):
        if not (code in got and got[code] >= 4):
            print(f"FAIL: {code} not seen as >= 4x target")
            bad += 1
    if extra(rec, "over2") < 2:
        print("FAIL: over2 does not fire on the winner")
        bad += 1
    under = {"ratio": 0.4, "usage": "utility"}
    if any(RULES[k](under) for k in RULES):
        print("FAIL: a rule fires on an under-size room")
        bad += 1
    print("self-test", "FAILED" if bad else "passed")
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--json")
    ap.add_argument("--from-json", help="report a saved census")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    os.environ["HOMEMAKER_ORTHOGONAL_DIVISION"] = "1"
    if a.self_test:
        return self_test()
    if a.from_json:
        recs = json.loads(Path(a.from_json).read_text())
    else:
        todo = designs()
        print(f"{len(todo)} designs", file=sys.stderr)
        with Pool(a.jobs) as pool:
            recs = list(pool.imap(one, todo, chunksize=4))
        if a.json:
            Path(a.json).write_text(json.dumps(recs, indent=0))
    report(recs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
