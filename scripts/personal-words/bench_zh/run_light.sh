#!/bin/bash
# Runs one bench_zh Python script in WSL at nice 19 with 1 thread (the precompute owns the rest).
#   bash run_light.sh SCRIPT.py ARGS...
set -euo pipefail
cd "$(dirname "$0")"
exec nice -n 19 env OMP_NUM_THREADS=1 python3 -u "$@"
