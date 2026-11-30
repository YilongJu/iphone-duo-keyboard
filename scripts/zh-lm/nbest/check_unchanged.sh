#!/usr/bin/env bash
# Runs check_unchanged.py in WSL on cores 0-23 at nice 10. Its runs inherit both settings.
# Usage: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/nbest/check_unchanged.sh
set -euo pipefail
cd "$(dirname "$0")/../../.."
taskset -c 0-23 nice -n 10 python3 scripts/zh-lm/nbest/check_unchanged.py
