#!/usr/bin/env bash
# Starts the stage A precompute as two detached jobs at nice 19, each with lm_score on 2 threads:
#   job hn:    hn/dev, then hn/test
#   job blogs: blogs/dev, then blogs/test
# Each job writes build/personal-words/bench_en/logs/<job>.log and a state.json per split. A
# finished person is skipped on a rerun, so running this script again resumes. This script stays
# alive while a job runs, so the WSL machine stays up when it is started from Windows with:
#   Start-Process -WindowStyle Hidden wsl.exe -ArgumentList '-d','Ubuntu','--','bash','/mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_en/run_precompute.sh'
set -euo pipefail
source <(tr -d '\r' < /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_en/env.sh)
mkdir -p "$OUT/logs"
cd "$HERE"
pids=()
for job in hn blogs; do
    if pgrep -f "precompute.py .* $job/dev $job/test" > /dev/null; then
        echo "job $job runs already" >> "$OUT/logs/$job.log"
        continue
    fi
    setsid nohup nice -n 19 python3 -u precompute.py --lm "$LM_SCORE" --model "$LM_MODEL" --threads 2 \
        "$job/dev" "$job/test" >> "$OUT/logs/$job.log" 2>&1 < /dev/null &
    pids+=($!)
    echo "$(date -Is) started job $job, pid $!" >> "$OUT/logs/launcher.log"
done
while pgrep -f "precompute.py --lm" > /dev/null; do sleep 60; done
echo "$(date -Is) every job ended" >> "$OUT/logs/launcher.log"
