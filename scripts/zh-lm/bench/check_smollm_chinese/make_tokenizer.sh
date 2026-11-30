#!/usr/bin/env bash
# Writes the no-prefix tokenizer copy of smollm-chinese-180m into its model folder.
set -euo pipefail
cd "$(dirname "$0")/../../../.."
SNAP=/mnt/c/Users/juyil/hf-cache/hub/models--Mxode--SmolLM-Chinese-180M/snapshots/e6fd1bdecf838c90b99bc6e18bb255690308458a
"$HOME/venvs/zh-lm-convert/bin/python" -I scripts/zh-lm/bench/make_noprefix_tokenizer.py "$SNAP" build/zh-lm/models/smollm-chinese-180m/tokenizer-noprefix
