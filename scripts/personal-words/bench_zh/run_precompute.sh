#!/usr/bin/env bash
# Starts the stage A precompute detached, in WSL, and then waits for it:
#     bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_zh/run_precompute.sh [splits]
# From Windows, start it in a hidden window so it outlives the calling shell:
#     Start-Process -WindowStyle Hidden wsl.exe -ArgumentList '-d','Ubuntu','--','bash',
#         '/mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_zh/run_precompute.sh','dev,test'
# The script stays attached until the job ends, so the WSL machine has a session for the whole run
# (WSL can stop an idle machine). When the job already runs, the script only waits.
# A rerun after a stop resumes (precompute.py).
set -euo pipefail
HERE=/mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_zh
OUT=/mnt/d/Github/iphone-duo-keyboard/build/personal-words/bench_zh/pre
SPLITS="${1:-dev,test}"
mkdir -p "$OUT"
if [ -f "$OUT/pid" ] && kill -0 "$(cat "$OUT/pid")" 2>/dev/null; then
    echo "precompute already runs as $(cat "$OUT/pid"); waiting"
else
    cd "$HERE"
    nohup setsid nice -n 19 python3 -u precompute.py --corpora zhihu,v2ex --splits "$SPLITS" --threads 3 \
        >> "$OUT/log.txt" 2>&1 < /dev/null &
    echo $! > "$OUT/pid"
    echo "started $(cat "$OUT/pid"), log $OUT/log.txt"
fi
while kill -0 "$(cat "$OUT/pid")" 2>/dev/null; do sleep 30; done
echo "precompute $(cat "$OUT/pid") ended"
