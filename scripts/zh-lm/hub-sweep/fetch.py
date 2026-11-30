"""Fetch config.json, the file list and the tokenizer files (no weights) for each candidate repo.

Usage: uv run python -I fetch.py <candidates.json> <download_dir> <out_dir>
Each repo goes into its own new directory under <download_dir>.
"""
import json
import os
import sys
import urllib.error
import urllib.request

UA = {"User-Agent": "hub-sweep-script/1.0"}
TOK_FILES = ["tokenizer.json", "tokenizer_config.json", "vocab.txt", "vocab.json", "merges.txt", "tokenizer.model",
             "special_tokens_map.json", "rwkv_vocab_v20230424.txt", "generation_config.json"]
MAX_BYTES = 60_000_000
# Gated repos: read the same files from a public copy.
MIRROR = {"google/gemma-3-270m": "unsloth/gemma-3-270m"}


def get(url, binary=False):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    return data if binary else data.decode("utf-8")


def main():
    cands = json.load(open(sys.argv[1], encoding="utf-8"))
    dl = sys.argv[2]
    out_dir = sys.argv[3]
    report = {}
    for repo in cands:
        src = MIRROR.get(repo, repo)
        d = os.path.join(dl, repo.replace("/", "__"))
        os.makedirs(d, exist_ok=True)
        info = {"repo": repo, "read_from": src, "files": {}, "errors": []}
        try:
            meta = json.loads(get(f"https://huggingface.co/api/models/{src}?blobs=true"))
            info["siblings"] = {s["rfilename"]: s.get("size") for s in meta.get("siblings", [])}
            info["createdAt"] = meta.get("createdAt")
            info["lastModified"] = meta.get("lastModified")
            info["gated"] = meta.get("gated")
            info["license"] = (meta.get("cardData") or {}).get("license")
            info["tags"] = meta.get("tags")
            info["downloads"] = meta.get("downloads")
            info["safetensors_total"] = (meta.get("safetensors") or {}).get("total")
        except Exception as e:
            info["errors"].append(f"api: {e}")
            info["siblings"] = {}
        names = list(info["siblings"].keys())
        want = [n for n in names if os.path.basename(n) in TOK_FILES + ["config.json"]]
        # Prefer top-level files; keep nested ones (e.g. 20m/inference/config.json) for custom repos.
        for n in want:
            size = info["siblings"].get(n) or 0
            if size > MAX_BYTES:
                info["errors"].append(f"skip big {n} {size}")
                continue
            try:
                data = get(f"https://huggingface.co/{src}/resolve/main/{n}", binary=True)
                p = os.path.join(d, n.replace("/", "__"))
                with open(p, "wb") as f:
                    f.write(data)
                info["files"][n] = len(data)
            except Exception as e:
                info["errors"].append(f"{n}: {e}")
        report[repo] = info
        print(repo, "files:", len(info["files"]), "errors:", info["errors"][:2], file=sys.stderr)
    with open(os.path.join(out_dir, "fetch_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
