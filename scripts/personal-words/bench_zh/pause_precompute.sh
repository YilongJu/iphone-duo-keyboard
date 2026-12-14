#!/usr/bin/env bash
# Pauses (STOP) or continues (CONT) the detached precompute and its model process, so a stage B
# check can use the same thread budget:
#     bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_zh/pause_precompute.sh STOP|CONT
set -euo pipefail
OUT=/mnt/d/Github/iphone-duo-keyboard/build/personal-words/bench_zh/pre
SIGNAL="$1"
PID="$(cat "$OUT/pid")"
for child in $(pgrep -P "$PID"); do kill "-$SIGNAL" "$child"; done
kill "-$SIGNAL" "$PID"
ps -o pid,stat,ni,etime,args -p "$PID" $(pgrep -P "$PID" | sed 's/^/-p /')
