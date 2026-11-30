#!/usr/bin/env bash
# Runs check_zh_score.py in WSL with the shipped English model and 8 threads, on cores 0-23 at
# nice 10. The scorer inherits both settings.
# Usage: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/zh_score_check/run.sh
set -euo pipefail
cd "$(dirname "$0")/../../.."
model="$(cd ../typo-set/Shared && pwd)/smollm2-lora-domain-s100-seed1.Q4_K_M.gguf"
taskset -c 0-23 nice -n 10 python3 scripts/zh-lm/zh_score_check/check_zh_score.py "$model" 8
