#!/usr/bin/env bash
# Test of train_zh.py --keep-best on the smoke slice: run A (20 steps, --keep-best, eval every 10) and
# run B (the same without --keep-best). The test then checks (check.py) that the snapshot does not
# change the training, and that OUT/best/hf has the weight names and values of a normal save.
set -euo pipefail
PY=D:/Github/iphone-duo-keyboard/build/worktrees/lm-domain/build/lm-domain/venv/Scripts/python.exe
W=D:/Github/iphone-duo-keyboard/build/worktrees/zh-lm
SMOKE=$W/build/zh-lm/finetune/smoke
OUT=$W/build/zh-lm/finetune/keep_best_test
common=(--model gpt2-zh-21k --method full --learning-rate 3e-5 --seed 1 --steps 20 --warmup-steps 5
        --lists-per-step 32 --lm-windows-per-step 32 --lm-weight 1.0 --micro-tokens 3072 --memory-gb 7
        --eval-every 10 --checkpoint-every 10 --log-every 5
        --train-lists "$SMOKE/smoke_train_lists.jsonl" --val-lists "$SMOKE/smoke_val_lists.jsonl" --smoke)
"$PY" -I "$W/scripts/zh-lm/finetune/train_zh.py" "${common[@]}" --keep-best --out "$OUT/run-a"
"$PY" -I "$W/scripts/zh-lm/finetune/train_zh.py" "${common[@]}" --out "$OUT/run-b"
"$PY" -I "$W/scripts/zh-lm/finetune/keep_best_test/check.py" "$OUT/run-a" "$OUT/run-b"
