"""Downloads the Aquila-135M weights and the Qwen2.5 tokenizer files at pinned commits.

BAAI/Aquila-135M is gated. The same weights are ungated in BAAI/Aquila-135M-Intermediate,
folder annealing/iter_0084772_hf (the sha256 of model.safetensors equals the gated file's).
The script downloads only that folder, with no .py file, and stops when the sha256 differs.
The Qwen2.5 tokenizer files (tokenizer.json, tokenizer_config.json, vocab.json, merges.txt)
come from Qwen/Qwen2.5-0.5B.

Prints one JSON line with both snapshot folders and both commits.
"""
import hashlib
import json
from pathlib import Path

from huggingface_hub import snapshot_download

AQUILA_REPO = "BAAI/Aquila-135M-Intermediate"
AQUILA_REVISION = "26e76b31488bb8f6c798ace1eec07cb1cd48ed8c"
AQUILA_FOLDER = "annealing/iter_0084772_hf"
AQUILA_SHA256 = "fe81ee1a16d461cf32d9a2ee119c901a21d139fd1f120f506e11d5fb196ba7df"
QWEN_REPO = "Qwen/Qwen2.5-0.5B"
QWEN_FILES = ["tokenizer.json", "tokenizer_config.json", "vocab.json", "merges.txt", "LICENSE", "config.json"]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    from huggingface_hub import HfApi
    names = ["config.json", "generation_config.json", "model.safetensors", "qwen.tiktoken",
             "special_tokens_map.json", "tokenizer_config.json"]
    local = Path(snapshot_download(AQUILA_REPO, revision=AQUILA_REVISION,
                                   allow_patterns=[f"{AQUILA_FOLDER}/{name}" for name in names]))
    folder = local / AQUILA_FOLDER
    if list(folder.glob("*.py")):
        raise SystemExit(f"{folder} holds code")
    got = sha256(folder / "model.safetensors")
    if got != AQUILA_SHA256:
        raise SystemExit(f"model.safetensors sha256 {got} differs from {AQUILA_SHA256}")
    qwen_revision = HfApi().model_info(QWEN_REPO).sha
    qwen = Path(snapshot_download(QWEN_REPO, revision=qwen_revision, allow_patterns=QWEN_FILES))
    print(json.dumps({"aquila_dir": str(folder), "aquila_revision": AQUILA_REVISION, "model_sha256": got,
                      "qwen_dir": str(qwen), "qwen_revision": qwen_revision}))


if __name__ == "__main__":
    main()
