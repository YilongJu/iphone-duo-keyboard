#!/usr/bin/env bash
# Pauses (STOP) or resumes (CONT) one precompute job and its lm_score, to free threads for a short
# run:  bash pause_job.sh STOP blogs   /   bash pause_job.sh CONT blogs
set -euo pipefail
signal="$1"; job="$2"
for pid in $(pgrep -f "precompute.py .* $job/dev $job/test" || true); do
    kill -"$signal" "$pid"
    for child in $(pgrep -P "$pid" || true); do kill -"$signal" "$child"; done
    echo "$signal sent to job $job (pid $pid and its children)"
done
