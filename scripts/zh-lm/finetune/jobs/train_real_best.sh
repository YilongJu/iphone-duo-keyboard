#!/usr/bin/env bash
# One real train_zh.py run with --keep-best (full or LoRA) on build/zh-lm/finetune/data/train_lists.jsonl, with the val lists
# build/zh-lm/finetune/data/train_val_lists.jsonl. Safe to start again: a finished run is skipped
# and a stopped run resumes from its last checkpoint (every 500 steps).
# Usage: job.sh RUN MODEL METHOD LEARNING_RATE STEPS
# Start: powershell -NoProfile -File scripts/zh-lm/finetune/detach.ps1 -Name train-RUN -Where bash `
#            -Script scripts/zh-lm/finetune/jobs/train_real_best.sh -Arguments "RUN MODEL METHOD LR STEPS"
set -euo pipefail
[ $# -eq 5 ] || { echo "usage: train_real_best.sh RUN MODEL METHOD LEARNING_RATE STEPS"; exit 2; }
PY=D:/Github/iphone-duo-keyboard/build/worktrees/lm-domain/build/lm-domain/venv/Scripts/python.exe
W=D:/Github/iphone-duo-keyboard/build/worktrees/zh-lm
DATA=$W/build/zh-lm/finetune/data
"$PY" -I "$W/scripts/zh-lm/finetune/train_zh.py" --model "$2" --method "$3" --learning-rate "$4" --steps "$5" \
    --seed 1 --warmup-steps 300 --lists-per-step 32 --lm-windows-per-step 32 --lm-weight 1.0 \
    --micro-tokens 3072 --memory-gb 7 --eval-every 1000 --checkpoint-every 500 --log-every 50 --keep-best \
    --train-lists "$DATA/train_lists.jsonl" --val-lists "$DATA/train_val_lists.jsonl" \
    --out "$W/build/zh-lm/finetune/runs/$1"
