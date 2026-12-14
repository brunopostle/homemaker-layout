#!/usr/bin/env python
"""homemaker-py-prfb: price a move that retires a stranded `C` stub and re-homes its rooms' doors.

DESIGN.md §39.289: every harbor-house design failing `level 0 not connected` in the
`--adjacency-as-scored` A/B splits its ground-floor circulation into one main piece and
one `C` stub of 5-21 m2. Retyping the stub away clears the hard fail and costs 4-21
fails, because the stub is what gives its neighbours `access` and `c`. Health-centre's
stubs are the same family (§39.286, §39.288). The candidate is a COMPOUND move: retire
the stub and, in the same step, reconnect each room it served to the main circulation.

This is the operator census (§39.73-§39.75) for that move, before any code goes into
`operators.py`. For every storey in pieces, each non-stair piece other than the largest
is a stub, and four arms are compared, each child re-tuned as the search re-tunes one
(`driver._evaluate`, 80 evaluations, parent ratios carried, the default search's
evaluator: leaf sharing and in-search collapse on, adjacency as scored):

    control   the parent itself, re-tuned on the same budget
    bridge    today's joining move: `mutate_bridge_circulation` with the default
              search's knobs (cut strips, `O` costs 6), which JOINS the stub instead
    retire    every stub cell retyped to one neighbouring room code (each tried)
    rehome    retire, then every room that gained an `access` fail is joined to the
              main piece by the bridge's own path and strip cut: the room is treated
              as circulation while the path is planned, then given its type back

A child counts if it clears the piece AND has no more fails than the control.

    HOMEMAKER_ORTHOGONAL_DIVISION=1 python experiments/diag_prfb_stub.py \\
        --programme harbor-house experiments/results/asscored-ab/*harbor-house*.dom

``--self-test`` is the negative control: on a CONNECTED design it retypes a corridor cell
to `O` until a stub is split off, and requires `stubs()` to find it and a `retire` of it
to clear the piece. It exercises the stub finder and the retire arm, not `rehome`.

Result (DESIGN.md §39.290): no arm, on either programme, produced a child that joined a
piece and was no worse than the re-tuned parent: 0 of 65 on harbor-house, 0 of 246 on
health-centre.
"""
from __future__ import annotations

import argparse
import collections
import copy
import itertools
import multiprocessing as mp
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

import networkx as nx  # noqa: E402
import numpy as np  # noqa: E402

from homemaker_layout import dom, driver, geometry, graph, innerloop, operators, programme  # noqa: E402

SEARCH = dict(leaf_sharing=True, collapse_insearch=True)
OUTSIDE_COST = 6.0          # the default search's --bridge-outside-cost (§39.277)


def pieces(fails) -> int:
    return sum(1 for f in fails if f.startswith("level ") and f.endswith(" not connected"))


def hard(fails) -> int:
    from homemaker_layout import fitness
    return sum(1 for f in fails if any(m in f for m in fitness._HARD_FAIL_MARKERS))


def family(line: str) -> str:
    global _decompose
    if _decompose is None:
        import importlib.util as u
        spec = u.spec_from_file_location("dc", REPO / "experiments" / "decompose_coldstart.py")
        _decompose = u.module_from_spec(spec)
        spec.loader.exec_module(_decompose)
    return _decompose.family(line)


_decompose = None


def as_is(root, prog):
    geometry.clear_cache()
    return driver._score_as_is(copy.deepcopy(root), str(prog), **SEARCH)


def tuned(root, prog, ratios, budget):
    root = copy.deepcopy(root)
    dom.link(root)
    geometry.clear_cache()
    x0 = innerloop.warm_x0(root, {**innerloop.ratio_map(root), **ratios})
    geometry.clear_cache()
    ind, _ = driver._evaluate(root, str(prog), x0, budget, {}, "prfb", **SEARCH)
    return ind


def circ_pieces(lvl):
    """The storey's circulation pieces, largest first, by the scorer's leaf graph."""
    geometry.clear_cache()
    G = geometry.leaf_graph(lvl, graph.DOOR_WIDTH)
    circ = [n for n in G.nodes() if dom.is_circulation(n)]
    comps = [sorted(c, key=lambda n: n.id) for c in nx.connected_components(G.subgraph(circ))]
    comps.sort(key=lambda c: (-sum(geometry.area(n) for n in c), c[0].id))
    return G, comps


def stubs(root):
    """``(level, [cell ids])`` for every circulation piece but the largest on a storey
    in pieces, and not holding a stair (a stair piece is joined by the shaft)."""
    out = []
    for li, lvl in enumerate(dom.levels(root)):
        _, comps = circ_pieces(lvl)
        for c in comps[1:]:
            if not any(n.type == dom.GENERIC_STAIR for n in c):
                out.append((li, [n.id for n in c]))
    return out


def neighbour_codes(root, li, ids, reqs):
    lvl = dom.levels(root)[li]
    G, _ = circ_pieces(lvl)
    codes = set()
    for cid in ids:
        for nb in G.neighbors(lvl.by_id(cid)):
            if nb.type in reqs:
                codes.add(nb.type)
    return sorted(codes)


def retire(root, li, ids, code):
    t = copy.deepcopy(root)
    lvl = dom.levels(t)[li]
    for cid in ids:
        lvl.by_id(cid).type = code
    return operators._finalise(t)


def join_room(root, li, room_id, reqs, rng):
    """``root`` with the room ``room_id`` joined to the storey's main circulation piece
    by the bridge's cheapest path (cut strips if the scorer's graph confirms they join,
    else whole cells retyped), or None if there is no path or nothing to do."""
    t = copy.deepcopy(root)
    dom.link(t)
    lvl = dom.levels(t)[li]
    room = lvl.by_id(room_id)
    kept, room.type = room.type, "C"
    G, comps = circ_pieces(lvl)
    mine = next(c for c in comps if room in c)
    if len(comps) < 2:
        return None
    main = next(c for c in comps if c is not mine)

    def cost(n):
        if dom.is_circulation(n):
            return 0
        if not n.type:
            return 1
        if n.type in dom.GENERIC_OUTSIDE:
            return OUTSIDE_COST
        return 5 if n.type in reqs else 1
    W = G.copy()
    for u, v, d in W.edges(data=True):
        d["w"] = (cost(u) + cost(v)) / 2.0
    W.add_edges_from(("SRC", n, {"w": 0.0}) for n in mine)
    W.add_edges_from(("DST", n, {"w": 0.0}) for n in main)
    try:
        _, path = nx.single_source_dijkstra(W, "SRC", "DST", weight="w")
    except nx.NetworkXNoPath:
        return None
    between = [n for n in path[1:-1] if n not in mine and n not in main]
    if not between:
        return None
    ids = [n.id for n in between]
    cut = operators._bridge_by_cutting(t, li, ids, rng)
    if cut is None:
        for n in between:
            n.type = "C"
        cut = t
    cut = operators._finalise(cut)
    dom.levels(cut)[li].by_id(room_id).type = kept
    return operators._finalise(cut)


def access_rooms(fails, li):
    """Ids of rooms on storey ``li`` failing `access`."""
    return {f.split()[0].split("/", 1)[1] for f in fails
            if f.startswith(f"{li}/") and f.endswith(" access")}


def one(args):
    path, prog, budget = args
    operators.BRIDGE_OUTSIDE_COST = OUTSIDE_COST
    operators.BRIDGE_CUT = True
    t0 = time.process_time()
    reqs = programme.load_programme_dir(str(prog))
    types = sorted(reqs) + ["C", "O"]
    root = dom.load(str(path))
    dom.link(root)
    parent = as_is(root, prog)
    out = {"path": str(path), "pieces": pieces(parent.fails), "arms": []}
    if not out["pieces"]:
        return out
    ratios = innerloop.ratio_map(root)
    control = tuned(root, prog, ratios, budget)
    out.update(parent_fails=parent.n_fails, control_fails=control.n_fails,
               control_pieces=pieces(control.fails), control_hard=hard(control.fails),
               control_fam=collections.Counter(map(family, control.fails)),
               stubs=[(li, ids, round(sum(geometry.area(dom.levels(root)[li].by_id(i))
                                          for i in ids), 1)) for li, ids in stubs(root)])

    def record(arm, child, desc):
        raw = as_is(child, prog)
        t = tuned(child, prog, ratios, budget)
        out["arms"].append({"arm": arm, "desc": desc, "raw_fails": raw.n_fails,
                            "raw_pieces": pieces(raw.fails), "fails": t.n_fails,
                            "pieces": pieces(t.fails), "hard": hard(t.fails),
                            "fitness": t.fitness,
                            "fam": collections.Counter(map(family, t.fails))})

    for draw in range(3):
        child, desc = operators.mutate_bridge_circulation(
            copy.deepcopy(root), np.random.default_rng(draw), types, reqs=reqs)
        if "noop" not in desc:
            record("bridge", child, desc)
    for li, ids in stubs(root):
        for code in neighbour_codes(root, li, ids, reqs):
            gone = retire(root, li, ids, code)
            record("retire", gone, f"{li}/{','.join(ids)} -> {code}")
            before = access_rooms(parent.fails, li)
            after = access_rooms(as_is(gone, prog).fails, li)
            orphans = sorted(after - before)
            child, joined = gone, []
            for rid in orphans:
                j = join_room(child, li, rid, reqs, np.random.default_rng(0))
                if j is not None:
                    child, joined = j, joined + [rid]
            if joined:
                record("rehome", child, f"{li}/{','.join(ids)} -> {code}; joined {','.join(joined)}"
                       f" of {len(orphans)} orphaned")
    out["cpu"] = time.process_time() - t0
    return out


def good(r, a) -> bool:
    return a["pieces"] < r["control_pieces"] and a["fails"] <= r["control_fails"]


def report(results):
    split = [r for r in results if r["pieces"]]
    print(f"{len(results)} designs, {len(split)} with a storey in pieces\n")
    for arm in ("bridge", "retire", "rehome"):
        rows = [(r, a) for r in split for a in r["arms"] if a["arm"] == arm]
        if not rows:
            print(f"  {arm:7s} never fired")
            continue
        d = [a["fails"] - r["control_fails"] for r, a in rows]
        cleared = sum(a["pieces"] < r["control_pieces"] for r, a in rows)
        best = []
        for r in split:
            mine = [a for a in r["arms"] if a["arm"] == arm]
            if mine:
                best.append(min(a["fails"] for a in mine) - r["control_fails"])
        print(f"  {arm:7s} n={len(rows):3d}  cleared a piece {cleared:3d}  fails vs re-tuned "
              f"parent: median {statistics.median(d):+}, mean {statistics.mean(d):+.2f}; "
              f"joined AND no worse {sum(good(r, a) for r, a in rows):3d}; "
              f"best per design median {statistics.median(best):+}")
    print("\n  per design: parent / control fails (pieces); each arm's best child: fails (pieces)")
    for r in sorted(split, key=lambda r: r["path"]):
        name = Path(r["path"]).stem.removeprefix("asscored-ab-")
        cells = []
        for arm in ("bridge", "retire", "rehome"):
            mine = [a for a in r["arms"] if a["arm"] == arm]
            if mine:
                b = min(mine, key=lambda a: (a["pieces"], a["fails"]))
                cells.append(f"{arm} {b['fails']} ({b['pieces']})")
            else:
                cells.append(f"{arm} -")
        stub = "; ".join(f"{li}/{','.join(ids)} {a} m2" for li, ids, a in r["stubs"])
        print(f"  {name:32s} {r['parent_fails']:3d} / {r['control_fails']:3d} "
              f"({r['control_pieces']})   " + "   ".join(cells) + f"   [{stub}]")
    rows = [(r, a) for r in split for a in r["arms"] if a["arm"] == "rehome"]
    if rows:
        delta = collections.Counter()
        for r, a in rows:
            delta.update(a["fam"])
            delta.subtract(r["control_fam"])
        print("\n  rehome: fail families, child minus re-tuned parent, mean per child:")
        for k, v in sorted(delta.items(), key=lambda kv: -abs(kv[1])):
            if v:
                print(f"    {k:32s} {v / len(rows):+.2f}")
    print(f"\n  cpu {sum(r.get('cpu', 0) for r in results):.0f} s")


def self_test(prog, doms) -> int:
    """On a connected design, cut one corridor cell off as a stub (retype the cell
    linking it to `O`) and require the census to see the stub and an arm to join it."""
    reqs = programme.load_programme_dir(str(prog))
    for path in doms:
        root = dom.load(str(path))
        dom.link(root)
        if pieces(as_is(root, prog).fails):
            continue
        lvl = dom.levels(root)[0]
        for leaf in sorted((n for n in lvl.leaves() if n.type == "C"), key=lambda n: n.id):
            saved, leaf.type = leaf.type, "O"
            hurt = as_is(root, prog)
            if pieces(hurt.fails) and stubs(root):
                li, ids = stubs(root)[0]
                for code in neighbour_codes(root, li, ids, reqs):
                    gone = retire(root, li, ids, code)
                    if not pieces(as_is(gone, prog).fails):
                        print(f"self-test on {Path(path).name}: {leaf.id} -> O leaves stub "
                              f"{li}/{','.join(ids)}; retiring it to {code} clears the piece: PASS")
                        return 0
                print(f"self-test on {Path(path).name}: stub {ids} seen but no retire clears it: FAIL")
                return 1
            leaf.type = saved
    print("self-test: no design to split; nothing tested: FAIL")
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("doms", nargs="+")
    ap.add_argument("--programme", required=True)
    ap.add_argument("--budget", type=int, default=80)
    ap.add_argument("--slots", type=int, default=4)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if not geometry.ORTHOGONAL_DIVISION:
        sys.exit("set HOMEMAKER_ORTHOGONAL_DIVISION=1")
    prog = REPO / "examples" / a.programme
    if a.self_test:
        return self_test(prog, a.doms)
    with mp.Pool(a.slots) as pool:
        results = pool.map(one, [(p, prog, a.budget) for p in a.doms], chunksize=1)
    print(f"{a.programme}: budget {a.budget}, bridge cut on, outside cost {OUTSIDE_COST:g}, "
          f"adjacency as scored {operators.ADJACENCY_AS_SCORED}")
    report(results)
    return 0


if __name__ == "__main__":
    sys.exit(main())
