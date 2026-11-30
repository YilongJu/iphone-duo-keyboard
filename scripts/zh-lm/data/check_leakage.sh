#!/usr/bin/env bash
# Checks that no leak pattern appears in the training or held-out text, with GNU grep, which is a
# different tool from the Aho-Corasick scan that write_training_text.py uses. A leak pattern is a
# case clause of 8 or more characters (work/leak-patterns.txt). Then runs check_splits.py.
#
# Usage, from WSL:
#   bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/data/check_leakage.sh [text files]
# With no arguments it checks build/zh-lm/data/train.txt and heldout.txt. Pass other files, such as
# work/train.candidates.jsonl, to see the check find leaks in text that still holds them.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
DATA="$ROOT/build/zh-lm/data"
PATTERNS="$DATA/work/leak-patterns.txt"
if [ "$#" -eq 0 ]; then
  set -- "$DATA/train.txt" "$DATA/heldout.txt"
fi
echo "$(wc -l < "$PATTERNS") leak patterns"
status=0
for file in "$@"; do
  count=$(LC_ALL=C taskset -c 0-23 nice -n 10 grep -c -F -f "$PATTERNS" "$file" || true)
  echo "$file: $count lines hold a leak pattern"
  if [ "$count" != "0" ]; then
    LC_ALL=C grep -o -F -f "$PATTERNS" "$file" | sort | uniq -c | sort -rn | head -5
    status=1
  fi
done
if [ "$#" -eq 2 ] && [ "$1" = "$DATA/train.txt" ]; then
  taskset -c 0-23 nice -n 10 python3 "$ROOT/scripts/zh-lm/data/check_splits.py"
fi
exit $status
