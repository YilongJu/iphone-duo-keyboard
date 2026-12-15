#!/usr/bin/env bash
# Stage B (real engine) check of the English blended formula against build 93's count formula and
# no word counts, on 8 dev persons. The simulation is unsure for the blended formula's strip
# numbers (topk-figures page), so the real engine settles them.
#     bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/run_stage_b_mdi_en.sh
# Writes build/personal-words/bench_en/results/stage-b-mdi/<setting>--<person>.json; the log and
# a final "DONE" go to build/personal-words/logs/stage-b-mdi-en.log. 8 jobs at a time (daytime cap).
set -uo pipefail
ROOT=/mnt/d/Github/iphone-duo-keyboard
LOG=$ROOT/build/personal-words/logs/stage-b-mdi-en.log
: > "$LOG"
cd $ROOT/scripts/personal-words/bench_en
source <(tr -d '\r' < env.sh)
# env.sh sets OUT to the bench folder, so set the result folder after it.
OUT=$ROOT/build/personal-words/bench_en/results/stage-b-mdi
mkdir -p "$OUT"
export LM_SCORE LM_MODEL OUT LD_LIBRARY_PATH
PERSONS="hn/dev/170d067ce1a1f10e hn/dev/1ffaf4c5c0b8b17e hn/dev/26814ccef669304e hn/dev/38348711a773219d
blogs/dev/33e932e9a44f2693 blogs/dev/44688d0820ecea54 blogs/dev/5de460e862906334 blogs/dev/651cd11eff7ee32b"
SETTINGS=("baseline" "count g0.75 k3 t1 minuses2 capacity2000" "mdi g0.5 mu100 capacity2000")
for person in $PERSONS; do
    for setting in "${SETTINGS[@]}"; do
        printf '%s\t%s\n' "$person" "$setting"
    done
done | xargs -P 8 -d '\n' -I{} bash -c '
    person=$(cut -f1 <<< "{}"); setting=$(cut -f2 <<< "{}")
    name="${setting// /_}--${person##*/}"
    nice -n 19 python3 -u validate.py --settings settings/stage-b-mdi.jsonl --setting "$setting" \
        --person "$person" --live-threads 1 --lm "$LM_SCORE" --model "$LM_MODEL" \
        --out "$OUT/$name.json" > "$OUT/$name.log" 2>&1 && echo "ok $name" || echo "FAILED $name"
' >> "$LOG"
echo DONE >> "$LOG"
