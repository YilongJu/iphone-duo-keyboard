#!/usr/bin/env bash
# Shows the zh_score processes and the scoring progress of aquila-135m.
S=/mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/build/zh-lm/bench/scores/aquila-135m
ps -eo pid,pcpu,etime,args --cols 300 | grep -E 'zh_score|score.py' | grep -v grep
wc -l "$S"/*.jsonl 2>/dev/null
for f in "$S"/*.err; do echo "== $f"; tail -c 300 "$f"; echo; done
