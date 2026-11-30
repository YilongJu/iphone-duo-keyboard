#!/usr/bin/env bash
# Smoke test of export.py for the four GPT-2 smoke runs, in WSL, each inside the CPU lock with 8
# threads. An export with a check.json is skipped; an export that stopped before its check is
# deleted and made again, so the job is safe to start again.
# Start: powershell -NoProfile -File scripts/zh-lm/finetune/detach.ps1 -Name smoke-export -Where wsl -Script scripts/zh-lm/finetune/jobs/smoke_export.sh
set -euo pipefail
W=/mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm
PY=/root/venvs/zh-lm-convert/bin/python
for name in smoke-gpt2-zh-21k-lora smoke-gpt2-zh-21k-full smoke-wenzhong2-lora smoke-wenzhong2-full; do
    echo "== $(date -Is) $name"
    if [ -f "$W/build/zh-lm/models/$name/check.json" ]; then echo "done before"; continue; fi
    rm -rf "$W/build/zh-lm/models/$name"
    code=0
    python3 "$W/scripts/zh-lm/finetune/cpu_lock.py" run --label "export-$name" --threads 8 -- \
        "$PY" -I "$W/scripts/zh-lm/finetune/export.py" --run "$W/build/zh-lm/finetune/smoke/runs/$name" --name "$name" || code=$?
    echo "== $(date -Is) $name exit code $code"
done
echo "== $(date -Is) all smoke exports done"
