#!/usr/bin/env bash
# Builds the training cases (Git Bash, Windows Python through uv) inside the CPU lock, on 1 thread.
# Safe to start again: it skips the work when the summary of a finished run exists.
set -euo pipefail
cd "$(dirname "$0")/../../../../.."
if [ -s build/zh-lm/finetune/data/train_cases.summary.json ]; then
  echo "build/zh-lm/finetune/data/train_cases.summary.json exists; the cases are built"
  exit 0
fi
python="D:/Github/iphone-duo-keyboard/build/worktrees/lm-domain/build/lm-domain/venv/Scripts/python.exe"
"$python" "D:/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/finetune/cpu_lock.py" run \
  --label zhft-build-cases --threads 1 -- \
  "C:/Users/juyil/.local/bin/uv.exe" run --no-project --with pypinyin --with opencc-python-reimplemented --with pyahocorasick \
  python -I -X utf8 scripts/zh-lm/finetune/data/build_train_cases.py
