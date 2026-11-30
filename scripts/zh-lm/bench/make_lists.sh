#!/usr/bin/env bash
# Runs make_lists.py in WSL on cores 0-15 at nice 10. duo_cli runs single-threaded.
# Usage: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/make_lists.sh
set -euo pipefail
cd "$(dirname "$0")/../../.."
taskset -c 0-15 nice -n 10 python3 scripts/zh-lm/bench/make_lists.py
