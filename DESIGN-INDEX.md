# DESIGN-INDEX — what is in DESIGN.md, and where

**Load this file, not DESIGN.md.** DESIGN.md is the project's history: about
15,000 lines, 220 sections, in the order things were found. It is too long to
put in a session's context and almost none of it is needed at once. This file
is the map: read it, then read the two or three sections a task touches, by
line range.

`CLAUDE.md` is how to work here. DESIGN.md is what was found and why. This
index is how to get from a question to the section that answers it.

## How to read the history

- **A section's title is its finding.** "§39.108 Outdoor slivers, re-measured
  at three later corpora: not reproduced" is the result; the body is the
  evidence. Scan the titles below before opening anything.
- **Later sections correct earlier ones, and the earlier text is left
  standing.** Nothing is rewritten in place. If two sections disagree, the
  higher number wins, and it usually names what it retracts. Known cases:
  §38.8's headline is retracted by §38.11; §39.9 is reframed by §39.10;
  §39.14 and §39.15 are corrected by §39.16; §39.28's reading by §39.29 and
  §39.30; §39.55's retraction of the adjacency defect is reversed by §39.56;
  §39.57's "inert" by §39.58; §39.112's "a gene outside the tree" by
  §39.113; §39.159's "no disconnected candidate was ever joined" by §39.167.
- **Every number carries the objective it was measured at** (`c836457+orth`,
  `59d8aa1+orth`, ...), from §39.32 on. Two numbers at different stamps are
  not comparable, and never across the `+orth` switch (§39.12 clause 3,
  §39.42). The stamp has moved many times; `CLAUDE.md` says how to derive
  today's.
- **An expectation is written down before a run and judged after it.** The
  judging tables (§39.89, §39.91, §39.109, §39.111) are the quickest way to
  see what a result did and did not show.
- **A margin smaller than its MDD is "unresolved", not "small"** (§38.19,
  §38.21, §38.22). `experiments/ab_report.py` prints the MDD beside every
  paired verdict.
- **Sections 1-10 describe a plan that predates most of the code.** Read them
  for the original reasoning, not for the current state.

## The arcs, in order

| sections | what happened |
|---|---|
| §1-§10 | The original design: why a Python successor to Urb, the slicing-tree representation, the first empirical findings (§4), the phased roadmap. |
| §11-§13 | Phases 6-8. Making the topology search work on full multi-storey programmes: programme-aware and adjacency-aware construction (positive), staged search, leaf-sharing, interior courtyards; graded objectives and niching (negative). |
| §14-§36 | One experiment per section, verdict in the title. Mostly nulls and negatives: islands, annealing, graded connectivity, multi-use leaves, bubble diagrams, autodiff. Positives: finish-time and in-search collapse (§17, §20), ruin-and-recreate (§23), the 2-opt polish (§25, §28). |
| §37 | Phase 9 plan and its parts: hard/soft fail tiers, the shape-curve DP, the plan-to-dom composer, CP-SAT assignment, graph-first construction (no-go). |
| §38 | **The turn.** The plateau is the objective, not the search: daylight demanded of rooms that do not need it, the missing-space cascade, the frontage budget. Then the statistics discipline (§38.19-§38.22) and determinism fixes (§38.15-§38.17). |
| §39.1-§39.7 | Config audit: room codes colliding with the generic `C`/`O`/`S` types; `usage:` becomes a declared attribute. |
| §39.8-§39.19 | Connectivity, the frontage bound, what the crinkliness factor really rewards and where its constant comes from (Alexander 159). |
| §39.20-§39.21 | The Perl parity tests had never run; the oracle is removed. `fitness.py` is the only evaluator. |
| §39.22-§39.26 | Owner's rulings on circulation: a corridor may be corridor-shaped; `ratio_circulation` removed. |
| §39.27-§39.35 | The `bk9` re-baseline, read slowly, and the rule that every result carries its objective stamp. |
| §39.36-§39.51 | Orthogonal division: found to be free, implemented, swept, adopted on architecture; `edge too long` and `perpendicular` retired; the sweep runner and verifier hardened. |
| §39.52-§39.59 | Terraces, voids and usable space: four rulings, the area rule turned from a floor into a cap. |
| §39.60-§39.69 | Process: the objective stamp widened to every file a score executes, `search_config` recorded per row, a prune of what a session inherits. |
| §39.70-§39.75 | The owner's hand-built three-storey design (1.89x the best evolved), the storey-adding operator, and the stair shaft: the exact-path ruling, which operators break it, the repair. |
| §39.76-§39.80 | The ratio solver's target, the shape-curve DP's exactness, the operator census with negative controls, what a missing room costs. |
| §39.81-§39.93 | `support_outside` A/Bs (flat, then tiers), two sweeps, the omit-vs-circulation ruling, outdoor width 3.0 -> 2.3 m, the rectangle-frame pivot measured before commitment, export to IFC. |
| §39.94-§39.104 | Format v2 and the native rectangle-frame tree; six scorer defects found on the way and fixed on rulings (daylight counted once, the wall above stays, listing order, stair fit, width from the fitted rectangle). |
| §39.118-§39.119 | A solver pass over seeds (better seeds; the A/B is queued); pitched roofs for the IFC export. |
| §39.120 | The move book read (written after §39.121-§39.122): a learned draw has little to offer on programme-house; a quarter of draws are unnamed re-tunes; `place_missing` applies where the scorer sees nothing missing. |
| §39.121 | The first of the five queued A/Bs: `--child-budget 20` is worse, by losing the staircase in six runs of 36. (§39.120 is reserved for the move book.) |
| §39.122 | Two ideas set aside on the owner's word, with the condition that reopens each. |
| §39.123 | The book of moves widened (owner): a move AIMED at a failing cell removes a fail about five times as often on programme-house; `undivide` carries it. |
| §39.124 | The pair census (written after §39.125): no single move and no pair of moves removes a fail from a design the search has finished with. |
| §39.125 | The owner's hand-drawn harbor-house design (31 fails, inside the evolved range) and what it shows: the ruling that a stair is a cell type `E`, and three open questions on connectivity, entrances and daylight depth. |
| §39.126-§39.127 | Ancestry in the move recorder (and why recordings stay text); `E` built on a branch -- 1,002 scores unmoved by relabelling, 426 designs rewritten, a new `mutate_stair` whose first census caught it removing the only staircase. |
| §39.128 | Storey height tuned by the search (branch, default off): the variable alone moves nothing, a jump move does -- the hand design goes 31 -> 26 fails at 3.6 / 3.6 / 2.7 m. |
| §39.129 | `w4e`: the repaired `core_undivide` resolves nothing either way. And the queue's control arms are byte-identical from one A/B to the next -- half of each run re-derives a table that exists. |
| §39.130 | The scorer relabels a third of all cells on its own copy; written back (branch, default off), `place_missing` goes from 48 misfires in 58 draws to none, and no score moves. |
| §39.131 | A light-well move (branch, default off): on evolved designs daylight fails are buried cells, which height does not reach; every well the guarded move cuts leaves fewer fails (5 of 5), and it finds few to cut. (§39.130 is reserved.) |
| §39.132 | The other three of five: an aimed `undivide` removes no fail from a finished design (mid-run parents pending); brief fixes drafted; the owner's hand design is an ordinary member of the evolved corpus (25 fails against a mean of 26.2) and fails different things. |
| §39.133 | `t7q`: with `mutate_repair_shaft` off, 8 of 36 searches end with no staircase against none with it on; fails, hard fails and score all resolve, and the whole margin is those eight runs. The repair stays on. |
| §39.134 | `v2k`: `--level-add-migrate` ends 7 of 36 runs at three storeys and scores lower (resolved), fails not resolved; three stairless runs leave its shaft guard in doubt. Stays off. |
| §39.135 | `native`: no resolved difference in fails or score on programme-house, 16% slower (resolved). Not the default on this evidence; large programmes untested. And the ten held branches land: objective `9533b38+orth`. |
| §39.136 | A native score brought to the quad tree's price, bit for bit (branch `native-fast`); two further savings tried and worth nothing -- `cProfile` ranks, it does not size. |
| §39.137 | The hand design's 24 fails classified: eleven are the drawing (eight of them one row of rooms on a party wall), five a brief or constant, one a double count, seven wait on rulings; none is the daylight curve, but single-aspect rooms 5.7 m deep are bought back with 4.2 m storeys. Six questions for the owner. |
| §39.138 | The owner's rulings on those questions. Built on branch `access-rulings`: utility rooms and workshops reached through a non-sleeping room or from outside (new usage `workshop`), and the storey fail reported once -- 19 of 192 designs move, all to fewer fails. Corridor and lobby widths wait on numbers. |
| §39.139 | Second round: `width_circulation` [2.4, 0.2] -> [1.6, 0.2] and a `width_lobby` of 2.4 m for the one cell with the front door (built, same branch; 13 width fails go, none arrives); harbor-house's bathrooms become five `t` and two `wc`; an adjacency fail no longer hides the same fail on another storey (5 hidden on 4 of 49 designs). |
| §39.140 | `level_add_migrate`'s shaft guard holds: 0 shafts lost in 441 moves, controls firing. Only one of §39.134's three "stairless" runs had no stair (the other two had one too small). The gap is the fallback: on a multi-storey parent with no shaft the move adds a storey and makes a stair 1 time in 39. |
| §39.141 | `seedsolve`: `--seed-solver` resolves nothing in 36 programme-house pairs or 4 harbor-house pairs; its two-fail head start on the seed is gone by 1,000 evaluations. Stays off. Five of eight harbor-house runs end with `too few stairs`. |
| §39.142 | The `4428262+orth` re-baseline (brief fixes, native-fast, access rulings): under today's scorer the new designs beat the old on all four programmes; no circulation `width` fails, but 12 of 80 `C` cells sit within 8 cm of the fail line. Seeded from the owner's drawing, harbor-house ends at 10 / 12 / 5 fails against 28 / 24 / 37 cold: the gap is the search's topology, not the objective. |
| §39.143 | Owner's answers: corridors stand; two stairs must be separated -- built as IBC's half-diagonal rule (branch, lands after queue 4; 2 of 204 designs gain a fail); find the drawing's kind of plan automatically -- a three-storey constructor seed is WORSE (104 fails against 81, 6 of 6), and no constructor seed has a stair. |
| §39.144 | The owner's "wings of light" proposal. The drawing's footprint, refilled by the constructor, keeps its crinkliness (7 fails against 25-41 cold) though not its fail count (72 against 81): the footprint carries the daylight, the search can supply the rooms. A catalogue tool enumerates parti (1/4/20/120/792 trees at 2-6 leaves); daylight and coverage filter but do not rank, and what ranks them is a question for the owner. |
| §39.145 | The owner's simplification: no ranking, every generically possible layout fed to every project. Crinkliness is A/(L h), so the catalogue is scale-free; applied pointwise it finds court -> 8 as plots grow (capacity 94% -> 60%). On harbor-house the filter says two storeys cannot be lit and three can; catalogue seeds reach crinkliness 3-8 against 25 cold. The wings A/B is running. |
| §39.146 | The search cannot move a stair far (no operator relocates a shaft), so the seeder builds several core placements per plan; placement moves a tuned seed by 20-40 fails and the default is worst or near worst on two of three plans. The seeder was not deterministic (id()-ordered ties in `repair_circulation_settled`, through a subgraph view); worked around in the seeder, `src/` fix waits for the box (`9cpc`). |
| §39.147 | The seeder's circulation repair erased its own bridges (courts disguised as rooms were the cheapest crossing, then restored) and destroyed ~4 rooms a seed. A corridor CUT through a room instead, whole bridge or none: hard fails 809 -> 425, median seed +4 decades, no missing rooms; connectivity mostly left to the search (single cuts cannot cross a room between opposite sides). |
| §39.148 | The catalogue filter on all four programmes: only harbor-house cannot light its minimum storeys; maple-court lights 225 outlines at three storeys yet its cold design has 34 of 62 fails in crinkliness, so it is the next programme to seed; programme-house is a block, which the catalogue now includes. The seeder costs ~1 h, not 20; a capacity prune is not lossless (loses up to 19% of outlines) and stays off. Owner: yes, a plan with more cover than needed passes (tighten later). |
| §39.149 | Room-to-wing allocation pilot: CP-SAT returns as many area-feasible allocations as asked (20 of 20, three plans), keeping room-room adjacency together; exact shape feasibility prunes none of them, and the few dealt allocations it catches an area check would too. The seeder's storey split overflows a storey in up to 53 of 200 splits. |
| §39.150 | The wings A/B: on harbor-house the footprint-seeded runs end at 11.3 fails and the catalogue-seeded at 16.3, against 29.7 cold and 9.0 hand-seeded. All six seeded runs beat the best cold one, but no paired margin resolves at n = 3. Crinkliness falls from 33 cold to 5 and 14: the seeds' daylight survives 500k evaluations. |
| §39.151 | Successive halving on harbor-house (52 candidates, 4k -> 128k, continued, 252k in all): both rankings pick catalogue seed `halv-1`, 9th of 52 at 4k, ending at 3 structural / 8 fails with no crinkliness; `hand2a` is runner-up at 14. Best of 52, not a margin. Stairs MOVE (13-18 m): a shaft is lost and another cut, so a seed's core is not the run's. |
| §39.152 | Queue 5's A/Bs, all n = 36 on programme-house except `well`: `labels` null and 328 s a run faster; `aim` fails 0.92 -> 0.61 at exactly the MDD (p 0.054), every named family the right way, ~12 more pairs to settle; `heights` resolves WORSE on hard fails (0.17 -> 0.44), drives storeys to the 2.7 m floor, and the extra fails survive a re-score at 3.0 m -- the search moved, not the ceiling; `well` (harbor, n = 4) null, crinkliness 44 -> 39. The three programme-house A/Bs share one control. |
| §39.153 | Owner's rulings on queue 5: label write-back adopted (lands after `aim`); `aim` settled with 12 more pairs at its own search commit; storeys capped per brief (default 3.9 m) in whole 75 mm courses, search-side. Snapping leaves Nelder-Mead unable to move a height, so the height move gains one- and two-course steps. |
| §39.154 | Label moves under write-back: the scorer's relabelling erases 28-70% of `retype` / `level_retype` draws and up to 35% of `swap`'s, 4% (programme-house) to 10% (maple-court) of all mutation draws; they act as re-tunes. Proposed: `retype` picks only the kind of cell and the collapse picks the room (`urzf.2`, needs an A/B). |
| §39.155 | Successive halving on maple-court, the first programme the catalogue was not developed on: catalogue seed `halv-2` wins at 23 fails / 5 crinkliness after 252k, against cold 500k runs' 60-67 / 34-42. Cold candidates dropped at 4k; the winner keeps its seed's plan (0.965 vs 0.44-0.54 for cold finals). Expected <= 4 crinkliness: missed by one. Early stages predicted the winner here (not on harbor-house); stairs moved again. |
| §39.156 | `aim` at 48 pairs on programme-house: score resolves in its favour (0.21 -> 0.27, margin 0.057 > MDD 0.052, p 0.033); fails 0.96 -> 0.73 no longer resolve (MDD 0.26, p 0.086) -- the 12 new pairs tie on fails. No cost in hard fails or time; `staircase volume` 8 -> 3. |
| §39.157 | Re-baseline at `0d79403+orth` (stair separation; search: label write-back, `aim`, height cap), expectations before it runs: the objective change re-scores the last corpus unchanged, 12 of 12; no programme's mean fails leaves the last corpus's range; programme-house median score >= 0.22; crinkliness still the largest family. |
| §39.163 | Re-baseline at `0d79403+orth`: 4 of §39.157's 5 expectations held; maple-court fell BELOW the last range (mean 56 vs 60-67), soft down and hard up; paired over 12, 21.9 vs 24.8 fails, underpowered (MDD 3.5). Crinkliness 44%. |
| §39.158 | `--retype-kind` (branch, default off): `retype` / `level_retype` change only a cell's kind, because the scorer's relabelling moves room codes among room cells and never touches a generic one. Census: erased draws 28-70% -> 0% on all four programmes. Loses the room -> room edits that survived. Maple-court A/B at `0d79403+orth` (addendum): null as expected, 54.75 vs 53.00 fails, MDD 19.2 at n = 4; default stays `anyroom`. |
| §39.159 | Connection is kept, not made: every cold run on maple-court, harbor-house and health-centre ends with every storey `not connected`; of 103 halving candidates five started connected (`hand2a` stayed so through all six stages), and no disconnected one was ever joined. The lever is the seeder (36 of 54 storeys disconnected); through-corridor or spine-first is the owner's choice. |
| §39.160 | Capacity-aware storey split (`--split capacity`, default dealt): no storey overflows its built area (0 of 600 splits, against 46-147 of 200 per plan), size fails fall a fifth, but proportion/access/adjacency take them up and the 18 harbor seeds' fails do not move (median 84.5 -> 83.5, paired mean -0.06, p 0.24). |
| §39.161 | Spine first (`--spine`, default off): a strip of circulation through every wing before rooms are placed. After two seeder bugs (a tie-break that chose 1.6 m stubs; upstairs cuts scored before being linked to the storey below), disconnected storeys fall 57 -> 11 of 61 and 10 of 16 maple seeds are fully connected (none before); fails barely move (median 120 -> 116.5). A halving race is the test. |
| §39.167 | The spine race (maple-court, 48 spine + 48 no-spine + 3 cold, 252k): spine-2 wins at 13 fails (cold 500k at the same stamp: 52-62); spine 3 of 4 finalists. Expectations 1 and 3 held, 2 MISSED: the winner started connected and sold all three storeys' connection at 8k, and outscores the one connected finalist. Corrects §39.159: the search does join storeys (31 times), and loses them as readily. Next: an owner ruling on its weight, or a search-side guard. |
| §39.168 | The split race (harbor-house, 48 dealt + 48 capacity + 3 cold): dealt-1 wins at 10 fails, capacity's best 12, as §39.160 expected; the capacity arm thinned faster every round. `--split` stays `dealt`. |
| §39.169-§39.183 | Keeping a storey connected on maple-court's spine seeds. `connectivity_weight=auto` only breaks ties inside the search, because the comparator counts raw fails first (§39.172). An admission guard that declines a child disconnecting a storey its parent had connected loses no storey in 95 runs and wins at 13 fails, every storey connected: one race (§39.173). Guard and `--spine` made default on slim evidence (§39.174). On harbor-house (§39.178) the guard keeps connections (1 loss against 43) and the winner is level (9 against 10), but each 4k run pays +0.91 fails (p 0.01); maple-court's "no cost" was underpowered. Owner ruled to restrict the guard to fully connected parents (§39.179); built as the default `--guard-connection=connected` (§39.180); replayed at no cost on harbor-house against no guard, and no fully connected maple-court seed lost a storey (§39.181). Spine on harbor-house (§39.182-§39.183): 30 of 48 seeds connected against 3, none lost a storey, but a no-spine seed won (9 fails against 14) and the arms are level at stage 0. |
| §39.184 | Storey heights, capped, on harbor-house: a continuation A/B (39 pairs, the spine race's 13 stage-3 designs continued 32k with and without `--tune-heights`), because a 4k stage-0 run draws the height move about twice and moves nothing. Design and expectation. |
| §39.185 | Its result: 39 pairs level on fails (18.15 = 18.15), every family and the score; storeys move in 31 of 39 runs, down as often as up (20 at the 2.7 m floor, none at the cap). Owner: lowering a storey to save wall cost is fine if daylight and depth pass. Stays off; y4p4.2 closed. |
| §39.186-§39.187 | The single-loaded race on maple-court (48 single + 48 double + 3 cold): `single-2` wins at 13 fails, level with the earlier winners, but its plan has a 28.7 m double-loaded corridor on each storey, inherited from its seed. A 7.5 m wing still holds rooms-corridor-rooms. Its corridor is the spine, along the shared edge of two abutting wings. Stage 0 favours single by 7 fails (p = 0.016 on 16 plans a side). No finalist is a single-loaded plan, so the race does not price one; a zero from `diag_double_loaded.py` does not mean single-loaded. |
| §39.188 | The double-loaded penalty on synthetic plots, 192 runs from seeded corridors: k up to 12 and one fail per 2 m get no run to a single-loaded plan. 9 of 120 penalty runs stop firing the detector, all dodges. A penalty above the price does not move the search: it is reach, not price. Single-loaded seeds stay so, and on 7 m are better outright. Code stays on branch `srl0`, not merged. Does not test what stops a corridor forming. |
| §39.189 | Owner drops the double-loaded penalty for now and doubts a 28.7 m stair cell, with no bound ruled: 66 `E` cells, median 5.1 m, three shafts over 15 m and nothing from 9.6 to 18.8 m. Clean-seed race on maple-court launched, expectations written first, §39.187 as control. |
| §39.190 | Owner's sketch: the pivot on three cells, `A\|(B/C)` to `(A\|B)/C`. Built as `mutate_pivot3`, default off, unraced. A large step: child median 0.1-3% of parent, 5-9 more fails, 374 options on twelve designs. |
| §39.191 | Swapping neighbouring cells: the scorer undoes 96% of two-room swaps near and 93% far, so it is only a move between kinds. Neighbouring room-`C` looks better than random mid-race (4 of 24 against 3 of 60), room-`O` worse. Built as `mutate_swap_cells`, default off, unraced. |
| §39.192 | The clean-seed race: `clean-9` wins at 12 fails with a single-loaded north range on all storeys, the first in these races, and no long double-loaded corridor. Three of the twelve are `level N not connected`, so it is not yet a price. Expectations 2, 3, 4 and 6 failed. |
| §39.193 | Owner's ruling: a long stair is doubling as a corridor, so split it into a stair and a circulation cell on every level. No cap. Not built. |
| §39.194 | Joining `clean-9`'s wings by `bridge_indoors` on the finished design: every storey connected at 14 fails, no search, against `single-2`'s 13; north range still single-loaded. Four fails went, six came (three `size`, three `crinkliness`). Whether a search keeps the plan and recovers them is unmeasured. |
| §39.195 | A search from the joined design: `joined-1` reaches 11 fails, score 2.4e-4, connected and single-loaded with only `size` and `crinkliness` left, the best maple-court race result. One run in four; the other three end 13, 13, 14 and four runs from `single-2` all stay at 13, so the medians are level at 13. The repair's 5 crinkliness did not go. |
| §39.196 | §39.193's split built, `--split-stair`, default off: `single-2`'s 28.7 m stair becomes a 4.9 m stair and a corridor at 13 fails, raw score unmoved. As first built it disconnected every storey, the shaft being narrower than the door, so the move widens it. The 28.7 m cell's stair fit was 0.48, at the floor. Search not measured; the single-storey `E` still unruled. |
| §39.197 | Owner: a single-storey stair makes no sense but may be a stepping stone, so it is left alone; the split goes on for the next race. Joining other finalists fails: of 20 disconnected, only `clean-9` joins every storey, so the race is `run_split_stair_race.sh` instead. |
| §39.198 | The race with the split on: all four long stairs split, 28.7 to 5.0 m, at 13 fails and level scores, and the search refuses the bad end (44 rejected). `joined-1` continued reaches 10 fails, 5.1e-4, connected, by other moves and with no control. Idle cost 4-5% of evaluations. |
| §39.115-§39.117 | Outdoor value and the briefs; the kit for drawing a harbor-house design by hand; the terrace's value against three rulings, settled at 120. |
| §39.105-§39.114 | A score at half the cost; closed-form sizing (good cold, harmful on a child); the child inner-loop budget; the 2x2 that closed the `support_outside` question; rulings on the stair shaft, incremental re-scoring and the canonical genome. |

## Owner's rulings, and where each is recorded

These are decisions, not measurements. Do not re-argue one from a score.

| ruling | section |
|---|---|
| Corridors need daylight; only a space not occupied from day to day (a cupboard, a store, a plant room) does without, and it says so with `crinkliness: none` | §38.10, §38.11 |
| A corridor may be corridor-shaped; no aspect or size cap on circulation | §39.22-§39.25 |
| Size, width and proportion are two degrees of freedom, not three: the room-width ruling | §39.37 |
| Orthogonal division is adopted on architectural grounds | §39.46 |
| `edge too long` and `quality_perpendicular` are retired | §39.50 |
| Usable space: the internal-area rule is a CAP (1.2x); `adjacency: [o]` needs usable outside space, not a void; a void costs and earns nothing; an indoor\|outdoor wall is an external wall | §39.56, §39.58, §39.59 |
| `support_outside` is default on -- and stays on while no harm is measured | §39.65, §39.112 |
| A staircase exists only where the cell is identical on every storey | §39.72 |
| The cheapest single-room omission must outscore "no circulation", on every programme | §39.84, §39.85, §39.283 |
| Outdoor width is a six-foot balcony (2.3 m), not three metres | §39.87 |
| A cropped cell is scored by its fitted rectangle, not its vertex count | §39.90, §39.102 |
| Daylight through a shared wall is counted once; stairs are fitted whichever way is best | §39.95 |
| Undividing a cell does not move the wall above; listing order decides nothing; a boxed-in core is a straight flight | §39.96, §39.100 |
| Usable space should be worth more than it costs; an outdoor cell's value does not follow its daylight until the sun calculation is rebuilt | §39.115 |
| A terrace is worth more than a garden: 120 per m², to be revised when daylight scores outdoor space; circulation is deliberately NOT worth its cost, "a building without any circulation has an efficient plan" | §39.116, §39.117 |
| The briefs' gaps are fixed at a good time, which is just before a full re-baseline | §39.115 |
| The stair shaft's position is found by the search, and it is a cell made by division like any other -- no pre-placed block | §39.112, §39.113 |
| A stair is a cell labelled `E` (escalier), a fourth generic type beside `C`/`O`/`S` -- no longer inferred from a `C` cell stacked on every storey. `E` is circulation; a stacked `C` is no longer a stair anywhere; a shaft may stop below the top; an `E` shaft joins the storeys it serves | §39.125 |
| An entrance foyer is "simply a circulation space that has street access": the brief changes, not the rule | §39.125 |
| A room's depth limit is "only a limit for low ceilings": the daylight threshold stands and the search may raise a storey's height (3.3 m is not unusual for a ground floor) | §39.125 |
| A storey's height has a floor of 2.7 m and, since §39.153, a cap set per brief (default 3.9 m), in whole 75 mm courses. Before that it had NO cap, "for now": 5 m is unrealistic for a house and normal for a public building | §39.125, §39.132, §39.153 |
| maple-court's brief is LLM-generated and may be changed freely; an entrance-foyer ROOM goes wherever the model does not need it | §39.132 |
| A utility room or a workshop may be reached from a room that is not a bedroom, or from outdoor space; it need not be on circulation | §39.138 |
| One unreachable room is a single fail: the storey's `inaccessible usable space` is reported once | §39.138 |
| A corridor under 1 m clear fails; an institution's is right at 1.6 m centres, and width grows with capacity. A lobby is "simply the circulation cell that meets the street with a front door", an assembly space, wider than a corridor | §39.138, §39.139 |
| Each neighbourhood has its own bathroom, and harbor-house has two more beside the individual sleeping rooms (a brief change, landing just before a re-baseline) | §39.139 |
| A building the size of harbor-house needs two stairs, separated from each other (built as half the building's diagonal, IBC 1007.1.1). Corridors at 1.2 m are ok but better wider: the existing gaussian already says so | §39.143 |
| The example briefs are TEST projects, not buildings: harbor-house's neighbourhoods are a big room with alcoves, not a type. Derive no search structure from what rooms mean; validate on all four programmes | §39.145 |
| The seeder's cover filter is one-sided: a plan with MORE cover than the brief needs passes. "Be less strict now and tighten these things later as an optimisation" | §39.148 |
| A common room opens onto PRIVATE outdoor space: a street wall is not "next to outdoors" | §39.138 |
| A single-aspect room 5.7 m deep is fine if its ceiling height lets it pass the daylight check: the check stands | §39.138 |
| Storey height is capped per project, default 3.9 m, and is a whole multiple of a 75 mm brick/block course | §39.153 |
| Lowering a storey to save wall cost is legitimate, as long as daylight and room depth pass | §39.185 |
| The connection guard and spine seeding are default on -- "based on slim evidence" (one race each, no A/B): cite them as judgement, not as measured wins. The guard has since been raced on harbor-house too (§39.178, §39.181); spine's second race (§39.183) connected 30 of 48 seeds against 3 but was won by a no-spine seed, stage 0 level: one race each way | §39.174 |
| A single-storey building needs no stair: `staircase_min` applies only above one storey | §39.177 |
| The connection guard applies only to a parent with every storey connected: built as `--guard-connection=connected`, the default (§39.180, §39.181) | §39.179 |
| Label write-back is the default search | §39.153 |
| `aim` (undivide aimed at failing cells) is the default search | §39.156 |
| The pivot move keeps each quadrant's plan AREA, not its walls: deterministic, a jog moves to the other axis | §39.162 |
| The double-loaded penalty is dropped "for now": branch `srl0`, unmerged. A 28.7 m stair cell "probably isn't any good": a doubt, no bound ruled | §39.189 |
| A long stair is doubling as a corridor: split it into a stair and a circulation cell at every level, rather than capping its length | §39.193 |
| A stair on a single storey "makes no sense, but may be necessary to allow a design to go from one to two storeys": neither relabelled nor charged | §39.197 |
| `--split-stair` is to be a default, but switched on only when the next change forces a new set of controls anyway | §39.198 |
| `value / cost` was "just something to get everything going", maybe a half-understood cost-benefit ratio; `value - cost` was never ruled out. No design intent to keep: the whole area-additive aggregation is open to review | §39.200 |
| Questionnaire answers: a token room is worse than the room left out ("useless and misleads"); a storey cut off is worse than three bedrooms at 40%; a 20%-short lounge is worse even at 40% cheaper, because cost is to prevent WASTEFUL spending and "a smaller room than requested isn't a saving" (cost must not trade against shortfall; a fixed-cost engine that pares rooms is a different, unbuilt engine); a room is usable once it clears a threshold (a wc stall's 0.8 m), not by distance from its target. P1 agrees with all six orderings, today's score with one; pinned in `tests/test_owner_orderings.py` | §39.204 |
| Every stair is scored for fit, not the best one; a stair that cannot hold a flight is a MISSING stair (it counts towards no `staircase_min`). Too narrow means under 0.9 m, a domestic flight, not the 1.25 m `stair_width`; too short means too short in every orientation. A stair too long still holds its flight and is scored as oversized. Pinned in `tests/test_every_stair_scored.py` | §39.211 |
| Every space occupied all the time, circulation and stairs included, must pass Alexander 159 (light on two sides), instrumented by `crinkliness`. More light than needed is no better; less fails. 1.0 up to 2.5 m per lit wall at a 3 m ceiling (scale-invariant: deeper with higher ceilings), graded beyond, failing at 4.86 m. `crinkliness_shape="daylight"` is the default | §39.213 |
| A storey's circulation pays one `not connected` fail per piece beyond the first (stairs joining storeys), not one per storey: "an incremental way to resolve the problem" | §39.215 |
| A stair may take any flight shape with no more turns than its doors allow; a turned shape has two flights across its base, each `min(stair_width, base / 2)` wide and at least 0.9 m, its landings with it. Urb's model of two 1.25 m landings is kept, but a flight narrows to fit: at a fixed 1.25 m, the owner's own 2.29 m U-stair would have been a missing stair. Pinned in `tests/test_stair_shapes.py` | §39.216 |
| A sliver room is a fail in a finished design ("might be ok in an intermediate step"): a room cell under 0.8 m usable width fails `width`, graded towards passing. A stair cell in no shaft is circulation; a run of stair and corridor cells is one composite corridor. Pinned in `tests/test_sliver_room.py` | §39.222 |
| A building's "shape" is four things: an outline with few jogs, few large well-proportioned courtyards, yards open and walled the full height, storeys that stack (2026-11-15) | §39.228 |
| Many small yards are good; a big one only for a purpose (assembly). Corners cost to build and complicate the roof; two storeys beat one (half the roof, less perimeter), accessibility aside. An outdoor cell enclosed on every side, above and below, is not outside space. Open-topped outdoor space is generally more versatile than covered. Good shape is wings of light: a few plan types (C, F, 8 ...) assembled in a fixed number of slicing ways | §39.229 |
| The cost charges a roof (100/m²), a ground slab (75/m²) and every corner of every storey's outline (1 m of exterior wall); a ground-floor outdoor cell walled and built over is a fail; `--split-stair` is on. One stamp | §39.230, §39.231 |
| A stair over 1.5× its flight's length fails (`stair too long`); every storey's circulation must join on that storey, stairs no longer link storeys (reverses §39.125's joining) -- a visitor must not go upstairs and down to cross the building. Superfluous circulation waits until these are raced (2026-11-16) | §39.237 |
| A corridor (`C`, not lobby or stair) over 3.0 m usable width fails `corridor too wide` -- wider than minimum is liked, for seating; a `C` cell no more than one room needs and whose loss splits nothing fails `superfluous circulation`, repaired by `merge_circulation`; double-loaded corridors are killed early: guard on for all, one fail each on health-centre. Reception-to-entrance waits for an all-programme rerun (2026-11-17) | §39.241 |
| Two stairs next to each other are superfluous: a stair that is not a separate way out (§39.143's half-diagonal) fails `superfluous stair`, wherever there are two. Several stairs should be far apart in the circulation, a single one central, and one near the end of a long dead end -- filed as `5fje.29`, not yet measured (2026-11-17) | §39.243 |
| One-direction escape travel, from a room's door in the corridor, over 11 m fails `dead end`: to a stair core above the ground, to the street or a courtyard or garden with street access on the ground. The inter-storey detour waits until this has been raced (2026-11-17) | §39.246 |
| A room (not a corridor, not a WC) over aspect 2.5, or its own proportion target if higher, fails `narrow room` (per programme, health-centre first); outdoor space is not circulation until a sahn feature (default off); a token room, under 25% of target or a sliver, is scored as missing and `remove_token` gives it away (2026-11-18) | §39.249 |
| No aggregation switch yet (2026-11-15): A0 stays the default while shape and token rooms are worked; the question returns with fresh Phase 3 arms | §39.227 |
| Partial cover: an outdoor cell is covered only if at least half its area is under indoor cells (a tie is covered); a partly covered cell costs by area; daylight unchanged, a wall onto an uncovered outdoor cell is a full window. Indoor cells keep Urb's any-leaf-above rule (2026-12) | §39.268, §39.270, §39.272 |
| Choose the search configuration that gives the better ultimate result: `--guard-connection=pieces` with the cut bridge (`--bridge-circulation --bridge-cut --bridge-outside-cost 6`) are the defaults, on §39.276's two-by-two (2026-12-05) | §39.277 |
| Health-centre brief redone: an entrance lobby room `lb1` with `street`, `c` and `rc1` adjacency (a ground room that meets `street` is a front door); reception a staff workspace; clinical rooms beside waiting; a nurse room and an accessible WC; no store reached through a public room (new usage `public`); `ao1`-`rc1`, `mo1`-`ao1` (2026-12-07) | §39.280 |
| A public room (waiting room, entrance lobby) is general circulation: it joins pieces, gives access and meets `adjacency: c`, and is scored as a room otherwise; still no store reached through it (2026-12-09) | §39.285 |
| A room at twice its size target or more fails `oversized` on top of `size`, every room whatever its usage, only where `size` already fails (2026-12-14) | §39.295 |
| A stair shaft fails `stair not central`, once per shaft, where moving it to the best column that is circulation on every storey it serves would cut the total room-to-nearest-stair walk by more than 1.3x. Outdoor space is not circulation unless sahns are activated; ground-floor outdoor space is an escape route (2026-12-19) | §39.299 |
| One stair must be central; where the brief asks for two, one stair is also a fail. Both already charged, one hard fail each, neither weighted more (2026-12-20) | §39.302 |
| "We want to do the right thing; chasing scores is of no value if they depend on flawed logic" | `CLAUDE.md`, applied throughout §39 |

## Measured and negative: read before proposing again

| idea | section | what happened |
|---|---|---|
| Graded high-fail objective; structural niching; diversity x selection pressure | §11.4, §11.5, §11.8 | negative |
| Island model / multi-run recombination | §14 | null; independent populations' subtrees do not line up |
| Leaf-share grain annealing | §16 | negative |
| Graded circulation-connectivity signal | §18 | negative |
| Geometry/topology repair of shape-intrinsic fails | §19 | negative |
| Multi-use leaves, both formulations | §26, §33 | negative, null |
| 3D bubble-diagram adjacency signal | §27 | negative |
| Autodiff inner loop | §34 | negative on wall-clock |
| Graph-first construction / rectangular dualisation | §37.8 | no-go |
| CP-SAT seeding | §37.7, §38.20 | loses in a full run |
| Shape-curve DP warm start as wired | §38.24, §39.78, §39.106 | cannot pay as wired; inexact; wrong point on a native tree |
| Re-weighting the crinkliness tail (three attempts) | §38.1, §39.13, §39.68 | inert; the tail is 0.034% of corpus value |
| Shape as a decider: four measured readings of it | §39.228 | they agree with the notes that name them (11 of 12) and follow none of 71 decisive choices; untested on pairs matched on slivers/missing/circulation |
| Connectivity weighting | §39.8 | null, premise retracted |
| `support_outside` paying for itself | §39.81, §39.86, §39.91, §39.111 | clears a fail that is now rare; a wash on fails and score |
| Skipping the crop for whole cells | §39.105 | declined: under 2% of a score |
| A faster `Node.leaves()`; cheaper graph copies in `has_circulation` | §39.136 (2nd addendum) | no measurable saving: the 6% and 8% were `cProfile`'s per-call tax, not the score's |
| Closed-form or solver sizing of a child | §39.109 | worse than inherited ratios |
| A local inner loop | §39.110 | no better than halving the budget |
| `--child-budget 20` at equal total budget | §39.121 | negative on programme-house: six runs of 36 end with no staircase, none in the control; large programmes untested |
| Pre-placed stair block; incremental re-scoring; canonical genome | §39.113, §39.112, §39.114 | ruled out; set aside; set aside |
| A learned, state-weighted choice of operator ("book of moves", step 3) | §39.120 | not built: the greedy upper bound is 1.2x of a 1.5% rate on programme-house; harbor-house's 2.5x is two applicability rules on 4 early runs |
| Two randomly aimed moves compiled into one, tuned as one child | §39.124 | null on 46 stuck programme-house designs: 2 of 16,330 pairs remove a fail and neither repeats; aimed pairs, a longer tune and mid-run parents are untested |
| `--core-undivide-repaired` | §39.129 | null at 36 pairs on programme-house; default unchanged |
| `--tune-heights` on programme-house | §39.152 | WORSE on hard fails (0.17 -> 0.44, p 0.01); storeys driven to the 2.7 m floor; the fails survive a re-score at 3.0 m, so the search moved; large programmes unresolved |
| `--light-well` on harbor-house | §39.152 | null at n = 4; crinkliness 44 -> 39 over four designs, size 15 -> 23 |
| Pruning the catalogue filter by a tree's capacity (on the plot, or on the scale-free ladder) | §39.148 | not lossless: the capacity hill-climb under-finds, losing 45 of 199 and 218 of 1,172 health-centre outlines; and the filter was never the slow part |
| `shapecurve` exact feasibility as a filter on room-to-wing allocations | §39.149 | prunes none of 540 CP-SAT bins; area capacity does all the work |
| capacity-aware storey split, on seed fail counts | §39.160 | paired mean -0.06 fails over 18 harbor seeds; size fails move to proportion, access and adjacency |
| capacity-aware storey split, in a halving race | §39.168 | dealt wins 10 vs 12; capacity seeds thinned faster every round |
| `--retype-kind` | §39.158 (addendum) | null at n = 4 on maple-court, as expected |
| Divide and conquer: a wing solved on its own, or searched inside the frozen rest of the building | §39.165, §39.166 | loses exactly the relations across the cut; frozen search lost to whole-building search on 3 of 3 seeds at equal budget -- a repair tool for a finished design, not a route to one. Untested: frozen passes as a polish after a whole search |
| A child budget that depends on the move; supporting a terrace without shrinking a room | §39.122 | both SET ASIDE unbuilt, not measured negative; the section says what would bring each back |
| P1-fails' hard-fail lead over A0-fails | §39.220, §39.226 | resolved once (−1.25, MDD 1.09), did not reproduce at the sliver objective (68 vs 67 hard over 12 runs); read as noise |
| Retire a stranded `C` stub and re-home its rooms' doors (also: retire alone, today's cut bridge) | §39.290 | census on 22 split designs, harbor-house and health-centre: 0 of 311 children joined a piece and were no worse than the re-tuned parent; best per design +6 (harbor), +3 to +10 (health) |
| Re-cut the subtree round a stranded stub as a corridor spine plus room banks, or regrow it with the constructor | §39.291 | census on the same designs: 0 of 78 children joined a piece and were no worse; best per design +27 / +11 to +27; most stubs have no wing within 14 leaves, harbor's wings are divided upstairs |
| Route corridors through a finished design (Lee router, Steiner heuristic, carved as guillotine strips), as a repair or from erased circulation | §39.292 | census on 31 designs, harbor-house and health-centre: the router clears 90 of 105 harbor `access` fails and 26 of 39 health pieces, but the corridor (+58 to +65 m2) comes out of rooms: hard fails +9 / +23 median, 1 of 30 children scores higher (harbor bycode-s2, x290). Route before sizing, not after |
| Route corridors at seed construction: route, wall-hugging route, route + re-size rooms from slack, erase the seeder's corridors and route | §39.293 | 16 seeds x 4 programmes, paired with the default bootstrap seed, after its 80-evaluation polish: access and pieces cleared, but fails +2 to +45.5 median on every arm and programme; `hug` cut crinkliness ~12% and moved no total; `resize` worse (width). Routing-as-carving closed |

## Where the current state is

Not here, and not in DESIGN.md. `CLAUDE.md` > *Current state* has the commands
that derive it: the objective stamp, the open beads, which corpora exist, and
whether a run is in progress. The latest sections at the end of the list
below are the most recent work.

<!-- GENERATED BELOW THIS LINE by experiments/build_design_index.py -- do not edit -->

## Every section of DESIGN.md (408 of them, 25511 lines)

`lines` is where to read: `sed -n '<first>,<last>p' DESIGN.md`, or the Read tool with that offset and limit. A top-level section's range is its own introduction only; its subsections follow with theirs.


**§1 Purpose** -- lines 13-32

**§2 Constraints that fix the representation** -- lines 33-57

**§3 What we built this session (all committed)** -- lines 58-80

**§4 Empirical findings (the core of this document)** -- lines 81-82

- §4.1 · 83-88 · Geometry port — VALIDATED
- §4.2 · 89-120 · Bottom-up area-proxy sizing solver — FALSIFIED
- §4.3 · 121-127 · "Perpendicular" failures were an artifact — RESOLVED
- §4.4 · 128-135 · DOF / over-determination — partially real, not fatal
- §4.5 · 136-165 · Full-fitness frozen-topology optimisation — VALIDATED ✅
- §4.6 · 166-192 · Oracle throughput (measured)
- §4.7 · 193-205 · Occlusion-disabled re-baseline (measured 2026-06-12)
- §4.8 · 206-213 · The `0.5^n` failure penalty is a first-order pathology
- §4.9 · 214-247 · Penalty reshaping decision: lexicographic outer search (measured 2026-06-14)
- §4.10 · 248-334 · Deceptive level-fix valley and compound operators (measured 2026-06-14/15)

**§5 Validated architecture** -- lines 335-390

**§6 Component plan** -- lines 391-448

**§7 Phased roadmap** -- lines 449-558

**§8 Risks & open questions (decisions for the next session)** -- lines 559-604

**§9 How to reproduce (for the next session)** -- lines 605-628

**§10 Key gotchas discovered (carry forward)** -- lines 629-650

**§11 Phase 6 — topology-search quality for full / multi-storey programmes** -- lines 651-657

- §11.0 · 658-694 · Diagnosis (why this phase exists)
- §11.1 · 695-740 · Premise experiment: single-storey harbor (`homemaker-py-c4c.1`) — DONE
- §11.2 · 741-808 · Programme-aware construction + missing-room repair (`homemaker-py-c4c.2`) — DONE
- §11.3 · 809-875 · Staged per-floor search (`homemaker-py-c4c.3`) — DONE
- §11.4 · 876-942 · Graded high-fail objective (`homemaker-py-c4c.4`) — DONE (negative)
- §11.5 · 943-1013 · Topology diversity: structural niching + restarts (`homemaker-py-c4c.5`) — DONE (negative)
- §11.6 · 1014-1070 · Adjacency-aware constructive seeding (`homemaker-py-s44`) — DONE (positive)
- §11.7 · 1071-1114 · Adjacency-aware lift + secondary adjacencies (`homemaker-py-ld5`) — DONE (positive)
- §11.8 · 1115-1189 · Topology diversity × selection pressure, co-tuned (`homemaker-py-6zy`) — DONE (negative)

**§12 Phase 7 — scaling validation & residual reduction (post-c4c)** -- lines 1190-1198

- §12.1 · 1199-1249 · Larger-than-house benchmark: `maple-court` (`homemaker-py-leu.1`) — DONE
- §12.2 · 1250-1356 · Proportion-aware constructive seeding (`homemaker-py-leu.2`) — DONE (positive)
- §12.3 · 1357-1475 · Re-scoped 9gp: shape feasibility + reachability moves (`homemaker-py-9gp`)
- §12.4 · 1476-1558 · Construction granularity A/B (`homemaker-py-c3g`) — DONE (null) + a noise finding

**§13 Phase 8 — lowering the geometry/shape floor (`homemaker-py-erc`)** -- lines 1559-1566

- §13.1 · 1567-1624 · Diagnostic A: per-leaf shape-fail vs density/granularity (`homemaker-py-erc.1`) — DONE
- §13.2 · 1625-1686 · Diagnostic B: undersize-despite-slack localization (`homemaker-py-erc.2`) — DONE
- §13.3 · 1687-1779 · Experiment: leaf-sharing / multi-room leaves (`homemaker-py-erc.3`) — DONE
- §13.4 · 1780-1862 · Experiment: depth-balanced construction (`homemaker-py-erc.4`) — DONE (modest)
- §13.5 · 1863-1922 · Experiment: leaf-sharing × depth-balancing synergy (`homemaker-py-erc.7`) — DONE (synergy confirmed)
- §13.6 · 1923-1975 · Experiment: interior-O courtyard / light-well seeding (`homemaker-py-ld2`) — DONE (positive on dense floors)
- §13.7 · 1976-2037 · High-budget harbor floor probe — 71d go/no-go (homemaker-py-71d.1)
- §13.8 · 2038-2095 · Experiment: share-aware edge-too-long cap (`homemaker-py-hph`) — DONE (positive, harmless)
- §13.9 · 2096-2120 · Flip `share_edge_cap` default-ON + rebaseline §13.x floor (`homemaker-py-rq2`) — DONE
- §13.10 · 2121-2160 · Productionise leaf-sharing: per-code `share` + CLI wiring (`homemaker-py-x3b`) — DONE
- §13.11 · 2161-2246 · Residual diagnostic on the current full default construction stack (`homemaker-py-91f`) — DONE

**§14 Island model: multi-run recombination (`homemaker-py-psk`) — DONE (null)** -- lines 2247-2314

**§15 Leaf-sharing output honesty: unfold + polish auto-finish (`homemaker-py-3l6`) — DONE** -- lines 2315-2378

**§16 In-run leaf-share grain annealing — Schedule B (`homemaker-py-kpu`) — DONE (negative)** -- lines 2379-2466

**§17 Finish-time global cell→room collapse (`homemaker-py-94g`) — DONE (positive)** -- lines 2467-2540

**§18 Graded circulation-connectivity signal (`homemaker-py-qi6`) — DONE (negative)** -- lines 2541-2617

**§19 Geometry/topology repair for shape-intrinsic fails (`homemaker-py-7fm`) — DONE (negative)** -- lines 2618-2704

**§20 In-search global collapse (`homemaker-py-qpk`) — DONE (positive, size-dependent)** -- lines 2705-2821

**§21 Insert/relocate-circulation repair operator (`homemaker-py-8sh`) — DONE (mixed, kept off)** -- lines 2822-2896

**§22 bridge_circulation larger-N + weight confirmation (`homemaker-py-lj3`/`homemaker-py-qjg`) — DONE (null)** -- lines 2897-2952

**§23 Ruin-and-recreate LNS: rebuild a wing with the adjacency-aware constructor (`homemaker-py-f1d`) — DONE (positive, size-dependent)** -- lines 2953-3046

**§24 Ruin-and-recreate size-threshold sweep (`homemaker-py-y51`) — INCONCLUSIVE, no clean threshold** -- lines 3047-3103

**§25 2-opt local search past the collapse_global Jacobi plateau (`homemaker-py-9wi`) — DONE (positive, opt-in)** -- lines 3104-3150

**§26 Multi-use leaves / type superposition (`homemaker-py-9o5`/`xi7`/`b3v`) — DONE (negative), backfilled** -- lines 3151-3227

**§27 3D bubble-diagram adjacency fitness signal (`homemaker-py-mi7`) — DONE (negative)** -- lines 3228-3285

**§28 Default the `9wi` 2-opt polish on for finish-time collapse (`homemaker-py-cdl`) — DONE (positive)** -- lines 3286-3322

**§29 Beam/best-first search over adjacency-aware room placement (`homemaker-py-c94`) — DONE (inconclusive, mixed on harbor-house, null on programme-house)** -- lines 3323-3418

**§30 `c94` beam-width larger-N confirmation (`homemaker-py-e01`) — DONE (confirmed null)** -- lines 3419-3467

**§31 `y51` n=18 larger-N confirmation (`homemaker-py-xyu`) — INCONCLUSIVE, weak but not evaporated** -- lines 3468-3523

**§32 `health-centre` non-synthetic third example (`homemaker-py-9yx`) — CLEAN NULL** -- lines 3524-3590

**§33 Multi-use leaves as a permanent design goal (`homemaker-py-1s3`, §26 path b) — DONE (NULL, N=3 signal did not replicate)** -- lines 3591-3715

**§34 Spike: autodiff/gradient-based inner-loop ratio optimisation (`homemaker-py-2ax`) — DONE (negative, wall-clock)** -- lines 3716-3773

**§35 Stale leaf-share leak into `collapse_global`'s candidate valuation (`homemaker-py-iio`) — FIXED, retroactive impact partially assessed** -- lines 3774-3893

**§36 Expert review of the numeric/scoring path (`homemaker-py-zrx`) — DONE, 3 confirmed bugs filed** -- lines 3894-3935

**§37 Phase 9 plan: ground truth, exact evaluation, solver-directed search (`homemaker-py-2g7`)** -- lines 3936-3981

- §37.1 · 3982-4048 · `homemaker-py-2g7.3` hard/soft fail tiering — measured 2026-08-02
- §37.2 · 4049-4215 · `homemaker-py-2g7.4` shape-curve DP prototype — measured 2026-08-02, ACCEPTANCE: PASS
- §37.3 · 4216-4305 · `homemaker-py-2g7.1` plan→dom composer — implemented 2026-08-03, trace still open
- §37.4 · 4306-4405 · `homemaker-py-6xh` shape-curve DP wired as NM warm-start — measured 2026-08-03, ACCEPTANCE: PARTIAL
- §37.5 · 4406-4543 · `homemaker-py-wkh` DP-exact hard pre-filter — measured 2026-08-03, ACCEPTANCE: PARTIAL
- §37.6 · 4544-4648 · `homemaker-py-koo` multi-storey (below-link) support for the shape-curve DP — measured 2026-08-03, ACCEPTANCE: PASS

**§37.7 CP-SAT type assignment for a fixed tree (`homemaker-py-2g7.5`) — CLOSED: seeder-level positive in isolation, does NOT survive a full driver.search run; both flags stay default off** -- lines 4649-4783

**§37.8 Spike: graph-first construction — adjacency-realizing slicing trees / rectangular dualization (`homemaker-py-2g7.6`) — NO-GO** -- lines 4784-4896

**§38 The plateau is an objective-gradient problem, not a search problem (`homemaker-py-2v1`/`ssz`/`hxi`/`tdp`/`gvb`/`1i8`) — measured 2026-08-25** -- lines 4897-4911

- §38.1 · 4912-4941 · Zero-exposure leaves score a hard quality of 0 (`homemaker-py-ssz`)
- §38.2 · 4942-5010 · Buried circulation and outside space are negative-value (`homemaker-py-hxi`)
- §38.3 · 5011-5070 · The binding constraint is a frontage budget (`homemaker-py-tdp`)
- §38.4 · 5071-5085 · Crinkliness is mis-tiered as SOFT (`homemaker-py-gvb`)
- §38.5 · 5086-5098 · The missing-space cascade is weighted by YAML verbosity (`homemaker-py-1i8`)
- §38.6 · 5099-5127 · First repair attempt: three crinkliness modes — NOT SUFFICIENT ALONE
- §38.7 · 5128-5180 · Consequences for the Phase 9 plan
- §38.8 · 5181-5299 · What `ssz` actually was: the objective demands daylight for rooms that do not need it (`homemaker-py-ssz`)
- §38.9 · 5300-5361 · Two corrections to §38.8, and the measurement that matters (`homemaker-py-ssz`)
- §38.10 · 5362-5430 · The shipping fix: crinkliness is declared per space (`homemaker-py-ssz`)
- §38.11 · 5431-5502 · Owner's ruling on daylight, and the retraction of §38.8's headline
- §38.12 · 5503-5564 · The missing-space cascade was weighted by YAML verbosity (`homemaker-py-1i8`)
- §38.13 · 5565-5609 · health-centre's plot enlarged for a courtyard typology (`homemaker-py-7b7`)
- §38.14 · 5610-5679 · Toilet-to-sleeping adjacency declared where the brief supports it (`homemaker-py-3qj`)
- §38.15 · 5680-5735 · `constructive_topology` was ordered by memory address (`homemaker-py-fdp`)
- §38.16 · 5736-5786 · The staged harness re-scored under a different objective than it searched (`homemaker-py-4ok`)
- §38.17 · 5787-5847 · `n_workers` is an algorithm parameter, not noise (`homemaker-py-b8g`)
- §38.18 · 5848-5900 · The 1ph verdict re-verified: the iio bug could never have touched it (`homemaker-py-d86`)
- §38.19 · 5901-5951 · `collapse_insearch=True` re-validated under the current objective (`homemaker-py-ioe`)
- §38.20 · 5952-6043 · CP-SAT seeding re-measured deterministically: it loses (`homemaker-py-vjd`)
- §38.21 · 6044-6096 · Harbor A/Bs at n=3 could never have resolved their own margins (`homemaker-py-0wr`)
- §38.22 · 6097-6136 · A/Bs now report what their sample could resolve (`homemaker-py-tco`)
- §38.23 · 6137-6184 · The shape-curve DP now models leaf-sharing, so it can fire on real runs (`homemaker-py-tym`)
- §38.24 · 6185-6240 · The shape-curve warm-start cannot pay off as wired (`homemaker-py-v4s`)

**§39 Config audit: requirements that actively fight the engine (`homemaker-py-ju3`) — measured 2026-08-25** -- lines 6241-6250

- §39.1 · 6251-6266 · Per-room-spec satisfiability — CLEAN (negative result, recorded)
- §39.2 · 6267-6316 · Programme codes collide with the generic type namespace — SEVERE
- §39.3 · 6317-6373 · What shipped — tighten the matching rule at the source
- §39.4 · 6374-6400 · Re-baseline
- §39.5 · 6401-6465 · A false alarm on `2g7.5`, and the real bug underneath it — CORRECTED
- §39.6 · 6466-6509 · The second namespace: usage prefixes are still implicit — NOT clean
- §39.7 · 6510-6584 · `usage:` — access requirements become a declared attribute (`homemaker-py-sel`) — DONE
- §39.8 · 6585-6648 · `homemaker-py-2v1` connectivity weighting — MEASURED NULL, premise retracted
- §39.9 · 6649-6731 · Why `level N not connected` persists: the resize destroys it (`homemaker-py-yql`)
- §39.10 · 6732-6798 · Preserving constructed connectivity through the resize (`homemaker-py-3z0`) — NULL, and it reframes §39.9
- §39.11 · 6799-6869 · The frontage bound, computed correctly (`homemaker-py-tdp`) — shipped as a pre-flight check
- §39.12 · 6870-6991 · The cold-start re-baseline, and what it does to §38.7's acceptance test (`homemaker-py-ut5`)
- §39.13 · 6992-7139 · The crinkliness tail underflows, and what rescaling it can and cannot reach (`homemaker-py-9gj`)
- §39.14 · 7140-7278 · What the crinkliness factor actually rewards: surplus daylight, twice-charged (`homemaker-py-9gj`)
- §39.15 · 7279-7380 · The magic numbers, examined (`homemaker-py-u5q`)
- §39.16 · 7381-7460 · The crinkliness constant is Alexander 159, and that corrects §39.14/§39.15 (`homemaker-py-u5q`)
- §39.17 · 7461-7557 · The ground floor is the storey that fails, and §39.11 averaged it away (`homemaker-py-773`)
- §39.18 · 7558-7678 · Quality is a product over a variable number of questions (`homemaker-py-ecx`)
- §39.19 · 7679-7743 · A terrace must not be worth more per square metre than a room (`homemaker-py-ecx`)
- §39.20 · 7744-7801 · The native-vs-Perl parity tests have never run (`homemaker-py-118`)
- §39.21 · 7802-7858 · The Perl oracle is gone (`homemaker-py-118`)
- §39.22 · 7859-7943 · A corridor may be corridor-shaped (`homemaker-py-hxi`)
- §39.23 · 7944-8015 · Twice the corridor is twice as bad, and no worse (`homemaker-py-hxi`)
- §39.24 · 8016-8095 · `ratio_circulation` removed, and a sweep for the rest of its kind (`homemaker-py-hxi`)
- §39.25 · 8096-8176 · The rule Alexander states was off; the one he doesn't was on (`homemaker-py-hxi`)
- §39.26 · 8177-8221 · Two dead paths in the objective (`homemaker-py-dpt`)
- §39.27 · 8222-8318 · The `bk9` re-baseline, read against the right zero (`homemaker-py-bk9`)
- §39.28 · 8319-8451 · The `bk9` hard-fail drop, decomposed (`homemaker-py-bk9`)
- §39.29 · 8452-8501 · The eighth run, and which part of §39.28 survives it (`homemaker-py-bk9`)
- §39.30 · 8502-8585 · Eleven of twelve: one family, and it is not the one §39.28 named (`homemaker-py-bk9`)
- §39.31 · 8586-8710 · `bk9` complete: not a fail-count win, a hard-fail win (`homemaker-py-bk9`)
- §39.32 · 8711-8769 · Every result carries the objective it was measured by (`homemaker-py-bk9`)
- §39.33 · 8770-8844 · The runner did not commit once in twelve runs (`homemaker-py-bk9` fallout, needs a bead)
- §39.34 · 8845-8877 · Where `bk9` leaves the objective (handoff)
- §39.35 · 8878-9000 · The soft `width` rise is not corridors, and twelve runs cannot resolve it anyway (`homemaker-py-413`)
- §39.36 · 9001-9064 · The straightening pass was lost, not the need for it (`homemaker-py-bzv`)
- §39.37 · 9065-9209 · A room's width: the ruling is right, the first implementation was not (`homemaker-py-2f1`)
- §39.38 · 9210-9289 · Orthogonality is free: the second division ratio is already pinned (`homemaker-py-32t`)
- §39.39 · 9290-9347 · A code's spelling decided the collapse (`homemaker-py-s34`)
- §39.40 · 9348-9450 · Orthogonal division, implemented and measured (`homemaker-py-32t`)
- §39.41 · 9451-9526 · Harbor-house: the factor is worthless, the geometry is unproven (`homemaker-py-32t`)
- §39.42 · 9527-9572 · The objective stamp did not name the whole objective (`homemaker-py-32t`)
- §39.43 · 9573-9625 · The verifier could only ever check half the table (`homemaker-py-32t`)
- §39.44 · 9626-9827 · The orthogonal sweep was dead on arrival (`homemaker-py-w49`, `homemaker-py-nq3`)
- §39.45 · 9828-9876 · "GIT FAILED" named the remote, not the failure (`homemaker-py-os2`)
- §39.46 · 9877-9927 · Orthogonal division is adopted on architecture, not on fail counts (`homemaker-py-32t`)
- §39.47 · 9928-9975 · The sweep decomposition, ready before the sweep lands (`homemaker-py-32t`)
- §39.48 · 9976-10036 · `edge too long` is coherent, and is being removed anyway (`homemaker-py-2ww`)
- §39.49 · 10037-10114 · The orthogonal-division baseline, complete (`homemaker-py-32t`)
- §39.50 · 10115-10188 · Two criteria retired: `edge too long` and `quality_perpendicular`
- §39.51 · 10189-10235 · The stamp could not see the working tree (`homemaker-py-jui`)
- §39.52 · 10236-10289 · A terrace over a courtyard is air (`homemaker-py-xhw`)
- §39.53 · 10290-10350 · The owner's layout exists, scores best, and is found one run in six (`homemaker-py-xhw`)
- §39.54 · 10351-10440 · What actually pays for the third storey, and a void that counts as outdoors
- §39.55 · 10441-10521 · Two rulings: the area floor goes, and a void costs nothing
- §39.56 · 10522-10606 · Three rulings, and the adjacency defect reinstated
- §39.57 · 10607-10694 · The overall-size rule is redundant *and* blind — delete it
- §39.58 · 10695-10799 · The area rule as a *cap* — and the retraction of §39.57's "inert"
- §39.59 · 10800-10863 · The four usable-space rulings, landed
- §39.60 · 10864-10903 · The pause, and the discipline it needs
- §39.61 · 10904-10947 · `decompose_coldstart.py` claimed a reproduction it had stopped performing
- §39.62 · 10948-11064 · The operator §39.53 asked for, and the second half of the relation it missed (`homemaker-py-e4r`)
- §39.63 · 11065-11151 · The objective stamp named two of the five files that decide a score
- §39.64 · 11152-11255 · The seeders were still crediting voids the scorer had stopped crediting (`homemaker-py-q4t`)
- §39.65 · 11256-11350 · A row recorded which objective scored it and nothing about the search that produced it — and then `support_outside` became the default
- §39.66 · 11351-11432 · The merge minted a sahn the configuration had switched off (`homemaker-py-4e7`)
- §39.67 · 11433-11616 · Review of the `2g7.7` LLM-repair plan (`homemaker-py-8oq`)
- §39.68 · 11617-11718 · Crinkliness is not mis-tiered: `gvb`'s premise fails twice over, and `k54`'s own gate has resolved against it
- §39.69 · 11719-11834 · What only existed on the owner's machine, and a prune of what a session inherits (`homemaker-py-9dm`)
- §39.70 · 11835-12023 · The owner's three storeys, hand-built: 1.89x the best evolved layout, and the composer could not express it (`homemaker-py-xhw`, `homemaker-py-2g7.1`)
- §39.71 · 12024-12153 · The operator for the storey the search would not add (`homemaker-py-v2k`), and the three things it cannot repair
- §39.72 · 12154-12266 · How much of the corpus loses its stair to the exact-path rule, and why relaxing it is not a one-line change (`homemaker-py-m4d`)
- §39.73 · 12267-12346 · Which operators throw the staircase away (`homemaker-py-t7q` step 1), and the one it caught in my own
- §39.74 · 12347-12465 · The half of `homemaker-py-t7q` that does not need a box: a repair operator, a measured null inside it, and one guard that is a defect fix
- §39.75 · 12466-12533 · The merged storey, opened: subdividing back into alignment, a ranking that measured badly, and the default flipped on §39.65's ruling
- §39.76 · 12534-12658 · What the ratio solver was solving for, and the declaration it was not reading (`homemaker-py-r8c`)
- §39.77 · 12659-12730 · A drawing I took for a human plan, and it was our own output (`homemaker-py-2g7.1`)
- §39.78 · 12731-12825 · The shape-curve DP's verdict is not exact, and neither cause is the rectangle approximation (`homemaker-py-ekc`)
- §39.79 · 12826-12893 · The operator census, widened: the structural invariants hold, and one operator cannot fire
- §39.80 · 12894-12979 · What omitting a required room costs, and why it is not one number (`homemaker-py-3i3`)
- §39.81 · 12980-13034 · The support_outside A/B: it clears the fail, and it does not pay for itself (`homemaker-py-3wq`)
- §39.82 · 13035-13109 · The `07b2058+orth` re-baseline, and three ways the tooling failed on a new machine
- §39.83 · 13110-13171 · What a missing room is worth, priced on the one real case (`homemaker-py-3i3`)
- §39.84 · 13172-13255 · A missing instance exempted its siblings from the checks (`homemaker-py-3i3`)
- §39.85 · 13256-13306 · The ruling, checked on every programme: it holds, by 14 to 152 fail-lines (`homemaker-py-3i3`)
- §39.86 · 13307-13366 · Why `support_outside` does not pay: its terrace is cut too narrow to pass (`homemaker-py-ek07`)
- §39.87 · 13367-13418 · Outdoor width: a six-foot balcony, not three metres (`homemaker-py-6ses`)
- §39.88 · 13419-13527 · The rectangle-frame pivot, measured before committing to it (`homemaker-py-8b2u`)
- §39.89 · 13528-13556 · The `1a24b6a+orth` sweep: §39.84's expectations checked
- §39.90 · 13557-13629 · A shape score for cropped cells: vertex count is the wrong test (`homemaker-py-8b2u.4`)
- §39.91 · 13630-13725 · The support_outside A/B under the tiered comparator: all its effect gone, and §39.86's cheap lever with it (`homemaker-py-ek07`)
- §39.92 · 13726-13760 · Evolved layouts reach IFC through homemaker-addon (`homemaker-py-8b2u.5`)
- §39.93 · 13761-13802 · The `place` trade re-measured at 2.3 m: the same trade, a little cheaper (`homemaker-py-ek07`)
- §39.94 · 13803-13882 · Format v2 reads and writes; the round trip found three things the scorer reads that are not geometry (`homemaker-py-8b2u.2`)
- §39.95 · 13883-13976 · Two of §39.94's three, fixed on the owner's rulings: daylight counted once, and stairs fitted whichever way is best (`homemaker-py-khgi`, `homemaker-py-8b2u.6`)
- §39.96 · 13977-14013 · The merge hands the wall up: the last of §39.94's three (`homemaker-py-3tzk`)
- §39.97 · 14014-14083 · Four more ways to re-describe a building, and crinkliness re-measured without the phantom walls
- §39.98 · 14084-14120 · The stale ratio in a live search: `undivide` moves a wall upstairs one time in six (`homemaker-py-3tzk`)
- §39.99 · 14121-14169 · The native geometry core, and a calibration that held on one corpus (`homemaker-py-8b2u.4`)
- §39.100 · 14170-14238 · Three more rulings: the wall above stays, listing order decides nothing, and a boxed-in core is a straight flight (`homemaker-py-3tzk`, `rwwv`, `8b2u.7`)
- §39.101 · 14239-14298 · Width, proportion and adjacency for a cell that need not be a quad (`homemaker-py-8b2u.4`)
- §39.102 · 14299-14356 · Width and proportion are read from the biggest fitted rectangle (`homemaker-py-8b2u.4`)
- §39.103 · 14357-14427 · The native tree: a v2 file scored as itself (`homemaker-py-8b2u.4`)
- §39.104 · 14428-14507 · The search runs on native trees, with the genes it always had (`homemaker-py-8b2u`)
- §39.105 · 14508-14607 · A score at half the cost, and one saving declined (`homemaker-py-8b2u.9`, `.10`, `.11`)
- §39.106 · 14608-14695 · Two readings taken while the box was busy: `core_undivide`, and the shape-curve DP on a native tree (`homemaker-py-w4e`, `8b2u.14`)
- §39.107 · 14696-14754 · How many trees draw one layout, and what that does and does not cost today (`homemaker-py-8b2u.15`)
- §39.108 · 14755-14791 · Outdoor slivers, re-measured at three later corpora: not reproduced (`homemaker-py-jak`)
- §39.109 · 14792-14914 · Sizing by arithmetic: most of the way on a cold topology, and a step backwards on a child (`homemaker-py-8b2u.12`, `.13`)
- §39.110 · 14915-14971 · What a child's 80 evaluations buy: three or four wins in eleven (`homemaker-py-8b2u.20`)
- §39.111 · 14972-15055 · The 2x2 at one objective: the terrace fail is rare now, and nothing separates the comparators (`homemaker-py-qkp0`)
- §39.112 · 15056-15101 · Three owner rulings on §39.105-§39.111's open questions (2026-10-07)
- §39.113 · 15102-15121 · The stair shaft is a cell made by division, like every other cell (owner's ruling, `homemaker-py-8b2u.16`)
- §39.114 · 15122-15181 · Would a canonical genome help? What the run logs say (`homemaker-py-8b2u.15`)
- §39.115 · 15182-15248 · Rulings on outdoor value and on the briefs, and a kit for drawing a design by hand (`homemaker-py-ecx`, `5nw`, `2g7.1`)
- §39.116 · 15249-15311 · A terrace is worth more than a garden; circulation is outside the rule; and the number is not yet settled (`homemaker-py-ecx`)
- §39.117 · 15312-15341 · The terrace is worth 120, until daylight scores outdoor space (owner's ruling, `homemaker-py-ecx`)
- §39.118 · 15342-15401 · A solver pass does make a better seed (`homemaker-py-8b2u.21`, container half)
- §39.119 · 15402-15508 · Pitched roofs for the IFC export (`homemaker-py-6e5u`)
- §39.121 · 15509-15588 · `child20`: a shorter inner loop loses the staircase one run in six (`homemaker-py-8b2u.20`)
- §39.122 · 15589-15625 · Two ideas set aside, and what would bring each back (owner's ruling, 2026-10-08; `homemaker-py-8b2u.20`, `homemaker-py-ek07`)
- §39.120 · 15626-15756 · The book of moves, read: specialists do what they say, a book adds little on programme-house, and `place_missing` plays where nothing is missing (`homemaker-py-urzf`)
- §39.123 · 15757-15828 · Where a move is played: aimed at a failing cell it removes a fail five times as often, and `undivide` carries most of it (`homemaker-py-urzf`)
- §39.125 · 15829-15956 · A stair gets a cell type of its own, `E` (owner's ruling, 2026-10-08; `homemaker-py-y4p4`)
- §39.124 · 15957-16025 · The pair census: on a design the search has finished with, no move and no pair of moves removes a fail (`homemaker-py-urzf`)
- §39.126 · 16026-16046 · The recorder names a child's parents; and why the recordings stay text files (`homemaker-py-urzf`)
- §39.127 · 16047-16135 · `E` built: no committed score moves, and the first census caught the new move (`homemaker-py-y4p4.1`)
- §39.128 · 16136-16211 · Storey height as something the search tunes: the variable alone does nothing, the jump does (`homemaker-py-y4p4.2`)
- §39.129 · 16212-16274 · `w4e`: the repaired `core_undivide` changes nothing a search can show -- and every A/B in the queue has been re-running the same control (`homemaker-py-w4e`)
- §39.131 · 16275-16369 · A light well: every one the move is willing to cut leaves fewer fails, and it is willing to cut few (`homemaker-py-evxm`)
- §39.130 · 16370-16436 · The scorer's labels, written back: `place_missing` stops cutting cells nobody asked for (`homemaker-py-urzf.1`)
- §39.132 · 16437-16546 · The other three of the five: an aim that does nothing to a finished design, briefs drafted, and the hand design beside twelve evolved ones (`homemaker-py-iplo`, `5nw`, `2g7.1`)
- §39.133 · 16547-16595 · The shaft repair earns its place: without it eight of 36 searches end with no staircase (`homemaker-py-t7q`)
- §39.134 · 16596-16638 · `--level-add-migrate` makes three-storey houses and worse ones; it stays off (`homemaker-py-v2k`)
- §39.135 · 16639-16703 · `--native` finds the same houses and takes a sixth longer; and the ten branches land (`homemaker-py-8b2u.8`)
- §39.136 · 16704-16857 · A native score at the quad tree's price, bit for bit; and a test that would have stopped queue 4 (`homemaker-py-8b2u.22`, `5nw`)
- §39.137 · 16858-16939 · Every fail of the owner's hand design, classified: eight are one blind wall, and the rest are six questions about the rules (`homemaker-py-2g7.2`)
- §39.138 · 16940-17035 · The owner's rulings on §39.137's questions; utility access and the single storey fail built (`homemaker-py-2g7.2`, branch `access-rulings`)
- §39.139 · 17036-17147 · Corridor, lobby and bathrooms: the second round of rulings; the first two built (`homemaker-py-2g7.11`, branch `access-rulings`)
- §39.140 · 17148-17239 · `level_add_migrate`'s shaft guard holds; only one of §39.134's three runs was stairless, and the gap is the fallback (`homemaker-py-4ln3`)
- §39.141 · 17240-17302 · `--seed-solver` buys a head start that is gone inside a thousand evaluations; it stays off (`homemaker-py-8b2u.21`)
- §39.142 · 17303-17394 · The `4428262+orth` re-baseline, and the owner's drawing as a seed: harbor-house ends at 9 fails against 30 (`homemaker-py-5nw`, `2g7.11`, `2g7.1`)
- §39.143 · 17395-17457 · Three answers on §39.142: corridors stand, stairs must be apart (built), and the cold search must find the drawing's kind of plan (`homemaker-py-2g7.12`, `2g7.13`)
- §39.144 · 17458-17537 · The drawing's footprint carries its daylight, and daylight alone does not rank a parti (`homemaker-py-2g7.13.1`)
- §39.145 · 17538-17628 · A scale-free catalogue on the scorer's own daylight rule, the seeds it gives harbor-house, and the A/B they are in (`homemaker-py-2g7.13.1`)
- §39.146 · 17629-17686 · The search cannot move a stair far, so the seeder offers several; and the seeder was not deterministic (`homemaker-py-2g7.13.1.6`, `9cpc`)
- §39.147 · 17687-17753 · The seeder's circulation repair was erasing its own bridges and destroying rooms; a corridor cut through a room instead (`homemaker-py-2g7.13.1.1`)
- §39.148 · 17754-17840 · The catalogue filter on all four programmes: maple-court can be lit at its minimum storeys and is not, programme-house is a block, and the seeder was not slow (`homemaker-py-2g7.13.1.3`)
- §39.149 · 17841-17912 · Room-to-wing allocation: CP-SAT finds as many as asked, area decides them, and exact shape feasibility prunes none (`homemaker-py-2g7.13.1.4`)
- §39.150 · 17913-17963 · The wings A/B: both seeded arms beat every cold run, footprint ahead of the catalogue, and n = 3 resolves neither margin (`homemaker-py-2g7.13.1`)
- §39.151 · 17964-18049 · Successive halving on harbor-house: a catalogue seed ranked ninth at 4k wins with 8 fails, and stairs do move (`homemaker-py-2g7.13.1.2`)
- §39.152 · 18050-18158 · Queue 5's A/Bs: `labels` and `well` null as expected, `aim` at the edge of resolving, and `heights` on programme-house costs hard fails by moving the search, not the ceiling (`homemaker-py-urzf.1`, `iplo`, `y4p4.2`, `evxm`)
- §39.153 · 18159-18194 · Owner's rulings on queue 5: label write-back adopted, `aim` to be settled, and storeys capped at 3.9 m in whole 75 mm courses (`homemaker-py-urzf.1`, `iplo`, `y4p4.2`)
- §39.154 · 18195-18240 · Label moves under write-back: up to half of `retype` and `level_retype` draws vanish into the scorer's relabelling (`homemaker-py-urzf`)
- §39.155 · 18241-18310 · Successive halving on maple-court: a catalogue seed wins with 23 fails against cold runs' 60-67, and crinkliness falls from 34-42 to 5 (`homemaker-py-2g7.13.1.9`)
- §39.156 · 18311-18338 · `aim` at 48 pairs: the score resolves in its favour, the fail count does not (`homemaker-py-iplo`)
- §39.157 · 18339-18372 · Re-baseline at `0d79403+orth`: what it is expected to show, written before it runs
- §39.158 · 18373-18424 · `--retype-kind`: label moves that the scorer's relabelling cannot erase (`homemaker-py-urzf.2`)
- §39.159 · 18425-18458 · The search keeps a connected storey but does not make one: every cold run on a multi-wing programme ends with every storey `not connected` (`homemaker-py-2g7.13.1.7`)
- §39.160 · 18459-18509 · A capacity-aware storey split stops storeys overflowing, and leaves the seeds' fail count where it was (`homemaker-py-2g7.13.1.8`)
- §39.161 · 18510-18570 · Spine first: a corridor through every wing before rooms are placed connects 10 of 16 maple-court seeds outright, once two seeder bugs were found (`homemaker-py-2g7.13.1.7`)
- §39.162 · 18571-18629 · Pivot: a grid of four quadrants turned on its other axis, every quadrant kept (`homemaker-py-mtfo`)
- §39.163 · 18630-18680 · Re-baseline at `0d79403+orth`: four of §39.157's five expectations held, and the one missed is maple-court coming in below the last corpus's range (`homemaker-py-vpx5`)
- §39.164 · 18681-18714 · The shape-curve DP backtracks to a storey's own ratios: its last false negative goes (`homemaker-py-3kp`)
- §39.165 · 18715-18796 · Divide-and-conquer pilot: a wing cut out of a building keeps its own fails exactly, loses the relations that crossed the cut, and is a cheap problem on its own (`homemaker-py-2g7.13.1.5`)
- §39.166 · 18797-18902 · Divide and conquer with exact context: a wing searched inside the frozen building repairs what a stand-alone wing broke, as well as an unfrozen search does (`homemaker-py-2g7.13.1.5`)
- §39.167 · 18903-19000 · The spine race on maple-court: a spine seed wins with 13 fails, the best maple-court design yet, having given its connection away at 8k (`homemaker-py-2g7.13.1.7`)
- §39.168 · 19001-19064 · The split race on harbor-house: dealt seeds win, 10 fails against the capacity arm's best of 12, as §39.160 expected (`homemaker-py-2g7.13.1.8`)
- §39.169 · 19065-19111 · The connectivity race: `connectivity_weight=auto` against the default, over §39.167's spine seeds -- design and expectation (`homemaker-py-2g7.13.1.10`)
- §39.170 · 19112-19170 · The connection guard, built and censused: a quarter of children disconnect a storey, the inner loop never reconnects one, and two in fourteen of the children a search would keep are the trade (`homemaker-py-2g7.13.1.10`)
- §39.171 · 19171-19205 · The pivot A/B on health-centre: null on fails, as §39.162 expected; pivot stays off (`homemaker-py-mtfo`)
- §39.172 · 19206-19274 · The connectivity race: `auto` picks a connected winner (16 fails, the best connected maple-court design), but only at the race's ranking -- inside the search the weight is a tie-break (`homemaker-py-2g7.13.1.10`)
- §39.173 · 19275-19348 · The guard race: no storey lost in 95 runs, and the winner is connected at 13 fails, the best maple-court design so far; one race, so the margin is not yet the guard's (`homemaker-py-2g7.13.1.10`)
- §39.174 · 19349-19385 · Owner's ruling: the connection guard and spine seeding are default on -- on slim evidence (`homemaker-py-2g7.13.1.10`)
- §39.175 · 19386-19419 · The guard on a second programme: harbor-house, §39.168's field with the guard on -- design and expectation (`homemaker-py-7bc2`)
- §39.176 · 19420-19444 · health-centre's "too few stairs" is a single-storey building charged for having no stair (`homemaker-py-esck`)
- §39.177 · 19445-19474 · Owner's ruling: a single-storey building needs no stair (`homemaker-py-esck`)
- §39.178 · 19475-19554 · The guard on harbor-house: it keeps the connections (1 run lost a storey, against 43) and the winner is level (9 against 10), but each run pays about a fail for it (`homemaker-py-7bc2`)
- §39.179 · 19555-19576 · Owner's ruling: restrict the connection guard to parents with every storey connected (`homemaker-py-7bc2`)
- §39.180 · 19577-19606 · The restricted connection guard, built: `--guard-connection=connected` (`homemaker-py-1d5p`)
- §39.181 · 19607-19632 · The restricted guard replayed: harbor-house's cost is gone, maple-court keeps every connected seed (`homemaker-py-1d5p`)
- §39.182 · 19633-19670 · The spine race on harbor-house: design and expectation (`homemaker-py-7bc2`)
- §39.183 · 19671-19736 · The spine race on harbor-house: spine connects the seeds, and a no-spine seed wins (`homemaker-py-7bc2`)
- §39.184 · 19737-19789 · Storey heights on harbor-house, capped: a continuation A/B, design and expectation (`homemaker-py-y4p4.2`)
- §39.185 · 19790-19849 · Storey heights on harbor-house, capped: level on fails and score, and the owner's ruling that a lower storey is a fair saving (`homemaker-py-y4p4.2`)
- §39.186 · 19850-19950 · Single-loaded wings on maple-court: a race, design and expectation (`homemaker-py-sp11`)
- §39.187 · 19951-20057 · The single-loaded race's result: a single seed won, and it is double-loaded (`homemaker-py-sp11`)
- §39.188 · 20058-20148 · The double-loaded penalty on synthetic plots: no value tested buys a single-loaded plan, and the seed decides (`homemaker-py-srl0`)
- §39.189 · 20149-20196 · Owner's answers: penalty dropped, a corridor-long stair doubted, clean seeds raced
- §39.190 · 20197-20236 · Pivot on three cells: moving the T where they meet (`homemaker-py-hjc5`)
- §39.191 · 20237-20286 · Swapping neighbouring cells: rooms for rooms is already the scorer's move (`homemaker-py-8wgz`)
- §39.192 · 20287-20333 · The clean-seed race: a single-loaded north range at 12 fails, in a building that is not connected (`homemaker-py-4872`)
- §39.193 · 20334-20348 · Owner's ruling on the long stair: split it, do not cap it (`homemaker-py-yd6t`)
- §39.194 · 20349-20392 · Joining `clean-9`'s wings costs two fails before any search: 14, connected, against `single-2`'s 13 (`homemaker-py-73r9`)
- §39.195 · 20393-20443 · A search from the joined design: one run reaches 11 fails, connected and single-loaded, and the arms' medians are level (`homemaker-py-73r9`)
- §39.196 · 20444-20505 · The split of a long stair, built: no fail on `single-2`, once there is a door between the parts (`homemaker-py-yd6t`)
- §39.197 · 20506-20546 · Owner's ruling on the single-storey stair, the repair priced elsewhere, and the race with the split on (`homemaker-py-yd6t`, `homemaker-py-05k3`)
- §39.198 · 20547-20593 · The race with the split on: every long stair splits at no fail, and a new low of 10 on maple-court owed to something else (`homemaker-py-yd6t`)
- §39.199 · 20594-20624 · The race winners' low fail counts include rooms built at 2-30% of their size, each charged one fail (`homemaker-py-hlm1`)
- §39.200 · 20625-20715 · The score adds up area: re-ranking and re-tuning designs under a programme-centric score (`homemaker-py-5fje`)
- §39.201 · 20716-20819 · A plan to settle the aggregation questions by experiment (`homemaker-py-5fje`)
- §39.202 · 20820-20857 · Three questionnaire items worked through, before asking them (`homemaker-py-5fje.2`)
- §39.203 · 20858-20902 · The questionnaire, built and pre-tested: five items to ask (`homemaker-py-5fje.2`)
- §39.204 · 20903-20976 · The owner's answers: P1 agrees with all six, today's score with one (`homemaker-py-5fje.2`)
- §39.205 · 20977-21050 · The report card: plain facts about a plan, the yardstick no candidate owns (`homemaker-py-5fje.1`)
- §39.206 · 21051-21090 · The blind judging kit, and a round 0 ready to ask (`homemaker-py-5fje.3`)
- §39.207 · 21091-21162 · Round 0 answered: P1 sides with the owner on 18 of 25 whole plans, today's score on 7 (`homemaker-py-5fje.3`)
- §39.208 · 21163-21224 · Phase 1, tuned twins: P1 does not make the slivers A0 does, but it shrinks rooms below their brief (`homemaker-py-5fje.4`)
- §39.209 · 21225-21248 · Judging round 1, built: tuned twins of one plan, A0's walls against P1's or P1u's (`homemaker-py-5fje.10`)
- §39.210 · 21249-21300 · Round 1 answered: between twins the sliver decides, and the scorer charges nothing for a stair too small to climb (`homemaker-py-5fje.10`)
- §39.211 · 21301-21349 · Owner's ruling: every stair is scored for fit, and a stair that cannot hold a flight is a missing stair (`homemaker-py-5fje.11`)
- §39.212 · 21350-21406 · Why P1 shrinks rooms: every room's daylight factor is a vote for 2.5 m of depth per lit wall (`homemaker-py-5fje.9`)
- §39.213 · 21407-21480 · Owner's ruling: daylight is a minimum, and with it P1's shrink is left to the size factor alone (`homemaker-py-5fje.13`)
- §39.214 · 21481-21527 · Circulation as a network: pieces of corridor track the judge's choices, amount does not (`homemaker-py-5fje.7`)
- §39.215 · 21528-21565 · Owner's ruling: one fail per extra piece of circulation (`homemaker-py-5fje.7`)
- §39.216 · 21566-21631 · Owner's ruling: a stair may turn fewer times than its doors allow, and its flights narrow to fit (`homemaker-py-5fje.12`)
- §39.217 · 21632-21681 · Phase 2: the aggregation is a config key, and today's score is bit-identical under its default (`homemaker-py-5fje.5`)
- §39.218 · 21682-21742 · The ranking order under a programme-centric score is an experiment: `--rank` and `--aggregation` (`homemaker-py-5fje.14`)
- §39.219 · 21743-21783 · Phase 3 launched: the full (aggregation, rank) factorial, nine arms at six slots (`homemaker-py-5fje.6`)
- §39.220 · 21784-21856 · Phase 3 results: all nine arms, paired report cards (`homemaker-py-5fje.6`)
- §39.221 · 21857-21930 · Round 2 answered: tiers loses, A0 and P1 under `fails` tie, and the judge's "sliver" is any cell under 0.8 m (`homemaker-py-5fje.15`)
- §39.222 · 21931-21988 · Owner's rulings on round 2: a sliver room fails, a stair cell in no shaft is circulation, a run of them is a corridor (`homemaker-py-5fje.16`, `homemaker-py-5fje.17`)
- §39.223 · 21989-22011 · The report card counts slivers of every type (`homemaker-py-5fje.16`)
- §39.224 · 22012-22034 · Phase 3 again at the sliver objective: the four core arms, expectations written first (`homemaker-py-5fje.6`)
- §39.225 · 22035-22067 · `judge_pairs.py report --rescore`: rounds 0-2 at today's objective (`homemaker-py-n4kk`)
- §39.226 · 22068-22125 · Phase 3 at the sliver objective: results against §39.224's expectations (`homemaker-py-5fje.6`)
- §39.227 · 22126-22141 · Phase 4 deferred: no aggregation switch until the measured levers are worked (owner's ruling, `homemaker-py-5fje`)
- §39.228 · 22142-22201 · What "shape" means, measured: the columns see what the notes name, and decide nothing (`homemaker-py-5fje.8`)
- §39.229 · 22202-22248 · The owner on §39.228: yards, corners, storeys, enclosed "outside", and wings of light (owner's rulings, 2026-11-15)
- §39.230 · 22249-22306 · Roof, slab and corners priced over 60 designs: a cost is inert on finished designs, and what flips one storey to two (`homemaker-py-5fje.20`, `5fje.21`)
- §39.231 · 22307-22378 · Landed: roof, slab and corners in the cost, the enclosed-outdoor fail, and `--split-stair` on (`homemaker-py-5fje.20`, `5fje.21`, `lycb`)
- §39.232 · 22379-22406 · health-centre through the catalogue, at `0c8446f+orth`: the race and its expectations (`homemaker-py-5fje.19`)
- §39.233 · 22407-22453 · health-centre through the catalogue: a court plan wins at 6 fails, and no two-storey seed ever joins its storeys (`homemaker-py-5fje.19`)
- §39.234 · 22454-22501 · Why two-storey catalogue seeds lose: upstairs rooms in ground-floor cells, more than disconnection (`homemaker-py-5fje.22`)
- §39.235 · 22502-22544 · A room-swap pass in the seeder, and the health-centre race again with it (`homemaker-py-5fje.22`)
- §39.236 · 22545-22586 · With the swap, a two-storey health-centre wins at 0 fails (`homemaker-py-5fje.22`)
- §39.237 · 22587-22650 · Owner's rulings on the 0-fail winner: long stairs fail, and every storey joins on its own (`homemaker-py-5fje.23`)
- §39.238 · 22651-22672 · The health-centre race at the rulings' stamp: expectations (`homemaker-py-5fje.23`)
- §39.239 · 22673-22705 · At the rulings' stamp a one-storey health-centre wins, at 2 fails (`homemaker-py-5fje.23`)
- §39.240 · 22706-22743 · The owner on the one-storey winner: the north wing's turn, the double-loaded south wing, and the reception (`homemaker-py-5fje.23`)
- §39.241 · 22744-22815 · Owner's corridor rulings: too wide, superfluous, and double-loaded (`homemaker-py-5fje.24`-`.27`)
- §39.242 · 22816-22834 · The health-centre race at the corridor rulings: expectations (`homemaker-py-5fje.24`)
- §39.243 · 22835-22899 · The corridors race read, and the owner's ruling on stairs side by side (`homemaker-py-5fje.24`, `.28`, `.29`)
- §39.244 · 22900-22946 · Stair placement by travel, priced before a rule (`homemaker-py-5fje.29`)
- §39.245 · 22947-23008 · Dead ends at 11 m, exits on the ground, and what the travel measure costs (`homemaker-py-5fje.29`)
- §39.246 · 23009-23057 · Owner's ruling: a dead end over 11 m fails (`homemaker-py-5fje.29`)
- §39.247 · 23058-23075 · The health-centre race at the dead-end rule: expectations (`homemaker-py-5fje.29`)
- §39.248 · 23076-23106 · The dead-end race read (`homemaker-py-5fje.29`)
- §39.249 · 23107-23179 · Owner's rulings: narrow rooms, outdoor space is not circulation, token rooms are removed (`homemaker-py-hlm1`)
- §39.250 · 23180-23193 · The health-centre race at the rulings of §39.249: expectations (`homemaker-py-hlm1`)
- §39.251 · 23194-23243 · The health-centre race at the rulings of §39.249: read (`homemaker-py-hlm1`)
- §39.252 · 23244-23267 · Do `remove_token` and `merge_circulation` earn their draw? Expectations (`homemaker-py-hlm1`, `homemaker-py-5fje.25`)
- §39.253 · 23268-23287 · The no-moves race: read (`homemaker-py-hlm1`, `homemaker-py-5fje.25`)
- §39.254 · 23288-23302 · Stage-0 replicates of the moves A/B: expectations (`homemaker-py-hlm1`, `homemaker-py-5fje.25`)
- §39.255 · 23303-23332 · Stage-0 replicates of the moves A/B: read (`homemaker-py-hlm1`, `homemaker-py-5fje.25`)
- §39.256 · 23333-23351 · harbor-house and maple-court raced at today's objective: expectations (`homemaker-py-hlm1`)
- §39.257 · 23352-23391 · harbor-house and maple-court at today's objective: read (`homemaker-py-hlm1`)
- §39.258 · 23392-23413 · maple-court from single-row seeds at today's objective: expectations (`homemaker-py-3xvb`)
- §39.259 · 23414-23459 · maple-court from single-row seeds: read (`homemaker-py-3xvb`)
- §39.260 · 23460-23481 · maple-court from single-row seeds with shared-edge spines: expectations (`homemaker-py-3xvb`)
- §39.261 · 23482-23526 · maple-court with shared-edge spines: read (`homemaker-py-3xvb`)
- §39.262 · 23527-23550 · The edge-spine field with the unrestricted guard: expectations (`homemaker-py-3xvb`)
- §39.263 · 23551-23602 · The edge-spine field with the unrestricted guard: read (`homemaker-py-3xvb`)
- §39.264 · 23603-23663 · Which unguarded step disconnects a storey: the count was pieces, and the one real escape is the polish re-tune (`homemaker-py-uyfy`)
- §39.265 · 23664-23690 · The edge-spine field with a guard that counts pieces: expectations (`homemaker-py-h3ie`)
- §39.266 · 23691-23753 · The edge-spine field with a guard that counts pieces: read (`homemaker-py-h3ie`)
- §39.267 · 23754-23814 · A move that joins circulation pieces: the census (`homemaker-py-c0jw`)
- §39.268 · 23815-23846 · A move that joins circulation pieces: race expectations, and a ruling on cover (`homemaker-py-c0jw`)
- §39.269 · 23847-23920 · Partial cover: the design, priced (`homemaker-py-vcop`)
- §39.270 · 23921-23952 · Partial cover: a window onto an outside space is a window (`homemaker-py-vcop`)
- §39.271 · 23953-24012 · A move that joins circulation pieces: the race, read (`homemaker-py-c0jw`)
- §39.272 · 24013-24054 · Partial cover: landed (`homemaker-py-vcop`)
- §39.273 · 24055-24079 · The edge-spine field at the partial-cover objective: expectations (`homemaker-py-vcop`)
- §39.274 · 24080-24136 · The edge-spine field at the partial-cover objective: read (`homemaker-py-vcop`, `homemaker-py-c0jw`)
- §39.275 · 24137-24160 · The edge-spine field under the default guard, with and without the bridge: expectations (`homemaker-py-vcop`, `homemaker-py-c0jw`)
- §39.276 · 24161-24224 · The edge-spine field under the default guard, with and without the bridge: read (`homemaker-py-vcop`, `homemaker-py-c0jw`)
- §39.277 · 24225-24262 · The default guard is `pieces`, with the cut bridge on (owner's ruling, `homemaker-py-c0jw`)
- §39.278 · 24263-24298 · §39.277's defaults on harbor-house: expectations
- §39.279 · 24299-24349 · §39.277's defaults on harbor-house: read (`homemaker-py-qezc`)
- §39.280 · 24350-24403 · The health-centre brief redone: an entrance lobby, a public usage, and four more rulings (owner, `homemaker-py-5fje.27`, `homemaker-py-r2a9`)
- §39.281 · 24404-24424 · The all-programme re-baseline at §39.277's search and §39.280's health-centre brief: expectations
- §39.282 · 24425-24470 · The `a0a4a0b9+orth` re-baseline, read against §39.281 (`homemaker-py-lte8`)
- §39.283 · 24471-24524 · §39.85's ruling was never broken: the checking tool lost sight of the stairs (`homemaker-py-yqhn`)
- §39.284 · 24525-24568 · Health-centre's split ground floor is the least split it has been (`homemaker-py-bdxj`)
- §39.285 · 24569-24630 · Owner's ruling: a public room is general circulation
- §39.286 · 24631-24673 · The `05efa03a+orth` health-centre sweep, read against §39.285 (`homemaker-py-tdh9`)
- §39.287 · 24674-24728 · The search credits adjacency as the scorer does: `--adjacency-as-scored` (`homemaker-py-28nc`)
- §39.288 · 24729-24781 · The `--adjacency-as-scored` A/B on health-centre: fewer fails, resolved (`homemaker-py-28nc`)
- §39.289 · 24782-24863 · The `--adjacency-as-scored` A/B on harbor-house: no difference, and the predicted mechanism had nothing to act on (`homemaker-py-28nc`)
- §39.290 · 24864-24912 · A move that retires a stranded circulation stub: the census, a null (`homemaker-py-prfb`)
- §39.291 · 24913-24970 · Re-cutting the rooms round a stranded stub: the census, a second null (`homemaker-py-prfb`)
- §39.292 · 24971-25038 · Routed circulation on finished designs: the router joins, the rooms pay (`homemaker-py-8b2u.17`)
- §39.293 · 25039-25094 · Routed circulation at construction: seeds, four arms, no gain (`homemaker-py-8b2u.17`)
- §39.294 · 25095-25154 · Oversized rooms: the census, and what a rule against them would cost (`homemaker-py-s36o`)
- §39.295 · 25155-25204 · Owner's ruling: a room at twice its size target fails `oversized` (`homemaker-py-s36o`)
- §39.296 · 25205-25226 · The harbor-house race at the `oversized` ruling: expectations (`homemaker-py-s36o`)
- §39.297 · 25227-25259 · The harbor-house race at the `oversized` ruling: read (`homemaker-py-s36o`)
- §39.298 · 25260-25312 · A central stair, measured: each stair against the best cell it could stand in (`homemaker-py-5fje.29`)
- §39.299 · 25313-25360 · Owner's ruling: a stair far from its best column fails `stair not central` (`homemaker-py-5fje.29`)
- §39.300 · 25361-25381 · The harbor-house race at the `stair not central` ruling: expectations (`homemaker-py-5fje.29`)
- §39.301 · 25382-25418 · The harbor-house race at the `stair not central` ruling: read (`homemaker-py-5fje.29`)
- §39.302 · 25419-25439 · Owner's ruling: one stair must be central, and one where the brief asks for two is still a fail (`homemaker-py-5fje.29`)
- §39.303 · 25440-25511 · The aggregation re-posed at `15b48390`: today's numbers, a P1 race on harbor-house, and judging round 4 (`homemaker-py-5fje.30`)
