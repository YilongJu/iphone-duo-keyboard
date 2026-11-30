"""Makes the model folder build/zh-lm/models/NAME/ from an entry of scripts/zh-lm/bench/models.json.

The model folder contract (every later step reads only this folder):
    model.Q4_K_M.gguf   the model in the shipping format, for zh_score
    spec.json           hf_repo, revision, params, tokenizer_mode ("text" or "ids"),
                        start_token_id (int or null), tokenizer (the Python tokenizer adapter for
                        ids mode, or null), hf_local_dir (the Hugging Face files, or null),
                        license, notes, and how the GGUF was made

An entry with "hf_repo" is downloaded at its newest commit (the commit goes into spec.json) to
the Hugging Face cache (HF_HOME, which the .sh sets to C:\\Users\\juyil\\hf-cache), converted
with the copy of convert_hf_to_gguf.py of llama.cpp b4846 in build/zh-lm/convert/ to f16, and
quantized to Q4_K_M with build/zh-lm/llama-b4846/bin/llama-quantize. The f16 file is deleted
after the quantization. An entry with "gguf" is copied as it is.

Only weights in safetensors format are downloaded, and no code from the model repository runs.

Usage, from PowerShell:
    wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/prepare_model.sh NAME
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REGISTRY = ROOT / "scripts" / "zh-lm" / "bench" / "models.json"
MODELS = ROOT / "build" / "zh-lm" / "models"
CONVERTER = ROOT / "build" / "zh-lm" / "convert" / "convert_hf_to_gguf.py"
QUANTIZE = ROOT / "build" / "zh-lm" / "llama-b4846" / "bin" / "llama-quantize"
PIN = ["taskset", "-c", "0-15", "nice", "-n", "10"]
ALLOWED = ["*.json", "*.safetensors", "*.txt", "*.model", "*.tiktoken", "merges.txt", "vocab.*", "LICENSE*", "README.md"]


def safetensors_params(folder: Path) -> int:
    """Counts the weights from the safetensors headers, without loading a tensor."""
    total = 0
    files = sorted(folder.glob("*.safetensors"))
    if not files:
        raise SystemExit(f"no safetensors file in {folder}")
    for path in files:
        with open(path, "rb") as file:
            length = struct.unpack("<Q", file.read(8))[0]
            header = json.loads(file.read(length))
        for name, entry in header.items():
            if name == "__metadata__":
                continue
            count = 1
            for size in entry["shape"]:
                count *= size
            total += count
    return total


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: prepare_model.py NAME")
    name = sys.argv[1]
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    if name not in registry:
        raise SystemExit(f"{name} is not in {REGISTRY}")
    entry = registry[name]
    folder = MODELS / name
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "model.Q4_K_M.gguf"
    spec = {"name": name, "tokenizer_mode": entry["tokenizer_mode"], "start_token_id": entry["start_token_id"],
            "tokenizer": entry["tokenizer"], "license": entry["license"], "notes": entry["notes"]}
    if spec["tokenizer_mode"] not in ("text", "ids"):
        raise SystemExit(f"tokenizer_mode must be text or ids, not {spec['tokenizer_mode']!r}")
    if spec["tokenizer_mode"] == "ids" and (spec["tokenizer"] is None or spec["start_token_id"] is None):
        raise SystemExit("ids mode needs a tokenizer adapter and a start_token_id")

    if "gguf" in entry:
        source = (ROOT / entry["gguf"]).resolve()
        shutil.copyfile(source, target)
        spec.update({"hf_repo": None, "revision": None, "base_hf_repo": entry.get("base_hf_repo"),
                     "hf_local_dir": None, "params": entry["params"], "made_from": f"copy of {source}"})
    else:
        from huggingface_hub import HfApi, snapshot_download
        revision = HfApi().model_info(entry["hf_repo"]).sha
        local = Path(snapshot_download(entry["hf_repo"], revision=revision, allow_patterns=ALLOWED))
        for path in local.iterdir():
            if path.suffix == ".py":
                raise SystemExit(f"{entry['hf_repo']} holds code ({path.name}); this benchmark runs no model code")
        f16 = folder / "model.f16.gguf"
        # An entry may name a per-model patched copy of the converter (a path from the repository root).
        converter = ROOT / entry["converter"] if "converter" in entry else CONVERTER
        if not converter.is_file():
            raise SystemExit(f"{converter} does not exist")
        subprocess.run([*PIN, sys.executable, str(converter), str(local), "--outtype", "f16", "--outfile", str(f16)],
                       check=True)
        subprocess.run([*PIN, str(QUANTIZE), str(f16), str(target), "Q4_K_M", "12"], check=True)
        f16.unlink()
        spec.update({"hf_repo": entry["hf_repo"], "revision": revision, "hf_local_dir": str(local),
                     "params": safetensors_params(local),
                     "made_from": f"{converter.relative_to(ROOT).as_posix()} (llama.cpp b4846 copy) --outtype f16, "
                                  "then llama-quantize Q4_K_M 12"})
        if spec["tokenizer"] is not None:
            spec["tokenizer"] = spec["tokenizer"].replace("{hf_local_dir}", str(local))
    spec["gguf_bytes"] = target.stat().st_size
    spec["gguf_sha256"] = sha256(target)
    (folder / "spec.json").write_text(json.dumps(spec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(spec, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
