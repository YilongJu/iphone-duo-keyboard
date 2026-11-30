#!/usr/bin/env bash
# Runs one Python script of scripts/zh-lm/bench/aquila-135m/ in WSL with the converter
# environment, the Hugging Face cache on C: and cores 0-15 at nice 10.
# Usage: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/aquila-135m/run.sh SCRIPT.py [ARGS...]
set -euo pipefail
cd "$(dirname "$0")/../../../.."
export HF_HOME=/mnt/c/Users/juyil/hf-cache
export HF_HUB_DISABLE_TELEMETRY=1
export OMP_NUM_THREADS=12
script="$1"
shift
PYTHONPATH=scripts/zh-lm/bench taskset -c 0-15 nice -n 10 "$HOME/venvs/zh-lm-convert/bin/python" "scripts/zh-lm/bench/aquila-135m/$script" "$@"
