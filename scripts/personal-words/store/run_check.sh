#!/usr/bin/env bash
# Compiles Shared/PersonalWords.swift, Tests/PersonalWordsTests.swift and main.swift in WSL, then
# replays Tests/personal-words-vectors.tsv and runs the unit tests.
# Run from Windows: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/store/run_check.sh [VECTORS]
set -euo pipefail
. "${SWIFTLY_HOME_DIR:-$HOME/.local/share/swiftly}/env.sh"
ROOT=/mnt/d/Github/iphone-duo-keyboard
OUT="$HOME/personal-words-swift-check"
mkdir -p "$OUT"
tr -d '\r' < "$ROOT/Shared/PersonalWords.swift" > "$OUT/PersonalWords.swift"
tr -d '\r' < "$ROOT/Tests/PersonalWordsTests.swift" > "$OUT/PersonalWordsTests.swift"
tr -d '\r' < "$ROOT/scripts/personal-words/store/main.swift" > "$OUT/main.swift"
nice -n 10 swiftc -swift-version 5 -O -D PERSONAL_WORDS_CHECK -j 4 \
    "$OUT/PersonalWords.swift" "$OUT/PersonalWordsTests.swift" "$OUT/main.swift" -o "$OUT/check"
"$OUT/check" "$ROOT" "$@"
