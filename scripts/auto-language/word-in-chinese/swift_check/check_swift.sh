#!/usr/bin/env bash
# Compiles the shared files that the word rule needs with main.swift in WSL and runs the check.
set -euo pipefail
. "${SWIFTLY_HOME_DIR:-$HOME/.local/share/swiftly}/env.sh"
ROOT=/mnt/d/Github/iphone-duo-keyboard
OUT="$HOME/word-in-chinese-swift-check"
mkdir -p "$OUT"
for file in AutoLanguage PinyinEngine; do
    tr -d '\r' < "$ROOT/Shared/$file.swift" > "$OUT/$file.swift"
done
tr -d '\r' < "$ROOT/scripts/auto-language/word-in-chinese/swift_check/main.swift" > "$OUT/main.swift"
swiftc -swift-version 5 -O "$OUT/AutoLanguage.swift" "$OUT/PinyinEngine.swift" "$OUT/main.swift" -o "$OUT/check"
"$OUT/check" "$ROOT"
