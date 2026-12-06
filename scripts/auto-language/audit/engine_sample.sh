#!/bin/bash
# Reruns the engine_native feature program on every 200th test segment and writes the output to
# a temporary folder, so audit/engine_sample_compare.py can compare it with the stored feature
# table. Builds its own binary in that folder, so the engine_native author's binaries stay as they are.
# Run from Git Bash:
#   MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/auto-lang/scripts/auto-language/audit/engine_sample.sh /mnt/c/.../scratchpad/engine_sample
set -euo pipefail
if [ "$#" -ne 1 ]; then
    echo "usage: engine_sample.sh OUTPUT_FOLDER" >&2
    exit 2
fi
OUT="$1"
ROOT=/mnt/d/Github/iphone-duo-keyboard/build/worktrees/auto-lang
mkdir -p "$OUT"
cd "$ROOT"
gcc -std=c11 -O2 -Wall -Wextra -IEngine Engine/duo_engine.c scripts/auto-language/engine_native_features.c -lm \
    -o "$OUT/engine_native_features"
awk 'NR % 200 == 7' scripts/auto-language/predictions/engine_native_segments.test.tsv > "$OUT/sample.in"
"$OUT/engine_native_features" Shared/lexicon-pinyin.bin Shared/lexicon-english.bin < "$OUT/sample.in" > "$OUT/sample.out" 2> "$OUT/sample.err"
echo "segments: $(wc -l < "$OUT/sample.in"), output lines: $(wc -l < "$OUT/sample.out")"
