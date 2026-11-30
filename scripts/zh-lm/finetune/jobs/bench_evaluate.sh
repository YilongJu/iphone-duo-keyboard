#!/usr/bin/env bash
# Runs scripts/zh-lm/bench/evaluate.sh NAME, then paired_bootstrap.py NAME BASE, in WSL inside the CPU
# lock with 8 threads. Both scripts write their results again from the start on a new run.
# Usage: job.sh NAME BASE
# Start: powershell -NoProfile -File scripts/zh-lm/finetune/detach.ps1 -Name bench-evaluate-NAME -Where wsl `
#            -Script scripts/zh-lm/finetune/jobs/bench_evaluate.sh -Arguments "NAME BASE"
set -euo pipefail
[ $# -eq 2 ] || { echo "usage: bench_evaluate.sh NAME BASE"; exit 2; }
W=/mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm
python3 "$W/scripts/zh-lm/finetune/cpu_lock.py" run --label "bench-evaluate-$1" --threads 8 -- \
    bash -c "bash '$W/scripts/zh-lm/bench/evaluate.sh' '$1' && /root/venvs/zh-lm-convert/bin/python -I '$W/scripts/zh-lm/finetune/paired_bootstrap.py' '$1' '$2'"
