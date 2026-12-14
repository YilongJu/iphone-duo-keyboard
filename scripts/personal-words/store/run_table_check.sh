#!/usr/bin/env bash
# Compiles Shared/PersonalWords.swift, Shared/PersonalLearning.swift, Tests/PersonalWordsTests.swift,
# Tests/PersonalLearningTests.swift and table_main.swift in WSL, then replays
# Tests/personal-table-vectors.tsv and runs the unit tests of PersonalLearningTests.
# Run from Windows (2 threads at nice 19, beside the benchmark workers):
#   MSYS_NO_PATHCONV=1 wsl -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/store/run_table_check.sh [VECTORS]
set -euo pipefail
. "${SWIFTLY_HOME_DIR:-$HOME/.local/share/swiftly}/env.sh"
ROOT=/mnt/d/Github/iphone-duo-keyboard
OUT="$HOME/personal-learning-swift-check"
mkdir -p "$OUT"
tr -d '\r' < "$ROOT/Shared/PersonalWords.swift" > "$OUT/PersonalWords.swift"
tr -d '\r' < "$ROOT/Shared/PersonalLearning.swift" > "$OUT/PersonalLearning.swift"
tr -d '\r' < "$ROOT/Tests/PersonalWordsTests.swift" > "$OUT/PersonalWordsTests.swift"
tr -d '\r' < "$ROOT/Tests/PersonalLearningTests.swift" > "$OUT/PersonalLearningTests.swift"
tr -d '\r' < "$ROOT/scripts/personal-words/store/table_main.swift" > "$OUT/main.swift"
nice -n 19 swiftc -swift-version 5 -O -D PERSONAL_WORDS_CHECK -j 2 \
    "$OUT/PersonalWords.swift" "$OUT/PersonalLearning.swift" "$OUT/PersonalWordsTests.swift" \
    "$OUT/PersonalLearningTests.swift" "$OUT/main.swift" -o "$OUT/check"
nice -n 19 "$OUT/check" "$ROOT" "$@"
