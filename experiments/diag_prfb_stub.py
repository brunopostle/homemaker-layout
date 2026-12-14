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

``--arms recut,lns`` (DESIGN.md §39.291) adds the owner's re-scoped move: re-cut the
subtree round the stub as a corridor spine with the rooms in banks (``recut``), or regrow
it with the constructor (``lns``). 0 of 78 children joined a piece and were no worse.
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


WING_MAX_LEAVES = 14
RECUT_TUNE = 3              # re-cut children re-tuned per stub, best raw score first


def _lca(nodes):
    paths = [n.id for n in nodes]
    common = paths[0]
    for p in paths[1:]:
        k = 0
        while k < min(len(common), len(p)) and common[k] == p[k]:
            k += 1
        common = common[:k]
    return common


def wing(root, li, ids):
    """``(wing ids, orphan ids, why)`` for the stub ``ids`` on storey ``li``. The wings
    are the subtrees holding the stub and its orphans (rooms beside the stub that touch
    no other circulation) that border, or hold, a cell of another circulation piece:
    the smallest, and each ancestor of it, up to WING_MAX_LEAVES leaves. A wing holding
    a stair cell ends the climb; one the storey below divides is passed over (its cuts
    would be dead fields). ``why`` says what stopped the list being longer, or empty."""
    lvl = dom.levels(root)[li]
    G, comps = circ_pieces(lvl)
    stub = {lvl.by_id(i) for i in ids}
    others = {n for c in comps if not (set(c) & stub) for n in c}
    orphans = sorted((nb for s in stub for nb in G.neighbors(s)
                      if not dom.is_circulation(nb) and nb.type
                      and nb.type not in dom.GENERIC_OUTSIDE
                      and not any(dom.is_circulation(x) and x not in stub
                                  for x in G.neighbors(nb))),
                     key=lambda n: n.id)
    orphans = list(dict.fromkeys(orphans))
    w = lvl.by_id(_lca(list(stub) + orphans))
    found, why = [], "no other piece"
    while w is not None:
        leaves = set(w.leaves())
        if len(leaves) > WING_MAX_LEAVES:
            why = "too big"
            break
        if any(lf.type == dom.GENERIC_STAIR for lf in leaves):
            why = "holds a stair"
            break
        borders = leaves & others or any(nb in others for lf in leaves for nb in G.neighbors(lf))
        if borders:
            if w.below is not None and w.below.divided:
                why = "divided below"
            else:
                found.append(w.id)
        w = w.parent
    return found, [o.id for o in orphans], why


def above_divided(root, li, wid) -> bool:
    """Does the storey above divide the wing (so it inherits the re-cut's walls)?"""
    w = dom.levels(root)[li].by_id(wid)
    a = dom._above_node(w)
    return a is not None and a.divided


def _n_pieces(root, li):
    geometry.clear_cache()
    return len(circ_pieces(dom.levels(root)[li])[1])


def _axes(n):
    """Unit vectors along and across the strip-shaped leaf ``n``'s long side."""
    pts = [np.array(geometry.coordinate(n, k)[:2], dtype=float) for k in range(4)]
    e0, e1 = pts[1] - pts[0], pts[2] - pts[1]
    u = e0 if np.linalg.norm(e0) >= np.linalg.norm(e1) else e1
    u = u / np.linalg.norm(u)
    return u, np.array([-u[1], u[0]])


def _dims(n):
    a = (geometry.edge_length(n, 0) + geometry.edge_length(n, 2)) / 2.0
    b = (geometry.edge_length(n, 1) + geometry.edge_length(n, 3)) / 2.0
    return min(a, b), max(a, b)


def _chain(t, slot_parent, side, cells, u):
    """Replace ``slot_parent``'s ``side`` child by the leaves ``cells``, cut one after
    another across the direction ``u``, in order along it, areas in proportion to the
    cells' own (``cells`` are ``(leaf, area, position along u)``)."""
    node = getattr(slot_parent, side)
    if len(cells) == 1:
        setattr(slot_parent, side, cells[0][0])
        return
    total = sum(a for _, a, _ in cells)
    f = float(min(max(cells[0][1] / total, 0.05), 0.95))
    best = None
    for rot in range(4):
        node.rotation, node.division = rot, [f, f]
        node.left, node.right = dom.Node(type="x"), dom.Node(type="x")
        node.type = None
        dom.link(t)
        geometry.clear_cache()
        d = np.array(geometry.centroid(node.right)[:2]) - np.array(geometry.centroid(node.left)[:2])
        score = abs(d @ u) - abs(d @ np.array([-u[1], u[0]]))
        if d @ u > 0 and (best is None or score > best[0]):
            best = (score, rot)
    node.rotation, node.division = best[1], [f, f]
    node.left = cells[0][0]
    node.right = dom.Node(type="x")
    _chain(t, node, "right", cells[1:], u)


def recut(root, li, wid, ids):
    """Every child that re-cuts the wing ``wid`` as a ``C`` spine with the wing's other
    cells in one or two banks beside it, each bank cut across the spine in the cells'
    old order along it, so that the storey has fewer circulation pieces. The stub's
    cells go; every other cell (rooms, outside, other circulation) is kept whole,
    re-cut to a share of its bank in proportion to its old area. Spine positions: at
    either edge (one bank) and at interior fractions of the wing's depth."""
    geometry.clear_cache()
    lvl = dom.levels(root)[li]
    w = lvl.by_id(wid)
    stub = set(ids)
    keep = [(lf, geometry.area(lf), np.array(geometry.centroid(lf)[:2], dtype=float))
            for lf in w.leaves() if lf.id not in stub]
    before = _n_pieces(root, li)
    seen, out = set(), []
    for r in range(4):
        depth = (geometry.edge_length(w, r) + geometry.edge_length(w, r + 2)) / 2.0
        s = float(_BRIDGE_STRIP() / depth)
        if s >= 0.6:
            continue
        configs = [("edge", s), ("edge", 1.0 - s)]
        configs += [("mid", float(p)) for p in np.arange(0.2, 0.81, 0.1) if p - s / 2 > 0.12 and p + s / 2 < 0.88]
        for kind, p in configs:
            t = copy.deepcopy(root)
            dom.link(t)
            tw = dom.levels(t)[li].by_id(wid)
            tw.left = tw.right = None
            tw.type, tw.rotation = None, r
            if kind == "edge":
                tw.division = [p, p]
                spine_left = p < 0.5
                tw.left = dom.Node(type="C" if spine_left else "x")
                tw.right = dom.Node(type="x" if spine_left else "C")
                operators._finalise(t)
                spine = tw.left if spine_left else tw.right
                banks = [(tw, "right" if spine_left else "left")]
            else:
                a = p - s / 2
                tw.division = [a, a]
                tw.left, tw.right = dom.Node(type="x"), dom.Node(type=None)
                rest = tw.right
                f = s / (1.0 - a)
                pick = None
                for rr in range(4):
                    rest.rotation, rest.division = rr, [f, f]
                    rest.left, rest.right = dom.Node(type="C"), dom.Node(type="x")
                    operators._finalise(t)
                    lo, hi = _dims(rest.left)
                    gap = abs(lo - _BRIDGE_STRIP())
                    # the spine must lie against the first bank
                    d = np.linalg.norm(np.array(geometry.centroid(rest.left)[:2])
                                       - np.array(geometry.centroid(tw.left)[:2]))
                    key = (round(gap, 2), d)
                    if pick is None or key < pick[0]:
                        pick = (key, rr)
                rest.rotation, rest.division = pick[1], [f, f]
                operators._finalise(t)
                spine = rest.left
                banks = [(tw, "left"), (rest, "right")]
            lo, hi = _dims(spine)
            if abs(lo - _BRIDGE_STRIP()) > 0.3:
                continue
            u, v = _axes(spine)
            sv = np.array(geometry.centroid(spine)[:2]) @ v
            sides = {}
            for parent, side in banks:
                bn = getattr(parent, side)
                bv = np.array(geometry.centroid(bn)[:2]) @ v
                sides[(parent, side)] = bv < sv
            groups = {k: [] for k in sides}
            for lf, ar, c in keep:
                low = c @ v < sv
                match = [k for k, lowside in sides.items() if lowside == low] or list(sides)
                groups[match[0]].append((lf, ar, c @ u))
            if any(not g for g in groups.values()):
                continue
            for (parent, side), g in groups.items():
                g.sort(key=lambda x: x[2])
                cells = [(copy.deepcopy(lf), ar, pos) for lf, ar, pos in g]
                _chain(t, parent, side, cells, u)
            operators._finalise(t)
            if _n_pieces(t, li) >= before:
                continue
            sig = dom.dumps(t)
            if sig in seen:
                continue
            seen.add(sig)
            out.append((t, f"{li}/{wid} r{r} {kind} {p:.2f}"))
    geometry.clear_cache()
    return out


def _BRIDGE_STRIP():
    return operators._BRIDGE_STRIP_M


def lns(root, li, wid, ids, reqs, rng):
    """``mutate_ruin_recreate`` aimed at the wing: rebuild it with the seeders'
    adjacency-aware constructor, anchored on the other pieces' cells beside it."""
    t = copy.deepcopy(root)
    operators._finalise(t)
    lvl = dom.levels(t)[li]
    w = lvl.by_id(wid)
    G, comps = circ_pieces(lvl)
    stub = {lvl.by_id(i) for i in ids}
    leaves = set(w.leaves())
    border = sorted({nb for lf in leaves for nb in G.neighbors(lf)
                     if nb not in leaves and nb.type in dom.GENERIC_INDOOR_CIRCULATION},
                    key=lambda n: n.id)
    rooms = [lf.type for lf in w.leaves() if lf.type in reqs]
    n_circ = max(1, -(-len(rooms) // 3))
    n_o = sum(1 for lf in leaves if lf.type in dom.GENERIC_OUTSIDE)
    n_new = len(rooms) + n_o + max(0, n_circ - len(border))
    w.left = w.right = None
    w.division, w.type = None, None
    operators._grow_leaves(w, max(1, n_new), rng, balance=True)
    dom.link(t)
    operators._assign_adjacency_aware(lvl, rooms, reqs, rng, fixed_circ=border or None,
                                      interior_outside=n_o > 0, n_outside=max(1, n_o),
                                      scope=set(w.leaves()))
    dom.link(t)
    operators._size_divisions_from_targets(w, reqs)
    del stub, comps
    return operators._finalise(t)


def access_rooms(fails, li):
    """Ids of rooms on storey ``li`` failing `access`."""
    return {f.split()[0].split("/", 1)[1] for f in fails
            if f.startswith(f"{li}/") and f.endswith(" access")}


def one(args):
    path, prog, budget, arms = args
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
                            "conn": sorted(f for f in t.fails if f.endswith(" not connected")),
                            "fam": collections.Counter(map(family, t.fails))})

    for draw in range(3 if "bridge" in arms else 0):
        child, desc = operators.mutate_bridge_circulation(
            copy.deepcopy(root), np.random.default_rng(draw), types, reqs=reqs)
        if "noop" not in desc:
            record("bridge", child, desc)
    for li, ids in stubs(root) if {"retire", "rehome"} & set(arms) else []:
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
    out["wings"] = []
    for li, ids in stubs(root):
        wids, orphans, why = wing(root, li, ids)
        out["wings"].append((li, ids, [(w, above_divided(root, li, w)) for w in wids],
                             orphans, why))
        if not {"recut", "lns"} & set(arms):
            continue
        kids = [kd for wid in wids for kd in recut(root, li, wid, ids)] if "recut" in arms else []
        out.setdefault("recut_raw", []).append(len(kids))
        scored = sorted(((as_is(c, prog).n_fails, d, c) for c, d in kids), key=lambda x: (x[0], x[1]))
        for _, desc, child in scored[:RECUT_TUNE]:
            record("recut", child, desc)
        for wid in (wids[:1] + wids[-1:] if len(wids) > 1 else wids) if "lns" in arms else []:
            for draw in range(2):
                try:
                    child = lns(root, li, wid, ids, reqs, np.random.default_rng(draw))
                except Exception as e:  # noqa: BLE001 - a census records, it does not stop
                    out.setdefault("errors", []).append(f"lns {li}/{wid}: {e!r}")
                    continue
                record("lns", child, f"{li}/{wid} draw {draw}")
    out["cpu"] = time.process_time() - t0
    return out


ARMS = ("bridge", "retire", "rehome", "recut", "lns")


def good(r, a) -> bool:
    return a["pieces"] < r["control_pieces"] and a["fails"] <= r["control_fails"]


def report(results):
    split = [r for r in results if r["pieces"]]
    print(f"{len(results)} designs, {len(split)} with a storey in pieces\n")
    for arm in ARMS:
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
        for arm in ARMS:
            mine = [a for a in r["arms"] if a["arm"] == arm]
            if mine:
                b = min(mine, key=lambda a: (a["pieces"], a["fails"]))
                cells.append(f"{arm} {b['fails']} ({b['pieces']})")
            else:
                cells.append(f"{arm} -")
        stub = "; ".join(f"{li}/{','.join(ids)} {a} m2" for li, ids, a in r["stubs"])
        print(f"  {name:32s} {r['parent_fails']:3d} / {r['control_fails']:3d} "
              f"({r['control_pieces']})   " + "   ".join(cells) + f"   [{stub}]")
    print("\n  wings (stub, orphans -> wings, ^ = the storey above divides it; [what ended the climb]):")
    why = collections.Counter()
    for r in sorted(split, key=lambda r: r["path"]):
        name = Path(r["path"]).stem.removeprefix("asscored-ab-")
        for li, ids, wids, orphans, reason in r.get("wings", []):
            why[f"{len(wids)} wings" if wids else reason] += 1
            ws = " ".join(f"{li}/{w or 'root'}{'^' if up else ''}" for w, up in wids)
            print(f"    {name:32s} {li}/{','.join(ids):12s} {len(orphans)} orphans -> "
                  f"{ws or '-'}  [{reason}]")
        for e in r.get("errors", []):
            print(f"    {name:32s} ERROR {e}")
    print("  " + ", ".join(f"{k} {v}" for k, v in sorted(why.items())))
    raw = [n for r in split for n in r.get("recut_raw", [])]
    if raw:
        print(f"  recut: joining layouts per wing, median {statistics.median(raw)}, zero on "
              f"{sum(1 for n in raw if not n)} of {len(raw)}")
    for arm in ("rehome", "recut", "lns"):
        rows = [(r, a) for r in split for a in r["arms"] if a["arm"] == arm]
        if not rows:
            continue
        delta = collections.Counter()
        for r, a in rows:
            delta.update(a["fam"])
            delta.subtract(r["control_fam"])
        print(f"\n  {arm}: fail families, child minus re-tuned parent, mean per child:")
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
    ap.add_argument("--arms", default=",".join(ARMS),
                    help="comma-separated arms to run (the re-tuned parent always runs)")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if not geometry.ORTHOGONAL_DIVISION:
        sys.exit("set HOMEMAKER_ORTHOGONAL_DIVISION=1")
    prog = REPO / "examples" / a.programme
    if a.self_test:
        return self_test(prog, a.doms)
    with mp.Pool(a.slots) as pool:
        results = pool.map(one, [(p, prog, a.budget, a.arms.split(",")) for p in a.doms], chunksize=1)
    print(f"{a.programme}: budget {a.budget}, bridge cut on, outside cost {OUTSIDE_COST:g}, "
          f"adjacency as scored {operators.ADJACENCY_AS_SCORED}")
    report(results)
    return 0


if __name__ == "__main__":
    sys.exit(main())
