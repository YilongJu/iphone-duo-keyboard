#!/usr/bin/env bash
# Stage B check of the chosen settings with the real engine, on 4 Chinese and 4 English dev persons.
#     bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/run_stage_b_winners.sh [zh-only]
# Chinese: stage_b.py with --compare, baseline and the chosen setting of
# settings/dev-edge-expanded.json (sweep.expand of settings/dev-edge.json; stage_b.py reads no grids).
# zh-only skips the English part.
# English: validate.py, the chosen setting of settings/dev-capacity.jsonl, which reports how many
# words differ between stage A and stage B.
# Logs and a final "DONE" go to build/personal-words/logs/stage-b-winners.log.
set -uo pipefail
ROOT=/mnt/d/Github/iphone-duo-keyboard
LOG=$ROOT/build/personal-words/logs/stage-b-winners.log
ZH_SETTING="mdi-minuses1-c2000-mu=3000.0-cap=4.0"
EN_SETTING="count g0.75 k3 t1 minuses2 capacity2000"
: > "$LOG"

cd $ROOT/scripts/personal-words/bench_zh
for person in zhihu/00a010ab19e1f357 zhihu/03e1f2c7815679ca v2ex/157a70afb90350b3 v2ex/1d6958c81ac2badd; do
    corpus=${person%/*}; id=${person#*/}
    nice -n 19 python3 -u stage_b.py settings/dev-edge-expanded.json --corpus "$corpus" --split dev --person "$id" \
        --settings-names "baseline,$ZH_SETTING" --threads 2 --compare --out "stage_b_winner_${corpus}_${id:0:8}" \
        >> "$LOG.zh-$id" 2>&1 &
done

if [ "${1:-}" != zh-only ]; then
cd $ROOT/scripts/personal-words/bench_en
source <(tr -d '\r' < env.sh)
for person in hn/dev/170d067ce1a1f10e hn/dev/1ffaf4c5c0b8b17e blogs/dev/44688d0820ecea54 blogs/dev/5de460e862906334; do
    id=${person##*/}
    nice -n 19 python3 -u validate.py --settings settings/dev-capacity.jsonl --setting "$EN_SETTING" \
        --person "$person" --live-threads 1 --lm "$LM_SCORE" --model "$LM_MODEL" \
        --out "$OUT/results/agree-winner-$id.json" >> "$LOG.en-$id" 2>&1 &
done
fi
wait
cat "$LOG".* >> "$LOG"
echo DONE >> "$LOG"
