"""Check whether llama.cpp b4846's GGUF converter recognizes each candidate's BPE pre-tokenizer.

The converter (convert_hf_to_gguf.py, get_vocab_base_pre) hashes AutoTokenizer.encode(chktxt) and
raises NotImplementedError when the hash is not in its list. This script copies chktxt and the list
from the read-only b4846 checkout and computes the same hash from the tokenizer files only.

Usage: uv run --no-project --with transformers --with tokenizers --with sentencepiece --with protobuf \
          python -I pretok_hash.py <b4846 convert_hf_to_gguf.py> <download_dir> <out_dir>
"""
import ast
import json
import os
import re
import sys
from hashlib import sha256

sys.stdout.reconfigure(encoding="utf-8")
conv, dl, out_dir = sys.argv[1], sys.argv[2], sys.argv[3]
src = open(conv, encoding="utf-8").read()
m = re.search(r"^\s*chktxt = (.*)$", src, re.M)
chktxt = ast.literal_eval(m.group(1))
known = {}
for h, name in re.findall(r'if chkhsh == "([0-9a-f]{64})"(?: or chkhsh == "[0-9a-f]{64}")?:\s*\n(?:\s*#[^\n]*\n)?\s*res = "([^"]+)"', src):
    known[h] = name
for h1, h2, name in re.findall(r'if chkhsh == "([0-9a-f]{64})" or chkhsh == "([0-9a-f]{64})":\s*\n(?:\s*#[^\n]*\n)?\s*res = "([^"]+)"', src):
    known[h1] = name
    known[h2] = name
print("known hashes in b4846:", len(known))

from transformers import AutoTokenizer  # noqa: E402

res = {}
for repo_dir in sorted(os.listdir(dl)):
    d = os.path.join(dl, repo_dir)
    repo = repo_dir.replace("__", "/", 1)
    if not os.path.exists(os.path.join(d, "tokenizer.json")) and not os.path.exists(os.path.join(d, "vocab.json")):
        continue
    try:
        tok = AutoTokenizer.from_pretrained(d, trust_remote_code=False)
        h = sha256(str(tok.encode(chktxt)).encode()).hexdigest()
        res[repo] = {"chkhsh": h, "b4846_pre": known.get(h), "class": type(tok).__name__}
        print(f"{repo:55s} {known.get(h) or 'NOT RECOGNIZED':22s} {h[:16]} {type(tok).__name__}")
    except Exception as e:
        res[repo] = {"error": str(e)[:200]}
        print(f"{repo:55s} load error: {str(e)[:120]}")

with open(os.path.join(out_dir, "pretok_hash.json"), "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
