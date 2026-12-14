#!/usr/bin/env bash
# Builds and runs check_personal.c against the engine of the working tree, in WSL:
#     bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/engine/run_check.sh
# With the argument "without-fix", it also builds the check against a copy of the engine whose
# skip of estimated words does not visit the personal words, and runs it there: the check
# "a word deep in a node ..." must fail on that copy.
set -euo pipefail
ROOT=/mnt/d/Github/iphone-duo-keyboard
HERE="$ROOT/scripts/personal-words/engine"
WORK="$HOME/personal-words-check"
mkdir -p "$WORK/engine" "$HERE/out"
for file in duo_engine.c duo_engine.h; do tr -d '\r' < "$ROOT/Engine/$file" > "$WORK/engine/$file"; done
tr -d '\r' < "$HERE/check_personal.c" > "$WORK/check_personal.c"
gcc -std=c11 -O2 -Wall -Wextra -Wno-format-truncation -I "$WORK/engine" "$WORK/check_personal.c" "$WORK/engine/duo_engine.c" -lm -o "$WORK/check_personal"
set +e
nice -n 10 "$WORK/check_personal" | tee "$HERE/out/check_personal.txt"
status=${PIPESTATUS[0]}
set -e
if [ "${1:-}" = "without-fix" ]; then
    mkdir -p "$WORK/without-fix"
    cp "$WORK/engine/duo_engine.h" "$WORK/without-fix/"
    sed 's/uint32_t personal = next_personal_word(followers);/uint32_t personal = NO_WORD;/' \
        "$WORK/engine/duo_engine.c" > "$WORK/without-fix/duo_engine.c"
    if cmp -s "$WORK/engine/duo_engine.c" "$WORK/without-fix/duo_engine.c"; then
        echo "the sed did not change the engine" >&2
        exit 1
    fi
    gcc -std=c11 -O2 -Wno-format-truncation -I "$WORK/without-fix" "$WORK/check_personal.c" "$WORK/without-fix/duo_engine.c" -lm -o "$WORK/check_without_fix"
    echo "---- the same check on the engine without the fix of the skip ----"
    nice -n 10 "$WORK/check_without_fix" | grep -E "deep|failed" || true
fi
exit "$status"
