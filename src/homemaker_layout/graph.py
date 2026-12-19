"""Leaf-adjacency graph build and pre-merge checks for programme-driven fitness.

TWO-PHASE PATTERN (ProgrammeDriven.pm:83-103):
  1. ``build_graphs(root)`` on the UNMERGED tree  → graph_base
  2. Run adjacency / level / vertical checks using graph_base and the unmerged tree.
  3. ``dom.merge_divided(root)`` — mutates the tree in place.
  4. ``build_graphs(root)`` again on the MERGED tree for storey processing.

FIDELITY DECISION — ``has_vertical_connection`` (DESIGN.md §8.1):
  Ported faithfully including the no-spatial-overlap stub from
  ProgrammeDriven.pm:399-423.  Any leaf of the target type on the level below
  counts as "connected", regardless of spatial overlap.  This is a known
  simplification in the Perl; it is preserved here for oracle parity.
  Reshape in Phase 4 if needed.

PERL CLONE QUIRK — ``has_circulation`` (Base.pm:228-241):
  Perl's ``Graph::clone()`` only copies vertices that are part of at least one
  edge.  Isolated vertices (single-leaf levels or unconnected nodes) are lost.
  An empty graph returns ``is_connected = False``.  ``has_circulation`` replicates
  this by removing isolated vertices before the usability/edge-type filtering.
"""

from __future__ import annotations

import itertools
import math

import networkx as nx

from . import dom, geometry
from .dom import Node, is_generic, levels
from . import programme as _pr
from .programme import SpaceReq

DOOR_WIDTH = 1.2  # Urb::Dom::Fitness::Base default_params door_width


# --------------------------------------------------------------------------- #
# Double-loaded corridors (homemaker-py-srl0)
# --------------------------------------------------------------------------- #

def _cell_polygon(leaf: Node):
    from shapely.geometry import Polygon

    return Polygon([geometry.coordinate(leaf, i)[:2] for i in range(geometry.n_edges(leaf))])


def _corridor_runs(cells: list) -> list:
    """Corridor cells joined end to end, as ``(polygon, area)``: a run is a set
    of cells that together fill a rectangle. A wall across a corridor must not
    make it two short ones, or a penalty could be dodged by building that wall.
    Longest join first, so the answer does not depend on the order of the
    cells, which is a label."""
    from shapely.geometry import MultiPoint

    def rect(p):
        return MultiPoint(list(p.exterior.coords)).minimum_rotated_rectangle

    runs = [(p, p.area) for p in cells]
    while True:
        best = None
        for (i, (a, aa)), (j, (b, ab)) in itertools.combinations(enumerate(runs), 2):
            if a.distance(b) > 0.01:
                continue
            r = MultiPoint(list(a.exterior.coords) + list(b.exterior.coords)).minimum_rotated_rectangle
            if aa + ab < 0.98 * r.area:
                continue
            length = r.length
            if best is None or length > best[0]:
                best = (length, i, j, r)
        if best is None:
            return [(rect(p), area) for p, area in runs]
        _, i, j, r = best
        area = runs[i][1] + runs[j][1]
        runs = [x for k, x in enumerate(runs) if k not in (i, j)] + [(r, area)]


def double_loaded_corridors(root: Node, min_aspect: float = 4.0,
                            lined: float = 0.5) -> list[tuple]:
    """``(storey, length, width, lined_a, lined_b)`` for every double-loaded
    corridor: a run of indoor circulation at least ``min_aspect`` times as long
    as it is wide, with more than ``lined`` of each long wall shared with
    indoor cells that are not circulation. Reads walls only: nothing here sees
    a cell's name, its corner numbering or its place in the tree."""
    from shapely.geometry import LineString

    out = []
    for li, lvl in enumerate(levels(root)):
        leaves = lvl.leaves()
        rooms = [_cell_polygon(x) for x in leaves
                 if not dom.is_circulation(x) and not dom.is_outside(x)]
        cells = [_cell_polygon(x) for x in leaves
                 if x.type in dom.GENERIC_INDOOR_CIRCULATION]
        for r, _ in _corridor_runs(cells):
            c = list(r.exterior.coords)[:4]
            sides = [LineString([c[i], c[(i + 1) % 4]]) for i in range(4)]
            sides.sort(key=lambda s: -s.length)
            length, width = sides[0].length, sides[2].length
            if width <= 0 or length / width < min_aspect:
                continue
            shares = []
            for s in sides[:2]:
                band = s.buffer(0.05, cap_style=2)
                cover = sum(band.intersection(q.buffer(0.05)).area for q in rooms) / 0.1
                shares.append(min(1.0, cover / s.length))
            if min(shares) > lined:
                out.append((li, length, width, *shares))
    return out


# --------------------------------------------------------------------------- #
# Graph build
# --------------------------------------------------------------------------- #

def build_graphs(root: Node, door_width: float = DOOR_WIDTH) -> list[nx.Graph]:
    """Return one ``nx.Graph`` per storey (lowest first); mirrors
    ``setup_storey_graphs`` in ``Urb::Dom::Fitness::Base``.

    This is called twice in the two-phase pattern: once before
    ``dom.merge_divided`` for adjacency/level/vertical checks, and once after
    for storey processing.
    """
    return [geometry.leaf_graph(lvl, door_width) for lvl in levels(root)]


def storey_graphs(
    root: Node,
    door_width: float,
    usages: dict[str, str],
    reuse: "tuple[list[nx.Graph], list[nx.Graph], list[bool]] | None" = None,
    keep: int = 0,
) -> tuple[list[nx.Graph], list[nx.Graph], list[bool]]:
    """``(graph_base, graph_circ, connected)``, one entry per storey.

    ``graph_base[i]`` is the unfiltered adjacency graph for level i,
    ``graph_circ[i]`` a copy filtered by ``has_circulation``, and
    ``connected[i]`` what that filter returned.

    ``reuse`` and ``keep`` (`homemaker-py-8b2u.11`): the scorer wants these
    before and after ``dom.merge_divided``, and the merge leaves every storey
    below the lowest one it touched exactly as it was. Pass the earlier result
    as ``reuse`` and that storey's index as ``keep``, and the first ``keep``
    storeys are handed back rather than built again. The caller must be done
    with the earlier result: these are the same objects, not copies.
    """
    graph_base: list[nx.Graph] = []
    graph_circ: list[nx.Graph] = []
    connected: list[bool] = []
    for i, lvl in enumerate(levels(root)):
        if reuse is not None and i < keep:
            g, gc, ok = reuse[0][i], reuse[1][i], reuse[2][i]
        else:
            g = geometry.leaf_graph(lvl, door_width)
            gc = g.copy()
            ok = has_circulation(gc, usages)
        graph_base.append(g)
        graph_circ.append(gc)
        connected.append(ok)
    if not all(connected) and STAIRS_JOIN_STOREYS:
        # ``ok`` is "the filtered graph is non-empty and one piece"; judge it
        # again with the stairs as links (§39.125). Recomputed from the graphs
        # every time, because a storey handed back by ``reuse`` can be joined
        # or parted by a storey that was built afresh. Only while stairs join
        # storeys: with that off (§39.237) the re-judge was a plain
        # one-piece test that overrode ``has_circulation``'s own verdict, and
        # so read a storey joined across a terrace as one (§39.249). With it
        # on, it still does: revisit then.
        connected = _joined(graph_circ)
    return graph_base, graph_circ, connected


def build_graphs_with_circ(
    root: Node,
    door_width: float,
    fail,
    usages: dict[str, str],
) -> tuple[list[nx.Graph], list[nx.Graph]]:
    """Build ``(graph_base, graph_circ)`` pairs; mirrors ``setup_storey_graphs``
    in ``Base.pm:217-241``. Emits "N inaccessible usable space" via ``fail``
    if a level is disconnected after filtering.

    Perl clone quirk: ``has_circulation`` removes isolated vertices first, so a
    level with no adjacency edges always fires the "inaccessible" failure.
    """
    graph_base, graph_circ, connected = storey_graphs(root, door_width, usages)
    for i, ok in enumerate(connected):
        if not ok:
            fail(f"{i} inaccessible usable space")
    return graph_base, graph_circ


# --------------------------------------------------------------------------- #
# Has_Circulation (Base.pm:487-594)
# --------------------------------------------------------------------------- #

def _avg_path_len_from(G: nx.Graph, node: Node) -> float:
    """Average weighted shortest-path length from node to all reachable other nodes.

    Mirrors Perl's ``$graph->average_path_length($node, undef)`` which uses
    Dijkstra with edge weights (centroid-to-centroid distances, stored as 'weight').
    """
    try:
        lengths = dict(nx.single_source_dijkstra_path_length(G, node, weight="weight"))
        vals = [v for v in lengths.values() if v > 0]
        return sum(vals) / len(vals) if vals else 0.0
    except Exception:
        return 0.0


def _centrality(G: nx.Graph):
    """A sort key for the nodes of ``G`` as it is NOW: average path length to
    everything reachable, then -- for nodes exactly as central as each other --
    area and position, which are properties of the cell and not of where it
    falls in a list."""
    cache: dict = {}

    def key(n: Node):
        if n not in cache:
            c = geometry.centroid(n)
            cache[n] = (_avg_path_len_from(G, n), geometry.area(n),
                        round(c[0], 6), round(c[1], 6))
        return cache[n]

    return key


def has_circulation(G: nx.Graph, usages: dict[str, str]) -> bool:
    """Port of ``Urb::Dom::Has_Circulation`` (modifies G in place).

    ``usages`` maps room code -> access-requirement class (homemaker-py-sel,
    DESIGN.md §39.7); it decides which edges are trimmed. It used to be inferred
    from a leaf type's first character, so `la1` "Laundry Room" was trimmed as a
    living room and `tr1` "Treatment Room" as a toilet. Codes absent from the
    map (the generic ``C``/``O``/``S``) have no usage and are never trimmed.

    Replicates the Perl clone quirk: isolated vertices (degree 0) are removed
    first since Perl's ``Graph::clone`` only copies vertices in edges.  After
    that, removes non-usable nodes, trims bedroom/toilet cross-connections, then
    trims excess circulation and outdoor connections using centrality ordering.
    Returns True iff the remaining graph is connected.
    """
    # Perl clone loses isolated vertices → remove them first
    isolated = [v for v in list(G.nodes()) if G.degree(v) == 0]
    G.remove_nodes_from(isolated)

    # Remove non-usable nodes (outside above outside etc.)
    non_usable = [v for v in list(G.nodes()) if not dom.is_usable(v)]
    G.remove_nodes_from(non_usable)

    def _usage(v: Node) -> str:
        return usages.get(v.type, "")

    # A utility room or workshop with neither circulation nor outdoor space beside it may
    # be reached through a room that is not a bedroom (owner's ruling,
    # §39.138; `serves_utility`). It keeps ONE such door, to the most central
    # of them -- a store does not become a way through because it has two
    # neighbours -- measured here before anything is trimmed and with ties
    # going to geometry, for the reason given below (§39.100).
    kept: set = set()
    way_in = None
    for v in list(G.nodes()):
        if _usage(v) not in _pr.SERVICE_USAGES:
            continue
        nbs = list(G.neighbors(v))
        if any(dom.is_circulation(nb) or dom.is_outside(nb) for nb in nbs):
            continue
        rooms = [nb for nb in nbs if serves_utility(nb, usages)]
        if len(rooms) == 1:
            kept.add(frozenset((v, rooms[0])))
        elif rooms:
            way_in = way_in or _centrality(G)
            kept.add(frozenset((v, min(rooms, key=way_in))))

    # A TERMINAL room (bedroom/utility) is reachable from circulation or outside
    # only — never a route through. Trim its edges to every other room.
    for v in list(G.nodes()):
        if _usage(v) not in _pr.PRIVATE_USAGES:
            continue
        to_remove = [nb for nb in list(G.neighbors(v))
                     if _usage(nb) in _pr.PRIVATE_STRIPS
                     and frozenset((v, nb)) not in kept]
        G.remove_edges_from((v, nb) for nb in to_remove)

    # A toilet keeps its edge to a terminal room (the Brand adjacency, §39.6)
    # and loses outside/living/kitchen/toilet.
    for v in list(G.nodes()):
        if _usage(v) != "toilet":
            continue
        to_remove = [nb for nb in list(G.neighbors(v))
                     if (nb.type in dom.GENERIC_OUTSIDE
                         or _usage(nb) in _pr.TOILET_STRIPS)
                     and frozenset((v, nb)) not in kept]
        G.remove_edges_from((v, nb) for nb in to_remove)

    # Any classified room keeps only one circulation neighbour.
    #
    # How central each neighbour is gets measured ONCE, on the graph as it
    # stands before any of this trimming, and ties go to geometry. Urb measured
    # inside the loop: every room's trim changed the path lengths the next room
    # sorted by, so which edges survived depended on the order the rooms were
    # listed in -- the tree's left/right naming. A harbor-house design and its
    # mirror image differed by two hard fails that way, and re-listing the same
    # storey in a shuffled order reproduced it (homemaker-py-rwwv, §39.100).
    central = _centrality(G)
    for v in list(G.nodes()):
        if _usage(v) not in _pr.PRIVATE_USAGES + ("toilet",) + _pr.SOCIABLE_USAGES:
            continue
        # a public room is circulation (§39.285), except to a utility room
        # or a workshop, which is not reached through one (§39.280)
        circ_nbs = [nb for nb in list(G.neighbors(v))
                    if (dom.is_circulation(nb) if _usage(v) in _pr.SERVICE_USAGES
                        else circulates(nb, usages))]
        if len(circ_nbs) <= 1:
            continue
        circ_nbs.sort(key=central)
        # terminal rooms and toilets keep their LEAST central circulation
        # neighbour (privacy); sociable rooms keep their MOST central one.
        sociable = _usage(v) in _pr.SOCIABLE_USAGES
        while len(circ_nbs) > 1:
            if not sociable:
                G.remove_edge(v, circ_nbs.pop(0))
            else:
                G.remove_edge(v, circ_nbs.pop())

    # Clone the current state and run Connected_Outside to get outdoor components
    outside_graph = G.copy()
    _connected_outside_inplace(outside_graph)
    outside_components = list(nx.connected_components(outside_graph)) if len(outside_graph.nodes()) > 0 else []

    # blkc nodes: keep only one outdoor neighbour per outdoor component
    # (centrality again fixed before the loop, for the same reason as above)
    outdoor_central = _centrality(G)
    for v in list(G.nodes()):
        # terminal rooms, sociable rooms, and generic circulation
        if not (_usage(v) in _pr.PRIVATE_USAGES + _pr.SOCIABLE_USAGES
                or circulates(v, usages)):
            continue
        out_nbs = [
            nb for nb in list(G.neighbors(v))
            if dom.is_outside(nb) and dom.is_usable(nb)
        ]
        if len(out_nbs) <= 1:
            continue
        out_nbs.sort(key=outdoor_central)

        for component in outside_components:
            component_nbs = [nb for nb in out_nbs if nb in component]
            if len(component_nbs) <= 1:
                continue
            terminal = _usage(v) in _pr.PRIVATE_USAGES
            while len(component_nbs) > 1:
                if terminal:
                    nb = component_nbs.pop(0)
                else:
                    nb = component_nbs.pop()
                if G.has_edge(v, nb):
                    G.remove_edge(v, nb)

    if len(G.nodes()) == 0:
        return False
    if not nx.is_connected(G):
        return False
    if OUTDOOR_CIRCULATION:
        return True
    # Owner's ruling, 2026-11-18 (DESIGN.md §39.249): "terraces and courts can
    # count as escape routes but can't be considered as circulation in normal
    # usage". The storey's rooms must join WITHOUT passing through an outdoor
    # cell. A yard is still somewhere a room can open onto, so outdoor cells
    # need only touch the rest; and a utility room or workshop reached only
    # from outdoor space keeps §39.138's ruling ("a utility room can be reached
    # ... from an outside space"). A sahn (``S``) is circulation, not a court.
    # So: of the pieces the indoor cells fall into without the yards, every
    # one must hold circulation of its own, or be service rooms only opening
    # onto a yard (a store off the garden, and the plant room off that store).
    # A storey with no circulation at all may be one such piece, as before.
    # Circulation in two pieces is `level N not connected`'s to charge, not
    # this: a piece WITH circulation is reached (from its stair, or the
    # street), and charging it here too would bill one split twice.
    core = G.subgraph([v for v in G.nodes() if not _yard(v)])
    bad = 0
    any_circ = False
    for piece in nx.connected_components(core):
        if any(circulates(v, usages) for v in piece):
            any_circ = True
            continue
        if (all(_usage(v) in _pr.SERVICE_USAGES for v in piece)
                and any(_yard(nb) for v in piece for nb in G.neighbors(v))):
            continue
        bad += 1
    return bad == 0 if any_circ else bad <= 1


# Owner's ruling, 2026-11-18 (§39.249): outdoor space is not circulation. True
# restores the old reading, where a storey joined across a terrace or a court.
# The courtyard-urbanism case the owner wants back is the sahn (``S``), which
# is circulation in its own right and is not affected by this.
OUTDOOR_CIRCULATION = False


def _yard(v: Node) -> bool:
    """An outdoor cell that is not a sahn: somewhere to open onto, not a way
    through."""
    return dom.is_outside(v) and not dom.is_circulation(v)


def _connected_outside_inplace(G: nx.Graph) -> None:
    """Remove all non-outside/non-usable vertices; mirrors ``Connected_Outside``."""
    to_remove = [v for v in list(G.nodes()) if not (dom.is_outside(v) and dom.is_usable(v))]
    G.remove_nodes_from(to_remove)


def circulation_connectivity(G: nx.Graph,
                             usages: "dict[str, str] | None" = None) -> float:
    """Fraction of circulation cells in the largest connected circulation
    component — a continuous [0,1] proximity to a single connected circulation
    spine (1.0 = fully connected, lower = more fragmented, 0.0 = no circulation).

    Companion graded signal for the binary ``level N not connected`` fail
    (``connected_circulation``, homemaker-py-qi6). That fail fires identically
    whether a level's circulation is split into 2 components or 7, so it is FLAT
    across fragmentation and gives the outer search no gradient to climb toward
    connectivity. This proxy restores the gradient: among equally-failing
    layouts, the one whose circulation is closer to a single component scores
    higher. Measured on the same circ subgraph the fail uses (all non-circulation
    vertices removed), so the two agree at the connected endpoint (proxy == 1.0
    iff ``connected_circulation`` is True on a non-empty circ set).
    """
    gc = G.copy()
    gc.remove_nodes_from(
        [v for v in list(gc.nodes()) if not circulates(v, usages)]
    )
    n = gc.number_of_nodes()
    if n == 0:
        return 0.0
    largest = max((len(c) for c in nx.connected_components(gc)), default=0)
    return largest / n


def connected_circulation(G: nx.Graph) -> bool:
    """True iff circulation nodes are non-empty and connected; mirrors
    ``Urb::Dom::Connected_Circulation`` (Storey.pm:106).

    Removes all non-circulation vertices from G in place before checking.
    Perl's ``Graph::is_connected`` returns False for an empty graph — replicated
    here so "level N not connected" fires when there are no circulation nodes.
    """
    to_remove = [v for v in list(G.nodes()) if not dom.is_circulation(v)]
    G.remove_nodes_from(to_remove)
    if len(G.nodes()) == 0:
        return False  # Perl Graph::is_connected returns false for empty graph
    return nx.is_connected(G)


# --------------------------------------------------------------------------- #
# Stair-corner detection (Quad.pm:1490-1544, Dom.pm:648-668)
# --------------------------------------------------------------------------- #

def _corner_runs(leaf: Node, G: nx.Graph, neighbors: list[Node],
                 doors: "tuple | list" = ()) -> list[frozenset]:
    """Every SMALLEST run of consecutive corners that contains all of the
    leaf's shared walls -- the corners a stair must leave clear for doors.

    ``Urb::Quad::Corners_In_Use`` (Quad.pm:1490) returned the first such run it
    met, counting from corner 0 and never past corner 3, and the port copied
    both habits. So a wall spanning corners 3 and 0 could not be a pair (Perl
    read ``corners[4]``, which is undef) and came back as three corners, while
    the same wall on a leaf whose corners were numbered one place round came
    back as two. Which corner is "0" is the leaf's ``rotation``, a label that
    moves no wall -- and turning it changed the score of a design in 236 of 576
    trials (DESIGN.md §39.94).

    Owner's ruling, 2026-10-06 (§39.95): "we want to fit stairs to cores
    whichever way is best, so the flight can start at any corner and may run
    clockwise or counter clockwise". So runs wrap, and ALL the smallest ones
    are returned: the caller picks, and nothing here depends on the numbering.

    A DOOR MAY STAND ANYWHERE ALONG ITS WALL (owner, same day, §39.100: "doors
    are typically in the corner of a room, but can be moved to any other
    position along a shared wall if it frees up space to place stair flights").
    That is what the test below already means: a wall is served by any one
    corner it reaches, or by lying on an edge between two corners of the run,
    and the caller is free to choose which. ``doors`` are further walls to
    serve in the same way -- the entrance door's wall, which Urb pinned to
    BOTH corners of its edge.
    """
    walls = [list(w) for w in doors]
    for nb in neighbors:
        if G.has_edge(leaf, nb):
            coords = G[leaf][nb].get("coordinates")
            if coords is not None:
                walls.append(coords)
    corners = geometry.quad_corners(leaf)
    ib = geometry.is_between_2d

    def holds(run: list[int]) -> bool:
        """Each wall touches a corner of the run or ends on an edge inside it."""
        for w in walls:
            if any(ib(corners[c], w[0], w[1]) for c in run):
                continue
            if any(ib(w[k], corners[a], corners[b])
                   for a, b in zip(run, run[1:]) for k in (0, 1)):
                continue
            return False
        return True

    for size in (1, 2, 3):
        runs = [[(start + k) % 4 for k in range(size)] for start in range(4)]
        found = [frozenset(r) for r in runs if holds(r)]
        if found:
            return found
    # No three corners serve every wall, wherever the doors are put: all four
    # are taken, and the stair is a single straight flight. Urb answered THREE
    # here and never four -- its last test read corners[4] and [5], both undef,
    # and `is_between_2d(point, undef, undef)` is true of anything. Owner's
    # ruling (`homemaker-py-8b2u.7`, §39.100): "a stair core with doors on three
    # or four sides is going to need a single straight flight, unless the doors
    # can be moved" -- and they have been, above.
    return [frozenset(range(4))]


def corners_in_use(leaf: Node, G: nx.Graph, neighbors: list[Node]) -> list[int]:
    """One smallest run of corners containing all shared walls (the lowest
    numbered, for a stable answer). Its LENGTH is what means something; use
    :func:`_corner_runs` where the choice between equal runs matters."""
    return sorted(min(_corner_runs(leaf, G, neighbors), key=sorted))


def _stack_levels_above(leaf: Node) -> list[Node]:
    """Same-path nodes on all levels above leaf; mirrors ``Levels_Above`` on a leaf."""
    result: list[Node] = []
    n = leaf
    while True:
        above = dom._above_node(n)
        if above is None:
            break
        result.append(above)
        n = above
    return result


def is_stair_cell(n: "Node | None") -> bool:
    """An undivided cell labelled as a stair (``E``)."""
    return n is not None and not n.divided and n.type == dom.GENERIC_STAIR


def stair_shaft(leaf: Node) -> list[Node]:
    """The staircase standing on ``leaf``: the leaf and the cell at the SAME
    path on each storey above for as long as that cell is also a stair. Empty
    if ``leaf`` is not a stair cell.

    Owner's rulings. §39.72: a stair needs the identical cell on every storey
    it climbs, because nothing fits flights into a part-cell. §39.125: which
    cells are stairs is LABELLED (``E``), no longer inferred from a stacked
    ``C``; and a shaft may stop below the top of the building -- a stair can
    serve the two lower floors of a three-storey block. So the walk stops at
    the first storey that is not the same ``E`` cell, and does not fail there.
    """
    if not is_stair_cell(leaf):
        return []
    shaft = [leaf]
    while True:
        above = dom._above_node(shaft[-1])
        if not is_stair_cell(above):
            return shaft
        shaft.append(above)


def is_stair_core(leaf: Node) -> bool:
    """Is ``leaf`` a stair cell with a flight: the same ``E`` cell on the
    storey above or below (§39.125)? An ``E`` cell with neither is
    circulation, not a stair."""
    if not is_stair_cell(leaf):
        return False
    if is_stair_cell(dom._above_node(leaf)):
        return True
    lr = dom._level_root(leaf)
    return lr.below is not None and is_stair_cell(lr.below.by_id(leaf.id))


def _door_point(G: nx.Graph, a: Node, b: Node) -> tuple:
    seg = G[a][b].get("coordinates")
    if seg:
        (x0, y0), (x1, y1) = seg
        return ((x0 + x1) / 2, (y0 + y1) / 2)
    ca, cb = geometry.centroid(a), geometry.centroid(b)
    return ((ca[0] + cb[0]) / 2, (ca[1] + cb[1]) / 2)


def dead_ends(graph_circ: nx.Graph, graph_base: nx.Graph, level_id: int,
              street_door) -> "dict[Node, float]":
    """One-direction escape travel on one storey (owner's ruling, 2026-11-17,
    DESIGN.md §39.246): for each circulation cell, the longest walk from a
    room's door into it to the nearest point that has two directions of
    escape, or to an escape.

    Escapes: above the ground, a door into a stair core
    (:func:`is_stair_core`); on the ground, a circulation cell's street door
    (``street_door(cell)`` true; the door is taken at the cell's centroid,
    at most half a cell out) and any door from circulation to a usable
    outdoor cell whose outdoor space reaches the street (a courtyard or
    garden with street access).

    The walk runs through circulation only, door to door: the nodes are the
    midpoints of shared walls, and inside a circulation cell (a rectangle
    cropped to the plot, so convex) every pair of its doors is joined by a
    straight line. A room's door is the one ``has_circulation`` left it in
    ``graph_circ``. A point has two directions of escape if two
    node-disjoint routes from it reach escapes -- it shares a biconnected
    block with a sink joined to every escape -- which is linear time.

    A storey with no escape at all, and a door no escape can be reached
    from, report nothing: other fails (`level N not connected`, `no outside
    public access`, `too few stairs`) already charge those."""
    W = nx.Graph()
    sink = ("sink",)
    doors_of: dict = {}
    room_doors: list = []          # (door node, circulation cell)

    def node(G, a, b):
        xy = _door_point(G, a, b)
        n = (round(xy[0], 4), round(xy[1], 4))
        W.add_node(n, xy=xy)
        return n

    for a, b in graph_circ.edges():
        ca, cb = dom.is_circulation(a), dom.is_circulation(b)
        if not (ca or cb) or dom.is_outside(a) or dom.is_outside(b):
            continue
        if not (dom.is_usable(a) and dom.is_usable(b)):
            continue
        n = node(graph_circ, a, b)
        if ca and cb:
            doors_of.setdefault(a, []).append(n)
            doors_of.setdefault(b, []).append(n)
        else:
            cell = a if ca else b
            doors_of.setdefault(cell, []).append(n)
            room_doors.append((n, cell))

    escapes = set()
    if level_id == 0:
        street_out = set()
        outdoor = [v for v in graph_base.nodes()
                   if dom.is_outside(v) and dom.is_usable(v)]
        yard = graph_base.subgraph(outdoor)
        for comp in nx.connected_components(yard):
            if any(street_door(v) for v in comp):
                street_out |= comp
        for cell in list(doors_of) + [v for v in graph_base.nodes()
                                      if dom.is_circulation(v)]:
            if not dom.is_circulation(cell) or cell.divided:
                continue
            if street_door(cell):
                n = ("street", cell.id)
                W.add_node(n, xy=geometry.centroid(cell))
                if n not in doors_of.setdefault(cell, []):
                    doors_of[cell].append(n)
                escapes.add(n)
            if cell in graph_base:
                for nb in graph_base.neighbors(cell):
                    if nb in street_out:
                        n = node(graph_base, cell, nb)
                        doors_of.setdefault(cell, []).append(n)
                        escapes.add(n)
    else:
        for cell, ds in doors_of.items():
            if is_stair_core(cell):
                escapes.update(ds)
    if not escapes:
        return {}

    for cell, ds in doors_of.items():
        ds = list(dict.fromkeys(ds))
        for p, q in itertools.combinations(ds, 2):
            W.add_edge(p, q, weight=math.dist(W.nodes[p]["xy"], W.nodes[q]["xy"]))
    W.add_edges_from((sink, e) for e in escapes)
    safe = set(escapes)
    for block in nx.biconnected_components(W):
        if sink in block and len(block) > 2:
            safe |= block
    safe.discard(sink)
    W.remove_node(sink)
    dist = nx.multi_source_dijkstra_path_length(W, safe, weight="weight")
    worst: dict = {}
    for n, cell in room_doors:
        d = dist.get(n)
        if d is not None and d > worst.get(cell, -1.0):
            worst[cell] = d
    return worst


def stairs_not_central(graph_circ: "list[nx.Graph]", levels: "list[Node]",
                       limit: float, sahn: bool = False) -> "list[tuple[int, Node]]":
    """Stairs that stand far from where they would serve best (owner's ruling,
    2026-12-19, DESIGN.md §39.298-§39.299; ``homemaker-py-5fje.29``): "in real
    buildings we like to have stairs at the centre where they are equally
    accessible from every room".

    The walk. On each storey a metric graph whose nodes are doors (the
    midpoint of each shared wall in ``graph_circ``, so every edge is a door
    the scorer allows) and room centroids: inside a circulation cell every
    pair of its doors is joined by a straight line, a room's centroid is
    joined to its doors, and a door between two rooms joins them. Outdoor
    cells are not walked (owner, 2026-12-19: outdoor space is not
    circulation), except a sahn where ``sahn`` (``allow_sahn_circulation``)
    makes it circulation. A storey's cost is the sum, over its rooms, of the
    walk to the nearest stair cell on that storey; rooms that reach no stair
    are left out.

    The move. A shaft (:func:`stair_shaft` from its lowest cell) may move to
    any leaf path that is indoor circulation on every storey it serves -- a
    stacked column the search can relabel. A candidate cell is a node at its
    centroid joined to its doors; by the triangle inequality it opens no
    shortcut, and a stair's own cell is a candidate. For each shaft, with the
    others kept where they are, ratio = the building's walk now / its walk
    after the best such move. Every shaft whose ratio exceeds ``limit`` is
    returned once, as ``(level, lowest cell)``, so moving one clears one
    fail. A single-storey building has no stairs and returns nothing.
    """
    def outdoor(v):
        return dom.is_outside(v) and not (sahn and v.type == "S")

    walks = []                     # per level: (graph, rooms, candidates)
    shafts: dict = {}              # lowest cell -> {level: cell}
    for lv, G in enumerate(graph_circ):
        W = nx.Graph()
        doors_of: dict = {}
        for a, b in G.edges():
            if not (dom.is_usable(a) and dom.is_usable(b)) or outdoor(a) or outdoor(b):
                continue
            xy = _door_point(G, a, b)
            n = ("door", round(xy[0], 4), round(xy[1], 4))
            W.add_node(n, xy=xy)
            doors_of.setdefault(a, []).append(n)
            doors_of.setdefault(b, []).append(n)
        rooms, cand = [], {}
        for cell in sorted(doors_of, key=lambda c: c.id):
            ds = list(dict.fromkeys(doors_of[cell]))
            c = ("cell", cell.id)
            W.add_node(c, xy=geometry.centroid(cell))
            for p in ds:
                W.add_edge(c, p, weight=math.dist(W.nodes[c]["xy"], W.nodes[p]["xy"]))
            if dom.is_circulation(cell):
                for p, q in itertools.combinations(ds, 2):
                    W.add_edge(p, q, weight=math.dist(W.nodes[p]["xy"], W.nodes[q]["xy"]))
                cand[cell.id] = c
                if is_stair_core(cell):
                    low = cell
                    while True:
                        lr = dom._level_root(low)
                        below = lr.below.by_id(low.id) if lr.below is not None else None
                        if not is_stair_cell(below):
                            break
                        low = below
                    shafts.setdefault(low, {})[lv] = cell.id
            else:
                rooms.append(c)
        walks.append((W, rooms, cand))
    if not shafts:
        return []

    dist: dict = {}                # (level, cell id) -> {room node: walk}
    def d(lv, cid):
        k = (lv, cid)
        if k not in dist:
            W, rooms, cand = walks[lv]
            dist[k] = nx.single_source_dijkstra_path_length(W, cand[cid], weight="weight")
        return dist[k]

    order = sorted(shafts, key=lambda c: (min(shafts[c]), c.id))
    placed = [dict(shafts[s]) for s in order]
    counted = {}                   # level -> rooms some stair reaches now
    for lv, (W, rooms, cand) in enumerate(walks):
        here = [p[lv] for p in placed if lv in p]
        counted[lv] = [r for r in rooms if here and any(r in d(lv, c) for c in here)]

    def total(config):
        t = 0.0
        for lv, rooms in counted.items():
            here = [p[lv] for p in config if lv in p]
            for r in rooms:
                t += min((d(lv, c).get(r, math.inf) for c in here), default=math.inf)
        return t

    now = total(placed)
    out = []
    for i, low in enumerate(order):
        lvs = sorted(placed[i])
        ids = set.intersection(*(set(walks[lv][2]) for lv in lvs))
        best = now
        for cid in sorted(ids):
            t = total(placed[:i] + [{lv: cid for lv in lvs}] + placed[i + 1:])
            best = min(best, t)
        if best > 0 and now / best > limit:
            out.append((lvs[0], low))
    return out


# §39.125, owner's ruling: a stair JOINED the circulation of the storeys it
# serves, so a storey in two pieces, each on its own stair, was connected
# through the floor below. REVERSED by the owner on 2026-11-16 (§39.237), on a
# health-centre whose ground floor joined only through the floor above: "in
# practice I don't think it would be viable for a health centre to require
# people to [go] upstairs and down to go from one end of the building to
# another - I know of a hospital that has this arrangement as a result of
# joining buildings and it is extremely confusing for visitors". Every storey's
# circulation must now be one piece on that storey, upper storeys included;
# a stair still belongs to the circulation of each storey it stands on.
STAIRS_JOIN_STOREYS = False


def _joined(graphs: "list[nx.Graph]") -> "list[bool]":
    """For each storey's graph: is it non-empty and one piece, counting a
    stair shaft as a link between the storeys it passes through?"""
    plain = [len(g) > 0 and nx.is_connected(g) for g in graphs]
    if not STAIRS_JOIN_STOREYS or all(plain):
        return plain
    whole = nx.Graph()
    for g in graphs:
        whole.add_nodes_from(g.nodes())
        whole.add_edges_from(g.edges())
    for g in graphs:
        for n in g.nodes():
            if is_stair_cell(n):
                above = dom._above_node(n)
                if is_stair_cell(above) and whole.has_node(above):
                    whole.add_edge(n, above)
    out = []
    for g, ok in zip(graphs, plain):
        if ok or len(g) == 0:
            out.append(ok)
            continue
        nodes = list(g.nodes())
        piece = nx.node_connected_component(whole, nodes[0])
        out.append(all(n in piece for n in nodes))
    return out


def circulation_pieces(graph_circ: "list[nx.Graph]", level: int,
                       usages: "dict[str, str] | None" = None) -> int:
    """How many pieces storey ``level``'s circulation is in, a stair shaft
    counting as a link between the storeys it serves (§39.125): the number of
    pieces of the whole building's circulation that the storey's circulation
    cells fall into. 0 for a storey with no circulation.

    Owner's ruling, 2026-11-07 (DESIGN.md §39.215): one ``level N not
    connected`` fail per piece beyond the first, "because currently once the
    storey is disconnected there may be no simple moves that resolve it, so
    this would give an incremental way to resolve the problem"."""
    only = []
    for g in graph_circ:
        c = g.copy()
        c.remove_nodes_from([v for v in list(c.nodes()) if not circulates(v, usages)])
        only.append(c)
    if level >= len(only) or len(only[level]) == 0:
        return 0
    g = only[level]
    if not STAIRS_JOIN_STOREYS:
        return nx.number_connected_components(g)
    whole = nx.Graph()
    for h in only:
        whole.add_nodes_from(h.nodes())
        whole.add_edges_from(h.edges())
    for h in only:
        for n in h.nodes():
            if is_stair_cell(n):
                above = dom._above_node(n)
                if is_stair_cell(above) and whole.has_node(above):
                    whole.add_edge(n, above)
    seen, pieces = set(), 0
    for n in g.nodes():
        if n not in seen:
            pieces += 1
            seen |= nx.node_connected_component(whole, n)
    return pieces


def circulation_joined(graph_circ: "list[nx.Graph]", level: int,
                       usages: "dict[str, str] | None" = None) -> bool:
    """Is storey ``level``'s circulation one piece, stairs counted? What
    ``level N not connected`` asks. An empty storey is not connected, as in
    Urb (:func:`connected_circulation`)."""
    only = []
    for g in graph_circ:
        c = g.copy()
        c.remove_nodes_from([v for v in list(c.nodes()) if not circulates(v, usages)])
        only.append(c)
    if level >= len(only):
        return False
    return _joined(only)[level]


def stack_corners_in_use(
    leaf: Node,
    graph_circ_list: list[nx.Graph],
    all_levels: list[Node],
    doors: "tuple | list" = (),
) -> list[int]:
    """The fewest corners a stair in this shaft must leave clear; mirrors
    ``Urb::Dom::Stack_Corners_In_Use`` in what it means, not in how it counts.

    Returns [] if ``leaf`` is not the foot of a staircase: a cell labelled
    ``E`` with the same ``E`` cell on the storey above (:func:`stair_shaft`).
    A stair cell in no shaft -- including every one in a building of one
    storey -- is circulation and nothing else (owner's ruling, §39.222).

    Each storey of the shaft has doors to keep clear, and so one or more
    equally small runs of corners (:func:`_corner_runs`). Urb took the first
    run on each storey and united them, so the total depended on how the
    corners happened to be numbered. Here the runs are chosen TOGETHER, to
    leave the stair as many corners as the doors allow. ``doors`` are extra
    walls on ``leaf``'s own storey that need a door somewhere along them (the
    entrance). Every node of the stack has the same corners -- an upper storey
    inherits them -- so no index is remapped.
    """
    if not is_stair_cell(leaf):
        return []
    if geometry.quad_corners(leaf) is None:
        # A core cropped to a wedge or a pentagon by the plot is not somewhere
        # a stair is fitted (native trees only; every quad-tree cell has four).
        return []

    stack = stair_shaft(leaf)

    # A stair goes somewhere: it reaches the storey above. One that does not
    # is "functionally a circulation cell and should be considered as such"
    # (§39.222); a one-storey building needs no stair at all (§39.177).
    li = _level_index(leaf, all_levels)
    if len(stack) < 2:
        return []

    options: list[list[frozenset]] = []
    for level_offset, node in enumerate(stack):
        level_idx = li + level_offset
        if level_idx >= len(graph_circ_list):
            break
        G = graph_circ_list[level_idx]
        nbs = list(G.neighbors(node)) if G.has_node(node) else []
        options.append(_corner_runs(node, G, nbs,
                                    doors if level_offset == 0 else ()))

    best = None
    for choice in itertools.product(*options):
        union = frozenset().union(*choice)
        key = (len(union), sorted(union))
        if best is None or key < best:
            best = key
    return best[1]


def _level_index(n: Node, lvls: list[Node]) -> int:
    """Index of n's storey in ``lvls`` (0 = ground floor)."""
    lr = n
    while lr.parent is not None:
        lr = lr.parent
    return lvls.index(lr)


# --------------------------------------------------------------------------- #
# Adjacency helpers
# --------------------------------------------------------------------------- #

def _codes_match_prefix(codes: list[str], tc) -> bool:
    """Match a neighbour's codes against an adjacency target.

    ``tc`` is either a lowercase prefix string (ordinary programme requirement,
    Perl's ``^target_code`` semantics — a requirement ``t`` matches ``t1``,
    ``t2``, …) or, for a GENERIC requirement, the exact set of generic types it
    names (see :func:`_adjacency_target`).
    """
    if isinstance(tc, frozenset):
        return any(c in tc for c in codes)
    return any(c.lower().startswith(tc) for c in codes)


def code_matches_requirement(code: str, target_code: str,
                             usages: "dict[str, str] | None" = None,
                             asker: "str | None" = None) -> bool:
    """True if one room ``code`` satisfies an ``adjacency:`` requirement.

    The single place that answers "does this leaf count as the thing the
    programme asked to be next to". Shared with :mod:`homemaker_layout.cpsat`
    so the exact solver optimises the same relation the scorer checks.

    Without ``usages`` it reads codes alone: ``c`` is met by the generic
    circulation types and nothing else. With ``usages`` (code -> usage) and the
    ``asker`` (the code of the room whose requirement it is), ``c`` is met as
    :func:`check_adjacency` meets it (homemaker-py-28nc), through
    :func:`adjacency_serves`'s two rules read on codes: for a store, plant room
    or workshop, by any neighbour :func:`serves_utility` allows (an outdoor
    code is taken as usable, since the callers filter unusable outdoor
    neighbours with :func:`satisfies_as_outside` first); for every other room,
    by a public room as well (§39.285).
    """
    if _codes_match_prefix([code], _adjacency_target(target_code)):
        return True
    if usages is None or target_code.lower() != "c":
        return False
    if usages.get(asker or "") in _pr.SERVICE_USAGES:
        return code in dom.GENERIC_OUTSIDE or _usage_serves_utility(usages.get(code, ""))
    return usages.get(code) in _pr.CIRCULATION_USAGES


def adjacency_serves(asker_usage: "str | None", target_code: str,
                     usages: "dict[str, str]"):
    """The neighbour test that meets one ``adjacency:`` entry beyond its code,
    for a room of ``asker_usage``: the ``serves`` argument of
    :func:`has_adjacency`, or None when the code alone decides.

    Only ``c`` has one. A utility room or a workshop is met by whatever
    :func:`serves_utility` allows (§39.138, §39.280); every other room by
    whatever :func:`circulates`, a public room included (§39.285). The scorer
    (:func:`check_adjacency`) and the search's collapse ask this one function,
    so the collapse cannot optimise a relation the scorer does not check
    (homemaker-py-28nc)."""
    if target_code.lower() != "c":
        return None
    if asker_usage in _pr.SERVICE_USAGES:
        return lambda nb: serves_utility(nb, usages)
    return lambda nb: circulates(nb, usages)


# The ``adjacency:`` entry that asks for a door to the street (owner's ruling,
# 2026-12-07, DESIGN.md §39.280: the health centre's entrance lobby "requires
# street, circulation and reception adjacency"). No neighbour's code meets it.
# The scorer asks its own predicate, because the street is a plot side and not
# a cell: see ``Fitness.meets_street``. A ground room that meets it is a front
# door.
STREET = "street"


def _adjacency_target(target_code: str):
    """Resolve one ``adjacency:`` entry to a matcher.

    §39.4: programmes name the generic types in lowercase (``adjacency: [c, o]``
    — every corpus programme does this), and a case-insensitive PREFIX match
    then let any programme code beginning with that letter satisfy the
    requirement: a room next to ``cr1`` "Common Room" counted as being next to
    circulation. A generic requirement now matches only the generic types it
    names; every other requirement keeps Perl's prefix semantics.
    """
    tc = target_code.lower()
    if tc == STREET:
        return frozenset()   # met by geometry, not by a neighbour's code (§39.280)
    if tc == "c":
        return frozenset(dom.GENERIC_CIRCULATION)
    if tc == "o":
        return frozenset(("O",))
    if tc == "s":
        return frozenset(("S",))
    return tc


def circulates(v: Node, usages: "dict[str, str] | None" = None) -> bool:
    """Is ``v`` circulation for joining a building up: a generic circulation
    cell, or a usable room whose usage is in ``programme.CIRCULATION_USAGES``?

    Owner's ruling, 2026-12-09 (DESIGN.md §39.285): "a waiting room in a
    health centre is general circulation" -- every ``public`` room, the
    entrance lobby too. Asked by the pieces of a storey's circulation, by the
    access a room gets from a neighbour and by ``adjacency: c``. Not by the
    corridor-only rules, and not by :func:`serves_utility`: no store or plant
    room is reached through a public room (§39.280). Without ``usages`` it is
    :func:`dom.is_circulation`."""
    if dom.is_circulation(v):
        return True
    return (bool(usages) and dom.is_usable(v)
            and usages.get(v.type or "") in _pr.CIRCULATION_USAGES)


def serves_utility(nb: Node, usages: dict[str, str]) -> bool:
    """Can a utility room or a workshop be reached from neighbour ``nb``?

    Owner's ruling, 2026-10-12 (DESIGN.md §39.138): "A utility room can be
    reached from another non sleeping room or from an outside space, as can a
    workshop." So circulation serves it, as it serves every room; so does
    outdoor space that can be stood in; and so does any room of the programme
    that is not a bedroom. A plant room off a store, a store off a kitchen and
    a workshop with a door to the yard are all reached.

    The single definition, for the three places that ask it: the brief's
    ``adjacency: c`` (:func:`check_adjacency`), the leaf's ``access`` factor
    (``Fitness.access``) and the storey's connectivity (:func:`has_circulation`).
    Asked for the usages in ``programme.SERVICE_USAGES``: utility and workshop.
    """
    if dom.is_circulation(nb):
        return True
    if dom.is_outside(nb):
        return dom.is_usable(nb) and satisfies_as_outside(nb)
    return _usage_serves_utility(usages.get(nb.type or "", ""))


def _usage_serves_utility(usage: str) -> bool:
    """Can a room of ``usage`` be passed through to a utility room or a
    workshop? Any room but a bedroom (§39.138) or a public room (§39.280)."""
    return bool(usage) and usage not in ("bedroom", "public")


def satisfies_as_outside(nb: Node) -> bool:
    """True unless ``nb`` is an outside space that cannot be stood in.

    PUBLIC because it is the single definition of "does this neighbour count",
    and the seeders need it too. ``cpsat``'s model and ``operators``'
    greedy/beam room placement each decide the same question while building a
    seed; when they answered it their own way they optimised a relation the
    scorer does not check (homemaker-py-q4t, §39.64), which is the same defect
    ``code_matches_requirement`` was made public to prevent (§39.4) and the same
    shape as §39.63. One copy, imported.

    homemaker-py-k7c (DESIGN.md §39.56/§39.58). A programme asking for
    ``adjacency: [o]`` wants a terrace or a balcony -- somewhere usable. An
    unsupported void above ground floor is a hole, not a space, and eleven
    rooms across the corpus were being credited with outdoor adjacency they
    did not have.

    The owner's ruling, 2026-09-25: "If a room requires adjacency to an outside
    space, this is intended to be a usable outside space, ie. a terrace or
    balcony, a void isn't useful for this -- the void providing outside wall
    for potential window is already accounted for with the crinkliness
    measure." So the wall exposure a void does provide is still credited, once,
    by `quality_uncrinkliness`; this stops it being credited twice.

    Indoor neighbours are unaffected -- `is_usable` is True for every one of
    them -- so this narrows the outside case alone.

    NOTE the two graph builds in `fitness.evaluate`: adjacency runs on
    `graph_base_pre` and wall costing on a separate `graph_base`. Filtering
    here cannot de-cost a wall; an indoor|void wall is still external, which
    `test_indoor_outdoor_wall_is_external` (homemaker-py-w2k) holds.
    """
    return dom.is_usable(nb) if dom.is_outside(nb) else True


def has_adjacency(leaf: Node, target_code: str, G: nx.Graph,
                  colocate_pairs=(), multi_use: bool = False,
                  serves=None, street=None) -> bool:
    """True if ``leaf`` (or its nearest graphed ancestor) has a neighbour whose
    type matches ``^target_code`` (case-insensitive prefix); mirrors
    ``ProgrammeDriven.pm::has_adjacency``.

    Walking up to the nearest graphed ancestor handles merged nodes that no
    longer appear as individual vertices in a post-merge graph. Under
    ``multi_use`` a neighbour's ``leaf_codes()`` (both type and any live
    co_type) are checked, not just its scalar ``type``.

    ``serves``, if given, is asked of each neighbour as well: one it accepts
    counts whatever its code. That is how a utility room's ``adjacency: c`` is
    met by what :func:`serves_utility` allows.

    ``street``, if given, answers the ``street`` entry (:data:`STREET`) for the
    leaf; without it that entry is never met.
    """
    if target_code.lower() == STREET:
        return bool(street is not None and street(leaf))
    node: Node | None = leaf
    while node is not None and not G.has_node(node):
        node = node.parent
    if node is None:
        return False
    tc = _adjacency_target(target_code)
    for nb in G.neighbors(node):
        if serves is not None and any(
                serves(x) for x in (nb.leaves() if nb.divided else [nb])):
            return True
        if (_codes_match_prefix(leaf_codes(nb, colocate_pairs, multi_use), tc)
                and satisfies_as_outside(nb)):
            return True
        # neighbour might be a merged branch — check its leaves
        for nl in (nb.leaves() if nb.divided else []):
            if (_codes_match_prefix(leaf_codes(nl, colocate_pairs, multi_use), tc)
                    and satisfies_as_outside(nl)):
                return True
    return False


def has_vertical_connection(leaf: Node, target_code: str, lvls: list[Node],
                            colocate_pairs=(), multi_use: bool = False) -> bool:
    """True if any leaf on the level directly below has type matching
    ``^target_code`` (case-insensitive); mirrors
    ``ProgrammeDriven.pm::has_vertical_connection``.

    FAITHFUL STUB — no spatial-overlap check (ProgrammeDriven.pm:399-423 bug).
    See module docstring for the fidelity decision.
    """
    li = _level_index(leaf, lvls)
    if li == 0:
        return False
    below_root = lvls[li - 1]
    tc = _adjacency_target(target_code)
    return any(_codes_match_prefix(leaf_codes(bl, colocate_pairs, multi_use), tc)
               for bl in below_root.leaves())


# --------------------------------------------------------------------------- #
# Space-count detection + failure stacking (ProgrammeDriven.pm:154-215)
# --------------------------------------------------------------------------- #

def leaf_share(leaf: Node, max_share: int) -> int:
    """How many same-code rooms a leaf covers under leaf-sharing (erc.3, §13.3).

    Explicit per-leaf multiplicity: construction stamps ``leaf.share = k`` and
    ``leaf.share_type = code``; this is honoured only while ``leaf.type`` still
    equals ``share_type``, so any retype/undivide silently invalidates a stale
    share (a retyped small leaf cannot claim to cover rooms it does not provide).
    Clamped to ``max_share``. Both the count check and ``quality_size`` read this
    one helper so they always agree on ``k``."""
    if leaf.share > 1 and leaf.share_type == leaf.type:
        return min(max_share, leaf.share)
    return 1


def leaf_codes(leaf: Node, colocate_pairs=(), multi_use: bool = False) -> list[str]:
    """Codes ``leaf`` counts as (homemaker-py-1s3, §26 path b).

    Normally just ``[leaf.type]``. Under ``multi_use``, a leaf carrying a
    ``co_type`` counts as BOTH codes simultaneously — but only while
    ``{type, co_type}`` is still a valid declared co-location pair
    (``colocate_pairs``, from ``programme.derive_colocate_pairs``); a generic
    retype mutation that changes ``leaf.type`` out from under a stale
    ``co_type`` silently drops it, mirroring ``leaf_share``'s type-guard.
    """
    if not leaf.type:
        return []
    if multi_use and leaf.co_type and frozenset((leaf.type, leaf.co_type)) in colocate_pairs:
        return [leaf.type, leaf.co_type]
    return [leaf.type]


def check_space_counts(
    root: Node,
    targets: dict[str, SpaceReq],
    leaf_sharing: bool = False,
    max_share: int = 4,
    multi_use: bool = False,
    colocate_pairs=(),
    room_checks: tuple[str, ...] = ("size", "width", "proportion"),
    token=None,
) -> tuple[list[str], list[str]]:
    """Check design has exactly the required spaces; mirrors
    ``check_space_counts`` in ``ProgrammeDriven.pm:156-215``.

    Returns ``(failures, missing_ids)`` where:
    - ``failures`` is the stacked failure list: per missing instance, 2 base
      failures plus one placeholder for each quality check it would have faced
      (homemaker-py-1i8); also "too many" for excess spaces.

      THIS FUNCTION'S share is fixed, but the CASCADE a missing room pays is
      not, and 1i8's "a FIXED 5, independent of how the programme was spelled"
      described only this producer. `check_adjacency` adds a placeholder per
      DECLARED adjacency and `check_level_constraints` one for a declared
      level, so the true cost is
      ``2 + (room checks asked) + (declared adjacencies) + (1 if a level)``
      -- 5 to 8 lines across the four programmes, i.e. 1/32 to 1/256 (DESIGN.md
      §39.80). §39.37 also moved the floor: retiring room width dropped the
      room-check placeholders from three to two.

      THE OWNER HAS RULED THAT SPREAD CORRECT (2026-09-29): a room declaring
      three neighbours and a fixed storey is more entangled with the rest of the
      design, so omitting it really does do more damage than omitting a room
      with one neighbour and no storey. It is a property of the brief, not an
      artefact of how it was typed. Do not "fix" it into a flat penalty. The
      separate question of whether the BASE magnitude is right is open
      (homemaker-py-3i3) and waits on a corpus at the live objective.
    - ``missing_ids`` is the list of virtual space ids used to suppress false
      adjacency/level/vertical failures for absent spaces.

    With ``leaf_sharing`` (erc.3, DESIGN.md §13.3) presence is counted by
    *coverage* not leaf count: one sufficiently large leaf of a code covers
    ``round(area/target)`` required instances (capped at ``max_share``), so a
    single shared leaf can satisfy several same-code rooms without a missing
    fail. Default OFF reproduces the strict per-leaf count exactly.

    ``token(leaf)``, if given, says a leaf is a TOKEN room and is not counted
    (owner's ruling, 2026-11-18, DESIGN.md §39.249): a room too small or too
    thin to be the room is scored as if it were missing.
    """
    # Count spaces by type (case-sensitive, as in Perl exact-match for unique)
    count: dict[str, list[Node]] = {}
    for lvl in levels(root):
        for leaf in lvl.leaves():
            if token is not None and token(leaf):
                continue
            for code in leaf_codes(leaf, colocate_pairs, multi_use):
                count.setdefault(code, []).append(leaf)

    failures: list[str] = []
    missing: list[str] = []

    for code, req in targets.items():
        # §39.4: skip only Urb's GENERIC structural types. This used to test
        # code[0].lower(), which silently dropped any programme code beginning
        # with c/o/s from the required set -- 14% of harbor-house. Generic types
        # are never declared in ``spaces`` anyway, so this is now a no-op guard
        # kept for intent rather than a filter that discards real requirements.
        if is_generic(code):
            continue

        leaves_of = count.get(code, [])
        if leaf_sharing and req.size > 0:
            # Coverage: sum each leaf's explicit (type-guarded) share multiplicity.
            actual = sum(leaf_share(lf, max_share) for lf in leaves_of)
        else:
            actual = len(leaves_of)
        expected = req.count

        if actual < expected:
            n_missing = expected - actual
            for i in range(1, n_missing + 1):
                mid = code if expected == 1 else f"{code}#{i}"
                # 2 base failures
                failures.append(f"missing required space: {mid}")
                failures.append(f"missing required space: {mid} (critical)")
                missing.append(mid)
                # One placeholder per quality check the missing room WOULD have
                # faced -- always all three (homemaker-py-1i8, DESIGN.md §38.12).
                #
                # These used to be gated on req.has_size/has_width/has_proportion,
                # which record only whether the author TYPED the key in
                # patterns.config, not whether the requirement exists. It always
                # exists: `get_space_params` fills width and proportion from
                # defaults (or derives width from size), so a PRESENT room is
                # checked on all three however its config was spelled --
                # programme-house's `t2` declares `size:` alone and still gets a
                # real width target of 1.633 that it can fail on.
                #
                # So the missing path must mirror the present path. Gating it
                # made one missing room cost 3 fails and another 5, and under
                # `value *= 0.5 ** len(failures)` that is a 4x difference in
                # penalty between two single rooms decided by YAML verbosity --
                # inherited by the tiered comparator, whose primary key n_hard
                # is dominated by these cascades.
                # homemaker-py-s34: the caller supplies which checks a PRESENT
                # room actually faces. §38.12's point is that missing and
                # present rooms must be billed on the same terms; once §39.37
                # stopped asking rooms for a width, billing a missing room for
                # one re-opened exactly that asymmetry.
                for check in room_checks:
                    failures.append(f"missing {mid}: would need {check} check")

        elif actual > expected:
            failures.append(
                f"too many spaces: {code} (found {actual}, expected {expected})"
            )

    return failures, missing


# --------------------------------------------------------------------------- #
# Pre-merge checks
# --------------------------------------------------------------------------- #

def check_adjacency(
    root: Node,
    targets: dict[str, SpaceReq],
    graph_base: list[nx.Graph],
    missing: list[str],
    multi_use: bool = False,
    colocate_pairs=(),
    street=None,
) -> list[str]:
    """Adjacency check failures; mirrors
    ``check_adjacency_requirements`` in ``ProgrammeDriven.pm:218-278``.

    Run on the UNMERGED tree with the pre-merge ``graph_base``. ``street(leaf,
    G)`` answers a ``street`` entry (§39.280).
    """
    lvls = levels(root)
    missing_set = set(missing)
    failures: list[str] = []
    seen: set[tuple] = set()   # dedup per (leaf.id, code, adj_code) like Perl
    usages = {c: r.usage for c, r in targets.items()}

    for code, req in targets.items():
        if not req.adjacency:
            continue
        any_missing = any(m == code or m.startswith(f"{code}#") for m in missing_set)
        # The placeholder charges for the MISSING instance; the PRESENT ones are
        # still checked. This used to `continue` here, so omitting one instance
        # of a code exempted every other instance from the check: maple-court
        # s1 at 07b2058+orth hid six `not adjacent to c` fails by omitting one
        # of twelve `r`, a 6-line price for 6 lines hidden -- and for a code
        # with a large count, omission could pay outright (DESIGN.md §39.84).
        if any_missing:
            for adj_code in req.adjacency:
                failures.append(f"missing {code}: would need adjacency to {adj_code}")

        for lvl in lvls:
            li = lvls.index(lvl)
            for leaf in lvl.leaves():
                if code not in leaf_codes(leaf, colocate_pairs, multi_use):
                    continue
                G = graph_base[li]
                for adj_code in req.adjacency:
                    # The storey is part of the key: a leaf's id is its path
                    # within ITS storey, so without it a cell hid the same
                    # fail on the cell at that path on another storey (5 fails
                    # on 4 of 49 designs, DESIGN.md §39.139).
                    key = (li, leaf.id, *sorted((code, adj_code)))
                    if key in seen:
                        continue
                    seen.add(key)
                    # a public room is circulation (§39.285); a service room
                    # is reached through more than circulation (§39.138)
                    serves = adjacency_serves(req.usage, adj_code, usages)
                    meets = None
                    if street is not None:
                        meets = lambda lf, G=G: street(lf, G)  # noqa: E731
                    if not has_adjacency(leaf, adj_code, G, colocate_pairs, multi_use,
                                         serves=serves, street=meets):
                        failures.append(
                            f"{li}/{leaf.id} ({code}) not adjacent to {adj_code}"
                        )
    return failures


def check_level_constraints(
    root: Node,
    targets: dict[str, SpaceReq],
    missing: list[str],
    multi_use: bool = False,
    colocate_pairs=(),
) -> list[str]:
    """Level constraint failures; mirrors
    ``check_level_constraints`` in ``ProgrammeDriven.pm:319-358``.
    """
    lvls = levels(root)
    missing_set = set(missing)
    failures: list[str] = []

    for code, req in targets.items():
        if req.level is None:
            continue
        any_missing = any(m == code or m.startswith(f"{code}#") for m in missing_set)
        if any_missing:   # placeholder for the missing one; present ones checked (§39.84)
            failures.append(f"missing {code}: would need to be on level {req.level}")

        for lvl in lvls:
            li = lvls.index(lvl)
            for leaf in lvl.leaves():
                if code not in leaf_codes(leaf, colocate_pairs, multi_use):
                    continue
                if li != req.level:
                    failures.append(
                        f"{code} on wrong level (level {li}, expected {req.level})"
                    )
    return failures


def check_vertical_connectivity(
    root: Node,
    targets: dict[str, SpaceReq],
    missing: list[str],
    multi_use: bool = False,
    colocate_pairs=(),
) -> list[str]:
    """Vertical connectivity failures; mirrors
    ``check_vertical_connectivity_requirements`` in ``ProgrammeDriven.pm:360-397``.

    Uses the faithful no-overlap stub; see ``has_vertical_connection``.
    """
    lvls = levels(root)
    missing_set = set(missing)
    failures: list[str] = []

    for code, req in targets.items():
        if req.requires_below is None:
            continue
        any_missing = any(m == code or m.startswith(f"{code}#") for m in missing_set)
        if any_missing:
            failures.append(
                f"missing {code}: would need connection to {req.requires_below} below"
            )   # and the present instances are still checked (§39.84)

        for lvl in lvls:
            for leaf in lvl.leaves():
                if code not in leaf_codes(leaf, colocate_pairs, multi_use):
                    continue
                if not has_vertical_connection(leaf, req.requires_below, lvls,
                                               colocate_pairs, multi_use):
                    failures.append(
                        f"{code} not connected to {req.requires_below} below"
                    )
    return failures


# --------------------------------------------------------------------------- #
# Substrate readiness (DESIGN.md §11.3 Stage 1 objective)
# --------------------------------------------------------------------------- #

STAIR_MIN_AREA = 6.0  # a C leaf must be at least this big to count as a core


def substrate_readiness(
    base_root: Node,
    reqs: dict[str, SpaceReq],
    n_storeys: int,
) -> float:
    """Score in [0,1] of how well a single-storey base can HOST upper floors.

    Stage 1 must optimise the base as a *substrate*, not merely as a ground floor
    (the §4.2 partial-objective / bungalow trap). Two structural proxies from the
    bead:

    - **Reserved core**: a vertically-alignable circulation core must already
      exist, so Stage 2 keeps it rather than carving one from scratch. Full credit
      when at least one base ``C`` leaf is at least ``STAIR_MIN_AREA``; otherwise a
      small floor (0.25) so the term still rewards adding/enlarging a core.
    - **Capacity**: enough divisible base footprint to carve the upper-floor room
      set above. ``min(1, usable_base_area / required_upper_area)`` where the
      reserved core area is excluded from the usable footprint.

    Returns ``core_factor * capacity`` (both in [0,1]).
    """
    # Parallel staged runs (n_workers>1) score children in pool workers, so this
    # parent-process read is never preceded by the score_with_fails clear that
    # normally keeps geometry._cache cold; without this, evicted trees' freed
    # addresses can alias into freshly unpickled ones (homemaker-py-cvw).
    geometry.clear_cache()
    base_lvl = levels(base_root)[0]
    base_leaves = base_lvl.leaves()
    total_base_area = sum(geometry.area(lf) for lf in base_leaves)

    core_leaves = [
        lf for lf in base_leaves
        if lf.type in dom.GENERIC_INDOOR_CIRCULATION and geometry.area(lf) >= STAIR_MIN_AREA
    ]
    core_factor = 1.0 if core_leaves else 0.25
    core_area = max((geometry.area(lf) for lf in core_leaves), default=0.0)

    # Required floor area on storeys >= 1: level-constrained upper rooms plus the
    # expected share of level-free rooms distributed to upper storeys.
    upper_levels = sum(
        req.size * req.count
        for req in reqs.values()
        if req.level is not None and req.level >= 1
    )
    free_area = sum(
        req.size * req.count
        for code, req in reqs.items()
        if not is_generic(code) and req.level is None
    )
    upper_free = free_area * (n_storeys - 1) / n_storeys if n_storeys > 0 else 0.0
    required_upper_area = upper_levels + upper_free

    usable = max(0.0, total_base_area - core_area)
    capacity = 1.0 if required_upper_area <= 0 else min(1.0, usable / required_upper_area)
    return core_factor * capacity
