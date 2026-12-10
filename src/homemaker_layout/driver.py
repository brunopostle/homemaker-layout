"""Memetic search driver, small-scale (DESIGN.md §5, §7 Phase 2).

Steady-state memetic GA over topology: the outer loop owns *topology only*
(operators.py moves on decoded Node trees); every child's geometry is
delegated to the warm-started inner loop (innerloop.optimise), and the
optimised ratios are written back into the individual (Lamarckian — measured
mandatory, homemaker-py-8cs: cold starts never catch up at equal budget).

Budgets are stated and accounted in **oracle evaluations** (scored .dom
files), never generations (§4.6 arithmetic). This driver is deliberately
small-scale for the Phase-2 proof on the batched Perl oracle (since removed,
DESIGN.md §39.21); scaling up
waits for the native fitness (Phase 3).

Cold-start bootstrap (homemaker-py-0px): when the seed is an undivided bare
plot, the search auto-generates a diverse initial population by randomly
applying divide mutations until each topology has approximately the programme
room count, then evaluates all pop_size individuals before the memetic loop
begins.  This crosses the zero-feasibility region that single-seed chaining
cannot escape.

Parallelism (homemaker-py-5l6): ``n_workers > 1`` evaluates a batch of
children per iteration using ``concurrent.futures.ProcessPoolExecutor``.
Each worker is independent (NativeEvaluator has no shared mutable state).
The geometry module-level cache is cleared in each worker after fork to
prevent stale id-keyed entries inherited from the parent process.
"""

from __future__ import annotations

import copy
import os
import functools
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import dom, fitness, genome, graph, innerloop, operators, programme, shapecurve

_CHILD_INNER_KW: dict = {}


def _overrides_for(leaf_sharing: bool, superpose: bool,
                   max_share: int | None = None,
                   conn_grade: bool = False,
                   collapse_insearch: bool = True,
                   multi_use: bool = False) -> dict | None:
    """Run-level conf overrides for the native evaluator (None when all off).

    ``max_share`` (homemaker-py-kpu) overrides the evaluator's ``leaf_share_max``
    grain cap for the in-run annealing ramp; ``None`` leaves the config default.
    ``conn_grade`` (homemaker-py-qi6) turns the graded proximity scalar into the
    circulation-connectivity signal (§18). ``collapse_insearch`` (homemaker-py-
    qpk) runs the 94g global cell<->room collapse inside every fitness eval
    instead of once at finish time.
    """
    ov: dict = {}
    if leaf_sharing:
        ov["leaf_sharing"] = True
    if superpose:
        ov["superpose"] = True
    if max_share is not None:
        ov["leaf_share_max"] = int(max_share)
    if conn_grade:
        ov["conn_grade"] = True
    if collapse_insearch:
        ov["collapse_insearch"] = True
    if multi_use:
        ov["multi_use"] = True
    if operators.ADJACENCY_AS_SCORED:   # homemaker-py-28nc
        ov["collapse_adjacency_as_scored"] = True
    return ov or None


@functools.lru_cache(maxsize=None)
def _fitness_for(programme_dir: str, leaf_sharing: bool = False,
                 superpose: bool = False,
                 max_share: int | None = None,
                 conn_grade: bool = False,
                 collapse_insearch: bool = True,
                 multi_use: bool = False) -> "fitness.Fitness":
    """Cached Fitness evaluator per (programme dir, leaf_sharing) (config load is
    the cost).

    Used only to read the graded proximity scalar (§11.4) and the shape-fail
    feasibility proxy off an already-optimised tree in :func:`_evaluate`; the
    inner loop's own NativeEvaluator is untouched. ``leaf_sharing`` (homemaker-py-
    x3b) injects the run-level flag so this off-tree scorer agrees with the
    inner loop instead of reading the on-disk (sharing-free) patterns.config.
    Cached per process — workers fork their own copy.
    """
    overrides = _overrides_for(leaf_sharing, superpose, max_share, conn_grade,
                               collapse_insearch, multi_use)
    conf, cost = fitness.load_config(programme_dir, overrides=overrides)
    return fitness.Fitness(conf, cost)


@functools.lru_cache(maxsize=None)
def _reqs_for(programme_dir: str) -> dict:
    """Cached programme requirements per dir, for the §12.3 shape-feasibility
    pre-filter (homemaker-py-9gp.1). Cached per process — workers fork a copy."""
    return programme.load_programme_dir(programme_dir)

# storey add/delete are drastic (geometry perturbation 0.25-0.33 and a
# deleted storey stacks missing-space failures) — sample them rarely.
# place_missing is the high-leverage §11.2 repair: it noops cheaply once the
# required set is complete, so over-sampling it costs little and directly
# attacks the dominant missing-space failure mode. bridge_circulation was
# tried at the same 2.0 weight (homemaker-py-lj3) but a larger-N A/B
# (homemaker-py-qjg, DESIGN.md §22) found no total-fail benefit and MORE
# trajectory-divergence-induced new not-connected fails than at the
# uniform default weight -- reverted, left at implicit uniform weight.
_MUTATION_WEIGHTS = {"level_add": 0.2, "level_delete": 0.2, "place_missing": 2.0,
                     "ruin_recreate": 3.0}


def _worker_init() -> None:
    """Clear the geometry cache in each forked worker process.

    geometry._cache is keyed by id(node) (Python memory address). After
    fork the inherited cache holds parent-process ids that could collide
    with freshly allocated nodes in the worker, producing wrong hits.
    """
    from . import geometry
    geometry.clear_cache()


@dataclass
class Individual:
    root: dom.Node
    fitness: float
    n_fails: int
    ratios: dict[tuple[int, str], float]
    lineage: str = "seed"
    grade: float = 0.0  # §11.4 graded proximity; secondary comparator key only
    sig: str = ""  # §11.5 structural topology signature; niching key
    n_hard: int = 0  # homemaker-py-2g7.3: hard-fail count (structural, tiered comparator)
    n_soft: int = 0  # homemaker-py-2g7.3: soft-fail count (shape/quality, tiered comparator)
    # homemaker-py-urzf: the fail lines themselves, so a move can be recorded
    # against the failure pattern it was played on. Nothing in the search reads
    # it; it is carried for `HOMEMAKER_MOVE_LOG`.
    fails: tuple = ()
    # ...and a serial number, given when the individual is RECORDED (0 = never
    # recorded), so the log can name a child's parents and a chain of moves can
    # be rebuilt (DESIGN.md §39.126). Nothing in the search reads it either.
    uid: int = 0


def _move_logger():
    """A function that appends one JSON line per child to the file named by
    ``HOMEMAKER_MOVE_LOG``, or None when the variable is unset (the default:
    nothing is recorded and nothing changes).

    homemaker-py-urzf, DESIGN.md §39.120. A run's log names the move behind
    each NEW BEST and nothing else: no move that failed, no pattern of fails
    it was played on. So there is no rate of success for any move in any
    state, which is what choosing moves by state would need. One record per
    child: the move, the parent's fail lines and score, the child's, how many
    evaluations it cost, and what `admit` did with it -- `best`, `kept`,
    `duplicate`, `rejected` or `pruned`.

    Read from the environment because that is how a setting reaches
    `homemaker-evolve` without a parameter through four call sites, and
    recording must be impossible to switch on by accident in a sweep: it is
    not a search knob, and a run with it set searches exactly as one without.
    """
    import json
    import os

    path = os.environ.get("HOMEMAKER_MOVE_LOG", "")
    if not path:
        return None
    fh = open(path, "a", buffering=1)
    # One run of `homemaker-evolve` is several searches end to end (stages, a
    # polish), each counting its evaluations from zero. `phase` says which.
    phase = next(_MOVE_LOG_PHASE)

    def log(**record) -> None:
        fh.write(json.dumps({"phase": phase, **record}, separators=(",", ":")) + "\n")

    return log


_MOVE_LOG_PHASE = __import__("itertools").count()
# one series for the whole run, so an id means one individual across phases
_MOVE_LOG_UID = __import__("itertools").count(1)


# homemaker-py-8b2u.21 (DESIGN.md §39.118): size each constructed seed with
# `solver.solve_ratios` before its first evaluation. A seed is the one cold
# topology a search holds, and on cold topologies the solver gets most of the
# way to an evolved design with no scorer call; on 24 constructed seeds it left
# 8.9 fewer fails after tuning than tuning alone. NEVER a child: a child
# inherits ratios that encode daylight and access, and the solver, which knows
# only area, width and proportion, makes it worse (§39.109). Default OFF --
# whether a better seed ends as a better design is an A/B on the box -- and
# read from the environment like `operators.CORE_UNDIVIDE_REPAIRED`.
SEED_SOLVER = __import__("os").environ.get("HOMEMAKER_SEED_SOLVER", "") == "1"

# homemaker-py-urzf.1 (DESIGN.md §39.120 finding 6, §39.130): write the
# SCORER'S room labels back to the design it scored. The search scores with
# `collapse_insearch`, which relabels cells to the rooms they fit best on the
# scorer's own copy; the tree an individual carried kept the labels it was bred
# with. Measured in a live search: a third of all cells differ, and nearly
# half of all individuals are "missing a room" to an operator that reads the
# stored labels while the scorer sees it present -- so `place_missing` cut a
# cell nobody asked for on a tenth of programme-house's draws. With this on,
# the labels are written back after the inner loop, as the ratios already are
# (Lamarckian), and every operator reads what was scored. The score does not
# move: the collapse of a collapsed tree is the same tree. Default ON since
# 2026-10-20 (owner, on §39.152's A/B: no resolved difference in fails, 328 s a
# run faster); HOMEMAKER_LABEL_WRITEBACK=0 is the search as it was.
LABEL_WRITEBACK = __import__("os").environ.get("HOMEMAKER_LABEL_WRITEBACK", "1") != "0"


def write_labels_back(root: dom.Node, fit) -> int:
    """Relabel ``root`` in place as ``fit`` would before scoring it; returns
    how many cells changed. A no-op for a scorer that does not collapse."""
    from . import geometry

    if not getattr(fit, "_collapse_insearch", False):
        return 0
    before = [lf.type for lvl in dom.levels(root) for lf in lvl.leaves()]
    geometry.clear_cache()
    fit.collapse_global(root, adjacency=fit._collapse_insearch_adjacency,
                        objective="threshold", preserve_public_access=True,
                        iters=fit._collapse_insearch_iters)
    dom.link(root)
    geometry.clear_cache()
    after = [lf.type for lvl in dom.levels(root) for lf in lvl.leaves()]
    return sum(a != b for a, b in zip(before, after))
# homemaker-py-iplo (DESIGN.md §39.123, §39.132): hand `undivide` its parent's
# fail lines, so that half its draws are aimed at a failing cell. Default ON
# since 2026-10-21 (owner, on §39.156); read from the environment for the
# workers' sake.
AIM_UNDIVIDE = __import__("os").environ.get("HOMEMAKER_AIM_UNDIVIDE", "1") != "0"
# homemaker-py-2g7.13.1.10 (DESIGN.md §39.167): decline a bred child that
# leaves a storey `not connected` which its parent had connected. The search
# sold three storeys' connection in one 4k stage of the maple spine race for
# a x73 gain; this keeps the objective as it is and makes the search honour
# what the parent had. Default ON since §39.174 -- the owner's call on slim
# evidence (one race, §39.173; a cold A/B cannot measure it, since cold runs
# never connect a storey). Read from the environment for the workers' sake.
# homemaker-py-1d5p (owner's ruling, §39.179): by default only a parent with
# EVERY storey connected is guarded -- `connected`. `any` is the guard as
# §39.173/§39.178 raced it (any parent, any new disconnection); `off` is none.
# homemaker-py-h3ie (§39.264): `pieces` is `any` counted as the objective counts
# it since §39.215 -- one fail per piece beyond the first -- so a child that
# splits a storey already in pieces into more is declined too.
GUARD_MODES = ("off", "any", "connected", "pieces")


def guard_mode(v: str) -> str:
    """A guard mode from a flag or environment value; the booleans mean
    `off` and the default (`connected`)."""
    v = str(v).strip().lower()
    if v in ("0", "false", "no"):
        return "off"
    if v in ("1", "true", "yes", "on"):
        return "connected"
    if v not in GUARD_MODES:
        raise ValueError(f"connection guard mode {v!r} is not one of {GUARD_MODES}")
    return v


GUARD_CONNECTION = guard_mode(__import__("os").environ.get("HOMEMAKER_GUARD_CONNECTION", "connected"))


def _unconnected_levels(fails) -> set:
    """The storeys a fail list names as ``level N not connected``."""
    return {f for f in fails if f.startswith("level ") and f.endswith(" not connected")}


def disconnects(child_fails, parent_fails) -> bool:
    """True when the child fails ``level N not connected`` for some storey N
    its parent did not. A storey the parent already had in pieces may stay
    so, and a child may join one; only a NEW disconnection counts."""
    return bool(_unconnected_levels(child_fails) - _unconnected_levels(parent_fails))


def _unconnected_pieces(fails) -> dict:
    """``level N not connected`` lines per storey: its pieces beyond the first."""
    out: dict = {}
    for f in fails:
        if f.startswith("level ") and f.endswith(" not connected"):
            out[f] = out.get(f, 0) + 1
    return out


def guard_declines(child_fails, parent_fails, mode: str) -> bool:
    """True when the connection guard in ``mode`` turns the child away. Under
    `connected` a parent already partly disconnected breeds unguarded; under
    `pieces` any storey in more pieces than the parent's is declined."""
    if mode == "off":
        return False
    if mode == "pieces":
        parent = _unconnected_pieces(parent_fails)
        return any(n > parent.get(f, 0) for f, n in _unconnected_pieces(child_fails).items())
    if mode == "connected" and _unconnected_levels(parent_fails):
        return False
    return disconnects(child_fails, parent_fails)


# homemaker-py-srl0, on by default since the owner's ruling of 2026-11-17
# (§39.241: "if double loaded corridors need to be killed early on to prevent
# them becoming entrenched then we need to do this"): decline a bred child
# with more metres of double-loaded corridor than its parent. §39.188 found a
# penalty cannot get a search OUT of one; this stops one forming.
GUARD_DOUBLE_LOADED = __import__("os").environ.get("HOMEMAKER_GUARD_DOUBLE_LOADED", "1") == "1"


def double_loaded_metres(root: dom.Node) -> float:
    from . import geometry

    dom.link(root)
    geometry.clear_cache()
    return sum(c[1] for c in graph.double_loaded_corridors(root))


def adds_double_loaded(child: dom.Node, parent: dom.Node) -> bool:
    return double_loaded_metres(child) > double_loaded_metres(parent) + 0.01


# The solver has no time bound of its own (§39.109: one call ran past twenty
# minutes at its default limit). Fifty function evaluations is where the seed
# measurement was made.
SEED_SOLVER_NFEV = 50


def solve_seed(root: dom.Node, reqs, conf) -> dom.Node:
    """``root`` with its ratios set by the sizing solver, in place. A seed the
    solver refuses is returned as it was built."""
    from . import geometry, solver

    dom.link(root)
    geometry.clear_cache()
    before = innerloop.ratio_map(root)
    try:
        solver.solve_ratios(root, reqs, strip=False, conf=conf,
                            max_nfev=SEED_SOLVER_NFEV)
    except Exception:                               # noqa: BLE001
        for key, b in innerloop.free_with_keys(root):
            b.division = [before[key], before[key]]
    geometry.clear_cache()
    return root


@dataclass
class SearchResult:
    best: Individual
    population: list[Individual]
    n_evals: int
    n_topologies: int
    history: list[tuple[int, float, str]] = field(default_factory=list)
    # (oracle evals consumed, new best fitness, lineage) per improvement
    interrupted: bool = False
    n_distinct_signatures: int = 0  # §11.5 total distinct topologies ever admitted
    diversity_history: list[tuple[int, int, int]] = field(default_factory=list)
    # (evals, distinct sigs in population, cumulative distinct sigs seen)
    n_restarts: int = 0  # §11.5 diversity restarts triggered
    n_declined: int = 0  # children the connection guard turned away (2g7.13.1.10)


def random_topology(seed_root: dom.Node, n_leaves: int,
                    rng: np.random.Generator, types: list[str]) -> dom.Node:
    """Grow a random topology from ``seed_root`` by repeated divide mutations.

    Applies ``mutate_divide`` until the total leaf count across all storeys
    reaches ``n_leaves``.  The result is a deep copy; ``seed_root`` is
    unchanged.
    """
    root = copy.deepcopy(seed_root)
    while sum(len(lvl.leaves()) for lvl in dom.levels(root)) < n_leaves:
        root, _ = operators.mutate_divide(root, rng, types)
    return root


def _evaluate(root: dom.Node, programme_dir, x0, budget, inner_kw,
              lineage: str, want_grade: bool = False,
              feasibility_max_shape_fails: int | None = None,
              best_n_fails: int | None = None,
              leaf_sharing: bool = False,
              superpose: bool = False,
              max_share: int | None = None,
              conn_grade: bool = False,
              collapse_insearch: bool = True,
              multi_use: bool = False,
              shapecurve_warmstart: bool = False,
              shapecurve_prune: bool = False) -> tuple[Individual, int]:
    # §12.3 shape-feasibility pre-filter (homemaker-py-9gp.1): if even the best
    # achievable (proportion-aware) geometry of this topology already has at least
    # as many shape fails as the incumbent's TOTAL fails — and exceeds the tunable
    # threshold — it cannot beat the incumbent, so prune it for one feasibility
    # eval instead of spending the full inner-loop budget. The best_n_fails guard
    # makes the proxy safe: a topology whose shape-fail floor is still below the
    # incumbent is never discarded. Pruned individuals are tagged and never admitted.
    overrides = _overrides_for(leaf_sharing, superpose, max_share, conn_grade,
                               collapse_insearch, multi_use)
    # §37.4/§37.6 shape-curve DP warm-start (homemaker-py-6xh/koo, DESIGN.md
    # §37.2/§37.4/§37.6): when eligible (any storey count since homemaker-py-koo
    # — none of leaf_sharing/superpose/max_share/multi_use, which the DP still
    # doesn't model) and no caller-supplied x0 (never override an
    # explicit Lamarckian warm-start), solve for an exact shape-feasible ratio
    # point and write it onto the tree in place. `x0=None` below then picks it up
    # as the inner loop's start point. On infeasible or ineligible, `root` is left
    # untouched — falls through to today's cold/proportion-aware start exactly.
    # (`solve` deliberately does NOT merge first, unlike `is_feasible`: here an
    # infeasible verdict only costs a warm start, so it is not worth collapsing a
    # structure the search is entitled to carry. §39.78.)
    dp_eligible = ((shapecurve_warmstart or shapecurve_prune)
                   and shapecurve.eligible(root, leaf_sharing, superpose, max_share, multi_use))
    dp_feasible = None
    if dp_eligible and shapecurve_warmstart and x0 is None:
        dp_feasible, _ = shapecurve.solve(root, _fitness_for(
            str(programme_dir), leaf_sharing, superpose, max_share,
            conn_grade, collapse_insearch, multi_use))
    if (feasibility_max_shape_fails is not None and best_n_fails is not None):
        # §37.5 DP-exact hard prune (homemaker-py-wkh, DESIGN.md §37.5): the
        # shape-curve DP gives an EXACT feasible/infeasible verdict (0/200
        # measured false negatives on harbor-house-l0, §37.2) for the same
        # size/width/proportion family predicted_shape_fails only heuristically
        # counts at one (proportion-aware) layout. Composed conservatively —
        # DP feasible VETOES the heuristic prune outright (a real feasible
        # point exists, so the heuristic's high count was a false signal from
        # an unlucky single layout, never the true floor); DP infeasible only
        # licenses an exact prune when the incumbent already has zero total
        # fails (best_n_fails<=0) — infeasible proves the shape-fail floor is
        # >=1, which alone beats a zero-fail incumbent, but does not by itself
        # establish the floor reaches an arbitrary best_n_fails>0, so that case
        # still defers to the heuristic count (unchanged behaviour).
        if dp_eligible and shapecurve_prune and dp_feasible is None:
            dp_feasible = shapecurve.is_feasible(root, _fitness_for(
                str(programme_dir), leaf_sharing, superpose, max_share,
                conn_grade, collapse_insearch, multi_use))
        if shapecurve_prune and dp_feasible is True:
            prune = False
            pred = 0
        elif shapecurve_prune and dp_feasible is False and best_n_fails <= 0:
            prune = True
            pred = max(1, best_n_fails)
        else:
            pred = operators.predicted_shape_fails(
                root, _reqs_for(str(programme_dir)),
                _fitness_for(str(programme_dir), leaf_sharing, superpose, max_share,
                             conn_grade, collapse_insearch, multi_use))
            prune = pred > feasibility_max_shape_fails and pred >= best_n_fails
        if prune:
            # predicted_shape_fails only counts the size/width/proportion/
            # crinkliness SOFT family (operators._SHAPE_FAIL_SUFFIXES), so the
            # proxy carries no HARD information — tier it all soft.
            ind = Individual(root=root, fitness=0.0, n_fails=pred, ratios={},
                             lineage=f"pruned/{lineage}", grade=0.0,
                             sig=genome.signature(root), n_hard=0, n_soft=pred)
            return ind, 1
    r = innerloop.optimise(root, programme_dir, x0=x0, budget=budget,
                           conf_overrides=overrides, **inner_kw)
    if LABEL_WRITEBACK:
        write_labels_back(root, _fitness_for(
            str(programme_dir), leaf_sharing, superpose, max_share,
            conn_grade, collapse_insearch, multi_use))
    # §11.4: read the graded proximity scalar off the optimised tree. The inner
    # loop left ``root`` at the optimum (Lamarckian write-back), so re-scoring a
    # copy reproduces r.fitness/r.n_fails exactly and adds the grade. One extra
    # native eval per child (~1/child_budget overhead); skipped unless requested.
    grade = 0.0
    if want_grade:
        _, _, grade = _fitness_for(
            str(programme_dir), leaf_sharing, superpose, max_share,
            conn_grade, collapse_insearch, multi_use).score_with_grade(
            copy.deepcopy(root))
    n_hard, n_soft = fitness.tier_counts(r.fail_lines)
    ind = Individual(root=root, fitness=r.fitness, n_fails=r.n_fails,
                     ratios=innerloop.ratio_map(root), lineage=lineage,
                     grade=grade, sig=genome.signature(root),
                     n_hard=n_hard, n_soft=n_soft, fails=tuple(r.fail_lines))
    return ind, r.n_evals


def _score_as_is(root: dom.Node, programme_dir, *, lineage: str = "seed",
                 want_grade: bool = False, leaf_sharing: bool = False,
                 superpose: bool = False, max_share: int | None = None,
                 conn_grade: bool = False, collapse_insearch: bool = True,
                 multi_use: bool = False) -> Individual:
    """An Individual for ``root`` at its current ratios, scored by the same
    evaluator :func:`_evaluate` uses, with no inner loop (homemaker-py-dbo3)."""
    fit = _fitness_for(str(programme_dir), leaf_sharing, superpose, max_share,
                       conn_grade, collapse_insearch, multi_use)
    dom.link(root)
    if want_grade:
        score, fails, grade = fit.score_with_grade(copy.deepcopy(root))
    else:
        (score, fails), grade = fit.score_with_fails(copy.deepcopy(root)), 0.0
    n_hard, n_soft = fitness.tier_counts(fails)
    return Individual(root=root, fitness=score, n_fails=len(fails),
                      ratios=innerloop.ratio_map(root), lineage=lineage,
                      grade=grade, sig=genome.signature(root),
                      n_hard=n_hard, n_soft=n_soft, fails=tuple(fails))


def _tournament(pop: list[Individual], rng: np.random.Generator, key_fn, k: int = 2) -> Individual:
    picks = rng.integers(len(pop), size=k)
    return max((pop[int(i)] for i in picks), key=key_fn)


def search(
    seed_root: dom.Node,
    programme_dir: str | Path,
    budget: int = 2000,
    pop_size: int = 8,
    child_budget: int = 80,
    seed_budget: int = 200,
    bootstrap: bool | None = None,
    bootstrap_n_leaves: int | None = None,
    p_crossover: float = 0.2,
    seed: int = 0,
    types: list[str] | None = None,
    inner_kw: dict | None = None,
    log=None,
    n_workers: int = 1,
    use_lex: bool = True,
    use_tiers: bool = False,
    rank_bonus_fn=None,
    rank_bonus_weight: float = 1.0,
    seed_factory=None,
    base_p: float = 1.0,
    child_probe=None,
    use_grade: bool = False,
    conn_grade: bool = False,
    tournament_k: int = 2,
    niche_by_signature: bool = False,
    restart_patience: int | None = None,
    restart_elite: int = 1,
    seed_adjacency_aware: bool = True,
    seed_proportion_aware: bool = True,
    enable_reassociate: bool = False,
    enable_shape_repair: bool = False,
    enable_bridge_circulation: bool = False,
    enable_ruin_recreate: bool = False,
    feasibility_filter: bool = False,
    feasibility_max_shape_fails: int | None = None,
    circ_divisor: int = 3,
    leaf_sharing: bool = True,
    leaf_share_factor: int = 3,
    superpose: bool = False,
    multi_use: bool = False,
    depth_balanced: bool = True,
    interior_outside: bool = True,
    outside_divisor: int = 3,
    construction_beam_width: int = 1,
    max_share: int | None = None,
    seed_pop: list[dom.Node] | None = None,
    collapse_insearch: bool = True,
    shapecurve_warmstart: bool = False,
    shapecurve_prune: bool = False,
    assign_solver: str = "greedy",
    enable_reassign: bool = False,
    enable_support_outside: bool = True,
    enable_level_add_migrate: bool = False,
    enable_repair_shaft: bool = True,
    preserve_circulation: bool = False,
    checkpoint=None,
    checkpoint_every: int = 0,
) -> SearchResult:
    """Run the memetic loop from ``seed_root`` until ``budget`` oracle
    evaluations are consumed. Returns the best individual found; its ``root``
    carries the optimised geometry and dumps to a valid ``.dom``.

    ``bootstrap=None`` (default) auto-detects: if ``seed_root`` is an
    undivided bare plot, generates a diverse initial population of ``pop_size``
    random topologies (each with approximately ``bootstrap_n_leaves`` leaves)
    before the memetic loop starts.  Pass ``bootstrap=False`` to force the
    legacy single-seed path (appropriate for warm starts from existing designs).

    ``n_workers=1`` (default) runs serially; ``n_workers > 1`` evaluates
    children in parallel using ``ProcessPoolExecutor``.

    **``n_workers`` is an ALGORITHM parameter, not just a speed knob**
    (homemaker-py-b8g, DESIGN.md §38.17). ``batch_n = min(n_workers, ...)``
    children are bred from ONE population snapshot before any of them is
    admitted, and the shared ``rng`` is consumed in a different pattern, so a
    run at ``n_workers=4`` explores a different trajectory from the same seed at
    ``n_workers=1``. Each worker count is bit-reproducible on its own; results
    from DIFFERENT worker counts are not comparable, and an A/B whose arms differ
    in ``n_workers`` is comparing two algorithms, not two configurations.  The bootstrap batch
    is fully parallel; the main loop generates ``n_workers`` children per
    iteration from the current population snapshot and evaluates them in
    parallel.  Results are admitted in completion order (fastest first), so
    later children in each batch see an already-updated population.

    ``niche_by_signature`` (DESIGN.md §11.5, default ``False`` — REJECTED, kept
    for reuse) replaces the legacy fitness-scalar duplicate guard with structural
    niching: the population holds at most one individual per
    :func:`genome.signature` (topology), keeping the better of any collision, so
    distinct topologies whose fitness scalars coincide (common in the high-fail
    ``0.5^n`` regime) are no longer discarded. ``restart_patience`` (default
    ``None`` = off) triggers a soft restart when the best has not improved for
    that many evals: the top ``restart_elite`` incumbents are kept and the rest of
    the population is refilled with fresh constructive/random seeds, the
    soft-restart analog of urb-evolve's upfront random-population diversity.

    Both default off: §11.5 measured that they raise structural diversity as
    designed (final-population distinct topologies ~5/16 → 16/16) but do **not**
    lower the fail count — a tie within seed noise on blank-slate programme-house
    (mean 12.3 → 12.7) and harbor (95 → 94), with restarts strictly worse. The
    high-fail plateau is therefore not a population-diversity deficit; the lever
    is the canonical encoding (``homemaker-py-9gp``) and richer operators.

    ``max_share`` (homemaker-py-kpu) overrides the evaluator's ``leaf_share_max``
    grain cap for this phase; ``None`` uses the config default. ``seed_pop`` (also
    kpu) supplies an explicit initial population of decoded roots — evaluated
    under this phase's evaluator instead of bootstrapping or single-seeding — so a
    grain-anneal ramp can hand a whole population from one phase to the next.

    ``collapse_insearch`` (homemaker-py-qpk, default on) runs the 94g global
    cell<->room collapse inside every fitness eval instead of once at finish
    time, so search optimises the collapsed objective directly. A/B-validated
    positive on harbor-house (3/3, mean fails 80.3->72.0) and, after the
    homemaker-py-1ph larger-N seed sweep, on programme-house too (11/17
    non-tied wins, mean fails 7.95->7.10) — DESIGN.md §17/§20.

    ``enable_shape_repair`` (homemaker-py-161, EXPERIMENTAL, default off) threads
    a ``fitness.Fitness`` instance into ``operators.mutate`` so the ``shape_rotate``
    and ``deslim`` repair operators (homemaker-py-7fm) can fire during the GA
    instead of no-opping. 7fm's finish-time hill-climb found these operators never
    improve an already-co-evolved layout (every candidate move traded one fail for
    another); this flag tests whether in-search selection pressure lets a
    locally-worse move survive to be completed by a later step or crossover — a
    different regime. Mirrors ``enable_reassociate``'s clean-toggle A/B pattern
    (§12.3, 9gp.2): default off reproduces prior runs byte-for-byte.

    ``enable_bridge_circulation`` (homemaker-py-8sh, EXPERIMENTAL, default off)
    un-mutes the ``bridge_circulation`` repair operator (homemaker-py-qi6
    mechanism (a)): it retypes leaves on the cheapest path between two
    disconnected circulation components to clear a ``level N not connected``
    fail directly, instead of relying on the outer search to discover
    connectivity via a comparator-key gradient (qi6 mechanism (b)/(c), measured
    NEGATIVE — DESIGN.md §18). Gated the same way as ``reassociate`` (zero
    mutation weight unless enabled) rather than ``shape_repair``'s style,
    because it needs no ``fitness.Fitness`` instance — only the tree's own
    adjacency graph — so it is otherwise unconditionally live once landed in
    ``operators.MUTATIONS``.

    ``enable_ruin_recreate`` (homemaker-py-f1d, EXPERIMENTAL, default off) un-
    mutes ``operators.mutate_ruin_recreate``: a large-neighbourhood-search move
    that un-divides one wing of a storey and rebuilds it with the same
    adjacency-aware constructor the seeders use (``operators.
    _assign_adjacency_aware``, seeded from the surviving circulation bordering
    the wing), instead of relying only on the small local mutation operators to
    discover an improving rearrangement. Gated like ``reassociate`` (zero
    mutation weight unless enabled) — it needs only ``reqs``, no
    ``fitness.Fitness`` instance.

    ``construction_beam_width`` (homemaker-py-c94, EXPERIMENTAL, default 1)
    forwarded to ``operators.constructive_topology``/``lift_base_to_storeys``'s
    same-named parameter, in turn ``_assign_adjacency_aware``'s ``beam_width``:
    a width-K beam search over which leaf a room lands on during construction,
    instead of one irrevocable greedy pass. ``1`` (default) reproduces the
    prior greedy seeding exactly.

    ``assign_solver`` (homemaker-py-2g7.5, EXPERIMENTAL, default "greedy")
    forwarded to ``operators.constructive_topology``/``lift_base_to_storeys``'s
    same-named parameter: ``"cpsat"`` replaces the greedy/beam room-code
    placement with an exact OR-Tools CP-SAT solve (DESIGN.md §37.7),
    falling through to the greedy/beam path on any solver failure.
    ``"greedy"`` (default) reproduces prior seeding exactly.

    ``enable_reassign`` (homemaker-py-2g7.5, EXPERIMENTAL, default off)
    un-mutes ``operators.mutate_reassign``: the CP-SAT analogue of
    ``enable_ruin_recreate`` — re-solves one wing's room-code labelling
    exactly instead of un-dividing and regrowing it. Gated the same way as
    ``ruin_recreate`` (zero mutation weight unless enabled).

    ``enable_support_outside`` (homemaker-py-e4r, **default ON since §39.65**)
    keeps ``operators.mutate_support_outside`` live: the repair move aimed at
    ``force_roof_garden``'s ``no outside space`` fail -- it gives a level
    without usable outdoor space some, over enclosed floor, or rescues a
    terrace already stranded over a void. §39.53 established that this
    relation, not the storey count, is what decides the fail, and that nothing
    in the operator set aimed at it.

    **Why this one is on while six siblings are off.** The owner's ruling
    (§39.65): `force_roof_garden` is a criterion the objective scores, and an
    operator set with no move aimed at it is a defect rather than an
    optimisation -- the standing principle, applied to reachability instead of
    to a scoring rule. The six default-off gates are also the evidence: not one
    has ever been promoted, so "off pending an A/B" is where an operator goes to
    be forgotten. `homemaker-py-3wq` is now a confirmation, and
    ``--no-support-outside`` is its control arm.

    Flipping it was only safe once a row recorded the search it was run with
    (§39.65's ``search_commit``/``search_config``); before that this change
    would have altered every future corpus row's meaning invisibly.

    ``enable_repair_shaft`` (homemaker-py-t7q, **default ON**) keeps
    ``operators.mutate_repair_shaft`` live: the move that gives a building back the
    staircase it lost, by CUTTING a ~2.6 m shaft through a column of cells that
    exists at the same address on every storey, opening a MERGED storey back into
    alignment first where it has to (§39.74/§39.75).

    On by default for §39.65's reason, which is the owner's ruling and not a
    measurement: an operator set with no move aimed at a criterion the objective
    scores is a defect rather than an optimisation. `force_roof_garden` got
    `support_outside` on those grounds; `too few stairs` + `staircase volume` --
    x0.0225 together, and 12 of 48 corpus artefacts pay it -- had nothing at all.
    What the container could measure supports it: on children whose shaft one of the
    six exploratory operators had just broken (the realistic mid-search state), the
    repair restores a shaft in 65 of 65 and beats the broken child by a median
    x2.16, better in 35 of 65, best x1280. On CONVERGED shaft-less artefacts it is
    4 of 12, which is the unfavourable case -- those layouts grew around the
    staircase's absence.

    ``--no-repair-shaft`` is the control arm of the A/B that is still owed
    (homemaker-py-t7q): what a move does to a SEARCH is not what it does to one
    layout. The guard that would stop the six operators BREAKING a shaft stays
    unbuilt until then, because removing moves is the half a container cannot
    judge; `mutate_support_outside`'s guard landed anyway, since a repair operator
    trading one hard fail for another is a defect rather than a strategy (§39.74).

    ``enable_level_add_migrate`` (homemaker-py-v2k, EXPERIMENTAL, default off)
    un-mutes ``operators.mutate_level_add_migrate``: one move that adds a storey
    AND migrates whole adjacency groups of rooms into it, against
    ``level_add``'s empty duplicate, which costs 60-98% of the parent's score up
    front and is discarded before any room can follow it up. DESIGN.md §39.70
    measured the far side of that valley (a hand-built 3-storey
    programme-house, 0.416206 with zero fails against the best evolved
    0.220122 with one) and §39.71 measured the operator reaching it from the
    evolved artefacts in a single move. Default off because what it does to a
    SEARCH is a different question from what it does to one layout, and that is
    `homemaker-py-v2k`'s A/B, which needs a real budget -- exactly the "off
    pending an A/B" the paragraph above warns about, so it should not sit here
    long.
    """
    rng = np.random.default_rng(seed)
    inner_kw = dict(_CHILD_INNER_KW, **(inner_kw or {}))
    # §12.3 M3 reassociate (homemaker-py-9gp.2) is default-OFF: force its weight to
    # 0 unless enabled, so the leu.2 baseline reproduces byte-for-byte (the operator
    # never fires) and the A/B is a clean single-variable toggle.
    mutation_weights = dict(_MUTATION_WEIGHTS)
    if not enable_reassociate:
        mutation_weights["reassociate"] = 0.0
    if not enable_bridge_circulation:
        mutation_weights["bridge_circulation"] = 0.0
    if not enable_ruin_recreate:
        mutation_weights["ruin_recreate"] = 0.0
    if not enable_reassign:
        mutation_weights["reassign"] = 0.0
    if not enable_support_outside:
        mutation_weights["support_outside"] = 0.0
    if not enable_level_add_migrate:
        mutation_weights["level_add_migrate"] = 0.0
    # homemaker-py-evxm: the light-well move, default OFF until its A/B. Read
    # from the environment like `operators.CORE_UNDIVIDE_REPAIRED`, so that it
    # reaches every phase of a run without a parameter through each of them.
    if os.environ.get("HOMEMAKER_LIGHT_WELL", "") != "1":
        mutation_weights["light_well"] = 0.0
    # homemaker-py-mtfo: the pivot move, default OFF until its A/B, switched
    # the same way
    if os.environ.get("HOMEMAKER_PIVOT", "") != "1":
        mutation_weights["pivot"] = 0.0
    # homemaker-py-hjc5: the three-cell pivot, the same way
    if os.environ.get("HOMEMAKER_PIVOT3", "") != "1":
        mutation_weights["pivot3"] = 0.0
    # homemaker-py-8wgz: swaps between neighbouring cells, the same way
    if os.environ.get("HOMEMAKER_SWAP_CELLS", "") != "1":
        mutation_weights["swap_cells"] = 0.0
    # homemaker-py-yd6t: a long stair into a stair and a corridor, the same way
    if os.environ.get("HOMEMAKER_SPLIT_STAIR", "") != "1":
        mutation_weights["split_stair"] = 0.0
    # the height move belongs to a search that tunes heights, and to no other
    if not (inner_kw or {}).get("heights"):
        mutation_weights["storey_height"] = 0.0
    if not enable_repair_shaft:
        mutation_weights["repair_shaft"] = 0.0
    # homemaker-py-161: shape_rotate/deslim are gated by operators.mutate itself
    # (fit_ops go to zero probability when fit=None) — only build the Fitness
    # instance, and thus only let them fire, when explicitly enabled.
    # The merge_circulation repair (owner, §39.241) needs the same Fitness to
    # find superfluous cells; it is on by default, so the instance is built
    # whenever either wants it, and the shape repairs are zeroed unless asked.
    merge_circ = os.environ.get("HOMEMAKER_MERGE_CIRCULATION", "1") == "1"
    if not merge_circ:
        mutation_weights["merge_circulation"] = 0.0
    # the remove_token repair (owner, §39.249) needs it too
    remove_token = os.environ.get("HOMEMAKER_REMOVE_TOKEN", "1") == "1"
    if not remove_token:
        mutation_weights["remove_token"] = 0.0
    if not enable_shape_repair:
        mutation_weights["shape_rotate"] = mutation_weights["deslim"] = 0.0
    shape_repair_fit = (
        _fitness_for(str(programme_dir), leaf_sharing, superpose, max_share,
                     conn_grade, collapse_insearch, multi_use)
        if enable_shape_repair or merge_circ or remove_token else None)
    # Optional ranking bonus (DESIGN.md §11.3 Stage 1): bias selection toward
    # individuals with high substrate-readiness via a multiplicative factor
    # (1 + W·bonus) on fitness. The reported fitness/history stay the TRUE
    # fitness; only the comparison key changes. rank_bonus_fn=None (default) ⇒
    # the key is unchanged, so normal/Stage-2/programme-house runs are unaffected.
    def _rank_fitness(ind: Individual) -> float:
        if rank_bonus_fn is None:
            return ind.fitness
        return ind.fitness * (1.0 + rank_bonus_weight * rank_bonus_fn(ind.root))

    # §11.4 graded objective (EXPERIMENT, default off — REJECTED, see DESIGN.md
    # §11.4): a continuous proximity bonus (ind.grade) inserted as a secondary key
    # BENEATH fail-count and ABOVE fitness, ordering neighbours by how close their
    # failing constraints are to satisfaction. Hypothesis was that fitness is
    # ~flat (0.5^n) in the high-fail regime; this was FALSIFIED — within a fixed
    # fail-tier 0.5^n is constant so fitness still spans ~6 orders of magnitude,
    # and grade above it merely displaces that working signal (no plateau escape).
    # Kept default-off for reproducibility. Strictly beneath -n_fails ⇒ the
    # missing-space hierarchy (§6) is preserved and the inner-loop cliff (§5.4)
    # is untouched.
    # homemaker-py-qi6 §18: the connectivity signal rides the same grade channel,
    # so enabling it enables the grade secondary key.
    use_grade = use_grade or conn_grade
    # homemaker-py-2g7.3 (DESIGN.md §37): tiered comparator, EXPERIMENT default off.
    # Splits the flat -n_fails key into (-n_hard, -n_soft) so search budget stops
    # being spent polishing SOFT shape fails (crinkliness/proportion/size/width/
    # edge-too-long/staircase-volume) while HARD structural fails (missing space,
    # wrong/required level, level/circulation/vertical connectivity, adjacency,
    # stairs, covered-outside, storey limits, public access — fitness.py's
    # classify_fail_tier) remain unfixed. Does not change the scalar fitness or
    # total fail count, so the inner-loop 0.5^n cliff protection (§5.4) and the
    # §4.9 outer A/B baseline are untouched when this flag is off.
    if use_lex and use_tiers and use_grade:
        _key = lambda ind: (-ind.n_hard, -ind.n_soft, ind.grade, _rank_fitness(ind))
    elif use_lex and use_tiers:
        _key = lambda ind: (-ind.n_hard, -ind.n_soft, _rank_fitness(ind))
    elif use_lex and use_grade:
        _key = lambda ind: (-ind.n_fails, ind.grade, _rank_fitness(ind))
    elif use_lex:
        _key = lambda ind: (-ind.n_fails, _rank_fitness(ind))
    else:
        _key = lambda ind: _rank_fitness(ind)
    # Always load reqs so bootstrap_n_leaves can be auto-derived from programme.
    reqs = programme.load_programme_dir(programme_dir)
    # Constructive seed must honour storey_minimum, not just level: keys (§12.2).
    min_storeys = programme.storey_minimum(programme_dir)
    if types is None:
        # Urb's generic types are canonically UPPERCASE (get_space_types:
        # qw/C O S/; the corpus is 100% uppercase). Predicates match
        # case-insensitively but Dom->Ratios keys raw strings — mixing cases
        # fragments the class buckets, so never emit lowercase generics.
        types = sorted(reqs) + ["C", "O"]

    do_bootstrap = (not seed_root.divided) if bootstrap is None else bootstrap

    last_checkpoint = [0]        # list so the nested recorder can rebind it

    def _log(msg: str) -> None:
        if log:
            log(msg)

    n_evals = 0
    n_topologies = 0
    last_improve = 0  # n_evals at the last best-fitness improvement (restart clock)
    seen_sigs: set[str] = set()  # §11.5 cumulative distinct topologies ever admitted
    result = SearchResult(best=None, population=[], n_evals=0, n_topologies=0)

    def admit(ind: Individual, pop: list[Individual]) -> str:
        """Returns what became of ``ind`` -- ``best``, ``kept``, ``duplicate``,
        ``rejected`` or ``pruned`` -- for the move log; nothing else reads it."""
        nonlocal n_topologies, last_improve
        n_topologies += 1
        seen_sigs.add(ind.sig)
        # §12.3 pruned by the shape-feasibility filter: counted as an explored
        # topology (so the prune rate is visible) but never bred from or ranked.
        if ind.lineage.startswith("pruned/"):
            return "pruned"
        became_best = False
        if result.best is None or _key(ind) > _key(result.best):
            became_best = True
            result.best = ind
            last_improve = n_evals
            result.history.append((n_evals, ind.fitness, ind.lineage))
            result.diversity_history.append(
                (n_evals, len({p.sig for p in pop} | {ind.sig}), len(seen_sigs)))
            _log(f"[{n_evals:6d} evals] best {ind.fitness:.6g} "
                 f"(fails {ind.n_fails}) via {ind.lineage}")
            # Crash safety for long runs. A 3M-eval search is days of compute
            # whose only output lands at the very end (or on SIGTERM), so an
            # abrupt loss -- a reclaimed container, an OOM, a power cut --
            # takes everything with it. When `checkpoint` is given it is
            # handed the current best at most every `checkpoint_every` evals,
            # so the run always has a recoverable artefact on disk. Rate-limited
            # by evals, not by improvements, because improvements come in
            # bursts early on. A failing checkpoint must never kill the search.
            if checkpoint is not None and (
                    n_evals - last_checkpoint[0] >= checkpoint_every):
                last_checkpoint[0] = n_evals
                try:
                    checkpoint(result.best, n_evals)
                except Exception as exc:                    # noqa: BLE001
                    _log(f"[{n_evals:6d} evals] checkpoint failed: {exc!r}")
        if niche_by_signature:
            # §11.5 structural niching: at most one individual per topology
            # signature, keeping the better of any collision. This preserves
            # STRUCTURAL diversity directly — distinct topologies whose fitness
            # scalars happen to coincide (common in the high-fail 0.5^n regime)
            # are no longer wrongly discarded, and neutral geometry variants of an
            # incumbent topology can never crowd out a rival topology.
            for i, p in enumerate(pop):
                if p.sig == ind.sig:
                    if _key(ind) > _key(p):
                        pop[i] = ind
                        return "best" if became_best else "kept"
                    return "duplicate"
        else:
            # legacy fitness-scalar dedup (population collapse guard —
            # neutral mutations are common, homemaker-py-8cs)
            if any(abs(ind.fitness - p.fitness) <= 1e-9 * max(abs(p.fitness), 1e-300)
                   for p in pop):
                return "best" if became_best else "duplicate"
        if len(pop) < pop_size:
            pop.append(ind)
            return "best" if became_best else "kept"
        worst = min(range(len(pop)), key=lambda i: _key(pop[i]))
        if _key(ind) > _key(pop[worst]):
            pop[worst] = ind
            return "best" if became_best else "kept"
        return "best" if became_best else "rejected"

    pop: list[Individual] = []

    # homemaker-py-psk (island model §14): optional per-child instrumentation
    # hook, default off (no behaviour change). ``child_probe(ind)`` is called
    # once per evaluated child. Used by the island-migration A/B to measure
    # whether area-matched crossover across independently-converged elites EVER
    # yields a child that beats max(parent fails) — distinguishing a mechanistic
    # (alignment) null from a budget null. The crossover parents' fail counts are
    # appended to the child's lineage as ``|pf=a,b`` (only when the probe is set),
    # so the signal survives the ProcessPoolExecutor pickle round-trip that an
    # id(root) key cannot (the worker returns a deserialised, distinct object).

    # Set up optional process pool for parallel child evaluation.
    _pool = None
    if n_workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        _pool = ProcessPoolExecutor(max_workers=n_workers, initializer=_worker_init)

    move_log = _move_logger()

    def _record(ind: Individual, used: int, status: str, parents) -> None:
        a, b = parents if parents is not None else (None, None)
        ind.uid = next(_MOVE_LOG_UID)
        move_log(id=ind.uid, parent=None if a is None else a.uid,
                 parent2=None if b is None else b.uid,
                 evals=n_evals, move=ind.lineage, status=status, used=used,
                 fitness=ind.fitness, fails=list(ind.fails),
                 parent_fitness=None if a is None else a.fitness,
                 parent_fails=None if a is None else list(a.fails),
                 parent2_fails=None if b is None else list(b.fails))

    def _run_batch(
        tasks: list[tuple],  # (root, x0, budget_, inner_kw_, lineage)
        filter_on: bool = False,
        parents: "list | None" = None,  # per task: (parent, second parent or None)
    ) -> None:
        """Evaluate a batch of tasks and admit results; parallel when _pool set.

        ``filter_on`` enables the §12.3 shape-feasibility pre-filter for this
        batch — used for mutation children only, never for the seed/bootstrap or
        restart batches (construction invariants must survive)."""
        nonlocal n_evals
        mx = feasibility_max_shape_fails if (filter_on and feasibility_filter) else None

        def _admit(ind: Individual, k: int) -> str:
            # The guard reads the PRIMARY parent: a crossover child is judged
            # against the parent whose ratios it inherits. A declined child's
            # evaluations are spent; it is never ranked, bred from or best.
            if (parents and parents[k] is not None
                    and not ind.lineage.startswith("pruned/")
                    and guard_declines(ind.fails, parents[k][0].fails, GUARD_CONNECTION)):
                result.n_declined += 1
                return "declined"
            if (GUARD_DOUBLE_LOADED and parents and parents[k] is not None
                    and not ind.lineage.startswith("pruned/")
                    and adds_double_loaded(ind.root, parents[k][0].root)):
                result.n_declined += 1
                return "declined"
            return admit(ind, pop)

        best_nf = result.best.n_fails if result.best is not None else None
        full = [
            (root, programme_dir, x0, budget_, kw_, lin, use_grade,
             mx, best_nf, leaf_sharing, superpose, max_share, conn_grade,
             collapse_insearch, multi_use, shapecurve_warmstart, shapecurve_prune)
            for root, x0, budget_, kw_, lin in tasks
        ]
        if _pool is not None:
            # Submit the whole batch in parallel, but admit results in SUBMISSION
            # order, not completion order (homemaker-py-xcy). ``admit`` is
            # order-sensitive — it accrues ``n_evals`` per result and keeps the
            # FIRST individual of any equal-key tie as ``best`` — so consuming
            # futures as they complete made a parallel run non-reproducible
            # (completion order varies run-to-run; measured 167 vs 161 fails for
            # maple-court seed 0). Iterating ``futs`` in order blocks on each in
            # turn while all still run concurrently, reproducing the serial
            # admission sequence exactly (verified byte-identical .dom).
            futs = [_pool.submit(_evaluate, *t) for t in full]
            for k, f in enumerate(futs):
                ind, used = f.result()
                n_evals += used
                if child_probe is not None:
                    child_probe(ind)
                status = _admit(ind, k)
                if move_log is not None:
                    _record(ind, used, status, parents[k] if parents else None)
        else:
            for k, t in enumerate(full):
                ind, used = _evaluate(*t)
                n_evals += used
                if child_probe is not None:
                    child_probe(ind)
                status = _admit(ind, k)
                if move_log is not None:
                    _record(ind, used, status, parents[k] if parents else None)

    # A fresh seed individual (used for the initial bootstrap and for §11.5
    # restart injections). Mirrors the construction order: custom seed_factory >
    # programme-aware construction > random divide-grown topology.
    prog = {c: r for c, r in reqs.items() if not dom.is_generic(c)}
    n_target = bootstrap_n_leaves or max(len(reqs), 3)

    def _make_seed_task(tag: str) -> tuple:
        if seed_factory is not None:
            # Custom seed (DESIGN.md §11.3 Stage 2: lift the evolved base into a
            # full multi-storey design with the upper room sets instantiated by
            # construction).
            return (seed_factory(rng), None, child_budget, {}, f"lift/{tag}")
        if prog:
            topo = operators.constructive_topology(
                seed_root, reqs, rng, types, min_storeys=min_storeys,
                adjacency_aware=seed_adjacency_aware,
                proportion_aware=seed_proportion_aware,
                circ_divisor=circ_divisor,
                leaf_sharing=leaf_sharing, leaf_share_factor=leaf_share_factor,
                depth_balanced=depth_balanced,
                interior_outside=interior_outside, outside_divisor=outside_divisor,
                construction_beam_width=construction_beam_width,
                multi_use=multi_use, assign_solver=assign_solver,
                preserve_circulation=preserve_circulation)
            if SEED_SOLVER:
                solve_seed(topo, reqs, _fitness_for(
                    str(programme_dir), leaf_sharing, superpose, max_share,
                    conn_grade, collapse_insearch, multi_use)._conf)
            return (topo, None, child_budget, {}, f"construct/{tag}")
        n = int(rng.integers(max(1, n_target - 1), n_target + 2))
        return (random_topology(seed_root, n, rng, types), None, child_budget,
                {}, f"bootstrap/{tag}")

    interrupted = False
    try:
        if seed_pop is not None:
            # homemaker-py-kpu (Schedule B): carry a whole population across a
            # grain-anneal phase change. Each root is re-optimised and re-scored
            # under THIS phase's evaluator (leaf_sharing/max_share) as the initial
            # population, so gross topology/adjacency continuity is preserved while
            # the effective problem is refined — not restarted from a single best.
            _run_batch([(copy.deepcopy(r), None, seed_budget, {},
                         f"anneal-seed/{i}") for i, r in enumerate(seed_pop)])
        elif do_bootstrap:
            # Bootstrap: diverse initial population from random topologies.
            # Each individual is a cold start, so use the exploratory sigma
            # schedule (inner_kw={} → cma_search defaults: sigmas=(0.05, 0.15)).
            # Leaf count varied ±1 around the target to increase structural diversity.
            # Programme-aware constructive seeding (§11.2): when the programme
            # has required spaces, instantiate each by construction so the seed
            # population starts with ~zero missing-space failures instead of a
            # random divide+retype walk that leaves required rooms absent.
            _run_batch([_make_seed_task(str(i)) for i in range(pop_size)])
        else:
            seed_ind, used = _evaluate(copy.deepcopy(seed_root), programme_dir,
                                       x0=None, budget=seed_budget,
                                       inner_kw={}, lineage="seed",
                                       want_grade=use_grade,
                                       leaf_sharing=leaf_sharing,
                                       superpose=superpose,
                                       max_share=max_share,
                                       conn_grade=conn_grade,
                                       collapse_insearch=collapse_insearch,
                                       multi_use=multi_use,
                                       shapecurve_warmstart=shapecurve_warmstart,
                                       shapecurve_prune=shapecurve_prune)
            n_evals += used
            # homemaker-py-dbo3 (DESIGN.md §39.264): the seed's re-tune has no
            # parent, so the connection guard judges it against the seed as it
            # stood. In polish_finish the seed is the main search's best, and an
            # unguarded re-tune disconnected a storey there. Declined, the seed
            # is kept untuned.
            if GUARD_CONNECTION != "off":
                as_is = _score_as_is(copy.deepcopy(seed_root), programme_dir,
                                     want_grade=use_grade, leaf_sharing=leaf_sharing,
                                     superpose=superpose, max_share=max_share,
                                     conn_grade=conn_grade,
                                     collapse_insearch=collapse_insearch,
                                     multi_use=multi_use)
                # One scoring eval, deliberately not counted: counting it would
                # move every run's stopping point, and no earlier race would
                # replay (the halving preflights rely on that).
                if guard_declines(seed_ind.fails, as_is.fails, GUARD_CONNECTION):
                    _log(f"[{n_evals:6d} evals] connection guard ({GUARD_CONNECTION}) "
                         f"declined the seed's re-tune; seed kept as it stood")
                    seed_ind = as_is
            status = admit(seed_ind, pop)
            if move_log is not None:
                _record(seed_ind, used, status, None)

        while n_evals < budget:
            # §11.5 diversity restart: if the best has not improved for
            # restart_patience evals, keep the top restart_elite incumbents and
            # refill the population with fresh constructive/random seeds. This
            # re-injects the upfront structural diversity a single mutation chain
            # loses (the blank-slate gap, §7 Phase 2) — the soft-restart analog of
            # urb-evolve's random initial population. Off by default
            # (restart_patience=None) so existing experiments are unaffected.
            if (restart_patience is not None and pop
                    and n_evals - last_improve >= restart_patience
                    and n_evals + child_budget <= budget):
                keep = sorted(pop, key=_key, reverse=True)[:max(1, restart_elite)]
                pop[:] = keep
                result.n_restarts += 1
                last_improve = n_evals  # reset clock; avoid immediate re-trigger
                n_fresh = min(pop_size - len(pop),
                              max(0, (budget - n_evals) // child_budget))
                _log(f"[{n_evals:6d} evals] restart #{result.n_restarts}: "
                     f"keep {len(keep)}, inject {n_fresh} fresh seeds")
                if n_fresh:
                    _run_batch([_make_seed_task(f"r{result.n_restarts}.{i}")
                                for i in range(n_fresh)])
                continue
            # How many children to generate this iteration: n_workers in parallel,
            # but cap at what the remaining budget can afford (ceiling division).
            batch_n = (
                min(n_workers,
                    max(1, (budget - n_evals + child_budget - 1) // child_budget))
                if _pool is not None else 1
            )
            tasks = []
            bred_from = []
            for _ in range(batch_n):
                if len(pop) >= 2 and rng.random() < p_crossover:
                    a, b = (_tournament(pop, rng, _key, k=tournament_k),
                            _tournament(pop, rng, _key, k=tournament_k))
                    bred_from.append((a, b))
                    child_root, _, desc = operators.crossover(a.root, b.root, rng)
                    if child_probe is not None:
                        desc = f"{desc}|pf={a.n_fails},{b.n_fails}"
                    ratios = {**b.ratios, **a.ratios}  # primary parent wins
                else:
                    parent = _tournament(pop, rng, _key, k=tournament_k)
                    bred_from.append((parent, None))
                    child_root, desc = operators.mutate(
                        parent.root, rng, types, weights=mutation_weights,
                        reqs=reqs, base_p=base_p, fit=shape_repair_fit,
                        fails=parent.fails if AIM_UNDIVIDE else None)
                    # Carry operator-specified ratios for nodes that are genuinely
                    # newly divided (existed as leaves in the parent, are now
                    # divided in the child).  Structural mutations (e.g. swap) can
                    # reveal previously-hidden nodes whose stale pre-writeback
                    # ratios must NOT be propagated — those default to 0.5.
                    parent_lvls = dom.levels(parent.root)
                    new_splits = {
                        (li, path): val
                        for (li, path), val in innerloop.ratio_map(child_root).items()
                        if li >= len(parent_lvls)
                        or not (pn := parent_lvls[li].by_id(path))
                        or not pn.divided
                    }
                    ratios = {**new_splits, **parent.ratios}
                x0 = innerloop.warm_x0(child_root, ratios)
                tasks.append((child_root, x0, child_budget, inner_kw, desc))
            _run_batch(tasks, filter_on=True, parents=bred_from)
    except KeyboardInterrupt:
        interrupted = True
        _log(f"[{n_evals:6d} evals] interrupted — returning best-so-far")
    finally:
        if _pool is not None:
            _pool.shutdown(wait=True)

    result.population = sorted(pop, key=_key, reverse=True)
    if GUARD_CONNECTION != "off":
        _log(f"[{n_evals:6d} evals] connection guard ({GUARD_CONNECTION}) declined "
             f"{result.n_declined} children")
    result.n_evals = n_evals
    result.n_topologies = n_topologies
    result.n_distinct_signatures = len(seen_sigs)
    result.interrupted = interrupted
    return result


def polish_finish(
    result: SearchResult,
    programme_dir: str | Path,
    *,
    polish_budget: int,
    pop_size: int = 8,
    child_budget: int = 80,
    p_crossover: float = 0.2,
    seed: int = 0,
    n_workers: int = 1,
    superpose: bool = False,
    multi_use: bool = False,
    collapse_insearch: bool = True,
    rescore_budget: int = 200,
    log=None,
    inner_kw: dict | None = None,
) -> SearchResult:
    """homemaker-py-3l6: convert a leaf-sharing run's dishonest best into a
    canonically-scored, materialised output.

    A sharing run's internal objective credits a shared leaf (``share=k``) as k
    programme rooms with its size target re-centred on ``k*target``, so
    ``result.best`` looks good internally but is k−1 rooms short per shared leaf
    under the canonical (sharing-off) scorer — the divergence this bug is about.
    This:

    1. **Unfolds** every live shared leaf into k distinct sibling rooms
       (:func:`operators.unfold_shared_leaves`), paying down the materialisation
       deficit that otherwise leaves the de-shared genome deep in the missing-room
       fail hole (yaa: naive warm-start without unfold stalls ~60× worse).
    2. **Polishes** the unfolded genome with a warm-started ``leaf_sharing=False``
       search (``polish_budget`` evals) so the freshly materialised children get
       their proportion/width/size cleaned up. yaa proved this unfold-then-polish
       path catches the direct no-sharing route (harbor-house 4.19e-06).

    With ``polish_budget <= 0`` the polish is skipped: the unfolded genome is just
    re-optimised once and canonically scored (honest output, no extra search —
    used on interrupt). Either way the returned result's ``best.fitness`` is the
    canonical score (leaf_sharing off ⇒ internal == canonical), and eval /
    topology / history accounting is stitched onto the sharing run.
    """
    def _log(msg: str) -> None:
        if log:
            log(msg)

    if result.best is None:
        return result

    unfolded = copy.deepcopy(result.best.root)
    n_created = operators.unfold_shared_leaves(unfolded)
    _log(f"[finish] unfold: materialised {n_created} shared-leaf "
         f"{'copy' if n_created == 1 else 'copies'}")

    if polish_budget > 0:
        r2 = search(
            unfolded, programme_dir, budget=polish_budget, pop_size=pop_size,
            child_budget=child_budget, p_crossover=p_crossover, seed=seed,
            n_workers=n_workers, bootstrap=False, leaf_sharing=False,
            superpose=superpose, multi_use=multi_use,
            collapse_insearch=collapse_insearch, log=log, inner_kw=inner_kw,
        )
    else:
        # No polish: re-optimise the unfolded genome's ratios once and score it
        # canonically so the written .dom and reported fitness are honest.
        ind, used = _evaluate(
            unfolded, programme_dir, x0=None, budget=rescore_budget,
            inner_kw={}, lineage="unfold", leaf_sharing=False, superpose=superpose,
            multi_use=multi_use, collapse_insearch=collapse_insearch)
        r2 = SearchResult(best=ind, population=[ind], n_evals=used, n_topologies=1)
        r2.n_distinct_signatures = 1
        r2.history = [(0, ind.fitness, ind.lineage)]

    # Stitch the polish/rescore onto the sharing run so totals are cumulative and
    # the history shows the phase change (sharing fitness is not comparable to the
    # canonical polish fitness, so the two phases are tagged, not merged linearly).
    r2.history = (
        [(e, f, f"share:{lin}") for e, f, lin in result.history]
        + [(e + result.n_evals, f, f"polish:{lin}") for e, f, lin in r2.history]
    )
    r2.n_evals += result.n_evals
    r2.n_topologies += result.n_topologies
    r2.n_distinct_signatures += result.n_distinct_signatures
    r2.n_restarts += result.n_restarts
    r2.interrupted = r2.interrupted or result.interrupted
    return r2


def collapse_best(
    result: SearchResult,
    programme_dir: str | Path,
    *,
    leaf_sharing: bool = False,
    superpose: bool = False,
    multi_use: bool = False,
    max_share: int | None = None,
    conn_grade: bool = False,
    log=None,
    **collapse_kw,
) -> SearchResult:
    """homemaker-py-94g: finish-time global cell→room collapse on the best layout.

    Relabels the best tree's room cells to the programme rooms they fit best via
    one optimal assignment (hard level constraint, adjacency relaxation, and
    public-access pinning — see :meth:`fitness.Fitness.collapse_global`), keeping
    the result only if the fail count does not increase (:meth:`collapse_finish`).
    A strictly monotone finish-time polish that searches only labels, not
    geometry, so it cannot touch shape-intrinsic fails (long-thin cells, etc.).

    Updates ``result.best`` in place with the canonically re-scored relabelling
    when it helps; otherwise leaves the result untouched.

    homemaker-py-sd3: the evaluator built here is deliberately CANONICAL
    (``collapse_insearch=False``) regardless of whether the run being finished
    used in-search collapse — both the keep-better guard and the reported
    post-collapse fail count must match what ``homemaker-fitness`` reports for
    the written ``.dom`` (no in-search override on disk), not this run's
    in-search objective. ``max_share``/``conn_grade`` are still threaded through
    so the evaluator's config otherwise matches the run (matters when
    ``leaf_sharing`` is on, e.g. a kpu/anneal grain that hasn't been unfolded
    yet, or qi6's graded scalar in the reported grade).
    """
    if result.best is None:
        return result

    fit = _fitness_for(str(programme_dir), leaf_sharing, superpose, max_share,
                       conn_grade, collapse_insearch=False, multi_use=multi_use)
    tree, base_fails, coll_fails, applied = fit.collapse_finish(
        result.best.root, **collapse_kw
    )
    if log:
        verb = "applied" if applied else "reverted — no improvement"
        log(f"[finish] collapse: {base_fails} → {coll_fails} fails ({verb})")
    if applied:
        score, fails, grade = fit.score_with_grade(copy.deepcopy(tree))
        result.best = Individual(
            root=tree,
            fitness=score,
            n_fails=len(fails),
            ratios=result.best.ratios,
            lineage=result.best.lineage + "+collapse",
            grade=grade,
            sig=result.best.sig,
        )
    return result


def search_annealed(
    seed_root: dom.Node,
    programme_dir: str | Path,
    *,
    budget: int,
    polish_budget: int,
    grain_ladder: tuple[int, ...] = (4, 3, 2),
    pop_size: int = 8,
    child_budget: int = 80,
    seed_budget: int = 200,
    p_crossover: float = 0.2,
    seed: int = 0,
    types: list[str] | None = None,
    inner_kw: dict | None = None,
    n_workers: int = 1,
    superpose: bool = False,
    log=None,
    **search_kw,
) -> SearchResult:
    """homemaker-py-kpu (DESIGN.md §16): in-run leaf-share grain annealing.

    Schedule B from ``homemaker-py-yaa``. Instead of a single hard sharing→off
    transition (§15's unfold+polish finish), ramp the leaf-share grain **down**
    across phases within one continuous run — e.g. ``grain_ladder=(4, 3, 2)`` then
    off — carrying the whole population across each step. This is graduated
    non-convexity: the coarse early grain fixes gross topology/adjacency on a
    small effective problem; each step refines it, so no single fitness cliff has
    to be crossed at once.

    Each grain step lowers the evaluator's ``leaf_share_max`` cap and, *before*
    resuming, unfolds every population leaf whose ``share`` exceeds the new cap
    (:func:`operators.unfold_shared_leaves` with ``above=cap``) so the carried
    population stays materialised — the leaves the lower cap would under-credit
    become real rooms instead of fresh missing fails. The final phase de-shares
    entirely (``leaf_sharing=False``, unfold ``above=1``) and polishes under the
    canonical objective, so the returned ``best.fitness`` is the honest canonical
    score exactly as §15's finish guarantees.

    ``grain_ladder`` is deduped and sorted descending; entries < 2 are dropped
    (no-op grain). ``budget`` is split evenly across the sharing phases (remainder
    to the first); ``polish_budget`` funds the final de-share phase (``<= 0`` or an
    interrupt ⇒ unfold + single rescore only, no search — honest but unpolished).
    Extra keyword args forward to :func:`search`.
    """
    def _log(msg: str) -> None:
        if log:
            log(msg)

    ladder = sorted({int(g) for g in grain_ladder if int(g) >= 2}, reverse=True)
    if not ladder:
        # Degenerate ladder (all grains < 2) ⇒ nothing to anneal: a plain
        # no-sharing search over the full budget, honest by construction.
        return search(
            seed_root, programme_dir, budget=budget + max(0, polish_budget),
            pop_size=pop_size, child_budget=child_budget, seed_budget=seed_budget,
            p_crossover=p_crossover, seed=seed, types=types, inner_kw=inner_kw,
            n_workers=n_workers, leaf_sharing=False, superpose=superpose, log=log,
            **search_kw)

    n_phases = len(ladder)
    base = budget // n_phases
    phase_budgets = [base] * n_phases
    phase_budgets[0] += budget - base * n_phases  # remainder to phase 0

    def _stitch(acc: "SearchResult | None", r: SearchResult, tag: str) -> SearchResult:
        """Concatenate phase ``r`` onto ``acc`` with cumulative accounting and a
        tagged history (objectives differ across grains, so histories are tagged
        and concatenated, never merged linearly — as §15's finish does)."""
        r.history = [(e, f, f"{tag}:{lin}") for e, f, lin in r.history]
        r.diversity_history = list(r.diversity_history)
        if acc is None:
            return r
        prev = acc.n_evals
        r.n_evals += prev
        r.n_topologies += acc.n_topologies
        r.n_distinct_signatures += acc.n_distinct_signatures
        r.n_restarts += acc.n_restarts
        r.interrupted = r.interrupted or acc.interrupted
        r.history = acc.history + [(e + prev, f, lin) for e, f, lin in r.history]
        r.diversity_history = (
            acc.diversity_history
            + [(e + prev, d, c) for e, d, c in r.diversity_history])
        return r

    combined: SearchResult | None = None
    prev_pop: list[Individual] = []

    for i, cap in enumerate(ladder):
        if i == 0:
            _log(f"[anneal] phase 1/{n_phases}: grain {cap}, budget "
                 f"{phase_budgets[0]} (construct population)")
            r = search(
                seed_root, programme_dir, budget=phase_budgets[0], pop_size=pop_size,
                child_budget=child_budget, seed_budget=seed_budget,
                p_crossover=p_crossover, seed=seed, types=types, inner_kw=inner_kw,
                n_workers=n_workers, leaf_sharing=True, leaf_share_factor=cap,
                max_share=cap, superpose=superpose, log=log, **search_kw)
        else:
            roots = [copy.deepcopy(ind.root) for ind in prev_pop]
            created = sum(operators.unfold_shared_leaves(rt, above=cap) for rt in roots)
            _log(f"[anneal] phase {i + 1}/{n_phases}: grain {cap}, budget "
                 f"{phase_budgets[i]} — unfolded {created} leaf-"
                 f"{'copy' if created == 1 else 'copies'} (share>{cap})")
            r = search(
                seed_root, programme_dir, budget=phase_budgets[i], pop_size=pop_size,
                child_budget=child_budget, seed_budget=seed_budget,
                p_crossover=p_crossover, seed=seed, types=types, inner_kw=inner_kw,
                n_workers=n_workers, leaf_sharing=True, leaf_share_factor=cap,
                max_share=cap, superpose=superpose, log=log, seed_pop=roots,
                **search_kw)
        combined = _stitch(combined, r, tag=f"g{cap}")
        prev_pop = r.population
        if r.interrupted:
            break

    if combined is None or combined.best is None:
        return combined or SearchResult(
            best=None, population=[], n_evals=0, n_topologies=0)

    # Final honesty phase: de-share entirely. Unfold ALL remaining shared leaves
    # and polish (or just rescore) under the canonical sharing-off objective, so
    # the returned best is the honest canonical score (§15's guarantee).
    if polish_budget > 0 and not combined.interrupted:
        roots = [copy.deepcopy(ind.root) for ind in prev_pop]
        created = sum(operators.unfold_shared_leaves(rt, above=1) for rt in roots)
        _log(f"[anneal] finish: de-share (grain off), polish {polish_budget} "
             f"evals — unfolded {created} leaf-"
             f"{'copy' if created == 1 else 'copies'}")
        r = search(
            seed_root, programme_dir, budget=polish_budget, pop_size=pop_size,
            child_budget=child_budget, seed_budget=seed_budget,
            p_crossover=p_crossover, seed=seed, types=types, inner_kw=inner_kw,
            n_workers=n_workers, leaf_sharing=False, superpose=superpose, log=log,
            seed_pop=roots, **search_kw)
    else:
        best_root = copy.deepcopy(combined.best.root)
        created = operators.unfold_shared_leaves(best_root, above=1)
        _log(f"[anneal] finish: de-share (grain off), rescore only — unfolded "
             f"{created} leaf-{'copy' if created == 1 else 'copies'}")
        # homemaker-py-sd3: forward collapse_insearch/multi_use from the phase
        # kwargs (same family as the collapse_best bug) — omitting them left
        # this rescore silently defaulting to _evaluate's collapse_insearch=True
        # even on a --no-collapse-insearch run, contradicting the run's own
        # objective on interrupt/no-polish exits.
        ind, used = _evaluate(
            best_root, programme_dir, None, x0=None, budget=seed_budget,
            inner_kw={}, lineage="unfold", leaf_sharing=False, superpose=superpose,
            collapse_insearch=search_kw.get("collapse_insearch", True),
            multi_use=search_kw.get("multi_use", False))
        r = SearchResult(best=ind, population=[ind], n_evals=used, n_topologies=1)
        r.n_distinct_signatures = 1
        r.history = [(0, ind.fitness, ind.lineage)]
    return _stitch(combined, r, tag="polish")


def search_staged(
    seed_root: dom.Node,
    programme_dir: str | Path,
    budget: int = 20000,
    pop_size: int = 16,
    child_budget: int = 80,
    seed_budget: int = 300,
    stage1_frac: float = 0.4,
    base_p: float = 0.15,
    rank_bonus_weight: float = 1.0,
    p_crossover: float = 0.2,
    seed: int = 0,
    types: list[str] | None = None,
    inner_kw: dict | None = None,
    log=None,
    n_workers: int = 1,
    use_grade: bool = False,
    tournament_k: int = 2,
    niche_by_signature: bool = False,
    restart_patience: int | None = None,
    restart_elite: int = 1,
    seed_adjacency_aware: bool = True,
    seed_proportion_aware: bool = True,
    enable_reassociate: bool = False,
    enable_shape_repair: bool = False,
    enable_bridge_circulation: bool = False,
    enable_ruin_recreate: bool = False,
    feasibility_filter: bool = False,
    feasibility_max_shape_fails: int | None = None,
    circ_divisor: int = 3,
    leaf_sharing: bool = True,
    leaf_share_factor: int = 3,
    superpose: bool = False,
    multi_use: bool = False,
    depth_balanced: bool = True,
    interior_outside: bool = True,
    outside_divisor: int = 3,
    construction_beam_width: int = 1,
    assign_solver: str = "greedy",
    enable_reassign: bool = False,
    enable_support_outside: bool = True,
    enable_level_add_migrate: bool = False,
    enable_repair_shaft: bool = True,
    collapse_insearch: bool = True,
) -> SearchResult:
    """Staged per-floor topology search (DESIGN.md §11.3, ``homemaker-py-c4c.3``).

    Searches the genome in causal dependency order:

    - **Stage 1** (``stage1_frac`` of the budget): a single-storey base over the
      level-0 room set (a programme auto-derived to a tempdir), ranked with a
      substrate-readiness bonus so the base is selected as a good *substrate* —
      a reserved, vertically-alignable core and enough divisible footprint for the
      upper floors — not merely a good ground floor (anti-bungalow, §4.2).
    - **Stage 2** (remaining budget): the best base is lifted into a full
      multi-storey design with each upper storey's required room set instantiated
      by construction (``operators.lift_base_to_storeys``); the deltas are searched
      with the base kept mutable at low probability (``base_p``).

    Single-storey programmes (e.g. programme-house) have no upper floors to stage,
    so this falls through to a plain :func:`search` — guaranteeing no regression.
    """
    import shutil
    import tempfile

    from . import graph

    reqs = programme.load_programme_dir(programme_dir)
    # Honour storey_minimum even when no room is pinned to an upper level (§12.2):
    # e.g. programme-house is storey_minimum:2 with all rooms level:0, so its
    # valid solutions are multi-storey and it must stage, not fall through.
    n_storeys = max(programme.n_storeys_required(reqs),
                    programme.storey_minimum(programme_dir))

    def _log(msg: str) -> None:
        if log:
            log(msg)

    if n_storeys < 2:
        _log("[staged] single-storey programme — falling back to plain search")
        return search(seed_root, programme_dir, budget=budget, pop_size=pop_size,
                      child_budget=child_budget, seed_budget=seed_budget,
                      p_crossover=p_crossover, seed=seed, types=types,
                      inner_kw=inner_kw, log=log, n_workers=n_workers,
                      use_grade=use_grade, tournament_k=tournament_k,
                      niche_by_signature=niche_by_signature,
                      restart_patience=restart_patience, restart_elite=restart_elite,
                      seed_adjacency_aware=seed_adjacency_aware,
                      seed_proportion_aware=seed_proportion_aware,
                      enable_reassociate=enable_reassociate,
                      enable_shape_repair=enable_shape_repair,
                      collapse_insearch=collapse_insearch,
                      enable_bridge_circulation=enable_bridge_circulation,
                      enable_ruin_recreate=enable_ruin_recreate,
                      feasibility_filter=feasibility_filter,
                      feasibility_max_shape_fails=feasibility_max_shape_fails,
                      circ_divisor=circ_divisor,
                      leaf_sharing=leaf_sharing,
                      leaf_share_factor=leaf_share_factor,
                      superpose=superpose,
                      multi_use=multi_use,
                      depth_balanced=depth_balanced,
                      interior_outside=interior_outside,
                      outside_divisor=outside_divisor,
                      construction_beam_width=construction_beam_width,
                      assign_solver=assign_solver,
                      enable_reassign=enable_reassign,
                      enable_support_outside=enable_support_outside,
                      enable_level_add_migrate=enable_level_add_migrate,
                      enable_repair_shaft=enable_repair_shaft)

    if types is None:
        types = sorted(reqs) + ["C", "O"]
    rng = np.random.default_rng(seed)
    buckets = programme.partition_rooms_by_storey(reqs, n_storeys, rng)

    tmp = Path(tempfile.mkdtemp(prefix="homemaker_stage1_"))
    try:
        programme.write_stage1_programme(programme_dir, tmp, buckets[0])

        # Stage 1 — single-storey base, readiness-biased ranking.
        b1 = max(1, int(budget * stage1_frac))
        _log(f"[staged] stage 1: base floor, budget {b1} "
             f"(rooms {sum(buckets[0].values())}, +readiness bonus)")
        r1 = search(
            seed_root, tmp, budget=b1, pop_size=pop_size,
            child_budget=child_budget, seed_budget=seed_budget,
            p_crossover=p_crossover, seed=seed, types=None,
            inner_kw=inner_kw, log=log, n_workers=n_workers,
            collapse_insearch=collapse_insearch,
            rank_bonus_fn=lambda root: graph.substrate_readiness(root, reqs, n_storeys),
            rank_bonus_weight=rank_bonus_weight,
            tournament_k=tournament_k,
            niche_by_signature=niche_by_signature,
            restart_patience=restart_patience, restart_elite=restart_elite,
            seed_adjacency_aware=seed_adjacency_aware,
            seed_proportion_aware=seed_proportion_aware,
            enable_reassociate=enable_reassociate,
            enable_shape_repair=enable_shape_repair,
            enable_bridge_circulation=enable_bridge_circulation,
            enable_ruin_recreate=enable_ruin_recreate,
            feasibility_filter=feasibility_filter,
            feasibility_max_shape_fails=feasibility_max_shape_fails,
            circ_divisor=circ_divisor,
            leaf_sharing=leaf_sharing,
            leaf_share_factor=leaf_share_factor,
            superpose=superpose,
            multi_use=multi_use,
            depth_balanced=depth_balanced,
            interior_outside=interior_outside,
            outside_divisor=outside_divisor,
            construction_beam_width=construction_beam_width,
            assign_solver=assign_solver,
            enable_reassign=enable_reassign,
            enable_support_outside=enable_support_outside,
            enable_level_add_migrate=enable_level_add_migrate,
            enable_repair_shaft=enable_repair_shaft,
        )
        best_base = r1.best.root
        _log(f"[staged] stage 1 done: base {r1.best.fitness:.6g} "
             f"({r1.best.n_fails} fails), readiness "
             f"{graph.substrate_readiness(best_base, reqs, n_storeys):.3f}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # Stage 2 — lift base into full multi-storey, search deltas, base low-prob.
    b2 = max(1, budget - r1.n_evals)
    upper = buckets[1:]

    def _seed_factory(rng2):
        return operators.lift_base_to_storeys(
            best_base, upper, rng2, types, reqs=reqs,
            adjacency_aware=seed_adjacency_aware,
            proportion_aware=seed_proportion_aware,
            circ_divisor=circ_divisor,
            leaf_sharing=leaf_sharing, leaf_share_factor=leaf_share_factor,
            depth_balanced=depth_balanced,
            interior_outside=interior_outside, outside_divisor=outside_divisor,
            construction_beam_width=construction_beam_width,
            multi_use=multi_use, assign_solver=assign_solver)

    _log(f"[staged] stage 2: upper floors as deltas, budget {b2}, base_p {base_p}")
    r2 = search(
        best_base, programme_dir, budget=b2, pop_size=pop_size,
        child_budget=child_budget, seed_budget=seed_budget,
        p_crossover=p_crossover, seed=seed, types=types,
        inner_kw=inner_kw, log=log, n_workers=n_workers,
        collapse_insearch=collapse_insearch,
        bootstrap=True, seed_factory=_seed_factory, base_p=base_p,
        # §11.4: the graded objective targets the dense two-floor quality-fail
        # regime, which is Stage 2. Stage 1 keeps its readiness-biased key so the
        # substrate-selection semantics (§11.3) are unchanged.
        use_grade=use_grade, tournament_k=tournament_k,
        niche_by_signature=niche_by_signature,
        restart_patience=restart_patience, restart_elite=restart_elite,
        enable_reassociate=enable_reassociate,
        enable_shape_repair=enable_shape_repair,
        enable_bridge_circulation=enable_bridge_circulation,
        enable_ruin_recreate=enable_ruin_recreate,
        feasibility_filter=feasibility_filter,
        feasibility_max_shape_fails=feasibility_max_shape_fails,
        circ_divisor=circ_divisor,
        leaf_sharing=leaf_sharing,
        leaf_share_factor=leaf_share_factor,
        superpose=superpose,
        multi_use=multi_use,
        depth_balanced=depth_balanced,
        interior_outside=interior_outside,
        outside_divisor=outside_divisor,
        construction_beam_width=construction_beam_width,
        assign_solver=assign_solver,
        enable_reassign=enable_reassign,
        enable_support_outside=enable_support_outside,
        enable_level_add_migrate=enable_level_add_migrate,
        enable_repair_shaft=enable_repair_shaft,
    )

    # Stitch the two stages into one accounting (total evals, tagged history).
    r2.n_evals += r1.n_evals
    r2.n_topologies += r1.n_topologies
    r2.n_distinct_signatures += r1.n_distinct_signatures
    r2.n_restarts += r1.n_restarts
    r2.history = (
        [(e, f, f"S1:{lin}") for e, f, lin in r1.history]
        + [(e + r1.n_evals, f, f"S2:{lin}") for e, f, lin in r2.history]
    )
    r2.diversity_history = (
        [(e, d, c) for e, d, c in r1.diversity_history]
        + [(e + r1.n_evals, d, c) for e, d, c in r2.diversity_history]
    )
    return r2
