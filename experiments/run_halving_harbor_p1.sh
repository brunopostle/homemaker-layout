#!/bin/bash
# homemaker-py-5fje.30: the aggregation re-posed. run_halving_harbor_central.sh
# (A0, §39.300-§39.301) again over the same field, seeds, names and settings,
# with ONE change: HOMEMAKER_AGGREGATION=P1. The race still ranks on total
# fails, so this is the P1-fails arm. Same search commit and config as the A0
# race; stage 0 pairs with it through pair_halving_stages.py.
# Expectations in DESIGN.md §39.303.
#
#   setsid nohup experiments/run_halving_harbor_p1.sh > ~/homemaker-halving-harbor-p1.log 2>&1 < /dev/null &
cd "$(dirname "$0")/.." || exit 1
SLOTS=${SLOTS:-7}
export HOMEMAKER_PIVOT3=1 HOMEMAKER_ORTHOGONAL_DIVISION=1 HOMEMAKER_AGGREGATION=P1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
unset HOMEMAKER_MOVE_LOG HOMEMAKER_SEED_SOLVER HOMEMAKER_CORE_UNDIVIDE_REPAIRED \
      HOMEMAKER_TUNE_HEIGHTS HOMEMAKER_NATIVE HOMEMAKER_LIGHT_WELL HOMEMAKER_LABEL_WRITEBACK \
      HOMEMAKER_AIM_UNDIVIDE HOMEMAKER_RETYPE_KIND HOMEMAKER_PIVOT HOMEMAKER_GUARD_CONNECTION \
      HOMEMAKER_SPLIT_STAIR HOMEMAKER_REMOVE_TOKEN HOMEMAKER_MERGE_CIRCULATION HOMEMAKER_AGGREGATION_PHI
say() { echo "=== $(date '+%F %T') $*"; }
publish() {   # publish <message> <paths...>
    local msg=$1; shift
    git add -- "$@" && git commit -q -m "$msg

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" && { git pull -q --rebase; git push -q; } \
        || echo "!!! could not publish: $msg"
}

until ! pgrep -f 'homemaker_layout[.]evolve|homemaker-evolve |flag_ab[.]py |run_coldstart_baseline[.]py |successive_halving[.]py ' >/dev/null; do
    say "waiting for the box"; sleep 300
done
[ "$(git branch --show-current)" = main ] || { echo "!!! not on main"; exit 1; }
git pull -q --rebase || echo "(pull failed; working with what is here)"
STAMP=$(python -c "import importlib.util as u; s=u.spec_from_file_location('r','experiments/run_coldstart_baseline.py'); m=u.module_from_spec(s); s.loader.exec_module(m); print(m.objective_commit(), m.search_commit(), m.search_config()[0])")
say "start: objective, search, config = $STAMP; HEAD $(git rev-parse --short HEAD)"

P=harbor-house
SRC=experiments/results/halving-harbor-rooms
R=experiments/results/halving-harbor-p1
W=$HOME/halving-harbor-p1
mkdir -p $R
cp -f $SRC/seed-*.dom $SRC/cold-?.dom $R/
n=$(ls $R/seed-*.dom $R/cold-?.dom | wc -l)
[ "$n" -eq 31 ] || { echo "!!! expected 31 candidates, have $n"; exit 1; }
case "$STAMP" in *+P1\ *) ;; *) echo "!!! stamp is not +P1: $STAMP"; exit 1;; esac
say "$P: race, $n candidates (the field of §39.257), P1"
python -u experiments/successive_halving.py --programme $P \
    --seeds $R/seed-*.dom $R/cold-a.dom $R/cold-b.dom $R/cold-c.dom \
    --start 4000 --final 128000 --eta 2 --slots "$SLOTS" --rank total \
    --work "$W" --output "$R/winner.dom" > $R/race.log 2>&1
say "$P: race finished (rc=$?)"
cp -f $W/stages.tsv $R/stages.tsv
python experiments/diag_halving_connect.py $W $R --programme $P > $R/connect.txt 2>&1
python experiments/diag_halving_stairs.py $W > $R/stairs.txt 2>&1
python experiments/diag_halving_carry.py $R/winner.dom --programme $P \
    --seeds-dir $R --cold "${STAMP%% *}" > $R/carry.txt 2>&1
last=$(ls -d $W/s[0-9]* | sort -V | tail -1)
for f in $last/*/out.dom; do cp -f "$f" "$R/final-$(basename "$(dirname "$f")").dom"; done
grep -l Traceback $R/*.txt $R/*.log 2>/dev/null && echo "!!! a step raised: read it before the results"
publish "harbor-house P1 race at $STAMP: results (homemaker-py-5fje.30)" $R
say "race complete"
