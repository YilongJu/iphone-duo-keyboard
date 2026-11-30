#!/usr/bin/env bash
# Builds build/zh-lm/tools/zh_score in WSL, against the llama.cpp b4846 libraries that the worktree
# typo-set built (build/lm-rerank/llama/lib, commit 10131b23ee0dbd9d03dfc618cec9fe3402919277), with
# the headers of the llama.cpp source there. The program finds the libraries by its run path.
# The run path is DT_RPATH (--disable-new-dtags): libllama.so needs libggml-base.so, and the
# loader looks for the needs of a library in DT_RPATH of the program, but not in DT_RUNPATH.
#
# Usage, from any folder in WSL: bash scripts/zh-lm/build_zh_score.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
llama="$(cd ../typo-set/build/lm-rerank && pwd)"
test "$(git -C "$llama/llama.cpp" rev-parse HEAD 2>/dev/null || cat "$llama/llama.cpp/.git/HEAD")" \
  = "10131b23ee0dbd9d03dfc618cec9fe3402919277"
mkdir -p build/zh-lm/tools
taskset -c 0-23 nice -n 10 gcc -std=c11 -O2 -Wall -Wextra -Werror \
  -I "$llama/llama.cpp/include" -I "$llama/llama.cpp/ggml/include" scripts/zh-lm/zh_score.c \
  -L "$llama/llama/lib" -Wl,--disable-new-dtags,-rpath,"$llama/llama/lib" -lllama -lggml -lggml-cpu -lggml-base -lm \
  -o build/zh-lm/tools/zh_score
echo "built build/zh-lm/tools/zh_score against $llama/llama/lib"
