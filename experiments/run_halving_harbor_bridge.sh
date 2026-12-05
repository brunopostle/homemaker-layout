#!/bin/bash
# §39.277's defaults on a second programme: harbor-house, catalogue field built
# at today's seeder (experiments/results/halving-harbor-bridge-field, plus three
# cold copies of init.dom). Both arms race the same candidates (seed files, rng
# seed per name), so they pair at stage 0:
#
#   ARM=old  --guard-connection=connected --no-bridge-circulation   (the defaults before §39.277; run first)
#   ARM=new  --guard-connection=pieces --bridge-circulation --bridge-cut --bridge-outside-cost 6
#            (§39.277's defaults, spelt out so the arm survives a later default change)
#
# Expectations in DESIGN.md §39.278.
#
#   setsid nohup bash -c 'ARM=old experiments/run_halving_harbor_bridge.sh > ~/homemaker-halving-harbor-bridge-old.log 2>&1; ARM=new experiments/run_halving_harbor_bridge.sh > ~/homemaker-halving-harbor-bridge-new.log 2>&1' > /dev/null 2>&1 < /dev/null &
#   RESUME=1 ARM=... (appending to the same log) to resume
cd "$(dirname "$0")/.." || exit 1
SLOTS=${SLOTS:-8}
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
OLD="--guard-connection=connected --no-bridge-circulation"
case "$ARM" in
    old) ARGS="$OLD" ;;
    new) ARGS="--guard-connection=pieces --bridge-circulation --bridge-cut --bridge-outside-cost 6" ;;
    *) echo "!!! ARM must be old or new"; exit 1 ;;
esac
say "start: objective, search, config = $STAMP (before $ARGS); HEAD $(git rev-parse --short HEAD)"

P=harbor-house
C=experiments/results/halving-harbor-bridge-field
R=experiments/results/halving-harbor-bridge-$ARM
W=$HOME/halving-harbor-bridge-$ARM
CR=experiments/results/halving-harbor-bridge-old
CW=$HOME/halving-harbor-bridge-old
mkdir -p $R
n=$(ls $C/seed-*.dom $C/cold-?.dom | wc -l)
[ "$n" = "$(cat $C/count.txt)" ] || { echo "!!! expected $(cat $C/count.txt) candidates in $C, found $n"; exit 1; }
echo "$STAMP" > $R/stamp.txt

if [ "$ARM" = new ] && [ -z "$RESUME" ]; then
    # The old arm must exist at THIS objective, and replay: today's code with its
    # settings must reproduce one of its stage-0 rows exactly.
    [ -f $CR/stages.tsv ] || { echo "!!! run ARM=old first ($CR/stages.tsv missing)"; exit 1; }
    [ "$(cut -d' ' -f1 $CR/stamp.txt)" = "${STAMP%% *}" ] || { echo "!!! the old arm's objective $(cat $CR/stamp.txt) is not ${STAMP%% *}"; exit 1; }
    pre=$HOME/halving-harbor-bridge-pre
    rm -rf "$pre"
    python -u experiments/successive_halving.py --programme $P --seeds $C/seed-1.dom \
        --start 4000 --final 4000 --slots 1 --evolve-args="$OLD" \
        --work "$pre" > /dev/null 2>&1
    got=$(awk -F'\t' '$1==0 && $3=="seed-1" {print $5}' "$pre/stages.tsv")
    want=$(awk -F'\t' '$1==0 && $3=="seed-1" {print $5}' $CR/stages.tsv)
    say "preflight seed-1: replayed $got fails, old arm $want"
    [ -n "$got" ] && [ "$got" = "$want" ] || { echo "!!! the old arm does not replay: the pairs would not be clean"; exit 1; }
fi
[ -z "$RESUME" ] && : > $R/race.log

say "race, $n candidates, $ARGS${RESUME:+ (resuming)}"
python -u experiments/successive_halving.py --programme $P \
    --seeds $C/seed-*.dom $C/cold-a.dom $C/cold-b.dom $C/cold-c.dom \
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
if [ "$ARM" = new ]; then
    python experiments/pair_halving_stages.py $CR/stages.tsv $R/stages.tsv --labels old new \
        --family level --family crinkliness --works $CW $W --programme $P > $R/pairs.txt 2>&1
fi
last=$(ls -d $W/s[0-9]* | sort -V | tail -1)
for f in $last/*/out.dom; do cp -f "$f" "$R/final-$(basename "$(dirname "$f")").dom"; done
grep -l Traceback $R/*.txt $R/*.log 2>/dev/null && echo "!!! a step raised: read it before the results"
publish "harbor-house bridge race ($ARM) on its catalogue field at $STAMP: results (§39.278)" $R
say "harbor-house bridge race ($ARM) complete"
