#!/usr/bin/env bash
# Replays three pilot settings without the cover cut: lm_score (2 threads, nice 19) scores the
# readings the precompute lacks.
set -euo pipefail
cd /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_en
source <(tr -d '\r' < env.sh)
HERE=/mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/cover-analysis
nice -n 19 python3 ../cover-analysis/cover.py --settings settings/pilot.jsonl \
    --only "count g1 k1" --only "count g0.5 k3" --only "count g2 k3" --only "mdi g1 mu10" \
    --live --lm "$LM_SCORE" --model "$LM_MODEL" --threads 2 --out "$HERE/live.json" hn/dev blogs/dev
