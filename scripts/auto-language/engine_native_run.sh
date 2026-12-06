#!/bin/bash
# Runs the shipped C engine over the typed segments of one half, for detectors/engine_native.py.
# detectors/engine_native.py writes the input and calls this script. Run from Git Bash:
#   MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/auto-lang/scripts/auto-language/engine_native_run.sh dev
#
# Input:  scripts/auto-language/predictions/engine_native_segments.<split>.tsv
#         (key, previous segment, segment, 1 when still being typed)
# Output: scripts/auto-language/predictions/engine_native_features.<split>.tsv
#         scripts/auto-language/predictions/engine_native_duo_cli.<split>.pinyin.tsv   (duo_cli pinyin score=1)
#         scripts/auto-language/predictions/engine_native_duo_cli.<split>.english.tsv  (duo_cli english)
#         scripts/auto-language/predictions/engine_native_duo_cli.<split>.stderr.txt   (duo_cli time per input)
# The features run in 4 processes at once, to stay under the CPU cap. Each process takes every
# fourth segment, so long and short segments spread evenly. duo_cli runs on every 40th segment,
# so the detector can check that the feature program gives the numbers of duo_cli.
set -euo pipefail
if [ "$#" -ne 1 ] || { [ "$1" != "dev" ] && [ "$1" != "test" ]; }; then
    echo "usage: engine_native_run.sh dev|test" >&2
    exit 2
fi
SPLIT="$1"
ROOT=/mnt/d/Github/iphone-duo-keyboard/build/worktrees/auto-lang
BIN="$ROOT/build/auto-language/engine_native"
DIR="$ROOT/scripts/auto-language/predictions"
PINYIN="$ROOT/Shared/lexicon-pinyin.bin"
ENGLISH="$ROOT/Shared/lexicon-english.bin"
IN="$DIR/engine_native_segments.$SPLIT.tsv"
OUT="$DIR/engine_native_features.$SPLIT.tsv"
WORKERS=4

bash "$ROOT/scripts/auto-language/engine_native_build.sh"
if [ ! -s "$IN" ]; then
    echo "engine_native_run.sh: $IN is missing or empty" >&2
    exit 1
fi

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
for ((WORKER = 0; WORKER < WORKERS; WORKER++)); do
    awk -v workers="$WORKERS" -v worker="$WORKER" '(NR - 1) % workers == worker' "$IN" > "$WORK/part.$WORKER"
    "$BIN/engine_native_features" "$PINYIN" "$ENGLISH" < "$WORK/part.$WORKER" > "$WORK/part.$WORKER.out" 2> "$WORK/part.$WORKER.err" &
done
wait
: > "$OUT.partial"
for ((WORKER = 0; WORKER < WORKERS; WORKER++)); do
    cat "$WORK/part.$WORKER.err" >&2
    if [ "$WORKER" -eq 0 ]; then
        cat "$WORK/part.$WORKER.out" >> "$OUT.partial"
    else
        tail -n +2 "$WORK/part.$WORKER.out" >> "$OUT.partial"
    fi
done
mv "$OUT.partial" "$OUT"
echo "wrote $OUT"

# Every 40th segment through duo_cli itself: the reading and score of duo_cli pinyin score=1,
# and the reading of duo_cli english.
CLI="$DIR/engine_native_duo_cli.$SPLIT"
awk -F'\t' 'NR % 40 == 1 { letters = $3; gsub("\047", "", letters); print $1 "\t" letters }' "$IN" > "$WORK/pinyin.in"
awk -F'\t' 'NR % 40 == 1 { print $1 "\t" $2 "\t" $3 }' "$IN" > "$WORK/english.in"
"$BIN/duo_cli" pinyin "$PINYIN" score=1 < "$WORK/pinyin.in" > "$CLI.pinyin.tsv" 2> "$WORK/pinyin.err" &
"$BIN/duo_cli" english "$ENGLISH" < "$WORK/english.in" > "$CLI.english.tsv" 2> "$WORK/english.err" &
wait
{ echo "pinyin score=1: $(cat "$WORK/pinyin.err")"; echo "english: $(cat "$WORK/english.err")"; } > "$CLI.stderr.txt"
cat "$CLI.stderr.txt"
echo "wrote $CLI.pinyin.tsv and $CLI.english.tsv"
