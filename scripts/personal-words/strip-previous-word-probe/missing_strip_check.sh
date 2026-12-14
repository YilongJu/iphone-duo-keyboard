#!/usr/bin/env bash
# Checks that replay.py and sweep.py stop when a person's repaired strip file is missing.
cd /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_en
export PYTHONDONTWRITEBYTECODE=1
EMPTY=$(mktemp -d)
nice -n 19 python3 replay.py --settings settings/first.jsonl --strip "$EMPTY" --out "$EMPTY/x.json" hn/dev
echo "replay.py exit code: $?"
nice -n 19 python3 sweep.py --settings settings/pilot.jsonl --name missing-check --results "$EMPTY" --strip "$EMPTY" --workers 1 hn/dev 2>&1 | tail -1
echo "sweep.py exit code: ${PIPESTATUS[0]}"
rm -rf "$EMPTY"
