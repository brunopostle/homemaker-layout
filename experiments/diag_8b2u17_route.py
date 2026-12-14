#!/usr/bin/env python
"""homemaker-py-8b2u.17: route corridors through a finished design (Lee routing), and price it.

Circulation today is evolved: `C` cells are leaves like any other, and the search has to
discover a connected spine. §39.290-§39.291 found the stranded stub it settles on is not
repaired by any LOCAL move. This asks the circuit-layout question instead: with the rooms
where they are, can a router lay a corridor that reaches every room, and what does it cost?

Each storey is rasterised in its FRAME (a native rectangle-frame tree, `dom_v2.to_native`,
so every interior wall is axial and a corridor strip is a pair of guillotine cuts). A
2.4 m square brush is routed over the raster by Dijkstra with a bend penalty (Lee's maze
router, weighted), and terminals are joined one at a time, nearest first, to a growing
tree (the Takahashi-Matsuyama Steiner heuristic). The route is a set of straight runs;
each run is a rectangle in the frame, and every cell it crosses is carved by guillotine
cuts into corridor and the room it was, a gap under 1 m to a wall absorbed into the
corridor rather than left as a sliver.

Costs per raster cell: existing circulation 0 (`repair`) , a room 1, a generic outside
`O` 3, a stair cell or anything off the plot impassable, as is a cell whose cut the
storey above would inherit (a lower leaf divided above) or that would inherit one (an
upper leaf divided below): CLAUDE.md on inherited cuts.

Two arms, each child re-tuned as the search re-tunes one (`driver._evaluate`, 80
evaluations, parent ratios carried, the default search's evaluator):

    control   the parent itself, re-tuned on the same budget
    repair    keep the circulation; terminals are every circulation piece and every
              room failing `access`; the tree grows from the largest piece
    erase     every non-stair corridor cell retyped to its widest-walled room
              neighbour (the entrance cell kept), then routed from the entrance /
              stair: can a router RECOVER a circulation, and with how much floor?

A `repair` child counts if it has fewer circulation pieces (`level N not connected`)
and no more fails than the control -- §39.290's bar.

    HOMEMAKER_ORTHOGONAL_DIVISION=1 python experiments/diag_8b2u17_route.py \\
        --programme harbor-house experiments/results/asscored-ab/*harbor-house*.dom

``--self-test`` is the negative control: on a connected design it retypes a corridor cell
to `O` until the storey splits, and requires the router to rejoin it; and it carves an
empty route and requires the score unchanged.

Result (DESIGN.md §39.292): the router joins -- 90 of 105 harbor-house `access` fails and 26 of
health-centre's 39 extra pieces cleared -- but on a finished design the corridor comes out of
rooms: hard fails +9 / +23 median, 1 of 30 `repair` children scores higher than its parent.
"""
from __future__ import annotations

import argparse
import collections
import copy
import math
import multiprocessing as mp
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

import networkx as nx  # noqa: E402
import numpy as np  # noqa: E402
from scipy.sparse import coo_matrix  # noqa: E402
from scipy.sparse.csgraph import dijkstra  # noqa: E402

from homemaker_layout import dom, dom_v2, driver, geometry, graph, innerloop, programme  # noqa: E402

SEARCH = dict(leaf_sharing=True, collapse_insearch=True)
PITCH = 0.3                 # raster metres
WIDTH = 2.4                 # corridor brush, the bridge strip's width
DOOR = 1.2                  # graph.DOOR_WIDTH
SNAP = 1.0                  # a gap to a wall narrower than this joins the corridor
BEND = 4.0                  # cost of a turn, in raster steps through a room
COST = {"circ": 0.0, "room": 1.0, "O": 3.0}
# Wall-hugging (§39.293): a room cell further than a brush width plus SNAP from every wall of
# its cell can only be reached by a corridor that SPLITS the room in two, burying the half away
# from the outside wall. Such cells cost HUG times a room's. 1.0 is §39.292's router.
HUG = 1.0
EPS = 1e-6


# --------------------------------------------------------------------------- #
# scoring helpers (as diag_prfb_stub.py)
# --------------------------------------------------------------------------- #
def pieces(fails) -> int:
    return sum(1 for f in fails if f.startswith("level ") and f.endswith(" not connected"))


def hard(fails) -> int:
    from homemaker_layout import fitness
    return sum(1 for f in fails if any(m in f for m in fitness._HARD_FAIL_MARKERS))


def n_access(fails) -> int:
    return sum(1 for f in fails if f.endswith(" access"))


_decompose = None


def family(line: str) -> str:
    global _decompose
    if _decompose is None:
        import importlib.util as u
        spec = u.spec_from_file_location("dc", REPO / "experiments" / "decompose_coldstart.py")
        _decompose = u.module_from_spec(spec)
        spec.loader.exec_module(_decompose)
    return _decompose.family(line)


def as_is(root, prog):
    geometry.clear_cache()
    return driver._score_as_is(copy.deepcopy(root), str(prog), **SEARCH)


def tuned(root, prog, ratios, budget):
    root = copy.deepcopy(root)
    dom.link(root)
    geometry.clear_cache()
    x0 = innerloop.warm_x0(root, {**innerloop.ratio_map(root), **ratios})
    geometry.clear_cache()
    ind, _ = driver._evaluate(root, str(prog), x0, budget, {}, "route", **SEARCH)
    return ind


def finalise(root):
    dom.link(root)
    geometry.clear_cache()
    geometry.mark_voids(root)
    geometry.clear_cache()
    return root


def circ_area(root) -> float:
    geometry.clear_cache()
    return sum(geometry.area(n) for lvl in dom.levels(root) for n in lvl.leaves()
               if dom.is_circulation(n))


def storey_pieces(lvl, usages):
    """The storey's generic circulation pieces (corridors and stairs), largest first.
    A public room is circulation to the scorer (§39.285), but the scorer RELABELS rooms
    (the collapse), so a join made through one moves with its label: routing treats it
    as a room."""
    G = geometry.leaf_graph(lvl, graph.DOOR_WIDTH)
    circ = [n for n in G.nodes() if dom.is_circulation(n)]
    comps = [sorted(c, key=lambda n: n.id) for c in nx.connected_components(G.subgraph(circ))]
    comps.sort(key=lambda c: (-sum(geometry.area(n) for n in c), c[0].id))
    return G, comps


def n_pieces_all(root, usages) -> list[int]:
    geometry.clear_cache()
    return [len(storey_pieces(lvl, usages)[1]) for lvl in dom.levels(root)]


# --------------------------------------------------------------------------- #
# the raster
# --------------------------------------------------------------------------- #
def _inside(px, py, U, V):
    """Even-odd point-in-polygon, vectorised over the grids ``U``, ``V``."""
    out = np.zeros(U.shape, bool)
    n = len(px)
    for i in range(n):
        x1, y1, x2, y2 = px[i], py[i], px[(i + 1) % n], py[(i + 1) % n]
        if y1 == y2:
            continue
        cross = (y1 > V) != (y2 > V)
        xs = x1 + (V - y1) * (x2 - x1) / (y2 - y1)
        out ^= cross & (U < xs)
    return out


class Storey:
    """One storey on a raster in its frame: which leaf owns each cell, and its cost."""

    def __init__(self, root, li, usages, blocked=frozenset()):
        self.li = li
        lvl = dom.levels(root)[li]
        g0 = geometry._native(lvl)
        u, v, inner, (U0, U1, V0, V1) = geometry._native_frame(g0)
        self.U0, self.V0 = U0, V0
        self.nu = int(math.ceil((U1 - U0) / PITCH))
        self.nv = int(math.ceil((V1 - V0) / PITCH))
        cu = U0 + (np.arange(self.nu) + 0.5) * PITCH
        cv = V0 + (np.arange(self.nv) + 0.5) * PITCH
        CU, CV = np.meshgrid(cu, cv, indexing="ij")
        pu = [p[0] * u[0] + p[1] * u[1] for p in inner]
        pv = [p[0] * v[0] + p[1] * v[1] for p in inner]
        onplot = _inside(pu, pv, CU, CV)
        self.leaves = [n for n in lvl.leaves()]
        self.owner = np.full((self.nu, self.nv), -1, int)
        self.rect = {}
        for i, n in enumerate(self.leaves):
            r = geometry._native_rect(n)
            self.rect[n.id] = r
            m = (CU >= r[0]) & (CU < r[1]) & (CV >= r[2]) & (CV < r[3]) & onplot
            self.owner[m] = i
        above_nodes = {}
        if li + 1 < len(dom.levels(root)):
            stack = [dom.levels(root)[li + 1]]
            while stack:
                x = stack.pop()
                above_nodes[x.id] = x
                if x.divided:
                    stack += [x.left, x.right]
        self.carvable = {}
        cost_of = np.full(len(self.leaves), np.inf)
        for i, n in enumerate(self.leaves):
            up = above_nodes.get(n.id)
            ok = (not (up is not None and up.divided) and not (n.below is not None and n.below.divided)
                  and n.id not in blocked)
            self.carvable[n.id] = ok
            if n.type == dom.GENERIC_STAIR:
                continue                    # a stair is reached, never crossed
            if dom.is_circulation(n):
                cost_of[i] = COST["circ"]   # walked through, never carved
            elif not ok:
                continue
            elif n.type in dom.GENERIC_OUTSIDE:
                cost_of[i] = COST["O"]
            else:
                cost_of[i] = COST["room"]
        self.cost = np.where(self.owner >= 0, cost_of[np.maximum(self.owner, 0)], np.inf)
        if HUG != 1.0:
            far = np.full(self.owner.shape, np.inf)
            for i, n in enumerate(self.leaves):
                if n.type in dom.GENERIC_OUTSIDE or dom.is_circulation(n):
                    continue
                r = self.rect[n.id]
                m = self.owner == i
                d = np.minimum(np.minimum(CU - r[0], r[1] - CU), np.minimum(CV - r[2], r[3] - CV))
                far[m] = d[m]
            self.cost = np.where(far >= WIDTH + SNAP, self.cost * HUG, self.cost)
        self.k = int(round(WIDTH / PITCH))
        self.d = int(math.ceil(DOOR / PITCH)) + 1   # a cell spare for walls off the grid
        self._positions()

    def _box(self, a):
        """Sum of ``a`` over every k x k square, indexed by its low corner."""
        k = self.k
        c = np.zeros((a.shape[0] + 1, a.shape[1] + 1))
        c[1:, 1:] = np.cumsum(np.cumsum(a, 0), 1)
        return c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]

    def _positions(self):
        fin = np.isfinite(self.cost)
        bad = self._box((~fin).astype(float))
        tot = self._box(np.where(fin, self.cost, 0.0))
        self.valid = bad < 0.5
        self.pcost = np.where(self.valid, tot / self.k, np.inf)
        self.pu, self.pv = self.valid.shape

    def serves(self, mask):
        """Positions whose square meets ``mask`` along a door's width of one LINE of
        cells: some row or column inside the square, or the row or column just outside
        one of its sides, holds ``d`` cells of it. (An area test -- ``d`` cells anywhere
        in the square -- credited a 2 x 2 corner overlap, a 0.6 m wall, as a door.)"""
        k, d = self.k, self.d
        m = mask.astype(float)
        c = np.zeros((m.shape[0] + 1, m.shape[1] + 1))
        c[1:, 1:] = np.cumsum(np.cumsum(m, 0), 1)

        def strip(a0, a1, b0, b1):  # sums over [a0,a1) x [b0,b1), arrays of indices
            a0 = np.clip(a0, 0, m.shape[0]); a1 = np.clip(a1, 0, m.shape[0])
            b0 = np.clip(b0, 0, m.shape[1]); b1 = np.clip(b1, 0, m.shape[1])
            return c[a1, b1] - c[a0, b1] - c[a1, b0] + c[a0, b0]
        A, B = np.meshgrid(np.arange(self.pu), np.arange(self.pv), indexing="ij")
        ok = np.zeros(A.shape, bool)
        for o in range(-1, k + 1):
            ok |= strip(A + o, A + o + 1, B, B + k) >= d     # a column across the square
            ok |= strip(A, A + k, B + o, B + o + 1) >= d     # a row across it
        return ok & self.valid

    def graph(self):
        """The routing graph: node (orientation, a, b), orientation 0 runs along u."""
        P = self.pu * self.pv
        idx = np.arange(P).reshape(self.pu, self.pv)
        rows, cols, w = [], [], []
        pc = self.pcost
        # along u
        ok = np.isfinite(pc[:-1, :]) & np.isfinite(pc[1:, :])
        rows.append(idx[:-1, :][ok]); cols.append(idx[1:, :][ok])
        w.append(((pc[:-1, :] + pc[1:, :]) / 2)[ok] + 1e-3)
        # along v (orientation 1 -> offset P)
        ok = np.isfinite(pc[:, :-1]) & np.isfinite(pc[:, 1:])
        rows.append(P + idx[:, :-1][ok]); cols.append(P + idx[:, 1:][ok])
        w.append(((pc[:, :-1] + pc[:, 1:]) / 2)[ok] + 1e-3)
        # a bend
        ok = np.isfinite(pc)
        rows.append(idx[ok]); cols.append(P + idx[ok])
        w.append(np.full(int(ok.sum()), BEND))
        r, c, ww = np.concatenate(rows), np.concatenate(cols), np.concatenate(w)
        self.P = P
        self.G = coo_matrix((ww, (r, c)), shape=(2 * P, 2 * P)).tocsr()

    def leaf_mask(self, ids):
        sel = [i for i, n in enumerate(self.leaves) if n.id in ids]
        return np.isin(self.owner, sel)


def route(st: Storey, terminals: dict, start: str):
    """Steiner tree over ``terminals`` (name -> serving-position mask) from ``start``.
    Returns (runs, reached, unreached): runs are lists of (orientation, a, b)."""
    st.graph()
    P = st.P
    flat = {t: np.flatnonzero(m.ravel()) for t, m in terminals.items()}
    src = flat[start]
    if not len(src):
        return [], set(), set(terminals)
    tree = set(src.tolist()) | set((src + P).tolist())
    reached = {start}
    runs = []

    carved = set()

    def mark(nodes):
        """Every terminal a tree position serves is reached. One served only by a SEED
        (a position beside the start piece, never carved) gets that square carved as
        its own run, or the join would exist in the router's head and nowhere else."""
        pos = np.array(sorted({n % P for n in nodes}))
        cpos = np.array(sorted({n % P for n in carved})) if carved else np.array([], int)
        for t, f in flat.items():
            if t in reached:
                continue
            hit = np.intersect1d(f, pos)
            if not len(hit):
                continue
            reached.add(t)
            if not len(np.intersect1d(f, cpos)):
                w = int(hit[0])
                carved.add(w)
                runs.append([(0, w // st.pv, w % st.pv)])
    mark(tree)
    dead = set()
    while True:
        todo = [t for t in terminals if t not in reached and t not in dead]
        if not todo:
            break
        dist, pred, _ = dijkstra(st.G, directed=False, indices=sorted(tree),
                                 min_only=True, return_predecessors=True)
        best = None
        for t in todo:
            f = flat[t]
            if not len(f):
                dead.add(t)
                continue
            both = np.concatenate([f, f + P])
            j = both[np.argmin(dist[both])]
            if not np.isfinite(dist[j]):
                dead.add(t)
                continue
            if best is None or dist[j] < best[0]:
                best = (dist[j], t, j)
        if best is None:
            break
        _, t, j = best
        path = []
        while j >= 0 and j not in tree:
            path.append(j)
            j = pred[j]
        path.reverse()
        if j >= 0:
            path.insert(0, j)  # the tree node it leaves from, so the run touches the tree
        runs.append([(int(n // P), int((n % P) // st.pv), int(n % st.pv)) for n in path])
        tree |= set(path)
        carved.update(path)
        mark(path)
        reached.add(t)
    return runs, reached, dead


def run_rects(st: Storey, runs):
    """Each straight stretch of each run as a frame rectangle (u0, u1, v0, v1)."""
    out = []
    for run in runs:
        pos = [(a, b) for _, a, b in run]
        seg = [pos[0]]
        for p in pos[1:]:
            if len(seg) >= 2 and not (seg[0][0] == p[0] == seg[-1][0] or seg[0][1] == p[1] == seg[-1][1]):
                out.append(seg)
                seg = [seg[-1]]
            seg.append(p)
        out.append(seg)
    rects = []
    for seg in out:
        a0 = min(a for a, _ in seg); a1 = max(a for a, _ in seg) + st.k
        b0 = min(b for _, b in seg); b1 = max(b for _, b in seg) + st.k
        rects.append((st.U0 + a0 * PITCH, st.U0 + a1 * PITCH, st.V0 + b0 * PITCH, st.V0 + b1 * PITCH))
    return rects


# --------------------------------------------------------------------------- #
# carving
# --------------------------------------------------------------------------- #
class CarveError(Exception):
    pass


def _clip(r, R):
    u0, u1, v0, v1 = max(r[0], R[0]), min(r[1], R[1]), max(r[2], R[2]), min(r[3], R[3])
    return (u0, u1, v0, v1) if u1 - u0 > 0.05 and v1 - v0 > 0.05 else None


def _union_area(rs):
    us = sorted({x for r in rs for x in r[:2]})
    vs = sorted({x for r in rs for x in r[2:]})
    a = 0.0
    for i in range(len(us) - 1):
        for j in range(len(vs) - 1):
            cu, cv = (us[i] + us[i + 1]) / 2, (vs[j] + vs[j + 1]) / 2
            if any(r[0] <= cu <= r[1] and r[2] <= cv <= r[3] for r in rs):
                a += (us[i + 1] - us[i]) * (vs[j + 1] - vs[j])
    return a


def _snap(r, R):
    u0, u1, v0, v1 = r
    if u0 - R[0] < SNAP: u0 = R[0]
    if R[1] - u1 < SNAP: u1 = R[1]
    if v0 - R[2] < SNAP: v0 = R[2]
    if R[3] - v1 < SNAP: v1 = R[3]
    return (u0, u1, v0, v1)


def carve(node, R, regions, turn, forced):
    """Cut ``node`` (frame rectangle ``R``, accumulated turn ``turn`` -- its own if
    ``forced``) so that ``regions`` become `C` leaves and the rest keeps its type."""
    regions = [c for c in (_clip(r, R) for r in regions) if c]
    if not regions:
        return
    area = (R[1] - R[0]) * (R[3] - R[2])
    if _union_area(regions) >= 0.98 * area:
        node.type = "C"
        return
    cands = []
    for axis, lo, hi, ix in (("U", R[0], R[1], (0, 1)), ("V", R[2], R[3], (2, 3))):
        for s in sorted({x for r in regions for x in (r[ix[0]], r[ix[1]])}):
            if lo + 0.05 < s < hi - 0.05:
                sep = not any(r[ix[0]] < s - EPS and r[ix[1]] > s + EPS for r in regions)
                cands.append((not sep, axis, s))
    if forced is not None:
        want = "U" if forced % 2 == 0 else "V"
        cands = [c for c in cands if c[1] == want]
    if not cands:
        raise CarveError(node.id)
    cands.sort(key=lambda c: (c[0], c[1], c[2]))
    _, axis, s = cands[0]
    base = turn
    if forced is not None:
        T = forced
    else:
        T = 0 if axis == "U" else 1
        node.rotation = (T - base) % 4
    lo, hi = (R[0], R[1]) if axis == "U" else (R[2], R[3])
    frac = (s - lo) / (hi - lo)
    div = frac if T < 2 else 1.0 - frac
    kept = node.type
    node.division = [div, div]
    node.type = None
    node.left, node.right = dom.Node(type=kept), dom.Node(type=kept)
    low, high = (node.left, node.right) if T < 2 else (node.right, node.left)
    if axis == "U":
        Rl, Rh = (R[0], s, R[2], R[3]), (s, R[1], R[2], R[3])
    else:
        Rl, Rh = (R[0], R[1], R[2], s), (R[0], R[1], s, R[3])
    carve(low, Rl, regions, T, None)
    carve(high, Rh, regions, T, None)


def carve_storey(root, li, rects, skip_types, usages=None):
    """Carve ``rects`` (frame) into storey ``li`` of ``root`` in place."""
    geometry.clear_cache()
    lvl = dom.levels(root)[li]
    plan = []
    for n in lvl.leaves():
        if n.type in skip_types or dom.is_circulation(n):
            continue
        R = geometry._native_rect(n)
        regs = [_snap(c, R) for c in (_clip(r, R) for r in rects)
                if c and min(c[1] - c[0], c[3] - c[2]) >= SNAP]   # an overhang is not a corridor
        if not regs:
            continue
        forced = geometry._native_turn(n) if n.below is not None else None
        base = geometry._native_turn(n.parent) if n.parent is not None else 0
        plan.append((n, R, regs, base, forced))
    for n, R, regs, base, forced in plan:
        carve(n, R, regs, base, forced)
    finalise(root)


# --------------------------------------------------------------------------- #
# the arms
# --------------------------------------------------------------------------- #
def access_leaves(fails, li):
    return {f.split()[0].split("/", 1)[1] for f in fails
            if f.startswith(f"{li}/") and f.endswith(" access")}


def router(root, prog, usages, mode, fails):
    """``(child, notes)``: ``root`` with a routed corridor on every storey that needs one."""
    child = copy.deepcopy(root)
    finalise(child)
    notes = []
    for li in range(len(dom.levels(child))):
        geometry.clear_cache()
        lvl = dom.levels(child)[li]
        _, comps = storey_pieces(lvl, usages)
        rooms = access_leaves(fails, li)
        if len(comps) <= 1 and not rooms:
            continue
        blocked: set = set()
        while True:
            st = Storey(child, li, usages, blocked)
            terms = {}
            for i, c in enumerate(comps):
                terms[f"piece{i}"] = st.serves(st.leaf_mask({n.id for n in c}))
            for rid in sorted(rooms):
                terms[rid] = st.serves(st.leaf_mask({rid}))
            start = "piece0" if comps else sorted(rooms)[0]
            runs, reached, dead = route(st, terms, start)
            rects = run_rects(st, runs) if runs else []
            trial = copy.deepcopy(child)
            try:
                carve_storey(trial, li, rects, skip_types={dom.GENERIC_STAIR}, usages=usages)
            except CarveError as e:
                # an upper-storey cell whose cut axis the storey below fixes, and the
                # strip runs the other way: route round it
                if str(e) in blocked or len(blocked) >= 20:
                    notes.append(f"{li}: carve refused at {e}")
                    return None, notes
                blocked.add(str(e))
                continue
            child = finalise(trial)
            break
        if blocked:
            notes.append(f"{li}: routed round {len(blocked)} cell(s) whose axis is inherited")
        notes.append(f"{li}: {len(comps)} pieces, {len(rooms)} rooms; {len(rects)} runs, "
                     f"{len(reached)}/{len(terms)} reached" + (f", unreachable {sorted(dead)}" if dead else ""))
    return child, notes


def erase(root, prog, usages):
    """Every non-stair corridor cell retyped to its widest-walled room neighbour, except
    the ground cells giving public access."""
    from homemaker_layout import fitness as fmod
    fit = driver._fitness_for(str(prog), **SEARCH)
    child = copy.deepcopy(root)
    finalise(child)
    n_erased = 0
    for li, lvl in enumerate(dom.levels(child)):
        geometry.clear_cache()
        G = geometry.leaf_graph(lvl, graph.DOOR_WIDTH)
        todo = []
        for n in lvl.leaves():
            if n.type != "C":
                continue
            if li == 0 and fit._public_access(n, child) is not None:
                continue
            nbs = sorted(((G[n][m]["width"], m.type) for m in G.neighbors(n)
                          if dom.is_usable(m) and not dom.is_circulation(m)
                          and m.type not in dom.GENERIC_OUTSIDE and m.type),
                         key=lambda x: (-x[0], x[1]))
            todo.append((n, nbs[0][1] if nbs else "O"))
        for n, t in todo:
            n.type = t
            n_erased += 1
    del fmod
    return finalise(child), n_erased


def erase_route(root, prog, usages):
    """Erase, then route from the entrance (or the stair) to every room that lost access."""
    gone, n = erase(root, prog, usages)
    raw = as_is(gone, prog)
    child, notes = router(gone, prog, usages, "erase", raw.fails)
    return gone, child, [f"erased {n} cells"] + notes


def native(path):
    """The design as a native tree, or None if a cut is not axial (format v2 refuses it)."""
    try:
        return dom_v2.to_native(dom.load(str(path)))
    except dom_v2.DomFormatError:
        return None


def one(args):
    path, prog, budget, arms = args
    t0 = time.process_time()
    reqs = programme.load_programme_dir(str(prog))
    usages = {c: r.usage for c, r in reqs.items()}
    root = native(path)
    if root is None:
        return {"path": str(path), "skipped": "not orthogonal"}
    finalise(root)
    parent = as_is(root, prog)
    out = {"path": str(path), "pieces": pieces(parent.fails), "access": n_access(parent.fails),
           "parent_fails": parent.n_fails, "circ": circ_area(root), "arms": []}
    ratios = innerloop.ratio_map(root)
    control = tuned(root, prog, ratios, budget)
    out.update(control_fails=control.n_fails, control_fitness=control.fitness, control_pieces=pieces(control.fails),
               control_access=n_access(control.fails), control_hard=hard(control.fails),
               control_fam=collections.Counter(map(family, control.fails)))

    def record(arm, child, notes):
        raw = as_is(child, prog)
        t = tuned(child, prog, innerloop.ratio_map(child), budget)
        out["arms"].append({"arm": arm, "notes": notes, "raw_fails": raw.n_fails,
                            "raw_pieces": pieces(raw.fails), "raw_access": n_access(raw.fails),
                            "fails": t.n_fails, "pieces": pieces(t.fails), "hard": hard(t.fails),
                            "access": n_access(t.fails), "fitness": t.fitness,
                            "circ": circ_area(child),
                            "fam": collections.Counter(map(family, t.fails))})

    if "repair" in arms and (out["pieces"] or out["access"]):
        child, notes = router(root, prog, usages, "repair", parent.fails)
        if child is not None:
            record("repair", child, notes)
        else:
            out.setdefault("refused", []).append(("repair", notes))
    if "erase" in arms:
        gone, child, notes = erase_route(root, prog, usages)
        record("erased", gone, notes[:1])
        if child is not None:
            record("erase", child, notes)
        else:
            out.setdefault("refused", []).append(("erase", notes))
    out["cpu"] = time.process_time() - t0
    return out


def good(r, a) -> bool:
    return a["pieces"] < r["control_pieces"] and a["fails"] <= r["control_fails"]


def report(results):
    for r in results:
        if r.get("skipped"):
            print(f"skipped {Path(r['path']).name}: {r['skipped']}")
    results = [r for r in results if not r.get("skipped")]
    print(f"{len(results)} designs; parent re-tuned: median {statistics.median(r['control_fails'] for r in results)} fails, "
          f"{sum(r['control_pieces'] for r in results)} pieces, {sum(r['control_access'] for r in results)} access\n")
    for arm in ("repair", "erased", "erase"):
        rows = [(r, a) for r in results for a in r["arms"] if a["arm"] == arm]
        if not rows:
            print(f"  {arm:7s} never fired")
            continue
        d = [a["fails"] - r["control_fails"] for r, a in rows]
        dp = [a["pieces"] - r["control_pieces"] for r, a in rows]
        da = [a["access"] - r["control_access"] for r, a in rows]
        dc = [a["circ"] - r["circ"] for r, a in rows]
        dh = [a["hard"] - r["control_hard"] for r, a in rows]
        up = sum(a["fitness"] > r["control_fitness"] for r, a in rows)
        print(f"  {arm:7s} {len(rows):3d} children: fails vs re-tuned parent median {statistics.median(d):+g} "
              f"(min {min(d):+d}), hard median {statistics.median(dh):+g}, pieces {sum(dp):+d}, access {sum(da):+d}, "
              f"circulation m2 median {statistics.median(dc):+.1f}; joined and no worse "
              f"{sum(good(r, a) for r, a in rows)}; fewer fails {sum(x < 0 for x in d)}; "
              f"fewer hard {sum(x < 0 for x in dh)}; scores higher {up}")
        added = collections.Counter()
        for r, a in rows:
            for k, v in (a["fam"] - r["control_fam"]).items():
                added[k] += v
        print(f"          added fail families: {dict(added.most_common(8))}")
    print()
    for r in results:
        print(f"{Path(r['path']).name}: parent {r['parent_fails']} fails ({r['pieces']} pieces, {r['access']} access), "
              f"re-tuned {r['control_fails']} ({r['control_pieces']}p/{r['control_access']}a, {r['control_hard']} hard, "
              f"{r['control_fitness']:.3g}), circ {r['circ']:.1f} m2, "
              f"{r['cpu']:.0f} s")
        for a in r["arms"]:
            print(f"    {a['arm']:7s} raw {a['raw_fails']} ({a['raw_pieces']}p/{a['raw_access']}a) -> "
                  f"tuned {a['fails']} ({a['pieces']}p/{a['access']}a, {a['hard']} hard, {a['fitness']:.3g}) "
                  f"circ {a['circ']:.1f}  "
                  + " | ".join(a["notes"]))
        for arm, notes in r.get("refused", []):
            print(f"    {arm:7s} REFUSED " + " | ".join(notes))


def self_test(prog, doms) -> int:
    reqs = programme.load_programme_dir(str(prog))
    usages = {c: r.usage for c, r in reqs.items()}
    ok = 0
    for path in doms:
        root = native(path)
        if root is None:
            continue
        finalise(root)
        base = as_is(root, prog)
        if pieces(base.fails):
            continue
        # (1) an empty route changes nothing
        same = copy.deepcopy(root)
        for li in range(len(dom.levels(same))):
            carve_storey(same, li, [], skip_types=set())
        if as_is(same, prog).fitness != base.fitness:
            print(f"self-test: an empty carve moved the score on {Path(path).name}: FAIL")
            return 1
        # (2) split a corridor and require the router to rejoin it
        lvl = dom.levels(root)[0]
        for leaf in sorted((n for n in lvl.leaves() if n.type == "C"), key=lambda n: n.id):
            saved, leaf.type = leaf.type, "O"
            finalise(root)
            hurt = as_is(root, prog)
            if pieces(hurt.fails):
                child, notes = router(root, prog, usages, "repair", hurt.fails)
                after = as_is(child, prog) if child is not None else None
                verdict = after is not None and pieces(after.fails) < pieces(hurt.fails)
                print(f"self-test on {Path(path).name}: {leaf.id} -> O splits the ground floor; "
                      f"routed: {'; '.join(notes)}; pieces {pieces(hurt.fails)} -> "
                      f"{pieces(after.fails) if after else '-'}: {'PASS' if verdict else 'FAIL'}")
                if not verdict:
                    return 1
                ok += 1
                break
            leaf.type = saved
            finalise(root)
        if ok:
            return 0
    print("self-test: no design to split; nothing tested: FAIL")
    return 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("doms", nargs="+")
    ap.add_argument("--programme", required=True)
    ap.add_argument("--budget", type=int, default=80)
    ap.add_argument("--slots", type=int, default=4)
    ap.add_argument("--arms", default="repair,erase")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--json", help="write the raw results here")
    a = ap.parse_args(argv)
    if not geometry.ORTHOGONAL_DIVISION:
        sys.exit("set HOMEMAKER_ORTHOGONAL_DIVISION=1")
    prog = REPO / "examples" / a.programme
    if a.self_test:
        return self_test(prog, a.doms)
    with mp.Pool(a.slots) as pool:
        results = pool.map(one, [(p, prog, a.budget, a.arms.split(",")) for p in a.doms], chunksize=1)
    print(f"{a.programme}: budget {a.budget}, pitch {PITCH} m, corridor {WIDTH} m, bend {BEND}, costs {COST}")
    report(results)
    if a.json:
        import json
        Path(a.json).write_text(json.dumps(results, indent=1, default=dict))
    return 0


if __name__ == "__main__":
    sys.exit(main())
