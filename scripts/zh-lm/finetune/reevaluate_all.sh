#!/bin/bash
# Re-runs evaluate.py for every benchmarked model, under the CPU lock with 2 threads.
# evaluate.py only reads the score caches, so the top-1 numbers and the tuned settings stay
# the same; the 95% intervals and the two-fold halves use twin groups.
set -euo pipefail
cd /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm
for m in engine smollm2-135m smollm2-135m-shipped aquila-135m wenzhong2-gpt2-110m gpt2-zh-21k \
         vimeml-tiny-zh-v1 gpt2-zh-21k-ft gpt2-zh-21k-lora wenzhong2-gpt2-110m-ft qwen25-05b; do
  python3 scripts/zh-lm/finetune/cpu_lock.py run --label "reeval-$m" --threads 2 -- \
    bash scripts/zh-lm/bench/evaluate.sh "$m" > "build/zh-lm/finetune/logs/reeval-$m.log" 2>&1
  echo "$m done"
done
