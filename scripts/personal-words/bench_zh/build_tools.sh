#!/usr/bin/env bash
# Builds the two programs of the Chinese benchmark into $HOME/pw-bench-zh, in WSL:
#     bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_zh/build_tools.sh
# - libpersonal_shim.so: Engine/duo_engine.c of the working tree with personal_shim.c.
# - zh_predict_cli: the keyboard's model scorer (LanguageModel/duo_lm_scorer.c).
# The checkout has Windows line ends, so the sources are copied without them first.
set -euo pipefail
ROOT=/mnt/d/Github/iphone-duo-keyboard
OUT="$HOME/pw-bench-zh"
L="$ROOT/build/worktrees/typo-set/build/lm-rerank"
mkdir -p "$OUT/src"
for file in Engine/duo_engine.c Engine/duo_engine.h LanguageModel/duo_lm_scorer.c LanguageModel/duo_lm_scorer.h \
    scripts/personal-words/engine/personal_shim.c scripts/zh-lm/predict/zh_predict_cli.c; do
    tr -d '\r' < "$ROOT/$file" > "$OUT/src/$(basename "$file")"
done
gcc -std=c11 -O2 -Wall -shared -fPIC -I "$OUT/src" "$OUT/src/duo_engine.c" "$OUT/src/personal_shim.c" -lm \
    -o "$OUT/libpersonal_shim.so"
gcc -std=c11 -O2 -I "$OUT/src" -I "$L/llama.cpp/include" -I "$L/llama.cpp/ggml/include" \
    "$OUT/src/duo_lm_scorer.c" "$OUT/src/zh_predict_cli.c" \
    -L "$L/llama/lib" -Wl,--disable-new-dtags,-rpath,"$L/llama/lib" -lllama -lggml -lggml-cpu -lggml-base -lm \
    -o "$OUT/zh_predict_cli"
( cd "$ROOT" && git rev-parse HEAD && git diff --stat -- Engine LanguageModel ) > "$OUT/built_from.txt"
sha256sum "$OUT/src/"* >> "$OUT/built_from.txt"
echo "built $OUT/libpersonal_shim.so and $OUT/zh_predict_cli"
