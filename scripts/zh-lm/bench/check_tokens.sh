#!/usr/bin/env bash
# Runs check_tokens.py NAME [COUNT] in WSL with the converter environment, on cores 0-15 at nice 10.
# Usage: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/check_tokens.sh NAME [COUNT]
set -euo pipefail
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1
taskset -c 0-15 nice -n 10 "$HOME/venvs/zh-lm-convert/bin/python" check_tokens.py "$@"
