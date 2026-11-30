#!/usr/bin/env bash
# Builds build/zh-lm/tools/zh_predict_cli in WSL from LanguageModel/duo_lm_scorer.c and
# scripts/zh-lm/predict/zh_predict_cli.c, against the llama.cpp b4846 libraries of
# scripts/zh-lm/build_zh_score.sh.
#
# Usage, from any folder in WSL: bash scripts/zh-lm/predict/build_zh_predict_cli.sh
set -euo pipefail
cd "$(dirname "$0")/../../.."
llama="$(cd ../typo-set/build/lm-rerank && pwd)"
mkdir -p build/zh-lm/tools
taskset -c 0-15 nice -n 10 gcc -std=c11 -O2 -Wall -Wextra -Werror \
  -I LanguageModel -I "$llama/llama.cpp/include" -I "$llama/llama.cpp/ggml/include" \
  LanguageModel/duo_lm_scorer.c scripts/zh-lm/predict/zh_predict_cli.c \
  -L "$llama/llama/lib" -Wl,--disable-new-dtags,-rpath,"$llama/llama/lib" -lllama -lggml -lggml-cpu -lggml-base -lm \
  -o build/zh-lm/tools/zh_predict_cli
echo "built build/zh-lm/tools/zh_predict_cli"
