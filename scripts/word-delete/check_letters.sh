#!/usr/bin/env bash
# Compiles Shared/PinyinEngine.swift with Shared/TypingEngine.swift and the C engine in WSL, and
# runs main.swift: PinyinEngine.lettersOfLastCharacter on the test dictionary and the shipped one.
#     MSYS_NO_PATHCONV=1 wsl -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/scripts/word-delete/check_letters.sh
set -euo pipefail
. "${SWIFTLY_HOME_DIR:-$HOME/.local/share/swiftly}/env.sh"
ROOT=/mnt/d/Github/iphone-duo-keyboard
OUT="$HOME/word-delete-check"
mkdir -p "$OUT"
for file in PinyinEngine TypingEngine EnglishReranking; do
    tr -d '\r' < "$ROOT/Shared/$file.swift" > "$OUT/$file.swift"
done
tr -d '\r' < "$ROOT/scripts/word-delete/main.swift" > "$OUT/main.swift"
for file in duo_engine.c duo_engine.h; do tr -d '\r' < "$ROOT/Engine/$file" > "$OUT/$file"; done
printf '#include "duo_engine.h"\n' > "$OUT/bridge.h"
nice -n 19 clang -std=c11 -O2 -c "$OUT/duo_engine.c" -o "$OUT/duo_engine.o"
nice -n 19 swiftc -swift-version 5 -O -j 2 -import-objc-header "$OUT/bridge.h" \
    "$OUT/PinyinEngine.swift" "$OUT/TypingEngine.swift" "$OUT/EnglishReranking.swift" \
    "$OUT/main.swift" "$OUT/duo_engine.o" -o "$OUT/check"
cd "$OUT"
nice -n 19 ./check "$ROOT"
