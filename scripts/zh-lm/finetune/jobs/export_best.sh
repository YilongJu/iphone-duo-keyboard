#!/usr/bin/env bash
# Exports the kept best model (RUN/best, train_zh.py --keep-best) of one finished GPT-2 run with export.py --best, in WSL, inside the CPU lock with 8 threads.
# An export with check.json is skipped; an export that stopped before its check is made again.
# Usage: job.sh RUN NAME     (RUN is the folder name under build/zh-lm/finetune/runs)
# Start: powershell -NoProfile -File scripts/zh-lm/finetune/detach.ps1 -Name export-NAME -Where wsl `
#            -Script scripts/zh-lm/finetune/jobs/export_best.sh -Arguments "RUN NAME"
set -euo pipefail
[ $# -eq 2 ] || { echo "usage: export_best.sh RUN NAME"; exit 2; }
W=/mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm
if [ -f "$W/build/zh-lm/models/$2/check.json" ]; then echo "done before"; exit 0; fi
rm -rf "$W/build/zh-lm/models/$2"
python3 "$W/scripts/zh-lm/finetune/cpu_lock.py" run --label "export-$2" --threads 8 -- \
    /root/venvs/zh-lm-convert/bin/python -I "$W/scripts/zh-lm/finetune/export.py" \
    --run "$W/build/zh-lm/finetune/runs/$1" --name "$2" --best
