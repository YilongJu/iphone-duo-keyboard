#!/bin/bash
# Builds duo_cli and engine_native_features from the shipped C engine, in WSL.
# Output: build/auto-language/engine_native/ in the worktree (git ignores build/).
# Run from Git Bash:
#   MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/auto-lang/scripts/auto-language/engine_native_build.sh
set -euo pipefail
ROOT=/mnt/d/Github/iphone-duo-keyboard/build/worktrees/auto-lang
OUT="$ROOT/build/auto-language/engine_native"
mkdir -p "$OUT"
cd "$ROOT"
gcc -std=c11 -O2 -Wall -Wextra Engine/duo_engine.c Engine/duo_cli.c -lm -o "$OUT/duo_cli"
gcc -std=c11 -O2 -Wall -Wextra -IEngine Engine/duo_engine.c scripts/auto-language/engine_native_features.c -lm \
    -o "$OUT/engine_native_features"
echo "built $OUT/duo_cli and $OUT/engine_native_features"
