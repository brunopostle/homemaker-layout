#!/usr/bin/env python
"""homemaker-py-8b2u.17 (re-scoped): route corridors at CONSTRUCTION, and size rooms with them in place.

DESIGN.md §39.292: a Lee/Steiner router joins the circulation of a finished design, but the
corridor comes out of rooms sized to target, and the hard fails it adds outweigh the joins.
This asks the same of a SEED, where the rooms have not been fought for yet and the slack cells
(`O`, the seeder's own `C`) can give area back. Three arms per seed, paired:

    today    `operators.constructive_topology` with the default search's seeding knobs
    route    today's seed, then the §39.292 router (repair mode: every `C`/`E` piece and every
             room failing `access` is a terminal), corridor carved out of whatever it crosses
    resize   route, then every cut's ratio re-solved bottom-up (cut directions kept) so each
             room gets back the area it had before carving, the new strips keep theirs and the
             generic cells (`O`, the seeder's `C`, `E`) absorb the difference; then route
             again to mend any join the resize broke

Each seed is scored as built, and after the bootstrap's own polish (`driver._evaluate`,
child_budget 80 evaluations, cold, the default search's evaluator), which is what a search
actually starts from.

    HOMEMAKER_ORTHOGONAL_DIVISION=1 python experiments/diag_8b2u17_seed.py \\
        --programme health-centre --seeds 16 --json experiments/results/route-8b2u17/seed-health-centre.json

``--arms hug`` runs only `today` and `hug` (the router with mid-room cells dearer).

Result (DESIGN.md §39.293): access and pieces cleared on every programme, but after the polish
every arm has more fails than `today` (median +2 to +45.5); `hug` moved no total.
"""
from __future__ import annotations

import argparse
import collections
import copy
import multiprocessing as mp
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "experiments"))

import numpy as np  # noqa: E402

import diag_8b2u17_route as R  # noqa: E402
from homemaker_layout import dom, dom_v2, driver, geometry, operators, programme  # noqa: E402

SEED_KW = dict(adjacency_aware=True, proportion_aware=True, circ_divisor=3,
               leaf_sharing=True, leaf_share_factor=3, depth_balanced=True,
               interior_outside=True, outside_divisor=3, construction_beam_width=1,
               multi_use=False, assign_solver="greedy", preserve_circulation=False)
GENERIC_FLOOR = 2.0
HUG_ARM = 4.0               # the `hug` arm's price on a cell a corridor could only split         # m2: a generic cell is never asked to shrink below this


def seed(prog, s):
    reqs = programme.load_programme_dir(str(prog))
    types = sorted(reqs) + ["C", "O"]
    init = dom.load(str(prog / "init.dom"))
    dom.link(init)
    min_storeys = programme.storey_minimum(str(prog))
    topo = operators.constructive_topology(init, reqs, np.random.default_rng(s), types,
                                           min_storeys=min_storeys, **SEED_KW)
    return reqs, topo


def polished(root, prog, budget):
    r = copy.deepcopy(root)
    dom.link(r)
    geometry.clear_cache()
    ind, _ = driver._evaluate(r, str(prog), None, budget, {}, "seed", **R.SEARCH)
    return ind


def areas(root):
    geometry.clear_cache()
    return [{n.id: (n.type, geometry.area(n)) for n in lvl.leaves()} for lvl in dom.levels(root)]


def resize(child, before, slack_ids=frozenset()):
    """Re-solve every ratio of ``child`` bottom-up from targets, cut directions kept.

    ``before``: per storey, leaf id -> (type, area) of the tree BEFORE carving. A carved room
    is a subtree under its old leaf id holding pieces of its type and new `C` strips; its pieces
    share its old area in proportion to their present areas, the strips keep theirs, and every
    other generic cell is scaled to absorb what is left of the storey."""
    geometry.clear_cache()
    for li, lvl in enumerate(dom.levels(child)):
        old = before[li]
        leaves = lvl.leaves()
        cur = {n: geometry.area(n) for n in leaves}
        target = {}
        groups = collections.defaultdict(list)          # old room id -> its pieces
        strips = []
        for n in leaves:
            if n.id in old:
                continue
            anc = next((n.id[:k] for k in range(len(n.id) - 1, -1, -1) if n.id[:k] in old), None)
            if anc is None:
                continue
            if n.type == "C" and old[anc][0] != "C":
                strips.append(n)
            else:
                groups[anc].append(n)
        for anc, pieces in groups.items():
            tot = sum(cur[p] for p in pieces) or 1.0
            for p in pieces:
                target[p] = old[anc][1] * cur[p] / tot
        for s in strips:
            target[s] = cur[s]
        for n in leaves:
            if n in target:
                continue
            t, a = old.get(n.id, (n.type, cur[n]))
            if dom.is_generic(n.type or "") or not n.type or (li, n.id) in slack_ids:
                continue                                  # generic: absorbs the slack below
            target[n] = a
        generic = [n for n in leaves if n not in target]
        slack = geometry.area(lvl) - sum(target.values())
        gtot = sum(cur[n] for n in generic) or 1.0
        for n in generic:
            target[n] = max(GENERIC_FLOOR, cur[n] * slack / gtot)

        def tot(n):
            if not n.divided:
                return max(target.get(n, GENERIC_FLOOR), 1e-6)
            return tot(n.left) + tot(n.right)

        def rec(n):
            if not n.divided:
                return
            left, right = tot(n.left), tot(n.right)
            # the cut's own LEFT child is the low side for turns 0/1 and the high side for
            # 2/3, and division counts from the low end for 0/1, from the high for 2/3:
            # either way division[0] is the left child's share of the rectangle
            f = min(max(left / (left + right), 0.04), 0.96)
            n.division = [f, f]
            rec(n.left)
            rec(n.right)
        rec(lvl)
    return R.finalise(child)


def one(args):
    prog, s, budget, arms = args
    t0 = time.process_time()
    reqs, topo = seed(prog, s)
    usages = {c: r.usage for c, r in reqs.items()}
    try:
        root = R.finalise(dom_v2.to_native(topo))
    except dom_v2.DomFormatError as e:
        return {"seed": s, "skipped": str(e)}
    out = {"seed": s, "arms": {}}

    def record(arm, tree, notes):
        raw = R.as_is(tree, prog)
        pol = polished(tree, prog, budget)
        out["arms"][arm] = {
            "notes": notes, "raw_fails": raw.n_fails, "raw_hard": R.hard(raw.fails),
            "raw_pieces": R.pieces(raw.fails), "raw_access": R.n_access(raw.fails),
            "raw_fitness": raw.fitness,
            "fails": pol.n_fails, "hard": R.hard(pol.fails), "pieces": R.pieces(pol.fails),
            "access": R.n_access(pol.fails), "fitness": pol.fitness, "circ": R.circ_area(tree),
            "fam": collections.Counter(map(R.family, pol.fails))}

    record("today", root, [])
    base = R.as_is(root, prog)
    before = areas(root)
    routed, notes = (R.router(root, prog, usages, "repair", base.fails) if arms == "all"
                     else (None, ["skipped"]))
    if arms != "all":
        pass
    elif routed is None:
        out["refused"] = notes
    else:
        record("route", routed, notes)
        sized = resize(copy.deepcopy(routed), before)
        again = R.as_is(sized, prog)
        mended, notes2 = R.router(sized, prog, usages, "repair", again.fails)
        record("resize", mended if mended is not None else sized,
               notes + ["resized"] + (notes2 if mended is not None else ["mend refused"] + notes2))
    # hug: §39.292's router with mid-room cells HUG_ARM times dearer, so a corridor runs along
    # walls and shaves a room rather than splitting it
    R.HUG = HUG_ARM
    try:
        hugged, notes_h = R.router(root, prog, usages, "repair", base.fails)
    finally:
        R.HUG = 1.0
    if hugged is not None:
        record("hug", hugged, notes_h)
    # erase: the seeder's own corridors go (retyped to their widest-walled room
    # neighbour, area left to the slack), and the router lays the only circulation
    if arms != "all":
        out["cpu"] = time.process_time() - t0
        return out
    gone, _ = R.erase(root, prog, usages)
    slack_ids = {(li, n.id) for li, (a, b) in enumerate(zip(areas(root), areas(gone)))
                 for n in dom.levels(gone)[li].leaves() if a.get(n.id, ("", 0))[0] == "C"
                 and n.type != "C"}
    before_e = areas(gone)
    routed_e, notes_e = R.router(gone, prog, usages, "repair", R.as_is(gone, prog).fails)
    if routed_e is None:
        out["refused_erase"] = notes_e
    else:
        sized = resize(copy.deepcopy(routed_e), before_e, slack_ids)
        mended, notes2 = R.router(sized, prog, usages, "repair", R.as_is(sized, prog).fails)
        record("erase", mended if mended is not None else sized,
               notes_e + ["resized"] + (notes2 if mended is not None else ["mend refused"] + notes2))
    out["cpu"] = time.process_time() - t0
    return out


def report(prog, results):
    skipped = [r for r in results if "skipped" in r]
    results = [r for r in results if "skipped" not in r]
    print(f"{prog.name}: {len(results)} seeds ({len(skipped)} not orthogonal), "
          f"{sum('refused' in r and r['refused'] != ['skipped'] for r in results)} refused by the router")
    for key, label in (("raw", "as built"), ("", "after the bootstrap polish")):
        pre = f"{key}_" if key else ""
        print(f"\n  {label}:")
        print(f"    {'arm':7s} {'fails':>7s} {'hard':>6s} {'pieces':>7s} {'access':>7s} "
              f"{'circ m2':>8s}   vs today: fewer fails / hard, scores higher")
        for arm in ("today", "route", "hug", "resize", "erase"):
            rows = [r for r in results if arm in r["arms"]]
            if not rows:
                continue
            a = [r["arms"][arm] for r in rows]
            t = [r["arms"]["today"] for r in rows]
            med = lambda k: statistics.median(x[pre + k] for x in a)  # noqa: E731
            cmp = ""
            if arm != "today":
                ff = sum(x[pre + "fails"] < y[pre + "fails"] for x, y in zip(a, t))
                fh = sum(x[pre + "hard"] < y[pre + "hard"] for x, y in zip(a, t))
                up = sum(x[pre + "fitness"] > y[pre + "fitness"] for x, y in zip(a, t))
                d = statistics.median(x[pre + "fails"] - y[pre + "fails"] for x, y in zip(a, t))
                dh = statistics.median(x[pre + "hard"] - y[pre + "hard"] for x, y in zip(a, t))
                cmp = f"   {ff}/{len(a)} fewer fails (median {d:+g}), {fh} fewer hard ({dh:+g}), {up} higher"
            print(f"    {arm:7s} {med('fails'):7g} {med('hard'):6g} {med('pieces'):7g} {med('access'):7g} "
                  f"{statistics.median(x['circ'] for x in a):8.1f}{cmp}")
    for arm in ("route", "hug", "resize", "erase"):
        add, rem = collections.Counter(), collections.Counter()
        for r in results:
            if arm in r["arms"]:
                f, t = collections.Counter(r["arms"][arm]["fam"]), collections.Counter(r["arms"]["today"]["fam"])
                add += f - t
                rem += t - f
        print(f"\n  {arm} vs today, polished: added {dict(add.most_common(8))}")
        print(f"  {' ' * len(arm)}               removed {dict(rem.most_common(8))}")
    print()
    for r in results:
        print(f"  seed {r['seed']}: " + " | ".join(
            f"{arm} {a['raw_fails']}/{a['raw_hard']}h -> {a['fails']}/{a['hard']}h {a['fitness']:.2g}"
            for arm, a in r["arms"].items()) + (f"  REFUSED {r['refused']}" if "refused" in r else ""))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--programme", required=True)
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--first", type=int, default=0)
    ap.add_argument("--budget", type=int, default=80)
    ap.add_argument("--slots", type=int, default=4)
    ap.add_argument("--json")
    ap.add_argument("--arms", default="all", help="'hug' runs only today and hug")
    a = ap.parse_args(argv)
    if not geometry.ORTHOGONAL_DIVISION:
        sys.exit("set HOMEMAKER_ORTHOGONAL_DIVISION=1")
    prog = REPO / "examples" / a.programme
    jobs = [(prog, s, a.budget, a.arms) for s in range(a.first, a.first + a.seeds)]
    if a.slots > 1:
        with mp.Pool(a.slots) as pool:
            results = pool.map(one, jobs, chunksize=1)
    else:
        results = [one(j) for j in jobs]
    report(prog, results)
    if a.json:
        import json
        Path(a.json).write_text(json.dumps(results, indent=1, default=dict))
    return 0


if __name__ == "__main__":
    sys.exit(main())
