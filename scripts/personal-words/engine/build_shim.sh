#!/usr/bin/env bash
# Builds libpersonal_shim.so from the engine of the working tree and runs the smoke test of
# personal_engine.py, in WSL:
#     bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/engine/build_shim.sh
set -euo pipefail
ROOT=/mnt/d/Github/iphone-duo-keyboard
HERE="$ROOT/scripts/personal-words/engine"
OUT="$HOME/personal-words-shim"
mkdir -p "$OUT/engine"
for file in duo_engine.c duo_engine.h; do tr -d '\r' < "$ROOT/Engine/$file" > "$OUT/engine/$file"; done
tr -d '\r' < "$HERE/personal_shim.c" > "$OUT/personal_shim.c"
gcc -std=c11 -O2 -Wall -Wextra -shared -fPIC -I "$OUT/engine" "$OUT/engine/duo_engine.c" "$OUT/personal_shim.c" -lm \
    -o "$OUT/libpersonal_shim.so"
echo "built $OUT/libpersonal_shim.so"
nice -n 10 python3 "$HERE/personal_engine.py"
