"""bpc.py for a PyTorch-runtime model (today vimeml-tiny-zh-v1). Same text, chunks and sums as bpc.py:
each document of heldout.txt is cut into chunks of 128 characters, each chunk is scored on its own
after start_token_id, and BPC is the sum of -log2 p over all ids divided by the characters. The model
has 128 positions in all, so a chunk of more than 127 ids is scored in parts of at most 127 target
ids, and a later part reads start + the ids just before it (the count goes into the output).
Output: build/zh-lm/bench/results/NAME.bpc.json (the fields of bpc.py).

Usage, from PowerShell (Windows Python of the worktree lm-domain; CPU, 8 threads, cores 0-15):
    D:\\...\\venv\\Scripts\\python.exe -I D:\\...\\scripts\\zh-lm\\bench\\vimeml\\vimeml_bpc.py NAME
"""
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import torch  # noqa: E402

from bench_common import BENCH  # noqa: E402
from bpc import CHUNK, read_documents  # noqa: E402
from vimeml_model import (POSITIONS, Tokenizer, load_model, load_spec_pytorch, pin_process,  # noqa: E402
                          score_rows, windows_path)


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: vimeml_bpc.py NAME")
    name = sys.argv[1]
    pin_process()
    torch.set_num_threads(8)
    spec = load_spec_pytorch(name)
    model = load_model(Path(windows_path(spec["weights_dir"])), spec["weights_sha256"])
    tokenizer = Tokenizer(Path(windows_path(spec["tokenizer"].partition(":")[2])))
    start = spec["start_token_id"]
    chunks = []
    documents = read_documents()
    for style, text in documents:
        for begin in range(0, len(text), CHUNK):
            piece = text[begin:begin + CHUNK]
            ids = tokenizer.encode(piece)
            if not ids:
                raise SystemExit(f"a chunk gives no ids: {piece!r}")
            chunks.append((style, len(piece), ids))
    # A chunk of more than 127 ids is scored in parts of at most 127 target ids; a later part reads
    # start + the ids just before it, up to 128 positions in all.
    limit = POSITIONS - 1
    rows, owners, split = [], [], 0
    for number, (_, _, ids) in enumerate(chunks):
        split += len(ids) > limit
        for begin in range(0, len(ids), limit):
            part = ids[begin:begin + limit]
            before = ids[max(0, begin - (limit - len(part))):begin]
            rows.append(([start, *before, *part], len(part)))
            owners.append(number)
    started = time.time()
    values = score_rows(model, rows, "cpu")
    seconds = time.time() - started
    chunk_values = [0.0] * len(chunks)
    for owner, value in zip(owners, values):
        chunk_values[owner] += value
    bits, characters, tokens = {}, {}, {}
    for (style, length, ids), value in zip(chunks, chunk_values):
        bits[style] = bits.get(style, 0.0) - value / math.log(2)
        characters[style] = characters.get(style, 0) + length
        tokens[style] = tokens.get(style, 0) + len(ids)
    total_bits, total_chars, total_tokens = sum(bits.values()), sum(characters.values()), sum(tokens.values())
    result = {
        "model": name, "hf_local_dir": spec["hf_local_dir"], "dtype": "fp32", "device": "cpu",
        "runtime": "scripts/zh-lm/bench/vimeml/vimeml_model.py", "start_token_id": start,
        "chunk_characters": CHUNK, "documents": len(documents), "chunks": len(chunks),
        "chunks_over_127_ids_scored_in_parts": split,
        "characters": total_chars, "tokens": total_tokens, "bpc": total_bits / total_chars,
        "characters_per_token": total_chars / total_tokens,
        "per_style": {style: {"bpc": bits[style] / characters[style], "characters": characters[style],
                              "tokens": tokens[style], "characters_per_token": characters[style] / tokens[style]}
                      for style in sorted(bits)},
        "seconds": seconds, "peak_gpu_bytes": None,
    }
    out = BENCH / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.bpc.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
