"""Compares the --keep-best LoRA snapshot (RUN/best/hf) with the run's final merged save (RUN/hf) and with
the base weights. Usage: python -I compare.py RUN BASE_HF_DIR
Pass rule: when best.json names the last step, best/hf must equal hf/ in every tensor (max |diff| 0)."""
import json
import sys
from pathlib import Path

from safetensors.torch import load_file

run, base = Path(sys.argv[1]), Path(sys.argv[2])
best = load_file(run / "best" / "hf" / "model.safetensors")
final = load_file(run / "hf" / "model.safetensors")
base_weights = {k: v for k, v in load_file(base / "model.safetensors").items()
                if not k.endswith((".attn.bias", ".attn.masked_bias"))}
step = json.loads((run / "best" / "best.json").read_text(encoding="utf-8"))["step"]
last = json.loads((run / "train-result.json").read_text(encoding="utf-8"))["steps"]


def max_diff(a, b):
    if set(a) != set(b):
        raise SystemExit(f"names differ: {sorted(set(a) ^ set(b))[:10]}")
    return max(float((a[k].float() - b[k].float()).abs().max()) for k in a)


result = {"best_step": step, "last_step": last, "best_vs_final": max_diff(best, final),
          "best_vs_base": max_diff(best, base_weights), "final_vs_base": max_diff(final, base_weights)}
print(json.dumps(result))
if step == last and result["best_vs_final"] != 0.0:
    raise SystemExit("FAILED: the best snapshot of the last step differs from the final save")
if step == 0 and result["best_vs_base"] != 0.0:
    raise SystemExit("FAILED: the best snapshot of step 0 differs from the base")
print("PASSED")
