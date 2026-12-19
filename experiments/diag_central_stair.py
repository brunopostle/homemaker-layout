"""Price and verify the `stair not central` rule (``homemaker-py-5fje.29``,
DESIGN.md §39.298-§39.299) over every committed design.

``--snapshot FILE`` scores every design that ``diag_s36o_oversize.designs``
finds (score and fail list) and saves them. Take one before the rule lands
and one after. ``--diff A B`` then reports, per programme, which designs
gained or lost fails and which fails they were, and whether each programme's
best design changed. The only expected change is a ``stair not central``
line, which multiplies a score by exactly 0.5. Any other change is a defect,
and the diff says so.

    HOMEMAKER_ORTHOGONAL_DIVISION=1 python experiments/diag_central_stair.py --snapshot before.json
    HOMEMAKER_ORTHOGONAL_DIVISION=1 python experiments/diag_central_stair.py --diff before.json after.json
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import diag_s36o_oversize as s36o  # noqa: E402

REPO = s36o.REPO
RULE = "stair not central"


def one(args):
    path, prog = args
    from homemaker_layout import dom, geometry
    try:
        fit = s36o.fitness(prog)
        root = dom.load(str(path))
        dom.link(root)
        geometry.clear_cache()
        score, fails = fit.score_with_fails(root)
        return str(path.relative_to(REPO)), prog, score, sorted(fails), None
    except Exception as e:  # noqa: BLE001 -- recorded, reported
        return str(path.relative_to(REPO)), prog, None, None, repr(e)


def snapshot(out: str, jobs: int) -> int:
    from homemaker_layout import geometry
    if not geometry.ORTHOGONAL_DIVISION:
        sys.exit("set HOMEMAKER_ORTHOGONAL_DIVISION=1")
    ds = s36o.designs()
    with Pool(jobs) as pool:
        recs = pool.map(one, ds, chunksize=4)
    data = {p: {"prog": g, "score": s, "fails": f, "error": e} for p, g, s, f, e in recs}
    Path(out).write_text(json.dumps(data, indent=0))
    print(f"{len(data)} designs, {sum(1 for r in data.values() if r['error'])} errors -> {out}")
    return 0


def diff(a_path: str, b_path: str) -> int:
    A = json.loads(Path(a_path).read_text())
    B = json.loads(Path(b_path).read_text())
    by = collections.defaultdict(list)
    bad = 0
    for p, a in A.items():
        b = B.get(p)
        if b is None or a["error"] or b["error"]:
            if (a["error"] or "") != ((b or {}).get("error") or ""):
                print("ERROR differs:", p, a["error"], (b or {}).get("error"))
                bad += 1
            continue
        ca, cb = collections.Counter(a["fails"]), collections.Counter(b["fails"])
        added, removed = cb - ca, ca - cb
        other = [f for f in added if RULE not in f] + list(removed)
        n = sum(added[f] for f in added if RULE in f)
        expect = a["score"] * 0.5 ** n
        if other or abs(b["score"] - expect) > 1e-12 * max(1.0, abs(expect)):
            print(f"UNEXPECTED {p}: +{dict(added)} -{dict(removed)} "
                  f"score {a['score']:.6g} -> {b['score']:.6g} (expected {expect:.6g})")
            bad += 1
        by[a["prog"]].append((p, n, a, b))
    for prog, rows in sorted(by.items()):
        hit = [r for r in rows if r[1]]
        best_a = max(rows, key=lambda r: r[2]["score"])
        best_b = max(rows, key=lambda r: r[3]["score"])
        print(f"== {prog}: {len(rows)} designs, {len(hit)} gain the fail, "
              f"{sum(r[1] for r in hit)} fails added, most on one {max((r[1] for r in hit), default=0)}")
        print(f"   best before {best_a[0]} ({len(best_a[2]['fails'])} fails)")
        print(f"   best after  {best_b[0]} ({len(best_b[3]['fails'])} fails)"
              + ("  (same)" if best_a[0] == best_b[0] else "  CHANGED"))
    print("verification:", "PASS" if not bad else f"FAIL ({bad})")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--snapshot")
    ap.add_argument("--diff", nargs=2)
    ap.add_argument("--jobs", type=int, default=6)
    a = ap.parse_args()
    if a.snapshot:
        return snapshot(a.snapshot, a.jobs)
    if a.diff:
        return diff(*a.diff)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
