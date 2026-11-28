#!/bin/bash
# homemaker-py-3xvb: does the unrestricted connection guard keep maple-court's
# edge-spine field connected? §39.261's race started 17 of 67 runs fully connected
# after stage 0 and finished with none: under today's default guard
# (`connected`, the owner's ruling §39.179) a partly disconnected design breeds
# unguarded, and it outscores the connected ones on raw fails. This re-races the
# SAME 67 candidates (seed files, rng seed per name, every other setting) with
# --guard-connection=any, which declines any child that disconnects a storey its
# parent had connected (§39.173/§39.178 raced it). A measurement, not a default
# change: the default stays `connected`.
#
# Stage 0 pairs candidate by candidate against §39.261 (pair_halving_stages.py);
# later stages are unpaired, as their fields differ. A preflight first replays one
# control row with today's code and the default guard, to show the pairs are clean.
# Expectations in DESIGN.md §39.262.
#
#   setsid nohup experiments/run_halving_maple_guard_any.sh > ~/homemaker-halving-maple-guard-any.log 2>&1 < /dev/null &
#   RESUME=1 setsid nohup experiments/run_halving_maple_guard_any.sh >> ~/homemaker-halving-maple-guard-any.log 2>&1 < /dev/null &
cd "$(dirname "$0")/.." || exit 1
SLOTS=${SLOTS:-8}
CONTROL_STAMP="6191a338+orth 6191a338 82241975c2"
export HOMEMAKER_PIVOT3=1 HOMEMAKER_ORTHOGONAL_DIVISION=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
unset HOMEMAKER_MOVE_LOG HOMEMAKER_SEED_SOLVER HOMEMAKER_CORE_UNDIVIDE_REPAIRED \
      HOMEMAKER_TUNE_HEIGHTS HOMEMAKER_NATIVE HOMEMAKER_LIGHT_WELL HOMEMAKER_LABEL_WRITEBACK \
      HOMEMAKER_AIM_UNDIVIDE HOMEMAKER_RETYPE_KIND HOMEMAKER_PIVOT HOMEMAKER_GUARD_CONNECTION \
      HOMEMAKER_SPLIT_STAIR HOMEMAKER_REMOVE_TOKEN HOMEMAKER_MERGE_CIRCULATION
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
say "start: objective, search, config = $STAMP (before --guard-connection=any); HEAD $(git rev-parse --short HEAD)"
short() { sed 's/\([0-9a-f]\{7\}\)[0-9a-f]*/\1/g' <<<"$1"; }   # git's abbreviation length varies
[ "$(short "$STAMP")" = "$(short "$CONTROL_STAMP")" ] || { echo "!!! stamp $STAMP is not the control's ($CONTROL_STAMP)"; exit 1; }

P=maple-court
C=experiments/results/halving-maple-edge-rooms      # the control race: its field and its stages
R=experiments/results/halving-maple-guard-any
W=$HOME/halving-maple-guard-any
mkdir -p $R
n=$(ls $C/edge-*.dom $C/cold-?.dom | wc -l)
[ "$n" = 67 ] || { echo "!!! expected 67 candidates in $C, found $n"; exit 1; }

if [ -z "$RESUME" ]; then
    : > $R/race.log
    # Preflight: today's code, DEFAULT guard, must replay a control row exactly.
    pre=$HOME/halving-maple-guard-any-pre
    rm -rf "$pre"
    python -u experiments/successive_halving.py --programme $P --seeds $C/edge-24.dom \
        --start 4000 --final 4000 --slots 1 --work "$pre" > /dev/null 2>&1
    got=$(awk -F'\t' '$1==0 && $3=="edge-24" {print $5}' "$pre/stages.tsv")
    want=$(awk -F'\t' '$1==0 && $3=="edge-24" {print $5}' $C/stages.tsv)
    say "preflight edge-24: replayed $got fails, control $want"
    [ -n "$got" ] && [ "$got" = "$want" ] || { echo "!!! the control does not replay: the pairs would not be clean"; exit 1; }
fi

say "race, $n candidates, --guard-connection=any${RESUME:+ (resuming)}"
python -u experiments/successive_halving.py --programme $P \
    --seeds $C/edge-*.dom $C/cold-a.dom $C/cold-b.dom $C/cold-c.dom \
    --start 4000 --final 128000 --eta 2 --slots "$SLOTS" --rank total \
    --evolve-args=--guard-connection=any \
    --work "$W" --output "$R/winner.dom" ${RESUME:+--resume} >> $R/race.log 2>&1
say "race finished (rc=$?)"
cp -f $W/stages.tsv $R/stages.tsv
python experiments/diag_halving_connect.py $W $C --programme $P > $R/connect.txt 2>&1
python experiments/diag_halving_stairs.py $W > $R/stairs.txt 2>&1
python experiments/diag_halving_carry.py $R/winner.dom --programme $P \
    --seeds-dir $C --cold "${STAMP%% *}" > $R/carry.txt 2>&1
python experiments/diag_double_loaded.py $R/winner.dom > $R/double-loaded-winner.txt 2>&1
python experiments/pair_halving_stages.py $C/stages.tsv $R/stages.tsv --labels connected any \
    --family level --family crinkliness --works $HOME/halving-maple-edge-rooms $W --programme $P > $R/pairs.txt 2>&1
last=$(ls -d $W/s[0-9]* | sort -V | tail -1)
for f in $last/*/out.dom; do cp -f "$f" "$R/final-$(basename "$(dirname "$f")").dom"; done
grep -l Traceback $R/*.txt $R/*.log 2>/dev/null && echo "!!! a step raised: read it before the results"
publish "maple-court guard=any race on the edge-spine field at $STAMP: results (homemaker-py-3xvb)" $R
say "maple guard=any race complete"
