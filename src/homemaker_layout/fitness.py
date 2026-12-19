"""Native port of Urb's programme-driven fitness: leaf quality terms + cost model.

Scope (homemaker-py-gnw): per-leaf quality factors (perpendicular, proportion,
size, width, crinkliness, access), the programme-driven parameter
lookup chain (``get_space_params``), value rates, and the cost denominator
(per-leaf area costs, interior/exterior wall edge costs, boundary costs).
Storey/building checks, staircases, failure stacking and final assembly are
homemaker-py-hgg; corpus-parity validation is homemaker-py-uxz.

Source of truth: ``Urb::Dom::Fitness::{Base,Leaf,Storey,ProgrammeDriven}``.

DESCOPE (DESIGN.md §6, decision 2026-06-12): this ports *simple* crinkliness —
the CIEsky illumination factor is pinned to 1, exactly what Urb computes under
``URB_NO_OCCLUSION=1``.  ``quality_daylight`` is likewise pinned to 1.  Parity
targeted the *flagged* oracle, never stock Urb. The oracle itself is gone
(DESIGN.md §39.21); this is now the only evaluator.

Call ``dom.merge_divided(root)`` and rebuild graphs before ``process_storey``
— storey processing runs on the MERGED tree (two-phase pattern, see graph.py).
"""

from __future__ import annotations

import functools
import itertools
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import networkx as nx
import yaml

from . import dom as dom_mod
from . import geometry
from . import programme as _programme
from .dom import Node

FAIL_THRESHOLD = 0.1  # Urb::Dom::Fitness::Base
# The narrowest cell that can hold a flight at all, a domestic stair's width.
# Narrower than ``stair_width`` but not than this, a cell is still a stair and
# is scored on its fit (owner's ruling 2026-11-07, DESIGN.md §39.211).
MIN_FLIGHT_WIDTH = 0.9
# A stair whose length is over this many times what its flight needs is a
# stair and a corridor in one cell: `stair too long` (owner, §39.237)
STAIR_TOO_LONG = 1.5
_MISSING = object()  # tells an absent config key from one declared null

# Per-leaf quality factors that emit a failure when they drop below
# FAIL_THRESHOLD (evaluate_leaf, in emission order). The graded objective
# (DESIGN.md §11.4) reads each failing factor's value as a continuous proximity
# to satisfaction — it does NOT change the scalar fitness or the fail count, only
# supplies a tie/secondary signal to the outer comparator (driver.py).
_GRADED_FACTORS = ("perpendicular", "proportion", "size", "width",
                   "crinkliness", "access")


def _leaf_grade(factors: dict[str, float]) -> float:
    """Proximity credit for one leaf's *failing* quality factors.

    Each factor below FAIL_THRESHOLD contributes ``f / FAIL_THRESHOLD`` ∈ [0, 1):
    deeper failures score ~0, near-threshold failures score ~1. Summing this over
    all failing factors gives a continuous proximity signal. Passing factors
    contribute nothing — the signal lives entirely in the failing set — and
    structural/binary fails (missing, adjacency, edge-too-long, …) contribute 0,
    so the measure can never reward dropping a required room (§6 preserved).

    Intended as an outer-comparator secondary key, but REJECTED as such (DESIGN.md
    §11.4): within a fixed fail-tier the scalar fitness is not flat, so this added
    no benefit. Kept for reproducibility / possible reuse as a diversity signal.
    """
    g = 0.0
    for name in _GRADED_FACTORS:
        fv = factors.get(name, 1.0)
        if fv < FAIL_THRESHOLD:
            g += fv / FAIL_THRESHOLD
    return g


# --------------------------------------------------------------------------- #
# Hard/soft fail tiering (homemaker-py-2g7.3, DESIGN.md §37)
# --------------------------------------------------------------------------- #
# HARD: the design lacks a required structural provision (a space, a level
# placement, a connectivity path, a stair, weather-tight cover) that no amount
# of ratio-only (shape) optimisation within the CURRENT topology can supply —
# fixing it needs a topology mutation (add/remove/retype/reconnect a node).
# These are graph.py's structural check_* fails plus the count/coverage fails
# fitness.py emits at the storey/building level (stairs, storey limits, public
# access, covered-outside support).
#
# SOFT: a continuous per-leaf/edge shape or quality metric — evaluate_leaf's
# perpendicular/proportion/size/width/crinkliness/access factors, wall/edge
# length caps, stair-fit volume — that the inner-loop ratio solve can, in
# principle, improve without changing the tree. "access" sits here (not with
# graph.py's structural adjacency checks) because it is computed exactly like
# proportion/crinkliness — a per-leaf continuous factor thresholded in
# evaluate_leaf — and _GRADED_FACTORS already groups it with the shape family.
#
# New fail strings MUST be added to one of these tuples — classify_fail_tier
# raises on anything unrecognised rather than silently defaulting a tier
# (homemaker-py-2g7.3 acceptance criteria).
_HARD_FAIL_MARKERS = (
    "missing required space",
    "too many spaces",
    "would need",  # missing-space cascade placeholders (size/width/proportion/
                    # adjacency/level/connection-below checks for an absent space)
    "not adjacent to",
    "on wrong level",
    "not connected to",  # vertical/stair connectivity to the level below
    "not connected",  # level circulation connectivity
    "inaccessible usable space",  # has_circulation disconnected a level (graph.py)
    "no outside space",
    "unsupported covered outside",
    "covered outside above ground",
    "enclosed outside",  # §39.231: a ground-floor carriage arch is not outside space
    "too few stairs",
    "too many stairs",
    "stair too long",  # §39.237: a stair doubling as a corridor, to be split
    "superfluous circulation",  # §39.241: a cell to give to its room or remove
    "superfluous stair",  # §39.243: two stairs too close to be two ways out
    "dead end",  # §39.246: one-direction escape travel over `dead_end_max`
    "stair not central",  # §39.299: a shaft with a much better column to stand in
    "narrow room",  # §39.249: a room longer than `room_aspect_max` x its width
    "storey limit",
    "storey minimum",
    "no outside public access",
)

_SOFT_FAIL_MARKERS = (
    " perpendicular",
    " proportion",
    " size",
    " oversized",       # §39.295 -- a room at 2x its size target or more
    " width",
    " crinkliness",
    " access",
    " shape",           # 8b2u.4/§39.103 -- a cell too far from a rectangle
    "staircase volume",
    "excess internal area",  # m3s/§39.58 -- internal area over `area_cap`
    "corridor too wide",     # §39.241 -- a ratio move narrows it
    "double-loaded corridor",  # srl0/§39.241 -- off unless a programme asks
)


# homemaker-py-2v1 (DESIGN.md §39.8) — the fails that punish severing a level's
# circulation. These are the ONLY counter-pressure against a structural x6 gain:
# deleting a circulation leaf merges it into its sibling, converting corridor
# into habitable area, and value_inside/value_circulation is 300/50.
_CONNECTIVITY_FAIL_MARKERS = ("not connected", "inaccessible usable space")


def is_connectivity_fail(fail: str) -> bool:
    """True for a level-connectivity failure (``level N not connected`` /
    ``N inaccessible usable space``)."""
    return any(m in fail for m in _CONNECTIVITY_FAIL_MARKERS)


def connectivity_weight_for(value_inside: float, value_circulation: float) -> float:
    """Smallest integer weight at which severing circulation is net-NEGATIVE.

    Merging a circulation leaf into a habitable sibling multiplies value by
    ``value_inside / value_circulation`` (x6 at the defaults). One failure costs
    x0.5. So the penalty only outweighs the gain once
    ``0.5**w < value_circulation / value_inside``, i.e.
    ``w > log(vc/vi) / log(0.5)`` — 2.58 at the defaults, hence 3.

    Derived from the value rates rather than hard-coded, so the two stay in step
    if either rate is ever retuned.
    """
    if value_inside <= 0 or value_circulation <= 0:
        return 1.0
    ratio = value_circulation / value_inside
    if ratio >= 1.0:                      # circulation already worth as much
        return 1.0
    return float(math.ceil(math.log(ratio) / math.log(0.5)))


def classify_fail_tier(fail: str) -> str:
    """Return ``"hard"`` or ``"soft"`` for one failure string.

    Checks ``_HARD_FAIL_MARKERS`` before ``_SOFT_FAIL_MARKERS`` so cascade
    placeholders like "missing k1: would need size check" (a missing-space
    consequence, HARD) aren't caught by the generic " size" SOFT marker.
    Raises ``ValueError`` for a fail string matching neither list.
    """
    for marker in _HARD_FAIL_MARKERS:
        if marker in fail:
            return "hard"
    for marker in _SOFT_FAIL_MARKERS:
        if marker in fail:
            return "soft"
    raise ValueError(
        f"unclassified fail string (add a tier marker in fitness.py): {fail!r}"
    )


def tier_counts(fails) -> tuple[int, int]:
    """Return ``(n_hard, n_soft)`` for an iterable of failure strings."""
    n_hard = n_soft = 0
    for f in fails:
        if classify_fail_tier(f) == "hard":
            n_hard += 1
        else:
            n_soft += 1
    return n_hard, n_soft


# Urb::Dom::Fitness::Base $CONF — keep values byte-identical to the Perl
# expressions (5.0/6 etc. evaluate to the same IEEE doubles in both languages).
def _slot_order_key(code: str, prog: dict) -> tuple:
    """Rename-invariant ordering for collapse slots (homemaker-py-s34).

    ``collapse_global`` built its slot list with ``sorted(slot_counts)`` -- by
    code NAME. ``_best_assignment`` keeps the first permutation that reaches the
    maximum (``s > best_score``), so whenever two assignments tie, the winner is
    decided by that column order. Renaming a code therefore changes the
    labelling: renaming harbor-house's `of` to `ao` moved it to the front and
    produced a different collapse of the same tree, one that lost `ef1`
    entirely and gained a third `ao`. §39.4 says a code's spelling must decide
    nothing, and this was the last place it still did.

    So order by what a code IS, not what it is called: every field that makes
    two codes behave differently, with the name itself last and reachable only
    when two specs are identical in every respect -- in which case the two slots
    are interchangeable and the choice cannot affect the result.

    ``adjacency`` is a list of other codes' names, which renaming also rewrites,
    so only its LENGTH is used. Two codes that differ solely in which equally
    many neighbours they want still fall back to the name; that is a narrower
    residue than sorting by name outright, and the spelling-invariance test
    covers the corpus case.
    """
    r = prog.get(code)
    if r is None:
        return (1, (), code)
    return (
        0,
        (
            -1 if r.level is None else r.level,
            r.usage or "",
            float(r.size), float(r.size_sigma),
            float(r.width), float(r.width_sigma),
            float(r.proportion), float(r.proportion_sigma),
            -1.0 if r.crinkliness is None else float(r.crinkliness),
            -1.0 if r.crinkliness_sigma is None else float(r.crinkliness_sigma),
            int(r.count),
            len(r.adjacency or ()),
            r.requires_below is not None,
        ),
        code,
    )


CONF_DEFAULTS: dict = {
    "value_inside": 300.0,
    "value_circulation": 50.0,
    "value_outside": 100.0,
    # homemaker-py-ecx (DESIGN.md §39.19). Was 300.0 -- the same rate as
    # `value_inside`, which made a roof terrace worth as much per square metre
    # as a real internal room, and (after quality, which barely touches an
    # outside leaf) 4.4x as much in practice. The owner's ruling is that a
    # terrace must not be worth more per area than a room.
    #
    # Set to `value_outside`, not to some number that makes an inequality come
    # out: outdoor space is worth the same to an occupant whatever level it sits
    # on, and the real difference between a ground garden and a roof terrace is
    # what it takes to BUILD -- which `cost` already says, `outside` 10.0
    # against `outside_supported` 110.0. Value describes worth, cost describes
    # structure; the level belongs in the second.
    #
    # Owner's ruling 2026-10-07 (DESIGN.md §39.115/§39.116), which overrules
    # the paragraph above on one point: usable space should be worth more than
    # it costs, and "a terrace should be more valuable than garden". At 100.0
    # a terrace was worth LESS than the 110.0 it costs to build -- under water
    # ever since this was lowered from 300.0. 120.0 keeps all three rulings:
    # above its cost, above `value_outside`, and -- the binding one -- a
    # terrace still not worth more per m2 than a room AS REALISED on the
    # corpus, where a terrace keeps 96% of its rate and a room 40% (§39.116:
    # that holds up to about 123). "We will revise when daylight is used to
    # score down the value of outside space" (`homemaker-py-2g5`). Circulation
    # is deliberately outside the rule (50.0 against 200.0): "a building
    # without any circulation has an efficient plan".
    "value_supported": 120.0,
    "storey_limit": 4,
    "storey_minimum": 2,
    # Unread today, and kept deliberately: it is for the daylight/occlusion
    # subsystem descoped at §6 (URB_NO_OCCLUSION) and due back with
    # homemaker-py-2g5. Owner's ruling, §39.36 -- "never fires" has two causes
    # that look identical from the data, dead weight and a missing consumer,
    # and only provenance tells them apart.
    "latitude": 53.3814,
    "door_width": 1.2,
    # homemaker-py-hxi (DESIGN.md §39.25). Was [0.33, 0.15] -- a gaussian on
    # the OUTDOOR FRACTION. Alexander says every level should have accessible
    # outside space; he does not say how much, and the corpus's four declared
    # targets (0.06, 0.15, 0.15, 0.30) have no stated basis and contradict each
    # other -- health-centre was penalised for exceeding 6% while
    # programme-house was penalised for not reaching 30%.
    #
    # `None` disables it. The requirement Alexander actually states is
    # `force_roof_garden`, which fails a level outright when it has no outdoor
    # space at all -- qualitative, per level, no quantity. That check already
    # existed and was switched OFF in every corpus config; §39.25 turns it on
    # and turns this off. The upper side this used to provide is covered by
    # `area_cap`.
    #
    # (§39.25 originally justified this by the minimum-internal-area factor,
    # which it said "bounds non-room space". A FLOOR cannot do that -- only a
    # cap can, and §39.58 found the rule had been a floor all along. The
    # justification is sound now that `area_cap` exists; it was not then.)
    "ratio_outside": None,
    # homemaker-py-m3s (DESIGN.md §39.58). Internal area may exceed the
    # programme's declared room area by at most this factor -- the allowance for
    # walls and circulation. Owner's ruling, 2026-09-25: "no more than 20%".
    # A one-sided gaussian above the cap, sigma 0.15x, so it fails (crosses
    # FAIL_THRESHOLD) above 1.59x the programme. `None` disables it. See the
    # block in `evaluate_building` for why this is a cap and not a floor.
    "area_cap": 1.2,
    # homemaker-py-hxi (DESIGN.md §39.24). Was [0.00, 0.20] -- a gaussian on
    # the circulation FRACTION, targeting zero, applied as a multiplier to the
    # whole building's value (0.013..0.70 across the corpus). `None` disables
    # it, because it double-counts and does so with the wrong curve.
    #
    # The score is `value / cost`, which is already a ratio, so the per-m2
    # economics -- circulation worth 50 against a build cost of 200 -- is
    # already a PROPORTIONAL pressure and not merely an absolute one: adding
    # corridor moves value/cost by an amount that depends on how much of the
    # building is already corridor. A second, super-linear term on the same
    # quantity says the same thing twice, and says it with a curve where twice
    # the corridor is far more than twice as bad (0.10 -> x0.882, 0.20 ->
    # x0.607, 0.40 -> x0.135).
    #
    # Contrast `ratio_outside`, which is KEPT: its target is 0.33, not zero, so
    # it is a genuine two-sided requirement rather than "less is better", and
    # its binding side (do not build too much outdoor space) is not something
    # the economics expresses -- outdoor space is profitable.
    "ratio_circulation": None,
    # PROVENANCE (DESIGN.md §39.16). This is Christopher Alexander, A Pattern
    # Language 159, "Light on Two Sides of Every Room" -- not an arbitrary
    # constant. The factor is evaluated at `1/crink = A/(L*h)`: floor area per
    # metre of ILLUMINATED wall, over storey height. It is NOT room depth, and
    # reading it as depth has caused two published errors -- it equals depth
    # only for a room lit on one side.
    #
    # 5/6 x h = 2.5 m at h=3 is therefore 2.5 m of room depth PER WINDOW WALL:
    # a shallow room (a corridor along an outside wall) may be lit on one side,
    # a deeper one needs a corner or windows on opposite walls. At the fail
    # edge (+2.146 sigma) the allowance is 4.86 m per wall -- so 4.86 m
    # single-aspect, or 9.72 m between two opposite windows.
    #
    # Independently corroborated twice: the gaussian's own FAIL_THRESHOLD
    # crossing and §38.3's frontage bound `L >= A/(1.6202*h)`, derived
    # separately, agree at 1.6202. Of the numbers in this table it is the
    # best-supported, and the last that should be retuned.
    "uncrinkliness": [5.0 / 6, 1.1 / 3],
    "uncrinkliness_circulation": [5.0 / 6, 1.1 / 3],
    # homemaker-py-hxi (DESIGN.md §39.23). Was [0.0, 14.0] -- a gaussian on a
    # corridor's AREA centred on zero, i.e. "the ideal corridor does not exist",
    # which failed any corridor leaf over 30 m2.
    #
    # `None` means no size requirement, because the amount of circulation is
    # already priced twice and better: linearly, by value_circulation = 50
    # against a build cost of 200 (every m2 of corridor is net -150), and at
    # BUILDING level by ratio_circulation, which is where "how much corridor"
    # belongs. A per-leaf gaussian was a third charge on the same thing.
    #
    # It was also the only one of the three that depended on how the corridor
    # happened to be cut up. Twice the corridor is twice as bad and no worse, so
    # one 20 m2 leaf must score as two 10 m2 leaves -- under the gaussian it did
    # not, and splitting a corridor in half more than doubled its value.
    "size_circulation": None,
    "size_inside": [16.0, 3.5],
    "proportion_outside": [1.5, 50],
    # homemaker-py-hxi (DESIGN.md §39.22). Was [1.5, 0.5], which fails a
    # corridor above aspect 2.57 -- at the 1.97 m minimum width the width factor
    # allows, that is a corridor 5.1 m long. A corridor is long and thin by
    # nature, and the longer the building the longer the spine has to be.
    #
    # `None` means NO proportion requirement. What stops a corridor becoming an
    # unpleasant space is crinkliness, not aspect: a long buried corridor has
    # crink == 0 and fails outright, while a long one along a facade scores
    # 0.90 -- which is the right answer for both. Width still holds the
    # narrow side (>= 1.97 m). This used to add "and `edge too long` still caps
    # a single wall"; that check was retired in §39.50, so crinkliness and width
    # now carry the argument alone -- which they do, since neither was doing the
    # work the cap was doing.
    "proportion_circulation": None,
    "proportion_inside": [1.5, 0.5],
    # Owner's ruling (2026-10-04, DESIGN.md §39.87): Alexander's only
    # equivalent pattern is the six-foot balcony (APL 167) -- 1.83 m clear,
    # ~2.3 m allowing for construction -- so full credit from 2.3 m and a fail
    # just below it (~2.19 m). It was [3.0, 0.3], ported unchanged from Urb's
    # Base.pm with no stated provenance: full credit only at 3.0 m, failing
    # below 2.36 m, and a 2.5 m terrace kept only a quarter of its value.
    "width_outside": [2.3, 0.05],
    # Owner's ruling, 2026-10-12 (DESIGN.md §39.139): "any corridor under 1m
    # wide (clear not centres) would be a fail, but the width increases by
    # capacity, so an institution like this would be ok at 1.6m centres."
    # Cells are measured to wall centres and an internal wall is 0.16 m, so
    # 1.0 m clear is 1.16 m here: [1.6, 0.2] gives full marks from 1.6 m and
    # fails under 1.17 m, and the 1.25 m the owner called "ok, but not ideal"
    # keeps a fifth. It was [2.4, 0.2], Urb's, which failed under 1.97 m. A
    # programme with another capacity states its own.
    "width_circulation": [1.6, 0.2],
    # Owner's ruling, 2026-11-17 (DESIGN.md §39.241): an oversized corridor is
    # "something that an architect would flag immediately", though wider than
    # minimum is liked -- wide enough for occasional seating. A `C` cell
    # (not the lobby, not a stair) whose usable width is over this fails
    # `corridor too wide`. `false` turns it off (a `None` falls back to this).
    "width_circulation_max": 3.0,
    # Same ruling: a circulation cell that nothing needs -- no more than one
    # room depends on it for access, and taking it out leaves its storey's
    # circulation in as many pieces as before -- fails `superfluous
    # circulation`. Its one room could take it over. `False` turns it off.
    "superfluous_circulation": True,
    # The LOBBY -- "simply the circulation cell that meets the street with a
    # front door", and "an assembly space" that must be wider than a corridor
    # (same ruling). No figure was given, so it keeps the width every
    # circulation cell was held to before. `Fitness._lobby` says which cell.
    "width_lobby": [2.4, 0.2],
    # Owner's ruling, 2026-10-14 (DESIGN.md §39.143): "a building this size
    # needs two stairs and they need to be separated from each other". How
    # far is the US building code's rule for two exits (IBC 1007.1.1, no
    # sprinklers): at least HALF the building's overall diagonal apart. Two
    # stairs closer than that are one way out, so they count as one towards
    # `staircase_min`. A fraction of the diagonal; it only matters where a
    # brief asks for two or more -- and, since §39.243, wherever there are two.
    "staircase_separation": 0.5,
    # Owner's ruling, 2026-11-17 (§39.243): a second stair closer than
    # `staircase_separation` to another is superfluous. `false` turns it off.
    "superfluous_stair": True,
    # Owner's ruling, 2026-11-17 (DESIGN.md §39.246): one-direction escape
    # travel -- from a room's door in the corridor to a stair core above the
    # ground, or to a street exit on the ground -- may not exceed the UK's
    # 11 m. Each circulation cell with a room door further than this from two
    # directions of escape fails `dead end`. `false` turns it off.
    "dead_end_max": 11.0,
    # Owner's ruling, 2026-12-19 (DESIGN.md §39.299, `homemaker-py-5fje.29`):
    # stairs belong where every room reaches them easily. A shaft fails
    # `stair not central`, once, when moving it to the best column that is
    # circulation on every storey it serves would cut the building's total
    # room-to-nearest-stair walk by more than this ratio
    # (`graph.stairs_not_central`). `false` turns it off.
    "stair_central_max": 1.3,
    # Owner's ruling, 2026-11-18 (DESIGN.md §39.249): "any normal room that
    # isn't a corridor that has an aspect ratio more than 2 is not ideal, but
    # usable and room with a ratio more than 2.5 should be considered bad
    # design". A programme room (not a WC) whose usable aspect is over this,
    # or over its own declared proportion target where that is higher, fails
    # `narrow room`. Per programme: off here, set in a programme's own
    # patterns.config (health-centre first).
    "room_aspect_max": None,
    # Same day: "A token room that is a sliver or too small that can't be
    # fixed by the normal fine tune optimisation is probably not going to
    # blossom into a swan in the future, so it may as well be removed." A
    # programme room under this fraction of its target area, or narrower than
    # `sliver_width`, does not count as the room: it is scored as missing, and
    # `operators.mutate_remove_token` gives its cell away. `false` turns it off.
    "token_fraction": 0.25,
    # Owner's ruling, 2026-12-14 (DESIGN.md §39.295): a room at this multiple
    # of its size target or more fails `oversized` on top of `size`. `false`
    # turns it off.
    "size_oversize_ratio": 2.0,
    # §39.37 (homemaker-py-2f1): `None` means rooms have NO width requirement.
    # A leaf's area, narrowest width and aspect satisfy A = w^2 * r, so any two
    # fix the third: over 532 corpus leaves w^2*aspect/area has median 0.9929
    # and 99.99% of log-area variance is explained by width and aspect alone.
    # Scoring all three was three Gaussians on two degrees of freedom, and where
    # a programme declares all three independently they need not even be
    # mutually satisfiable. Size is the client's brief, proportion is A Pattern
    # Language 191; width had no independent provenance on rooms, and
    # get_space_params already DERIVES an undeclared one as
    # (size/proportion)**0.5.
    #
    # Rooms only. width_circulation and width_outside stay: for those classes
    # size and proportion are deliberately absent (§39.22/§39.23) or inert, so
    # width is the only shape control there -- and it is what catches the
    # degenerate outdoor slivers of homemaker-py-jak.
    #
    # Set a [target, sigma] pair to restore the old behaviour.
    "width_inside": None,
    # Owner's ruling (§39.222): "a sliver room is a fail in a finished
    # design". A room whose usable rectangle is narrower than this fails
    # `width` even though rooms have no width target (§39.37). 0.8 m is the
    # owner's "no use for anything" (§39.204), the width at which the judge
    # called a cell a sliver in round 2 (§39.221). Circulation and outside
    # cells already fail their own width gaussians far above it. 0 turns the
    # check off (None in a programme's config falls back to this default).
    "sliver_width": 0.8,
    # RETIRED (§39.50, homemaker-py-2nr). Null, not absent: §39.22's idiom for
    # "no requirement", which `quality_perpendicular` and `factor_is_asked` both
    # already honour. Retired in the DEFAULTS rather than per programme because
    # the reason is general -- ORTHOGONAL_DIVISION supplies right angles by
    # construction for any plot, not just the four in examples/ -- so a new
    # programme must not silently inherit the question. A programme that wants
    # the factor back sets a sigma here or in its own patterns.config.
    "perpendicular_inside": None,
    "perpendicular_outside": None,
    "allow_sahn_circulation": 0,
    "force_roof_garden": 1,
    # homemaker-py-5fje.5 (DESIGN.md §39.200-§39.201, §39.217): how a building's
    # score is added up. "A0" is today's area-additive
    # `value * building_factor * 0.5**fails / cost`, the default, and the code
    # path under it is the one it always was. "P1" and "P2" are the
    # programme-centric candidates of `experiments/diag_aggregation.py`, moved
    # here unchanged so a search can run under them (`Fitness._aggregate_p`).
    # An EXPERIMENT switch for Phase 3, not a ruling: which one is the
    # objective is the owner's choice after that phase.
    "aggregation": "A0",
    # P arms: the floor on each factor of a room's satisfaction; a missing
    # room votes PHI**2. 1e-3 is "P1"; 1e-20 is Phase 1's "P1u" (unfloored).
    "aggregation_phi": 1e-3,
}

AGGREGATIONS = ("A0", "P1", "P2")

# The run-time switch for the two keys above (homemaker-py-5fje.14), read by
# `load_config` after the config files and before explicit overrides. An
# environment variable, as HOMEMAKER_ORTHOGONAL_DIVISION is, because a search's
# workers start by forkserver on Python 3.14 and inherit the environment but
# not a module global; `homemaker-evolve --aggregation` sets it. It changes the
# objective, so `aggregation_suffix` goes into the objective stamp.
AGGREGATION_ENV = "HOMEMAKER_AGGREGATION"
AGGREGATION_PHI_ENV = "HOMEMAKER_AGGREGATION_PHI"


def aggregation_from_env() -> dict:
    """The aggregation keys the environment sets, validated; ``{}`` if none."""
    ov: dict = {}
    arm = os.environ.get(AGGREGATION_ENV, "").strip()
    if arm:
        if arm not in AGGREGATIONS:
            raise ValueError(f"{AGGREGATION_ENV}={arm!r}: not one of "
                             f"{', '.join(AGGREGATIONS)}")
        ov["aggregation"] = arm
    phi = os.environ.get(AGGREGATION_PHI_ENV, "").strip()
    if phi:
        ov["aggregation_phi"] = float(phi)
    return ov


def aggregation_suffix() -> str:
    """The objective-stamp suffix for the environment's aggregation: ``""``
    for A0, ``+P1`` at the default phi, ``+P1phi1e-20`` otherwise."""
    ov = aggregation_from_env()
    arm = ov.get("aggregation", "A0")
    if arm == "A0":
        return ""
    phi = ov.get("aggregation_phi", CONF_DEFAULTS["aggregation_phi"])
    return f"+{arm}" + ("" if phi == CONF_DEFAULTS["aggregation_phi"] else f"phi{phi:g}")

# Urb::Dom::Fitness::Base $COST
COST_DEFAULTS: dict = {
    "plot": 10.0,
    "outside_covered_supported": 210.0,
    "outside_covered": 110.0,
    "outside_supported": 110.0,
    "outside": 10.0,
    "inside": 200.0,
    "interior_wall": 200.0 / 3,
    "exterior_wall": 100.0,
    "boundary": 50.0 / 3,
    "boundary_wall": 400.0 / 3,
    # §39.229-§39.231 (owner's rulings, homemaker-py-5fje.20): what a storey's
    # outline costs beyond its walls. A roof over indoor area with nothing
    # indoor above it, a ground slab under the ground storey's indoor area,
    # and each corner of each storey's indoor outline at one metre of
    # exterior wall over the storey's height. Before these, corners were
    # free and there was no roof or slab, so the model favoured one storey.
    "roof": 100.0,
    "slab": 75.0,
    "corner": 100.0,
}

_CORNER_SNAP = 0.05   # m: vertices off a straight line by less are seams, not corners


def union_cells(polygons):
    """The union of cells that tile a region, as one shapely geometry, with
    no zero-area ring. Three things go wrong with a plain union of these
    cells, and each is handled (§39.231):

    - GEOS's cascaded union loses area on a few storeys (3 of 874 in the
      corpus, up to 58 m2), so vertices are snapped to a micron grid first,
      after which the area equals the cells' summed area on every storey;
    - two cells meeting along a skew wall can stay a sub-micron apart, which
      the grid does not close, so the union is grown and shrunk by a micron
      (mitred, so a corner stays one vertex rather than an arc);
    - collinear spikes leave rings of no area, which are dropped."""
    import shapely
    from shapely.geometry import MultiPolygon, Polygon
    if not polygons:
        return Polygon()
    u = shapely.union_all(polygons, grid_size=1e-6)
    u = u.buffer(1e-6, join_style=2).buffer(-1e-6, join_style=2)
    parts = []
    for p in getattr(u, "geoms", [u]):
        if p.geom_type != "Polygon" or p.area < 1e-4:
            continue
        holes = [h for h in p.interiors if Polygon(h).area >= 1e-4]
        parts.append(Polygon(p.exterior, holes))
    return parts[0] if len(parts) == 1 else MultiPolygon(parts) if parts else Polygon()


def indoor_outline(lvl):
    """The union of a storey's indoor cells (DESIGN.md §39.231)."""
    from shapely.geometry import Polygon
    return union_cells([Polygon([geometry.coordinate(n, i) for i in range(geometry.n_edges(n))])
                        for n in lvl.leaves() if not dom_mod.is_outside(n)])


def _ring_corners(coords) -> int:
    """Corners of a closed ring (shapely coords, first point repeated): first
    points within ``_CORNER_SNAP`` of the last one kept are merged, then any
    vertex within ``_CORNER_SNAP`` of the line through its neighbours is
    dropped -- the seams between cells along a straight wall -- sweeping
    until a pass drops nothing."""
    pts: list = []
    for q in list(coords)[:-1]:
        if not pts or math.hypot(q[0] - pts[-1][0], q[1] - pts[-1][1]) >= _CORNER_SNAP:
            pts.append(q)
    while len(pts) > 1 and math.hypot(pts[0][0] - pts[-1][0],
                                      pts[0][1] - pts[-1][1]) < _CORNER_SNAP:
        pts.pop()
    while len(pts) > 3:
        kept: list = []
        for i, b in enumerate(pts):
            a = kept[-1] if kept else pts[-1]
            c = pts[(i + 1) % len(pts)]
            ac = math.hypot(c[0] - a[0], c[1] - a[1])
            off = abs((c[0] - a[0]) * (b[1] - a[1]) - (c[1] - a[1]) * (b[0] - a[0])) / ac \
                if ac else 0.0
            if off >= _CORNER_SNAP:
                kept.append(b)
        if len(kept) == len(pts) or len(kept) < 3:
            break
        pts = kept
    return len(pts)

# ProgrammeDriven::default_params ultimate fallbacks
_PARAM_FALLBACKS = {
    "size": [16.0, 3.5],
    "width": [4.0, 1.0],
    "proportion": [1.5, 0.5],
}

_E = 2.718281828  # Urb::Math::gaussian uses this truncated e, not math.e


def _convex_hull(points) -> "list[tuple[float, float]]":
    """Andrew's monotone chain: the hull's vertices, anticlockwise."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list = []
    upper: list = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def gaussian(x: float, a: float, b: float, c: float) -> float:
    """Bit-faithful port of ``Urb::Math::gaussian`` (note the truncated e)."""
    return a * (_E ** (0 - ((x - b) ** 2 / (2 * c * c))))


@functools.lru_cache(maxsize=None)
def _crink_at_fail_threshold(distance: float, sigma: float) -> float:
    """The crinkliness at which the stock gaussian crosses ``FAIL_THRESHOLD``
    on the COMPACT (too-little-exposure) side (homemaker-py-9gj).

    ``quality_uncrinkliness`` evaluates the gaussian at ``x = 1/crink``, so
    solving ``gaussian(x, 1, distance, sigma) == FAIL_THRESHOLD`` for the root
    above ``distance`` and inverting gives the crinkliness below which a leaf
    fails. Uses ``_E`` rather than ``math.e`` so the crossing agrees with the
    truncated constant the gaussian itself is evaluated with.
    """
    d = math.sqrt(2.0 * sigma * sigma
                  * math.log(1.0 / FAIL_THRESHOLD) / math.log(_E))
    return 1.0 / (distance + d)


def _gaussian_product(target_a: float, sigma_a: float,
                      target_b: float, sigma_b: float) -> tuple[float, float]:
    """Precision-weighted combination of two Gaussian (target, sigma) pairs
    (homemaker-py-1s3): the product of two Gaussian curves evaluated at the
    same point is itself proportional to a Gaussian with precisions (1/sigma^2)
    ADDING and target the precision-weighted average — always an INTERMEDIATE
    target (never simply the stricter of the two) with a NARROWER spread than
    either input, unlike a naive max-target/min-sigma combination.

    Used by ``quality_width``/``quality_proportion`` to combine a co-located
    leaf's two codes' shape targets. A/B-measured (DESIGN.md §33) as the best
    of three tried: beats both the naive max-target/min-sigma hack (health-
    centre +24.5% worse) and the max-of-two MIXTURE combination below
    (health-centre +20.4% worse) — this precision-weighted single compromise
    peak was the only one to improve both example programmes."""
    prec_a, prec_b = 1.0 / (sigma_a * sigma_a), 1.0 / (sigma_b * sigma_b)
    prec_c = prec_a + prec_b
    target_c = (target_a * prec_a + target_b * prec_b) / prec_c
    return target_c, (1.0 / prec_c) ** 0.5


def _clipped_gaussian(x: float, target: float, sigma: float, good_side: str) -> float:
    """The 'flat 1.0 once the target is met, gaussian decay short of it' shape
    both ``quality_width`` (wider than target is good) and
    ``quality_proportion`` (squarer/lower aspect than target is good) use.

    Also the building block of a MIXTURE alternative to ``_gaussian_product``
    that was tried and measured worse (homemaker-py-1s3, DESIGN.md §33):
    evaluate this once per served code and combine with ``max()`` instead of
    computing one combined (target, sigma) — the leaf scores well if the
    realised geometry ends up close to EITHER code's target rather than one
    narrow compromise peak, echoing the per-leaf usage collapse §26 path (a)
    uses at the whole-leaf-type level. Appealing in principle (no forced
    compromise) but empirically worse on the tightly-packed health-centre
    programme (+20.4%, vs -13.9% for the precision-weighted product currently
    used) — plausibly because ``max()`` lets a leaf score 1.0 by satisfying
    only the WEAKER of two codes' targets, under-constraining the search."""
    if (good_side == "above" and x > target) or (good_side == "below" and x < target):
        return 1.0
    return gaussian(x, 1.0, target, sigma)


def load_config(directory: str | Path,
                overrides: dict | None = None) -> tuple[dict, dict]:
    """Load (patterns, costs) config for a corpus directory, mirroring
    ``urb-fitness.pl``: project-level ``../<name>.config`` first, then the
    local file's keys override it.

    ``overrides`` (homemaker-py-x3b) are merged into the patterns conf last, so a
    caller can switch on run-level knobs (e.g. ``leaf_sharing``) without editing
    any ``patterns.config`` on disk — keeping the §13.3 example programmes
    reproducible while the CLI/driver drives sharing programmatically."""
    directory = Path(directory)
    conf: dict = {}
    cost: dict = {}
    for target, name in ((conf, "patterns.config"), (cost, "costs.config")):
        for p in (directory.parent / name, directory / name):
            if p.is_file():
                with open(p) as fh:
                    target.update(yaml.safe_load(fh) or {})
    conf.update(aggregation_from_env())
    if overrides:
        conf.update(overrides)
    return conf, cost


@dataclass
class LeafEval:
    level: int
    id: str
    type: str
    area: float
    rate: float
    quality: float
    factors: dict[str, float] = field(default_factory=dict)


@dataclass
class StoreyEval:
    cost: float
    value: float
    leaves: list[LeafEval] = field(default_factory=list)


def _generic_class(n: Node) -> str:
    """Generic-type class of a leaf: ``"c"`` circulation, ``"o"`` outside, or
    ``""`` for a programme room (§39.4).

    Replaces the old ``_t0(leaf)`` first-character dispatch in the quality terms
    and value rate. (``_t0`` itself is gone: the SEMANTIC prefixes it served —
    ``k`` kitchen, ``l`` living, … — became the declared ``usage:`` key in
    §39.7, so no first-character test remains anywhere.) ``S`` (sahn)
    belongs to both generic sets but takes the outside parameter families, so it
    maps to ``"o"`` — exactly as ``get_space_params`` dispatches it.
    """
    if n.type in dom_mod.GENERIC_OUTSIDE:
        return "o"
    if n.type in dom_mod.GENERIC_INDOOR_CIRCULATION:
        return "c"
    return ""


def _height(n: Node) -> float:
    """Floor-to-floor height of n's level; mirrors ``Urb::Quad::Height``."""
    h = dom_mod._level_root(n).height
    return h if h is not None else 3.0


def _perimeter(n: Node) -> dict:
    """Perimeter dict from the lowest level root (``Urb::Quad::Perimeter``)."""
    lr = dom_mod._level_root(n)
    while lr.below is not None:
        lr = lr.below
    return lr.perimeter or {}


class Fitness:
    """Programme-driven leaf quality + cost evaluation.

    ``conf`` is the parsed patterns.config mapping (including ``spaces``);
    ``cost`` the costs.config mapping.  Lookup falls back to the Base.pm
    defaults, as ``Urb::Dom::Fitness::Base::Conf/Cost`` do.
    """

    def __init__(self, conf: dict | None = None, cost: dict | None = None):
        self._conf = conf or {}
        self._cost = cost or {}
        self.spaces: dict = self._conf.get("spaces") or {}
        self._programme_cache: dict | None = None
        self._load_programme(self._conf)
        # erc.3 leaf-sharing (DESIGN.md §13.3): default OFF. When on, a leaf sized
        # to k×target counts as k same-code rooms (count check + size centring).
        self._leaf_sharing = bool(self.conf("leaf_sharing"))
        self._max_share = int(self.conf("leaf_share_max") or 4)
        # 9o5 type superposition (DESIGN.md §13/homemaker-py-9o5): default OFF.
        # When on, interchangeable codes (similar requirements) form equivalence
        # classes; each candidate's fitness re-types (collapses) every superposed
        # leaf to its best in-class usage before scoring, so search optimises the
        # condensed objective directly and the relaxation gap is removed.
        self._superpose = bool(self.conf("superpose"))
        # homemaker-py-qi6 graded circulation-connectivity signal (DESIGN.md §18):
        # default OFF. When on, the graded proximity scalar (want_grade) is the
        # per-level largest-circ-component fraction instead of the §11.4 leaf
        # quality-proximity — a secondary comparator key giving the outer search
        # a gradient the binary "level N not connected" fail lacks. Leaves the
        # scalar fitness and fail count untouched, exactly like §11.4.
        self._conn_grade = bool(self.conf("conn_grade"))
        from .programme import CLASS_CAP as _CLASS_CAP
        self._class_cap = int(self.conf("superpose_class_cap") or _CLASS_CAP)
        self._interchange_classes: list | None = None  # lazily derived
        # homemaker-py-qpk: IN-SEARCH global collapse. Default OFF. When on,
        # collapse_global (the 94g finish-time cell<->room relabel) runs INSIDE
        # _evaluate_full every eval instead of once at the end, so search
        # optimises the collapsed objective directly (mirrors the 9o5 per-eval
        # collapse above, at GLOBAL scope). Carries the 9o5/xi7 landscape-
        # flattening risk amplified to the whole building; gated behind its own
        # A/B (DESIGN.md §17 follow-on, homemaker-py-qpk) — do not default on
        # without a positive result.
        self._collapse_insearch = bool(self.conf("collapse_insearch"))
        adj = self.conf("collapse_insearch_adjacency")
        self._collapse_insearch_adjacency = True if adj is None else bool(adj)
        # Fewer Jacobi passes than the finish-time default (6): a per-eval cost,
        # not a one-shot polish — profile before raising.
        self._collapse_insearch_iters = int(self.conf("collapse_insearch_iters") or 3)
        # homemaker-py-28nc: the collapse credits an adjacency as the scorer
        # does. Off, it reads codes alone, so a public room never counts as
        # `c` (§39.285), a store's `c` is met by circulation only (§39.138)
        # and `street` is never met (§39.280). A SEARCH switch: it moves no
        # score that `homemaker-fitness` writes, because only a search sets
        # `collapse_insearch`. Default OFF until its A/B.
        self._collapse_as_scored = bool(self.conf("collapse_adjacency_as_scored"))
        # homemaker-py-1s3 §26 path b: multi-use leaves as a PERMANENT design
        # goal (no per-eval collapse, unlike superpose above). Default OFF.
        # When on, a leaf carrying a live, valid co_type counts toward BOTH
        # codes' requirements simultaneously (graph.leaf_codes), and its size
        # target combines both codes' area (quality_size).
        self._multi_use = bool(self.conf("multi_use"))
        self._colocate_pairs: list | None = None  # lazily derived
        # homemaker-py-ssz (DESIGN.md §38.1): how quality_uncrinkliness treats a
        # leaf with no daylit wall. "urb" (default) = stock hard 0.0, byte-
        # identical to every prior run. "floor"/"compact_ok"/"exempt_circulation"
        # are the three candidate repairs — see quality_uncrinkliness.
        # homemaker-py-2v1 (§39.8), EXPERIMENTAL: 1.0 (default) is the flat rule,
        # byte-identical to every prior run. "auto" derives the smallest weight
        # that makes severing circulation net-negative; a number sets it explicitly.
        cw = self.conf("connectivity_weight")
        if cw is None:
            self._connectivity_weight = 1.0
        elif isinstance(cw, str) and cw.lower() == "auto":
            self._connectivity_weight = connectivity_weight_for(
                float(self.conf("value_inside")),
                float(self.conf("value_circulation")))
        else:
            self._connectivity_weight = float(cw)
        # Double-loaded corridors (`homemaker-py-srl0`, §39.188; owner's ruling
        # §39.241 turns it on for the health centre). They must be FAILS: the
        # comparator ranks (-n_fails, score), so a score factor would only
        # break ties (§39.172). `double_loaded_fails` is k per corridor;
        # `double_loaded_metres` is instead one per that many metres of it.
        self._double_loaded_fails = int(self.conf("double_loaded_fails") or 0)
        self._double_loaded_metres = float(self.conf("double_loaded_metres") or 0.0)
        self._crinkliness_mode = str(self.conf("crinkliness_mode") or "urb")
        if self._crinkliness_mode not in (
                "urb", "floor", "compact_ok", "exempt_circulation"):
            raise ValueError(
                f"unknown crinkliness_mode: {self._crinkliness_mode!r}")
        # The floored value stays BELOW FAIL_THRESHOLD, so a buried leaf still
        # emits its crinkliness failure and the fail count is unchanged — only
        # the value gradient is restored. Raising this above FAIL_THRESHOLD
        # would silently delete a whole fail category.
        self._crinkliness_floor = float(
            self.conf("crinkliness_floor") or 0.01)
        # homemaker-py-9gj (DESIGN.md §39.13): how the FAILING compact tail of
        # the crinkliness gaussian is scaled. "gaussian" (default) is stock,
        # byte-identical to every prior run. "ramp" replaces the tail — and
        # only the tail, only below FAIL_THRESHOLD, only on the compact side —
        # with a straight line in crinkliness, because the stock exponent grows
        # like 1/crink^2 and underflows the whole tail to a numerically
        # indistinguishable zero. Nothing at or above FAIL_THRESHOLD moves, so
        # the fail set is byte-identical either way and no calibration changes.
        self._crinkliness_tail = str(self.conf("crinkliness_tail") or "gaussian")
        if self._crinkliness_tail not in ("gaussian", "ramp"):
            raise ValueError(
                f"unknown crinkliness_tail: {self._crinkliness_tail!r}")
        # homemaker-py-9gj (DESIGN.md §39.14): what the factor rewards ABOVE the
        # fail threshold, orthogonal to `crinkliness_tail` below it.
        # "gaussian" (default) is stock: two-sided, so a room with MORE daylit
        # wall than target is penalised for it. "daylight" clips that side to
        # 1.0 -- daylight is a sufficiency requirement, and the envelope a
        # well-lit room costs is already charged by `exterior_wall` and
        # `boundary_wall` in the cost model, so penalising it again in value
        # bills the same wall twice.
        # homemaker-py-ecx (DESIGN.md §39.18/§39.19): how a leaf's quality
        # factors are combined. "geometric_mean" is now the DEFAULT and
        # "product" is the old stock behaviour, kept for comparison.
        # The geometric mean divides out
        # how many questions the leaf was ASKED, because quality is a product
        # and an outside leaf is exempt from size, crinkliness and access while
        # a room is judged on all three -- so exemption alone buys a higher
        # quality, and quality multiplies the value rate. Fails are emitted per
        # factor inside evaluate_leaf, before any combining, so the fail set
        # cannot move either way.
        #
        # Made default ON with the §39.19 value_supported change, because the
        # owner's ruling -- a terrace must not be worth more per square metre
        # than a real internal room -- needs BOTH. Measured on the corpus:
        # stock 4.39x, rate alone 1.46x, aggregation alone 2.23x, together
        # 98.9 against 132.9 per m2, which is the ruling satisfied.
        self._quality_aggregate = str(
            self.conf("quality_aggregate") or "geometric_mean")
        if self._quality_aggregate not in ("product", "geometric_mean"):
            raise ValueError(
                f"unknown quality_aggregate: {self._quality_aggregate!r}")
        # Owner's ruling, 2026-11-07 (DESIGN.md §39.213): every space occupied
        # and used all the time, circulation and stairs included, must pass
        # Alexander 159, which `crinkliness` instruments; "a room can have
        # more light than needed and this doesn't make it any better, but less
        # light fails the pattern". So "daylight" is the default: 1.0 up to the
        # peak (2.5 m per lit wall at a 3 m ceiling), graded beyond it, failing
        # where the gaussian does (4.86 m). "gaussian" was the default until
        # then, and made the peak a target (§39.212).
        # §38.1's superseded modes were measured under the gaussian and refuse
        # to compose with "daylight", so a mode set without a shape keeps it.
        self._aggregation = str(self.conf("aggregation") or "A0")
        if self._aggregation not in AGGREGATIONS:
            raise ValueError(f"unknown aggregation: {self._aggregation!r} "
                             f"(one of {', '.join(AGGREGATIONS)})")
        self._crinkliness_shape = str(
            self.conf("crinkliness_shape")
            or ("daylight" if self._crinkliness_mode == "urb" else "gaussian"))
        if self._crinkliness_shape not in ("gaussian", "daylight"):
            raise ValueError(
                f"unknown crinkliness_shape: {self._crinkliness_shape!r}")
        if self._crinkliness_shape == "daylight" and self._crinkliness_mode != "urb":
            raise ValueError(
                "crinkliness_shape='daylight' is incompatible with "
                f"crinkliness_mode={self._crinkliness_mode!r} (§38.1's modes are "
                "superseded; use one or the other, not both)")
        if self._crinkliness_tail == "ramp" and self._crinkliness_mode != "urb":
            # Both rewrite the same tail; composing them would give a shape
            # neither was measured under.
            raise ValueError(
                "crinkliness_tail='ramp' is incompatible with "
                f"crinkliness_mode={self._crinkliness_mode!r} (§38.1's modes are "
                "superseded; use one or the other, not both)")

    def usages(self) -> dict[str, str]:
        """``{room code: usage}`` for this programme (homemaker-py-sel).

        Keyed by CODE, never stamped on a leaf: a retype changes the code and
        the usage follows automatically, exactly as size/width/adjacency do.
        Generic ``C``/``O``/``S`` are absent — they are not programme rooms and
        their behaviour comes from the generic type rule (§39.4).
        """
        return {code: req.usage for code, req in (self._programme or {}).items()}

    def usage_of(self, leaf: Node) -> str:
        """Access-requirement class of one leaf, ``""`` for a generic type."""
        req = (self._programme or {}).get(leaf.type)
        return req.usage if req else ""

    def meets_street(self, leaf: Node, G: nx.Graph, root: "Node | None" = None) -> bool:
        """Does this ground-storey cell have a door to the street (the
        ``street`` adjacency entry, owner's ruling, DESIGN.md §39.280)?

        Yes if one of its walls is on a public side of the plot, or if it
        opens onto usable outdoor space that is (a front garden). The same
        two ways in that a corridor has: ``_public_access`` and
        ``_public_access_outside``."""
        if leaf.divided or dom_mod.level_of(leaf) != 0:
            return False
        if root is None:
            root = leaf
            while root.parent is not None:
                root = root.parent
        if self._public_access(leaf, root) is not None:
            return True
        if not G.has_node(leaf):
            return False
        return any(dom_mod.is_outside(nb) and dom_mod.is_usable(nb)
                   and self._public_access(nb, root) is not None
                   for nb in G.neighbors(leaf))

    def front_door(self, leaf: Node, G: nx.Graph, root: "Node | None" = None) -> bool:
        """Is this room the building's way in from the street: a room whose
        brief asks for ``street`` adjacency (§39.280), and has it? Such a room
        meets ``no outside public access`` as a street-side corridor does, and
        the corridor cells beside it are street exits for ``dead end``."""
        from .graph import STREET
        req = (self._programme or {}).get(leaf.type)
        if req is None or not any(str(a).lower() == STREET
                                  for a in req.adjacency):
            return False
        return self.meets_street(leaf, G, root)

    # ------------------------------------------------------------------ #
    # Type superposition + collapse (homemaker-py-9o5)
    # ------------------------------------------------------------------ #

    def interchange_classes(self) -> list:
        """Interchange equivalence classes (size>=2), derived once from the
        programme and cached. Empty list when superposition has nothing to act
        on, in which case the collapse is a no-op and scoring matches baseline."""
        if self._interchange_classes is None:
            from . import programme as _pr
            reqs = self._programme or {}
            self._interchange_classes = (
                _pr.derive_interchange_classes(reqs) if reqs else []
            )
        return self._interchange_classes

    # ------------------------------------------------------------------ #
    # Multi-use leaves (homemaker-py-1s3, §26 path b)
    # ------------------------------------------------------------------ #

    def colocate_pairs(self) -> list:
        """Valid co-location pairs, derived once from the programme and
        cached. Empty list when nothing is declared, in which case
        ``multi_use`` is a no-op and scoring matches baseline."""
        if self._colocate_pairs is None:
            from . import programme as _pr
            reqs = self._programme or {}
            self._colocate_pairs = (
                _pr.derive_colocate_pairs(reqs) if reqs else []
            )
        return self._colocate_pairs

    def _leaf_co_type(self, leaf: Node) -> "str | None":
        """The leaf's live, valid co_type under ``multi_use``, else ``None``."""
        if not self._multi_use or not leaf.co_type or not leaf.type:
            return None
        if frozenset((leaf.type, leaf.co_type)) in self.colocate_pairs():
            return leaf.co_type
        return None

    def _usage_quality(self, leaf: Node, usage: str) -> float:
        """The usage-DEPENDENT part of a leaf's quality (size x width x
        proportion) as if it were typed ``usage``. The remaining factors
        (perpendicular, crinkliness, access) and value rate are usage-invariant
        within a class, so this is the separable per-leaf collapse objective."""
        orig = leaf.type
        orig_share_type = leaf.share_type
        leaf.type = usage
        if usage != orig:
            # homemaker-py-iio: a stale share (share>1, share_type left over
            # from a code this leaf no longer holds) must not spuriously
            # reactivate just because THIS hypothetical usage probe happens to
            # match the old share_type -- graph.leaf_share reads leaf.type,
            # which we have just overridden, so it would otherwise compare the
            # stale share_type against the candidate usage instead of the
            # leaf's real committed type. Only the leaf's OWN current type
            # (usage == orig) may legitimately carry a live share.
            leaf.share_type = None
        try:
            return (
                self.quality_size(leaf)
                * self.quality_width(leaf)
                * self.quality_proportion(leaf)
            )
        finally:
            leaf.type = orig
            leaf.share_type = orig_share_type

    def _best_assignment(self, quality: list[list[float]]) -> list[tuple[int, int]]:
        """Maximum-total-quality matching of ``min(rows, cols)`` leaf->slot
        pairs. Brute-forces <= C! permutations when the smaller side is within
        the class cap (exact and tiny); otherwise solves the equivalent
        linear-sum assignment (Hungarian) — both give the optimum because the
        objective is separable per leaf (§3 cost note)."""
        rows = len(quality)
        cols = len(quality[0]) if rows else 0
        if rows == 0 or cols == 0:
            return []
        if min(rows, cols) <= self._class_cap:
            import itertools
            best: list[tuple[int, int]] = []
            best_score = float("-inf")
            if rows <= cols:
                for sel in itertools.permutations(range(cols), rows):
                    s = sum(quality[r][sel[r]] for r in range(rows))
                    if s > best_score:
                        best_score = s
                        best = [(r, sel[r]) for r in range(rows)]
            else:
                for sel in itertools.permutations(range(rows), cols):
                    s = sum(quality[sel[c]][c] for c in range(cols))
                    if s > best_score:
                        best_score = s
                        best = [(sel[c], c) for c in range(cols)]
            return best
        from scipy.optimize import linear_sum_assignment
        import numpy as np
        ri, ci = linear_sum_assignment(-np.array(quality))
        return list(zip(ri.tolist(), ci.tolist()))

    def collapse_superposition(self, root: Node) -> None:
        """Re-type each superposed leaf to its best in-class usage (the per-eval
        COLLAPSE, homemaker-py-9o5 §1). Runs on the UNMERGED tree before any
        check, so counts/adjacency/quality downstream see the condensed types.

        Per class: SUPPLY = leaves currently typed into the class; DEMAND = the
        class codes expanded by their required counts. The optimal supply->demand
        matching assigns each demand slot to the leaf that fits it best; surplus
        supply leaves keep their type (a genuine over-supply that scoring still
        penalises), unmet demand slots stay absent (a genuine missing room)."""
        classes = self.interchange_classes()
        if not classes:
            return
        prog = self._programme or {}
        by_type: dict[str, list[Node]] = {}
        for lvl in dom_mod.levels(root):
            for leaf in lvl.leaves():
                if leaf.type:
                    by_type.setdefault(leaf.type, []).append(leaf)

        for cls in classes:
            supply = [lf for code in cls for lf in by_type.get(code, [])]
            if not supply:
                continue
            slots: list[str] = []
            for code in sorted(cls):
                cnt = prog[code].count if code in prog else 0
                slots.extend([code] * max(0, cnt))
            if not slots:
                continue
            # Weight each leaf's usage quality by its area: the condensed value is
            # sum(quality * value_rate * area), and value_rate is constant within a
            # class (all in-class codes are inside rooms), so area is the per-leaf
            # weight that makes the matching maximise value, not just mean quality.
            quality = [
                [self._usage_quality(lf, s) * geometry.area(lf) for s in slots]
                for lf in supply
            ]
            for r, c in self._best_assignment(quality):
                supply[r].type = slots[c]

    # Forbidden-pairing penalty for the global collapse cost matrix: large and
    # finite (Hungarian cannot take -inf) yet far below any real value, so the
    # optimal matching never uses a level-mismatched pair unless it is forced.
    _COLLAPSE_FORBID = -1e12
    # Weight of one avoided fail (a satisfied adjacency or a passing
    # size/width/proportion factor) in the collapse objective — far above the
    # continuous quality span (~max area) so fail count dominates and raw
    # quality only breaks ties; far below the forbid penalty so level holds.
    _COLLAPSE_FAIL_W = 1e6

    def _collapse_value(
        self,
        lf: Node,
        code: str,
        lvl: int,
        prog: dict,
        objective: str,
        forbid: float,
        fail_w: float,
    ) -> float:
        """Base (non-adjacency) collapse value of relabelling ``lf`` (on storey
        ``lvl``) to ``code``: the ``_COLLAPSE_FORBID`` penalty on a level
        mismatch, else quality_size*width*proportion*area, plus ``fail_w`` per
        passing factor under the ``"threshold"`` objective. Shared by the
        collapse_global assignment matrix and the 2-opt polish below so both
        score a (leaf, code) pair identically."""
        req = prog[code]
        if req.level is not None and req.level != lvl:
            return forbid
        orig = lf.type
        orig_share_type = lf.share_type
        lf.type = code
        if code != orig:
            # homemaker-py-iio: see _usage_quality -- a stale share/share_type
            # left over from a code this leaf no longer holds must not
            # spuriously reactivate just because this hypothetical candidate
            # code happens to match it (graph.leaf_share reads leaf.type,
            # which is overridden to the candidate here). Only the leaf's own
            # current type (code == orig) may legitimately carry a live share.
            lf.share_type = None
        try:
            qs = self.quality_size(lf)
            qw = self.quality_width(lf)
            qp = self.quality_proportion(lf)
        finally:
            lf.type = orig
            lf.share_type = orig_share_type
        val = qs * qw * qp * geometry.area(lf)
        if objective == "threshold":
            # homemaker-py-s34: count only the factors this leaf is actually
            # ASKED. An exempt factor returns 1.0, which is indistinguishable
            # from a perfect answer, so counting it adds `fail_w` to every
            # candidate for a check the scorer does not perform -- the collapse
            # would then optimise a relation the objective does not contain,
            # which is the §39.5 cpsat._matches drift one level up.
            orig_t, lf.type = lf.type, code
            try:
                asked = (self.factor_is_asked("size", lf),
                         self.factor_is_asked("width", lf),
                         self.factor_is_asked("proportion", lf))
            finally:
                lf.type = orig_t
            passes = (
                (asked[0] and qs >= FAIL_THRESHOLD)
                + (asked[1] and qw >= FAIL_THRESHOLD)
                + (asked[2] and qp >= FAIL_THRESHOLD)
            )
            val += fail_w * passes
        return val

    def _two_opt_adjacency_polish(
        self,
        supply: list[Node],
        levels_of: list[int],
        graphs: list,
        code_adj: dict[str, list[str]],
        prog: dict,
        objective: str,
        forbid: float,
        fail_w: float,
        max_passes: int = 20,
        meets=None,
    ) -> None:
        """homemaker-py-9wi: a local-search pass beyond collapse_global's Jacobi
        adjacency relaxation. Jacobi re-solves a LINEAR assignment each round
        holding neighbours' labels fixed from the previous round -- exact per
        round, but the true objective is quadratic (a satisfied adjacency
        depends on a PAIR of labels), so synchronous Jacobi can plateau short
        of the joint optimum. This adds 2-opt: for every same-level pair of
        supply leaves, try swapping their CURRENT labels and keep the swap
        only if it strictly increases the total reward (own quality/threshold
        value + fail_w per satisfied adjacency) summed over the two leaves and
        every leaf adjacent to either -- the only cells a label swap between
        i and j can change. Repeats to a fixpoint (or ``max_passes``).

        Same-level-only pairing keeps the hard level constraint for free: both
        codes already matched their own leaf's level before the swap, and the
        two leaves share a level, so the swap is valid on both sides. A swap
        is applied only when it is a STRICT improvement, so this can only
        reduce, never increase, the fail count -- monotone by construction,
        like the Hungarian solve it refines."""
        from . import graph as graph_mod

        idx_of_leaf = {id(lf): i for i, lf in enumerate(supply)}

        def reward(idx: int) -> float:
            lf = supply[idx]
            code = lf.type
            val = self._collapse_value(
                lf, code, levels_of[idx], prog, objective, forbid, fail_w
            )
            if val <= forbid:
                return val
            G = graphs[levels_of[idx]]
            sat = sum(1 for ac in code_adj.get(code, ())
                      if (meets(lf, code, ac, G) if meets is not None
                          else graph_mod.has_adjacency(lf, ac, G)))
            return val + fail_w * sat

        def affected(i: int, j: int) -> set[int]:
            aff = {i, j}
            for k in (i, j):
                lf = supply[k]
                G = graphs[levels_of[k]]
                if G.has_node(lf):
                    for nb in G.neighbors(lf):
                        nidx = idx_of_leaf.get(id(nb))
                        if nidx is not None:
                            aff.add(nidx)
            return aff

        by_level: dict[int, list[int]] = {}
        for idx, lvl in enumerate(levels_of):
            by_level.setdefault(lvl, []).append(idx)

        changed = True
        passes = 0
        while changed and passes < max_passes:
            changed = False
            passes += 1
            for idxs in by_level.values():
                for a in range(len(idxs)):
                    for b in range(a + 1, len(idxs)):
                        i, j = idxs[a], idxs[b]
                        ci, cj = supply[i].type, supply[j].type
                        if ci == cj:
                            continue
                        aff = affected(i, j)
                        before = sum(reward(k) for k in aff)
                        supply[i].type, supply[j].type = cj, ci
                        after = sum(reward(k) for k in aff)
                        if after > before + 1e-9:
                            changed = True
                        else:
                            supply[i].type, supply[j].type = ci, cj

    def collapse_global(
        self,
        root: Node,
        adjacency: bool = True,
        objective: str = "threshold",
        preserve_public_access: bool = True,
        iters: int = 6,
        local_search: bool = False,
        local_search_passes: int = 20,
    ) -> None:
        """Finish-time GLOBAL cell->room collapse (homemaker-py-94g): relabel
        every inside-room leaf across the whole building to the required room it
        fits best, via one optimal assignment over the full leaf set — the 9o5
        per-class collapse generalised to N inside leaves <-> M required rooms.

        SUPPLY = leaves whose type is an assignable programme room code; DEMAND =
        every such code expanded by its required count, tagged with its required
        level. Assignable codes EXCLUDE any starting c/o/s: check_space_counts
        (graph.py) skips those as circulation/outside/sahn — including room codes
        that collide with the convention (cr1, st1, st2) — so those leaves form
        the circulation/structure skeleton and must not be relabelled. Surplus
        leaves keep their type (genuine over-supply); unmet demand stays absent
        (genuine missing room).

        HARD LEVEL constraint: a leaf may only take a room whose required level
        matches its storey (a -1e12 forbid penalty), so the collapse never adds a
        wrong-level fail. ADJACENCY (when ``adjacency``): the objective adds a
        bonus for each of a code's required adjacencies satisfied at a leaf given
        the CURRENT labelling. Because geometry is fixed at finish time, each
        leaf's graph neighbours are fixed and only labels move, so the problem is
        a labelling relaxation: warm-started from the evolved labels, each pass is
        a linear assignment over quality + adjacency-bonus computed from the
        previous pass, iterated to a fixpoint (Jacobi/WFC-style). Maximising
        satisfied adjacencies minimises adjacency fails.

        OBJECTIVE selects the per-leaf base value: ``"quality"`` maximises the
        separable continuous fit sum(usage_quality * area) collapse_superposition
        uses; ``"threshold"`` maximises the COUNT of size/width/proportion factors
        that PASS (>= FAIL_THRESHOLD), with continuous fit only as a tiebreak.
        Continuous quality can trade one leaf just over threshold for another just
        under (a fail SHUFFLE); the threshold objective optimises the fail count
        directly. Under both, a satisfied adjacency and a passing factor carry the
        same weight (_COLLAPSE_FAIL_W = one avoided fail), so the collapse
        minimises (adjacency + size/width/proportion) fails jointly.

        LOCAL_SEARCH (homemaker-py-9wi, default False HERE): after the Jacobi
        loop above reaches its fixpoint, run a 2-opt polish
        (_two_opt_adjacency_polish) that tries swapping the labels of every
        same-level pair of supply leaves and keeps a swap only if it strictly
        improves the total reward. Jacobi re-solves a LINEAR assignment each
        round holding neighbours' labels fixed from the previous round, so it
        can plateau short of the true quadratic-assignment optimum (a satisfied
        adjacency depends on a PAIR of labels, not one); 2-opt reaches past that
        plateau. Monotone by construction (only strictly-improving swaps are
        kept) and cheap (<1s on the largest file) as a ONE-SHOT finish-time
        polish — but this method is also called on the UNMERGED tree every
        fitness eval when collapse_insearch (qpk) is on, so the method-level
        default stays False to keep that hot path cheap. A 46-file A/B sweep
        across harbor-house (12) and programme-house (34) found 0 regressions
        and 2 improvements (evolved-anneal-3M.dom 21->19, a82f07068e4408fdd0d5e
        3dc469a8dee.dom 3->2 fails) for the finish-time, one-shot use, so
        homemaker-py-cdl turned it on by default there: homemaker-collapse
        --local-search and homemaker-evolve --collapse-local-search both
        default True and pass it through explicitly.

        PRESERVE_PUBLIC_ACCESS pins the room leaf that solely provides the
        building's street access (an l/k neighbour of a public outside leaf, with
        no circulation fallback) so the collapse cannot drop the building-level
        "no outside public access" check — the one recurring regression the
        per-leaf objective cannot see (it is existential and building-scoped).

        One-shot finish-time pass on a committed layout, not a per-eval re-type."""
        from collections import Counter
        from . import graph as graph_mod

        # Defensive (homemaker-py-cvw): geometry._cache is id()-keyed and only
        # safe when cold or exclusively populated by this tree; a stale entry
        # from a gc'd tree at a recycled address could otherwise alias in.
        geometry.clear_cache()

        # homemaker-py-r5a: drop any stale share/share_type BEFORE this pass
        # relabels anything, so a leaf relabelled back to the code its stale
        # stamp names cannot resurrect a multiplicity credit (see
        # dom.canonicalize_shares).
        dom_mod.canonicalize_shares(root)

        prog = self._programme or {}
        if not prog:
            return
        room_codes = {c for c in prog if not dom_mod.is_generic(c)}
        if not room_codes:
            return
        lvls = dom_mod.levels(root)
        graphs = (
            graph_mod.build_graphs(root, self.conf("door_width") or 1.2)
            if (adjacency or preserve_public_access)
            else None
        )

        pinned = (
            self._public_access_pins(root, graphs, lvls, room_codes)
            if (preserve_public_access and graphs is not None)
            else set()
        )
        supply = [
            lf
            for lvl in lvls
            for lf in lvl.leaves()
            if lf.type in room_codes and id(lf) not in pinned
        ]
        if not supply:
            return
        # Demand = room-code counts, minus one slot per pinned leaf (its instance
        # is already met by the pin, so it must not be demanded of another leaf).
        slot_counts = Counter({c: max(0, prog[c].count) for c in room_codes})
        if pinned:
            for lvl in lvls:
                for lf in lvl.leaves():
                    if id(lf) in pinned and slot_counts.get(lf.type, 0) > 0:
                        slot_counts[lf.type] -= 1
        slots = [c for c in sorted(slot_counts, key=lambda c: _slot_order_key(c, prog))
                 for _ in range(slot_counts[c])]
        if not slots:
            return

        forbid = self._COLLAPSE_FORBID
        fail_w = self._COLLAPSE_FAIL_W
        levels_of = [dom_mod.level_of(lf) for lf in supply]
        # Base per-cell value: forbid on level mismatch, else the separable fit.
        # In "threshold" mode add fail_w per passing size/width/proportion factor
        # so the matching maximises passes first, continuous fit only as tiebreak.
        base: list[list[float]] = [
            [
                self._collapse_value(lf, code, levels_of[i], prog, objective, forbid, fail_w)
                for code in slots
            ]
            for i, lf in enumerate(supply)
        ]

        if not adjacency:
            for r, c in self._best_assignment(base):
                if base[r][c] > forbid:
                    supply[r].type = slots[c]
            return

        # Adjacency relaxation on the pre-merge base graph (built above, fixed
        # geometry). A satisfied adjacency is worth fail_w — one avoided fail,
        # the same unit as a passing factor — so both are minimised jointly.
        code_adj = {code: prog[code].adjacency for code in set(slots)}
        meets = self._collapse_meets(root, prog)

        prev_labels: list[str | None] = None  # type: ignore[assignment]
        for _ in range(max(1, iters)):
            quality = [list(row) for row in base]
            for i, lf in enumerate(supply):
                G = graphs[levels_of[i]]
                for j, code in enumerate(slots):
                    if quality[i][j] <= forbid:
                        continue
                    sat = sum(1 for ac in code_adj[code] if meets(lf, code, ac, G))
                    quality[i][j] += fail_w * sat
            assign = self._best_assignment(quality)
            new_labels: list[str | None] = [lf.type for lf in supply]
            for r, c in assign:
                if quality[r][c] > forbid:
                    new_labels[r] = slots[c]
            # Apply synchronously so the next pass reads the updated neighbours.
            for lf, lab in zip(supply, new_labels):
                lf.type = lab
            if new_labels == prev_labels:
                break
            prev_labels = new_labels

        if local_search:
            self._two_opt_adjacency_polish(
                supply,
                levels_of,
                graphs,
                code_adj,
                prog,
                objective,
                forbid,
                fail_w,
                max_passes=local_search_passes,
                meets=meets,
            )

    def _collapse_meets(self, root: Node, prog: dict):
        """``meets(leaf, code, adj_code, G)``: does ``leaf``, labelled ``code``,
        meet that adjacency entry, as the collapse credits it? Codes alone by
        default; the scorer's own test under ``collapse_adjacency_as_scored``
        (homemaker-py-28nc), through :func:`graph.adjacency_serves` and
        :meth:`meets_street`, the two things :func:`graph.check_adjacency`
        passes to :func:`graph.has_adjacency`."""
        from . import graph as graph_mod

        if not self._collapse_as_scored:
            return lambda lf, code, ac, G: graph_mod.has_adjacency(lf, ac, G)
        usages = self.usages()

        def meets(lf, code, ac, G):
            req = prog.get(code)
            return graph_mod.has_adjacency(
                lf, ac, G,
                serves=graph_mod.adjacency_serves(req.usage if req else None, ac, usages),
                street=lambda x: self.meets_street(x, G, root))
        return meets

    def _public_access_pins(
        self, root: Node, graphs: list, lvls: list, room_codes: set
    ) -> set[int]:
        """id()s of room leaves to hold fixed so the building keeps street access
        across a collapse. If a ground circulation leaf already gives public
        access it is invariant (circulation is never relabelled) — return empty.
        Otherwise, for each outside leaf that provides public access solely via an
        l/k ROOM neighbour (no circulation fallback), pin one such neighbour."""
        for lvl in lvls:
            for lf in lvl.leaves():
                if (
                    lf.type in dom_mod.GENERIC_INDOOR_CIRCULATION
                    and self._public_access(lf, root) is not None
                ):
                    return set()
        pins: set[int] = set()
        for li, lvl in enumerate(lvls):
            G = graphs[li]
            for lf in lvl.leaves():
                if not G.has_node(lf):
                    continue
                if not self._public_access_outside(lf, G, root):
                    continue
                nbs = list(G.neighbors(lf))
                if any(nb.type in dom_mod.GENERIC_INDOOR_CIRCULATION for nb in nbs):
                    continue  # circulation neighbour keeps access invariant
                usages = self.usages()
                for nb in nbs:
                    if usages.get(nb.type) in _programme.SOCIABLE_USAGES:
                        pins.add(id(nb))
                        break
        return pins

    def collapse_finish(self, root: Node, **kw) -> tuple[Node, int, int, bool]:
        """Keep-better finish-time collapse: apply :meth:`collapse_global` to a
        copy and return it only if it does not INCREASE the fail count, else the
        original — a strictly monotone polish (safety belt; collapse_global is
        already monotone on the harbor-house set but not proven so in general).

        Returns ``(tree, base_fails, collapsed_fails, applied)``. Both the input
        and returned trees are UNMERGED — scoring is done on throwaway deepcopies
        because ``score_with_fails`` merges the tree in place.

        homemaker-py-sd3: ``base_fails``/``cand_fails`` are measured with
        ``collapse_insearch`` forced off, regardless of how ``self`` was
        configured. The guard's job is to protect the CANONICAL fail count of
        the written ``.dom`` — what ``homemaker-fitness`` reports on disk with
        no in-search override — not this run's in-search objective. Scoring
        with ``collapse_insearch`` on made the guard vacuous: ``score_with_fails``
        re-applies its own ``collapse_global`` pass before counting fails, so
        ``base_fails`` already reflected an auto-collapsed tree and came out
        equal to ``cand_fails`` regardless of what this method's own explicit
        collapse actually did."""
        import copy

        saved_insearch = self._collapse_insearch
        self._collapse_insearch = False
        try:
            base_fails = len(self.score_with_fails(copy.deepcopy(root))[1])
            cand = copy.deepcopy(root)
            self.collapse_global(cand, **kw)
            cand_fails = len(self.score_with_fails(copy.deepcopy(cand))[1])
        finally:
            self._collapse_insearch = saved_insearch
        if cand_fails <= base_fails:
            return cand, base_fails, cand_fails, True
        return copy.deepcopy(root), base_fails, cand_fails, False

    def conf(self, key: str):
        v = self._conf.get(key)
        if v is not None:
            return v
        return CONF_DEFAULTS.get(key)

    def cost(self, key: str) -> float:
        v = self._cost.get(key)
        if v is not None:
            return v
        return COST_DEFAULTS.get(key, 0.0)

    def preprocess_building(self, root: Node) -> None:
        """Sahn-to-Outside type conversion (``Building.pm::preprocess_building``).
        Run BEFORE graph build and merge_divided — it changes merge outcomes."""
        if self.conf("allow_sahn_circulation"):
            return
        for lvl in dom_mod.levels(root):
            for leaf in lvl.leaves():
                if leaf.type == "S":
                    leaf.type = "O"

    # ------------------------------------------------------------------ #
    # Programme-driven parameter lookup (ProgrammeDriven.pm:29-69)
    # ------------------------------------------------------------------ #

    def _generic_param(self, key: str):
        """``(found, value)`` for a generic C/O/S parameter family.

        ``found`` is False only when the key appears in neither the programme's
        config nor ``CONF_DEFAULTS``; a present key whose value is ``None`` is
        found, and means the requirement has been switched off.
        """
        if key in self._conf:
            return True, self._conf[key]
        if key in CONF_DEFAULTS:
            return True, CONF_DEFAULTS[key]
        return False, None

    def get_space_params(self, code: str, param: str) -> list[float]:
        # §39.4: only the GENERIC types take the circulation/outside parameter
        # families. A programme code is looked up in ``spaces`` regardless of
        # what letter it happens to start with.
        # NB S (sahn) is a member of BOTH generic sets, and the parameter
        # families split it the outside way: the circulation branch is exactly
        # C, and S takes the *_outside params (preserved from the original
        # c0 == "c" / c0 in ("o", "s") dispatch).
        # A generic family key that is PRESENT but null means "no requirement"
        # (size_circulation, proportion_circulation -- §39.22/§39.23), which is
        # a different thing from the key being absent. `conf()` cannot tell
        # them apart, so the tables are consulted directly; returning None here
        # rather than falling through is what stops a corridor silently
        # inheriting a habitable room's 16 m2 size target.
        if code in dom_mod.GENERIC_INDOOR_CIRCULATION:
            found, v = self._generic_param(f"{param}_circulation")
            if found:
                return v
        if code in dom_mod.GENERIC_OUTSIDE:
            found, v = self._generic_param(f"{param}_outside")
            if found:
                return v
        sp = self.spaces.get(code)  # exact-key match, as in Perl
        if sp is not None and param in sp:
            return sp[param]
        if param == "width" and sp is not None:
            # Derive a sane width from size and proportion rather than
            # falling back to width_inside [4.0, 1.0], which is impossible
            # for small programme spaces (e.g. a 3 m² WC).
            size = sp.get("size") or self.conf("size_inside") or _PARAM_FALLBACKS["size"]
            proportion = sp.get("proportion") or self.conf("proportion_inside") or _PARAM_FALLBACKS["proportion"]
            target = (size[0] / proportion[0]) ** 0.5
            sigma = max(0.1, target * size[1] / (2.0 * size[0]))
            return [target, sigma]
        v = self.conf(f"{param}_inside")
        if v is not None:
            return v
        return _PARAM_FALLBACKS.get(param)

    # ------------------------------------------------------------------ #
    # Quality terms (Leaf.pm)
    # ------------------------------------------------------------------ #

    def quality_perpendicular(self, leaf: Node) -> float:
        # `_generic_param`, not `conf`: conf() cannot tell a key that is absent
        # from one that is present and null, and null is exactly how §39.22 says
        # "no requirement". Reading it with conf() would silently fall through to
        # CONF_DEFAULTS and score the leaf anyway.
        _, sigma = self._generic_param(
            "perpendicular_outside" if dom_mod.is_outside(leaf) else "perpendicular_inside"
        )
        if sigma is None:
            # §39.41: no right-angle requirement. Set when the geometry supplies
            # orthogonality by construction (geometry.ORTHOGONAL_DIVISION), which
            # is the point of homemaker-py-32t -- a constraint satisfied
            # structurally needs no Gaussian. The `None` idiom is §39.22/§39.23's.
            return 1.0
        score = 1.0
        for i in range(geometry.n_edges(leaf)):
            # 1.570796: Urb::Dom::Perpendicular hard-codes this, not pi/2
            score *= gaussian(geometry.angle(leaf, i), 1.0, 1.570796, sigma)
        return score

    def quality_proportion(self, leaf: Node) -> float:
        t0 = _generic_class(leaf)
        if t0 in ("o", "s"):
            params = self.conf("proportion_outside")
        elif t0 == "c":
            params = self.conf("proportion_circulation")
            if params is None:
                return 1.0          # no aspect requirement -- §39.22
        else:
            params = self.get_space_params(leaf.type, "proportion")
            co_type = self._leaf_co_type(leaf)
            if co_type:
                # 1s3: A/B-measured (DESIGN.md §33) — the precision-weighted
                # combination (one intermediate, narrower target) beat both
                # the naive max/min hack AND the max-of-two mixture on the
                # health-centre programme; the mixture's permissiveness (any
                # width/aspect satisfying the WEAKER of the two codes scores
                # 1.0) under-constrains the search on tightly-packed
                # programmes even though it is the more appealing model.
                co_params = self.get_space_params(co_type, "proportion")
                params = _gaussian_product(params[0], params[1],
                                           co_params[0], co_params[1])
        aspect = geometry.usable_aspect(leaf)
        return _clipped_gaussian(aspect, params[0], params[1], "below")

    def size_target(self, leaf: Node) -> "tuple[float, float] | None":
        """The ``(target, sigma)`` a leaf's size is scored against, or ``None``
        where size is not asked (outside space; circulation unless
        ``size_circulation`` is set)."""
        t0 = _generic_class(leaf)
        if t0 in ("o", "s"):
            return None
        if t0 == "c":
            params = self.conf("size_circulation")
            if params is None:
                return None         # no size requirement -- §39.23
        else:
            params = self.get_space_params(leaf.type, "size")
        target, sigma = params[0], params[1]
        if t0 != "c" and target > 0:
            k = 1
            if self._leaf_sharing:
                # erc.3: a shared leaf holds k same-code rooms; centre the
                # Gaussian on k×target (k = leaf's explicit, type-guarded
                # share) and scale sigma by k so the *fractional* size
                # tolerance is preserved. An undersize shared leaf now lands
                # a (light) size fail here instead of a (heavy) missing fail
                # in the count check — the §13.3 leak fix.
                from . import graph as _graph
                k = _graph.leaf_share(leaf, self._max_share)
            co_type = None if k > 1 else self._leaf_co_type(leaf)
            if k > 1:
                target, sigma = target * k, sigma * k
            elif co_type:
                # 1s3 §26 path b: a fused leaf's floor area serves BOTH codes'
                # requirements at once — additive, the same operation as
                # leaf-sharing's k×target sum (k identical terms), here with
                # 2 different terms. A leaf never carries both a live share>1
                # and a live co_type (construction never stamps both).
                co_params = self.get_space_params(co_type, "size")
                target, sigma = target + co_params[0], sigma + co_params[1]
        return target, sigma

    def quality_size(self, leaf: Node) -> float:
        ts = self.size_target(leaf)
        if ts is None:
            return 1.0
        return gaussian(geometry.area(leaf), 1.0, ts[0], ts[1])

    def is_oversized(self, leaf: Node) -> bool:
        """Owner's ruling, 2026-12-14 (DESIGN.md §39.295): a programme room at
        ``size_oversize_ratio`` times its size target or more fails
        ``oversized`` as well as ``size`` -- only where it fails ``size``, so a
        programme that declares a tolerance wide enough to pass 2x keeps it,
        and the shape-curve pre-filter (which reads the size window) stays
        exact. Before it, a plant room of 125.6 m^2
        (target 25) carried the same one fail as one of 34 m^2. Every room,
        whatever its usage; circulation and outside space are not asked."""
        ratio = self.conf("size_oversize_ratio")
        if not ratio or _generic_class(leaf) in ("c", "o", "s"):
            return False
        ts = self.size_target(leaf)
        return ts is not None and ts[0] > 0 and geometry.area(leaf) >= ratio * ts[0]

    def _lobby(self, G: nx.Graph) -> "Node | None":
        """The ground storey's lobby: the circulation cell that meets the
        street with the front door (owner, §39.139). ``G`` is that storey's
        graph. A corridor that merely touches the street further along is a
        corridor, so of the ``C`` cells on a street side it is the WIDEST --
        a building needs one front door, and it has a lobby if any of them
        will do. With none on the street, the same among the ``C`` cells
        reached across a front garden. A stair is not a lobby. The answer is
        kept on the graph, which lives exactly as long as it is true."""
        if "lobby" not in G.graph:
            cells = [n for n in G.nodes() if n.type == "C" and not n.divided]
            found = None
            if cells:
                root = cells[0]
                while root.parent is not None:
                    root = root.parent
                front = [n for n in cells if self._public_access(n, root) is not None]
                if not front:
                    front = [n for n in cells if any(
                        self._public_access_outside(nb, G, root)
                        for nb in G.neighbors(n))]
                if front:
                    def key(n):
                        c = geometry.centroid(n)
                        return (geometry.usable_width(n), geometry.area(n),
                                round(c[0], 6), round(c[1], 6))
                    found = max(front, key=key)
            G.graph["lobby"] = found
        return G.graph["lobby"]

    def is_token(self, leaf: Node) -> bool:
        """Is this cell a TOKEN of its room -- under ``token_fraction`` of the
        room's target area, or a sliver (owner's ruling, 2026-11-18, §39.249)?
        A token does not count as the room. Programme rooms only."""
        frac = self.conf("token_fraction")
        req = (self._programme or {}).get(leaf.type)
        if not frac or req is None or leaf.divided:
            return False
        if req.size and geometry.area(leaf) < frac * req.size:
            return True
        return self._room_sliver(leaf)

    def _narrow_room(self, leaf: Node) -> bool:
        """Is this programme room longer than ``room_aspect_max`` times its
        width, or than its own declared proportion target if higher? WCs are
        exempt (owner's ruling, 2026-11-18, §39.249)."""
        limit = self.conf("room_aspect_max")
        req = (self._programme or {}).get(leaf.type)
        if not limit or req is None or req.usage == "toilet":
            return False
        return geometry.usable_aspect(leaf) > max(limit, req.proportion)

    def _room_sliver(self, leaf: Node) -> bool:
        """Is this room cell narrower than ``sliver_width`` (§39.222)? False
        for a node with no geometry, which is what `score_with_fails` asks on
        behalf of a MISSING room: a room that is not built is not a sliver, and
        §38.12 bills a missing room only for what every present room faces."""
        limit = self.conf("sliver_width")
        if not limit or (leaf.parent is None and leaf.below is None
                         and leaf.node is None and leaf.plot is None):
            return False
        return geometry.usable_width(leaf) < limit

    def quality_width(self, leaf: Node, lobby: bool = False) -> float:
        t0 = _generic_class(leaf)
        if (
            t0 in ("o", "s")
            and not dom_mod.is_covered(leaf)
            and not dom_mod.is_supported(leaf)
            and dom_mod.level_of(leaf)
        ):
            return 1.0
        if t0 in ("o", "s"):
            params = self.conf("width_outside")
        elif t0 == "c":
            params = self.conf("width_lobby" if lobby else "width_circulation")
        else:
            if self.conf("width_inside") is None:
                # no room width requirement (§39.37), but a sliver fails, graded
                # by how near it is to passing so a search can still climb out
                # (§39.222: "it might be ok in an intermediate step")
                if self._room_sliver(leaf):
                    return FAIL_THRESHOLD * geometry.usable_width(leaf) / self.conf("sliver_width")
                return 1.0
            params = self.get_space_params(leaf.type, "width")
            co_type = self._leaf_co_type(leaf)
            if co_type:
                # 1s3: precision-weighted, same reasoning as quality_proportion
                # above.
                co_params = self.get_space_params(co_type, "width")
                params = _gaussian_product(params[0], params[1],
                                           co_params[0], co_params[1])
        width = geometry.usable_width(leaf)
        f = _clipped_gaussian(width, params[0], params[1], "above")
        if t0 not in ("o", "s", "c") and self._room_sliver(leaf):
            # a sliver fails whatever room width target is set (§39.222)
            f = min(f, FAIL_THRESHOLD * width / self.conf("sliver_width"))
        return f

    # --- simple crinkliness (URB_NO_OCCLUSION: illumination factor = 1) --- #

    def area_outside(self, leaf: Node, G: nx.Graph, groups: dict) -> float:
        """Illuminated external wall area; ``Urb::Dom::Area_Outside`` with the
        CIEsky illumination factor pinned to 1 (simple crinkliness)."""
        length = 0.0
        for nb in G.neighbors(leaf):
            if not dom_mod.is_outside(nb) or dom_mod.is_covered(nb):
                continue
            # The wall shared with this neighbour, ONCE. Urb looped over every
            # boundary and added the width wherever `Overlap() > 0`, and the
            # port copied it (c01a8a0). Two cells that share a wall usually
            # also both end on a second line, meeting there end to end, where
            # the overlap is zero give or take rounding -- so the same wall was
            # counted twice whenever the rounding fell above zero. 32 of 48
            # committed coldstart scores rested on that, one by 145x
            # (homemaker-py-khgi, DESIGN.md §39.94/§39.95). `G` has this edge
            # only because the pair overlap by a door width somewhere, and its
            # `width` is that overlap; `groups` is no longer consulted.
            length += G[leaf][nb]["width"]
        perimeter = _perimeter(leaf)
        for e in range(geometry.n_edges(leaf)):
            bid = geometry.boundary_id(leaf, e)
            if not geometry.is_external(bid):
                continue
            ptype = (perimeter.get(bid) or "").lower()
            if ptype in ("private", "fortified"):
                continue
            length += geometry.edge_length(leaf, e)
        return length * _height(leaf)

    def crinkliness(self, leaf: Node, G: nx.Graph, groups: dict) -> float:
        area = geometry.area(leaf)
        if not area:
            return 9999999999
        return self.area_outside(leaf, G, groups) / area

    def crinkliness_params(self, leaf: Node) -> "tuple[float, float] | None":
        """``(target, sigma)`` for this leaf's crinkliness, or ``None`` when the
        space declares no minimum-exposure requirement (homemaker-py-ssz).

        The COMPACT side of the crinkliness gaussian is the daylight
        requirement -- too little exposed wall per unit floor -- so a space
        declaring `crinkliness: none` is declaring that it does not need a
        window. There is no separate daylight attribute; see DESIGN.md §38.10.

        Resolution order, mirroring how size/width/proportion resolve:
        a programme space's own declaration wins; a generic circulation leaf
        takes `uncrinkliness_circulation`; everything else takes the global
        `uncrinkliness`.
        """
        req = (self._programme or {}).get(leaf.type)
        if req is not None and req.has_crinkliness:
            if req.crinkliness is None:
                return None
            return req.crinkliness, req.crinkliness_sigma
        key = ("uncrinkliness_circulation" if dom_mod.is_circulation(leaf)
               else "uncrinkliness")
        # An explicit null/`none` in the config means "no minimum-exposure
        # requirement". `conf()` cannot express that -- it collapses None to the
        # default -- so the raw dict is read here, the same way `_optional_pair`
        # tells an absent per-space key from a declared-empty one.
        raw = self._conf.get(key, _MISSING)
        if raw is None or (isinstance(raw, str) and raw.strip().lower() == "none"):
            return None
        params = self.conf(key)
        if params is None:
            return None
        return params[0], params[1]

    def quality_uncrinkliness(self, leaf: Node, G: nx.Graph, groups: dict) -> float:
        if dom_mod.is_outside(leaf) and not dom_mod.is_covered(leaf):
            return 1.0
        params = self.crinkliness_params(leaf)
        crink = self.crinkliness(leaf, G, groups)

        if params is None:
            # No minimum-exposure requirement: this space does not need a
            # window, so being buried -- the fully compact limit -- is not a
            # defect. Over-exposure still is: a crinkly leaf costs envelope
            # whatever it holds. So the factor is CLIPPED on the compact side,
            # never switched off, and the over-exposed side keeps the global
            # bound.
            #
            # ...unless `crinkliness_shape="daylight"`, under which the
            # over-exposed side is not this factor's business at all (the cost
            # model charges that wall). A space with no daylight requirement
            # then has nothing left to be judged on. (§39.14)
            if self._crinkliness_shape == "daylight":
                return 1.0
            if not crink:
                return 1.0
            distance, sigma = self.conf("uncrinkliness")
            if 1 / crink > distance:
                return 1.0
            return gaussian(1 / crink, 1.0, distance, sigma)

        distance, sigma = params

        # homemaker-py-ssz (DESIGN.md §38.1), EXPERIMENTAL, all default OFF --
        # `crinkliness_mode="urb"` reproduces the stock behaviour exactly. These
        # were the first attempt at the problem and are SUPERSEDED by the
        # declared per-space target above (§38.10); they are kept only so the
        # §38.6/§38.8 measurements remain reproducible. Do not build on them.
        mode = self._crinkliness_mode
        if mode == "exempt_circulation" and dom_mod.is_circulation(leaf):
            return 1.0
        one_sided = mode == "compact_ok"

        if not crink:
            if one_sided:
                return 1.0
            return self._crinkliness_floor if mode == "floor" else 0.0

        if self._crinkliness_shape == "daylight" and 1 / crink <= distance:
            # homemaker-py-9gj (DESIGN.md §39.14, corrected by §39.16).
            # `1/crink` is floor area per metre of illuminated wall over storey
            # height -- room depth PER WINDOW WALL, not room depth. The target
            # is Alexander 159, which states a MINIMUM (light on at least two
            # sides), and a two-sided gaussian turns a minimum into a target:
            # 68% of the leaves in this clipped region are lit on two or more
            # sides and are being docked for satisfying the pattern well. Nor
            # should this factor price the surplus envelope -- `edge_cost` and
            # `outside_edge_cost` already bill that wall.
            # Clipping here (rather than at the fail threshold) keeps the
            # factor CONTINUOUS: the graded approach to the daylight limit
            # survives, and no 10x cliff is introduced at the very boundary
            # the fail multiplier already steps on. Note this is the OPPOSITE
            # side from §38.1's `compact_ok`, which forgives being buried.
            return 1.0

        q = gaussian(1 / crink, 1.0, distance, sigma)
        if one_sided and 1 / crink > distance:
            return 1.0
        if mode in ("floor", "compact_ok"):
            return max(q, self._crinkliness_floor)
        if (self._crinkliness_tail == "ramp"
                and q < FAIL_THRESHOLD and 1 / crink > distance):
            # homemaker-py-9gj (DESIGN.md §39.13). The stock exponent is
            # (1/crink - distance)^2 / 2sigma^2, so it grows without bound as
            # exposure falls: measured over the corpus baseline, the failing
            # compact tail spans crink 0.12..0.59 and q 1e-300..1e-1, every
            # value of which is numerically zero beside a passing leaf's ~1.
            # The search therefore cannot rank two layouts that differ only in
            # how exposed their under-lit rooms are. Replacing the tail with a
            # straight line in crink keeps the ordering, makes it
            # representable, is continuous at the threshold, and still sends a
            # fully buried leaf (crink == 0, handled above) to exactly 0.
            return FAIL_THRESHOLD * crink / _crink_at_fail_threshold(distance, sigma)
        return q

    # --- access --- #

    def neighbour_types(self, leaf: Node, G: nx.Graph) -> list[str]:
        return sorted(nb.type or "" for nb in G.neighbors(leaf) if dom_mod.is_usable(nb))

    def access(self, leaf: Node, G: nx.Graph) -> list[str]:
        """Useful circulation/access neighbour types; ``Urb::Dom::Access``."""
        types = self.neighbour_types(leaf, G)
        usages = self.usages()
        # a public room is circulation (§39.285): it serves its neighbours as a
        # corridor does, and is served as a corridor is
        circ = set(dom_mod.GENERIC_CIRCULATION) | {
            c for c, u in usages.items() if u in _programme.CIRCULATION_USAGES}
        if self.usage_of(leaf) == "kitchen":
            # a kitchen is served by circulation OR by a living space (§39.7)
            return [t for t in types
                    if t in circ or usages.get(t) in ("living", "workshop")]
        if dom_mod.is_outside(leaf) or dom_mod.is_circulation(leaf) or (
                self.usage_of(leaf) in _programme.CIRCULATION_USAGES):
            return types
        if self.usage_of(leaf) in _programme.SERVICE_USAGES:
            # circulation, outdoor space or any room but a bedroom (§39.138)
            from . import graph as graph_mod

            return sorted(nb.type or "" for nb in G.neighbors(leaf)
                          if dom_mod.is_usable(nb)
                          and graph_mod.serves_utility(nb, usages))
        return [t for t in types if t in circ]

    # ------------------------------------------------------------------ #
    # Leaf evaluation (Leaf.pm::evaluate_leaf)
    # ------------------------------------------------------------------ #

    def evaluate_leaf(
        self, leaf: Node, G: nx.Graph, level_id: int, groups: dict, fail
    ) -> tuple[float, dict[str, float]]:
        """Return (quality, per-factor dict); appends failures via ``fail``.

        Factor order and fail strings mirror ``evaluate_leaf`` exactly.
        """
        lid = leaf.id
        factors: dict[str, float] = {}
        quality = 1.0

        f = self.quality_perpendicular(leaf)
        if f < FAIL_THRESHOLD:
            fail(f"{level_id}/{lid} perpendicular")
        factors["perpendicular"] = f
        quality *= f

        f = self.quality_proportion(leaf)
        if f < FAIL_THRESHOLD:
            fail(f"{level_id}/{lid} proportion")
        factors["proportion"] = f
        quality *= f
        if self._narrow_room(leaf):
            fail(f"{level_id}/{lid} narrow room")

        f = self.quality_size(leaf)
        if f < FAIL_THRESHOLD:
            fail(f"{level_id}/{lid} size")
            if self.is_oversized(leaf):
                fail(f"{level_id}/{lid} oversized")
        factors["size"] = f
        quality *= f

        f = self.quality_width(
            leaf, lobby=not level_id and leaf.type == "C" and self._lobby(G) is leaf)
        if f < FAIL_THRESHOLD:
            fail(f"{level_id}/{lid} width")
        factors["width"] = f
        quality *= f

        wmax = self.conf("width_circulation_max")
        if (wmax and leaf.type == "C"
                and geometry.usable_width(leaf) > wmax
                and not (not level_id and self._lobby(G) is leaf)):
            fail(f"{level_id}/{lid} corridor too wide")

        f = self.quality_uncrinkliness(leaf, G, groups)
        if f < FAIL_THRESHOLD:
            fail(f"{level_id}/{lid} crinkliness")
        factors["crinkliness"] = f
        quality *= f

        if len(self.access(leaf, G)) > 0:
            f = 1.0
        elif not dom_mod.level_of(leaf) and dom_mod.is_outside(leaf):
            f = 1.0
        else:
            f = 0.01
            fail(f"{level_id}/{lid} access")
        factors["access"] = f
        quality *= f

        if self._quality_aggregate == "geometric_mean":
            quality = self._aggregate_geometric(leaf, factors)

        # Shape multiplies the leaf's quality AFTER the factors above are
        # combined, and joins `factors` only here. It is a condition on the
        # cell rather than a seventh question averaged with the other six:
        # put inside the geometric mean, a factor that is 1.0 for almost every
        # cell would still change the root taken, and so the score of every
        # design, including the ones with no odd cell at all (§39.103).
        f = self.quality_shape(leaf)
        if f < FAIL_THRESHOLD:
            fail(f"{level_id}/{lid} shape")
        factors["shape"] = f
        quality *= f
        return quality, factors

    def quality_shape(self, leaf: Node) -> float:
        """How much of the cell is a usable rectangle (owner's ruling
        2026-10-05, DESIGN.md §39.90): `cells.shape_quality` of the largest
        frame-aligned rectangle that fits, over the cell's area -- full credit
        from 0.85, the fail line at 0.70.

        Rooms, circulation and upper-storey terraces are asked. Ground-level
        outdoor space is exempt ("awkward pentagons that are only good for
        garden space"), and so is outdoor space that is not a terrace at all:
        a void through the building, or anything unsupported.
        """
        from . import cells

        if dom_mod.is_outside(leaf) and (
                not dom_mod.level_of(leaf) or self._is_void(leaf)
                or not dom_mod.is_usable(leaf)):
            return 1.0
        area = geometry.area(leaf)
        if area < cells.EMPTY_AREA:
            return 0.0
        du, dv = geometry.usable_rectangle(leaf)
        return cells.shape_quality(min(1.0, du * dv / area))

    def factor_is_asked(self, name: str, leaf: Node) -> bool:
        """Is this factor a real question for this leaf, or an exemption?

        Exempt factors return exactly 1.0 from their `quality_*` method, which
        is indistinguishable from a leaf that was asked and answered perfectly
        -- so the two cases have to be told apart here.
        `tests/test_fitness_aggregate.py` asserts the invariant this duplication
        rests on: whenever this returns False, the factor really is 1.0.
        """
        if name == "size":
            if _generic_class(leaf) in ("o", "s"):
                return False
            if _generic_class(leaf) == "c":
                # §39.23 removed the corridor size target, but this kept saying
                # the question was asked, so the geometric mean divided by it.
                _, v = self._generic_param("size_circulation")
                return v is not None
            return True
        if name == "proportion":
            if _generic_class(leaf) == "c":
                # §39.22, same omission as size above.
                _, v = self._generic_param("proportion_circulation")
                return v is not None
            if _generic_class(leaf) in ("o", "s"):
                _, v = self._generic_param("proportion_outside")
                return v is not None
            return True
        if name == "perpendicular":
            _, sigma = self._generic_param(
                "perpendicular_outside" if dom_mod.is_outside(leaf)
                else "perpendicular_inside")
            return sigma is not None
        if name == "width":
            # §39.37: a room's width is fixed by its area and aspect, so it is
            # not asked. Circulation and outside still are -- for them size and
            # proportion are absent or inert and width is the only shape control.
            # A room is asked only whether it is a sliver (§39.222), so a
            # room that is not one keeps its five-factor mean.
            if (_generic_class(leaf) not in ("o", "s", "c")
                    and self.conf("width_inside") is None):
                return self._room_sliver(leaf)
            return True
        if name == "crinkliness":
            if dom_mod.is_outside(leaf) and not dom_mod.is_covered(leaf):
                return False                # uncovered outside is lit by definition
            if self.crinkliness_params(leaf) is None:
                # no minimum-exposure requirement; under "daylight" nothing is
                # left to ask, under "gaussian" the over-exposed side still bites
                return self._crinkliness_shape != "daylight"
            return True
        if name == "access":
            return not (not dom_mod.level_of(leaf) and dom_mod.is_outside(leaf))
        return True

    def _aggregate_geometric(self, leaf: Node, factors: dict[str, float]) -> float:
        """Geometric mean over the factors this leaf was actually asked.

        Computed in log space so six factors near zero cannot underflow the
        product before the root is taken. A zero factor stays zero -- a fully
        buried leaf is worth nothing under either aggregation.
        """
        asked = [v for name, v in factors.items()
                 if self.factor_is_asked(name, leaf)]
        if not asked:
            return 1.0
        if any(v <= 0.0 for v in asked):
            return 0.0
        return math.exp(sum(math.log(v) for v in asked) / len(asked))

    # ------------------------------------------------------------------ #
    # Value rates and costs (Leaf.pm:146-251, Storey.pm:122-147)
    # ------------------------------------------------------------------ #

    @staticmethod
    def _is_void(leaf: Node) -> bool:
        """True for an outside leaf that is a hole through the building.

        homemaker-py-v8n (DESIGN.md §39.55/§39.58). Owner's ruling, 2026-09-25:
        "Outside space above outside space has no intrinsic value or cost (other
        than creating window potential for adjacent rooms), the 10/msq cost for
        unsupported outdoor space is a cost for ground floor yard space, ie a
        different kind of unsupported outdoor space, voids above have no costs."

        So: above ground level, nothing indoors beneath it, and nothing built
        over it. Level 0 is excluded deliberately -- that IS the yard the 10/m2
        rate was written for. `is_covered` is excluded deliberately too: an
        unsupported leaf with building over it is a soffit, not a void, it
        already draws its own "unsupported covered outside" fail, and zeroing
        its cost would remove the economic pressure against it while leaving
        the fail in place.

        The window potential the ruling parenthesises is credited elsewhere and
        once, by `quality_uncrinkliness` -- which is also why a void cannot
        satisfy `adjacency: [o]` (homemaker-py-k7c).
        """
        if not dom_mod.is_outside(leaf):
            return False
        if dom_mod.level_of(leaf) == 0:
            return False
        return not dom_mod.is_supported(leaf) and not dom_mod.is_covered(leaf)

    def value_rate(self, leaf: Node) -> float:
        t0 = _generic_class(leaf)
        if t0 in ("o", "s") and dom_mod.level_of(leaf) == 0:
            return self.conf("value_outside")
        if t0 in ("o", "s") and self._is_void(leaf):
            return 0.0                      # v8n: a hole is not a space
        if t0 in ("o", "s"):
            return self.conf("value_supported")
        if t0 == "c":
            return self.conf("value_circulation")
        return self.conf("value_inside")

    def leaf_cost(self, leaf: Node) -> float:
        if dom_mod.is_outside(leaf):
            supported = dom_mod.is_supported(leaf)
            frac = geometry.covered_fraction(leaf)
            if 0.0 < frac < 1.0:
                # Partly covered (§39.270): each part at its own rate, by area.
                covered_rate = self.cost("outside_covered_supported" if supported
                                         else "outside_covered")
                if supported:
                    open_rate = self.cost("outside_supported")
                elif dom_mod.level_of(leaf) == 0:
                    open_rate = self.cost("outside")
                else:
                    open_rate = 0.0         # v8n: a void, nothing built
                return (frac * covered_rate + (1 - frac) * open_rate) * geometry.area(leaf)
            covered = dom_mod.is_covered(leaf)
            if covered and supported:
                rate = self.cost("outside_covered_supported")
            elif covered:
                rate = self.cost("outside_covered")
            elif supported:
                rate = self.cost("outside_supported")
            elif self._is_void(leaf):
                rate = 0.0                  # v8n: nothing is built, nothing is paid
            else:
                rate = self.cost("outside")   # ground-floor yard
        else:
            rate = self.cost("inside")
        return rate * geometry.area(leaf)

    def edge_cost(self, G: nx.Graph, a: Node, b: Node) -> float:
        """Interior/exterior wall cost for one graph edge
        (``Storey.pm::calculate_edge_cost``)."""
        height = _height(a)
        a_out, b_out = dom_mod.is_outside(a), dom_mod.is_outside(b)
        if a_out and b_out:
            rate = 0.0
        elif not a_out and not b_out:
            rate = self.cost("interior_wall")
        else:
            rate = self.cost("exterior_wall")
        return rate * G[a][b]["width"] * height

    def outside_edge_cost(self, leaf: Node) -> float:
        """Plot-boundary cost for a leaf's external edges
        (``Leaf.pm::calculate_outside_edge_cost``)."""
        if self._is_void(leaf):
            return 0.0                      # v8n: no boundary treatment for a hole
        rate = self.cost("boundary") if dom_mod.is_outside(leaf) else self.cost("boundary_wall")
        length = sum(geometry.edge_length(leaf, e)
                     for e in range(geometry.n_edges(leaf))
                     if geometry.is_external(geometry.boundary_id(leaf, e)))
        return rate * length * _height(leaf)

    def plot_cost(self, root: Node) -> float:
        """The 'initial cost' term: plot rate x lowest-root area."""
        return self.cost("plot") * geometry.area(root)

    def envelope_cost(self, lvls: list) -> float:
        """Roof, ground slab and corners, read off each storey's indoor
        outline (DESIGN.md §39.230-§39.231, owner's rulings). None of these is
        a property of one leaf: a roof is indoor area with no indoor area
        above it on the next storey, a corner a vertex of the union of a
        storey's indoor cells. Covered outdoor cells already carry their roof
        in ``outside_covered*``."""
        roof, slab, corner = self.cost("roof"), self.cost("slab"), self.cost("corner")
        if not (roof or slab or corner):
            return 0.0
        outlines, heights = [], []
        for lvl in lvls:
            outlines.append(indoor_outline(lvl))
            heights.append(_height(lvl))
        total = 0.0
        for i, u in enumerate(outlines):
            if u.is_empty:
                continue
            above = outlines[i + 1] if i + 1 < len(outlines) else None
            total += roof * (u.area if above is None or above.is_empty
                             else u.difference(above).area)
            n = sum(_ring_corners(r.coords)
                    for p in getattr(u, "geoms", [u]) if p.geom_type == "Polygon"
                    for r in (p.exterior, *p.interiors))
            total += corner * n * heights[i]
        if outlines:
            total += slab * outlines[0].area
        return total

    def _enclosed_outside(self, leaf: Node, G: nx.Graph) -> bool:
        """A ground-storey outdoor cell with indoor space over it, no outdoor
        neighbour and no open plot side (a party or private side is a wall):
        "not an outside space" (owner's ruling, §39.229). Above the ground
        any covered outdoor cell already fails."""
        if not dom_mod.is_outside(leaf) or not dom_mod.is_covered(leaf):
            return False
        if any(dom_mod.is_outside(nb) for nb in G.neighbors(leaf)):
            return False
        per = _perimeter(leaf)
        for e in range(geometry.n_edges(leaf)):
            bid = geometry.boundary_id(leaf, e)
            if geometry.is_external(bid) and \
                    (per.get(bid) or "").lower() not in ("private", "fortified"):
                return False
        return True

    # ----------------------------------------------------------------------- #
    # Stair geometry (Urb::Misc::Stairs + Urb::Dom::Stair_Fit)
    # ----------------------------------------------------------------------- #

    @staticmethod
    def _risers_number(height: float, max_riser: float) -> int:
        """Number of risers; mirrors ``risers_number`` in ``Urb::Misc::Stairs``."""
        n = height / max_riser
        return n if int(n) == n else 1 + int(n)

    @staticmethod
    def _ideal_going(riser: float) -> float:
        """Ideal going in metres; mirrors ``ideal_going`` in ``Urb::Misc::Stairs``."""
        going = 0.625 - 2 * riser
        if going < 0.22:
            return 0.22
        if int(going * 200) == going * 200:
            return going
        return 0.005 + int(going * 200) / 200

    @staticmethod
    def _three_turn(risers: int, going_a: int) -> int:
        r = int((risers + 1) / 2) - 5 - int(going_a)
        return max(0, r)

    @staticmethod
    def _two_turn(risers: int, going_a: int) -> int:
        if risers % 2 == 1:
            r = int(risers / 2) - 3 - int(going_a / 2)
        else:
            r = int(risers / 2) - 3 - int((going_a + 1) / 2)
        return max(0, r)

    @staticmethod
    def _one_turn(risers: int, going_a: int) -> int:
        r = risers - 4 - int(going_a)
        return max(0, r)

    @staticmethod
    def _zero_turn(risers: int, going_a: int) -> int:
        if going_a + 2 > risers:
            return 0
        return risers - 1

    def _stair_fit(self, leaf: Node, corners: list[int]) -> float:
        """Stair fit for one circulation leaf: how the shaft's length compares
        with the length a stair of this height needs, 1.0 being exact.

        ``Urb::Dom::Stair_Fit`` in its arithmetic. What it measured ALONG is
        not Urb's: that took the edge leaving ``corners[0]`` as the base, which
        was whichever in-use corner had the lowest number -- a property of the
        leaf's ``rotation``, not of the room. Owner's ruling, 2026-10-06
        (§39.95): "we want to fit stairs to cores whichever way is best, so the
        flight can start at any corner and may run clockwise or counter
        clockwise". So every edge is tried as the base with either neighbour as
        the length, and the fit returned is the one the staircase factor likes
        best. ``corners`` now matters only for how MANY there are: that is what
        decides how many turns the stair may take.
        """
        best = None
        for fit in self._stair_fits(leaf, corners):
            key = (self.quality_staircase_volume(fit), -abs(fit - 1.0))
            if best is None or key > best[0]:
                best = (key, fit)
        return best[1]

    def _stair_fits(self, leaf: Node, corners: list[int]) -> list[float]:
        """The fit of every orientation and flight shape `_stair_fit` chooses
        among: each edge as the base, either neighbour as the length, and
        every shape the doors allow that the base can hold.

        Owner's rulings, 2026-11-08 (DESIGN.md §39.216, ``homemaker-py-5fje.12``):

        * **the turn count the doors imply is a maximum, not a requirement.** A
          stair whose doors leave it one corner may turn three times, twice,
          once or not at all, and the best fit wins;
        * **a flight narrows to fit its cell, down to ``MIN_FLIGHT_WIDTH``.** A
          turned shape -- L, U or three turns -- has two flights side by side
          across its base (Urb's model: the corner landing and the far
          landing), so each is ``min(stair_width, base / 2)`` wide, and the
          shape exists only if that is at least 0.9 m. A straight flight is
          ``min(stair_width, base)`` wide; a cell too narrow for it is
          ``_holds_flight``'s to reject. Landings are a flight wide, so a
          narrower flight needs less length.

        Urb's rule put two ``stair_width`` landings across every base, so below
        2.5 m ``going_a`` went negative and the turn functions read a 1.17 m
        cell as a good U-stair. Measuring at a fixed 1.25 m instead, the other
        arm priced, made the owner's 2.29 m programme-house U-stair a missing
        stair."""
        root = dom_mod._level_root(leaf)
        while root.below is not None:
            root = root.below
        max_riser = getattr(root, "stair_riser", None) or 0.21
        width = getattr(root, "stair_width", None) or 1.25

        height = _height(leaf)
        risers = self._risers_number(height, max_riser)
        going = self._ideal_going(height / risers)
        max_turns = {1: 3, 2: 2, 3: 1}.get(len(set(corners)), 0)
        shapes = (self._zero_turn, self._one_turn,
                  self._two_turn, self._three_turn)[:max_turns + 1]

        quad = geometry.quad_corners(leaf)
        sides = [math.dist(quad[i], quad[(i + 1) % 4]) for i in range(4)]
        fits = []
        for edge in range(4):
            base = sides[edge]
            for n_turns, turns in enumerate(shapes):
                # A turned shape has two flights across its base, a straight
                # one a single flight; each narrows to fit, landings with it.
                flight = min(width, base / 2 if n_turns else base)
                if n_turns and flight < MIN_FLIGHT_WIDTH:
                    continue
                going_a = int((base - 2 * flight) / going)
                going_b = turns(risers, going_a)
                for side in (1, 3):                   # the next edge, or the last
                    length = sides[(edge + side) % 4]
                    fits.append(length / (flight * 2 + going * going_b))
        return fits

    # ----------------------------------------------------------------------- #
    # Building-level ratio helpers (Dom.pm:Ratios/Areas/Area_Internal)
    # ----------------------------------------------------------------------- #

    @staticmethod
    def _areas(root: Node) -> tuple[float, dict[str, float]]:
        """Total usable area and per-type area dict; mirrors ``Urb::Dom::Areas``."""
        area_all = 0.0
        areas: dict[str, float] = {}
        for lvl in dom_mod.levels(root):
            for leaf in lvl.leaves():
                if not dom_mod.is_usable(leaf):
                    continue
                a = geometry.area(leaf)
                area_all += a
                t = leaf.type or ""
                areas[t] = areas.get(t, 0.0) + a
        return area_all, areas

    @staticmethod
    def _area_internal(root: Node) -> float:
        """Non-outside area; mirrors ``Urb::Dom::Area_Internal``.

        Counts every non-outside leaf, circulation included -- which is the
        point under `area_cap` (§39.58), where circulation is exactly what the
        cap is there to bound. It was the defect under the old floor, where
        circulation could pay a requirement meant for rooms (§39.54).
        """
        total = 0.0
        for lvl in dom_mod.levels(root):
            for leaf in lvl.leaves():
                if dom_mod.is_outside(leaf):
                    continue
                total += geometry.area(leaf)
        return total

    def _ratios(self, root: Node) -> dict[str, float]:
        """Per-type proportions; mirrors ``Urb::Dom::Ratios``."""
        area_all, areas = self._areas(root)
        if area_all == 0.0:
            return {}
        return {t: a / area_all for t, a in areas.items()}

    def ratio_o(self, ratios: dict[str, float]) -> float:
        """Outside/sahn proportion gaussian; mirrors ``ProgrammeDriven::ratio_o``."""
        proportion_o = sum(v for k, v in ratios.items() if k in dom_mod.GENERIC_OUTSIDE)
        return gaussian(proportion_o, 1.0, *self.conf("ratio_outside"))

    def ratio_type(self, ratios: dict[str, float], code: str, ratio: float, sigma: float) -> float:
        """Type-class proportion gaussian; mirrors ``ProgrammeDriven::ratio_type``."""
        # §39.4: a generic code ("c" — the only caller) sums the GENERIC
        # circulation types, not every type whose name starts with a "c". Under
        # the old prefix rule a programme code like cr1 "Common Room" counted
        # its whole floor area toward the building's circulation ratio.
        if dom_mod.is_generic(code.upper()):
            match = frozenset(dom_mod.GENERIC_CIRCULATION if code.lower() == "c"
                              else (code.upper(),))
            proportion_type = sum(v for k, v in ratios.items() if k in match)
        else:
            proportion_type = sum(
                v for k, v in ratios.items() if k and k[0].lower() == code[0].lower())
        proportion_non_o = 1.0 - sum(v for k, v in ratios.items() if k in dom_mod.GENERIC_OUTSIDE)
        if proportion_non_o <= 0.0:
            proportion_non_o = 1.0
        return gaussian(proportion_type / proportion_non_o, 1.0, ratio, sigma)

    def _separated_stairs(self, root: Node, stairs: "list[Node]") -> int:
        """How many of ``stairs`` are separate ways out: the largest set whose
        every pair stands at least ``staircase_separation`` of the building's
        overall diagonal apart (owner's ruling, §39.143; IBC 1007.1.1's rule
        for two exits). Distance is centroid to centroid -- a shaft is the same
        cell on every storey it climbs, so its ground leaf stands for it -- and
        the diagonal is the longest distance between corners of indoor cells
        on any storey. Stairs are few, so every subset is tried."""
        frac = self.conf("staircase_separation")
        if not frac:
            return len(stairs)
        corners = {(round(p[0], 6), round(p[1], 6))
                   for lvl in dom_mod.levels(root) for lf in lvl.leaves()
                   if not dom_mod.is_outside(lf) for p in geometry.polygon(lf)}
        hull = _convex_hull(corners)      # the farthest pair is on the hull
        diagonal = max((math.dist(a, b) for a, b in
                        itertools.combinations(hull, 2)), default=0.0)
        need = frac * diagonal
        centres = [geometry.centroid(lf) for lf in stairs]
        far = {(i, j) for i, j in itertools.combinations(range(len(stairs)), 2)
               if math.dist(centres[i], centres[j]) >= need}
        for k in range(len(stairs), 1, -1):
            for group in itertools.combinations(range(len(stairs)), k):
                if all(pair in far for pair in itertools.combinations(group, 2)):
                    return k
        return 1

    @staticmethod
    def _one_stair_volume(sf: float) -> float:
        """One stair's factor: a gaussian on its fit, sharper short than long,
        floored at 0.09 (``ProgrammeDriven::quality_staircase_volume``'s)."""
        if sf < 1:
            f2 = gaussian(sf, 1.2, 1.0, 0.1)
        else:
            f2 = gaussian(sf, 1.2, 1.0, 0.5)
        return max(f2, 0.09)

    def quality_staircase_volume(self, *stair_fits: float) -> float:
        """Every stair scored: the product of each stair's own factor, 0.09
        for a building with none.

        Owner's ruling, 2026-11-07 (DESIGN.md §39.211): "every stair should be
        scored for fit". Perl's rule, ported here until then, took the BEST
        stair's factor, so once one stair fitted every other could be any size
        for free -- a 1.5 m² second stair in maple-court cost nothing (§39.210).
        Stairs that cannot hold a flight never reach this: see
        ``_holds_flight``."""
        if not stair_fits:
            return 0.09
        factor = 1.0
        for sf in stair_fits:
            factor *= self._one_stair_volume(sf)
        return factor

    def _holds_flight(self, leaf: Node, corners: list[int]) -> bool:
        """Can this stair cell hold a flight at all? Owner's ruling,
        2026-11-07 (§39.211): "stairs that can't hold a flight should be
        missing stairs". It cannot if it is narrower than
        ``MIN_FLIGHT_WIDTH`` -- the owner chose a domestic flight's width over
        the 1.25 m ``stair_width``, which many evolved stairs miss by a few
        centimetres -- or so much SHORTER than its flight needs that its own
        factor is a fail, in EVERY orientation: a 28 m column whose best-scoring
        orientation reads short across it holds a flight along it. A stair too
        LONG still holds its flight: it is scored, and its fit says it is
        oversized."""
        quad = geometry.quad_corners(leaf)
        short = min(math.dist(quad[i], quad[(i + 1) % 4]) for i in range(4))
        if short < MIN_FLIGHT_WIDTH:
            return False
        longest = max(self._stair_fits(leaf, corners))
        return not (longest < 1 and self._one_stair_volume(longest) < FAIL_THRESHOLD)

    # ----------------------------------------------------------------------- #
    # Public access / boundary length helpers
    # ----------------------------------------------------------------------- #

    @staticmethod
    def _access_external(leaf: Node) -> list[str]:
        """External boundary ids ('a'-'d') for each edge of leaf."""
        result = []
        for edge in range(geometry.n_edges(leaf)):
            bid = geometry.boundary_id(leaf, edge)
            if geometry.is_external(bid):
                result.append(bid)
        return result

    @staticmethod
    def _perimeter_type(root: Node, bid: str) -> str:
        """Type string from root perimeter dict ('' if not set)."""
        p = root.perimeter
        if p is None:
            return ""
        return p.get(bid) or ""

    def _public_access(self, leaf: Node, root: Node) -> str | None:
        """Return external boundary id if leaf has public street access; mirrors
        ``Urb::Dom::Public_Access``. Returns None if no public access."""
        if dom_mod.level_of(leaf) != 0:
            return None
        if leaf.divided:
            return None
        for bid in self._access_external(leaf):
            if self._perimeter_type(root, bid).lower() != "private":
                return bid
        return None

    def _entrance_bid_for_stair(
        self,
        stair_leaf: Node,
        level_root: Node,
        G: nx.Graph,
        graph_circ: list,
        all_lvls: list,
        root: Node,
    ) -> str | None:
        """Return boundary id if stair_leaf is the building entrance; else None.

        Mirrors the stair-entrance selection in Urb::Dom::Entrances: a stair C
        leaf wins (priority 3) only when no non-stair C leaf has a higher-priority
        entrance (priority 4 direct, 4.5 via outdoor).  Via-outdoor stair entries
        (priority 3.5) map to a leaf id, not a boundary, so they never produce
        entrance corners in Perl either.
        """
        from . import graph as graph_mod

        stair_bid = self._public_access(stair_leaf, root)
        if stair_bid is None:
            return None
        for other in level_root.leaves():
            if other is stair_leaf:
                continue
            if other.type not in dom_mod.GENERIC_INDOOR_CIRCULATION:
                continue
            other_corners = graph_mod.stack_corners_in_use(other, graph_circ, all_lvls)
            if dom_mod.is_covered(other) and other_corners:
                continue  # also a stair — same priority, skip
            if self._public_access(other, root) is not None:
                return None
            for nb in G.neighbors(other):
                if nb.type == "O" and self._public_access(nb, root) is not None:
                    return None
        # If the stair itself has via-outdoor access (Entrances priority 3.5), Perl's
        # Entrances maps it to a leaf id, not a boundary id.  Boundary_Id(edge) eq
        # leaf_id never matches → no entrance corners added.  Return None here so
        # Python matches that behaviour.
        for nb in G.neighbors(stair_leaf):
            if nb.type == "O" and self._public_access(nb, root) is not None:
                return None
        return stair_bid

    def _public_access_outside(self, leaf: Node, G: nx.Graph, root: Node) -> bool:
        """True if leaf is an outside street-edge node with an lck neighbour;
        mirrors ``Urb::Dom::Public_Access_Outside``."""
        if leaf.divided:
            return False
        if not dom_mod.is_outside(leaf):
            return False
        if self._public_access(leaf, root) is None:
            return False
        for nb in G.neighbors(leaf):
            # C is a generic circulation leaf; living/kitchen are DECLARED
            # usages of programme rooms (§39.7). Two namespaces, two tests.
            if (nb.type in dom_mod.GENERIC_INDOOR_CIRCULATION
                    or self.usage_of(nb) in _programme.SOCIABLE_USAGES):
                return True
        return False

    def process_storey(
        self,
        level_root: Node,
        G: nx.Graph,
        level_id: int,
        fail,
        graph_circ: list[nx.Graph] | None = None,
        tracking: dict | None = None,
        lvls: list[Node] | None = None,
        root: Node | None = None,
    ) -> StoreyEval:
        """Per-storey cost, value and leaf evaluations on the MERGED tree.

        Optional ``graph_circ``, ``tracking``, ``lvls``, ``root`` activate the
        homemaker-py-hgg storey checks (stair fit, circulation connectivity,
        roof-garden, public-access tracking).  When omitted the method behaves
        as in homemaker-py-gnw (leaf quality + costs only).
        """
        from . import graph as graph_mod

        groups = geometry.boundary_groups(level_root)
        cost = 0.0
        value = 0.0
        leaves_eval: list[LeafEval] = []
        has_outdoor_space = False

        for leaf in level_root.leaves():
            if dom_mod.is_outside(leaf) and dom_mod.is_covered(leaf) and level_id:
                if not dom_mod.is_supported(leaf):
                    fail(f"{level_id}/{leaf.id} unsupported covered outside")
                fail(f"{level_id}/{leaf.id} covered outside above ground")
            elif not level_id and dom_mod.is_usable(leaf) and self._enclosed_outside(leaf, G):
                fail(f"{level_id}/{leaf.id} enclosed outside")

            cost += self.leaf_cost(leaf)
            if not dom_mod.is_usable(leaf):
                continue

            if dom_mod.is_outside(leaf):
                has_outdoor_space = True

            quality, factors = self.evaluate_leaf(leaf, G, level_id, groups, fail)
            rate = self.value_rate(leaf)
            value += quality * rate * geometry.area(leaf)
            leaves_eval.append(
                LeafEval(
                    level=level_id,
                    id=leaf.id,
                    type=leaf.type or "",
                    area=geometry.area(leaf),
                    rate=rate,
                    quality=quality,
                    factors=factors,
                )
            )

            if graph_circ is not None and tracking is not None and lvls is not None and root is not None:
                # Stair fit — ground floor circulation/covered only
                stair_fit = 0.0
                if (level_id == 0 and leaf.type == dom_mod.GENERIC_STAIR
                        and dom_mod.is_covered(leaf)):
                    all_lvls = lvls
                    corners = graph_mod.stack_corners_in_use(leaf, graph_circ, all_lvls)
                    n_corners = len(corners)
                    if n_corners:
                        # As Perl's check_stair_fit, the entrance door needs
                        # room too -- but as a door somewhere along its wall,
                        # not as BOTH corners of that edge (§39.100).
                        entrance_bid = self._entrance_bid_for_stair(
                            leaf, level_root, G, graph_circ, all_lvls, root
                        )
                        if entrance_bid is not None:
                            sides = geometry.n_edges(leaf)
                            door = [[geometry.coordinate(leaf, edge),
                                     geometry.coordinate(leaf, (edge + 1) % sides)]
                                    for edge in range(sides)
                                    if geometry.boundary_id(leaf, edge) == entrance_bid]
                            corners = graph_mod.stack_corners_in_use(
                                leaf, graph_circ, all_lvls, doors=door)
                        stair_fit = self._stair_fit(leaf, corners)
                        # A cell that cannot hold a flight is not a stair:
                        # it counts towards no `staircase_min` and has no
                        # fit to score (§39.211). It is still circulation.
                        if self._holds_flight(leaf, corners):
                            tracking["stair_fit"].append(stair_fit)
                            tracking["stair_leaves"].append(leaf)

                # Public access tracking
                if root is not None:
                    if self._public_access_outside(leaf, G, root):
                        tracking["has_public_access_outside"] = True
                    if (not stair_fit
                            and leaf.type in dom_mod.GENERIC_INDOOR_CIRCULATION
                            and self._public_access(leaf, root) is not None):
                        tracking["has_public_access_inside"] = True
                    elif not level_id and self.front_door(leaf, G, root):
                        tracking["has_public_access_inside"] = True   # §39.280

        for a, b in G.edges():
            cost += self.edge_cost(G, a, b)
        for leaf in level_root.leaves():
            cost += self.outside_edge_cost(leaf)

        if graph_circ is not None:
            # One piece of circulation per storey -- a stair shaft counting
            # as a link between the storeys it serves (§39.125) -- and one
            # fail for each piece beyond the first, so that each join a search
            # makes clears one (owner's ruling, §39.215). A storey with no
            # circulation is one fail, as before.
            pieces = graph_mod.circulation_pieces(graph_circ, level_id, self.usages())
            for _ in range(max(1, pieces - 1) if pieces != 1 else 0):
                fail(f"level {level_id} not connected")

            if self.conf("superfluous_circulation"):
                for leaf in self._superfluous_circulation(level_root, G, level_id):
                    fail(f"{level_id}/{leaf.id} superfluous circulation")

            limit = self.conf("dead_end_max")
            if limit and root is not None:
                # A corridor beside a front-door room reaches the street
                # through it (§39.280).
                doors = {v for v in G.nodes() if not level_id
                         and not dom_mod.is_circulation(v) and not dom_mod.is_outside(v)
                         and self.front_door(v, G, root)}
                far = graph_mod.dead_ends(
                    graph_circ[level_id], G, level_id,
                    lambda v: self._public_access(v, root) is not None
                    or (dom_mod.is_circulation(v) and G.has_node(v)
                        and any(nb in doors for nb in G.neighbors(v))))
                for leaf in sorted((c for c, d in far.items() if d > limit),
                                   key=lambda c: c.id):
                    fail(f"{level_id}/{leaf.id} dead end")

            conf_fg = self.conf("force_roof_garden")
            if conf_fg and not has_outdoor_space:
                fail(f"level {level_id} no outside space")

        return StoreyEval(cost=cost, value=value, leaves=leaves_eval)

    def _superfluous_circulation(self, level_root: Node, G: nx.Graph,
                                 level_id: int) -> list[Node]:
        """`C` cells this storey does not need (owner, §39.241): at most one
        room loses its access without the cell, and the storey's indoor
        circulation is in no more pieces without it. A cell with no other
        circulation beside it is the storey's circulation, not a spare part of
        it, and the lobby and the stairs are never spare. Reads the graph
        only: which cells touch which, as doors could, and nothing of names."""
        circ = [n for n in G.nodes() if n.type in dom_mod.GENERIC_INDOOR_CIRCULATION]
        if len(circ) < 2:
            return []
        # the pieces are counted as `level N not connected` counts them, a
        # public room joining them (§39.285); only a `C` cell is ever spare
        from . import graph as graph_mod

        usages = self.usages()
        circ += [n for n in G.nodes() if n.type not in dom_mod.GENERIC_INDOOR_CIRCULATION
                 and graph_mod.circulates(n, usages)]
        lobby = self._lobby(G) if not level_id else None
        H = G.subgraph(circ)
        pieces = nx.number_connected_components(H)
        out = []
        for x in sorted(circ, key=lambda n: n.id):
            if x.type != "C" or x is lobby or H.degree(x) == 0:
                continue
            if nx.number_connected_components(
                    H.subgraph([n for n in circ if n is not x])) > pieces:
                continue
            G2 = nx.restricted_view(G, [x], [])
            deps = [r for r in G.neighbors(x)
                    if dom_mod.is_usable(r) and not dom_mod.is_circulation(r)
                    and not dom_mod.is_outside(r)
                    and self.access(r, G) and not self.access(r, G2)]
            if len(deps) <= 1:
                out.append(x)
        return out

    # ----------------------------------------------------------------------- #
    # Building-level evaluation
    # ----------------------------------------------------------------------- #

    def evaluate_building(self, root: Node, tracking: dict) -> float:
        """Building factor; mirrors ``evaluate_building_program_driven``."""
        from . import graph as graph_mod

        ratios = self._ratios(root)

        factor = 1.0
        if self.conf("ratio_outside") is not None:   # §39.25: off by default
            factor *= self.ratio_o(ratios)

        circ_ratio = self.conf("ratio_circulation")
        if circ_ratio is not None:          # §39.24: off by default
            factor *= self.ratio_type(ratios, "c", circ_ratio[0], circ_ratio[1])

        # homemaker-py-m3s (DESIGN.md §39.58). This was a FLOOR -- internal area
        # had to reach 1.2x the programme's declared room area -- and is now the
        # CAP the owner remembers it being: "no more than 20%", not "at least".
        #
        # As a floor it was redundant and harmful. Redundant because a one-sided
        # minimum can only bite when rooms are undersized, which the missing-space
        # fails and `quality_size` already say, per room, where a sum cannot see
        # maldistribution (§39.57: harbor s0 totals 101% of the required room area
        # with eight rooms failing size inside that total). Harmful because the
        # only thing it said that nothing else did was "have 20% non-room internal
        # area", which a corridor pays -- §39.54 measured it buying programme-house
        # a third storey worth x0.5524 -> x0.9955.
        #
        # As a cap it duplicates nothing: `size_circulation` and
        # `ratio_circulation` are both None by default (§39.23/§39.24) and
        # `quality_size` returns 1.0 for a circulation leaf, so this is the ONLY
        # statement in the objective that a house with minimal circulation is
        # efficient. `area_cap` is None-able per programme like the rest.
        #
        # The comparison is against DECLARED ROOM area, which excludes walls, so
        # the cap can never be 1.0 -- some margin is structural, not waste.
        area_cap = self.conf("area_cap")
        if area_cap is not None:
            room_area = 0.0
            for req in (self._programme or {}).values():
                if dom_mod.is_generic(req.code):
                    continue
                if req.size > 0:
                    room_area += req.size * req.count
            max_allowed = room_area * area_cap
            actual_internal = self._area_internal(root)
            if actual_internal > max_allowed and max_allowed > 0:
                f2 = gaussian(actual_internal, 1.0, max_allowed, max_allowed * 0.15)
                if f2 < FAIL_THRESHOLD:
                    # §39.58: the old block had NO fail() call, so a building
                    # 1.8x over the programme took a silent x0.004 that appeared
                    # in no .fails file. A graded factor this sharp registers.
                    tracking["_failures"].append("excess internal area")
                factor *= f2

        # Staircase volume (multi-level only)
        lvls = dom_mod.levels(root)
        if len(lvls) > 1:
            fits = tracking.get("stair_fit", [])
            sf_factor = self.quality_staircase_volume(*fits)
            # one fail per stair whose own factor fails, or one for none
            bad = sum(self._one_stair_volume(sf) < FAIL_THRESHOLD for sf in fits) if fits else 1
            for _ in range(bad):
                tracking["_failures"].append("staircase volume")
            factor *= sf_factor
            # Owner's ruling (§39.193, made a fail by §39.237): a stair much
            # longer than its flight is a stair doubling as a corridor, and
            # should be split into a stair and a circulation cell on each
            # storey (`mutate_split_stair`). Its volume factor alone (x0.156 at
            # twice the length) never made the split pay.
            long_ = set()
            for leaf, sf in zip(tracking.get("stair_leaves", []), fits):
                if sf > STAIR_TOO_LONG:
                    long_.add(next((f"{i}/{leaf.id}" for i, lv in enumerate(lvls)
                                    if leaf in lv.leaves()), leaf.id))
            for where in sorted(long_):
                tracking["_failures"].append(f"{where} stair too long")

        stair_min = self.conf("staircase_min") or 1
        stair_max = self.conf("staircase_max") or 1
        stairs = tracking.get("stair_leaves", [])
        stair_count = len(stairs)
        separated = stair_count
        if stair_count > 1:
            separated = self._separated_stairs(root, stairs)

        # Owner's ruling (DESIGN.md §39.177): a single-storey building needs no
        # stair. This check used to run whatever the storey count, so every
        # one-storey health-centre design paid `too few stairs (0, min 1)`
        # (§39.176), while `staircase volume` above was already multi-level only.
        if len(lvls) > 1 and separated < stair_min:
            tracking["_failures"].append(
                f"too few stairs ({separated}, min {stair_min})"
            )
        if stair_count > stair_max:
            tracking["_failures"].append(
                f"too many stairs ({stair_count}, max {stair_max})"
            )
        # Owner's ruling, 2026-11-17 (DESIGN.md §39.243): "two stairs next to
        # each other are superfluous" -- a building with more than one stair
        # wants them far apart. A stair that is not a separate way out by
        # `staircase_separation` (§39.143) fails, one line each, whatever
        # `staircase_min` asks. Not where `too few stairs` already fires: there
        # the remedy is to move a stair apart, not to remove one, and the pair
        # is charged once.
        elif (self.conf("superfluous_stair") and len(lvls) > 1
              and stair_min <= separated < stair_count):
            tracking["_failures"].extend(
                [f"superfluous stair ({stair_count} stairs, {separated} apart)"]
                * (stair_count - separated))

        # Storey limit / minimum
        n_storeys = len(lvls)
        storey_limit = self.conf("storey_limit") or 4
        storey_min = self.conf("storey_minimum") or 2
        if n_storeys - 1 >= storey_limit:
            tracking["_failures"].append("storey limit")
        if n_storeys < storey_min:
            tracking["_failures"].append("storey minimum")

        # Public access
        if not (tracking.get("has_public_access_outside") or tracking.get("has_public_access_inside")):
            tracking["_failures"].append("no outside public access")

        return factor

    # ----------------------------------------------------------------------- #
    # Full pipeline
    # ----------------------------------------------------------------------- #

    def evaluate(self, root: Node) -> float:
        """Full programme-driven fitness; mirrors ``ProgrammeDriven::_apply``.

        Returns ``value / cost`` (the final score as in Urb).
        """
        score, _, _ = self._evaluate_full(root)
        return score

    def score_with_fails(self, root: Node) -> tuple[float, tuple[str, ...]]:
        """Same as ``evaluate`` but also returns the sorted failure strings."""
        score, fails, _ = self._evaluate_full(root)
        return score, fails

    def score_with_grade(
        self, root: Node
    ) -> tuple[float, tuple[str, ...], float]:
        """``score_with_fails`` plus the graded proximity scalar (§11.4).

        The grade is a continuous secondary signal for the outer comparator only;
        it leaves ``score`` and the fail count untouched (and so the inner-loop
        0.5^n cliff protection, §5.4, intact).
        """
        return self._evaluate_full(root, want_grade=True)

    def _evaluate_full(
        self, root: Node, want_grade: bool = False
    ) -> tuple[float, tuple[str, ...], float]:
        from . import graph as graph_mod

        geometry.clear_cache()
        # A native tree's cells are cropped to the plot, and a cut that has
        # moved can push one off it or bring one back (§39.103).
        geometry.mark_voids(root)
        # homemaker-py-r5a: canonicalise stale share stamps before any
        # relabelling pass (collapse_superposition/collapse_global) or read
        # can resurrect one -- see dom.canonicalize_shares.
        dom_mod.canonicalize_shares(root)

        failures: list[str] = []
        tracking: dict = {
            "has_public_access_outside": False,
            "has_public_access_inside": False,
            "stair_fit": [],
            "stair_leaves": [],
            "_failures": failures,
        }

        programme = self._programme or {}

        # 9o5 COLLAPSE: re-type superposed leaves to their best in-class usage
        # before any check (no-op unless superposition is on and a class exists).
        if self._superpose:
            self.collapse_superposition(root)

        # homemaker-py-qpk: IN-SEARCH global collapse (DESIGN.md §17 follow-on).
        # Runs before any check, same as collapse_superposition above, so counts/
        # adjacency/quality downstream see the collapsed (relabelled) types. Uses
        # its own graph build (fixed geometry, only labels move) — safe to call
        # on the unmerged tree, exactly as collapse_global's finish-time use does.
        if self._collapse_insearch:
            self.collapse_global(
                root,
                adjacency=self._collapse_insearch_adjacency,
                objective="threshold",
                preserve_public_access=True,
                iters=self._collapse_insearch_iters,
            )

        # --- Phase 1: UNMERGED tree checks ---
        # homemaker-py-s34: bill a missing room only for the checks a PRESENT
        # room faces. `factor_is_asked` is asked on a bare probe node carrying a
        # room code, since the question is per-class, not per-leaf.
        _probe = dom_mod.Node(type="__room_probe__")
        room_checks = tuple(
            c for c in ("size", "width", "proportion")
            if self.factor_is_asked(c, _probe))
        check_fails, missing = graph_mod.check_space_counts(
            root, programme, self._leaf_sharing, self._max_share,
            self._multi_use, self.colocate_pairs(), room_checks=room_checks,
            token=self.is_token if self.conf("token_fraction") else None)
        failures.extend(check_fails)

        self.preprocess_building(root)
        # One build per storey per state of the tree (homemaker-py-8b2u.11).
        # This used to be two -- one for the circulation filter, whose graph
        # was thrown away, and one for the adjacency checks -- and two more
        # after the merge: the same graph four times, and half of a score.
        door_width = self.conf("door_width") or 1.2
        pre = graph_mod.storey_graphs(root, door_width, self.usages())
        graph_base_pre = pre[0]
        # A storey whose circulation does not connect is reported ONCE, below,
        # on the merged tree -- the building as it is scored. It used to be
        # reported here as well, so one room nobody could reach was two fails
        # before it was anything else. Owner's ruling, 2026-10-12: "one
        # unreachable room is a single fail" (DESIGN.md §39.138).

        failures.extend(graph_mod.check_adjacency(
            root, programme, graph_base_pre, missing,
            self._multi_use, self.colocate_pairs(),
            street=lambda lf, G: self.meets_street(lf, G, root)))
        failures.extend(graph_mod.check_level_constraints(
            root, programme, missing, self._multi_use, self.colocate_pairs()))
        failures.extend(graph_mod.check_vertical_connectivity(
            root, programme, missing, self._multi_use, self.colocate_pairs()))

        # --- Phase 2: MERGED tree ---
        # 4e7 (§39.66): the merge must not mint a type the programme has switched
        # off. `preprocess_building` above cannot do this for us -- it has to run
        # BEFORE the merge, so it cannot clean up after it.
        lowest_merged = dom_mod.merge_divided(
            root, allow_sahn=bool(self.conf("allow_sahn_circulation")))
        geometry.clear_cache()  # mirror Perl Merge_Divided → Clean_Cache

        # The storeys under the lowest one the merge touched are the storeys
        # they were, so their graphs are kept; the rest are built again.
        keep = len(pre[0]) if lowest_merged is None else lowest_merged
        graph_base, graph_circ, connected = graph_mod.storey_graphs(
            root, door_width, self.usages(), reuse=pre, keep=keep)
        failures.extend(f"{i} inaccessible usable space"
                        for i, ok in enumerate(connected) if not ok)

        cost = self.plot_cost(root)
        value = 0.0
        grade = 0.0
        storey_leaves: list[LeafEval] = []
        lvls = dom_mod.levels(root)

        for li, lvl in enumerate(lvls):
            se = self.process_storey(
                lvl, graph_base[li], li, failures.append,
                graph_circ=graph_circ,
                tracking=tracking,
                lvls=lvls,
                root=root,
            )
            cost += se.cost
            value += se.value
            storey_leaves.extend(se.leaves)
            if want_grade and not self._conn_grade:  # §11.4 signal; off by default
                for le in se.leaves:
                    grade += _leaf_grade(le.factors)

        # §18 (homemaker-py-qi6): repurpose the grade channel for the graded
        # circulation-connectivity signal — sum of per-level largest-circ-component
        # fractions, higher when circulation is closer to a single connected spine.
        # Secondary comparator key only; score and fail count are untouched.
        if want_grade and self._conn_grade:
            for gc in graph_circ:
                grade += graph_mod.circulation_connectivity(gc, self.usages())

        central = self.conf("stair_central_max")
        if central and len(lvls) > 1:
            for li, low in graph_mod.stairs_not_central(
                    graph_circ, lvls, central,
                    sahn=bool(self.conf("allow_sahn_circulation"))):
                failures.append(f"{li}/{low.id} stair not central")

        cost += self.envelope_cost(lvls)
        building_factor = self.evaluate_building(root, tracking)
        value *= building_factor

        if self._aggregation != "A0":
            score = self._aggregate_p(failures, storey_leaves, building_factor)
            return score, tuple(sorted(failures)), grade

        if self._double_loaded_fails or self._double_loaded_metres:
            for li, length, *_ in graph_mod.double_loaded_corridors(root):
                n = (math.ceil(length / self._double_loaded_metres)
                     if self._double_loaded_metres else self._double_loaded_fails)
                failures.extend([f"{li} double-loaded corridor"] * n)

        # 0.5^n failure penalty (programme-driven mode, not 0.1^n).
        #
        # homemaker-py-2v1: connectivity failures may carry EXTRA weight. Under
        # the flat rule every failure costs x0.5, but severing a level's
        # circulation *gains* value_inside/value_circulation = x6 (the corridor
        # becomes habitable area when it merges into its sibling), so the
        # objective was net-positive on destroying the spine — measured x4.06 on
        # a well-daylit circulation leaf. ``connectivity_weight`` counts each
        # connectivity fail as w failures; ``"auto"`` derives the smallest w that
        # makes severing net-negative from the value rates themselves.
        w = self._connectivity_weight
        if w != 1.0:
            n_conn = sum(1 for f in failures if is_connectivity_fail(f))
            n_other = len(failures) - n_conn
            value *= 0.5 ** (n_other + w * n_conn)
        else:
            value *= 0.5 ** len(failures)

        score = value / cost if cost != 0.0 else 0.0
        return score, tuple(sorted(failures)), grade

    _CELL_FAIL = re.compile(r"^(\d+)/([lr]*) (\w+)$")
    _ADJ_FAIL = re.compile(r"^(\d+)/([lr]*) \((\w+)\) not adjacent to (\w+)$")

    def _aggregate_p(self, failures: list[str], leaves: list[LeafEval],
                     building_factor: float) -> float:
        """The programme-centric score (DESIGN.md §39.200), ``aggregation``
        "P1" (equal votes) or "P2" (votes weighted by declared target area).

        Each REQUIRED room instance votes its satisfaction: the product of its
        cell's factors, each floored at ``aggregation_phi``, times 0.5 per
        adjacency it misses; a missing instance votes ``phi**2``. Extra
        instances get no vote -- the best ``count`` cells of a code vote. The
        score is the (weighted) geometric mean of the votes, times
        ``building_factor``, times 0.5 per fail no room carries (connectivity,
        stairs, covered outside, geometry fails on generic cells, ...). There
        is no cost term. A room's own fails are not ALSO counted in that
        power: they are in its vote already.

        This is ``experiments/diag_aggregation.arms`` moved into the scorer,
        and ``tests/test_aggregation.py`` holds the two to the same number."""
        phi = float(self.conf("aggregation_phi"))
        rooms = {c: r for c, r in (self._programme or {}).items()
                 if not dom_mod.is_generic(c)}
        by_cell = {(le.level, le.id): le for le in leaves}
        adj_miss: dict = {}
        n_bld = 0
        for f in failures:
            m = self._ADJ_FAIL.match(f)
            if m and (int(m[1]), m[2]) in by_cell and by_cell[int(m[1]), m[2]].type in rooms:
                adj_miss[int(m[1]), m[2]] = adj_miss.get((int(m[1]), m[2]), 0) + 1
                continue
            m = self._CELL_FAIL.match(f)
            if m and (int(m[1]), m[2]) in by_cell and by_cell[int(m[1]), m[2]].type in rooms:
                if m[3] == "oversized":   # no factor carries it: x0.5 on the vote
                    adj_miss[int(m[1]), m[2]] = adj_miss.get((int(m[1]), m[2]), 0) + 1
                continue
            if f.startswith("missing"):
                continue
            n_bld += 1
        sat: dict = {}
        for le in leaves:
            if le.type in rooms:
                v = math.prod(max(phi, x) for x in le.factors.values())
                v *= 0.5 ** adj_miss.get((le.level, le.id), 0)
                sat.setdefault(le.type, []).append(v)
        votes = []
        for code, r in rooms.items():
            got = sorted(sat.get(code, []), reverse=True)[: r.count]
            got += [phi ** 2] * (r.count - len(got))
            votes += [(r.size or 1.0, v) for v in got]
        if not votes:
            return building_factor * 0.5 ** n_bld
        if self._aggregation == "P2":
            w = sum(t for t, _ in votes)
            mean = math.exp(sum(t * math.log(v) for t, v in votes) / w)
        else:
            mean = math.exp(sum(math.log(v) for _, v in votes) / len(votes))
        return mean * building_factor * 0.5 ** n_bld

    @property
    def _programme(self) -> dict | None:
        """Programme requirements parsed from config, or None."""
        return self._programme_cache

    def _load_programme(self, conf: dict) -> None:
        """Populate ``_programme_cache`` from spaces section of conf dict."""
        from .programme import SpaceReq, validate_codes, validate_usages
        _DW = (4.0, 1.0)
        _DP = (1.5, 0.5)
        spaces = conf.get("spaces") or {}
        if not spaces:
            self._programme_cache = None
            return
        # homemaker-py-ju3 (DESIGN.md §39.2): reject codes colliding with the
        # generic c/o/s type prefixes here too — Fitness parses conf["spaces"]
        # independently of programme._parse_spaces, so validating in only one
        # of the two would leave the other door open.
        validate_codes(spaces)
        validate_usages(spaces)
        reqs: dict = {}
        for code, c in spaces.items():
            sz = c.get("size") or [0.0, 1.0]
            w = c.get("width") or _DW
            pr = c.get("proportion") or _DP
            _crink = _programme._optional_pair(c, "crinkliness")
            reqs[code] = SpaceReq(
                code=code,
                usage=c["usage"],
                name=c.get("name", ""),
                size=float(sz[0]),
                size_sigma=float(sz[1]),
                width=float(w[0]),
                width_sigma=float(w[1]),
                proportion=float(pr[0]),
                proportion_sigma=float(pr[1]),
                adjacency=list(c.get("adjacency") or []),
                level=c.get("level"),
                requires_below=c.get("requires_below"),
                count=int(c.get("count") or 1),
                co_locate=list(c.get("co_locate") or []),
                has_size="size" in c,
                has_width="width" in c,
                has_proportion="proportion" in c,
                has_crinkliness="crinkliness" in c,
                crinkliness=_crink[0],
                crinkliness_sigma=_crink[1],
            )
        self._programme_cache = reqs
