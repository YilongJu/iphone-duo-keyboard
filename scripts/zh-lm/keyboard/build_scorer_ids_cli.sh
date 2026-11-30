#!/usr/bin/env bash
# Builds build/zh-lm/tools/scorer_ids_cli in WSL from LanguageModel/duo_lm_scorer.c and
# scripts/zh-lm/keyboard/scorer_ids_cli.c, against the llama.cpp b4846 libraries that
# build_zh_score.sh uses, so both programs run the same llama.cpp.
#
# Usage, from any folder in WSL: bash scripts/zh-lm/keyboard/build_scorer_ids_cli.sh
set -euo pipefail
cd "$(dirname "$0")/../../.."
llama="$(cd ../typo-set/build/lm-rerank && pwd)"
test "$(git -C "$llama/llama.cpp" rev-parse HEAD 2>/dev/null || cat "$llama/llama.cpp/.git/HEAD")" \
  = "10131b23ee0dbd9d03dfc618cec9fe3402919277"
mkdir -p build/zh-lm/tools
taskset -c 0-15 nice -n 10 gcc -std=c11 -O2 -Wall -Wextra -Werror \
  -I LanguageModel -I "$llama/llama.cpp/include" -I "$llama/llama.cpp/ggml/include" \
  LanguageModel/duo_lm_scorer.c scripts/zh-lm/keyboard/scorer_ids_cli.c \
  -L "$llama/llama/lib" -Wl,--disable-new-dtags,-rpath,"$llama/llama/lib" -lllama -lggml -lggml-cpu -lggml-base -lm \
  -o build/zh-lm/tools/scorer_ids_cli
echo "built build/zh-lm/tools/scorer_ids_cli against $llama/llama/lib"
