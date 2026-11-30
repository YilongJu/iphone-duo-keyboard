#!/usr/bin/env bash
# Runs one job script with its log and its state file, for scripts/zh-lm/finetune/detach.ps1.
# Usage: job.sh NAME SCRIPT [arguments of the script]
# The log is build/zh-lm/finetune/logs/NAME.log. build/zh-lm/finetune/state/NAME.done holds the
# exit code and the end time, and it exists only after the job ended.
name="$1"; script="$2"; shift 2
root="$(cd "$(dirname "$0")/../../.." && pwd)"
mkdir -p "$root/build/zh-lm/finetune/state" "$root/build/zh-lm/finetune/logs"
cd "$root"
echo "==== $(date -Is) start of $name: $script $*" >> "build/zh-lm/finetune/logs/$name.log"
bash "$script" "$@" >> "build/zh-lm/finetune/logs/$name.log" 2>&1
code=$?
echo "==== $(date -Is) end of $name with exit code $code" >> "build/zh-lm/finetune/logs/$name.log"
echo "exit $code $(date -Is)" > "build/zh-lm/finetune/state/$name.done"
