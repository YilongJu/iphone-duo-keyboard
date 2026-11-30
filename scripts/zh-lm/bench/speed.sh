#!/usr/bin/env bash
# Runs speed.py NAME in WSL with the converter environment. zh_score runs with 2 threads on cores
# 0-15 at nice 10. Run it while no other heavy job of ours runs.
# Usage: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/speed.sh NAME
set -euo pipefail
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1
taskset -c 0-15 nice -n 10 "$HOME/venvs/zh-lm-convert/bin/python" speed.py "$@"
