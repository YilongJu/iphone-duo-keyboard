"""Makes build/zh-lm/models/NAME/spec.json for a PyTorch-runtime entry of models.json (today
vimeml-tiny-zh-v1). No GGUF: llama.cpp b4846 has no graph with RMSNorm, SwiGLU and learned
positions together, so the model runs in our own PyTorch module (vimeml_model.py).

The script downloads the pinned revision of the entry (inference files, model card, license
files and release inventory only; no code file is downloaded except as text for reading), checks
the sha256 of weights.pt and tokenizer.model against inference/manifest.json, loads the weights
into our module (torch.load weights_only=True, strict names) and writes spec.json.

Usage, from PowerShell, with the Windows Python of the worktree lm-domain:
    $env:HF_HOME = "C:\\Users\\juyil\\hf-cache"
    D:\\...\\venv\\Scripts\\python.exe -I D:\\...\\scripts\\zh-lm\\bench\\vimeml\\vimeml_prepare.py NAME
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench_common import MODELS, ROOT  # noqa: E402
from vimeml_model import load_model, sha256  # noqa: E402

REGISTRY = ROOT / "scripts" / "zh-lm" / "bench" / "models.json"
ALLOWED = ["inference/*", "README.md", "LICENSE", "LICENSE-EXCEPTION", "NOTICE.md", "RELEASE.json",
           "SHA256SUMS.txt", "evaluation/summary.json"]


def wsl_path(path: Path) -> str:
    text = str(path.absolute())  # absolute(), not resolve(): keep the snapshot path, not the blob it links to
    return "/mnt/" + text[0].lower() + text[2:].replace("\\", "/")


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: vimeml_prepare.py NAME")
    name = sys.argv[1]
    entry = json.loads(REGISTRY.read_text(encoding="utf-8"))[name]
    if entry.get("runtime") != "pytorch":
        raise SystemExit(f"{name} is not a PyTorch-runtime entry")
    from huggingface_hub import snapshot_download
    local = Path(snapshot_download(entry["hf_repo"], revision=entry["revision"], allow_patterns=ALLOWED))
    inference = local / "inference"
    manifest = json.loads((inference / "manifest.json").read_text(encoding="utf-8"))
    for file_name, record in manifest["files"].items():
        if sha256(inference / file_name) != record["sha256"]:
            raise SystemExit(f"{file_name} does not match the sha256 of inference/manifest.json")
    model = load_model(inference, manifest["files"]["weights.pt"]["sha256"])
    params = sum(p.numel() for p in model.parameters())
    folder = MODELS / name
    folder.mkdir(parents=True, exist_ok=True)
    spec = {
        "name": name, "runtime": "pytorch",
        "hf_repo": entry["hf_repo"], "revision": entry["revision"], "params": params,
        "tokenizer_mode": "ids", "start_token_id": entry["start_token_id"],
        "tokenizer": "spm:" + wsl_path(inference / "tokenizer.model"),
        "hf_local_dir": wsl_path(local), "weights_dir": wsl_path(inference),
        "weights_sha256": manifest["files"]["weights.pt"]["sha256"],
        "tokenizer_sha256": manifest["files"]["tokenizer.model"]["sha256"],
        "positions": 128,
        "license": entry["license"], "notes": entry["notes"],
        "made_from": "inference/weights.pt (FP32 state dict) loaded into scripts/zh-lm/bench/vimeml/vimeml_model.py; no GGUF",
        "gguf_bytes": None, "gguf_sha256": None,
    }
    (folder / "spec.json").write_text(json.dumps(spec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(spec, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
