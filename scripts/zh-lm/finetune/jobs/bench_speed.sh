#!/usr/bin/env bash
# Runs scripts/zh-lm/bench/speed.sh NAME (zh_score with 2 threads) in WSL inside the CPU lock, so no
# other CPU-heavy job of ours runs at the same time.
# Usage: job.sh NAME
# Start: powershell -NoProfile -File scripts/zh-lm/finetune/detach.ps1 -Name bench-speed-NAME -Where wsl `
#            -Script scripts/zh-lm/finetune/jobs/bench_speed.sh -Arguments "NAME"
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: bench_speed.sh NAME"; exit 2; }
W=/mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm
python3 "$W/scripts/zh-lm/finetune/cpu_lock.py" run --label "bench-speed-$1" --threads 2 -- \
    bash "$W/scripts/zh-lm/bench/speed.sh" "$1"
