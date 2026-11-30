"""Download each candidate's README.md (model card) and print the lines about training data.

Usage: uv run python -I cards.py <candidates.json> <download_dir> [repo ...]
"""
import json
import os
import re
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
UA = {"User-Agent": "hub-sweep-script/1.0"}
cands = json.load(open(sys.argv[1], encoding="utf-8"))
dl = sys.argv[2]
only = sys.argv[3:]
PAT = re.compile(r"(\d[\d.,]*\s*[BTMK]\s*tokens|tokens|token 数|tokens数|语料|数据集|dataset|corpus|trained on|训练数据|预训练|pretrain|pre-train|中文|Chinese|languages?|词表|vocab)", re.I)
MIRROR = {"google/gemma-3-270m": "unsloth/gemma-3-270m", "BAAI/Aquila-135M": "BAAI/Aquila-135M"}

for repo in cands:
    if only and repo not in only:
        continue
    d = os.path.join(dl, repo.replace("/", "__"))
    p = os.path.join(d, "README.md")
    if not os.path.exists(p):
        try:
            req = urllib.request.Request(f"https://huggingface.co/{MIRROR.get(repo, repo)}/raw/main/README.md", headers=UA)
            data = urllib.request.urlopen(req, timeout=60).read()
            open(p, "wb").write(data)
        except Exception as e:
            print("==", repo, "README failed", e)
            continue
    text = open(p, encoding="utf-8", errors="replace").read()
    lines = [l.strip() for l in text.splitlines() if PAT.search(l) and len(l.strip()) > 3]
    print("==", repo, f"({len(text)} chars)")
    for l in lines[:14]:
        print("   ", l[:260])
