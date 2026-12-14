#!/usr/bin/env bash
# Compiles Shared/TypingEngine.swift, Shared/EnglishReranking.swift, Shared/PersonalWords.swift, Shared/PersonalLearning.swift and
# Shared/PersonalLearner.swift with the C engine and main.swift in WSL, and runs main.swift with the
# shipped lexicons. 2 threads at nice 19, beside the benchmark workers:
#     MSYS_NO_PATHCONV=1 wsl -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/engine/learner_check/check_learner.sh
set -euo pipefail
. "${SWIFTLY_HOME_DIR:-$HOME/.local/share/swiftly}/env.sh"
ROOT=/mnt/d/Github/iphone-duo-keyboard
OUT="$HOME/personal-learner-swift-check"
mkdir -p "$OUT"
for file in TypingEngine EnglishReranking PersonalWords PersonalLearning PersonalLearner; do
    tr -d '\r' < "$ROOT/Shared/$file.swift" > "$OUT/$file.swift"
done
tr -d '\r' < "$ROOT/scripts/personal-words/engine/learner_check/main.swift" > "$OUT/main.swift"
for file in duo_engine.c duo_engine.h; do tr -d '\r' < "$ROOT/Engine/$file" > "$OUT/$file"; done
printf '#include "duo_engine.h"\n' > "$OUT/bridge.h"
nice -n 19 clang -std=c11 -O2 -c "$OUT/duo_engine.c" -o "$OUT/duo_engine.o"
nice -n 19 swiftc -swift-version 5 -O -j 2 -import-objc-header "$OUT/bridge.h" \
    "$OUT/TypingEngine.swift" "$OUT/EnglishReranking.swift" "$OUT/PersonalWords.swift" "$OUT/PersonalLearning.swift" "$OUT/PersonalLearner.swift" \
    "$OUT/main.swift" "$OUT/duo_engine.o" -o "$OUT/check"
# Bundle(for:) on Linux finds resources next to the program.
for file in lexicon-pinyin lexicon-english supplement-ai-software; do ln -sf "$ROOT/Shared/$file.bin" "$OUT/$file.bin"; done
cd "$OUT"
nice -n 19 ./check
