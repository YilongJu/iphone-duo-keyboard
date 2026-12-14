"""Downloads the four source files of the per-person text streams into build/personal-words/raw/.

A file that is already there is not downloaded again. Every file is checked against the size and
the SHA-256 in sources.json, and the script stops on a mismatch.

Usage, from the repository root:
    uv run --no-project python -I -X utf8 scripts/personal-words/data/fetch_sources.py
"""
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RAW = ROOT / "build" / "personal-words" / "raw"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    sources = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))
    RAW.mkdir(parents=True, exist_ok=True)
    for name, source in sources.items():
        path = RAW / source["file"]
        if not path.exists():
            print(f"{name}: downloading {source['url']}", flush=True)
            partial = path.with_suffix(path.suffix + ".part")
            urllib.request.urlretrieve(source["url"], partial)
            partial.rename(path)
        size = path.stat().st_size
        if size != source["bytes"]:
            sys.exit(f"{name}: {path} has {size} bytes, sources.json says {source['bytes']}")
        digest = sha256(path)
        if digest != source["sha256"]:
            sys.exit(f"{name}: {path} has SHA-256 {digest}, sources.json says {source['sha256']}")
        print(f"{name}: {path.name} ok ({size} bytes, sha256 {digest[:12]})")


if __name__ == "__main__":
    main()
