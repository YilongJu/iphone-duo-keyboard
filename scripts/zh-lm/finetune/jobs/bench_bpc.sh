#!/usr/bin/env bash
# Runs scripts/zh-lm/bench/bpc.py NAME fp32 cuda (as phase 2 did for the base models) with the Windows
# training venv. bpc.py takes the GPU lock itself and waits for it, and keeps under 8 GB of GPU
# memory. This script registers the Windows PID of bpc.py with the governor and removes the
# registration at the end. It runs again from the start; a finished result is skipped.
# Usage: job.sh NAME     (run with -Where bash, in Git Bash)
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: bench_bpc.sh NAME"; exit 2; }
W=/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm
PY=/d/Github/iphone-duo-keyboard/build/worktrees/lm-domain/build/lm-domain/venv/Scripts/python.exe
if [ -f "$W/build/zh-lm/bench/results/$1.bpc.json" ]; then echo "done before"; exit 0; fi
export OMP_NUM_THREADS=8
"$PY" -I "$W/scripts/zh-lm/bench/bpc.py" "$1" fp32 cuda &
child=$!
winpid=$(cat /proc/$child/winpid)
"$PY" "$W/scripts/zh-lm/finetune/governor.py" register --label "bench-bpc-$1" --windows-pid "$winpid"
echo "registered bench-bpc-$1 with the governor: Windows PID $winpid"
set +e
wait $child
code=$?
set -e
"$PY" "$W/scripts/zh-lm/finetune/governor.py" unregister --label "bench-bpc-$1"
exit $code
