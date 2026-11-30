#!/usr/bin/env python
"""homemaker-py-uyfy: which unguarded step of a halving-race run disconnects a storey?

Under ``--guard-connection=any`` every bred child is declined if it disconnects a
storey its primary parent had connected, yet 17 of 67 stage-0 runs on maple-court's
edge field ended with more ``level N not connected`` than their seed (DESIGN.md
§39.263). The steps no guard looks at:

  seed       the seed file, scored canonically (what connect.txt counted);
  re-tune    the main search's first evaluation of the seed, under the run's own
             (leaf-sharing) scorer -- the parent every later child is guarded against;
  search     the main search's best, under the sharing scorer and canonically;
  unfold     that best after ``unfold_shared_leaves``, canonically;
  polish     the polish search's re-tune of the unfolded seed, and its best;
  collapse   the finish-time relabel, canonically; this is what out.dom holds.

This replays a race's run in-process with the race's own arguments (the rng seed is
read from the run's log.txt) and logs the ``not connected`` storeys after each step.
The replay is checked against the race: the final fail count must equal the one the
race's out.dom scores at, or the step counts describe some other run.

    HOMEMAKER_PIVOT3=1 HOMEMAKER_ORTHOGONAL_DIVISION=1 \\
        python experiments/diag_uyfy_unguarded.py ~/halving-maple-guard-any/s0/edge-11 \\
        --programme maple-court --evolve-args=--guard-connection=any

Set the environment as the race did: driver and geometry read it at import.
"""
from __future__ import annotations

import argparse
import copy
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from homemaker_layout import driver, dom, evolve  # noqa: E402
from homemaker_layout.fitness import Fitness  # noqa: E402
from homemaker_layout.fitness_cmd import load_config  # noqa: E402


def levels(fails) -> list[str]:
    return sorted(f.split()[1] for f in driver._unconnected_levels(fails))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("run", nargs="+", help="race run directories (seed.dom, log.txt, out.dom)")
    ap.add_argument("--programme", default="maple-court")
    ap.add_argument("--budget", type=int, default=4000)
    ap.add_argument("--evolve-args", default="")
    a = ap.parse_args(argv)

    fit = Fitness(*load_config(REPO / "examples" / a.programme))

    def canon(root) -> list[str]:
        _, fails = fit.score_with_fails(copy.deepcopy(root))
        return levels(fails)

    def canon_n(root) -> int:
        _, fails = fit.score_with_fails(copy.deepcopy(root))
        return len(fails)

    steps: list[tuple[str, str]] = []

    def note(step, what):
        steps.append((step, what))
        print(f"    >> {step:<22} {what}", file=sys.stderr, flush=True)

    # --- hooks ---------------------------------------------------------------
    phase = {"name": "search"}
    real_evaluate = driver._evaluate
    real_search = driver.search
    real_polish = driver.polish_finish
    real_collapse = driver.collapse_best
    real_unfold = driver.operators.unfold_shared_leaves

    def evaluate(*args, **kw):
        ind, used = real_evaluate(*args, **kw)
        lineage = kw.get("lineage", args[5] if len(args) > 5 else None)
        if lineage == "seed" and phase["name"] in ("search", "polish") and ind is not None:
            note(f"{phase['name']} re-tune",
                 f"own {levels(ind.fails)}  canon {canon(ind.root)}")
        return ind, used

    def search(*args, **kw):
        r = real_search(*args, **kw)
        if r.best is not None:
            note(f"{phase['name']} best",
                 f"own {levels(r.best.fails)}  canon {canon(r.best.root)}")
        return r

    def unfold(root, *args, **kw):
        n = real_unfold(root, *args, **kw)
        note("unfold", f"{n} copies, canon {canon(root)}")
        return n

    def polish(r, *args, **kw):
        phase["name"] = "polish"
        return real_polish(r, *args, **kw)

    def collapse(r, *args, **kw):
        r2 = real_collapse(r, *args, **kw)
        note("collapse", f"canon {canon(r2.best.root)}")
        return r2

    driver._evaluate = evaluate
    driver.search = search
    driver.polish_finish = polish
    driver.collapse_best = collapse
    driver.operators.unfold_shared_leaves = unfold

    rc = 0
    for run in map(Path, a.run):
        run = run.expanduser().resolve()
        m = re.search(r"rng seed\s*:\s*(\d+)", (run / "log.txt").read_text())
        if not m:
            print(f"{run.name}: no rng seed in log.txt", file=sys.stderr)
            rc = 1
            continue
        want = canon_n(dom.load(str(run / "out.dom")))
        seed_levels = canon(dom.load(str(run / "seed.dom")))
        steps.clear()
        phase["name"] = "search"
        print(f"=== {run.name}: rng {m.group(1)}, seed canon {seed_levels}", file=sys.stderr,
              flush=True)
        with tempfile.TemporaryDirectory(prefix="uyfy-") as tmp:
            for f in ("seed.dom", "patterns.config", "costs.config"):
                if (run / f).exists():
                    shutil.copyfile(run / f, Path(tmp) / f)
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                evolve.main(["seed.dom", "--budget", str(a.budget), "--workers", "1",
                             "--seed", m.group(1), "--output", "out.dom",
                             *a.evolve_args.split()])
                got = canon_n(dom.load("out.dom"))
                got_levels = canon(dom.load("out.dom"))
            finally:
                os.chdir(cwd)
        ok = "replays" if got == want else f"DOES NOT REPLAY (race {want})"
        print(f"\n{run.name}  seed {seed_levels}  ->  out {got_levels}   {got} fails, {ok}")
        for step, what in steps:
            print(f"  {step:<22} {what}")
        if got != want:
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
