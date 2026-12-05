#!/bin/bash
# homemaker-py-vcop: maple-court's edge-spine field at the partial-cover objective
# (DESIGN.md §39.272). The cover rule moved the objective, so no earlier race is a
# control; this script runs both arms, the same 67 candidates (seed files, rng seed
# per name) as §39.261/§39.266/§39.271:
#
#   ARM=control  --guard-connection=$GUARD, nothing else    (run first)
#   ARM=bridge   --bridge-circulation --bridge-cut --bridge-outside-cost 6
#                --guard-connection=$GUARD, paired at stage 0 with the control
#
# GUARD defaults to pieces. Expectations in DESIGN.md §39.273.
#
#   ARM=control setsid nohup experiments/run_halving_maple_cover.sh > ~/homemaker-halving-maple-cover-control.log 2>&1 < /dev/null &
#   ARM=bridge  setsid nohup experiments/run_halving_maple_cover.sh > ~/homemaker-halving-maple-cover-bridge.log 2>&1 < /dev/null &
#   RESUME=1 ARM=... (appending to the same log) to resume
cd "$(dirname "$0")/.." || exit 1
SLOTS=${SLOTS:-8}
GUARD=${GUARD:-pieces}
export HOMEMAKER_PIVOT3=1 HOMEMAKER_ORTHOGONAL_DIVISION=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
unset HOMEMAKER_MOVE_LOG HOMEMAKER_SEED_SOLVER HOMEMAKER_CORE_UNDIVIDE_REPAIRED \
      HOMEMAKER_TUNE_HEIGHTS HOMEMAKER_NATIVE HOMEMAKER_LIGHT_WELL HOMEMAKER_LABEL_WRITEBACK \
      HOMEMAKER_AIM_UNDIVIDE HOMEMAKER_RETYPE_KIND HOMEMAKER_PIVOT HOMEMAKER_GUARD_CONNECTION \
      HOMEMAKER_SPLIT_STAIR HOMEMAKER_REMOVE_TOKEN HOMEMAKER_MERGE_CIRCULATION \
      HOMEMAKER_BRIDGE_CIRCULATION HOMEMAKER_BRIDGE_OUTSIDE_COST HOMEMAKER_BRIDGE_CUT
say() { echo "=== $(date '+%F %T') $*"; }
publish() {   # publish <message> <paths...>
    local msg=$1; shift
    git add -- "$@" && git commit -q -m "$msg

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01NE6FXs7ZwmmJsgwHuK1NiB" && { git pull -q --rebase; git push -q; } \
        || echo "!!! could not publish: $msg"
}

until ! pgrep -f 'homemaker_layout[.]evolve|homemaker-evolve |flag_ab[.]py |run_coldstart_baseline[.]py |successive_halving[.]py ' >/dev/null; do
    say "waiting for the box"; sleep 300
done
[ "$(git branch --show-current)" = main ] || { echo "!!! not on main"; exit 1; }
git pull -q --rebase || echo "(pull failed; working with what is here)"
STAMP=$(python -c "import importlib.util as u; s=u.spec_from_file_location('r','experiments/run_coldstart_baseline.py'); m=u.module_from_spec(s); s.loader.exec_module(m); print(m.objective_commit(), m.search_commit(), m.search_config()[0])")
case "$ARM" in
    control) ARGS="--no-bridge-circulation --guard-connection=$GUARD" ;;   # explicit since the bridge is default on (§39.277)
    bridge)  ARGS="--bridge-circulation --bridge-cut --bridge-outside-cost 6 --guard-connection=$GUARD" ;;
    *) echo "!!! ARM must be control or bridge"; exit 1 ;;
esac
say "start: objective, search, config = $STAMP (before $ARGS); HEAD $(git rev-parse --short HEAD)"

P=maple-court
C=experiments/results/halving-maple-edge-rooms      # the field: its seed files
R=experiments/results/halving-maple-cover-$GUARD-$ARM
W=$HOME/halving-maple-cover-$GUARD-$ARM
CR=experiments/results/halving-maple-cover-$GUARD-control
CW=$HOME/halving-maple-cover-$GUARD-control
mkdir -p $R
n=$(ls $C/edge-*.dom $C/cold-?.dom | wc -l)
[ "$n" = 67 ] || { echo "!!! expected 67 candidates in $C, found $n"; exit 1; }
echo "$STAMP" > $R/stamp.txt

if [ "$ARM" = bridge ] && [ -z "$RESUME" ]; then
    # The control must exist at THIS objective, and replay: today's code with the
    # control's settings must reproduce one of its stage-0 rows exactly.
    [ -f $CR/stages.tsv ] || { echo "!!! run ARM=control first ($CR/stages.tsv missing)"; exit 1; }
    [ "$(cut -d' ' -f1 $CR/stamp.txt)" = "${STAMP%% *}" ] || { echo "!!! the control's objective $(cat $CR/stamp.txt) is not ${STAMP%% *}"; exit 1; }
    pre=$HOME/halving-maple-cover-$GUARD-pre
    rm -rf "$pre"
    python -u experiments/successive_halving.py --programme $P --seeds $C/edge-24.dom \
        --start 4000 --final 4000 --slots 1 --evolve-args="--guard-connection=$GUARD" \
        --work "$pre" > /dev/null 2>&1
    got=$(awk -F'\t' '$1==0 && $3=="edge-24" {print $5}' "$pre/stages.tsv")
    want=$(awk -F'\t' '$1==0 && $3=="edge-24" {print $5}' $CR/stages.tsv)
    say "preflight edge-24: replayed $got fails, control $want"
    [ -n "$got" ] && [ "$got" = "$want" ] || { echo "!!! the control does not replay: the pairs would not be clean"; exit 1; }
fi
[ -z "$RESUME" ] && : > $R/race.log

say "race, $n candidates, $ARGS${RESUME:+ (resuming)}"
python -u experiments/successive_halving.py --programme $P \
    --seeds $C/edge-*.dom $C/cold-a.dom $C/cold-b.dom $C/cold-c.dom \
    --start 4000 --final 128000 --eta 2 --slots "$SLOTS" --rank total \
    --evolve-args="$ARGS" \
    --work "$W" --output "$R/winner.dom" ${RESUME:+--resume} >> $R/race.log 2>&1
say "race finished (rc=$?)"
cp -f $W/stages.tsv $R/stages.tsv
python experiments/diag_halving_connect.py $W $C --programme $P > $R/connect.txt 2>&1
python experiments/diag_halving_stairs.py $W > $R/stairs.txt 2>&1
python experiments/diag_halving_carry.py $R/winner.dom --programme $P \
    --seeds-dir $C --cold "${STAMP%% *}" > $R/carry.txt 2>&1
python experiments/diag_double_loaded.py $R/winner.dom > $R/double-loaded-winner.txt 2>&1
if [ "$ARM" = bridge ]; then
    python experiments/pair_halving_stages.py $CR/stages.tsv $R/stages.tsv --labels control bridge \
        --family level --family crinkliness --works $CW $W --programme $P > $R/pairs.txt 2>&1
fi
last=$(ls -d $W/s[0-9]* | sort -V | tail -1)
for f in $last/*/out.dom; do cp -f "$f" "$R/final-$(basename "$(dirname "$f")").dom"; done
grep -l Traceback $R/*.txt $R/*.log 2>/dev/null && echo "!!! a step raised: read it before the results"
publish "maple-court partial-cover race ($ARM, guard=$GUARD) on the edge-spine field at $STAMP: results (homemaker-py-vcop)" $R
say "maple partial-cover race ($ARM, guard=$GUARD) complete"
