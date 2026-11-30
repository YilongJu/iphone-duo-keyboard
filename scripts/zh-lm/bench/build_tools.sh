#!/usr/bin/env bash
# Builds the tools that put a Hugging Face model into the shipping format, from the read-only
# llama.cpp b4846 source of the worktree typo-set (an azooKey fork, commit 10131b23):
#  1. llama-quantize, built out of tree with cmake into build/zh-lm/llama-b4846/ (processor only,
#     static libraries, no other target).
#  2. A copy of convert_hf_to_gguf.py and gguf-py in build/zh-lm/convert/, so a later step can
#     change the copy and never the source.
#  3. The Python environment of the converter, build/zh-lm/convert/venv, made by uv from
#     scripts/zh-lm/bench/convert-requirements.txt (the versions that b4846 pins).
# Every heavy step runs on cores 0-15 at nice 10 with at most 12 build jobs.
#
# Usage, from PowerShell: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/build_tools.sh
set -euo pipefail
cd "$(dirname "$0")/../../.."
root="$(pwd)"
source_dir="$(cd ../typo-set/build/lm-rerank/llama.cpp && pwd)"
test "$(git -C "$source_dir" rev-parse HEAD 2>/dev/null || cat "$source_dir/.git/HEAD")" \
  = "10131b23ee0dbd9d03dfc618cec9fe3402919277"
pin="taskset -c 0-15 nice -n 10"
# uv is a snap in this WSL, and a bash started by wsl.exe has no /snap/bin on its path.
export PATH="/snap/bin:$PATH"

build_dir="$root/build/zh-lm/llama-b4846"
mkdir -p "$build_dir"
$pin cmake -S "$source_dir" -B "$build_dir" -DCMAKE_BUILD_TYPE=Release \
  -DGGML_METAL=OFF -DGGML_CUDA=OFF -DLLAMA_CURL=OFF -DBUILD_SHARED_LIBS=OFF \
  -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_SERVER=OFF -DLLAMA_BUILD_EXAMPLES=ON \
  > "$build_dir/cmake-configure.log"
$pin cmake --build "$build_dir" --target llama-quantize -j 12 > "$build_dir/cmake-build.log"
test -x "$build_dir/bin/llama-quantize"
echo "built $build_dir/bin/llama-quantize"

convert_dir="$root/build/zh-lm/convert"
mkdir -p "$convert_dir"
cp "$source_dir/convert_hf_to_gguf.py" "$convert_dir/convert_hf_to_gguf.py"
rm -rf "$convert_dir/gguf-py"
cp -r "$source_dir/gguf-py" "$convert_dir/gguf-py"
echo "copied convert_hf_to_gguf.py and gguf-py to $convert_dir"

# The venv lives in the WSL home: uv cannot hard-link into /mnt/d, and Python reads a venv on
# /mnt/d slowly. The converter imports gguf from the copied gguf-py first (its own sys.path rule),
# so the environment holds the gguf copy in editable form only to be sure of that.
venv="$HOME/venvs/zh-lm-convert"
uv venv --python 3.11 "$venv"
VIRTUAL_ENV="$venv" $pin uv pip install --index-strategy unsafe-best-match \
  -r "$root/scripts/zh-lm/bench/convert-requirements.txt"
VIRTUAL_ENV="$venv" uv pip install --no-deps -e "$convert_dir/gguf-py"
"$venv/bin/python" -c "import torch, numpy, transformers, sentencepiece, gguf; print('converter environment:', 'torch', torch.__version__, 'numpy', numpy.__version__, 'transformers', transformers.__version__, 'sentencepiece', sentencepiece.__version__, 'gguf from', gguf.__file__)"
