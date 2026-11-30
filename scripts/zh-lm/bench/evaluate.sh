#!/usr/bin/env bash
# Runs evaluate.py NAME in WSL with the converter environment (for numpy), on cores 0-15 at nice 10.
# Usage: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/evaluate.sh NAME
set -euo pipefail
cd "$(dirname "$0")"
export OMP_NUM_THREADS=8 OPENBLAS_NUM_THREADS=8
taskset -c 0-15 nice -n 10 "$HOME/venvs/zh-lm-convert/bin/python" evaluate.py "$@"
