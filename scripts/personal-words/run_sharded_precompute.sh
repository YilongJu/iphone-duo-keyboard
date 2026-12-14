#!/usr/bin/env bash
# Runs the Chinese and English stage A precompute as several shard workers in WSL.
#     bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/run_sharded_precompute.sh ZH_SHARDS EN_SHARDS
# ZH_SHARDS workers run bench_zh/precompute.py (model on 3 threads each).
# EN_SHARDS workers per English corpus run bench_en/precompute.py (lm_score on 2 threads each).
# Each worker is its own process group at nice 19. Its group id goes to $PIDS, one line
# "group class" per worker, where class "keep" is the first worker of each job and "extra" the rest.
# During the day (08:00 to 23:00) the script stops the "extra" workers with SIGSTOP, so the jobs
# use about 8 threads; at night it continues them with SIGCONT. Finished persons are skipped on a
# rerun, so running this script again resumes. The script stays alive until every worker ends.
set -euo pipefail
ZH_SHARDS="${1:?zh shard count}"
EN_SHARDS="${2:?en shard count}"
ROOT=/mnt/d/Github/iphone-duo-keyboard
LOGS=$ROOT/build/personal-words/logs
PIDS=$LOGS/shard-workers.txt
mkdir -p "$LOGS"
: > "$PIDS"

source <(tr -d '\r' < $ROOT/scripts/personal-words/bench_en/env.sh)

cd $ROOT/scripts/personal-words/bench_zh
for ((i = 0; i < ZH_SHARDS; i++)); do
    setsid nohup nice -n 19 python3 -u precompute.py --corpora zhihu,v2ex --splits dev,test --threads 3 \
        --shard "$i/$ZH_SHARDS" >> "$LOGS/zh-shard-$i.log" 2>&1 < /dev/null &
    echo "$! $([ $i -eq 0 ] && echo keep || echo extra) zh-$i" >> "$PIDS"
done

cd $ROOT/scripts/personal-words/bench_en
for job in hn blogs; do
    for ((i = 0; i < EN_SHARDS; i++)); do
        setsid nohup nice -n 19 python3 -u precompute.py --lm "$LM_SCORE" --model "$LM_MODEL" --threads 2 \
            --shard "$i/$EN_SHARDS" "$job/dev" "$job/test" >> "$LOGS/en-$job-shard-$i.log" 2>&1 < /dev/null &
        echo "$! $([ $i -eq 0 ] && echo keep || echo extra) en-$job-$i" >> "$PIDS"
    done
done
echo "$(date -Is) started workers:" >> "$LOGS/launcher.log"
cat "$PIDS" >> "$LOGS/launcher.log"

alive() {
    local group
    while read -r group _ _; do
        if kill -0 "$group" 2>/dev/null; then return 0; fi
    done < "$PIDS"
    return 1
}

state=""
while alive; do
    hour=$((10#$(date +%H)))
    if [ "$hour" -ge 8 ] && [ "$hour" -lt 23 ]; then want=STOP; else want=CONT; fi
    if [ "$want" != "$state" ]; then
        while read -r group class name; do
            if [ "$class" = extra ]; then kill -"$want" -- "-$group" 2>/dev/null || true; fi
        done < "$PIDS"
        echo "$(date -Is) extra workers: SIG$want" >> "$LOGS/launcher.log"
        state=$want
    fi
    sleep 60
done
echo "$(date -Is) every worker ended" >> "$LOGS/launcher.log"
