"""Checks Gpt2Kind.snapshot() against Gpt2Kind.save() for a LoRA model with LoRA weights that are not zero.
Usage: python -I snapshot_equals_save.py TRAIN_ZH_FOLDER OUT_FOLDER
TRAIN_ZH_FOLDER holds the train_zh.py under test. Runs on the CPU with CPU_LOCK_THREADS threads.
Pass rule: every tensor of snapshot/model.safetensors equals save/model.safetensors (max |diff| 0),
and the merged weights differ from the base (so the LoRA weights reached the merge)."""
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

folder, out = Path(sys.argv[1]), Path(sys.argv[2])
spec_ = importlib.util.spec_from_file_location("train_zh", folder / os.environ.get("TRAIN_ZH_FILE", "train_zh.py"))
train_zh = importlib.util.module_from_spec(spec_)
spec_.loader.exec_module(train_zh)
import torch  # noqa: E402
from safetensors.torch import load_file  # noqa: E402

torch.set_num_threads(int(os.environ["CPU_LOCK_THREADS"]))
torch.manual_seed(7)
kind = train_zh.Gpt2Kind(train_zh.load_spec("gpt2-zh-21k"), "lora")
with torch.no_grad():
    for name, value in kind.model.named_parameters():
        if value.requires_grad:
            value.add_(torch.randn_like(value) * 0.02)
if out.exists():
    shutil.rmtree(out)
kind.snapshot(out / "snapshot")
kind.save(out / "save")
a = load_file(out / "snapshot" / "model.safetensors")
b = load_file(out / "save" / "model.safetensors")
base = load_file(kind.hf_dir / "model.safetensors")
if set(a) != set(b):
    raise SystemExit(f"FAILED: names differ {sorted(set(a) ^ set(b))}")
diff = max(float((a[k] - b[k]).abs().max()) for k in a)
moved = max(float((a[k] - base[k]).abs().max()) for k in a if k in base)
print(json.dumps({"tensors": len(a), "snapshot_vs_save_max_abs": diff, "snapshot_vs_base_max_abs": moved}))
if diff != 0.0 or moved == 0.0:
    raise SystemExit("FAILED")
print("PASSED")
