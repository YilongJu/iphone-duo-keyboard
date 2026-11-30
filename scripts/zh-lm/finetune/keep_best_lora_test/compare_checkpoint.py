"""Checks the --keep-best LoRA snapshot RUN/best/hf against an independent merge of RUN/checkpoint.pt, when
both are of the same step. Usage: python -I compare_checkpoint.py RUN BASE_HF_DIR
The LoRA settings are those of train_zh.py (LORA, fan_in_fan_out). Pass rule: every tensor equal (max |diff| 0)."""
import json
import sys
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model
from safetensors.torch import load_file
from transformers import AutoModelForCausalLM

run, base = Path(sys.argv[1]), Path(sys.argv[2])
saved = torch.load(run / "checkpoint.pt", map_location="cpu", weights_only=True)
step = json.loads((run / "best" / "best.json").read_text(encoding="utf-8"))["step"]
if saved["step"] != step:
    raise SystemExit(f"checkpoint step {saved['step']} is not the best step {step}")
model = AutoModelForCausalLM.from_pretrained(base, local_files_only=True, trust_remote_code=False, use_safetensors=True,
                                             dtype=torch.float32)
model = get_peft_model(model, LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, target_modules=["c_attn", "c_proj", "c_fc"],
                                         fan_in_fan_out=True, bias="none", task_type="CAUSAL_LM"))
named = dict(model.named_parameters())
with torch.no_grad():
    for name, value in saved["trainable"].items():
        named[name].copy_(value)
merged = {k: v for k, v in model.merge_and_unload().state_dict().items() if not k.endswith((".attn.bias", ".attn.masked_bias"))}
best = load_file(run / "best" / "hf" / "model.safetensors")
missing = sorted(set(best) - set(merged))
if missing:
    raise SystemExit(f"names missing from the merge: {missing}")
diff = max(float((best[k] - merged[k]).abs().max()) for k in best)
nonzero_b = sum(1 for k, v in saved["trainable"].items() if "lora_B" in k and float(v.abs().max()) > 0)
print(json.dumps({"step": step, "tensors": len(best), "max_abs_diff": diff, "lora_B_tensors_not_zero": nonzero_b}))
if diff != 0.0:
    raise SystemExit("FAILED")
print("PASSED")
