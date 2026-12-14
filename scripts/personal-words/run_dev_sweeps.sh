#!/usr/bin/env bash
# Runs the dev sweeps of both benchmarks in WSL, detached, at nice 19.
#     bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/run_dev_sweeps.sh EN_WORKERS
# English: repair_strip.py on every dev person, then sweep.py over settings/dev.jsonl.
# Chinese: sweep.py over settings/dev-sweep.json, at the same time.
# EN_SETTINGS and ZH_SETTINGS name other settings files (default dev and dev-sweep).
# Logs go to build/personal-words/logs/sweep-{en,zh}.log. Each writes "DONE <code>" at its end.
set -uo pipefail
EN_WORKERS="${1:?English sweep worker count}"
ROOT=/mnt/d/Github/iphone-duo-keyboard
LOGS=$ROOT/build/personal-words/logs
mkdir -p "$LOGS"

(
    cd $ROOT/scripts/personal-words/bench_en
    source <(tr -d '\r' < env.sh)
    nice -n 19 python3 -u repair_strip.py hn/dev blogs/dev \
        && nice -n 19 python3 -u sweep.py --settings settings/${EN_SETTINGS:-dev}.jsonl --name ${EN_SETTINGS:-dev} \
            --workers "$EN_WORKERS" hn/dev blogs/dev
    echo "DONE $?"
) > "$LOGS/sweep-en.log" 2>&1 &

(
    cd $ROOT/scripts/personal-words/bench_zh
    nice -n 19 env OMP_NUM_THREADS=1 python3 -u sweep.py settings/${ZH_SETTINGS:-dev-sweep}.json --split dev --out ${ZH_SETTINGS:-dev-sweep}
    echo "DONE $?"
) > "$LOGS/sweep-zh.log" 2>&1 &

wait
