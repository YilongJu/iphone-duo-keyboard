"""Bits per character of a model's Hugging Face weights on build/zh-lm/data/heldout.txt.

Each line of heldout.txt is one document. The script cuts each document into chunks of 128
characters (the last chunk of a document may be shorter) and scores each chunk on its own, from its
start: the model reads start_token_id of spec.json, then the ids of the chunk. BPC is the sum of
-log2 p over all ids of all chunks, divided by the count of characters of all chunks. The ids come
from the Hugging Face tokenizer of the model (text mode, encode(chunk, add_special_tokens=False))
or from the adapter of spec.json (ids mode). The style of each line (chat, news, web, wiki) comes
from build/zh-lm/data/heldout.index.tsv, and the script reports BPC per style.

The model runs on the GPU under the shared GPU lock (gpu_lock.py of the worktree lm-domain), with
at most 8 GB of GPU memory, or on the processor with 8 threads. It loads safetensors weights only,
from local files, and runs no code from the model repository.

Usage, from PowerShell, with the Windows Python of the worktree lm-domain:
    $env:OMP_NUM_THREADS = "8"
    D:\\Github\\iphone-duo-keyboard\\build\\worktrees\\lm-domain\\build\\lm-domain\\venv\\Scripts\\python.exe -I `
        D:\\Github\\iphone-duo-keyboard\\build\\worktrees\\zh-lm\\scripts\\zh-lm\\bench\\bpc.py NAME DTYPE DEVICE
    DTYPE is fp32 or bf16, DEVICE is cuda or cpu.
Output: build/zh-lm/bench/results/NAME.bpc.json
"""
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_common import BENCH, ROOT, Adapter, load_spec  # noqa: E402

import torch  # noqa: E402

GPU_LOCK_DIR = Path(r"D:\Github\iphone-duo-keyboard\build\worktrees\lm-domain\scripts\lm-finetune2")
GPU_LOCK_FILE = Path("D:/Github/iphone-duo-keyboard/build/gpu.lock")
GPU_MEMORY_BYTES = 8 * 1024 ** 3
HELDOUT = ROOT / "build" / "zh-lm" / "data" / "heldout.txt"
INDEX = ROOT / "build" / "zh-lm" / "data" / "heldout.index.tsv"
CHUNK = 128
TOKENS_PER_BATCH = 4096


def windows_path(path: str) -> str:
    """The specs hold WSL paths (/mnt/c/...); this script runs on Windows."""
    if path.startswith("/mnt/") and len(path) > 6 and path[6] == "/":
        return path[5].upper() + ":\\" + path[7:].replace("/", "\\")
    return path


def read_documents() -> list[tuple[str, str]]:
    with open(HELDOUT, encoding="utf-8", newline="\n") as file:
        lines = file.read().split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    with open(INDEX, encoding="utf-8") as file:
        header = file.readline().rstrip("\n").split("\t")
        rows = [dict(zip(header, line.rstrip("\n").split("\t"))) for line in file]
    if len(rows) != len(lines):
        raise SystemExit(f"{INDEX} has {len(rows)} rows and {HELDOUT} has {len(lines)} lines")
    for number, row in enumerate(rows, 1):
        if int(row["line"]) != number:
            raise SystemExit(f"{INDEX} row {number} names line {row['line']}")
    for number, line in enumerate(lines, 1):
        if line == "":
            raise SystemExit(f"{HELDOUT} line {number} is empty")
    return [(row["style"], line) for row, line in zip(rows, lines)]


def score(model, chunks: list[tuple[str, int, list[int]]], start: int, device: str) -> dict[str, float]:
    """Sum of -log2 p per style over the chunks, in batches of about TOKENS_PER_BATCH ids."""
    order = sorted(range(len(chunks)), key=lambda index: len(chunks[index][2]))
    # The logits of one batch hold ids x vocabulary floats. Keep that count at the size that
    # TOKENS_PER_BATCH gives for a 49,152-entry vocabulary, so a large vocabulary fits in 8 GB.
    tokens_per_batch = min(TOKENS_PER_BATCH, TOKENS_PER_BATCH * 49152 // model.config.vocab_size)
    bits = {}
    index = 0
    while index < len(order):
        longest = len(chunks[order[index]][2]) + 1
        size = 1
        while index + size < len(order) and (size + 1) * (len(chunks[order[index + size]][2]) + 1) <= tokens_per_batch:
            size += 1
        batch = [chunks[order[place]] for place in range(index, index + size)]
        longest = max(len(ids) for _, _, ids in batch) + 1
        inputs = torch.zeros((size, longest), dtype=torch.long)
        mask = torch.zeros((size, longest), dtype=torch.long)
        for row, (_, _, ids) in enumerate(batch):
            inputs[row, 0] = start
            inputs[row, 1:len(ids) + 1] = torch.tensor(ids)
            mask[row, :len(ids) + 1] = 1
        inputs, mask = inputs.to(device), mask.to(device)
        with torch.no_grad():
            logits = model(input_ids=inputs, attention_mask=mask).logits.float()
        log_probs = torch.log_softmax(logits[:, :-1], dim=-1)
        picked = log_probs.gather(2, inputs[:, 1:].unsqueeze(2)).squeeze(2)
        picked = (picked * mask[:, 1:]).sum(dim=1).double().cpu()
        for row, (style, _, _) in enumerate(batch):
            bits[style] = bits.get(style, 0.0) - float(picked[row]) / math.log(2)
        index += size
    return bits


def main():
    if len(sys.argv) != 4 or sys.argv[2] not in ("fp32", "bf16") or sys.argv[3] not in ("cuda", "cpu"):
        raise SystemExit("usage: bpc.py NAME fp32|bf16 cuda|cpu")
    name, dtype_name, device = sys.argv[1:]
    torch.set_num_threads(8)
    spec = load_spec(name)
    if spec["hf_local_dir"] is None:
        raise SystemExit(f"{name} has no Hugging Face weights; its BPC is n/a")
    start = spec["start_token_id"]
    if start is None:
        raise SystemExit("spec.json gives no start_token_id")
    folder = windows_path(spec["hf_local_dir"])
    if spec["tokenizer_mode"] == "text":
        from transformers import AutoTokenizer
        tokenizer = AutoTokenizer.from_pretrained(folder, local_files_only=True, trust_remote_code=False)
        encode = lambda text: tokenizer.encode(text, add_special_tokens=False)  # noqa: E731
    else:
        kind, _, path = spec["tokenizer"].partition(":")
        encode = Adapter(f"{kind}:{windows_path(path)}").encode

    documents = read_documents()
    chunks = []
    for style, text in documents:
        for begin in range(0, len(text), CHUNK):
            piece = text[begin:begin + CHUNK]
            ids = encode(piece)
            if not ids:
                raise SystemExit(f"a chunk gives no ids: {piece!r}")
            chunks.append((style, len(piece), ids))
    characters = {}
    tokens = {}
    for style, length, ids in chunks:
        characters[style] = characters.get(style, 0) + length
        tokens[style] = tokens.get(style, 0) + len(ids)

    from transformers import AutoModelForCausalLM
    dtype = torch.float32 if dtype_name == "fp32" else torch.bfloat16
    model = AutoModelForCausalLM.from_pretrained(folder, local_files_only=True, trust_remote_code=False,
                                                 use_safetensors=True, torch_dtype=dtype)
    model.eval()
    started = time.time()
    if device == "cuda":
        sys.path.insert(0, str(GPU_LOCK_DIR))
        import gpu_lock
        gpu_lock.NAME = "zh-lm bench (Claude agent, bits per character of base language models)"
        with gpu_lock.GpuLock(GPU_LOCK_FILE, f"bpc.py {name} {dtype_name}"):
            torch.cuda.set_per_process_memory_fraction(GPU_MEMORY_BYTES / torch.cuda.get_device_properties(0).total_memory)
            model.to("cuda")
            bits = score(model, chunks, start, "cuda")
            peak = torch.cuda.max_memory_allocated()
            model.to("cpu")
            torch.cuda.empty_cache()
    else:
        bits = score(model, chunks, start, "cpu")
        peak = None
    seconds = time.time() - started

    total_bits, total_chars = sum(bits.values()), sum(characters.values())
    result = {
        "model": name, "hf_local_dir": spec["hf_local_dir"], "dtype": dtype_name, "device": device,
        "start_token_id": start, "chunk_characters": CHUNK, "documents": len(documents), "chunks": len(chunks),
        "characters": total_chars, "tokens": sum(tokens.values()),
        "bpc": total_bits / total_chars,
        "characters_per_token": total_chars / sum(tokens.values()),
        "per_style": {style: {"bpc": bits[style] / characters[style], "characters": characters[style],
                              "tokens": tokens[style], "characters_per_token": characters[style] / tokens[style]}
                      for style in sorted(bits)},
        "seconds": seconds, "peak_gpu_bytes": peak,
    }
    out = BENCH / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.bpc.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
