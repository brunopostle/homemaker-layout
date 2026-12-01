#!/bin/bash
# homemaker-py-c0jw: does a move that JOINS circulation pieces connect maple-court's
# edge-spine field? §39.266: the guards keep what a design has, but 49 of 67 seeds
# start in pieces and nothing joins them. §39.267's census priced bridge_circulation
# with outside cells at cost 6 (39 of 147 bridges join a piece and are no worse in
# total, against 8 at the original price). This re-races the SAME 67 candidates
# (seed files, rng seed per name, every other setting) with
# --bridge-circulation --bridge-outside-cost 6, under one guard:
#
#   GUARD=pieces     paired at stage 0 with §39.266 (the pieces race)
#   GUARD=connected  paired at stage 0 with §39.261 (the default guard)
#
# The owner deferred choosing the default guard until this has run under both
# (§39.266). A preflight replays one control row with today's code and the
# default search, to show the pairs are clean. Expectations in DESIGN.md §39.268.
#
#   GUARD=pieces setsid nohup experiments/run_halving_maple_bridge.sh > ~/homemaker-halving-maple-bridge-pieces.log 2>&1 < /dev/null &
#   RESUME=1 GUARD=pieces setsid nohup experiments/run_halving_maple_bridge.sh >> ~/homemaker-halving-maple-bridge-pieces.log 2>&1 < /dev/null &
cd "$(dirname "$0")/.." || exit 1
SLOTS=${SLOTS:-8}
CONTROL_STAMP="6191a338+orth 6191a338 82241975c2"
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
case "$GUARD" in
    pieces)    A=experiments/results/halving-maple-guard-pieces; AW=$HOME/halving-maple-guard-pieces ;;
    connected) A=experiments/results/halving-maple-edge-rooms;   AW=$HOME/halving-maple-edge-rooms ;;
    *) echo "!!! GUARD must be pieces or connected"; exit 1 ;;
esac
ARGS="--bridge-circulation --bridge-outside-cost 6 --guard-connection=$GUARD"
say "start: objective, search, config = $STAMP (before $ARGS); HEAD $(git rev-parse --short HEAD)"
short() { sed 's/\([0-9a-f]\{7\}\)[0-9a-f]*/\1/g' <<<"$1"; }   # git's abbreviation length varies
[ "$(short "${STAMP%% *}")" = "$(short "${CONTROL_STAMP%% *}")" ] || { echo "!!! objective ${STAMP%% *} is not the control's (${CONTROL_STAMP%% *})"; exit 1; }

P=maple-court
C=experiments/results/halving-maple-edge-rooms      # the control race: its field and its stages
R=experiments/results/halving-maple-bridge-$GUARD
W=$HOME/halving-maple-bridge-$GUARD
mkdir -p $R
n=$(ls $C/edge-*.dom $C/cold-?.dom | wc -l)
[ "$n" = 67 ] || { echo "!!! expected 67 candidates in $C, found $n"; exit 1; }

if [ -z "$RESUME" ]; then
    : > $R/race.log
    # Preflight: today's code, DEFAULT guard, must replay a control row exactly.
    pre=$HOME/halving-maple-bridge-$GUARD-pre
    rm -rf "$pre"
    python -u experiments/successive_halving.py --programme $P --seeds $C/edge-24.dom \
        --start 4000 --final 4000 --slots 1 --work "$pre" > /dev/null 2>&1
    got=$(awk -F'\t' '$1==0 && $3=="edge-24" {print $5}' "$pre/stages.tsv")
    want=$(awk -F'\t' '$1==0 && $3=="edge-24" {print $5}' $C/stages.tsv)
    say "preflight edge-24: replayed $got fails, control $want"
    [ -n "$got" ] && [ "$got" = "$want" ] || { echo "!!! the control does not replay: the pairs would not be clean"; exit 1; }
fi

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
python experiments/pair_halving_stages.py $A/stages.tsv $R/stages.tsv --labels $GUARD bridge \
    --family level --family crinkliness --works $AW $W --programme $P > $R/pairs.txt 2>&1
last=$(ls -d $W/s[0-9]* | sort -V | tail -1)
for f in $last/*/out.dom; do cp -f "$f" "$R/final-$(basename "$(dirname "$f")").dom"; done
grep -l Traceback $R/*.txt $R/*.log 2>/dev/null && echo "!!! a step raised: read it before the results"
publish "maple-court bridge race (guard=$GUARD) on the edge-spine field at $STAMP: results (homemaker-py-c0jw)" $R
say "maple bridge race (guard=$GUARD) complete"
