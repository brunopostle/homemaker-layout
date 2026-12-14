"""homemaker-evolve — memetic layout search starting from a .dom file.

Usage (module):
  python -m homemaker.evolve seed.dom [options]

When installed via pip install -e .:
  homemaker-evolve seed.dom [options]

Positional arguments:
  seed.dom            starting design file

Options:
  --programme-dir DIR  programme directory with patterns.config / costs.config
                       (default: parent directory of seed.dom)
  --budget N           evaluation budget (default: $HOMEMAKER_BUDGET or 20000)
  --pop N              population size   (default: $HOMEMAKER_POP or 16)
  --child-budget N     per-child budget  (default: $HOMEMAKER_CHILD_BUDGET or 80)
  --workers N          parallel workers  (default: $HOMEMAKER_WORKERS or 1)
  --seed N             RNG seed          (default: $HOMEMAKER_SEED or 0)
  --polish-budget N    after a leaf-sharing run, unfold the shared leaves and
                       run N extra no-sharing evals so the written .dom is honest
                       under the canonical scorer (homemaker-py-3l6). -1 = auto
                       (budget//2); 0 = unfold + rescore only. Ignored with
                       --no-leaf-sharing.  (default: $HOMEMAKER_POLISH_BUDGET or -1)
  --output PATH        output .dom path  (default: <seed_stem>_evolved.dom
                                          next to seed; use - for stdout)

Progress is printed to stderr; the .dom is written on completion or interrupt.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import time
from pathlib import Path

from . import dom, driver
from . import fitness as _fitness


def _env_int(name: str, default: int) -> int:
    v = os.environ.get(name)
    return int(v) if v is not None else default


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="homemaker-evolve",
        description="Memetic building-layout search over slicing trees.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("seed_dom", type=Path,
                   help="seed .dom file to start search from")
    p.add_argument("--programme-dir", type=Path, default=None, metavar="DIR",
                   help="programme directory (default: parent of seed.dom)")
    p.add_argument("--budget", type=int,
                   default=_env_int("HOMEMAKER_BUDGET", 20000),
                   metavar="N", help="evaluation budget")
    p.add_argument("--pop", type=int,
                   default=_env_int("HOMEMAKER_POP", 16),
                   metavar="N", help="population size")
    p.add_argument("--child-budget", type=int,
                   default=_env_int("HOMEMAKER_CHILD_BUDGET", 80),
                   metavar="N", help="per-child evaluation budget")
    p.add_argument("--checkpoint-every", type=int, default=0, metavar="N",
                   help="write the best-so-far .dom every N evals (0 = off). "
                        "Crash safety for long runs: without it the only "
                        "output lands at the end, so a reclaimed container or "
                        "an OOM loses the whole search.")
    p.add_argument("--workers", type=int,
                   default=_env_int("HOMEMAKER_WORKERS", 1),
                   metavar="N", help="parallel worker processes")
    p.add_argument("--seed", type=int,
                   default=_env_int("HOMEMAKER_SEED", 0),
                   metavar="N", help="RNG seed")
    p.add_argument("--leaf-sharing", action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_LEAF_SHARING", True),
                   help="collapse same-code rooms into fewer, larger shared "
                        "leaves (erc.3, §13.3); --no-leaf-sharing for the strict "
                        "per-leaf baseline (default: on)")
    p.add_argument("--leaf-share-factor", type=int,
                   default=_env_int("HOMEMAKER_LEAF_SHARE_FACTOR", 3),
                   metavar="N",
                   help="global sharing grain: 0 = per-code opt-in only (share a "
                        "code iff its programme entry sets 'share: N>=2'); N>=2 = "
                        "share every sized code at grain N, with a code's explicit "
                        "'share' overriding (share:1 opts out) (default: 3)")
    p.add_argument("--superpose", action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_SUPERPOSE", False),
                   help="type superposition (9o5): interchangeable codes (similar "
                        "requirements) form equivalence classes and each candidate "
                        "collapses every superposed leaf to its best in-class usage "
                        "before scoring (default: off)")
    p.add_argument("--multi-use", action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_MULTI_USE", False),
                   help="homemaker-py-1s3 (§26 path b): multi-use leaves as a "
                        "PERMANENT design goal. Codes declaring a mutual "
                        "'co_locate' (and passing interchangeable()'s S1-S4 "
                        "bounds) may be fused onto one leaf at construction time, "
                        "surviving unchanged into the output (unlike --superpose's "
                        "per-eval collapse to a single usage) (default: off)")
    p.add_argument("--shapecurve-warmstart", dest="shapecurve_warmstart",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_SHAPECURVE_WARMSTART", False),
                   help="homemaker-py-6xh (DESIGN.md §37.2/§37.4): warm-start "
                        "each child's inner-loop ratio search from the exact "
                        "Otten/Stockmeyer shape-curve DP solution instead of "
                        "the proportion-aware target-geometry seed, when the "
                        "topology is eligible (single storey, no leaf-sharing/"
                        "superpose/max-share/multi-use — none of which the DP "
                        "models). Falls through to today's start unchanged when "
                        "ineligible or DP-infeasible (default: off)")
    p.add_argument("--shapecurve-prune", dest="shapecurve_prune",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_SHAPECURVE_PRUNE", False),
                   help="homemaker-py-wkh (DESIGN.md §37.5): use the shape-curve "
                        "DP's exact feasible/infeasible verdict alongside the "
                        "existing predicted_shape_fails pre-filter (a no-op "
                        "unless the driver.search()-level feasibility_filter is "
                        "also on -- not yet exposed as its own CLI flag). A "
                        "DP-feasible verdict vetoes a heuristic-triggered prune "
                        "outright (a real shape-feasible point exists, so the "
                        "heuristic's high count was a false signal); a "
                        "DP-infeasible verdict prunes immediately only when the "
                        "incumbent already has zero total fails (exact: "
                        "DP-infeasible proves the shape-fail floor is >=1); "
                        "otherwise falls through to today's heuristic-count "
                        "decision unchanged (default: off)")
    p.add_argument("--conn-grade", dest="conn_grade",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_CONN_GRADE", False),
                   help="homemaker-py-qi6 (§18): graded circulation-connectivity "
                        "signal. Adds a secondary comparator key (beneath fail "
                        "count, above fitness) = per-level largest-circ-component "
                        "fraction, giving the search a gradient toward connected "
                        "circulation that the binary 'not connected' fail lacks. "
                        "Does not change the scalar fitness or fail count "
                        "(default: off)")
    p.add_argument("--native", dest="native",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_NATIVE", False),
                   help="homemaker-py-8b2u (DESIGN.md §39.104): search a NATIVE "
                        "rectangle-frame tree -- every cut a line across the "
                        "frame rectangle, every cell cropped to the plot -- and "
                        "write format v2. The seed is converted if it is not "
                        "native already. The orthogonal-division switch is not "
                        "consulted. A ratio then means a fraction of the "
                        "rectangle, not of a cropped edge, so this is a different "
                        "search from the default on any plot that is not a "
                        "rectangle (default: off)")
    p.add_argument("--use-tiers", dest="use_tiers",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_USE_TIERS", False),
                   help="homemaker-py-2g7.3 (DESIGN.md §37): hard/soft fail "
                        "tiering. Outer comparator becomes (-n_hard, -n_soft, "
                        "fitness) instead of (-n_fails, fitness), so budget "
                        "stops being spent polishing SOFT shape fails "
                        "(crinkliness/proportion/size/width/edge-too-long/"
                        "staircase-volume) while HARD structural fails (missing "
                        "space, wrong/required level, level/circulation/vertical "
                        "connectivity, adjacency, stairs, covered-outside, "
                        "storey limits, public access) remain unfixed. Does not "
                        "change the scalar fitness or total fail count "
                        "(default: off)")
    p.add_argument("--rank", choices=("fails", "tiers", "score"),
                   default=os.environ.get("HOMEMAKER_RANK", "fails"),
                   help="homemaker-py-5fje.14 (DESIGN.md §39.218): how the outer "
                        "search ranks designs. 'fails' is (-n_fails, score), the "
                        "default; 'tiers' is (-n_hard, -n_soft, score), the same as "
                        "--use-tiers; 'score' is the score alone, so the fail count "
                        "matters only through it. Which one a programme-centric "
                        "score (--aggregation P1/P2) wants is an experiment, not a "
                        "default (default: $HOMEMAKER_RANK or fails)")
    p.add_argument("--aggregation", choices=("A0", "P1", "P2"), default=None,
                   help="homemaker-py-5fje.14 (DESIGN.md §39.217-§39.218): how a "
                        "design's score is added up -- A0 today's value / cost x "
                        "0.5^fails, P1/P2 the programme-centric candidates. Sets "
                        "$HOMEMAKER_AGGREGATION for this run and its workers. It "
                        "changes the OBJECTIVE, and the stamp carries it as +P1 "
                        "(default: $HOMEMAKER_AGGREGATION, else the config's, A0)")
    p.add_argument("--aggregation-phi", dest="aggregation_phi", type=float,
                   default=None,
                   help="the P arms' floor on each factor of a room's satisfaction; "
                        "1e-20 is Phase 1's P1u (default: $HOMEMAKER_AGGREGATION_PHI, "
                        "else 1e-3)")
    p.add_argument("--bridge-circulation", dest="bridge_circulation",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_BRIDGE_CIRCULATION", True),
                   help="homemaker-py-8sh (qi6 mechanism (a) follow-on): "
                        "explicit repair mutation that retypes the cheapest "
                        "path between two disconnected circulation components "
                        "to circulation, directly clearing a 'level N not "
                        "connected' fail instead of relying on the qi6 graded "
                        "comparator key (measured negative, §18). On by default with --bridge-cut, cost 6 and the pieces guard: owner's ruling on §39.276, the combination with the best final design "
                        "(default: on)")
    p.add_argument("--ruin-recreate", dest="ruin_recreate",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_RUIN_RECREATE", False),
                   help="homemaker-py-f1d: large-neighbourhood-search repair "
                        "mutation that un-divides one wing of a storey and "
                        "rebuilds it with the adjacency-aware constructor "
                        "(seeded from the surviving circulation bordering the "
                        "wing), applying the one construction technique with a "
                        "track record repeatedly during search instead of only "
                        "at seeding (default: off)")
    p.add_argument("--core-undivide-repaired", dest="core_undivide_repaired",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_CORE_UNDIVIDE_REPAIRED", True),
                   help="homemaker-py-w4e (DESIGN.md §39.106, §39.129): run "
                        "core_undivide as its docstring describes it -- the "
                        "inverse of core_divide. --no-core-undivide-repaired is "
                        "the operator as shipped until 2026-10, which almost "
                        "never fired and would have replaced the staircase with "
                        "a room if it had. The A/B resolved nothing either way; "
                        "adopted on correctness (default: on)")
    p.add_argument("--label-writeback", dest="label_writeback",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_LABEL_WRITEBACK", True),
                   help="homemaker-py-urzf.1 (DESIGN.md §39.130, §39.152): after "
                        "each child is tuned, write the scorer's room labels "
                        "back to it, so operators read the rooms that were "
                        "scored and not the ones the child was bred with. The "
                        "score does not move. The A/B resolved nothing in fails "
                        "and ran 4%% faster; adopted (default: on)")
    p.add_argument("--aim-undivide", dest="aim_undivide",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_AIM_UNDIVIDE", True),
                   help="homemaker-py-iplo (DESIGN.md §39.123): half of "
                        "undivide's draws remove a wall beside a cell that is "
                        "FAILING, chosen from the parent's fail lines; the "
                        "other half pick as before. At 48 pairs on "
                        "programme-house the score resolved in its favour and "
                        "fails did not (§39.156); adopted (default: on)")
    p.add_argument("--seed-solver", dest="seed_solver",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_SEED_SOLVER", False),
                   help="homemaker-py-8b2u.21 (DESIGN.md §39.118): size each "
                        "constructed seed with the ratio solver before it is "
                        "first evaluated. Seeds only, never children. The A/B "
                        "that decides it has not been run (default: off)")
    p.add_argument("--tune-heights", dest="tune_heights",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_TUNE_HEIGHTS", False),
                   help="homemaker-py-y4p4.2 (DESIGN.md §39.128), owner's "
                        "ruling: let the inner loop tune each storey's "
                        "floor-to-floor height with the walls, so a deep room "
                        "can earn its daylight by a higher ceiling. Within the "
                        "brief's storey_height_min / storey_height_max "
                        "(default 2.7-3.9 m) in whole storey_height_module "
                        "courses (default 75 mm), §39.153. Its A/B "
                        "(§39.152, before the cap) was worse on "
                        "programme-house hard fails (default: off)")
    p.add_argument("--light-well", dest="light_well",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_LIGHT_WELL", False),
                   help="homemaker-py-evxm: a move that cuts a well of outdoor "
                        "space, open to the sky, beside a cell no daylight "
                        "reaches -- the owner's alley (DESIGN.md §39.125). "
                        "Its A/B on harbor-house (§39.152, n = 4) was null "
                        "(default: off)")
    p.add_argument("--retype-kind", dest="retype_kind",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_RETYPE_KIND", False),
                   help="homemaker-py-urzf.2 (DESIGN.md §39.154): retype and "
                        "level_retype change only a cell's kind (a room, C or "
                        "O), never one room into another, which is the "
                        "scorer's relabelling's to choose and which it erased "
                        "in 28-70%% of draws. Changes what a search does; the "
                        "A/B has not been run (default: off)")
    p.add_argument("--guard-connection", dest="guard_connection", nargs="?",
                   const="connected", type=driver.guard_mode, metavar="MODE",
                   default=driver.guard_mode(
                       os.environ.get("HOMEMAKER_GUARD_CONNECTION", "pieces")),
                   help="homemaker-py-2g7.13.1.10 (DESIGN.md §39.167): decline "
                        "a child that leaves a storey 'not connected' which "
                        "its parent had connected; the objective is unchanged. "
                        "MODE 'connected' guards only a parent with every "
                        "storey connected (owner's ruling, §39.179); 'any' "
                        "guards every parent, as §39.173/§39.178 raced it; "
                        "'pieces' also declines a storey split into more "
                        "pieces (homemaker-py-h3ie), the default since the "
                        "owner's ruling on §39.276; a bare --guard-connection "
                        "means 'connected'; 'off' is no guard (default: pieces)")
    p.add_argument("--no-guard-connection", dest="guard_connection",
                   action="store_const", const="off",
                   help="the same as --guard-connection=off")
    p.add_argument("--adjacency-as-scored", dest="adjacency_as_scored",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_ADJACENCY_AS_SCORED", True),
                   help="the collapse and the CP-SAT labellings credit an "
                        "adjacency as the scorer does: a public room meets 'c' "
                        "(§39.285), a store's 'c' is met through any room but a "
                        "bedroom or a public room, and the collapse credits "
                        "'street' (homemaker-py-28nc; on since §39.289; "
                        "default: on)")
    p.add_argument("--guard-double-loaded", dest="guard_double_loaded",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_GUARD_DOUBLE_LOADED", True),
                   help="decline a child with more metres of double-loaded "
                        "corridor than its parent (homemaker-py-srl0; on by "
                        "the owner's ruling, §39.241; default: on)")
    p.add_argument("--pivot", dest="pivot",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_PIVOT", False),
                   help="homemaker-py-mtfo: a move that turns a grid of four "
                        "quadrants on its other axis -- halves left and right "
                        "become halves top and bottom -- keeping every "
                        "quadrant's plan area and what is inside it. "
                        "Changes what a "
                        "search does; the A/B that decides it has not been "
                        "run (default: off)")
    p.add_argument("--pivot3", dest="pivot3",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_PIVOT3", False),
                   help="homemaker-py-hjc5: a move that shifts the T where three "
                        "cells meet -- A beside B over C becomes A and B over C "
                        "-- keeping every cell's plan area and what is inside it. "
                        "Changes what a search does; the A/B that decides it has "
                        "not been run (default: off)")
    p.add_argument("--swap-cells", dest="swap_cells",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_SWAP_CELLS", False),
                   help="homemaker-py-8wgz: a move that swaps the labels of two "
                        "neighbouring cells of different kinds, or cycles three or "
                        "four. Changes what a search does; the A/B that decides "
                        "it has not been run (default: off)")
    p.add_argument("--merge-circulation", dest="merge_circulation",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_MERGE_CIRCULATION", True),
                   help="a repair move that gives a `superfluous circulation` "
                        "cell to the cell beside it (owner's ruling, §39.241; "
                        "default: on)")
    p.add_argument("--remove-token", dest="remove_token",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_REMOVE_TOKEN", True),
                   help="a repair move that gives a token room's cell (under "
                        "token_fraction of its target, or a sliver) to the "
                        "cell beside it (owner's ruling, §39.249; default: on)")
    p.add_argument("--bridge-outside-cost", dest="bridge_outside_cost", type=float,
                   default=float(os.environ.get("HOMEMAKER_BRIDGE_OUTSIDE_COST", "6")),
                   help="homemaker-py-c0jw (DESIGN.md §39.267): what a "
                        "bridge_circulation path pays to cross an outside (O) "
                        "cell; a required room pays 5, anything else 1. 0, the "
                        "original, routes bridges over courtyards (default: 6, §39.276)")
    p.add_argument("--bridge-cut", dest="bridge_cut",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_BRIDGE_CUT", True),
                   help="homemaker-py-c0jw (DESIGN.md §39.267): bridge_circulation "
                        "cuts a corridor strip through each cell instead of "
                        "retyping it whole; at the partial-cover objective the "
                        "better bridge (§39.274, §39.276) (default: on)")
    p.add_argument("--split-stair", dest="split_stair",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_SPLIT_STAIR", True),
                   help="homemaker-py-yd6t: a move that splits a long stair into a "
                        "stair and a circulation cell on every storey it climbs. "
                        "Default on since §39.231 (owner's ruling, §39.198: "
                        "switched on with the next change that forced new "
                        "controls, which was the roof/slab/corner cost)")
    p.add_argument("--repair-shaft", dest="repair_shaft",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_REPAIR_SHAFT", True),
                   help="homemaker-py-t7q (DESIGN.md §39.74): repair mutation "
                        "that gives a building back the staircase it lost, by "
                        "cutting a ~2.6 m shaft through a column of cells that "
                        "exists at the same address on every storey. §39.73 "
                        "measured seven live operators leaving a building with no "
                        "shaft at all in 6-14%% of draws, and 12 of 48 corpus "
                        "artefacts in that state, paying x0.0225 for it. ON by "
                        "default on §39.65's ruling (an operator set that cannot "
                        "reach a scored criterion is a defect, not an "
                        "optimisation); --no-repair-shaft is the control arm of "
                        "the A/B still owed")
    p.add_argument("--level-add-migrate", dest="level_add_migrate",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_LEVEL_ADD_MIGRATE", False),
                   help="homemaker-py-v2k (DESIGN.md §39.70/§39.71): compound "
                        "mutation that adds a storey AND migrates whole "
                        "adjacency groups of rooms into it, keeping the stair "
                        "stack, voiding the addresses over the terraces it "
                        "leaves behind, and assigning the new storey with the "
                        "adjacency-aware constructor. `level_add` alone "
                        "duplicates the top storey empty, which costs 60-98%% of "
                        "the parent's score before any room can follow, so 35 "
                        "of 36 corpus artefacts sit at their storey_minimum "
                        "(default: off)")
    p.add_argument("--support-outside", dest="support_outside",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_SUPPORT_OUTSIDE", True),
                   help="homemaker-py-e4r (DESIGN.md §39.53): repair mutation "
                        "aimed at the 'level N no outside space' fail -- it "
                        "gives a level without usable outdoor space some, on a "
                        "leaf that is supported from below, or rescues a "
                        "terrace already stranded over a void by swapping it "
                        "onto solid floor or building under it. §39.53's A/B "
                        "showed the fail is decided by what sits UNDER the "
                        "outdoor space, not by the storey count, and that no "
                        "operator aimed at that relation. ON by default since "
                        "§39.65 (owner's ruling: an operator set that cannot "
                        "reach a scored criterion is a defect, not an "
                        "optimisation); --no-support-outside is the control arm "
                        "for homemaker-py-3wq (default: on)")
    p.add_argument("--collapse-insearch", dest="collapse_insearch",
                   action=argparse.BooleanOptionalAction,
                   default=_env_bool("HOMEMAKER_COLLAPSE_INSEARCH", True),
                   help="homemaker-py-qpk (§17 follow-on): run the 94g global "
                        "cell→room collapse inside every fitness eval instead of "
                        "once at finish time, so search optimises the collapsed "
                        "objective directly. A/B-validated positive on both "
                        "harbor-house (3/3, mean fails 80.3→72.0) and, after the "
                        "homemaker-py-1ph larger-N sweep, programme-house (11/17 "
                        "non-tied wins, mean fails 7.95→7.10) (default: on)")
    p.add_argument("--anneal-grain", type=str,
                   default=os.environ.get("HOMEMAKER_ANNEAL_GRAIN"),
                   metavar="LADDER",
                   help="homemaker-py-kpu (Schedule B): in-run leaf-share grain "
                        "annealing. A descending comma-separated grain ladder (e.g. "
                        "'4,3,2') ramped down across phases within one run, "
                        "unfolding leaves that exceed each new cap and carrying the "
                        "population across steps, then a de-share polish. Implies "
                        "leaf-sharing; --budget is split across the sharing phases "
                        "and --polish-budget funds the final de-share phase. Unset "
                        "(default) = the single-transition §15 finish.")
    p.add_argument("--polish-budget", type=int,
                   default=_env_int("HOMEMAKER_POLISH_BUDGET", -1),
                   metavar="N",
                   help="homemaker-py-3l6: after a leaf-sharing run, unfold the "
                        "shared leaves and run this many extra evals of "
                        "no-sharing local search to clean up the materialised "
                        "rooms before write, so the output is honest under the "
                        "canonical scorer. -1 = auto (budget//2); 0 = unfold + "
                        "rescore only, no polish. Ignored with --no-leaf-sharing "
                        "(default: -1)")
    p.add_argument("--collapse", action=argparse.BooleanOptionalAction,
                   default=True,
                   help="homemaker-py-94g: finish-time global cell→room collapse — "
                        "relabel the best layout's room cells to the programme "
                        "rooms they fit best (level + adjacency + public-access "
                        "constrained), kept only if it does not increase the fail "
                        "count. Labels only, never geometry (default: on)")
    p.add_argument("--collapse-local-search", dest="collapse_local_search",
                   action=argparse.BooleanOptionalAction, default=True,
                   help="homemaker-py-9wi/cdl: run the 2-opt adjacency polish "
                        "past collapse_global's Jacobi fixpoint as part of "
                        "--collapse. A 46-file A/B sweep (harbor-house + "
                        "programme-house) found 0 regressions, 2 improvements "
                        "(default: on). Ignored if --no-collapse")
    p.add_argument("--output", type=Path, default=None, metavar="PATH",
                   help="output .dom path (- for stdout)")
    return p.parse_args(argv)


def _preflight(programme_dir) -> None:
    """Warn before the run if the programme cannot fit its plot (homemaker-py-tdp).

    Three checks, cheap and closed-form (DESIGN.md §38.3/§39.11/§39.17). None
    can be fixed by searching harder, so it is worth saying so up front rather
    than letting a multi-hour run bottom out against it:

    1. does the demanded floor area fit the plot at all;
    2. is there enough daylit wall for that area, given every interior leaf
       needs ``L >= A/(1.6202*h)`` before it fails crinkliness;
    3. the same question for the GROUND FLOOR alone. Check 2 divides the
       demand evenly across storeys, but a programme pins rooms to level 0
       with ``level: 0`` and the ground floor is the one storey that cannot be
       made smaller or set back to buy itself more perimeter. Averaging hides
       that: harbor-house and maple-court both pass check 2 comfortably while
       their pinned ground floors are short by 18 m and 30 m of daylit wall
       (§39.17), which is where their whole crinkliness residual lives.

    "Daylit" is measured exactly as ``Fitness.area_outside`` does: an external
    boundary counts unless its perimeter type is ``private`` or ``fortified``.

    Advisory only — it never blocks a run, since an author may deliberately be
    exploring an over-tight brief.
    """
    from . import geometry
    from . import programme as _prog

    try:
        root = dom.load(f"{programme_dir}/init.dom")
        per = root.perimeter or {}
        daylit = sum(geometry.edge_length(root, e) for e in range(4)
                     if (per.get(geometry.boundary_id(root, e)) or "").lower()
                     not in ("private", "fortified"))
        plot = geometry.area(root)
        height = root.height or 3.0
        reqs = _prog.load_programme_dir(str(programme_dir))
        storeys = max(_prog.n_storeys_required(reqs),
                      _prog.storey_minimum(str(programme_dir)))
        built = sum(r.size * r.count for r in reqs.values()) / max(storeys, 1)
        from .fitness import Fitness, load_config
        conf, cost = load_config(str(programme_dir))
        spaces = Fitness(conf, cost).spaces
        pinned = sum(r.size * r.count for code, r in reqs.items()
                     if (spaces.get(code) or {}).get("level") == 0)
    except Exception:
        return                              # advisory only; never block a run

    if not plot or not daylit:
        return

    if built > plot:
        print(f"WARNING: programme demands {built:.0f} m2 per storey on a "
              f"{plot:.0f} m2 plot ({100 * built / plot:.0f}%). Every room will "
              f"be squeezed below its target however long the search runs. "
              f"(DESIGN.md §39.11)", file=sys.stderr)
    needed = built / (1.6202 * height)
    if needed > daylit:
        court = (needed - daylit) * 1.5
        note = (f", but only {plot - built:.0f} m2 of plot is spare"
                if court > plot - built else "")
        print(f"WARNING: {built:.0f} m2 per storey needs ~{needed:.0f} m of daylit "
              f"wall; the plot's non-private perimeter gives {daylit:.0f} m. "
              f"Roughly {court:.0f} m2 of courtyard closes the gap{note}. "
              f"(DESIGN.md §38.3)", file=sys.stderr)

    # ...and the same question for the one storey that cannot set itself back.
    ground = pinned / (1.6202 * height)
    if pinned and ground > daylit:
        # a square courtyard of area x contributes its whole perimeter, 4*sqrt(x)
        court = ((ground - daylit) / 4.0) ** 2
        print(f"WARNING: {pinned:.0f} m2 is pinned to level 0 by the programme and "
              f"needs ~{ground:.0f} m of daylit wall, against the {daylit:.0f} m the "
              f"plot perimeter gives. The ground floor cannot set itself back to "
              f"buy more, so a square courtyard of roughly {court:.0f} m2 "
              f"({court ** 0.5:.1f} m a side) is what closes it. "
              f"(DESIGN.md §39.17)", file=sys.stderr)


def _dumps(root) -> str:
    """A native tree has no v1 form to speak of; it is written as format v2."""
    return dom.dumps(root, version=2 if root.plot is not None else 1)


def main(argv=None) -> int:
    args = _parse_args(argv)

    # The repaired core_undivide is a switch in `operators`, read from the
    # environment so that it reaches worker processes; the flag sets both.
    from . import operators
    os.environ["HOMEMAKER_CORE_UNDIVIDE_REPAIRED"] = "1" if args.core_undivide_repaired else "0"
    operators.CORE_UNDIVIDE_REPAIRED = bool(args.core_undivide_repaired)
    # read by driver.search in every phase and by worker processes
    os.environ["HOMEMAKER_LIGHT_WELL"] = "1" if args.light_well else "0"
    os.environ["HOMEMAKER_RETYPE_KIND"] = "1" if args.retype_kind else "0"
    os.environ["HOMEMAKER_PIVOT"] = "1" if args.pivot else "0"
    os.environ["HOMEMAKER_PIVOT3"] = "1" if args.pivot3 else "0"
    os.environ["HOMEMAKER_SWAP_CELLS"] = "1" if args.swap_cells else "0"
    os.environ["HOMEMAKER_SPLIT_STAIR"] = "1" if args.split_stair else "0"
    os.environ["HOMEMAKER_MERGE_CIRCULATION"] = "1" if args.merge_circulation else "0"
    os.environ["HOMEMAKER_REMOVE_TOKEN"] = "1" if args.remove_token else "0"
    os.environ["HOMEMAKER_GUARD_CONNECTION"] = args.guard_connection
    driver.GUARD_CONNECTION = args.guard_connection
    os.environ["HOMEMAKER_BRIDGE_OUTSIDE_COST"] = repr(float(args.bridge_outside_cost))
    driver.operators.BRIDGE_OUTSIDE_COST = float(args.bridge_outside_cost)
    os.environ["HOMEMAKER_BRIDGE_CUT"] = "1" if args.bridge_cut else "0"
    driver.operators.BRIDGE_CUT = bool(args.bridge_cut)
    os.environ["HOMEMAKER_GUARD_DOUBLE_LOADED"] = "1" if args.guard_double_loaded else "0"
    os.environ["HOMEMAKER_ADJACENCY_AS_SCORED"] = "1" if args.adjacency_as_scored else "0"
    driver.operators.ADJACENCY_AS_SCORED = bool(args.adjacency_as_scored)
    driver.GUARD_DOUBLE_LOADED = bool(args.guard_double_loaded)
    os.environ["HOMEMAKER_SEED_SOLVER"] = "1" if args.seed_solver else "0"
    driver.SEED_SOLVER = bool(args.seed_solver)
    os.environ["HOMEMAKER_LABEL_WRITEBACK"] = "1" if args.label_writeback else "0"
    driver.LABEL_WRITEBACK = bool(args.label_writeback)
    os.environ["HOMEMAKER_AIM_UNDIVIDE"] = "1" if args.aim_undivide else "0"
    driver.AIM_UNDIVIDE = bool(args.aim_undivide)

    # The aggregation is an objective switch: set it in the environment before
    # any scorer is built, so the inner loop, the workers and every finishing
    # step read the same one (homemaker-py-5fje.14).
    if args.aggregation is not None:
        os.environ[_fitness.AGGREGATION_ENV] = args.aggregation
    if args.aggregation_phi is not None:
        os.environ[_fitness.AGGREGATION_PHI_ENV] = repr(args.aggregation_phi)
    _fitness.aggregation_from_env()            # refuse a bad value now, not mid-run
    rank = args.rank
    if args.use_tiers:
        if rank == "score":
            print("ERROR: --use-tiers with --rank score", file=sys.stderr)
            return 2
        rank = "tiers"
    if rank != "fails" and args.anneal_grain:
        print("ERROR: --rank applies to the plain search, not --anneal-grain",
              file=sys.stderr)
        return 2
    seed_file = args.seed_dom.resolve()
    if not seed_file.exists():
        print(f"ERROR: seed not found: {seed_file}", file=sys.stderr)
        return 1

    programme_dir = (args.programme_dir or seed_file.parent).resolve()
    if not programme_dir.is_dir():
        print(f"ERROR: not a directory: {programme_dir}", file=sys.stderr)
        return 1
    if not (programme_dir / "patterns.config").exists():
        print(f"ERROR: no patterns.config in {programme_dir}", file=sys.stderr)
        return 1

    if args.output is None:
        out: Path | None = seed_file.parent / (seed_file.stem + "_evolved.dom")
    elif str(args.output) == "-":
        out = None
    else:
        out = args.output.resolve()

    _preflight(programme_dir)

    def _make_checkpoint(path):
        """Write best-so-far to `<out>.checkpoint` ATOMICALLY.

        A checkpoint is worthless if a crash can catch it half-written, so it
        goes to a temp file in the same directory and is renamed over the
        target (rename is atomic within a filesystem). It is deliberately NOT
        the final output path -- a checkpoint is a leaf-sharing run's internal
        best, which is dishonest under the canonical scorer until the finish
        stage unfolds it (homemaker-py-3l6), so it must not be mistaken for
        the finished article.
        """
        import os
        import tempfile

        def _write(best, n_evals):
            if best is None:
                return
            d = os.path.dirname(path) or "."
            fd, tmp = tempfile.mkstemp(dir=d, suffix=".ckpt")
            try:
                with os.fdopen(fd, "w") as fh:
                    fh.write(_dumps(best.root))
                os.replace(tmp, path)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise
            print(f"[{n_evals:6d} evals] checkpoint -> {os.path.basename(path)} "
                  f"({best.n_fails} fails)", file=sys.stderr, flush=True)

        return _write

    _ckpt = (_make_checkpoint(str(out) + ".checkpoint")
             if args.checkpoint_every > 0 and args.output != Path("-") else None)

    print(f"seed         : {seed_file}", file=sys.stderr)
    print(f"programme    : {programme_dir.name}", file=sys.stderr)
    print(f"budget       : {args.budget}", file=sys.stderr)
    print(f"pop          : {args.pop}", file=sys.stderr)
    print(f"child_budget : {args.child_budget}", file=sys.stderr)
    print(f"workers      : {args.workers}", file=sys.stderr)
    print(f"rng seed     : {args.seed}", file=sys.stderr)
    print(f"leaf sharing : {args.leaf_sharing} (factor={args.leaf_share_factor})",
          file=sys.stderr)
    print(f"superpose    : {args.superpose}", file=sys.stderr)
    print(f"multi_use    : {args.multi_use}", file=sys.stderr)
    print(f"conn grade   : {args.conn_grade}", file=sys.stderr)
    print(f"use tiers    : {args.use_tiers}", file=sys.stderr)
    print(f"rank         : {rank}", file=sys.stderr)
    _agg = _fitness.aggregation_from_env()
    print(f"aggregation  : {_agg.get('aggregation', 'config (A0 unless set)')}"
          + (f" (phi {_agg['aggregation_phi']:g})" if "aggregation_phi" in _agg else ""),
          file=sys.stderr)
    print(f"bridge circulation : {args.bridge_circulation}", file=sys.stderr)
    print(f"ruin recreate      : {args.ruin_recreate}", file=sys.stderr)
    print(f"support outside    : {args.support_outside}", file=sys.stderr)
    print(f"level add+migrate  : {args.level_add_migrate}", file=sys.stderr)
    print(f"repair shaft       : {args.repair_shaft}", file=sys.stderr)
    print(f"light well         : {args.light_well}", file=sys.stderr)
    print(f"retype kind        : {args.retype_kind}", file=sys.stderr)
    print(f"pivot              : {args.pivot}", file=sys.stderr)
    print(f"pivot3             : {args.pivot3}", file=sys.stderr)
    print(f"swap cells         : {args.swap_cells}", file=sys.stderr)
    print(f"split stair        : {args.split_stair}", file=sys.stderr)
    print(f"bridge outside cost: {args.bridge_outside_cost:g}", file=sys.stderr)
    print(f"bridge cut         : {args.bridge_cut}", file=sys.stderr)
    print(f"merge circulation  : {args.merge_circulation}", file=sys.stderr)
    print(f"remove token       : {args.remove_token}", file=sys.stderr)
    print(f"guard connection   : {args.guard_connection}", file=sys.stderr)
    print(f"guard double-loaded: {args.guard_double_loaded}", file=sys.stderr)
    print(f"adjacency as scored: {args.adjacency_as_scored}", file=sys.stderr)
    print(f"tune storey heights: {args.tune_heights}", file=sys.stderr)
    print(f"core_undivide repaired : {args.core_undivide_repaired}", file=sys.stderr)
    print(f"seed solver        : {args.seed_solver}", file=sys.stderr)
    print(f"label write-back   : {args.label_writeback}", file=sys.stderr)
    print(f"aim undivide       : {args.aim_undivide}", file=sys.stderr)
    print(f"collapse in-search : {args.collapse_insearch}", file=sys.stderr)
    print(f"shapecurve warmstart : {args.shapecurve_warmstart}", file=sys.stderr)
    print(f"shapecurve prune     : {args.shapecurve_prune}", file=sys.stderr)
    print(f"output       : {out or 'stdout'}", file=sys.stderr, flush=True)

    # what every child's inner loop is told, phase after phase
    _inner_kw = {"heights": True} if args.tune_heights else None
    anneal_ladder = None
    if args.anneal_grain:
        anneal_ladder = tuple(int(g) for g in args.anneal_grain.split(",")
                              if g.strip())

    seed_root = dom.load(str(seed_file), native=args.native)
    if args.native:
        from . import dom_v2

        seed_root = dom_v2.to_native(seed_root)
    t0 = time.perf_counter()

    # SIGTERM → KeyboardInterrupt so the driver's interrupt handler fires.
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))

    if anneal_ladder:
        # homemaker-py-kpu (Schedule B): in-run grain annealing already ends with a
        # de-share polish, so it is self-finishing — the §15 unfold+polish is not
        # applied on top.
        polish_budget = args.budget // 2 if args.polish_budget < 0 else args.polish_budget
        print(f"anneal grain : {anneal_ladder} → off (polish {polish_budget})",
              file=sys.stderr, flush=True)
        r = driver.search_annealed(
            seed_root,
            programme_dir,
            budget=args.budget,
            polish_budget=polish_budget,
            grain_ladder=anneal_ladder,
            pop_size=args.pop,
            child_budget=args.child_budget,
            p_crossover=0.2,
            seed=args.seed,
            n_workers=args.workers,
            superpose=args.superpose,
            multi_use=args.multi_use,
            checkpoint=_ckpt,
            checkpoint_every=args.checkpoint_every,
            log=lambda m: print(m, file=sys.stderr, flush=True),
            inner_kw=_inner_kw,
        )
        _finish_sharing = False
    else:
        r = driver.search(
            seed_root,
            programme_dir,
            budget=args.budget,
            pop_size=args.pop,
            child_budget=args.child_budget,
            p_crossover=0.2,
            seed=args.seed,
            n_workers=args.workers,
            leaf_sharing=args.leaf_sharing,
            leaf_share_factor=args.leaf_share_factor,
            superpose=args.superpose,
            multi_use=args.multi_use,
            conn_grade=args.conn_grade,
            use_lex=rank != "score",
            use_tiers=rank == "tiers",
            enable_bridge_circulation=args.bridge_circulation,
            enable_ruin_recreate=args.ruin_recreate,
            enable_support_outside=args.support_outside,
            enable_level_add_migrate=args.level_add_migrate,
            enable_repair_shaft=args.repair_shaft,
            collapse_insearch=args.collapse_insearch,
            shapecurve_warmstart=args.shapecurve_warmstart,
            shapecurve_prune=args.shapecurve_prune,
            checkpoint=_ckpt,
            checkpoint_every=args.checkpoint_every,
            log=lambda m: print(m, file=sys.stderr, flush=True),
            inner_kw=_inner_kw,
        )
        _finish_sharing = args.leaf_sharing

    # homemaker-py-3l6: a leaf-sharing run's internal best is scored against a
    # sharing-credited objective (a shared leaf counts as k programme rooms), so
    # r.best is dishonest under the canonical scorer — it is k-1 rooms short per
    # shared leaf. Unfold those leaves and warm-start a no-sharing polish so the
    # written .dom is honest AND its materialised rooms are cleaned up (yaa: the
    # unfold-then-polish path catches the direct no-sharing route). After this,
    # r.best.fitness is the canonical score (leaf_sharing off ⇒ internal == canon).
    if _finish_sharing and r.best is not None:
        polish_budget = args.budget // 2 if args.polish_budget < 0 else args.polish_budget
        # An interrupted sharing run still needs an honest output, but the user
        # asked to stop — unfold and rescore only, skip the long polish phase.
        if r.interrupted:
            polish_budget = 0
        print(file=sys.stderr)
        print(f"--- finishing (homemaker-py-3l6): unfold + polish "
              f"{polish_budget} evals ---", file=sys.stderr, flush=True)
        r = driver.polish_finish(
            r, programme_dir,
            polish_budget=polish_budget,
            pop_size=args.pop,
            child_budget=args.child_budget,
            p_crossover=0.2,
            seed=args.seed,
            n_workers=args.workers,
            superpose=args.superpose,
            multi_use=args.multi_use,
            collapse_insearch=args.collapse_insearch,
            log=lambda m: print(m, file=sys.stderr, flush=True),
            inner_kw=_inner_kw,
        )

    # homemaker-py-94g: finish-time global cell→room collapse. Relabels the best
    # layout's room cells to the programme rooms they fit best (label search only,
    # no geometry change), kept only if it does not increase the fail count. Runs
    # after the sharing polish so it acts on the canonical (materialised) best.
    if args.collapse and r.best is not None:
        print(file=sys.stderr)
        print("--- collapse (homemaker-py-94g): finish-time cell→room relabel ---",
              file=sys.stderr, flush=True)
        r = driver.collapse_best(
            r, programme_dir,
            superpose=args.superpose,
            multi_use=args.multi_use,
            conn_grade=args.conn_grade,
            local_search=args.collapse_local_search,
            log=lambda m: print(m, file=sys.stderr, flush=True),
        )

    elapsed = time.perf_counter() - t0

    print(file=sys.stderr)
    status = "interrupted" if r.interrupted else "done"
    print(f"--- {status} ---", file=sys.stderr)
    print(f"elapsed      : {elapsed:.1f}s", file=sys.stderr)
    print(f"evals        : {r.n_evals} across {r.n_topologies} topologies",
          file=sys.stderr)

    if r.best is None:
        print("ERROR: no result produced", file=sys.stderr)
        return 1

    print(f"best         : {r.best.fitness:.6g} ({r.best.n_fails} fails) "
          f"via {r.best.lineage}", file=sys.stderr)

    if r.history:
        print("\nimprovement history:", file=sys.stderr)
        for ev, fit_val, lin in r.history:
            print(f"  [{ev:6d}] {fit_val:.6g}  ({lin})", file=sys.stderr)

    if out is None:
        sys.stdout.write(_dumps(r.best.root))
    else:
        Path(out).write_text(_dumps(r.best.root))
        print(f"written      : {out}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
