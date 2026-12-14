#!/usr/bin/env bash
# Waits until the stage A precompute has finished every dev person, Chinese and English.
#     bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/wait_dev_done.sh
# Prints the progress every 10 minutes. Ends with a non-zero code if every worker stopped first.
set -uo pipefail
B=/mnt/d/Github/iphone-duo-keyboard/build/personal-words
S=$B/streams
progress() {
    zh_need=$(( $(ls $S/zhihu/dev/*.jsonl | wc -l) + $(ls $S/v2ex/dev/*.jsonl | wc -l) ))
    zh_done=$(grep -c "dev/.* finished" $B/logs/zh-shard-*.log $B/bench_zh/pre/log.txt 2>/dev/null | awk -F: '{s+=$2} END {print s}')
    en_need=$(( $(ls $S/hn/dev/*.jsonl | wc -l) + $(ls $S/blogs/dev/*.jsonl | wc -l) ))
    en_done=$(( $(ls $B/bench_en/precompute/hn/dev/ | grep -vc '^state') + $(ls $B/bench_en/precompute/blogs/dev/ | grep -vc '^state') ))
}
while true; do
    progress
    echo "$(date +%H:%M) zh dev $zh_done/$zh_need, en dev $en_done/$en_need"
    if [ "$zh_done" -ge "$zh_need" ] && [ "$en_done" -ge "$en_need" ]; then echo "dev done"; exit 0; fi
    if ! pgrep -f "precompute.py" > /dev/null; then echo "every worker stopped before dev was done"; exit 1; fi
    sleep 600
done
