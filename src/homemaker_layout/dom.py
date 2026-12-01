"""Read/write Urb ``.dom`` YAML into a ``Node`` tree.

A ``.dom`` file is a YAML serialisation of a binary slicing tree (see
``Urb::Quad::Serialise``). The top-level mapping is the *lowest* level's root
quad; each level's root carries an ``above`` mapping pointing at the next storey
up. Only the lowest root carries plot geometry (``node``); all other coordinates
are derived top-down (see :mod:`homemaker.geometry`).

This module owns *structure and I/O only* — no geometry. Linkage fields
(``parent``, ``below``, ``position``) are populated after parsing so the geometry
port can mirror ``Urb::Quad`` exactly, including multi-storey wall-stacking where
an upper quad inherits its coordinates from the matching quad below.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import yaml

# Root-level attributes that live only on a level's root quad.
_ROOT_FLOATS = ("height", "elevation", "wall_inner", "wall_outer")


@dataclass(eq=False)
class Node:
    rotation: int = 0
    division: list[float] | None = None
    type: str | None = None
    left: "Node | None" = None
    right: "Node | None" = None
    above: "Node | None" = None

    # erc.3 leaf-sharing (DESIGN.md §13.3): how many same-code rooms this leaf
    # covers (1 = a normal leaf). ``share_type`` records the type the share was
    # assigned for; the fitness honours ``share`` only while ``type ==
    # share_type``, so any retype/undivide automatically invalidates a stale
    # share without the mutation operators needing to reset it.
    share: int = 1
    share_type: "str | None" = None

    # 1s3 §26 path b (multi-use leaves): a second code this leaf permanently
    # serves alongside ``type``. Construction-time only (no mutation operator
    # sets it); the fitness honours it only while the pair is still a valid
    # declared co-location (``graph.leaf_codes``), so a retyped leaf silently
    # drops a stale ``co_type`` the same way a stale ``share`` is dropped.
    co_type: "str | None" = None

    # level-root only
    node: list[list[float]] | None = None  # working corners (wall-inset)
    node_file: list[list[float]] | None = None  # raw outer corners as read from disk
    perimeter: dict | None = None
    height: float | None = None
    elevation: float | None = None
    wall_inner: float | None = None
    wall_outer: float | None = None
    # format v2 only, lowest root only: free-form provenance (objective stamp,
    # seed, ...). Geometry and scoring never read it; v1 has nowhere to put it.
    meta: dict | None = None

    # NATIVE rectangle-frame trees only (DESIGN.md §39.103/§39.104). A tree is
    # native when its lowest root has a ``plot``: a polygon of any number of
    # vertices, with the frame's first axis beside it. ``geometry`` then draws
    # it by splitting the frame RECTANGLE and cropping each leaf to the plot.
    #
    # The genes are the same two as in a quad tree, read on a rectangle:
    # ``rotation`` picks which side of the node's rectangle the cut starts from
    # (so its axis, and which child is the low one) and ``division[0]`` how far
    # along that side, as a fraction of the rectangle. That is what Urb's quad
    # recursion does when every quad is a rectangle -- so every operator, the
    # genome and the inner loop edit a native tree exactly as they edit a quad
    # one. A v2 file's `cut` / `at` / `low` / `high` are this, written down in
    # the frame's terms (`dom_v2`).
    plot: list[list[float]] | None = None          # lowest root only
    frame_u: list[float] | None = None             # lowest root only
    # A leaf whose rectangle lies wholly outside the plot: it holds no area,
    # is not a room, and takes no part in anything. ``leaves()`` passes over
    # it, so it stays in the tree (the file has it) and out of every loop.
    # Set by ``geometry.mark_voids``.
    void: bool = False

    # runtime linkage (never serialised)
    parent: "Node | None" = field(default=None, repr=False, compare=False)
    below: "Node | None" = field(default=None, repr=False, compare=False)
    position: str = ""  # 'l', 'r', or '' for a level root

    @property
    def divided(self) -> bool:
        return self.division is not None and self.left is not None and self.right is not None

    @property
    def id(self) -> str:
        """Absolute id path within this level, e.g. '' (root), 'l', 'rlr'."""
        parts: list[str] = []
        n: Node | None = self
        while n is not None and n.parent is not None:
            parts.append(n.position)
            n = n.parent
        return "".join(reversed(parts))

    def leaves(self) -> list["Node"]:
        if not self.divided:
            return [] if self.void else [self]
        return self.left.leaves() + self.right.leaves()

    def by_id(self, path: str) -> "Node | None":
        """Walk an id path from this node; None if the path runs off a leaf."""
        n: Node | None = self
        for ch in path:
            if n is None or not n.divided:
                return None
            n = n.left if ch == "l" else n.right
        return n


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def _parse(d: dict) -> Node:
    n = Node()
    n.rotation = int(d.get("rotation") or 0)
    if d.get("type") is not None:
        n.type = str(d["type"])
    if d.get("share") is not None:
        # share is only emitted for leaves where it is live (share>1 and the
        # type still matches), so on read the assigned-for type is this leaf's.
        n.share = int(d["share"])
        n.share_type = n.type
    if d.get("co_type") is not None:
        n.co_type = str(d["co_type"])
    if d.get("node") is not None:
        n.node = [[float(p[0]), float(p[1])] for p in d["node"]]
    if d.get("perimeter") is not None:
        n.perimeter = dict(d["perimeter"])
    for k in _ROOT_FLOATS:
        if d.get(k) is not None:
            setattr(n, k, float(d[k]))
    if d.get("division") is not None:
        n.division = [float(x) for x in d["division"]]
        n.left = _parse(d["l"])
        n.right = _parse(d["r"])
    if d.get("above") is not None:
        n.above = _parse(d["above"])
    return n


def _link_subtree(n: Node, parent: Node | None, position: str) -> None:
    n.parent = parent
    n.position = position
    if n.divided:
        _link_subtree(n.left, n, "l")
        _link_subtree(n.right, n, "r")


def levels(root: Node) -> list[Node]:
    """Level roots, lowest first."""
    out: list[Node] = []
    lvl: Node | None = root
    while lvl is not None:
        out.append(lvl)
        lvl = lvl.above
    return out


def canonicalize_shares(root: Node) -> None:
    """Drop any leaf-share stamp that no longer matches its leaf's current
    type (``share = 1``, ``share_type = None``).

    homemaker-py-r5a: ``_emit`` already treats a leaf's share as live only
    while ``share_type == type`` (a READ-time guard), but a stale stamp left
    on the live tree can be COMMITTED back to life: if something later
    relabels the leaf back to the code its stale ``share_type`` names
    (``collapse_global``'s assignment, ``collapse_superposition``, or an
    ordinary retype mutation restoring an old code), ``share_type == type``
    becomes true again and the leaf resurrects a multiplicity credit for
    area that was never re-verified against it. Calling this before any
    relabelling pass makes the guard an actual invariant instead of a
    per-reader check, so a resurrection can never happen."""
    for lvl in levels(root):
        for leaf in lvl.leaves():
            if leaf.share_type is not None and leaf.share_type != leaf.type:
                leaf.share = 1
                leaf.share_type = None


def link(root: Node) -> None:
    lvls = levels(root)
    for lvl in lvls:
        _link_subtree(lvl, None, "")  # each level root is parent-less
    # Below-inheritance: a node links to the same-id node one level down,
    # if that path exists there (mirrors Urb::Quad::Below via By_Id).
    for i in range(1, len(lvls)):
        below_root = lvls[i - 1]

        def _set(n: Node, below_root: Node = below_root) -> None:
            # always assign: re-linking a structurally mutated tree must CLEAR
            # below-links whose path no longer exists on the storey below
            n.below = below_root.by_id(n.id)
            if n.divided:
                _set(n.left)
                _set(n.right)

        _set(lvls[i])


def load(path: str, native: bool = False) -> Node:
    """Load a ``.dom`` file and return the fully-linked lowest level root.

    ``native`` matters only for a format-v2 file. False (the default) reads it
    into the same quad tree a v1 file makes, which is the tree the search and
    every older tool work on, and refuses what that tree cannot hold. True
    builds a NATIVE tree (see ``Node.cut``): anything v2 can say, scoreable,
    not yet searchable.

    The plot stored on disk is the *outer* boundary; Urb::Dom insets it by
    ``wall_outer`` on load (and offsets back out on save). We mirror that so
    leaf areas match ``urb-fitness.pl``, stashing the raw corners in
    ``node_file`` for byte-perfect plot round-tripping.
    """
    from . import geometry  # local import avoids a module-load cycle

    with open(path) as fh:
        doc = yaml.safe_load(fh)
    if isinstance(doc, dict) and "format" in doc:
        # Format v2 (docs/dom-format-v2.md). A v1 file -- Urb's, and everything
        # this repo wrote before v2 -- has no `format` key; anything that has
        # one is read by the versioned reader, which refuses what it does not
        # know rather than guessing.
        from . import dom_v2

        return dom_v2.from_document(doc, native=native)
    root = _parse(doc)
    link(root)
    if root.wall_outer is None:
        root.wall_outer = 0.25  # Urb::Dom::Wall_Outer default
    if root.wall_inner is None:
        root.wall_inner = 0.08  # Urb::Dom::Wall_Inner default
    if root.node is not None:
        root.node_file = [list(p) for p in root.node]
        root.node = geometry.offset_quad(root.node, -root.wall_outer)
    geometry.clear_cache()  # fresh tree: drop any stale coordinates
    return root


# --------------------------------------------------------------------------- #
# Emit (mirrors Urb::Quad::Serialise; field order kept close for readability)
# --------------------------------------------------------------------------- #
def _emit(n: Node, is_level_root: bool) -> dict:
    d: dict = {}
    if is_level_root and (n.node_file is not None or n.node is not None):
        # write the outer plot boundary Urb expects on disk
        if n.node_file is not None:
            d["node"] = [list(p) for p in n.node_file]
        else:
            from . import geometry

            d["node"] = [list(p) for p in geometry.offset_quad(n.node, n.wall_outer or 0.25)]
    if is_level_root and n.perimeter is not None:
        d["perimeter"] = dict(n.perimeter)
    if n.type and not n.divided:
        d["type"] = n.type
        if n.share > 1 and n.share_type == n.type:  # erc.3: live leaf-share only
            d["share"] = n.share
        if n.co_type:  # 1s3: permanent second-code declaration
            d["co_type"] = n.co_type
    d["rotation"] = n.rotation
    if n.divided:
        d["division"] = list(n.division)
    if is_level_root and n.height is not None:
        d["height"] = n.height
    if is_level_root and n.elevation is not None:
        d["elevation"] = n.elevation
    for k in ("wall_inner", "wall_outer"):
        if is_level_root and getattr(n, k) is not None:
            d[k] = getattr(n, k)
    if n.divided:
        d["l"] = _emit(n.left, False)
        d["r"] = _emit(n.right, False)
    if n.above is not None:
        d["above"] = _emit(n.above, True)
    return d


def dumps(root: Node, version: int = 1) -> str:
    """Serialise ``root``. ``version=1`` is Urb's format and stays the default;
    ``version=2`` is the rectangle frame (docs/dom-format-v2.md), which needs
    orthogonal division on and refuses a design with a skew cut."""
    if version == 2:
        from . import dom_v2

        doc = dom_v2.to_document(root)
    elif version == 1:
        doc = _emit(root, True)
    else:
        raise ValueError(f"cannot write .dom version {version!r}")
    return yaml.safe_dump(doc, default_flow_style=False, sort_keys=False,
                          allow_unicode=True)


def dump(root: Node, path: str, version: int = 1) -> None:
    with open(path, "w") as fh:
        fh.write(dumps(root, version))


# --------------------------------------------------------------------------- #
# Structural predicates (mirrors Urb::Dom::Is_Outside etc.)
# --------------------------------------------------------------------------- #

# homemaker-py-ju3 / DESIGN.md §39.4 — generic structural types vs programme codes.
#
# Urb has exactly three GENERIC structural types (``get_space_types``:
# ``qw/C O S/``) — C circulation, O outside, S sahn (an outside court that also
# serves as circulation, hence a member of both sets). These are the leaves the
# SEARCH creates; they are canonically UPPERCASE and the whole corpus obeys that
# (measured: 154 ``C``, 110 ``O``, 1 ``S``, and not one lowercase generic).
#
# Programme room codes are a different namespace and are canonically lowercase
# (``k1``, ``b1``, ``cr1``, ``of``, and single-character ones like ``r``, ``t``,
# ``m``, ``n``). CASE is therefore the discriminator, not length.
#
# The predicates below used to test ``type[0].lower() in (...)`` — a
# case-insensitive PREFIX match — which silently swept up any programme code
# beginning with c/o/s: ``cr1`` "Common Room with Fireplace" was classified as
# circulation, ``of`` "Staff Office" as outside space. Matching the generic set
# EXACTLY keeps Urb's semantics for the leaves it was written for while leaving
# programme codes alone, so a room may be called anything at all.
#
# NB this is deliberately NOT the same rule as the SEMANTIC prefixes (l/k/b/t):
# those classify PROGRAMME CODES by first letter (``k1`` is a kitchen) and must
# stay prefix-based. Only the generic-type tests are tightened.
#
# ``E`` (escalier) is the fourth, and ours, not Urb's (owner's ruling,
# 2026-10-08, DESIGN.md §39.125): a STAIR. Until then a stair was inferred --
# a ``C`` leaf whose exact path was a ``C`` leaf on every storey -- which read
# a corridor repeated floor over floor as a staircase, and could not see a
# stair that stopped below the top of the building. An ``E`` cell is
# circulation that holds a stair: rooms open off it and it joins corridors
# (on a house the stair is all the circulation there is), so it belongs to
# GENERIC_CIRCULATION and takes every circulation parameter. What makes it a
# stair is the label, and :func:`graph.stack_corners_in_use` then asks for the
# same cell, labelled ``E``, on each storey it climbs through.
GENERIC_STAIR = "E"
GENERIC_INDOOR_CIRCULATION = ("C", "E")
GENERIC_CIRCULATION = ("C", "S", "E")
GENERIC_OUTSIDE = ("O", "S")
GENERIC_TYPES = ("C", "O", "S", "E")


def is_generic(type_: "str | None") -> bool:
    """True for the generic structural types (exactly ``C``/``O``/``S``/``E``)."""
    return type_ in GENERIC_TYPES


def is_outside(n: Node) -> bool:
    """True if n carries a generic outside type (``O``/``S``)."""
    return n.type in GENERIC_OUTSIDE


def _level_root(n: Node) -> Node:
    while n.parent is not None:
        n = n.parent
    return n


def _below_more(n: Node) -> "Node | None":
    """Matching node on level below, walking up to parent if path absent;
    mirrors ``Urb::Quad::Below_More``."""
    lr = _level_root(n)
    if lr.below is None:
        return None
    if n.below is not None:
        return n.below
    if n.parent is None:
        return None
    return _below_more(n.parent)


def _below_leaves(n: Node) -> "list[Node]":
    bm = _below_more(n)
    return bm.leaves() if bm is not None else []


def _above_node(n: Node) -> "Node | None":
    """Matching node on the level above; mirrors ``Urb::Quad::Above``."""
    lr = _level_root(n)
    if lr.above is None:
        return None
    return lr.above.by_id(n.id)


def _above_more(n: Node) -> "Node | None":
    """Matching node on level above, walking up to parent if path absent;
    mirrors ``Urb::Quad::Above_More``."""
    if _level_root(n).above is None:
        return None
    a = _above_node(n)
    if a is not None:
        return a
    if n.parent is None:
        return None
    return _above_more(n.parent)


def _above_leaves(n: Node) -> "list[Node]":
    am = _above_more(n)
    return am.leaves() if am is not None else []


def level_of(n: Node) -> int:
    """Storey index of n (0 = ground); mirrors ``Urb::Quad::Level``
    (= number of levels below n's level root)."""
    lr = _level_root(n)
    i = 0
    while lr.below is not None:
        lr = lr.below
        i += 1
    return i


# A tie in `is_covered`'s majority stays covered: `mutate_divide` cuts at 0.5,
# which halves a rectangular cell exactly, and float area must not decide it.
COVER_TIE = 1e-6


def is_covered(n: Node) -> bool:
    """Is there building over ``n``?

    For an INDOOR cell this is Urb's ``Is_Covered``: any leaf above is indoor,
    i.e. a storey stands over it (the stair rules ask this).

    For an OUTDOOR cell it is the owner's partial-cover rule (DESIGN.md
    §39.268-§39.270): the cell is covered only where something stands over it,
    and counts as covered outside when at least half its area is under indoor
    leaves. Urb's rule called a courtyard covered when any indoor leaf stood
    over any part of it, so a corridor strip across one darkened all of it.
    A cell with only outdoor, or only indoor, leaves over it scores as before.
    """
    above = _above_leaves(n)
    indoor = sum(1 for lf in above if not is_outside(lf))
    if not is_outside(n) or indoor in (0, len(above)):
        return indoor > 0
    from . import geometry

    return geometry.covered_fraction(n) >= 0.5 - COVER_TIE


def is_supported(n: Node) -> bool:
    """All leaves below n are indoor; mirrors ``Urb::Dom::Is_Supported``."""
    bl = _below_leaves(n)
    return bool(bl) and all(not is_outside(lf) for lf in bl)


def is_unsupported(n: Node) -> bool:
    """All leaves below n are outdoor; mirrors ``Urb::Dom::Is_Unsupported``."""
    bl = _below_leaves(n)
    return bool(bl) and all(is_outside(lf) for lf in bl)


def is_usable(n: Node) -> bool:
    """Indoors, or on the ground floor, or supported by building below;
    mirrors ``Urb::Dom::Is_Usable``."""
    if not is_outside(n):
        return True
    if level_of(n) == 0:
        return True
    return is_supported(n)


def is_circulation(n: Node) -> bool:
    """Usable and carrying a generic circulation type (``C``/``S``/``E``).

    Mirrors ``Urb::Dom::Is_Circulation`` for the leaves it was written for; see
    the GENERIC_* note above for why this matches the generic set exactly rather
    than by first-character prefix.
    """
    if not is_usable(n):
        return False
    return n.type in GENERIC_CIRCULATION


# --------------------------------------------------------------------------- #
# Merge_Divided (Urb::Dom::Merge_Divided)
# --------------------------------------------------------------------------- #

def hand_cut_up(n: Node) -> None:
    """Call before removing ``n``'s cut: give the wall's position to the node
    above, so the storey above keeps its wall where it is.

    The node on the storey above, if it is divided, has been drawing THIS
    node's cut: an upper storey inherits a cut wherever the storey below has
    one, and its own stored ratio is ignored meanwhile. Once this node is a
    single cell there is nothing to inherit and that stored ratio takes over --
    a value left from whenever the search last wrote it, a third of a metre
    off at the median (DESIGN.md §39.98). Owner, 2026-10-06: "undividing a cell
    shouldn't undivide cells above by default" -- nor move their walls. Used by
    the scorer's merge (§39.96) and by the operators that remove one cut
    (§39.100); an operator that means to change the storey above does that
    itself.
    """
    above = _above_node(n)
    if above is not None and above.divided:
        drawn = n
        while drawn.below is not None and drawn.below.divided:
            drawn = drawn.below          # this node may be inheriting in turn
        above.division = list(drawn.division)


def _undivide(n: Node, new_type: str) -> None:
    hand_cut_up(n)
    n.division = None
    n.left = None
    n.right = None
    n.type = new_type


def _merge_node(n: Node, allow_sahn: bool, merged: "list[Node] | None" = None) -> None:
    """Post-order recursive merge; mirrors ``Urb::Dom::Merge_Divided``.
    Every node it undivides is appended to ``merged``."""
    if n.divided:
        _merge_node(n.left, allow_sahn, merged)
        _merge_node(n.right, allow_sahn, merged)
    if n.above is not None and n.parent is None:
        _merge_node(n.above, allow_sahn, merged)
    if not n.divided:
        return
    lt = n.left.type or ""
    rt = n.right.type or ""
    l_os = lt in GENERIC_OUTSIDE
    r_os = rt in GENERIC_OUTSIDE
    if not (l_os and r_os):
        return
    l_o = lt == "O"
    r_o = rt == "O"
    # homemaker-py-4e7 (§39.66): the two branches that MINT an `S` honour
    # `allow_sahn` and produce `O` when it is off. Cleaning up afterwards was
    # the alternative and is not available: `Fitness.preprocess_building`'s own
    # docstring says it must run BEFORE this, "because it changes merge
    # outcomes" -- which is exactly why it cannot also be the thing that tidies
    # up after it. So the rule lives here, stated once.
    sahn = "S" if allow_sahn else "O"
    if is_supported(n) and l_o and r_o:
        _undivide(n, "O")
    elif is_supported(n):
        # a supported pair where at least one side is already `S`. Reachable
        # only when sahns exist at all -- or, before 4e7, from an `S` this very
        # function had just minted one level down, which is how one ground-floor
        # merge cascaded into four sahns on health-centre s2.
        _undivide(n, sahn)
    elif is_unsupported(n):
        _undivide(n, "O")
    elif _level_root(n).below is None:   # ground floor: !$self->Level in Perl
        _undivide(n, sahn)
    if merged is not None and not n.divided:
        merged.append(n)


def merge_divided(root: Node, allow_sahn: bool = False) -> "int | None":
    """Merge adjacent outdoor siblings into a single node in-place;
    mirrors ``Urb::Dom::Merge_Divided``.  Re-links the tree afterward so
    ``below`` / ``parent`` / ``position`` fields stay consistent.

    Returns the index of the LOWEST storey on which anything was merged, or
    None if nothing was. Geometry is only ever read downwards -- a storey
    takes its walls from the storeys under it and nothing from those over it --
    so every storey below that index is exactly the storey it was before the
    call, which is what lets the scorer keep the adjacency graphs it has
    already built for them (`homemaker-py-8b2u.11`).

    ``allow_sahn`` (homemaker-py-4e7, §39.66) decides whether a merge may mint
    an ``S``. It defaults to **False**, matching
    ``fitness.CONF_DEFAULTS["allow_sahn_circulation"] = 0`` and every corpus
    programme, so a caller that omits it gets the common case rather than the
    defect: before this, the merge minted sahns unconditionally, *after*
    ``preprocess_building`` had converted them all away, and nothing converted
    them back. Six of the corpus artefacts carried one, health-centre s2 four of
    them.

    That is not a cosmetic label. ``dom.is_circulation`` is True for ``S`` and
    False for ``O``, so a merge-minted sahn joins the circulation graph, is
    counted by the access and connectivity checks, satisfies a neighbouring
    room's ``adjacency: [c]`` (``graph._adjacency_target``), and takes the
    ``uncrinkliness_circulation`` parameter family -- the whole of what
    ``allow_sahn_circulation = 0`` exists to switch off.

    Only ``Fitness`` knows the programme's setting, so only ``Fitness`` passes
    ``True``.
    """
    merged: list[Node] = []
    _merge_node(root, allow_sahn, merged)
    lowest = None
    for n in merged:
        lvl, i = _level_root(n), 0
        while lvl.below is not None:
            lvl, i = lvl.below, i + 1
        lowest = i if lowest is None else min(lowest, i)
    link(root)
    return lowest
