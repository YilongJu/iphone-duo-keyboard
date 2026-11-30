#!/usr/bin/env bash
# Checks that the token-id entry point left the English scorer as it was. The script builds
# scripts/lm-keyboard/scorer_cli.c twice in WSL: once with LanguageModel/duo_lm_scorer.c of the
# last commit (HEAD) and once with the file in the worktree. Both read the same English requests
# with the keyboard's reuse mode (anchor, two slots) and the check of the cache, with 17
# significant digits, and the script compares the two answer files byte for byte.
#
# git in WSL cannot read this Windows worktree, so the files of HEAD come first, from Git Bash on Windows:
#   mkdir -p build/zh-lm/keyboard/english-regression/before
#   git show HEAD:LanguageModel/duo_lm_scorer.c > build/zh-lm/keyboard/english-regression/before/duo_lm_scorer.c
#   git show HEAD:LanguageModel/duo_lm_scorer.h > build/zh-lm/keyboard/english-regression/before/duo_lm_scorer.h
# Usage, from any folder in WSL: bash scripts/zh-lm/keyboard/english_regression.sh REQUESTS.tsv COUNT
set -euo pipefail
cd "$(dirname "$0")/../../.."
requests="$1"
count="$2"
llama="$(cd ../typo-set/build/lm-rerank && pwd)"
model="$(cd ../typo-set/Shared && pwd)/smollm2-lora-domain-s100-seed1.Q4_K_M.gguf"
test "$(sha256sum "$model" | cut -d ' ' -f 1)" = "8c0835e0eeb4787b853b4223facc14612d4d1b6c4bd7e33f7ad1ff9fc167dec8"
out=build/zh-lm/keyboard/english-regression
test -s "$out/before/duo_lm_scorer.c" && test -s "$out/before/duo_lm_scorer.h"
build() {
  local folder="$1" binary="$2"
  taskset -c 0-15 nice -n 10 gcc -std=c11 -O2 -Wall -Wextra -Werror \
    -I "$folder" -I "$llama/llama.cpp/include" -I "$llama/llama.cpp/ggml/include" \
    "$folder/duo_lm_scorer.c" scripts/lm-keyboard/scorer_cli.c \
    -L "$llama/llama/lib" -Wl,--disable-new-dtags,-rpath,"$llama/llama/lib" -lllama -lggml -lggml-cpu -lggml-base -lm \
    -o "$binary"
}
build "$out/before" "$out/scorer_cli.before"
build LanguageModel "$out/scorer_cli.after"
head -n "$count" "$requests" > "$out/requests.tsv"
for side in before after; do
  taskset -c 0-15 nice -n 10 "$out/scorer_cli.$side" "$model" 2 full anchor slots2 check \
    < "$out/requests.tsv" > "$out/answers.$side.txt"
done
if cmp -s "$out/answers.before.txt" "$out/answers.after.txt"; then
  echo "same answers for $(wc -l < "$out/answers.after.txt") requests"
else
  echo "the answers differ" >&2
  exit 1
fi
