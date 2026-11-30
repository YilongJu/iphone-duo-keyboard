#!/usr/bin/env bash
# Runs check_ids_model.py in WSL with the converter environment, on cores 0-15 at nice 10.
# Usage: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/model_checks/check_ids_model.sh NAME --variants 151643,none --empty-start 151643
set -euo pipefail
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1
taskset -c 0-15 nice -n 10 "$HOME/venvs/zh-lm-convert/bin/python" check_ids_model.py "$@"
