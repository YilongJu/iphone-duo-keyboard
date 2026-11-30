"""Checks run A (--keep-best) against run B (no --keep-best): same train-log.jsonl losses, and
A/best/hf/model.safetensors holds the names of A/hf. When the best step is the last step, the
values must equal A/hf exactly."""
import json
import sys
from pathlib import Path

import torch
from safetensors.torch import load_file

a, b = Path(sys.argv[1]), Path(sys.argv[2])
lines_a = [json.loads(x) for x in (a / "train-log.jsonl").read_text(encoding="utf-8").splitlines()]
lines_b = [json.loads(x) for x in (b / "train-log.jsonl").read_text(encoding="utf-8").splitlines()]
strip = lambda lines: [{k: v for k, v in x.items() if k not in ("seconds_per_step", "eval_seconds")} for x in lines]
if strip(lines_a) != strip(lines_b):
    raise SystemExit("FAILED: train-log.jsonl of A and B differ, so --keep-best changes the training")
best = json.loads((a / "best" / "best.json").read_text(encoding="utf-8"))
result = json.loads((a / "train-result.json").read_text(encoding="utf-8"))
if result["best_step"] != best["step"]:
    raise SystemExit(f"FAILED: best_step {result['best_step']} against best.json step {best['step']}")
snap, final = load_file(a / "best" / "hf" / "model.safetensors"), load_file(a / "hf" / "model.safetensors")
if set(snap) != set(final):
    raise SystemExit(f"FAILED: names differ: {sorted(set(snap) ^ set(final))}")
evals = [(x["step"], x["val"]["best_setting"]["top1"]) for x in lines_a if "val" in x]
print("evaluations (step, val best-grid top-1):", evals, "kept step", best["step"])
if best["step"] == result["steps"]:
    worst = max(float((snap[k] - final[k]).abs().max()) for k in snap)
    print("largest difference between the snapshot and the final save:", worst)
    if worst != 0.0:
        raise SystemExit("FAILED: the snapshot of the last step differs from the final save")
else:
    worst = max(float((snap[k] - final[k]).abs().max()) for k in snap)
    print("best is an earlier step; largest difference to the final save:", worst)
print(f"OK: {len(snap)} tensors, logs equal over {len(lines_a)} lines")
