#!/usr/bin/env bash
# Runs check_model.py [STAGES] in WSL with the converter environment, on cores 0-15 at nice 10.
# STAGES is any of a, b, c (default abc).
set -euo pipefail
cd "$(dirname "$0")"
export OMP_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1
taskset -c 0-15 nice -n 10 "$HOME/venvs/zh-lm-convert/bin/python" check_model.py "$@"
