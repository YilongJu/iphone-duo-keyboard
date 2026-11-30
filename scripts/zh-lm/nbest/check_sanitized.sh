#!/usr/bin/env bash
# Runs the n-best mode of the engine build with the address and undefined-behavior checks
# (build/zh-lm/engine/duo_cli_checked, from build_engines.sh) over every Pinyin dev case, at the
# largest settings: nbest=64 and keep=16. A memory error or undefined behavior stops the run with
# a report on the error stream. The output must equal the output of the normal build.
# Usage: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/nbest/check_sanitized.sh
set -euo pipefail
cd "$(dirname "$0")/../../.."
out=build/zh-lm/nbest/sanitized
mkdir -p "$out"
python3 -c '
import json, sys
for line in open("scripts/typing-evaluation/cases/pinyin.dev.jsonl", encoding="utf-8"):
    case = json.loads(line)
    sys.stdout.write(case["id"] + "\t" + case["typed"] + "\n")
' > "$out/input.tsv"
run="taskset -c 0-23 nice -n 10"
$run build/zh-lm/engine/duo_cli_checked pinyin-nbest Shared/lexicon-pinyin.bin nbest=64 keep=16 \
  < "$out/input.tsv" > "$out/checked.tsv" 2> "$out/checked.err"
$run build/zh-lm/engine/duo_cli pinyin-nbest Shared/lexicon-pinyin.bin nbest=64 keep=16 \
  < "$out/input.tsv" > "$out/normal.tsv" 2> "$out/normal.err"
cat "$out/checked.err"
cmp "$out/checked.tsv" "$out/normal.tsv"
echo "sanitized run: $(wc -l < "$out/checked.tsv") lines, no error report, output equal to the normal build"
