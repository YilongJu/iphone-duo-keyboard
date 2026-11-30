"""Makes the model folder build/zh-lm/models/aquila-135m/ (model.Q4_K_M.gguf and spec.json).

Aquila-135M ships a Qwen1 tiktoken vocabulary (qwen.tiktoken) that only the custom QWenTokenizer
code of the repository reads. This benchmark runs no model code, so the script builds a
Qwen2-style tokenizer for the converter instead:
  1. It checks that the 151,643 ranks of qwen.tiktoken equal the ids of the Qwen2.5 vocab.json
     (bytes mapped with the GPT-2 byte-to-unicode table), and that the merges derived from the
     ranks equal the Qwen2.5 merges, in order.
  2. It writes a staging folder build/zh-lm/models/aquila-135m/hf-staged/ with the Aquila
     config.json and a link to model.safetensors, the Qwen2.5 vocab.json and merges.txt, and a
     tokenizer.json and tokenizer_config.json whose added tokens are the 208 Qwen1 special
     tokens (<|endoftext|> 151643, <|im_start|> 151644, <|im_end|> 151645, <|extra_0|> 151646
     to <|extra_204|> 151850), all marked special, so the converter writes them as CONTROL.
  3. It checks that lm_head.weight equals model.embed_tokens.weight exactly (the config sets
     tie_word_embeddings), so the patched converter copy may drop lm_head.
  4. It converts with build/zh-lm/convert/patched-aquila-135m/convert_hf_to_gguf.py to f16,
     quantizes to Q4_K_M with 12 threads, deletes the f16 file and writes spec.json.

Usage, from PowerShell:
    wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/aquila-135m/run.sh prepare_aquila.py
"""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
NAME = "aquila-135m"
FOLDER = ROOT / "build" / "zh-lm" / "models" / NAME
STAGED = FOLDER / "hf-staged"
CONVERTER = ROOT / "build" / "zh-lm" / "convert" / "patched-aquila-135m" / "convert_hf_to_gguf.py"
QUANTIZE = ROOT / "build" / "zh-lm" / "llama-b4846" / "bin" / "llama-quantize"
REGISTRY = ROOT / "scripts" / "zh-lm" / "bench" / "models.json"
PIN = ["taskset", "-c", "0-15", "nice", "-n", "10"]
HUB = Path(os.environ["HF_HOME"]) / "hub"
AQUILA_REVISION = "26e76b31488bb8f6c798ace1eec07cb1cd48ed8c"
AQUILA_DIR = HUB / "models--BAAI--Aquila-135M-Intermediate" / "snapshots" / AQUILA_REVISION / "annealing" / "iter_0084772_hf"
QWEN_REVISION = "060db6499f32faf8b98477b0a26969ef7d8b9987"
QWEN_DIR = HUB / "models--Qwen--Qwen2.5-0.5B" / "snapshots" / QWEN_REVISION
REGULAR = 151643
SPECIALS = ["<|endoftext|>", "<|im_start|>", "<|im_end|>"] + [f"<|extra_{i}|>" for i in range(205)]


def byte_to_unicode() -> dict[int, str]:
    bs = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return dict(zip(bs, map(chr, cs)))


def bpe(ranks: dict[bytes, int], token: bytes, max_rank: int) -> list[bytes]:
    """The merge search of convert_hf_to_gguf.py QwenModel.bpe."""
    parts = [bytes([b]) for b in token]
    while True:
        min_idx, min_rank = None, None
        for i, pair in enumerate(zip(parts[:-1], parts[1:])):
            rank = ranks.get(pair[0] + pair[1])
            if rank is not None and (min_rank is None or rank < min_rank):
                min_idx, min_rank = i, rank
        if min_rank is None or min_rank >= max_rank:
            break
        parts = parts[:min_idx] + [parts[min_idx] + parts[min_idx + 1]] + parts[min_idx + 2:]
    return parts


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def check_vocabulary() -> None:
    table = byte_to_unicode()
    to_text = lambda raw: "".join(table[b] for b in raw)
    ranks = {}
    with open(AQUILA_DIR / "qwen.tiktoken", "rb") as file:
        for line in file:
            if line.strip():
                token, rank = line.split()
                ranks[base64.b64decode(token)] = int(rank)
    if len(ranks) != REGULAR or sorted(ranks.values()) != list(range(REGULAR)):
        raise SystemExit(f"qwen.tiktoken has {len(ranks)} ranks, not 0..{REGULAR - 1}")
    vocab = json.loads((QWEN_DIR / "vocab.json").read_text(encoding="utf-8"))
    if len(vocab) != REGULAR:
        raise SystemExit(f"Qwen2.5 vocab.json has {len(vocab)} entries")
    differ = sum(vocab.get(to_text(raw)) != rank for raw, rank in ranks.items())
    if differ:
        raise SystemExit(f"{differ} tiktoken ranks differ from the Qwen2.5 ids")
    derived = []
    for raw, rank in sorted(ranks.items(), key=lambda item: item[1]):
        if len(raw) == 1:
            continue
        parts = bpe(ranks, raw, rank)
        if len(parts) != 2:
            raise SystemExit(f"rank {rank} does not split into 2 parts")
        derived.append(f"{to_text(parts[0])} {to_text(parts[1])}")
    merges = [line for line in (QWEN_DIR / "merges.txt").read_text(encoding="utf-8").split("\n")
              if line and not line.startswith("#version")]
    if derived != merges:
        first = next(i for i, (a, b) in enumerate(zip(derived, merges)) if a != b) if len(derived) == len(merges) else None
        raise SystemExit(f"merges differ: {len(derived)} derived, {len(merges)} in merges.txt, first difference {first}")
    print(f"vocabulary: {REGULAR} ranks equal the Qwen2.5 ids; {len(merges)} merges equal merges.txt", flush=True)


def stage() -> None:
    if STAGED.exists():
        shutil.rmtree(STAGED)
    STAGED.mkdir(parents=True)
    shutil.copyfile(AQUILA_DIR / "config.json", STAGED / "config.json")
    shutil.copyfile(AQUILA_DIR / "generation_config.json", STAGED / "generation_config.json")
    shutil.copyfile(AQUILA_DIR / "special_tokens_map.json", STAGED / "special_tokens_map.json")
    os.symlink((AQUILA_DIR / "model.safetensors").resolve(), STAGED / "model.safetensors")
    shutil.copyfile(QWEN_DIR / "vocab.json", STAGED / "vocab.json")
    shutil.copyfile(QWEN_DIR / "merges.txt", STAGED / "merges.txt")
    added = [{"id": REGULAR + i, "content": text, "single_word": False, "lstrip": False, "rstrip": False,
              "normalized": False, "special": True} for i, text in enumerate(SPECIALS)]
    tokenizer = json.loads((QWEN_DIR / "tokenizer.json").read_text(encoding="utf-8"))
    tokenizer["added_tokens"] = added
    (STAGED / "tokenizer.json").write_text(json.dumps(tokenizer, ensure_ascii=False), encoding="utf-8")
    config = {
        "tokenizer_class": "Qwen2Tokenizer", "add_bos_token": False, "add_prefix_space": False,
        "errors": "replace", "clean_up_tokenization_spaces": False, "model_max_length": 8192,
        "bos_token": "<|extra_203|>", "eos_token": "<|extra_204|>", "unk_token": "<|endoftext|>",
        "pad_token": "<|endoftext|>",
        "added_tokens_decoder": {str(entry["id"]): {key: entry[key] for key in entry if key != "id"} for entry in added},
    }
    (STAGED / "tokenizer_config.json").write_text(json.dumps(config, indent=1, ensure_ascii=False), encoding="utf-8")

    from transformers import AutoTokenizer
    staged = AutoTokenizer.from_pretrained(STAGED, local_files_only=True, trust_remote_code=False)
    qwen = AutoTokenizer.from_pretrained(QWEN_DIR, local_files_only=True, trust_remote_code=False)
    if len(staged) != REGULAR + len(SPECIALS):
        raise SystemExit(f"the staged tokenizer has {len(staged)} entries")
    for i, text in enumerate(SPECIALS):
        if staged.convert_tokens_to_ids(text) != REGULAR + i:
            raise SystemExit(f"{text} is not id {REGULAR + i}")
    if staged.bos_token_id != 151849 or staged.eos_token_id != 151850:
        raise SystemExit(f"staged bos {staged.bos_token_id}, eos {staged.eos_token_id}")
    sample = []
    with open(ROOT / "scripts" / "typing-evaluation" / "cases" / "pinyin.dev.jsonl", encoding="utf-8") as file:
        for line in file:
            sample.append(json.loads(line)["intended"])
    sample = sorted(set(sample))
    differ = sum(staged.encode(t, add_special_tokens=False) != qwen.encode(t, add_special_tokens=False) for t in sample)
    if differ:
        raise SystemExit(f"{differ} of {len(sample)} texts encode differently with the staged and the Qwen2.5 tokenizer")
    print(f"staged tokenizer: {len(staged)} entries, bos 151849, eos 151850; {len(sample)} texts encode the same as Qwen2.5",
          flush=True)


def check_tied() -> int:
    from safetensors import safe_open
    import torch
    total = 0
    with safe_open(str(AQUILA_DIR / "model.safetensors"), framework="pt") as file:
        keys = list(file.keys())
        for key in keys:
            shape = file.get_slice(key).get_shape()
            count = 1
            for size in shape:
                count *= size
            total += count
        embed = file.get_tensor("model.embed_tokens.weight")
        head = file.get_tensor("lm_head.weight")
    if embed.shape != (151851, 576) or not torch.equal(embed, head):
        raise SystemExit("lm_head.weight differs from model.embed_tokens.weight")
    tied = total - head.numel()
    print(f"weights: lm_head equals embed_tokens exactly; {total} stored, {tied} without the copy", flush=True)
    return tied


def main():
    check_vocabulary()
    stage()
    params = check_tied()
    f16 = FOLDER / "model.f16.gguf"
    target = FOLDER / "model.Q4_K_M.gguf"
    subprocess.run([*PIN, sys.executable, str(CONVERTER), str(STAGED), "--outtype", "f16", "--outfile", str(f16)],
                   check=True)
    subprocess.run([*PIN, str(QUANTIZE), str(f16), str(target), "Q4_K_M", "12"], check=True)
    f16.unlink()
    entry = json.loads(REGISTRY.read_text(encoding="utf-8"))[NAME]
    spec = {"name": NAME, "tokenizer_mode": entry["tokenizer_mode"], "start_token_id": entry["start_token_id"],
            "tokenizer": entry["tokenizer"].replace("{qwen_dir}", str(QWEN_DIR)), "license": entry["license"],
            "notes": entry["notes"], "hf_repo": "BAAI/Aquila-135M-Intermediate", "hf_subfolder": "annealing/iter_0084772_hf",
            "revision": AQUILA_REVISION, "gated_original": "BAAI/Aquila-135M",
            "model_safetensors_sha256": sha256(AQUILA_DIR / "model.safetensors"),
            "tokenizer_hf_repo": "Qwen/Qwen2.5-0.5B", "tokenizer_revision": QWEN_REVISION,
            "hf_local_dir": str(AQUILA_DIR), "params": params,
            "made_from": ("scripts/zh-lm/bench/aquila-135m/prepare_aquila.py: Qwen2-style tokenizer staged in "
                          "hf-staged/, build/zh-lm/convert/patched-aquila-135m/convert_hf_to_gguf.py --outtype f16 "
                          "(drops the tied lm_head copy), then llama-quantize Q4_K_M 12")}
    spec["gguf_bytes"] = target.stat().st_size
    spec["gguf_sha256"] = sha256(target)
    (FOLDER / "spec.json").write_text(json.dumps(spec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(spec, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
