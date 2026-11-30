#!/usr/bin/env bash
# Scores one GGUF model on the four bench sets with scripts/zh-lm/bench/score.sh, in WSL, inside the
# CPU lock with 8 threads (zh_score --threads 8). score.py keeps its cache, so a new start goes on
# where the last one stopped.
# Usage: job.sh NAME
# Start: powershell -NoProfile -File scripts/zh-lm/finetune/detach.ps1 -Name bench-score-NAME -Where wsl `
#            -Script scripts/zh-lm/finetune/jobs/bench_score.sh -Arguments "NAME"
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: bench_score.sh NAME"; exit 2; }
W=/mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm
python3 "$W/scripts/zh-lm/finetune/cpu_lock.py" run --label "bench-score-$1" --threads 8 -- \
    bash "$W/scripts/zh-lm/bench/score.sh" --threads 8 "$1" zh-context.dev tatoeba.dev zh-context.test tatoeba.test
