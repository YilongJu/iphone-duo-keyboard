#!/usr/bin/env bash
# Smoke test of train_zh.py: 100 steps for each model kind and method, on the 500-case dev slice of
# build/zh-lm/finetune/smoke/ (never used for a real run). A finished run is skipped, and a stopped
# run resumes from its checkpoint, so the job is safe to start again. Then the vimeml export.
# Start: powershell -NoProfile -File scripts/zh-lm/finetune/detach.ps1 -Name smoke-train -Where bash -Script scripts/zh-lm/finetune/jobs/smoke_train.sh
set -euo pipefail
PY=D:/Github/iphone-duo-keyboard/build/worktrees/lm-domain/build/lm-domain/venv/Scripts/python.exe
W=D:/Github/iphone-duo-keyboard/build/worktrees/zh-lm
SMOKE=$W/build/zh-lm/finetune/smoke
common=(--seed 1 --steps 100 --warmup-steps 10 --lists-per-step 32 --lm-windows-per-step 32 --lm-weight 1.0
        --micro-tokens 3072 --memory-gb 7 --eval-every 50 --checkpoint-every 50 --log-every 10
        --train-lists "$SMOKE/smoke_train_lists.jsonl" --val-lists "$SMOKE/smoke_val_lists.jsonl" --smoke)
run() {  # run NAME MODEL METHOD LEARNING_RATE
    echo "== $(date -Is) $1"
    "$PY" -I "$W/scripts/zh-lm/finetune/train_zh.py" --model "$2" --method "$3" --learning-rate "$4" "${common[@]}" --out "$SMOKE/runs/$1"
}
run smoke-gpt2-zh-21k-lora gpt2-zh-21k lora 2e-4
run smoke-gpt2-zh-21k-full gpt2-zh-21k full 3e-5
run smoke-wenzhong2-lora wenzhong2-gpt2-110m lora 2e-4
run smoke-wenzhong2-full wenzhong2-gpt2-110m full 3e-5
run smoke-vimeml-full vimeml-tiny-zh-v1 full 3e-5
if [ ! -f "$W/build/zh-lm/models/smoke-vimeml-full/check.json" ]; then
    rm -rf "$W/build/zh-lm/models/smoke-vimeml-full"
    "$PY" "$W/scripts/zh-lm/finetune/cpu_lock.py" run --label export-smoke-vimeml-full --threads 8 -- \
        "$PY" -I "$W/scripts/zh-lm/finetune/export.py" --run "$SMOKE/runs/smoke-vimeml-full" --name smoke-vimeml-full
fi
echo "== $(date -Is) all smoke runs done"
