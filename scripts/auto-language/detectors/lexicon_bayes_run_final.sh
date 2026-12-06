#!/usr/bin/env bash
# Runs lexicon_bayes variant classes on both halves, one after another, in Git Bash.
# Usage, from the worktree root: bash scripts/auto-language/detectors/lexicon_bayes_run_final.sh LexiconBayesBest LexiconBayesLight
set -euo pipefail
export PYTHONUTF8=1
export PYTHONDONTWRITEBYTECODE=1
for class_name in "$@"; do
    uv run --with numpy --with wordfreq python scripts/auto-language/run_detector.py "detectors.lexicon_bayes:${class_name}" --split both
done
