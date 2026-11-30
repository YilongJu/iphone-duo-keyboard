#!/usr/bin/env bash
# Runs the engine N-best over the training cases (WSL) inside the CPU lock, 8 duo_cli processes at most.
# Safe to start again: make_train_lists.py keeps the finished parts in build/zh-lm/finetune/data/nbest-shards/.
set -euo pipefail
cd "$(dirname "$0")/../../../../.."
python3 scripts/zh-lm/finetune/cpu_lock.py run --label zhft-train-lists --threads 8 -- \
  python3 -I scripts/zh-lm/finetune/data/make_train_lists.py
