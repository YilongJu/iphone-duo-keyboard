#!/usr/bin/env bash
# Compiles Shared/PersonalWords.swift and Shared/PersonalLearning.swift with main.swift in WSL and
# prints the memory of one full store and table builder per language and capacity.
#     MSYS_NO_PATHCONV=1 wsl -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/scripts/store-memory/measure.sh
set -euo pipefail
. "${SWIFTLY_HOME_DIR:-$HOME/.local/share/swiftly}/env.sh"
ROOT=/mnt/d/Github/iphone-duo-keyboard
OUT="$HOME/store-memory"
mkdir -p "$OUT"
for file in PersonalWords PersonalLearning; do tr -d '\r' < "$ROOT/Shared/$file.swift" > "$OUT/$file.swift"; done
tr -d '\r' < "$ROOT/scripts/store-memory/main.swift" > "$OUT/main.swift"
nice -n 19 swiftc -swift-version 5 -O -j 2 "$OUT/PersonalWords.swift" "$OUT/PersonalLearning.swift" "$OUT/main.swift" -o "$OUT/probe"
for language in zh en; do
    for capacity in 1000 2000 5000 20000; do nice -n 19 "$OUT/probe" "$language" "$capacity"; done
done
