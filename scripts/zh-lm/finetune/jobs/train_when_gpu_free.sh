#!/usr/bin/env bash
# Waits until the GPU has the free memory that train_zh.py requires (--memory-gb 7 plus its 1024 MiB
# margin = 8192 MiB), checking every 60 s, then runs jobs/train_real_best.sh with the same arguments.
# Another program on the machine can hold most of the GPU memory; train_zh.py stops at once in that case.
# Safe to start again, as train_real_best.sh is.
# Usage: job.sh RUN MODEL METHOD LEARNING_RATE STEPS
set -euo pipefail
[ $# -eq 5 ] || { echo "usage: train_when_gpu_free.sh RUN MODEL METHOD LEARNING_RATE STEPS"; exit 2; }
NEED_MIB=8192
while true; do
    free=$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i 0 | tr -d ' \r')
    if [ "$free" -ge "$NEED_MIB" ]; then break; fi
    echo "$(date -Is) the GPU has $free MiB free, under $NEED_MIB; waiting 60 s"
    sleep 60
done
echo "$(date -Is) the GPU has $free MiB free; starting the run"
bash "$(dirname "$0")/train_real_best.sh" "$@"
