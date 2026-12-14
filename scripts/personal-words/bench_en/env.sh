#!/usr/bin/env bash
# Paths of the English benchmark in WSL. Sourced by the other scripts of this folder.
ROOT=/mnt/d/Github/iphone-duo-keyboard
HERE="$ROOT/scripts/personal-words/bench_en"
LLAMA="$ROOT/build/worktrees/typo-set/build/lm-rerank"
export LD_LIBRARY_PATH="$LLAMA/llama/lib"
LM_SCORE="$LLAMA/lm_score"
LM_MODEL="$ROOT/build/worktrees/typo-set/Shared/smollm2-lora-domain-s100-seed1.Q4_K_M.gguf"
OUT="$ROOT/build/personal-words/bench_en"
export PYTHONDONTWRITEBYTECODE=1
