#!/usr/bin/env bash
# Runs score.py NAME SET... in WSL with the converter environment (it holds transformers for the
# ids-mode adapters). zh_score itself runs on cores 0-15 at nice 10 with 12 threads.
# Usage: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/score.sh NAME SET...
set -euo pipefail
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1
taskset -c 0-15 nice -n 10 "$HOME/venvs/zh-lm-convert/bin/python" score.py "$@"
